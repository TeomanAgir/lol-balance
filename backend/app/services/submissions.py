"""Maç onay katmanı — gönderim, önizleme, onay, ret (admin_contract §4, GÖREV 41).

İlkeler (§0):
- Bekleyen/reddedilen maç maç tablolarına (`matches`, `match_participants`,
  `players`) YAZILMAZ: ham gövde `ingest_events`'te (immutable), durum
  `submissions`'ta durur. Rating, sıralama, istatistik, üyelik… onu yapı
  gereği göremez; mevcut sorgulara "bekleyeni hariç tut" koşulu eklenmez.
- TEK işleme yolu: onay, saklanan ham gövdeyi `ingest.process_match` ile
  işler. Önizleme de AYNI `process_match`'i grup DB'sinin BELLEK İÇİ
  kopyasında koşar ve mevcut yanıt kurucusunu (`_serialize_match`) çağırır;
  kopya atılır — gerçek grup DB'sinde hiçbir satır değişmez.
- Idempotency DB seviyesinde: `ingest_events.source_game_id` UNIQUE. Ön
  okuma yalnız gereksiz önizleme üretimini önleyen bir kısayoldur; yarışı
  UNIQUE çözer (kaybeden duplicate yoluna düşer).
- Grup DB'sine hesap kimliği yazılmaz: gönderen, maçtaki puuid'iyle kaydedilir.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Optional

from fastapi import HTTPException
from rating import ROLES

from .. import errors
from ..config import Settings
from ..errors import CodedHTTPException
from ..schemas import IngestMatch
from . import accounts, membership
from .ingest import (
    display_name_from,
    insert_ingest_event,
    prepare,
    process_match,
)

STATES = ("pending", "approved", "rejected")
NOT_FOUND = "Gönderim bulunamadı."
NOT_PARTICIPANT = "Yalnız kendi oynadığın maçı gönderebilirsin."
SUBMIT_BLOCKED = "Bu hesabın maç göndermesi engellendi."


class Conflict(Exception):
    """Durum geçişi geçersiz (409)."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class Sender:
    """Oturumla gönderen hesap (anahtar yolunda None)."""
    account_id: int
    puuids: tuple[str, ...]
    is_admin: bool          # grubun admini ya da süper yönetici (§4.2)


@dataclass
class SubmitResult:
    duplicate: bool
    status: str
    match_id: Optional[int]
    submission_id: Optional[int]
    # Denetim günlüğüne yazılacak (action, target, detail) olayları — router yazar.
    events: list[tuple[str, str, dict]] = field(default_factory=list)

    def body(self) -> dict:
        return {"match_id": self.match_id, "duplicate": self.duplicate,
                "status": self.status, "submission_id": self.submission_id}


# ── Rol düzeltmesi (positions_json) ────────────────────────────────────────
# Saklama biçimi (iç): {"<gövdedeki katılımcı sırası>": rol | null}. Uçtaki
# gövde `PUT /matches/{id}/positions` ile aynıdır ({"positions": {anahtar: rol}});
# anahtar bir katılımcının MEVCUT oyuncu id'si ya da (yeni açılacak oyuncu için
# de geçerli) puuid'idir.

def _load_positions(raw: Optional[str]) -> dict[int, Optional[str]]:
    if not raw:
        return {}
    return {int(k): v for k, v in json.loads(raw).items()}


def _apply_positions(body: IngestMatch, positions: dict[int, Optional[str]]) -> None:
    for index, role in positions.items():
        body.participants[index].position = role


def _resolve_position_keys(body: IngestMatch, participant_ids: list[Optional[int]],
                           positions: dict[str, Any]) -> dict[int, Optional[str]]:
    out: dict[int, Optional[str]] = {}
    for key, value in positions.items():
        index = None
        if key.isdigit():
            pid = int(key)
            index = next((i for i, x in enumerate(participant_ids) if x == pid), None)
        if index is None:
            index = next((i for i, p in enumerate(body.participants) if p.puuid == key), None)
        if index is None:
            raise HTTPException(422, detail=f"Oyuncu {key} bu maçta yer almıyor.")
        if value is not None and value not in ROLES:
            raise HTTPException(
                422,
                detail=f"Geçersiz rol: {value!r}. Geçerli roller: {', '.join(ROLES)} veya null.",
            )
        out[index] = value
    return out


