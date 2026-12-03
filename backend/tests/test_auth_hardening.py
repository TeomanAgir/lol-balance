"""GÖREV 40 — hesap backend'i sağlamlaştırma (auth_contract §3/§4).

- Hız sınırı eşzamanlı isteklerde de tutar (süren denemeler pencereye sayılır;
  başarı hak tüketmez/sıfırlamaz; istisna yollarında ayırma sızmaz).
- Şifre özeti kuyruğu sınırlı: dolunca 503 + Retry-After, deneme sayılmaz,
  yarım yazma yok.
- Hız sınırı sayacının belleği sınırlı (boşalan kayıt silinir, üst sınır).
- Otomatik API belgeleri varsayılan kapalı.
- Oturumun "son görülme" yazımı isteği bozmaz.
- Davet/sıfırlama token'ı yarışları ve API anahtarı yol eşleştirmesi.

Eşzamanlı testler uyku süresine DAYANMAZ: engelleme Event/Condition ile yapılır.
"""
from __future__ import annotations

import sqlite3
import threading
import time

import pytest
from acct_helpers import *  # noqa: F401,F403

ADMIN_EMAIL = "admin@example.test"
WAIT_S = 20  # yalnız kilitlenmeye karşı emniyet; testin doğruluğu buna dayanmaz


@pytest.fixture
def env(monkeypatch, tmp_path):
    mailer = FakeMailer()
    with account_app(monkeypatch, tmp_path, mailer=mailer) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c, email=ADMIN_EMAIL)
        c.mailer = mailer
        yield c


def _run_concurrently(n, fn):
    """`n` iş parçacığında `fn(i)`'yi Barrier ile AYNI ANDA başlatır; sonuçlar
    sıralı liste (istisna olursa istisna nesnesi)."""
    barrier = threading.Barrier(n)
    results = [None] * n

    def work(i):
        barrier.wait(timeout=WAIT_S)
        try:
            results[i] = fn(i)
        except BaseException as exc:  # noqa: BLE001 — testte raporlanır
            results[i] = exc

    threads = [threading.Thread(target=work, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=WAIT_S)
        assert not t.is_alive(), "iş parçacığı takıldı"
    return results


class _Gate:
    """Yanlış şifreli kimlik sınamalarını kapıda tutan sahte verify_password.

    Doğru şifre (PW) gerçek doğrulamaya gider ve beklemez."""

    def __init__(self, real):
        self.real = real
        self.cond = threading.Condition()
        self.entered = 0
        self.open = threading.Event()

    def __call__(self, password, stored):
        if password == PW:
            return self.real(password, stored)
        with self.cond:
            self.entered += 1
            self.cond.notify_all()
        assert self.open.wait(timeout=WAIT_S)
        return False, False


def _install_gate(monkeypatch):
    from app.routers import auth as auth_router

    gate = _Gate(auth_router.verify_password)
    monkeypatch.setattr(auth_router, "verify_password", gate)
    return gate


def _wrong_login(client):
    return client.post("/api/v1/auth/login",
                       json={"email": ADMIN_EMAIL, "password": "yanlis-123"})


# ── (d) Kalem 1: eşzamanlı hız sınırı ─────────────────────────────────────

def test_concurrent_wrong_logins_never_exceed_limit(env, monkeypatch):
    """30 eşzamanlı yanlış giriş: en çok AUTH_FAIL_LIMIT tanesi kimlik
    sınamasına ulaşır (401), kalanı 429 — süren denemeler pencereye sayılır."""
    from app import deps

    limit = deps.AUTH_FAIL_LIMIT
    n = 30
    gate = _install_gate(monkeypatch)
    results: list = []
    done = threading.Condition()

    def work():
        r = _wrong_login(second_client(env))
        with done:
            results.append(r.status_code)
            done.notify_all()

    threads = [threading.Thread(target=work) for _ in range(n)]
    for t in threads:
        t.start()
    # Kapı kapalıyken: `limit` deneme sınamada bekliyor, kalanı 429 ile döndü.
    with done:
        assert done.wait_for(lambda: len(results) == n - limit, timeout=WAIT_S)
    with gate.cond:
        assert gate.cond.wait_for(lambda: gate.entered == limit, timeout=WAIT_S)
    assert results == [429] * (n - limit)
    gate.open.set()
    for t in threads:
        t.join(timeout=WAIT_S)
    assert gate.entered == limit
    assert sorted(results) == [401] * limit + [429] * (n - limit)
    # Pencere dolu: sıradaki istek (doğru şifre bile) 429.
    r = env.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": PW})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


def test_success_during_pending_failures_neither_consumes_nor_resets(env, monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 3)
    gate = _install_gate(monkeypatch)
    out: list = []
    threads = [threading.Thread(target=lambda: out.append(_wrong_login(second_client(env))))
               for _ in range(2)]
    for t in threads:
        t.start()
    with gate.cond:
        assert gate.cond.wait_for(lambda: gate.entered == 2, timeout=WAIT_S)
    # 2 süren başarısız + 1 yer boş → başarılı giriş geçer (hak tüketmez).
    login(second_client(env), ADMIN_EMAIL)
    gate.open.set()
    for t in threads:
        t.join(timeout=WAIT_S)
    assert [r.status_code for r in out] == [401, 401]
    # Başarı sayacı sıfırlamadı (2 kayıt duruyor) ve hak tüketmedi (3. hak boş).
    assert _wrong_login(env).status_code == 401
    assert _wrong_login(env).status_code == 429
    assert env.post("/api/v1/auth/login",
                    json={"email": ADMIN_EMAIL, "password": PW}).status_code == 429


def test_reservation_released_on_unexpected_error(env, monkeypatch):
    """Beklenmeyen hata (500) rezervasyonu sızdırmaz ve başarısızlık sayılmaz."""
    from app import deps
    from app.routers import auth as auth_router

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 1)

    def boom(*a, **kw):
        raise RuntimeError("beklenmeyen")

    monkeypatch.setattr(auth_router, "verify_password", boom)
    from fastapi.testclient import TestClient

    # 500 yanıtı olarak gözlemle (istisna teste fırlatılmasın).
    c = TestClient(env.app, base_url="https://testserver", raise_server_exceptions=False)
    for _ in range(3):
        assert c.post("/api/v1/auth/login",
                      json={"email": ADMIN_EMAIL, "password": "x-12345678"}).status_code == 500
    assert len(deps.auth_limiter) == 0  # ne süren ayırma ne başarısızlık kaldı


