"""GÖREV 41 dilim B — maç onay katmanı (admin_contract §4; §5 anahtar yolu,
§6 `submit` engeli, §8 `submission.*`).

Bu modül `conftest`'in "gönder + onayla" sarmalayıcısını KULLANMAZ
(`raw_ingest`): `POST /ingest/match` gerçek davranışıyla sınanır.
"""
from __future__ import annotations

import json
import sqlite3
import threading

import pytest
from acct_helpers import (API_KEY, G2_KEY, XRW, account_app, bootstrap_sysadmin, control_rows,
                          data_dir, group_dump)
from conftest import install_session, make_payload, make_role_payload, web_session_headers

pytestmark = pytest.mark.raw_ingest

INGEST = "/api/v1/ingest/match"
MEMBER = "sub-member-token"      # puuid-01 → oyuncu 2 (admin değil)
ADMIN = "sub-admin-token"        # puuid-02 → oyuncu 3 (main'in admini)
OUTSIDER = "sub-outsider-token"  # "yeni-puuid" — yalnız bekleyen maçta geçer
MATCH_TABLES = ("players", "matches", "match_participants", "rating_history",
                "role_rating_history", "roulette_sessions", "roulette_assignments")


def user_headers(token, group="main"):
    return {**web_session_headers(token), "X-Group": group}


def _main_db(c):
    return data_dir(c.tmp) / "main.db"


def approve_via_service(c, sid, group_db=None):
    from app.config import get_settings
    from app.db import connect
    from app.services import submissions

    conn = connect(str(group_db or _main_db(c)))
    try:
        return submissions.approve(conn, get_settings(), sid)
    finally:
        conn.close()


def key_submit(c, payload, key=API_KEY):
    from fastapi.testclient import TestClient

    return TestClient(c.app).post(INGEST, json=payload, headers={"X-API-Key": key})


def seed(c, payload, key=API_KEY, group_db=None):
    r = key_submit(c, payload, key)
    assert r.status_code == 201, r.text
    return approve_via_service(c, r.json()["submission_id"], group_db)


def match_tables(c) -> list:
    return [t for t in group_dump(_main_db(c)) if t[0] in MATCH_TABLES]


def new_player_payload(game="pending-1", played_at="2026-08-12T20:00:00Z"):
    p = make_role_payload(game, played_at=played_at)
    p["participants"][9]["puuid"] = "yeni-puuid"
    p["participants"][9]["riot_id"] = "Yeni#TR1"
    p["participants"][1]["riot_id"] = "Degisti#EUW"   # puuid-01'in yeni Riot adı
    return p


@pytest.fixture
def env(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY}) as c:
        c.tmp = tmp_path
        seed(c, make_role_payload("base-1", played_at="2026-08-10T20:00:00Z"))
        c.sys_id = bootstrap_sysadmin(c)
        control = data_dir(tmp_path) / "control.db"
        c.member_id = install_session(control, MEMBER, sysadmin=False, puuids=("puuid-01",),
                                      kind="web")
        c.admin_id = install_session(control, ADMIN, sysadmin=False, puuids=("puuid-02",),
                                     kind="web")
        c.outsider_id = install_session(control, OUTSIDER, sysadmin=False,
                                        puuids=("yeni-puuid",), kind="web")
        assert c.put(f"/api/v1/sys/groups/main/admins/{c.admin_id}",
                     headers=XRW).status_code == 204
        yield c


# ── Gönderim (§4.1) ────────────────────────────────────────────────────────

def test_member_submission_is_pending_and_touches_no_match_table(env):
    before = match_tables(env)
    r = env.post(INGEST, json=new_player_payload(), headers=user_headers(MEMBER))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body == {"match_id": None, "duplicate": False, "status": "pending",
                    "submission_id": body["submission_id"]}
    assert match_tables(env) == before
    conn = sqlite3.connect(_main_db(env))
    try:
        sub = conn.execute("SELECT state, via_key, auto_approved, match_id FROM submissions"
                           ).fetchall()
        senders = conn.execute("SELECT submission_id, puuid FROM submission_senders").fetchall()
        events = conn.execute("SELECT COUNT(*) FROM ingest_events").fetchone()[0]
    finally:
        conn.close()
    assert sub[-1] == ("pending", 0, 0, None)
    assert senders == [(body["submission_id"], "puuid-01")]  # hesap kimliği DEĞİL, puuid
    assert events == 2


