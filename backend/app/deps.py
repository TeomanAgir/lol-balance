"""Ortak FastAPI dependency'leri: grup çözümleme (oturum + X-Group; geçiş dönemi
X-API-Key), DB bağlantısı ve X-Admin-Key doğrulaması."""
from __future__ import annotations

import math
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict, deque
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

from fastapi import Depends, Header, HTTPException, Request

from .auth_deps import AuthSession, optional_session
from .config import Group, Settings, get_settings
from .db import connect
from .services import membership

# ── Admin hız sınırı (api_contract "Hız sınırı", fix-3) ──────────────────
# Amaç: `GET /admin/ping` sınırsız bir şifre oracle'ı olmasın. İki katman:
#   1) her BAŞARISIZ doğrulamada sabit gecikme (sızıntısız; anahtara/uzunluğa
#      bağlı değil, bu yüzden zamanlama bilgisi vermez),
#   2) IP başına kayan pencerede N denemeden sonra 429 + Retry-After.
# Sayaç SÜREÇ BELLEĞİNDEDİR (tek replica; kalıcılık/paylaşım contract'ta
# gerekmiyor). Sabitler modül seviyesindedir ve fonksiyon her çağrıda global'i
# okur — testler monkeypatch ile gecikmeyi/pencereyi kısaltabilsin diye.
ADMIN_FAIL_DELAY_S = 0.25
ADMIN_FAIL_WINDOW_S = 60.0
ADMIN_FAIL_LIMIT = 10

# Hesap uçlarının hız sınırı (auth_contract §3, GÖREV 39/40): giriş, cihaz
# girişi, davet önizleme ve kabulü, sıfırlama isteği, sıfırlama, şifre
# değiştirme ve hesap silme. Admin sayacıyla AYNI mekanizma (FailureLimiter),
# AYRI sayaç; farkı: başarı sayacı SIFIRLAMAZ. Modül sabitleri yine çağrı
# anında okunur.
AUTH_FAIL_DELAY_S = 0.25
AUTH_FAIL_WINDOW_S = 60.0
AUTH_FAIL_LIMIT = 10

# Sayaç başına en çok bu kadar IP kaydı tutulur (GÖREV 40): sahte/çok sayıda
# kaynak adresle belleğin büyütülmesine karşı tavan. Dolunca en eski etkinliğe
# sahip kayıtlar atılır. Çağrı anında okunur (testler küçültür).
RATE_LIMIT_MAX_KEYS = 10_000


class _Entry:
    """Bir IP'nin sayaç durumu: pencere içindeki başarısız deneme zamanları ve
    henüz sonuçlanmamış (süren) deneme sayısı."""

    __slots__ = ("hits", "pending", "last")

    def __init__(self, now: float) -> None:
        self.hits: deque[float] = deque()
        self.pending = 0
        self.last = now


