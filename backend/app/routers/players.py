"""Oyuncu endpoint'leri + leaderboard (api_contract §2, §5)."""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from rating import ROLES, Engine, Rating

from ..config import Settings, get_settings
from ..deps import AdminContext, get_db, require_group_admin
from ..schemas import (
    LeaderboardPlayerOut,
    PlayerBadgesOut,
    PlayerCreate,
    PlayerOut,
    PlayerPatch,
    PlayerStatsOut,
    RatingHistoryOut,
    RatingOut,
    RoleRatingOut,
)
from ..services import audit
from ..services.badges import player_badges
from ..services import match_history as mh
from ..services.match_cursor import encode_match_cursor
from ..services.membership import profile_ids
from ..services.player_stats import player_stats
from ..services.rank_delta import leaderboard_order, rank_deltas
from ..services.rating_history import rating_history
from ..services.ratings import (
    current_ratings,
    effective_score,
    is_blend,
    perf_averages,
)
from ..services.role_ratings import (
    current_role_ratings,
    role_match_counts,
    role_perf_averages,
)

from .matches import _MATCH_COLUMNS, _serialize_match

router = APIRouter()


def _role_ratings_out(
    engine: Engine,
    blend: bool,
    default: Rating,
    player_id: int,
    role_ratings: dict[tuple[int, str], Rating],
    role_p_avgs: dict[tuple[int, str], float],
    role_counts: dict[tuple[int, str], int],
) -> dict[str, RoleRatingOut]:
    """5 rolün tamamı için rol rating nesnesi (api_contract §2).

    Hiç oynanmamış rol default prior + P_avg=1.0 alır → score 0 (nötr).
    """
    out: dict[str, RoleRatingOut] = {}
    for role in ROLES:
        key = (player_id, role)
        r = role_ratings.get(key, default)
        p_avg = role_p_avgs.get(key, 1.0) if blend else None
        score = effective_score(engine, blend, r, p_avg)
        out[role] = RoleRatingOut(
            mu=r.mu,
            sigma=r.sigma,
            perf_avg=p_avg,
            score=score,
            matches=role_counts.get(key, 0),
        )
    return out


def _player_list(
    conn: sqlite3.Connection, engine_version: str, profiles: dict[int, int]
) -> list[PlayerOut]:
    engine = Engine(version=engine_version)
    default = engine.default_rating()
    ratings = current_ratings(conn, engine_version)
    blend = is_blend(engine)
    p_avgs = perf_averages(conn, engine_version) if blend else {}
    role_ratings = current_role_ratings(conn, engine_version)
    role_p_avgs = role_perf_averages(conn, engine_version) if blend else {}
    role_counts = role_match_counts(conn, engine_version)
    rows = conn.execute(
        "SELECT p.id, p.display_name, p.riot_id, p.puuid,"
        " (SELECT COUNT(*) FROM match_participants mp"
        "  JOIN matches m ON m.id = mp.match_id"
        "  WHERE mp.player_id = p.id AND m.status = 'valid') AS matches_played "
        "FROM players p ORDER BY p.id"
    ).fetchall()
    out = []
    for row in rows:
        r = ratings.get(row["id"], default)
        # Harman: score efektif rating'tir; maçsız oyuncuda P_avg=1.0 (nötr)
        # kabul edilir (rating_contract "Harman Engine" §4).
        p_avg = p_avgs.get(row["id"], 1.0) if blend else None
        score = effective_score(engine, blend, r, p_avg)
        out.append(
            PlayerOut(
                id=row["id"],
                display_name=row["display_name"],
                riot_id=row["riot_id"],
                puuid=row["puuid"],
                matches_played=row["matches_played"],
                rating=RatingOut(
                    mu=r.mu,
                    sigma=r.sigma,
                    ordinal=r.ordinal,
                    perf_avg=p_avg,
                    score=score,
                ),
                role_ratings=_role_ratings_out(
                    engine,
                    blend,
                    default,
                    row["id"],
                    role_ratings,
                    role_p_avgs,
                    role_counts,
                ),
                profile_id=profiles.get(row["id"]),
            )
        )
    return out