@pytest.mark.parametrize("token", ["sys", OUTSIDER])
def test_sender_must_be_in_match_no_exception(env, token):
    """Süper yönetici dahil istisna yok; hiçbir şey yazılmaz."""
    before = group_dump(_main_db(env))
    payload = make_role_payload("not-mine")
    payload["participants"][0]["puuid"] = "baska-0"  # süper yöneticinin puuid'i maçta yok
    if token == "sys":
        r = env.post(INGEST, json=payload, headers={"X-Group": "main", **XRW})
    else:
        r = env.post(INGEST, json=payload, headers=user_headers(token))
        assert r.status_code == 403  # yabancı: önce üyelik
        return
    assert r.status_code == 403
    assert r.json()["detail"] == "Yalnız kendi oynadığın maçı gönderebilirsin."
    assert group_dump(_main_db(env)) == before


def test_invalid_body_writes_nothing(env):
    before = group_dump(_main_db(env))
    bad = make_role_payload("bad-1")
    bad["participants"] = bad["participants"][:9]
    assert env.post(INGEST, json=bad, headers=user_headers(MEMBER)).status_code == 422
    unknown = make_role_payload("bad-2")
    unknown["participants"][5] = {**unknown["participants"][5], "puuid": None,
                                  "player_id": 999}
    r = env.post(INGEST, json=unknown, headers=user_headers(MEMBER))
    assert r.status_code == 422 and "999" in r.json()["detail"]
    assert group_dump(_main_db(env)) == before


def test_key_path_always_pending_without_sender(env):
    r = key_submit(env, make_role_payload("key-1", played_at="2026-08-11T20:00:00Z"))
    assert r.status_code == 201 and r.json()["status"] == "pending"
    sid = r.json()["submission_id"]
    # Duplicate anahtar gönderimi de pending kalır.
    r = key_submit(env, make_role_payload("key-1", played_at="2026-08-11T20:00:00Z"))
    assert r.status_code == 200
    assert r.json() == {"match_id": None, "duplicate": True, "status": "pending",
                        "submission_id": sid}
    rows = env.get("/api/v1/admin/submissions", headers={"X-Group": "main"}).json()
    item = next(x for x in rows if x["submission_id"] == sid)
    assert item["via_key"] is True and item["senders"] == []


def test_admin_submission_is_auto_approved(env):
    r = env.post(INGEST, json=make_role_payload("adm-1", played_at="2026-08-11T20:00:00Z"),
                 headers=user_headers(ADMIN))
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "approved" and body["match_id"] is not None
    detail = env.get(f"/api/v1/submissions/{body['submission_id']}", headers=user_headers(MEMBER))
    assert detail.json() == {"state": "approved", "match_id": body["match_id"]}
    conn = sqlite3.connect(_main_db(env))
    try:
        assert conn.execute("SELECT auto_approved FROM submissions WHERE id = ?",
                            (body["submission_id"],)).fetchone() == (1,)
    finally:
        conn.close()


