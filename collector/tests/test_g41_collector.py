"""GÖREV 41 — collector: hesap-öncelikli çalışma ve maç onay katmanına uyum (0.5.0).

Spec: docs/admin_contract.md §4.1, §4.2, §5, §6, §10.

a) yeni yanıt şekli: `status` pending/approved/rejected, `match_id: null`; durum kullanıcıya
   gösterilir (log + son maç satırı + tarama özeti); duplicate'te de
b) 403 "kendi maçın değil" / `submit` engeli = KALICI ret → rejected/ + sebep dosyası, doğru mesaj;
   "üye değil" 403 ve 401 → kayıt outbox'ta kalır
c) anahtar modundan kalan outbox hesap modunda yönlendirilerek gönderilir; yönlendirilemeyen
   korunur ve sayısı gösterilir
d) "Yeni grup kurulumu (anahtarla)": hesapsız çalışır, anahtar saklanmaz, outbox yok,
   şalter kapalı 401'i anlaşılır mesajla ve hemen durur
e) bağlı olmayan Riot hesabı ön uyarısı; hesabın bağlı puuid'leri auth/me'den
f) eski anahtarlı kurulum pencerede girişe yönlendirilir (CLI karşılığı test_account'ta)
g) backfill-positions/items CLI'ı admin olmayana 403'te anlaşılır mesajla durur
h) i18n eşliği (yeni anahtarlar iki dilde)
"""

from __future__ import annotations

import dataclasses
import json
import logging
import threading
import time
from datetime import date, datetime, timezone

import httpx
import pytest

from collector import account as account_mod
from collector import gui, i18n
from collector.account import AccountGroup, AccountSession, AccountStore, AuthState
from collector.backfill import BackfillStats, run_backfill, scan_first_setup
from collector.backfill_positions import run_position_backfill
from collector.commands import check_linked_summoner, run_key_setup_scan_command
from collector.groups import (
    LEGACY_RETRY_S,
    GroupRouter,
    account_outbox_dir,
    account_settings,
    group_outbox_root,
    legacy_outbox_count,
)
from collector.keysetup import KeySetupError, check_setup_key, send_first_setup_with_key
from collector.live import LiveRunner
from collector.normalizer import normalize_eog
from collector.sender import (
    HEARTBEAT_PATH,
    INGEST_PATH,
    REASON_SUFFIX,
    SendOutcome,
    Sender,
    describe_match,
)

from collector import errors
from collector.backfill_common import permission_stop

from .conftest import CliFakeProtector
from .fakes import FakeLcu
from .test_groups import FIRST_SIX, LAST_EIGHT, _setup_lcu, _single_game_lcu

TOKEN = "g41-device-token"
NEW_KEY = "yeni-grup-gizli-anahtar"

#: Backend'in birebir metinleri (backend/app/services/submissions.py, deps.py).
NOT_PARTICIPANT = "Yalnız kendi oynadığın maçı gönderebilirsin."
SUBMIT_BLOCKED = "Bu hesabın maç göndermesi engellendi."
NOT_MEMBER = "Bu grubun üyesi değilsiniz."
KEY_CLOSED = "Bu grupta API anahtarı kapalı; hesabınızla giriş yapın."
KEY_BAD = "API anahtarı eksik veya hatalı."


