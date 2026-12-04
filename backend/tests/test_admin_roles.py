"""GÖREV 41 dilim A — grup admini rolü + API anahtarı şalteri (admin_contract §3/§5).

- `require_group_admin`: oturum + X-Group + üyelik + (group_admins satırı YA DA
  süper yönetici); aksi 403. `X-Admin-Key` yok sayılır, `ADMIN_KEY` env'leri okunmaz.
- `PUT /matches/{id}/positions|items` admin rolüne geçti (anahtarla artık çalışmaz).
- `X-API-Key` yalnız DÖRT uçta ve grubun şalteri açıkken geçerli.
- `GET /auth/me` → groups[].is_admin.
- `/sys/groups/{name}/admins/{profile_id}` atama kuralları.
"""
from __future__ import annotations

import pytest
from acct_helpers import (API_KEY, G2_KEY, PW, XRW, account_app, accept, bootstrap_sysadmin,
                          data_dir, group_dump, group_headers, invite_token, make_invite,
                          second_client, seed_g2, seed_main)
from conftest import install_session, web_session_headers

MEMBER_TOKEN = "g41-member-token"      # puuid-01 → main id 2, g2 id 2 (admin DEĞİL)
ADMIN_TOKEN = "g41-admin-token"        # puuid-02 → main id 3 (main'in admini)
G2_ADMIN_TOKEN = "g41-g2-admin-token"  # puuid-03 → main id 4, g2 id 4 (g2'nin admini)
OUTSIDER_TOKEN = "g41-outsider-token"  # hiçbir grupta oyuncusu yok


def user_headers(token: str, group: str = "main") -> dict:
    return {**web_session_headers(token), "X-Group": group}


def grant(c, group: str, profile_id: int):
    return c.put(f"/api/v1/sys/groups/{group}/admins/{profile_id}", headers=XRW)


@pytest.fixture
def env(monkeypatch, tmp_path):
    """main + g2 (aynı 10 puuid ikisinde de); c = süper yönetici (çerez).
    Web oturumlu üç üye + bir yabancı (2026-12-05'e dek cihaz oturumuydu;
    cihaz oturumu artık yalnız collector uçlarında geçerli)."""
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY}) as c:
        seed_main(c, tmp_path)
        seed_g2(c)
        c.sys_id = bootstrap_sysadmin(c)
        control = data_dir(tmp_path) / "control.db"
        c.member_id = install_session(control, MEMBER_TOKEN, sysadmin=False,
                                      puuids=("puuid-01",), kind="web")
        c.admin_id = install_session(control, ADMIN_TOKEN, sysadmin=False,
                                     puuids=("puuid-02",), kind="web")
        c.g2_admin_id = install_session(control, G2_ADMIN_TOKEN, sysadmin=False,
                                        puuids=("puuid-03",), kind="web")
        c.outsider_id = install_session(control, OUTSIDER_TOKEN, sysadmin=False,
                                        puuids=("baska-puuid",), kind="web")
        assert grant(c, "main", c.admin_id).status_code == 204
        assert grant(c, "g2", c.g2_admin_id).status_code == 204
        c.tmp = tmp_path
        yield c


ADMIN_CALLS = [
    ("GET", "/api/v1/admin/ping", None),
    ("POST", "/api/v1/admin/replay", None),
    ("GET", "/api/v1/admin/meta/status", None),
    ("POST", "/api/v1/admin/meta/refresh", {"dry_run": True}),
    ("GET", "/api/v1/admin/meta/history", None),
    ("POST", "/api/v1/admin/meta/activate/1", None),
    ("POST", "/api/v1/matches/1/void", None),
    ("POST", "/api/v1/matches/1/unvoid", None),
    ("POST", "/api/v1/matches/1/roulette/unlink", None),
    ("POST", "/api/v1/players", {"display_name": "Girmemeli"}),
    ("PATCH", "/api/v1/players/1", {"display_name": "Degismemeli"}),
    ("PUT", "/api/v1/matches/1/positions", {"positions": {"1": "TOP"}}),
    ("PUT", "/api/v1/matches/1/items", {"items": {"1": [3031]}}),
    ("POST", "/api/v1/admin/ban-requests", {"profile_id": 1, "kind": "submit", "reason": "x"}),
    ("GET", "/api/v1/admin/ban-requests", None),
]


