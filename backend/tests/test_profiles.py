"""GÖREV 39 dilim C — sistem profili `/profiles/*` (auth_contract §6)."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

import pytest
from conftest import (
    ADMIN_KEY,
    API_KEY,
    SYSADMIN_TOKEN,
    install_session,
    make_role_payload,
    web_session_headers,
)

B_KEY = "prof-b-test-key"
B_ADMIN = "prof-b-admin-key"
OWNER_TOKEN = "pytest-owner-device-token"
VIEWER_TOKEN = "pytest-viewer-device-token"

SYS = web_session_headers(SYSADMIN_TOKEN)
OWNER = web_session_headers(OWNER_TOKEN)
VIEWER = web_session_headers(VIEWER_TOKEN)
A_SYS = {**SYS, "X-Group": "main", "X-Admin-Key": ADMIN_KEY}
B_SYS = {**SYS, "X-Group": "b", "X-Admin-Key": B_ADMIN}

OWNER_MAIN_PUUID = "puuid-01"   # ana grupta oyuncu id 2
OWNER_B_PUUID = "b-puuid-3"     # B'de ikinci Riot hesabı


@contextmanager
def _app(monkeypatch, tmp_path):
    import os

    from fastapi.testclient import TestClient

    from app.config import get_settings

    for key in list(os.environ):
        if key.upper().startswith("GROUP_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("API_KEY", API_KEY)
    monkeypatch.setenv("ADMIN_KEY", ADMIN_KEY)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "data" / "main.db"))
    monkeypatch.setenv("WEBUI_DIR", str(tmp_path / "_no_webui_"))
    monkeypatch.setenv("GROUP_B_API_KEY", B_KEY)
    monkeypatch.setenv("GROUP_B_ADMIN_KEY", B_ADMIN)
    monkeypatch.setenv("GROUP_B_LABEL", "Cuma Ekibi")
    get_settings.cache_clear()
    try:
        # app.main İLK içe aktarımda modül seviyesinde create_app() çalıştırır
        # (uvicorn'un `app.main:app` hedefi) → ortam KURULDUKTAN sonra alınır;
        # aksi hâlde .env'siz ortamda (CI) "API_KEY tanımlı değil" ile düşer.
        from app.main import create_app

        with TestClient(create_app()) as c:
            yield c
    finally:
        get_settings.cache_clear()


def _b_payload(game_id, played_at, owner=True, winner_team=100):
    payload = make_role_payload(game_id, played_at=played_at, winner_team=winner_team)
    for i, p in enumerate(payload["participants"]):
        p["puuid"] = f"b-puuid-{i}"
        p["riot_id"] = f"BPlayer{i}#FAKE"
        p["champion"] = f"BChamp{i}"
    if not owner:
        payload["participants"][3]["puuid"] = "b-yabanci"
        payload["participants"][3]["riot_id"] = "Yabanci#FAKE"
    return payload


def _ingest(c, key, payload):
    r = c.post("/api/v1/ingest/match", json=payload, headers={"X-API-Key": key})
    assert r.status_code == 201, r.text
    return r.json()["match_id"]


@pytest.fixture
def env(monkeypatch, tmp_path):
    from app.config import get_settings

    with _app(monkeypatch, tmp_path) as c:
        control = get_settings().control_db_path
        install_session(control, SYSADMIN_TOKEN, kind="web")
        ids = {}
        ids["A1"] = _ingest(c, API_KEY, make_role_payload("A-1", "2026-08-11T20:00:00Z"))
        ids["A2"] = _ingest(c, API_KEY, make_role_payload("A-2", "2026-08-12T20:00:00Z",
                                                          winner_team=200))
        ids["A3"] = _ingest(c, API_KEY, make_role_payload("A-3", "2026-08-13T20:00:00Z"))
        void_payload = make_role_payload("A-void", "2026-08-14T20:00:00Z", duration_s=120)
        ids["Avoid"] = _ingest(c, API_KEY, void_payload)  # remake → otomatik void
        # Aynı played_at iki grupta (A-2 ile).
        ids["B1"] = _ingest(c, B_KEY, _b_payload("B-1", "2026-08-12T20:00:00Z"))
        ids["B2"] = _ingest(c, B_KEY, _b_payload("B-2", "2026-08-15T20:00:00Z", owner=False))
        ids["B3"] = _ingest(c, B_KEY, _b_payload("B-3", "2026-08-16T20:00:00Z",
                                                 winner_team=200))
        # A-3'ü rulet maçı yap + iki evreni yeniden üret (gerçek akıştaki durum).
        conn = sqlite3.connect(tmp_path / "data" / "main.db")
        with conn:
            conn.execute("UPDATE matches SET status = 'roulette' WHERE id = ?", (ids["A3"],))
        conn.close()
        assert c.post("/api/v1/admin/replay", headers=A_SYS).status_code == 200
        c.owner_id = install_session(control, OWNER_TOKEN, sysadmin=False,
                                     puuids=(OWNER_MAIN_PUUID, OWNER_B_PUUID),
                                     email="sahip@example.test", kind="web")
        c.viewer_id = install_session(control, VIEWER_TOKEN, sysadmin=False,
                                      puuids=("kimsenin-puuidi",), email="izleyen@example.test",
                                      kind="web")
        c.ids = ids
        c.tmp = tmp_path
        yield c


def _profile(c, pid=None, headers=VIEWER):
    r = c.get(f"/api/v1/profiles/{pid if pid is not None else c.owner_id}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _history(c, headers=VIEWER, **params):
    r = c.get(f"/api/v1/profiles/{c.owner_id}/matches", params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _all_history(c, limit):
    items, before = [], None
    while True:
        params = {"limit": limit} | ({"before": before} if before else {})
        page = _history(c, **params)
        assert len(page["items"]) <= limit
        items.extend(page["items"])
        before = page["next"]
        if before is None:
            return items


# ── Erişim ────────────────────────────────────────────────────────────────

def test_requires_session_but_not_x_group_or_shared_group(env):
    pid = env.owner_id
    assert env.get(f"/api/v1/profiles/{pid}").status_code == 401
    assert env.get(f"/api/v1/profiles/{pid}",
                   headers={"X-API-Key": API_KEY}).status_code == 401
    # Hiçbir grubu olmayan izleyici, X-Group olmadan görür.
    assert env.get(f"/api/v1/profiles/{pid}", headers=VIEWER).status_code == 200
    assert env.get(f"/api/v1/profiles/{pid}/matches", headers=VIEWER).status_code == 200


def test_unknown_profile_404(env):
    for path in ("/api/v1/profiles/9999", "/api/v1/profiles/9999/matches",
                 f"/api/v1/profiles/9999/matches/main/{env.ids['A1']}"):
        r = env.get(path, headers=VIEWER)
        assert r.status_code == 404, path


def test_no_email_in_profile_responses(env):
    texts = [env.get(f"/api/v1/profiles/{env.owner_id}", headers=VIEWER).text,
             env.get(f"/api/v1/profiles/{env.owner_id}/matches", headers=VIEWER).text,
             env.get(f"/api/v1/profiles/{env.owner_id}/matches/main/{env.ids['A1']}",
                     headers=VIEWER).text]
    for t in texts:
        assert "@example.test" not in t and "@pytest.test" not in t


# ── Profil: kartlar + toplamlar ────────────────────────────────────────────

def test_profile_cards_come_from_group_services(env):
    prof = _profile(env)
    assert prof["profile_id"] == env.owner_id
    assert [(g["name"], g["label"]) for g in prof["groups"]] == [
        ("main", "main"), ("b", "Cuma Ekibi")]
    assert prof["display_name"] == prof["groups"][0]["display_name"] == "Player1"
    assert prof["riot_ids"] == ["Player1#TR1", "BPlayer3#FAKE"]
    for card, headers in zip(prof["groups"], (A_SYS, B_SYS)):
        board = env.get("/api/v1/leaderboard", headers=headers).json()
        order = [p["id"] for p in board]
        me = next(p for p in board if p["id"] == card["player_id"])
        stats = env.get(f"/api/v1/players/{card['player_id']}/stats", headers=headers).json()
        assert card["rank"] == order.index(card["player_id"]) + 1
        assert card["of"] == len(board)
        assert card["rating"] == {"score": me["rating"]["score"],
                                  "perf_avg": me["rating"]["perf_avg"]}
        assert (card["matches_played"], card["wins"], card["losses"]) == (
            stats["totals"]["matches"], stats["totals"]["wins"], stats["totals"]["losses"])
        assert card["kda"] == {"k": stats["kda"]["kills_avg"], "d": stats["kda"]["deaths_avg"],
                               "a": stats["kda"]["assists_avg"], "ratio": stats["kda"]["ratio"]}
        assert card["display_name"] == stats["player"]["display_name"]


def test_totals_are_rating_free_sums(env):
    prof = _profile(env)
    totals = prof["totals"]
    assert set(totals) == {"matches_played", "wins", "losses", "kda", "top_champions"}
    assert totals["matches_played"] == sum(g["matches_played"] for g in prof["groups"])
    assert totals["wins"] == sum(g["wins"] for g in prof["groups"])
    assert totals["losses"] == sum(g["losses"] for g in prof["groups"])
    # main: A-1 (kazandı) + A-2 (kaybetti) valid; B: B-1 (kazandı) + B-3 (kaybetti).
    assert (totals["matches_played"], totals["wins"]) == (4, 2)
    champs = {c["champion"]: (c["games"], c["wins"]) for c in totals["top_champions"]}
    assert champs == {"Ahri": (2, 1), "BChamp3": (2, 1)}
    assert "score" not in str(totals)


def test_sysadmin_without_players_has_no_group_cards(env):
    from app.config import get_settings

    sys_id = install_session(get_settings().control_db_path, SYSADMIN_TOKEN, kind="web")
    prof = _profile(env, sys_id)
    assert prof["groups"] == [] and prof["display_name"] is None
    assert prof["totals"]["matches_played"] == 0
    assert _history_of(env, sys_id)["items"] == []


def _history_of(c, pid):
    return c.get(f"/api/v1/profiles/{pid}/matches", headers=VIEWER).json()


# ── Birleşik maç geçmişi ───────────────────────────────────────────────────

def test_history_order_status_filter_and_shape(env):
    items = _history(env)["items"]
    ids = env.ids
    assert [(i["group"], i["match_id"]) for i in items] == [
        ("b", ids["B3"]), ("main", ids["A3"]), ("main", ids["A2"]), ("b", ids["B1"]),
        ("main", ids["A1"]),
    ]  # B-2'de sahip yok, A-void girmez; aynı played_at'te grup adı azalan
    assert set(items[0]) == {"group", "group_label", "match_id", "played_at", "duration_s",
                             "status", "won", "team", "position", "champion", "items",
                             "stats", "rating_change",
                             # arayüz turu 2026-12-04 (auth_contract §6): ek alanlar
                             "winner_team", "participants"}
    roulette = items[1]
    assert roulette["status"] == "roulette" and roulette["rating_change"] is None
    assert items[0]["group_label"] == "Cuma Ekibi" and items[0]["won"] is False
    assert items[4]["won"] is True


def test_history_rating_change_equals_group_match_row(env):
    for item in _history(env)["items"]:
        headers = A_SYS if item["group"] == "main" else B_SYS
        match = env.get(f"/api/v1/matches/{item['match_id']}", headers=headers).json()
        row = next(p for p in match["participants"] if p["profile_id"] == env.owner_id)
        assert item["stats"] == row["stats"]
        assert item["items"] == row["items"]
        assert (item["team"], item["position"], item["champion"]) == (
            row["team"], row["position"], row["champion"])
        if row["rating_change"] is None:
            assert item["rating_change"] is None
            continue
        rc = item["rating_change"]
        assert rc["score_before"] == row["rating_change"]["score_before"]
        assert rc["score_after"] == row["rating_change"]["score_after"]
        assert rc["delta"] == round(rc["score_after"] - rc["score_before"], 2)


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_cursor_pagination_complete_and_without_duplicates(env, limit):
    full = _history(env, limit=100)["items"]
    assert _history(env, limit=100)["next"] is None
    paged = _all_history(env, limit)
    assert paged == full
    keys = [(i["group"], i["match_id"]) for i in paged]
    assert len(keys) == len(set(keys))


def test_cursor_is_stable_when_new_match_arrives(env):
    first = _history(env, limit=2)
    _ingest(env, API_KEY, make_role_payload("A-new", "2026-09-01T20:00:00Z"))
    second = _history(env, limit=10, before=first["next"])
    keys = [(i["group"], i["match_id"]) for i in first["items"] + second["items"]]
    assert len(keys) == len(set(keys)) == 5  # yeni maç imleçten SONRAKİ sayfaları bozmaz


def test_invalid_cursor_is_422(env):
    for bad in ("bozuk!!", "W10", "eyJhIjoxfQ"):
        r = env.get(f"/api/v1/profiles/{env.owner_id}/matches", params={"before": bad},
                    headers=VIEWER)
        assert r.status_code == 422, bad


def test_history_is_linear_in_groups_not_matches(env, monkeypatch):
    """N+1 yok: grup DB bağlantı sayısı maç sayısından bağımsızdır."""
    from app.routers import profiles

    real = profiles.connect
    calls = {"n": 0}

    def counting(path):
        calls["n"] += 1
        return real(path)

    monkeypatch.setattr(profiles, "connect", counting)
    _history(env, limit=100)
    before = calls["n"]
    for i in range(4):
        _ingest(env, API_KEY, make_role_payload(f"A-x{i}", f"2026-10-0{i + 1}T20:00:00Z"))
    calls["n"] = 0
    assert len(_history(env, limit=100)["items"]) == 9
    assert calls["n"] == before == 2


# ── Maç detayı ─────────────────────────────────────────────────────────────

def test_match_detail_equals_group_endpoint_for_non_member(env):
    for group, key, headers in (("main", "A1", A_SYS), ("b", "B1", B_SYS),
                                ("main", "A3", A_SYS)):
        r = env.get(f"/api/v1/profiles/{env.owner_id}/matches/{group}/{env.ids[key]}",
                    headers=VIEWER)  # izleyen hiçbir grubun üyesi değil
        assert r.status_code == 200, r.text
        assert r.json() == env.get(f"/api/v1/matches/{env.ids[key]}", headers=headers).json()
    # Grup ucunun kendisi izleyene kapalı (profil üzerinden dolaşma yalnız sahibin maçları).
    assert env.get(f"/api/v1/matches/{env.ids['B1']}",
                   headers={**VIEWER, "X-Group": "b"}).status_code == 403


def test_match_detail_404_when_owner_not_in_match(env):
    base = f"/api/v1/profiles/{env.owner_id}/matches"
    for group, key in (("b", "B2"), ("main", "Avoid"), ("yok", "A1")):
        assert env.get(f"{base}/{group}/{env.ids[key]}", headers=VIEWER).status_code == 404
    assert env.get(f"{base}/main/99999", headers=VIEWER).status_code == 404


# ── Vitrin ─────────────────────────────────────────────────────────────────

def _earned(env, group="main", player_id=2):
    headers = A_SYS if group == "main" else B_SYS
    return env.get(f"/api/v1/players/{player_id}/badges", headers=headers).json()["badges"]


def _put(env, body, headers=OWNER):
    return env.put("/api/v1/profiles/me/showcase", json=body, headers=headers)


def test_showcase_roundtrip_and_badge_shape(env):
    earned = _earned(env)
    assert earned, "tohum senaryosunda en az bir rozet kazanılmış olmalı"
    badge = earned[0]
    r = _put(env, {"badges": [{"group": "main", "badge": badge["key"]}],
                   "pinned_match": {"group": "b", "match_id": env.ids["B1"]}})
    assert r.status_code == 204
    show = _profile(env)["showcase"]
    assert show["badges"] == [{"group": "main", "group_label": "main", **badge}]
    assert show["pinned_match"] == {"group": "b", "match_id": env.ids["B1"]}
    # Boş vitrin de geçerlidir.
    assert _put(env, {"badges": [], "pinned_match": None}).status_code == 204
    assert _profile(env)["showcase"] == {"badges": [], "pinned_match": None}


def test_showcase_validation(env):
    key = _earned(env)[0]["key"]
    assert _put(env, {"badges": [{"group": "main", "badge": key}] * 2}).status_code == 422
    assert _put(env, {"badges": [{"group": "main", "badge": f"k{i}"}
                                 for i in range(7)]}).status_code == 422
    assert _put(env, {"badges": [{"group": "main", "badge": "olmayan_rozet"}]}).status_code == 422
    assert _put(env, {"badges": [{"group": "yok", "badge": key}]}).status_code == 422
    for group, mkey in (("b", "B2"), ("main", "Avoid"), ("yok", "A1")):
        r = _put(env, {"badges": [], "pinned_match": {"group": group,
                                                      "match_id": env.ids[mkey]}})
        assert r.status_code == 422, (group, mkey)
    assert env.put("/api/v1/profiles/me/showcase", json={"badges": []}).status_code == 401


def test_showcase_entries_silently_drop_when_invalidated(env):
    from app.config import get_settings

    key = _earned(env)[0]["key"]
    assert _put(env, {"badges": [{"group": "main", "badge": key}],
                      "pinned_match": {"group": "main", "match_id": env.ids["A1"]}}
                ).status_code == 204
    # Maç void edilir → sabit maç sessizce düşer (hata yok).
    r = env.post(f"/api/v1/matches/{env.ids['A1']}/void", headers=A_SYS)
    assert r.status_code == 200, r.text
    assert _profile(env)["showcase"]["pinned_match"] is None
    # Bağ silinir → o gruptaki rozet sessizce düşer.
    conn = sqlite3.connect(get_settings().control_db_path)
    with conn:
        conn.execute("DELETE FROM account_links WHERE puuid = ?", (OWNER_MAIN_PUUID,))
    conn.close()
    prof = _profile(env)
    assert prof["showcase"]["badges"] == []
    assert [g["name"] for g in prof["groups"]] == ["b"]


def test_showcase_put_cookie_requires_x_requested_with(env):
    """PUT çerezle gelirse X-Requested-With zorunlu (auth_contract §3)."""
    from fastapi.testclient import TestClient

    from acct_helpers import PW, bootstrap_sysadmin

    c = TestClient(env.app, base_url="https://testserver")
    bootstrap_sysadmin(c, email="cerez@example.test", player_id=4, password=PW)
    assert c.put("/api/v1/profiles/me/showcase", json={"badges": []}).status_code == 403
    assert c.put("/api/v1/profiles/me/showcase", json={"badges": []},
                 headers={"X-Requested-With": "lol-balance"}).status_code == 204


# ── Salt-okur + determinizm ────────────────────────────────────────────────

def _dump(path):
    conn = sqlite3.connect(path)
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return [(t, conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()) for t in tables]
    finally:
        conn.close()


def _snapshot(env):
    base = f"/api/v1/profiles/{env.owner_id}"
    out = [env.get(base, headers=VIEWER).json(), _history(env, limit=100)]
    for item in out[1]["items"]:
        out.append(env.get(f"{base}/matches/{item['group']}/{item['match_id']}",
                           headers=VIEWER).json())
    return out


def test_profile_reads_do_not_write_group_dbs(env):
    d = env.tmp / "data"
    before = (_dump(d / "main.db"), _dump(d / "group_b.db"))
    _snapshot(env)
    assert (_dump(d / "main.db"), _dump(d / "group_b.db")) == before


def test_responses_identical_after_replay(env):
    key = _earned(env)[0]["key"]
    _put(env, {"badges": [{"group": "main", "badge": key}],
               "pinned_match": {"group": "main", "match_id": env.ids["A2"]}})
    before = _snapshot(env)
    assert env.post("/api/v1/admin/replay", headers=A_SYS).status_code == 200
    assert env.post("/api/v1/admin/replay", headers=B_SYS).status_code == 200
    assert _snapshot(env) == before


def test_match_perf_prefixes_unchanged_by_refactor(env):
    """Toplu önek yürüyüşü, maç başına fonksiyonla bit-bit aynı değerleri verir."""
    from app.config import get_settings
    from app.services.rating_history import match_perf_prefixes, perf_prefixes_by_match

    engine = get_settings().engine_version
    conn = sqlite3.connect(env.tmp / "data" / "main.db")
    conn.row_factory = sqlite3.Row
    try:
        pids = [r[0] for r in conn.execute("SELECT id FROM players")]
        bulk = perf_prefixes_by_match(conn, engine, pids)
        for m in conn.execute("SELECT id, played_at FROM matches WHERE status='valid'"):
            single = match_perf_prefixes(conn, engine, m["id"], m["played_at"], pids)
            for pid in pids:
                if (pid, m["id"]) in bulk:
                    assert bulk[(pid, m["id"])] == single[pid]
    finally:
        conn.close()
