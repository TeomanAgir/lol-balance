"""GÖREV 16 Faz C: arayüzün SAF parçaları + CLI giriş davranışı.

Buradaki testlerin (bir tanesi hariç) hiçbiri ekran/tkinter GEREKTİRMEZ:
`collector.gui` modülü tkinter'ı modül düzeyinde import etmez ve durum makinesi,
log kuyruğu, sihirbaz adaptörü, özet biçimleyicileri saf fonksiyonlardır.
Gerçek pencereyi açan tek test ekran yoksa `skip` edilir.
"""

from __future__ import annotations

import ast
import logging
import queue
from pathlib import Path

import pytest

from collector import gui, i18n
from collector.commands import (
    STATUS_CATCHUP,
    STATUS_CONNECTED,
    STATUS_LIVE,
    STATUS_RECONNECTING,
    STATUS_STOPPED,
    STATUS_WAITING_CLIENT,
)
from collector.gui import (
    JOB_BACKFILL,
    JOB_FIRST_SETUP,
    JOB_KEY_SETUP,
    JOB_LIVE,
    JOB_SETTINGS,
    JOBS,
    QueueLogHandler,
    UiState,
    drain_queue,
    excess_lines,
    tkinter_available,
)

#: UI CHANGES 7: pencere kodu `gui*.py` modüllerine bölündü (denetleyici + model + görünüm + tema).
GUI_MODULES = ("gui.py", "gui_model.py", "gui_views.py", "gui_theme.py")


def _gui_paths() -> list[Path]:
    package_dir = Path(gui.__file__).resolve().parent
    return sorted(package_dir.glob("gui*.py"))


# --------------------------------------------------------------------------- #
# 1. Import sınırı: tkinter modül düzeyinde import EDİLMEZ
# --------------------------------------------------------------------------- #


