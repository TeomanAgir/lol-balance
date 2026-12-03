"""Sistem profili `/profiles/*` (auth_contract §6, GÖREV 39 dilim C).

- Oturum İSTER (çerez ya da Bearer), `X-Group` İSTEMEZ, ortak grup şartı YOK.
- Grup DB'lerine YAZILMAZ; yazılan tek şey vitrin tercihidir (control.db).
- Hesaplama KOPYALANMAZ: grup kartı leaderboard'un (`_player_list` +
  `leaderboard_order`), profil istatistiklerinin (`player_stats`) ve rozetlerin
  (`compute_badges` + `_badge_list`) kendi fonksiyonlarıyla; maç geçmişindeki
  `rating_change` maç yanıtının `_rating_change`'iyle ve aynı önek yürüyüşüyle
  (`perf_prefixes_by_match`) üretilir; maç detayı `_serialize_match`'in aynısıdır.
- Rating gruplar arasında BİRLEŞTİRİLMEZ; `totals` yalnız rating dışıdır.
- Hiçbir yanıtta e-posta yoktur.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import sqlite3
from dataclasses import dataclass, field
from functools import cmp_to_key
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from rating import Engine

from ..auth_deps import AuthSession, get_control_db, require_session
from ..config import Group, Settings, get_settings
from ..db import connect
from ..schemas import ShowcaseIn
from ..services import accounts, membership
from ..services.badges import _badge_list, _PlayerState, compute_badges
from ..services.items import load_items
from ..services.membership import _control_links, profile_ids
from ..services.player_stats import _kda, player_stats
from ..services.rank_delta import leaderboard_order
from ..services.rating_history import perf_prefixes_by_match
from ..services.ratings import is_blend
from .matches import _MATCH_COLUMNS, _participant_stats, _rating_change, _serialize_match
from .players import _player_list

router = APIRouter()

PROFILE_NOT_FOUND = "Profil bulunamadı."
MATCH_NOT_FOUND = "Maç bulunamadı."
SHOWCASE_MAX_BADGES = 6
TOP_CHAMPIONS_LIMIT = 5
HISTORY_DEFAULT_LIMIT = 20
HISTORY_MAX_LIMIT = 100


# ── Hesap → gruplardaki oyuncular ──────────────────────────────────────────

@dataclass
class _GroupPlayers:
    group: Group
    players: list[sqlite3.Row] = field(default_factory=list)  # id sırasıyla

    @property
    def ids(self) -> list[int]:
        return [p["id"] for p in self.players]


def _account_or_404(conn: sqlite3.Connection, profile_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT id FROM accounts WHERE id = ?", (profile_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=PROFILE_NOT_FOUND)
    return row


def _account_groups(settings: Settings, puuids: list[str]) -> list[_GroupPlayers]:
    """Hesabın GERÇEKTEN oyuncusu olduğu gruplar (grup sırası; sistem
    yöneticisinin oyuncusuz grupları profilde görünmez)."""
    out = []
    for group in settings.groups:
        rows = membership.players_by_puuids(group, puuids)
        if rows:
            out.append(_GroupPlayers(group, rows))
    return out


def _owner_groups(conn: sqlite3.Connection, settings: Settings,
                  profile_id: int) -> tuple[list[str], list[_GroupPlayers]]:
    _account_or_404(conn, profile_id)
    puuids = accounts.linked_puuids(conn, profile_id)
    return puuids, _account_groups(settings, puuids)


def _group_in(groups: list[_GroupPlayers], name: str) -> Optional[_GroupPlayers]:
    for gp in groups:
        if gp.group.public_name == name:
            return gp
    return None


# ── Vitrin ─────────────────────────────────────────────────────────────────

def _earned_badges(gconn: sqlite3.Connection, engine_version: str,
                   player_ids: list[int]) -> dict[str, dict]:
    """Rozet anahtarı → rozet nesnesi (grup rozet ucunun şekli). Hesabın o
    gruptaki oyuncularından rozeti kazanan İLK oyuncunun (id sırası) kaydı."""
    states = compute_badges(gconn, engine_version)
    out: dict[str, dict] = {}
    for pid in player_ids:
        for entry in _badge_list(states.get(pid) or _PlayerState(), False):
            out.setdefault(entry["key"], entry)
    return out


def _owned_match(gconn: sqlite3.Connection, player_ids: list[int],
                 match_id: int) -> Optional[sqlite3.Row]:
    """Sahibin YER ALDIĞI, void OLMAYAN maç; aksi None."""
    if not player_ids:
        return None
    marks = ",".join("?" * len(player_ids))
    return gconn.execute(
        f"SELECT {_MATCH_COLUMNS} FROM matches m WHERE m.id = ? AND m.status != 'void'"
        f" AND EXISTS (SELECT 1 FROM match_participants mp WHERE mp.match_id = m.id"
        f" AND mp.player_id IN ({marks}))",
        (match_id, *player_ids),
    ).fetchone()


def _showcase_row(conn: sqlite3.Connection, profile_id: int) -> tuple[list, Optional[str],
                                                                       Optional[str]]:
    row = conn.execute(
        "SELECT badges_json, pinned_group, pinned_game_id FROM profile_showcase"
        " WHERE account_id = ?", (profile_id,)).fetchone()
    if row is None:
        return [], None, None
    try:
        badges = json.loads(row["badges_json"])
    except ValueError:
        badges = []
    return (badges if isinstance(badges, list) else []), row["pinned_group"], \
        row["pinned_game_id"]


# ── GET /profiles/{id} ─────────────────────────────────────────────────────

def _card(gp: _GroupPlayers, player: sqlite3.Row, gconn: sqlite3.Connection,
          board: dict, order: list[int], engine_version: str) -> dict:
    stats = player_stats(gconn, player["id"], engine_version)
    kda = stats["kda"]
    rating = board[player["id"]].rating
    return {
        "name": gp.group.public_name,
        "label": gp.group.display_label,
        "player_id": player["id"],
        "display_name": player["display_name"],
        "rank": order.index(player["id"]) + 1,
        "of": len(order),
        "matches_played": stats["totals"]["matches"],
        "wins": stats["totals"]["wins"],
        "losses": stats["totals"]["losses"],
        "kda": None if kda is None else {
            "k": kda["kills_avg"], "d": kda["deaths_avg"], "a": kda["assists_avg"],
            "ratio": kda["ratio"],
        },
        "rating": {"score": rating.score, "perf_avg": rating.perf_avg},
    }


@router.get("/profiles/{profile_id}")
def get_profile(profile_id: int,
                _session: AuthSession = Depends(require_session),
                conn: sqlite3.Connection = Depends(get_control_db),
                settings: Settings = Depends(get_settings)) -> dict:
    puuids, groups = _owner_groups(conn, settings, profile_id)
    riot = membership.riot_ids(settings, puuids)
    riot_ids = []
    for p in puuids:
        if riot.get(p) and riot[p] not in riot_ids:
            riot_ids.append(riot[p])

    stored_badges, pinned_group, pinned_game = _showcase_row(conn, profile_id)
    wanted_badge_groups = {b.get("group") for b in stored_badges if isinstance(b, dict)}

    cards: list[dict] = []
    total_rows: list[dict] = []
    earned: dict[str, dict[str, dict]] = {}
    pinned = None
    for gp in groups:
        gconn = connect(gp.group.db_path)
        try:
            players = _player_list(gconn, settings.engine_version, {})
            board = {p.id: p for p in players}
            order = leaderboard_order((p.id, p.rating.score) for p in players)
            for player in gp.players:
                cards.append(_card(gp, player, gconn, board, order, settings.engine_version))
            marks = ",".join("?" * len(gp.ids))
            total_rows.extend(dict(r) for r in gconn.execute(
                "SELECT mp.champion, mp.kills, mp.deaths, mp.assists,"
                " mp.team = m.winner_team AS won FROM match_participants mp"
                " JOIN matches m ON m.id = mp.match_id"
                f" WHERE mp.player_id IN ({marks}) AND m.status = 'valid'",
                gp.ids))
            if gp.group.public_name in wanted_badge_groups:
                earned[gp.group.public_name] = _earned_badges(
                    gconn, settings.engine_version, gp.ids)
            if pinned_group == gp.group.public_name and pinned_game is not None:
                row = gconn.execute("SELECT id FROM matches WHERE source_game_id = ?",
                                    (pinned_game,)).fetchone()
                if row is not None and _owned_match(gconn, gp.ids, row["id"]):
                    pinned = {"group": gp.group.public_name, "match_id": row["id"]}
        finally:
            gconn.close()

    # Rating DIŞI toplamlar; kda ve maç sayımı player_stats'ın tanımlarıyla.
    kda = _kda(total_rows)
    champs: dict[str, list[int]] = {}
    for r in total_rows:
        if r["champion"] is None:
            continue
        entry = champs.setdefault(r["champion"], [0, 0])
        entry[0] += 1
        entry[1] += 1 if r["won"] else 0
    top = sorted(champs.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))
    wins = sum(1 for r in total_rows if r["won"])

    badges = []
    labels = {gp.group.public_name: gp.group.display_label for gp in groups}
    for item in stored_badges[:SHOWCASE_MAX_BADGES]:
        if not isinstance(item, dict):
            continue
        entry = earned.get(item.get("group"), {}).get(item.get("badge"))
        if entry is None:
            continue  # sonradan geçersizleşen rozet sessizce düşer
        badges.append({"group": item["group"], "group_label": labels[item["group"]],
                       **entry})

    return {
        "profile_id": profile_id,
        "display_name": cards[0]["display_name"] if cards else None,
        "riot_ids": riot_ids,
        "groups": cards,
        "totals": {
            "matches_played": len(total_rows),
            "wins": wins,
            "losses": len(total_rows) - wins,
            "kda": None if kda is None else {
                "k": kda["kills_avg"], "d": kda["deaths_avg"], "a": kda["assists_avg"],
                "ratio": kda["ratio"],
            },
            "top_champions": [{"champion": c, "games": g, "wins": w}
                              for c, (g, w) in top[:TOP_CHAMPIONS_LIMIT]],
        },
        "showcase": {"badges": badges, "pinned_match": pinned},
    }


# ── GET /profiles/{id}/matches ─────────────────────────────────────────────

# Süzme + sıralama (auth_contract §6 "Süzme ve sıralama", arayüz turu 2026-12-04).
#
# Satır birimi (maç, sahibin oyuncusu) çiftidir. Grup başına TEK sayfa sorgusu
# (SQL'de süzülür, SQL'de sıralanır, imleçten sonrası SQL'de kesilir, LIMIT
# limit+1) + TEK sayım sorgusu; gruplar Python'da AYNI sıra anahtarıyla
# birleştirilir. Her grup kendi ilk limit+1 satırını verdiği için birleşik ilk
# limit+1 satır doğrudur.

# KDA oranının TEK tanımı: (kills + assists) / max(1, deaths). K/D/A'dan biri
# NULL ise ifade NULL'dır (SQLite'ta aritmetik ve çok argümanlı MAX NULL'ı
# yayar) → `min_kda` ile eşleşmez, KDA sıralarında sona düşer. Süzgeç de sıra
# da YALNIZ bu ifadeyi kullanır; oran Python'da yeniden hesaplanmaz.
KDA_RATIO_SQL = "((mp.kills + mp.assists) * 1.0 / MAX(1, mp.deaths))"

HISTORY_SORTS = ("newest", "oldest", "kda_desc", "kda_asc", "duration_desc", "duration_asc")
HistorySort = Literal["newest", "oldest", "kda_desc", "kda_asc", "duration_desc",
                      "duration_asc"]
HistoryPosition = Literal["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
CURSOR_INVALID = "Geçersiz imleç."
CURSOR_MISMATCH = "İmleç bu süzgeç ve sıralamaya ait değil."


@dataclass(frozen=True)
class _SortKey:
    """Sıra anahtarının bir bileşeni. `expr` None → grup adı (sorgu başına
    sabit, SQL sütunu değil; karşılaştırması Python'da kurulur). `kind`
    imleç doğrulaması içindir: str | int | flag (0/1) | num."""
    expr: Optional[str]
    desc: bool
    kind: str


# Eşitlik kırılımı HER sıralamada aynı: played_at azalan + grup + maç id (+ sahibin
# oyuncu id'si: aynı maçta iki oyuncusu olan hesapta satırları ayırır). Azalan
# yön bugünkü (parametresiz) sıranın aynısıdır.
_TIEBREAK = (
    _SortKey("m.played_at", True, "str"),
    _SortKey(None, True, "str"),
    _SortKey("m.id", True, "int"),
    _SortKey("mp.player_id", True, "int"),
)


def _nulls_last(expr: str, desc: bool) -> tuple[_SortKey, ...]:
    # Önce "NULL mu" bayrağı (0 önce), sonra değerin kendisi; NULL satırların
    # COALESCE değeri hepsinde aynı olduğu için kırılım _TIEBREAK'e kalır.
    return (_SortKey(f"({expr} IS NULL)", False, "flag"),
            _SortKey(f"COALESCE({expr}, 0)", desc, "num"))


_SORT_KEYS: dict[str, tuple[_SortKey, ...]] = {
    "newest": _TIEBREAK,
    "oldest": (_SortKey("m.played_at", False, "str"),) + _TIEBREAK,
    "kda_desc": _nulls_last(KDA_RATIO_SQL, True) + _TIEBREAK,
    "kda_asc": _nulls_last(KDA_RATIO_SQL, False) + _TIEBREAK,
    # duration_s NULL olabilir (ingest'te isteğe bağlı); KDA kuralıyla aynı: sona.
    "duration_desc": _nulls_last("m.duration_s", True) + _TIEBREAK,
    "duration_asc": _nulls_last("m.duration_s", False) + _TIEBREAK,
}
assert set(_SORT_KEYS) == set(HISTORY_SORTS)


@dataclass(frozen=True)
class _HistoryFilters:
    champion: Optional[str] = None
    result: Optional[str] = None
    position: Optional[str] = None
    min_kda: Optional[float] = None

    def is_empty(self) -> bool:
        return self == _HistoryFilters()

    def digest(self) -> str:
        """İmlecin bağlandığı süzgeç kimliği. Şampiyon SQL'deki NOCASE ile aynı
        biçimde (yalnız ASCII) küçültülür: "Ahri" ile "ahri" aynı süzgeçtir."""
        champ = self.champion
        if champ is not None:
            champ = "".join(ch.lower() if ch.isascii() else ch for ch in champ)
        raw = json.dumps([champ, self.result, self.position, self.min_kda],
                         separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def sql(self) -> tuple[str, list]:
        parts: list[str] = []
        params: list = []
        if self.champion is not None:
            parts.append("mp.champion = ? COLLATE NOCASE")
            params.append(self.champion)
        if self.result == "win":
            parts.append("mp.team = m.winner_team")
        elif self.result == "loss":
            parts.append("mp.team != m.winner_team")
        if self.position is not None:
            parts.append("mp.position = ?")  # NULL koridor hiç eşleşmez
            params.append(self.position)
        if self.min_kda is not None:
            parts.append(f"{KDA_RATIO_SQL} >= ?")  # NULL oran eşleşmez
            params.append(self.min_kda)
        return "".join(f" AND {p}" for p in parts), params


def _is_legacy(sort: str, filters: _HistoryFilters) -> bool:
    """Parametresiz istek: imleç bugünkü biçimde ([played_at, grup, maç id,
    oyuncu id]) üretilir ve okunur — `next` değeri de geriye uyumludur."""
    return sort == "newest" and filters.is_empty()


def _encode_cursor(sort: str, filters: _HistoryFilters, key: list) -> str:
    body = (list(key) if _is_legacy(sort, filters)
            else {"s": sort, "f": filters.digest(), "k": list(key)})
    raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _valid_key_value(kind: str, value) -> bool:
    if kind == "str":
        return isinstance(value, str)
    if isinstance(value, bool):
        return False
    if kind == "int":
        return isinstance(value, int)
    if kind == "flag":
        return value in (0, 1) and isinstance(value, int)
    return isinstance(value, (int, float)) and math.isfinite(value)  # num


def _decode_cursor(cursor: str, sort: str, filters: _HistoryFilters) -> list:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        body = json.loads(raw)
    except (ValueError, TypeError, binascii.Error, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail=CURSOR_INVALID) from None
    if isinstance(body, list):
        # Eski biçim yalnız parametresiz istekte (newest, süzgeçsiz) üretilir.
        if not _is_legacy(sort, filters):
            raise HTTPException(status_code=422, detail=CURSOR_MISMATCH)
        key = body
    elif isinstance(body, dict) and set(body) == {"s", "f", "k"}:
        if body["s"] != sort or body["f"] != filters.digest():
            raise HTTPException(status_code=422, detail=CURSOR_MISMATCH)
        key = body["k"]
    else:
        raise HTTPException(status_code=422, detail=CURSOR_INVALID)
    specs = _SORT_KEYS[sort]
    if not (isinstance(key, list) and len(key) == len(specs)
            and all(_valid_key_value(s.kind, v) for s, v in zip(specs, key))):
        raise HTTPException(status_code=422, detail=CURSOR_INVALID)
    return key


def _after_sql(specs: tuple[_SortKey, ...], key: list,
               group_name: str) -> tuple[str, list]:
    """Sıra anahtarında imleçten KESİN sonra gelen satırlar (sözlük sırası).
    Grup bileşeni sorgu başına sabit olduğundan Python'da doğru/yanlışa iner."""
    cond, params = "0", []
    for spec, value in reversed(list(zip(specs, key))):
        if spec.expr is None:
            if group_name == value:
                continue
            after = group_name < value if spec.desc else group_name > value
            cond, params = ("1" if after else "0"), []
            continue
        op = "<" if spec.desc else ">"
        if cond == "0":
            cond, params = f"{spec.expr} {op} ?", [value]
        elif cond == "1":
            cond, params = f"{spec.expr} {op}= ?", [value]
        else:
            cond, params = (f"({spec.expr} {op} ? OR ({spec.expr} = ? AND {cond}))",
                            [value, value, *params])
    return cond, params


def _compare_keys(specs: tuple[_SortKey, ...], a: list, b: list) -> int:
    """SQL ORDER BY'ın Python ikizi (gruplar arası birleştirme için). TEXT
    karşılaştırması SQLite BINARY = UTF-8 bayt sırası = Python kod noktası sırası."""
    for spec, x, y in zip(specs, a, b):
        if x == y:
            continue
        before = x > y if spec.desc else x < y
        return -1 if before else 1
    return 0


@router.get("/profiles/{profile_id}/matches")
def get_profile_matches(
    profile_id: int,
    limit: int = Query(default=HISTORY_DEFAULT_LIMIT, ge=1, le=HISTORY_MAX_LIMIT),
    before: Optional[str] = Query(default=None, max_length=512),
    champion: Optional[str] = Query(default=None, min_length=1, max_length=64),
    result: Optional[Literal["win", "loss"]] = Query(default=None),
    position: Optional[HistoryPosition] = Query(default=None),
    min_kda: Optional[float] = Query(default=None, ge=0),
    sort: HistorySort = Query(default="newest"),
    _session: AuthSession = Depends(require_session),
    conn: sqlite3.Connection = Depends(get_control_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Birleşik maç geçmişi: bütün gruplar; valid + roulette (void girmez).
    Grup başına sabit sayıda sorgu ve TEK bağlantı (N+1 yok)."""
    if min_kda is not None and not math.isfinite(min_kda):
        raise HTTPException(status_code=422, detail="min_kda sonlu bir sayı olmalı.")
    filters = _HistoryFilters(champion, result, position, min_kda)
    specs = _SORT_KEYS[sort]
    cursor = _decode_cursor(before, sort, filters) if before else None
    _, groups = _owner_groups(conn, settings, profile_id)
    engine = Engine(version=settings.engine_version)
    blend = is_blend(engine)
    where, where_params = filters.sql()
    key_cols = "".join(f", {s.expr} AS k{i}" for i, s in enumerate(specs)
                       if s.expr is not None)
    order_by = ", ".join(f"{s.expr} {'DESC' if s.desc else 'ASC'}" for s in specs
                         if s.expr is not None)
    rows: list[tuple[list, dict]] = []
    total = 0
    conns: dict[str, sqlite3.Connection] = {}
    try:
        for gp in groups:
            name = gp.group.public_name
            marks = ",".join("?" * len(gp.ids))
            gconn = conns[name] = connect(gp.group.db_path)
            scope = (f"WHERE mp.player_id IN ({marks})"
                     f" AND m.status IN ('valid', 'roulette'){where}")
            total += gconn.execute(
                "SELECT COUNT(*) FROM match_participants mp"
                f" JOIN matches m ON m.id = mp.match_id {scope}",
                (*gp.ids, *where_params),
            ).fetchone()[0]
            cond, cursor_params = ("1", []) if cursor is None else \
                _after_sql(specs, cursor, name)
            found = gconn.execute(
                "SELECT m.id AS match_id, m.played_at, m.duration_s, m.status,"
                " m.winner_team, mp.player_id, mp.team, mp.position, mp.champion,"
                " mp.kills, mp.deaths, mp.assists, mp.gold, mp.cs,"
                " mp.damage_to_champs, mp.vision_score, mp.items_json,"
                " rh.mu_before, rh.sigma_before, rh.mu_after, rh.sigma_after"
                f"{key_cols} "
                "FROM match_participants mp JOIN matches m ON m.id = mp.match_id "
                "LEFT JOIN rating_history rh ON rh.match_id = mp.match_id"
                " AND rh.player_id = mp.player_id AND rh.engine_version = ? "
                f"{scope} AND ({cond}) ORDER BY {order_by} LIMIT ?",
                (settings.engine_version, *gp.ids, *where_params, *cursor_params,
                 limit + 1),
            ).fetchall()
            prefixes = (perf_prefixes_by_match(gconn, settings.engine_version, gp.ids)
                        if found else {})
            for r in found:
                change = None
                if r["status"] == "valid":
                    full = _rating_change(
                        r, engine, blend,
                        {r["player_id"]: prefixes.get((r["player_id"], r["match_id"]),
                                                      ((0.0, 0), (0.0, 0)))},
                    )
                    if full is not None:
                        change = {
                            "score_before": full["score_before"],
                            "score_after": full["score_after"],
                            "delta": round(full["score_after"] - full["score_before"], 2),
                        }
                key = [name if s.expr is None else r[f"k{i}"] for i, s in enumerate(specs)]
                rows.append((key, {
                    "group": name,
                    "group_label": gp.group.display_label,
                    "match_id": r["match_id"],
                    "played_at": r["played_at"],
                    "duration_s": r["duration_s"],
                    "status": r["status"],
                    "won": r["team"] == r["winner_team"],
                    "winner_team": r["winner_team"],
                    "team": r["team"],
                    "position": r["position"],
                    "champion": r["champion"],
                    "items": load_items(r["items_json"]),
                    "stats": _participant_stats(r),
                    "rating_change": change,
                }))
        rows.sort(key=cmp_to_key(lambda a, b: _compare_keys(specs, a[0], b[0])))
        page = rows[:limit]
        _attach_participants([item for _, item in page], conns, settings)
    finally:
        for gconn in conns.values():
            gconn.close()
    return {
        "items": [item for _, item in page],
        "next": _encode_cursor(sort, filters, page[-1][0]) if len(rows) > limit else None,
        "total": total,
    }


def _attach_participants(items: list[dict], conns: dict[str, sqlite3.Connection],
                         settings: Settings) -> None:
    """Satırda on oyuncu (auth_contract §6): sayfadaki maçların katılımcıları
    grup başına TEK sorguyla; sıra grup maç yanıtınınki (takım, sonra satır id).
    `profile_id` grup maç yanıtıyla aynı yardımcıdan; bağlar istek başına bir kez."""
    wanted: dict[str, set[int]] = {}
    for item in items:
        wanted.setdefault(item["group"], set()).add(item["match_id"])
    if not wanted:
        return
    links = _control_links(settings)
    by_match: dict[tuple[str, int], list[dict]] = {}
    for name, match_ids in wanted.items():
        gconn = conns[name]
        profiles = profile_ids(gconn, settings, links)
        ids = sorted(match_ids)
        for r in gconn.execute(
            "SELECT mp.match_id, mp.player_id, p.display_name, mp.team, mp.champion,"
            " mp.position FROM match_participants mp JOIN players p ON p.id = mp.player_id"
            f" WHERE mp.match_id IN ({','.join('?' * len(ids))})"
            " ORDER BY mp.match_id, mp.team, mp.id",
            ids,
        ):
            by_match.setdefault((name, r["match_id"]), []).append({
                "player_id": r["player_id"],
                "profile_id": profiles.get(r["player_id"]),
                "display_name": r["display_name"],
                "team": r["team"],
                "champion": r["champion"],
                "position": r["position"],
            })
    for item in items:
        item["participants"] = by_match.get((item["group"], item["match_id"]), [])


# ── GET /profiles/{id}/matches/{group}/{match_id} ──────────────────────────

@router.get("/profiles/{profile_id}/matches/{group}/{match_id}")
def get_profile_match(profile_id: int, group: str, match_id: int,
                      _session: AuthSession = Depends(require_session),
                      conn: sqlite3.Connection = Depends(get_control_db),
                      settings: Settings = Depends(get_settings)) -> dict:
    """O grubun `GET /matches/{id}` yanıtının AYNISI. Sahip maçta yer almıyorsa
    (ya da maç void ise) 404; izleyenin gruba üyeliği gerekmez."""
    _, groups = _owner_groups(conn, settings, profile_id)
    gp = _group_in(groups, group)
    if gp is None:
        raise HTTPException(status_code=404, detail=MATCH_NOT_FOUND)
    gconn = connect(gp.group.db_path)
    try:
        match = _owned_match(gconn, gp.ids, match_id)
        if match is None:
            raise HTTPException(status_code=404, detail=MATCH_NOT_FOUND)
        return _serialize_match(gconn, match, settings.engine_version,
                                profile_ids(gconn, settings))
    finally:
        gconn.close()


# ── PUT /profiles/me/showcase ──────────────────────────────────────────────

@router.put("/profiles/me/showcase", status_code=204)
def put_showcase(body: ShowcaseIn,
                 session: AuthSession = Depends(require_session),
                 conn: sqlite3.Connection = Depends(get_control_db),
                 settings: Settings = Depends(get_settings)) -> None:
    if len(body.badges) > SHOWCASE_MAX_BADGES:
        raise HTTPException(status_code=422,
                            detail=f"Vitrinde en çok {SHOWCASE_MAX_BADGES} rozet olabilir.")
    pairs = [(b.group, b.badge) for b in body.badges]
    if len(set(pairs)) != len(pairs):
        raise HTTPException(status_code=422, detail="Aynı rozet vitrine iki kez eklenemez.")
    groups = _account_groups(settings, list(session.puuids))
    earned_cache: dict[str, dict] = {}
    for group_name, badge in pairs:
        gp = _group_in(groups, group_name)
        if gp is not None and group_name not in earned_cache:
            gconn = connect(gp.group.db_path)
            try:
                earned_cache[group_name] = _earned_badges(gconn, settings.engine_version,
                                                          gp.ids)
            finally:
                gconn.close()
        if gp is None or badge not in earned_cache[group_name]:
            raise HTTPException(
                status_code=422,
                detail=f"Rozet bu grupta kazanılmamış: {group_name}/{badge}.",
            )
    pinned_group = pinned_game = None
    if body.pinned_match is not None:
        gp = _group_in(groups, body.pinned_match.group)
        match = None
        if gp is not None:
            gconn = connect(gp.group.db_path)
            try:
                match = _owned_match(gconn, gp.ids, body.pinned_match.match_id)
            finally:
                gconn.close()
        if match is None:
            raise HTTPException(status_code=422,
                                detail="Sabitlenen maç yalnız yer aldığın bir maç olabilir.")
        pinned_group, pinned_game = gp.group.public_name, match["source_game_id"]
    with conn:
        conn.execute(
            "INSERT INTO profile_showcase (account_id, badges_json, pinned_group,"
            " pinned_game_id, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(account_id) DO UPDATE SET badges_json = excluded.badges_json,"
            " pinned_group = excluded.pinned_group,"
            " pinned_game_id = excluded.pinned_game_id, updated_at = excluded.updated_at",
            (session.account_id,
             json.dumps([{"group": g, "badge": b} for g, b in pairs]),
             pinned_group, pinned_game, accounts.now_db()),
        )
