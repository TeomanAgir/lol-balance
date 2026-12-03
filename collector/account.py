"""Hesapla giriş (GÖREV 39 — docs/auth_contract.md §3, §4, §8).

Collector'ı kullanmak için hesaba giriş yapılır: e-posta + şifre + cihaz etiketi →
`POST /auth/device-login` → cihaz token'ı. Gruplar `GET /auth/me`'den gelir; `groups.json`
ya da elle anahtar gerekmez. İstekler `Authorization: Bearer` + `X-Group` ile atılır
(başlıkların tek tanımı: `config.backend_headers`).

Güvenlik kuralları (bilinçli sınırlar):

- **Şifre SAKLANMAZ ve log'a yazılmaz.** Yalnız `device_login` çağrısının gövdesinde yaşar.
- **Token log'a yazılmaz**, `repr`'de görünmez; exe yanındaki `account.dat` dosyasında
  Windows DPAPI (CryptProtectData, kullanıcıya bağlı) ile ŞİFRELİ durur. Şifreleme
  katmanı (`Protector`) enjekte edilebilir — testler platformdan bağımsız sahte bir
  katmanla koşar. Şifreleme yoksa (Windows dışı) dosya YAZILMAZ: düz metne düşülmez.
- Çıkış: sunucudaki bu cihaz oturumu iptal edilmeye ÇALIŞILIR (hata yutulur), yerel dosya
  her durumda silinir.

401 davranışı: `AuthState` bütün gönderici kopyalarınca paylaşılır. 401 alındığında oturum
"süresi dolmuş" işaretlenir; maçlar outbox'ta KALIR, istek atılmaz. Yeniden giriş yeni
token'ı aynı nesneye yazar (ya da dosyaya — `refresh_if_expired` dosyayı yeniden okur);
bir sonraki outbox turunda bekleyen kayıtlar kendiliğinden gönderilir.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Protocol

import httpx

from .config import app_dir
from .errors import ACCOUNT_SUSPENDED, rejection_code
from .i18n import msg

log = logging.getLogger("collector.account")

ACCOUNT_FILE_NAME = "account.dat"
#: Dosya başlığı: "bu bir DPAPI kabıdır" (düz JSON ile karışmasın; sürüm taşır).
FILE_MAGIC = b"LBACCT1\n"
#: DPAPI ek entropisi — başka bir uygulamanın aynı kullanıcı adına kabı açmasını zorlaştırır.
DPAPI_ENTROPY = b"lol-balance-collector/account"

DEVICE_LOGIN_PATH = "/api/v1/auth/device-login"
ME_PATH = "/api/v1/auth/me"
SESSIONS_PATH = "/api/v1/auth/sessions"

#: Contract §4: ana grup `main`, ek gruplar küçük harfli ad. Klasör adı olarak da güvenli olmalı.
_GROUP_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
#: Süresi dolmuş oturumda dosyanın yeniden okunma aralığı (sn) — başka süreçte giriş yapılmış olabilir.
REFRESH_INTERVAL_S = 10.0
LABEL_MAX_LEN = 64


def store_path() -> Path:
    """Token dosyası: exe'nin yanı (kaynakta paket dizini) — `.env` ile aynı kök."""
    return app_dir() / ACCOUNT_FILE_NAME


# --------------------------------------------------------------------------- #
# Şifreleme katmanı (DPAPI)
# --------------------------------------------------------------------------- #


class ProtectorUnavailable(RuntimeError):
    """Bu platformda güvenli saklama yok (DPAPI Windows'a özgüdür)."""


class Protector(Protocol):
    def protect(self, data: bytes) -> bytes: ...

    def unprotect(self, data: bytes) -> bytes: ...