def test_admin_duplicate_approves_pending_but_not_rejected(env):
    payload = make_role_payload("dup-1", played_at="2026-08-11T20:00:00Z")
    sid = env.post(INGEST, json=payload, headers=user_headers(MEMBER)).json()["submission_id"]
    r = env.post(INGEST, json=payload, headers=user_headers(ADMIN))
    assert r.status_code == 200
    assert r.json()["status"] == "approved" and r.json()["match_id"] is not None
    senders = env.get(f"/api/v1/admin/submissions?state=pending",
                      headers={"X-Group": "main"}).json()
    assert senders == []
    conn = sqlite3.connect(_main_db(env))
    try:
        assert conn.execute("SELECT puuid FROM submission_senders WHERE submission_id = ?"
                            " ORDER BY puuid", (sid,)).fetchall() == [("puuid-01",), ("puuid-02",)]
    finally:
        conn.close()

    payload2 = make_role_payload("dup-2", played_at="2026-08-12T20:00:00Z")
    sid2 = env.post(INGEST, json=payload2, headers=user_headers(MEMBER)).json()["submission_id"]
    assert env.post(f"/api/v1/admin/submissions/{sid2}/reject",
                    headers=user_headers(ADMIN)).status_code == 204
    r = env.post(INGEST, json=payload2, headers=user_headers(ADMIN))
    assert r.json() == {"match_id": None, "duplicate": True, "status": "rejected",
                        "submission_id": sid2}


def test_submit_ban_blocks_submission(env):
    r = env.post("/api/v1/sys/bans", json={"profile_id": env.member_id, "kind": "submit",
                                           "reason": "x"}, headers=XRW)
    assert r.status_code == 201
    before = group_dump(_main_db(env))
    r = env.post(INGEST, json=make_role_payload("ban-1"), headers=user_headers(MEMBER))
    assert r.status_code == 403
    assert r.json()["detail"] == "Bu hesabın maç göndermesi engellendi."
    assert group_dump(_main_db(env)) == before
    # Diğer her şey çalışır.
    assert env.get("/api/v1/players", headers=user_headers(MEMBER)).status_code == 200


def test_pre_g41_match_duplicate_is_approved_without_sender(env):
    """GÖREV 41 öncesi işlenmiş maç (submissions satırı yok)."""
    conn = sqlite3.connect(_main_db(env))
    with conn:
        conn.execute("DELETE FROM submissions WHERE source_game_id = 'base-1'")
    match_id = conn.execute("SELECT id FROM matches WHERE source_game_id = 'base-1'"
                            ).fetchone()[0]
    conn.close()
    r = env.post(INGEST, json=make_role_payload("base-1", played_at="2026-08-10T20:00:00Z"),
                 headers=user_headers(MEMBER))
    assert r.status_code == 200
    assert r.json() == {"match_id": match_id, "duplicate": True, "status": "approved",
                        "submission_id": None}
    conn = sqlite3.connect(_main_db(env))
    assert conn.execute("SELECT COUNT(*) FROM submission_senders").fetchone() == (0,)
    conn.close()


def test_concurrent_same_match_creates_one_submission(env, monkeypatch):
    """İki istek de ön okumayı geçer; UNIQUE(source_game_id) tek kazanan bırakır,
    diğeri duplicate yoluna düşer."""
    from app.config import get_settings
    from app.db import connect
    from app.schemas import IngestMatch
    from app.services import submissions

    barrier = threading.Barrier(2, timeout=10)
    real = submissions.build_preview

    def gated(*a, **k):
        out = real(*a, **k)
        barrier.wait()  # ikisi de ön okumayı geçti, önizlemeyi üretti
        return out

    monkeypatch.setattr(submissions, "build_preview", gated)
    payload = make_role_payload("race-1", played_at="2026-08-11T20:00:00Z")
    raw = json.dumps(payload)
    results, errors = [], []

    def worker():
        conn = connect(str(_main_db(env)))
        try:
            results.append(submissions.submit(conn, IngestMatch.model_validate(payload), raw,
                                              settings=get_settings(), sender=None))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            conn.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert sorted(r.duplicate for r in results) == [False, True]
    assert {r.submission_id for r in results} == {results[0].submission_id}
    conn = sqlite3.connect(_main_db(env))
    try:
        for table in ("submissions", "ingest_events"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE source_game_id = 'race-1'"
                                ).fetchone() == (1,)
    finally:
        conn.close()


# ── Önizleme (§4.3) ────────────────────────────────────────────────────────

