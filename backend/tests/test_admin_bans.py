"""GÖREV 41 dilim A — engelleme ve engelleme başvurusu (admin_contract §6/§7).

- `access`: doğru şifrede giriş/cihaz girişi 403 (başarısız deneme SAYILMAZ),
  yanlış şifrede bugünkü 401; mevcut web + cihaz oturumları 401; engel kalkınca
  aynı oturumlar yeniden geçerli; sıfırlama isteği yine 204.
- `submit`: bu dilimde yalnız kaydedilir/listelenir (giriş etkilenmez).
- Süper yönetici engellenemez (422); aynı türde etkin engel varken 409.
- Başvuru akışı: grup admini açar → süper yönetici kabul eder / reddeder.
- Grup admini hiçbir yanıtta e-posta görmez.
"""
from __future__ import annotations

import pytest
from acct_helpers import (G2_KEY, PW, XRW, account_app, accept, bootstrap_sysadmin, data_dir,
                          group_headers, invite_token, make_invite, second_client, seed_g2,
                          seed_main)
from conftest import install_session

ADMIN_EMAIL = "admin@example.test"
P1_EMAIL = "p1@example.test"


def _member(c, player_id: int, email: str):
    """Davetle gerçek (şifreli) hesap; çerezli ayrı istemci + profile_id."""
    c2 = second_client(c)
    inv = make_invite(c, player_id)
    assert accept(c2, invite_token(inv), email=email, password=PW).status_code == 201
    return c2, c2.get("/api/v1/auth/me").json()["profile_id"]


@pytest.fixture
def env(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY}) as c:
        seed_main(c, tmp_path)
        seed_g2(c)
        c.sys_id = bootstrap_sysadmin(c, email=ADMIN_EMAIL)
        c.tmp = tmp_path
        yield c


def ban(c, profile_id, kind="access", reason="hile"):
    return c.post("/api/v1/sys/bans", json={"profile_id": profile_id, "kind": kind,
                                            "reason": reason}, headers=XRW)


# ── access engeli ──────────────────────────────────────────────────────────

def test_access_ban_blocks_login_and_invalidates_sessions_until_lifted(env, monkeypatch):
    from app import deps

    c2, pid = _member(env, 2, P1_EMAIL)
    device = c2.post("/api/v1/auth/device-login",
                     json={"email": P1_EMAIL, "password": PW, "label": "Ali-PC"}).json()["token"]
    dev = {"Authorization": f"Bearer {device}", "X-Group": "main"}
    other = second_client(env)
    assert c2.get("/api/v1/auth/me").status_code == 200
    assert other.get("/api/v1/players", headers=dev).status_code == 200

    r = ban(env, pid)
    assert r.status_code == 201, r.text
    ban_id = r.json()["id"]

    # Mevcut web ve cihaz oturumları geçersiz (401).
    assert c2.get("/api/v1/auth/me").status_code == 401
    assert c2.get("/api/v1/players", headers={"X-Group": "main"}).status_code == 401
    assert other.get("/api/v1/players", headers=dev).status_code == 401
    assert other.get("/api/v1/profiles/1", headers=dev).status_code == 401

    # Doğru şifre: 403 (başarısız deneme sayılmaz — sınır 1'de bile 429 gelmez).
    monkeypatch.setattr(deps, "AUTH_FAIL_LIMIT", 1)
    fresh = second_client(env)
    for _ in range(3):
        r = fresh.post("/api/v1/auth/login", json={"email": P1_EMAIL, "password": PW})
        assert r.status_code == 403, r.text
        assert r.json()["detail"] == "Bu hesap askıya alındı."
        assert "set-cookie" not in r.headers
        r = fresh.post("/api/v1/auth/device-login",
                       json={"email": P1_EMAIL, "password": PW, "label": "x"})
        assert r.status_code == 403
    assert len(deps.auth_limiter) == 0
    # Sıfırlama isteği yine ayırt edilemez 204.
    deps.reset_auth_rate_limit()
    r = fresh.post("/api/v1/auth/password/reset-request", json={"email": P1_EMAIL})
    assert r.status_code == 204
    # Yanlış şifre: bugünkü 401 (engel sızmaz).
    deps.reset_auth_rate_limit()
    r = fresh.post("/api/v1/auth/login", json={"email": P1_EMAIL, "password": "yanlis-123"})
    assert r.status_code == 401
    assert r.json()["detail"] == "E-posta veya şifre hatalı."

    # /sys/accounts: etkin engel listelenir, etkin oturum sayısı 0.
    acct = next(a for a in env.get("/api/v1/sys/accounts").json() if a["profile_id"] == pid)
    assert [b["id"] for b in acct["bans"]] == [ban_id]
    assert acct["active_sessions"] == {"web": 0, "device": 0}

    # Engel kalkınca AYNI oturumlar yeniden geçerli.
    assert env.delete(f"/api/v1/sys/bans/{ban_id}", headers=XRW).status_code == 204
    assert c2.get("/api/v1/auth/me").status_code == 200
    assert other.get("/api/v1/players", headers=dev).status_code == 200
    deps.reset_auth_rate_limit()
    assert fresh.post("/api/v1/auth/login",
                      json={"email": P1_EMAIL, "password": PW}).status_code == 204
    acct = next(a for a in env.get("/api/v1/sys/accounts").json() if a["profile_id"] == pid)
    assert acct["bans"] == []
    assert acct["active_sessions"]["device"] == 1
    # Kaldırma idempotent; bilinmeyen id 404.
    assert env.delete(f"/api/v1/sys/bans/{ban_id}", headers=XRW).status_code == 204
    assert env.delete("/api/v1/sys/bans/999", headers=XRW).status_code == 404


