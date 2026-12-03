"""Hesap çekirdeği — control.db işlemleri (auth_contract §2/§3/§5, GÖREV 39).

Bu modül YALNIZ control.db'ye yazar. Grup DB'lerine dokunan tek şey
`membership` modülünün salt-okur sorgularıdır.

Token'lar (oturum, cihaz, davet, sıfırlama) `secrets.token_urlsafe(32)`;
DB'de yalnız SHA-256 özeti durur. Token, şifre ve e-posta LOG'A YAZILMAZ.

Zaman: DB'ye SQLite'ın `datetime('now')` biçimiyle ("YYYY-MM-DD HH:MM:SS",
UTC) yazılır — DEFAULT'lu kolonlarla sözlük sırası karşılaştırması tutarlı
kalsın diye. Yanıtlarda `api_time` ile "YYYY-MM-DDTHH:MM:SSZ"ye çevrilir.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional

from ..config import Settings

WEB_SESSION_TTL = timedelta(days=30)
DEVICE_SESSION_TTL = timedelta(days=180)
INVITE_TTL = timedelta(days=14)
# auth_contract §3 "Sıfırlama bağlantısının ömrü": 24 saat — e-postayla, elle
# (/sys) ve create-sysadmin ile üretilen bağlantılar için tek değer.
RESET_TTL = timedelta(hours=24)

SESSION_TTL = {"web": WEB_SESSION_TTL, "device": DEVICE_SESSION_TTL}

# auth_contract §3 (Teoman, 2026-12-03): web oturumu kullanıldıkça uzar ama
# oluşturulmasından itibaren EN FAZLA bu kadar yaşar. Cihaz oturumunun mutlak
# ömrü YOKTUR. Çağrı anında okunur (testler monkeypatch'ler).
WEB_SESSION_MAX_AGE = timedelta(days=180)

# auth_contract §3 "Sıfırlama isteğinde bekleme süresi": son bu kadar sürede
# üretilmiş kullanılmamış kayıt varken reset-request yenisini üretmez.
RESET_REQUEST_COOLDOWN = timedelta(minutes=10)

# auth_contract §3 "Kayıt temizliği": bitişinin üzerinden bu kadar geçmiş
# oturum ve sıfırlama kayıtları silinir (davetler SİLİNMEZ).
RECORD_RETENTION = timedelta(days=30)

EMAIL_MAX_LEN = 254
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_DB_FMT = "%Y-%m-%d %H:%M:%S"


def utcnow() -> datetime:
    """Saat kaynağı (testler monkeypatch ile ileri sarar)."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def db_time(dt: datetime) -> str:
    return dt.strftime(_DB_FMT)


def now_db() -> str:
    return db_time(utcnow())


def api_time(value: Optional[str]) -> Optional[str]:
    """DB zamanı → ISO 8601 UTC ("...Z")."""
    if value is None:
        return None
    return value.replace(" ", "T") + "Z"


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def normalize_email(raw: Optional[str]) -> Optional[str]:
    """Kırpılmış e-posta ya da (biçim geçersizse) None. Büyük/küçük harf
    duyarsızlığı DB'de (`COLLATE NOCASE`) sağlanır; değer olduğu gibi saklanır."""
    if raw is None:
        return None
    email = raw.strip()
    if not email or len(email) > EMAIL_MAX_LEN or not _EMAIL_RE.match(email):
        return None
    return email


