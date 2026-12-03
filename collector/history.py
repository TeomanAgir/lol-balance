"""Yerel maç geçmişi (UI CHANGES madde 7.c) — pencerenin "Son maçlar" / "Maçlar" kaynağı.

Exe'nin yanındaki `history.json` (`config.history_path`, varsayılan `app_dir()/history.json`)
gönderilen (yönlendirmeyle ATLANMAYAN) her maçın KÜÇÜK bir özetini tutar:

    {"version": 1, "entries": [
      {"game_id": "6874231955", "played_at": "2026-12-03T19:58:00Z", "duration_s": 2052,
       "group": "main", "group_label": "Panthers Arena", "result": "win",
       "status": "pending", "recorded_at": "2026-12-03T20:33:10Z"}, ...]}

Kurallar (bilinçli sınırlar):
- İçinde KİMLİK BİLGİSİ YOKTUR: token, e-posta, puuid, Riot ID, oyuncu adı yazılmaz. Sonuç
  (`win`/`loss`) hesabın bağlı puuid'lerinden HESAPLANIR, puuid'in kendisi saklanmaz.
- En çok `MAX_ENTRIES` (50) kayıt; en yeni oynananlar kalır. Aynı maç + aynı grup tek
  kayıttır: sonraki gönderim (outbox'tan, yeniden tarama) durumu GÜNCELLER.
- Yazım atomiktir (`.tmp` + `replace`); bozuk/okunamayan dosya SESSİZCE yok sayılır
  (boş geçmiş). Geçmiş yazılamasa da gönderim akışı ASLA bozulmaz.
- `status`, gönderim ANINDAKİ durumdur (`pending`/`approved`/`rejected` backend'den; `sent`
  durumsuz eski backend; `refused` kalıcı ret; `failed` outbox'ta bekliyor). Onay durumu
  sonradan sunucudan TAZELENMEZ (bu modülün kapsamı dışı).
- Yazan taraf `groups.GroupRouter`'dır (canlı, yetişme, tarama, ilk kurulum, outbox; pencere
  ve CLI aynı yoldan geçer). Pencere `revision()` değiştikçe listeyi yeniden çizer.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

log = logging.getLogger("collector.history")

HISTORY_FILE_NAME = "history.json"
HISTORY_FILE_VERSION = 1
MAX_ENTRIES = 50

RESULT_WIN = "win"
RESULT_LOSS = "loss"

#: Gönderim durumları (ilk üçü backend'in `status`'u, admin_contract §4.1).
STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_SENT = "sent"
STATUS_REFUSED = "refused"
STATUS_FAILED = "failed"
STATUSES = (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED, STATUS_SENT, STATUS_REFUSED,
            STATUS_FAILED)

#: Dosyaya yazılan alanlar (başka hiçbir şey yazılmaz — kimlik bilgisi sızmaz).
FIELDS = ("game_id", "played_at", "duration_s", "group", "group_label", "result", "status",
          "recorded_at")

_lock = threading.Lock()
_revision = 0


@dataclass
class HistoryEntry:
    game_id: str
    played_at: str
    duration_s: int
    group: str
    group_label: str
    result: Optional[str]
    status: str
    recorded_at: str = ""

    @property
    def key(self) -> tuple[str, str]:
        return (self.game_id, self.group)

    def to_dict(self) -> dict[str, Any]:
        return {name: value for name, value in asdict(self).items() if name in FIELDS}

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["HistoryEntry"]:
        """Geçersiz kayıt → None (dosyanın geri kalanı yine okunur)."""
        if not isinstance(raw, dict):
            return None
        game_id = str(raw.get("game_id") or "").strip()
        status = raw.get("status")
        if not game_id or status not in STATUSES:
            return None
        try:
            duration = max(0, int(raw.get("duration_s") or 0))
        except (TypeError, ValueError):
            duration = 0
        result = raw.get("result")
        return cls(
            game_id=game_id,
            played_at=str(raw.get("played_at") or ""),
            duration_s=duration,
            group=str(raw.get("group") or ""),
            group_label=str(raw.get("group_label") or raw.get("group") or ""),
            result=result if result in (RESULT_WIN, RESULT_LOSS) else None,
            status=str(status),
            recorded_at=str(raw.get("recorded_at") or ""),
        )


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def revision() -> int:
    """Bu süreçte yapılan yazım sayısı (pencere yeniden çizimi için ucuz değişim işareti)."""
    return _revision


# --------------------------------------------------------------------------- #
# Saf parçalar
# --------------------------------------------------------------------------- #


def match_result(payload: dict[str, Any], linked_puuids: Iterable[str]) -> Optional[str]:
    """Hesabın (bağlı puuid'lerinden biri) maçtaysa `win`/`loss`; değilse None."""
    linked = {str(p) for p in linked_puuids or () if p}
    if not linked:
        return None
    winner = payload.get("winner_team")
    for participant in payload.get("participants") or []:
        if isinstance(participant, dict) and participant.get("puuid") in linked:
            return RESULT_WIN if participant.get("team") == winner else RESULT_LOSS
    return None


def outcome_status(outcome_value: str, backend_status: Optional[str]) -> str:
    """`SendOutcome.value` + backend durumu → geçmiş durumu."""
    if outcome_value == "ok":
        if backend_status in (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED):
            return backend_status
        return STATUS_SENT
    if outcome_value == "rejected":
        return STATUS_REFUSED
    return STATUS_FAILED  # retry / auth: kayıt outbox'ta bekliyor


def entry_from_payload(
    payload: dict[str, Any],
    *,
    group: str,
    group_label: str,
    status: str,
    linked_puuids: Iterable[str] = (),
) -> HistoryEntry:
    try:
        duration = max(0, int(payload.get("duration_s") or 0))
    except (TypeError, ValueError):
        duration = 0
    return HistoryEntry(
        game_id=str(payload.get("source_game_id") or "?"),
        played_at=str(payload.get("played_at") or ""),
        duration_s=duration,
        group=group,
        group_label=group_label or group,
        result=match_result(payload, linked_puuids),
        status=status,
        recorded_at=_now_iso(),
    )


def merge(entries: list[HistoryEntry], entry: HistoryEntry,
          limit: int = MAX_ENTRIES) -> list[HistoryEntry]:
    """Aynı maç+grup kaydını günceller (yoksa ekler); en yeni oynanan önde, en çok `limit`."""
    merged = [e for e in entries if e.key != entry.key]
    old = next((e for e in entries if e.key == entry.key), None)
    if old is not None and entry.result is None:
        entry.result = old.result  # sonradan (puuid bilinmeden) gelen gönderim sonucu silmez
    merged.append(entry)
    merged.sort(key=lambda e: (e.played_at, e.recorded_at), reverse=True)
    return merged[: max(0, limit)]


# --------------------------------------------------------------------------- #
# Dosya
# --------------------------------------------------------------------------- #


def load(path: Path) -> list[HistoryEntry]:
    """Kayıtlar (en yeni önde). Dosya yok/bozuk → boş liste, hata fırlatılmaz."""
    try:
        if not path.is_file():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 — bozuk dosya sessizce yok sayılır
        log.debug("Ignoring an unreadable history file: %s", type(exc).__name__)
        return []
    raw_entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(raw_entries, list):
        return []
    entries = [e for e in (HistoryEntry.from_dict(raw) for raw in raw_entries) if e is not None]
    entries.sort(key=lambda e: (e.played_at, e.recorded_at), reverse=True)
    return entries[:MAX_ENTRIES]


def save(path: Path, entries: list[HistoryEntry]) -> None:
    """Atomik yazım (`.tmp` + `replace`)."""
    body = {"version": HISTORY_FILE_VERSION, "entries": [e.to_dict() for e in entries]}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def record(path: Optional[Path], entry: HistoryEntry) -> bool:
    """Kaydı ekler/günceller. HER hata yutulur (gönderim akışı bozulmaz); yazıldıysa True."""
    global _revision
    if path is None:
        return False
    try:
        with _lock:
            save(path, merge(load(path), entry))
            _revision += 1
        return True
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not write the match history: %s", type(exc).__name__)
        return False
