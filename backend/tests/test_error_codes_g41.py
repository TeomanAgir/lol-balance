"""GÖREV 41 dilim E — makine-okur hata kodları (admin_contract §4.8).

Altı ret `detail`'in YANINDA sabit `code` taşır; durum kodu, `detail` ve
başlıklar değişmez. Diğer hata yanıtlarında `code` alanı yoktur.
"""
from __future__ import annotations

import pytest
from acct_helpers import (API_KEY, G2_KEY, PW, XRW, account_app, accept, bootstrap_sysadmin,
                          data_dir, invite_token, make_invite, second_client)
from conftest import install_session, make_role_payload, web_session_headers
from test_submissions import seed

pytestmark = pytest.mark.raw_ingest

INGEST = "/api/v1/ingest/match"
MEMBER = "ec-member"   # puuid-01 → main + g2'de değil (g2 ayrı puuid'ler)


@pytest.fixture
def env(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY}) as c:
        c.tmp = tmp_path
        seed(c, make_role_payload("ec-1", played_at="2026-08-10T20:00:00Z"))
        g2 = make_role_payload("ec-g2")
        for i, p in enumerate(g2["participants"]):
            p["puuid"], p["riot_id"] = f"g2-puuid-{i}", f"G2P{i}#FAKE"
        seed(c, g2, key=G2_KEY, group_db=data_dir(tmp_path) / "group_g2.db")
        c.sys_id = bootstrap_sysadmin(c)
        c.member_id = install_session(data_dir(tmp_path) / "control.db", MEMBER,
                                      sysadmin=False, puuids=("puuid-01",), kind="web")
        yield c


def member(group="main"):
    return {**web_session_headers(MEMBER), "X-Group": group}


def assert_coded(r, status, code, detail):
    assert r.status_code == status, r.text
    assert r.json() == {"detail": detail, "code": code}
    # Mevcut başlıklar bozulmaz (önbellek yalıtımı).
    assert r.headers["cache-control"] == "no-store"
    assert "x-group" in r.headers["vary"].lower()


def test_not_participant(env):
    payload = make_role_payload("ec-x")
    payload["participants"][1]["puuid"] = "baskasi"
    assert_coded(env.post(INGEST, json=payload, headers=member()), 403, "not_participant",
                 "Yalnız kendi oynadığın maçı gönderebilirsin.")


def test_submit_banned(env):
    assert env.post("/api/v1/sys/bans", json={"profile_id": env.member_id, "kind": "submit",
                                              "reason": "x"}, headers=XRW).status_code == 201
    assert_coded(env.post(INGEST, json=make_role_payload("ec-b"), headers=member()), 403,
                 "submit_banned", "Bu hesabın maç göndermesi engellendi.")


def test_account_suspended(env):
    c2 = second_client(env)
    assert accept(c2, invite_token(make_invite(env, 3)), email="p2@example.test",
                  password=PW).status_code == 201
    pid = c2.get("/api/v1/auth/me").json()["profile_id"]
    assert env.post("/api/v1/sys/bans", json={"profile_id": pid, "kind": "access",
                                              "reason": "x"}, headers=XRW).status_code == 201
    fresh = second_client(env)
    for path, body in (("/api/v1/auth/login", {}), ("/api/v1/auth/device-login",
                                                    {"label": "pc"})):
        r = fresh.post(path, json={"email": "p2@example.test", "password": PW, **body})
        assert r.status_code == 403
        assert r.json() == {"detail": "Bu hesap askıya alındı.", "code": "account_suspended"}


def test_not_group_member_and_not_group_admin(env):
    assert_coded(env.get("/api/v1/players", headers=member("g2")), 403, "not_group_member",
                 "Bu grubun üyesi değilsiniz.")
    assert_coded(env.get("/api/v1/admin/ping", headers=member()), 403, "not_group_admin",
                 "Bu işlem grup yöneticisine özeldir.")


def test_key_closed(env):
    from fastapi.testclient import TestClient

    assert env.put("/api/v1/sys/groups/main/settings", json={"key_ingest_open": False},
                   headers=XRW).status_code == 204
    anon = TestClient(env.app)
    assert_coded(anon.get("/api/v1/players", headers={"X-API-Key": API_KEY}), 401,
                 "key_closed", "Bu grupta API anahtarı kapalı; hesabınızla giriş yapın.")
    assert_coded(anon.post(INGEST, json=make_role_payload("ec-k"),
                           headers={"X-API-Key": API_KEY}), 401, "key_closed",
                 "Bu grupta API anahtarı kapalı; hesabınızla giriş yapın.")


def test_other_errors_have_no_code(env):
    from fastapi.testclient import TestClient

    anon = TestClient(env.app)
    bad = make_role_payload("ec-422")
    bad["participants"] = bad["participants"][:9]
    responses = [
        (anon.get("/api/v1/players", headers={"X-Group": "main"}), 401),      # oturum yok
        (anon.get("/api/v1/players", headers={"X-API-Key": "yanlis"}), 401),  # bozuk anahtar
        (anon.post("/api/v1/auth/login", json={"email": "x@example.test",
                                               "password": "yanlis-123"}), 401),
        (env.get("/api/v1/matches/9999", headers=member()), 404),
        (env.get("/api/v1/players", headers={"X-Group": "yok", **XRW}), 404),
        (env.post(INGEST, json=bad, headers=member()), 422),
        (env.post(INGEST, json={"bozuk": True}, headers=member()), 422),
        (env.post("/api/v1/sys/bans", json={"profile_id": env.sys_id, "kind": "submit",
                                            "reason": "x"}, headers=XRW), 422),
    ]
    for r, status in responses:
        assert r.status_code == status, r.text
        assert set(r.json()) == {"detail"}, r.json()
