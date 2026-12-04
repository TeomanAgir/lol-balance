"""`GET /matches?paged=1` — sayfalı maç listesi (api_contract §3 "Sayfalı maç listesi").

Çıplak biçim (paged yok) DEĞİŞMEZ; sayfalı biçim `{"items", "next"}` döner.
"""
from __future__ import annotations

import base64
import json

import pytest
from conftest import API_KEY, make_role_payload
from test_group_resolution import MEMBER, OUTSIDER, SYS, env  # noqa: F401 (fixture)

URL = "/api/v1/matches"


def _ingest(client, game_id, played_at) -> int:
    r = client.post("/api/v1/ingest/match",
                    json=make_role_payload(game_id, played_at=played_at))
    assert r.status_code == 201, r.text
    return r.json()["match_id"]


def _submit_pending(client, game_id, played_at) -> int:
    """raw_ingest testlerinde: API anahtarıyla gönder → bekleyen gönderim."""
    from fastapi.testclient import TestClient

    r = TestClient(client.app).post(
        "/api/v1/ingest/match", json=make_role_payload(game_id, played_at=played_at),
        headers={"X-API-Key": API_KEY})
    assert r.status_code == 201, r.text
    return r.json()["submission_id"]


def _approve(client, sid) -> None:
    r = client.post(f"/api/v1/admin/submissions/{sid}/approve")
    assert r.status_code == 200, r.text


def _walk(client, limit, extra="") -> tuple[list[dict], int]:
    items, before, pages = [], None, 0
    while True:
        q = f"?paged=1&limit={limit}{extra}" + (f"&before={before}" if before else "")
        body = client.get(URL + q).json()
        assert set(body) == {"items", "next"}
        assert len(body["items"]) <= limit
        items += body["items"]
        pages += 1
        before = body["next"]
        if before is None:
            return items, pages
        assert len(body["items"]) == limit
        assert pages < 50


def _seed_seven(client) -> None:
    for i in range(7):
        # i=2,3 ve 4,5 aynı played_at: sayfa sınırı eşitlik üstüne düşsün.
        _ingest(client, f"p-{i}", f"2026-08-{10 + i // 2}T20:00:00Z")


def test_bare_format_unchanged(client):
    _seed_seven(client)
    bare = client.get(URL).json()
    assert isinstance(bare, list) and len(bare) == 7
    assert client.get(URL + "?limit=3").json() == bare[:3]
    assert client.get(URL + "?limit=200").json() == bare
    assert client.get(URL + "?include_pending=1").json() == bare