def test_422_and_403_paths_do_not_count(env, monkeypatch):
    """`fail()` çağrılmadan biten deneme (ör. boş etiket 422) iz bırakmaz."""
    from app import deps

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 1)
    for _ in range(3):
        r = env.post("/api/v1/auth/device-login",
                     json={"email": ADMIN_EMAIL, "password": PW, "label": "   "})
        assert r.status_code == 422
    assert len(deps.auth_limiter) == 0
    login(env, ADMIN_EMAIL)


def test_admin_limiter_concurrent_and_resets_on_success(monkeypatch):
    """`reset_on_success` seçeneği (fix-3'teki admin sayacının anlamı; GÖREV 41'de
    admin sayacı kalktı, seçenek FailureLimiter'da genel olarak durur): başarı SIFIRLAR."""
    from app import deps

    lim = deps.FailureLimiter(lambda: 60.0, lambda: 3, reset_on_success=True)
    assert [lim.acquire("ip") for _ in range(3)] == [None, None, None]
    assert lim.acquire("ip") is not None  # 3 süren deneme pencereyi doldurur
    lim.release("ip", failed=True)
    lim.release("ip", failed=True)
    assert lim.acquire("ip") is not None  # 2 başarısız + 1 süren
    lim.release("ip", failed=False)       # başarı → geçmiş silinir
    assert len(lim) == 0
    assert lim.acquire("ip") is None


# ── (e) Kalem 2: şifre özeti kuyruğu ──────────────────────────────────────

@pytest.fixture
def slots_full(monkeypatch):
    """Bütün özet yuvalarını test tutar; kuyruk kapalı (MAX_QUEUE=0)."""
    from app.services import passwords

    monkeypatch.setattr(passwords, "MAX_QUEUE", 0)
    held = 0
    while passwords._slots.acquire(blocking=False):
        held += 1
    assert held == passwords.MAX_CONCURRENT
    yield passwords
    for _ in range(held):
        passwords._slots.release()


def _assert_busy(r):
    from app.services import passwords

    assert r.status_code == 503, r.text
    assert r.headers["retry-after"] == str(passwords.BUSY_RETRY_AFTER_S)
    assert r.json() == {"detail": passwords.BUSY_DETAIL}


def test_hash_slots_full_login_is_503_and_not_counted(env, monkeypatch, slots_full):
    from app import deps

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 1)
    for _ in range(3):
        _assert_busy(env.post("/api/v1/auth/login",
                              json={"email": ADMIN_EMAIL, "password": "yanlis-123"}))
    assert len(deps.auth_limiter) == 0  # 503 başarısız deneme SAYILMAZ


