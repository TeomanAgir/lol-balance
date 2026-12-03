"""UI CHANGES madde 7 — yenilenen pencere: saf görünüm mantığı (`gui_model`, ekransız) +
gerçek pencere akışları (ekran yoksa atlanır).

Kapsam: dil varsayılanı/geçişi/kalıcılığı · kurulum formu doğrulama/kaydetme · ilk açılış →
kurulum sayfası → ana sayfa · Ayarlar aç/kapa ve iş koşarken kilit · oturum düşünce yeniden
giriş · durum çipleri · maç kartları · grup listesi · bağlantı satırları.
"""

from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from collector import gui, history, i18n
from collector import gui_model as model
from collector.account import AccountGroup, AccountSession, AccountStore
from collector.config import Config, _load_env_file
from collector.groups import account_settings
from collector.history import HistoryEntry

from .test_account import EMAIL, PASSWORD, TOKEN, AccountBackend, FakeProtector


# --------------------------------------------------------------------------- #
# 1. Dil
# --------------------------------------------------------------------------- #


def test_default_language_is_turkish_without_settings(tmp_path, monkeypatch):
    """Ayar yoksa varsayılan TR; sistem diline bakılmaz, soru sorulmaz."""
    assert i18n.get_language() == "tr"
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("soru sorulmamalı"))
    i18n.set_language("en")
    assert i18n.resolve_language(tmp_path / "yok.env") == "tr"


def test_display_upper_is_turkish_aware():
    assert model.display_upper("canlı başlat", "tr") == "CANLI BAŞLAT"
    assert model.display_upper("İlk kurulum taraması", "tr") == "İLK KURULUM TARAMASI"
    assert model.display_upper("live mode", "en") == "LIVE MODE"


# --------------------------------------------------------------------------- #
# 2. Sayfa yönlendirmesi + durum başlığı
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("configured,signed_in,expected", [
    (False, False, model.PAGE_SETUP),
    (True, False, model.PAGE_SETUP),
    (False, True, model.PAGE_SETUP),
    (True, True, model.PAGE_HOME),
])
def test_initial_page(configured, signed_in, expected):
    assert model.initial_page(configured=configured, signed_in=signed_in) == expected


def test_setup_mode():
    assert model.setup_mode_for(configured=False, busy=False) == model.SETUP_FIRST
    assert model.setup_mode_for(configured=True, busy=False) == model.SETUP_SETTINGS
    assert model.setup_mode_for(configured=True, busy=True) == model.SETUP_RELOGIN


def test_headline_priorities():
    def key(**kw):
        base = dict(configured=True, signed_in=True, expired=False, has_groups=True)
        base.update(kw)
        return model.headline("live", **base).key

    assert key(configured=False) == "need_setup"
    assert key(signed_in=False) == "need_login"
    assert key(expired=True) == "expired"
    assert key(has_groups=False) == "no_groups"
    assert key() == "live"


# --------------------------------------------------------------------------- #
# 3. Kartlar ve çipler
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("status,text,tone", [
    ("pending", "ONAY BEKLİYOR", model.TONE_BRASS),
    ("approved", "ONAYLANDI", model.TONE_GREEN),
    ("rejected", "REDDEDİLDİ", model.TONE_RED),
    ("refused", "REDDEDİLDİ", model.TONE_RED),
    ("failed", "GÖNDERİLEMEDİ", model.TONE_RED),
    ("sent", "GÖNDERİLDİ", model.TONE_MUTED),
])
def test_status_chips(status, text, tone):
    i18n.set_language("tr")
    assert model.chip_for(status) == (text, tone)


def test_status_chips_in_english():
    i18n.set_language("en")
    assert model.chip_for("pending") == ("AWAITING APPROVAL", model.TONE_BRASS)
    assert model.chip_for("failed")[0] == "NOT SENT"


def _local_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_when_text_today_yesterday_month_year():
    i18n.set_language("tr")
    today = date(2026, 12, 4)
    local = datetime(2026, 12, 4, 22, 58).astimezone()
    assert model.when_text(_local_iso(local), today) == "22:58"
    assert model.when_text(_local_iso(local - timedelta(days=1)), today) == "dün"
    assert model.when_text(_local_iso(datetime(2026, 11, 29, 12, 0).astimezone()), today) \
        == "29 Kas"
    assert model.when_text(_local_iso(datetime(2025, 8, 3, 12, 0).astimezone()), today) \
        == "3 Ağu 2025"
    assert model.when_text("bozuk", today) == "?"


