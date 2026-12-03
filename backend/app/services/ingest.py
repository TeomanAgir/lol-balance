"""Ingest iş kuralları (docs/ingest_contract.md + db_schema.md kenar durumları).

GÖREV 41 (admin_contract §4): `POST /ingest/match` maçı artık doğrudan
İŞLEMEZ — gönderim `services/submissions.py`'de kaydedilir, onaylanınca
`process_match` (TEK işleme yolu) çalışır. Bu modül işleme yolunun
parçalarını taşır: doğrulama (`validate_rules`, `prepare`), ham olay yazımı
(`insert_ingest_event`) ve işleme (`process_match`). Önizleme de aynı
`process_match`'i grup DB'sinin bellek içi kopyasında çalıştırır — ikinci bir
maç yazma yolu YOKTUR.
"""
from __future__ import annotations

import logging
import sqlite3

from fastapi import HTTPException

from ..schemas import IngestMatch, IngestParticipant
from . import ratings as rating_service
from . import role_ratings as role_rating_service
from .health import normalize_optional_client_id
from .items import normalize_optional_items
from .roulette import find_linkable_session, link_session

VOID_THRESHOLD_S = 300

logger = logging.getLogger(__name__)


def validate_rules(body: IngestMatch) -> None:
    """Pydantic'in tip kontrolü sonrası contract'ın sayısal kurallarını doğrular."""
    n = len(body.participants)
    if n != 10:
        raise HTTPException(
            422, detail=f"participants tam 10 eleman içermeli, geldi: {n}."
        )
    n100 = sum(1 for p in body.participants if p.team == 100)
    if n100 != 5:
        raise HTTPException(
            422,
            detail=f"Her takımda tam 5 oyuncu olmalı (team=100 için {n100} geldi).",
        )
    for i, p in enumerate(body.participants):
        if p.puuid is None and p.player_id is None:
            raise HTTPException(
                422,
                detail=f"participants[{i}]: puuid veya player_id'den en az biri zorunlu.",
            )


def derived_display_name(riot_id: str) -> str:
    """riot_id'nin '#' öncesi kısmı — türetilmiş görünen ad."""
    return riot_id.split("#", 1)[0]


# Geriye dönük ad (modül içi eski çağrılar).
_derived_display_name = derived_display_name


def display_name_from(participant: IngestParticipant) -> str:
    """Yeni açılacak oyuncunun adı (auto-create ve önizleme AYNI kuralı kullanır)."""
    if participant.riot_id:
        return derived_display_name(participant.riot_id)
    assert participant.puuid is not None
    return participant.puuid[:12]


def refresh_player_name(
    conn: sqlite3.Connection, row: sqlite3.Row, new_riot_id: str | None
) -> None:
    """puuid ile eşleşen oyuncunun adını tazeler (ingest_contract "İsim tazeleme").

    `row` en az id, riot_id, display_name taşımalıdır. Gelen riot_id boş/NULL ise
    veya kayıttakiyle birebir (case-sensitive) aynıysa hiçbir şey yapılmaz.
    riot_id her zaman güncellenir; display_name YALNIZ özelleştirilmemişse —
    yani ESKİ riot_id'den türetilmiş ada eşitse — yeni türetilmiş ada çekilir.
    Elle verilmiş özel ad (PATCH /players/{id}) korunur. Rating'e etkisi yoktur.

    GÖREV 41 (admin_contract §4.7): YALNIZ bir gönderim onaylanıp işlenirken
    çağrılır (`resolve_player`); duplicate gönderim artık ad tazelemez.
    """
    if not new_riot_id or new_riot_id == row["riot_id"]:
        return

    old_riot_id = row["riot_id"]
    old_derived = derived_display_name(old_riot_id) if old_riot_id else None
    if old_derived is not None and row["display_name"] == old_derived:
        conn.execute(
            "UPDATE players SET riot_id = ?, display_name = ? WHERE id = ?",
            (new_riot_id, derived_display_name(new_riot_id), row["id"]),
        )
    else:
        conn.execute(
            "UPDATE players SET riot_id = ? WHERE id = ?", (new_riot_id, row["id"])
        )


