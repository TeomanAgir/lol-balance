"""Pencere teması (UI CHANGES madde 7) — site paleti, yazı tipleri, Canvas ile çizilen parçalar.

tkinter bu modülde de YALNIZ fonksiyon/metot gövdelerinde import edilir (modül düzeyinde
değil): `import collector.gui_theme` ekransız bir CI'da da çalışır. Köşe kesikleri, eğik
kenarlı ana düğme ve durum çipleri `Canvas` ile çizilir (tkinter'da clip-path yok);
hedef maketin birebir pikseli değil, düzeni + renk dili + hiyerarşisidir.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Optional, Sequence

from .dpi import scale_from_dpi
from .gui_model import (
    STATE_ACTIVE,
    STATE_DONE,
    TONE_BLUE,
    TONE_BRASS,
    TONE_GREEN,
    TONE_MUTED,
    TONE_RED,
    TONE_TEXT,
    CardView,
    StepState,
)

#: Site paleti (webui ile aynı).
BG = "#0a1018"
SURFACE = "#121c28"
SURFACE_2 = "#182534"
ASIDE = "#0e1722"
LINE = "#24344a"
TEXT = "#e8edf4"
MUTED = "#8fa3b8"
DIM = "#4d5e72"  # kilitli düğme metni
BRASS = "#c8a15a"
BRASS_DARK = "#8a6f3e"
BRASS_HOVER = "#e3c283"
BLUE = "#3b82d9"
BLUE_TEXT = "#6aa5ec"
RED = "#d9524a"
RED_TEXT = "#ec7f77"
RED_BORDER = "#7a3530"
GREEN = "#4caf7d"
GREEN_BORDER = "#2f6b4f"

TONE_FG = {
    TONE_TEXT: TEXT,
    TONE_MUTED: MUTED,
    TONE_BRASS: BRASS,
    TONE_BLUE: BLUE_TEXT,
    TONE_RED: RED_TEXT,
    TONE_GREEN: GREEN,
}
TONE_BORDER = {
    TONE_TEXT: LINE,
    TONE_MUTED: LINE,
    TONE_BRASS: BRASS_DARK,
    TONE_BLUE: BLUE,
    TONE_RED: RED_BORDER,
    TONE_GREEN: GREEN_BORDER,
}

HEAD_FAMILIES = ("Bahnschrift", "Arial Narrow")
BODY_FAMILIES = ("Segoe UI",)
MONO_FAMILIES = ("Cascadia Mono", "Consolas", "Courier New")

#: Pencere ölçüleri — TASARIM pikselleri (96 dpi = Windows %100; maket 960×600). Ekrana
#: giden her piksel ölçüsü `px()` ile ölçeklenir; burada ham değer tutulur.
WINDOW_SIZE = (960, 600)
MIN_SIZE = (900, 560)
TOPBAR_H = 76
LIVE_W = 232
ASIDE_W = 264
CARD_H = 62
CARD_NOTCH = 14
STEPBAR_H = 52
STEP_GAP = 30
STEP_NOTCH = 10
#: Pencere başlık çubuğu + çerçeve payı (kullanılabilir alandan düşülür).
WINDOW_CHROME = (16, 40)

# --------------------------------------------------------------------------- #
# DPI ölçeği (2026-12-04 bulanıklık düzeltmesi)
# --------------------------------------------------------------------------- #
#
# Süreç DPI-farkındadır (`dpi.enable_dpi_awareness`, Tk kökünden önce). Yazı tipleri PUNTO
# cinsindendir — Tk onları kendisi ölçekler. Piksel cinsinden her ölçü (pencere, Canvas
# çizimleri, dolgu/aralık, çerçeve kalınlığı, sabit genişlik) TEK katsayıyla çarpılır:
# `scale = dpi / 96`, kökten bir kez okunur (`install_scale`). %100/%125/%150/%200'de düzen
# aynı oranda kalır.

_scale = 1.0


def scaled(value: float, factor: float) -> int:
    """`value × factor`, yarım yukarı yuvarlanır; pozitif ölçü 0'a düşmez (1 px çizgi kaybolmaz).
    Saf — tkinter'sız test edilir."""
    if value == 0:
        return 0
    result = int(math.floor(abs(value) * factor + 0.5))
    result = max(1, result)
    return result if value > 0 else -result


