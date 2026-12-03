"""GÖREV 39 — collector'da hesapla giriş (docs/auth_contract.md §3, §4, §8).

Kapsam:
a) token dosyası: şifreli (düz metin değil), şifreleme yoksa YAZILMAZ, bozuk dosya = giriş yok
b) cihaz girişi / auth/me: hata eşlemesi (401, 429, ağ), şifre ve token log'a girmez
c) hesap modunda HER istek Bearer + X-Group, hiçbirinde X-API-Key yok
d) 401 → maç outbox'ta kalır, istek atılmaz; yeniden girişten sonra outbox kendiliğinden boşalır
e) 403 / 429 anlaşılır mesajla, kayıt kaybolmaz
f) anahtar modu davranışı birebir aynı; otomatik yönlendirme iki modda aynı sonuç
g) CLI `login` / `logout`, hesap modunda canlı/backfill; sihirbaz anahtar sormaz
h) pencere: panel seçimi (saf), giriş → hesap paneli, oturum düşünce giriş paneli

Ağ yok: backend `httpx.MockTransport`. DPAPI Windows'a özgüdür: şifreleme katmanı sahtelenir
(gerçek DPAPI testi yalnız Windows'ta koşar).
"""

from __future__ import annotations

import dataclasses
import json
import logging
import sys
import threading
import time
from datetime import datetime, timezone

import httpx
import pytest

from collector import account as account_mod
from collector import gui, i18n
from collector.account import (
    FILE_MAGIC,
    AccountError,
    AccountGroup,
    AccountSession,
    AccountStore,
    AuthState,
    ProtectorUnavailable,
    SessionExpired,
    UnavailableProtector,
    device_login,
    fetch_me,
    parse_me,
)
from collector.backfill import run_backfill
from collector.backfill_common import fetch_match_index, fetch_player_index, open_client
from collector.config import backend_headers, load_config
from collector.groups import (
    GroupRouter,
    account_outbox_dir,
    account_settings,
    legacy_outbox_count,
    load_groups,
    needs_router,
    orphan_outbox_counts,
    profile_config,
    save_groups,
)
from collector.live import LiveRunner
from collector.normalizer import normalize_eog
from collector.roster import fetch_players
from collector.sender import HEARTBEAT_PATH, INGEST_PATH, SendOutcome, Sender

from .fakes import FakeLcu
from .test_groups import FIRST_SIX, GAME_1, KEY_A, KEY_B, LAST_EIGHT, _single_game_lcu

TOKEN = "device-token-SECRET-abc123"
TOKEN_2 = "device-token-SECRET-new456"
PASSWORD = "Gizli-Sifre-789"
EMAIL = "ali@example.test"


# --------------------------------------------------------------------------- #
# Yardımcılar
# --------------------------------------------------------------------------- #


class FakeProtector:
    """Platformdan bağımsız, geri çevrilebilir sahte şifreleme (XOR + önek)."""

    PREFIX = b"FAKE-DPAPI:"

    def protect(self, data: bytes) -> bytes:
        return self.PREFIX + bytes(b ^ 0x5A for b in data)

    def unprotect(self, data: bytes) -> bytes:
        if not data.startswith(self.PREFIX):
            raise OSError("cannot decrypt")
        return bytes(b ^ 0x5A for b in data[len(self.PREFIX):])


def me_body(groups=None, email=EMAIL):
    return {
        "profile_id": 17,
        "email": email,
        "is_sysadmin": False,
        "links": [{"puuid": "p-1", "riot_id": "Ali#TR1"}],
        "groups": groups if groups is not None else [
            {"name": "main", "label": "Ana grup", "player_id": 3, "display_name": "Ali"},
            {"name": "g2", "label": "Cuma ekibi", "player_id": 9, "display_name": "Ali"},
        ],
    }