def resolve_player(conn: sqlite3.Connection, p: IngestParticipant, index: int) -> int:
    """Participant'ı bir players satırına bağlar; gerekirse oluşturur.

    Sıra (db_schema "Yeni oyuncu"): player_id → puuid → riot_id (puuid'siz kayıt,
    case-insensitive) → auto-create. Aynı kişi için asla ikinci satır açılmaz.
    """
    if p.player_id is not None:
        row = conn.execute(
            "SELECT id, puuid FROM players WHERE id = ?", (p.player_id,)
        ).fetchone()
        if row is None:
            raise HTTPException(
                422, detail=f"participants[{index}]: player_id {p.player_id} bulunamadı."
            )
        if p.puuid and row["puuid"] is None:
            conn.execute(
                "UPDATE players SET puuid = ? WHERE id = ?", (p.puuid, row["id"])
            )
        return row["id"]

    row = conn.execute(
        "SELECT id, riot_id, display_name FROM players WHERE puuid = ?", (p.puuid,)
    ).fetchone()
    if row is not None:
        # İsim tazeleme: oyun içi yeniden adlandırma kayda yansır.
        refresh_player_name(conn, row, p.riot_id)
        return row["id"]

    if p.riot_id:
        row = conn.execute(
            "SELECT id FROM players "
            "WHERE puuid IS NULL AND riot_id IS NOT NULL "
            "AND lower(riot_id) = lower(?) ORDER BY id LIMIT 1",
            (p.riot_id,),
        ).fetchone()
        if row is not None:
            conn.execute(
                "UPDATE players SET puuid = ? WHERE id = ?", (p.puuid, row["id"])
            )
            return row["id"]

    cur = conn.execute(
        "INSERT INTO players (puuid, riot_id, display_name) VALUES (?, ?, ?)",
        (p.puuid, p.riot_id, display_name_from(p)),
    )
    return cur.lastrowid


def prepare(body: IngestMatch) -> tuple[str | None, list[str | None]]:
    """Gövdenin işleme öncesi doğrulaması → (client_id, katılımcı items_json).

    DB'ye dokunmaz; geçersiz gövde HİÇBİR şey yazılmadan 422 alır (sayısal
    kurallar, client_id, envanterler — GÖREV 13/14 desenleri)."""
    validate_rules(body)
    client_id = normalize_optional_client_id(body.client_id)
    items_json = [
        normalize_optional_items(p.items, f"participants[{i}]")
        for i, p in enumerate(body.participants)
    ]
    return client_id, items_json


def insert_ingest_event(conn: sqlite3.Connection, body: IngestMatch, raw_payload: str) -> int:
    """Ham gövdeyi `ingest_events`'e AYNEN yazar (db_schema ilke 1; immutable).
    Idempotency DB seviyesindedir: aynı source_game_id ikinci kez
    `sqlite3.IntegrityError` (UNIQUE) atar. Transaction çağıranındır."""
    cur = conn.execute(
        "INSERT INTO ingest_events (source, source_game_id, payload_json) VALUES (?, ?, ?)",
        (body.source, body.source_game_id, raw_payload),
    )
    return cur.lastrowid