def test_hash_queue_timeout_is_503(env, monkeypatch, slots_full):
    from app.services import passwords

    monkeypatch.setattr(passwords, "MAX_QUEUE", 8)
    monkeypatch.setattr(passwords, "QUEUE_TIMEOUT_S", 0.01)
    _assert_busy(env.post("/api/v1/auth/login",
                          json={"email": ADMIN_EMAIL, "password": "yanlis-123"}))
    assert passwords._waiting == 0  # bekleme sayacı geri sayıldı


def test_hash_queue_bounds_waiters(monkeypatch):
    """Kuyrukta en çok MAX_QUEUE bekler; fazlası BEKLEMEDEN reddedilir."""
    from app.services import passwords

    monkeypatch.setattr(passwords, "MAX_QUEUE", 2)
    monkeypatch.setattr(passwords, "QUEUE_TIMEOUT_S", WAIT_S)
    held = 0
    while passwords._slots.acquire(blocking=False):
        held += 1
    try:
        outcomes: list = []
        waiters = [threading.Thread(target=lambda: outcomes.append(
            passwords.hash_password("parola-123"))) for _ in range(2)]
        for t in waiters:
            t.start()
        # İki bekleyen kuyruğa girene kadar yokla (sonuç süreye bağlı değil;
        # süre yalnız kilitlenme emniyeti).
        deadline = time.monotonic() + WAIT_S
        while True:
            with passwords._queue_lock:
                if passwords._waiting == 2:
                    break
            assert time.monotonic() < deadline, "bekleyenler kuyruğa girmedi"
            time.sleep(0.001)
        with pytest.raises(passwords.PasswordHashBusy):
            passwords.hash_password("parola-123")
    finally:
        for _ in range(held):
            passwords._slots.release()
    for t in waiters:
        t.join(timeout=WAIT_S)
    assert len(outcomes) == 2 and passwords._waiting == 0


def test_hash_busy_leaves_no_partial_write(env, tmp_path, monkeypatch):
    """Davet kabulü, sıfırlama ve şifre değiştirmede 503: hiçbir şey yazılmaz,
    davet/sıfırlama token'ı tüketilmez; yuvalar boşalınca aynı token çalışır."""
    from app.services import passwords

    inv = make_invite(env, 2)
    tok = invite_token(inv)
    env.post("/api/v1/auth/password/reset-request", json={"email": ADMIN_EMAIL})
    reset_tok = env.mailer.token("sifirla")
    before = [control_rows(tmp_path, f"SELECT * FROM {t} ORDER BY 1")
              for t in ("accounts", "account_links", "invites", "password_resets")]

    monkeypatch.setattr(passwords, "MAX_QUEUE", 0)
    held = 0
    while passwords._slots.acquire(blocking=False):
        held += 1
    try:
        c2 = second_client(env)
        _assert_busy(accept(c2, tok, email="p2@example.test", password="oyuncu-sifre-1"))
        _assert_busy(c2.post("/api/v1/auth/password/reset",
                             json={"token": reset_tok, "new_password": "yeni-sifre-1"}))
        _assert_busy(env.post("/api/v1/auth/password/change",
                              json={"current_password": PW, "new_password": "yeni-sifre-1"},
                              headers=XRW))
    finally:
        for _ in range(held):
            passwords._slots.release()
    after = [control_rows(tmp_path, f"SELECT * FROM {t} ORDER BY 1")
             for t in ("accounts", "account_links", "invites", "password_resets")]
    assert after == before
    assert accept(second_client(env), tok, email="p2@example.test",
                  password="oyuncu-sifre-1").status_code == 201
    assert second_client(env).post(
        "/api/v1/auth/password/reset",
        json={"token": reset_tok, "new_password": "yeni-sifre-1"}).status_code == 204


# ── (f) Kalem 3: sayaç belleği sınırlı ────────────────────────────────────

class _FakeTime:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, _s):
        pass


@pytest.fixture
def fake_time(monkeypatch):
    from app import deps

    clock = _FakeTime()
    monkeypatch.setattr(deps, "time", clock)
    return clock


def test_limiter_entry_removed_after_window(fake_time):
    from app import deps

    lim = deps.FailureLimiter(lambda: 60.0, lambda: 10)
    assert lim.acquire("1.1.1.1") is None
    lim.release("1.1.1.1", failed=True)
    assert len(lim) == 1
    fake_time.now += 61
    # Başka bir IP'nin etkinliği bile süpürmeyi tetikler: pencere geçmiş kayıt gider.
    assert lim.acquire("2.2.2.2") is None
    lim.release("2.2.2.2", failed=False)
    assert len(lim) == 0
    # Başarılı/sonuçsuz deneme hiç kayıt bırakmaz.
    assert lim.acquire("3.3.3.3") is None
    lim.release("3.3.3.3", failed=False)
    assert len(lim) == 0