class G41Backend:
    """GÖREV 41 backend'i: Bearer + X-Group (hesap) ya da X-API-Key (anahtar, şalterli).

    `ingest_mode[grup]`: "pending" (varsayılan) | "approved" | "not_participant" |
    "blocked" | "not_member" | "expired". Anahtarla gönderim HER ZAMAN pending'dir.
    """

    def __init__(self, rosters, *, keys=None, key_open=True, codes=True):
        self.codes = codes  # False: GÖREV 41 §4.8 öncesi backend (yalnız `detail`)
        self.rosters = rosters
        self.keys = keys or {}
        self.key_open = key_open
        self.ingest_mode: dict[str, str] = {}
        self.seen: set[str] = set()
        self.ingests: list[tuple[str, str, str]] = []  # (grup, kimlik yolu, oyun)
        self.requests: list[httpx.Request] = []
        self.player_fetches = 0
        self.transport = httpx.MockTransport(self.handle)

    def _err(self, status, detail, code=None):
        body = {"detail": detail}
        if self.codes and code:
            body["code"] = code
        return httpx.Response(status, json=body)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        key = request.headers.get("X-API-Key")
        if key is not None:
            group = self.keys.get(key)
            if group is None:
                return httpx.Response(401, json={"detail": KEY_BAD})
            if not self.key_open:
                return self._err(401, KEY_CLOSED, "key_closed")
            via = "key"
        else:
            if request.headers.get("Authorization") != f"Bearer {TOKEN}":
                return httpx.Response(401, json={"detail": "Oturum gerekli; lütfen giriş yapın."})
            group = request.headers.get("X-Group")
            if group not in self.rosters:
                return self._err(403, NOT_MEMBER, "not_group_member")
            via = "session"
        if path == "/api/v1/players":
            self.player_fetches += 1
            return httpx.Response(200, json=[{"id": i + 1, "riot_id": r}
                                             for i, r in enumerate(self.rosters.get(group, []))])
        if path == HEARTBEAT_PATH:
            return httpx.Response(200, json={"ok": True})
        if path == INGEST_PATH:
            game = json.loads(request.content)["source_game_id"]
            mode = "pending" if via == "key" else self.ingest_mode.get(group, "pending")
            if mode == "not_participant":
                return self._err(403, NOT_PARTICIPANT, "not_participant")
            if mode == "blocked":
                return self._err(403, SUBMIT_BLOCKED, "submit_banned")
            if mode == "not_member":
                return self._err(403, NOT_MEMBER, "not_group_member")
            if mode == "unknown_code":
                return self._err(403, NOT_PARTICIPANT, "gelecekte_bir_kod")
            if mode == "expired":
                return httpx.Response(401, json={"detail": "Oturum gerekli; lütfen giriş yapın."})
            duplicate = game in self.seen
            self.seen.add(game)
            self.ingests.append((group, via, game))
            return httpx.Response(
                200 if duplicate else 201,
                json={"match_id": 42 if mode == "approved" else None, "duplicate": duplicate,
                      "status": mode, "submission_id": 7},
            )
        return httpx.Response(404)


def account_config(config, auth=None):
    return dataclasses.replace(config, auth=auth or AuthState(TOKEN), api_key="")


def groups_of(*names):
    return [AccountGroup(name=n, label=n.upper(), players=[]) for n in names]


def router_for(config, backend, *names, auth=None, clock=None):
    base = account_config(config, auth)
    kwargs = {"transport": backend.transport}
    if clock is not None:
        kwargs["clock"] = clock
    return base, GroupRouter(base, account_settings(groups_of(*names)), **kwargs)


def payload(game_id="501", riot_ids=()):
    return {"source": "lcu_eog", "source_game_id": game_id,
            "participants": [{"puuid": None, "riot_id": r} for r in riot_ids]}


def account_sender(config, backend, group="main", auth=None):
    base, router = router_for(config, backend, group, auth=auth)
    return router.sender_for(group), account_outbox_dir(config, group)


# --------------------------------------------------------------------------- #
# a) Yeni yanıt şekli ve durumun gösterimi
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("status,tr_text,en_text", [
    ("pending", "onay bekliyor", "awaiting approval"),
    ("approved", "işlendi", "processed"),
])
def test_status_is_shown_and_match_id_null_is_fine(config, caplog, status, tr_text, en_text):
    backend = G41Backend({"main": []})
    backend.ingest_mode["main"] = status
    sender, outbox = account_sender(config, backend)
    i18n.set_language("tr")
    with caplog.at_level(logging.INFO):
        assert sender.send_or_outbox(payload("601")) is SendOutcome.OK
    assert sender.last_status == status
    assert f"601 maçı gönderildi: {tr_text}" in caplog.text
    assert not outbox.exists() or not list(outbox.glob("*.json"))  # match_id null → yine OK
    i18n.set_language("en")
    caplog.clear()
    with caplog.at_level(logging.INFO):
        assert sender.send_or_outbox(payload("601")) is SendOutcome.OK  # duplicate
    assert f"601 had already been sent: {en_text}" in caplog.text


def test_duplicate_of_a_rejected_submission_says_rejected(config, caplog):
    backend = G41Backend({"main": []})
    backend.ingest_mode["main"] = "rejected"
    backend.seen.add("602")
    sender, _ = account_sender(config, backend)
    with caplog.at_level(logging.INFO):
        assert sender.send_or_outbox(payload("602")) is SendOutcome.OK
    assert sender.last_status == "rejected"
    assert "daha önce gönderilmişti: reddedilmiş" in caplog.text