def test_submit_ban_does_not_block_access(env):
    c2, pid = _member(env, 2, P1_EMAIL)
    assert ban(env, pid, kind="submit").status_code == 201
    assert c2.get("/api/v1/auth/me").status_code == 200
    assert c2.get("/api/v1/players", headers={"X-Group": "main"}).status_code == 200


def test_ban_rules(env):
    _c2, pid = _member(env, 2, P1_EMAIL)
    r = ban(env, env.sys_id)
    assert r.status_code == 422
    assert r.json()["detail"] == "Süper yönetici engellenemez."
    assert ban(env, pid, kind="submit").status_code == 201
    r = ban(env, pid, kind="submit")
    assert r.status_code == 409
    # Farklı tür ayrı engeldir.
    assert ban(env, pid, kind="access").status_code == 201
    assert ban(env, pid, kind="sil").status_code == 422
    assert ban(env, pid, kind="submit", reason="   ").status_code == 422
    assert ban(env, 9999).status_code == 404


def test_sys_bans_listing_and_filter(env):
    _c2, pid = _member(env, 2, P1_EMAIL)
    first = ban(env, pid, kind="submit").json()["id"]
    second = ban(env, pid, kind="access").json()["id"]
    env.delete(f"/api/v1/sys/bans/{first}", headers=XRW)
    all_rows = env.get("/api/v1/sys/bans").json()
    assert [b["id"] for b in all_rows] == [second, first]
    row = all_rows[0]
    assert set(row) == {"id", "profile_id", "display_name", "email", "kind", "reason",
                        "created_at", "lifted_at"}
    assert row["email"] == P1_EMAIL and row["display_name"] == "Player1"
    assert [b["id"] for b in env.get("/api/v1/sys/bans?active=1").json()] == [second]
    assert [b["id"] for b in env.get("/api/v1/sys/bans?active=0").json()] == [first]


# ── Engelleme başvurusu ────────────────────────────────────────────────────

@pytest.fixture
def req_env(env):
    """main'in admini (çerezli gerçek hesap, oyuncu 2) + hedef üyeler."""
    admin_c, admin_id = _member(env, 2, P1_EMAIL)
    assert env.put(f"/api/v1/sys/groups/main/admins/{admin_id}",
                   headers=XRW).status_code == 204
    control = data_dir(env.tmp) / "control.db"
    env.admin_c, env.admin_id = admin_c, admin_id
    env.target_id = install_session(control, "g41-target", sysadmin=False,
                                    puuids=("puuid-02",), email="hedef@example.test")
    env.target2_id = install_session(control, "g41-target2", sysadmin=False,
                                     puuids=("puuid-03",), email="hedef2@example.test")
    env.outsider_id = install_session(control, "g41-out", sysadmin=False,
                                      puuids=("yok-puuid",), email="disari@example.test")
    return env


def open_request(c, profile_id, kind="access", reason="uydurma maç gönderiyor"):
    return c.post("/api/v1/admin/ban-requests",
                  json={"profile_id": profile_id, "kind": kind, "reason": reason},
                  headers=group_headers("main"))


