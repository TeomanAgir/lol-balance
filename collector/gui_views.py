"""Pencerenin görünümleri (UI CHANGES madde 7, "Client" maketi) — widget kurulumu + çizim.

Üst çubuk · ANA SAYFA (durum başlığı, son maçlar, tarama düğmeleri) · MAÇLAR (uzun liste) ·
GÜNLÜK (gömülü log) · sağ panel (GRUPLAR, BAĞLANTI + güncelleme, Çıkış yap) · 3 adımlı kurulum/Ayarlar sayfası.

Burada KARAR yoktur: ne gösterileceği `gui_model`'den, olaylar `gui.CollectorApp`'ten gelir.
tkinter yalnız fonksiyon/metot gövdelerinde import edilir (modül düzeyinde değil). Dil
değişince pencere bu sınıflarla YENİDEN kurulur (metinler kurulumda yazılır).

Piksel ölçüleri (dolgu, aralık, çerçeve, sabit genişlik) TASARIM pikselidir ve `px()` ile
ekran dpi'sına ölçeklenir; yazı tipleri puntodur (Tk ölçekler).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import gui_model as model
from . import gui_theme as theme
from .gui_model import display_upper
from .gui_theme import px
from .i18n import get_language, msg

if TYPE_CHECKING:  # pragma: no cover
    from .gui import CollectorApp

#: Kurulum sayfasındaki açıklama/hata metinlerinin satır genişliği (tasarım pikseli).
SETUP_WRAP = 640


def _label(parent: Any, text: str = "", *, font: Any, fg: str = theme.TEXT,
           bg: str = theme.BG, **kw: Any) -> Any:
    import tkinter as tk

    return tk.Label(parent, text=text, font=font, fg=fg, bg=bg, **kw)


def _section_title(parent: Any, text: str, fonts: theme.Fonts, *, bg: str,
                   rule: bool = False) -> Any:
    """`SON MAÇLAR ────────` biçimli bölüm başlığı."""
    import tkinter as tk

    row = tk.Frame(parent, bg=bg)
    _label(row, display_upper(text), font=fonts.section, fg=theme.MUTED, bg=bg).pack(side="left")
    if rule:
        tk.Frame(row, bg=theme.LINE, height=px(1)).pack(side="left", fill="x", expand=True,
                                                         padx=(px(10), 0), pady=(px(2), 0))
    return row


# --------------------------------------------------------------------------- #
# Üst çubuk
# --------------------------------------------------------------------------- #


class TopBar:
    def __init__(self, app: "CollectorApp", parent: Any):
        import tkinter as tk

        self.app = app
        fonts = app.fonts
        self.frame = tk.Frame(parent, bg=theme.SURFACE, height=px(theme.TOPBAR_H))
        self.frame.pack_propagate(False)
        self.frame.pack(side="top", fill="x")
        tk.Frame(parent, bg=theme.BRASS_DARK, height=px(1)).pack(side="top", fill="x")

        self.live = theme.LiveButton(self.frame, fonts, app.on_live)
        self.live.canvas.pack(side="left")

        self.tabs: dict[str, tuple[Any, Any]] = {}
        nav = tk.Frame(self.frame, bg=theme.SURFACE)
        nav.pack(side="left", fill="y", padx=(px(24), 0))
        for page in model.TABS:
            holder = tk.Frame(nav, bg=theme.SURFACE)
            holder.pack(side="left", fill="y", padx=(0, px(4)))
            label = _label(holder, display_upper(msg(f"gui.tab.{page}")), font=fonts.tab,
                           fg=theme.MUTED, bg=theme.SURFACE, padx=px(14), cursor="hand2")
            label.pack(side="top", fill="both", expand=True)
            underline = tk.Frame(holder, bg=theme.SURFACE, height=px(3))
            underline.pack(side="bottom", fill="x")
            label.bind("<Button-1>", lambda _e, p=page: app.on_tab(p))
            self.tabs[page] = (label, underline)

        right = tk.Frame(self.frame, bg=theme.SURFACE)
        right.pack(side="right", padx=(0, px(20)))
        self.lang = theme.IconButton(right, fonts, app.on_toggle_language, width=64, kind="lang")
        self.lang.canvas.pack(side="left", padx=(0, px(10)))
        self.settings = theme.IconButton(right, fonts, app.on_settings, width=44, kind="settings")
        self.settings.canvas.pack(side="left", padx=(0, px(12)))

        account = tk.Frame(right, bg=theme.SURFACE, highlightthickness=0)
        account.pack(side="left", fill="y")
        tk.Frame(account, bg=theme.LINE, width=px(1)).pack(side="left", fill="y", pady=px(16))
        self.avatar = _label(account, "?", font=fonts.avatar, fg=theme.BRASS, bg=theme.SURFACE_2,
                             width=2, highlightthickness=px(1),
                             highlightbackground=theme.BRASS)
        self.avatar.pack(side="left", padx=(px(12), px(10)), ipady=px(4))
        names = tk.Frame(account, bg=theme.SURFACE)
        names.pack(side="left", fill="y", pady=(px(18), 0))
        self.account_name = _label(names, "", font=fonts.body_bold, bg=theme.SURFACE, anchor="w")
        self.account_name.pack(anchor="w")
        status = tk.Frame(names, bg=theme.SURFACE)
        status.pack(anchor="w")
        self.client_dot = tk.Canvas(status, width=px(8), height=px(8), bg=theme.SURFACE,
                                    highlightthickness=0)
        self.client_dot.pack(side="left", padx=(0, px(6)))
        self.client_text = _label(status, "", font=fonts.small, bg=theme.SURFACE)
        self.client_text.pack(side="left")

    def render(self) -> None:
        app = self.app
        state = app.state
        on_setup = app.page == model.PAGE_SETUP
        self.live.draw(
            display_upper(msg(state.live_button_key())),
            running=state.active == app.JOB_LIVE,
            enabled=state.button_enabled(app.JOB_LIVE) and not on_setup,
        )
        for page, (label, underline) in self.tabs.items():
            active = app.page == page
            tabs_open = not on_setup
            label.configure(fg=theme.TEXT if active else (theme.MUTED if tabs_open else theme.DIM),
                            cursor="hand2" if tabs_open else "arrow")
            underline.configure(bg=theme.BRASS if active else theme.SURFACE)
        self.lang.draw(get_language().upper(), enabled=True)
        self.settings.draw(enabled=app.settings_enabled())
        name = model.account_name(app.session)
        self.account_name.configure(text=name or msg("gui.account.none"))
        self.avatar.configure(text=model.account_initial(name) if name else "–")
        open_ = model.client_running(app.base_config.lol_dir if app.base_config else None)
        color = theme.GREEN if open_ else theme.MUTED
        self.client_dot.delete("all")
        self.client_dot.create_oval(0, 0, px(7), px(7), fill=color, outline="")
        self.client_text.configure(
            text=msg("gui.header.client_open" if open_ else "gui.header.client_closed"), fg=color)


# --------------------------------------------------------------------------- #
# Kart listesi (ana sayfa: son 3 · MAÇLAR: hepsi)
# --------------------------------------------------------------------------- #


class CardList:
    def __init__(self, app: "CollectorApp", parent: Any, *, bg: str, empty_key: str):
        import tkinter as tk

        self.app = app
        self.bg = bg
        self.frame = tk.Frame(parent, bg=bg)
        self.empty = _label(self.frame, msg(empty_key), font=app.fonts.body, fg=theme.MUTED,
                            bg=bg, anchor="w", justify="left")
        self.canvases: list[Any] = []
        self._views: list[model.CardView] = []
        self.frame.bind("<Configure>", lambda _e: self._redraw())

    def show(self, views: list[model.CardView]) -> None:
        import tkinter as tk

        if views == self._views and len(self.canvases) == len(views):
            return
        self._views = list(views)
        for canvas in self.canvases:
            canvas.destroy()
        self.canvases = []
        self.empty.pack_forget()
        if not views:
            self.empty.pack(anchor="w", pady=(px(4), 0))
            return
        for _ in views:
            canvas = tk.Canvas(self.frame, height=px(theme.CARD_H), bg=self.bg,
                               highlightthickness=0, bd=0)
            canvas.pack(fill="x", pady=(0, px(10)))
            self.canvases.append(canvas)
        self._redraw()

    def _redraw(self) -> None:
        width = max(1, self.frame.winfo_width())
        for canvas, view in zip(self.canvases, self._views):
            theme.draw_card(canvas, view, width, self.app.fonts, bg=self.bg)


# --------------------------------------------------------------------------- #
# Sayfalar
# --------------------------------------------------------------------------- #


class HomePage:
    def __init__(self, app: "CollectorApp", parent: Any):
        import tkinter as tk

        self.app = app
        fonts = app.fonts
        self.frame = tk.Frame(parent, bg=theme.BG, padx=px(24), pady=px(20))

        head = tk.Frame(self.frame, bg=theme.BG)
        head.pack(fill="x")
        _label(head, display_upper(msg("gui.home.status")), font=fonts.eyebrow, fg=theme.BRASS
               ).pack(anchor="w")
        self.title = _label(head, "", font=fonts.h1, anchor="w", justify="left")
        self.title.pack(anchor="w", fill="x")
        self.desc = _label(head, "", font=fonts.body, fg=theme.MUTED, anchor="w", justify="left")
        self.desc.pack(anchor="w", fill="x")
        self.head_action = theme.flat_button(head, display_upper(msg("gui.home.go_settings")),
                                             app.on_settings_from_status, fonts, bg=theme.BG)
        head.bind("<Configure>", lambda e: self._wrap(e.width))

        _section_title(self.frame, msg("gui.home.recent"), fonts, bg=theme.BG, rule=True
                       ).pack(fill="x", pady=(px(14), px(10)))
        self.cards = CardList(app, self.frame, bg=theme.BG, empty_key="gui.home.no_matches")
        self.cards.frame.pack(fill="x")

        actions = tk.Frame(self.frame, bg=theme.BG)
        actions.pack(side="bottom", fill="x")
        self.backfill = theme.flat_button(
            actions, "↻  " + display_upper(msg("gui.btn.backfill")), app.on_backfill, fonts,
            bg=theme.BG)
        self.backfill.pack(side="left", padx=(0, px(10)))
        self.first_setup = theme.flat_button(
            actions, "✓  " + display_upper(msg("gui.btn.first_setup")), app.on_first_setup,
            fonts, bg=theme.BG)
        self.first_setup.pack(side="left")

    def _wrap(self, width: int) -> None:
        self.title.configure(wraplength=max(px(200), width))
        self.desc.configure(wraplength=max(px(200), width))

    def render(self) -> None:
        app = self.app
        head = app.current_headline()
        self.title.configure(text=head.title, fg=theme.TONE_FG[head.tone]
                             if head.tone != model.TONE_TEXT else theme.TEXT)
        self.desc.configure(text=head.description)
        if head.settings_action:
            label = "gui.home.relogin" if head.key == "expired" else "gui.home.go_settings"
            self.head_action.configure(text=display_upper(msg(label)))
            theme.set_enabled(self.head_action, app.status_action_enabled())
            if not self.head_action.winfo_manager():
                self.head_action.pack(anchor="w", pady=(px(10), 0))
        else:
            self.head_action.pack_forget()
        self.cards.show(app.card_views(limit=model.RECENT_COUNT))
        theme.set_enabled(self.backfill, app.job_button_enabled(app.JOB_BACKFILL))
        theme.set_enabled(self.first_setup, app.job_button_enabled(app.JOB_FIRST_SETUP))


class MatchesPage:
    def __init__(self, app: "CollectorApp", parent: Any):
        import tkinter as tk

        self.app = app
        self.frame = tk.Frame(parent, bg=theme.BG, padx=px(24), pady=px(20))
        _section_title(self.frame, msg("gui.matches.title"), app.fonts, bg=theme.BG, rule=True
                       ).pack(fill="x", pady=(0, px(6)))
        _label(self.frame, msg("gui.matches.note"), font=app.fonts.small, fg=theme.MUTED,
               anchor="w").pack(fill="x", pady=(0, px(10)))
        self.scroll = theme.Scrollable(self.frame, bg=theme.BG)
        self.scroll.outer.pack(fill="both", expand=True)
        self.cards = CardList(app, self.scroll.inner, bg=theme.BG, empty_key="gui.home.no_matches")
        self.cards.frame.pack(fill="x", padx=(0, px(10)))

    def render(self) -> None:
        self.cards.show(self.app.card_views(limit=None))


class LogPage:
    def __init__(self, app: "CollectorApp", parent: Any):
        import tkinter as tk

        self.frame = tk.Frame(parent, bg=theme.BG, padx=px(24), pady=px(20))
        _section_title(self.frame, msg("gui.log.title"), app.fonts, bg=theme.BG, rule=True
                       ).pack(fill="x", pady=(0, px(10)))
        box = tk.Frame(self.frame, bg=theme.LINE)
        box.pack(fill="both", expand=True)
        inner = tk.Frame(box, bg="#070b11")
        inner.pack(fill="both", expand=True, padx=px(1), pady=px(1))
        self.text = tk.Text(
            inner, wrap="word", state="disabled", bg="#070b11", fg=theme.TEXT,
            insertbackground=theme.TEXT, font=app.fonts.mono, relief="flat", borderwidth=0,
            highlightthickness=0, padx=px(10), pady=px(8), selectbackground=theme.BRASS_DARK,
        )
        scrollbar = theme.dark_scrollbar(inner, self.text.yview)
        self.text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

    def render(self) -> None:
        pass


class Sidebar:
    """Sağ panel: GRUPLAR · BAĞLANTI · Çıkış yap."""

    def __init__(self, app: "CollectorApp", parent: Any):
        import tkinter as tk

        self.app = app
        fonts = app.fonts
        # dış çerçeve = 1 px sol çizgi, iç çerçeve = panel
        self.frame = tk.Frame(parent, bg=theme.LINE, width=px(theme.ASIDE_W))
        self.frame.pack_propagate(False)
        inner = tk.Frame(self.frame, bg=theme.ASIDE, padx=px(18), pady=px(20))
        inner.pack(fill="both", expand=True, padx=(px(1), 0))
        _section_title(inner, msg("gui.groups.title"), fonts, bg=theme.ASIDE
                       ).pack(fill="x", pady=(0, px(10)))
        self.groups = tk.Frame(inner, bg=theme.ASIDE)
        self.groups.pack(fill="x")
        _section_title(inner, msg("gui.conn.title"), fonts, bg=theme.ASIDE
                       ).pack(fill="x", pady=(px(20), px(10)))
        self.conn = tk.Frame(inner, bg=theme.ASIDE)
        self.conn.pack(fill="x")
        self._build_update(inner)
        self.logout = theme.flat_button(inner, "↩  " + msg("gui.account.logout"),
                                        app.on_logout, fonts, variant=theme.VARIANT_GHOST,
                                        bg=theme.ASIDE, font=fonts.body, pady=11)
        self.logout.pack(side="bottom", fill="x")
        self._groups_key: Any = None
        self._conn_key: Any = None
        self._update_key: Any = None

    def _build_update(self, parent: Any) -> None:
        """Güncelleme paneli (BAĞLANTI'nın altında): not/onay/ilerleme/hata metni, ilerleme
        çubuğu, ana düğme ("Yeni sürüm X — Güncelle" / onayda "Güncelle"), ikincil düğme
        (Vazgeç / İptal / Kapat) ve hata durumunda "Elle indir" bağlantısı."""
        import tkinter as tk

        app, fonts = self.app, self.app.fonts
        wrap = px(theme.ASIDE_W - 40)
        self.update_box = tk.Frame(parent, bg=theme.ASIDE)
        self.update_box.pack(fill="x", pady=(px(2), 0))
        self.update_text = _label(self.update_box, "", font=fonts.small, fg=theme.MUTED,
                                  bg=theme.ASIDE, anchor="w", justify="left", wraplength=wrap)
        self.update_bar = tk.Canvas(self.update_box, height=px(4), bg=theme.LINE,
                                    highlightthickness=0, bd=0)
        self.update_bar.bind("<Configure>", lambda _e: self._draw_update_bar())
        self._update_fraction: Any = None
        # tek satır: [ana düğme (genişler)] [ikincil] ... [Elle indir]
        self.update_row = tk.Frame(self.update_box, bg=theme.ASIDE)
        self.update_primary = theme.flat_button(
            self.update_row, "", app.on_update_primary, fonts, variant=theme.VARIANT_PRIMARY,
            bg=theme.ASIDE, font=fonts.small, padx=10, pady=6)
        self.update_primary.configure(wraplength=wrap, justify="center")
        self.update_secondary = theme.flat_button(
            self.update_row, "", app.on_update_secondary, fonts, variant=theme.VARIANT_GHOST,
            bg=theme.ASIDE, font=fonts.small, padx=10, pady=5)
        self.update_manual = _label(
            self.update_row, msg("gui.update.manual"), fg=theme.BRASS, bg=theme.ASIDE,
            font=(fonts.small.actual("family"), fonts.small.actual("size"), "underline"),
            cursor="hand2")
        self.update_manual.bind("<Button-1>", lambda _e: self.app.open_releases())

    def _draw_update_bar(self) -> None:
        bar = self.update_bar
        bar.delete("all")
        if self._update_fraction is None:
            return
        width = max(1, bar.winfo_width())
        bar.create_rectangle(0, 0, int(width * self._update_fraction), px(4),
                             fill=theme.BRASS, outline="")

    def _render_update(self, panel: model.UpdatePanel) -> None:
        if panel == self._update_key:
            return
        self._update_key = panel
        widgets = (self.update_text, self.update_bar, self.update_primary, self.update_row,
                   self.update_secondary, self.update_manual)
        for widget in widgets:  # sırayı korumak için hepsi kaldırılıp gerekenler dizilir
            widget.pack_forget()
        if not panel.visible:
            return
        if panel.text:
            self.update_text.configure(text=panel.text, fg=theme.TONE_FG[panel.tone])
            self.update_text.pack(fill="x", pady=(0, px(6)))
        self._update_fraction = panel.progress
        if panel.progress is not None:
            self.update_bar.pack(fill="x", pady=(0, px(8)))
            self._draw_update_bar()
        if panel.primary or panel.secondary or panel.manual_link:
            self.update_row.pack(fill="x")
        if panel.primary:
            self.update_primary.configure(text=panel.primary)
            self.update_primary.pack(side="left", fill="x", expand=True)
        if panel.secondary:
            self.update_secondary.configure(text=panel.secondary)
            self.update_secondary.pack(side="left", padx=(px(6) if panel.primary else 0, 0))
        if panel.manual_link:
            self.update_manual.pack(side="right")

    def render(self) -> None:
        app = self.app
        items = model.group_items(app.groups, app.session)
        enabled = app.groups_selectable()
        key = (tuple(items), enabled)
        if key != self._groups_key:
            self._groups_key = key
            self._draw_groups(items, enabled)
        rows = app.connection_rows()
        if rows != self._conn_key:
            self._conn_key = rows
            self._draw_conn(rows)
        self._render_update(app.update_panel())
        theme.set_enabled(self.logout, app.session is not None and app.logout_enabled())

    def _draw_groups(self, items: list[model.GroupItem], enabled: bool) -> None:
        import tkinter as tk

        fonts = self.app.fonts
        for child in self.groups.winfo_children():
            child.destroy()
        if not items:
            _label(self.groups, msg("gui.account.groups_none"), font=fonts.small, fg=theme.MUTED,
                   bg=theme.ASIDE, anchor="w", justify="left",
                   wraplength=px(theme.ASIDE_W - 40)).pack(fill="x")
            return
        for item in items:
            border = theme.BRASS if item.selected else theme.LINE
            bg = theme.SURFACE_2 if item.selected else theme.ASIDE
            box = tk.Frame(self.groups, bg=bg, highlightthickness=px(1),
                           highlightbackground=border, padx=px(12), pady=px(8),
                           cursor="hand2" if enabled else "arrow")
            box.pack(fill="x", pady=(0, px(6)))
            mark = tk.Canvas(box, width=px(12), height=px(12), bg=bg, highlightthickness=0)
            mark.pack(side="left", padx=(0, px(10)))
            if item.selected:
                mark.create_polygon(px(6), 0, px(12), px(6), px(6), px(12), 0, px(6),
                                    fill=theme.BRASS, outline="")
            else:
                mark.create_polygon(px(6), px(2), px(10), px(6), px(6), px(10), px(2), px(6),
                                    fill="", outline=theme.MUTED)
            texts = tk.Frame(box, bg=bg)
            texts.pack(side="left", fill="x", expand=True)
            room = px(theme.ASIDE_W - 36 - 24 - 22)
            title = _label(texts, theme.elide(item.label, fonts.body_bold, room),
                           font=fonts.body_bold, fg=theme.TEXT if enabled else theme.MUTED,
                           bg=bg, anchor="w")
            title.pack(fill="x")
            sub = _label(texts, theme.elide(item.subtitle, fonts.small, room), font=fonts.small,
                         fg=theme.MUTED, bg=bg, anchor="w")
            sub.pack(fill="x")
            if enabled and not item.selected:
                for widget in (box, mark, texts, title, sub):
                    widget.bind("<Button-1>", lambda _e, gid=item.id: self.app.on_select_group(gid))

    def _draw_conn(self, rows: list[model.ConnectionRow]) -> None:
        import tkinter as tk

        fonts = self.app.fonts
        for child in self.conn.winfo_children():
            child.destroy()
        for row in rows:
            line = tk.Frame(self.conn, bg=theme.ASIDE)
            line.pack(fill="x", pady=(0, px(8)))
            _label(line, row.label, font=fonts.small, bg=theme.ASIDE).pack(side="left")
            _label(line, row.value, font=fonts.small, fg=theme.TONE_FG[row.tone],
                   bg=theme.ASIDE).pack(side="right")


# --------------------------------------------------------------------------- #
# Kurulum / Ayarlar sayfası — 3 ADIM (LoL klasörü · Cihaz · Hesap) + ilerleme çubuğu
# --------------------------------------------------------------------------- #


def _show(widget: Any, visible: bool, **pack: Any) -> None:
    """`pack`/`pack_forget` — yalnız durum değişince (titreme yok)."""
    if visible:
        if not widget.winfo_manager():
            widget.pack(**pack)
    elif widget.winfo_manager():
        widget.pack_forget()


class SetupPage:
    """Pencere içi adımlı kurulum. Üç adımın alanları HEP vardır (yalnız etkin adımın çerçevesi
    görünür): adımlar arasında girilenler kaybolmaz. Hatalar alanın ALTINDA yazar (popup yok);
    kaydırma yoktur — her adım varsayılan pencerede sığar."""

    def __init__(self, app: "CollectorApp", parent: Any):
        import tkinter as tk

        self.app = app
        fonts = app.fonts
        wrap = px(SETUP_WRAP)
        self.frame = tk.Frame(parent, bg=theme.BG)
        body = tk.Frame(self.frame, bg=theme.BG, padx=px(40), pady=px(14))
        body.pack(fill="both", expand=True)
        self.body = body

        # --- üst: kip başlığı + "Adım 2 / 3" ---
        head = tk.Frame(body, bg=theme.BG)
        head.pack(fill="x")
        self.eyebrow = _label(head, "", font=fonts.eyebrow, fg=theme.BRASS, anchor="w")
        self.eyebrow.pack(side="left")
        self.counter = _label(head, "", font=fonts.eyebrow, fg=theme.MUTED, anchor="e")
        self.counter.pack(side="right")
        # --- ilerleme çubuğu ---
        self.stepbar = theme.StepBar(body, fonts, app.on_setup_step, bg=theme.BG)
        self.stepbar.canvas.pack(fill="x", pady=(px(6), px(12)))
        # --- adım başlığı + açıklama ---
        self.heading = _label(body, "", font=fonts.h1, anchor="w")
        self.heading.pack(anchor="w")
        self.intro = _label(body, "", font=fonts.body, fg=theme.MUTED, anchor="w",
                            justify="left", wraplength=wrap)
        self.intro.pack(anchor="w", fill="x", pady=(px(2), px(10)))

        # --- düğmeler (altta): Geri | ... Vazgeç  İLERİ / bitir ---
        buttons = tk.Frame(body, bg=theme.BG)
        buttons.pack(side="bottom", fill="x", pady=(px(10), 0))
        buttons.columnconfigure(1, weight=1)
        self.back = theme.flat_button(buttons, "←  " + display_upper(msg("gui.setup.back")),
                                      app.on_setup_back, fonts, variant=theme.VARIANT_GHOST,
                                      bg=theme.BG, padx=18, pady=10)
        self.back.grid(row=0, column=0, sticky="w")
        self.cancel = theme.flat_button(buttons, display_upper(msg("gui.setup.cancel")),
                                        app.on_setup_cancel, fonts, variant=theme.VARIANT_GHOST,
                                        bg=theme.BG, padx=18, pady=10)
        self.cancel.grid(row=0, column=2, sticky="e", padx=(0, px(10)))
        self.primary = theme.flat_button(buttons, "", app.on_setup_primary, fonts,
                                         variant=theme.VARIANT_PRIMARY, bg=theme.BG, padx=22,
                                         pady=10)
        self.primary.grid(row=0, column=3, sticky="e")
        self.form_error = _label(body, "", font=fonts.small, fg=theme.RED_TEXT, anchor="w",
                                 justify="left", wraplength=wrap)
        self.form_error.pack(side="bottom", fill="x")

        self.entries: dict[str, Any] = {}
        self.errors: dict[str, Any] = {}
        self.field_rows: dict[str, Any] = {}
        content = tk.Frame(body, bg=theme.BG)
        content.pack(fill="both", expand=True)
        self.steps: dict[int, Any] = {step: tk.Frame(content, bg=theme.BG)
                                      for step in model.STEPS}

        # --- 1. adım: LoL klasörü + Gözat ---
        step = self.steps[model.STEP_LOL_DIR]
        row = self._field(step, model.FIELD_LOL_DIR, msg("gui.setup.lol_dir"))
        self.browse = theme.flat_button(row, msg("gui.setup.browse"), app.on_browse,
                                        fonts, bg=theme.BG, pady=5)
        self.browse.pack(side="left", padx=(px(8), 0))

        # --- 2. adım: cihaz adı + Gelişmiş (sunucu adresi; Ayarlar kipinde anahtarla kurulum) ---
        step = self.steps[model.STEP_DEVICE]
        self._field(step, model.FIELD_CLIENT_ID, msg("gui.setup.client_id"),
                    hint=msg("gui.setup.client_id_hint"))
        _section_title(step, msg("gui.setup.advanced"), fonts, bg=theme.BG, rule=True
                       ).pack(fill="x", pady=(px(8), px(6)))
        self._field(step, model.FIELD_BACKEND, msg("gui.setup.backend"))
        self.key_row = tk.Frame(step, bg=theme.BG)
        self.key_setup = theme.flat_button(self.key_row, msg("gui.btn.key_setup"),
                                           app.on_key_setup_from_settings, fonts, bg=theme.BG,
                                           pady=6)
        self.key_setup.pack(side="left")
        _label(self.key_row, msg("gui.setup.key_setup_hint"), font=fonts.small, fg=theme.MUTED,
               anchor="w", justify="left", wraplength=px(SETUP_WRAP)
               ).pack(side="left", fill="x", padx=(px(12), 0))

        # --- 3. adım: hesap ---
        step = self.steps[model.STEP_ACCOUNT]
        self.login_note = _label(step, "", font=fonts.small, fg=theme.BRASS, anchor="w",
                                 justify="left", wraplength=wrap)
        self.signed_in_row = tk.Frame(step, bg=theme.BG)
        self.signed_in_label = _label(self.signed_in_row, "", font=fonts.body, anchor="w")
        self.signed_in_label.pack(side="left")
        self.logout = theme.flat_button(self.signed_in_row, msg("gui.account.logout"),
                                        app.on_logout, fonts, variant=theme.VARIANT_GHOST,
                                        bg=theme.BG, pady=5)
        self.logout.pack(side="left", padx=(px(14), 0))
        self.login_fields = tk.Frame(step, bg=theme.BG)
        self._field(self.login_fields, model.FIELD_EMAIL, msg("gui.login.email"))
        self._field(self.login_fields, model.FIELD_PASSWORD, msg("gui.login.password"),
                    secret=True, hint=msg("gui.setup.password_hint"))
        self._shown_step: Any = None

    def _field(self, parent: Any, name: str, label: str, *, secret: bool = False,
               hint: str = "") -> Any:
        """Etiket + giriş kutusu (+ ipucu) + alanın altında hata/uyarı satırı. Döner: giriş
        satırı (yanına düğme eklenebilir)."""
        import tkinter as tk

        fonts = self.app.fonts
        frame = tk.Frame(parent, bg=theme.BG)
        frame.pack(fill="x", pady=(0, px(6)))
        _label(frame, label, font=fonts.body_bold, anchor="w").pack(anchor="w")
        line = tk.Frame(frame, bg=theme.BG)
        line.pack(fill="x", pady=(px(3), 0))
        entry = tk.Entry(
            line, font=fonts.body, bg=theme.SURFACE, fg=theme.TEXT, insertbackground=theme.TEXT,
            disabledbackground=theme.SURFACE, disabledforeground=theme.MUTED,
            relief="flat", highlightthickness=px(1), highlightbackground=theme.LINE,
            highlightcolor=theme.BRASS, width=52, show="•" if secret else "",
        )
        # LoL klasörü uzun yol taşır: satır boyunca uzar (Gözat sağında kalır)
        stretch = name == model.FIELD_LOL_DIR
        entry.pack(side="left", ipady=px(5), fill="x" if stretch else None, expand=stretch)
        self.entries[name] = entry
        if hint:
            _label(frame, hint, font=fonts.small, fg=theme.MUTED, anchor="w").pack(anchor="w")
        # hata/uyarı satırı yalnız metin varken yer kaplar (adımlar kaydırmasız sığsın)
        error = _label(frame, "", font=fonts.small, fg=theme.RED_TEXT, anchor="w",
                       justify="left", wraplength=px(SETUP_WRAP))
        self.errors[name] = error
        self.field_rows[name] = frame
        return line

    # --- değerler ---

    def values(self) -> dict[str, str]:
        return {name: entry.get() for name, entry in self.entries.items()}

    def set_value(self, name: str, value: str) -> None:
        entry = self.entries[name]
        state = str(entry["state"])
        entry.configure(state="normal")
        entry.delete(0, "end")
        entry.insert(0, value or "")
        entry.configure(state=state)

    def clear_password(self) -> None:
        self.set_value(model.FIELD_PASSWORD, "")

    def focus_step(self) -> None:
        """Etkin adımın ilk düzenlenebilir alanına odak (Enter = İleri hemen çalışsın)."""
        app = self.app
        for name in model.STEP_FIELDS[app.flow.step]:
            entry = self.entries[name]
            if str(entry["state"]) == "normal" and entry.winfo_ismapped():
                try:
                    entry.focus_set()
                except Exception:  # noqa: BLE001
                    pass
                return

    def render(self) -> None:
        app = self.app
        flow = app.flow
        mode = flow.mode
        need_login = app.needs_login()
        busy = app.login_busy
        relogin = mode == model.SETUP_RELOGIN
        self.eyebrow.configure(text=display_upper(msg(
            "gui.setup.title_first" if mode == model.SETUP_FIRST else
            ("gui.setup.title_relogin" if relogin else "gui.btn.settings"))))
        self.counter.configure(text=display_upper(model.step_counter(flow.step)))
        self.stepbar.draw(flow.states())
        self.heading.configure(text=display_upper(model.step_title(flow.step)))
        if flow.step == model.STEP_LOL_DIR:
            intro = msg("gui.setup.intro.lol_dir")
        elif flow.step == model.STEP_DEVICE:
            intro = msg("gui.setup.intro.device")
        elif relogin:
            intro = msg("gui.setup.intro_relogin")
        elif need_login:
            intro = msg("gui.login.heading")
        else:
            intro = msg("gui.setup.intro.signed_in")
        self.intro.configure(text=intro)
        # yalnız etkin adımın çerçevesi görünür
        if self._shown_step != flow.step:
            for step, frame in self.steps.items():
                if step != flow.step:
                    frame.pack_forget()
            self.steps[flow.step].pack(fill="both", expand=True)
            self._shown_step = flow.step
        editable = set(flow.editable_fields())
        for name, entry in self.entries.items():
            entry.configure(state="normal" if name in editable and not busy else "disabled")
        theme.set_enabled(self.browse, not relogin and not busy)
        # 2. adım: anahtarla grup kurulumu YALNIZ Ayarlar kipinde
        _show(self.key_row, mode == model.SETUP_SETTINGS, fill="x", pady=(px(8), 0))
        theme.set_enabled(self.key_setup, app.key_setup_enabled())
        # 3. adım: hesap
        _show(self.login_note, bool(app.login_note), fill="x", pady=(0, px(8)),
              before=self.signed_in_row if self.signed_in_row.winfo_manager()
              else (self.login_fields if self.login_fields.winfo_manager() else None))
        self.login_note.configure(text=app.login_note)
        if need_login:
            _show(self.signed_in_row, False)
            _show(self.login_fields, True, fill="x")
        else:
            _show(self.login_fields, False)
            _show(self.signed_in_row, True, fill="x", pady=(0, px(6)))
            self.signed_in_label.configure(text=msg(
                "gui.setup.signed_in", name=model.account_name(app.session) or "?",
                email=app.session.email if app.session else ""))
            theme.set_enabled(self.logout, app.logout_enabled())
        # alan hataları + uyarılar
        for name, label in self.errors.items():
            text = app.form_errors.get(name) or app.form_warnings.get(name, "")
            color = theme.RED_TEXT if name in app.form_errors else theme.BRASS
            label.configure(text=text, fg=color)
            _show(label, bool(text), anchor="w")
        self.form_error.configure(text=app.form_message)
        # düğmeler
        buttons = flow.buttons(need_login=need_login)
        if buttons.back:
            self.back.grid()
        else:
            self.back.grid_remove()
        theme.set_enabled(self.back, not busy)
        if buttons.cancel:
            self.cancel.grid()
        else:
            self.cancel.grid_remove()
        theme.set_enabled(self.cancel, not busy)
        if busy:
            primary = display_upper(msg("gui.login.working"))
        elif buttons.finish_key:
            primary = display_upper(msg(buttons.finish_key))
        else:
            primary = display_upper(msg("gui.setup.next")) + "  →"
        self.primary.configure(text=primary)
        theme.set_enabled(self.primary, not busy)


def build(app: "CollectorApp", container: Any) -> dict[str, Any]:
    """Bütün görünümleri `container` içine kurar; adları ile döner."""
    import tkinter as tk

    top = TopBar(app, container)
    body = tk.Frame(container, bg=theme.BG)
    body.pack(side="top", fill="both", expand=True)
    sidebar = Sidebar(app, body)
    sidebar.frame.pack(side="right", fill="y")
    main = tk.Frame(body, bg=theme.BG)
    main.pack(side="left", fill="both", expand=True)
    pages = {
        model.PAGE_HOME: HomePage(app, main),
        model.PAGE_MATCHES: MatchesPage(app, main),
        model.PAGE_LOG: LogPage(app, main),
        model.PAGE_SETUP: SetupPage(app, main),
    }
    return {"top": top, "body": body, "main": main, "sidebar": sidebar, "pages": pages}


def show_page(views: dict[str, Any], page: str) -> None:
    for name, view in views["pages"].items():
        if name == page:
            if not view.frame.winfo_manager():
                view.frame.pack(fill="both", expand=True)
        else:
            view.frame.pack_forget()
    sidebar = views["sidebar"]
    if page == model.PAGE_SETUP:
        sidebar.frame.pack_forget()
    elif not sidebar.frame.winfo_manager():
        sidebar.frame.pack(side="right", fill="y", before=views["main"])