def test_old_backend_without_status_still_works(config):
    """Durum alanı yoksa (GÖREV 41 öncesi backend) gönderim yine başarılıdır."""
    transport = httpx.MockTransport(
        lambda request: httpx.Response(201, json={"match_id": 5, "duplicate": False}))
    _, router = router_for(config, G41Backend({"main": []}), "main")
    sender = Sender(router.sender_for("main")._config, transport=transport)
    assert sender.send_or_outbox(payload("603")) is SendOutcome.OK
    assert sender.last_status is None
    assert describe_match("603", None) == "603"


def test_live_match_line_carries_the_status(config, eog_custom):
    backend = G41Backend({"main": []})
    base, router = router_for(config, backend, "main")
    seen: list[str] = []
    runner = LiveRunner(base, FakeLcu(eog=eog_custom), router, sleep=lambda s: None,
                        on_match=seen.append)
    i18n.set_language("tr")
    assert runner.on_end_of_game() is True
    assert seen == [f"{eog_custom['gameId']} (onay bekliyor)"]


def test_backfill_counts_statuses_and_never_needs_match_id(config, mh_game_custom,
                                                            champion_summary):
    backend = G41Backend({"main": FIRST_SIX})
    base, router = router_for(config, backend, "main")
    stats = run_backfill(base, _single_game_lcu(mh_game_custom, champion_summary), router)
    assert stats.sent == 1 and stats.results == {"pending": 1}
    i18n.set_language("tr")
    assert "1 onay bekliyor" in gui.format_backfill_summary(stats)


def test_first_setup_send_counts_statuses(config, mh_game_custom, champion_summary):
    from collector.backfill import send_first_setup

    backend = G41Backend({"main": []})
    backend.ingest_mode["main"] = "approved"  # admin hesabı: kendiliğinden onay
    base, router = router_for(config, backend, "main")
    result = scan_first_setup(base, _setup_lcu(mh_game_custom, champion_summary))
    stats = send_first_setup(base, router, result.candidates, "main")
    assert stats.results == {"approved": len(result.candidates)}


# --------------------------------------------------------------------------- #
# b) 403 kalıcı ret / 401 ve "üye değil" outbox'ta kalır
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("detail,kind", [
    (NOT_PARTICIPANT, errors.NOT_PARTICIPANT),
    (SUBMIT_BLOCKED, errors.SUBMIT_BANNED),
    (NOT_MEMBER, errors.NOT_GROUP_MEMBER),
    ("Bu hesap askıya alındı.", errors.ACCOUNT_SUSPENDED),
    ("Bu işlem grup yöneticisine özeldir.", errors.NOT_GROUP_ADMIN),
    (KEY_CLOSED, errors.KEY_CLOSED),
    (KEY_BAD, None),
    ("bilinmeyen bir şey", None),  # tanınmayan metin → güvenli taraf
])
def test_text_fallback_for_responses_without_code(detail, kind):
    """Kodsuz eski backend: metin yedeği (admin_contract §4.8 öncesi)."""
    assert errors.code_from_text(detail) == kind
    assert errors.rejection_code(httpx.Response(403, json={"detail": detail})) == kind


@pytest.mark.parametrize("code", sorted(errors.KNOWN_CODES))
def test_code_field_wins_over_the_text(code):
    """§4.8: istemci koda bakar; metin ne derse desin (yanıltıcı metin bile)."""
    response = httpx.Response(403, json={"detail": NOT_PARTICIPANT, "code": code})
    assert errors.rejection_code(response) == code


def test_unknown_code_is_the_safe_side_even_if_the_text_matches():
    response = httpx.Response(403, json={"detail": NOT_PARTICIPANT, "code": "yeni_bir_kod"})
    assert errors.rejection_code(response) is None
    assert errors.rejection_code(httpx.Response(403, text="<html>")) is None