def set_scale(factor: float) -> float:
    global _scale
    _scale = max(1.0, float(factor))
    return _scale


def get_scale() -> float:
    return _scale


def px(value: float) -> int:
    """Tasarım pikselini (96 dpi) ekrandaki piksele çevirir."""
    return scaled(value, _scale)


def pxf(value: float) -> float:
    """Kesirli Canvas ölçüleri (çizgi kalınlığı) için."""
    return value * _scale


def install_scale(root: Any) -> float:
    """Ölçeği kökün gerçek dpi'sından okur ve kurar (`winfo_fpixels('1i')` = dpi)."""
    try:
        dpi = root.winfo_fpixels("1i")
    except Exception:  # noqa: BLE001
        dpi = None
    return set_scale(scale_from_dpi(dpi))


def window_geometry(
    factor: float, available: Optional[tuple[int, int]]
) -> tuple[tuple[int, int], tuple[int, int]]:
    """`(başlangıç boyutu, en küçük boyut)`: ölçeklenmiş hedef ile ekranın kullanılabilir
    alanının (başlık çubuğu payı düşülerek) küçüğü — pencere ekrandan büyük açılmaz. Saf."""
    width, height = (scaled(v, factor) for v in WINDOW_SIZE)
    min_w, min_h = (scaled(v, factor) for v in MIN_SIZE)
    if available:
        room_w = max(1, available[0] - scaled(WINDOW_CHROME[0], factor))
        room_h = max(1, available[1] - scaled(WINDOW_CHROME[1], factor))
        width, height = min(width, room_w), min(height, room_h)
        min_w, min_h = min(min_w, width), min(min_h, height)
    return (width, height), (min_w, min_h)


def pick_family(available: Sequence[str], preferred: Sequence[str], fallback: str) -> str:
    """Tercih listesinden kurulu ilk yazı tipi; hiçbiri yoksa sistem varsayılanı (saf)."""
    names = {name.casefold() for name in available}
    for family in preferred:
        if family.casefold() in names:
            return family
    return fallback


class Fonts:
    """Kök pencereye bağlı yazı tipi nesneleri (ölçüm için `tkinter.font.Font`)."""

    def __init__(self, root: Any):
        from tkinter import font as tkfont

        families = list(tkfont.families(root))
        default = tkfont.nametofont("TkDefaultFont", root=root).actual("family")
        self.head_family = pick_family(families, HEAD_FAMILIES, default)
        self.body_family = pick_family(families, BODY_FAMILIES, default)
        self.mono_family = pick_family(families, MONO_FAMILIES, "Courier")

        def make(family: str, size: int, weight: str = "normal") -> Any:
            font = tkfont.Font(root=root, family=family, size=size, weight=weight)
            # `Font.__del__` Tcl'e `font delete` gönderir; nesne iş parçacığında çöp toplanırsa
            # Tcl'e yanlış iş parçacığından dokunulur. Yazı tipi yorumlayıcıyla birlikte ölür.
            font.delete_font = False
            return font

        # Punto değerleri (96 dpi'da px ≈ pt × 1.33): maket px'leri yaklaşık karşılanır.
        self.live = make(self.head_family, 15, "bold")
        self.tab = make(self.head_family, 11, "bold")
        self.lang = make(self.head_family, 11, "bold")
        self.avatar = make(self.head_family, 14, "bold")
        self.eyebrow = make(self.head_family, 9, "bold")
        self.h1 = make(self.head_family, 21, "bold")
        self.section = make(self.head_family, 10, "bold")
        self.button = make(self.head_family, 10, "bold")
        self.result = make(self.head_family, 11, "bold")
        self.chip = make(self.head_family, 9, "bold")
        self.body = make(self.body_family, 10)
        self.body_bold = make(self.body_family, 10, "bold")
        self.small = make(self.body_family, 9)
        self.mono = make(self.mono_family, 9)


# --------------------------------------------------------------------------- #
# Düğmeler
# --------------------------------------------------------------------------- #

VARIANT_DEFAULT = "default"  # yüzey-2 zemin, çizgi çerçeve (MAÇLARI TARA)
VARIANT_GHOST = "ghost"  # saydam, soluk metin (Çıkış yap, Vazgeç)
VARIANT_PRIMARY = "primary"  # pirinç zemin (KAYDET VE GİRİŞ YAP)


