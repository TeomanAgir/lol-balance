"""Kendi kendini güncelleme — gerçek (gizli) pencerede akışlar. Ekran yoksa atlanır.

Ağ (`update_http`), exe (`update_exe`, tmp'de sahte dosya) ve süreç başlatma (`update_launcher`)
enjekte edilir: gerçek ağa çıkılmaz, gerçek exe değişmez, süreç başlatılmaz.
"""

from __future__ import annotations

import threading
import time

import pytest

from collector import gui, i18n
from collector import gui_model as model
from collector import selfupdate as su
from collector.updates import UpdateInfo

from .test_selfupdate import EXE_BYTES, FakeHttp, Response, Stream, good_routes

needs_tk = pytest.mark.skipif(not gui.tkinter_available(), reason="tkinter kurulu değil")


def _app(monkeypatch, tmp_path, *, http=None, frozen=True, opened=None, launched=None):
    from .test_gui import _withdrawn_root

    root = _withdrawn_root()
    if root is None:
        pytest.skip("ekran yok (headless)")
    for key in ("LOL_DIR", "BACKEND_URL", "API_KEY", "CLIENT_ID", "LANGUAGE"):
        monkeypatch.delenv(key, raising=False)
    folder = tmp_path / "Collector"
    folder.mkdir()
    exe = folder / "LoLBalanceCollector.exe"
    exe.write_bytes(b"MZ-old")
    app = gui.CollectorApp(
        root=root, update_checker=lambda *a, **k: None,
        open_url=(opened.append if opened is not None else lambda u: None),
        frozen=lambda: frozen,
        update_http=http or FakeHttp({}),
        update_launcher=(launched.append if launched is not None else
                         lambda argv: pytest.fail("başlatılmamalı")),
        update_exe=exe,
    )
    app.show_update(UpdateInfo(version="9.9.0"))
    return app, exe


def _drain(app, until, timeout=5.0):
    deadline = time.time() + timeout
    while not until() and time.time() < deadline:
        app.pump()
        time.sleep(0.02)
    app.pump()


def _close(app):
    if app.root is not None:
        app.shutdown()
    for thread in threading.enumerate():
        if thread.name.startswith("collector-"):
            thread.join(timeout=2)


def _routes():
    """`9.9.0` etiketinin adresleri (sahte)."""
    routes = good_routes()
    return {key.replace("/v0.6.0/", "/v9.9.0/"): value for key, value in routes.items()}


def _sidebar(app):
    return app.views["sidebar"]


@needs_tk
def test_window_update_offer_confirm_and_back(monkeypatch, tmp_path):
    i18n.set_language("tr")
    app, exe = _app(monkeypatch, tmp_path)
    try:
        side = _sidebar(app)
        assert app.update_phase == model.UPDATE_OFFER
        assert side.update_primary.winfo_manager()
        assert side.update_primary["text"] == "Yeni sürüm 9.9.0 — Güncelle"
        assert app.connection_rows()[-1].value == "yeni sürüm 9.9.0"
        app.on_update_primary()  # sayfa içi onay (popup yok)
        assert app.update_phase == model.UPDATE_CONFIRM
        assert "9.9.0" in side.update_text["text"]
        assert side.update_primary["text"] == "Güncelle"
        assert side.update_secondary["text"] == "Vazgeç" and side.update_secondary.winfo_manager()
        app.on_update_secondary()
        assert app.update_phase == model.UPDATE_OFFER and not side.update_text.winfo_manager()
        assert exe.read_bytes() == b"MZ-old"
    finally:
        _close(app)


@needs_tk
def test_window_update_refused_while_live_runs(monkeypatch, tmp_path):
    i18n.set_language("tr")
    http = FakeHttp({})
    app, exe = _app(monkeypatch, tmp_path, http=http)
    try:
        app.state.start(gui.JOB_LIVE)
        app.on_update_primary()
        assert app.update_phase == model.UPDATE_OFFER  # onaya bile geçmez
        assert _sidebar(app).update_text["text"] == "Güncellemek için önce canlı modu durdur."
        assert app.state.active == gui.JOB_LIVE  # canlı kendiliğinden DURDURULMAZ
        # onay açıkken canlı başlatıldıysa da başlamaz
        app.state.finish()
        app.on_update_primary()
        assert app.update_phase == model.UPDATE_CONFIRM
        app.state.start(gui.JOB_BACKFILL)
        assert not app.start_self_update()
        assert app.update_phase == model.UPDATE_OFFER
        assert "işin bitmesini" in _sidebar(app).update_text["text"]
        assert http.calls == []
        app.state.finish()
    finally:
        _close(app)


@needs_tk
def test_window_update_success_installs_launches_and_closes(monkeypatch, tmp_path):
    i18n.set_language("tr")
    launched = []
    app, exe = _app(monkeypatch, tmp_path, http=FakeHttp(_routes()), launched=launched)
    try:
        app.on_update_primary()
        app.on_update_primary()  # onay → indirme
        assert app.update_phase == model.UPDATE_DOWNLOADING
        assert app.state.active == gui.JOB_UPDATE
        assert app.buttons[gui.JOB_LIVE]["state"] == "disabled"  # indirirken canlı kilitli
        _drain(app, lambda: app.update_phase != model.UPDATE_DOWNLOADING)
        assert app.update_phase == model.UPDATE_RESTARTING
        assert exe.read_bytes() == EXE_BYTES
        assert su.Paths(exe).old.read_bytes() == b"MZ-old"
        assert launched == [[str(exe), su.WAIT_FLAG, str(__import__("os").getpid())]]
        assert "yeniden başlatılıyor" in _sidebar(app).update_text["text"]
        assert "9.9.0 kuruldu" in app.log_text.get("1.0", "end")
        app.on_close()  # yeni sürüm başlatıldı: soru sorulmadan kapanır
        assert app.root is None
    finally:
        _close(app)