def emails_equal(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


# ── Oturumlar ──────────────────────────────────────────────────────────────

def create_session(conn: sqlite3.Connection, account_id: int, kind: str,
                   label: Optional[str]) -> tuple[str, str]:
    """Yeni oturum satırı → (token, expires_at[DB biçimi]). Commit çağıranındır."""
    token = new_token()
    now = utcnow()
    expires = db_time(now + SESSION_TTL[kind])
    conn.execute(
        "INSERT INTO sessions (token_hash, account_id, kind, label, created_at,"
        " last_seen_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (token_hash(token), account_id, kind, label, db_time(now), db_time(now), expires),
    )
    return token, expires


# GÖREV 41 (admin_contract §6): hesabın etkin, GENEL (`group_name` NULL)
# `access` engeli — `a` takma adlı accounts için. Parametresizdir.
ACCESS_BAN_SQL = (
    "EXISTS (SELECT 1 FROM bans b WHERE b.account_id = a.id AND b.kind = 'access'"
    " AND b.group_name IS NULL AND b.lifted_at IS NULL)"
)

# Geçerli oturum koşulu (s takma adlı sessions için): iptal edilmemiş, süresi
# dolmamış, web ise mutlak ömrü aşmamış VE hesabın etkin `access` engeli yok
# (GÖREV 41: engelli hesabın bütün web + cihaz oturumları geçersiz sayılır;
# satırlar iptal EDİLMEZ — engel kalkınca süresi dolmamış oturumlar yeniden
# geçerlidir). Parametreler: (şimdi, web kesim anı) — `live_session_params()`
# üretir. Mevcut satırlar da (created_at üzerinden, şema değişmeden) aynı
# kurala girer.
LIVE_SESSION_SQL = (
    "s.revoked_at IS NULL AND s.expires_at > ?"
    " AND (s.kind <> 'web' OR s.created_at > ?)"
    " AND NOT EXISTS (SELECT 1 FROM bans b WHERE b.account_id = s.account_id"
    " AND b.kind = 'access' AND b.group_name IS NULL AND b.lifted_at IS NULL)"
)


def live_session_params() -> tuple[str, str]:
    now = utcnow()
    return db_time(now), db_time(now - WEB_SESSION_MAX_AGE)


def _parse_db(value: str) -> datetime:
    return datetime.strptime(value, _DB_FMT)


def session_expiry(kind: str, created_at: Optional[str], now: datetime) -> datetime:
    """Kayan bitiş; web'de mutlak ömürle kırpılır."""
    expires = now + SESSION_TTL[kind]
    if kind == "web" and created_at:
        expires = min(expires, _parse_db(created_at) + WEB_SESSION_MAX_AGE)
    return expires


def web_cookie_max_age(created_at: Optional[str]) -> int:
    """Çerezin Max-Age'i: kayan ömür, kalan mutlak ömrü AŞMAZ (≥0 sn)."""
    now = utcnow()
    remaining = session_expiry("web", created_at, now) - now
    return max(0, int(remaining.total_seconds()))


def find_session(conn: sqlite3.Connection, token: str, kind: str) -> Optional[sqlite3.Row]:
    """Geçerli (iptal edilmemiş, süresi dolmamış, web'de mutlak ömrü aşmamış)
    oturum + hesabı."""
    return conn.execute(
        "SELECT s.id AS session_id, s.kind, s.created_at, s.last_seen_at,"
        " a.id AS account_id, a.is_sysadmin"
        " FROM sessions s JOIN accounts a ON a.id = s.account_id"
        f" WHERE s.token_hash = ? AND s.kind = ? AND {LIVE_SESSION_SQL}",
        (token_hash(token), kind, *live_session_params()),
    ).fetchone()


# Kayan süre yazımı en çok bu aralıkta bir yapılır: her grup isteği control.db'ye
# yazmasın (ömür gün ölçeğinde olduğundan bir dakikalık gecikme anlamsızdır).
TOUCH_INTERVAL = timedelta(seconds=60)


def touch_session(conn: sqlite3.Connection, session_id: int, kind: str,
                  last_seen_at: Optional[str] = None,
                  created_at: Optional[str] = None) -> None:
    """Kullanıldıkça uzar (auth_contract §3): son görülme + yeni bitiş. Web
    oturumunda yeni bitiş `created_at + WEB_SESSION_MAX_AGE`'i aşmaz.

    `last_seen_at` verilirse ve TOUCH_INTERVAL'dan yeniyse yazılmaz."""
    now = utcnow()
    if last_seen_at is not None and last_seen_at > db_time(now - TOUCH_INTERVAL):
        return
    with conn:
        conn.execute(
            "UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE id = ?",
            (db_time(now), db_time(session_expiry(kind, created_at, now)), session_id),
        )


def revoke_all_sessions(conn: sqlite3.Connection, account_id: int) -> None:
    conn.execute(
        "UPDATE sessions SET revoked_at = ? WHERE account_id = ? AND revoked_at IS NULL",
        (now_db(), account_id),
    )


# ── Davetler ───────────────────────────────────────────────────────────────

_ACTIVE_INVITE = "used_at IS NULL AND revoked_at IS NULL AND expires_at > ?"


def active_invite_for_puuid(conn: sqlite3.Connection, puuid: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        f"SELECT id, email, created_at, expires_at FROM invites"
        f" WHERE puuid = ? AND {_ACTIVE_INVITE} ORDER BY id DESC LIMIT 1",
        (puuid, now_db()),
    ).fetchone()


def create_invite(conn: sqlite3.Connection, *, puuid: str, group_name: str,
                  display_name: str, riot_id: Optional[str], email: Optional[str],
                  created_by: int) -> tuple[int, str, str]:
    """Yeni davet → (id, token, expires_at). Aynı puuid'nin etkin davetini İPTAL
    eder (auth_contract §5.2: puuid başına en çok BİR etkin davet). Commit
    çağıranındır (toplu davet tek transaction).

    `display_name` + `riot_id` davetin ANLIK GÖRÜNTÜSÜDÜR (§5.1, migration
    0002): kesildiği andaki değerler; önizleme ve e-posta bunları gösterir."""
    now = utcnow()
    conn.execute(
        f"UPDATE invites SET revoked_at = ? WHERE puuid = ? AND {_ACTIVE_INVITE}",
        (db_time(now), puuid, db_time(now)),
    )
    token = new_token()
    expires = db_time(now + INVITE_TTL)
    cur = conn.execute(
        "INSERT INTO invites (token_hash, puuid, group_name, display_name, riot_id, email,"
        " created_by, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (token_hash(token), puuid, group_name, display_name, riot_id, email, created_by,
         db_time(now), expires),
    )
    return cur.lastrowid, token, expires


