"""Arayüz turu — `GET /players/{id}/matches` (api_contract §2 "Oyuncunun maç geçmişi").

Öğe şekli `GET /matches` liste öğesiyle birebir aynı; yalnız oyuncunun yer aldığı
valid + roulette maçlar; played_at azalan, eşitlikte id azalan; opak imleç.
"""
from __future__ import annotations

import base64
import json

import pytest
from conftest import API_KEY, make_role_payload
from test_group_resolution import MEMBER, OUTSIDER, SYS, env  # noqa: F401 (fixture)

URL = "/api/v1/players/{}/matches"


def _payload(game_id: str, played_at: str, other: bool = False):
    """other=True: oyuncular 11..20 (puuid'ler farklı) — oyuncu 1'in maçı DEĞİL."""
    p = make_role_payload(game_id, played_at=played_at)
    if other:
        for i, part in enumerate(p["participants"]):
            part["puuid"] = f"other-puuid-{i:02d}"
            part["riot_id"] = f"Other{i}#FAKE"
    return p


def _ingest(client, game_id, played_at, other=False) -> int:
    r = client.post("/api/v1/ingest/match", json=_payload(game_id, played_at, other))
    assert r.status_code == 201, r.text
    return r.json()["match_id"]


def _set_status(db, match_id, status):
    conn = db()
    with conn:
        conn.execute("UPDATE matches SET status = ? WHERE id = ?", (status, match_id))
    conn.close()


def _cursor(obj) -> str:
    raw = json.dumps(obj).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _ids(resp):
    return [m["id"] for m in resp.json()["items"]]


def test_item_shape_equals_matches_list_item(client):
    _ingest(client, "s-1", "2026-08-11T20:00:00Z")
    _ingest(client, "s-2", "2026-08-12T20:00:00Z")
    mine = client.get(URL.format(1))
    assert mine.status_code == 200
    body = mine.json()
    assert set(body) == {"items", "next", "total"} and body["next"] is None
    listed = {m["id"]: m for m in client.get("/api/v1/matches?limit=200").json()}
    assert len(body["items"]) == 2
    for item in body["items"]:
        assert item == listed[item["id"]]
        assert len(item["participants"]) == 10
        assert "rating_change" in item["participants"][0]
        assert "items" in item["participants"][0]
        assert "profile_id" in item["participants"][0]
        assert "roulette" in item


def test_only_matches_with_the_player(client):
    a = _ingest(client, "m-a", "2026-08-11T20:00:00Z")
    _ingest(client, "m-b", "2026-08-12T20:00:00Z", other=True)
    c = _ingest(client, "m-c", "2026-08-13T20:00:00Z")
    assert _ids(client.get(URL.format(1))) == [c, a]
    assert _ids(client.get(URL.format(11))) == [2]  # yalnız "other" maçı


def test_void_excluded_roulette_included(client, db):
    ok = _ingest(client, "v-ok", "2026-08-11T20:00:00Z")
    voided = _ingest(client, "v-void", "2026-08-12T20:00:00Z")
    rlt = _ingest(client, "v-rlt", "2026-08-13T20:00:00Z")
    assert client.post(f"/api/v1/matches/{voided}/void").status_code == 200
    _set_status(db, rlt, "roulette")
    assert client.post("/api/v1/admin/replay").status_code == 200  # roulette rating dışı
    body = client.get(URL.format(1)).json()
    assert [m["id"] for m in body["items"]] == [rlt, ok]
    roulette_item = body["items"][0]
    assert roulette_item["status"] == "roulette"
    assert all(p["rating_change"] is None for p in roulette_item["participants"])


@pytest.mark.raw_ingest
def test_pending_submission_excluded(client):
    from fastapi.testclient import TestClient

    r = TestClient(client.app).post(
        "/api/v1/ingest/match", json=_payload("pend-1", "2026-08-11T20:00:00Z"),
        headers={"X-API-Key": API_KEY},
    )
    assert r.status_code == 201, r.text
    assert "submission_id" in r.json()
    # Bekleyen gönderim maç tablolarında yoktur; oyuncu da yaratılmamıştır.
    assert client.get(URL.format(1)).status_code == 404


def test_ordering_and_tie_break_by_id_desc(client):
    same = "2026-08-11T20:00:00Z"
    first = _ingest(client, "t-1", same)
    second = _ingest(client, "t-2", same)
    older = _ingest(client, "t-0", "2026-08-10T20:00:00Z")
    newer = _ingest(client, "t-3", "2026-08-12T20:00:00Z")
    assert _ids(client.get(URL.format(1))) == [newer, second, first, older]


