"""GÖREV 41 dilim C — sıfırdan kurulum: bağsız süper yönetici + `/sys/ban-requests`
`decided_at`.

`create-sysadmin`'de `--group`/`--player-id` isteğe bağlıdır (ikisi birlikte ya da
hiçbiri). Bağsız süper yönetici her grubun örtük adminidir (onay verir) ama maç
GÖNDEREMEZ (gönderen maçta olmalı); oyuncusunu davetle bağlayınca gönderebilir.
Gerçek ingest davranışı sınandığı için `raw_ingest`.
"""
from __future__ import annotations

import io
import re

import pytest
from acct_helpers import (API_KEY, G2_KEY, PW, XRW, account_app, control_rows, data_dir,
                          group_headers, invite_token, login, make_invite)
from conftest import install_session, make_role_payload

pytestmark = pytest.mark.raw_ingest

EMAIL = "kurucu@example.test"
INGEST = "/api/v1/ingest/match"


def _bootstrap_unlinked(c) -> int:
    """Bağsız create-sysadmin → şifre belirle → giriş (çerez c'de)."""
    from app.cli import create_sysadmin

    buf = io.StringIO()
    account_id = create_sysadmin(EMAIL, out=buf)
    assert "bağlı DEĞİL" in buf.getvalue()
    token = re.search(r"#sifirla=(\S+)", buf.getvalue()).group(1)
    r = c.post("/api/v1/auth/password/reset", json={"token": token, "new_password": PW})
    assert r.status_code == 204, r.text
    login(c, EMAIL)
    return account_id


def _key_submit(c, payload) -> int:
    from fastapi.testclient import TestClient

    r = TestClient(c.app).post(INGEST, json=payload, headers={"X-API-Key": API_KEY})
    assert r.status_code == 201 and r.json()["status"] == "pending", r.text
    return r.json()["submission_id"]


def test_cli_unlinked_and_pair_rule(monkeypatch, tmp_path, capsys):
    from app import cli

    with account_app(monkeypatch, tmp_path):
        # Boş sistem: hiçbir grupta oyuncu yok.
        for args in (["--group", "main"], ["--player-id", "1"]):
            assert cli.main(["create-sysadmin", "--email", EMAIL, *args]) == 1
            assert "birlikte" in capsys.readouterr().err
        assert not (data_dir(tmp_path) / "control.db").exists() or control_rows(
            tmp_path, "SELECT COUNT(*) FROM accounts") == [(0,)]
        assert cli.main(["create-sysadmin", "--email", EMAIL]) == 0
        assert "#sifirla=" in capsys.readouterr().out
        assert control_rows(tmp_path, "SELECT email, is_sysadmin FROM accounts") == [(EMAIL, 1)]
        assert control_rows(tmp_path, "SELECT COUNT(*) FROM account_links") == [(0,)]


def test_unlinked_sysadmin_full_bootstrap_flow(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY}) as c:
        pid = _bootstrap_unlinked(c)
        me = c.get("/api/v1/auth/me").json()
        assert me["profile_id"] == pid and me["links"] == []
        assert me["groups"] == [
            {"name": "main", "label": "main", "player_id": None, "display_name": None,
             "is_admin": True},
            {"name": "g2", "label": "g2", "player_id": None, "display_name": None,
             "is_admin": True},
        ]
        # İlk maç anahtarla gelir (pending); bağsız süper yönetici onaylar.
        sid = _key_submit(c, make_role_payload("first-1", played_at="2026-08-10T20:00:00Z"))
        r = c.post(f"/api/v1/admin/submissions/{sid}/approve", headers=group_headers())
        assert r.status_code == 200, r.text
        assert len(c.get("/api/v1/players", headers={"X-Group": "main"}).json()) == 10
        # Maç gönderemez: kural 5, istisna yok.
        payload = make_role_payload("own-1", played_at="2026-08-11T20:00:00Z")
        r = c.post(INGEST, json=payload, headers=group_headers())
        assert r.status_code == 403
        assert r.json()["detail"] == "Yalnız kendi oynadığın maçı gönderebilirsin."
        # Kendi oyuncusunu (oyuncu 1, "abc-123-...") davetle bağlar (oturum açıkken).
        inv = make_invite(c, 1)
        r = c.post("/api/v1/auth/invite/accept", json={"token": invite_token(inv)},
                   headers=XRW)
        assert r.status_code == 204, r.text
        me = c.get("/api/v1/auth/me").json()
        assert me["links"][0]["puuid"] == "abc-123-..."
        assert me["groups"][0]["player_id"] == 1
        # Artık gönderebilir; süper yönetici olduğu için otomatik onaylanır.
        r = c.post(INGEST, json=payload, headers=group_headers())
        assert r.status_code == 201, r.text
        assert r.json()["status"] == "approved" and r.json()["match_id"] is not None


def test_sys_ban_requests_decided_at(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path) as c:
        _bootstrap_unlinked(c)
        _approve = _key_submit(c, make_role_payload("seed-1"))
        assert c.post(f"/api/v1/admin/submissions/{_approve}/approve",
                      headers=group_headers()).status_code == 200
        control = data_dir(tmp_path) / "control.db"
        targets = [install_session(control, f"g41c-{i}", sysadmin=False, puuids=(p,))
                   for i, p in enumerate(("puuid-01", "puuid-02"))]
        rids = []
        for target in targets:
            r = c.post("/api/v1/admin/ban-requests",
                       json={"profile_id": target, "kind": "submit", "reason": "x"},
                       headers=group_headers())
            assert r.status_code == 201, r.text
            rids.append(r.json()["id"])
        rows = c.get("/api/v1/sys/ban-requests").json()
        assert [x["decided_at"] for x in rows] == [None, None]
        assert c.post(f"/api/v1/sys/ban-requests/{rids[0]}/dismiss",
                      headers=XRW).status_code == 204
        rows = {x["id"]: x for x in c.get("/api/v1/sys/ban-requests").json()}
        assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", rows[rids[0]]["decided_at"])
        assert rows[rids[1]]["decided_at"] is None
        assert c.get("/api/v1/sys/ban-requests?status=open").json()[0]["decided_at"] is None