class DpapiProtector:
    """Windows DPAPI (CryptProtectData/CryptUnprotectData) — stdlib `ctypes`, ek paket YOK.

    Kap yalnız aynı Windows kullanıcısıyla (aynı makinede) açılır; dosya başka bir PC'ye
    kopyalanırsa işe yaramaz.
    """

    CRYPTPROTECT_UI_FORBIDDEN = 0x01

    def __init__(self) -> None:
        if not sys.platform.startswith("win"):
            raise ProtectorUnavailable("DPAPI is only available on Windows")
        import ctypes
        from ctypes import wintypes

        class DataBlob(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        self._ctypes = ctypes
        self._blob = DataBlob
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        blob_p = ctypes.POINTER(DataBlob)
        self._protect = crypt32.CryptProtectData
        self._protect.argtypes = [
            blob_p, wintypes.LPCWSTR, blob_p, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, blob_p,
        ]
        self._protect.restype = wintypes.BOOL
        self._unprotect = crypt32.CryptUnprotectData
        self._unprotect.argtypes = [
            blob_p, ctypes.c_void_p, blob_p, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.DWORD, blob_p,
        ]
        self._unprotect.restype = wintypes.BOOL
        self._local_free = kernel32.LocalFree
        self._local_free.argtypes = [ctypes.c_void_p]
        self._local_free.restype = ctypes.c_void_p

    def _in_blob(self, data: bytes) -> tuple[Any, Any]:
        ctypes = self._ctypes
        buffer = ctypes.create_string_buffer(data, len(data))
        blob = self._blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
        return blob, buffer  # buffer referansı çağrı bitene kadar yaşamalı

    def _call(self, func: Any, data: bytes, description: Optional[str]) -> bytes:
        ctypes = self._ctypes
        data_in, keep1 = self._in_blob(data)
        entropy, keep2 = self._in_blob(DPAPI_ENTROPY)
        out = self._blob()
        ok = func(
            ctypes.byref(data_in), description, ctypes.byref(entropy), None, None,
            self.CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out),
        )
        del keep1, keep2
        if not ok:
            raise OSError(ctypes.get_last_error(), "DPAPI call failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            self._local_free(out.pbData)

    def protect(self, data: bytes) -> bytes:
        return self._call(self._protect, data, "LoL Balance Collector")

    def unprotect(self, data: bytes) -> bytes:
        return self._call(self._unprotect, data, None)


class UnavailableProtector:
    """Windows dışı: yazma da okuma da reddedilir (düz metne ASLA düşülmez)."""

    def protect(self, data: bytes) -> bytes:
        raise ProtectorUnavailable("secure token storage is not available on this platform")

    def unprotect(self, data: bytes) -> bytes:
        raise ProtectorUnavailable("secure token storage is not available on this platform")


def default_protector() -> Protector:
    try:
        return DpapiProtector()
    except Exception as exc:  # noqa: BLE001 — platform/ctypes hatası → güvenli ret
        log.debug("DPAPI unavailable: %s", exc)
        return UnavailableProtector()


# --------------------------------------------------------------------------- #
# Hesap bilgisi (`GET /auth/me`)
# --------------------------------------------------------------------------- #


@dataclass
class AccountGroup:
    """Hesabın bir grubu. Aynı grupta iki puuid varsa adlar birleşir (contract §5.1)."""

    name: str
    label: str
    players: list[str] = field(default_factory=list)
    #: GÖREV 41 (admin_contract §3): hesap bu grubun admini mi? (gönderimleri kendiliğinden onaylanır)
    is_admin: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "players": list(self.players),
                "is_admin": self.is_admin}


@dataclass
class AccountInfo:
    email: str
    is_sysadmin: bool = False
    profile_id: Optional[int] = None
    groups: list[AccountGroup] = field(default_factory=list)
    #: GÖREV 41: hesaba bağlı Riot hesaplarının puuid'leri (`links[]`) — "maçta olmalı" ön uyarısı.
    puuids: list[str] = field(default_factory=list)


def parse_puuids(raw_links: Any) -> list[str]:
    """`links[{puuid, riot_id}]` (auth/me) ya da düz puuid listesi (önbellek) → puuid listesi."""
    puuids: list[str] = []
    for raw in raw_links or []:
        value = raw.get("puuid") if isinstance(raw, dict) else raw
        text = str(value or "").strip()
        if text and text not in puuids:
            puuids.append(text)
    return puuids