@needs_tk
def test_window_update_error_shows_manual_link(monkeypatch, tmp_path):
    i18n.set_language("tr")
    opened = []
    routes = _routes()
    sha_cdn = next(k for k in routes if k.endswith("&f=sha"))
    routes[sha_cdn] = lambda: Response(200, {}, Stream(b"0" * 64 + b"\n"))  # eşleşmez
    app, exe = _app(monkeypatch, tmp_path, http=FakeHttp(routes), opened=opened)
    try:
        app.on_update_primary()
        app.on_update_primary()
        _drain(app, lambda: app.update_phase != model.UPDATE_DOWNLOADING)
        side = _sidebar(app)
        assert app.update_phase == model.UPDATE_ERROR and app.state.active is None
        assert "SHA-256" in side.update_text["text"]
        assert side.update_manual.winfo_manager() and side.update_manual["text"] == "Elle indir"
        assert exe.read_bytes() == b"MZ-old" and not su.Paths(exe).part.exists()
        side.update_manual.event_generate("<Button-1>")
        app.pump()
        if not opened:  # bazı Tk sürümleri haritasız pencerede olay atmaz
            app.open_releases()
        assert opened == [gui.RELEASES_PAGE_URL]
        app.on_update_secondary()  # Kapat → yeniden denenebilir
        assert app.update_phase == model.UPDATE_OFFER
    finally:
        _close(app)


@needs_tk
def test_window_update_no_permission_stops_before_download(monkeypatch, tmp_path):
    i18n.set_language("tr")
    http = FakeHttp({})
    app, exe = _app(monkeypatch, tmp_path, http=http)
    monkeypatch.setattr(su, "can_write", lambda folder, probe: False)
    try:
        app.on_update_primary()
        app.on_update_primary()
        assert app.update_phase == model.UPDATE_ERROR and app._update_error == su.E_NO_PERMISSION
        assert http.calls == [] and app.state.active is None
        assert "Program Files" in _sidebar(app).update_text["text"]
    finally:
        _close(app)


@needs_tk
def test_window_update_from_source_only_opens_the_page(monkeypatch, tmp_path):
    i18n.set_language("tr")
    opened = []
    http = FakeHttp({})
    app, exe = _app(monkeypatch, tmp_path, http=http, frozen=False, opened=opened)
    try:
        assert _sidebar(app).update_primary["text"] == "Yeni sürüm 9.9.0 — İndir"
        app.on_update_primary()
        assert opened == [gui.RELEASES_PAGE_URL] and app.update_phase == model.UPDATE_OFFER
        assert http.calls == [] and app.state.active is None
    finally:
        _close(app)


class GatedStream(Stream):
    """İlk parçadan sonra kapı açılana kadar bekleyen gövde (iptali sınamak için)."""

    def __init__(self, data: bytes, gate: threading.Event):
        super().__init__(data)
        self.gate = gate

    def read(self, size: int = -1) -> bytes:  # type: ignore[override]
        if self.tell() > 0:
            self.gate.wait(5)
        return super().read(min(size, 4096))


@needs_tk
def test_window_update_cancel(monkeypatch, tmp_path):
    i18n.set_language("tr")
    gate = threading.Event()
    routes = _routes()
    exe_cdn = next(k for k in routes if k.endswith("&f=exe"))
    routes[exe_cdn] = lambda: Response(200, {"Content-Length": str(len(EXE_BYTES))},
                                       GatedStream(EXE_BYTES, gate))
    app, exe = _app(monkeypatch, tmp_path, http=FakeHttp(routes))
    try:
        app.on_update_primary()
        app.on_update_primary()
        _drain(app, lambda: app._update_progress[0] > 0)
        assert _sidebar(app).update_text["text"].startswith("İndiriliyor… %")
        assert _sidebar(app).update_secondary["text"] == "İptal"
        app.on_update_secondary()  # İptal
        gate.set()
        _drain(app, lambda: app.update_phase != model.UPDATE_DOWNLOADING)
        assert app.update_phase == model.UPDATE_OFFER and app.state.active is None
        assert "iptal" in _sidebar(app).update_text["text"]
        assert exe.read_bytes() == b"MZ-old" and not su.Paths(exe).part.exists()
    finally:
        gate.set()
        _close(app)


@needs_tk
def test_window_closed_during_download_installs_nothing(monkeypatch, tmp_path):
    i18n.set_language("tr")
    gate = threading.Event()
    routes = _routes()
    exe_cdn = next(k for k in routes if k.endswith("&f=exe"))
    routes[exe_cdn] = lambda: Response(200, {"Content-Length": str(len(EXE_BYTES))},
                                       GatedStream(EXE_BYTES, gate))
    app, exe = _app(monkeypatch, tmp_path, http=FakeHttp(routes))
    asked = []
    monkeypatch.setattr(app, "_ask_yes_no", lambda *a: asked.append(a) or True)
    try:
        app.on_update_primary()
        app.on_update_primary()
        _drain(app, lambda: app._update_progress[0] > 0)
        app.on_close()  # "güncelleme hâlâ çalışıyor" sorulur → evet
        assert asked and "güncelleme" in asked[0][1]
        gate.set()
        for thread in threading.enumerate():
            if thread.name == "collector-selfupdate":
                thread.join(timeout=5)
        assert exe.read_bytes() == b"MZ-old"  # kurulum olmadı
        assert not su.Paths(exe).part.exists()  # yarım dosya silindi
    finally:
        gate.set()
        _close(app)
