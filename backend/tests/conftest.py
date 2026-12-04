"""Test altyapısı: her test taze bir SQLite dosyası ve app instance'ı alır.

Fixture'lar docs/ingest_contract.md'deki örnek payload'ı birebir temel alır.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

API_KEY = "test-key"
# Eski idari anahtar (fix-2). GÖREV 41'den beri backend `ADMIN_KEY` env'ini
# OKUMAZ ve `X-Admin-Key` header'ını yok sayar; varsayılan istemci env'i yine
# tanımlar ki "tanımlı kalması zararsızdır" (admin_contract §3) her testte
# kanıtlansın. Test sabitidir.
ADMIN_KEY = "test-admin-key"

# ingest_contract.md "Request body" örneğindeki participant — birebir.
CONTRACT_PARTICIPANT = {
    "puuid": "abc-123-...",
    "riot_id": "Teoman#TR1",
    "team": 100,
    "position": "MIDDLE",
    "champion": "Ahri",
    "stats": {
        "kills": 7, "deaths": 2, "assists": 9,
        "gold": 13250, "cs": 201,
        "damage_to_champs": 24810, "vision_score": 21,
    },
}

POSITIONS = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
ROLES_SET = set(POSITIONS)


def make_payload(
    source_game_id: str = "6874231955",
    played_at: str = "2026-08-11T20:41:03Z",
    duration_s: int = 1874,
    winner_team: int = 100,
):
    """Contract örneğini 10 katılımcıya tamamlar; participants[0] örneğin aynısıdır."""
    participants = [dict(CONTRACT_PARTICIPANT)]
    for i in range(1, 10):
        team = 100 if i < 5 else 200
        participants.append(
            {
                "puuid": f"puuid-{i:02d}",
                "riot_id": f"Player{i}#TR1",
                "team": team,
                "position": POSITIONS[i % 5],
                "champion": "Ahri",
                "stats": dict(CONTRACT_PARTICIPANT["stats"]),
            }
        )
    return {
        "source": "lcu_eog",
        "source_game_id": source_game_id,
        "played_at": played_at,
        "duration_s": duration_s,
        "winner_team": winner_team,
        "participants": participants,
    }


def make_role_payload(
    source_game_id: str = "6874231955",
    played_at: str = "2026-08-11T20:41:03Z",
    duration_s: int = 1874,
    winner_team: int = 100,
):
    """make_payload'ın rol evrenine UYGUN hâli.

    make_payload'ın rol dağılımı bilinçli olarak bozuktur (team100'de MIDDLE
    iki kez, TOP hiç); burada her takım 5 farklı rolü tam 1'er kez alır
    (rating_contract "Rol Rating Evreni" §3).
    """
    payload = make_payload(source_game_id, played_at, duration_s, winner_team)
    for i, p in enumerate(payload["participants"]):
        p["position"] = POSITIONS[i % 5]
    return payload


def make_roster_payload(
    source_game_id: str,
    played_at: str,
    team100_ids: list[int],
    team200_ids: list[int],
    winner_team: int = 100,
    duration_s: int = 1874,
):
    """Var olan oyuncu id'leriyle rol evrenine uygun maç payload'ı.

    ingest_contract participant'ı puuid YERİNE player_id kabul eder; bu, hangi
    oyuncunun hangi rolde oynadığını testte tam kontrol etmeyi sağlar.
    Statlar tüm katılımcılarda aynıdır → perf = 1.0 (nötr), sonuç saf W/L.
    """
    participants = []
    for team, ids in ((100, team100_ids), (200, team200_ids)):
        for i, pid in enumerate(ids):
            participants.append(
                {
                    "player_id": pid,
                    "team": team,
                    "position": POSITIONS[i],
                    "champion": "Ahri",
                    "stats": dict(CONTRACT_PARTICIPANT["stats"]),
                }
            )
    return {
        "source": "lcu_eog",
        "source_game_id": source_game_id,
        "played_at": played_at,
        "duration_s": duration_s,
        "winner_team": winner_team,
        "participants": participants,
    }


class _NoFsyncSqlite:
    """`app.db`'nin gördüğü sqlite3 modülü: her bağlantıda `synchronous=OFF`.

    GÖREV 40 teşhisi: backend süitinin süresine baskın olan şey Python değil,
    SQLite'ın her commit'teki fsync'iydi — Docker Desktop'ın diskinde (overlay)
    fsync pahalı ve diskteki kirli veriye göre değişken; GÖREV 39 test başına
    commit sayısını artırınca (control.db + migration + oturum satırı, hesap
    testleri) tam koşu ~2.8 dk'dan ~5.2 dk'ya çıktı (/tmp tmpfs'teyken ~55 sn).
    Testler çökme/elektrik kesintisi dayanıklılığı sınamaz; transaction
    anlamı (atomiklik, geri alma, kilitler) synchronous'tan bağımsızdır.
    Üretim kodu DEĞİŞMEZ: yalnız testlerde `app.db.sqlite3` bu sarmalayıcıyla
    değiştirilir (diğer modüller `from .db import connect` ile aynı
    fonksiyonu kullandığı için hepsi kapsanır)."""

    def __getattr__(self, name):
        return getattr(sqlite3, name)

    @staticmethod
    def connect(*args, **kwargs):
        conn = sqlite3.connect(*args, **kwargs)
        conn.execute("PRAGMA synchronous=OFF")
        return conn


@pytest.fixture(autouse=True, scope="session")
def sqlite_no_fsync():
    from app import db as app_db

    original = app_db.sqlite3
    app_db.sqlite3 = _NoFsyncSqlite()
    yield
    app_db.sqlite3 = original


# ── GÖREV 41: "gönder + onayla" test sarmalayıcısı ─────────────────────────
#
# Üretimde `POST /ingest/match` maçı artık İŞLEMEZ: gönderim `pending` kalır,
# admin onaylayınca işlenir; oturumla gönderen maçta olmalıdır (admin_contract
# §4). GÖREV 41 öncesi yazılmış yüzlerce test ise ingest'in maçı HEMEN
# işlemesine (ve varsayılan istemcinin — maçta olmayan süper yöneticinin —
# gönderebilmesine) dayanır. Üretim koduna arka kapı EKLENMEZ; onun yerine bu
# autouse fixture, test istemcilerinin (`starlette.testclient.TestClient`)
# `POST /api/v1/ingest/match` çağrılarını YALNIZ testlerde şöyle sarar:
#
#   1. Kimlik doğrulaması GERÇEKTİR: istek bir oturum taşıyorsa önce aynı
#      başlıklarla yan etkisiz bir grup ucu (`GET /badges`) yoklanır; oturum/
#      üyelik/X-Group hatası varsa ORİJİNAL istek olduğu gibi gönderilir
#      (gerçek 400/401/403/404 döner).
#   2. Geçerli oturumlu istek, isteğin grubunun API anahtarıyla (oturumsuz,
#      ayrı istemciden) gönderilir — anahtar yolu "maçta olmalı" kuralına tabi
#      değildir ve her zaman `pending` üretir. Anahtarla gelen istek zaten
#      böyledir. Gövde, 422 kuralları, duplicate ve şalter (kapalıysa gerçek
#      401) GERÇEK uçtan geçer.
#   3. Yanıt `pending` ise gönderim ÜRETİM servisiyle
#      (`services.submissions.approve` — Yönetim'deki "Onayla"nın kendisi)
#      onaylanır; yanıt gövdesi `match_id` + `status: "approved"` ile
#      güncellenir (durum kodu ve başlıklar aynen).
#
# Böylece eski testler "ingest = işlenmiş maç" varsayımıyla, GERÇEK işleme
# yolundan geçerek çalışmaya devam eder (rating değerlerini kilitleyen eski
# testler, onayın bugünkü ingest'le birebir aynı sonucu verdiğinin de
# kanıtıdır). Gerçek akışı (pending, maçta olma kuralı, otomatik onay, anahtar
# yolu, engel) sınayan testler bu sarmalayıcıyı KULLANMAZ:
# `@pytest.mark.raw_ingest` (ya da modülde `pytestmark`) ile işaretlenir.

INGEST_PATH = "/api/v1/ingest/match"
_PROBE_PATH = "/api/v1/badges"


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "raw_ingest: POST /ingest/match'i 'gönder + onayla' sarmalayıcısı OLMADAN "
        "gerçek davranışıyla (pending, maçta olma kuralı, otomatik onay) çağırır.",
    )


def _has_session(client, headers) -> bool:
    auth = headers.get("authorization") or ""
    if auth.strip().lower().startswith("bearer ") and auth.split(" ", 1)[1].strip():
        return True
    if "lb_session=" in (headers.get("cookie") or ""):
        return True
    # Kavanozdaki çerez Secure'dur: yalnız https taban adresli istemcide
    # gönderilir (http istemcide kayan süre yenilemesiyle kavanoza düşen
    # çerez isteğe eklenmez).
    return (client.cookies.get("lb_session") is not None
            and str(client.base_url).startswith("https"))


def _approve_pending(response, group):
    """Yanıt pending ise üretim servisiyle onaylar; güncellenmiş yanıt."""
    import httpx

    from app.config import get_settings
    from app.db import connect
    from app.services import submissions

    if response.status_code not in (200, 201):
        return response
    data = response.json()
    if data.get("status") != "pending" or not data.get("submission_id"):
        return response
    conn = connect(group.db_path)
    try:
        data["match_id"] = submissions.approve(conn, get_settings(), data["submission_id"])
    finally:
        conn.close()
    data["status"] = "approved"
    headers = [(k, v) for k, v in response.headers.items()
               if k.lower() not in ("content-length", "content-type")]
    return httpx.Response(response.status_code, headers=headers, json=data,
                          request=response.request)


@pytest.fixture(autouse=True)
def ingest_auto_approve(request, monkeypatch):
    if request.node.get_closest_marker("raw_ingest"):
        yield
        return
    from urllib.parse import urlsplit

    import httpx
    from starlette.testclient import TestClient

    original = TestClient.request

    def wrapped(self, method, url, *args, **kwargs):
        if method.upper() != "POST" or urlsplit(str(url)).path.rstrip("/") != INGEST_PATH:
            return original(self, method, url, *args, **kwargs)
        from app.config import get_settings

        settings = get_settings()
        headers = httpx.Headers(self.headers)
        headers.update(kwargs.get("headers") or {})
        if _has_session(self, headers):
            probe = original(self, "GET", _PROBE_PATH, headers=kwargs.get("headers"))
            group = settings.group_by_name(headers.get("x-group"))
            if probe.status_code != 200 or group is None:
                return original(self, method, url, *args, **kwargs)  # gerçek hata
            fresh = TestClient(self.app, base_url=str(self.base_url))
            converted = {k: v for k, v in kwargs.items() if k != "headers"}
            r = wrapped(fresh, method, url, *args,
                        headers={"X-API-Key": group.api_key}, **converted)
            if r.status_code == 401:  # şalter kapalı: gerçek oturum yolu
                return original(self, method, url, *args, **kwargs)
            return r
        key = headers.get("x-api-key")
        group = settings.resolve_group(key) if key is not None else None
        r = original(self, method, url, *args, **kwargs)
        return _approve_pending(r, group) if group is not None else r

    monkeypatch.setattr(TestClient, "request", wrapped)
    yield


@pytest.fixture(autouse=True)
def explicit_cookie_keeps_jar(monkeypatch):
    """İstek başına açıkça `Cookie` başlığı verilen (başka bir hesabın web
    oturumuyla yapılan tek seferlik) istek, istemcinin çerez kavanozunu
    DEĞİŞTİRMEZ: yanıttaki kayan süre `Set-Cookie`'si kavanozdaki oturumun
    (ör. süper yöneticinin girişi) üzerine yazılmasın. Cihaz (Bearer)
    oturumu çerez yazmadığından, cihazdan web oturumuna çevrilen testler
    (2026-12-05) eski davranışlarını böylece korur. Yalnız testlerdedir."""
    import httpx
    from starlette.testclient import TestClient

    original = TestClient.request

    def wrapped(self, method, url, *args, **kwargs):
        headers = kwargs.get("headers") or {}
        if not any(str(k).lower() == "cookie" for k in headers):
            return original(self, method, url, *args, **kwargs)
        saved = httpx.Cookies(self.cookies)
        try:
            return original(self, method, url, *args, **kwargs)
        finally:
            self.cookies.clear()
            self.cookies.update(saved)

    monkeypatch.setattr(TestClient, "request", wrapped)
    yield


# GÖREV 39 (auth_contract §4): grup uçları oturum + X-Group ister. Testlerin
# varsayılan kimliği: sistem yöneticisi bayraklı bir hesabın WEB oturumu
# (çerez + X-Requested-With). Sistem yöneticisi her grubun üyesidir. Token
# yalnız test sabitidir.
# 2026-12-05 (auth_contract §3 "Cihaz oturumunun kapsamı"): cihaz (Bearer)
# oturumu yalnız collector'ın altı ucunda geçerlidir; bu yüzden varsayılan
# kimlik cihazdan WEB oturumuna çevrildi. Cihaz oturumu isteyen test
# `install_session(..., kind="device")` + Bearer kullanır.
SYSADMIN_TOKEN = "pytest-sysadmin-session-token"
SESSION_COOKIE = "lb_session"
XRW_HEADERS = {"X-Requested-With": "lol-balance"}


def install_session(control_db_path, token: str = SYSADMIN_TOKEN, *,
                    sysadmin: bool = True, puuids=(), email=None,
                    kind: str = "device") -> int:
    """control.db'ye (yoksa kurarak) hesap + oturum (`kind`: 'device' ya da
    'web') yazar; hesap id'si.

    Aynı token zaten kuruluysa yeniden yazmaz (idempotent)."""
    from app.auth_deps import ensure_control_db
    from app.db import connect
    from app.services import accounts

    path = str(control_db_path)
    ensure_control_db(path)
    conn = connect(path)
    try:
        row = conn.execute("SELECT account_id FROM sessions WHERE token_hash = ?",
                           (accounts.token_hash(token),)).fetchone()
        if row is not None:
            return row["account_id"]
        with conn:
            cur = conn.execute(
                "INSERT INTO accounts (email, password_hash, is_sysadmin) VALUES (?, '!', ?)",
                (email or f"{accounts.token_hash(token)[:12]}@pytest.test", int(sysadmin)),
            )
            account_id = cur.lastrowid
            for puuid in puuids:
                conn.execute("INSERT INTO account_links (account_id, puuid) VALUES (?, ?)",
                             (account_id, puuid))
            conn.execute(
                "INSERT INTO sessions (token_hash, account_id, kind, label, expires_at)"
                " VALUES (?, ?, ?, 'pytest', '9999-12-31 00:00:00')",
                (accounts.token_hash(token), account_id, kind),
            )
        return account_id
    finally:
        conn.close()


def add_session(control_db_path, account_id: int, token: str, kind: str = "device") -> int:
    """Var olan hesaba ek bir oturum (varsayılan cihaz) yazar; oturum id'si."""
    from app.db import connect
    from app.services import accounts

    conn = connect(str(control_db_path))
    try:
        with conn:
            cur = conn.execute(
                "INSERT INTO sessions (token_hash, account_id, kind, label, expires_at)"
                " VALUES (?, ?, ?, 'pytest', '9999-12-31 00:00:00')",
                (accounts.token_hash(token), account_id, kind),
            )
        return cur.lastrowid
    finally:
        conn.close()


