"""GÖREV 41 dilim A — denetim günlüğü, süper yönetici okuma uçları, migration'lar
(admin_contract §2/§7/§8).
"""
from __future__ import annotations

import shutil
import sqlite3

import pytest
from acct_helpers import (G2_KEY, XRW, account_app, bootstrap_sysadmin, control_rows,
                          data_dir, group_headers, make_invite, seed_g2, seed_main)
from conftest import install_session

ADMIN_EMAIL = "admin@example.test"


@pytest.fixture
def env(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY}) as c:
        seed_main(c, tmp_path)
        seed_g2(c)
        c.sys_id = bootstrap_sysadmin(c, email=ADMIN_EMAIL)
        c.member_id = install_session(data_dir(tmp_path) / "control.db", "g41-audit-member",
                                      sysadmin=False, puuids=("puuid-01",),
                                      email="uye@example.test")
        c.tmp = tmp_path
        yield c


def _actions(c, **params) -> list[str]:
    r = c.get("/api/v1/sys/audit", params=params)
    assert r.status_code == 200, r.text
    return [row["action"] for row in r.json()]


def test_group_actions_are_audited(env):
    h = group_headers("main")
    assert env.post("/api/v1/players", json={"display_name": "Elle"}, headers=h).status_code == 201
    assert env.patch("/api/v1/players/11", json={"display_name": "Elle2"},
                     headers=h).status_code == 200
    assert env.post("/api/v1/matches/1/void", headers=h).status_code == 200
    assert env.post("/api/v1/matches/1/unvoid", headers=h).status_code == 200
    assert env.put("/api/v1/matches/1/positions", json={"positions": {"1": "TOP"}},
                   headers=h).status_code == 200
    assert env.put("/api/v1/matches/1/items", json={"items": {"1": [3031]}},
                   headers=h).status_code == 200
    assert env.post("/api/v1/admin/replay", headers=h).status_code == 200
    # Başarısız istek günlüğe düşmez.
    assert env.post("/api/v1/matches/999/void", headers=h).status_code == 404

    rows = env.get("/api/v1/sys/audit", params={"group": "main"}).json()
    assert [r["action"] for r in rows] == [
        "admin.replay", "match.items", "match.positions", "match.unvoid", "match.void",
        "player.rename", "player.create"]
    by_action = {r["action"]: r for r in rows}
    assert by_action["match.void"]["target"] == "match:1"
    assert by_action["match.positions"]["detail"]["positions"] == {"1": "TOP"}
    assert by_action["player.rename"]["detail"] == {"from": "Manuel", "to": "Elle2"}
    assert by_action["player.rename"]["target"] == "player:11"
    for r in rows:
        assert r["group"] == "main"
        assert r["actor"] == {"profile_id": env.sys_id, "display_name": "Teoman"}
        assert r["at"].endswith("Z")
    assert set(rows[0]) == {"id", "at", "group", "action", "target", "detail", "actor"}