def flat_button(
    parent: Any,
    text: str,
    command: Callable[[], None],
    fonts: Fonts,
    *,
    variant: str = VARIANT_DEFAULT,
    bg: Optional[str] = None,
    padx: int = 16,
    pady: int = 9,
    font: Any = None,
) -> Any:
    """Düz düğme (tk.Label): 1 px çerçeve, üstüne gelince pirinç çerçeve. `state="disabled"`
    iken tıklama YOK SAYILIR (Label tıklamayı kendisi engellemez). `padx`/`pady` tasarım
    pikselidir (ölçeklenir)."""
    import tkinter as tk

    parent_bg = bg or SURFACE
    if variant == VARIANT_PRIMARY:
        colors = dict(bg=BRASS, fg=BG, border=BRASS, hover=BRASS_HOVER)
    elif variant == VARIANT_GHOST:
        colors = dict(bg=parent_bg, fg=MUTED, border=LINE, hover=BRASS_DARK)
    else:
        colors = dict(bg=SURFACE_2, fg=TEXT, border=LINE, hover=BRASS_DARK)
    label = tk.Label(
        parent, text=text, bg=colors["bg"], fg=colors["fg"], font=font or fonts.button,
        padx=px(padx), pady=px(pady), cursor="hand2", disabledforeground=DIM,
        highlightthickness=px(1), highlightbackground=colors["border"],
        highlightcolor=colors["border"],
    )

    def enabled() -> bool:
        return str(label["state"]) != "disabled"

    def on_click(_event: Any = None) -> None:
        if enabled():
            command()

    def on_enter(_event: Any = None) -> None:
        if enabled():
            label.configure(highlightbackground=colors["hover"])

    def on_leave(_event: Any = None) -> None:
        label.configure(highlightbackground=colors["border"])

    label.bind("<Button-1>", on_click)
    label.bind("<Enter>", on_enter)
    label.bind("<Leave>", on_leave)
    return label


def set_enabled(widget: Any, enabled: bool) -> None:
    try:
        widget.configure(state="normal" if enabled else "disabled",
                         cursor="hand2" if enabled else "arrow")
    except Exception:  # noqa: BLE001 — pencere kapanırken widget yok olabilir
        pass


