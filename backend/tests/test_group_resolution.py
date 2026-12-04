"""GÖREV 39 dilim B — grup çözümleme (auth_contract §2/§3/§4/§5.3).

- Oturum (Bearer ya da çerez) + `X-Group` + üyelik → grubun DB'si (deps.get_db).
- `X-API-Key` yalnız collector'ın dört ucunda TEK BAŞINA geçerli (GÖREV 41:
  `PUT positions|items` admin rolüne geçti, anahtarla çalışmaz).
- GÖREV 41: idari uçlar grup admini ROLÜ ister; `X-Admin-Key` yok sayılır.
- Oyuncu taşıyan yanıtlarda `profile_id` (control.db'den okuma anında).
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

import pytest
from conftest import (
    ADMIN_KEY,  # GÖREV 41: env'de tanımlı kalır ama okunmaz
    API_KEY,
    SYSADMIN_TOKEN,
    add_session,
    bearer_headers,
    install_session,
    make_payload,
    make_role_payload,
    web_session_headers,
)

B_KEY = "grp-b-test-key"
B_ADMIN = "grp-b-admin-test-key"
MEMBER_TOKEN = "pytest-member-device-token"   # yalnız ana grupta oyuncusu olan hesap
OUTSIDER_TOKEN = "pytest-outsider-device-token"  # hiçbir grupta oyuncusu yok

MEMBER_DEVICE_TOKEN = "pytest-member-collector-token"  # aynı üye hesabının cihaz oturumu

# 2026-12-05 (auth_contract §3 "Cihaz oturumunun kapsamı"): grup uçları WEB
# oturumuyla (çerez + X-Requested-With) çağrılır; cihaz oturumu yalnız
# collector'ın altı ucunda geçerlidir (MEMBER_DEVICE).
SYS = web_session_headers(SYSADMIN_TOKEN)
MEMBER = web_session_headers(MEMBER_TOKEN)
OUTSIDER = web_session_headers(OUTSIDER_TOKEN)
MEMBER_DEVICE = bearer_headers(MEMBER_DEVICE_TOKEN)


@contextmanager
def _app(monkeypatch, tmp_path, extra=None):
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
    for k, v in (extra or {}).items():
        monkeypatch.setenv(k, v)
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


def _b_payload(game_id="B-1"):
    """B grubunun kendine ait oyuncuları (ana grupla puuid paylaşmaz)."""
    payload = make_role_payload(game_id)
    for i, p in enumerate(payload["participants"]):
        p["puuid"] = f"b-puuid-{i}"
        p["riot_id"] = f"BPlayer{i}#FAKE"
    return payload


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Ana grupta + B'de birer maç; üç hesap: sistem yöneticisi, ana grup üyesi
    (puuid-01 bağlı), hiçbir grupta oyuncusu olmayan hesap."""
    from app.config import get_settings

    with _app(monkeypatch, tmp_path) as c:
        assert c.post("/api/v1/ingest/match", json=make_role_payload("A-1"),
                      headers={"X-API-Key": API_KEY}).status_code == 201
        assert c.post("/api/v1/ingest/match", json=_b_payload(),
                      headers={"X-API-Key": B_KEY}).status_code == 201
        control = get_settings().control_db_path
        c.sys_id = install_session(control, SYSADMIN_TOKEN, kind="web")
        c.member_id = install_session(control, MEMBER_TOKEN, sysadmin=False,
                                      puuids=("puuid-01",), kind="web")
        add_session(control, c.member_id, MEMBER_DEVICE_TOKEN)
        c.outsider_id = install_session(control, OUTSIDER_TOKEN, sysadmin=False,
                                        puuids=("baska-bir-puuid",), kind="web")
        c.tmp = tmp_path
        yield c


# ── X-Group + üyelik ───────────────────────────────────────────────────────

def test_missing_x_group_is_400(env):
    r = env.get("/api/v1/leaderboard", headers=SYS)
    assert r.status_code == 400
    assert r.json()["detail"] == "X-Group başlığı eksik."


