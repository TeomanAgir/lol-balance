"""Adımlı kurulum (Teoman, 2026-12-04: tek sayfa form → 3 adım + ilerleme çubuğu) ve DPI ölçeği
(bulanıklık düzeltmesi) — SAF mantık, ekransız/tkinter'sız.

Pencereyle uçtan uca akış `test_gui_window.py`'dedir (gerçek Tk kökü kurar).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from collector import dpi, gui, gui_theme, i18n
from collector import gui_model as model

STEP_KEYS = ("gui.step.lol_dir", "gui.step.device", "gui.step.account", "gui.step.counter",
             "gui.setup.intro.lol_dir", "gui.setup.intro.device", "gui.setup.intro.signed_in",
             "gui.setup.intro_relogin", "gui.login.heading", "gui.setup.next",
             "gui.setup.back", "gui.setup.finish_login", "gui.setup.save", "gui.setup.login",
             "gui.setup.cancel", "gui.setup.title_first", "gui.setup.title_relogin",
             "gui.btn.settings", "gui.setup.advanced", "gui.setup.backend",
             "gui.setup.key_setup_hint", "gui.setup.client_id", "gui.setup.client_id_hint",
             "gui.setup.lol_dir", "gui.setup.browse", "gui.setup.signed_in")


# --------------------------------------------------------------------------- #
# 1. Başlangıç adımı
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("mode,explicit,expected", [
    (model.SETUP_FIRST, False, model.STEP_LOL_DIR),  # ilk açılış: 1. adım
    (model.SETUP_FIRST, True, model.STEP_LOL_DIR),
    (model.SETUP_SETTINGS, True, model.STEP_LOL_DIR),  # Ayarlar düğmesi: 1. adımdan
    (model.SETUP_SETTINGS, False, model.STEP_ACCOUNT),  # ayar var, giriş yok: doğrudan 3.
    (model.SETUP_RELOGIN, False, model.STEP_ACCOUNT),  # oturum düştü: 3. adım
    (model.SETUP_RELOGIN, True, model.STEP_ACCOUNT),
])
def test_start_step(mode, explicit, expected):
    assert model.start_step(mode, explicit=explicit) == expected
    assert model.SetupFlow.open(mode, explicit=explicit).step == expected


def test_three_steps_cover_every_form_field_once():
    fields = [name for step in model.STEPS for name in model.STEP_FIELDS[step]]
    assert sorted(fields) == sorted(model.FORM_FIELDS) and len(fields) == len(set(fields))
    assert model.STEP_FIELDS[model.STEP_LOL_DIR] == (model.FIELD_LOL_DIR,)
    assert model.STEP_FIELDS[model.STEP_DEVICE] == (model.FIELD_CLIENT_ID, model.FIELD_BACKEND)
    assert model.STEP_FIELDS[model.STEP_ACCOUNT] == (model.FIELD_EMAIL, model.FIELD_PASSWORD)


# --------------------------------------------------------------------------- #
# 2. Geçişler + düğmeler
# --------------------------------------------------------------------------- #


def test_forward_and_back_transitions():
    flow = model.SetupFlow.open(model.SETUP_FIRST, explicit=False)
    assert not flow.back()  # 1. adımda Geri yok
    assert flow.advance() and flow.step == model.STEP_DEVICE
    assert flow.advance() and flow.step == model.STEP_ACCOUNT and flow.is_last
    assert not flow.advance()  # son adımdan ileri yok
    assert flow.back() and flow.step == model.STEP_DEVICE


def test_only_completed_steps_can_be_picked():
    flow = model.SetupFlow(mode=model.SETUP_SETTINGS, step=model.STEP_DEVICE)
    assert not flow.go_to(model.STEP_ACCOUNT)  # ileri adıma tıklanamaz
    assert not flow.go_to(model.STEP_DEVICE)  # etkin adım
    assert not flow.go_to(7)
    assert flow.go_to(model.STEP_LOL_DIR) and flow.step == model.STEP_LOL_DIR
    assert not flow.go_to(model.STEP_DEVICE)  # geri dönünce sonraki adım artık "sıradaki"


def test_relogin_cannot_go_back():
    flow = model.SetupFlow.open(model.SETUP_RELOGIN, explicit=False)
    assert not flow.back() and not flow.go_to(model.STEP_LOL_DIR)
    assert list(flow.editable_fields()) == [model.FIELD_EMAIL, model.FIELD_PASSWORD]
    assert model.SetupFlow(mode=model.SETUP_SETTINGS).editable_fields() == model.FORM_FIELDS


def test_buttons_per_step_and_mode():
    first = model.SetupFlow.open(model.SETUP_FIRST, explicit=False)
    b = first.buttons(need_login=True)
    assert (b.back, b.next, b.finish_key, b.cancel) == (False, True, None, False)  # Vazgeç yok
    first.advance()
    b = first.buttons(need_login=True)
    assert (b.back, b.next, b.finish_key) == (True, True, None)
    first.advance()
    b = first.buttons(need_login=True)
    assert (b.back, b.next, b.finish_key) == (True, False, "gui.setup.finish_login")

    settings = model.SetupFlow(mode=model.SETUP_SETTINGS, step=model.STEP_ACCOUNT)
    assert settings.buttons(need_login=False).finish_key == "gui.setup.save"  # giriş var
    assert settings.buttons(need_login=True).finish_key == "gui.setup.finish_login"
    assert all(model.SetupFlow(mode=model.SETUP_SETTINGS, step=s).buttons(
        need_login=False).cancel for s in model.STEPS)  # Ayarlar: her adımda Vazgeç

    relogin = model.SetupFlow.open(model.SETUP_RELOGIN, explicit=False)
    b = relogin.buttons(need_login=True)
    assert (b.back, b.finish_key, b.cancel) == (False, "gui.setup.login", True)


def test_finish_texts():
    i18n.set_language("tr")
    assert i18n.msg(model.finish_key(model.SETUP_FIRST, need_login=True)) == "Giriş yap ve bitir"
    assert i18n.msg(model.finish_key(model.SETUP_SETTINGS, need_login=False)) == "Kaydet"
    i18n.set_language("en")
    assert i18n.msg(model.finish_key(model.SETUP_FIRST, need_login=True)) == "Sign in and finish"
    i18n.set_language("tr")


# --------------------------------------------------------------------------- #
# 3. İlerleme çubuğu durumları
# --------------------------------------------------------------------------- #


def test_progress_states():
    i18n.set_language("tr")
    states = model.step_states(model.STEP_DEVICE, mode=model.SETUP_SETTINGS)
    assert [s.state for s in states] == [model.STATE_DONE, model.STATE_ACTIVE, model.STATE_TODO]
    assert [s.clickable for s in states] == [True, False, False]
    assert [s.number for s in states] == [1, 2, 3]
    assert [s.title for s in states] == ["LOL KLASÖRÜ", "CİHAZ", "HESAP"]
    first = model.step_states(model.STEP_LOL_DIR, mode=model.SETUP_FIRST)
    assert [s.state for s in first] == [model.STATE_ACTIVE, model.STATE_TODO, model.STATE_TODO]
    assert not any(s.clickable for s in first)
    # ayar var, giriş yok: 1-2 tamamlanmış görünür ve geri dönülebilir
    auto = model.SetupFlow.open(model.SETUP_SETTINGS, explicit=False).states()
    assert [s.state for s in auto][:2] == [model.STATE_DONE] * 2
    assert [s.clickable for s in auto] == [True, True, False]
    # yeniden giriş: 1-2 tamamlanmış ama kilitli
    relogin = model.SetupFlow.open(model.SETUP_RELOGIN, explicit=False).states()
    assert [s.state for s in relogin][:2] == [model.STATE_DONE] * 2
    assert not any(s.clickable for s in relogin)


def test_step_counter():
    i18n.set_language("tr")
    assert model.step_counter(model.STEP_DEVICE) == "Adım 2 / 3"
    i18n.set_language("en")
    assert model.step_counter(model.STEP_ACCOUNT) == "Step 3 / 3"
    i18n.set_language("tr")


def test_step_segments_layout_and_hit_test():
    segments = gui_theme.step_segments(900, 3, 30)
    assert len(segments) == 3 and segments[0][0] == 0 and segments[-1][1] == 900
    widths = {x1 - x0 for x0, x1 in segments}
    assert max(widths) - min(widths) <= 1  # eşit bölmeler
    assert all(b[0] - a[1] in (29, 30, 31) for a, b in zip(segments, segments[1:]))
    assert gui_theme.segment_at(10, segments) == 0
    assert gui_theme.segment_at(segments[1][0] + 5, segments) == 1
    assert gui_theme.segment_at(segments[0][1] + 10, segments) is None  # aralık
    assert gui_theme.step_segments(900, 0, 30) == []


# --------------------------------------------------------------------------- #
# 4. Adım başına doğrulama
# --------------------------------------------------------------------------- #


def _lol(tmp_path: Path) -> Path:
    lol = tmp_path / "lol"
    lol.mkdir(exist_ok=True)
    (lol / "lockfile").write_text("", encoding="utf-8")
    return lol


def test_each_step_checks_only_its_own_fields(tmp_path):
    i18n.set_language("tr")
    empty = {name: "" for name in model.FORM_FIELDS}
    lol = model.validate_step(model.STEP_LOL_DIR, empty, need_login=True)
    assert set(lol.errors) == {model.FIELD_LOL_DIR}  # e-posta/şifre hatası BU adımda yok
    device = model.validate_step(model.STEP_DEVICE, empty, need_login=True)
    assert device.ok and device.cleaned[model.FIELD_CLIENT_ID]  # boş ad → bilgisayar adı
    account = model.validate_step(model.STEP_ACCOUNT, empty, need_login=True)
    assert set(account.errors) == {model.FIELD_EMAIL, model.FIELD_PASSWORD}
    assert model.validate_step(model.STEP_ACCOUNT, empty, need_login=False).ok  # giriş var
    good = dict(empty, lol_dir=str(_lol(tmp_path)))
    assert model.validate_step(model.STEP_LOL_DIR, good, need_login=True).ok


def test_step_warnings_and_server_rule(tmp_path):
    plain = tmp_path / "bos"
    plain.mkdir()
    warned = model.validate_step(model.STEP_LOL_DIR, {model.FIELD_LOL_DIR: str(plain)},
                                 need_login=False)
    assert warned.ok and model.FIELD_LOL_DIR in warned.warnings
    values = {model.FIELD_BACKEND: "https://baska.test"}
    locked = model.validate_step(model.STEP_DEVICE, values, need_login=False,
                                 signed_in_backend="https://lol.teomanagir.com")
    assert set(locked.errors) == {model.FIELD_BACKEND}  # giriş varken sunucu değişmez


def test_first_invalid_step():
    assert model.first_invalid_step({}) is None
    assert model.first_invalid_step({model.FIELD_EMAIL: "x"}) == model.STEP_ACCOUNT
    assert model.first_invalid_step({model.FIELD_EMAIL: "x", model.FIELD_BACKEND: "y"}) \
        == model.STEP_DEVICE
    assert model.first_invalid_step({model.FIELD_LOL_DIR: "x", model.FIELD_EMAIL: "y"}) \
        == model.STEP_LOL_DIR


def test_flow_holds_no_values():
    """Değerler widget'larda durur (adımlar arasında kaybolmaz); akış nesnesi yalnız kip + adım
    taşır — şifre hiçbir model nesnesine girmez."""
    flow = model.SetupFlow.open(model.SETUP_FIRST, explicit=False)
    assert set(vars(flow)) == {"mode", "step"}


# --------------------------------------------------------------------------- #
# 5. i18n: adım metinleri tr+en eksiksiz, eski tek sayfa anahtarları kalktı
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("language", ["tr", "en"])
def test_step_keys_exist(language):
    missing = [key for key in STEP_KEYS if key not in i18n.MESSAGES[language]]
    assert missing == []


def test_single_page_keys_are_gone():
    for table in i18n.MESSAGES.values():
        for key in ("gui.setup.intro_first", "gui.setup.intro", "gui.setup.account",
                    "gui.setup.save_login"):
            assert key not in table


def test_every_setup_and_step_key_is_used():
    """Ölü anahtar yok: `gui.setup.*` / `gui.step.*` anahtarlarının hepsi collector kaynağında
    (testler hariç) DÜZ metin olarak geçer."""
    package = Path(gui.__file__).resolve().parent
    source = "\n".join(p.read_text(encoding="utf-8") for p in package.glob("*.py")
                       if p.name != "i18n.py")
    keys = [k for k in i18n.MESSAGES["tr"] if re.match(r"gui\.(setup|step)\.", k)]
    unused = [k for k in keys if f'"{k}"' not in source]
    assert unused == []


# --------------------------------------------------------------------------- #
# 6. DPI farkındalığı + ölçek matematiği
# --------------------------------------------------------------------------- #


class _Fn:
    def __init__(self, result=None, exc=None):
        self.calls: list = []
        self.result, self.exc = result, exc

    def __call__(self, *args):
        self.calls.append(args)
        if self.exc:
            raise self.exc
        return self.result


class _Lib:
    def __init__(self, **fns):
        self.__dict__.update(fns)


def test_dpi_awareness_is_a_no_op_off_windows():
    windll = _Lib(shcore=_Lib(SetProcessDpiAwareness=_Fn(0)))
    assert dpi.enable_dpi_awareness(platform="linux", windll=windll) is None
    assert windll.shcore.SetProcessDpiAwareness.calls == []
    assert dpi.work_area(platform="darwin") is None


def test_dpi_awareness_prefers_shcore_system_aware():
    shcore = _Fn(0)
    user32 = _Fn(1)
    windll = _Lib(shcore=_Lib(SetProcessDpiAwareness=shcore),
                  user32=_Lib(SetProcessDPIAware=user32))
    assert dpi.enable_dpi_awareness(platform="win32", windll=windll) == "shcore"
    assert shcore.calls == [(dpi.PROCESS_SYSTEM_DPI_AWARE,)] and user32.calls == []
    already = _Lib(shcore=_Lib(SetProcessDpiAwareness=_Fn(dpi.E_ACCESSDENIED)),
                   user32=_Lib(SetProcessDPIAware=_Fn(1)))
    assert dpi.enable_dpi_awareness(platform="win32", windll=already) == "shcore"


def test_dpi_awareness_falls_back_to_user32_and_swallows_errors():
    no_shcore = _Lib(shcore=_Lib(SetProcessDpiAwareness=_Fn(exc=OSError("yok"))),
                     user32=_Lib(SetProcessDPIAware=_Fn(1)))
    assert dpi.enable_dpi_awareness(platform="win32", windll=no_shcore) == "user32"
    broken = _Lib(shcore=_Lib(SetProcessDpiAwareness=_Fn(exc=OSError())),
                  user32=_Lib(SetProcessDPIAware=_Fn(exc=AttributeError())))
    assert dpi.enable_dpi_awareness(platform="win32", windll=broken) is None
    assert dpi.enable_dpi_awareness(platform="win32", windll=_Lib()) is None  # dll yok


def test_dpi_helpers_do_not_import_tkinter():
    tree = ast.parse(Path(dpi.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add(node.module or "")
    assert not any(n.split(".")[0] == "tkinter" for n in names)


def test_run_gui_enables_dpi_awareness_before_the_window(monkeypatch):
    order: list[str] = []
    monkeypatch.setattr(gui.dpi, "enable_dpi_awareness", lambda: order.append("dpi"))

    class FakeApp:
        def __init__(self):
            order.append("window")

        def run(self):
            order.append("run")

    monkeypatch.setattr(gui, "CollectorApp", FakeApp)
    assert gui.run_gui() == 0
    assert order == ["dpi", "window", "run"]


@pytest.mark.parametrize("dpi_value,expected", [
    (96, 1.0), (120, 1.25), (144, 1.5), (192, 2.0), (72, 1.0), (1000, 4.0),
    (None, 1.0), ("bozuk", 1.0), (float("nan"), 1.0),
])
def test_scale_from_dpi(dpi_value, expected):
    assert dpi.scale_from_dpi(dpi_value) == expected


def test_scaled_rounds_and_never_loses_a_line():
    assert gui_theme.scaled(1, 1.25) == 1 and gui_theme.scaled(1, 1.5) == 2
    assert gui_theme.scaled(1, 2.0) == 2 and gui_theme.scaled(0, 2.0) == 0
    assert gui_theme.scaled(10, 1.25) == 13 and gui_theme.scaled(-10, 1.25) == -13
    assert gui_theme.scaled(232, 1.25) == 290


@pytest.mark.parametrize("factor", [1.0, 1.25, 1.5, 2.0])
def test_layout_keeps_its_proportions_at_every_scale(factor):
    """%100/%125/%150/%200: her tasarım ölçüsü aynı katsayıyla büyür → oranlar korunur (±1 px
    yuvarlama)."""
    sizes = [gui_theme.WINDOW_SIZE[0], gui_theme.WINDOW_SIZE[1], gui_theme.TOPBAR_H,
             gui_theme.LIVE_W, gui_theme.ASIDE_W, gui_theme.CARD_H, gui_theme.STEPBAR_H]
    for value in sizes:
        assert abs(gui_theme.scaled(value, factor) - value * factor) <= 0.5
    w = gui_theme.scaled(gui_theme.WINDOW_SIZE[0], factor)
    aside = gui_theme.scaled(gui_theme.ASIDE_W, factor)
    assert abs(aside / w - gui_theme.ASIDE_W / gui_theme.WINDOW_SIZE[0]) < 0.002


def test_px_follows_the_installed_scale():
    before = gui_theme.get_scale()
    try:
        gui_theme.set_scale(1.25)
        assert gui_theme.px(232) == 290 and gui_theme.pxf(2) == 2.5
        gui_theme.set_scale(0.5)  # 96 dpi altına küçülmez
        assert gui_theme.get_scale() == 1.0

        class Root:
            def winfo_fpixels(self, what):
                assert what == "1i"
                return 144.0

        assert gui_theme.install_scale(Root()) == 1.5 and gui_theme.px(100) == 150

        class Broken:
            def winfo_fpixels(self, what):
                raise RuntimeError

        assert gui_theme.install_scale(Broken()) == 1.0
    finally:
        gui_theme.set_scale(before)


@pytest.mark.parametrize("factor", [1.0, 1.25, 1.5, 2.0])
def test_window_fits_a_large_screen_at_full_size(factor):
    size, minimum = gui_theme.window_geometry(factor, (3840, 2160))
    assert size == (gui_theme.scaled(960, factor), gui_theme.scaled(600, factor))
    assert minimum == (gui_theme.scaled(900, factor), gui_theme.scaled(560, factor))


def test_window_is_never_larger_than_the_screen():
    # 1366×728 dizüstü (görev çubuğu hariç) %150: hedef 1440×900 sığmaz
    size, minimum = gui_theme.window_geometry(1.5, (1366, 728))
    assert size[0] <= 1366 and size[1] <= 728 - 40
    assert minimum[0] <= size[0] and minimum[1] <= size[1]
    # alan bilinmiyorsa ölçeklenmiş hedef
    assert gui_theme.window_geometry(1.25, None)[0] == (1200, 750)