def test_preview_shape_and_no_side_effects(env):
    before = group_dump(_main_db(env))
    # Sıra-dışı (base-1'den önce) + yeni oyuncu + Riot adı değişimi.
    payload = new_player_payload("prev-1", played_at="2026-08-01T20:00:00Z")
    sid = env.post(INGEST, json=payload, headers=user_headers(MEMBER)).json()["submission_id"]
    after = group_dump(_main_db(env))
    changed = {t for (t, rows), (_t, old) in zip(after, before) if rows != old}
    assert changed == {"ingest_events", "submissions", "submission_senders"}

    preview = env.get(f"/api/v1/submissions/{sid}", headers=user_headers(MEMBER)).json()
    match = env.get("/api/v1/matches/1", headers=user_headers(MEMBER)).json()
    assert set(preview) == set(match) | {"submission_id", "senders"}
    assert preview["id"] is None and preview["status"] == "pending"
    assert preview["submission_id"] == sid and preview["senders"] is None
    assert preview["roulette"] is None
    parts = preview["participants"]
    # Dilim D (§4.3): önizleme katılımcısı ayrıca puuid taşır; işlenmiş maç şekli aynı.
    assert set(parts[0]) == set(match["participants"][0]) | {"is_new_player", "puuid"}
    assert "puuid" not in match["participants"][0]
    assert all(p["rating_change"] is None for p in parts)
    new = [p for p in parts if p["is_new_player"]]
    assert [(p["player_id"], p["display_name"]) for p in new] == [(None, "Yeni")]
    p1 = next(p for p in parts if p["player_id"] == 2)
    assert p1["display_name"] == "Player1"  # onaydan önce eski ad
    admin_list = env.get("/api/v1/admin/submissions", headers=user_headers(ADMIN)).json()
    assert admin_list[0]["new_players"] == [{"riot_id": "Yeni#TR1", "display_name": "Yeni"}]
    assert admin_list[0]["preview"] == {k: v for k, v in preview.items() if k != "senders"}


def test_pending_and_rejected_change_nothing_visible(env):
    """B7: bekleyen/reddedilen gönderim hiçbir okuma yüzeyini etkilemez."""
    sys_h = {"X-Group": "main"}
    reads = [
        ("GET", "/api/v1/players", None), ("GET", "/api/v1/leaderboard", None),
        ("GET", "/api/v1/matches", None), ("GET", "/api/v1/players/2/stats", None),
        ("GET", "/api/v1/players/2/badges", None), ("GET", "/api/v1/players/2/rating-history", None),
        ("GET", "/api/v1/highlights/weekly", None), ("GET", "/api/v1/nemesis", None),
        ("POST", "/api/v1/balance", {"player_ids": list(range(1, 11))}),
        ("GET", "/api/v1/sys/groups", None), ("GET", "/api/v1/sys/groups/main/players", None),
        ("GET", f"/api/v1/profiles/{env.member_id}", None),
        ("GET", f"/api/v1/profiles/{env.member_id}/matches", None),
    ]

    def snapshot():
        out = [env.request(m, p, json=b, headers={**sys_h, **XRW}).json() for m, p, b in reads]
        me = env.get("/api/v1/auth/me", headers=web_session_headers(OUTSIDER))
        out.append(me.json()["groups"])
        out.append(env.get("/api/v1/players", headers=user_headers(OUTSIDER)).status_code)
        return out

    before, tables = snapshot(), match_tables(env)
    assert before[-2] == [] and before[-1] == 403
    sid = env.post(INGEST, json=new_player_payload("hide-1"),
                   headers=user_headers(MEMBER)).json()["submission_id"]
    assert snapshot() == before and match_tables(env) == tables
    assert env.post(f"/api/v1/admin/submissions/{sid}/reject",
                    headers=user_headers(ADMIN)).status_code == 204
    assert snapshot() == before and match_tables(env) == tables
    # Onaylanınca: yeni oyuncu açılır, ad tazelenir, üyelik doğar.
    assert env.post(f"/api/v1/admin/submissions/{sid}/approve",
                    headers=user_headers(ADMIN)).status_code == 200
    names = {p["puuid"]: p["display_name"] for p in env.get("/api/v1/players",
                                                             headers=sys_h).json()}
    assert names["yeni-puuid"] == "Yeni" and names["puuid-01"] == "Degisti"
    assert env.get("/api/v1/players", headers=user_headers(OUTSIDER)).status_code == 200