def bearer_headers(token: str, group: str | None = None) -> dict:
    """Cihaz (collector) oturumu başlıkları: Bearer (+ X-Group)."""
    headers = {"Authorization": f"Bearer {token}"}
    if group is not None:
        headers["X-Group"] = group
    return headers


def web_session_headers(token: str) -> dict:
    """Web oturumu başlıkları: çerez + X-Requested-With (GET dışı istekler için
    şart; GET'te zararsız)."""
    return {"Cookie": f"{SESSION_COOKIE}={token}", **XRW_HEADERS}


def session_headers(group: str = "main", token: str = SYSADMIN_TOKEN, **kw) -> dict:
    """Etkin ayarların control.db'sine WEB oturumu kurar; çerez +
    X-Requested-With + X-Group döner."""
    from app.config import get_settings

    install_session(get_settings().control_db_path, token, kind="web", **kw)
    return {**web_session_headers(token), "X-Group": group}


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch):
    """Testler geliştiricinin gerçek `backend/.env` dosyasından ETKİLENMEZ.

    `get_settings()` her çağrıda `load_dotenv(backend/.env)` çalıştırır ve
    ortamda OLMAYAN değişkenleri dosyadan doldurur: test bir değişkeni bilerek
    sildiğinde (ör. PUBLIC_URL yok → göreli bağlantı)
    yerel .env onu geri getirir, CI'da (dosya yok) sonuç farklı olurdu. Ortam
    yalnız testin kendi monkeypatch'iyle kurulur."""
    from app import config

    monkeypatch.setattr(config, "load_dotenv", lambda *a, **kw: False)


