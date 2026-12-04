"""2026-12-05 — `GET /players/{id}/matches` süzme + sıralama + `total`
(api_contract §2 "Oyuncunun maç geçmişi" → "Süzme ve sıralama"; anlamı
auth_contract §6 ile birebir). Kurallar sistem profili geçmişiyle AYNI koddan
(`services/match_history.py`) gelir; eşitlik kırılımı played_at azalan + maç id
azalandır."""
from __future__ import annotations

import base64
import json

import pytest
from conftest import make_role_payload

URL = "/api/v1/players/{}/matches"
SORTS = ("newest", "oldest", "kda_desc", "kda_asc", "duration_desc", "duration_asc")
OWNER_PUUID = "puuid-01"   # katılımcı 1 (takım 100, varsayılan koridor JUNGLE)
MATE_PUUID = "puuid-03"    # katılımcı 3 (takım 100) — süzgeç ONUN satırına bakmaz


def _owner_row(payload, idx, champion=None, position="keep", stats=None):
    """Yoldaki oyuncunun satırını değiştirir; koridor değişirse takım
    arkadaşıyla takas eder (takımda her rol tek kalsın)."""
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


def _m(game_id, played_at, winner_team=100, duration_s=1874, **owner):
    payload = make_role_payload(game_id, played_at=played_at, winner_team=winner_team)
    payload["duration_s"] = duration_s
    return _owner_row(payload, 1, **owner)


def _other(game_id, played_at):
    """Yoldaki oyuncunun YER ALMADIĞI maç (on farklı oyuncu)."""
    payload = make_role_payload(game_id, played_at=played_at)
    for i, part in enumerate(payload["participants"]):
        part["puuid"] = f"other-puuid-{i:02d}"
        part["riot_id"] = f"Other{i}#FAKE"
    return payload


def _ingest(client, payload) -> int:
    r = client.post("/api/v1/ingest/match", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["match_id"]


@pytest.fixture
def env(client, db):
    """Yoldaki oyuncunun satırları (KDA = (k+a)/max(1,d)):

    | ad  | played_at | şampiyon | koridor | K/D/A  | KDA  | süre | sonuç |
    | A1  | 08-11     | Ahri     | JUNGLE  | 7/2/9  | 8    | 1874 | W |
    | A2  | 08-12     | Zed      | MIDDLE  | 4/4/4  | 2    | 1500 | L |
    | A2b | 08-12 (=) | Ahri     | BOTTOM  | 6/3/0  | 2    | 1500 | W (id > A2) |
    | A3  | 08-13     | Ahri     | JUNGLE  | 10/0/6 | 16   | 2400 | W (rulet) |
    | A4  | 08-14     | Lux      | UTILITY | -/1/2  | null | null | L |
    | A5  | 08-15     | Ahri     | null    | 1/0/1  | 2    | 1500 | W |
    | A6  | 08-15 (=) | Ahri     | JUNGLE  | 1/0/1  | 2    | 1500 | W (id > A5) |
    | A7  | 08-18     | Ahri     | BOTTOM  | 0/5/1  | 0.2  | 2000 | L |
    Avoid (08-16, void) ve O1 (08-17, oyuncu yok) hiçbir zaman görünmez.
    """
    ids = {}
    ids["A1"] = _ingest(client, _m("A-1", "2026-08-11T20:00:00Z",
                                   stats={"kills": 7, "deaths": 2, "assists": 9}))
    ids["A2"] = _ingest(client, _m("A-2", "2026-08-12T20:00:00Z", winner_team=200,
                                   duration_s=1500, champion="Zed", position="MIDDLE",
                                   stats={"kills": 4, "deaths": 4, "assists": 4}))
    ids["A3"] = _ingest(client, _m("A-3", "2026-08-13T20:00:00Z", duration_s=2400,
                                   stats={"kills": 10, "deaths": 0, "assists": 6}))
    ids["A4"] = _ingest(client, _m("A-4", "2026-08-14T20:00:00Z", winner_team=200,
                                   duration_s=None, champion="Lux", position="UTILITY",
                                   stats={"kills": None, "deaths": 1, "assists": 2}))
    ids["A5"] = _ingest(client, _m("A-5", "2026-08-15T20:00:00Z", duration_s=1500,
                                   position=None,
                                   stats={"kills": 1, "deaths": 0, "assists": 1}))
    ids["A6"] = _ingest(client, _m("A-6", "2026-08-15T20:00:00Z", duration_s=1500,
                                   stats={"kills": 1, "deaths": 0, "assists": 1}))
    ids["Avoid"] = _ingest(client, _m("A-void", "2026-08-16T20:00:00Z", duration_s=120))
    ids["A2b"] = _ingest(client, _m("A-2b", "2026-08-12T20:00:00Z", duration_s=1500,
                                    position="BOTTOM",
                                    stats={"kills": 6, "deaths": 3, "assists": 0}))
    ids["O1"] = _ingest(client, _other("O-1", "2026-08-17T20:00:00Z"))
    ids["A7"] = _ingest(client, _m("A-7", "2026-08-18T20:00:00Z", winner_team=200,
                                   duration_s=2000, position="BOTTOM",
                                   stats={"kills": 0, "deaths": 5, "assists": 1}))
    conn = db()
    # 120 sn'lik maç ingest'te kendiliğinden void olur (remake kuralı).
    assert conn.execute("SELECT status FROM matches WHERE id = ?",
                        (ids["Avoid"],)).fetchone()[0] == "void"
    with conn:
        conn.execute("UPDATE matches SET status = 'roulette' WHERE id = ?", (ids["A3"],))
    pids = {r["puuid"]: r["id"] for r in conn.execute("SELECT id, puuid FROM players")}
    conn.close()
    assert client.post("/api/v1/admin/replay").status_code == 200
    client.ids = ids
    client.pid = pids[OWNER_PUUID]
    client.mate = pids[MATE_PUUID]
    client.outsider = pids["other-puuid-00"]
    return client


def _get(c, pid=None, **params):
    return c.get(URL.format(c.pid if pid is None else pid), params=params)


def _history(c, pid=None, **params):
    r = _get(c, pid, **params)
    assert r.status_code == 200, r.text
    return r.json()


def _names(env, items):
    rev = {v: k for k, v in env.ids.items()}
    return [rev[i["id"]] for i in items]


def _walk(c, limit, **params):
    items, before, totals, pages = [], None, set(), 0
    while True:
        page = _history(c, limit=limit, **params, **({"before": before} if before else {}))
        assert len(page["items"]) <= limit
        totals.add(page["total"])
        items.extend(page["items"])
        pages += 1
        assert pages < 50
        before = page["next"]
        if before is None:
            return items, totals
        assert len(page["items"]) == limit


def _decode(cursor):
    return json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))