def _main_db(env):
    return data_dir(env.tmp) / "main.db"


@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_non_admin_member_gets_403_and_nothing_changes(env, method, path, body):
    before = group_dump(_main_db(env))
    r = env.request(method, path, json=body, headers=user_headers(MEMBER_TOKEN))
    assert r.status_code == 403, (path, r.status_code, r.text)
    assert r.json()["detail"] == "Bu işlem grup yöneticisine özeldir."
    assert group_dump(_main_db(env)) == before


@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_other_groups_admin_gets_403_here(env, method, path, body):
    """g2'nin admini main'in üyesidir ama admini değildir → 403."""
    r = env.request(method, path, json=body, headers=user_headers(G2_ADMIN_TOKEN, "main"))
    assert r.status_code == 403, (path, r.status_code, r.text)


@pytest.mark.parametrize("method,path,body", ADMIN_CALLS)
def test_x_admin_key_header_is_ignored(env, method, path, body):
    """Eski panel şifresi hiçbir şey açmaz (ADMIN_KEY env'i tanımlı olsa da)."""
    from acct_helpers import ADMIN_KEY

    r = env.request(method, path, json=body,
                    headers={**user_headers(MEMBER_TOKEN), "X-Admin-Key": ADMIN_KEY})
    assert r.status_code == 403


SAFE_ADMIN_CALLS = [
    ("GET", "/api/v1/admin/ping", None, 204),
    ("POST", "/api/v1/admin/replay", None, 200),
    ("GET", "/api/v1/admin/meta/history", None, 200),
    ("POST", "/api/v1/matches/1/void", None, 200),
    ("POST", "/api/v1/matches/1/unvoid", None, 200),
    ("POST", "/api/v1/matches/1/roulette/unlink", None, 409),   # rulet maçı değil
    ("POST", "/api/v1/players", {"display_name": "Yeni"}, 201),
    ("PATCH", "/api/v1/players/1", {"display_name": "Yeni Ad"}, 200),
    ("PUT", "/api/v1/matches/1/positions", {"positions": {"1": "TOP"}}, 200),
    ("PUT", "/api/v1/matches/1/items", {"items": {"1": [3031]}}, 200),
    ("GET", "/api/v1/admin/ban-requests", None, 200),
]


@pytest.mark.parametrize("who", ["admin", "sysadmin"])
def test_group_admin_and_sysadmin_pass(env, who):
    headers = user_headers(ADMIN_TOKEN) if who == "admin" else group_headers("main")
    for method, path, body, expected in SAFE_ADMIN_CALLS:
        r = env.request(method, path, json=body, headers=headers)
        assert r.status_code == expected, (who, path, r.status_code, r.text)


def test_group_admin_works_in_own_group_only(env):
    assert env.get("/api/v1/admin/ping", headers=user_headers(G2_ADMIN_TOKEN, "g2")).status_code == 204
    assert env.get("/api/v1/admin/ping", headers=user_headers(G2_ADMIN_TOKEN, "main")).status_code == 403
    assert env.get("/api/v1/admin/ping", headers=user_headers(ADMIN_TOKEN, "main")).status_code == 204
    # main'in admini g2'nin üyesi ama orada admin değil.
    assert env.get("/api/v1/admin/ping", headers=user_headers(ADMIN_TOKEN, "g2")).status_code == 403


def test_sysadmin_is_admin_in_every_group(env):
    for group in ("main", "g2"):
        assert env.get("/api/v1/admin/ping", headers=group_headers(group)).status_code == 204


def test_admin_endpoints_without_session_or_with_key_only_are_401(env):
    anon = second_client(env)
    for method, path, body in ADMIN_CALLS:
        for headers in ({"X-Group": "main"}, {"X-API-Key": API_KEY}):
            r = anon.request(method, path, json=body, headers=headers)
            assert r.status_code == 401, (path, headers, r.status_code)