def test_limiter_key_cap_evicts_oldest(fake_time, monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "RATE_LIMIT_MAX_KEYS", 5)
    lim = deps.FailureLimiter(lambda: 60.0, lambda: 10)
    for i in range(50):
        fake_time.now += 0.01
        ip = f"10.0.0.{i}"
        assert lim.acquire(ip) is None
        lim.release(ip, failed=True)
        assert len(lim) <= 5
    assert len(lim) == 5
    # En yeni kayıtlar kalır: son IP'nin başarısızlığı hâlâ sayılıyor.
    monkeypatch.setattr(deps, "RATE_LIMIT_MAX_KEYS", 5)
    lim2 = deps.FailureLimiter(lambda: 60.0, lambda: 1)
    for i in range(6):
        assert lim2.acquire(f"ip{i}") is None
        lim2.release(f"ip{i}", failed=True)
    assert lim2.acquire("ip5") is not None   # en yeni: kayıtlı
    assert lim2.acquire("ip0") is None       # en eski: atıldı
    lim2.release("ip0", failed=False)


def test_limiter_retry_after_counts_pending(fake_time):
    from app import deps

    lim = deps.FailureLimiter(lambda: 60.0, lambda: 2)
    assert lim.acquire("ip") is None
    lim.release("ip", failed=True)       # t=1000 başarısız
    fake_time.now += 10
    assert lim.acquire("ip") is None     # süren
    assert lim.acquire("ip") == 50       # en eski başarısızlık 50 sn sonra düşer
    lim.release("ip", failed=False)
    fake_time.now += 50
    assert lim.acquire("ip") is None     # pencere boşaldı


def test_limited_attempt_releases_on_exception(fake_time):
    from app import deps

    lim = deps.FailureLimiter(lambda: 60.0, lambda: 1)
    kw = dict(delay_s=lambda: 0.0, detail=lambda s: "x")
    with pytest.raises(RuntimeError):
        with deps.limited_attempt(lim, "ip", **kw):
            raise RuntimeError
    assert len(lim) == 0
    with pytest.raises(ValueError):
        with deps.limited_attempt(lim, "ip", **kw) as attempt:
            attempt.fail()
            raise ValueError
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        with deps.limited_attempt(lim, "ip", **kw):
            pass
    assert exc.value.status_code == 429


# ── (a)/(b) Token yarışları ───────────────────────────────────────────────

def test_concurrent_invite_accept_single_winner(env, monkeypatch, tmp_path):
    """Aynı davet token'ıyla 20 eşzamanlı kabul → tam 1 başarı, kalanı 404,
    hiç 500 yok. (Hız sınırı ve özet kuyruğu bu testte genişletilir: sınanan
    şey token yarışıdır, 429/503 değil.)"""
    from app import deps
    from app.services import passwords

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 1000)
    monkeypatch.setattr(passwords, "MAX_QUEUE", 1000)
    monkeypatch.setattr(passwords, "QUEUE_TIMEOUT_S", WAIT_S)
    tok = invite_token(make_invite(env, 2))
    clients = [second_client(env) for _ in range(20)]
    results = _run_concurrently(20, lambda i: accept(
        clients[i], tok, email=f"yaris{i}@example.test", password="oyuncu-sifre-1"))
    codes = sorted(r.status_code for r in results)
    assert codes == [201] + [404] * 19, codes
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM account_links WHERE puuid='puuid-01'") \
        == [(1,)]
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts") == [(2,)]


def test_concurrent_reset_single_winner(env, monkeypatch):
    from app import deps
    from app.services import passwords

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 1000)
    monkeypatch.setattr(passwords, "MAX_QUEUE", 1000)
    monkeypatch.setattr(passwords, "QUEUE_TIMEOUT_S", WAIT_S)
    env.post("/api/v1/auth/password/reset-request", json={"email": ADMIN_EMAIL})
    tok = env.mailer.token("sifirla")
    clients = [second_client(env) for _ in range(12)]
    results = _run_concurrently(12, lambda i: clients[i].post(
        "/api/v1/auth/password/reset", json={"token": tok, "new_password": f"yeni-sifre-{i:02d}"}))
    codes = [r.status_code for r in results]
    assert sorted(codes) == [204] + [404] * 11, codes
    winner = codes.index(204)
    login(second_client(env), ADMIN_EMAIL, f"yeni-sifre-{winner:02d}")


# ── (c) API anahtarı yol eşleştirmesi ─────────────────────────────────────

