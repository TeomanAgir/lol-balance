"""GÖREV 40 dilim 2 — Teoman kararları (auth_contract §2/§3/§5.1, 2026-12-03).

- Sıfırlama isteğinde hesap başına bekleme süresi (/sys ve create-sysadmin hariç).
- Davet ANLIK GÖRÜNTÜSÜ (invites.riot_id, migration 0002).
- Web oturumunda 180 günlük mutlak ömür (cihaz oturumu hariç).
- Şifre değişince bekleyen sıfırlama bağlantıları geçersiz.
- Kayıt temizliği (30 gün; davetler silinmez; hata isteği bozmaz).
- Parametre yükseltme en-iyi-çaba (kuyruk doluysa atlanır).
"""
from __future__ import annotations

import re
import sqlite3
from datetime import timedelta

import pytest
from acct_helpers import *  # noqa: F401,F403

ADMIN_EMAIL = "admin@example.test"


@pytest.fixture
def env(monkeypatch, tmp_path):
    mailer = FakeMailer()
    with account_app(monkeypatch, tmp_path, mailer=mailer) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c, email=ADMIN_EMAIL)
        c.mailer = mailer
        yield c


def _control(tmp_path):
    conn = sqlite3.connect(data_dir(tmp_path) / "control.db")
    conn.row_factory = sqlite3.Row
    return conn


def _exec(tmp_path, sql, params=()):
    conn = _control(tmp_path)
    with conn:
        conn.execute(sql, params)
    conn.close()


def _ago(**kw) -> str:
    from app.services import accounts

    return accounts.db_time(accounts.utcnow() - timedelta(**kw))


def _ahead(**kw) -> str:
    from app.services import accounts

    return accounts.db_time(accounts.utcnow() + timedelta(**kw))


def _reset_request(c):
    r = c.post("/api/v1/auth/password/reset-request", json={"email": ADMIN_EMAIL})
    assert r.status_code == 204 and r.content == b""
    return r


def _resets(tmp_path):
    return control_rows(tmp_path, "SELECT COUNT(*) FROM password_resets")[0][0]


# ── 1. Sıfırlama isteğinde bekleme süresi ─────────────────────────────────

def test_reset_request_cooldown_suppresses_second_mail(env, tmp_path, monkeypatch):
    from app import deps

    before = _resets(tmp_path)
    _reset_request(env)
    _reset_request(env)  # bekleme süresinde: 204, yeni kayıt/posta YOK
    assert len(env.mailer.sent) == 1
    assert _resets(tmp_path) == before + 1
    # Sayaç her iki çağrıda da yazıldı (dışarıdan ayırt edilemez): limit 3 iken
    # üçüncü çağrı 204, dördüncüsü 429.
    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 3)
    _reset_request(env)
    assert env.post("/api/v1/auth/password/reset-request",
                    json={"email": ADMIN_EMAIL}).status_code == 429
    assert len(env.mailer.sent) == 1


def test_reset_request_cooldown_expires(env, tmp_path, monkeypatch):
    _reset_request(env)
    clock = Clock(monkeypatch)
    clock.advance(minutes=9)
    _reset_request(env)
    assert len(env.mailer.sent) == 1
    clock.advance(minutes=2)  # ilk kayıttan 11 dk sonra
    _reset_request(env)
    assert len(env.mailer.sent) == 2


def test_reset_request_cooldown_is_a_module_constant(env, monkeypatch):
    from app.services import accounts

    monkeypatch.setattr(accounts, "RESET_REQUEST_COOLDOWN", timedelta(0))
    _reset_request(env)
    _reset_request(env)
    assert len(env.mailer.sent) == 2


def test_used_reset_does_not_trigger_cooldown(env):
    _reset_request(env)
    tok = env.mailer.token("sifirla")
    assert second_client(env).post(
        "/api/v1/auth/password/reset",
        json={"token": tok, "new_password": "yeni-sifre-1"}).status_code == 204
    _reset_request(env)  # kullanılmış kayıt beklemeye girmez
    assert len(env.mailer.sent) == 2