def test_gui_module_does_not_import_tkinter_at_module_level():
    """Ekransız CI, `collector.gui*`'yi toplayabilmeli — tkinter HER gui*.py'de geç import
    edilir (yalnız fonksiyon/metot gövdelerinde)."""
    assert sorted(p.name for p in _gui_paths()) == sorted(GUI_MODULES)
    for path in _gui_paths():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        top_level_names: list[str] = []
        for node in tree.body:  # yalnız modül düzeyi (fonksiyon gövdeleri hariç)
            if isinstance(node, ast.Import):
                top_level_names += [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                top_level_names.append(node.module or "")
        assert not [n for n in top_level_names if n.split(".")[0] == "tkinter"], path.name


#: `__del__`'i Tcl'e dokunan tkinter sınıfları. Bunlar bir iş parçacığında çöp toplanırsa
#: Tcl süreci düşürür (Windows fatal exception 0x80000003) — pencere kodunda YASAK.
TCL_DESTRUCTOR_CLASSES = {"Variable", "StringVar", "IntVar", "BooleanVar", "DoubleVar",
                          "PhotoImage", "BitmapImage", "Image"}


def test_gui_modules_use_no_tcl_destructor_objects():
    offenders = []
    for path in _gui_paths():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            name = None
            if isinstance(node, ast.Attribute):
                name = node.attr
            elif isinstance(node, ast.Name):
                name = node.id
            if name in TCL_DESTRUCTOR_CLASSES:
                offenders.append(f"{path.name}:{node.lineno} {name}")
    assert offenders == []


@pytest.mark.skipif(not tkinter_available(), reason="tkinter kurulu değil")
def test_shutdown_releases_every_tk_reference_on_the_main_thread(monkeypatch):
    """Kapanışta denetleyici Tk'ye HİÇBİR referans tutmaz (arka plan iş parçacıklarının
    tuttuğu app kabuğu çöp toplanınca Tcl'e dokunulmaz) ve yazı tipleri `__del__`'de
    Tcl'e gitmez."""
    import gc
    import weakref

    root = _withdrawn_root()
    if root is None:
        pytest.skip("ekran yok (headless)")
    app = gui.CollectorApp(root=root, update_checker=lambda *a, **k: None)
    fonts = app.fonts
    assert all(getattr(fonts, n).delete_font is False
               for n in vars(fonts) if hasattr(getattr(fonts, n), "delete_font"))
    top_ref = weakref.ref(app.views["top"])
    del fonts
    app.on_toggle_language()  # yeniden kurulum: eski görünümler ana iş parçacığında bırakılır
    assert top_ref() is None
    app.shutdown()
    assert all(getattr(app, name) is None for name in gui.CollectorApp.TK_ATTRS)
    gc.collect()
    assert not [o for o in gc.get_referrers(root) if o is app.__dict__]  # app kabuğu Tk'siz
    i18n.set_language("tr")


def test_gui_modules_import_headless():
    """`gui_model` tkinter'a HİÇ dokunmaz; diğerleri tkinter'sız import edilebilir."""
    import importlib

    for name in GUI_MODULES:
        importlib.import_module("collector." + name[:-3])
    assert "tkinter" not in _imported_modules(Path(gui.__file__).with_name("gui_model.py"))


def _imported_modules(path: Path) -> set[str]:
    """Dosyadaki TÜM (modül düzeyi + gömülü) import adları."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
    return names


def test_only_gui_module_imports_tkinter():
    """tkinter YALNIZ `gui*.py`'den import edilir (diğer modüller ekransız koşabilmeli)."""
    package_dir = Path(gui.__file__).resolve().parent
    offenders = [
        path.name
        for path in sorted(package_dir.glob("*.py"))
        if not path.name.startswith("gui")
        and any(name.split(".")[0] == "tkinter" for name in _imported_modules(path))
    ]
    assert offenders == []


# --------------------------------------------------------------------------- #
# 2. Durum makinesi (düğme kilitleri)
# --------------------------------------------------------------------------- #


def test_idle_state_enables_every_button():
    state = UiState()
    assert state.busy is False
    assert state.button_states() == {job: True for job in JOBS}
    assert state.live_button_key() == "gui.btn.live_start"


@pytest.mark.parametrize("job", [JOB_BACKFILL, JOB_FIRST_SETUP, JOB_KEY_SETUP, JOB_SETTINGS])
def test_running_job_locks_every_button(job):
    state = UiState()
    state.start(job)
    assert state.busy is True
    assert state.button_states() == {name: False for name in JOBS}
    assert state.can_start(JOB_LIVE) is False


def test_live_keeps_its_own_button_open_as_stop():
    state = UiState()
    state.start(JOB_LIVE)
    states = state.button_states()
    assert states[JOB_LIVE] is True  # "Durdur" olarak açık
    assert all(not enabled for job, enabled in states.items() if job != JOB_LIVE)
    assert state.live_button_key() == "gui.btn.live_stop"

    assert state.request_stop() is True
    assert state.button_states() == {job: False for job in JOBS}  # durdurulurken hepsi kilitli
    assert state.request_stop() is False  # ikinci istek yok sayılır


def test_request_stop_is_only_for_live():
    state = UiState()
    state.start(JOB_BACKFILL)
    assert state.request_stop() is False


def test_finish_returns_to_idle_and_second_start_is_rejected():
    state = UiState()
    state.start(JOB_FIRST_SETUP)
    with pytest.raises(RuntimeError):
        state.start(JOB_BACKFILL)
    state.finish()
    assert state.button_states() == {job: True for job in JOBS}
    state.start(JOB_BACKFILL)  # artık serbest


# --------------------------------------------------------------------------- #
# 3. Log kuyruğu
# --------------------------------------------------------------------------- #


def test_queue_handler_formats_and_enqueues():
    sink: "queue.Queue[str]" = queue.Queue()
    handler = QueueLogHandler(sink)
    logger = logging.getLogger("collector.test.gui")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        logger.info("maç gönderildi: %s", "123")
    finally:
        logger.removeHandler(handler)
        logger.setLevel(logging.NOTSET)

    lines = drain_queue(sink)
    assert len(lines) == 1
    assert "maç gönderildi: 123" in lines[0]
    assert "INFO" in lines[0]


def test_full_queue_drops_lines_without_raising():
    """Log yazımı ASLA iş thread'ini bloklamaz/patlatmaz: kuyruk dolarsa satır düşer."""
    sink: "queue.Queue[str]" = queue.Queue(maxsize=2)
    handler = QueueLogHandler(sink)
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "satır", None, None)
    for _ in range(10):
        handler.emit(record)  # istisna fırlatmamalı
    assert sink.qsize() == 2


