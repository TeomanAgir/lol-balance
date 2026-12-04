"""Hesap oturumu dependency'leri (auth_contract §3, GÖREV 39).

Oturum iki yoldan gelir:
  - web: `lb_session` çerezi (HttpOnly; Secure; SameSite=Lax; Path=/), 30 gün
  - cihaz (collector): `Authorization: Bearer <token>`, 180 gün
İkisi de kullanıldıkça uzar. Çerez yalnız `web`, Bearer yalnız `device`
oturumunu kabul eder. Authorization: Bearer varsa çereze BAKILMAZ.

Çerezle doğrulanan ve GET olmayan her istek `X-Requested-With: lol-balance`
taşımalıdır; yoksa 403 (istek sahteciliği koruması).

Sonraki dilim (grup çözümleme, §4) oturum için `require_session` /
`optional_session` dependency'lerini kullanır; `AuthSession` hesabı taşır.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterator, Optional

from fastapi import Depends, HTTPException, Request, Response

from . import errors
from .config import Settings, get_settings
from .db import CONTROL_MIGRATIONS_DIR, connect, run_migrations
from .errors import CodedHTTPException
from .services import accounts
from .services.mailer import Mailer, SmtpMailer

if TYPE_CHECKING:
    from .deps import AttemptOutcome

logger = logging.getLogger(__name__)

COOKIE_NAME = "lb_session"
XRW_HEADER = "X-Requested-With"
XRW_VALUE = "lol-balance"


@dataclass(frozen=True)
class AuthSession:
    session_id: int
    account_id: int
    kind: str           # 'web' | 'device'
    is_sysadmin: bool
    via_cookie: bool
    # Hesabın bağlı puuid'leri (üyelik denetimi, auth_contract §1/§4).
    puuids: tuple[str, ...] = ()


_control_ready: set[str] = set()
_control_lock = threading.Lock()


def ensure_control_db(path: str) -> None:
    """control.db migration'larını (yoksa dosyayı oluşturarak) süreç başına BİR
    kez uygular. Açılışta dosya VARSA main.py çağırır; yoksa dosya ilk hesap
    isteğinde (ya da create-sysadmin ile) oluşur — hesap özelliği hiç
    kullanılmayan kurulumda veri dizininde fazladan dosya belirmez (GÖREV 35
    testlerinin "dizinde yalnız grup dosyaları" beklentisi; rapor edildi)."""
    # Dosya süreç çalışırken silinirse (yalnız hesaplar kaybolur, §0) bir
    # sonraki istekte şema yeniden kurulur.
    if path in _control_ready and os.path.exists(path):
        return
    with _control_lock:
        if path not in _control_ready or not os.path.exists(path):
            run_migrations(path, CONTROL_MIGRATIONS_DIR)
            _control_ready.add(path)


# ── Kayıt temizliği (auth_contract §3, GÖREV 40 dilim 2) ──────────────────
# Açılışta (control.db varsa) ve sonra süreç içinde EN FAZLA bu aralıkla bir
# kez, control.db'ye erişen isteğin içinde fırsatçı olarak koşar — ayrı
# zamanlayıcı/iş parçacığı yok. Çağrı anında okunur (testler monkeypatch'ler).
CLEANUP_INTERVAL_S = 24 * 60 * 60
_cleanup_last: dict[str, float] = {}
_cleanup_lock = threading.Lock()


def maybe_cleanup(path: str, *, force: bool = False) -> None:
    """Süresi geçmiş oturum/sıfırlama kayıtlarını siler (günde en fazla bir
    kez). Hata HİÇBİR isteği bozmaz: yutulur + uyarı log'u (yalnız hata sınıfı;
    log'a kimlik bilgisi yazılmaz). Başarısız deneme de aralığı tüketir —
    kilitli DB'de her istekte yeniden denenmesin."""
    now = time.monotonic()
    with _cleanup_lock:
        last = _cleanup_last.get(path)
        if not force and last is not None and now - last < CLEANUP_INTERVAL_S:
            return
        _cleanup_last[path] = now
    try:
        conn = connect(path)
        try:
            sessions, resets = accounts.purge_old_records(conn)
        finally:
            conn.close()
        if sessions or resets:
            logger.info("Account record cleanup: %d sessions, %d password resets removed",
                        sessions, resets)
    except Exception as exc:  # noqa: BLE001 — temizlik isteği bozmaz
        logger.warning("Account record cleanup failed: %s", type(exc).__name__)


