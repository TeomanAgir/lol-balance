"""Pencere teması (UI CHANGES madde 7) — site paleti, yazı tipleri, Canvas ile çizilen parçalar.

tkinter bu modülde de YALNIZ fonksiyon/metot gövdelerinde import edilir (modül düzeyinde
değil): `import collector.gui_theme` ekransız bir CI'da da çalışır. Köşe kesikleri, eğik
kenarlı ana düğme ve durum çipleri `Canvas` ile çizilir (tkinter'da clip-path yok);
hedef maketin birebir pikseli değil, düzeni + renk dili + hiyerarşisidir.
"""

from __future__ import annotations

from typing import Any, Callable, Optional, Sequence

from .gui_model import (
    TONE_BLUE,
    TONE_BRASS,
    TONE_GREEN,
    TONE_MUTED,
    TONE_RED,
    TONE_TEXT,
    CardView,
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

#: Pencere ölçüleri (maket 960×600).
WINDOW_SIZE = (960, 600)
MIN_SIZE = (900, 560)
TOPBAR_H = 76
LIVE_W = 232
ASIDE_W = 264
CARD_H = 62
CARD_NOTCH = 14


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
    iken tıklama YOK SAYILIR (Label tıklamayı kendisi engellemez)."""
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
        padx=padx, pady=pady, cursor="hand2", disabledforeground=DIM,
        highlightthickness=1, highlightbackground=colors["border"], highlightcolor=colors["border"],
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
        self.canvas = tk.Canvas(parent, width=LIVE_W, height=TOPBAR_H, bg=SURFACE,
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
        w, h, slant = LIVE_W, TOPBAR_H, 30
        points = (0, 0, w, 0, w - slant, h, 0, h)
        if running:
            # durdur hâli: çerçeveli (zemin yüzey), pirinç metin
            c.create_polygon(1, 1, w - 1, 1, w - slant - 1, h - 1, 1, h - 1,
                             fill=SURFACE_2, outline=BRASS if enabled else BRASS_DARK, width=2)
            fg = BRASS if enabled else BRASS_DARK
        else:
            c.create_polygon(*points, fill=BRASS if enabled else BRASS_DARK, outline="")
            fg = BG if enabled else SURFACE_2
        text_w = self.fonts.live.measure(text)
        icon = 16
        total = icon + 10 + text_w
        x0 = max(12, (w - slant + 4 - total) // 2)
        cy = h // 2
        if running:
            c.create_rectangle(x0, cy - 7, x0 + 14, cy + 7, fill=fg, outline="")
        else:
            c.create_polygon(x0, cy - 9, x0 + 15, cy, x0, cy + 9, fill=fg, outline="")
        c.create_text(x0 + icon + 10, cy, text=text, anchor="w", fill=fg, font=self.fonts.live)
        c.configure(cursor="hand2" if enabled else "arrow")


class IconButton:
    """Üst çubuktaki kare/dikdörtgen çerçeveli Canvas düğmesi (dil, Ayarlar)."""

    def __init__(self, parent: Any, fonts: Fonts, command: Callable[[], None], *,
                 width: int, kind: str):
        import tkinter as tk

        self.fonts = fonts
        self.command = command
        self.kind = kind
        self.width = width
        self.canvas = tk.Canvas(parent, width=width, height=44, bg=SURFACE,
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
        c.create_rectangle(0, 0, self.width - 1, 43, outline=border, fill=SURFACE)
        if self.kind == "lang":
            # küre simgesi + dil kodu
            cx, cy, r = 20, 22, 8
            c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=fg, width=1.5)
            c.create_line(cx - r, cy, cx + r, cy, fill=fg, width=1.2)
            c.create_oval(cx - 3, cy - r, cx + 3, cy + r, outline=fg, width=1.2)
            c.create_text(cx + r + 7, cy, text=label, anchor="w", fill=fg, font=self.fonts.lang)
        else:
            # ayar (sürgü) simgesi
            cx, cy = self.width // 2, 22
            c.create_line(cx - 8, cy - 5, cx + 2, cy - 5, fill=fg, width=1.6)
            c.create_line(cx + 6, cy - 5, cx + 8, cy - 5, fill=fg, width=1.6)
            c.create_oval(cx + 1, cy - 8, cx + 7, cy - 2, outline=fg, width=1.6)
            c.create_line(cx - 8, cy + 5, cx - 4, cy + 5, fill=fg, width=1.6)
            c.create_line(cx + 2, cy + 5, cx + 8, cy + 5, fill=fg, width=1.6)
            c.create_oval(cx - 5, cy + 2, cx + 1, cy + 8, outline=fg, width=1.6)
        c.configure(cursor="hand2" if enabled else "arrow")


# --------------------------------------------------------------------------- #
# Maç kartı (sağ üst köşesi kesik)
# --------------------------------------------------------------------------- #


def draw_card(canvas: Any, view: CardView, width: int, fonts: Fonts, *, bg: str = BG) -> None:
    """Kartı `canvas` üzerine (yeniden) çizer: sonuç + süre·zaman | başlık + grup | çip."""
    c = canvas
    c.delete("all")
    w = max(320, int(width))
    h = CARD_H
    n = CARD_NOTCH
    c.configure(bg=bg)
    c.create_polygon(0, 0, w - n - 1, 0, w - 1, n, w - 1, h - 1, 0, h - 1,
                     fill=SURFACE, outline=LINE)
    left = 16
    c.create_text(left, 21, text=view.result, anchor="w", fill=TONE_FG[view.result_tone],
                  font=fonts.result)
    c.create_text(left, 42, text=view.meta, anchor="w", fill=MUTED, font=fonts.small)
    # çip (sağda)
    chip_w = fonts.chip.measure(view.chip) + 20
    chip_x1 = w - 16
    chip_x0 = chip_x1 - chip_w
    c.create_rectangle(chip_x0, h // 2 - 12, chip_x1, h // 2 + 12,
                       outline=TONE_BORDER[view.chip_tone], fill=SURFACE)
    c.create_text((chip_x0 + chip_x1) // 2, h // 2, text=view.chip,
                  fill=TONE_FG[view.chip_tone], font=fonts.chip)
    # orta sütun (başlık + grup), çipe değmeden kırpılır
    mid = left + 120
    room = max(40, chip_x0 - 16 - mid)
    c.create_text(mid, 21, text=elide(view.title, fonts.body_bold, room), anchor="w",
                  fill=TEXT, font=fonts.body_bold)
    c.create_text(mid, 42, text=elide(view.group, fonts.small, room), anchor="w",
                  fill=MUTED, font=fonts.small)


def elide(text: str, font: Any, width: int) -> str:
    """Genişliğe sığmayan metni `…` ile kısaltır (kesik/taşan metin olmasın)."""
    if font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text + "…"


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
                    gripcount=0, arrowsize=12, relief="flat")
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