def _owner(item, pid):
    mine = [p for p in item["participants"] if p["player_id"] == pid]
    assert len(mine) == 1
    return mine[0]


# ── Parametresiz çağrı = eski davranış (+ total) ───────────────────────────

ALL_NEWEST = ["A7", "A6", "A5", "A4", "A3", "A2b", "A2", "A1"]


def test_no_params_keeps_old_order_and_shape(env):
    full = _history(env, limit=50)
    assert set(full) == {"items", "next", "total"}
    assert _names(env, full["items"]) == ALL_NEWEST
    assert full["total"] == 8 and full["next"] is None
    assert _history(env, limit=50, sort="newest") == full
    listed = {m["id"]: m for m in env.get("/api/v1/matches?limit=200").json()}
    for item in full["items"]:
        assert item == listed[item["id"]]  # öğe şekli GET /matches ile birebir (k* sızmaz)


def test_no_params_cursor_is_legacy_format(env):
    from app.services.match_cursor import decode_match_cursor, encode_match_cursor

    page = _history(env, limit=2)
    last = page["items"][-1]
    assert _decode(page["next"]) == [last["played_at"], last["id"]]
    assert page["next"] == encode_match_cursor(last["played_at"], last["id"])
    assert decode_match_cursor(page["next"]) == (last["played_at"], last["id"])
    # Önceki sürümün ürettiği imleç (aynı yardımcı) okunmaya devam eder.
    old = encode_match_cursor(last["played_at"], last["id"])
    rest = _history(env, limit=50, before=old)
    assert page["items"] + rest["items"] == _history(env, limit=50)["items"]
    assert rest["total"] == 8