def test_drain_queue_respects_limit_and_never_blocks():
    sink: "queue.Queue[int]" = queue.Queue()
    for value in range(5):
        sink.put(value)
    assert drain_queue(sink, limit=2) == [0, 1]
    assert drain_queue(sink) == [2, 3, 4]
    assert drain_queue(sink) == []  # boş kuyruk → boş liste, bekleme yok


@pytest.mark.parametrize(
    "total,maximum,expected", [(10, 100, 0), (100, 100, 0), (150, 100, 50), (0, 100, 0)]
)
def test_excess_lines(total, maximum, expected):
    assert excess_lines(total, maximum) == expected


# --------------------------------------------------------------------------- #
# 4. Kurulum mantığı TEK yerde: CLI sihirbazı ve pencere formu aynı fonksiyonlar
#    (UI CHANGES 7.b — eski DialogConsole adaptörü kalktı, pencere diyalog zinciri kullanmaz)
# --------------------------------------------------------------------------- #


class LineConsole:
    """CLI sihirbazının G/Ç'si için sahte terminal (yanıtlar sırayla)."""

    def __init__(self, answers: list[str]):
        self._answers = list(answers)
        self.prompts: list[str] = []
        self.lines: list[str] = []

    def read(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self._answers:
            raise AssertionError(f"beklenmeyen soru: {prompt!r}")
        return self._answers.pop(0)

    def write(self, text: str = "") -> None:
        self.lines.append(str(text))


@pytest.mark.parametrize("raw,expected,added", [
    ("", "https://lol.teomanagir.com", False),
    ("  ", "https://lol.teomanagir.com", False),
    ("http://127.0.0.1:8000/", "http://127.0.0.1:8000", False),
    ("lol.example.test", "https://lol.example.test", True),
])
def test_backend_url_rule_is_shared(raw, expected, added):
    from collector.wizard import normalize_backend_url

    assert normalize_backend_url(raw) == (expected, added)


def test_lol_dir_rule_is_shared(tmp_path):
    from collector.wizard import check_lol_dir

    real = tmp_path / "lol"
    real.mkdir()
    (real / "LeagueClient.exe").write_text("", encoding="utf-8")
    plain = tmp_path / "bos"
    plain.mkdir()
    assert check_lol_dir(f' "{real}" ').ok and check_lol_dir(str(real)).warning is None
    assert check_lol_dir(str(plain)).ok and check_lol_dir(str(plain)).warning
    assert check_lol_dir("").error == "wizard.lol_dir_empty"
    assert check_lol_dir(str(tmp_path / "yok")).error == "wizard.lol_dir_missing"


def test_client_id_rule_is_shared(monkeypatch):
    from collector import wizard as wiz

    monkeypatch.setattr(wiz, "hostname_client_id", lambda: "HOST")
    assert wiz.client_id_or_default("  ") == "HOST"
    assert wiz.client_id_or_default("x" * 80) == "x" * 64


def test_cli_wizard_and_window_form_write_the_same_env(tmp_path, monkeypatch):
    """Aynı girdiler → CLI sihirbazı ve form (`validate_setup_form` + `save_settings`)
    birebir aynı `.env`'i yazar: kural ve yazım tek kopyadır."""
    from collector import gui_model, wizard as wiz

    lol_dir = tmp_path / "lol"
    lol_dir.mkdir()
    (lol_dir / "lockfile").write_text("", encoding="utf-8")
    monkeypatch.setattr(wiz, "detect_lol_dir", lambda *a, **k: (None, None))
    cli_env = tmp_path / "cli.env"
    console = LineConsole(["lol.example.test", str(lol_dir), "masaustu"])
    wiz.run_wizard(cli_env, input_fn=console.read, print_fn=console.write, ask_api_key=False)

    form = gui_model.validate_setup_form(
        {gui_model.FIELD_LOL_DIR: str(lol_dir), gui_model.FIELD_CLIENT_ID: "masaustu",
         gui_model.FIELD_BACKEND: "lol.example.test"},
        need_login=False,
    )
    assert form.ok
    form_env = tmp_path / "form.env"
    wiz.save_settings(form_env, backend_url=form.cleaned[gui_model.FIELD_BACKEND],
                      lol_dir=form.cleaned[gui_model.FIELD_LOL_DIR],
                      client_id=form.cleaned[gui_model.FIELD_CLIENT_ID])
    assert form_env.read_text(encoding="utf-8") == cli_env.read_text(encoding="utf-8")


def test_save_settings_keeps_an_existing_api_key(tmp_path):
    """Hesap modu anahtar sormaz; `.env`'de eski anahtar varsa korunur (veri kaybı yok)."""
    from collector.config import _load_env_file
    from collector.wizard import save_settings

    env = tmp_path / ".env"
    env.write_text("API_KEY=eski-anahtar\nLOL_DIR=x\nBACKEND_URL=y\n", encoding="utf-8")
    save_settings(env, backend_url="https://b.test", lol_dir="C:/lol", client_id="pc")
    values = _load_env_file(env)
    assert values["API_KEY"] == "eski-anahtar" and values["LANGUAGE"] == "tr"
    save_settings(env, backend_url="https://b.test", lol_dir="C:/lol", client_id="pc",
                  api_key="")
    assert "API_KEY" not in _load_env_file(env)


def test_wizard_rejects_missing_folder_then_accepts(tmp_path, monkeypatch):
    """CLI yolu ortak `check_lol_dir`'ü kullanır: hatalı klasör yeniden sorulur."""
    from collector import wizard as wiz

    real = tmp_path / "lol"
    real.mkdir()
    (real / "lockfile").write_text("", encoding="utf-8")
    monkeypatch.setattr(wiz, "detect_lol_dir", lambda *a, **k: (None, None))
    target = tmp_path / ".env"
    console = LineConsole(["", str(tmp_path / "yok"), str(real), ""])
    wiz.run_wizard(target, input_fn=console.read, print_fn=console.write, ask_api_key=False)
    i18n.set_language("tr")
    assert any("Böyle bir klasör yok" in line for line in console.lines)
    from collector.config import _load_env_file

    assert _load_env_file(target)["LOL_DIR"] == str(real)


# --------------------------------------------------------------------------- #
# 5. Metinler / özetler
# --------------------------------------------------------------------------- #


def test_status_headline_is_upper_case_with_a_description():
    """Maketteki büyük başlık: `HAZIR — BAŞLATILMAYI BEKLİYOR` + tek satır açıklama."""
    from collector import gui_model

    i18n.set_language("tr")
    head = gui_model.headline("idle", configured=True, signed_in=True, expired=False,
                              has_groups=True)
    assert head.title == "HAZIR — BAŞLATILMAYI BEKLİYOR"
    assert "kendiliğinden gönderilir" in head.description
    live = gui_model.headline("live", configured=True, signed_in=True, expired=False,
                              has_groups=True)
    assert live.tone == gui_model.TONE_GREEN and live.title == "CANLI — MAÇ BEKLENİYOR"


ALL_STATUS_KEYS = (
    "idle",
    "stopping",
    JOB_BACKFILL,
    JOB_FIRST_SETUP,
    JOB_KEY_SETUP,
    JOB_SETTINGS,
    STATUS_WAITING_CLIENT,
    STATUS_CONNECTED,
    STATUS_CATCHUP,
    STATUS_LIVE,
    STATUS_RECONNECTING,
    STATUS_STOPPED,
    "sync",
    "logout",
)
#: Yalnız ana sayfa başlığında görünen durumlar (hesap/kurulum sorunları).
HEADLINE_ONLY_KEYS = ("need_setup", "need_login", "expired", "no_groups")


@pytest.mark.parametrize("language", ["tr", "en"])
def test_every_gui_key_used_by_the_window_exists(language):
    """Eksik anahtar sessizce anahtar adını basar — burada kırılsın."""
    i18n.set_language(language)
    keys = (
        ["gui.title", "gui.banner", "gui.first_run", "gui.unavailable", "gui.need_setup",
         "gui.config_error", "gui.live.stopping",
         "gui.backfill.no_lockfile", "gui.dry_run.cancelled",
         "gui.update.banner", "gui.update.open_failed",
         "gui.close.title", "gui.close.question",
         "gui.job.started", "gui.job.done", "gui.job.failed", "gui.btn.live_start",
         "gui.btn.live_stop", "cli.help.console"]
        + [f"gui.status.{key}" for key in ALL_STATUS_KEYS + HEADLINE_ONLY_KEYS]
        + [f"gui.desc.{key}" for key in ALL_STATUS_KEYS + HEADLINE_ONLY_KEYS]
        + [f"gui.tab.{page}" for page in gui.model.TABS]
        + [f"gui.job.name.{job}" for job in JOBS]
        + [f"gui.btn.{job}" for job in (JOB_BACKFILL, JOB_FIRST_SETUP, JOB_KEY_SETUP,
                                        JOB_SETTINGS)]
        + [f"gui.result.{key}" for key in gui.RESULT_ORDER]
        + ["gui.key_setup.title", "gui.key_setup.explain", "gui.key_setup.ask_key",
           "gui.key_setup.target", "gui.key_setup.confirm", "gui.key_setup.done",
           "gui.account.key_migration", "gui.account.legacy_outbox"]
    )
    missing = [key for key in keys if key not in i18n.MESSAGES[language]]
    assert missing == []


def test_summaries_report_the_numbers_that_matter():
    from collector.backfill import BackfillStats

    i18n.set_language("tr")
    text = gui.format_backfill_summary(BackfillStats(scanned=40, customs=7, sent=3))
    assert "40" in text and "7" in text and "3" in text
    assert "(" not in text  # sonuç dağılımı yoksa ek yok


def test_backfill_summary_shows_the_submission_statuses():
    """GÖREV 41: gönderim sonuçları özetle birlikte (onay bekliyor / işlendi / ...)."""
    from collector.backfill import BackfillStats

    stats = BackfillStats(scanned=9, customs=4, sent=4,
                          results={"pending": 2, "approved": 1, "refused": 1})
    i18n.set_language("tr")
    text = gui.format_backfill_summary(stats)
    assert "2 onay bekliyor" in text and "1 işlendi" in text and "outbox/rejected" in text
    i18n.set_language("en")
    assert "2 awaiting approval" in gui.format_backfill_summary(stats)


def test_window_has_no_item_or_role_backfill():
    """GÖREV 41: "Eşyaları/Rolleri Doldur" pencereden kalktı (uçlar admin rolüne geçti);
    CLI komutları duruyor."""
    assert "items" not in JOBS and "positions" not in JOBS
    assert not hasattr(gui.CollectorApp, "on_items")
    assert not hasattr(gui.CollectorApp, "on_positions")
    imported = _imported_modules(Path(gui.__file__))
    assert not {n for n in imported if "backfill_items" in n or "backfill_positions" in n}
    from collector import __main__ as cli

    choices = next(a for a in cli._build_parser()._actions if a.dest == "command").choices
    assert "backfill-positions" in choices and "backfill-items" in choices


# --------------------------------------------------------------------------- #
# 6. CLI giriş davranışı (GUI dispatch, --console, eski komutlar bozulmadı)
# --------------------------------------------------------------------------- #


def _configured_env(monkeypatch, tmp_path: Path) -> None:
    """GÖREV 41: CLI yalnız hesapla çalışır — testler `signed_in` fixture'ıyla girer."""
    monkeypatch.setenv("LOL_DIR", str(tmp_path))
    monkeypatch.setenv("BACKEND_URL", "http://backend.test")
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.setenv("COLLECTOR_NO_WIZARD", "1")


def test_no_arguments_opens_the_window(monkeypatch):
    from collector import __main__ as cli

    monkeypatch.setattr(gui, "tkinter_available", lambda: True)
    monkeypatch.setattr(gui, "run_gui", lambda: 0)
    monkeypatch.setattr(
        cli, "run_live_command", lambda *a, **k: pytest.fail("konsol canlı mod açılmamalıydı")
    )
    assert cli.main([]) == 0


def test_no_arguments_falls_back_to_console_when_tkinter_is_missing(
    monkeypatch, tmp_path, capsys, signed_in
):
    from collector import __main__ as cli

    _configured_env(monkeypatch, tmp_path)
    monkeypatch.setattr(gui, "tkinter_available", lambda: False)
    monkeypatch.setattr(gui, "run_gui", lambda: pytest.fail("tkinter yokken açılmamalıydı"))
    started: list[str] = []
    monkeypatch.setattr(cli, "run_live_command", lambda cfg, sender: started.append("live"))

    assert cli.main([]) == 0
    assert started == ["live"]
    assert "tkinter" in capsys.readouterr().out


def test_console_flag_keeps_the_old_console_live_mode(monkeypatch, tmp_path, signed_in):
    from collector import __main__ as cli

    _configured_env(monkeypatch, tmp_path)
    monkeypatch.setattr(gui, "run_gui", lambda: pytest.fail("--console pencere AÇMAZ"))
    started: list[str] = []
    monkeypatch.setattr(cli, "run_live_command", lambda cfg, sender: started.append("live"))

    assert cli.main(["--console"]) == 0
    assert started == ["live"]


def test_backfill_command_still_runs_from_the_terminal(monkeypatch, tmp_path, signed_in):
    from collector import __main__ as cli
    from collector.backfill import BackfillStats

    _configured_env(monkeypatch, tmp_path)
    monkeypatch.setattr(gui, "run_gui", lambda: pytest.fail("backfill pencere AÇMAZ"))
    seen: list = []

    def fake_backfill(config, sender, *, since=None):
        seen.append(since)
        return BackfillStats(scanned=1)

    monkeypatch.setattr(cli, "run_backfill_command", fake_backfill)
    assert cli.main(["backfill", "--since", "2026-01-02"]) == 0
    assert [str(value) for value in seen] == ["2026-01-02"]


def test_backfill_reports_missing_lockfile_as_exit_code_1(monkeypatch, tmp_path, signed_in):
    from collector import __main__ as cli
    from collector.lockfile import LockfileNotFound

    _configured_env(monkeypatch, tmp_path)

    def boom(config, sender, *, since=None):
        raise LockfileNotFound("lockfile yok")

    monkeypatch.setattr(cli, "run_backfill_command", boom)
    assert cli.main(["--backfill"]) == 1


# --------------------------------------------------------------------------- #
# 7. Frozen + windowed (konsolsuz exe) güvenliği
# --------------------------------------------------------------------------- #


def test_pause_is_skipped_without_a_console(monkeypatch):
    """--windowed exe: stdin yok → input() ÇAĞRILMAZ ("lost sys.stdin" patlaması yok)."""
    import sys

    from collector import __main__ as cli

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("konsolsuzda beklememeli"))
    cli._pause_if_frozen()