def get_control_db(settings: Settings = Depends(get_settings)) -> Iterator[sqlite3.Connection]:
    """control.db bağlantısı (auth_contract §2). Grup DB'leri buradan AÇILMAZ."""
    ensure_control_db(settings.control_db_path)
    maybe_cleanup(settings.control_db_path)
    conn = connect(settings.control_db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_mailer(settings: Settings = Depends(get_settings)) -> Optional[Mailer]:
    """SMTP yapılandırılmamışsa None (auth_contract §9). Testler bu dependency'yi
    `app.dependency_overrides` ile sahte göndericiyle değiştirir."""
    if settings.mail is None:
        return None
    return SmtpMailer(settings.mail)


# ── Çerez yardımcıları ─────────────────────────────────────────────────────

def set_session_cookie(response: Response, token: str,
                       created_at: Optional[str] = None) -> None:
    """Web oturum çerezi. `created_at` (var olan oturum) verilirse Max-Age
    kalan mutlak ömrü AŞMAZ (auth_contract §3); yeni oturumda 30 gün."""
    response.set_cookie(
        COOKIE_NAME, token,
        max_age=accounts.web_cookie_max_age(created_at),
        httponly=True, secure=True, samesite="lax", path="/",
    )


def clear_session_cookie(response: Response) -> None:
    """Önceden eklenmiş Set-Cookie'leri (ör. kayan süre yenilemesi) atar ve
    çerezi siler — aynı yanıtta çelişen iki Set-Cookie kalmasın."""
    if "set-cookie" in response.headers:
        del response.headers["set-cookie"]
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, httponly=True,
                           samesite="lax")


# ── Cihaz oturumunun kapsamı (auth_contract §3, 2026-12-05) ──────────────
# Cihaz (Bearer) oturumu YALNIZ bu (metot, rota şablonu) çiftlerinde geçerlidir;
# diğer her uçta 403 `device_scope` — varsayılan-ret: listeye yazılmamış uç
# (bugün var olan ya da ileride eklenecek) cihaz oturumuna kapalıdır. Şablon
# `/api/v1` öneki OLMADAN yazılır (deps.API_KEY_ROUTES ile aynı kalıp).
# Denetimin TEK noktası `optional_session`dır; oturumu hiç çözmeyen uçlar için
# uygulama seviyesindeki `device_scope_guard` aynı yolu çağırır (main.py).
API_PREFIX = "/api/v1"
DEVICE_SCOPE_ROUTES = frozenset({
    ("POST", "/ingest/match"),
    ("POST", "/health/heartbeat"),
    ("GET", "/players"),
    ("GET", "/auth/me"),
    ("GET", "/auth/sessions"),
    ("DELETE", "/auth/sessions/{session_id}"),
})
DEVICE_SCOPE_DETAIL = ("Cihaz (collector) oturumu bu uçta geçerli değil; "
                       "bu işlem için web arayüzünden giriş yapın.")

# İstek içinde çözülmüş oturumun saklandığı scope anahtarı: oturum bir istekte
# BİR kez çözülür (guard + dependency önbelleği aynı sonucu paylaşır).
_SCOPE_KEY = "lol_balance.auth_session"
_UNSET = object()


def route_template(request: Request) -> Optional[str]:
    """Eşleşen rotanın şablonu, `/api/v1` öneki atılmış; rota yoksa None."""
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if not isinstance(path, str):
        return None
    if path.startswith(API_PREFIX + "/"):
        path = path[len(API_PREFIX):]
    return path


def device_scope_allows(request: Request) -> bool:
    path = route_template(request)
    return path is not None and (request.method, path) in DEVICE_SCOPE_ROUTES


def device_scope_error() -> CodedHTTPException:
    return CodedHTTPException(403, DEVICE_SCOPE_DETAIL, errors.DEVICE_SCOPE)


def _bearer_token(request: Request) -> Optional[str]:
    header = request.headers.get("authorization")
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    value = value.strip()
    return value or None


def has_bearer(request: Request) -> bool:
    """İstek `Authorization: Bearer <değer>` taşıyor mu (cihaz oturumu yolu)."""
    return _bearer_token(request) is not None


# ── Oturum çözümü ──────────────────────────────────────────────────────────

def optional_session(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> Optional[AuthSession]:
    """Geçerli oturum varsa AuthSession, yoksa None.

    Geçersiz/süresi dolmuş/iptal edilmiş token = oturum yok. Çerezle doğrulanan
    GET dışı istekte X-Requested-With yoksa 403. Geçerli oturumun süresi uzatılır
    (web: çerez de yeniden yazılır). Kimlik bilgisi taşımayan istek control.db'yi
    HİÇ açmaz (collector'ın X-API-Key istekleri dosya oluşturmaz).

    Cihaz oturumunun kapsamı (auth_contract §3): geçerli cihaz oturumu,
    eşleşen uç `DEVICE_SCOPE_ROUTES`'ta değilse 403 `device_scope` alır — rol,
    üyelik ve gövde doğrulamasından önce. Geçersiz token kapsam denetimine
    ulaşmaz (oturum yok → uçların bugünkü 401'i). Sonuç istek başına bir kez
    hesaplanır ve scope'ta saklanır.
    """
    cached = request.scope.get(_SCOPE_KEY, _UNSET)
    if cached is not _UNSET:
        return cached
    session = _resolve_session(request, response, settings)
    if session is not None and session.kind == "device" and not device_scope_allows(request):
        raise device_scope_error()
    request.scope[_SCOPE_KEY] = session
    return session


def device_scope_guard(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings),
) -> None:
    """Uygulama seviyesinde HER uca bağlanan dependency (main.py): Bearer
    taşıyan istekte oturumu `optional_session` ile çözer, böylece oturumu hiç
    çözmeyen uçlar da (ör. `POST /auth/login`) cihaz kapsamına girer. Bearer
    taşımayan istekte hiçbir şey yapmaz (çerez/anahtar yolu değişmez)."""
    if has_bearer(request):
        optional_session(request, response, settings)