def parse_groups(raw_groups: Any) -> list[AccountGroup]:
    """`groups` listesi → grup sırası korunarak (aynı ad birleşir) `AccountGroup` listesi.

    Geçersiz adlar (klasör/başlık olarak güvenli olmayan) atlanır ve uyarılır.
    """
    groups: list[AccountGroup] = []
    by_name: dict[str, AccountGroup] = {}
    for raw in raw_groups or []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        if not _GROUP_NAME_RE.match(name):
            log.warning("Ignoring a group with an unusable name from the account")
            continue
        label = " ".join(str(raw.get("label") or "").split()) or name
        group = by_name.get(name)
        if group is None:
            group = AccountGroup(name=name, label=label)
            by_name[name] = group
            groups.append(group)
        if raw.get("is_admin"):
            group.is_admin = True
        values = [raw.get("display_name")]  # auth/me biçimi
        if isinstance(raw.get("players"), list):  # önbellek biçimi
            values += raw["players"]
        for value in values:
            if not value:
                continue
            text = str(value).strip()
            if text and text not in group.players:
                group.players.append(text)
    return groups


def parse_me(data: Any) -> AccountInfo:
    if not isinstance(data, dict):
        raise ValueError("auth/me: unexpected response")
    profile_id = data.get("profile_id")
    return AccountInfo(
        email=str(data.get("email") or ""),
        is_sysadmin=bool(data.get("is_sysadmin")),
        profile_id=int(profile_id) if isinstance(profile_id, int) else None,
        groups=parse_groups(data.get("groups")),
        puuids=parse_puuids(data.get("links")),
    )


# --------------------------------------------------------------------------- #
# Hatalar
# --------------------------------------------------------------------------- #


class AccountError(Exception):
    """Kullanıcıya gösterilecek hata; `key` i18n anahtarıdır."""

    def __init__(self, key: str, **params: object):
        self.key = key
        self.params = params
        super().__init__(key)

    def message(self) -> str:
        return msg(self.key, **self.params)


class SessionExpired(AccountError):
    """401: token geçersiz/iptal/süresi dolmuş → yeniden giriş gerekir."""

    def __init__(self) -> None:
        super().__init__("account.error.session_expired")


def _has_code(response: httpx.Response) -> bool:
    """Yanıt makine-okur bir `code` alanı taşıyor mu (tanınsın tanınmasın)?"""
    try:
        body = response.json()
    except Exception:  # noqa: BLE001
        return False
    return isinstance(body, dict) and body.get("code") is not None


def _retry_after(response: httpx.Response) -> int:
    try:
        return max(1, int(float(response.headers.get("Retry-After", "60"))))
    except ValueError:
        return 60


# --------------------------------------------------------------------------- #
# Ağ çağrıları
# --------------------------------------------------------------------------- #


def _client(backend_url: str, transport: Optional[httpx.BaseTransport], timeout: float) -> httpx.Client:
    return httpx.Client(
        base_url=backend_url.rstrip("/"), timeout=timeout, transport=transport, follow_redirects=True
    )


def normalize_label(label: Optional[str]) -> str:
    return " ".join((label or "").split())[:LABEL_MAX_LEN]


def device_login(
    backend_url: str,
    email: str,
    password: str,
    label: str,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    timeout: float = 20.0,
) -> tuple[str, Optional[str]]:
    """`POST /auth/device-login` → `(token, expires_at)`. Hata = `AccountError`.

    Şifre yalnız istek gövdesindedir; hiçbir log satırına/istisnaya girmez.
    """
    email = (email or "").strip()
    if not email or not password:
        raise AccountError("account.error.missing_fields")
    body = {"email": email, "password": password, "label": normalize_label(label) or "collector"}
    try:
        with _client(backend_url, transport, timeout) as client:
            response = client.post(DEVICE_LOGIN_PATH, json=body)
    except httpx.HTTPError as exc:
        raise AccountError(
            "account.error.unreachable", url=backend_url, error=type(exc).__name__
        ) from None
    finally:
        body.clear()  # şifre referansı bellekte gereğinden uzun kalmasın
    status = response.status_code
    if 200 <= status < 300:
        try:
            data = response.json()
            token = str(data["token"])
        except (ValueError, KeyError, TypeError):
            raise AccountError("account.error.unexpected", status=status)
        if not token:
            raise AccountError("account.error.unexpected", status=status)
        expires = data.get("expires_at")
        return token, str(expires) if expires else None
    if status == 429:
        raise AccountError("account.error.rate_limited", seconds=_retry_after(response))
    if status == 403:
        # GÖREV 41 (admin_contract §6, §4.8): şifre doğru ama hesap askıya alınmış. Kodsuz
        # eski yanıtta girişin tek 403'ü budur; başka bir KOD gelirse beklenmeyen yanıttır.
        code = rejection_code(response)
        if code == ACCOUNT_SUSPENDED or (code is None and not _has_code(response)):
            raise AccountError("account.error.suspended")
        raise AccountError("account.error.unexpected", status=status)
    if status in (400, 401, 422):
        raise AccountError("account.error.bad_credentials")
    if status in (404, 405):
        raise AccountError("account.error.not_supported", url=backend_url)
    raise AccountError("account.error.unexpected", status=status)


