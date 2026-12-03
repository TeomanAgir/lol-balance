"""Yönetim katmanı çekirdeği — control.db (admin_contract §2.1/§3/§5/§6, GÖREV 41).

Grup admini rolü, grup ayarları (API anahtarı şalteri), engeller ve engelleme
başvuruları. Bu modül YALNIZ control.db'ye yazar; grup DB'leri `membership`
ile salt-okunur. Grup DB'lerine hesap kimliği yazılmaz.
"""
from __future__ import annotations

import os
import sqlite3
from typing import Iterable, Optional

from ..config import Group, Settings
from . import accounts, membership

# admin_contract §6: v1 engel türleri (şemada serbest metin; burada doğrulanır).
BAN_KINDS = ("submit", "access")
REASON_MAX_LEN = 500

# admin_contract §5: grup ayarı anahtarı. Satır yoksa AÇIK.
KEY_INGEST_OPEN = "key_ingest_open"

SUSPENDED = "Bu hesap askıya alındı."
NOT_GROUP_ADMIN = "Bu işlem grup yöneticisine özeldir."


# ── Grup admini ────────────────────────────────────────────────────────────

def is_group_admin(conn: sqlite3.Connection, group_name: str, account_id: int) -> bool:
    return conn.execute(
        "SELECT 1 FROM group_admins WHERE group_name = ? AND account_id = ?",
        (group_name, account_id),
    ).fetchone() is not None


def admin_groups(conn: sqlite3.Connection, account_id: int) -> set[str]:
    """Hesabın `group_admins` satırı olan grup adları."""
    return {r["group_name"] for r in conn.execute(
        "SELECT group_name FROM group_admins WHERE account_id = ?", (account_id,))}


def group_admin_ids(conn: sqlite3.Connection, group_name: str) -> list[int]:
    return [r["account_id"] for r in conn.execute(
        "SELECT account_id FROM group_admins WHERE group_name = ? ORDER BY id",
        (group_name,))]


def is_registered_member(conn: sqlite3.Connection, group: Group, account_id: int) -> bool:
    """Hesap o grubun KAYITLI üyesi mi (bağlı puuid'lerinden biri grubun
    `players` tablosunda) — sistem yöneticisi bayrağı burada sayılmaz."""
    return membership.is_member(group, accounts.linked_puuids(conn, account_id))


# ── Grup ayarları / API anahtarı şalteri (§5) ──────────────────────────────

def key_ingest_open(settings: Settings, group_name: str) -> bool:
    """Grubun API anahtarı şalteri. Satır yoksa AÇIK.

    Anahtar yolunda çağrılır: control.db YOKSA dosya oluşturulmaz/açılmaz
    (hesap kullanılmayan kurulum, auth_deps/membership tutumu) ve anahtar
    açıktır. Şema henüz yoksa da açık sayılır."""
    path = settings.control_db_path
    if not os.path.exists(path):
        return True
    conn = sqlite3.connect(path)
    try:
        row = conn.execute(
            "SELECT value FROM group_settings WHERE group_name = ? AND key = ?",
            (group_name, KEY_INGEST_OPEN),
        ).fetchone()
    except sqlite3.OperationalError:
        return True
    finally:
        conn.close()
    return row is None or row[0] != "0"


def group_settings(conn: sqlite3.Connection) -> dict[tuple[str, str], str]:
    return {(r["group_name"], r["key"]): r["value"]
            for r in conn.execute("SELECT group_name, key, value FROM group_settings")}


def set_group_setting(conn: sqlite3.Connection, group_name: str, key: str, value: str) -> None:
    """Upsert. Commit çağıranındır."""
    conn.execute(
        "INSERT INTO group_settings (group_name, key, value, updated_at) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (group_name, key) DO UPDATE SET value = excluded.value,"
        " updated_at = excluded.updated_at",
        (group_name, key, value, accounts.now_db()),
    )


# ── Engeller (§6) ──────────────────────────────────────────────────────────

def active_ban(conn: sqlite3.Connection, account_id: int, kind: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT id FROM bans WHERE account_id = ? AND kind = ? AND lifted_at IS NULL"
        " ORDER BY id LIMIT 1",
        (account_id, kind),
    ).fetchone()


def has_access_ban(conn: sqlite3.Connection, account_id: int) -> bool:
    """Etkin, GENEL (`group_name` NULL) `access` engeli var mı — oturum
    geçerliliğindeki koşulla (accounts.LIVE_SESSION_SQL) aynı tanım."""
    return conn.execute(
        f"SELECT 1 FROM accounts a WHERE a.id = ? AND {accounts.ACCESS_BAN_SQL}",
        (account_id,),
    ).fetchone() is not None


def has_submit_block(conn: sqlite3.Connection, account_id: int) -> bool:
    """§4.1(a): etkin, genel `submit` YA DA `access` engeli → maç gönderemez."""
    return conn.execute(
        "SELECT 1 FROM bans WHERE account_id = ? AND kind IN ('submit', 'access')"
        " AND group_name IS NULL AND lifted_at IS NULL LIMIT 1",
        (account_id,),
    ).fetchone() is not None


def insert_ban(conn: sqlite3.Connection, account_id: int, kind: str, reason: str,
               created_by: int) -> int:
    """Commit çağıranındır; ön koşulları (409/422) çağıran denetler."""
    cur = conn.execute(
        "INSERT INTO bans (account_id, kind, reason, created_by, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (account_id, kind, reason, created_by, accounts.now_db()),
    )
    return cur.lastrowid


# ── Gösterim adları ────────────────────────────────────────────────────────

def display_names(settings: Settings, conn: sqlite3.Connection,
                  account_ids: Iterable[Optional[int]],
                  prefer_group: Optional[str] = None) -> dict[int, Optional[str]]:
    """Hesap id → gösterim adı.

    Varsayılan: sistem profilinin `display_name` tanımı (auth_contract §6 —
    ilk grup kartının adı: grup sırası, grup içinde oyuncu id). `prefer_group`
    verilirse önce O grubun oyuncu adı (grup bağlamındaki yanıtlarda admin,
    kendi grubundaki adı görür), yoksa yine profil adı. Oyuncusu olmayan
    hesapta None. Grup başına tek sorgu (N+1 yok)."""
    ids = sorted({i for i in account_ids if i is not None})
    out: dict[int, Optional[str]] = {i: None for i in ids}
    if not ids:
        return out
    owner: dict[str, int] = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        marks = ",".join("?" * len(chunk))
        for r in conn.execute(
                f"SELECT account_id, puuid FROM account_links WHERE account_id IN ({marks})",
                chunk):
            owner[r["puuid"]] = r["account_id"]
    if not owner:
        return out
    groups = list(settings.groups)
    if prefer_group is not None:
        groups.sort(key=lambda g: g.public_name != prefer_group)  # kararlı sıralama
    puuids = list(owner)
    for group in groups:
        if all(v is not None for v in out.values()):
            break
        for row in membership.players_by_puuids(group, puuids):
            acct = owner[row["puuid"]]
            if out.get(acct) is None:
                out[acct] = row["display_name"]
    return out
