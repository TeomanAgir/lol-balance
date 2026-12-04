"""Arayüz turu (2026-12-04) — sistem profili maç geçmişinde süzme, sıralama,
`total`, `participants` ve `winner_team` (auth_contract §6 "Süzme ve sıralama",
"Satırda on oyuncu")."""
from __future__ import annotations

import base64
import json
import sqlite3
from contextlib import contextmanager

import pytest
from conftest import (ADMIN_KEY, API_KEY, SYSADMIN_TOKEN, install_session, make_role_payload,
                      web_session_headers)

B_KEY = "phf-b-test-key"
B_ADMIN = "phf-b-admin-key"
VIEWER_TOKEN = "phf-viewer-device-token"
SYS = web_session_headers(SYSADMIN_TOKEN)
VIEWER = web_session_headers(VIEWER_TOKEN)
A_SYS = {**SYS, "X-Group": "main", "X-Admin-Key": ADMIN_KEY}
B_SYS = {**SYS, "X-Group": "b", "X-Admin-Key": B_ADMIN}

OWNER_MAIN_PUUID = "puuid-01"   # ana grupta katılımcı 1 (takım 100)
OWNER_B_PUUID = "b-puuid-3"     # B'de katılımcı 3 (takım 100)
SORTS = ("newest", "oldest", "kda_desc", "kda_asc", "duration_desc", "duration_asc")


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
        from app.main import create_app

        with TestClient(create_app()) as c:
            yield c
    finally:
        get_settings.cache_clear()


def _owner_row(payload, idx, champion=None, position="keep", stats=None):
    """Sahibin satırını değiştirir; koridor değişirse takım arkadaşıyla takas
    eder (takımda her rol tek kalsın)."""
    parts = payload["participants"]
    me = parts[idx]
    if champion is not None:
        me["champion"] = champion
    if position != "keep":
        if position is not None:
            for p in parts:
                if p is not me and p["team"] == me["team"] and p["position"] == position:
                    p["position"] = me["position"]
        me["position"] = position
    if stats is not None:
        me["stats"] = {**me["stats"], **stats}
    return payload


def _a(game_id, played_at, winner_team=100, duration_s=1874, **owner):
    payload = make_role_payload(game_id, played_at=played_at, winner_team=winner_team)
    payload["duration_s"] = duration_s
    return _owner_row(payload, 1, **owner)


def _b(game_id, played_at, owner=True, winner_team=100, duration_s=1874, **over):
    payload = make_role_payload(game_id, played_at=played_at, winner_team=winner_team)
    payload["duration_s"] = duration_s
    for i, p in enumerate(payload["participants"]):
        p["puuid"] = f"b-puuid-{i}"
        p["riot_id"] = f"BPlayer{i}#FAKE"
        p["champion"] = f"BChamp{i}"
    if not owner:
        payload["participants"][3]["puuid"] = "b-yabanci"
        payload["participants"][3]["riot_id"] = "Yabanci#FAKE"
    return _owner_row(payload, 3, **over)