def test_card_view_matches_the_mockup():
    i18n.set_language("tr")
    local = datetime(2026, 12, 4, 22, 58).astimezone()
    view = model.card_view(HistoryEntry("1", _local_iso(local), 2052, "main", "Panthers Arena",
                                        "win", "pending"), date(2026, 12, 4))
    assert view.result == "GALİBİYET" and view.result_tone == model.TONE_BLUE
    assert view.meta == "34:12 · 22:58"
    assert view.title == "Özel maç · Sihirdar Vadisi" and view.group == "Panthers Arena"
    assert view.chip == "ONAY BEKLİYOR"
    loss = model.card_view(HistoryEntry("2", "2026-12-01T10:00:00Z", 60, "m", "", "loss",
                                        "approved"), date(2026, 12, 4))
    assert loss.result == "MAĞLUBİYET" and loss.result_tone == model.TONE_RED
    assert loss.group == "m"
    unknown = model.card_view(HistoryEntry("3", "2026-12-01T10:00:00Z", 60, "m", "M", None,
                                           "sent"))
    assert unknown.result == "SONUÇ YOK" and unknown.result_tone == model.TONE_MUTED


# --------------------------------------------------------------------------- #
# 4. Grup listesi + bağlantı satırları
# --------------------------------------------------------------------------- #


def test_group_selection_marks_exactly_one():
    groups = [AccountGroup("main", "Panthers", ["Shade"], is_admin=True),
              AccountGroup("g2", "24+ Yaş", ["Shade"])]
    session = AccountSession(token="t", email="s@example.test", selected="g2", groups=groups)
    settings = account_settings(groups, "g2")
    i18n.set_language("tr")
    items = model.group_items(settings, session)
    assert [i.selected for i in items] == [False, True]
    assert items[0].subtitle == "Shade · yönetici" and items[1].subtitle == "Shade"
    settings.select("main")
    assert [i.selected for i in model.group_items(settings, session)] == [True, False]
    assert model.group_items(None) == []


def test_account_name_and_initial():
    session = AccountSession(token="t", email="shade@example.test")
    assert model.account_name(session) == "shade"
    assert model.account_name(None) == ""
    assert model.account_initial("şeyma") == "Ş" and model.account_initial("") == "?"


def test_connection_rows():
    i18n.set_language("tr")
    rows = model.connection_rows(client_open=True, server=model.SERVER_OK, expired=False,
                                 pending=0, version="0.5.0", update_version=None,
                                 update_checked=True)
    assert [(r.label, r.value) for r in rows] == [
        ("LoL client", "açık"), ("Sunucu", "ulaşılıyor"),
        ("Gönderilmeyi bekleyen", "0 maç"), ("Sürüm", "0.5.0 · güncel")]
    rows = model.connection_rows(client_open=False, server=model.SERVER_DOWN, expired=True,
                                 pending=3, version="0.5.0", update_version="0.6.0",
                                 update_checked=True)
    assert rows[0].value == "kapalı" and rows[1].value == "giriş gerekli"
    assert rows[2].tone == model.TONE_BRASS
    assert rows[3].link and "0.6.0" in rows[3].value and "indir" in rows[3].value
    unknown = model.connection_rows(client_open=None, server=model.SERVER_UNKNOWN,
                                    expired=False, pending=0, version="0.5.0",
                                    update_version=None, update_checked=False)
    assert unknown[0].value == "—" and unknown[1].value == "—" and unknown[3].value == "0.5.0"


def test_client_running_uses_the_lockfile(tmp_path):
    assert model.client_running(None) is None
    assert model.client_running(tmp_path) is False
    (tmp_path / "lockfile").write_text("x", encoding="utf-8")
    assert model.client_running(tmp_path) is True


# --------------------------------------------------------------------------- #
# 5. Kurulum formu doğrulaması (alan altında hata; popup yok)
# --------------------------------------------------------------------------- #


def _lol(tmp_path: Path) -> Path:
    lol = tmp_path / "lol"
    lol.mkdir(exist_ok=True)
    (lol / "lockfile").write_text("", encoding="utf-8")
    return lol