def fetch_me(
    backend_url: str,
    token: str,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    timeout: float = 15.0,
) -> AccountInfo:
    """`GET /auth/me` (Bearer; `X-Group` İSTEMEZ). 401 → `SessionExpired`."""
    try:
        with _client(backend_url, transport, timeout) as client:
            response = client.get(ME_PATH, headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError as exc:
        raise AccountError("account.error.unreachable", url=backend_url, error=type(exc).__name__)
    status = response.status_code
    if status == 401:
        raise SessionExpired()
    if status == 429:
        raise AccountError("account.error.rate_limited", seconds=_retry_after(response))
    if not 200 <= status < 300:
        raise AccountError("account.error.unexpected", status=status)
    try:
        return parse_me(response.json())
    except ValueError:
        raise AccountError("account.error.unexpected", status=status)


def revoke_current_session(
    backend_url: str,
    token: str,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    timeout: float = 10.0,
) -> bool:
    """Çıkışta sunucudaki bu cihaz oturumunu iptal etmeyi DENER (her hata yutulur)."""
    headers = {"Authorization": f"Bearer {token}"}
    try:
        with _client(backend_url, transport, timeout) as client:
            response = client.get(SESSIONS_PATH, headers=headers)
            if not 200 <= response.status_code < 300:
                return False
            current = next(
                (s for s in response.json() or [] if isinstance(s, dict) and s.get("current")),
                None,
            )
            if current is None or current.get("id") is None:
                return False
            deleted = client.delete(f"{SESSIONS_PATH}/{int(current['id'])}", headers=headers)
            return 200 <= deleted.status_code < 300
    except Exception as exc:  # noqa: BLE001 — çıkış yerelde her durumda tamamlanır
        log.debug("Could not revoke the device session on the server: %s", type(exc).__name__)
        return False


# --------------------------------------------------------------------------- #
# Yerel kayıt (şifreli dosya)
# --------------------------------------------------------------------------- #


@dataclass
class AccountSession:
    """Diskteki hesap kaydı. `token` repr'de görünmez."""

    token: str = field(repr=False)
    email: str = ""
    backend_url: str = ""
    expires_at: Optional[str] = None
    label: str = ""
    #: Seçili grubun adı (`X-Group` değeri); yoksa ilk grup.
    selected: Optional[str] = None
    #: Son başarılı `auth/me` grupları — çevrimdışı açılışta yönlendirme bunlarla sürer.
    groups: list[AccountGroup] = field(default_factory=list)
    #: GÖREV 41: son bilinen bağlı puuid'ler (ön uyarı için; çevrimdışıda da geçerli).
    puuids: list[str] = field(default_factory=list)

    def to_json(self) -> bytes:
        body = {
            "version": 1,
            "token": self.token,
            "email": self.email,
            "backend_url": self.backend_url,
            "expires_at": self.expires_at,
            "label": self.label,
            "selected": self.selected,
            "groups": [g.to_dict() for g in self.groups],
            "puuids": list(self.puuids),
        }
        return json.dumps(body, ensure_ascii=False).encode("utf-8")

    @classmethod
    def from_json(cls, raw: bytes) -> "AccountSession":
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or not data.get("token"):
            raise ValueError("account file has no token")
        selected = data.get("selected")
        return cls(
            token=str(data["token"]),
            email=str(data.get("email") or ""),
            backend_url=str(data.get("backend_url") or ""),
            expires_at=data.get("expires_at") or None,
            label=str(data.get("label") or ""),
            selected=str(selected) if selected else None,
            groups=parse_groups(data.get("groups")),
            puuids=parse_puuids(data.get("puuids")),
        )


class AccountStore:
    """`account.dat` okuma/yazma. Okunamayan dosya akışı DURDURMAZ (= giriş yok)."""

    def __init__(self, path: Optional[Path] = None, protector: Optional[Protector] = None):
        self.path = path or store_path()
        self._protector = protector

    @property
    def protector(self) -> Protector:
        if self._protector is None:
            self._protector = default_protector()
        return self._protector

    def exists(self) -> bool:
        return self.path.is_file()

    def load(self) -> Optional[AccountSession]:
        if not self.path.is_file():
            return None
        try:
            raw = self.path.read_bytes()
            if not raw.startswith(FILE_MAGIC):
                raise ValueError("unknown account file format")
            return AccountSession.from_json(self.protector.unprotect(raw[len(FILE_MAGIC):]))
        except Exception as exc:  # noqa: BLE001 — başka kullanıcı/PC'den kopya, bozuk dosya...
            log.warning("Could not read the saved sign-in (%s); please sign in again",
                        type(exc).__name__)
            return None

    def save(self, session: AccountSession) -> Path:
        """Şifreleyip atomik yazar. Şifreleme yoksa `ProtectorUnavailable` — düz metin YOK."""
        blob = self.protector.protect(session.to_json())
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_bytes(FILE_MAGIC + blob)
        tmp.replace(self.path)
        return self.path

    def clear(self) -> bool:
        """Yerel token'ı siler. Silindiyse True."""
        removed = False
        for path in (self.path, self.path.with_name(self.path.name + ".tmp")):
            try:
                path.unlink()
                removed = removed or path == self.path
            except FileNotFoundError:
                pass
        return removed


# --------------------------------------------------------------------------- #
# Paylaşılan oturum durumu
# --------------------------------------------------------------------------- #


class AuthState:
    """Bütün gönderici/config kopyalarının PAYLAŞTIĞI oturum (token + "süresi doldu" bayrağı).

    - `mark_expired()` 401'de çağrılır: dinleyiciler (pencere) bir kez haberdar edilir.
    - `replace_token()` yeniden girişte çağrılır; `generation` artar (403 bayrakları sıfırlanır).
    - `refresh_if_expired()` süresi dolmuşken dosyayı (en çok `REFRESH_INTERVAL_S`'de bir)
      yeniden okur: CLI'de başka bir terminalden `collector login` yapılması yeterlidir.
    """

    def __init__(
        self,
        token: str,
        *,
        store: Optional[AccountStore] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._token = token
        self._lock = threading.Lock()
        self._store = store
        self._clock = clock
        self._last_refresh = float("-inf")
        self.expired = False
        self.generation = 0
        self._listeners: list[Callable[[], None]] = []
        #: GÖREV 41: hesaba bağlı puuid'ler (bilinmiyorsa boş) — LCU'daki açık hesap bunlardan
        #: biri değilse gönderim backend'de 403 alır; pencere/CLI önceden uyarır.
        self.linked_puuids: frozenset[str] = frozenset()

    def __repr__(self) -> str:  # token ASLA görünmez
        return f"AuthState(expired={self.expired}, generation={self.generation})"

    def __deepcopy__(self, memo: dict) -> "AuthState":
        return self  # paylaşılan nesnedir; kopyalanmaz

    @property
    def token(self) -> str:
        return self._token

    def add_listener(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def mark_expired(self) -> None:
        with self._lock:
            if self.expired:
                return
            self.expired = True
        log.error(msg("account.session_expired_log"))
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:  # noqa: BLE001 — dinleyici hatası gönderimi bozmaz
                log.debug("auth listener failed", exc_info=True)

    def replace_token(self, token: str) -> None:
        with self._lock:
            self._token = token
            self.expired = False
            self.generation += 1

    def refresh_if_expired(self) -> bool:
        """Süresi dolmuşsa dosyadaki (daha yeni) token'a geçer. Geçtiyse True."""
        if not self.expired or self._store is None:
            return False
        now = self._clock()
        if now - self._last_refresh < REFRESH_INTERVAL_S:
            return False
        self._last_refresh = now
        session = self._store.load()
        if session is None or session.token == self._token:
            return False
        self.replace_token(session.token)
        log.info(msg("account.session_renewed_log"))
        return True


# --------------------------------------------------------------------------- #
# Üst seviye akışlar (CLI ve pencere ortak)
# --------------------------------------------------------------------------- #


def login(
    backend_url: str,
    email: str,
    password: str,
    label: str,
    *,
    store: AccountStore,
    previous: Optional[AccountSession] = None,
    transport: Optional[httpx.BaseTransport] = None,
) -> tuple[AccountSession, Optional[AccountInfo]]:
    """Cihaz girişi + kayıt + `auth/me`. `me` alınamazsa giriş yine geçerlidir (None döner)."""
    token, expires_at = device_login(backend_url, email, password, label, transport=transport)
    session = AccountSession(
        token=token,
        email=(email or "").strip(),
        backend_url=backend_url.rstrip("/"),
        expires_at=expires_at,
        label=normalize_label(label),
        selected=previous.selected if previous is not None else None,
        groups=list(previous.groups) if previous is not None else [],
        puuids=list(previous.puuids) if previous is not None else [],
    )
    info: Optional[AccountInfo] = None
    try:
        info = fetch_me(backend_url, token, transport=transport)
    except AccountError as exc:
        log.warning("Signed in, but the account groups could not be fetched: %s", exc.message())
    if info is not None:
        apply_info(session, info)
    store.save(session)
    log.info("Signed in as %s", session.email)
    return session, info


def apply_info(session: AccountSession, info: AccountInfo) -> None:
    """`auth/me` sonucunu kayda işler (grup önbelleği + e-posta; seçim geçersizse düşer)."""
    session.groups = list(info.groups)
    session.puuids = list(info.puuids)
    if info.email:
        session.email = info.email
    names = [g.name for g in info.groups]
    if session.selected not in names:
        session.selected = names[0] if names else None


def logout(
    store: AccountStore,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    revoke: bool = True,
) -> bool:
    """Sunucu oturumunu iptal etmeyi dener, yerel token'ı HER DURUMDA siler."""
    session = store.load()
    if revoke and session is not None and session.backend_url:
        revoke_current_session(session.backend_url, session.token, transport=transport)
    return store.clear()


def session_matches_backend(session: AccountSession, backend_url: str) -> bool:
    """Token başka bir backend için alındıysa (BACKEND_URL değişti) kullanılmaz."""
    if not session.backend_url:
        return True
    return session.backend_url.rstrip("/").casefold() == backend_url.rstrip("/").casefold()


@dataclass
class AccountContext:
    """Açılışta çözülen hesap durumu (CLI ve pencere ortak)."""

    session: AccountSession
    auth: AuthState
    #: Taze `auth/me` sonucu; alınamadıysa None (önbellekteki gruplarla devam edilir).
    info: Optional[AccountInfo] = None
    #: `auth/me` hatası (ağ yok vb.) — kullanıcıya gösterilecek metin.
    problem: Optional[str] = None


def open_account(
    session: AccountSession,
    store: AccountStore,
    backend_url: str,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    refresh: bool = True,
) -> AccountContext:
    """Kayıtlı oturumla `auth/me` (gruplar). 401 → oturum "süresi doldu" (maçlar yine
    outbox'a toplanır); ağ hatası → önbellekteki gruplar. Hiçbir durumda fırlatmaz."""
    auth = AuthState(session.token, store=store)
    auth.linked_puuids = frozenset(session.puuids)
    context = AccountContext(session=session, auth=auth)
    if not refresh:
        return context
    try:
        context.info = fetch_me(backend_url, session.token, transport=transport)
    except SessionExpired as exc:
        context.problem = exc.message()
        auth.mark_expired()
        return context
    except AccountError as exc:
        context.problem = exc.message()
        return context
    apply_info(session, context.info)
    auth.linked_puuids = frozenset(session.puuids)
    try:
        store.save(session)
    except Exception as exc:  # noqa: BLE001 — önbellek yazılamazsa da akış sürer
        log.debug("Could not update the saved account groups: %s", type(exc).__name__)
    return context


def describe_groups(groups: list[AccountGroup]) -> list[str]:
    """Gösterim satırları: `Ana grup — oyuncu: Ali, Ali2` (oyuncusu yoksa işaretli)."""
    lines = []
    for group in groups:
        players = ", ".join(group.players) if group.players else msg("account.no_player")
        line = msg("account.group_line", label=group.label, players=players)
        if group.is_admin:
            line += msg("account.group_admin_suffix")
        lines.append(line)
    return lines