def test_pagination_no_duplicates_or_gaps(client):
    expected = []
    for i in range(7):
        # i=2,3 ve 4,5 aynı played_at: sayfa sınırı eşitlik üstüne düşsün.
        day = 10 + (i // 2)
        expected.append(_ingest(client, f"p-{i}", f"2026-08-{day}T20:00:00Z"))
    expected.sort(key=lambda mid: mid, reverse=True)
    # beklenen: played_at azalan, eşitlikte id azalan
    full = _ids(client.get(URL.format(1) + "?limit=50"))
    assert len(full) == 7 and sorted(full) == sorted(expected)

    for limit in (1, 2, 3):
        seen, before, pages = [], None, 0
        while True:
            q = f"?limit={limit}" + (f"&before={before}" if before else "")
            body = client.get(URL.format(1) + q).json()
            assert len(body["items"]) <= limit
            seen += [m["id"] for m in body["items"]]
            pages += 1
            before = body["next"]
            if before is None:
                break
            assert len(body["items"]) == limit
            assert pages < 20
        assert seen == full

    # Tam sığan sayfa: next null.
    assert client.get(URL.format(1) + "?limit=7").json()["next"] is None
    assert client.get(URL.format(1) + "?limit=6").json()["next"] is not None


def test_default_limit_is_20(client):
    for i in range(21):
        _ingest(client, f"d-{i}", f"2026-08-{i + 1:02d}T20:00:00Z")
    body = client.get(URL.format(1)).json()
    assert len(body["items"]) == 20 and body["next"] is not None


@pytest.mark.parametrize("bad", [
    "!!!", "bozuk imleç", _cursor([1, 2]), _cursor(["x", "y"]), _cursor(["x"]),
    _cursor({"a": 1}), _cursor(["2026-08-11T20:00:00Z", True]),
    base64.urlsafe_b64encode(b"not json").decode(),
])
def test_bad_cursor_422(client, bad):
    _ingest(client, "c-1", "2026-08-11T20:00:00Z")
    assert client.get(URL.format(1), params={"before": bad}).status_code == 422


@pytest.mark.parametrize("limit", [0, -1, 51, 1000, "abc"])
def test_limit_bounds_422(client, limit):
    _ingest(client, "l-1", "2026-08-11T20:00:00Z")
    assert client.get(URL.format(1), params={"limit": limit}).status_code == 422


def test_limit_edges_ok(client):
    _ingest(client, "e-1", "2026-08-11T20:00:00Z")
    assert client.get(URL.format(1) + "?limit=1").status_code == 200
    assert client.get(URL.format(1) + "?limit=50").status_code == 200


def test_unknown_player_404(client):
    _ingest(client, "u-1", "2026-08-11T20:00:00Z")
    assert client.get(URL.format(9999)).status_code == 404


def test_player_without_matches_empty(client, db):
    _ingest(client, "z-1", "2026-08-11T20:00:00Z")
    conn = db()
    with conn:
        conn.execute("INSERT INTO players (puuid, display_name, riot_id)"
                     " VALUES ('lonely', 'Lonely', 'Lonely#FAKE')")
    pid = conn.execute("SELECT id FROM players WHERE puuid = 'lonely'").fetchone()[0]
    conn.close()
    assert client.get(URL.format(pid)).json() == {"items": [], "next": None, "total": 0}


# ── yetki + çoklu grup yalıtımı ────────────────────────────────────────────

def test_no_session_401(env):  # noqa: F811
    for headers in ({}, {"X-Group": "main"}):
        assert env.get(URL.format(1), headers=headers).status_code == 401


def test_non_member_403(env):  # noqa: F811
    r = env.get(URL.format(1), headers={**MEMBER, "X-Group": "b"})
    assert r.status_code == 403
    r = env.get(URL.format(1), headers={**OUTSIDER, "X-Group": "main"})
    assert r.status_code == 403


def test_member_reads_own_group(env):  # noqa: F811
    r = env.get(URL.format(1), headers={**MEMBER, "X-Group": "main"})
    assert r.status_code == 200 and len(r.json()["items"]) == 1


def test_other_group_player_does_not_leak(env):  # noqa: F811
    main = env.get(URL.format(1), headers={**SYS, "X-Group": "main"}).json()
    b = env.get(URL.format(1), headers={**SYS, "X-Group": "b"}).json()
    assert [m["source_game_id"] for m in main["items"]] == ["A-1"]
    assert [m["source_game_id"] for m in b["items"]] == ["B-1"]
    names = {p["display_name"] for m in main["items"] for p in m["participants"]}
    assert not any(n.startswith("BPlayer") for n in names)
    # Her grupta yalnız kendi 10 oyuncusu var: id 11 hiçbirinde yok → 404.
    assert env.get(URL.format(11), headers={**SYS, "X-Group": "main"}).status_code == 404