# ── Uçlar ve görünürlük (§4.4/§4.6) ────────────────────────────────────────

def test_list_matches_include_pending(env):
    plain = env.get("/api/v1/matches", headers=user_headers(MEMBER)).json()
    sid = env.post(INGEST, json=new_player_payload("list-1", played_at="2026-08-15T20:00:00Z"),
                   headers=user_headers(MEMBER)).json()["submission_id"]
    old = env.post(INGEST, json=make_role_payload("list-0", played_at="2026-08-01T20:00:00Z"),
                   headers=user_headers(MEMBER)).json()["submission_id"]
    # Parametresiz yanıt birebir aynı (eski collector'lar).
    assert env.get("/api/v1/matches", headers=user_headers(MEMBER)).json() == plain
    from fastapi.testclient import TestClient

    assert TestClient(env.app).get("/api/v1/matches",
                                   headers={"X-API-Key": API_KEY}).json() == plain
    merged = env.get("/api/v1/matches?include_pending=1", headers=user_headers(MEMBER)).json()
    assert [(m["id"], m["status"], m.get("submission_id")) for m in merged] == [
        (None, "pending", sid), (1, "valid", None), (None, "pending", old)]
    assert env.get("/api/v1/matches?include_pending=1&limit=1",
                   headers=user_headers(MEMBER)).json()[0]["submission_id"] == sid
    # Reddedilen listeden kaybolur.
    env.post(f"/api/v1/admin/submissions/{sid}/reject", headers=user_headers(ADMIN))
    merged = env.get("/api/v1/matches?include_pending=1", headers=user_headers(MEMBER)).json()
    assert [m["submission_id"] for m in merged if m["id"] is None] == [old]


def test_submission_detail_visibility(env):
    sid = env.post(INGEST, json=make_role_payload("vis-1", played_at="2026-08-11T20:00:00Z"),
                   headers=user_headers(MEMBER)).json()["submission_id"]
    admin = env.get(f"/api/v1/submissions/{sid}", headers=user_headers(ADMIN)).json()
    assert [(s["puuid"], s["display_name"], s["profile_id"]) for s in admin["senders"]] == [
        ("puuid-01", "Player1", env.member_id)]
    assert "@" not in json.dumps(admin)
    assert env.get(f"/api/v1/submissions/{sid}", headers=user_headers(MEMBER)).json()["senders"] is None
    env.post(f"/api/v1/admin/submissions/{sid}/reject", headers=user_headers(ADMIN))
    assert env.get(f"/api/v1/submissions/{sid}", headers=user_headers(MEMBER)).status_code == 404
    r = env.get(f"/api/v1/submissions/{sid}", headers=user_headers(ADMIN))
    assert r.status_code == 200 and r.json()["status"] == "rejected"
    assert env.get("/api/v1/submissions/999", headers=user_headers(ADMIN)).status_code == 404
    # Anahtar bu uçlarda geçmez.
    from fastapi.testclient import TestClient

    anon = TestClient(env.app)
    assert anon.get(f"/api/v1/submissions/{sid}",
                    headers={"X-API-Key": API_KEY}).status_code == 401