KEY_ONLY_VARIANTS = [
    # Altı ucun biçim varyantları
    ("GET", "/api/v1/players/"),
    ("GET", "/api/v1//players"),
    ("GET", "/api/v1/PLAYERS"),
    ("GET", "/api/v1/Players"),
    ("HEAD", "/api/v1/players"),
    ("OPTIONS", "/api/v1/players"),
    ("GET", "/api/v1/matches/"),
    ("GET", "/api/v1//matches"),
    ("HEAD", "/api/v1/matches"),
    ("OPTIONS", "/api/v1/matches"),
    ("POST", "/api/v1/ingest/match/"),
    ("POST", "/api/v1//ingest/match"),
    ("POST", "/api/v1/INGEST/MATCH"),
    ("OPTIONS", "/api/v1/ingest/match"),
    ("POST", "/api/v1/health/heartbeat/"),
    ("POST", "/api/v1/Health/Heartbeat"),
    ("OPTIONS", "/api/v1/health/heartbeat"),
    ("PUT", "/api/v1/matches/1/positions/"),
    ("PUT", "/api/v1//matches/1/positions"),
    ("PUT", "/api/v1/MATCHES/1/POSITIONS"),
    ("OPTIONS", "/api/v1/matches/1/positions"),
    ("PUT", "/api/v1/matches/1/items/"),
    ("PUT", "/api/v1/matches/1//items"),
    ("PUT", "/api/v1/matches/1/ITEMS"),
    ("HEAD", "/api/v1/matches/1/items"),
    # Altı ucun DIŞINDAKİ yollar ve yanlış metotlar
    ("POST", "/api/v1/players"),
    ("GET", "/api/v1/players/1"),
    ("PATCH", "/api/v1/players/1"),
    ("GET", "/api/v1/players/1/stats"),
    ("GET", "/api/v1/matches/1"),
    ("GET", "/api/v1/matches/1/positions"),
    ("POST", "/api/v1/matches/1/void"),
    ("GET", "/api/v1/ingest/match"),
    ("GET", "/api/v1/health/heartbeat"),
    ("GET", "/api/v1/health/collectors"),
    ("GET", "/api/v1/leaderboard"),
    ("POST", "/api/v1/balance"),
    ("GET", "/api/v1/meta/tiers"),
    ("GET", "/api/v1/admin/ping"),
    ("POST", "/api/v1/admin/replay"),
    ("GET", "/api/v1/auth/me"),
    ("GET", "/api/v1/auth/sessions"),
    ("GET", "/api/v1/sys/groups"),
    ("GET", "/api/v1/profiles/1"),
    ("GET", "/api/v1"),
    ("GET", "/api/v1/"),
]


def test_api_key_alone_never_2xx_outside_six_routes(env):
    c = second_client(env)
    body = {"positions": {}, "items": {}, "client_id": "x", "player_ids": list(range(1, 11))}
    bad = []
    for method, path in KEY_ONLY_VARIANTS:
        r = c.request(method, path, json=None if method in ("GET", "HEAD", "OPTIONS") else body,
                      headers={"X-API-Key": API_KEY, "X-Admin-Key": ADMIN_KEY},
                      follow_redirects=False)
        if 200 <= r.status_code < 300:
            bad.append((method, path, r.status_code))
    assert bad == []
    # Kontrol: altı uç anahtarla gerçekten açık (test boş geçmesin).
    assert c.get("/api/v1/players", headers={"X-API-Key": API_KEY}).status_code == 200


# ── Kalem 4: API belgeleri ────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_disabled_by_default(monkeypatch, tmp_path, path):
    monkeypatch.delenv("API_DOCS", raising=False)
    with account_app(monkeypatch, tmp_path) as c:
        assert c.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_enabled_with_env(monkeypatch, tmp_path, path):
    with account_app(monkeypatch, tmp_path, extra={"API_DOCS": "1"}) as c:
        assert c.get(path).status_code == 200


# ── Kalem 5: son görülme yazımı ───────────────────────────────────────────

def test_touch_session_failure_does_not_break_request(env, monkeypatch, caplog):
    from app.services import accounts

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(accounts, "touch_session", locked)
    token = env.cookies.get("lb_session")
    with caplog.at_level("WARNING"):
        r = env.get("/api/v1/auth/me")
        g = env.get("/api/v1/leaderboard", headers={"X-Group": "main"})
    assert r.status_code == 200 and g.status_code == 200
    assert "last-seen" in caplog.text
    assert token not in caplog.text
    assert accounts.token_hash(token) not in caplog.text
    assert ADMIN_EMAIL not in caplog.text
