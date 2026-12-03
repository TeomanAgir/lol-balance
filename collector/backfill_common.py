"""Arşivden backend'e yazan backfill komutlarının ortak parçaları.

`backfill-positions` (GÖREV 0) ve `backfill-items` (GÖREV 14) aynı iskeleti
paylaşır: `raw_archive/*.json` okunur, backend'deki maç/oyuncu listeleriyle
eşlenir, maç başına tek bir `PUT` atılır. LCU'ya ihtiyaç YOKTUR; kaynak arşiv,
hedef backend'dir. Eşleşmeyen maç/oyuncu ölümcül değildir: uyarı yazılır,
tarama devam eder — komutlar idempotenttir.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

import httpx

from .config import Config, backend_headers, is_account_mode

log = logging.getLogger("collector.backfill")

MATCHES_PATH = "/api/v1/matches"
PLAYERS_PATH = "/api/v1/players"

#: Backend `GET /matches` limitini 200'de sınırlar (api_contract §3 / Query le=200)
MATCH_LIST_LIMIT = 200


def open_client(config: Config, transport: httpx.BaseTransport | None) -> httpx.Client:
    hooks: dict = {}
    if is_account_mode(config):
        def on_response(response: httpx.Response) -> None:
            if response.status_code == 401:  # oturum düştü → pencere yeniden giriş ister
                config.auth.mark_expired()

        hooks = {"response": [on_response]}
    return httpx.Client(
        event_hooks=hooks,
        base_url=config.backend_url,
        # Anahtar modunda X-API-Key; hesap modunda (GÖREV 39) Bearer + X-Group.
        headers=backend_headers(config),
        timeout=30.0,
        transport=transport,
    )


def fetch_match_index(client: httpx.Client, limit: int = MATCH_LIST_LIMIT) -> dict[str, dict]:
    """`source_game_id → {"id": int, "player_ids": set[int], "status": str}`."""
    response = client.get(MATCHES_PATH, params={"limit": limit})
    response.raise_for_status()
    index: dict[str, dict] = {}
    for match in response.json() or []:
        source_game_id = match.get("source_game_id")
        if source_game_id is None:
            continue
        index[str(source_game_id)] = {
            "id": match.get("id"),
            "status": match.get("status"),
            "player_ids": {
                p.get("player_id") for p in match.get("participants") or []
            },
        }
    return index


def fetch_player_index(client: httpx.Client) -> dict[str, int]:
    """`puuid → player_id` (puuid'i olmayan oyuncular atlanır)."""
    response = client.get(PLAYERS_PATH)
    response.raise_for_status()
    index: dict[str, int] = {}
    for player in response.json() or []:
        puuid, player_id = player.get("puuid"), player.get("id")
        if puuid and player_id is not None:
            index[str(puuid)] = int(player_id)
    return index


def permission_stop(response: httpx.Response) -> bool:
    """GÖREV 41 (admin_contract §3): `PUT /matches/{id}/positions|items` artık grup admini
    rolü ister. 403 (admin değil) / 401 (oturum yok ya da anahtar) bütün maçlarda aynı
    sonucu verir: anlaşılır mesajla durulur (her maç için hata yığılmaz). Durulacaksa True."""
    from .errors import NOT_GROUP_MEMBER, rejection_code
    from .i18n import msg  # geç import: i18n config'e bağlı

    if response.status_code == 403:
        # not_group_admin (ya da tanınmayan 403) → admin mesajı; üye değilse onu söyle.
        member = rejection_code(response) == NOT_GROUP_MEMBER
        log.error(msg("backfill.not_member" if member else "backfill.admin_only"))
        return True
    if response.status_code == 401:
        log.error(msg("backfill.auth_required"))
        return True
    return False


def archive_files(config: Config, archive_dir: Optional[Path]) -> list[Path]:
    directory = archive_dir or config.raw_archive_dir
    if not directory.is_dir():
        return []
    return sorted(directory.glob("*.json"))


def load_raw(path: Path) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.error("Could not read raw match file, skipping: %s (%s)", path.name, exc)
        return None
    return data if isinstance(data, dict) else None