# ── Süzgeçler ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("params, expected", [
    ({"champion": "Ahri"}, ["A7", "A6", "A5", "A3", "A2b", "A1"]),
    ({"champion": "aHRI"}, ["A7", "A6", "A5", "A3", "A2b", "A1"]),   # harf duyarsız
    ({"champion": "Ahr"}, []),                                        # tam ad
    ({"champion": "Zed"}, ["A2"]),
    ({"champion": "Lux"}, ["A4"]),
    ({"result": "win"}, ["A6", "A5", "A3", "A2b", "A1"]),
    ({"result": "loss"}, ["A7", "A4", "A2"]),
    ({"position": "JUNGLE"}, ["A6", "A3", "A1"]),
    ({"position": "BOTTOM"}, ["A7", "A2b"]),
    ({"position": "MIDDLE"}, ["A2"]),
    ({"position": "UTILITY"}, ["A4"]),
    ({"position": "TOP"}, []),
    ({"min_kda": 2}, ["A6", "A5", "A3", "A2b", "A2", "A1"]),   # eşitlik dahil; null yok
    ({"min_kda": 0}, ["A7", "A6", "A5", "A3", "A2b", "A2", "A1"]),
    ({"min_kda": 8.0}, ["A3", "A1"]),
    ({"min_kda": 16.5}, []),
    ({"champion": "ahri", "result": "win", "min_kda": 7}, ["A3", "A1"]),
    ({"champion": "Ahri", "position": "JUNGLE", "min_kda": 2}, ["A6", "A3", "A1"]),
    ({"position": "JUNGLE", "result": "loss"}, []),
    ({"result": "loss", "min_kda": 0}, ["A7", "A2"]),
    ({"champion": "Ahri", "position": "BOTTOM", "result": "loss"}, ["A7"]),
])
def test_filters_alone_and_combined(env, params, expected):
    page = _history(env, limit=50, **params)
    assert _names(env, page["items"]) == expected
    assert page["total"] == len(expected)


def test_null_position_matches_no_position_filter(env):
    for pos in ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"):
        assert "A5" not in _names(env, _history(env, limit=50, position=pos)["items"])


def test_filters_use_the_path_players_row(env):
    """Süzgeç yoldaki oyuncunun O MAÇTAKİ satırına bakar."""
    for item in _history(env, limit=50, result="win", champion="AHRI")["items"]:
        me = _owner(item, env.pid)
        assert me["champion"].lower() == "ahri" and me["team"] == item["winner_team"]
    for item in _history(env, limit=50, min_kda=2)["items"]:
        s = _owner(item, env.pid)["stats"]
        assert (s["kills"] + s["assists"]) / max(1, s["deaths"]) >= 2
    for item in _history(env, limit=50, position="BOTTOM")["items"]:
        assert _owner(item, env.pid)["position"] == "BOTTOM"


def test_other_players_rows_do_not_mix_in(env):
    # Takım arkadaşı (katılımcı 3) A2'de de Ahri oynadı; Zed yalnız yoldaki oyuncunun.
    assert _history(env, env.mate, champion="Zed")["total"] == 0
    mate = _history(env, env.mate, limit=50, champion="Ahri")
    assert _names(env, mate["items"]) == ALL_NEWEST and mate["total"] == 8
    # Arkadaşın K/D/A'sı sözleşme örneğinin değeri: hepsi aynı oran → min_kda hepsini
    # ya geçirir ya hiçbirini; yoldaki oyuncunun 16'lık A3'ü ona yansımaz.
    assert _history(env, env.mate, min_kda=16)["total"] == 0
    # Yer almadığı maç (O1) hiçbir süzgeçte gelmez; O1'in oyuncusunda yalnız O1 var.
    for params in ({}, {"champion": "Ahri"}, {"sort": "oldest"}, {"min_kda": 0}):
        assert "O1" not in _names(env, _history(env, limit=50, **params)["items"])
    outsider = _history(env, env.outsider, limit=50, sort="kda_desc")
    assert _names(env, outsider["items"]) == ["O1"] and outsider["total"] == 1


# ── Sıralamalar + eşitlik kırılımı ─────────────────────────────────────────

EXPECTED_SORTS = {
    "newest": ALL_NEWEST,
    # Eşitlikte ikincil sıra her zaman played_at azalan + maç id azalan.
    "oldest": ["A1", "A2b", "A2", "A3", "A4", "A6", "A5", "A7"],
    "kda_desc": ["A3", "A1", "A6", "A5", "A2b", "A2", "A7", "A4"],
    "kda_asc": ["A7", "A6", "A5", "A2b", "A2", "A1", "A3", "A4"],
    "duration_desc": ["A3", "A7", "A1", "A6", "A5", "A2b", "A2", "A4"],
    "duration_asc": ["A6", "A5", "A2b", "A2", "A1", "A7", "A3", "A4"],
}


@pytest.mark.parametrize("sort", SORTS)
def test_sort_orders_with_tiebreak(env, sort):
    page = _history(env, limit=50, sort=sort)
    assert _names(env, page["items"]) == EXPECTED_SORTS[sort]
    assert page["total"] == 8


def test_null_kda_and_null_duration_last_both_directions(env):
    for sort in ("kda_desc", "kda_asc"):
        items = _history(env, limit=50, sort=sort)["items"]
        assert _owner(items[-1], env.pid)["stats"]["kills"] is None
    for sort in ("duration_desc", "duration_asc"):
        items = _history(env, limit=50, sort=sort)["items"]
        assert items[-1]["duration_s"] is None
        assert all(i["duration_s"] is not None for i in items[:-1])