def test_revoking_admin_takes_effect_immediately(env):
    assert env.get("/api/v1/admin/ping", headers=user_headers(ADMIN_TOKEN)).status_code == 204
    r = env.delete(f"/api/v1/sys/groups/main/admins/{env.admin_id}", headers=XRW)
    assert r.status_code == 204
    assert env.get("/api/v1/admin/ping", headers=user_headers(ADMIN_TOKEN)).status_code == 403
    # İdempotent: admin olmayanı kaldırmak da 204.
    r = env.delete(f"/api/v1/sys/groups/main/admins/{env.admin_id}", headers=XRW)
    assert r.status_code == 204


def test_positions_and_items_are_admin_only_now(env):
    """GÖREV 41: üye (ve anahtar) artık rol/eşya düzeltemez."""
    for path, body in (("/api/v1/matches/1/positions", {"positions": {"1": "TOP"}}),
                       ("/api/v1/matches/1/items", {"items": {"1": [3031]}})):
        assert env.put(path, json=body, headers=user_headers(MEMBER_TOKEN)).status_code == 403
        anon = second_client(env)
        assert anon.put(path, json=body, headers={"X-API-Key": API_KEY}).status_code == 401
        assert env.put(path, json=body, headers=user_headers(ADMIN_TOKEN)).status_code == 200


# ── Atama kuralları ────────────────────────────────────────────────────────

def test_grant_requires_membership(env):
    r = grant(env, "main", env.outsider_id)
    assert r.status_code == 422
    assert r.json()["detail"] == "Hesap bu grubun üyesi değil."
    assert grant(env, "yok", env.member_id).status_code == 404
    assert grant(env, "main", 9999).status_code == 404
    # İdempotent tekrar atama.
    assert grant(env, "main", env.admin_id).status_code == 204


def test_grant_and_group_endpoints_are_sysadmin_only(env):
    for method, path, body in (
        ("PUT", f"/api/v1/sys/groups/main/admins/{env.member_id}", None),
        ("DELETE", f"/api/v1/sys/groups/main/admins/{env.admin_id}", None),
        ("PUT", "/api/v1/sys/groups/main/settings", {"key_ingest_open": False}),
        ("GET", "/api/v1/sys/overview", None),
        ("GET", "/api/v1/sys/accounts", None),
        ("GET", "/api/v1/sys/audit", None),
        ("GET", "/api/v1/sys/bans", None),
        ("POST", "/api/v1/sys/bans", {"profile_id": env.member_id, "kind": "submit",
                                      "reason": "x"}),
        ("DELETE", "/api/v1/sys/bans/1", None),
        ("GET", "/api/v1/sys/ban-requests", None),
        ("POST", "/api/v1/sys/ban-requests/1/accept", None),
        ("POST", "/api/v1/sys/ban-requests/1/dismiss", None),
    ):
        # Grup admini bile süper yönetici değildir.
        r = env.request(method, path, json=body, headers=user_headers(ADMIN_TOKEN))
        assert r.status_code == 403, (path, r.status_code)


def test_me_is_admin_flags(env):
    def flags(token):
        me = env.get("/api/v1/auth/me", headers=web_session_headers(token)).json()
        return [(g["name"], g["is_admin"]) for g in me["groups"]]

    assert flags(MEMBER_TOKEN) == [("main", False), ("g2", False)]
    assert flags(ADMIN_TOKEN) == [("main", True), ("g2", False)]
    assert flags(G2_ADMIN_TOKEN) == [("main", False), ("g2", True)]
    sys_me = env.get("/api/v1/auth/me").json()
    assert {g["is_admin"] for g in sys_me["groups"]} == {True}


def test_admin_key_env_defined_even_non_ascii_app_starts(monkeypatch, tmp_path):
    """ADMIN_KEY / GROUP_<AD>_ADMIN_KEY tanımlı kalmaları zararsız (okunmazlar)."""
    with account_app(monkeypatch, tmp_path, extra={
            "ADMIN_KEY": "şifreğüç-123", "GROUP_G2_API_KEY": G2_KEY,
            "GROUP_G2_ADMIN_KEY": "", "GROUP_ORPHAN_ADMIN_KEY": "x"}) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
        assert c.get("/api/v1/admin/ping", headers=group_headers("main")).status_code == 204
        assert c.get("/api/v1/admin/ping", headers=group_headers("g2")).status_code == 204
        from app.config import get_settings

        assert [g.public_name for g in get_settings().groups] == ["main", "g2"]


# ── API anahtarı şalteri (§5) ──────────────────────────────────────────────

