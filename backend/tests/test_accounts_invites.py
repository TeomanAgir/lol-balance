"""GÖREV 39 dilim A — davetler ve `/sys/*` (auth_contract §5.1/§5.2), CLI."""
from __future__ import annotations

import io
import json

import pytest
from acct_helpers import *  # noqa: F401,F403

ADMIN_EMAIL = "admin@example.test"
NOT_FOUND = "Bağlantı geçersiz, süresi dolmuş ya da daha önce kullanılmış."


@pytest.fixture
def env(monkeypatch, tmp_path):
    mailer = FakeMailer()
    with account_app(monkeypatch, tmp_path, mailer=mailer) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c, email=ADMIN_EMAIL)
        c.mailer = mailer
        yield c


def _accept(client, token, **body):
    return client.post(f"/api/v1/auth/invite/{token}/accept", json=body or None)


# ── Davet bilgisi + kabul ──────────────────────────────────────────────────

def test_invite_create_shape_and_url(env):
    inv = make_invite(env, 2)
    assert set(inv) == {"id", "url", "expires_at", "email_sent"}
    assert inv["url"].startswith(f"{PUBLIC_URL}/#davet=")
    assert inv["email_sent"] is False
    assert inv["expires_at"].endswith("Z")


def test_invite_ttl_14_days(env, monkeypatch):
    inv = make_invite(env, 2)
    clock = Clock(monkeypatch)
    clock.advance(days=13, hours=23)
    assert env.get(f"/api/v1/auth/invite/{invite_token(inv)}").status_code == 200
    clock.advance(hours=2)
    assert env.get(f"/api/v1/auth/invite/{invite_token(inv)}").status_code == 404


def test_invite_info(env):
    inv = make_invite(env, 2, email="p1@example.test")
    c2 = second_client(env)
    r = c2.get(f"/api/v1/auth/invite/{invite_token(inv)}")
    assert r.status_code == 200
    assert r.json() == {"display_name": "Player1", "riot_id": "Player1#TR1",
                        "group_label": "main", "email": "p1@example.test"}


def test_accept_creates_account_link_and_session_atomically(env, tmp_path):
    inv = make_invite(env, 2)
    c2 = second_client(env)
    r = _accept(c2, invite_token(inv), email="p1@example.test", password="oyuncu-sifre-1")
    assert r.status_code == 201
    assert r.headers["set-cookie"].startswith("lb_session=")
    me = c2.get("/api/v1/auth/me").json()
    assert me["email"] == "p1@example.test" and me["is_sysadmin"] is False
    assert me["links"] == [{"puuid": "puuid-01", "riot_id": "Player1#TR1"}]
    assert me["groups"] == [{"name": "main", "label": "main", "player_id": 2,
                             "display_name": "Player1"}]
    row = control_rows(tmp_path, "SELECT used_at IS NOT NULL, account_id FROM invites WHERE id=?",
                       (inv["id"],))
    assert row == [(1, me["profile_id"])]


def test_invalid_expired_used_revoked_invites_indistinguishable(env, monkeypatch):
    used = make_invite(env, 2)
    c2 = second_client(env)
    assert _accept(c2, invite_token(used), email="p1@example.test",
                   password="oyuncu-sifre-1").status_code == 201
    revoked = make_invite(env, 3)
    assert env.delete(f"/api/v1/sys/invites/{revoked['id']}", headers=XRW).status_code == 204
    replaced = make_invite(env, 4)
    make_invite(env, 4)  # puuid başına tek etkin davet: öncekini iptal eder
    expired = make_invite(env, 5)
    Clock(monkeypatch).advance(days=15)
    tokens = ["tamamen-uydurma", invite_token(used), invite_token(revoked),
              invite_token(replaced), invite_token(expired)]
    c3 = second_client(env)
    gets = [c3.get(f"/api/v1/auth/invite/{t}") for t in tokens]
    posts = [_accept(c3, t, email="x@example.test", password="oyuncu-sifre-1") for t in tokens]
    for r in gets + posts:
        assert r.status_code == 404
        assert r.json() == {"detail": NOT_FOUND}


