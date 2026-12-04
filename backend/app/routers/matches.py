"""Maç listesi, void ve unvoid işlemleri (api_contract §3)."""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from rating import ROLES, Engine

from ..config import Settings, get_settings
from ..deps import AdminContext, get_db, require_group_admin
from ..schemas import (
    ItemsUpdate,
    ItemsUpdateResponse,
    PositionsUpdate,
    PositionsUpdateResponse,
    RouletteUnlinkResponse,
)
from ..services import audit, submissions
from ..services.items import dump_items, load_items, validate_items
from ..services.match_cursor import decode_match_cursor, encode_match_cursor
from ..services.membership import profile_ids
from ..services.rating_history import historical_score, match_perf_prefixes
from ..services.ratings import is_blend, replay
from ..services.role_ratings import replay_roles
from ..services.roulette import match_roulette, unlink_match

router = APIRouter()


_MATCH_COLUMNS = (
    "id, source_game_id, played_at, duration_s, winner_team, status"
)


def _rating_change(
    row: sqlite3.Row,
    engine: Engine,
    blend: bool,
    prefixes: dict[int, tuple[tuple[float, int], tuple[float, int]]],
) -> dict | None:
    """`rating_change` nesnesi (api_contract §3); rating satırı yoksa None.

    `score_before`/`score_after` (GÖREV 18) rating tarihçesi endpoint'iyle
    BİREBİR aynı tanımdır: kümülatif önek P_avg'li tarihsel efektif score,
    hesap `rating_history.historical_score` üzerinden (formül kopyalanmaz).
    "önce" öneki maçı hariç tutar; oyuncunun önceki maçı yoksa default durum
    (rh.mu_before/sigma_before zaten default + boş önek → nötr P_avg).
    """
    if row["mu_after"] is None:
        return None
    (before_sum, before_count), (after_sum, after_count) = prefixes[
        row["player_id"]
    ]
    return {
        "mu_before": row["mu_before"],
        "sigma_before": row["sigma_before"],
        "mu_after": row["mu_after"],
        "sigma_after": row["sigma_after"],
        # Hassasiyet: 2 ondalık, yuvarlama yalnız çıktıda (api_contract §3).
        "score_before": round(
            historical_score(
                engine, blend, row["mu_before"], row["sigma_before"],
                before_sum, before_count,
            ),
            2,
        ),
        "score_after": round(
            historical_score(
                engine, blend, row["mu_after"], row["sigma_after"],
                after_sum, after_count,
            ),
            2,
        ),
    }


def _participant_stats(row) -> dict:
    """Katılımcının `stats` nesnesi (api_contract §3) — maç yanıtı ve sistem
    profili maç geçmişi (GÖREV 39) BU fonksiyonu paylaşır."""
    return {
        "kills": row["kills"],
        "deaths": row["deaths"],
        "assists": row["assists"],
        "gold": row["gold"],
        "cs": row["cs"],
        "damage_to_champs": row["damage_to_champs"],
        "vision_score": row["vision_score"],
    }