def test_unknown_group_is_404(env):
    r = env.get("/api/v1/leaderboard", headers={**SYS, "X-Group": "yok"})
    assert r.status_code == 404
    assert "Grup bulunamadı" in r.json()["detail"]
    # Ek grup BÜYÜK harfle değil küçük harfli adıyla seçilir.
    assert env.get("/api/v1/leaderboard",
                   headers={**SYS, "X-Group": "B"}).status_code == 404


def test_non_member_gets_403(env):
    r = env.get("/api/v1/leaderboard", headers={**MEMBER, "X-Group": "b"})
    assert r.status_code == 403
    assert r.json()["detail"] == "Bu grubun üyesi değilsiniz."
    assert env.get("/api/v1/leaderboard",
                   headers={**MEMBER, "X-Group": "main"}).status_code == 200
    for group in ("main", "b"):
        assert env.get("/api/v1/players",
                       headers={**OUTSIDER, "X-Group": group}).status_code == 403


def test_member_cannot_write_to_other_group(env):
    r = env.post("/api/v1/ingest/match", json=_b_payload("B-2"),
                 headers={**MEMBER, "X-Group": "b"})
    assert r.status_code == 403
    r = env.get("/api/v1/matches", headers={**SYS, "X-Group": "b"})
    assert [m["source_game_id"] for m in r.json()] == ["B-1"]


def test_sysadmin_is_member_of_every_group(env):
    for group in ("main", "b"):
        assert env.get("/api/v1/leaderboard",
                       headers={**SYS, "X-Group": group}).status_code == 200


def test_membership_follows_first_match_in_new_group(env):
    """Üyelik türetilir: hesabın puuid'si B'de ilk maçını oynayınca B'ye üye olur."""
    h = {**MEMBER, "X-Group": "b"}
    assert env.get("/api/v1/players", headers=h).status_code == 403
    payload = _b_payload("B-3")
    payload["participants"][0]["puuid"] = "puuid-01"
    payload["participants"][0]["riot_id"] = "Player1#TR1"
    assert env.post("/api/v1/ingest/match", json=payload,
                    headers={"X-API-Key": B_KEY}).status_code == 201
    assert env.get("/api/v1/players", headers=h).status_code == 200


def test_same_player_id_different_data_per_group(env):
    main = env.get("/api/v1/players/1/stats", headers={**SYS, "X-Group": "main"}).json()
    b = env.get("/api/v1/players/1/stats", headers={**SYS, "X-Group": "b"}).json()
    assert main["player"]["id"] == b["player"]["id"] == 1
    assert main["player"]["riot_id"] != b["player"]["riot_id"]
    assert b["player"]["riot_id"] == "BPlayer0#FAKE"


def test_no_session_is_401(env):
    for headers in ({}, {"X-Group": "main"}, {"Authorization": "Bearer uydurma",
                                              "X-Group": "main"}):
        assert env.get("/api/v1/leaderboard", headers=headers).status_code == 401


def test_revoked_or_expired_session_is_401(env):
    from app.config import get_settings

    conn = sqlite3.connect(get_settings().control_db_path)
    with conn:
        conn.execute("UPDATE sessions SET expires_at = '2000-01-01 00:00:00'"
                     " WHERE account_id = ?", (env.member_id,))
    conn.close()
    assert env.get("/api/v1/players",
                   headers={**MEMBER, "X-Group": "main"}).status_code == 401


# ── X-API-Key yalnız altı uçta ─────────────────────────────────────────────

COLLECTOR_CALLS = [
    ("GET", "/api/v1/players", None),
    ("GET", "/api/v1/matches", None),
    ("POST", "/api/v1/health/heartbeat", {"client_id": "Ali-PC"}),
]

