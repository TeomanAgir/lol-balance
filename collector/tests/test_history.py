"""UI CHANGES 7.c — yerel maç geçmişi (`history.json`): yaz/oku, bozuk dosya, 50 sınırı,
kimlik bilgisi yok, gönderim yolundan (GroupRouter — pencere ve CLI ortak) beslenme."""

from __future__ import annotations

import json

import pytest

from collector import history
from collector.account import AuthState
from collector.config import app_dir
from collector.history import HistoryEntry
from collector.sender import SendOutcome

from .test_g41_collector import TOKEN, G41Backend, router_for


def entry(game_id="1", played_at="2026-12-03T19:00:00Z", status="pending", result="win",
          group="main", label="Panthers"):
    return HistoryEntry(game_id=game_id, played_at=played_at, duration_s=2052, group=group,
                        group_label=label, result=result, status=status,
                        recorded_at="2026-12-03T20:00:00Z")


def full_payload(game_id="777", winner=100, me_team=100, me="pu-me"):
    participants = [{"puuid": f"pu-{i}", "riot_id": f"P{i}#FAKE", "team": 100 if i < 5 else 200}
                    for i in range(10)]
    slot = 0 if me_team == 100 else 5
    participants[slot]["puuid"] = me
    return {"source": "lcu_eog", "source_game_id": game_id, "played_at": "2026-12-03T19:58:00Z",
            "duration_s": 2052, "winner_team": winner, "participants": participants}


# --------------------------------------------------------------------------- #
# Dosya: yaz / oku / güncelle / sınır / bozuk
# --------------------------------------------------------------------------- #


def test_record_and_load_roundtrip_newest_first(tmp_path):
    path = tmp_path / "history.json"
    assert history.record(path, entry("1", "2026-12-01T10:00:00Z"))
    assert history.record(path, entry("2", "2026-12-03T10:00:00Z"))
    loaded = history.load(path)
    assert [e.game_id for e in loaded] == ["2", "1"]
    assert loaded[0].group_label == "Panthers" and loaded[0].duration_s == 2052
    assert not path.with_name("history.json.tmp").exists()  # atomik: ara dosya kalmaz


def test_same_match_and_group_is_updated_not_duplicated(tmp_path):
    path = tmp_path / "history.json"
    history.record(path, entry("1", status="failed", result="loss"))
    history.record(path, entry("1", status="approved", result=None))  # outbox'tan sonra gitti
    history.record(path, entry("1", status="pending", group="g2", label="Cuma"))  # başka grup
    loaded = history.load(path)
    assert sorted((e.group, e.status) for e in loaded) == [("g2", "pending"), ("main", "approved")]
    main = next(e for e in loaded if e.group == "main")
    assert main.result == "loss"  # sonuç bilinmeden gelen güncelleme sonucu silmez


def test_only_the_newest_fifty_are_kept(tmp_path):
    path = tmp_path / "history.json"
    for day in range(1, 61):
        history.record(path, entry(str(day), f"2026-10-{day % 30 + 1:02d}T{day % 24:02d}:00:00Z"))
    loaded = history.load(path)
    assert len(loaded) == history.MAX_ENTRIES == 50
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert len(raw["entries"]) == 50
    played = [e.played_at for e in loaded]
    assert played == sorted(played, reverse=True)


@pytest.mark.parametrize("content", [
    "{bozuk json",
    "[]",
    '{"entries": "x"}',
    "",
])
def test_corrupt_file_is_ignored_silently(tmp_path, content):
    path = tmp_path / "history.json"
    path.write_text(content, encoding="utf-8")
    assert history.load(path) == []
    assert history.record(path, entry("9"))  # bozuk dosyanın üstüne yeniden yazılabilir
    assert [e.game_id for e in history.load(path)] == ["9"]


def test_invalid_entries_are_skipped_but_the_rest_is_read(tmp_path):
    path = tmp_path / "history.json"
    path.write_text(json.dumps({"version": 1, "entries": [
        {"game_id": "", "status": "pending"},
        {"game_id": "2", "status": "uydurma"},
        "metin",
        {"game_id": "3", "status": "approved", "duration_s": "x", "result": "berabere"},
    ]}), encoding="utf-8")
    loaded = history.load(path)
    assert [(e.game_id, e.duration_s, e.result) for e in loaded] == [("3", 0, None)]