@pytest.mark.parametrize("sort", SORTS)
@pytest.mark.parametrize("limit", [1, 2, 3])
def test_pagination_integrity_every_sort(env, sort, limit):
    full = _history(env, limit=50, sort=sort)
    paged, totals = _walk(env, limit, sort=sort)
    assert paged == full["items"]
    assert totals == {8}
    ids = [i["id"] for i in paged]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("params", [
    {"champion": "ahri", "sort": "kda_asc"},
    {"result": "win", "sort": "duration_desc"},
    {"min_kda": 2, "sort": "oldest"},
    {"position": "JUNGLE", "sort": "kda_desc"},
    {"champion": "Ahri"},                       # süzgeçli newest: yeni imleç biçimi
    {"result": "loss", "min_kda": 0, "sort": "duration_asc"},
])
def test_pagination_integrity_with_filters(env, params):
    full = _history(env, limit=50, **params)
    for limit in (1, 2):
        paged, totals = _walk(env, limit, **params)
        assert paged == full["items"]
        assert totals == {full["total"]} == {len(full["items"])}


def test_filtered_cursor_is_bound_format(env):
    page = _history(env, limit=1, champion="Ahri")
    body = _decode(page["next"])
    assert set(body) == {"s", "f", "k"} and body["s"] == "newest"
    last = page["items"][-1]
    assert body["k"] == [last["played_at"], last["id"]]


# ── total ──────────────────────────────────────────────────────────────────

def test_total_independent_of_page_and_cursor(env):
    first = _history(env, limit=1, result="win")
    second = _history(env, limit=1, result="win", before=first["next"])
    assert first["total"] == second["total"] == 5
    plain1 = _history(env, limit=1)
    plain2 = _history(env, limit=3, before=plain1["next"])
    assert plain1["total"] == plain2["total"] == 8


def test_total_excludes_void_includes_roulette(env):
    # Avoid (Ahri, JUNGLE, 08-16) void: sayılmaz; A3 rulet: sayılır.
    assert _history(env, champion="Ahri")["total"] == 6
    assert _history(env, position="JUNGLE")["total"] == 3
    assert _history(env, min_kda=10)["total"] == 1
    for params in ({"result": "win"}, {"champion": "Ahri"}, {"position": "JUNGLE"},
                   {"min_kda": 10}, {"sort": "kda_desc"}, {"sort": "duration_asc"}):
        items = _history(env, limit=50, **params)["items"]
        names = _names(env, items)
        assert "A3" in names and "Avoid" not in names, params
        assert items[names.index("A3")]["status"] == "roulette"


def test_total_zero_for_player_without_matches(env, db):
    conn = db()
    with conn:
        conn.execute("INSERT INTO players (puuid, display_name, riot_id)"
                     " VALUES ('lonely', 'Lonely', 'Lonely#FAKE')")
    pid = conn.execute("SELECT id FROM players WHERE puuid = 'lonely'").fetchone()[0]
    conn.close()
    assert _history(env, pid, champion="Ahri", sort="kda_desc") == {
        "items": [], "next": None, "total": 0}


# ── İmleç bağlama + geçersiz değerler ──────────────────────────────────────

def test_cursor_bound_to_filters_and_sort(env):
    from app.services.match_history import CURSOR_MISMATCH

    kda = _history(env, limit=2, sort="kda_desc")["next"]
    plain = _history(env, limit=2)["next"]
    champ = _history(env, limit=1, champion="Ahri")["next"]
    for params in ({"before": kda},                                       # sıralama farklı
                   {"before": kda, "sort": "kda_asc"},
                   {"before": kda, "sort": "kda_desc", "result": "win"},  # süzgeç eklendi
                   {"before": plain, "result": "win"},                    # eski biçim + süzgeç
                   {"before": plain, "sort": "oldest"},
                   {"before": champ, "champion": "Zed"},
                   {"before": champ}):                                    # süzgeç kaldırıldı
        r = _get(env, limit=2, **params)
        assert r.status_code == 422, params
        assert r.json()["detail"] == CURSOR_MISMATCH, params
    # Aynı süzgeç (harf farkı yalnız) + aynı sıralama kabul edilir.
    assert _get(env, limit=1, champion="AHRI", before=champ).status_code == 200
    assert _get(env, limit=2, sort="kda_desc", before=kda).status_code == 200


