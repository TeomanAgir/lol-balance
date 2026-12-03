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
# İdari uçların ikinci anahtarı (api_contract "Admin anahtarı", fix-2).
# Test sabitidir; gerçek ADMIN_KEY yalnız k8s secret'ında yaşar.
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


@pytest.fixture(autouse=True)
def admin_rate_limit_reset(monkeypatch):
    """Admin hız sınırı (api_contract "Hız sınırı", fix-3) test izolasyonu.

    Sayaç SÜREÇ BELLEĞİNDEDİR: testler arasında sızarsa yanlış anahtar sınayan
    testler 403 yerine 429 görürdü. Ayrıca başarısız denemedeki sabit gecikme
    sıfırlanır — süre ayarlanabilir olduğu için (modül sabiti) süite yavaşlık
    getirmez. Gecikmenin/limitin KENDİSİNİ sınayan testler değerleri kendisi
    ayarlar.
    """
    from app import deps

    deps.reset_admin_rate_limit()
    monkeypatch.setattr(deps, "ADMIN_FAIL_DELAY_S", 0.0)
    yield
    deps.reset_admin_rate_limit()


# GÖREV 39 (auth_contract §4): grup uçları oturum + X-Group ister. Testlerin
# varsayılan kimliği: sistem yöneticisi bayraklı bir hesabın CİHAZ oturumu
# (Bearer; çerez/X-Requested-With gerekmez). Sistem yöneticisi her grubun
# üyesidir. Token yalnız test sabitidir.
SYSADMIN_TOKEN = "pytest-sysadmin-device-token"


def install_session(control_db_path, token: str = SYSADMIN_TOKEN, *,
                    sysadmin: bool = True, puuids=(), email=None) -> int:
    """control.db'ye (yoksa kurarak) hesap + cihaz oturumu yazar; hesap id'si.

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
                " VALUES (?, ?, 'device', 'pytest', '9999-12-31 00:00:00')",
                (accounts.token_hash(token), account_id),
            )
        return account_id
    finally:
        conn.close()


def session_headers(group: str = "main", token: str = SYSADMIN_TOKEN, **kw) -> dict:
    """Etkin ayarların control.db'sine oturum kurar; Bearer + X-Group döner."""
    from app.config import get_settings

    install_session(get_settings().control_db_path, token, **kw)
    return {"Authorization": f"Bearer {token}", "X-Group": group}


@pytest.fixture(autouse=True)
def no_dotenv(monkeypatch):
    """Testler geliştiricinin gerçek `backend/.env` dosyasından ETKİLENMEZ.

    `get_settings()` her çağrıda `load_dotenv(backend/.env)` çalıştırır ve
    ortamda OLMAYAN değişkenleri dosyadan doldurur: test bir değişkeni bilerek
    sildiğinde (ör. ADMIN_KEY yok → 503, PUBLIC_URL yok → göreli bağlantı)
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
    """Varsayılan istemci: oturum (sistem yöneticisi, Bearer) + `X-Group: main`
    + admin anahtarı (GÖREV 39: grup uçları oturum ister; X-API-Key yalnız
    collector'ın altı ucunda tek başına geçer).

    İdari uçlar (void/unvoid/replay/ping) `X-Admin-Key` ister; testlerin
    geri kalanı bu ucu "yetkili" kullandığı için header istemciye takılıdır.
    Yetki DAVRANIŞINI sınayan testler kendi istemcilerini kurar
    (`test_admin_key.py`: anahtarsız ortam, yanlış anahtar).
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
        c.headers.update({**session_headers(), "X-Admin-Key": ADMIN_KEY})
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