def test_sys_reset_link_ignores_cooldown(env, tmp_path):
    _reset_request(env)
    before = _resets(tmp_path)
    for _ in range(2):
        r = env.post("/api/v1/sys/accounts/1/reset-link", headers=XRW)
        assert r.status_code == 200 and "#sifirla=" in r.json()["url"]
    assert _resets(tmp_path) == before + 2


def test_create_sysadmin_ignores_cooldown(env, tmp_path):
    """create-sysadmin her zaman bağlantı üretir (beklemeye tabi değil)."""
    import io

    from app.cli import create_sysadmin

    for pid, email in ((3, "a3@example.test"), (4, "a4@example.test")):
        buf = io.StringIO()
        create_sysadmin(email, "main", pid, out=buf)
        assert "#sifirla=" in buf.getvalue()
    # Hesap başına bir kayıt; beklemeyle bastırılmadı.
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM password_resets r JOIN accounts a"
                        " ON a.id = r.account_id WHERE a.email IN (?, ?)",
                        ("a3@example.test", "a4@example.test")) == [(2,)]


# ── 2. Davet anlık görüntüsü ──────────────────────────────────────────────

def _player(env, pid):
    return next(p for p in env.get("/api/v1/sys/groups/main/players").json()
                if p["player_id"] == pid)


def _rename_player(tmp_path, pid, display_name, riot_id):
    conn = sqlite3.connect(data_dir(tmp_path) / "main.db")
    with conn:
        conn.execute("UPDATE players SET display_name = ?, riot_id = ? WHERE id = ?",
                     (display_name, riot_id, pid))
    conn.close()


def test_preview_shows_snapshot_not_live_data(env, tmp_path):
    p = _player(env, 2)
    tok = invite_token(make_invite(env, 2))
    assert control_rows(tmp_path, "SELECT display_name, riot_id FROM invites") == [
        (p["display_name"], p["riot_id"])]
    _rename_player(tmp_path, 2, "Yeni Ad", "YeniAd#TR9")
    r = preview(second_client(env), tok)
    assert r.status_code == 200
    body = r.json()
    assert (body["display_name"], body["riot_id"]) == (p["display_name"], p["riot_id"])
    assert body["group_label"] == "main" and body["email"] is None


def test_preview_null_snapshot_falls_back_to_current(env, tmp_path):
    tok = invite_token(make_invite(env, 2))
    _exec(tmp_path, "UPDATE invites SET riot_id = NULL")
    _rename_player(tmp_path, 2, "Yeni Ad", "YeniAd#TR9")
    assert preview(second_client(env), tok).json()["riot_id"] == "YeniAd#TR9"


def test_bulk_invites_store_snapshot(env, tmp_path):
    r = env.post("/api/v1/sys/invites/bulk", json={"group": "main"}, headers=XRW)
    assert r.status_code == 201 and r.json()
    rows = control_rows(tmp_path, "SELECT puuid, riot_id FROM invites")
    assert rows and all(riot is not None for _, riot in rows)
    assert ("puuid-01", "Player1#TR1") in rows


def test_invite_mail_uses_snapshot_name(env, tmp_path):
    p = _player(env, 3)
    make_invite(env, 3, email="p3@example.test")
    _, _, body = env.mailer.sent[-1]
    assert f"Merhaba {p['display_name']}," in body