def find_valid_invite(conn: sqlite3.Connection, token: str) -> Optional[sqlite3.Row]:
    """Geçerli davet: kullanılmamış, iptal edilmemiş, süresi dolmamış VE puuid'si
    henüz bir hesaba bağlı değil. Aksi her durum None (tek tip 404)."""
    return conn.execute(
        f"SELECT i.* FROM invites i WHERE i.token_hash = ? AND {_ACTIVE_INVITE}"
        " AND NOT EXISTS (SELECT 1 FROM account_links l WHERE l.puuid = i.puuid)",
        (token_hash(token), now_db()),
    ).fetchone()


def claim_invite(conn: sqlite3.Connection, invite_id: int) -> bool:
    """Daveti kullanılmış işaretler; yalnız hâlâ etkinse (yarışta tek kazanan)."""
    now = now_db()
    cur = conn.execute(
        f"UPDATE invites SET used_at = ? WHERE id = ? AND {_ACTIVE_INVITE}",
        (now, invite_id, now),
    )
    return cur.rowcount == 1


# ── Şifre sıfırlama ────────────────────────────────────────────────────────

def create_reset(conn: sqlite3.Connection, account_id: int) -> tuple[str, str]:
    """Yeni sıfırlama token'ı → (token, expires_at). Commit çağıranındır."""
    now = utcnow()
    token = new_token()
    expires = db_time(now + RESET_TTL)
    conn.execute(
        "INSERT INTO password_resets (token_hash, account_id, created_at, expires_at)"
        " VALUES (?, ?, ?, ?)",
        (token_hash(token), account_id, db_time(now), expires),
    )
    return token, expires


def find_valid_reset(conn: sqlite3.Connection, token: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT id, account_id FROM password_resets"
        " WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
        (token_hash(token), now_db()),
    ).fetchone()