def test_paged_item_shape_equals_bare_item(client):
    _seed_seven(client)
    bare = client.get(URL + "?limit=200").json()
    body = client.get(URL + "?paged=1&limit=50").json()
    assert body["next"] is None and len(body["items"]) == 7
    assert body["items"] == bare
    for a, b in zip(body["items"], bare):
        assert set(a) == set(b)
        for k in a:
            assert a[k] == b[k]
    assert client.get(URL + "?paged=true&limit=50").json() == body
    # Varsayılan limit 20.
    assert client.get(URL + "?paged=1").json() == body


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_pagination_integrity(client, limit):
    _seed_seven(client)
    full = client.get(URL + "?limit=200").json()
    items, pages = _walk(client, limit)
    assert items == full  # aynı sıra, tekrar/atlama yok
    assert pages == -(-7 // limit)


def test_full_last_page_has_null_next(client):
    _seed_seven(client)
    assert client.get(URL + "?paged=1&limit=7").json()["next"] is None
    assert client.get(URL + "?paged=1&limit=6").json()["next"] is not None
    # 6'lık sayfadan sonra kalan tek maç, ardından next null.
    first = client.get(URL + "?paged=1&limit=6").json()
    last = client.get(URL + f"?paged=1&limit=6&before={first['next']}").json()
    assert len(last["items"]) == 1 and last["next"] is None
    # Tam dolu SON sayfa: 7 maç, limit 1 → son sayfa 1 öğe ve next null (_walk doğrular).
    _, pages = _walk(client, 1)
    assert pages == 7


def test_equal_played_at_tie_break_id_desc(client):
    same = "2026-08-11T20:00:00Z"
    a = _ingest(client, "t-1", same)
    b = _ingest(client, "t-2", same)
    c = _ingest(client, "t-3", same)
    older = _ingest(client, "t-0", "2026-08-10T20:00:00Z")
    assert [m["id"] for m in client.get(URL + "?paged=1").json()["items"]] == [c, b, a, older]
    items, _ = _walk(client, 1)
    assert [m["id"] for m in items] == [c, b, a, older]


def test_void_match_in_list(client):
    ok = _ingest(client, "v-ok", "2026-08-11T20:00:00Z")
    voided = _ingest(client, "v-void", "2026-08-12T20:00:00Z")
    assert client.post(f"/api/v1/matches/{voided}/void").status_code == 200
    items = client.get(URL + "?paged=1").json()["items"]
    assert [(m["id"], m["status"]) for m in items] == [(voided, "void"), (ok, "valid")]
    assert items == client.get(URL).json()


def test_empty_group(client):
    assert client.get(URL + "?paged=1").json() == {"items": [], "next": None}


# ── include_pending ────────────────────────────────────────────────────────

@pytest.mark.raw_ingest
def test_include_pending_first_page_only(client):
    # Maçlar (onaylı): 08-10 .. 08-14 ; bekleyenler: biri en eski, biri en yeni,
    # biri bir maçla AYNI played_at'te (bekleyen önce gelir).
    for i in range(5):
        _approve(client, _submit_pending(client, f"m-{i}", f"2026-08-{10 + i}T20:00:00Z"))
    p_old = _submit_pending(client, "pend-old", "2026-07-01T20:00:00Z")
    p_new = _submit_pending(client, "pend-new", "2026-08-20T20:00:00Z")
    p_tie = _submit_pending(client, "pend-tie", "2026-08-12T20:00:00Z")

    def tag(m):
        return ("pending", m["submission_id"]) if m["id"] is None else ("match", m["id"])

    # include_pending yokken hiç bekleyen yok.
    plain = client.get(URL + "?paged=1&limit=2").json()
    assert all(m["id"] is not None for m in plain["items"])

    first = client.get(URL + "?paged=1&limit=2&include_pending=1").json()
    # 2 maç (08-14, 08-13) + HEPSİ bekleyen (limit'e sayılmaz) = 5 öğe; sıra: played_at azalan.
    kinds = [tag(m) for m in first["items"]]
    assert len(kinds) == 5
    assert kinds[0] == ("pending", p_new)
    assert kinds[1:3] == [("match", 5), ("match", 4)]
    # Eski tarihli bekleyenler de ilk sayfada (played_at sırasına harmanlanmış).
    assert kinds[3:] == [("pending", p_tie), ("pending", p_old)]
    assert first["next"] is not None
    # Sayfa maç alanları çıplak maçlarla aynı.
    matches_only = [m for m in first["items"] if m["id"] is not None]
    assert matches_only == plain["items"]

    # İkinci sayfada ve sonrasında bekleyen YOK; imleç yalnız maçlar üzerinden.
    items, before = [], first["next"]
    while before:
        body = client.get(URL + f"?paged=1&limit=2&include_pending=1&before={before}").json()
        items += body["items"]
        before = body["next"]
    assert [m["id"] for m in items] == [3, 2, 1]
    assert all(m["id"] is not None for m in items)


@pytest.mark.raw_ingest
def test_include_pending_tie_pending_first_and_limit_not_counted(client):
    _approve(client, _submit_pending(client, "a", "2026-08-12T20:00:00Z"))
    tie = _submit_pending(client, "b", "2026-08-12T20:00:00Z")
    body = client.get(URL + "?paged=1&limit=1&include_pending=1").json()
    assert [(m["id"], m.get("submission_id")) for m in body["items"]] == [(None, tie), (1, None)]
    assert body["next"] is None  # ardında maç yok


@pytest.mark.raw_ingest
def test_include_pending_only_pending_no_matches(client):
    sid = _submit_pending(client, "solo", "2026-08-12T20:00:00Z")
    body = client.get(URL + "?paged=1&include_pending=1").json()
    assert [m["submission_id"] for m in body["items"]] == [sid] and body["next"] is None


# ── doğrulama ──────────────────────────────────────────────────────────────

def test_before_alone_422(client):
    _ingest(client, "b-1", "2026-08-11T20:00:00Z")
    _ingest(client, "b-2", "2026-08-12T20:00:00Z")
    cur = client.get(URL + "?paged=1&limit=1").json()["next"]
    assert cur
    assert client.get(URL, params={"before": cur}).status_code == 422
    assert client.get(URL, params={"before": cur, "limit": 5}).status_code == 422


def _cursor(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


@pytest.mark.parametrize("bad", [
    "!!!", "bozuk imleç", _cursor([1, 2]), _cursor(["x", "y"]), _cursor(["x"]),
    _cursor({"a": 1}), _cursor(["2026-08-11T20:00:00Z", True]),
    base64.urlsafe_b64encode(b"not json").decode(),
])
def test_bad_cursor_422(client, bad):
    _ingest(client, "c-1", "2026-08-11T20:00:00Z")
    assert client.get(URL, params={"paged": 1, "before": bad}).status_code == 422


@pytest.mark.parametrize("limit", [0, -1, 51, 1000, "abc"])
def test_paged_limit_bounds_422(client, limit):
    _ingest(client, "l-1", "2026-08-11T20:00:00Z")
    assert client.get(URL, params={"paged": 1, "limit": limit}).status_code == 422


def test_limit_edges(client):
    _ingest(client, "e-1", "2026-08-11T20:00:00Z")
    assert client.get(URL, params={"paged": 1, "limit": 1}).status_code == 200
    assert client.get(URL, params={"paged": 1, "limit": 50}).status_code == 200
    # Çıplak biçimde 200 hâlâ geçerli, 201 ve 0 değil.
    assert client.get(URL, params={"limit": 200}).status_code == 200
    assert client.get(URL, params={"limit": 201}).status_code == 422
    assert client.get(URL, params={"limit": 0}).status_code == 422


@pytest.mark.parametrize("bad", ["0", "false", "yes", ""])
def test_paged_other_values_422(client, bad):
    assert client.get(URL, params={"paged": bad}).status_code == 422


# ── yetki + çoklu grup yalıtımı ────────────────────────────────────────────

def test_no_session_401(env):  # noqa: F811
    for headers in ({}, {"X-Group": "main"}):
        assert env.get(URL + "?paged=1", headers=headers).status_code == 401


def test_non_member_403(env):  # noqa: F811
    assert env.get(URL + "?paged=1", headers={**MEMBER, "X-Group": "b"}).status_code == 403
    assert env.get(URL + "?paged=1", headers={**OUTSIDER, "X-Group": "main"}).status_code == 403


def test_member_reads_and_groups_isolated(env):  # noqa: F811
    r = env.get(URL + "?paged=1", headers={**MEMBER, "X-Group": "main"})
    assert r.status_code == 200
    main = env.get(URL + "?paged=1", headers={**SYS, "X-Group": "main"}).json()
    b = env.get(URL + "?paged=1", headers={**SYS, "X-Group": "b"}).json()
    assert [m["source_game_id"] for m in main["items"]] == ["A-1"] and main["next"] is None
    assert [m["source_game_id"] for m in b["items"]] == ["B-1"] and b["next"] is None
    # Bir grubun imleci diğerinde sızıntı yaratmaz: boş sayfa.
    cur = main["items"][0]
    from app.services.match_cursor import encode_match_cursor

    far = encode_match_cursor("1999-01-01T00:00:00Z", 1)
    assert env.get(URL + f"?paged=1&before={far}", headers={**SYS, "X-Group": "b"}).json() == {
        "items": [], "next": None}
    assert cur["id"] is not None
