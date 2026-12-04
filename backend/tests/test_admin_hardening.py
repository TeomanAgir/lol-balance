"""fix-3 — idari yüzey sertleştirme (api_contract §5; GÖREV 41 rol modeli).

Kapsam:
  1. Admin kapsamı: `roulette/unlink`, `POST /players`, `PATCH /players/{id}`
     grup admini rolü ister (GÖREV 41'den önce `X-Admin-Key`).
  2. GÖREV 41 (admin_contract §3): `PUT /positions` ve `PUT /items` da admin
     rolüne geçti — fix-3'teki "collector backfill'leri için bilinçli açık uç"
     kararının revizyonu (Teoman, CHANGE_REQUESTS 2026-12-03).
  3. `ADMIN_KEY` env'i (ASCII olmasa bile) uygulamayı ve idari uçları
     etkilemez — artık okunmaz. (fix-3'ün ASCII/503 kuralı ve admin anahtarı hız
     sınırı GÖREV 41 ile kalktı; testleri kaldırıldı.)
  5. Atomiklik: void ve unlink'te durum yazımı + iki evren replay TEK
     transaction — replay patlarsa durum yazımı da geri alınır.
"""
from __future__ import annotations

from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from conftest import (API_KEY, POSITIONS, install_session, make_role_payload,
                      make_roster_payload, session_headers, web_session_headers)

# ASCII olmayan (Türkçe karakterli) anahtar — contract'taki kilitlenme senaryosu.
NON_ASCII_ADMIN_KEY = "şifreğüç-123"


@contextmanager
def _client_with_admin_key(db_path, monkeypatch, admin_key: str | None):
    """conftest.client'ın ADMIN_KEY'i seçilebilen kopyası (test_admin_key deseni)."""
    monkeypatch.setenv("API_KEY", API_KEY)
    if admin_key is None:
        monkeypatch.delenv("ADMIN_KEY", raising=False)
    else:
        monkeypatch.setenv("ADMIN_KEY", admin_key)
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("WEBUI_DIR", str(db_path.parent / "_no_webui_"))

    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    app = create_app()
    try:
        with TestClient(app) as c:
            c.headers.update(session_headers())
            yield c
    finally:
        get_settings.cache_clear()


MEMBER_TOKEN = "hardening-member-token"


def _member_headers() -> dict:
    """Admin OLMAYAN üye (puuid-01 — make_role_payload'ın oyuncusu)."""
    from app.config import get_settings

    install_session(get_settings().control_db_path, MEMBER_TOKEN, sysadmin=False,
                    puuids=("puuid-01",), kind="web")
    return {**web_session_headers(MEMBER_TOKEN), "X-Group": "main"}


def _ingest(client, game_id: str, played_at: str = "2026-08-11T20:00:00Z") -> int:
    r = client.post(
        "/api/v1/ingest/match",
        json=make_role_payload(source_game_id=game_id, played_at=played_at),
    )
    assert r.status_code == 201, r.text
    return r.json()["match_id"]


def _status(db, match_id: int) -> str:
    conn = db()
    try:
        return conn.execute(
            "SELECT status FROM matches WHERE id = ?", (match_id,)
        ).fetchone()["status"]
    finally:
        conn.close()


def _history(db) -> tuple[list, list]:
    conn = db()
    try:
        main = [
            tuple(r)
            for r in conn.execute(
                "SELECT match_id, player_id, mu_after, sigma_after"
                " FROM rating_history ORDER BY match_id, player_id"
            )
        ]
        roles = [
            tuple(r)
            for r in conn.execute(
                "SELECT match_id, player_id, role, mu_after"
                " FROM role_rating_history ORDER BY match_id, player_id, role"
            )
        ]
        return main, roles
    finally:
        conn.close()


def _link_setup(client):
    """10 oyuncu + açık rulet oturumu + eşleşen ingest → (session_id, match_id)."""
    ids = [
        client.post(
            "/api/v1/players", json={"display_name": f"H{i}"}
        ).json()["id"]
        for i in range(10)
    ]
    assignments = [
        {
            "player_id": pid,
            "team": 100 if i < 5 else 200,
            "position": POSITIONS[i % 5],
            "champion": f"Champ{i}",
            "item_ids": [1000 + 2 * i, 1001 + 2 * i],
        }
        for i, pid in enumerate(ids)
    ]
    session = client.post("/api/v1/roulette", json={"assignments": assignments})
    assert session.status_code == 201, session.text
    match = client.post(
        "/api/v1/ingest/match",
        json=make_roster_payload(
            "hard-rlt-1", "2026-08-17T20:00:00Z", ids[:5], ids[5:]
        ),
    )
    assert match.status_code == 201, match.text
    return session.json()["session_id"], match.json()["match_id"]