def test_email_locked_invite_ignores_body_email(env, tmp_path):
    inv = make_invite(env, 2, email="Kilitli@Example.test")
    c2 = second_client(env)
    r = _accept(c2, invite_token(inv), email="baska@example.test", password="oyuncu-sifre-1")
    assert r.status_code == 201
    assert c2.get("/api/v1/auth/me").json()["email"] == "Kilitli@Example.test"
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts WHERE email=?",
                        ("baska@example.test",)) == [(0,)]


def test_accept_without_email_on_unlocked_invite_is_422(env):
    inv = make_invite(env, 2)
    c2 = second_client(env)
    assert _accept(c2, invite_token(inv), password="oyuncu-sifre-1").status_code == 422
    assert _accept(c2, invite_token(inv), email="gecersiz", password="oyuncu-sifre-1") \
        .status_code == 422
    assert c2.post(f"/api/v1/auth/invite/{invite_token(inv)}/accept").status_code == 422
    # Davet hâlâ geçerli (422 onu tüketmez).
    assert c2.get(f"/api/v1/auth/invite/{invite_token(inv)}").status_code == 200


def test_email_conflict_is_409_and_nothing_changes(env, tmp_path):
    inv = make_invite(env, 2)
    c2 = second_client(env)
    before = control_rows(tmp_path, "SELECT COUNT(*) FROM accounts")
    r = _accept(c2, invite_token(inv), email=ADMIN_EMAIL.upper(), password="oyuncu-sifre-1")
    assert r.status_code == 409
    assert r.json()["detail"] == "Bu e-postayla hesap var; giriş yapıp bağlantıyı tekrar aç."
    assert "set-cookie" not in r.headers
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts") == before
    assert control_rows(tmp_path, "SELECT used_at FROM invites WHERE id=?", (inv["id"],)) \
        == [(None,)]
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM account_links WHERE puuid='puuid-01'") \
        == [(0,)]
    # Davet tükenmedi: doğru adresle hâlâ kabul edilebilir.
    assert _accept(c2, invite_token(inv), email="p1@example.test",
                   password="oyuncu-sifre-1").status_code == 201


def test_accept_rolls_back_on_midway_failure(env, tmp_path, monkeypatch):
    from app.services import accounts

    inv = make_invite(env, 2)
    real = accounts.create_session
    calls = {"n": 0}

    def boom(*a, **kw):
        calls["n"] += 1
        raise RuntimeError("çöktü")

    monkeypatch.setattr(accounts, "create_session", boom)
    c2 = second_client(env)
    c2_raises = second_client(env)
    with pytest.raises(RuntimeError):
        _accept(c2_raises, invite_token(inv), email="p1@example.test", password="oyuncu-sifre-1")
    assert calls["n"] == 1
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts WHERE email='p1@example.test'") \
        == [(0,)]
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM account_links WHERE puuid='puuid-01'") \
        == [(0,)]
    assert control_rows(tmp_path, "SELECT used_at FROM invites WHERE id=?", (inv["id"],)) \
        == [(None,)]
    monkeypatch.setattr(accounts, "create_session", real)
    assert _accept(c2, invite_token(inv), email="p1@example.test",
                   password="oyuncu-sifre-1").status_code == 201


def test_accept_with_session_adds_second_puuid(env, tmp_path):
    inv1 = make_invite(env, 2)
    c2 = second_client(env)
    assert _accept(c2, invite_token(inv1), email="p1@example.test",
                   password="oyuncu-sifre-1").status_code == 201
    inv2 = make_invite(env, 3)
    # Çerezli POST: X-Requested-With zorunlu.
    r = c2.post(f"/api/v1/auth/invite/{invite_token(inv2)}/accept")
    assert r.status_code == 403
    r = c2.post(f"/api/v1/auth/invite/{invite_token(inv2)}/accept", headers=XRW)
    assert r.status_code == 204 and r.content == b""
    me = c2.get("/api/v1/auth/me").json()
    assert [l["puuid"] for l in me["links"]] == ["puuid-01", "puuid-02"]
    assert [g["player_id"] for g in me["groups"]] == [2, 3]
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts") == [(2,)]
    assert control_rows(tmp_path, "SELECT account_id FROM invites WHERE id=?", (inv2["id"],)) \
        == [(me["profile_id"],)]