def test_write_failure_never_raises(tmp_path):
    blocker = tmp_path / "history.json"
    blocker.mkdir()  # dosya yerine klasör: yazım başarısız
    assert history.record(blocker, entry()) is False
    assert history.record(None, entry()) is False


def test_default_path_is_next_to_the_exe(config):
    assert config.history_path == app_dir() / "history.json"


# --------------------------------------------------------------------------- #
# Saf parçalar
# --------------------------------------------------------------------------- #


def test_match_result_uses_the_linked_puuids():
    assert history.match_result(full_payload(winner=100, me_team=100), {"pu-me"}) == "win"
    assert history.match_result(full_payload(winner=200, me_team=100), {"pu-me"}) == "loss"
    assert history.match_result(full_payload(), {"baska"}) is None  # hesabın oyuncusu yok
    assert history.match_result(full_payload(), ()) is None


@pytest.mark.parametrize("outcome,backend,expected", [
    ("ok", "pending", "pending"),
    ("ok", "approved", "approved"),
    ("ok", "rejected", "rejected"),
    ("ok", None, "sent"),
    ("rejected", None, "refused"),
    ("retry", None, "failed"),
    ("auth", None, "failed"),
])
def test_outcome_status(outcome, backend, expected):
    assert history.outcome_status(outcome, backend) == expected


def test_no_credentials_are_written(tmp_path):
    path = tmp_path / "history.json"
    e = history.entry_from_payload(full_payload(), group="main", group_label="Panthers",
                                   status="pending", linked_puuids={"pu-me"})
    history.record(path, e)
    text = path.read_text(encoding="utf-8")
    for secret in ("pu-me", "pu-1", "#FAKE", TOKEN, "@", "riot_id", "puuid", "token", "email"):
        assert secret not in text
    raw = json.loads(text)["entries"][0]
    assert set(raw) == set(history.FIELDS)
    assert raw["result"] == "win"


# --------------------------------------------------------------------------- #
# Gönderim yolu (GroupRouter: canlı, tarama, ilk kurulum, outbox — pencere + CLI)
# --------------------------------------------------------------------------- #


def test_router_records_every_send_with_group_label_and_status(config):
    backend = G41Backend({"main": [], "g2": []})
    auth = AuthState(TOKEN)
    auth.linked_puuids = frozenset({"pu-me"})
    backend.ingest_mode["g2"] = "approved"
    base, router = router_for(config, backend, "main", "g2", auth=auth)
    try:
        router.send_or_outbox(full_payload("801", winner=100), "main")
        router.send_or_outbox(full_payload("802", winner=200), "g2")
    finally:
        router.close()
    loaded = {e.game_id: e for e in history.load(base.history_path)}
    assert loaded["801"].status == "pending" and loaded["801"].result == "win"
    assert loaded["801"].group == "main" and loaded["801"].group_label == "MAIN"
    assert loaded["802"].status == "approved" and loaded["802"].result == "loss"


def test_failed_send_is_recorded_then_updated_when_the_outbox_goes_out(config):
    backend = G41Backend({"main": []})
    backend.ingest_mode["main"] = "expired"  # 401 → outbox'ta kalır
    auth = AuthState(TOKEN)
    base, router = router_for(config, backend, "main", auth=auth)
    try:
        router.send_or_outbox(full_payload("901"), "main")
        assert history.load(base.history_path)[0].status == "failed"
        backend.ingest_mode["main"] = "approved"
        auth.replace_token(TOKEN)  # yeniden giriş
        router.flush_outbox()
    finally:
        router.close()
    loaded = history.load(base.history_path)
    assert [(e.game_id, e.status) for e in loaded] == [("901", "approved")]


def test_key_mode_sender_does_not_write_history(config):
    """Geçmiş yalnız hesap modunun yönlendiricisinden beslenir (anahtar yolu hesapsızdır)."""
    from collector.groups import GroupRouter, load_groups

    router = GroupRouter(config, load_groups(config), transport=G41Backend({}).transport)
    try:
        assert router.sender_for(router.first_id).on_result is None
    finally:
        router.close()
    assert not config.history_path.exists()


def test_history_revision_changes_on_write(tmp_path):
    before = history.revision()
    history.record(tmp_path / "h.json", entry())
    assert history.revision() == before + 1


def test_outcome_values_match_the_sender_enum():
    """`outcome_status` dizge alır; Sender'ın enum değerleriyle aynı kalmalı."""
    assert {o.value for o in SendOutcome} == {"ok", "rejected", "retry", "auth"}