class AccountBackend:
    """Hem anahtar (X-API-Key) hem hesap (Bearer + X-Group) kimliğini tanıyan sahte backend.

    Grup kimliği: anahtar modunda anahtarın kendisi, hesap modunda `X-Group`. Her istek
    başlıklarıyla kaydedilir (X-API-Key sızıntısı testi bunlara bakar).
    """

    def __init__(self, rosters_by_group, *, keys=None, tokens=(TOKEN,), me=None):
        self.rosters = rosters_by_group
        self.keys = keys or {}  # api_key -> grup
        self.tokens = set(tokens)
        self.me = me or me_body()
        self.requests: list[httpx.Request] = []
        self.ingests: list[tuple[str, str]] = []
        self.beats: list[str] = []
        self.status_override: dict[str, int] = {}  # grup -> ingest durumu
        self.login_status = 200
        self.revoked: list[int] = []
        self.transport = httpx.MockTransport(self.handle)

    def group_of(self, request):
        key = request.headers.get("X-API-Key")
        if key is not None:
            return self.keys.get(key), "key"
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or auth[7:] not in self.tokens:
            return None, "bearer"
        return request.headers.get("X-Group"), "bearer"

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == account_mod.DEVICE_LOGIN_PATH:
            body = json.loads(request.content)
            if self.login_status != 200:
                return httpx.Response(self.login_status, headers={"Retry-After": "42"},
                                      json={"detail": "E-posta veya şifre hatalı"})
            if body.get("password") != PASSWORD:
                return httpx.Response(401, json={"detail": "E-posta veya şifre hatalı"})
            return httpx.Response(200, json={"token": sorted(self.tokens)[0],
                                              "expires_at": "2027-05-30T00:00:00Z"})
        auth = request.headers.get("Authorization", "")
        bearer_ok = auth.startswith("Bearer ") and auth[7:] in self.tokens
        if path == account_mod.ME_PATH:
            return httpx.Response(200, json=self.me) if bearer_ok else httpx.Response(401)
        if path == account_mod.SESSIONS_PATH:
            return httpx.Response(200, json=[{"id": 4, "kind": "device", "current": True}])
        if path.startswith(account_mod.SESSIONS_PATH + "/") and request.method == "DELETE":
            self.revoked.append(int(path.rsplit("/", 1)[1]))
            return httpx.Response(204)

        group, mode = self.group_of(request)
        if group is None:
            return httpx.Response(401, json={"detail": "unauthorized"})
        if group not in self.rosters:
            return httpx.Response(403, json={"detail": "not a member"})
        if path == "/api/v1/players":
            return httpx.Response(200, json=[{"id": i + 1, "riot_id": r, "puuid": f"pu-{r}"}
                                             for i, r in enumerate(self.rosters[group])])
        if path == "/api/v1/matches":
            return httpx.Response(200, json=[])
        if path == HEARTBEAT_PATH:
            self.beats.append(group)
            return httpx.Response(200, json={"ok": True})
        if path == INGEST_PATH:
            status = self.status_override.get(group)
            if status:
                return httpx.Response(status, headers={"Retry-After": "30"}, json={})
            self.ingests.append((group, json.loads(request.content)["source_game_id"]))
            return httpx.Response(201, json={"match_id": 1, "duplicate": False})
        if request.method == "PUT":
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404)

    def account_requests(self):
        return [r for r in self.requests if not r.url.path.startswith("/api/v1/auth/")]


def account_config(config, auth=None):
    return dataclasses.replace(config, auth=auth or AuthState(TOKEN))


def groups_of(*specs):
    return [AccountGroup(name=n, label=l, players=list(p)) for n, l, p in specs]


def payload(game_id="555"):
    return {"source": "lcu_eog", "source_game_id": game_id, "participants": []}


@pytest.fixture
def store(tmp_path):
    return AccountStore(tmp_path / "account.dat", protector=FakeProtector())


# --------------------------------------------------------------------------- #
# a) Token dosyası
# --------------------------------------------------------------------------- #


def test_token_file_is_encrypted_and_roundtrips(store):
    session = AccountSession(token=TOKEN, email=EMAIL, backend_url="http://backend.test",
                             selected="g2", groups=groups_of(("main", "Ana", ["Ali"])))
    store.save(session)
    raw = store.path.read_bytes()
    assert raw.startswith(FILE_MAGIC)
    assert TOKEN.encode() not in raw and EMAIL.encode() not in raw  # düz metin DEĞİL
    loaded = store.load()
    assert loaded.token == TOKEN and loaded.email == EMAIL and loaded.selected == "g2"
    assert [g.name for g in loaded.groups] == ["main"] and loaded.groups[0].players == ["Ali"]
    assert TOKEN not in repr(loaded)  # repr'de token yok


def test_without_secure_storage_nothing_is_written(tmp_path):
    store = AccountStore(tmp_path / "account.dat", protector=UnavailableProtector())
    with pytest.raises(ProtectorUnavailable):
        store.save(AccountSession(token=TOKEN, email=EMAIL))
    assert not store.path.exists()  # düz metne ASLA düşülmez


@pytest.mark.parametrize("content", [b"", b"{\"token\": \"x\"}", FILE_MAGIC + b"garbage"])
def test_unreadable_token_file_means_signed_out(tmp_path, content, caplog):
    path = tmp_path / "account.dat"
    path.write_bytes(content)
    assert AccountStore(path, protector=FakeProtector()).load() is None


def test_clear_removes_the_local_token(store):
    store.save(AccountSession(token=TOKEN, email=EMAIL))
    assert store.clear() is True
    assert not store.path.exists()
    assert store.clear() is False


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="DPAPI yalnız Windows'ta")
def test_real_dpapi_roundtrip_and_ciphertext(tmp_path):
    store = AccountStore(tmp_path / "account.dat")  # varsayılan = gerçek DPAPI
    store.save(AccountSession(token=TOKEN, email=EMAIL))
    raw = store.path.read_bytes()
    assert TOKEN.encode() not in raw and EMAIL.encode() not in raw
    assert store.load().token == TOKEN
    # Kap entropi olmadan / başka bir yolla açılamaz: bozulmuş kap = giriş yok
    store.path.write_bytes(raw[:-8] + b"\x00" * 8)
    assert store.load() is None