def test_profile_cursor_is_not_accepted(env):
    """Sistem profili imleci (4 bileşenli eşitlik kırılımı) bu uçta bozuktur."""
    from app.services.match_history import CURSOR_INVALID, HistoryFilters

    legacy4 = base64.urlsafe_b64encode(
        json.dumps(["2026-08-15T20:00:00Z", "main", 5, 2]).encode()).decode()
    r = _get(env, before=legacy4)
    assert r.status_code == 422 and r.json()["detail"] == CURSOR_INVALID
    body = {"s": "kda_desc", "f": HistoryFilters().digest(),
            "k": [0, 2.0, "2026-08-15T20:00:00Z", "main", 5, 2]}
    r = _get(env, sort="kda_desc",
             before=base64.urlsafe_b64encode(json.dumps(body).encode()).decode())
    assert r.status_code == 422 and r.json()["detail"] == CURSOR_INVALID


@pytest.mark.parametrize("params", [
    {"result": "draw"}, {"result": "WIN"},
    {"position": "top"}, {"position": "MID"}, {"position": ""},
    {"sort": "random"}, {"sort": "NEWEST"},
    {"min_kda": -1}, {"min_kda": "abc"}, {"min_kda": "nan"}, {"min_kda": "inf"},
    {"min_kda": "-inf"},
    {"champion": ""}, {"champion": "x" * 65},
    {"before": "bozuk!!", "sort": "kda_desc"},
    {"before": base64.urlsafe_b64encode(b'{"s":"kda_desc","f":"x","k":[]}').decode()},
])
def test_invalid_values_are_422(env, params):
    assert _get(env, **params).status_code == 422, params


def test_min_kda_not_finite_detail_matches_profile(env):
    from app.services.match_history import MIN_KDA_NOT_FINITE

    r = _get(env, min_kda="inf")
    assert r.status_code == 422 and r.json()["detail"] == MIN_KDA_NOT_FINITE


def test_forged_cursor_with_bad_key_types_is_422(env):
    from app.services.match_history import HistoryFilters

    digest = HistoryFilters().digest()
    for key in ([0, "x", "2026", 1],      # sayı yerine metin
                [2, 1.0, "2026", 1],      # bayrak 0/1 değil
                [0, 1.0, "2026"],         # eksik bileşen
                [0, 1.0, "2026", True]):  # bool id değil
        body = json.dumps({"s": "kda_desc", "f": digest, "k": key}).encode()
        r = _get(env, sort="kda_desc", before=base64.urlsafe_b64encode(body).decode())
        assert r.status_code == 422, key


def test_unknown_player_404_with_filters(env):
    assert _get(env, 9999, champion="Ahri", sort="kda_desc").status_code == 404


# ── Tek tanım + sorgu sayısı ───────────────────────────────────────────────

def test_profile_and_player_share_one_definition():
    from app.routers import players, profiles
    from app.services import match_history as mh

    assert profiles.KDA_RATIO_SQL is mh.KDA_RATIO_SQL
    assert profiles._HistoryFilters is mh.HistoryFilters
    assert profiles.CURSOR_MISMATCH is mh.CURSOR_MISMATCH
    assert set(players._HISTORY_SORT_KEYS) == set(profiles._SORT_KEYS) == set(SORTS)
    for sort in SORTS:
        # Aynı ana anahtar; yalnız eşitlik kırılımı uca özgü.
        n_p = len(players._HISTORY_SORT_KEYS[sort]) - len(players._HISTORY_TIEBREAK)
        n_q = len(profiles._SORT_KEYS[sort]) - len(profiles._TIEBREAK)
        assert players._HISTORY_SORT_KEYS[sort][:n_p] == profiles._SORT_KEYS[sort][:n_q]


def test_constant_history_queries_per_page(env, monkeypatch):
    """N+1 yok: istek başına bir sayım + bir sayfa sorgusu (serileştirme ayrı)."""
    from app import deps

    real = deps.connect
    seen: list[str] = []

    def tracing(path):
        conn = real(path)
        conn.set_trace_callback(seen.append)
        return conn

    monkeypatch.setattr(deps, "connect", tracing)
    for params in ({"limit": 50}, {"limit": 2, "champion": "Ahri", "sort": "kda_desc"},
                   {"limit": 50, "min_kda": 0, "sort": "duration_asc"}):
        seen.clear()
        _history(env, **params)
        scope = "FROM matches m JOIN match_participants mp ON mp.match_id = m.id"
        scoped = [s for s in seen if scope in " ".join(s.split())]
        assert len([s for s in scoped if "COUNT(*)" in s]) == 1, params
        assert len([s for s in scoped if "LIMIT" in s]) == 1, params