def _session_status(db, session_id: int) -> str:
    conn = db()
    try:
        return conn.execute(
            "SELECT status FROM roulette_sessions WHERE id = ?", (session_id,)
        ).fetchone()["status"]
    finally:
        conn.close()


# ── 1) Kapsam genişlemesi: üç yeni korunan uç ───────────────────────────


def test_new_admin_endpoints_403_for_non_admin_member(client, db):
    """unlink / POST players / PATCH players: admin olmayan üyeye 403 ve VERİ
    DEĞİŞMEZ (GÖREV 41: rol; önceden anahtarsız 403)."""
    _ingest(client, "member-seed")
    _session_id, match_id = _link_setup(client)
    player_id = client.post(
        "/api/v1/players", json={"display_name": "Kalsın"}
    ).json()["id"]
    member = _member_headers()

    calls = [
        ("POST", f"/api/v1/matches/{match_id}/roulette/unlink", None),
        ("POST", "/api/v1/players", {"display_name": "Girmemeli"}),
        ("PATCH", f"/api/v1/players/{player_id}", {"display_name": "Değişmemeli"}),
    ]
    for method, path, body in calls:
        r = client.request(method, path, json=body, headers=member)
        assert r.status_code == 403, f"{method} {path}: {r.status_code} {r.text}"
        assert r.json()["detail"] == "Bu işlem grup yöneticisine özeldir."

    # Hiçbir yan etki oluşmadı.
    assert _status(db, match_id) == "roulette"
    names = [p["display_name"] for p in client.get("/api/v1/players").json()]
    assert "Girmemeli" not in names
    assert "Değişmemeli" not in names