def test_accept_with_session_respects_email_lock(env):
    c2 = second_client(env)
    inv1 = make_invite(env, 2)
    _accept(c2, invite_token(inv1), email="p1@example.test", password="oyuncu-sifre-1")
    locked = make_invite(env, 3, email="baskasi@example.test")
    r = c2.post(f"/api/v1/auth/invite/{invite_token(locked)}/accept", headers=XRW)
    assert r.status_code == 403
    same = make_invite(env, 3, email="P1@example.test")
    r = c2.post(f"/api/v1/auth/invite/{invite_token(same)}/accept", headers=XRW)
    assert r.status_code == 204


def test_invite_for_puuid_linked_meanwhile_becomes_404(env, tmp_path):
    """Davet kesildikten sonra puuid (ör. create-sysadmin ile) bağlanırsa davet
    geçersiz sayılır — tek tip 404."""
    from app.cli import create_sysadmin

    inv = make_invite(env, 2)
    create_sysadmin("ikinci@example.test", "main", 2, out=io.StringIO())
    c2 = second_client(env)
    assert c2.get(f"/api/v1/auth/invite/{invite_token(inv)}").status_code == 404
    assert _accept(c2, invite_token(inv), email="p@example.test",
                   password="oyuncu-sifre-1").status_code == 404


# ── Davet koşulu ───────────────────────────────────────────────────────────

def test_invite_eligibility_rules(env):
    from app.services.membership import REASON_LINKED, REASON_NO_MATCH, REASON_NO_PUUID

    def post(pid):
        return env.post("/api/v1/sys/invites", json={"group": "main", "player_id": pid},
                        headers=XRW)

    r = post(11)  # manuel, puuid yok
    assert r.status_code == 422 and r.json()["detail"] == REASON_NO_PUUID
    r = post(12)  # puuid var, maç yok
    assert r.status_code == 422 and r.json()["detail"] == REASON_NO_MATCH
    r = post(1)  # sistem yöneticisine bağlı
    assert r.status_code == 422 and r.json()["detail"] == REASON_LINKED
    assert post(999).status_code == 404
    r = env.post("/api/v1/sys/invites", json={"group": "yok", "player_id": 2}, headers=XRW)
    assert r.status_code == 404
    r = env.post("/api/v1/sys/invites", json={"group": "main", "player_id": 2,
                                              "email": "gecersiz"}, headers=XRW)
    assert r.status_code == 422
    # Liste aynı metinleri taşır.
    players = {p["player_id"]: p for p in env.get("/api/v1/sys/groups/main/players").json()}
    assert players[11]["ineligible_reason"] == REASON_NO_PUUID
    assert players[12]["ineligible_reason"] == REASON_NO_MATCH
    assert players[1]["ineligible_reason"] == REASON_LINKED
    assert players[2]["eligible"] is True and players[2]["ineligible_reason"] is None


def test_one_active_invite_per_puuid(env, tmp_path):
    first = make_invite(env, 2)
    second = make_invite(env, 2)
    assert env.get(f"/api/v1/auth/invite/{invite_token(first)}").status_code == 404
    assert env.get(f"/api/v1/auth/invite/{invite_token(second)}").status_code == 200
    active = control_rows(
        tmp_path,
        "SELECT COUNT(*) FROM invites WHERE puuid='puuid-01' AND used_at IS NULL"
        " AND revoked_at IS NULL")
    assert active == [(1,)]