OTHER_CALLS = [
    ("GET", "/api/v1/leaderboard", None),
    ("GET", "/api/v1/matches/1", None),
    ("GET", "/api/v1/players/1/stats", None),
    ("GET", "/api/v1/players/1/rating-history", None),
    ("GET", "/api/v1/players/1/badges", None),
    ("GET", "/api/v1/badges", None),
    ("GET", "/api/v1/nemesis", None),
    ("GET", "/api/v1/highlights/weekly", None),
    ("GET", "/api/v1/health/collectors", None),
    ("GET", "/api/v1/roulette/current", None),
    ("GET", "/api/v1/meta/tiers", None),
    ("POST", "/api/v1/balance", {"player_ids": list(range(1, 11))}),
    ("POST", "/api/v1/roulette/clear", None),
    ("GET", "/api/v1/admin/ping", None),
    ("POST", "/api/v1/admin/replay", None),
    ("POST", "/api/v1/players", {"display_name": "X"}),
    # GÖREV 41 (admin_contract §3/§5): admin rolüne geçti, anahtar geçmez.
    ("PUT", "/api/v1/matches/1/positions", {"positions": {}}),
    ("PUT", "/api/v1/matches/1/items", {"items": {}}),
]


@pytest.mark.parametrize("method,path,body", COLLECTOR_CALLS)
def test_api_key_alone_works_on_collector_endpoints(env, method, path, body):
    r = env.request(method, path, json=body, headers={"X-API-Key": API_KEY})
    assert r.status_code < 400, (path, r.status_code, r.text)


def test_api_key_alone_ingest_still_works_and_selects_group(env):
    r = env.post("/api/v1/ingest/match", json=_b_payload("B-key"),
                 headers={"X-API-Key": B_KEY})
    assert r.status_code == 201
    games = [m["source_game_id"] for m in
             env.get("/api/v1/matches", headers={"X-API-Key": B_KEY}).json()]
    assert "B-key" in games


@pytest.mark.parametrize("method,path,body", COLLECTOR_CALLS)
def test_collector_endpoints_also_work_with_session(env, method, path, body):
    r = env.request(method, path, json=body, headers={**MEMBER, "X-Group": "main"})
    assert r.status_code < 400, (path, r.status_code, r.text)


@pytest.mark.parametrize("method,path,body", COLLECTOR_CALLS)
def test_collector_endpoints_with_device_session(env, method, path, body):
    """Cihaz oturumu: `GET /matches` collector'ın olağan akışında yok, kapsam
    dışıdır (auth_contract §3) → 403 device_scope; diğerleri bugünkü gibi."""
    r = env.request(method, path, json=body, headers={**MEMBER_DEVICE, "X-Group": "main"})
    if path.endswith("/matches"):
        assert r.status_code == 403 and r.json()["code"] == "device_scope", r.text
    else:
        assert r.status_code < 400, (path, r.status_code, r.text)


def test_collector_ingest_with_device_session(env):
    r = env.post("/api/v1/ingest/match", json=make_role_payload("A-dev"),
                 headers={**MEMBER_DEVICE, "X-Group": "main"})
    assert r.status_code == 201


@pytest.mark.parametrize("method,path,body", OTHER_CALLS)
def test_api_key_alone_is_401_elsewhere(env, method, path, body):
    r = env.request(method, path, json=body,
                    headers={"X-API-Key": API_KEY, "X-Admin-Key": ADMIN_KEY})
    assert r.status_code == 401, (path, r.status_code)


@pytest.mark.parametrize("method,path,body", OTHER_CALLS)
def test_other_endpoints_work_with_session(env, method, path, body):
    # Süper yönetici her grubun örtük adminidir (GÖREV 41).
    r = env.request(method, path, json=body, headers={**SYS, "X-Group": "main"})
    assert r.status_code < 400 or r.status_code == 404 and path.endswith("tiers"), (
        path, r.status_code, r.text)


def test_invalid_api_key_rejected_even_with_session(env):
    r = env.get("/api/v1/players",
                headers={**SYS, "X-Group": "main", "X-API-Key": "yanlis"})
    assert r.status_code == 401


def test_session_takes_precedence_over_valid_api_key(env):
    """Oturum + geçerli anahtar: grup X-Group'tan gelir (anahtarın grubu değil)."""
    r = env.get("/api/v1/matches", headers={**SYS, "X-Group": "main", "X-API-Key": B_KEY})
    assert [m["source_game_id"] for m in r.json()] == ["A-1"]


# ── GÖREV 41: idari uçlar grup admini rolü ister ─────────────────────────