@router.get("/players")
def list_players(
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[PlayerOut]:
    return _player_list(conn, settings.engine_version, profile_ids(conn, settings))


@router.get("/leaderboard")
def leaderboard(
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[LeaderboardPlayerOut]:
    # api_contract §5: score'a göre sıralanır (harman olmayan version'da
    # score = ordinal olduğundan eski davranışla aynıdır). Sıralama kuralı
    # `leaderboard_order`da tek noktada durur — "önceki an" sıralaması da
    # (rank_delta) aynı fonksiyonu kullanır.
    players = _player_list(conn, settings.engine_version, profile_ids(conn, settings))
    scores = {p.id: p.rating.score for p in players}
    deltas = rank_deltas(conn, settings.engine_version, scores)
    by_id = {p.id: p for p in players}
    return [
        LeaderboardPlayerOut(**by_id[pid].model_dump(), rank_delta=deltas[pid])
        for pid in leaderboard_order(scores.items())
    ]


@router.get("/players/{player_id}/stats")
def player_profile_stats(
    player_id: int,
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlayerStatsOut:
    """Oyuncu profil istatistikleri (api_contract §2 "Oyuncu profili").

    Yalnız GÖSTERİM: rating'e girmez, hiçbir tablo yazılmaz. `engine_version`
    sinerjinin perf tarafı için gerekir (aktif engine'in `rating_history`
    perf_score'ları okunur; GÖREV 22).
    """
    stats = player_stats(conn, player_id, settings.engine_version)
    if stats is None:
        raise HTTPException(404, detail=f"Oyuncu bulunamadı: {player_id}.")
    # auth_contract §5.3: üst seviyede; `player` bloğunun şekli değişmez.
    return {**stats, "profile_id": profile_ids(conn, settings).get(player_id)}


# Süzme + sıralama (api_contract §2 "Oyuncunun maç geçmişi" → "Süzme ve sıralama",
# Teoman 2026-12-05): kuralların TEK tanımı `services/match_history.py` (sistem
# profili geçmişiyle ortak). Bu uçta eşitlik kırılımı played_at azalan + maç id
# azalandır — parametresiz sıranın ve eski imlecin ([played_at, match_id]) aynısı.
_HISTORY_TIEBREAK = (
    mh.SortKey("m.played_at", True, "str"),
    mh.SortKey("m.id", True, "int"),
)
_HISTORY_SORT_KEYS = mh.build_sort_keys(_HISTORY_TIEBREAK)
# `_serialize_match` `dict(match)` yayar: sayfa satırındaki sıra anahtarı
# sütunları (k0, k1, ...) öğeye sızmasın diye yalnız maç sütunları aktarılır.
_MATCH_FIELDS = tuple(c.strip() for c in _MATCH_COLUMNS.split(","))


@router.get("/players/{player_id}/matches")
def player_matches(
    player_id: int,
    limit: int = Query(default=20, ge=1, le=50),
    before: Optional[str] = Query(default=None, max_length=512),
    champion: Optional[str] = Query(default=None, min_length=1, max_length=64),
    result: Optional[mh.HistoryResult] = Query(default=None),
    position: Optional[mh.HistoryPosition] = Query(default=None),
    min_kda: Optional[float] = Query(default=None, ge=0),
    sort: mh.HistorySort = Query(default="newest"),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Oyuncunun maç geçmişi (api_contract §2 "Oyuncunun maç geçmişi").

    Yalnız `valid` + `roulette` maçlar (void ve onay bekleyenler girmez);
    varsayılan sıra `played_at` azalan, eşitlikte `id` azalan. Süzgeçler
    oyuncunun O MAÇTAKİ satırına uygulanır (bir oyuncu bir maçta en çok bir
    kez yer alır). Öğe şekli `GET /matches` ile aynı yardımcıdan
    (`_serialize_match`) gelir. Sorgular: bir sayım + bir sayfa + bugünkü
    serileştirme. Salt okunur.
    """
    mh.check_min_kda(min_kda)
    filters = mh.HistoryFilters(champion, result, position, min_kda)
    specs = _HISTORY_SORT_KEYS[sort]
    cursor = mh.decode_cursor(before, sort, filters, specs) if before else None
    if conn.execute("SELECT 1 FROM players WHERE id = ?", (player_id,)).fetchone() is None:
        raise HTTPException(404, detail=f"Oyuncu bulunamadı: {player_id}.")
    where, where_params = filters.sql()
    scope = ("FROM matches m JOIN match_participants mp"
             " ON mp.match_id = m.id AND mp.player_id = ?"
             f" WHERE m.status IN ('valid', 'roulette'){where}")
    total = conn.execute(f"SELECT COUNT(*) {scope}",
                         (player_id, *where_params)).fetchone()[0]
    cond, cursor_params = ("1", []) if cursor is None else mh.after_sql(specs, cursor)
    rows = conn.execute(
        "SELECT m.id, m.source_game_id, m.played_at, m.duration_s,"
        f" m.winner_team, m.status{mh.key_columns(specs)} "
        f"{scope} AND ({cond}) ORDER BY {mh.order_by(specs)} LIMIT ?",
        (player_id, *where_params, *cursor_params, limit + 1),
    ).fetchall()
    page = rows[:limit]
    if len(rows) <= limit:
        next_cursor = None
    elif mh.is_legacy(sort, filters):
        # Parametresiz çağrı: eski imleç biçimi aynen (geriye uyum).
        next_cursor = encode_match_cursor(page[-1]["played_at"], page[-1]["id"])
    else:
        next_cursor = mh.encode_cursor(sort, filters, mh.row_key(specs, page[-1]))
    # profile_id eşlemesi istek başına BİR kez çözülür (GET /matches ile aynı desen).
    profiles = profile_ids(conn, settings)
    return {
        "items": [
            _serialize_match(conn, {f: m[f] for f in _MATCH_FIELDS},
                             settings.engine_version, profiles)
            for m in page
        ],
        "next": next_cursor,
        "total": total,
    }


@router.get("/players/{player_id}/rating-history")
def player_rating_history(
    player_id: int,
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> RatingHistoryOut:
    """Oyuncunun rating eğrisi (api_contract §2 "Rating tarihçesi", GÖREV 10).

    Yalnız GÖSTERİM: rating'e girmez, hiçbir tablo yazılmaz. Hiç valid maçı
    olmayan oyuncuda `points: []`.
    """
    history = rating_history(conn, player_id, settings.engine_version)
    if history is None:
        raise HTTPException(404, detail=f"Oyuncu bulunamadı: {player_id}.")
    return history


@router.get("/players/{player_id}/badges")
def player_badge_list(
    player_id: int,
    include_locked: bool = False,
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> PlayerBadgesOut:
    """Oyuncunun rozetleri (api_contract §2 "Rozetler"; katalog GÖREV 24).

    Yalnız GÖSTERİM: rating'e girmez, hiçbir tablo yazılmaz — rozetler her
    istekte mevcut maç/rating satırlarından hesaplanır. Rozetsiz oyuncuda
    `badges: []`. `include_locked=true` katalogdaki 27 anahtarın hepsini
    döndürür (kilitli rozetin ilerlemesi için); varsayılan yalnız count > 0.
    """
    badges = player_badges(
        conn, player_id, settings.engine_version, include_locked
    )
    if badges is None:
        raise HTTPException(404, detail=f"Oyuncu bulunamadı: {player_id}.")
    return badges


@router.post("/players", status_code=201)
def create_player(
    body: PlayerCreate,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Roster'a elle oyuncu ekler (api_contract §2).

    Grup admini rolü İSTER (GÖREV 41; önceden fix-3 `X-Admin-Key`) — giriş
    noktası Yönetim sekmesidir. Collector bu ucu KULLANMAZ.
    """
    with conn:
        cur = conn.execute(
            "INSERT INTO players (riot_id, display_name) VALUES (?, ?)",
            (body.riot_id, body.display_name),
        )
    audit.record(settings, "player.create", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"player:{cur.lastrowid}",
                 detail={"display_name": body.display_name, "riot_id": body.riot_id})
    return {"id": cur.lastrowid}


@router.patch("/players/{player_id}")
def patch_player(
    player_id: int,
    body: PlayerPatch,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Oyuncu adını düzeltir (api_contract §2).

    Grup admini rolü İSTER (GÖREV 41; önceden fix-3 `X-Admin-Key`).
    Collector bu ucu KULLANMAZ.
    """
    row = conn.execute(
        "SELECT id, display_name FROM players WHERE id = ?", (player_id,)
    ).fetchone()
    if row is None:
        raise HTTPException(404, detail=f"Oyuncu bulunamadı: {player_id}.")
    if body.display_name is not None:
        with conn:
            conn.execute(
                "UPDATE players SET display_name = ? WHERE id = ?",
                (body.display_name, player_id),
            )
        audit.record(settings, "player.rename", actor_id=admin.actor_id,
                     group=admin.group_name, target=f"player:{player_id}",
                     detail={"from": row["display_name"], "to": body.display_name})
    updated = conn.execute(
        "SELECT id, display_name, riot_id FROM players WHERE id = ?", (player_id,)
    ).fetchone()
    return dict(updated)