KEY_CALLS = [
    ("GET", "/api/v1/players", None),
    ("GET", "/api/v1/matches", None),
    ("POST", "/api/v1/health/heartbeat", {"client_id": "Ali-PC"}),
    ("POST", "/api/v1/ingest/match", "payload"),
]


def _key_call(c, method, path, body, key, game="key-1"):
    from conftest import make_payload

    if body == "payload":
        body = make_payload(game)
    return c.request(method, path, json=body, headers={"X-API-Key": key})


def set_key_open(env, group, value):
    r = env.put(f"/api/v1/sys/groups/{group}/settings", json={"key_ingest_open": value},
                headers=XRW)
    assert r.status_code == 204, r.text


def test_key_open_by_default_only_four_endpoints(env):
    anon = second_client(env)
    for method, path, body in KEY_CALLS:
        r = _key_call(anon, method, path, body, API_KEY)
        assert 200 <= r.status_code < 300, (path, r.status_code, r.text)
    for method, path, body in (("GET", "/api/v1/leaderboard", None),
                               ("PUT", "/api/v1/matches/1/positions", {"positions": {}}),
                               ("PUT", "/api/v1/matches/1/items", {"items": {}}),
                               ("GET", "/api/v1/matches/1", None)):
        r = anon.request(method, path, json=body, headers={"X-API-Key": API_KEY})
        assert r.status_code == 401, (path, r.status_code)


def test_key_closed_is_401_everywhere_in_that_group_only(env):
    set_key_open(env, "main", False)
    anon = second_client(env)
    for method, path, body in KEY_CALLS:
        r = _key_call(anon, method, path, body, API_KEY, game="closed-1")
        assert r.status_code == 401, (path, r.status_code)
        assert r.json()["detail"] == "Bu grupta API anahtarı kapalı; hesabınızla giriş yapın."
    # Oturumla birlikte gönderilen kapalı anahtar da geçersizdir.
    r = env.get("/api/v1/players", headers={**user_headers(MEMBER_TOKEN), "X-API-Key": API_KEY})
    assert r.status_code == 401
    # Oturum yolu etkilenmez.
    assert env.get("/api/v1/players", headers=user_headers(MEMBER_TOKEN)).status_code == 200
    # Diğer grubun anahtarı açık kalır.
    for method, path, body in KEY_CALLS:
        r = _key_call(anon, method, path, body, G2_KEY, game="g2-open")
        assert 200 <= r.status_code < 300, (path, r.status_code)
    # Yeniden açılınca geçer.
    set_key_open(env, "main", True)
    assert _key_call(anon, "GET", "/api/v1/players", None, API_KEY).status_code == 200


def test_settings_validation(env):
    r = env.put("/api/v1/sys/groups/main/settings", json={}, headers=XRW)
    assert r.status_code == 422
    r = env.put("/api/v1/sys/groups/yok/settings", json={"key_ingest_open": False},
                headers=XRW)
    assert r.status_code == 404


def test_key_without_control_db_is_open_and_creates_no_file(monkeypatch, tmp_path):
    """Şalter satırı da control.db de yoksa anahtar AÇIK; okuma dosya oluşturmaz."""
    from conftest import make_payload

    with account_app(monkeypatch, tmp_path) as c:
        r = c.post("/api/v1/ingest/match", json=make_payload("nocontrol"),
                   headers={"X-API-Key": API_KEY})
        assert r.status_code == 201
        assert c.get("/api/v1/players", headers={"X-API-Key": API_KEY}).status_code == 200
    assert not (data_dir(tmp_path) / "control.db").exists()


def test_invite_accepted_member_role_flow_with_cookie(env):
    """Çerezli gerçek hesap: atanınca Yönetim uçları açılır."""
    c2 = second_client(env)
    inv = make_invite(env, 5)  # puuid-04
    assert accept(c2, invite_token(inv), email="p4@example.test",
                  password=PW).status_code == 201
    pid = c2.get("/api/v1/auth/me").json()["profile_id"]
    assert c2.post("/api/v1/admin/replay", headers=group_headers()).status_code == 403
    assert grant(env, "main", pid).status_code == 204
    assert c2.post("/api/v1/admin/replay", headers=group_headers()).status_code == 200