@pytest.mark.parametrize("codes", [True, False], ids=["code", "text-fallback"])
@pytest.mark.parametrize("mode,needle", [
    ("not_participant", "site hesabına bağlı değil"),
    ("blocked", "maç göndermesi engellendi"),
])
def test_permanent_403_moves_the_record_to_rejected_with_reason(config, caplog, mode, needle,
                                                                 codes):
    backend = G41Backend({"main": []}, codes=codes)
    backend.ingest_mode["main"] = mode
    sender, outbox = account_sender(config, backend)
    i18n.set_language("tr")
    with caplog.at_level(logging.ERROR):
        assert sender.send_or_outbox(payload("701")) is SendOutcome.REJECTED
    assert needle in caplog.text
    assert not (outbox / "701.json").exists()
    rejected = outbox / "rejected" / "701.json"
    assert rejected.is_file()
    reason = (outbox / "rejected" / ("701" + REASON_SUFFIX)).read_text(encoding="utf-8")
    assert "403" in reason and backend.ingests == []
    before = len(backend.requests)
    sender.flush_outbox()
    assert len(backend.requests) == before  # rejected/ yeniden denenmez


def test_permanent_403_during_outbox_flush_moves_the_file(config):
    backend = G41Backend({"main": []})
    sender, outbox = account_sender(config, backend)
    outbox.mkdir(parents=True)
    (outbox / "702.json").write_text(json.dumps(payload("702")), encoding="utf-8")
    backend.ingest_mode["main"] = "not_participant"
    sender.flush_outbox()
    assert not (outbox / "702.json").exists()
    assert (outbox / "rejected" / "702.json").is_file()
    assert (outbox / "rejected" / ("702" + REASON_SUFFIX)).is_file()


@pytest.mark.parametrize("mode,codes", [
    ("not_member", True), ("not_member", False),  # kodlu / kodsuz (metin yedeği)
    ("unknown_code", True),  # bilinmeyen kod: metin "kendi maçın değil" dese de güvenli taraf
])
def test_not_member_or_unknown_403_and_401_keep_the_record_in_the_outbox(config, mode, codes):
    backend = G41Backend({"main": []}, codes=codes)
    backend.ingest_mode["main"] = mode
    sender, outbox = account_sender(config, backend)
    assert sender.send_or_outbox(payload("703")) is SendOutcome.AUTH
    assert (outbox / "703.json").is_file() and not (outbox / "rejected").exists()

    auth = AuthState(TOKEN)
    backend2 = G41Backend({"main": []})
    backend2.ingest_mode["main"] = "expired"
    sender2, outbox2 = account_sender(config, backend2, auth=auth)
    assert sender2.send_or_outbox(payload("704")) is SendOutcome.AUTH
    assert (outbox2 / "704.json").is_file() and auth.expired


def test_rejected_files_are_not_counted_as_pending(config):
    backend = G41Backend({"main": []})
    backend.ingest_mode["main"] = "blocked"
    sender, _ = account_sender(config, backend)
    sender.send_or_outbox(payload("705"))
    assert sender.outbox_pending_count() == 0


# --------------------------------------------------------------------------- #
# c) Anahtar modundan kalan outbox — hesap modunda gönderilir
# --------------------------------------------------------------------------- #


def _legacy(config, name, body, sub=None):
    directory = config.outbox_dir if sub is None else group_outbox_root(config) / sub
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


def test_legacy_outbox_is_routed_and_sent_unroutable_is_kept(config, caplog):
    backend = G41Backend({"main": FIRST_SIX, "g2": LAST_EIGHT})
    root_rec = _legacy(config, "801", payload("801", FIRST_SIX))  # kök → main tanır
    sub_rec = _legacy(config, "802", payload("802", LAST_EIGHT[2:]), sub="abc123")  # → g2
    lost = _legacy(config, "803", payload("803", ["Kimse#XX1", "Biri#XX2"]))  # kimse tanımıyor
    _legacy(config, "804", payload("804", FIRST_SIX), sub="abc123/rejected")  # rejected: dokunma
    assert legacy_outbox_count(config) == 3

    _, router = router_for(config, backend, "main", "g2")
    i18n.set_language("tr")
    with caplog.at_level(logging.INFO):
        router.flush_outbox()
    assert sorted((g, v, gid) for g, v, gid in backend.ingests) == [
        ("g2", "session", "802"), ("main", "session", "801")]
    assert not root_rec.exists() and not sub_rec.exists()
    assert lost.is_file()  # yönlendirilemeyen SİLİNMEZ
    assert legacy_outbox_count(config) == 1
    assert "1 kayıt hiçbir grubuna eşleştirilemedi" in caplog.text
    assert all("X-API-Key" not in r.headers for r in backend.requests)
    assert router.outbox_pending_count() == 1  # heartbeat'teki bekleyen sayısına dahil


