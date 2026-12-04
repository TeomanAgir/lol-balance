"""Cihaz (collector) oturumunun kapsamı (auth_contract §3, admin_contract §4.8;
CHANGE_REQUESTS 2026-12-05).

Cihaz (Bearer) oturumu yalnız altı uçta geçerlidir; diğer her uçta
`403` + `code: "device_scope"`. Web (çerez) oturumu ve API anahtarı yolu
değişmez. Tarama testi uygulamanın kayıtlı BÜTÜN rotalarını dolaşır — ileride
eklenen uç kendiliğinden kapsanır.

`POST /ingest/match` gerçek davranışıyla sınanır (`raw_ingest`).
"""
from __future__ import annotations

import re
import sqlite3

import pytest
from acct_helpers import (API_KEY, PW, XRW, account_app, bootstrap_sysadmin, control_rows,
                          data_dir, group_dump, second_client)
from conftest import install_session, make_role_payload

pytestmark = pytest.mark.raw_ingest

API = "/api/v1"
INGEST = f"{API}/ingest/match"
MEMBER = "scope-member-token"     # puuid-01 → ana grupta oyuncu 2 (admin değil)
SYS_EMAIL = "admin@example.test"

# Sözleşmedeki liste — birebir sabitlenir. Bu kümeye giriş eklemek kapsamı
# genişletir: sözleşme (auth_contract §3) değişmeden değiştirilmez.
EXPECTED_DEVICE_ROUTES = frozenset({
    ("POST", "/ingest/match"),
    ("POST", "/health/heartbeat"),
    ("GET", "/players"),
    ("GET", "/auth/me"),
    ("GET", "/auth/sessions"),
    ("DELETE", "/auth/sessions/{session_id}"),
})


def bearer(token, group="main", **extra):
    return {"Authorization": f"Bearer {token}", "X-Group": group, **extra}


def device_login(c, email=SYS_EMAIL, label="pc-1") -> str:
    """Gerçek `POST /auth/device-login` (oturumsuz istemciden)."""
    r = second_client(c).post(f"{API}/auth/device-login",
                              json={"email": email, "password": PW, "label": label})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def device_client(c):
    """Çerez kavanozu boş istemci: istek yalnız Bearer taşır."""
    return second_client(c)


def assert_scope(r):
    assert r.status_code == 403, (r.request.method, r.request.url, r.status_code, r.text)
    body = r.json()
    assert body["code"] == "device_scope", body
    assert set(body) == {"detail", "code"}


def _template(path: str) -> str:
    return path[len(API):] if path.startswith(API + "/") else path