def test_new_admin_endpoints_work_for_admin(client, db):
    """Aynı üç uç admin rolüyle çalışır (client fixture = süper yönetici)."""
    session_id, match_id = _link_setup(client)

    created = client.post("/api/v1/players", json={"display_name": "Yeni"})
    assert created.status_code == 201, created.text
    new_id = created.json()["id"]

    patched = client.patch(
        f"/api/v1/players/{new_id}", json={"display_name": "Yeni Ad"}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["display_name"] == "Yeni Ad"

    unlinked = client.post(f"/api/v1/matches/{match_id}/roulette/unlink")
    assert unlinked.status_code == 200, unlinked.text
    assert unlinked.json()["status"] == "valid"
    assert _status(db, match_id) == "valid"
    assert _session_status(db, session_id) == "cancelled"


def test_api_key_layer_still_applies_on_new_admin_endpoints(client):
    """Oturum olmadan 401 (403 değil). GÖREV 39: alttaki katman oturumdur."""
    client.headers.pop("Cookie")
    r = client.post("/api/v1/players", json={"display_name": "X"})
    assert r.status_code == 401


# ── 2) GÖREV 41: positions/items admin rolüne geçti ─────────────────────


def test_put_positions_and_items_require_admin(client, db):
    """`PUT /positions` ve `PUT /items` artık admin rolü ister: üye 403, yalnız
    API anahtarı 401; admin (süper yönetici) 200 (admin_contract §3)."""
    match_id = _ingest(client, "collector-1")
    conn = db()
    try:
        player_id = conn.execute(
            "SELECT player_id FROM match_participants WHERE match_id = ?"
            " ORDER BY id LIMIT 1",
            (match_id,),
        ).fetchone()["player_id"]
    finally:
        conn.close()
    member = _member_headers()
    for path, body, expected in (
        (f"/api/v1/matches/{match_id}/positions",
         {"positions": {str(player_id): "TOP"}}, {"updated": 1, "role_matches_replayed": 1}),
        (f"/api/v1/matches/{match_id}/items",
         {"items": {str(player_id): [3031, 3026]}}, {"updated": 1}),
    ):
        assert client.put(path, json=body, headers=member).status_code == 403
        anon = TestClient(client.app)  # oturumsuz collector: yalnız API anahtarı
        assert anon.put(path, json=body, headers={"X-API-Key": API_KEY}).status_code == 401
        r = client.put(path, json=body)
        assert r.status_code == 200, r.text
        assert r.json() == expected


def test_roulette_create_and_clear_stay_open(client):
    """`POST /roulette` ve `POST /roulette/clear` bilinçli olarak AÇIK kalır."""
    ids = [
        client.post("/api/v1/players", json={"display_name": f"O{i}"}).json()["id"]
        for i in range(10)
    ]
    assignments = [
        {
            "player_id": pid,
            "team": 100 if i < 5 else 200,
            "position": POSITIONS[i % 5],
            "champion": f"Champ{i}",
            "item_ids": [1000 + 2 * i, 1001 + 2 * i],
        }
        for i, pid in enumerate(ids)
    ]
    assert (
        client.post("/api/v1/roulette", json={"assignments": assignments}).status_code
        == 201
    )
    r = client.post("/api/v1/roulette/clear")
    assert r.status_code == 200
    assert r.json() == {"deleted": 1}


# ── 3) ADMIN_KEY env'i artık okunmaz (GÖREV 41) ─────────────────────────


def test_non_ascii_admin_key_env_is_ignored(db_path, monkeypatch):
    """fix-3'te ASCII olmayan ADMIN_KEY idari uçları 503 ile kapatırdı; GÖREV 41
    ile env okunmaz: uygulama başlar, idari uçlar rolle çalışır, header yok sayılır."""
    with _client_with_admin_key(db_path, monkeypatch, NON_ASCII_ADMIN_KEY) as c:
        assert c.get("/api/v1/players").status_code == 200
        assert c.get("/api/v1/leaderboard").status_code == 200
        assert c.get("/api/v1/matches").status_code == 200
        assert c.get("/api/v1/admin/ping").status_code == 204
        assert c.get("/api/v1/admin/ping",
                     headers={"X-Admin-Key": "yanlis"}).status_code == 204
        assert c.post("/api/v1/admin/replay").status_code == 200


# ── 5) Atomiklik: durum yazımı + replay TEK transaction ─────────────────


def _boom(*args, **kwargs):
    raise RuntimeError("replay patladı (test)")


def test_void_rolls_back_status_when_main_replay_fails(client, db, monkeypatch):
    """api_contract §5: ana evren replay'i patlarsa `status` yazımı GERİ ALINIR."""
    from app.routers import matches as matches_router

    _ingest(client, "atom-1", "2026-08-11T20:00:00Z")
    match_id = _ingest(client, "atom-2", "2026-08-12T20:00:00Z")
    before = _history(db)
    assert before[0] and before[1]

    monkeypatch.setattr(matches_router, "replay", _boom)
    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/matches/{match_id}/void")

    assert _status(db, match_id) == "valid"
    assert _history(db) == before


def test_void_rolls_back_status_when_role_replay_fails(client, db, monkeypatch):
    """Rol evreni replay'i patlarsa ANA evrenin silinmesi de geri alınır."""
    from app.routers import matches as matches_router

    _ingest(client, "atom-3", "2026-08-11T20:00:00Z")
    match_id = _ingest(client, "atom-4", "2026-08-12T20:00:00Z")
    before = _history(db)

    monkeypatch.setattr(matches_router, "replay_roles", _boom)
    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/matches/{match_id}/void")

    assert _status(db, match_id) == "valid"
    # Ana evren replay'i void'i uygulamıştı; rollback onu da geri aldı.
    assert _history(db) == before


def test_unvoid_rolls_back_status_when_replay_fails(client, db, monkeypatch):
    """Unvoid de aynı atomiklik kuralına tabidir."""
    from app.routers import matches as matches_router

    _ingest(client, "atom-5", "2026-08-11T20:00:00Z")
    match_id = _ingest(client, "atom-6", "2026-08-12T20:00:00Z")
    assert client.post(f"/api/v1/matches/{match_id}/void").status_code == 200
    before = _history(db)

    monkeypatch.setattr(matches_router, "replay_roles", _boom)
    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/matches/{match_id}/unvoid")

    assert _status(db, match_id) == "void"
    assert _history(db) == before


def test_unlink_rolls_back_status_and_session_when_replay_fails(
    client, db, monkeypatch
):
    """Unlink'te maç durumu VE oturum durumu birlikte geri alınır."""
    from app.routers import matches as matches_router

    session_id, match_id = _link_setup(client)
    before = _history(db)

    monkeypatch.setattr(matches_router, "replay", _boom)
    with pytest.raises(RuntimeError):
        client.post(f"/api/v1/matches/{match_id}/roulette/unlink")

    assert _status(db, match_id) == "roulette"
    assert _session_status(db, session_id) == "linked"
    assert _history(db) == before


def test_void_and_unlink_still_commit_on_success(client, db):
    """Atomiklik değişikliği MUTLU YOLU bozmaz: başarıda her şey kalıcıdır."""
    session_id, roulette_match = _link_setup(client)
    r = client.post(f"/api/v1/matches/{roulette_match}/roulette/unlink")
    assert r.status_code == 200
    assert _status(db, roulette_match) == "valid"
    assert _session_status(db, session_id) == "cancelled"
    main, roles = _history(db)
    assert any(row[0] == roulette_match for row in main)

    r = client.post(f"/api/v1/matches/{roulette_match}/void")
    assert r.status_code == 200
    assert _status(db, roulette_match) == "void"
    main_after, _ = _history(db)
    assert not any(row[0] == roulette_match for row in main_after)