def test_migration_0002_applies_to_existing_control_db(monkeypatch, tmp_path):
    """0001'i uygulanmış (canlıdaki gibi) bir control.db'ye 0002 açılışta
    uygulanır; eski davet (riot_id NULL) çalışmaya devam eder."""
    from app.db import CONTROL_MIGRATIONS_DIR
    from app.services import accounts

    data_dir(tmp_path).mkdir(parents=True)
    conn = _control(tmp_path)
    conn.executescript((CONTROL_MIGRATIONS_DIR / "0001_accounts.sql").read_text("utf-8"))
    with conn:
        conn.execute("CREATE TABLE schema_migrations (filename TEXT PRIMARY KEY,"
                     " applied_at TEXT NOT NULL DEFAULT (datetime('now')))")
        conn.execute("INSERT INTO schema_migrations (filename) VALUES ('0001_accounts.sql')")
        conn.execute("INSERT INTO accounts (id, email, password_hash, is_sysadmin)"
                     " VALUES (1, 'eski@example.test', '!', 1)")
        conn.execute(
            "INSERT INTO invites (token_hash, puuid, group_name, display_name, created_by,"
            " expires_at) VALUES (?, 'puuid-01', 'main', 'EskiAd', 1, ?)",
            (accounts.token_hash("eski-davet-token"), _ahead(days=7)))
    conn.close()

    with account_app(monkeypatch, tmp_path) as c:
        cols = [r[1] for r in control_rows(tmp_path, "PRAGMA table_info(invites)")]
        assert "riot_id" in cols
        assert ("0002_invite_riot_id.sql",) in control_rows(
            tmp_path, "SELECT filename FROM schema_migrations")
        assert control_rows(tmp_path, "SELECT riot_id FROM invites") == [(None,)]
        seed_main(c, tmp_path)
        r = preview(second_client(c), "eski-davet-token")
        assert r.status_code == 200
        assert r.json()["display_name"] == "EskiAd"
        assert r.json()["riot_id"] == "Player1#TR1"  # güncel değere düşüldü
        assert accept(second_client(c), "eski-davet-token", email="p1@example.test",
                      password="oyuncu-sifre-1").status_code == 201


# ── 3. Web oturumunda mutlak ömür ─────────────────────────────────────────

def test_web_session_absolute_lifetime_device_unaffected(env, monkeypatch):
    dev = env.post("/api/v1/auth/device-login",
                   json={"email": ADMIN_EMAIL, "password": PW, "label": "PC"}).json()
    c2 = second_client(env)
    bearer = {"Authorization": f"Bearer {dev['token']}"}
    clock = Clock(monkeypatch)
    for _ in range(7):  # 7 × 25 = 175. gün; her adımda kullanıldı → kayıyor
        clock.advance(days=25)
        assert env.get("/api/v1/auth/me").status_code == 200
        assert c2.get("/api/v1/auth/me", headers=bearer).status_code == 200
    clock.advance(days=4)  # 179. gün
    r = env.get("/api/v1/auth/me")
    assert r.status_code == 200
    max_age = int(re.search(r"max-age=(\d+)", r.headers["set-cookie"].lower()).group(1))
    assert 0 < max_age <= 86400 + 60  # çerez kalan mutlak ömrü aşmaz
    clock.advance(days=2)  # 181. gün
    assert env.get("/api/v1/auth/me").status_code == 401
    assert c2.get("/api/v1/auth/me", headers=bearer).status_code == 200  # cihaz sürer


def test_web_session_expiry_never_exceeds_absolute_limit(env, tmp_path, monkeypatch):
    clock = Clock(monkeypatch)
    for _ in range(7):  # 7 × 24 = 168. gün, her adımda kullanılarak
        clock.advance(days=24)
        assert env.get("/api/v1/auth/me").status_code == 200
    created, expires = control_rows(
        tmp_path, "SELECT created_at, expires_at FROM sessions WHERE kind='web'")[0]
    from datetime import datetime

    fmt = "%Y-%m-%d %H:%M:%S"
    assert datetime.strptime(expires, fmt) <= datetime.strptime(created, fmt) + timedelta(days=180)


def test_existing_rows_follow_absolute_rule(env, tmp_path):
    """Şema değişmeden: created_at'i 180 günden eski web satırı geçersiz;
    aynı yaşta cihaz satırı geçerli."""
    dev = env.post("/api/v1/auth/device-login",
                   json={"email": ADMIN_EMAIL, "password": PW, "label": "PC"}).json()
    _exec(tmp_path, "UPDATE sessions SET created_at = ?", (_ago(days=181),))
    assert env.get("/api/v1/auth/me").status_code == 401
    assert second_client(env).get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {dev['token']}"}).status_code == 200
    # Oturum listesinde de görünmez.
    rows = second_client(env).get(
        "/api/v1/auth/sessions", headers={"Authorization": f"Bearer {dev['token']}"}).json()
    assert [r["kind"] for r in rows] == ["device"]


def test_new_login_cookie_still_30_days(env):
    r = env.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": PW})
    assert "max-age=2592000" in r.headers["set-cookie"].lower()


# ── 4. Şifre değişince bekleyen sıfırlamalar geçersiz ─────────────────────