# ── Önizleme (§4.3) ────────────────────────────────────────────────────────

def build_preview(conn: sqlite3.Connection, body: IngestMatch, raw_payload: str,
                  settings: Settings) -> dict:
    """Maç-biçimli önizleme belgesi (saklanan biçim):
    {"match": <GET /matches/{id} şekli; id/status/submission_id okumada
    doldurulur>, "participant_ids": [gövde sırasıyla mevcut oyuncu id'si|null],
    "new_players": [{riot_id, display_name}]}.

    Grup DB'si belleğe kopyalanır, kopyada `process_match` (gerçek işleme
    yolu) koşar ve `_serialize_match` çağrılır; kopya atılır. Gerçek DB'ye
    YAZILMAZ. İşleme hatası (ör. bilinmeyen player_id) 422 olarak buradan
    çıkar — gönderim yazılmadan önce."""
    from ..routers.matches import _MATCH_COLUMNS, _serialize_match  # döngüsel içe aktarma

    existing = {r[0]: r[1] for r in conn.execute("SELECT id, display_name FROM players")}
    mem = sqlite3.connect(":memory:")
    mem.row_factory = sqlite3.Row
    try:
        conn.backup(mem)
        mem.execute("PRAGMA foreign_keys=ON")
        with mem:
            # Rol düzeltmesinde gönderimin ham olayı zaten vardır (kopyada da).
            seen = mem.execute("SELECT id FROM ingest_events WHERE source_game_id = ?",
                               (body.source_game_id,)).fetchone()
            event_id = seen[0] if seen else insert_ingest_event(mem, body, raw_payload)
            match_id, player_ids = process_match(mem, body, event_id, settings.engine_version)
        row = mem.execute(f"SELECT {_MATCH_COLUMNS} FROM matches WHERE id = ?",
                          (match_id,)).fetchone()
        match = _serialize_match(mem, row, settings.engine_version,
                                 membership.profile_ids(mem, settings))
    finally:
        mem.close()

    for key in ("id", "status"):
        match.pop(key, None)
    # Rating değişimi taşıyan alanlar null; rulet eşleşmesi onay anında kurulur.
    match["roulette"] = None
    new_ids = {pid for pid in player_ids if pid not in existing}
    for part in match["participants"]:
        part["rating_change"] = None
        # admin_contract §4.3 (GÖREV 41 dilim D): her katılımcı gövdedeki puuid'ini
        # taşır (yoksa null) — yeni oyuncunun rol düzeltme anahtarı.
        part["puuid"] = body.participants[player_ids.index(part["player_id"])].puuid
        if part["player_id"] in new_ids:
            part["player_id"] = None
            part["is_new_player"] = True
        else:
            # Mevcut oyuncu: ad, onaydaki tazelemeden ÖNCEKİ hâli (onunki).
            part["display_name"] = existing[part["player_id"]]
            part["is_new_player"] = False
    return {
        "match": match,
        "participant_ids": [pid if pid not in new_ids else None for pid in player_ids],
        "new_players": [
            {"riot_id": p.riot_id, "display_name": display_name_from(p)}
            for p, pid in zip(body.participants, player_ids) if pid in new_ids
        ],
    }


def _fill_puuids(conn: sqlite3.Connection, sub: sqlite3.Row, participants: list[dict]) -> None:
    """Dilim D öncesi saklanmış önizlemede `puuid` yok: okuma anında ham
    gövdeden tamamlanır. Önizleme katılımcı sırası `_serialize_match`'inkidir
    (`ORDER BY team, mp.id`; mp.id gövde sırasıyla artar) → gövde katılımcıları
    (takım, gövde sırası) ile kararlı sıralanınca birebir hizalanır."""
    body, _ = _stored_body(conn, sub)
    ordered = [p for _, p in sorted(enumerate(body.participants),
                                    key=lambda ip: (ip[1].team, ip[0]))]
    for part, p in zip(participants, ordered):
        part["puuid"] = p.puuid