@pytest.fixture(autouse=True)
def auth_test_speed(monkeypatch):
    """Hesap hız sınırı sayacı test izolasyonu + hızlı scrypt.

    scrypt testlerde küçük N ile koşar; GERÇEK parametreler
    test_accounts_core.py'de ayrıca sınanır. Başarısız denemedeki sabit
    gecikme sıfırlanır (gecikmeyi sınayan testler kendisi ayarlar)."""
    from app import deps
    from app.services import passwords

    deps.reset_auth_rate_limit()
    monkeypatch.setattr(deps, "AUTH_FAIL_DELAY_S", 0.0)
    monkeypatch.setattr(passwords, "SCRYPT_LOG2_N", 4)
    monkeypatch.setattr(passwords, "SCRYPT_P", 1)
    yield
    deps.reset_auth_rate_limit()


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test.db"


@pytest.fixture
def client(db_path, monkeypatch):
    """Varsayılan istemci: oturum (süper yönetici, WEB çerezi) + `X-Group: main`
    (GÖREV 39: grup uçları oturum ister; X-API-Key yalnız collector'ın dört
    ucunda tek başına geçer).

    GÖREV 41: süper yönetici her grubun örtük adminidir — idari uçlar bu
    istemciyle doğrudan çalışır. Rol DAVRANIŞINI sınayan testler kendi
    oturumlarını kurar (`test_admin_roles.py`).
    """
    monkeypatch.setenv("API_KEY", API_KEY)
    monkeypatch.setenv("ADMIN_KEY", ADMIN_KEY)
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.setenv("WEBUI_DIR", str(db_path.parent / "_no_webui_"))

    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    app = create_app()
    with TestClient(app) as c:
        c.headers.update(session_headers())
        yield c
    get_settings.cache_clear()


@pytest.fixture
def db(db_path):
    """Testin doğrudan DB'ye bakması için salt-okur amaçlı bağlantı."""
    def _connect() -> sqlite3.Connection:
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        return conn

    return _connect