def test_default_protector_on_non_windows_refuses(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    protector = account_mod.default_protector()
    with pytest.raises(ProtectorUnavailable):
        protector.protect(b"x")


# --------------------------------------------------------------------------- #
# b) Cihaz girişi + auth/me
# --------------------------------------------------------------------------- #


def test_device_login_success_and_body(caplog):
    caplog.set_level(logging.DEBUG)
    backend = AccountBackend({})
    token, expires = device_login("http://backend.test", EMAIL, PASSWORD, "Ali-PC",
                                  transport=backend.transport)
    assert token == TOKEN and expires == "2027-05-30T00:00:00Z"
    body = json.loads(backend.requests[0].content)
    assert body == {"email": EMAIL, "password": PASSWORD, "label": "Ali-PC"}
    assert "X-API-Key" not in backend.requests[0].headers
    assert PASSWORD not in caplog.text and TOKEN not in caplog.text


@pytest.mark.parametrize(
    "status,key",
    [(401, "account.error.bad_credentials"), (422, "account.error.bad_credentials"),
     (403, "account.error.suspended"),  # GÖREV 41: `access` engeli (şifre doğru)
     (429, "account.error.rate_limited"), (404, "account.error.not_supported"),
     (500, "account.error.unexpected")],
)
def test_device_login_errors_are_mapped(status, key):
    backend = AccountBackend({})
    backend.login_status = status
    with pytest.raises(AccountError) as exc:
        device_login("http://backend.test", EMAIL, PASSWORD, "pc", transport=backend.transport)
    assert exc.value.key == key
    if status == 429:
        assert exc.value.params["seconds"] == 42
        assert "42" in exc.value.message()
    assert PASSWORD not in exc.value.message()


def test_device_login_wrong_password_and_network_error():
    backend = AccountBackend({})
    with pytest.raises(AccountError) as exc:
        device_login("http://backend.test", EMAIL, "yanlis", "pc", transport=backend.transport)
    assert exc.value.key == "account.error.bad_credentials"

    def down(request):
        raise httpx.ConnectError("yok")

    with pytest.raises(AccountError) as exc:
        device_login("http://backend.test", EMAIL, PASSWORD, "pc",
                     transport=httpx.MockTransport(down))
    assert exc.value.key == "account.error.unreachable"
    with pytest.raises(AccountError) as exc:
        device_login("http://backend.test", " ", "", "pc")
    assert exc.value.key == "account.error.missing_fields"


def test_fetch_me_parses_groups_and_401_is_session_expired():
    backend = AccountBackend({})
    info = fetch_me("http://backend.test", TOKEN, transport=backend.transport)
    assert info.email == EMAIL and [g.name for g in info.groups] == ["main", "g2"]
    assert backend.requests[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert "X-Group" not in backend.requests[0].headers  # auth/me X-Group istemez
    with pytest.raises(SessionExpired):
        fetch_me("http://backend.test", "iptal-edilmis", transport=backend.transport)


def test_parse_me_merges_duplicate_groups_and_skips_bad_names():
    info = parse_me(me_body(groups=[
        {"name": "main", "label": "Ana grup", "player_id": 3, "display_name": "Ali"},
        {"name": "main", "label": "Ana grup", "player_id": 4, "display_name": "Ali2"},
        {"name": "g3", "label": "", "player_id": None, "display_name": None},  # sysadmin
        {"name": "../etc", "label": "kötü", "player_id": 1, "display_name": "x"},
    ]))
    assert [(g.name, g.label, g.players) for g in info.groups] == [
        ("main", "Ana grup", ["Ali", "Ali2"]), ("g3", "g3", []),
    ]


def test_login_saves_session_with_groups_and_never_logs_secrets(store, caplog):
    caplog.set_level(logging.DEBUG)
    backend = AccountBackend({})
    session, info = account_mod.login("http://backend.test", EMAIL, PASSWORD, "Ali-PC",
                                      store=store, transport=backend.transport)
    assert info is not None and session.selected == "main"
    loaded = store.load()
    assert loaded.token == TOKEN and [g.label for g in loaded.groups] == ["Ana grup", "Cuma ekibi"]
    assert PASSWORD.encode() not in store.path.read_bytes()
    assert PASSWORD not in caplog.text and TOKEN not in caplog.text


def test_logout_revokes_server_session_and_deletes_file(store):
    backend = AccountBackend({})
    store.save(AccountSession(token=TOKEN, email=EMAIL, backend_url="http://backend.test"))
    assert account_mod.logout(store, transport=backend.transport) is True
    assert backend.revoked == [4]
    assert not store.path.exists()


def test_logout_deletes_local_file_even_if_server_is_down(store):
    def down(request):
        raise httpx.ConnectError("yok")

    store.save(AccountSession(token=TOKEN, email=EMAIL, backend_url="http://backend.test"))
    assert account_mod.logout(store, transport=httpx.MockTransport(down)) is True
    assert not store.path.exists()


# --------------------------------------------------------------------------- #
# c) Hesap modunda başlıklar
# --------------------------------------------------------------------------- #


def test_backend_headers_in_both_modes(config):
    assert backend_headers(config) == {"X-API-Key": "test-key"}  # anahtar modu: bugünkü
    acc = dataclasses.replace(account_config(config), group_name="g2")
    assert backend_headers(acc) == {"Authorization": f"Bearer {TOKEN}", "X-Group": "g2"}


def test_no_request_carries_x_api_key_in_account_mode(config, eog_custom):
    """ingest, heartbeat, GET players, GET matches, PUT positions/items — hepsi Bearer + X-Group."""
    names = [p.riot_id for p in normalize_eog(eog_custom, datetime.now(timezone.utc)).participants]
    backend = AccountBackend({"main": names, "g2": []})
    base = account_config(config)
    settings = account_settings(groups_of(("main", "Ana", ["Ali"]), ("g2", "Cuma", ["Ali"])))
    router = GroupRouter(base, settings, transport=backend.transport)

    runner = LiveRunner(base, FakeLcu(eog=eog_custom), router, sleep=lambda s: None)
    assert runner.on_end_of_game() is True
    router.send_heartbeat("test")
    main_cfg = profile_config(base, settings.get("main"))
    assert fetch_players(main_cfg, backend.transport)
    with open_client(main_cfg, backend.transport) as client:
        fetch_match_index(client)
        fetch_player_index(client)
        client.put("/api/v1/matches/1/positions", json={"positions": []})
        client.put("/api/v1/matches/1/items", json={"items": []})
    router.close()

    assert backend.ingests == [("main", str(eog_custom["gameId"]))]
    assert sorted(backend.beats) == ["g2", "main"]
    seen = {(r.method, r.url.path) for r in backend.requests}
    assert {("POST", INGEST_PATH), ("POST", HEARTBEAT_PATH), ("GET", "/api/v1/players"),
            ("GET", "/api/v1/matches"), ("PUT", "/api/v1/matches/1/positions"),
            ("PUT", "/api/v1/matches/1/items")} <= seen
    for request in backend.requests:
        assert "X-API-Key" not in request.headers
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert request.headers["X-Group"] in ("main", "g2")


def test_key_mode_requests_are_unchanged(config):
    backend = AccountBackend({"A": []}, keys={"test-key": "A"})
    sender = Sender(config, transport=backend.transport)
    assert sender.send_or_outbox(payload()) is SendOutcome.OK
    sender.send_heartbeat("t")
    for request in backend.requests:
        assert request.headers["X-API-Key"] == "test-key"
        assert "Authorization" not in request.headers and "X-Group" not in request.headers


# --------------------------------------------------------------------------- #
# d) 401: outbox korunur, girişten sonra kendiliğinden boşalır
# --------------------------------------------------------------------------- #


def _account_sender(config, backend, auth, group="main"):
    settings = account_settings(groups_of((group, group, [])))
    cfg = profile_config(account_config(config, auth), settings.get(group))
    return Sender(cfg, transport=backend.transport), cfg


def test_401_keeps_the_match_in_the_outbox_and_stops_sending(config, caplog):
    backend = AccountBackend({"main": []}, tokens=(TOKEN_2,))  # elimizdeki TOKEN iptal edilmiş
    auth = AuthState(TOKEN)
    expired_calls = []
    auth.add_listener(lambda: expired_calls.append(1))
    sender, cfg = _account_sender(config, backend, auth)

    assert sender.send_or_outbox(payload("901")) is SendOutcome.AUTH
    assert (cfg.outbox_dir / "901.json").is_file()  # outbox'ta, rejected/'da DEĞİL
    assert not (cfg.outbox_dir / "rejected").exists()
    assert auth.expired and expired_calls == [1]

    before = len(backend.requests)
    assert sender.send_or_outbox(payload("902")) is SendOutcome.AUTH
    sender.flush_outbox()
    assert sender.send_heartbeat("t") is False
    assert len(backend.requests) == before  # süresi dolmuşken ağ isteği YOK
    assert sorted(p.name for p in cfg.outbox_dir.glob("*.json")) == ["901.json", "902.json"]
    assert expired_calls == [1]  # dinleyici bir kez

    # yeniden giriş → aynı oturum nesnesi güncellenir → bir sonraki tur boşaltır
    auth.replace_token(TOKEN_2)
    sender.flush_outbox()
    assert sorted(gid for _, gid in backend.ingests) == ["901", "902"]
    assert list(cfg.outbox_dir.glob("*.json")) == []
    assert TOKEN not in caplog.text and TOKEN_2 not in caplog.text


def test_relogin_in_another_process_is_picked_up_from_the_file(config, store):
    """CLI: başka terminalde `collector login` → süresi dolmuş oturum dosyadan yenilenir."""
    backend = AccountBackend({"main": []}, tokens=(TOKEN_2,))
    now = [0.0]
    auth = AuthState(TOKEN, store=store, clock=lambda: now[0])
    sender, cfg = _account_sender(config, backend, auth)
    assert sender.send_or_outbox(payload("911")) is SendOutcome.AUTH

    store.save(AccountSession(token=TOKEN_2, email=EMAIL, backend_url="http://backend.test"))
    now[0] += account_mod.REFRESH_INTERVAL_S + 1
    sender.flush_outbox()
    assert backend.ingests == [("main", "911")]
    assert not auth.expired and auth.token == TOKEN_2


def test_live_loop_flushes_after_relogin_through_the_router(config, eog_custom):
    names = [p.riot_id for p in normalize_eog(eog_custom, datetime.now(timezone.utc)).participants]
    backend = AccountBackend({"main": names}, tokens=(TOKEN_2,))
    auth = AuthState(TOKEN)
    base = account_config(config, auth)
    router = GroupRouter(base, account_settings(groups_of(("main", "Ana", []))),
                         transport=backend.transport)
    runner = LiveRunner(base, FakeLcu(eog=eog_custom), router, sleep=lambda s: None)
    assert runner.on_end_of_game() is True  # gönderilemedi ama kaydedildi
    pending = account_outbox_dir(config, "main")
    assert [p.name for p in pending.glob("*.json")] == [f"{eog_custom['gameId']}.json"]
    assert backend.ingests == []

    auth.replace_token(TOKEN_2)
    router.flush_outbox()
    assert backend.ingests == [("main", str(eog_custom["gameId"]))]
    assert list(pending.glob("*.json")) == []


# --------------------------------------------------------------------------- #
# e) 403 / 429
# --------------------------------------------------------------------------- #


def test_403_keeps_record_and_does_not_hammer_the_group(config, caplog):
    backend = AccountBackend({"main": []})
    auth = AuthState(TOKEN)
    sender, cfg = _account_sender(config, backend, auth, group="g9")  # üye olmadığı grup
    with caplog.at_level(logging.ERROR):
        assert sender.send_or_outbox(payload("921")) is SendOutcome.AUTH
    assert (cfg.outbox_dir / "921.json").is_file()
    assert "g9" in caplog.text  # anlaşılır mesaj (grup adıyla)
    before = len(backend.requests)
    sender.flush_outbox()
    assert len(backend.requests) == before  # aynı oturumda yeniden denenmez
    assert not auth.expired  # 403 oturumu düşürmez

    backend.rosters["g9"] = []  # üyelik geldi; yeni girişte yeniden denenir
    auth.replace_token(TOKEN)
    sender.flush_outbox()
    assert backend.ingests == [("g9", "921")]


def test_429_in_account_mode_is_retried_with_a_message(config, caplog):
    backend = AccountBackend({"main": []})
    backend.status_override["main"] = 429
    sender, cfg = _account_sender(config, backend, AuthState(TOKEN))
    with caplog.at_level(logging.WARNING):
        assert sender.send_or_outbox(payload("931")) is SendOutcome.RETRY
    assert (cfg.outbox_dir / "931.json").is_file()
    assert "30" in caplog.text


def test_key_mode_401_still_goes_to_rejected(config):
    """Anahtar modunda davranış DEĞİŞMEZ (401 → rejected/)."""
    backend = AccountBackend({"A": []}, keys={})
    sender = Sender(config, transport=backend.transport)
    assert sender.send_or_outbox(payload("941")) is SendOutcome.REJECTED
    assert (config.outbox_dir / "rejected" / "941.json").is_file()


# --------------------------------------------------------------------------- #
# f) Yönlendirme iki modda aynı
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "roster_a,roster_b,select_second,expected_index",
    [
        (FIRST_SIX, FIRST_SIX[:2], False, 0),
        (FIRST_SIX[:2], LAST_EIGHT, False, 1),
        (FIRST_SIX, LAST_EIGHT, False, 0),
        (FIRST_SIX, LAST_EIGHT, True, 1),
        (FIRST_SIX[:5], LAST_EIGHT[:5], False, None),
    ],
)
def test_routing_gives_the_same_result_in_both_modes(
    config, mh_game_custom, champion_summary, roster_a, roster_b, select_second, expected_index
):
    # anahtar modu: .env anahtarı (A) + groups.json'da B
    key_settings = load_groups(config)
    b = key_settings.add("Grup B", KEY_B)
    if select_second:
        key_settings.select(b.id)
    save_groups(config, key_settings)
    key_backend = AccountBackend({"A": roster_a, "B": roster_b}, keys={KEY_A: "A", KEY_B: "B"})
    key_router = GroupRouter(config, load_groups(config), transport=key_backend.transport)
    run_backfill(config, _single_game_lcu(mh_game_custom, champion_summary), key_router)

    # hesap modu: aynı iki grup auth/me'den
    acc_config = dataclasses.replace(account_config(config),
                                     raw_archive_dir=config.raw_archive_dir.with_name("ra2"))
    acc_settings = account_settings(groups_of(("main", "Ana", []), ("g2", "B", [])),
                                    selected="g2" if select_second else None)
    acc_backend = AccountBackend({"main": roster_a, "g2": roster_b})
    acc_router = GroupRouter(acc_config, acc_settings, transport=acc_backend.transport)
    run_backfill(acc_config, _single_game_lcu(mh_game_custom, champion_summary), acc_router)

    key_targets = [g for g, _ in key_backend.ingests]
    acc_targets = [g for g, _ in acc_backend.ingests]
    if expected_index is None:
        assert key_targets == acc_targets == []
    else:
        assert key_targets == [["A", "B"][expected_index]]
        assert acc_targets == [["main", "g2"][expected_index]]
    assert all("X-API-Key" not in r.headers for r in acc_backend.requests)


def test_single_group_account_live_has_no_roster_filter_like_key_mode(config, eog_custom):
    """Tek grupta canlı EOG filtresizdir (anahtar modundaki tek profil davranışı)."""
    backend = AccountBackend({"main": []})
    base = account_config(config)
    router = GroupRouter(base, account_settings(groups_of(("main", "Ana", []))),
                         transport=backend.transport)
    assert needs_router(base, router.settings) is True
    runner = LiveRunner(base, FakeLcu(eog=eog_custom), router, sleep=lambda s: None)
    assert runner.on_end_of_game() is True
    assert backend.ingests == [("main", str(eog_custom["gameId"]))]


def test_account_outbox_is_separate_from_key_mode_records(config):
    settings = account_settings(groups_of(("main", "Ana", []), ("g2", "B", [])), selected="g2")
    assert settings.selected_id == "g2" and settings.account
    cfg = profile_config(account_config(config), settings.get("g2"))
    assert cfg.outbox_dir == config.outbox_dir / "account" / "g2" and cfg.group_name == "g2"
    assert not any(p.is_first for p in settings.profiles)

    # anahtar modundan kalanlar: sayılır (GÖREV 41: hesap modunda yönlendirilerek gönderilir,
    # bkz. test_g41_collector.py)
    config.outbox_dir.mkdir(parents=True)
    (config.outbox_dir / "1.json").write_text("{}", encoding="utf-8")
    (config.outbox_dir / "groups" / "abc").mkdir(parents=True)
    (config.outbox_dir / "groups" / "abc" / "2.json").write_text("{}", encoding="utf-8")
    assert legacy_outbox_count(config) == 2
    # hesabın artık görmediği grubun kaydı sahipsizdir (silinmez)
    old = account_outbox_dir(config, "eski")
    old.mkdir(parents=True)
    (old / "3.json").write_text("{}", encoding="utf-8")
    assert orphan_outbox_counts(config, settings) == {"eski": 1}
    # anahtar modu hesap klasörünü sahipsiz SAYMAZ (eski davranış aynı)
    assert orphan_outbox_counts(config, load_groups(config)) == {"abc": 1}


# --------------------------------------------------------------------------- #
# g) CLI + sihirbaz
# --------------------------------------------------------------------------- #


@pytest.fixture
def cli_env(monkeypatch, tmp_path):
    """Hesap kurulumu: .env'de anahtar YOK; ağ ve DPAPI sahte."""
    from collector import __main__ as cli

    monkeypatch.setenv("LOL_DIR", str(tmp_path))
    monkeypatch.setenv("BACKEND_URL", "http://backend.test")
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setenv("COLLECTOR_NO_WIZARD", "1")
    backend = AccountBackend({"main": FIRST_SIX, "g2": []})
    real_client = account_mod._client
    monkeypatch.setattr(account_mod, "_client",
                        lambda url, transport, timeout: real_client(url, backend.transport, timeout))
    monkeypatch.setattr(account_mod, "default_protector", FakeProtector)
    return cli, backend


def test_cli_login_and_logout(cli_env, monkeypatch, capsys, caplog):
    cli, backend = cli_env
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(cli, "stdin_is_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": EMAIL)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": PASSWORD)

    assert cli.main(["login", "--label", "Ali-PC"]) == 0
    out = capsys.readouterr().out
    assert EMAIL in out and "Ana grup" in out and "Cuma ekibi" in out
    assert PASSWORD not in out and TOKEN not in out
    assert PASSWORD not in caplog.text and TOKEN not in caplog.text
    assert json.loads(backend.requests[0].content)["label"] == "Ali-PC"
    assert AccountStore().load().token == TOKEN

    assert cli.main(["logout"]) == 0
    assert not AccountStore().exists() and backend.revoked == [4]
    assert cli.main(["logout"]) == 0
    assert "Zaten" in capsys.readouterr().out


def test_cli_login_wrong_password_saves_nothing(cli_env, monkeypatch, capsys):
    cli, _ = cli_env
    monkeypatch.setattr(cli, "stdin_is_interactive", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": EMAIL)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": "yanlis")
    assert cli.main(["login"]) == 1
    assert "hatalı" in capsys.readouterr().out
    assert not AccountStore().exists()


def test_cli_live_in_account_mode_uses_a_router_with_the_account_groups(cli_env, monkeypatch, capsys):
    cli, backend = cli_env
    AccountStore().save(AccountSession(token=TOKEN, email=EMAIL, backend_url="http://backend.test",
                                       selected="g2"))
    seen = []
    monkeypatch.setattr(cli, "run_live_command", lambda cfg, sender: seen.append((cfg, sender)))
    assert cli.main(["--console"]) == 0
    cfg, sender = seen[0]
    assert isinstance(sender, GroupRouter) and sender.settings.account
    assert sender.settings.ids() == ["main", "g2"] and sender.selected_id == "g2"
    assert cfg.auth is not None and cfg.api_key == ""
    out = capsys.readouterr().out
    assert EMAIL in out and "Ana grup" in out
    assert AccountStore().load().groups  # grup önbelleği yazıldı


def test_cli_account_mode_with_expired_session_still_collects(cli_env, monkeypatch, capsys):
    cli, backend = cli_env
    AccountStore().save(AccountSession(
        token="iptal", email=EMAIL, backend_url="http://backend.test",
        groups=groups_of(("main", "Ana grup", ["Ali"])),
    ))
    seen = []
    monkeypatch.setattr(cli, "run_live_command", lambda cfg, sender: seen.append((cfg, sender)))
    assert cli.main(["--console"]) == 0
    cfg, sender = seen[0]
    assert cfg.auth.expired and sender.settings.ids() == ["main"]  # önbellekteki gruplar
    assert "collector login" in capsys.readouterr().out


def test_cli_backfill_positions_targets_the_selected_account_group(cli_env, monkeypatch):
    cli, _ = cli_env
    AccountStore().save(AccountSession(token=TOKEN, email=EMAIL, backend_url="http://backend.test",
                                       selected="g2"))
    seen = []
    stub = type("S", (), {"errors": []})()
    monkeypatch.setattr(cli, "run_position_backfill",
                        lambda cfg, *, dry_run: seen.append(backend_headers(cfg)) or stub)
    assert cli.main(["backfill-positions", "--dry-run"]) == 0
    assert seen == [{"Authorization": f"Bearer {TOKEN}", "X-Group": "g2"}]


def test_cli_without_sign_in_or_key_asks_to_log_in(cli_env, monkeypatch, tmp_path):
    """Hesap sihirbazının yazdığı (anahtarsız) .env + çıkış yapılmış → girişe yönlendir."""
    cli, _ = cli_env
    from collector.config import app_dir

    (app_dir() / ".env").write_text(f"LOL_DIR={tmp_path}\nBACKEND_URL=http://backend.test\n",
                                    encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        cli.main(["--console"])
    assert "collector login" in str(exc.value)


def test_cli_old_key_setup_is_redirected_to_login(monkeypatch, tmp_path):
    """GÖREV 41: kayıtlı giriş yok + `.env`'de eski anahtar (0.4.0) → anahtar modunda SESSİZCE
    çalışılmaz, girişe yönlendirilir; `.env` ve bekleyen kayıtlar yerinde kalır."""
    from collector import __main__ as cli
    from collector.config import app_dir

    env = app_dir() / ".env"
    env.write_text(f"LOL_DIR={tmp_path}\nBACKEND_URL=http://backend.test\nAPI_KEY=eski\n",
                   encoding="utf-8")
    outbox = app_dir() / "outbox"
    outbox.mkdir()
    (outbox / "1.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("COLLECTOR_NO_WIZARD", "1")
    monkeypatch.setattr(cli, "run_live_command",
                        lambda *a, **k: pytest.fail("anahtar modunda canlı mod açılmamalı"))
    with pytest.raises(SystemExit) as exc:
        cli.main(["--console"])
    text = str(exc.value)
    assert "collector login" in text and "0.5.0" in text and "1" in text
    assert "API_KEY=eski" in env.read_text(encoding="utf-8")  # .env bozulmadı
    assert (outbox / "1.json").is_file()  # kayıt silinmedi


def test_wizard_without_api_key_question_keeps_an_existing_key(tmp_path, monkeypatch):
    from collector import wizard as wiz

    monkeypatch.setattr(wiz, "detect_lol_dir", lambda: (tmp_path, "kayıt defteri"))
    target = tmp_path / ".env"
    answers = iter(["", "", "Ali-PC"])
    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return next(answers)

    wiz.run_wizard(target, input_fn=ask, print_fn=lambda t: None,
                   check=lambda u, k: pytest.fail("anahtar doğrulaması yapılmamalı"),
                   ask_api_key=False)
    text = target.read_text(encoding="utf-8")
    assert "API_KEY" not in text
    assert not any("API" in p for p in prompts)
    assert load_config(target, require_api_key=False).api_key == ""
    with pytest.raises(SystemExit):
        load_config(target)

    # eski anahtar varsa korunur (anahtar moduna dönüş bozulmaz)
    target.write_text(text + "API_KEY=eski-anahtar\n", encoding="utf-8")
    answers = iter(["", "", "Ali-PC"])
    wiz.run_wizard(target, input_fn=ask, print_fn=lambda t: None, ask_api_key=False)
    assert load_config(target).api_key == "eski-anahtar"


# --------------------------------------------------------------------------- #
# h) Pencere
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "signed_in,expired,expected",
    [
        (False, False, "need_login"),  # GÖREV 41: eski anahtar olsa da yalnız giriş
        (True, False, "idle"),
        (True, True, "expired"),  # oturum düştü: belirgin "yeniden giriş yap" durumu
    ],
)
def test_home_headline_follows_the_account_state(signed_in, expired, expected):
    from collector import gui_model

    head = gui_model.headline("idle", configured=True, signed_in=signed_in, expired=expired,
                              has_groups=True)
    assert head.key == expected
    assert head.settings_action is (expected != "idle")


def test_group_list_shows_player_names_and_admin_mark():
    from collector import gui_model

    session = AccountSession(token=TOKEN, email=EMAIL, groups=groups_of(
        ("main", "Ana grup", ["Ali", "Ali2"]), ("g3", "Pazar", [])))
    session.groups[0].is_admin = True
    i18n.set_language("tr")
    items = gui_model.group_items(account_settings(session.groups, "g3"), session)
    assert [(i.label, i.selected) for i in items] == [("Ana grup", False), ("Pazar", True)]
    assert items[0].subtitle == "Ali, Ali2 · yönetici"
    assert "oyuncun yok" in items[1].subtitle
    assert gui_model.account_name(session) == "Ali"  # seçili grupta oyuncu yok → ilk ad
    assert TOKEN not in repr(items) and EMAIL not in repr(items)


@pytest.mark.skipif(not gui.tkinter_available(), reason="tkinter kurulu değil")
def test_window_login_flow_and_expiry(config, monkeypatch, store, tmp_path):
    from collector import gui_model as model

    from .test_gui import _withdrawn_root

    root = _withdrawn_root()
    if root is None:
        pytest.skip("ekran yok (headless)")
    backend = AccountBackend({"main": [], "g2": []})
    config.lol_dir.mkdir()
    keyless = dataclasses.replace(config, api_key="")
    monkeypatch.setattr(gui, "load_config", lambda **kw: keyless)
    app = gui.CollectorApp(root=root, update_checker=lambda *a, **k: None,
                           account_store=store, account_transport=backend.transport)
    try:
        app.reload_config()
        assert app.needs_login() and app.current_headline().key == "need_login"
        assert app.require_config() is None  # giriş yokken iş başlamaz

        assert app.open_setup() and app.page == model.PAGE_SETUP
        form = app.setup_view
        form.set_value(model.FIELD_LOL_DIR, str(config.lol_dir))
        form.set_value(model.FIELD_EMAIL, EMAIL)
        form.set_value(model.FIELD_PASSWORD, PASSWORD)
        app.on_setup_save()
        assert form.values()[model.FIELD_PASSWORD] == ""  # şifre alanı HEMEN temizlenir
        deadline = time.time() + 5
        while not app.signed_in and time.time() < deadline:
            app.pump()
            time.sleep(0.02)
        assert app.signed_in and app.page == model.PAGE_HOME  # kurulum → ana sayfa
        assert app.config.auth is app.auth and app.groups.account
        items = model.group_items(app.groups, app.session)
        assert [item.id for item in items] == ["main", "g2"]  # iki hesap grubu
        assert not hasattr(app, "group_buttons")  # GÖREV 41: ekle/adlandır/sil kalktı
        assert store.load().token == TOKEN

        app.on_select_group("g2")
        assert store.load().selected == "g2"  # seçim şifreli kayıtta kalıcı

        app.auth.mark_expired()  # 401 → ana sayfada "yeniden giriş yap"
        app.pump()
        assert app.current_headline().key == "expired"
        assert app.status_action_enabled()
        app.on_settings_from_status()
        assert app.page == model.PAGE_SETUP and app.needs_login()
        assert form.values()[model.FIELD_EMAIL] == EMAIL  # e-posta dolu gelir
        log_text = app.log_text.get("1.0", "end")
        assert PASSWORD not in log_text and TOKEN not in log_text
    finally:
        app.shutdown()
        for thread in threading.enumerate():
            if thread.name in ("collector-login", "collector-account"):
                thread.join(timeout=2)
