"""10 oyunculu olmayan özel maç (ör. 4v4) taramayı kesmez: kapsam dışı olarak atlanır."""

import copy
import logging
from datetime import date

from collector.backfill import run_backfill, scan_first_setup
from collector.live import LiveRunner
from collector.normalizer import (
    NormalizeError,
    NotFiveVFiveError,
    normalize_eog,
    normalize_match_history_game,
)
from collector.roster import KnownRoster

from .fakes import FakeLcu
from .test_backfill import KNOWN_SIX, capturing_sender
from .test_live import NO_SLEEP, NOW
from .test_live import capturing_sender as live_sender

GAME_A, GAME_8, GAME_B = 6874230001, 6874230002, 6874230003


def _summary(game_id, created):
    return {
        "gameId": game_id,
        "gameCreationDate": created,
        "gameDuration": 2011,
        "queueId": 0,
        "gameType": "CUSTOM_GAME",
        "gameMode": "CLASSIC",
    }


def make_eight_player(mh_game_custom, game_id=GAME_8):
    """Anonim fixture'dan 4v4: her takımdan son oyuncu çıkarılır."""
    raw = copy.deepcopy(mh_game_custom)
    raw["gameId"] = game_id
    raw["gameCreationDate"] = "2026-08-02T20:00:00.000Z"
    drop = {p["participantId"] for team in (100, 200)
            for p in [q for q in raw["participants"] if q["teamId"] == team][-1:]}
    raw["participants"] = [p for p in raw["participants"] if p["participantId"] not in drop]
    raw["participantIdentities"] = [
        i for i in raw["participantIdentities"] if i["participantId"] not in drop
    ]
    return raw


def _renamed(mh_game_custom, game_id, created):
    raw = copy.deepcopy(mh_game_custom)
    raw["gameId"] = game_id
    raw["gameCreationDate"] = created
    return raw


def make_lcu(mh_game_custom, champion_summary):
    return FakeLcu(
        summoner={"puuid": "puuid-t1"},
        pages=[[
            _summary(GAME_B, "2026-08-03T20:00:00.000Z"),
            _summary(GAME_8, "2026-08-02T20:00:00.000Z"),
            _summary(GAME_A, "2026-08-01T20:00:00.000Z"),
        ], []],
        games={
            GAME_B: _renamed(mh_game_custom, GAME_B, "2026-08-03T20:00:00.000Z"),
            GAME_8: make_eight_player(mh_game_custom),
            GAME_A: _renamed(mh_game_custom, GAME_A, "2026-08-01T20:00:00.000Z"),
        },
        champions=champion_summary,
    )


def test_backfill_skips_eight_player_match_and_continues(
    config, mh_game_custom, champion_summary, caplog
):
    sender, sent = capturing_sender(config)
    roster = KnownRoster(riot_ids=set(KNOWN_SIX))
    with caplog.at_level(logging.INFO, logger="collector.backfill"):
        stats = run_backfill(config, make_lcu(mh_game_custom, champion_summary), sender, roster=roster)

    assert stats.errors == []
    assert stats.skipped_not_5v5 == 1
    assert stats.sent == 2
    assert {p["source_game_id"] for p in sent} == {str(GAME_A), str(GAME_B)}
    assert not (config.raw_archive_dir / f"{GAME_8}.json").exists()
    assert (config.raw_archive_dir / f"{GAME_A}.json").is_file()
    assert any(str(GAME_8) in r.message and "players=8" in r.message for r in caplog.records)
    assert "1 non-10-player skipped" in caplog.text


def test_first_setup_lists_both_valid_matches(config, mh_game_custom, champion_summary):
    result = scan_first_setup(config, make_lcu(mh_game_custom, champion_summary))
    assert [c.game_id for c in result.candidates] == [str(GAME_B), str(GAME_A)]
    assert result.stats.errors == []
    assert result.stats.skipped_not_5v5 == 1


def test_schema_violation_becomes_normalize_error_and_scan_continues(
    config, mh_game_custom, champion_summary
):
    # 10 oyuncu ama takımlar 4/6: MatchPayload ihlali → NormalizeError (ValidationError sızmaz)
    bad = _renamed(mh_game_custom, GAME_8, "2026-08-02T20:00:00.000Z")
    bad["participants"][0]["teamId"] = 200
    try:
        normalize_match_history_game(bad, None)
        raise AssertionError("expected NormalizeError")
    except NotFiveVFiveError:
        raise AssertionError("10 players must not be reported as not-5v5")
    except NormalizeError as exc:
        assert "schema validation" in str(exc)

    lcu = make_lcu(mh_game_custom, champion_summary)
    lcu._games[GAME_8] = bad
    sender, sent = capturing_sender(config)
    stats = run_backfill(config, lcu, sender, roster=KnownRoster(riot_ids=set(KNOWN_SIX)))
    assert len(stats.errors) == 1 and str(GAME_8) in stats.errors[0]
    assert stats.skipped_not_5v5 == 0
    assert stats.sent == 2
    scan = scan_first_setup(config, lcu)
    assert len(scan.candidates) == 2 and len(scan.stats.errors) == 1


def test_eog_normalizer_raises_not_five_v_five(eog_custom):
    eog_custom["teams"][0]["players"] = eog_custom["teams"][0]["players"][:4]
    try:
        normalize_eog(eog_custom, NOW())
        raise AssertionError("expected NotFiveVFiveError")
    except NotFiveVFiveError as exc:
        assert exc.player_count == 9


def test_live_eog_with_eight_players_is_skipped_cleanly(config, eog_custom, champion_summary, caplog):
    for team in eog_custom["teams"]:
        team["players"] = team["players"][:4]
    lcu = FakeLcu(eog=eog_custom, champions=champion_summary)
    sender, sent = live_sender(config)
    runner = LiveRunner(config, lcu, sender, sleep=NO_SLEEP, now=NOW)
    with caplog.at_level(logging.INFO, logger="collector.live"):
        assert runner.on_end_of_game() is False
    assert sent == []
    assert not config.outbox_dir.exists() or not list(config.outbox_dir.glob("*.json"))
    assert any("Not a 10-player match" in r.message and r.levelno == logging.INFO
               for r in caplog.records)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)
    # canlı yolda diğer atlamalar gibi arşivlenir ve işlenmiş sayılır (restart'ta tekrar denenmez)
    assert (config.raw_archive_dir / "6874231955.json").is_file()
    assert runner.on_end_of_game() is False


def test_live_fallback_with_eight_players_is_skipped_cleanly(
    config, mh_game_custom, champion_summary, caplog
):
    game = make_eight_player(mh_game_custom, 6874231001)
    lcu = FakeLcu(eog={}, session={"gameData": {"gameId": 6874231001}},
                  games={6874231001: game}, champions=champion_summary)
    sender, sent = live_sender(config)
    runner = LiveRunner(config, lcu, sender, sleep=NO_SLEEP, now=NOW)
    with caplog.at_level(logging.INFO, logger="collector.live"):
        assert runner.on_end_of_game() is False
    assert sent == []
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)