def test_admin_submission_endpoints_are_admin_only(env):
    sid = env.post(INGEST, json=make_role_payload("adm-only"),
                   headers=user_headers(MEMBER)).json()["submission_id"]
    for method, path, body in (
        ("GET", "/api/v1/admin/submissions", None),
        ("GET", "/api/v1/admin/submissions?state=rejected", None),
        ("PUT", f"/api/v1/admin/submissions/{sid}/positions", {"positions": {}}),
        ("POST", f"/api/v1/admin/submissions/{sid}/approve", None),
        ("POST", f"/api/v1/admin/submissions/{sid}/reject", None),
    ):
        assert env.request(method, path, json=body,
                           headers=user_headers(MEMBER)).status_code == 403, path
    assert env.get("/api/v1/admin/submissions?state=approved",
                   headers=user_headers(ADMIN)).status_code == 422
    rows = env.get("/api/v1/admin/submissions", headers=user_headers(ADMIN)).json()
    assert set(rows[0]) == {"submission_id", "state", "played_at", "created_at",
                            "decided_at", "via_key", "auto_approved", "senders",
                            "new_players", "preview"}


def test_state_transitions(env):
    sid = env.post(INGEST, json=make_role_payload("st-1", played_at="2026-08-11T20:00:00Z"),
                   headers=user_headers(MEMBER)).json()["submission_id"]
    h = user_headers(ADMIN)
    assert env.post(f"/api/v1/admin/submissions/{sid}/reject", headers=h).status_code == 204
    assert env.post(f"/api/v1/admin/submissions/{sid}/reject", headers=h).status_code == 409
    r = env.post(f"/api/v1/admin/submissions/{sid}/approve", headers=h)  # rejected → approved
    assert r.status_code == 200 and r.json()["status"] == "approved"
    match_id = r.json()["match_id"]
    assert env.get(f"/api/v1/matches/{match_id}", headers=h).json()["source_game_id"] == "st-1"
    assert env.post(f"/api/v1/admin/submissions/{sid}/approve", headers=h).status_code == 409
    assert env.post(f"/api/v1/admin/submissions/{sid}/reject", headers=h).status_code == 409
    assert env.put(f"/api/v1/admin/submissions/{sid}/positions", json={"positions": {}},
                   headers=h).status_code == 409
    assert env.post("/api/v1/admin/submissions/999/approve", headers=h).status_code == 404
    # Reddedilip yeniden gönderilen maç kendiliğinden canlanmaz.
    sid2 = env.post(INGEST, json=make_role_payload("st-2"),
                    headers=user_headers(MEMBER)).json()["submission_id"]
    env.post(f"/api/v1/admin/submissions/{sid2}/reject", headers=h)
    r = env.post(INGEST, json=make_role_payload("st-2"), headers=user_headers(MEMBER))
    assert r.json()["status"] == "rejected" and r.json()["match_id"] is None


def test_positions_correction_before_approval(env):
    payload = new_player_payload("pos-1", played_at="2026-08-11T20:00:00Z")
    sid = env.post(INGEST, json=payload, headers=user_headers(MEMBER)).json()["submission_id"]
    before = match_tables(env)
    h = user_headers(ADMIN)
    # Mevcut oyuncu id'siyle ve yeni oyuncunun puuid'iyle.
    r = env.put(f"/api/v1/admin/submissions/{sid}/positions",
                json={"positions": {"2": "UTILITY", "yeni-puuid": "TOP"}}, headers=h)
    assert r.status_code == 200, r.text
    parts = r.json()["participants"]
    assert next(p for p in parts if p["player_id"] == 2)["position"] == "UTILITY"
    assert next(p for p in parts if p["is_new_player"])["position"] == "TOP"
    assert r.json()["senders"] is not None
    assert match_tables(env) == before  # önizleme yenilemesi de yazmaz
    for bad in ({"999": "TOP"}, {"2": "SUPPORT"}):
        assert env.put(f"/api/v1/admin/submissions/{sid}/positions",
                       json={"positions": bad}, headers=h).status_code == 422
    match_id = env.post(f"/api/v1/admin/submissions/{sid}/approve", headers=h).json()["match_id"]
    detail = env.get(f"/api/v1/matches/{match_id}", headers=h).json()["participants"]
    by_name = {p["display_name"]: p["position"] for p in detail}
    assert by_name["Degisti"] == "UTILITY" and by_name["Yeni"] == "TOP"
    # Ham gövde değişmedi.
    conn = sqlite3.connect(_main_db(env))
    raw = conn.execute("SELECT payload_json FROM ingest_events WHERE source_game_id='pos-1'"
                       ).fetchone()[0]
    conn.close()
    assert json.loads(raw) == payload