def test_legacy_single_group_still_needs_the_roster_threshold(config):
    """Tek grupta da eşik: kaydın hangi anahtarlı gruba ait olduğu bilinmez."""
    backend = G41Backend({"main": FIRST_SIX[:2]})
    rec = _legacy(config, "811", payload("811", FIRST_SIX))
    _, router = router_for(config, backend, "main")
    router.flush_outbox()
    assert backend.ingests == [] and rec.is_file()


def test_legacy_retry_is_throttled_and_resumes_after_the_window(config):
    now = [1000.0]
    backend = G41Backend({"main": []})
    _legacy(config, "821", payload("821", FIRST_SIX))
    _, router = router_for(config, backend, "main", clock=lambda: now[0])
    router.flush_outbox()
    assert backend.player_fetches == 1 and backend.ingests == []
    router.flush_outbox()
    router.flush_outbox()
    assert backend.player_fetches == 1  # canlı döngünün her turunda roster çekilmez

    backend.rosters["main"] = FIRST_SIX  # oyuncular sonradan tanındı
    now[0] += LEGACY_RETRY_S + 1
    router.flush_outbox()
    assert [gid for _, _, gid in backend.ingests] == ["821"]
    assert legacy_outbox_count(config) == 0


def test_legacy_permanent_403_goes_to_its_own_rejected_dir(config):
    backend = G41Backend({"main": FIRST_SIX})
    backend.ingest_mode["main"] = "not_participant"
    rec = _legacy(config, "831", payload("831", FIRST_SIX), sub="abc123")
    _, router = router_for(config, backend, "main")
    router.flush_outbox()
    assert not rec.exists()
    assert (rec.parent / "rejected" / "831.json").is_file()


def test_legacy_records_wait_while_signed_out(config):
    auth = AuthState(TOKEN)
    auth.mark_expired()
    backend = G41Backend({"main": FIRST_SIX})
    rec = _legacy(config, "841", payload("841", FIRST_SIX))
    _, router = router_for(config, backend, "main", auth=auth)
    router.flush_outbox()
    assert backend.requests == [] and rec.is_file()
    auth.replace_token(TOKEN)  # yeniden giriş → zamanlayıcı ilerlemediği için hemen dener
    router.flush_outbox()
    assert [gid for _, _, gid in backend.ingests] == ["841"]


def test_key_mode_router_does_not_touch_legacy_routing(config):
    """Anahtar modu makinesi (GroupRouter, groups.json) eskisi gibi: kök kayıt ilk profilin."""
    from collector.groups import load_groups

    backend = G41Backend({"A": []}, keys={"test-key": "A"})
    rec = _legacy(config, "851", payload("851"))
    router = GroupRouter(config, load_groups(config), transport=backend.transport)
    router.flush_outbox()
    assert [(g, v) for g, v, _ in backend.ingests] == [("A", "key")] and not rec.exists()


# --------------------------------------------------------------------------- #
# d) Yeni grup kurulumu (anahtarla)
# --------------------------------------------------------------------------- #


def _candidates(config, mh_game_custom, champion_summary):
    return scan_first_setup(config, _setup_lcu(mh_game_custom, champion_summary)).candidates


def test_key_setup_sends_with_the_key_only_and_needs_no_account(
    config, mh_game_custom, champion_summary, caplog
):
    caplog.set_level(logging.DEBUG)
    backend = G41Backend({"yeni": []}, keys={NEW_KEY: "yeni"})
    keyless = dataclasses.replace(config, api_key="")  # .env'de anahtar yok, giriş yok
    assert not AccountStore().exists()
    assert check_setup_key(keyless, NEW_KEY, transport=backend.transport) == 0
    candidates = _candidates(keyless, mh_game_custom, champion_summary)
    stats = send_first_setup_with_key(keyless, NEW_KEY, candidates, transport=backend.transport)
    assert stats.sent == len(candidates) > 0 and stats.results == {"pending": len(candidates)}
    assert {(g, v) for g, v, _ in backend.ingests} == {("yeni", "key")}
    for request in backend.requests:
        assert request.headers["X-API-Key"] == NEW_KEY
        assert "Authorization" not in request.headers and "X-Group" not in request.headers
    assert not config.outbox_dir.exists()  # outbox KULLANILMAZ
    assert NEW_KEY not in caplog.text
    for path in config.outbox_dir.parent.rglob("*"):  # anahtar HİÇBİR dosyaya yazılmadı
        if path.is_file():
            assert NEW_KEY not in path.read_text(encoding="utf-8", errors="ignore")