def test_invite_email_sent_and_failure_does_not_fail_request(monkeypatch, tmp_path):
    for mailer, expected in ((FakeMailer(), True), (FakeMailer(ok=False), False),
                             (FakeMailer(raises=True), False), (None, False)):
        with account_app(monkeypatch, tmp_path / str(id(mailer)), mailer=mailer) as c:
            seed_main(c, tmp_path / str(id(mailer)))
            bootstrap_sysadmin(c)
            inv = make_invite(c, 2, email="p1@example.test")
            assert inv["email_sent"] is expected
            assert inv["url"].startswith(f"{PUBLIC_URL}/#davet=")
            if mailer is not None:
                to, _, body = mailer.sent[-1]
                assert to == "p1@example.test" and inv["url"] in body


def test_invite_without_email_sends_nothing(env):
    make_invite(env, 2)
    assert env.mailer.sent == []


def test_relative_url_without_public_url(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, public_url=None) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
        assert make_invite(c, 2)["url"].startswith("/#davet=")


def test_bulk_invites(env, tmp_path):
    single = make_invite(env, 2)
    r = env.post("/api/v1/sys/invites/bulk", json={"group": "main"}, headers=XRW)
    assert r.status_code == 201
    rows = r.json()
    # 1: yöneticiye bağlı; 2: etkin daveti var; 11/12: uygun değil → 3..10.
    assert [x["player_id"] for x in rows] == list(range(3, 11))
    assert set(rows[0]) == {"player_id", "display_name", "id", "url", "expires_at"}
    assert env.get(f"/api/v1/auth/invite/{invite_token(single)}").status_code == 200
    assert env.post("/api/v1/sys/invites/bulk", json={"group": "main"},
                    headers=XRW).json() == []
    assert env.post("/api/v1/sys/invites/bulk", json={"group": "yok"},
                    headers=XRW).status_code == 404


def test_revoke_invite(env):
    inv = make_invite(env, 2)
    assert env.delete(f"/api/v1/sys/invites/{inv['id']}", headers=XRW).status_code == 204
    assert env.get(f"/api/v1/auth/invite/{invite_token(inv)}").status_code == 404
    assert env.delete(f"/api/v1/sys/invites/{inv['id']}", headers=XRW).status_code == 204
    assert env.delete("/api/v1/sys/invites/9999", headers=XRW).status_code == 404


# ── /sys erişimi ve listeler ───────────────────────────────────────────────

def test_sys_requires_sysadmin(env):
    inv = make_invite(env, 2)
    c2 = second_client(env)
    _accept(c2, invite_token(inv), email="p1@example.test", password="oyuncu-sifre-1")
    for method, path, body in (
        ("GET", "/api/v1/sys/groups", None),
        ("GET", "/api/v1/sys/groups/main/players", None),
        ("POST", "/api/v1/sys/invites", {"group": "main", "player_id": 3}),
        ("POST", "/api/v1/sys/invites/bulk", {"group": "main"}),
        ("DELETE", "/api/v1/sys/invites/1", None),
        ("POST", "/api/v1/sys/accounts/1/reset-link", None),
    ):
        assert c2.request(method, path, json=body, headers=XRW).status_code == 403
        assert second_client(env).request(method, path, json=body,
                                          headers=XRW).status_code == 401


def test_sys_groups_counts(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY,
                                                   "GROUP_G2_LABEL": "İkinci"}) as c:
        seed_main(c, tmp_path)
        seed_g2(c)
        bootstrap_sysadmin(c)
        groups = c.get("/api/v1/sys/groups").json()
    assert groups == [
        {"name": "main", "label": "main", "players": 12, "eligible": 9, "registered": 1},
        {"name": "g2", "label": "İkinci", "players": 10, "eligible": 9, "registered": 1},
    ]


def test_sys_group_players_shape_and_email_only_in_sys(env):
    inv = make_invite(env, 3, email="davetli@example.test")
    players = {p["player_id"]: p for p in env.get("/api/v1/sys/groups/main/players").json()}
    assert set(players[1]) == {"player_id", "display_name", "riot_id", "matches_played",
                               "eligible", "ineligible_reason", "account", "invite"}
    assert players[1]["account"] == {"profile_id": 1, "email": ADMIN_EMAIL}
    assert players[1]["matches_played"] == 1
    assert players[3]["invite"]["id"] == inv["id"]
    assert players[3]["invite"]["email"] == "davetli@example.test"
    assert players[11]["matches_played"] == 0 and players[11]["account"] is None
    assert env.get("/api/v1/sys/groups/yok/players").status_code == 404