class FailureLimiter:
    """IP başına kayan pencerede başarısız deneme sayacı (süreç belleğinde).

    GÖREV 40 (auth_contract §3 "Sınır EŞZAMANLI isteklerde de tutar"): deneme
    `acquire` ile pencerede YER AYIRIR (kontrol + ayırma tek kilit altında,
    atomik); sonuç `release` ile yazılır — başarısızsa ayırma kalıcı bir
    başarısızlık kaydına dönüşür, başarılıysa (ya da deneme hiç sonuçlanmadan
    bittiyse) yer geri verilir. Böylece bir IP'nin aynı anda gönderdiği N
    istekten en çok `limit` tanesi kimlik bilgisi sınamasına ulaşır.
    Doğrudan değil, `limited_attempt` bağlam yöneticisiyle kullanılır (ayırma
    istisna yollarında da bırakılır).

    Bellek sınırlıdır: boşalan kayıt silinir; toplam kayıt `RATE_LIMIT_MAX_KEYS`
    ile sınırlıdır. Pencere/limit çağrı anında okunan callable'lardır: modül
    sabitleri testlerde monkeypatch ile değiştirilebilsin diye.
    """

    def __init__(self, window_s: Callable[[], float], limit: Callable[[], int],
                 *, reset_on_success: bool = False) -> None:
        self._window_s = window_s
        self._limit = limit
        self._reset_on_success = reset_on_success
        # istemci IP'si → durum; sıra = son etkinlik (en eski başta).
        self._entries: "OrderedDict[str, _Entry]" = OrderedDict()
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    # ── kilit ALTINDA çağrılan yardımcılar ────────────────────────────────
    def _prune(self, entry: _Entry, now: float) -> None:
        """Kayan pencerenin dışına düşen denemeleri atar."""
        window = self._window_s()
        hits = entry.hits
        while hits and now - hits[0] >= window:
            hits.popleft()

    def _sweep(self, now: float) -> None:
        """Pencere geçmiş, süren denemesi olmayan EN ESKİ kayıtları siler.

        Kayıtlar son etkinlik sırasında tutulduğundan baştan taramak yeter:
        son etkinliği pencereden eski olan kaydın bütün denemeleri de eskidir.
        Amortize O(1) — her ayırmada çağrılır."""
        window = self._window_s()
        while self._entries:
            ip, entry = next(iter(self._entries.items()))
            if entry.pending or now - entry.last < window:
                break
            del self._entries[ip]

    def _evict_for_new(self) -> None:
        """Yeni kayıt için yer aç: tavan doluysa en eski etkinlikli kayıtlar
        atılır (süren denemesi olanlar mümkünse korunur)."""
        cap = max(1, RATE_LIMIT_MAX_KEYS)
        while len(self._entries) >= cap:
            victim = next((ip for ip, e in self._entries.items() if not e.pending), None)
            if victim is None:  # hepsinde süren deneme var (pratikte olmaz)
                victim = next(iter(self._entries))
            del self._entries[victim]

    def _touch(self, ip: str, entry: _Entry, now: float) -> None:
        entry.last = now
        self._entries.move_to_end(ip)

    def _drop_if_empty(self, ip: str, entry: _Entry) -> None:
        if not entry.hits and not entry.pending:
            self._entries.pop(ip, None)

    # ── genel API ─────────────────────────────────────────────────────────
    def acquire(self, ip: str) -> Optional[int]:
        """Pencerede yer ayırmayı dener (atomik).

        Dolu ise (başarısız + süren denemeler ≥ limit) HİÇBİR şey ayırmadan
        `Retry-After` saniyesini (≥1) döner; aksi hâlde yer ayırır ve None
        döner — o zaman çağıran `release`'i MUTLAKA çağırır."""
        now = time.monotonic()
        with self._lock:
            self._sweep(now)
            limit = self._limit()
            entry = self._entries.get(ip)
            if entry is not None:
                self._prune(entry, now)
                used = len(entry.hits) + entry.pending
                if used >= limit:
                    # En eski başarısızlıklar pencereden düşüp kullanım limitin
                    # altına inince hak doğar; doluluk yalnız süren denemelerden
                    # geliyorsa onlar kısa sürede sonuçlanır → 1 sn.
                    k = used - limit
                    if k < len(entry.hits):
                        wait = self._window_s() - (now - entry.hits[k])
                    else:
                        wait = 1.0
                    self._drop_if_empty(ip, entry)
                    return max(1, math.ceil(wait))
            elif limit <= 0:
                return 1
            else:
                self._evict_for_new()
                entry = _Entry(now)
                self._entries[ip] = entry
            entry.pending += 1
            self._touch(ip, entry, now)
            return None

    def release(self, ip: str, *, failed: bool) -> None:
        """`acquire` ile ayrılan yeri bırakır. `failed` ise pencereye bir
        başarısızlık yazılır; değilse yer iz bırakmadan geri verilir (admin
        sayacında başarı ayrıca geçmiş başarısızlıkları SİLER)."""
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(ip)
            if entry is None:
                # Tavan yüzünden atılmış kayıt (pratikte olmaz): yeniden kur.
                if not failed:
                    return
                self._evict_for_new()
                entry = _Entry(now)
                self._entries[ip] = entry
            else:
                entry.pending = max(0, entry.pending - 1)
            self._prune(entry, now)
            if failed:
                entry.hits.append(now)
            elif self._reset_on_success:
                entry.hits.clear()
            self._touch(ip, entry, now)
            self._drop_if_empty(ip, entry)