def _resolve_session(request: Request, response: Response,
                     settings: Settings) -> Optional[AuthSession]:
    bearer = _bearer_token(request)
    if bearer is not None:
        token, kind, via_cookie = bearer, "device", False
    else:
        cookie = request.cookies.get(COOKIE_NAME)
        if not cookie:
            return None
        token, kind, via_cookie = cookie, "web", True
    path = settings.control_db_path
    if not os.path.exists(path):
        return None  # hesap DB'si yok → hiçbir token geçerli olamaz
    ensure_control_db(path)
    maybe_cleanup(path)
    conn = connect(path)
    try:
        row = accounts.find_session(conn, token, kind)
        if row is None:
            return None
        if (via_cookie and request.method != "GET"
                and request.headers.get(XRW_HEADER) != XRW_VALUE):
            raise HTTPException(
                status_code=403,
                detail="İstek doğrulanamadı: X-Requested-With başlığı eksik veya hatalı.",
            )
        try:
            accounts.touch_session(conn, row["session_id"], kind, row["last_seen_at"],
                                   row["created_at"])
        except sqlite3.OperationalError as exc:
            # GÖREV 40: "son görülme" yazımı (ör. database is locked) isteği
            # BOZMAZ — oturum geçerlidir, kayan süre bir sonraki istekte
            # uzar. Log'a token/özet/e-posta YAZILMAZ; yalnız hata sınıfı.
            logger.warning("Session last-seen update skipped (session_id=%s): %s",
                           row["session_id"], type(exc).__name__)
        puuids = tuple(accounts.linked_puuids(conn, row["account_id"]))
    finally:
        conn.close()
    if via_cookie:
        set_session_cookie(response, token, row["created_at"])
    return AuthSession(
        session_id=row["session_id"],
        account_id=row["account_id"],
        kind=kind,
        is_sysadmin=bool(row["is_sysadmin"]),
        via_cookie=via_cookie,
        puuids=puuids,
    )


def require_session(
    session: Optional[AuthSession] = Depends(optional_session),
) -> AuthSession:
    """Oturum zorunlu uçlar: yoksa 401."""
    if session is None:
        raise HTTPException(status_code=401, detail="Oturum gerekli; lütfen giriş yapın.")
    return session


def require_sysadmin(session: AuthSession = Depends(require_session)) -> AuthSession:
    """`/sys/*` (auth_contract §5.2): yalnız is_sysadmin, aksi 403."""
    if not session.is_sysadmin:
        raise HTTPException(status_code=403, detail="Bu işlem sistem yöneticisine özeldir.")
    return session


# ── Hız sınırı (auth_contract §3) ──────────────────────────────────────────

@contextmanager
def auth_attempt(request: Request) -> Iterator["AttemptOutcome"]:
    """Hesap uçlarının hız sınırlı kimlik sınaması (admin sayacından AYRI sayaç).

        with auth_attempt(request) as attempt:
            ...
            if not ok:
                attempt.fail()          # sayaca yazılır + ~250 ms gecikme
                raise HTTPException(...)

    Pencere doluysa (başarısız + SÜREN denemeler ≥ limit) 429 + Retry-After;
    kimlik bilgisi HİÇ sınanmaz. Kontrol + yer ayırma atomiktir; ayırma her
    çıkış yolunda (HTTPException, 503 "sunucu yoğun", beklenmeyen hata)
    bırakılır. Başarı ya da `fail()` çağrılmadan biten deneme hak TÜKETMEZ ve
    sayacı SIFIRLAMAZ (GÖREV 40)."""
    from . import deps  # döngüsel içe aktarmayı önlemek için yerel (deps → auth_deps)

    with deps.limited_attempt(
        deps.auth_limiter, deps._client_ip(request),
        delay_s=lambda: deps.AUTH_FAIL_DELAY_S,
        detail=lambda s: f"Çok fazla başarısız deneme; {s} saniye sonra tekrar deneyin.",
    ) as attempt:
        yield attempt