def test_form_requires_account_fields_only_when_signing_in(tmp_path):
    i18n.set_language("tr")
    lol = _lol(tmp_path)
    values = {model.FIELD_LOL_DIR: str(lol), model.FIELD_CLIENT_ID: "", model.FIELD_BACKEND: "",
              model.FIELD_EMAIL: "", model.FIELD_PASSWORD: ""}
    result = model.validate_setup_form(values, need_login=True)
    assert set(result.errors) == {model.FIELD_EMAIL, model.FIELD_PASSWORD}
    assert result.errors[model.FIELD_EMAIL] == "E-postanı gir."
    assert model.validate_setup_form(values, need_login=False).ok
    values[model.FIELD_EMAIL] = "eposta-degil"
    values[model.FIELD_PASSWORD] = "x"
    assert set(model.validate_setup_form(values, need_login=True).errors) == {model.FIELD_EMAIL}
    values[model.FIELD_EMAIL] = " ali@example.test "
    ok = model.validate_setup_form(values, need_login=True)
    assert ok.ok and ok.cleaned[model.FIELD_EMAIL] == "ali@example.test"
    assert ok.cleaned[model.FIELD_BACKEND] == "https://lol.teomanagir.com"
    assert ok.cleaned[model.FIELD_CLIENT_ID]  # boş → bilgisayar adı


def test_form_lol_dir_errors_and_warning(tmp_path):
    i18n.set_language("tr")
    missing = model.validate_setup_form({model.FIELD_LOL_DIR: str(tmp_path / "yok")},
                                        need_login=False)
    assert "Böyle bir klasör yok" in missing.errors[model.FIELD_LOL_DIR]
    empty = model.validate_setup_form({model.FIELD_LOL_DIR: ""}, need_login=False)
    assert model.FIELD_LOL_DIR in empty.errors
    plain = tmp_path / "bos"
    plain.mkdir()
    warned = model.validate_setup_form({model.FIELD_LOL_DIR: str(plain)}, need_login=False)
    assert warned.ok and model.FIELD_LOL_DIR in warned.warnings


def test_form_refuses_a_server_change_while_signed_in(tmp_path):
    lol = _lol(tmp_path)
    values = {model.FIELD_LOL_DIR: str(lol), model.FIELD_BACKEND: "https://baska.test"}
    result = model.validate_setup_form(values, need_login=False,
                                       signed_in_backend="https://lol.teomanagir.com")
    assert set(result.errors) == {model.FIELD_BACKEND}
    values[model.FIELD_BACKEND] = "lol.teomanagir.com/"
    assert model.validate_setup_form(values, need_login=False,
                                     signed_in_backend="https://lol.teomanagir.com").ok


# --------------------------------------------------------------------------- #
# 6. Gerçek pencere (ekran yoksa atlanır)
# --------------------------------------------------------------------------- #


def _window(monkeypatch, tmp_path, *, backend=None, detector=None):
    from .test_gui import _withdrawn_root

    root = _withdrawn_root()
    if root is None:
        pytest.skip("ekran yok (headless)")
    for key in ("LOL_DIR", "BACKEND_URL", "API_KEY", "CLIENT_ID", "LANGUAGE"):
        monkeypatch.delenv(key, raising=False)
    store = AccountStore(tmp_path / "account.dat", protector=FakeProtector())
    backend = backend or AccountBackend({"main": [], "g2": []})
    app = gui.CollectorApp(
        root=root, update_checker=lambda *a, **k: None, account_store=store,
        account_transport=backend.transport,
        lol_dir_detector=detector or (lambda: (None, None)),
    )
    return app, store, backend


def _drain(app, until, timeout=5.0):
    deadline = time.time() + timeout
    while not until() and time.time() < deadline:
        app.pump()
        time.sleep(0.02)
    app.pump()


def _close(app):
    import threading

    app.shutdown()
    for thread in threading.enumerate():
        if thread.name.startswith("collector-"):
            thread.join(timeout=2)


needs_tk = pytest.mark.skipif(not gui.tkinter_available(), reason="tkinter kurulu değil")