def _serialize_match(
    conn: sqlite3.Connection, match: sqlite3.Row, engine_version: str,
    profiles: dict[int, int],
) -> dict:
    """Tek maçın yanıt şekli — liste ve tekil endpoint TEK bu fonksiyonu kullanır
    (api_contract §3: `GET /matches/{id}` liste elemanıyla BİREBİR aynı şekil).
    """
    engine = Engine(version=engine_version)
    blend = is_blend(engine)
    participants = conn.execute(
        "SELECT mp.player_id, p.display_name, mp.team, mp.position, mp.champion,"
        " mp.kills, mp.deaths, mp.assists, mp.gold, mp.cs,"
        " mp.damage_to_champs, mp.vision_score, mp.items_json,"
        " rh.mu_before, rh.sigma_before, rh.mu_after, rh.sigma_after,"
        " rh.perf_score "
        "FROM match_participants mp "
        "JOIN players p ON p.id = mp.player_id "
        "LEFT JOIN rating_history rh ON rh.match_id = mp.match_id"
        " AND rh.player_id = mp.player_id AND rh.engine_version = ? "
        "WHERE mp.match_id = ? ORDER BY mp.team, mp.id",
        (engine_version, match["id"]),
    ).fetchall()
    # Önek toplamları yalnız rating satırı olan katılımcılar için gerekir;
    # void maçta (replay satırları silmiştir) hiç sorgu atılmaz.
    scored_ids = [
        row["player_id"] for row in participants if row["mu_after"] is not None
    ]
    prefixes = (
        match_perf_prefixes(
            conn, engine_version, match["id"], match["played_at"], scored_ids
        )
        if scored_ids
        else {}
    )
    return {
        **dict(match),
        # api_contract §3 (GÖREV 23): maça bağlı rulet oturumu yoksa null;
        # liste + detay aynı şekil (serializasyon paylaşıldığı için otomatik).
        "roulette": match_roulette(conn, match["id"], match["winner_team"]),
        "participants": [
            {
                "player_id": row["player_id"],
                "display_name": row["display_name"],
                # auth_contract §5.3 (GÖREV 39): null = henüz kayıt olmadı.
                "profile_id": profiles.get(row["player_id"]),
                "team": row["team"],
                "position": row["position"],
                "champion": row["champion"],
                "stats": _participant_stats(row),
                # api_contract §3 (GÖREV 14): null = "bilinmiyor" (eski exe/maç),
                # [] = "bilgi var, envanter boş".
                "items": load_items(row["items_json"]),
                "rating_change": _rating_change(row, engine, blend, prefixes),
            }
            for row in participants
        ],
    }


_PAGED_MAX_LIMIT = 50


def _list_matches_paged(
    conn: sqlite3.Connection, settings: Settings, limit: int,
    before: Optional[str], include_pending: bool,
) -> dict:
    """Sayfalı biçim (api_contract §3 "Sayfalı maç listesi"). İmleç yalnız maçlar
    üzerinden ilerler; bekleyen gönderimler yalnız ilk sayfada, limit'e sayılmadan."""
    if limit > _PAGED_MAX_LIMIT:
        raise HTTPException(422, detail=f"Sayfalı biçimde limit en çok {_PAGED_MAX_LIMIT}.")
    cursor = decode_match_cursor(before) if before else None
    cond, params = "", []
    if cursor is not None:
        cond = "WHERE played_at < ? OR (played_at = ? AND id < ?) "
        params = [cursor[0], cursor[0], cursor[1]]
    rows = conn.execute(
        f"SELECT {_MATCH_COLUMNS} FROM matches {cond}"
        "ORDER BY played_at DESC, id DESC LIMIT ?",
        (*params, limit + 1),  # +1: ardında maç var mı (next kesinliği)
    ).fetchall()
    page = rows[:limit]
    profiles = profile_ids(conn, settings)
    items = [_serialize_match(conn, m, settings.engine_version, profiles) for m in page]
    if include_pending and cursor is None:
        keyed = [((m["played_at"], 0, m["id"]), m) for m in items]
        keyed += [((sub["played_at"], 1, sub["id"]), submissions.render(sub, conn))
                  for sub in submissions.list_by_state(conn, "pending", _PAGED_MAX_LIMIT)]
        keyed.sort(key=lambda kv: kv[0], reverse=True)
        items = [item for _, item in keyed]
    return {
        "items": items,
        "next": (encode_match_cursor(page[-1]["played_at"], page[-1]["id"])
                 if len(rows) > limit else None),
    }