def test_admin_role_on_top_of_session(env):
    ping = "/api/v1/admin/ping"
    # Süper yönetici her grupta admindir.
    assert env.get(ping, headers={**SYS, "X-Group": "main"}).status_code == 204
    assert env.get(ping, headers={**SYS, "X-Group": "b"}).status_code == 204
    # Üye (admin değil): eski admin anahtarını bilse de 403 — header yok sayılır.
    assert env.get(ping, headers={**MEMBER, "X-Group": "main",
                                  "X-Admin-Key": ADMIN_KEY}).status_code == 403
    # Üye olmayan grup: önce üyelik (403).
    assert env.get(ping, headers={**MEMBER, "X-Group": "b"}).status_code == 403
    # Oturumsuz admin anahtarı yetmez.
    assert env.get(ping, headers={"X-Admin-Key": ADMIN_KEY}).status_code == 401
    # Süper yönetici üyeyi main'in admini yapınca geçer; B'de yine geçemez.
    r = env.put(f"/api/v1/sys/groups/main/admins/{env.member_id}", headers=SYS)
    assert r.status_code == 204
    assert env.get(ping, headers={**MEMBER, "X-Group": "main"}).status_code == 204
    assert env.get(ping, headers={**MEMBER, "X-Group": "b"}).status_code == 403


def test_meta_shared_with_session(env):
    """Meta istisnası sürer: B'den çağrılan meta ucu ana grubun tablosunu okur."""
    a = env.get("/api/v1/meta/tiers", headers={**SYS, "X-Group": "main"})
    b = env.get("/api/v1/meta/tiers", headers={**SYS, "X-Group": "b"})
    assert a.status_code == b.status_code
    assert a.content == b.content


# ── Çerezli oturum ─────────────────────────────────────────────────────────

def test_cookie_session_group_post_requires_x_requested_with(env):
    from acct_helpers import PW, bootstrap_sysadmin

    # Çerez Secure: https taban adresli istemci.
    from fastapi.testclient import TestClient

    c = TestClient(env.app, base_url="https://testserver")
    bootstrap_sysadmin(c, email="cerez@example.test", player_id=3, password=PW)
    body = {"player_ids": list(range(1, 11))}
    r = c.post("/api/v1/balance", json=body, headers={"X-Group": "main"})
    assert r.status_code == 403
    r = c.post("/api/v1/balance", json=body,
               headers={"X-Group": "main", "X-Requested-With": "lol-balance"})
    assert r.status_code == 200
    assert c.get("/api/v1/leaderboard", headers={"X-Group": "main"}).status_code == 200


# ── Önbellek ───────────────────────────────────────────────────────────────

def test_vary_on_group_and_error_responses(env):
    for r in (env.get("/api/v1/leaderboard", headers={**SYS, "X-Group": "main"}),
              env.get("/api/v1/leaderboard", headers=SYS),
              env.get("/api/v1/leaderboard", headers={**MEMBER, "X-Group": "b"}),
              env.get("/api/v1/auth/me", headers=SYS)):
        assert r.headers["vary"] == "Cookie, Authorization, X-Group, X-API-Key"
        assert r.headers["cache-control"] == "no-store"


# ── profile_id (§5.3) ──────────────────────────────────────────────────────

def _pid_map(items, key="id"):
    return {p[key]: p["profile_id"] for p in items}


def test_profile_id_on_players_and_leaderboard(env):
    h = {**SYS, "X-Group": "main"}
    players = env.get("/api/v1/players", headers=h).json()
    expected = {p["id"]: (env.member_id if p["puuid"] == "puuid-01" else None)
                for p in players}
    assert _pid_map(players) == expected
    assert env.member_id in expected.values()
    assert _pid_map(env.get("/api/v1/leaderboard", headers=h).json()) == expected
    # Collector'ın anahtar yolu da alanı alır.
    assert _pid_map(env.get("/api/v1/players", headers={"X-API-Key": API_KEY}).json()) \
        == expected
    # B'de bağlı oyuncu yok → hepsi null.
    b = env.get("/api/v1/players", headers={**SYS, "X-Group": "b"}).json()
    assert {p["profile_id"] for p in b} == {None}