@needs_tk
def test_first_open_goes_setup_then_home(monkeypatch, tmp_path, _isolated_app_dir):
    """Ayar ve giriş yok → kurulum sayfası (Vazgeç yok, işler kilitli) → KAYDET VE GİRİŞ YAP →
    `.env` yazılır (dil dahil) → arka planda giriş → ANA SAYFA."""
    lol = _lol(tmp_path)
    app, store, _ = _window(monkeypatch, tmp_path)
    try:
        app.bootstrap()
        assert app.page == model.PAGE_SETUP and app.setup_mode == model.SETUP_FIRST
        assert not app.setup_view.cancel.winfo_manager()  # ilk açılışta Vazgeç yok
        assert app.buttons[gui.JOB_LIVE]["state"] == "disabled"
        assert app.buttons[gui.JOB_SETTINGS]["state"] == "disabled"
        assert model.FIELD_LOL_DIR in app.form_warnings  # klasör bulunamadı uyarısı
        app.on_tab(model.PAGE_LOG)
        assert app.page == model.PAGE_SETUP  # sekmeler kurulumda kapalı

        form = app.setup_view
        app.on_setup_save()  # boş form: hatalar alanların altında
        assert set(app.form_errors) >= {model.FIELD_LOL_DIR, model.FIELD_EMAIL,
                                        model.FIELD_PASSWORD}
        assert form.errors[model.FIELD_EMAIL]["text"] == "E-postanı gir."
        assert not (_isolated_app_dir / ".env").exists()

        form.set_value(model.FIELD_LOL_DIR, str(lol))
        form.set_value(model.FIELD_CLIENT_ID, "masaustu")
        form.set_value(model.FIELD_EMAIL, EMAIL)
        form.set_value(model.FIELD_PASSWORD, PASSWORD)
        app.on_setup_save()
        assert form.values()[model.FIELD_PASSWORD] == ""
        env = _load_env_file(_isolated_app_dir / ".env")
        assert env["LOL_DIR"] == str(lol) and env["CLIENT_ID"] == "masaustu"
        assert env["LANGUAGE"] == "tr" and "API_KEY" not in env
        assert PASSWORD not in (_isolated_app_dir / ".env").read_text(encoding="utf-8")
        _drain(app, lambda: app.signed_in)
        assert app.page == model.PAGE_HOME and app.state.active in (None, "sync")
        assert store.load().token == TOKEN and store.load().label == "masaustu"
        assert app.buttons[gui.JOB_SETTINGS]["state"] == "normal"
        assert PASSWORD not in app.log_text.get("1.0", "end")
    finally:
        _close(app)


@needs_tk
def test_wrong_password_is_shown_on_the_page(monkeypatch, tmp_path):
    lol = _lol(tmp_path)
    app, store, _ = _window(monkeypatch, tmp_path, detector=lambda: (lol, "x"))
    try:
        app.bootstrap()
        assert app.setup_view.values()[model.FIELD_LOL_DIR] == str(lol)  # otomatik bulundu
        assert model.FIELD_LOL_DIR not in app.form_warnings
        app.setup_view.set_value(model.FIELD_EMAIL, EMAIL)
        app.setup_view.set_value(model.FIELD_PASSWORD, "yanlis")
        app.on_setup_save()
        _drain(app, lambda: not app.login_busy)
        i18n.set_language("tr")
        assert app.page == model.PAGE_SETUP and "hatalı" in app.form_message
        assert app.setup_view.form_error["text"] == app.form_message
        assert not store.exists()
    finally:
        _close(app)


def _signed_in_app(monkeypatch, tmp_path, config: Config):
    """Kayıtlı giriş + ayarlı kurulum (auth/me çevrimdışı değil: sahte backend)."""
    app, store, backend = _window(monkeypatch, tmp_path)
    monkeypatch.setattr(gui, "load_config", lambda **kw: config)
    monkeypatch.setattr(gui, "is_configured", lambda: True)
    store.save(AccountSession(token=TOKEN, email=EMAIL, backend_url=config.backend_url,
                              groups=[AccountGroup("main", "Ana grup", ["Ali"]),
                                      AccountGroup("g2", "Cuma", ["Ali"])]))
    app.bootstrap()
    _drain(app, lambda: app.server == model.SERVER_OK)
    return app, store, backend