def test_password_change_invalidates_pending_resets(env):
    dev = env.post("/api/v1/auth/device-login",
                   json={"email": ADMIN_EMAIL, "password": PW, "label": "PC"}).json()
    _reset_request(env)
    tok = env.mailer.token("sifirla")
    r = env.post("/api/v1/auth/password/change",
                 json={"current_password": PW, "new_password": "yeni-sifre-1"}, headers=XRW)
    assert r.status_code == 204
    assert second_client(env).post(
        "/api/v1/auth/password/reset",
        json={"token": tok, "new_password": "yeni-sifre-2"}).status_code == 404
    # Diğer oturumlar iptal EDİLMEZ.
    assert env.get("/api/v1/auth/me").status_code == 200
    assert second_client(env).get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {dev['token']}"}).status_code == 200


def test_failed_password_change_keeps_resets(env):
    _reset_request(env)
    tok = env.mailer.token("sifirla")
    r = env.post("/api/v1/auth/password/change",
                 json={"current_password": "yanlis-123", "new_password": "yeni-sifre-1"},
                 headers=XRW)
    assert r.status_code == 403
    assert second_client(env).post(
        "/api/v1/auth/password/reset",
        json={"token": tok, "new_password": "yeni-sifre-2"}).status_code == 204


# ── 5. Kayıt temizliği ────────────────────────────────────────────────────

def _seed_old_records(tmp_path):
    """Silinmesi ve KALMASI gereken satırlar; etiket = label / token_hash."""
    sessions = [
        # (etiket, kind, created_at, expires_at, revoked_at, kalmalı)
        ("s-active-web", "web", _ago(days=10), _ahead(days=20), None, True),
        ("s-active-dev-old", "device", _ago(days=400), _ahead(days=100), None, True),
        ("s-revoked-29", "web", _ago(days=40), _ahead(days=5), _ago(days=29), True),
        ("s-revoked-31", "web", _ago(days=40), _ahead(days=5), _ago(days=31), False),
        ("s-expired-29", "device", _ago(days=300), _ago(days=29), None, True),
        ("s-expired-31", "device", _ago(days=300), _ago(days=31), None, False),
        ("s-web-abs-209", "web", _ago(days=209), _ahead(days=1), None, True),
        ("s-web-abs-211", "web", _ago(days=211), _ahead(days=1), None, False),
    ]
    resets = [
        ("r-active", _ago(hours=1), _ahead(hours=23), None, True),
        ("r-used-29", _ago(days=29), _ahead(days=1), _ago(days=29), True),
        ("r-used-31", _ago(days=32), _ago(days=31), _ago(days=31), False),
        ("r-expired-29", _ago(days=30), _ago(days=29), None, True),
        ("r-expired-31", _ago(days=33), _ago(days=31), None, False),
    ]
    conn = _control(tmp_path)
    with conn:
        for label, kind, created, expires, revoked, _ in sessions:
            conn.execute(
                "INSERT INTO sessions (token_hash, account_id, kind, label, created_at,"
                " last_seen_at, expires_at, revoked_at) VALUES (?, 1, ?, ?, ?, ?, ?, ?)",
                (label, kind, label, created, created, expires, revoked))
        for tag, created, expires, used, _ in resets:
            conn.execute(
                "INSERT INTO password_resets (token_hash, account_id, created_at, expires_at,"
                " used_at) VALUES (?, 1, ?, ?, ?)", (tag, created, expires, used))
        # Çok eski, süresi dolmuş davet: SİLİNMEZ.
        conn.execute(
            "INSERT INTO invites (token_hash, puuid, group_name, display_name, created_by,"
            " created_at, expires_at) VALUES ('i-old', 'puuid-x', 'main', 'X', 1, ?, ?)",
            (_ago(days=500), _ago(days=486)))
    conn.close()
    keep_s = {s[0] for s in sessions if s[5]}
    keep_r = {r[0] for r in resets if r[4]}
    return keep_s, {s[0] for s in sessions} - keep_s, keep_r, {r[0] for r in resets} - keep_r


def _labels(tmp_path):
    s = {r[0] for r in control_rows(tmp_path, "SELECT label FROM sessions")}
    r = {r[0] for r in control_rows(tmp_path, "SELECT token_hash FROM password_resets")}
    return s, r


