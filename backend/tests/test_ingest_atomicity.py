"""GÖREV 30b-A — sıra-dışı işlemenin auto-replay'i ATOMİKTİR (api_contract §5).

Hata (30b): `replay`/`replay_roles` ingest'in transaction'ına katılmıyordu;
içteki `with conn:` dıştakini erken commit ettiği için rol replay'i patladığında
maç + ana evren kalıcı, rol evreni eksik kalıyordu.

GÖREV 41 (admin_contract §4.5): maç artık ONAYDA işlenir. Aynı kural onay için
geçerlidir: herhangi bir replay patlarsa maçın HİÇBİR izi kalmaz (matches,
match_participants, rating_history, role_rating_history), gönderim durumunda
(pending) kalır; ham `ingest_events` satırı gönderimle birlikte zaten yazılmıştır
ve değişmez. Yeniden onay temiz işler ve iki evren dolar.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from conftest import API_KEY, make_role_payload

pytestmark = pytest.mark.raw_ingest

INGEST_URL = "/api/v1/ingest/match"


def _boom(*args, **kwargs):
    raise RuntimeError("replay patladı (test)")


def _submit(client, game_id: str, played_at: str) -> int:
    """Anahtar yolu: her zaman pending → gönderim id'si."""
    anon = TestClient(client.app)
    r = anon.post(INGEST_URL, json=make_role_payload(source_game_id=game_id,
                                                     played_at=played_at),
                  headers={"X-API-Key": API_KEY})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending"
    return r.json()["submission_id"]


def _approve(client, sid: int):
    return client.post(f"/api/v1/admin/submissions/{sid}/approve")


def _count(db, sql: str, params=()) -> int:
    conn = db()
    try:
        return conn.execute(sql, params).fetchone()[0]
    finally:
        conn.close()


def _traces(db, game_id: str) -> dict[str, int]:
    match_q = "SELECT id FROM matches WHERE source_game_id = ?"
    return {
        "matches": _count(
            db, "SELECT COUNT(*) FROM matches WHERE source_game_id = ?", (game_id,)
        ),
        "ingest_events": _count(
            db, "SELECT COUNT(*) FROM ingest_events WHERE source_game_id = ?", (game_id,)
        ),
        "rating_history": _count(
            db, f"SELECT COUNT(*) FROM rating_history WHERE match_id IN ({match_q})",
            (game_id,),
        ),
        "role_rating_history": _count(
            db, f"SELECT COUNT(*) FROM role_rating_history WHERE match_id IN ({match_q})",
            (game_id,),
        ),
    }


def _snapshot(db) -> tuple:
    conn = db()
    try:
        return tuple(
            [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2")]
            for t in ("matches", "ingest_events", "players", "submissions",
                      "rating_history", "role_rating_history")
        )
    finally:
        conn.close()


@pytest.mark.parametrize("target", ["replay_roles", "replay"])
def test_out_of_order_approval_rolls_back_when_replay_fails(
    client, db, monkeypatch, target
):
    from app.services import ratings, role_ratings

    # Sonraki maç önce onaylanır; ardından ondan ÖNCE oynanmış maç = sıra-dışı.
    assert _approve(client, _submit(client, "late", "2026-08-12T20:00:00Z")).status_code == 200
    early = _submit(client, "early", "2026-08-11T20:00:00Z")
    before = _snapshot(db)

    module = role_ratings if target == "replay_roles" else ratings
    with monkeypatch.context() as m:
        m.setattr(module, target, _boom)
        # Ayrı istemci: 500'ü yanıt olarak görmek için (lifespan zaten koştu).
        raw = TestClient(client.app, raise_server_exceptions=False)
        raw.headers.update(client.headers)
        assert _approve(raw, early).status_code == 500

    # Maçın hiçbir izi yok; gönderim pending; önceki durum bit-bit aynı.
    assert _traces(db, "early") == {
        "matches": 0, "ingest_events": 1,
        "rating_history": 0, "role_rating_history": 0,
    }
    assert _snapshot(db) == before
    assert client.get(f"/api/v1/submissions/{early}").json()["status"] == "pending"

    # Yeniden onay temiz işler; iki evren dolu.
    r = _approve(client, early)
    assert r.status_code == 200, r.text
    traces = _traces(db, "early")
    assert traces["matches"] == 1 and traces["ingest_events"] == 1
    assert traces["rating_history"] == 10
    assert traces["role_rating_history"] == 10
    # Sıra-dışı replay "late"in satırlarını da yeniden kurdu.
    assert _traces(db, "late")["role_rating_history"] == 10


def test_out_of_order_approval_matches_full_replay(client, db):
    """Mutlu yol: onay sırası tersine olsa da sonuç tam replay ile aynı."""
    b = _submit(client, "b", "2026-08-12T20:00:00Z")
    a = _submit(client, "a", "2026-08-11T20:00:00Z")
    assert _approve(client, b).status_code == 200
    assert _approve(client, a).status_code == 200
    incremental = _snapshot(db)
    r = client.post("/api/v1/admin/replay")
    assert r.status_code == 200, r.text
    assert _snapshot(db) == incremental