@needs_tk
def test_settings_open_close_and_lock(monkeypatch, tmp_path, config):
    config.lol_dir.mkdir()
    app, store, _ = _signed_in_app(monkeypatch, tmp_path, config)
    try:
        assert app.page == model.PAGE_HOME and app.signed_in
        assert app.settings_enabled()
        app.on_settings()
        assert app.page == model.PAGE_SETUP and app.setup_mode == model.SETUP_SETTINGS
        assert app.state.active == gui.JOB_SETTINGS
        assert app.buttons[gui.JOB_BACKFILL]["state"] == "disabled"
        assert not app.needs_login()  # giriş varken şifre istenmez
        assert not app.setup_view.login_fields.winfo_manager()
        assert "Ali" in app.setup_view.signed_in_label["text"]
        assert app.setup_view.cancel.winfo_manager()
        app.setup_view.set_value(model.FIELD_CLIENT_ID, "degisti")
        app.on_setup_cancel()  # Vazgeç: değişiklik yazılmaz
        assert app.page == model.PAGE_HOME and app.state.active is None
        assert not Path(gui.app_dir() / ".env").exists()

        app.on_settings()
        app.setup_view.set_value(model.FIELD_CLIENT_ID, "yeni-ad")
        app.on_setup_save()  # Kaydet: yazar, ana sayfaya döner
        assert app.page == model.PAGE_HOME and app.state.active is None
        assert _load_env_file(gui.app_dir() / ".env")["CLIENT_ID"] == "yeni-ad"

        app.state.start(gui.JOB_LIVE)  # iş koşarken Ayarlar kilitli
        app.render()
        assert not app.settings_enabled()
        assert app.buttons[gui.JOB_SETTINGS]["state"] == "disabled"
        app.on_settings()
        assert app.page == model.PAGE_HOME
        assert not app.status_action_enabled()  # oturum geçerli: başlık düğmesi de kapalı
        app.state.finish()
    finally:
        _close(app)


@needs_tk
def test_expired_session_relogin_while_live_keeps_the_job(monkeypatch, tmp_path, config):
    config.lol_dir.mkdir()
    app, store, _ = _signed_in_app(monkeypatch, tmp_path, config)
    try:
        auth = app.auth
        app.state.start(gui.JOB_LIVE)
        auth.mark_expired()
        app.pump()
        head = app.current_headline()
        assert head.key == "expired" and head.settings_action
        assert app.status_action_enabled() and not app.settings_enabled()
        app.on_settings_from_status()
        assert app.page == model.PAGE_SETUP and app.setup_mode == model.SETUP_RELOGIN
        assert app.state.active == gui.JOB_LIVE  # canlı iş sürüyor
        entries = app.setup_view.entries
        assert str(entries[model.FIELD_LOL_DIR]["state"]) == "disabled"
        assert str(entries[model.FIELD_PASSWORD]["state"]) == "normal"
        app.setup_view.set_value(model.FIELD_PASSWORD, PASSWORD)
        app.on_setup_save()
        _drain(app, lambda: not auth.expired)
        assert app.auth is auth and not auth.expired  # token YERİNDE yenilendi
        assert app.page == model.PAGE_HOME and app.state.active == gui.JOB_LIVE
        assert not (gui.app_dir() / ".env").exists()  # yeniden giriş ayar yazmaz
        app.state.finish()
    finally:
        _close(app)


@needs_tk
def test_language_toggle_is_instant_and_persistent(monkeypatch, tmp_path, config):
    config.lol_dir.mkdir()
    app, store, _ = _signed_in_app(monkeypatch, tmp_path, config)
    env = gui.app_dir() / ".env"
    env.write_text("LOL_DIR=x\nBACKEND_URL=y\n", encoding="utf-8")
    try:
        app.append_log("ilk satır")
        assert app.buttons[gui.JOB_LIVE]["text"] == "CANLI BAŞLAT"
        app.on_toggle_language()
        assert i18n.get_language() == "en"
        assert app.buttons[gui.JOB_LIVE]["text"] == "START LIVE"
        assert app.views["top"].lang["text"] == "EN"
        assert "ilk satır" in app.log_text.get("1.0", "end")  # log korunur
        assert _load_env_file(env)["LANGUAGE"] == "en"  # kalıcı
        assert app.current_headline().title == "READY - WAITING TO START"
        app.on_toggle_language()
        assert i18n.get_language() == "tr" and _load_env_file(env)["LANGUAGE"] == "tr"
        assert app.buttons[gui.JOB_LIVE]["text"] == "CANLI BAŞLAT"
    finally:
        _close(app)


@needs_tk
def test_language_chosen_before_setup_is_saved_with_the_form(monkeypatch, tmp_path,
                                                             _isolated_app_dir):
    lol = _lol(tmp_path)
    app, store, _ = _window(monkeypatch, tmp_path)
    try:
        app.bootstrap()
        app.setup_view.set_value(model.FIELD_LOL_DIR, str(lol))
        app.on_toggle_language()  # .env yok: bellekte; form değerleri korunur
        assert i18n.get_language() == "en"
        assert app.setup_view.values()[model.FIELD_LOL_DIR] == str(lol)
        assert app.page == model.PAGE_SETUP
        app.setup_view.set_value(model.FIELD_EMAIL, EMAIL)
        app.setup_view.set_value(model.FIELD_PASSWORD, PASSWORD)
        app.on_setup_save()
        assert _load_env_file(_isolated_app_dir / ".env")["LANGUAGE"] == "en"
        _drain(app, lambda: app.signed_in)
    finally:
        _close(app)