class AttemptOutcome:
    """`limited_attempt` içinde denemenin sonucunu işaretler."""

    __slots__ = ("failed",)

    def __init__(self) -> None:
        self.failed = False

    def fail(self) -> None:
        """Deneme BAŞARISIZ: çıkışta sayaca yazılır + sabit gecikme."""
        self.failed = True


@contextmanager
def limited_attempt(limiter: "FailureLimiter", ip: str, *, delay_s: Callable[[], float],
                    detail: Callable[[int], str]) -> Iterator[AttemptOutcome]:
    """Hız sınırlı kimlik sınamasının TEK kalıbı (GÖREV 40).

        with limited_attempt(...) as attempt:
            if not ok:
                attempt.fail()
                raise HTTPException(...)

    Girişte pencerede yer ayrılır (doluysa 429 + Retry-After; kimlik bilgisi
    HİÇ sınanmaz). Çıkışta — normal dönüş, HTTPException, 503 ya da beklenmeyen
    hata, hepsinde — ayırma bırakılır: `fail()` çağrıldıysa başarısızlık olarak
    yazılır ve sabit gecikme uygulanır, çağrılmadıysa iz bırakmaz."""
    retry_after = limiter.acquire(ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail=detail(retry_after),
            headers={"Retry-After": str(retry_after)},
        )
    outcome = AttemptOutcome()
    try:
        yield outcome
    finally:
        limiter.release(ip, failed=outcome.failed)
        if outcome.failed:
            # Sabit gecikme: sync uçlar threadpool'da koştuğu için event loop'u
            # bloklamaz. Ayırma bırakıldıktan SONRA uygulanır.
            time.sleep(delay_s())


# Admin sayacı başarıda SIFIRLAR (api_contract "Hız sınırı", fix-3); hesap
# sayacı sıfırlamaz (auth_contract §3).
_admin_limiter = FailureLimiter(lambda: ADMIN_FAIL_WINDOW_S, lambda: ADMIN_FAIL_LIMIT,
                                reset_on_success=True)
auth_limiter = FailureLimiter(lambda: AUTH_FAIL_WINDOW_S, lambda: AUTH_FAIL_LIMIT)


def reset_admin_rate_limit() -> None:
    """Tüm hız sınırı sayaçlarını sıfırlar (testler; süreç içi bakım)."""
    _admin_limiter.reset()


def reset_auth_rate_limit() -> None:
    """Hesap uçlarının hız sınırı sayaçlarını sıfırlar (testler)."""
    auth_limiter.reset()


def _client_ip(request: Optional[Request]) -> str:
    """İstemci IP'si; header'dan (X-Forwarded-For) DOĞRUDAN okunmaz.

    `request.client`, uygulamadaki ProxyHeadersMiddleware'den geçmiş adrestir
    (main.create_app, GÖREV 30b): istek güvenilen bir proxy'den geldiyse
    X-Forwarded-For'daki gerçek istemci, gelmediyse soket adresi. Header'a
    güvenme kararı tek noktada (middleware + FORWARDED_ALLOW_IPS) verilir;
    burada ikinci bir yorum yapılmaz."""
    if request is None or request.client is None:
        return "unknown"
    return request.client.host


