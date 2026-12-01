"""GÖREV 39 dilim A — `/auth/*` uçları (auth_contract §3/§5.1)."""
from __future__ import annotations

import time

import pytest
from acct_helpers import *  # noqa: F401,F403

ADMIN_EMAIL = "admin@example.test"


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Ana grup tohumlu + sistem yöneticisi girişli istemci."""
    mailer = FakeMailer()
    with account_app(monkeypatch, tmp_path, mailer=mailer) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c, email=ADMIN_EMAIL)
        c.mailer = mailer
        yield c


def _accept(client, token, **body):
    return client.post(f"/api/v1/auth/invite/{token}/accept", json=body or None)


def _register(env, player_id, email, password="oyuncu-sifre-1"):
    """Davet kes + ikinci istemciyle kabul et → (istemci, yanıt)."""
    inv = make_invite(env, player_id)
    c2 = second_client(env)
    r = _accept(c2, invite_token(inv), email=email, password=password)
    assert r.status_code == 201, r.text
    return c2


# ── Giriş / çerez ──────────────────────────────────────────────────────────

def test_login_sets_secure_httponly_lax_cookie(env):
    r = env.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": PW})
    assert r.status_code == 204
    cookie = r.headers["set-cookie"]
    low = cookie.lower()
    assert cookie.startswith("lb_session=")
    for part in ("httponly", "secure", "samesite=lax", "path=/", "max-age=2592000"):
        assert part in low
    assert r.content == b""


def test_login_email_is_case_insensitive(env):
    login(env, ADMIN_EMAIL.upper())


def test_wrong_login_is_uniform(env):
    bad_pw = env.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": "yanlis-123"})
    no_acct = env.post("/api/v1/auth/login",
                       json={"email": "kimse@example.test", "password": "yanlis-123"})
    assert bad_pw.status_code == no_acct.status_code == 401
    assert bad_pw.json() == no_acct.json() == {"detail": "E-posta veya şifre hatalı."}
    assert "set-cookie" not in bad_pw.headers


def test_passwordless_sysadmin_cannot_login_before_setting_password(monkeypatch, tmp_path):
    import io

    from app.cli import create_sysadmin

    with account_app(monkeypatch, tmp_path) as c:
        seed_main(c, tmp_path)
        create_sysadmin("yeni@example.test", "main", 1, out=io.StringIO())
        r = c.post("/api/v1/auth/login", json={"email": "yeni@example.test", "password": "!"})
        assert r.status_code == 401


def test_me_shape_and_email_only_here(env, tmp_path):
    r = env.get("/api/v1/auth/me")
    assert r.status_code == 200
    me = r.json()
    assert me == {
        "profile_id": 1,
        "email": ADMIN_EMAIL,
        "is_sysadmin": True,
        "links": [{"puuid": "abc-123-...", "riot_id": "Teoman#TR1"}],
        "groups": [{"name": "main", "label": "main", "player_id": 1,
                    "display_name": me["groups"][0]["display_name"]}],
    }


def test_me_requires_session(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path) as c:
        r = c.get("/api/v1/auth/me")
        assert r.status_code == 401


def test_me_lists_groups_for_all_linked_puuids(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY,
                                                   "GROUP_G3_API_KEY": "g3-key"}) as c:
        seed_main(c, tmp_path)
        seed_g2(c)
        bootstrap_sysadmin(c)
        c2 = second_client(c)
        inv = make_invite(c, 2)  # puuid-01: main id 2, g2 id 2
        assert _accept(c2, invite_token(inv), email="p1@example.test",
                       password="oyuncu-sifre-1").status_code == 201
        me = c2.get("/api/v1/auth/me").json()
        assert me["is_sysadmin"] is False
        assert [(g["name"], g["player_id"]) for g in me["groups"]] == [("main", 2), ("g2", 2)]
        # Sistem yöneticisi her grubun üyesidir: oyuncusu olmayan g3 null ile.
        admin_groups = c.get("/api/v1/auth/me").json()["groups"]
        assert [(g["name"], g["player_id"]) for g in admin_groups] == [
            ("main", 1), ("g2", 1), ("g3", None)]


# ── X-Requested-With ───────────────────────────────────────────────────────

def test_cookie_non_get_requires_x_requested_with(env):
    r = env.post("/api/v1/auth/logout")
    assert r.status_code == 403
    assert env.get("/api/v1/auth/me").status_code == 200  # GET muaf; oturum hâlâ açık
    r = env.post("/api/v1/auth/logout", headers={"X-Requested-With": "baska"})
    assert r.status_code == 403
    r = env.post("/api/v1/auth/logout", headers=XRW)
    assert r.status_code == 204
    assert env.get("/api/v1/auth/me").status_code == 401


def test_bearer_does_not_need_x_requested_with(env):
    dev = env.post("/api/v1/auth/device-login",
                   json={"email": ADMIN_EMAIL, "password": PW, "label": "Ali-PC"}).json()
    c2 = second_client(env)
    r = c2.post("/api/v1/sys/invites/bulk", json={"group": "main"},
                headers={"Authorization": f"Bearer {dev['token']}"})
    assert r.status_code == 201


def test_logout_clears_cookie_and_revokes(env, tmp_path):
    token = env.cookies.get("lb_session")
    r = env.post("/api/v1/auth/logout", headers=XRW)
    assert r.status_code == 204
    assert r.headers.get_list("set-cookie") and all(
        'lb_session=""' in h or "max-age=0" in h.lower() for h in r.headers.get_list("set-cookie"))
    c2 = second_client(env)
    c2.cookies.set("lb_session", token)
    assert c2.get("/api/v1/auth/me").status_code == 401


# ── Kayan süre ─────────────────────────────────────────────────────────────

def test_web_session_slides_with_use_and_expires_after_30_idle_days(env, monkeypatch):
    clock = Clock(monkeypatch)
    clock.advance(days=20)
    assert env.get("/api/v1/auth/me").status_code == 200
    clock.advance(days=20)  # oluşturmadan 40 gün sonra, son kullanımdan 20
    assert env.get("/api/v1/auth/me").status_code == 200
    clock.advance(days=31)
    assert env.get("/api/v1/auth/me").status_code == 401


def test_device_token_180_days_sliding(env, monkeypatch):
    dev = env.post("/api/v1/auth/device-login",
                   json={"email": ADMIN_EMAIL, "password": PW, "label": "Ali-PC"})
    assert dev.status_code == 200
    body = dev.json()
    assert set(body) == {"token", "expires_at"} and body["expires_at"].endswith("Z")
    c2 = second_client(env)
    h = {"Authorization": f"Bearer {body['token']}"}
    clock = Clock(monkeypatch)
    clock.advance(days=170)
    assert c2.get("/api/v1/auth/me", headers=h).status_code == 200
    clock.advance(days=170)
    assert c2.get("/api/v1/auth/me", headers=h).status_code == 200
    clock.advance(days=181)
    assert c2.get("/api/v1/auth/me", headers=h).status_code == 401


def test_token_kinds_are_not_interchangeable(env):
    web = env.cookies.get("lb_session")
    dev = env.post("/api/v1/auth/device-login",
                   json={"email": ADMIN_EMAIL, "password": PW, "label": "PC"}).json()["token"]
    c2 = second_client(env)
    assert c2.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {web}"}).status_code == 401
    c2.cookies.set("lb_session", dev)
    assert c2.get("/api/v1/auth/me").status_code == 401


def test_device_login_wrong_password_uniform(env):
    r = env.post("/api/v1/auth/device-login",
                 json={"email": ADMIN_EMAIL, "password": "yanlis-123", "label": "PC"})
    assert r.status_code == 401 and r.json() == {"detail": "E-posta veya şifre hatalı."}


# ── Oturum listesi / iptal ─────────────────────────────────────────────────

def test_sessions_list_and_revoke(env):
    dev = env.post("/api/v1/auth/device-login",
                   json={"email": ADMIN_EMAIL, "password": PW, "label": "Ali-PC"}).json()
    rows = env.get("/api/v1/auth/sessions").json()
    assert [(r["kind"], r["label"], r["current"]) for r in rows] == [
        ("web", "testclient", True), ("device", "Ali-PC", False)]
    assert set(rows[0]) == {"id", "kind", "label", "created_at", "last_seen_at", "current"}
    dev_id = rows[1]["id"]
    assert env.delete(f"/api/v1/auth/sessions/{dev_id}", headers=XRW).status_code == 204
    c2 = second_client(env)
    assert c2.get("/api/v1/auth/me",
                  headers={"Authorization": f"Bearer {dev['token']}"}).status_code == 401
    assert env.delete(f"/api/v1/auth/sessions/{dev_id}", headers=XRW).status_code == 404
    assert len(env.get("/api/v1/auth/sessions").json()) == 1


def test_cannot_revoke_other_accounts_session(env):
    c2 = _register(env, 2, "p2@example.test")
    other_id = c2.get("/api/v1/auth/sessions").json()[0]["id"]
    assert env.delete(f"/api/v1/auth/sessions/{other_id}", headers=XRW).status_code == 404
    assert c2.get("/api/v1/auth/me").status_code == 200


# ── Şifre değiştirme / sıfırlama ───────────────────────────────────────────

def test_password_change(env):
    r = env.post("/api/v1/auth/password/change",
                 json={"current_password": "yanlis-123", "new_password": "yeni-sifre-1"},
                 headers=XRW)
    assert r.status_code == 403
    r = env.post("/api/v1/auth/password/change",
                 json={"current_password": PW, "new_password": "kisa"}, headers=XRW)
    assert r.status_code == 422
    r = env.post("/api/v1/auth/password/change",
                 json={"current_password": PW, "new_password": "yeni-sifre-1"}, headers=XRW)
    assert r.status_code == 204
    login(env, ADMIN_EMAIL, "yeni-sifre-1")
    assert env.post("/api/v1/auth/login",
                    json={"email": ADMIN_EMAIL, "password": PW}).status_code == 401


def test_password_length_bounds(env):
    inv = make_invite(env, 2)
    c2 = second_client(env)
    tok = invite_token(inv)
    assert _accept(c2, tok, email="p@example.test", password="1234567").status_code == 422
    assert _accept(c2, tok, email="p@example.test", password="x" * 129).status_code == 422
    assert _accept(c2, tok, email="p@example.test", password="x" * 128).status_code == 201


def test_reset_request_always_204(env, tmp_path):
    before = control_rows(tmp_path, "SELECT COUNT(*) FROM password_resets")[0][0]
    for email in ("kimse@example.test", "gecersiz", ADMIN_EMAIL):
        r = env.post("/api/v1/auth/password/reset-request", json={"email": email})
        assert r.status_code == 204 and r.content == b""
    assert len(env.mailer.sent) == 1
    to, _, body = env.mailer.sent[0]
    assert to == ADMIN_EMAIL and f"{PUBLIC_URL}/#sifirla=" in body
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM password_resets")[0][0] == before + 1


def test_reset_request_without_smtp_sends_nothing(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, mailer=None) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
        before = control_rows(tmp_path, "SELECT COUNT(*) FROM password_resets")[0][0]
        r = c.post("/api/v1/auth/password/reset-request", json={"email": "admin@example.test"})
        assert r.status_code == 204
        assert control_rows(tmp_path, "SELECT COUNT(*) FROM password_resets")[0][0] == before


def test_reset_revokes_all_sessions_and_is_single_use(env):
    dev = env.post("/api/v1/auth/device-login",
                   json={"email": ADMIN_EMAIL, "password": PW, "label": "PC"}).json()
    env.post("/api/v1/auth/password/reset-request", json={"email": ADMIN_EMAIL})
    token = env.mailer.token("sifirla")
    c2 = second_client(env)
    r = c2.post("/api/v1/auth/password/reset", json={"token": token, "new_password": "yeni-sifre-2"})
    assert r.status_code == 204
    assert env.get("/api/v1/auth/me").status_code == 401  # web oturumu iptal
    assert c2.get("/api/v1/auth/me",
                  headers={"Authorization": f"Bearer {dev['token']}"}).status_code == 401
    login(c2, ADMIN_EMAIL, "yeni-sifre-2")
    again = c2.post("/api/v1/auth/password/reset",
                    json={"token": token, "new_password": "yeni-sifre-3"})
    assert again.status_code == 404


def test_invalid_expired_used_reset_tokens_indistinguishable(env, monkeypatch):
    env.post("/api/v1/auth/password/reset-request", json={"email": ADMIN_EMAIL})
    used = env.mailer.token("sifirla")
    assert env.post("/api/v1/auth/password/reset",
                    json={"token": used, "new_password": "yeni-sifre-2"}).status_code == 204
    login(env, ADMIN_EMAIL, "yeni-sifre-2")
    env.post("/api/v1/auth/password/reset-request", json={"email": ADMIN_EMAIL})
    expiring = env.mailer.token("sifirla")
    Clock(monkeypatch).advance(hours=25)
    responses = [
        env.post("/api/v1/auth/password/reset", json={"token": t, "new_password": "yeni-sifre-9"})
        for t in ("tamamen-uydurma", used, expiring)
    ]
    assert {r.status_code for r in responses} == {404}
    assert len({r.text for r in responses}) == 1


# ── Hız sınırı ─────────────────────────────────────────────────────────────

def test_rate_limit_429_after_10_failures_with_retry_after(env, monkeypatch):
    from app import deps

    for _ in range(deps.AUTH_FAIL_LIMIT):
        r = env.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": "yanlis-1"})
        assert r.status_code == 401
    r = env.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": PW})
    assert r.status_code == 429  # doğru şifre bile sınanmaz
    assert 1 <= int(r.headers["retry-after"]) <= int(deps.AUTH_FAIL_WINDOW_S)
    # Diğer sınırlı uçlar da aynı sayaçtadır.
    assert env.post("/api/v1/auth/password/reset",
                    json={"token": "x", "new_password": "yeni-sifre-1"}).status_code == 429
    assert second_client(env).post("/api/v1/auth/invite/x/accept",
                    json={"email": "a@example.test", "password": "yeni-sifre-1"}).status_code == 429
    assert env.post("/api/v1/auth/password/reset-request",
                    json={"email": ADMIN_EMAIL}).status_code == 429
    assert env.post("/api/v1/auth/device-login",
                    json={"email": ADMIN_EMAIL, "password": PW, "label": "x"}).status_code == 429


def test_auth_and_admin_counters_are_separate(env, monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 2)
    for _ in range(2):
        env.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": "yanlis-1"})
    assert env.post("/api/v1/auth/login",
                    json={"email": ADMIN_EMAIL, "password": PW}).status_code == 429
    # Admin sayacı etkilenmez: yanlış admin anahtarı 403 (429 değil).
    r = env.get("/api/v1/admin/ping", headers={"X-API-Key": API_KEY, "X-Admin-Key": "yanlis"})
    assert r.status_code == 403
    deps.reset_auth_rate_limit()
    monkeypatch.setattr(deps, "ADMIN_FAIL_LIMIT", 1)
    r = env.get("/api/v1/admin/ping", headers={"X-API-Key": API_KEY, "X-Admin-Key": "yanlis"})
    assert r.status_code == 429
    login(env, ADMIN_EMAIL)  # admin sınırı hesap girişini kilitlemez


def test_rate_limit_window_expires(env, monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 1)
    monkeypatch.setattr(deps, "AUTH_FAIL_WINDOW_S", 0.3)
    env.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": "yanlis-1"})
    assert env.post("/api/v1/auth/login",
                    json={"email": ADMIN_EMAIL, "password": PW}).status_code == 429
    time.sleep(0.35)
    login(env, ADMIN_EMAIL)


def test_failed_attempt_has_fixed_delay(env, monkeypatch):
    from app import deps

    monkeypatch.setattr(deps, "AUTH_FAIL_DELAY_S", 0.2)
    t0 = time.monotonic()
    r = env.post("/api/v1/auth/login", json={"email": "kimse@example.test", "password": "y-123"})
    assert r.status_code == 401 and time.monotonic() - t0 >= 0.2
    t0 = time.monotonic()
    login(env, ADMIN_EMAIL)
    assert time.monotonic() - t0 < 0.2  # başarılı deneme gecikmez


def test_success_does_not_reset_auth_counter(env, monkeypatch):
    """Kendi hesabıyla başarılı giriş sayacı sıfırlamaz: aksi hâlde araya
    giriş serpiştirerek başka hesaba sınırsız deneme yapılabilirdi."""
    from app import deps

    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 3)
    for _ in range(2):
        env.post("/api/v1/auth/login", json={"email": "kurban@example.test", "password": "y-1"})
    login(env, ADMIN_EMAIL)
    env.post("/api/v1/auth/login", json={"email": "kurban@example.test", "password": "y-1"})
    assert env.post("/api/v1/auth/login",
                    json={"email": ADMIN_EMAIL, "password": PW}).status_code == 429


# ── Hesap silme ────────────────────────────────────────────────────────────

def test_delete_account_keeps_group_data(env, tmp_path):
    c2 = _register(env, 2, "p2@example.test")
    main_db = data_dir(tmp_path) / "main.db"
    before = group_dump(main_db)
    r = c2.request("DELETE", "/api/v1/auth/account", json={"password": "yanlis-123"}, headers=XRW)
    assert r.status_code == 403
    r = c2.request("DELETE", "/api/v1/auth/account", json={"password": "oyuncu-sifre-1"},
                   headers=XRW)
    assert r.status_code == 204
    assert group_dump(main_db) == before  # grup verisine DOKUNULMAZ
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts WHERE email=?",
                        ("p2@example.test",)) == [(0,)]
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM account_links WHERE puuid='puuid-01'") \
        == [(0,)]
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM sessions WHERE account_id=2") == [(0,)]
    assert c2.get("/api/v1/auth/me").status_code == 401
    # Oyuncu yeniden "kayıt olmamış" ve yeniden davet edilebilir.
    players = env.get("/api/v1/sys/groups/main/players").json()
    p2 = next(p for p in players if p["player_id"] == 2)
    assert p2["account"] is None and p2["eligible"] is True
    make_invite(env, 2)


def test_last_sysadmin_cannot_delete_self(env, tmp_path):
    r = env.request("DELETE", "/api/v1/auth/account", json={"password": PW}, headers=XRW)
    assert r.status_code == 409
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts") == [(1,)]


def test_sysadmin_with_invites_can_delete_when_another_exists(env, tmp_path):
    make_invite(env, 3)
    c2 = second_client(env)
    bootstrap_sysadmin(c2, email="admin2@example.test", player_id=4)
    r = env.request("DELETE", "/api/v1/auth/account", json={"password": PW}, headers=XRW)
    assert r.status_code == 204
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts") == [(1,)]
    # Son kalan yönetici artık kendini silemez.
    r = c2.request("DELETE", "/api/v1/auth/account", json={"password": PW}, headers=XRW)
    assert r.status_code == 409


def test_delete_account_requires_x_requested_with(env):
    r = env.request("DELETE", "/api/v1/auth/account", json={"password": PW})
    assert r.status_code == 403