def test_cleanup_removes_only_old_records(env, tmp_path):
    from app.auth_deps import maybe_cleanup
    from app.config import get_settings

    keep_s, drop_s, keep_r, drop_r = _seed_old_records(tmp_path)
    maybe_cleanup(get_settings().control_db_path, force=True)
    s, r = _labels(tmp_path)
    assert keep_s <= s and not (drop_s & s)
    assert keep_r <= r and not (drop_r & r)
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM invites WHERE token_hash='i-old'") \
        == [(1,)]
    # Gerçek etkin oturumlar da yerinde.
    assert env.get("/api/v1/auth/me").status_code == 200


def test_cleanup_runs_at_most_once_per_interval(env, tmp_path, monkeypatch):
    from app import auth_deps

    _seed_old_records(tmp_path)
    # Bu süreçte bu dosya için temizlik zaten koştu (ilk erişimde): aralık dolmadan
    # istekler temizlemez.
    env.get("/api/v1/auth/me")
    assert "s-revoked-31" in _labels(tmp_path)[0]
    monkeypatch.setattr(auth_deps, "CLEANUP_INTERVAL_S", 0)
    env.get("/api/v1/auth/me")  # istek içinde fırsatçı temizlik
    assert "s-revoked-31" not in _labels(tmp_path)[0]


def test_cleanup_runs_at_startup(env, tmp_path, monkeypatch):
    _seed_old_records(tmp_path)
    with account_app(monkeypatch, tmp_path):
        pass  # açılış (lifespan) temizliği
    assert "s-expired-31" not in _labels(tmp_path)[0]
    assert "r-expired-31" not in _labels(tmp_path)[1]


def test_cleanup_failure_does_not_break_requests(env, tmp_path, monkeypatch, caplog):
    from app import auth_deps
    from app.services import accounts

    def boom(conn):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(accounts, "purge_old_records", boom)
    monkeypatch.setattr(auth_deps, "CLEANUP_INTERVAL_S", 0)
    token = env.cookies.get("lb_session")
    with caplog.at_level("WARNING"):
        assert env.get("/api/v1/auth/me").status_code == 200
        login(second_client(env), ADMIN_EMAIL)
    assert "cleanup failed" in caplog.text
    assert token not in caplog.text and ADMIN_EMAIL not in caplog.text


# ── 6. Parametre yükseltme en-iyi-çaba ────────────────────────────────────

def test_rehash_skipped_when_queue_full_login_succeeds(env, tmp_path, monkeypatch):
    from app.routers import auth as auth_router
    from app.services import passwords

    old = control_rows(tmp_path, "SELECT password_hash FROM accounts WHERE id=1")[0][0]
    assert old.startswith("scrypt$4$8$1$")
    monkeypatch.setattr(passwords, "SCRYPT_LOG2_N", 5)  # eski özet artık yükseltilmeli

    def busy(_pw):
        raise passwords.PasswordHashBusy

    monkeypatch.setattr(auth_router, "hash_password", busy)
    r = second_client(env).post("/api/v1/auth/login",
                                json={"email": ADMIN_EMAIL, "password": PW})
    assert r.status_code == 204
    assert control_rows(tmp_path, "SELECT password_hash FROM accounts WHERE id=1")[0][0] == old
    # Kuyruk boşalınca bir sonraki girişte yükseltilir.
    monkeypatch.setattr(auth_router, "hash_password", passwords.hash_password)
    login(second_client(env), ADMIN_EMAIL)
    assert control_rows(tmp_path, "SELECT password_hash FROM accounts WHERE id=1")[0][0] \
        .startswith("scrypt$5$")


def test_verify_itself_still_503_when_queue_full(env, monkeypatch):
    from app.services import passwords

    monkeypatch.setattr(passwords, "MAX_QUEUE", 0)
    held = 0
    while passwords._slots.acquire(blocking=False):
        held += 1
    try:
        r = second_client(env).post("/api/v1/auth/login",
                                    json={"email": ADMIN_EMAIL, "password": PW})
        assert r.status_code == 503
    finally:
        for _ in range(held):
            passwords._slots.release()