def process_match(
    conn: sqlite3.Connection,
    body: IngestMatch,
    ingest_event_id: int,
    engine_version: str,
) -> tuple[int, list[int]]:
    """Maçı işler (TEK işleme yolu): oyuncu çözümleme/oluşturma + isim
    tazeleme, maç + katılımcı satırları, void eşiği, rulet eşleşmesi, artımlı
    ya da (sıra-dışıysa) iki evren replay. → (match_id, katılımcıların
    player_id'leri gövde sırasıyla).

    ÇAĞIRANIN açık transaction'ı içinde koşar (kendi `with conn:` bloğunu
    açmaz; replay'ler `join_transaction=True` ile katılır): herhangi bir adım
    patlarsa çağıranın transaction'ı her şeyi geri alır (GÖREV 30b)."""
    client_id, items_json = prepare(body)

    player_ids = [
        resolve_player(conn, p, i) for i, p in enumerate(body.participants)
    ]
    if len(set(player_ids)) != len(player_ids):
        raise HTTPException(
            422, detail="Aynı oyuncu birden fazla participant'ta yer alamaz."
        )

    is_void = body.duration_s is not None and body.duration_s < VOID_THRESHOLD_S
    cur = conn.execute(
        "INSERT INTO matches (ingest_event_id, source_game_id, played_at,"
        " duration_s, winner_team, status, client_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            ingest_event_id,
            body.source_game_id,
            body.played_at,
            body.duration_s,
            body.winner_team,
            "void" if is_void else "valid",
            client_id,
        ),
    )
    match_id = cur.lastrowid

    for p, player_id, p_items in zip(body.participants, player_ids, items_json):
        stats = p.stats
        conn.execute(
            "INSERT INTO match_participants (match_id, player_id, team,"
            " position, champion, kills, deaths, assists, gold, cs,"
            " damage_to_champs, vision_score, items_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                match_id,
                player_id,
                p.team,
                p.position,
                p.champion,
                stats.kills if stats else None,
                stats.deaths if stats else None,
                stats.assists if stats else None,
                stats.gold if stats else None,
                stats.cs if stats else None,
                stats.damage_to_champs if stats else None,
                stats.vision_score if stats else None,
                p_items,
            ),
        )

    # Otomatik rulet eşleşmesi (api_contract §4.5, GÖREV 23): auto-void
    # OLMAYAN yeni maçta açık oturum, 24 saat penceresi ve birebir aynı 10
    # player_id kümesi aranır. Auto-void ÖNCELİKLİDİR: remake maç void olur,
    # oturum açık kalır (maç yeniden oynanabilir). Rulet maçı HİÇBİR rating
    # evrenine girmez (incremental de auto-replay de koşmaz).
    roulette_session_id = (
        find_linkable_session(conn, set(player_ids)) if not is_void else None
    )
    if roulette_session_id is not None:
        conn.execute("UPDATE matches SET status = 'roulette' WHERE id = ?", (match_id,))
        link_session(conn, roulette_session_id, match_id)
        logger.info(
            "Rulet eşleşmesi: match_id=%s source_game_id=%s session_id=%s; "
            "maç rating evrenlerine girmedi.",
            match_id, body.source_game_id, roulette_session_id,
        )
    elif not is_void:
        # Sıra-dışı geliş (api_contract §5): maç replay sırasında sona
        # düşmüyorsa incremental "son maçı üste uygula" varsayımı çöker; o
        # durumda HER İKİ evren baştan kurulur (replay servisleri aynen —
        # mantık kopyalanmaz). ATOMİKLİK (GÖREV 30b): replay'ler çağıranın
        # transaction'ına KATILIR; patlarsa maç, ham olay/gönderim durumu ve
        # iki evren BİRLİKTE geri alınır.
        if rating_service.is_out_of_order(conn, match_id, body.played_at):
            logger.info(
                "Sıra-dışı işleme: match_id=%s source_game_id=%s played_at=%s "
                "mevcut valid maçların sonunda değil; incremental yerine her "
                "iki evren replay ediliyor.",
                match_id, body.source_game_id, body.played_at,
            )
            rating_service.replay(conn, engine_version, join_transaction=True)
            role_rating_service.replay_roles(conn, engine_version, join_transaction=True)
        else:
            rating_service.apply_match_incremental(
                conn, match_id, body.winner_team, engine_version
            )
            # Rol evreni ayrı state uzayıdır; uygunluk kontrolü içeride
            # yapılır, uygun değilse sessizce atlanır (GÖREV 0).
            role_rating_service.apply_match_incremental_roles(
                conn, match_id, body.winner_team, engine_version
            )
    return match_id, player_ids