class LiveButton:
    """Üst çubuğun eğik kenarlı ana düğmesi (Canvas). Çalışırken çerçeveli "DURDUR" hâli."""

    def __init__(self, parent: Any, fonts: Fonts, command: Callable[[], None]):
        import tkinter as tk

        self.fonts = fonts
        self.command = command
        self.canvas = tk.Canvas(parent, width=px(LIVE_W), height=px(TOPBAR_H), bg=SURFACE,
                                highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.bind("<Button-1>", self._click)
        self.text = ""
        self.running = False
        self.enabled = True

    def _click(self, _event: Any = None) -> None:
        if self.enabled:
            self.command()

    def __getitem__(self, key: str) -> Any:  # `app.buttons[JOB_LIVE]["state"]` uyumu
        if key == "state":
            return "normal" if self.enabled else "disabled"
        if key == "text":
            return self.text
        return self.canvas[key]

    def draw(self, text: str, *, running: bool, enabled: bool) -> None:
        self.text, self.running, self.enabled = text, running, enabled
        c = self.canvas
        c.delete("all")
        w, h, slant = px(LIVE_W), px(TOPBAR_H), px(30)
        b = px(1)
        points = (0, 0, w, 0, w - slant, h, 0, h)
        if running:
            # durdur hâli: çerçeveli (zemin yüzey), pirinç metin
            c.create_polygon(b, b, w - b, b, w - slant - b, h - b, b, h - b,
                             fill=SURFACE_2, outline=BRASS if enabled else BRASS_DARK,
                             width=px(2))
            fg = BRASS if enabled else BRASS_DARK
        else:
            c.create_polygon(*points, fill=BRASS if enabled else BRASS_DARK, outline="")
            fg = BG if enabled else SURFACE_2
        text_w = self.fonts.live.measure(text)
        icon, space = px(16), px(10)
        total = icon + space + text_w
        x0 = max(px(12), (w - slant + px(4) - total) // 2)
        cy = h // 2
        if running:
            c.create_rectangle(x0, cy - px(7), x0 + px(14), cy + px(7), fill=fg, outline="")
        else:
            c.create_polygon(x0, cy - px(9), x0 + px(15), cy, x0, cy + px(9), fill=fg,
                             outline="")
        c.create_text(x0 + icon + space, cy, text=text, anchor="w", fill=fg,
                      font=self.fonts.live)
        c.configure(cursor="hand2" if enabled else "arrow")


class IconButton:
    """Üst çubuktaki kare/dikdörtgen çerçeveli Canvas düğmesi (dil, Ayarlar)."""

    def __init__(self, parent: Any, fonts: Fonts, command: Callable[[], None], *,
                 width: int, kind: str):
        import tkinter as tk

        self.fonts = fonts
        self.command = command
        self.kind = kind
        self.width = px(width)  # `width` tasarım pikseli
        self.height = px(44)
        self.canvas = tk.Canvas(parent, width=self.width, height=self.height, bg=SURFACE,
                                highlightthickness=0, bd=0, cursor="hand2")
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Enter>", lambda _e: self._hover(True))
        self.canvas.bind("<Leave>", lambda _e: self._hover(False))
        self.enabled = True
        self.label = ""
        self._hovered = False

    def __getitem__(self, key: str) -> Any:
        if key == "state":
            return "normal" if self.enabled else "disabled"
        if key == "text":
            return self.label
        return self.canvas[key]

    def _click(self, _event: Any = None) -> None:
        if self.enabled:
            self.command()

    def _hover(self, on: bool) -> None:
        self._hovered = on
        self.draw(self.label, enabled=self.enabled)

    def draw(self, label: str = "", *, enabled: bool = True) -> None:
        self.label, self.enabled = label, enabled
        c = self.canvas
        c.delete("all")
        border = BRASS_DARK if (self._hovered and enabled) else LINE
        fg = TEXT if enabled else DIM
        b = px(1)
        c.create_rectangle(0, 0, self.width - b, self.height - b, outline=border, fill=SURFACE,
                           width=b)
        cy = self.height // 2
        if self.kind == "lang":
            # küre simgesi + dil kodu
            cx, r = px(20), px(8)
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=fg, width=pxf(1.5))
            c.create_line(cx - r, cy, cx + r, cy, fill=fg, width=pxf(1.2))
            c.create_oval(cx - px(3), cy - r, cx + px(3), cy + r, outline=fg, width=pxf(1.2))
            c.create_text(cx + r + px(7), cy, text=label, anchor="w", fill=fg,
                          font=self.fonts.lang)
        else:
            # ayar (sürgü) simgesi
            cx, w = self.width // 2, pxf(1.6)
            c.create_line(cx - px(8), cy - px(5), cx + px(2), cy - px(5), fill=fg, width=w)
            c.create_line(cx + px(6), cy - px(5), cx + px(8), cy - px(5), fill=fg, width=w)
            c.create_oval(cx + px(1), cy - px(8), cx + px(7), cy - px(2), outline=fg, width=w)
            c.create_line(cx - px(8), cy + px(5), cx - px(4), cy + px(5), fill=fg, width=w)
            c.create_line(cx + px(2), cy + px(5), cx + px(8), cy + px(5), fill=fg, width=w)
            c.create_oval(cx - px(5), cy + px(2), cx + px(1), cy + px(8), outline=fg, width=w)
        c.configure(cursor="hand2" if enabled else "arrow")


# --------------------------------------------------------------------------- #
# Maç kartı (sağ üst köşesi kesik)
# --------------------------------------------------------------------------- #


def draw_card(canvas: Any, view: CardView, width: int, fonts: Fonts, *, bg: str = BG) -> None:
    """Kartı `canvas` üzerine (yeniden) çizer: sonuç + süre·zaman | başlık + grup | çip."""
    c = canvas
    c.delete("all")
    w = max(px(320), int(width))
    h = px(CARD_H)
    n = px(CARD_NOTCH)
    b = px(1)
    c.configure(bg=bg)
    c.create_polygon(0, 0, w - n - b, 0, w - b, n, w - b, h - b, 0, h - b,
                     fill=SURFACE, outline=LINE, width=b)
    left = px(16)
    top_y, bottom_y = px(21), px(42)
    c.create_text(left, top_y, text=view.result, anchor="w", fill=TONE_FG[view.result_tone],
                  font=fonts.result)
    c.create_text(left, bottom_y, text=view.meta, anchor="w", fill=MUTED, font=fonts.small)
    # çip (sağda)
    chip_w = fonts.chip.measure(view.chip) + px(20)
    chip_x1 = w - px(16)
    chip_x0 = chip_x1 - chip_w
    c.create_rectangle(chip_x0, h // 2 - px(12), chip_x1, h // 2 + px(12),
                       outline=TONE_BORDER[view.chip_tone], fill=SURFACE, width=b)
    c.create_text((chip_x0 + chip_x1) // 2, h // 2, text=view.chip,
                  fill=TONE_FG[view.chip_tone], font=fonts.chip)
    # orta sütun (başlık + grup), çipe değmeden kırpılır
    mid = left + px(120)
    room = max(px(40), chip_x0 - px(16) - mid)
    c.create_text(mid, top_y, text=elide(view.title, fonts.body_bold, room), anchor="w",
                  fill=TEXT, font=fonts.body_bold)
    c.create_text(mid, bottom_y, text=elide(view.group, fonts.small, room), anchor="w",
                  fill=MUTED, font=fonts.small)


def elide(text: str, font: Any, width: int) -> str:
    """Genişliğe sığmayan metni `…` ile kısaltır (kesik/taşan metin olmasın)."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text + "…"


# --------------------------------------------------------------------------- #
# Kurulum ilerleme çubuğu (3 bölme; 2026-12-04 adımlı kurulum)
# --------------------------------------------------------------------------- #


def step_segments(width: int, count: int, gap: int) -> list[tuple[int, int]]:
    """Bölmelerin `(x0, x1)` aralıkları: eşit genişlik, aralarda `gap` (bağlantı çizgisi). Saf."""
    if count <= 0:
        return []
    usable = max(count, int(width) - gap * (count - 1))
    each = usable / count
    segments = []
    for index in range(count):
        x0 = int(round(index * (each + gap)))
        x1 = int(round(index * (each + gap) + each))
        segments.append((x0, x1))
    return segments


def segment_at(x: float, segments: Sequence[tuple[int, int]]) -> Optional[int]:
    """`x` hangi bölmenin üzerinde? (aralıktaysa None.) Saf."""
    for index, (x0, x1) in enumerate(segments):
        if x0 <= x <= x1:
            return index
    return None


class StepBar:
    """Üç bölmeli ilerleme çubuğu (Canvas). Tamamlanan bölme pirinç dolu + onay işareti, etkin
    bölme pirinç çerçeveli, sıradaki soluk; bölmeler arası ince çizgi tamamlandıkça pirinçleşir.
    Tamamlanmış bölmeye tıklamak `on_pick(step)` çağırır (ileri bölme tıklanamaz)."""

    def __init__(self, parent: Any, fonts: Fonts, on_pick: Callable[[int], None], *, bg: str):
        import tkinter as tk

        self.fonts = fonts
        self.on_pick = on_pick
        self.bg = bg
        self.states: list[StepState] = []
        self.canvas = tk.Canvas(parent, height=px(STEPBAR_H), bg=bg, highlightthickness=0,
                                bd=0)
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Motion>", self._motion)

    def _segments(self) -> list[tuple[int, int]]:
        width = max(1, self.canvas.winfo_width())
        return step_segments(width, len(self.states), px(STEP_GAP))

    def _target(self, x: float) -> Optional[StepState]:
        index = segment_at(x, self._segments())
        if index is None or index >= len(self.states):
            return None
        state = self.states[index]
        return state if state.clickable else None

    def _click(self, event: Any) -> None:
        state = self._target(event.x)
        if state is not None:
            self.on_pick(state.step)

    def _motion(self, event: Any) -> None:
        self.canvas.configure(cursor="hand2" if self._target(event.x) is not None else "")

    def draw(self, states: Sequence[StepState]) -> None:
        self.states = list(states)
        self._redraw()

    def _redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        if not self.states:
            return
        h = px(STEPBAR_H)
        b = px(1)
        n = px(STEP_NOTCH)
        cy = h // 2
        segments = self._segments()
        # bağlantı çizgileri (bölmelerin arkasında)
        for index in range(len(segments) - 1):
            done = self.states[index].state == STATE_DONE
            x0, x1 = segments[index][1], segments[index + 1][0]
            c.create_line(x0, cy, x1, cy, fill=BRASS if done else LINE, width=px(2))
        for (x0, x1), state in zip(segments, self.states):
            self._segment(c, x0, x1, h, n, b, cy, state)

    def _segment(self, c: Any, x0: int, x1: int, h: int, n: int, b: int, cy: int,
                 state: StepState) -> None:
        fonts = self.fonts
        if state.state == STATE_DONE:
            fill, outline, width, fg, badge_fg = BRASS, BRASS, b, BG, BG
        elif state.state == STATE_ACTIVE:
            fill, outline, width, fg, badge_fg = SURFACE_2, BRASS, px(2), TEXT, BRASS
        else:
            fill, outline, width, fg, badge_fg = SURFACE, LINE, b, DIM, DIM
        inset = width // 2
        c.create_polygon(x0 + inset, inset, x1 - n - inset, inset, x1 - inset, n,
                         x1 - inset, h - inset - b, x0 + inset, h - inset - b,
                         fill=fill, outline=outline, width=width)
        # numara kutusu / onay işareti
        size = px(24)
        bx0 = x0 + px(14)
        by0 = cy - size // 2
        if state.state == STATE_DONE:
            c.create_line(bx0 + px(5), cy, bx0 + px(10), cy + px(5), bx0 + px(19), cy - px(6),
                          fill=badge_fg, width=pxf(2.4), capstyle="round", joinstyle="round")
        else:
            c.create_rectangle(bx0, by0, bx0 + size, by0 + size, outline=badge_fg, width=b)
            c.create_text(bx0 + size // 2, cy, text=str(state.number), fill=badge_fg,
                          font=fonts.chip)
        text_x = bx0 + size + px(12)
        room = max(px(20), x1 - n - px(8) - text_x)
        c.create_text(text_x, cy, text=elide(state.title, fonts.tab, room), anchor="w",
                      fill=fg, font=fonts.tab)


# --------------------------------------------------------------------------- #
# Kaydırılabilir alan
# --------------------------------------------------------------------------- #


SCROLLBAR_STYLE = "Dark.Vertical.TScrollbar"


def dark_scrollbar(parent: Any, command: Callable[..., Any]) -> Any:
    """Koyu temalı dikey kaydırma çubuğu (ttk "clam"; yerel Windows çubuğu renklenemez).
    `theme_use` yalnız ttk widget'larını etkiler — pencerede başka ttk widget'ı yoktur."""
    from tkinter import ttk

    style = ttk.Style(parent)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    style.configure(SCROLLBAR_STYLE, background=SURFACE_2, troughcolor=BG, bordercolor=BG,
                    lightcolor=SURFACE_2, darkcolor=SURFACE_2, arrowcolor=MUTED,
                    gripcount=0, arrowsize=px(12), relief="flat")
    style.map(SCROLLBAR_STYLE, background=[("active", LINE), ("pressed", BRASS_DARK)])
    return ttk.Scrollbar(parent, orient="vertical", command=command, style=SCROLLBAR_STYLE)


class Scrollable:
    """Canvas + iç Frame; fare tekerleği yalnız imleç alanın üzerindeyken kaydırır."""

    def __init__(self, parent: Any, *, bg: str):
        import tkinter as tk

        self.outer = tk.Frame(parent, bg=bg)
        self.canvas = tk.Canvas(self.outer, bg=bg, highlightthickness=0, bd=0)
        self.scrollbar = dark_scrollbar(self.outer, self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.inner.bind("<Configure>", self._on_inner)
        self.canvas.bind("<Configure>", self._on_canvas)
        self.outer.bind("<Enter>", lambda _e: self._wheel(True))
        self.outer.bind("<Leave>", lambda _e: self._wheel(False))

    def _on_inner(self, _event: Any = None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas(self, event: Any) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)

    def _wheel(self, bind: bool) -> None:
        if bind:
            self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        else:
            self.canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event: Any) -> None:
        if self.canvas.yview() == (0.0, 1.0):
            return
        self.canvas.yview_scroll(int(-event.delta / 120), "units")

    @property
    def width(self) -> int:
        return max(1, self.canvas.winfo_width())