def test_email_never_in_non_owner_responses(env):
    """E-posta yalnız /auth/me (sahibi) ve /sys/* (yönetici) yanıtlarında."""
    inv = make_invite(env, 2)
    c2 = second_client(env)
    texts = []
    r = _accept(c2, invite_token(inv), email="p1@example.test", password="oyuncu-sifre-1")
    texts.append(r.text)
    texts.append(c2.get("/api/v1/auth/sessions").text)
    r = c2.post("/api/v1/auth/device-login",
                json={"email": "p1@example.test", "password": "oyuncu-sifre-1", "label": "PC"})
    texts.append(r.text)
    texts.append(c2.post("/api/v1/auth/login",
                         json={"email": "p1@example.test", "password": "oyuncu-sifre-1"}).text)
    texts.append(c2.post("/api/v1/auth/password/reset-request",
                         json={"email": ADMIN_EMAIL}).text)
    api = {"X-API-Key": API_KEY}
    for path in ("/api/v1/players", "/api/v1/matches", "/api/v1/leaderboard"):
        texts.append(c2.get(path, headers=api).text)
    for t in texts:
        assert "p1@example.test" not in t and ADMIN_EMAIL not in t
    assert "p1@example.test" in c2.get("/api/v1/auth/me").text
    assert "p1@example.test" in env.get("/api/v1/sys/groups/main/players").text


def test_manual_reset_link(env):
    inv = make_invite(env, 2)
    c2 = second_client(env)
    _accept(c2, invite_token(inv), email="p1@example.test", password="oyuncu-sifre-1")
    me = c2.get("/api/v1/auth/me").json()
    r = env.post(f"/api/v1/sys/accounts/{me['profile_id']}/reset-link", headers=XRW)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"url", "expires_at"} and body["url"].startswith(f"{PUBLIC_URL}/#sifirla=")
    token = body["url"].split("#sifirla=", 1)[1]
    assert c2.post("/api/v1/auth/password/reset",
                   json={"token": token, "new_password": "yeni-sifre-1"}).status_code == 204
    login(c2, "p1@example.test", "yeni-sifre-1")
    assert env.post("/api/v1/sys/accounts/999/reset-link", headers=XRW).status_code == 404


# ── CLI ────────────────────────────────────────────────────────────────────

def test_cli_create_sysadmin(monkeypatch, tmp_path, capsys):
    from app import cli

    with account_app(monkeypatch, tmp_path) as c:
        seed_main(c, tmp_path)
        assert cli.main(["create-sysadmin", "--email", "kurucu@example.test",
                         "--group", "main", "--player-id", "1"]) == 0
        out = capsys.readouterr().out
        assert f"{PUBLIC_URL}/#sifirla=" in out
        row = control_rows(tmp_path, "SELECT email, is_sysadmin, password_hash FROM accounts")
        assert row == [("kurucu@example.test", 1, "!")]
        assert control_rows(tmp_path, "SELECT puuid FROM account_links") == [("abc-123-...",)]
        # Hatalar: aynı e-posta, bağlı puuid, puuid'siz oyuncu, olmayan grup/oyuncu.
        for args, msg in (
            (["--email", "KURUCU@example.test", "--group", "main", "--player-id", "2"],
             "e-postayla"),
            (["--email", "b@example.test", "--group", "main", "--player-id", "1"], "bağlı"),
            (["--email", "b@example.test", "--group", "main", "--player-id", "11"], "puuid"),
            (["--email", "b@example.test", "--group", "yok", "--player-id", "1"], "Grup"),
            (["--email", "b@example.test", "--group", "main", "--player-id", "99"], "Oyuncu"),
            (["--email", "gecersiz", "--group", "main", "--player-id", "2"], "e-posta"),
        ):
            assert cli.main(["create-sysadmin", *args]) == 1
            assert msg in capsys.readouterr().err
        assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts") == [(1,)]