def render(sub: sqlite3.Row, conn: sqlite3.Connection) -> dict:
    """Saklanan önizleme → yanıt: `GET /matches/{id}` şekli; `id: null`,
    `status` gönderimin durumu, `submission_id` dolu; katılımcılar `puuid`
    taşır (§4.3). Eski satırda `puuid` eksikse `conn` ile ham gövdeden
    tamamlanır."""
    doc = json.loads(sub["preview_json"])
    match = doc["match"]
    if any("puuid" not in p for p in match["participants"]):
        _fill_puuids(conn, sub, match["participants"])
    return {"id": None, "source_game_id": match["source_game_id"],
            "played_at": match["played_at"], "duration_s": match["duration_s"],
            "winner_team": match["winner_team"], "status": sub["state"],
            "roulette": match["roulette"], "participants": match["participants"],
            "submission_id": sub["id"]}


def new_players(sub: sqlite3.Row) -> list[dict]:
    return json.loads(sub["preview_json"])["new_players"]


def senders(conn: sqlite3.Connection, settings: Settings, sub: sqlite3.Row) -> list[dict]:
    """[{puuid, display_name, profile_id|null, sent_at}] — e-posta YOK. Ad:
    grubun mevcut oyuncusuysa onunki, değilse gövdedeki riot_id'den türetilen."""
    rows = conn.execute(
        "SELECT puuid, sent_at FROM submission_senders WHERE submission_id = ?"
        " ORDER BY sent_at, puuid", (sub["id"],)).fetchall()
    if not rows:
        return []
    puuids = [r["puuid"] for r in rows]
    marks = ",".join("?" * len(puuids))
    names = {r["puuid"]: r["display_name"] for r in conn.execute(
        f"SELECT puuid, display_name FROM players WHERE puuid IN ({marks})", puuids)}
    payload = conn.execute("SELECT payload_json FROM ingest_events WHERE id = ?",
                           (sub["ingest_event_id"],)).fetchone()["payload_json"]
    body = IngestMatch.model_validate_json(payload)
    derived = {p.puuid: display_name_from(p) for p in body.participants if p.puuid}
    links = membership._control_links(settings)
    return [{"puuid": r["puuid"],
             "display_name": names.get(r["puuid"]) or derived.get(r["puuid"]),
             "profile_id": links.get(r["puuid"]),
             "sent_at": accounts.api_time(r["sent_at"])} for r in rows]


# ── Gönderim (§4.1) ────────────────────────────────────────────────────────

def _sender_puuids(body: IngestMatch, sender: Sender) -> list[str]:
    """Hesabın bu maçtaki puuid'leri (gövde sırasıyla); boşsa gönderen maçta değil."""
    own = set(sender.puuids)
    return [p.puuid for p in body.participants if p.puuid and p.puuid in own]


def _add_senders(conn: sqlite3.Connection, submission_id: int, puuids: list[str],
                 client_id: Optional[str]) -> None:
    now = accounts.now_db()
    for puuid in puuids:
        conn.execute(
            "INSERT OR IGNORE INTO submission_senders (submission_id, puuid, client_id, sent_at)"
            " VALUES (?, ?, ?, ?)", (submission_id, puuid, client_id, now))