@pytest.mark.parametrize("codes", [True, False], ids=["code", "text-fallback"])
@pytest.mark.parametrize("key_open,key,expected", [
    (False, NEW_KEY, "key.closed"),
    (True, "yanlis-anahtar", "key.invalid"),
])
def test_key_setup_rejection_is_clear_and_stops_at_once(
    config, mh_game_custom, champion_summary, key_open, key, expected, codes
):
    backend = G41Backend({"yeni": []}, keys={NEW_KEY: "yeni"}, key_open=key_open, codes=codes)
    with pytest.raises(KeySetupError) as exc:
        check_setup_key(config, key, transport=backend.transport)
    assert exc.value.key == expected
    i18n.set_language("tr")
    if expected == "key.closed":
        assert "anahtarı kapalı" in exc.value.message()

    backend.requests.clear()
    candidates = _candidates(config, mh_game_custom, champion_summary) * 3
    with pytest.raises(KeySetupError) as exc:
        send_first_setup_with_key(config, key, candidates, transport=backend.transport)
    assert exc.value.key == expected
    assert len(backend.requests) == 1  # ilk 401'de durur, sonsuz deneme yok
    assert not config.outbox_dir.exists()


def test_key_setup_scan_checks_the_key_before_touching_the_client(config, monkeypatch):
    from collector import commands

    monkeypatch.setattr(commands, "check_setup_key",
                        lambda cfg, key: (_ for _ in ()).throw(KeySetupError("key.closed")))
    monkeypatch.setattr(commands, "read_lockfile",
                        lambda lol_dir: pytest.fail("anahtar reddedildiyse LCU'ya gidilmez"))
    with pytest.raises(KeySetupError):
        run_key_setup_scan_command(config, NEW_KEY)


def test_key_setup_network_failure_is_counted_not_queued(config, mh_game_custom,
                                                          champion_summary):
    def down(request):
        raise httpx.ConnectError("yok")

    candidates = _candidates(config, mh_game_custom, champion_summary)
    stats = send_first_setup_with_key(config, NEW_KEY, candidates,
                                      transport=httpx.MockTransport(down))
    assert stats.sent == 0 and len(stats.errors) == len(candidates)
    assert stats.results == {"queued": len(candidates)}
    assert not config.outbox_dir.exists()


# --------------------------------------------------------------------------- #
# e) Bağlı olmayan Riot hesabı ön uyarısı
# --------------------------------------------------------------------------- #


def test_auth_me_links_are_kept_as_linked_puuids(tmp_path):
    info = account_mod.parse_me({"email": "a@b.test", "links": [
        {"puuid": "p-1", "riot_id": "Ali#TR1"}, {"puuid": "p-2", "riot_id": None}],
        "groups": [{"name": "main", "label": "Ana", "display_name": "Ali", "is_admin": True}]})
    assert info.puuids == ["p-1", "p-2"] and info.groups[0].is_admin
    store = AccountStore(tmp_path / "account.dat", protector=CliFakeProtector())
    session = AccountSession(token=TOKEN, email="a@b.test")
    account_mod.apply_info(session, info)
    store.save(session)
    loaded = store.load()
    assert loaded.puuids == ["p-1", "p-2"] and loaded.groups[0].is_admin
    i18n.set_language("tr")
    assert "yönetici" in account_mod.describe_groups(loaded.groups)[0]
    # çevrimdışı açılışta da önbellekten gelir
    context = account_mod.open_account(loaded, store, "http://backend.test", refresh=False)
    assert context.auth.linked_puuids == frozenset({"p-1", "p-2"})


def test_unlinked_summoner_is_warned_before_sending(config, caplog):
    auth = AuthState(TOKEN)
    auth.linked_puuids = frozenset({"p-1"})
    acc = account_config(config, auth)
    i18n.set_language("tr")
    lcu = FakeLcu(summoner={"puuid": "p-ikinci", "gameName": "Alt", "tagLine": "TR9"})
    with caplog.at_level(logging.WARNING):
        assert check_linked_summoner(acc, lcu) is False
    assert "Alt#TR9" in caplog.text and "BAĞLI DEĞİL" in caplog.text
    assert check_linked_summoner(acc, FakeLcu(summoner={"puuid": "p-1"})) is True
    # bilinmiyorsa uyarı yok: anahtar kurulumu, boş liste, puuid yok
    assert check_linked_summoner(config, lcu) is None
    assert check_linked_summoner(account_config(config), lcu) is None
    assert check_linked_summoner(acc, FakeLcu(summoner={})) is None