def _ingest(c, key, payload):
    r = c.post("/api/v1/ingest/match", json=payload, headers={"X-API-Key": key})
    assert r.status_code == 201, r.text
    return r.json()["match_id"]


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Sahibin satırları (KDA = (k+a)/max(1,d)):

    | ad | played_at | şampiyon | koridor | K/D/A  | KDA  | süre | sonuç |
    | A1 | 08-11     | Ahri     | JUNGLE  | 7/2/9  | 8    | 1874 | W |
    | A2 | 08-12     | Zed      | MIDDLE  | 4/4/4  | 2    | 1500 | L |
    | B1 | 08-12 (=) | Ahri     | BOTTOM  | 6/3/0  | 2    | 1500 | W |
    | A3 | 08-13     | Ahri     | JUNGLE  | 10/0/6 | 16   | 2400 | W (rulet) |
    | A4 | 08-14     | Lux      | UTILITY | -/1/2  | null | null | L |
    | A5 | 08-15     | Ahri     | null    | 1/0/1  | 2    | 1500 | W |
    | A6 | 08-15 (=) | Ahri     | JUNGLE  | 1/0/1  | 2    | 1500 | W |
    | B3 | 08-18     | BChamp3  | BOTTOM  | 0/5/1  | 0.2  | 2000 | L |
    Avoid (08-16, void) ve B2 (sahip yok) hiçbir zaman görünmez.
    """
    from app.config import get_settings

    with _app(monkeypatch, tmp_path) as c:
        control = get_settings().control_db_path
        install_session(control, SYSADMIN_TOKEN, kind="web")
        ids = {}
        ids["A1"] = _ingest(c, API_KEY, _a("A-1", "2026-08-11T20:00:00Z",
                                           stats={"kills": 7, "deaths": 2, "assists": 9}))
        ids["A2"] = _ingest(c, API_KEY, _a("A-2", "2026-08-12T20:00:00Z", winner_team=200,
                                           duration_s=1500, champion="Zed",
                                           position="MIDDLE",
                                           stats={"kills": 4, "deaths": 4, "assists": 4}))
        ids["A3"] = _ingest(c, API_KEY, _a("A-3", "2026-08-13T20:00:00Z", duration_s=2400,
                                           stats={"kills": 10, "deaths": 0, "assists": 6}))
        ids["A4"] = _ingest(c, API_KEY, _a("A-4", "2026-08-14T20:00:00Z", winner_team=200,
                                           duration_s=None, champion="Lux",
                                           position="UTILITY",
                                           stats={"kills": None, "deaths": 1, "assists": 2}))
        ids["A5"] = _ingest(c, API_KEY, _a("A-5", "2026-08-15T20:00:00Z", duration_s=1500,
                                           position=None,
                                           stats={"kills": 1, "deaths": 0, "assists": 1}))
        ids["A6"] = _ingest(c, API_KEY, _a("A-6", "2026-08-15T20:00:00Z", duration_s=1500,
                                           stats={"kills": 1, "deaths": 0, "assists": 1}))
        ids["Avoid"] = _ingest(c, API_KEY, _a("A-void", "2026-08-16T20:00:00Z",
                                              duration_s=120))
        ids["B1"] = _ingest(c, B_KEY, _b("B-1", "2026-08-12T20:00:00Z", duration_s=1500,
                                         champion="Ahri",
                                         stats={"kills": 6, "deaths": 3, "assists": 0}))
        ids["B2"] = _ingest(c, B_KEY, _b("B-2", "2026-08-17T20:00:00Z", owner=False))
        ids["B3"] = _ingest(c, B_KEY, _b("B-3", "2026-08-18T20:00:00Z", winner_team=200,
                                         duration_s=2000,
                                         stats={"kills": 0, "deaths": 5, "assists": 1}))
        conn = sqlite3.connect(tmp_path / "data" / "main.db")
        with conn:
            conn.execute("UPDATE matches SET status = 'roulette' WHERE id = ?", (ids["A3"],))
        conn.close()
        assert c.post("/api/v1/admin/replay", headers=A_SYS).status_code == 200
        c.owner_id = install_session(control, "phf-owner-token", sysadmin=False,
                                     puuids=(OWNER_MAIN_PUUID, OWNER_B_PUUID),
                                     email="sahip@example.test", kind="web")
        install_session(control, VIEWER_TOKEN, sysadmin=False, puuids=("kimse",),
                        email="izleyen@example.test", kind="web")
        c.ids = ids
        yield c


def _get(c, **params):
    return c.get(f"/api/v1/profiles/{c.owner_id}/matches", params=params, headers=VIEWER)


def _history(c, **params):
    r = _get(c, **params)
    assert r.status_code == 200, r.text
    return r.json()


def _names(env, items):
    rev = {(("b" if k.startswith("B") else "main"), v): k for k, v in env.ids.items()}
    return [rev[(i["group"], i["match_id"])] for i in items]


def _walk(c, limit, **params):
    items, before, totals = [], None, set()
    while True:
        page = _history(c, limit=limit, **params, **({"before": before} if before else {}))
        assert len(page["items"]) <= limit
        totals.add(page["total"])
        items.extend(page["items"])
        before = page["next"]
        if before is None:
            return items, totals


def _decode(cursor):
    return json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))


# ── Parametresiz çağrı = eski davranış ─────────────────────────────────────

def test_no_params_keeps_old_order_cursor_format_and_only_adds_fields(env):
    full = _history(env, limit=100)
    assert _names(env, full["items"]) == ["B3", "A6", "A5", "A4", "A3", "A2", "B1", "A1"]
    assert full["total"] == 8 and full["next"] is None
    assert _history(env, limit=100, sort="newest") == full
    for item in full["items"]:
        assert set(item) == {"group", "group_label", "match_id", "played_at", "duration_s",
                             "status", "won", "team", "position", "champion", "items",
                             "stats", "rating_change", "winner_team", "participants"}
    # `next` eski biçimde: [played_at, grup, maç id, oyuncu id].
    page = _history(env, limit=2)
    last = page["items"][-1]
    assert _decode(page["next"]) == [last["played_at"], "main", last["match_id"], 2]
    rest = _history(env, limit=100, before=page["next"])
    assert page["items"] + rest["items"] == full["items"]


# ── Süzgeçler ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("params, expected", [
    ({"champion": "Ahri"}, ["A6", "A5", "A3", "B1", "A1"]),
    ({"champion": "aHRI"}, ["A6", "A5", "A3", "B1", "A1"]),   # büyük/küçük harf duyarsız
    ({"champion": "Ahr"}, []),                                 # tam ad
    ({"champion": "Zed"}, ["A2"]),
    ({"result": "win"}, ["A6", "A5", "A3", "B1", "A1"]),
    ({"result": "loss"}, ["B3", "A4", "A2"]),
    ({"position": "JUNGLE"}, ["A6", "A3", "A1"]),
    ({"position": "BOTTOM"}, ["B3", "B1"]),
    ({"position": "UTILITY"}, ["A4"]),
    ({"position": "TOP"}, []),
    ({"min_kda": 2}, ["A6", "A5", "A3", "A2", "B1", "A1"]),    # eşitlik dahil; null oran yok
    ({"min_kda": 0}, ["B3", "A6", "A5", "A3", "A2", "B1", "A1"]),
    ({"min_kda": 8.0}, ["A3", "A1"]),
    ({"min_kda": 16.5}, []),
    ({"champion": "ahri", "result": "win", "min_kda": 7}, ["A3", "A1"]),
    ({"champion": "Ahri", "position": "JUNGLE", "min_kda": 2}, ["A6", "A3", "A1"]),
    ({"position": "JUNGLE", "result": "loss"}, []),
    ({"result": "loss", "min_kda": 0}, ["B3", "A2"]),
])
def test_filters_alone_and_combined(env, params, expected):
    page = _history(env, limit=100, **params)
    assert _names(env, page["items"]) == expected
    assert page["total"] == len(expected)


def test_null_position_matches_no_position_filter(env):
    for pos in ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"):
        assert "A5" not in _names(env, _history(env, limit=100, position=pos)["items"])


def test_filter_values_match_the_item_fields(env):
    """Süzgeç, öğedeki alanlarla tutarlıdır (sahibin satırı)."""
    for item in _history(env, limit=100, result="win", champion="AHRI")["items"]:
        assert item["won"] is True and item["champion"].lower() == "ahri"
    for item in _history(env, limit=100, min_kda=2)["items"]:
        s = item["stats"]
        assert (s["kills"] + s["assists"]) / max(1, s["deaths"]) >= 2


# ── Sıralamalar + eşitlik kırılımı ─────────────────────────────────────────

EXPECTED_SORTS = {
    "newest": ["B3", "A6", "A5", "A4", "A3", "A2", "B1", "A1"],
    # Eşitlikte ikincil sıra her zaman played_at azalan + grup + maç id (azalan).
    "oldest": ["A1", "A2", "B1", "A3", "A4", "A6", "A5", "B3"],
    "kda_desc": ["A3", "A1", "A6", "A5", "A2", "B1", "B3", "A4"],
    "kda_asc": ["B3", "A6", "A5", "A2", "B1", "A1", "A3", "A4"],
    "duration_desc": ["A3", "B3", "A1", "A6", "A5", "A2", "B1", "A4"],
    "duration_asc": ["A6", "A5", "A2", "B1", "A1", "B3", "A3", "A4"],
}


@pytest.mark.parametrize("sort", SORTS)
def test_sort_orders_with_tiebreak(env, sort):
    page = _history(env, limit=100, sort=sort)
    assert _names(env, page["items"]) == EXPECTED_SORTS[sort]
    assert page["total"] == 8


def test_kda_sorts_put_uncomputable_ratio_last(env):
    for sort in ("kda_desc", "kda_asc"):
        items = _history(env, limit=100, sort=sort)["items"]
        assert items[-1]["stats"]["kills"] is None


@pytest.mark.parametrize("sort", SORTS)
@pytest.mark.parametrize("limit", [1, 2, 3])
def test_pagination_integrity_every_sort(env, sort, limit):
    full = _history(env, limit=100, sort=sort)
    paged, totals = _walk(env, limit, sort=sort)
    assert paged == full["items"]
    assert totals == {8}
    keys = [(i["group"], i["match_id"]) for i in paged]
    assert len(keys) == len(set(keys))
    # Parametresiz tam listeyle aynı küme.
    base = _history(env, limit=100)["items"]
    assert sorted(keys) == sorted((i["group"], i["match_id"]) for i in base)


@pytest.mark.parametrize("params", [
    {"champion": "ahri", "sort": "kda_asc"},
    {"result": "win", "sort": "duration_desc"},
    {"min_kda": 2, "sort": "oldest"},
    {"position": "JUNGLE", "sort": "kda_desc"},
])
def test_pagination_integrity_with_filters(env, params):
    full = _history(env, limit=100, **params)
    for limit in (1, 2):
        paged, totals = _walk(env, limit, **params)
        assert paged == full["items"]
        assert totals == {full["total"]} == {len(full["items"])}


def test_total_is_page_independent(env):
    first = _history(env, limit=1, result="win")
    second = _history(env, limit=1, result="win", before=first["next"])
    assert first["total"] == second["total"] == 5


# ── İmleç bağlama + geçersiz değerler ──────────────────────────────────────

def test_cursor_bound_to_filters_and_sort(env):
    kda = _history(env, limit=2, sort="kda_desc")["next"]
    plain = _history(env, limit=2)["next"]
    champ = _history(env, limit=1, champion="Ahri")["next"]
    for params in ({"before": kda},                                   # sıralama farklı
                   {"before": kda, "sort": "kda_asc"},
                   {"before": kda, "sort": "kda_desc", "result": "win"},  # süzgeç eklendi
                   {"before": plain, "result": "win"},                # eski biçim + süzgeç
                   {"before": plain, "sort": "oldest"},
                   {"before": champ, "champion": "Zed"},
                   {"before": champ}):                                # süzgeç kaldırıldı
        r = _get(env, limit=2, **params)
        assert r.status_code == 422, params
    # Aynı süzgeç (harf farkı yalnız) + aynı sıralama kabul edilir.
    assert _get(env, limit=1, champion="AHRI", before=champ).status_code == 200
    assert _get(env, limit=2, sort="kda_desc", before=kda).status_code == 200


@pytest.mark.parametrize("params", [
    {"result": "draw"}, {"result": "WIN"},
    {"position": "top"}, {"position": "MID"}, {"position": ""},
    {"sort": "random"}, {"sort": "NEWEST"},
    {"min_kda": -1}, {"min_kda": "abc"}, {"min_kda": "nan"}, {"min_kda": "inf"},
    {"champion": ""},
    {"before": "bozuk!!", "sort": "kda_desc"},
    {"before": base64.urlsafe_b64encode(b'{"s":"kda_desc","f":"x","k":[]}').decode()},
])
def test_invalid_values_are_422(env, params):
    assert _get(env, **params).status_code == 422, params


def test_forged_cursor_with_bad_key_types_is_422(env):
    from app.routers.profiles import _HistoryFilters

    digest = _HistoryFilters().digest()
    for key in ([0, "x", "2026", "main", 1, 1],      # sayı yerine metin
                [2, 1.0, "2026", "main", 1, 1],      # bayrak 0/1 değil
                [0, 1.0, "2026", "main", 1]):        # eksik bileşen
        body = json.dumps({"s": "kda_desc", "f": digest, "k": key}).encode()
        r = _get(env, sort="kda_desc", before=base64.urlsafe_b64encode(body).decode())
        assert r.status_code == 422, key


# ── participants + winner_team ─────────────────────────────────────────────

def test_participants_and_winner_team_match_group_match_response(env):
    items = _history(env, limit=100)["items"]
    assert items
    for item in items:
        headers = A_SYS if item["group"] == "main" else B_SYS
        match = env.get(f"/api/v1/matches/{item['match_id']}", headers=headers).json()
        assert item["winner_team"] == match["winner_team"]
        assert item["won"] == (item["team"] == item["winner_team"])
        expected = [{k: p[k] for k in ("player_id", "profile_id", "display_name", "team",
                                       "champion", "position")}
                    for p in match["participants"]]
        assert item["participants"] == expected
        assert len(item["participants"]) == 10
        teams = [p["team"] for p in item["participants"]]
        assert teams == sorted(teams)
        mine = [p for p in item["participants"] if p["profile_id"] == env.owner_id]
        assert len(mine) == 1
        assert (mine[0]["champion"], mine[0]["position"], mine[0]["team"]) == (
            item["champion"], item["position"], item["team"])
        others = [p for p in item["participants"] if p is not mine[0]]
        assert all(p["profile_id"] is None for p in others)


def test_participants_present_under_filters_and_sorts(env):
    for params in ({"sort": "kda_asc", "limit": 3}, {"champion": "ahri", "limit": 2}):
        for item in _history(env, **params)["items"]:
            assert len(item["participants"]) == 10


def test_participants_read_in_one_query_per_group(env, monkeypatch):
    """N+1 yok: sayfadaki maç sayısı arttıkça grup bağlantısı artmaz."""
    from app.routers import profiles

    real = profiles.connect
    calls = {"n": 0}

    def counting(path):
        calls["n"] += 1
        return real(path)

    monkeypatch.setattr(profiles, "connect", counting)
    _history(env, limit=100, sort="kda_desc", min_kda=0)
    assert calls["n"] == 2


# ── Çoklu grup + rulet/void ────────────────────────────────────────────────

def test_multi_group_filter_and_sort(env):
    page = _history(env, limit=100, champion="Ahri", min_kda=2, sort="kda_asc")
    # 2.0 eşitliği: A6/A5 (08-15, aynı grup → maç id azalan), B1 (08-12); sonra A1, A3.
    assert _names(env, page["items"]) == ["A6", "A5", "B1", "A1", "A3"]
    assert {i["group"] for i in page["items"]} == {"main", "b"}
    paged, _ = _walk(env, 1, champion="Ahri", min_kda=2, sort="kda_asc")
    assert paged == page["items"]


def test_roulette_included_with_filters_void_never(env):
    for params in ({"result": "win"}, {"champion": "Ahri"}, {"position": "JUNGLE"},
                   {"min_kda": 10}, {"sort": "kda_desc"}, {"sort": "oldest"},
                   {"sort": "duration_asc"}):
        items = _history(env, limit=100, **params)["items"]
        names = _names(env, items)
        assert "A3" in names, params
        assert "Avoid" not in names and "B2" not in names
        a3 = items[names.index("A3")]
        assert a3["status"] == "roulette" and a3["rating_change"] is None
    # min_kda=10 yalnız rulet maçını bulur; void maç (Ahri, 08-16) toplamda da yok.
    assert _history(env, limit=100, min_kda=10)["total"] == 1
    assert _history(env, limit=100, champion="Ahri")["total"] == 5
