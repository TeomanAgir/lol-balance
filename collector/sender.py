"""Backend'e gönderim + outbox (at-least-once delivery) + heartbeat.

- Ağ hatası / 5xx / 429 → payload `outbox/`'a yazılır, her döngüde yeniden denenir.
- Diğer 4xx (401, 422) → yeniden denemek anlamsız; `outbox/rejected/`'a taşınır,
  insan müdahalesi gerekir (log'da detail gösterilir).
Idempotency backend'de `source_game_id` ile sağlandığından çift gönderim güvenlidir.

GÖREV 13:
- `send_or_outbox` gönderilen gövdeye üst seviye `client_id` ekler; outbox'a
  yazılan payload da kimlikli olur. `send`/`flush_outbox` gövdeye DOKUNMAZ, böylece
  GÖREV 13 öncesinden kalmış (alansız) outbox dosyaları olduğu gibi gider.
- `send_heartbeat` ayrı bir uçtur (`/api/v1/health/heartbeat`): HER hatayı yutar ve
  başarısızlıkta outbox'a YAZMAZ — outbox yalnız maç payload'ları içindir.

GÖREV 39 (hesap modu, `config.auth` dolu): istekler `Authorization: Bearer` + `X-Group`
ile atılır (`config.backend_headers`), `X-API-Key` GÖNDERİLMEZ. Anahtar modunun
davranışı (401/403 → rejected/) DEĞİŞMEZ; hesap modunda ise:
- 401 → oturum "süresi doldu" işaretlenir (`AuthState`, paylaşılan), maç outbox'ta KALIR
  (`SendOutcome.AUTH`); süresi dolmuşken ağ isteği atılmaz. Yeniden girişte token
  değişir, bir sonraki outbox turunda bekleyenler kendiliğinden gönderilir.
- 403 (bu grubun üyesi değil) → kayıt yine outbox'ta kalır; bu grubun göndericisi aynı
  oturum boyunca yeniden denemez (log'u boğmaz), yeni girişte yeniden dener.
- 429 → bugünkü gibi RETRY (outbox); kullanıcıya anlaşılır mesaj.

GÖREV 41 (admin_contract §4.1, §10) — gönderim ONAYA düşer:
- 2xx yanıtı `{match_id|null, duplicate, status: pending|approved|rejected, submission_id}`.
  `status` kullanıcıya gösterilir (log satırı + `last_status`); hiçbir yer `match_id`'nin
  dolu olmasına DAYANMAZ (onay bekleyen maçta `null`'dır).
- Hesap modunda 403'ün anlamı makine-okur `code` alanından okunur (admin_contract §4.8;
  kodsuz eski backend'de metin yedeği — ikisi de `errors.rejection_code`'da):
  * `not_participant` / `submit_banned` → KALICI ret: kayıt `rejected/`'a sebebiyle
    (`<ad>.reason.txt`) taşınır, yeniden denenmez.
  * `not_group_member` ve tanınmayan 403 → güvenli taraf: outbox'ta kalır.
- Taşınan her `rejected/` kaydının yanına sebep dosyası yazılır (anahtar modu dahil).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable

import httpx

from . import __version__
from .config import Config, backend_headers, is_account_mode
from .errors import KEY_CLOSED, PERMANENT_SUBMIT_CODES, rejection_code, response_detail
from .i18n import msg

log = logging.getLogger("collector.sender")

INGEST_PATH = "/api/v1/ingest/match"
HEARTBEAT_PATH = "/api/v1/health/heartbeat"


class SendOutcome(Enum):
    OK = "ok"
    REJECTED = "rejected"  # 4xx — tekrar denenmez
    RETRY = "retry"  # ağ hatası / 5xx / 429 — outbox'tan tekrar denenir
    #: GÖREV 39 (yalnız hesap modu): 401/403 — kayıt outbox'ta kalır, yeniden giriş beklenir
    AUTH = "auth"


def _safe_filename(source_game_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", source_game_id) + ".json"


# --- GÖREV 41: gönderim durumu ve 403 türleri ------------------------------- #

#: Backend'in döndürdüğü gönderim durumları (admin_contract §4.1).
STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
KNOWN_STATUSES = (STATUS_PENDING, STATUS_APPROVED, STATUS_REJECTED)

#: Sebep dosyasının uzantısı (`rejected/<ad>.json` yanında `<ad>.reason.txt`).
REASON_SUFFIX = ".reason.txt"

# Ret sınıflandırması TEK yerde: `errors.rejection_code` (önce `code`, yoksa metin yedeği).


def status_label(status: str | None) -> str:
    """`pending` → "onay bekliyor" (i18n). Bilinmeyen/boş durum → "gönderildi"."""
    if status in KNOWN_STATUSES:
        return msg(f"send.status.{status}")
    return msg("send.status.sent")


def describe_match(game_id: str, status: str | None) -> str:
    """Durum bandı için: `6874231955 (onay bekliyor)`; durum yoksa yalnız kimlik."""
    if status is None:
        return str(game_id)
    return msg("send.match_with_status", game=game_id, status=status_label(status))


def write_reason(json_path: Path, reason: str) -> None:
    """`rejected/<ad>.json` yanına sebep dosyası (insan için). Hata yutulur."""
    try:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        json_path.with_name(json_path.stem + REASON_SUFFIX).write_text(
            f"{stamp}\n{reason}\n", encoding="utf-8"
        )
    except OSError as exc:
        log.debug("Could not write the rejection reason: %s", exc)


class Sender:
    def __init__(self, config: Config, transport: httpx.BaseTransport | None = None):
        self._config = config
        self._account = is_account_mode(config)
        #: 403 alınan oturum kuşağı (hesap modu) — aynı kuşakta bu grup yeniden denenmez.
        self._forbidden_generation: int | None = None
        #: GÖREV 41: son başarılı gönderimin durumu (`pending`/`approved`/`rejected`; eski
        #: backend durum döndürmezse None) ve son ret/hata ayrıntısı.
        self.last_status: str | None = None
        self.last_http_status: int | None = None
        #: Son retin makine-okur kodu (`errors.rejection_code`; tanınmazsa None).
        self.last_code: str | None = None
        self.last_reason: str = ""
        #: UI CHANGES 7.c: her gönderim sonucunda `(payload, outcome)` ile çağrılır (yerel maç
        #: geçmişi; `GroupRouter` bağlar). Hatası yutulur — gönderimi asla bozmaz.
        self.on_result: Callable[[dict[str, Any], SendOutcome], None] | None = None
        self._client = httpx.Client(
            base_url=config.backend_url,
            # Anahtar modu: sabit başlık (bugünkü davranış). Hesap modu: başlıklar istek
            # başına üretilir (yeniden girişte değişen token hemen kullanılır).
            headers={} if self._account else {"X-API-Key": config.api_key},
            timeout=15.0,
            transport=transport,
        )

    # --- hesap modu (GÖREV 39) ---

    def _request_headers(self) -> dict[str, str] | None:
        return backend_headers(self._config) if self._account else None

    def _auth_blocked(self) -> bool:
        """Hesap modunda istek atılamıyorsa True (oturum düştü / bu grupta yetki yok)."""
        if not self._account:
            return False
        auth = self._config.auth
        if auth.expired:
            auth.refresh_if_expired()
            if auth.expired:
                return True
        return self._forbidden_generation == auth.generation

    def _auth_failure(self, response: httpx.Response, game_id: str) -> SendOutcome | None:
        """Hesap modunda 401/403'ü işler; diğer durumlarda None.

        401 ve "üye değil" 403'ü → kayıt outbox'ta kalır (AUTH). "Kendi maçın değil" ve
        `submit` engeli 403'ü → KALICI ret (REJECTED; çağıran rejected/'a taşır).
        """
        if not self._account:
            return None
        status = response.status_code
        if status == 401:
            self._config.auth.mark_expired()
            log.warning("Not sent (%s): sign-in required, kept in outbox", game_id)
            return SendOutcome.AUTH
        if status == 403:
            # "Kendi maçın değil" / gönderme engeli = KALICI; üye değil ya da tanınmayan
            # (kod/metin) 403 = güvenli taraf: kayıt outbox'ta kalır.
            code = self.last_code
            if code in PERMANENT_SUBMIT_CODES:
                self.last_reason = f"HTTP 403 ({code}): {response_detail(response)}"
                log.error(msg(f"send.forbidden.{code}", game=game_id))
                return SendOutcome.REJECTED
            if self._forbidden_generation != self._config.auth.generation:
                log.error(msg("account.forbidden_log", group=self._config.group_name or "?"))
            self._forbidden_generation = self._config.auth.generation
            return SendOutcome.AUTH
        return None

    def send(self, payload: dict[str, Any]) -> SendOutcome:
        game_id = payload.get("source_game_id", "?")
        self.last_status = None
        self.last_http_status = None
        self.last_reason = ""
        self.last_code = None
        if self._auth_blocked():
            return SendOutcome.AUTH
        try:
            response = self._client.post(INGEST_PATH, json=payload, headers=self._request_headers())
        except httpx.HTTPError as exc:
            log.warning("Backend unreachable (%s): %s", game_id, exc)
            self.last_reason = f"unreachable: {type(exc).__name__}"
            return SendOutcome.RETRY

        self.last_http_status = response.status_code
        if response.status_code >= 400:
            self.last_code = rejection_code(response)
        auth_outcome = self._auth_failure(response, game_id)
        if auth_outcome is not None:
            return auth_outcome
        if self._account and response.status_code == 429:
            log.warning(msg("account.rate_limited_log", seconds=response.headers.get("Retry-After", "?")))

        if 200 <= response.status_code < 300:
            self._report_sent(game_id, response)
            return SendOutcome.OK

        if 400 <= response.status_code < 500 and response.status_code != 429:
            detail = response_detail(response)
            self.last_reason = f"HTTP {response.status_code}: {detail}"
            log.error(
                "Backend rejected (%s, HTTP %s): %s",
                game_id, response.status_code, response.text[:500],
            )
            if not self._account and response.status_code == 401:
                # GÖREV 41 (admin_contract §5): anahtar kapalı/hatalı — anlaşılır mesaj.
                log.error(msg(key_rejection_key(self.last_code)))
            return SendOutcome.REJECTED

        log.warning("Backend error (%s, HTTP %s), will retry from outbox", game_id, response.status_code)
        self.last_reason = f"HTTP {response.status_code}"
        return SendOutcome.RETRY

    def _report_sent(self, game_id: str, response: httpx.Response) -> None:
        """2xx: durum (`pending`/`approved`/`rejected`) kullanıcıya gösterilir.

        `match_id` yalnız onaylanınca doludur — burada ona DAYANILMAZ."""
        duplicate = False
        status: str | None = None
        try:
            body = response.json()
            duplicate = bool(body.get("duplicate"))
            raw_status = body.get("status")
            status = str(raw_status) if raw_status in KNOWN_STATUSES else None
        except Exception:  # noqa: BLE001 — gövde okunamasa da gönderim başarılıdır
            pass
        self.last_status = status
        if status is None:
            log.info("Sent: %s%s", game_id, " (duplicate)" if duplicate else "")
            return
        key = "send.result_duplicate" if duplicate else "send.result"
        log.info(msg(key, game=game_id, status=status_label(status)))

    def with_client_id(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Gövdenin kimlikli bir KOPYASI (çağıranın dict'i değişmez).

        Kimlik boşsa alan hiç eklenmez — backend için opsiyonel bir alandır.
        """
        client_id = self._config.client_id
        if not client_id:
            return payload
        return {**payload, "client_id": client_id}

    def send_or_outbox(self, payload: dict[str, Any]) -> SendOutcome:
        payload = self.with_client_id(payload)
        outcome = self.send(payload)
        if outcome in (SendOutcome.RETRY, SendOutcome.AUTH):
            self._write(self._config.outbox_dir, payload)
        elif outcome is SendOutcome.REJECTED:
            path = self._write(self._config.outbox_dir / "rejected", payload)
            write_reason(path, self.last_reason)
        self.notify_result(payload, outcome)
        return outcome

    def notify_result(self, payload: dict[str, Any], outcome: SendOutcome) -> None:
        if self.on_result is None:
            return
        try:
            self.on_result(payload, outcome)
        except Exception:  # noqa: BLE001 — geçmiş kaydı gönderimi asla bozmaz
            log.debug("on_result callback failed (ignored)", exc_info=True)

    def flush_outbox(self) -> None:
        """Outbox'taki her dosyayı dener: 2xx → sil, 4xx → rejected/'a taşı,
        backend hâlâ erişilemiyorsa kalanları sonraki tura bırak."""
        outbox = self._config.outbox_dir
        if not outbox.is_dir():
            return
        if self._auth_blocked():
            return  # hesap modu: oturum düştü/yetki yok — kayıtlar yerinde bekler
        for path in sorted(outbox.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                log.error("Could not read outbox file, skipping: %s (%s)", path.name, exc)
                continue
            outcome = self.send(payload)
            if outcome is SendOutcome.OK:
                path.unlink(missing_ok=True)
            elif outcome is SendOutcome.REJECTED:
                move_to_rejected(path, self.last_reason)
            if outcome in (SendOutcome.OK, SendOutcome.REJECTED):
                self.notify_result(payload, outcome)  # bekleyen kaydın geçmişteki durumu güncellenir
            else:
                break  # backend erişilemez (ya da oturum düştü); kalanları şimdi denemenin anlamı yok

    # --- heartbeat (GÖREV 13, api_contract §6) ---

    def outbox_pending_count(self) -> int:
        """Bekleyen (henüz gönderilememiş) outbox dosyası sayısı.

        `rejected/` alt dizini sayılmaz: onlar tekrar denenmez, insan işidir.
        """
        try:
            return sum(1 for path in self._config.outbox_dir.glob("*.json") if path.is_file())
        except OSError as exc:
            log.debug("Could not count outbox files: %s", exc)
            return 0

    def send_heartbeat(self, reason: str = "") -> bool:
        """`POST /health/heartbeat`. HER hata yutulur — canlı modu/backfill'i asla durdurmaz.

        Başarısızlıkta outbox'a yazılmaz; bir sonraki heartbeat zaten güncel
        durumu taşır (last_seen sunucuda atanır, gecikmiş bir kopyanın değeri yok).
        """
        client_id = self._config.client_id
        if not client_id:
            log.debug("Heartbeat skipped: no client_id")
            return False
        if self._auth_blocked():
            log.debug("Heartbeat skipped: not signed in")
            return False
        try:
            body = {
                "client_id": client_id,
                "version": __version__,
                "outbox_pending": self.outbox_pending_count(),
            }
            response = self._client.post(HEARTBEAT_PATH, json=body, headers=self._request_headers())
            if 200 <= response.status_code < 300:
                log.debug("Heartbeat sent (%s): %s", reason or "-", body)
                return True
            if self._account and response.status_code == 401:
                self._config.auth.mark_expired()
            log.warning(
                "Heartbeat rejected (%s, HTTP %s): %s",
                reason or "-", response.status_code, response.text[:200],
            )
        except Exception as exc:  # noqa: BLE001 — heartbeat asla akışı bozmaz
            log.warning("Heartbeat could not be sent (%s): %s", reason or "-", exc)
        return False

    def _write(self, directory, payload: dict[str, Any]) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / _safe_filename(str(payload.get("source_game_id", "unknown")))
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("Payload written to disk: %s", path)
        return path

    def close(self) -> None:
        self._client.close()


def move_to_rejected(path: Path, reason: str) -> Path:
    """Outbox kaydını kendi dizinindeki `rejected/`'a taşır (+ sebep dosyası)."""
    rejected_dir = path.parent / "rejected"
    rejected_dir.mkdir(parents=True, exist_ok=True)
    target = rejected_dir / path.name
    path.replace(target)
    write_reason(target, reason)
    return target


def key_rejection_key(code: str | None) -> str:
    """Anahtarla 401'in i18n anahtarı (`code` = `errors.rejection_code`): grupta anahtar
    KAPALI mı (`key_closed`), yoksa anahtar mı hatalı (diğer her şey)?"""
    return "key.closed" if code == KEY_CLOSED else "key.invalid"