# auth_contract §4 (GÖREV 39): `X-API-Key` GEÇİŞ DÖNEMİNDE yalnız collector'ın
# kullandığı bu altı uçta TEK BAŞINA geçerlidir. Anahtar = (metot, rota şablonu);
# şablon `/api/v1` öneki OLMADAN yazılır (FastAPI sürümüne göre eşleşen rotanın
# `path`'i öneki taşıyabilir ya da taşımayabilir; ikisi de normalize edilir).
API_PREFIX = "/api/v1"
API_KEY_ROUTES = frozenset({
    ("POST", "/ingest/match"),
    ("POST", "/health/heartbeat"),
    ("GET", "/players"),
    ("GET", "/matches"),
    ("PUT", "/matches/{match_id}/positions"),
    ("PUT", "/matches/{match_id}/items"),
})


def _route_allows_api_key(request: Request) -> bool:
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if path is None:
        return False
    if path.startswith(API_PREFIX + "/"):
        path = path[len(API_PREFIX):]
    return (request.method, path) in API_KEY_ROUTES


def require_group(
    request: Request,
    x_api_key: Optional[str] = Header(default=None),
    x_group: Optional[str] = Header(default=None),
    session: Optional[AuthSession] = Depends(optional_session),
    settings: Settings = Depends(get_settings),
) -> Group:
    """İsteğin grubu — TEK çözüm noktası (auth_contract §4).

    1. `X-API-Key` gönderildiyse geçerli olmalıdır (eşleşmezse 401, oturum
       olsa bile: geçersiz kimlik bilgisi taşıyan istek kabul edilmez).
    2. Oturum YOKSA: anahtar yalnız `API_KEY_ROUTES` uçlarında grubu belirler;
       diğer uçlarda (ya da anahtar yoksa) 401.
    3. Oturum VARSA (çerez ya da Bearer) grup `X-Group`'tan gelir: eksik 400,
       bilinmeyen 404, üye değil 403. Sistem yöneticisi her grubun üyesidir.
    FastAPI dependency önbelleği sayesinde aynı istekte get_db / get_meta_db /
    require_admin_key bu sonucu yeniden kullanır.
    """
    if x_api_key is not None:
        key_group = settings.resolve_group(x_api_key)
        if key_group is None:
            raise HTTPException(status_code=401, detail="API anahtarı eksik veya hatalı.")
        if session is None:
            if _route_allows_api_key(request):
                return key_group
            raise HTTPException(
                status_code=401,
                detail="Oturum gerekli; API anahtarı yalnız collector uçlarında geçerlidir.",
            )
    if session is None:
        raise HTTPException(status_code=401, detail="Oturum gerekli; lütfen giriş yapın.")
    if not x_group:
        raise HTTPException(status_code=400, detail="X-Group başlığı eksik.")
    group = settings.group_by_name(x_group)
    if group is None:
        raise HTTPException(status_code=404, detail=f"Grup bulunamadı: {x_group}.")
    if not session.is_sysadmin and not membership.is_member(group, list(session.puuids)):
        raise HTTPException(status_code=403, detail="Bu grubun üyesi değilsiniz.")
    return group