def test_configure_console_tolerates_missing_streams(monkeypatch):
    import sys

    from collector import __main__ as cli

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    cli._configure_console()  # istisna fırlatmamalı


def test_crash_is_written_next_to_the_exe_when_there_is_no_console(
    monkeypatch, _isolated_app_dir
):
    """Konsolsuz exe çökerse yığın izi kaybolmaz, teşhis dosyasına düşer."""
    import sys

    from collector import __main__ as cli

    monkeypatch.setattr(sys, "stderr", None)
    try:
        raise RuntimeError("beklenmeyen çökme")
    except RuntimeError:
        cli._report_crash()

    crash = _isolated_app_dir / cli.CRASH_LOG_NAME
    assert crash.is_file()
    assert "beklenmeyen çökme" in crash.read_text(encoding="utf-8")


def test_crash_prefers_the_console_when_there_is_one(monkeypatch, _isolated_app_dir, capsys):
    from collector import __main__ as cli

    try:
        raise RuntimeError("konsola yazılsın")
    except RuntimeError:
        cli._report_crash()

    assert "konsola yazılsın" in capsys.readouterr().err
    assert not (_isolated_app_dir / cli.CRASH_LOG_NAME).exists()


def test_logging_uses_a_null_handler_without_stderr(monkeypatch):
    import sys

    from collector import __main__ as cli

    root = logging.getLogger()
    original = list(root.handlers)
    root.handlers.clear()
    monkeypatch.setattr(sys, "stderr", None)
    try:
        cli._configure_logging()
        assert root.handlers and all(
            isinstance(handler, logging.NullHandler) for handler in root.handlers
        )
    finally:
        root.handlers[:] = original