def test_sys_actions_are_audited_without_emails_or_tokens(env):
    inv = make_invite(env, 3, email="davetli@example.test")
    env.post("/api/v1/sys/invites/bulk", json={"group": "main"}, headers=XRW)
    env.delete(f"/api/v1/sys/invites/{inv['id']}", headers=XRW)
    reset = env.post(f"/api/v1/sys/accounts/{env.member_id}/reset-link", headers=XRW).json()
    env.put(f"/api/v1/sys/groups/main/admins/{env.member_id}", headers=XRW)
    env.delete(f"/api/v1/sys/groups/main/admins/{env.member_id}", headers=XRW)
    env.put("/api/v1/sys/groups/g2/settings", json={"key_ingest_open": False}, headers=XRW)
    ban_id = env.post("/api/v1/sys/bans", json={"profile_id": env.member_id, "kind": "submit",
                                                "reason": "deneme"}, headers=XRW).json()["id"]
    env.delete(f"/api/v1/sys/bans/{ban_id}", headers=XRW)
    rid = env.post("/api/v1/admin/ban-requests",
                   json={"profile_id": env.member_id, "kind": "access", "reason": "r"},
                   headers=group_headers("main")).json()["id"]
    env.post(f"/api/v1/sys/ban-requests/{rid}/dismiss", headers=XRW)
    rid = env.post("/api/v1/admin/ban-requests",
                   json={"profile_id": env.member_id, "kind": "submit", "reason": "r2"},
                   headers=group_headers("main")).json()["id"]
    env.post(f"/api/v1/sys/ban-requests/{rid}/accept", headers=XRW)

    assert _actions(env) == [
        "ban_request.accept", "ban.create", "ban_request.create", "ban_request.dismiss",
        "ban_request.create", "ban.lift", "ban.create", "group.settings",
        "group.admin_revoke", "group.admin_grant", "account.reset_link", "invite.revoke",
        "invite.bulk", "invite.create"]
    raw = control_rows(env.tmp, "SELECT group_name, action, target, detail_json FROM audit_log")
    text = repr(raw)
    for secret in ("@", reset["url"].split("=", 1)[1], inv["url"].split("=", 1)[1]):
        assert secret not in text
    groups = {action: group for group, action, _t, _d in raw}
    assert groups["invite.create"] == "main"
    assert groups["group.settings"] == "g2"
    assert groups["account.reset_link"] is None and groups["ban.create"] is None
    assert groups["ban_request.accept"] == "main"


def test_audit_filters_and_paging(env):
    h = group_headers("main")
    for i in range(5):
        env.post("/api/v1/players", json={"display_name": f"P{i}"}, headers=h)
    env.post("/api/v1/admin/replay", headers=group_headers("g2"))
    assert _actions(env, group="g2") == ["admin.replay"]
    assert _actions(env, action="player.create") == ["player.create"] * 5
    first = env.get("/api/v1/sys/audit", params={"limit": 2}).json()
    assert len(first) == 2
    nxt = env.get("/api/v1/sys/audit", params={"limit": 10, "before": first[-1]["id"]}).json()
    ids = [r["id"] for r in first + nxt]
    assert ids == sorted(ids, reverse=True) and len(ids) == len(set(ids)) == 6
    assert env.get("/api/v1/sys/audit", params={"limit": 0}).status_code == 422
    assert env.get("/api/v1/sys/audit", params={"limit": 101}).status_code == 422


def test_audit_write_failure_does_not_break_request(env, monkeypatch, caplog):
    from app.services import audit

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(audit, "_write", boom)
    r = env.post("/api/v1/players", json={"display_name": "Kalir"},
                 headers=group_headers("main"))
    assert r.status_code == 201
    r = env.post("/api/v1/sys/bans", json={"profile_id": env.member_id, "kind": "submit",
                                           "reason": "x"}, headers=XRW)
    assert r.status_code == 201
    assert control_rows(env.tmp, "SELECT COUNT(*) FROM audit_log") == [(0,)]
    assert "Audit log write skipped" in caplog.text


# ── /sys/overview, /sys/accounts ───────────────────────────────────────────

def test_overview_shape_and_counts(env):
    env.put(f"/api/v1/sys/groups/main/admins/{env.member_id}", headers=XRW)
    env.put("/api/v1/sys/groups/g2/settings", json={"key_ingest_open": False}, headers=XRW)
    env.post("/api/v1/sys/bans", json={"profile_id": env.member_id, "kind": "submit",
                                       "reason": "x"}, headers=XRW)
    body = env.get("/api/v1/sys/overview").json()
    assert set(body) == {"groups", "totals"}
    main, g2 = body["groups"]
    assert set(main) == {"name", "label", "players", "registered", "matches", "pending",
                         "rejected", "last_match_at", "key_ingest_open", "admins"}
    assert main["name"] == "main" and g2["name"] == "g2"
    assert main["players"] == 12 and g2["players"] == 10
    assert main["registered"] == 2  # sistem yöneticisi (oyuncu 1) + üye (oyuncu 2)
    assert main["matches"] == {"valid": 1, "void": 0, "roulette": 0}
    assert main["pending"] == 0 and main["rejected"] == 0
    assert main["last_match_at"] == "2026-08-11T20:41:03Z"
    assert main["key_ingest_open"] is True and g2["key_ingest_open"] is False
    assert main["admins"] == [{"profile_id": env.member_id, "display_name": "Player1"}]
    assert g2["admins"] == []
    assert body["totals"] == {"accounts": 2, "active_bans": 1, "open_ban_requests": 0}