def submit(conn: sqlite3.Connection, body: IngestMatch, raw_payload: str, *,
           settings: Settings, sender: Optional[Sender]) -> SubmitResult:
    """`POST /ingest/match` iş kuralı. `sender` None = API anahtarı yolu
    (`via_key = 1`, HER ZAMAN pending). Oturumla gönderen maçta olmalıdır
    (yoksa 403; istisna YOK). Engel denetimi çağıranda (control.db)."""
    client_id, _ = prepare(body)  # 422: hiçbir şey yazılmadan
    sender_puuids: list[str] = []
    if sender is not None:
        sender_puuids = _sender_puuids(body, sender)
        if not sender_puuids:
            raise CodedHTTPException(403, NOT_PARTICIPANT, errors.NOT_PARTICIPANT)

    seen = conn.execute("SELECT 1 FROM ingest_events WHERE source_game_id = ?",
                        (body.source_game_id,)).fetchone()
    if seen is not None:
        return _duplicate(conn, body, settings=settings, sender=sender,
                          sender_puuids=sender_puuids, client_id=client_id)

    preview = build_preview(conn, body, raw_payload, settings)
    try:
        with conn:
            event_id = insert_ingest_event(conn, body, raw_payload)
            submission_id = conn.execute(
                "INSERT INTO submissions (ingest_event_id, source_game_id, played_at, state,"
                " via_key, preview_json, created_at) VALUES (?, ?, ?, 'pending', ?, ?, ?)",
                (event_id, body.source_game_id, body.played_at, int(sender is None),
                 json.dumps(preview, ensure_ascii=False), accounts.now_db()),
            ).lastrowid
            _add_senders(conn, submission_id, sender_puuids, client_id)
    except sqlite3.IntegrityError as exc:
        # Eşzamanlı aynı maç: UNIQUE(source_game_id) yarışı kaybedildi →
        # duplicate yolu (tek gönderim oluşur).
        if "source_game_id" in str(exc):
            return _duplicate(conn, body, settings=settings, sender=sender,
                              sender_puuids=sender_puuids, client_id=client_id)
        raise

    target = f"submission:{submission_id}"
    result = SubmitResult(False, "pending", None, submission_id, [
        ("submission.create", target,
         {"source_game_id": body.source_game_id, "via_key": sender is None})])
    if sender is not None and sender.is_admin:
        _auto_approve(conn, settings, result)
    return result


def _auto_approve(conn: sqlite3.Connection, settings: Settings, result: SubmitResult) -> None:
    """§4.2: admin/süper yönetici gönderdiyse BEKLEYEN gönderim onaylanır."""
    try:
        result.match_id = approve(conn, settings, result.submission_id, auto=True)
    except Conflict:
        pass  # bu arada başkası karar verdi; güncel durum aşağıda okunur
    row = conn.execute("SELECT state, match_id, auto_approved FROM submissions WHERE id = ?",
                       (result.submission_id,)).fetchone()
    result.status, result.match_id = row["state"], row["match_id"]
    if row["state"] == "approved" and row["auto_approved"] and result.match_id is not None:
        result.events.append(("submission.auto_approve", f"submission:{result.submission_id}",
                              {"match_id": result.match_id}))


def _duplicate(conn: sqlite3.Connection, body: IngestMatch, *, settings: Settings,
               sender: Optional[Sender], sender_puuids: list[str],
               client_id: Optional[str]) -> SubmitResult:
    """Daha önce görülmüş maç: maç verisine DOKUNULMAZ, ad tazelenmez (§4.7).
    Gönderen eklenir; bekleyen gönderime adminden gelirse onaylanır."""
    sub = conn.execute("SELECT id, state, match_id FROM submissions WHERE source_game_id = ?",
                       (body.source_game_id,)).fetchone()
    if sub is None:
        # GÖREV 41 öncesi işlenmiş maç: onaylanmış sayılır; gönderen kaydedilmez.
        match = conn.execute("SELECT id FROM matches WHERE source_game_id = ?",
                             (body.source_game_id,)).fetchone()
        return SubmitResult(True, "approved", match["id"] if match else None, None)
    if sender_puuids:
        with conn:
            _add_senders(conn, sub["id"], sender_puuids, client_id)
    result = SubmitResult(True, sub["state"], sub["match_id"], sub["id"])
    if sub["state"] == "pending" and sender is not None and sender.is_admin:
        _auto_approve(conn, settings, result)
    return result


# ── Onay / ret / rol düzeltmesi (§4.4/§4.5) ────────────────────────────────