def get_db(group: Group = Depends(require_group)) -> Iterator[sqlite3.Connection]:
    """İsteğin GRUBUNUN SQLite dosyası — izolasyon dosya seviyesindedir."""
    conn = connect(group.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_meta_db(
    _group: Group = Depends(require_group),
    settings: Settings = Depends(get_settings),
) -> Iterator[sqlite3.Connection]:
    """Meta verisi ORTAKTIR (api_contract "Çoklu grup" TEK istisna):
    `meta_snapshots` hangi gruptan çağrılırsa çağrılsın ANA grubun dosyasından
    okunur/yazılır. Kimlik doğrulaması yine çağıranın grubuyla yapılır."""
    conn = connect(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def require_admin_key(
    request: Request,
    x_admin_key: Optional[str] = Header(default=None),
    group: Group = Depends(require_group),
) -> None:
    """İdari uçların EK katmanı (api_contract "Admin anahtarı", fix-2/fix-3).

    Grup çözümlemenin (GÖREV 39: oturum + X-Group + üyelik) YERİNE geçmez,
    ÜSTÜNE biner (auth_contract §4): önce oturum + üyelik, sonra admin anahtarı;
    anahtar yalnız isteğin grubununkiyle karşılaştırılır.
    Korunan uçların tam listesi contract'tadır; `PUT /matches/{id}/positions`
    ve `PUT /matches/{id}/items` bilinçli olarak KAPSAM DIŞIDIR (collector
    backfill'leri arkadaşların PC'sinden çağırır).

    Sıra: yapılandırma hataları (503) → hız sınırı (429) → doğrulama (403).
    Yapılandırma hatası sayaca YAZILMAZ; sorun istemcinin denemesinde değil.
    """
    # GÖREV 35: admin anahtarı YALNIZ isteğin grubununkiyle karşılaştırılır —
    # bir grubun admin anahtarı başka grubun API anahtarıyla ASLA geçmez.
    admin_key = group.admin_key
    admin_env = group.admin_env
    if not admin_key:
        # 503 — 403 DEĞİL, çünkü sorun istemcinin gönderdiği değerde değil
        # sunucu yapılandırmasındadır.
        raise HTTPException(
            status_code=503,
            detail=(
                f"Yönetim anahtarı sunucuda yapılandırılmamış ({admin_env}); "
                "idari uçlar kapalı."
            ),
        )
    if not admin_key.isascii():
        # api_contract "ADMIN_KEY yalnız ASCII olabilir" (fix-3): HTTP
        # header'ları latin-1 ile taşınır ve tarayıcı fetch'i kod birimi > 255
        # olan karakterde TypeError atar — ASCII olmayan anahtar DOĞRU girilse
        # bile doğrulanamaz ve panel sessizce kilitli kalırdı. Uygulama
        # başlamaya devam eder; kapanan yalnız idari yüzeydir. Mesaj teşhis
        # edicidir: yapılandıran sorunu okuyup düzeltebilmelidir.
        raise HTTPException(
            status_code=503,
            detail=(
                f"Yönetim anahtarı ({admin_env}) ASCII olmayan karakter içeriyor "
                "(ör. ş, ğ, ı). HTTP header'ları latin-1 ile taşındığı için "
                f"böyle bir anahtar doğru girilse bile doğrulanamaz. {admin_env} "
                "yalnız ASCII karakterlerden oluşmalıdır; idari uçlar bu "
                "düzeltilene kadar kapalı."
            ),
        )

    # 429, anahtarı HİÇ karşılaştırmaz (oracle değildir) ve sayaca yeni deneme
    # eklemez — pencere doğal olarak boşalır. Gecikme uygulanmaz: sınırın
    # kendisi zaten kaba kuvveti yavaşlatıyor. Kontrol + yer ayırma atomiktir
    # (GÖREV 40, limited_attempt): eşzamanlı istekler sınırı aşamaz.
    with limited_attempt(
        _admin_limiter, _client_ip(request),
        delay_s=lambda: ADMIN_FAIL_DELAY_S,
        detail=lambda s: (
            f"Çok fazla başarısız yönetim anahtarı denemesi; {s} saniye sonra tekrar deneyin."
        ),
    ) as attempt:
        # Sabit zamanlı karşılaştırma: anahtar uzunluğu/öneki zamanlamadan
        # sızmasın. Byte'a çevrilir çünkü compare_digest str üzerinde YALNIZ
        # ASCII kabul eder: sunucudaki anahtarın ASCII olduğu yukarıda garanti
        # edilir ama GELEN header latin-1 çözüldüğü için ASCII dışı karakter
        # taşıyabilir (o durumda str karşılaştırması TypeError atardı).
        if x_admin_key is None or not secrets.compare_digest(
            x_admin_key.encode("utf-8"), admin_key.encode("utf-8")
        ):
            attempt.fail()
            raise HTTPException(
                status_code=403, detail="Yönetim anahtarı eksik veya hatalı."
            )
        # Başarılı doğrulama sayacı SIFIRLAR (api_contract; limiter
        # reset_on_success): panel şifresini yanlış yazıp sonra doğru giren
        # kullanıcı kilitli kalmaz.
