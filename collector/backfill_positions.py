"""Geçmiş maçların rollerini backend'e yazan tek seferlik backfill (GÖREV 0).

`python -m collector backfill-positions [--dry-run]`

Akış:
1. `raw_archive/*.json` içindeki her ham maç için roller çözülür
   (`normalizer.positions_from_raw`: açık `selectedPosition` alanı kazanır,
   boşsa Riot tespiti `detectedTeamPosition`, o da yoksa `role_infer` kısıt
   zinciri — ingest_contract "Rol önceliği", 2026-08-13 revizyonu). Arşivde iki
   format bulunur — backfill'den gelen match-history kaydında açık alan yoktur
   (zincir koşar), canlı EOG bloğunda vardır (10/10 rol doğrudan okunur; bazı
   patch'lerde `selectedPosition` boş gelir ve tespit katmanı devralır).
2. `GET /api/v1/matches` ile `source_game_id → match.id` eşlenir.
3. `GET /api/v1/players` ile `puuid → player_id` eşlenir (api_contract §2).
4. `PUT /api/v1/matches/{id}/positions` ile `{"positions": {"<player_id>": "ROL"}}`
   gönderilir. `None` kalan roller GÖNDERİLMEZ (kısmi güncelleme serbesttir;
   böylece daha önce elle düzeltilmiş bir rol tahminle ezilmez).

Eşleşmeyen maç/oyuncu ölümcül değildir: uyarı yazılır, tarama devam eder.
Komut idempotenttir; istenildiği kadar tekrar koşturulabilir.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import httpx

from .backfill_common import (
    MATCH_LIST_LIMIT,
    MATCHES_PATH,
    PLAYERS_PATH,
    archive_files,
    fetch_match_index,
    fetch_player_index,
    load_raw,
    open_client,
    permission_stop,
)
from .config import Config
from .normalizer import positions_from_raw

log = logging.getLogger("collector.backfill_positions")

POSITIONS_PATH = "/api/v1/matches/{match_id}/positions"

__all__ = [
    "MATCH_LIST_LIMIT",
    "MATCHES_PATH",
    "PLAYERS_PATH",
    "POSITIONS_PATH",
    "PositionBackfillStats",
    "run_position_backfill",
]


@dataclass
class PositionBackfillStats:
    archives: int = 0  # okunan ham maç dosyası
    matched: int = 0  # backend'de karşılığı bulunan maç
    updated: int = 0  # PUT gönderilen (dry-run'da gönderilecek olan) maç
    positions_sent: int = 0  # gönderilen rol sayısı
    unresolved: int = 0  # tahmin zinciri çözemedi → gönderilmedi
    unmatched_matches: list[str] = field(default_factory=list)
    unknown_players: int = 0
    errors: list[str] = field(default_factory=list)


def run_position_backfill(
    config: Config,
    *,
    dry_run: bool = False,
    transport: httpx.BaseTransport | None = None,
    archive_dir: Optional[Path] = None,
    limit: int = MATCH_LIST_LIMIT,
) -> PositionBackfillStats:
    stats = PositionBackfillStats()
    files = archive_files(config, archive_dir)
    if not files:
        log.warning(
            "Raw match archive is empty (%s): backfill-positions found nothing to do",
            archive_dir or config.raw_archive_dir,
        )
        return stats

    with open_client(config, transport) as client:
        try:
            matches = fetch_match_index(client, limit=min(limit, MATCH_LIST_LIMIT))
            players = fetch_player_index(client)
        except (httpx.HTTPError, ValueError) as exc:
            log.error("Could not fetch match/player list from the backend: %s", exc)
            stats.errors.append(f"backend list: {exc}")
            return stats

        log.info(
            "Backend has %d matches, %d players with puuid; %d raw match files to scan%s",
            len(matches), len(players), len(files), " (DRY-RUN)" if dry_run else "",
        )

        for path in files:
            raw = load_raw(path)
            if raw is None:
                continue
            stats.archives += 1
            source_game_id = str(raw.get("gameId") or path.stem)

            match = matches.get(source_game_id)
            if match is None:
                stats.unmatched_matches.append(source_game_id)
                log.warning(
                    "Match not found in the backend, skipping: %s "
                    "(may not be ingested or may be outside the list limit)",
                    source_game_id,
                )
                continue
            stats.matched += 1

            positions: dict[str, str] = {}
            for key, role in positions_from_raw(raw).items():
                if role is None:
                    stats.unresolved += 1
                    continue
                player_id = players.get(str(key))
                if player_id is None:
                    stats.unknown_players += 1
                    log.warning(
                        "Player not matched (match %s): puuid=%s — no record with this puuid in the backend",
                        source_game_id, key,
                    )
                    continue
                if match["player_ids"] and player_id not in match["player_ids"]:
                    stats.unknown_players += 1
                    log.warning(
                        "Player %s is not a participant of this match (%s), skipping",
                        player_id, source_game_id,
                    )
                    continue
                positions[str(player_id)] = role

            if not positions:
                log.warning("No roles to send: %s", source_game_id)
                continue

            if dry_run:
                log.info(
                    "[dry-run] PUT %s ← %s",
                    POSITIONS_PATH.format(match_id=match["id"]),
                    json.dumps(positions, ensure_ascii=False, sort_keys=True),
                )
                stats.updated += 1
                stats.positions_sent += len(positions)
                continue

            try:
                response = client.put(
                    POSITIONS_PATH.format(match_id=match["id"]),
                    json={"positions": positions},
                )
            except httpx.HTTPError as exc:
                stats.errors.append(f"{source_game_id}: {exc}")
                log.error("Could not send role update (%s): %s", source_game_id, exc)
                continue

            if 200 <= response.status_code < 300:
                stats.updated += 1
                stats.positions_sent += len(positions)
                log.info(
                    "Roles updated: match %s (id=%s), %d roles",
                    source_game_id, match["id"], len(positions),
                )
            else:
                stats.errors.append(
                    f"{source_game_id}: HTTP {response.status_code} {response.text[:300]}"
                )
                if permission_stop(response):
                    break  # GÖREV 41: admin değil / oturum yok — diğer maçlarda da aynı
                log.error(
                    "Backend rejected the role update (%s, HTTP %s): %s",
                    source_game_id, response.status_code, response.text[:300],
                )

    log.info(
        "backfill-positions finished%s: %d raw matches, %d matched, %d matches updated, "
        "%d roles sent, %d roles unresolved, %d matches missing in backend, "
        "%d players unmatched, %d errors",
        " (DRY-RUN — nothing was sent)" if dry_run else "",
        stats.archives, stats.matched, stats.updated, stats.positions_sent,
        stats.unresolved, len(stats.unmatched_matches), stats.unknown_players,
        len(stats.errors),
    )
    return stats