@pytest.mark.parametrize("body,key", [
    ({"detail": "Bu hesap askıya alındı.", "code": "account_suspended"}, "account.error.suspended"),
    ({"detail": "Bu hesap askıya alındı."}, "account.error.suspended"),  # kodsuz eski backend
    ({"detail": "x", "code": "gelecekte_bir_kod"}, "account.error.unexpected"),
])
def test_device_login_403_is_the_suspended_message(body, key):
    transport = httpx.MockTransport(lambda request: httpx.Response(403, json=body))
    with pytest.raises(account_mod.AccountError) as exc:
        account_mod.device_login("http://backend.test", "a@b.test", "pw", "pc",
                                 transport=transport)
    i18n.set_language("tr")
    assert exc.value.key == key
    if key == "account.error.suspended":
        assert "askıya alındı" in exc.value.message()


# --------------------------------------------------------------------------- #
# f) Pencere: eski anahtarlı kurulum girişe yönlendirilir; anahtarla kurulum hesapsız
# --------------------------------------------------------------------------- #


def _window(monkeypatch, config, store):
    import tkinter

    try:
        root = tkinter.Tk()
    except Exception:  # noqa: BLE001 — ekran/DISPLAY yok
        pytest.skip("ekran yok (headless)")
    root.withdraw()
    monkeypatch.setattr(gui, "load_config", lambda **kw: config)
    return gui.CollectorApp(root=root, update_checker=lambda *a, **k: None, account_store=store)


@pytest.mark.skipif(not gui.tkinter_available(), reason="tkinter kurulu değil")
def test_window_old_key_setup_goes_to_login_and_keeps_everything(config, monkeypatch, tmp_path):
    store = AccountStore(tmp_path / "account.dat", protector=CliFakeProtector())
    _legacy(config, "901", payload("901"))
    app = _window(monkeypatch, config, store)  # config.api_key = "test-key" (0.4.0 kurulumu)
    try:
        i18n.set_language("tr")
        app.reload_config()
        assert app.needs_login() and app.current_headline().key == "need_login"
        assert app.config.auth is None and app.groups is None
        assert app.require_config() is None  # anahtar modunda iş BAŞLAMAZ
        assert "0.5.0" in app.login_note and "1 bekleyen" in app.login_note
        assert (config.outbox_dir / "901.json").is_file()
        assert not config.groups_path.exists()  # groups.json yazılmadı
        assert "items" not in app.buttons and "positions" not in app.buttons
        assert gui.JOB_KEY_SETUP in app.buttons
    finally:
        app.shutdown()


@pytest.mark.skipif(not gui.tkinter_available(), reason="tkinter kurulu değil")
def test_window_key_setup_works_without_an_account(config, monkeypatch, tmp_path,
                                                   mh_game_custom, champion_summary):
    store = AccountStore(tmp_path / "account.dat", protector=CliFakeProtector())
    keyless = dataclasses.replace(config, api_key="")
    app = _window(monkeypatch, keyless, store)
    seen = {}

    def fake_scan(cfg, api_key):
        seen["scan_key"] = api_key
        return scan_first_setup(cfg, _setup_lcu(mh_game_custom, champion_summary))

    pickers = []
    monkeypatch.setattr(gui, "run_key_setup_scan_command", fake_scan)
    monkeypatch.setattr(app, "_ask_yes_no", lambda *a: True)
    monkeypatch.setattr(app, "_ask_text", lambda *a, **k: "  " + NEW_KEY + " ")
    monkeypatch.setattr(app, "_show_first_setup_picker",
                        lambda result, **kw: pickers.append((result, kw)))
    try:
        app.reload_config()
        assert not app.signed_in
        app.on_key_setup()
        deadline = time.time() + 5
        while not pickers and time.time() < deadline:
            app.pump()
            time.sleep(0.02)
        assert seen == {"scan_key": NEW_KEY}
        result, kw = pickers[0]
        assert kw["job"] == gui.JOB_KEY_SETUP and result.candidates
        i18n.set_language("tr")
        assert "gönderen bilinmiyor" in kw["heading"]
        assert NEW_KEY not in app.log_text.get("1.0", "end")
        assert not keyless.groups_path.exists() and not store.exists()  # anahtar saklanmadı
    finally:
        app.shutdown()
        for thread in threading.enumerate():
            if thread.name.startswith("collector-key_setup"):
                thread.join(timeout=2)