def test_name_refreshed_only_on_approval(env):
    def name():
        return next(p["display_name"] for p in env.get("/api/v1/players",
                    headers=user_headers(ADMIN)).json() if p["puuid"] == "puuid-01")

    sid = env.post(INGEST, json=new_player_payload("nm-1"), headers=user_headers(MEMBER)).json()[
        "submission_id"]
    env.post(INGEST, json=new_player_payload("nm-1"), headers=user_headers(MEMBER))  # duplicate
    assert name() == "Player1"
    env.post(f"/api/v1/admin/submissions/{sid}/approve", headers=user_headers(ADMIN))
    assert name() == "Degisti"


def test_approval_order_does_not_change_result(env):
    """played_at sırası esastır: hangi sırayla onaylanırsa onaylansın sonuç
    tam replay ile birebir aynı (iki evren)."""
    games = [("o1", "2026-08-11T20:00:00Z", 100), ("o2", "2026-08-12T20:00:00Z", 200),
             ("o3", "2026-08-13T20:00:00Z", 100)]
    sids = {}
    for g, at, w in games:
        sids[g] = env.post(INGEST, json=make_role_payload(g, played_at=at, winner_team=w),
                           headers=user_headers(MEMBER)).json()["submission_id"]
    for g in ("o3", "o1", "o2"):
        assert env.post(f"/api/v1/admin/submissions/{sids[g]}/approve",
                        headers=user_headers(ADMIN)).status_code == 200

    def snap():
        conn = sqlite3.connect(_main_db(env))
        try:
            return [conn.execute(
                f"SELECT m.source_game_id, h.player_id, h.mu_before, h.sigma_before, h.mu_after,"
                f" h.sigma_after, h.perf_score{extra} FROM {table} h JOIN matches m"
                f" ON m.id = h.match_id ORDER BY 1, 2{extra}").fetchall()
                for table, extra in (("rating_history", ""), ("role_rating_history", ", h.role"))]
        finally:
            conn.close()

    approved = snap()
    assert env.post("/api/v1/admin/replay", headers=user_headers(ADMIN)).status_code == 200
    assert snap() == approved


# ── Denetim + genel bakış ──────────────────────────────────────────────────

def test_submission_audit_and_overview_counts(env):
    sid = env.post(INGEST, json=make_role_payload("au-1", played_at="2026-08-11T20:00:00Z"),
                   headers=user_headers(MEMBER)).json()["submission_id"]
    key_sid = key_submit(env, make_role_payload("au-2")).json()["submission_id"]
    env.put(f"/api/v1/admin/submissions/{sid}/positions",
            json={"positions": {"2": "TOP"}}, headers=user_headers(ADMIN))
    env.post(f"/api/v1/admin/submissions/{sid}/approve", headers=user_headers(ADMIN))
    rej = env.post(INGEST, json=make_role_payload("au-3"), headers=user_headers(MEMBER)).json()[
        "submission_id"]
    env.post(f"/api/v1/admin/submissions/{rej}/reject", headers=user_headers(ADMIN))
    auto = env.post(INGEST, json=make_role_payload("au-4", played_at="2026-08-14T20:00:00Z"),
                    headers=user_headers(ADMIN)).json()["submission_id"]

    rows = control_rows(env.tmp, "SELECT action, actor_id, group_name, target FROM audit_log"
                        " WHERE action LIKE 'submission.%' ORDER BY id")
    assert rows == [
        ("submission.create", env.member_id, "main", f"submission:{sid}"),
        ("submission.create", None, "main", f"submission:{key_sid}"),
        ("submission.positions", env.admin_id, "main", f"submission:{sid}"),
        ("submission.approve", env.admin_id, "main", f"submission:{sid}"),
        ("submission.create", env.member_id, "main", f"submission:{rej}"),
        ("submission.reject", env.admin_id, "main", f"submission:{rej}"),
        ("submission.create", env.admin_id, "main", f"submission:{auto}"),
        ("submission.auto_approve", env.admin_id, "main", f"submission:{auto}"),
    ]
    main = env.get("/api/v1/sys/overview").json()["groups"][0]
    assert (main["pending"], main["rejected"]) == (1, 1)