@router.get("/matches", response_model=None)
def list_matches(
    limit: int = Query(default=20, ge=1, le=200),
    include_pending: bool = Query(default=False),
    paged: Optional[str] = Query(default=None, max_length=16),
    before: Optional[str] = Query(default=None, max_length=512),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[dict] | dict:
    if paged is not None:
        if paged.lower() not in ("1", "true"):
            raise HTTPException(422, detail="paged yalnız 1 veya true olabilir.")
        return _list_matches_paged(conn, settings, limit, before, include_pending)
    if before is not None:
        raise HTTPException(422, detail="before yalnız paged=1 ile kullanılır.")
    matches = conn.execute(
        f"SELECT {_MATCH_COLUMNS} "
        "FROM matches ORDER BY played_at DESC, id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    # profile_id eşlemesi istek başına BİR kez çözülür (N+1 yok).
    profiles = profile_ids(conn, settings)
    items = [
        _serialize_match(conn, m, settings.engine_version, profiles) for m in matches
    ]
    if not include_pending:
        # Parametre yokken yanıt GÖREV 41 öncesiyle birebir aynı (eski
        # collector'lar bu ucu çağırır).
        return items
    # admin_contract §4.4: BEKLEYEN gönderimler (önizlemeden; id null, status
    # "pending", submission_id) played_at sırasına harmanlanır. Aynı played_at'te
    # bekleyen önce; toplam yine `limit` ile kesilir.
    keyed = [((m["played_at"], 0, m["id"]), m) for m in items]
    keyed += [((sub["played_at"], 1, sub["id"]), submissions.render(sub, conn))
              for sub in submissions.list_by_state(conn, "pending", limit)]
    keyed.sort(key=lambda kv: kv[0], reverse=True)
    return [item for _, item in keyed[:limit]]


@router.get("/matches/{match_id}")
def get_match(
    match_id: int,
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Tek maç (api_contract §3, GÖREV 10: profil grafiğinden maç detayına atlama).

    Şekil liste elemanıyla birebir aynıdır — serializasyon paylaşılır.
    """
    match = conn.execute(
        f"SELECT {_MATCH_COLUMNS} FROM matches WHERE id = ?", (match_id,)
    ).fetchone()
    if match is None:
        raise HTTPException(404, detail=f"Maç bulunamadı: {match_id}.")
    return _serialize_match(conn, match, settings.engine_version,
                            profile_ids(conn, settings))


@router.post("/matches/{match_id}/void")
def void_match(
    match_id: int,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Maçı rating dışına alır (api_contract §3).

    Grup admini rolü İSTER (GÖREV 41, admin_contract §3; önceden
    `X-Admin-Key`). Simetriği `/unvoid`'tir.
    Durum kuralları: bilinmeyen id 404, `roulette` maç 409, zaten `void` 422.
    """
    row = conn.execute(
        "SELECT id, status FROM matches WHERE id = ?", (match_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, detail=f"Maç bulunamadı: {match_id}.")
    if row["status"] == "roulette":
        # api_contract §3 (Teoman, 2026-08-19): rulet maçı zaten rating
        # dışıdır; void'un tek işlevi maçı rating'den çıkarmaktır, bu yüzden
        # anlamsız. Yanlış eşleşmenin çözümü unlink'tir.
        raise HTTPException(
            409,
            detail=(
                f"Maç bir rulet maçı (durum: {row['status']}); rulet maçları "
                "zaten rating'e katılmıyor, void edilemez. Yanlış eşleşmeyi "
                "çözmek için unlink kullanın."
            ),
        )
    if row["status"] == "void":
        # api_contract §3: zaten void maçta 422. İşlem NO-OP değildir, HATADIR:
        # sessizce 200 dönmek replay'i boşuna koştururdu ve "void geri alındı
        # mı" karışıklığı yaratırdı (geri alma ayrı uçtur: /unvoid).
        raise HTTPException(422, detail="Bu maç zaten void işaretli.")
    # Void, geçmişi değiştirir → HER İKİ evrende otomatik replay
    # (api_contract §5; rol evreni GÖREV 0). Durum yazımı + iki replay TEK
    # transaction'dır (fix-3): replay patlarsa status da geri alınır, aksi
    # hâlde maç void görünürken rating'ler void öncesinde kalırdı.
    with conn:
        conn.execute(
            "UPDATE matches SET status = 'void' WHERE id = ?", (match_id,)
        )
        matches_replayed = replay(
            conn, settings.engine_version, join_transaction=True
        )
        role_matches_replayed = replay_roles(
            conn, settings.engine_version, join_transaction=True
        )
    audit.record(settings, "match.void", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"match:{match_id}")
    return {
        "match_id": match_id,
        "status": "void",
        "matches_replayed": matches_replayed,
        "role_matches_replayed": role_matches_replayed,
        "engine_version": settings.engine_version,
    }


@router.post("/matches/{match_id}/unvoid")
def unvoid_match(
    match_id: int,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Void'un SİMETRİĞİ (api_contract §3, fix-2): void maçı `valid`'e döndürür.

    Yalnız `status='void'` maçta çalışır — `valid`/`roulette` maçta 409
    (unlink'in ayna kuralı: durum-dışı çağrı sessizce yutulmaz). Başarıda
    HER İKİ evren replay edilir; ham `ingest_events` DEĞİŞMEZ, rating türetilmiş
    veri olduğu için tarihçe void öncesiyle bit-bit aynı yeniden kurulur.
    """
    row = conn.execute(
        "SELECT id, status FROM matches WHERE id = ?", (match_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, detail=f"Maç bulunamadı: {match_id}.")
    if row["status"] != "void":
        raise HTTPException(
            409,
            detail=(
                f"Maç void değil (durum: {row['status']}); unvoid yalnız void "
                "maçlarda çalışır."
            ),
        )
    # Durum yazımı + iki evrenin replay'i TEK transaction (api_contract §5).
    with conn:
        conn.execute(
            "UPDATE matches SET status = 'valid' WHERE id = ?", (match_id,)
        )
        matches_replayed = replay(
            conn, settings.engine_version, join_transaction=True
        )
        role_matches_replayed = replay_roles(
            conn, settings.engine_version, join_transaction=True
        )
    audit.record(settings, "match.unvoid", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"match:{match_id}")
    return {
        "match_id": match_id,
        "status": "valid",
        "matches_replayed": matches_replayed,
        "role_matches_replayed": role_matches_replayed,
        "engine_version": settings.engine_version,
    }


@router.post("/matches/{match_id}/roulette/unlink")
def unlink_roulette(
    match_id: int,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RouletteUnlinkResponse:
    """Yanlış otomatik eşleşmeyi çözer (api_contract §4.5, GÖREV 23).

    Maç `valid` olur, oturum `cancelled` olur ve HER İKİ evren replay koşar
    (maç rating'e girer — sıra-dışı ingest replay'iyle aynı mekanizma).
    Ters yönde manuel bağlama (valid → roulette) YOKTUR.

    Grup admini rolü İSTER (GÖREV 41; önceden fix-3 `X-Admin-Key`) — maçı
    rating'e sokan bir durum değişimidir, void/unvoid ile aynı sınıftadır.
    """
    row = conn.execute(
        "SELECT id, status FROM matches WHERE id = ?", (match_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, detail=f"Maç bulunamadı: {match_id}.")
    if row["status"] != "roulette":
        raise HTTPException(
            409,
            detail=(
                f"Maç bir rulet maçı değil (durum: {row['status']}); "
                "unlink yalnız roulette maçlarda çalışır."
            ),
        )
    # Durum yazımı (maç + oturum) ve iki evrenin replay'i TEK transaction
    # (api_contract §5, fix-3): replay patlarsa maç `roulette` kalır.
    with conn:
        unlink_match(conn, match_id, join_transaction=True)
        matches_replayed = replay(
            conn, settings.engine_version, join_transaction=True
        )
        role_matches_replayed = replay_roles(
            conn, settings.engine_version, join_transaction=True
        )
    audit.record(settings, "match.roulette_unlink", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"match:{match_id}")
    return RouletteUnlinkResponse(
        status="valid",
        matches_replayed=matches_replayed,
        role_matches_replayed=role_matches_replayed,
    )


def _match_participant_ids(conn: sqlite3.Connection, match_id: int) -> set[int]:
    return {
        r["player_id"]
        for r in conn.execute(
            "SELECT player_id FROM match_participants WHERE match_id = ?",
            (match_id,),
        )
    }


@router.put("/matches/{match_id}/items")
def update_items(
    match_id: int,
    body: ItemsUpdate,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ItemsUpdateResponse:
    """Katılımcı envanterlerini yazar (api_contract §3, GÖREV 14).

    GÖREV 41 (admin_contract §3): grup admini rolü İSTER; API anahtarıyla
    ARTIK ÇALIŞMAZ. Mevcut değerin ÜZERİNE yazılır. `items_json` küratörlü alandır
    (position deseni): ham `ingest_events` DEĞİŞMEZ. Rating'e etkisi yoktur —
    hiçbir replay tetiklenmez.
    """
    row = conn.execute(
        "SELECT id FROM matches WHERE id = ?", (match_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, detail=f"Maç bulunamadı: {match_id}.")

    participants = _match_participant_ids(conn, match_id)

    # Önce TÜM girdi doğrulanır, sonra yazılır (positions deseni): hata
    # durumunda DB'ye hiç dokunulmaz, kısmen uygulanmış güncelleme olmaz.
    updates: list[tuple[int, str]] = []
    for raw_key, value in body.items.items():
        try:
            player_id = int(raw_key)
        except (TypeError, ValueError):
            raise HTTPException(
                422,
                detail=f"items anahtarı oyuncu id'si olmalı, geldi: {raw_key!r}.",
            ) from None
        if player_id not in participants:
            raise HTTPException(
                422,
                detail=f"Oyuncu {player_id} bu maçta yer almıyor (maç {match_id}).",
            )
        updates.append(
            (player_id, dump_items(validate_items(value, f"Oyuncu {player_id}")))
        )

    updated = 0
    with conn:
        for player_id, value in updates:
            cur = conn.execute(
                "UPDATE match_participants SET items_json = ? "
                "WHERE match_id = ? AND player_id = ?",
                (value, match_id, player_id),
            )
            updated += cur.rowcount

    audit.record(settings, "match.items", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"match:{match_id}",
                 detail={"player_ids": [pid for pid, _ in updates], "updated": updated})
    return ItemsUpdateResponse(updated=updated)


@router.put("/matches/{match_id}/positions")
def update_positions(
    match_id: int,
    body: PositionsUpdate,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PositionsUpdateResponse:
    """Katılımcı rollerini günceller (api_contract §3).

    GÖREV 41 (admin_contract §3): grup admini rolü İSTER (rol gibi basit
    veriyi yalnız admin düzeltir); API anahtarıyla ARTIK ÇALIŞMAZ.

    `match_participants.position` küratörlü alandır (db_schema ilke 5): ham
    `ingest_events` DEĞİŞMEZ. Yalnız rol evreni replay edilir; ana rating
    bit-bit korunur.
    """
    row = conn.execute(
        "SELECT id FROM matches WHERE id = ?", (match_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, detail=f"Maç bulunamadı: {match_id}.")

    participants = _match_participant_ids(conn, match_id)

    # Önce TÜM girdi doğrulanır, sonra yazılır: kısmen uygulanmış güncelleme
    # olmaz (hata durumunda DB'ye hiç dokunulmaz).
    updates: list[tuple[int, str | None]] = []
    for raw_key, value in body.positions.items():
        try:
            player_id = int(raw_key)
        except (TypeError, ValueError):
            raise HTTPException(
                422,
                detail=f"positions anahtarı oyuncu id'si olmalı, geldi: {raw_key!r}.",
            ) from None
        if player_id not in participants:
            raise HTTPException(
                422,
                detail=f"Oyuncu {player_id} bu maçta yer almıyor (maç {match_id}).",
            )
        if value is not None and value not in ROLES:
            raise HTTPException(
                422,
                detail=(
                    f"Geçersiz rol: {value!r}. "
                    f"Geçerli roller: {', '.join(ROLES)} veya null."
                ),
            )
        updates.append((player_id, value))

    updated = 0
    with conn:
        for player_id, value in updates:
            cur = conn.execute(
                "UPDATE match_participants SET position = ? "
                "WHERE match_id = ? AND player_id = ?",
                (value, match_id, player_id),
            )
            updated += cur.rowcount

    # Rol düzeltmesi rol evreninde replay tetikler; ana evren ETKİLENMEZ.
    role_matches_replayed = replay_roles(conn, settings.engine_version)
    audit.record(settings, "match.positions", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"match:{match_id}",
                 detail={"positions": {str(pid): pos for pid, pos in updates},
                         "updated": updated})
    return PositionsUpdateResponse(
        updated=updated, role_matches_replayed=role_matches_replayed
    )