# --------------------------------------------------------------------------- #
# g) backfill-positions / items: admin olmayana anlaşılır 403
# --------------------------------------------------------------------------- #


def test_backfill_positions_stops_cleanly_on_403(config, caplog):
    from .test_backfill_positions import raw_match, write_archive

    write_archive(config, raw_match())
    write_archive(config, raw_match(game_id=raw_match()["gameId"] + 1))
    puts = []

    def handle(request):
        path = request.url.path
        if path == "/api/v1/matches":
            gid = raw_match()["gameId"]
            return httpx.Response(200, json=[
                {"id": 1, "source_game_id": str(gid), "participants": []},
                {"id": 2, "source_game_id": str(gid + 1), "participants": []}])
        if path == "/api/v1/players":
            return httpx.Response(200, json=[{"id": i, "puuid": f"p-{i}"} for i in range(1, 11)])
        puts.append(path)
        return httpx.Response(403, json={"detail": "Bu işlem grup yöneticisine özeldir.",
                                         "code": "not_group_admin"})

    acc = account_config(config)
    i18n.set_language("tr")
    with caplog.at_level(logging.ERROR):
        stats = run_position_backfill(acc, transport=httpx.MockTransport(handle))
    assert len(puts) == 1  # ilk 403'te durur
    assert len(stats.errors) == 1
    assert "yalnız grup yöneticisi" in caplog.text
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize("body,needle", [
    ({"detail": "x", "code": "not_group_admin"}, "yalnız grup yöneticisi"),
    ({"detail": "x", "code": "not_group_member"}, "üyesi değil"),
    ({"detail": "Bu grubun üyesi değilsiniz."}, "üyesi değil"),  # kodsuz eski backend
    ({"detail": "x", "code": "gelecekte_bir_kod"}, "yalnız grup yöneticisi"),
])
def test_permission_stop_uses_the_code(caplog, body, needle):
    i18n.set_language("tr")
    with caplog.at_level(logging.ERROR):
        assert permission_stop(httpx.Response(403, json=body)) is True
    assert needle in caplog.text
    assert permission_stop(httpx.Response(500, json={})) is False


# --------------------------------------------------------------------------- #
# h) i18n
# --------------------------------------------------------------------------- #

G41_KEYS = [
    "cli.need_login", "cli.need_login_key", "cli.setup_login_hint", "cli.account.legacy_outbox",
    "account.error.suspended", "account.group_admin_suffix", "account.unlinked_summoner",
    "send.status.pending", "send.status.approved", "send.status.rejected", "send.status.sent",
    "send.result", "send.result_duplicate", "send.match_with_status",
    "send.forbidden.not_participant", "send.forbidden.submit_banned", "key.closed",
    "key.invalid", "groups.legacy_sending", "groups.legacy_unroutable", "backfill.admin_only",
    "backfill.auth_required", "backfill.not_member", "gui.btn.key_setup", "gui.job.name.key_setup",
    "gui.status.key_setup", "gui.key_setup.title", "gui.key_setup.explain",
    "gui.key_setup.ask_key", "gui.key_setup.target", "gui.key_setup.confirm",
    "gui.key_setup.done", "gui.account.key_migration", "gui.account.legacy_outbox",
] + [f"gui.result.{key}" for key in gui.RESULT_ORDER]


@pytest.mark.parametrize("language", ["tr", "en"])
def test_g41_keys_exist_in_both_languages(language):
    table = i18n.MESSAGES[language]
    assert [key for key in G41_KEYS if not table.get(key)] == []


def test_removed_window_texts_are_gone_from_both_languages():
    """Kalkan düğmelerin metinleri iki dilden de silindi (eşlik bozulmadı)."""
    for language in ("tr", "en"):
        table = i18n.MESSAGES[language]
        for key in ("gui.btn.items", "gui.btn.positions", "gui.groups.btn.add",
                    "gui.account.key_hint", "cli.account.hint"):
            assert key not in table
