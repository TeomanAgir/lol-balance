"""Hesap ↔ puuid ↔ grup DB'si okuma yardımcıları (auth_contract §1/§5, GÖREV 39).

Üyelik TÜRETİLİR: hesabın bağlı puuid'lerinden biri bir grubun `players`
tablosunda varsa hesap o grubun üyesidir. Grup DB'leri burada YALNIZ OKUNUR;
hiçbir fonksiyon grup dosyasına yazmaz.
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from typing import Iterable, Optional

from ..config import Group, Settings
from ..db import connect

# Davet koşulunun sebepleri (auth_contract §5.2) — `ineligible_reason` ve
# davet 422 yanıtının detail'ı AYNI metindir.
REASON_NO_PUUID = "Oyuncunun puuid'si yok; henüz hiçbir maçı işlenmedi."
REASON_NO_MATCH = "Oyuncu bu grupta hiçbir maçta yer almadı."
REASON_LINKED = "Oyuncu zaten bir hesaba bağlı."


@dataclass(frozen=True)
class GroupPlayer:
    player_id: int
    display_name: str
    riot_id: Optional[str]
    puuid: Optional[str]
    matches_played: int        # GET /players ile aynı tanım (yalnız valid maçlar)
    has_participation: bool    # davet koşulu: herhangi bir match_participants satırı


def _read(group: Group, sql: str, params: Iterable = ()) -> list[sqlite3.Row]:
    conn = connect(group.db_path)
    try:
        return conn.execute(sql, tuple(params)).fetchall()
    finally:
        conn.close()


def _marks(n: int) -> str:
    return ",".join("?" * n)


def players_by_puuids(group: Group, puuids: list[str]) -> list[sqlite3.Row]:
    """Grubun, verilen puuid'lere sahip oyuncuları (id sırasıyla)."""
    if not puuids:
        return []
    return _read(
        group,
        f"SELECT id, display_name, riot_id, puuid FROM players"
        f" WHERE puuid IN ({_marks(len(puuids))}) ORDER BY id",
        puuids,
    )


def account_groups(settings: Settings, puuids: list[str],
                   is_sysadmin: bool, admin_groups: Iterable[str] = ()) -> list[dict]:
    """GET /auth/me `groups`: grup sırası (ana grup önce), grup içinde oyuncu id.

    Bir grupta hesabın birden çok puuid'i varsa her oyuncu ayrı satırdır.
    Sistem yöneticisi her grubun üyesi sayılır (auth_contract §4): kendi
    oyuncusu olmayan grup `player_id/display_name: null` ile listelenir.
    `is_admin` (admin_contract §3, GÖREV 41): grupta `group_admins` satırı
    varsa ya da hesap süper yöneticiyse true.
    """
    admins = set(admin_groups)
    out: list[dict] = []
    for group in settings.groups:
        rows = players_by_puuids(group, puuids)
        is_admin = is_sysadmin or group.public_name in admins
        for row in rows:
            out.append({
                "name": group.public_name,
                "label": group.display_label,
                "player_id": row["id"],
                "display_name": row["display_name"],
                "is_admin": is_admin,
            })
        if not rows and is_sysadmin:
            out.append({
                "name": group.public_name,
                "label": group.display_label,
                "player_id": None,
                "display_name": None,
                "is_admin": True,
            })
    return out


def riot_ids(settings: Settings, puuids: list[str]) -> dict[str, Optional[str]]:
    """puuid → riot_id: grup sırasıyla ilk dolu değer; hiçbir grupta yoksa None."""
    found: dict[str, Optional[str]] = {p: None for p in puuids}
    for group in settings.groups:
        missing = [p for p, v in found.items() if v is None]
        if not missing:
            break
        for row in players_by_puuids(group, missing):
            if row["riot_id"]:
                found[row["puuid"]] = row["riot_id"]
    return found


def group_players(group: Group) -> list[GroupPlayer]:
    rows = _read(
        group,
        "SELECT p.id, p.display_name, p.riot_id, p.puuid,"
        " (SELECT COUNT(*) FROM match_participants mp JOIN matches m ON m.id = mp.match_id"
        "   WHERE mp.player_id = p.id AND m.status = 'valid') AS matches_played,"
        " EXISTS (SELECT 1 FROM match_participants mp WHERE mp.player_id = p.id)"
        "   AS has_participation"
        " FROM players p ORDER BY p.id",
    )
    return [
        GroupPlayer(
            player_id=r["id"], display_name=r["display_name"], riot_id=r["riot_id"],
            puuid=r["puuid"], matches_played=r["matches_played"],
            has_participation=bool(r["has_participation"]),
        )
        for r in rows
    ]


def group_player(group: Group, player_id: int) -> Optional[GroupPlayer]:
    for p in group_players(group):
        if p.player_id == player_id:
            return p
    return None


def ineligible_reason(player: GroupPlayer, linked: bool) -> Optional[str]:
    """Davet koşulu (Teoman kuralı): puuid dolu + o grupta ≥1 maç satırı +
    puuid başka bir hesaba bağlı değil. Uygunsa None."""
    if not player.puuid:
        return REASON_NO_PUUID
    if not player.has_participation:
        return REASON_NO_MATCH
    if linked:
        return REASON_LINKED
    return None


def is_member(group: Group, puuids: list[str]) -> bool:
    """Üyelik TÜRETİLİR (auth_contract §1): bağlı puuid'lerden biri grubun
    `players` tablosundaysa hesap o grubun üyesidir."""
    if not puuids:
        return False
    rows = _read(
        group,
        f"SELECT 1 FROM players WHERE puuid IN ({_marks(len(puuids))}) LIMIT 1",
        puuids,
    )
    return bool(rows)


def _control_links(settings: Settings) -> dict[str, int]:
    """control.db'deki bütün bağlar: puuid → hesap id (= profile_id).

    Dosya yoksa (hesap hiç kullanılmamış) ya da şema henüz kurulmamışsa boş
    sözlük — bu okuma control.db'yi OLUŞTURMAZ ve ona YAZMAZ.
    """
    path = settings.control_db_path
    if not os.path.exists(path):
        return {}
    conn = sqlite3.connect(path)
    try:
        return {puuid: account_id for puuid, account_id in conn.execute(
            "SELECT puuid, account_id FROM account_links")}
    except sqlite3.OperationalError:
        return {}
    finally:
        conn.close()


def profile_ids(conn: sqlite3.Connection, settings: Settings,
                links: Optional[dict[str, int]] = None) -> dict[int, int]:
    """Grubun oyuncu id'si → bağlı hesabın profile_id'si (auth_contract §5.3).

    İstek başına TEK toplu okuma: control.db'den bütün bağlar + grup DB'sinden
    puuid'li oyuncular (N+1 yok). Bağlı olmayan oyuncu sözlükte YOKTUR
    (`.get(pid)` → None = "henüz kayıt olmadı"). Grup DB'sine yazılmaz.
    `links` verilirse control.db yeniden okunmaz (birden çok grubu tek istekte
    çözen çağıranlar için: bağlar istek başına bir kez okunur).
    """
    if links is None:
        links = _control_links(settings)
    if not links:
        return {}
    out: dict[int, int] = {}
    for pid, puuid in conn.execute(
        "SELECT id, puuid FROM players WHERE puuid IS NOT NULL"
    ):
        account_id = links.get(puuid)
        if account_id is not None:
            out[pid] = account_id
    return out