def test_accounts_listing(env):
    env.put(f"/api/v1/sys/groups/g2/admins/{env.member_id}", headers=XRW)
    rows = env.get("/api/v1/sys/accounts").json()
    assert [r["profile_id"] for r in rows] == [env.sys_id, env.member_id]
    sys_row, member = rows
    assert set(member) == {"profile_id", "email", "is_sysadmin", "created_at",
                           "last_login_at", "links", "groups", "bans", "active_sessions"}
    assert member["email"] == "uye@example.test" and member["is_sysadmin"] is False
    assert member["links"] == [{"puuid": "puuid-01", "riot_id": "Player1#TR1"}]
    assert [(g["name"], g["player_id"], g["is_admin"]) for g in member["groups"]] == [
        ("main", 2, False), ("g2", 2, True)]
    assert member["active_sessions"] == {"web": 0, "device": 1}
    assert sys_row["is_sysadmin"] is True and sys_row["last_login_at"] is not None
    assert {g["is_admin"] for g in sys_row["groups"]} == {True}
    assert sys_row["active_sessions"]["web"] >= 1


# ── Migration'lar ──────────────────────────────────────────────────────────

def _partial_control(tmp_path, names):
    from app.db import CONTROL_MIGRATIONS_DIR, run_migrations

    part = tmp_path / "partial_migrations"
    part.mkdir()
    for name in names:
        shutil.copy(CONTROL_MIGRATIONS_DIR / name, part / name)
    path = tmp_path / "data" / "control.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    assert run_migrations(str(path), part) == list(names)
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("INSERT INTO accounts (email, password_hash) VALUES ('eski@example.test', '!')")
    conn.close()
    return path


@pytest.mark.parametrize("applied", [["0001_accounts.sql"],
                                     ["0001_accounts.sql", "0002_invite_riot_id.sql"]])
def test_0003_applies_on_top_of_live_control_db(tmp_path, applied):
    from app.db import CONTROL_MIGRATIONS_DIR, run_migrations

    path = _partial_control(tmp_path, applied)
    expected = sorted(p.name for p in CONTROL_MIGRATIONS_DIR.glob("*.sql") if p.name not in applied)
    assert "0003_admin.sql" in expected
    assert run_migrations(str(path), CONTROL_MIGRATIONS_DIR) == expected
    conn = sqlite3.connect(path)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"group_admins", "bans", "ban_requests", "audit_log", "group_settings"} <= tables
    assert conn.execute("SELECT email FROM accounts").fetchall() == [("eski@example.test",)]
    conn.close()
    assert run_migrations(str(path), CONTROL_MIGRATIONS_DIR) == []


def test_startup_upgrades_existing_control_db(monkeypatch, tmp_path):
    path = _partial_control(tmp_path, ["0001_accounts.sql"])
    with account_app(monkeypatch, tmp_path):
        pass
    conn = sqlite3.connect(path)
    done = {r[0] for r in conn.execute("SELECT filename FROM schema_migrations")}
    conn.close()
    assert {"0002_invite_riot_id.sql", "0003_admin.sql"} <= done


def test_group_db_0008_creates_submission_tables(tmp_path):
    from app.db import run_migrations

    path = tmp_path / "g.db"
    assert "0008_submissions.sql" in run_migrations(str(path))
    conn = sqlite3.connect(path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(submissions)")}
    assert {"ingest_event_id", "source_game_id", "state", "via_key", "auto_approved",
            "positions_json", "preview_json", "match_id"} <= cols
    assert {r[1] for r in conn.execute("PRAGMA table_info(submission_senders)")} == {
        "submission_id", "puuid", "client_id", "sent_at"}
    conn.close()