def test_profile_id_on_stats(env):
    h = {**SYS, "X-Group": "main"}
    players = env.get("/api/v1/players", headers=h).json()
    linked = next(p["id"] for p in players if p["puuid"] == "puuid-01")
    other = next(p["id"] for p in players if p["puuid"] != "puuid-01")
    s = env.get(f"/api/v1/players/{linked}/stats", headers=h).json()
    assert s["profile_id"] == env.member_id
    assert set(s["player"]) == {"id", "display_name", "riot_id"}  # player şekli aynı
    assert env.get(f"/api/v1/players/{other}/stats", headers=h).json()["profile_id"] is None


def test_profile_id_on_match_participants(env):
    h = {**SYS, "X-Group": "main"}
    listed = env.get("/api/v1/matches", headers=h).json()[0]
    single = env.get(f"/api/v1/matches/{listed['id']}", headers=h).json()
    assert listed == single
    ids = _pid_map(listed["participants"], key="player_id")
    assert sorted(v for v in ids.values() if v is not None) == [env.member_id]
    assert list(ids.values()).count(None) == 9
    key_listed = env.get("/api/v1/matches", headers={"X-API-Key": API_KEY}).json()[0]
    assert _pid_map(key_listed["participants"], key="player_id") == ids


def test_profile_id_resolved_once_per_request(env, monkeypatch):
    """N+1 yok: maç listesi kaç maç dönerse dönsün control.db bir kez okunur."""
    from app.services import membership

    for i in range(4):
        env.post("/api/v1/ingest/match", json=make_role_payload(f"A-n{i}",
                 played_at=f"2026-08-1{i + 2}T20:00:00Z"), headers={"X-API-Key": API_KEY})
    calls = {"n": 0}
    real = membership._control_links

    def counting(settings):
        calls["n"] += 1
        return real(settings)

    monkeypatch.setattr(membership, "_control_links", counting)
    r = env.get("/api/v1/matches", headers={"X-API-Key": API_KEY})
    assert len(r.json()) == 5
    assert calls["n"] == 1


def test_profile_id_follows_account_lifecycle(env):
    """Değer okuma anında çözülür: bağ silinince null olur; grup DB'sine yazılmaz."""
    from app.config import get_settings

    h = {"X-API-Key": API_KEY}
    before = env.get("/api/v1/players", headers=h).json()
    assert env.member_id in _pid_map(before).values()
    main_db = env.tmp / "data" / "main.db"
    dump = sqlite3.connect(main_db).execute("SELECT * FROM players ORDER BY id").fetchall()
    conn = sqlite3.connect(get_settings().control_db_path)
    with conn:
        conn.execute("DELETE FROM account_links WHERE account_id = ?", (env.member_id,))
    conn.close()
    after = env.get("/api/v1/players", headers=h).json()
    assert set(_pid_map(after).values()) == {None}
    assert sqlite3.connect(main_db).execute(
        "SELECT * FROM players ORDER BY id").fetchall() == dump


def test_profile_id_null_without_control_db_and_no_file_created(monkeypatch, tmp_path):
    with _app(monkeypatch, tmp_path) as c:
        c.post("/api/v1/ingest/match", json=make_payload("K-1"),
               headers={"X-API-Key": API_KEY})
        players = c.get("/api/v1/players", headers={"X-API-Key": API_KEY}).json()
        matches = c.get("/api/v1/matches", headers={"X-API-Key": API_KEY}).json()
        assert {p["profile_id"] for p in players} == {None}
        assert {p["profile_id"] for p in matches[0]["participants"]} == {None}
    assert not (tmp_path / "data" / "control.db").exists()


# ── Yapılandırma ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["MAIN", "CONTROL"])
def test_reserved_group_names_refuse_to_start(monkeypatch, tmp_path, name):
    with pytest.raises(RuntimeError, match=name.lower()):
        with _app(monkeypatch, tmp_path, extra={f"GROUP_{name}_API_KEY": "x-key"}):
            pass