def test_ban_request_accept_flow(req_env):
    env = req_env
    target_dev = {"Authorization": "Bearer g41-target", "X-Group": "main"}
    assert env.get("/api/v1/players", headers=target_dev).status_code == 200

    r = open_request(env.admin_c, env.target_id)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert open_request(env.admin_c, env.target_id, kind="submit").status_code == 409

    listed = env.get("/api/v1/sys/ban-requests?status=open").json()
    assert len(listed) == 1
    item = listed[0]
    assert item["id"] == rid and item["group"] == "main" and item["status"] == "open"
    assert item["target"] == {"profile_id": env.target_id, "display_name": "Player2",
                              "email": "hedef@example.test"}
    assert item["requested_by"] == {"profile_id": env.admin_id, "display_name": "Player1"}

    r = env.post(f"/api/v1/sys/ban-requests/{rid}/accept", headers=XRW)
    assert r.status_code == 201, r.text
    ban_id = r.json()["ban_id"]
    active = env.get("/api/v1/sys/bans?active=1").json()
    assert [(b["id"], b["profile_id"], b["kind"]) for b in active] == [
        (ban_id, env.target_id, "access")]
    assert active[0]["reason"] == "uydurma maç gönderiyor"
    # Engel etkin: hedefin cihaz oturumu artık geçersiz.
    assert env.get("/api/v1/players", headers=target_dev).status_code == 401
    # Sonuçlanmış başvuru 409.
    assert env.post(f"/api/v1/sys/ban-requests/{rid}/accept", headers=XRW).status_code == 409
    assert env.post(f"/api/v1/sys/ban-requests/{rid}/dismiss", headers=XRW).status_code == 409
    assert env.get("/api/v1/sys/ban-requests?status=open").json() == []
    # Admin listesinde durum güncel; kapandıktan sonra aynı hedefe yeni başvuru açılabilir.
    mine = env.admin_c.get("/api/v1/admin/ban-requests", headers={"X-Group": "main"}).json()
    assert [(m["id"], m["status"]) for m in mine] == [(rid, "accepted")]
    assert mine[0]["decided_at"] is not None


def test_ban_request_dismiss_and_kind_override(req_env):
    env = req_env
    rid = open_request(env.admin_c, env.target_id).json()["id"]
    assert env.post(f"/api/v1/sys/ban-requests/{rid}/dismiss", headers=XRW).status_code == 204
    assert env.get("/api/v1/sys/bans").json() == []
    assert env.post(f"/api/v1/sys/ban-requests/{rid}/dismiss", headers=XRW).status_code == 409
    assert env.post("/api/v1/sys/ban-requests/999/dismiss", headers=XRW).status_code == 404
    assert [r["status"] for r in env.get("/api/v1/sys/ban-requests").json()] == ["dismissed"]

    rid2 = open_request(env.admin_c, env.target2_id, kind="access").json()["id"]
    r = env.post(f"/api/v1/sys/ban-requests/{rid2}/accept", json={"kind": "submit"},
                 headers=XRW)
    assert r.status_code == 201
    assert [b["kind"] for b in env.get("/api/v1/sys/bans").json()] == ["submit"]
    bad = open_request(env.admin_c, env.target_id).json()["id"]
    assert env.post(f"/api/v1/sys/ban-requests/{bad}/accept", json={"kind": "x"},
                    headers=XRW).status_code == 422
    assert env.get("/api/v1/sys/ban-requests?status=bozuk").status_code == 422


def test_accept_conflicts_with_existing_active_ban(req_env):
    env = req_env
    assert ban(env, env.target_id, kind="access").status_code == 201
    rid = open_request(env.admin_c, env.target_id, kind="access").json()["id"]
    r = env.post(f"/api/v1/sys/ban-requests/{rid}/accept", headers=XRW)
    assert r.status_code == 409
    # Başvuru açık kalır.
    assert [x["status"] for x in env.get("/api/v1/sys/ban-requests").json()] == ["open"]


def test_ban_request_target_rules(req_env):
    env = req_env
    r = open_request(env.admin_c, env.sys_id)
    assert r.status_code == 422 and r.json()["detail"] == "Süper yönetici engellenemez."
    r = open_request(env.admin_c, env.outsider_id)
    assert r.status_code == 422 and r.json()["detail"] == "Hedef bu grubun kayıtlı üyesi değil."
    assert open_request(env.admin_c, 9999).status_code == 422
    assert open_request(env.admin_c, env.target_id, kind="sil").status_code == 422
    assert open_request(env.admin_c, env.target_id, reason="").status_code == 422
    # Admin olmayan üye başvuru açamaz.
    r = env.post("/api/v1/admin/ban-requests",
                 json={"profile_id": env.target2_id, "kind": "submit", "reason": "x"},
                 headers={"Authorization": "Bearer g41-target", "X-Group": "main"})
    assert r.status_code == 403


def test_group_admin_sees_only_own_group_and_never_email(req_env):
    env = req_env
    open_request(env.admin_c, env.target_id)
    # Süper yönetici g2'de ayrı bir başvuru açar (örtük admin).
    r = env.post("/api/v1/admin/ban-requests",
                 json={"profile_id": env.target2_id, "kind": "submit", "reason": "g2"},
                 headers=group_headers("g2"))
    assert r.status_code == 201
    r = env.admin_c.get("/api/v1/admin/ban-requests", headers={"X-Group": "main"})
    assert r.status_code == 200
    rows = r.json()
    assert len(rows) == 1
    assert set(rows[0]) == {"id", "target", "kind", "reason", "status", "created_at",
                            "decided_at"}
    assert rows[0]["target"] == {"profile_id": env.target_id, "display_name": "Player2"}
    assert "@" not in r.text
    # Oluşturma yanıtında da e-posta yok.
    r = open_request(env.admin_c, env.target2_id)
    assert r.status_code == 201 and "@" not in r.text