@needs_tk
def test_recent_matches_and_matches_tab_show_history(monkeypatch, tmp_path, config):
    config.lol_dir.mkdir()
    for n in range(5):
        history.record(config.history_path, HistoryEntry(
            str(n), f"2026-12-0{n + 1}T10:00:00Z", 1800, "main", "Ana grup",
            "win" if n % 2 else "loss", ("pending", "approved", "rejected", "failed", "sent")[n]))
    app, store, _ = _signed_in_app(monkeypatch, tmp_path, config)
    try:
        home = app.views["pages"][model.PAGE_HOME]
        assert len(app.card_views(limit=model.RECENT_COUNT)) == 3
        assert len(home.cards.canvases) == 3  # son 3 kart
        assert app.card_views(limit=None)[0].chip == "GÖNDERİLDİ"  # en yeni önde
        app.on_tab(model.PAGE_MATCHES)
        assert app.page == model.PAGE_MATCHES
        assert len(app.views["pages"][model.PAGE_MATCHES].cards.canvases) == 5
        history.record(config.history_path, HistoryEntry("9", "2026-12-09T10:00:00Z", 60,
                                                         "main", "Ana grup", "win", "pending"))
        app.render()
        assert len(app.views["pages"][model.PAGE_MATCHES].cards.canvases) == 6
        app.on_tab(model.PAGE_LOG)
        assert app.page == model.PAGE_LOG
    finally:
        _close(app)


@needs_tk
def test_sidebar_group_click_selects_and_persists(monkeypatch, tmp_path, config):
    config.lol_dir.mkdir()
    app, store, _ = _signed_in_app(monkeypatch, tmp_path, config)
    try:
        sidebar = app.views["sidebar"]
        boxes = sidebar.groups.winfo_children()
        assert len(boxes) == 2
        assert str(boxes[0]["highlightbackground"]) == "#c8a15a"  # seçili: pirinç çerçeve
        boxes[1].event_generate("<Button-1>")  # tıklama = seçim (açılır menü yok)
        app.pump()
        if store.load().selected != "g2":  # bazı Tk sürümleri haritasız pencerede olay atmaz
            app.on_select_group("g2")
        assert store.load().selected == "g2"
        boxes = sidebar.groups.winfo_children()
        assert str(boxes[1]["highlightbackground"]) == "#c8a15a"
    finally:
        _close(app)


@needs_tk
def test_key_setup_lives_under_settings_advanced(monkeypatch, tmp_path, config):
    config.lol_dir.mkdir()
    app, store, _ = _signed_in_app(monkeypatch, tmp_path, config)
    started = []
    monkeypatch.setattr(app, "on_key_setup", lambda: started.append(app.page))
    try:
        home = app.views["pages"][model.PAGE_HOME]
        texts = [w["text"] for w in home.frame.winfo_children()[-1].winfo_children()]
        assert not any("anahtar" in str(t).lower() for t in texts)  # ana sayfada YOK
        app.on_settings()
        assert app.key_setup_enabled()
        app.on_key_setup_from_settings()
        assert started == [model.PAGE_LOG] and app.state.active is None
    finally:
        _close(app)


@needs_tk
def test_logout_returns_to_the_setup_page(monkeypatch, tmp_path, config):
    config.lol_dir.mkdir()
    app, store, _ = _signed_in_app(monkeypatch, tmp_path, config)
    monkeypatch.setattr(app, "_ask_yes_no", lambda *a: True)
    try:
        app.on_logout()
        _drain(app, lambda: app.page == model.PAGE_SETUP)
        assert not app.signed_in and not store.exists()
        assert app.needs_login() and app.setup_view.login_fields.winfo_manager()
    finally:
        _close(app)


@needs_tk
def test_closing_on_the_setup_page_does_not_ask(monkeypatch, tmp_path):
    app, store, _ = _window(monkeypatch, tmp_path)
    monkeypatch.setattr(app, "_ask_yes_no", lambda *a: pytest.fail("sorulmamalı"))
    app.bootstrap()
    assert app.state.active == gui.JOB_SETTINGS
    app.on_close()
    _close(app)