def reset_recently_issued(conn: sqlite3.Connection, account_id: int) -> bool:
    """Son RESET_REQUEST_COOLDOWN içinde üretilmiş, kullanılmamış (ve süresi
    dolmamış) sıfırlama kaydı var mı (auth_contract §3 bekleme süresi)."""
    now = utcnow()
    return conn.execute(
        "SELECT 1 FROM password_resets WHERE account_id = ? AND used_at IS NULL"
        " AND expires_at > ? AND created_at > ? LIMIT 1",
        (account_id, db_time(now), db_time(now - RESET_REQUEST_COOLDOWN)),
    ).fetchone() is not None


def invalidate_pending_resets(conn: sqlite3.Connection, account_id: int) -> None:
    """Hesabın kullanılmamış sıfırlama kayıtlarını kullanılamaz kılar (used_at
    yazılır). Commit çağıranındır."""
    conn.execute(
        "UPDATE password_resets SET used_at = ? WHERE account_id = ? AND used_at IS NULL",
        (now_db(), account_id),
    )


# ── Kayıt temizliği (auth_contract §3) ────────────────────────────────────

def purge_old_records(conn: sqlite3.Connection) -> tuple[int, int]:
    """Bitişinin üzerinden RECORD_RETENTION geçmiş oturum ve sıfırlama
    kayıtlarını siler → (silinen oturum, silinen sıfırlama). Davetler SİLİNMEZ.

    Oturumun bitişi: iptal anı, süre sonu ya da (web) mutlak ömür sonu —
    hangisi önce geldiyse; üçünden biri kesimden eskiyse oturum zaten geçersiz
    olmuştur. Sıfırlamanın bitişi: kullanım anı ya da süre sonu. Etkin oturum
    ve kullanılabilir sıfırlama kaydı hiçbir koşulda bu koşullara uymaz."""
    now = utcnow()
    cutoff = db_time(now - RECORD_RETENTION)
    web_cutoff = db_time(now - RECORD_RETENTION - WEB_SESSION_MAX_AGE)
    with conn:
        s = conn.execute(
            "DELETE FROM sessions WHERE (revoked_at IS NOT NULL AND revoked_at < ?)"
            " OR expires_at < ? OR (kind = 'web' AND created_at < ?)",
            (cutoff, cutoff, web_cutoff),
        ).rowcount
        r = conn.execute(
            "DELETE FROM password_resets WHERE (used_at IS NOT NULL AND used_at < ?)"
            " OR expires_at < ?",
            (cutoff, cutoff),
        ).rowcount
    return s, r


# ── Bağlantılar ────────────────────────────────────────────────────────────

def _link(settings: Settings, fragment: str, token: str) -> str:
    # auth_contract §5.2: token URL PARÇASINDA (#) taşınır; sunucu log'una düşmez.
    # PUBLIC_URL tanımsızsa göreli bağlantı döner (karar, rapor edildi).
    return f"{settings.public_url or ''}/#{fragment}={token}"


def invite_url(settings: Settings, token: str) -> str:
    return _link(settings, "davet", token)


def reset_url(settings: Settings, token: str) -> str:
    return _link(settings, "sifirla", token)


# ── Hesap sorguları ────────────────────────────────────────────────────────

def linked_puuids(conn: sqlite3.Connection, account_id: int) -> list[str]:
    return [r["puuid"] for r in conn.execute(
        "SELECT puuid FROM account_links WHERE account_id = ? ORDER BY id", (account_id,)
    )]


def accounts_by_puuid(conn: sqlite3.Connection, puuids: list[str]) -> dict[str, sqlite3.Row]:
    """puuid → {account_id, email} (yalnız bağlı olanlar)."""
    if not puuids:
        return {}
    out: dict[str, sqlite3.Row] = {}
    # SQLite parametre sınırına takılmamak için parçalı.
    for i in range(0, len(puuids), 500):
        chunk = puuids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        for row in conn.execute(
            f"SELECT l.puuid, a.id AS account_id, a.email FROM account_links l"
            f" JOIN accounts a ON a.id = l.account_id WHERE l.puuid IN ({marks})",
            chunk,
        ):
            out[row["puuid"]] = row
    return out