# --------------------------------------------------------------------------- #
# 8. Gerçek pencere (ekran yoksa atlanır)
# --------------------------------------------------------------------------- #


def _withdrawn_root():
    try:
        import tkinter
    except Exception:
        return None
    import time

    root = None
    # Windows'ta art arda çok Tk yorumlayıcısı açılınca Tcl `init.tcl`'i ara sıra okuyamıyor
    # ("couldn't read file ... No error") — kısa bir beklemeyle yeniden denenir.
    for attempt in range(4):
        try:
            root = tkinter.Tk()
            break
        except Exception:  # ekran/DISPLAY yok (ya da geçici Tcl hatası)
            time.sleep(0.2 * (attempt + 1))
    if root is None:
        return None
    root.withdraw()
    return root


@pytest.mark.skipif(not tkinter_available(), reason="tkinter kurulu değil")
def test_window_smoke(monkeypatch):
    root = _withdrawn_root()
    if root is None:
        pytest.skip("ekran yok (headless)")

    app = gui.CollectorApp(root=root, update_checker=lambda *a, **k: None)
    try:
        assert app.buttons[JOB_LIVE]["state"] == "normal"
        assert app.buttons[JOB_LIVE]["text"] == "CANLI BAŞLAT"

        # gömülü log alanı (GÜNLÜK sekmesi): kuyruğa yazılan satır pump ile widget'a düşer
        logging.getLogger("collector.test.window").info("selam pencere")
        app.pump()
        assert "selam pencere" in app.log_text.get("1.0", "end")

        # iş koşarken düğmeler kilitlenir, bitince açılır
        app.state.start(JOB_FIRST_SETUP)
        app.refresh_buttons()
        assert app.buttons[JOB_BACKFILL]["state"] == "disabled"
        assert app.buttons[JOB_SETTINGS]["state"] == "disabled"
        app.state.finish()
        app.refresh_buttons()
        assert app.buttons[JOB_BACKFILL]["state"] == "normal"

        # canlı koşarken ana düğme çerçeveli DURDUR hâlindedir
        app.state.start(JOB_LIVE)
        app.refresh_buttons()
        assert app.buttons[JOB_LIVE]["text"] == "CANLI DURDUR"
        assert app.buttons[JOB_LIVE]["state"] == "normal"
        app.state.finish()
        app.refresh_buttons()

        # sarı bant YOK: yeni sürüm BAĞLANTI bölümündeki sürüm satırında (İndir bağlantısı)
        version = app.connection_rows()[-1]
        assert version.link is False
        app.show_update(gui.UpdateInfo(version="9.9.9"))
        version = app.connection_rows()[-1]
        assert "9.9.9" in version.value and version.link is True
        assert not hasattr(app, "update_bar")
    finally:
        app.shutdown()
    assert app.log_handler not in logging.getLogger().handlers