def get(conn: sqlite3.Connection, submission_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM submissions WHERE id = ?", (submission_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return row


def _stored_body(conn: sqlite3.Connection, sub: sqlite3.Row) -> tuple[IngestMatch, str]:
    raw = conn.execute("SELECT payload_json FROM ingest_events WHERE id = ?",
                       (sub["ingest_event_id"],)).fetchone()["payload_json"]
    return IngestMatch.model_validate_json(raw), raw


def approve(conn: sqlite3.Connection, settings: Settings, submission_id: int, *,
            auto: bool = False) -> int:
    """Saklanan ham gövde (+ rol düzeltmesi) BUGÜNKÜ işleme yoluyla TEK
    transaction'da işlenir; gönderim `approved` + `match_id` + `decided_at`
    olur. Hata olursa hiçbir şey yazılmaz, gönderim durumunda kalır.
    pending ya da rejected'tan (otomatikte yalnız pending); approved 409."""
    with conn:
        # Yazma kilidi önce: eşzamanlı iki onay aynı gönderimi iki kez işleyemez.
        conn.execute("BEGIN IMMEDIATE")
        sub = get(conn, submission_id)
        if sub["state"] == "approved" or (auto and sub["state"] != "pending"):
            raise Conflict(f"Gönderim zaten sonuçlanmış (durum: {sub['state']}).")
        body, _ = _stored_body(conn, sub)
        _apply_positions(body, _load_positions(sub["positions_json"]))
        match_id, _ = process_match(conn, body, sub["ingest_event_id"],
                                    settings.engine_version)
        conn.execute(
            "UPDATE submissions SET state = 'approved', match_id = ?, decided_at = ?,"
            " auto_approved = ? WHERE id = ?",
            (match_id, accounts.now_db(), int(auto), submission_id))
    return match_id


def reject(conn: sqlite3.Connection, submission_id: int) -> None:
    """Yalnız pending'den; `ingest_events` satırı KALIR."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        sub = get(conn, submission_id)
        if sub["state"] != "pending":
            raise Conflict(f"Yalnız bekleyen gönderim reddedilebilir (durum: {sub['state']}).")
        conn.execute("UPDATE submissions SET state = 'rejected', decided_at = ? WHERE id = ?",
                     (accounts.now_db(), submission_id))


def update_positions(conn: sqlite3.Connection, settings: Settings, submission_id: int,
                     positions: dict[str, Any]) -> sqlite3.Row:
    """Onay ÖNCESİ rol düzeltmesi (yalnız pending/rejected): mevcut düzeltmeyle
    birleştirilir, önizleme yeniden üretilir. Güncel satırı döner."""
    sub = get(conn, submission_id)
    if sub["state"] == "approved":
        raise Conflict("Onaylanmış gönderimin rolleri maç üzerinden düzeltilir.")
    body, raw = _stored_body(conn, sub)
    doc = json.loads(sub["preview_json"])
    merged = _load_positions(sub["positions_json"])
    merged.update(_resolve_position_keys(body, doc["participant_ids"], positions))
    _apply_positions(body, merged)
    preview = build_preview(conn, body, raw, settings)
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        if get(conn, submission_id)["state"] == "approved":
            raise Conflict("Onaylanmış gönderimin rolleri maç üzerinden düzeltilir.")
        conn.execute(
            "UPDATE submissions SET positions_json = ?, preview_json = ? WHERE id = ?",
            (json.dumps({str(k): v for k, v in sorted(merged.items())}),
             json.dumps(preview, ensure_ascii=False), submission_id))
    return get(conn, submission_id)


def list_by_state(conn: sqlite3.Connection, state: str,
                  limit: Optional[int] = None) -> list[sqlite3.Row]:
    """played_at azalan, eşitlikte gönderim id azalan."""
    sql = "SELECT * FROM submissions WHERE state = ? ORDER BY played_at DESC, id DESC"
    params: tuple = (state,)
    if limit is not None:
        sql += " LIMIT ?"
        params = (state, limit)
    return conn.execute(sql, params).fetchall()