# ── Dilim D: önizleme katılımcılarında puuid (§4.3) ────────────────────────

def _expected_puuids(payload):
    """Önizleme sırası: takım, sonra gövde sırası."""
    return [p["puuid"] for _, p in sorted(enumerate(payload["participants"]),
                                          key=lambda ip: (ip[1]["team"], ip[0]))]


def test_preview_participants_carry_puuid_and_key_positions_by_it(env):
    payload = new_player_payload("pu-1", played_at="2026-08-11T20:00:00Z")
    payload["participants"][4] = {**payload["participants"][4], "puuid": None, "player_id": 5}
    sid = env.post(INGEST, json=payload, headers=user_headers(MEMBER)).json()["submission_id"]
    expected = _expected_puuids(payload)
    h = user_headers(ADMIN)
    detail = env.get(f"/api/v1/submissions/{sid}", headers=h).json()
    assert [p["puuid"] for p in detail["participants"]] == expected
    assert None in expected  # gövdede puuid'siz katılımcı → null
    new = next(p for p in detail["participants"] if p["is_new_player"])
    assert new["puuid"] == "yeni-puuid"
    listed = env.get("/api/v1/admin/submissions", headers=h).json()[0]["preview"]
    assert [p["puuid"] for p in listed["participants"]] == expected
    pending = [m for m in env.get("/api/v1/matches?include_pending=1", headers=h).json()
               if m["id"] is None][0]
    assert [p["puuid"] for p in pending["participants"]] == expected
    # Yeni oyuncunun rolü önizlemedeki puuid'iyle düzeltilir.
    r = env.put(f"/api/v1/admin/submissions/{sid}/positions",
                json={"positions": {new["puuid"]: "JUNGLE"}}, headers=h)
    assert r.status_code == 200, r.text
    fixed = next(p for p in r.json()["participants"] if p["is_new_player"])
    assert fixed["position"] == "JUNGLE" and fixed["puuid"] == "yeni-puuid"
    assert [p["puuid"] for p in r.json()["participants"]] == expected
    # İşlenmiş maçın şekli değişmez.
    match_id = env.post(f"/api/v1/admin/submissions/{sid}/approve", headers=h).json()["match_id"]
    assert all("puuid" not in p for p in
               env.get(f"/api/v1/matches/{match_id}", headers=h).json()["participants"])


def test_legacy_preview_without_puuid_is_filled_on_read(env):
    payload = new_player_payload("pu-old", played_at="2026-08-11T20:00:00Z")
    sid = env.post(INGEST, json=payload, headers=user_headers(MEMBER)).json()["submission_id"]
    conn = sqlite3.connect(_main_db(env))
    with conn:  # dilim D öncesi saklanmış önizlemeyi taklit et
        doc = json.loads(conn.execute("SELECT preview_json FROM submissions WHERE id = ?",
                                      (sid,)).fetchone()[0])
        for p in doc["match"]["participants"]:
            p.pop("puuid")
        conn.execute("UPDATE submissions SET preview_json = ? WHERE id = ?",
                     (json.dumps(doc), sid))
    conn.close()
    expected = _expected_puuids(payload)
    h = user_headers(ADMIN)
    for preview in (
        env.get(f"/api/v1/submissions/{sid}", headers=h).json(),
        env.get("/api/v1/admin/submissions", headers=h).json()[0]["preview"],
        next(m for m in env.get("/api/v1/matches?include_pending=1", headers=h).json()
             if m["id"] is None),
    ):
        assert [p["puuid"] for p in preview["participants"]] == expected