def _concrete(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", path)


def api_routes(app):
    """Uygulamanın kayıtlı bütün API rotaları: (yöntem, tam yol).

    FastAPI sürümüne göre `include_router` rotaları doğrudan `app.routes`'a
    `APIRoute` olarak ya da bir dahil-etme sarmalayıcısının ardında
    (`effective_route_contexts()`) durur; ikisi de dolaşılır. Tanınmayan bir
    rota türü testi düşürür (tarama sessizce eksik kalmasın)."""
    from fastapi.routing import APIRoute

    out = []

    def add(methods, path):
        for method in sorted(methods):
            out.append((method, path))

    for route in app.routes:
        if isinstance(route, APIRoute):
            add(route.methods, route.path)
        elif hasattr(route, "effective_route_contexts"):
            for ctx in route.effective_route_contexts():
                assert isinstance(ctx.original_route, APIRoute), ctx
                add(ctx.methods, ctx.path)
        else:
            # Statik webui mount'u testlerde yok (WEBUI_DIR bulunmuyor).
            raise AssertionError(f"tanınmayan rota türü: {route!r}")
    assert out
    return out


@pytest.fixture
def env(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path) as c:
        c.tmp = tmp_path
        from fastapi.testclient import TestClient

        r = TestClient(c.app).post(INGEST, json=make_role_payload("base-1"),
                                   headers={"X-API-Key": API_KEY})
        assert r.status_code == 201, r.text
        _approve(tmp_path, r.json()["submission_id"])
        c.sys_id = bootstrap_sysadmin(c)          # c: süper yöneticinin WEB oturumu (çerez)
        c.member_id = install_session(data_dir(tmp_path) / "control.db", MEMBER,
                                      sysadmin=False, puuids=("puuid-01",))
        c.sys_device = device_login(c)
        yield c


def _approve(tmp_path, sid):
    from app.config import get_settings
    from app.db import connect
    from app.services import submissions

    conn = connect(str(data_dir(tmp_path) / "main.db"))
    try:
        submissions.approve(conn, get_settings(), sid)
    finally:
        conn.close()


def _session_id(tmp_path, kind, account_id):
    rows = control_rows(tmp_path, "SELECT id FROM sessions WHERE kind = ? AND account_id = ?"
                        " ORDER BY id", (kind, account_id))
    return [r[0] for r in rows]


# ── İzinli liste ──────────────────────────────────────────────────────────

def test_allowed_list_is_pinned_and_every_entry_exists(env):
    from app import auth_deps

    assert auth_deps.DEVICE_SCOPE_ROUTES == EXPECTED_DEVICE_ROUTES
    registered = {(m, _template(p)) for m, p in api_routes(env.app)}
    assert EXPECTED_DEVICE_ROUTES <= registered


def test_allowed_routes_work_with_device_token(env):
    d = device_client(env)
    # Maç gönderimi: gönderen maçta (puuid-01) → bekleyen gönderim.
    r = d.post(INGEST, json=make_role_payload("device-1", played_at="2026-08-12T20:00:00Z"),
               headers=bearer(MEMBER))
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending"
    # Aynı maç ikinci kez: davranış aynen (duplicate).
    again = d.post(INGEST, json=make_role_payload("device-1", played_at="2026-08-12T20:00:00Z"),
                   headers=bearer(MEMBER))
    assert again.status_code in (200, 201), again.text
    assert again.json()["duplicate"] is True

    r = d.post(f"{API}/health/heartbeat", json={"client_id": "pc-1", "version": "0.5.0"},
               headers=bearer(MEMBER))
    assert r.status_code == 200 and r.json() == {"ok": True}

    r = d.get(f"{API}/players", headers=bearer(MEMBER))
    assert r.status_code == 200 and len(r.json()) == 10

    r = d.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {MEMBER}"})
    assert r.status_code == 200 and r.json()["profile_id"] == env.member_id

    r = d.get(f"{API}/auth/sessions", headers={"Authorization": f"Bearer {MEMBER}"})
    assert r.status_code == 200
    (own,) = r.json()
    assert own["current"] is True and own["kind"] == "device"

    r = d.delete(f"{API}/auth/sessions/{own['id']}",
                 headers={"Authorization": f"Bearer {MEMBER}"})
    assert r.status_code == 204
    assert d.get(f"{API}/auth/me",
                 headers={"Authorization": f"Bearer {MEMBER}"}).status_code == 401


def test_allowed_routes_keep_membership_and_participant_rules(env):
    d = device_client(env)
    # Bilinmeyen grup: izinli uçta bugünkü 404.
    assert d.get(f"{API}/players", headers=bearer(MEMBER, group="yok")).status_code == 404
    # X-Group yok: bugünkü 400.
    assert d.get(f"{API}/players",
                 headers={"Authorization": f"Bearer {MEMBER}"}).status_code == 400
    # Gönderen maçta değil: bugünkü 403 not_participant (device_scope DEĞİL).
    payload = make_role_payload("not-mine")
    payload["participants"][1]["puuid"] = "baska-01"
    r = d.post(INGEST, json=payload, headers=bearer(MEMBER))
    assert r.status_code == 403 and r.json()["code"] == "not_participant"
    # Gövde hatası izinli uçta bugünkü 422.
    bad = make_role_payload("bad-1")
    bad["participants"] = bad["participants"][:9]
    assert d.post(INGEST, json=bad, headers=bearer(MEMBER)).status_code == 422


# ── Tarama: izinli listede olmayan HER rota ────────────────────────────────

def _scan(env, token):
    d = device_client(env)
    before = group_dump(data_dir(env.tmp) / "main.db")
    scanned = []
    for method, path in api_routes(env.app):
        if (method, _template(path)) in EXPECTED_DEVICE_ROUTES:
            continue
        url = _concrete(path)
        r = d.request(method, url, headers=bearer(token))
        assert_scope(r)
        if method not in ("GET", "HEAD"):
            # Gövdeli de (şema dışı ve sözdizimi bozuk JSON) kapsam yanıtı önce gelir.
            assert_scope(d.request(method, url, headers=bearer(token), json={"x": 1}))
            assert_scope(d.request(method, url, content=b"{bozuk",
                                   headers=bearer(token, **{"Content-Type": "application/json"})))
        # X-Group eksik / bilinmeyen grup / API anahtarıyla birlikte: yine kapsam yanıtı.
        assert_scope(d.request(method, url, headers={"Authorization": f"Bearer {token}"}))
        assert_scope(d.request(method, url, headers=bearer(token, group="yok-grup")))
        assert_scope(d.request(method, url, headers=bearer(token, **{"X-API-Key": API_KEY})))
        scanned.append((method, _template(path)))
    assert group_dump(data_dir(env.tmp) / "main.db") == before
    return scanned


def test_scan_every_other_route_rejects_sysadmin_device(env):
    scanned = _scan(env, env.sys_device)
    templates = {p for _, p in scanned}
    # Tarama gerçekten geniş: süper yönetici, admin, hesap ve grup uçları dahil.
    assert len(scanned) >= 40
    assert any(p.startswith("/sys/") for p in templates)
    assert any(p.startswith("/admin/") for p in templates)
    assert ("POST", "/auth/device-login") in scanned
    assert ("POST", "/auth/logout") in scanned
    assert ("GET", "/matches") in scanned
    # Hiçbir şey değişmedi: süper yöneticinin oturumları yerinde.
    assert env.get(f"{API}/auth/me").status_code == 200
    assert device_client(env).get(
        f"{API}/auth/me", headers={"Authorization": f"Bearer {env.sys_device}"}
    ).status_code == 200


def test_scan_every_other_route_rejects_member_device(env):
    _scan(env, MEMBER)


def test_head_and_trailing_slash_do_not_widen_scope(env):
    d = device_client(env)
    # HEAD, GET ile aynı rota değildir: listede yalnız GET var.
    for path in ("/players", "/matches", "/auth/me"):
        r = d.head(f"{API}{path}", headers=bearer(env.sys_device))
        assert r.status_code in (403, 405), (path, r.status_code)
    # Sondaki eğik çizgi: rota bulunmaz (404/405) ya da yönlendirilen istek de
    # kapsam yanıtı alır — hiçbir durumda uç çalışmaz.
    for method, path in (("GET", "/matches/"), ("GET", "/players/1/"),
                         ("GET", "/sys/accounts/"), ("POST", "/auth/logout/"),
                         ("PUT", "/matches/1/positions/")):
        r = d.request(method, f"{API}{path}", headers=bearer(env.sys_device))
        assert r.status_code in (403, 404, 405), (path, r.status_code)
        if r.status_code == 403:
            assert r.json()["code"] == "device_scope"
    # Büyük harfli yol hiçbir rotaya eşlenmez.
    assert d.get(f"{API}/MATCHES", headers=bearer(env.sys_device)).status_code == 404
    # Küçük harfli şema adı da cihaz oturumudur.
    r = d.get(f"{API}/matches",
              headers={"Authorization": f"bearer {env.sys_device}", "X-Group": "main"})
    assert_scope(r)


def test_bearer_takes_precedence_over_cookie(env):
    """Bearer varsa çereze bakılmaz (auth_contract §3): süper yöneticinin
    geçerli web çerezini taşıyan istemci Bearer da gönderirse kapsam uygulanır."""
    assert env.get(f"{API}/sys/accounts").status_code == 200  # çerez tek başına
    assert_scope(env.get(f"{API}/sys/accounts",
                         headers={"Authorization": f"Bearer {env.sys_device}"}))
    assert_scope(env.post(f"{API}/auth/logout",
                          headers={"Authorization": f"Bearer {env.sys_device}", **XRW}))
    assert env.get(f"{API}/auth/me").status_code == 200  # web oturumu yaşıyor


def test_query_and_body_errors_do_not_precede_scope(env):
    d = device_client(env)
    assert_scope(d.get(f"{API}/matches?limit=abc&paged=xyz", headers=bearer(MEMBER)))
    assert_scope(d.get(f"{API}/players/abc/stats", headers=bearer(MEMBER)))
    # İzinli uçta bozuk JSON bugünkü gibi 422 (kapsam yanıtı yalnız kapsam dışında).
    r = d.post(INGEST, content=b"{bozuk", headers=bearer(MEMBER, **{
        "Content-Type": "application/json"}))
    assert r.status_code == 422
    # Geçersiz token + bozuk JSON: 422 (oturum yok).
    r = d.post(f"{API}/players", content=b"{bozuk", headers=bearer("gecersiz", **{
        "Content-Type": "application/json"}))
    assert r.status_code == 422


def test_expired_device_session_is_401(env):
    conn = sqlite3.connect(data_dir(env.tmp) / "control.db")
    with conn:
        conn.execute("UPDATE sessions SET expires_at = '2000-01-01 00:00:00'"
                     " WHERE account_id = ?", (env.member_id,))
    conn.close()
    d = device_client(env)
    assert d.get(f"{API}/matches", headers=bearer(MEMBER)).status_code == 401
    assert d.get(f"{API}/players", headers=bearer(MEMBER)).status_code == 401


def test_scope_precedes_role_and_group_checks(env):
    d = device_client(env)
    # Süper yönetici olmayan cihaz /sys/* → "sistem yöneticisi değil" yerine kapsam.
    assert_scope(d.get(f"{API}/sys/accounts", headers=bearer(MEMBER)))
    # Grup admini ucu → not_group_admin yerine kapsam.
    assert_scope(d.get(f"{API}/health/collectors", headers=bearer(MEMBER)))
    # Bilinmeyen grup → 404 yerine kapsam.
    assert_scope(d.get(f"{API}/matches", headers=bearer(MEMBER, group="yok")))


# ── Oturum taşımayan ve oturumu isteğe bağlı uçlar ────────────────────────

def test_optional_session_routes_reject_device_and_keep_it_alive(env):
    d = device_client(env)
    assert_scope(d.post(f"{API}/auth/logout", headers={"Authorization": f"Bearer {MEMBER}"}))
    # Çıkış uygulanmadı: token hâlâ geçerli.
    assert d.get(f"{API}/auth/me",
                 headers={"Authorization": f"Bearer {MEMBER}"}).status_code == 200
    assert_scope(d.post(f"{API}/auth/invite/accept", json={"token": "x" * 20},
                        headers={"Authorization": f"Bearer {MEMBER}"}))


def test_requests_without_session_unchanged(env):
    d = device_client(env)
    r = d.post(f"{API}/auth/device-login",
               json={"email": SYS_EMAIL, "password": PW, "label": "pc-2"})
    assert r.status_code == 200 and r.json()["token"]
    r = d.post(f"{API}/auth/invite/preview", json={"token": "y" * 20})
    assert r.status_code == 404
    r = d.post(f"{API}/auth/password/reset", json={"token": "z" * 20, "new_password": PW})
    assert r.status_code == 404
    # API anahtarı yolu: anahtar tek başına collector uçlarında aynen.
    assert d.get(f"{API}/matches", headers={"X-API-Key": API_KEY}).status_code == 200


def test_invalid_or_revoked_token_is_401_not_scope(env):
    d = device_client(env)
    for token in ("gecersiz-token", "x" * 43):
        assert d.get(f"{API}/matches", headers=bearer(token)).status_code == 401
        assert d.get(f"{API}/sys/accounts", headers=bearer(token)).status_code == 401
        assert d.get(f"{API}/profiles/1", headers=bearer(token)).status_code == 401
        # Oturumu isteğe bağlı uç: geçersiz token = oturum yok (bugünkü gibi).
        assert d.post(f"{API}/auth/logout", headers=bearer(token)).status_code == 204
    # İptal edilmiş cihaz oturumu da 401.
    (sid,) = _session_id(env.tmp, "device", env.member_id)
    assert d.delete(f"{API}/auth/sessions/{sid}",
                    headers={"Authorization": f"Bearer {MEMBER}"}).status_code == 204
    assert d.get(f"{API}/matches", headers=bearer(MEMBER)).status_code == 401
    assert d.get(f"{API}/auth/me",
                 headers={"Authorization": f"Bearer {MEMBER}"}).status_code == 401


# ── Oturum listesi / silme ─────────────────────────────────────────────────

def test_device_sees_only_its_own_session(env):
    second = device_login(env, label="pc-2")
    d = device_client(env)
    # Web oturumu hesabın bütün oturumlarını görür (web + iki cihaz).
    web = env.get(f"{API}/auth/sessions")
    assert web.status_code == 200
    assert sorted(s["kind"] for s in web.json()) == ["device", "device", "web"]
    for token in (env.sys_device, second):
        r = d.get(f"{API}/auth/sessions", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        (own,) = r.json()
        assert own["current"] is True and own["kind"] == "device"
    ids = {s["id"] for s in web.json()}
    own_ids = {d.get(f"{API}/auth/sessions",
                     headers={"Authorization": f"Bearer {t}"}).json()[0]["id"]
               for t in (env.sys_device, second)}
    assert len(own_ids) == 2 and own_ids < ids


def test_device_cannot_delete_other_sessions(env):
    second = device_login(env, label="pc-2")
    d = device_client(env)
    auth = {"Authorization": f"Bearer {env.sys_device}"}
    (own,) = d.get(f"{API}/auth/sessions", headers=auth).json()
    web_ids = _session_id(env.tmp, "web", env.sys_id)
    other_device = [i for i in _session_id(env.tmp, "device", env.sys_id) if i != own["id"]]
    member_ids = _session_id(env.tmp, "device", env.member_id)
    for target in (*web_ids, *other_device, *member_ids, 999999):
        assert_scope(d.delete(f"{API}/auth/sessions/{target}", headers=auth))
    # Hepsi yaşıyor.
    assert env.get(f"{API}/auth/me").status_code == 200
    assert d.get(f"{API}/auth/me",
                 headers={"Authorization": f"Bearer {second}"}).status_code == 200
    assert d.get(f"{API}/auth/me",
                 headers={"Authorization": f"Bearer {MEMBER}"}).status_code == 200
    # Kendi oturumu: 204 ve token artık 401.
    assert d.delete(f"{API}/auth/sessions/{own['id']}", headers=auth).status_code == 204
    assert d.get(f"{API}/auth/me", headers=auth).status_code == 401
    assert d.get(f"{API}/players", headers=bearer(env.sys_device)).status_code == 401


def test_web_session_can_still_revoke_device_sessions(env):
    (dev_id,) = _session_id(env.tmp, "device", env.sys_id)
    r = env.delete(f"{API}/auth/sessions/{dev_id}", headers=XRW)
    assert r.status_code == 204
    assert device_client(env).get(
        f"{API}/auth/me", headers={"Authorization": f"Bearer {env.sys_device}"}
    ).status_code == 401


# ── Web oturumu etkilenmez ─────────────────────────────────────────────────

def test_web_session_of_same_account_unaffected(env):
    g = {"X-Group": "main"}
    assert env.get(f"{API}/matches", headers=g).status_code == 200
    assert env.get(f"{API}/sys/accounts").status_code == 200
    assert env.get(f"{API}/health/collectors", headers=g).status_code == 200
    assert env.get(f"{API}/admin/submissions", headers=g).status_code in (200, 404)
    assert env.get(f"{API}/profiles/{env.sys_id}").status_code == 200
    assert env.get(f"{API}/auth/me").status_code == 200
    r = env.post(f"{API}/balance", json={"player_ids": list(range(1, 11))},
                 headers={**g, **XRW})
    assert r.status_code == 200, r.text


# ── Tek çözüm noktası ──────────────────────────────────────────────────────

def test_session_resolved_once_per_request(env, monkeypatch):
    from app.services import accounts

    calls = []
    real = accounts.find_session
    monkeypatch.setattr(accounts, "find_session",
                        lambda *a, **kw: calls.append(1) or real(*a, **kw))
    d = device_client(env)
    assert d.get(f"{API}/players", headers=bearer(MEMBER)).status_code == 200
    assert len(calls) == 1
    calls.clear()
    assert_scope(d.post(f"{API}/auth/login", json={"email": "a@b.c", "password": "x"},
                        headers={"Authorization": f"Bearer {MEMBER}"}))
    assert len(calls) == 1
