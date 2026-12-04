# test_ui_page_width.py — UI CHANGES v2 madde 1 (Teoman, 2026-12-04):
# "Tum sitenin panel genisligini standardize edelim. Her sayfa icin."
#
# Node/tarayici YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir.
# Kilitlenenler:
#   A) Tek sayfa sutunu: --page-w TEK yerde tanimli, main onu kullanir; eski
#      gorunum istisnalari (Yonetim .pa-wide 1080, profil icerigi 1240, main 720)
#      kalkti; stil dosyalarinda sayfa sutunu boyunda sabit max-width kalmadi.
#   B) Profil: zemin tam genislik, icerik (kaide ici, govde, geri dugmesi) ayni
#      sutun + ayni yatay dolgu.
#   C) Bilesenler esnemez: metin olcusu, tablo, kart izgaralari, mac satiri.
#   D) Statik tasma guvencesi (320px).

import re
from pathlib import Path

WEBUI = Path(__file__).resolve().parent.parent
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")
SA_CSS = (WEBUI / "superadmin" / "superadmin.css").read_text(encoding="utf-8")
APP = (WEBUI / "app.js").read_text(encoding="utf-8")


def strip_css_comments(text):
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


CODE = strip_css_comments(CSS)
SA_CODE = strip_css_comments(SA_CSS)


def rule(selector, text=CODE):
    """Ilk eslesen kuralin govdesi (secici satir basinda ya da girintili)."""
    m = re.search(r"(?:^|\n)\s*" + re.escape(selector) + r" \{([^}]*)\}", text)
    assert m, selector
    return m.group(1)


def decl_max_widths(text):
    """Bildirimdeki (media/container KOSULU degil) piksel max-width degerleri."""
    return [int(v) for v in re.findall(r"(?<!\()max-width:\s*(\d+)px", text)]


# ── A) Tek sayfa sutunu ─────────────────────────────────────────


def test_page_width_variable_is_defined_once_at_root():
    defs = re.findall(r"--page-w:\s*([^;]+);", CODE + SA_CODE)
    assert defs == ["1080px"], defs
    root = CODE[CODE.index(":root {"):CODE.index("}", CODE.index(":root {"))]
    assert "--page-w: 1080px;" in root and "--page-pad: 16px;" in root


def test_main_uses_the_single_column_and_shared_padding():
    body = rule("main")
    assert "max-width: var(--page-w);" in body
    assert "padding: var(--page-pad) var(--page-pad) 40px;" in body
    # Genis ekranda dolgu degiskenden buyur (main'e ayri yatay sabit yazilmaz)
    wide = CODE[CODE.index("@media (min-width: 768px) {"):]
    wide = wide[:wide.index("\n}")]
    assert ":root { --page-pad: 24px; }" in wide
    assert not re.search(r"main \{[^}]*padding: \d+px \d+px", wide)
    # main'e max-width yazan baska kural yok; pa-full yalniz kisiti kaldirir
    mains = re.findall(r"(?:^|\n)\s*(main[^{,]*)\{([^}]*)\}", CODE)
    widths = {sel.strip(): b for sel, b in mains if "max-width" in b}
    assert set(widths) == {"main", "main.pa-full"}, widths
    assert "max-width: none;" in widths["main.pa-full"]


def test_view_specific_width_exceptions_are_gone():
    assert ".pa-wide" not in CSS and "pa-wide" not in APP
    assert set(re.findall(r"\.pa-[a-z-]+", CSS)) == {".pa-full"}
    assert '$("#main").classList.toggle("pa-full", name === "profile");' in APP
    # profil icerigi ve super yonetici sutunu ayri piksel genislik tasimaz
    for sel in (".k2-hero-in", ".k2-body"):
        body = rule(sel)
        assert "max-width: var(--page-w);" in body, sel
        assert not re.search(r"max-width:\s*\d+px", body), sel
    assert "max-width: var(--page-w);" in rule(".sa-main", SA_CODE)


def test_no_page_sized_pixel_max_width_left_in_stylesheets():
    # Sayfa sutunu boyundaki (>=700px) sabit max-width'ler kalkti: 720 / 1080 /
    # 1120 / 1240. Kalanlar bilesen kutulari (form 420-560, Eslesme paneli 620).
    for name, text in (("style.css", CODE), ("superadmin.css", SA_CODE)):
        big = [v for v in decl_max_widths(text) if v >= 700]
        assert not big, (name, big)
    for gone in ("1240px", "1120px"):
        assert gone not in CODE and gone not in SA_CODE, gone


# ── B) Profil: zemin tam genislik, icerik ayni sutun ────────────


def test_profile_content_sits_in_the_same_column_with_the_same_padding():
    assert "padding: 26px var(--page-pad) 0;" in rule(".k2-hero-in")
    assert "padding: 24px var(--page-pad) 70px;" in rule(".k2-body")
    back = rule("main.pa-full #view-profile > .back-btn")
    assert "margin: var(--page-pad) 0 0 max(var(--page-pad), calc((100% - var(--page-w)) / 2 + var(--page-pad)));" in back
    # Dar duzen artik yatay dolguyu ezmez (eski 14px'ler kalkti)
    assert ".k2-hero-in { padding-top: 22px; }" in CODE
    assert ".k2-body { padding-top: 20px; padding-bottom: 60px; }" in CODE
    assert not re.search(r"\.back-btn \{ margin: 12px 0 0 14px; \}", CODE)
    assert not re.search(r"\.k2-(hero-in|body) \{ padding: \d+px 1[24]px", CODE)


def test_login_box_is_untouched():
    assert ".ac-wrap { width: 100%; max-width: 420px; min-width: 0; }" in CSS


# ── C) Bilesenler esnemez ───────────────────────────────────────


def test_free_text_keeps_a_readable_measure():
    for sel in (".view-hint", ".fq-card-sum", ".mt-note", ".cp-sec-note", ".ac-desc", ".ch-empty-note"):
        assert re.search(re.escape(sel) + r"[^{]*\{ max-width: 72ch; \}", CODE), sel
    assert ".fq-doc > :is(p, ul, ol, blockquote) { max-width: 72ch; }" in CODE
    assert ".rift-note, .md-hint, .fq-err-detail { max-width: 72ch; margin-inline: auto; }" in CODE
    assert re.search(r"\.ps-hint \{[^}]*max-width: 52ch", CODE)


def test_leaderboard_number_columns_get_balanced_room():
    m = re.search(r"@container main \(min-width: 760px\) \{\s*\.board th\.num, \.board td\.num \{ padding-left: 64px; \}", CODE)
    assert m
    assert ".board td.player { max-width: 0; width: 100%; }" in CODE


def test_card_grids_add_columns_instead_of_stretching():
    for sel in (".ch-list", ".fq-list"):
        assert "repeat(auto-fill, minmax(min(100%, 320px), 1fr))" in rule(sel), sel
    assert "repeat(auto-fill, minmax(min(100%, 240px), 1fr))" in rule(".k2-syn")
    assert "repeat(auto-fill, minmax(min(100%, 220px), 1fr))" in rule(".sp-groups")
    assert "auto-fill" in rule(".roster-grid") and "auto-fill" in rule(".mt-list")
    # Enler: iki buyuk kart yan yana, diger her sey tam satir
    assert "#highlights-body > :not(.hl-card) { grid-column: 1 / -1; }" in CODE
    assert re.search(r"@container main \(min-width: 720px\) \{\s*#highlights-body \{ grid-template-columns: repeat\(2, minmax\(0, 1fr\)\); \}", CODE)
    # Dengele onerisi: takim sutunu tavanli, bosluk iki yana esit
    sug = rule(".sug-teams")
    assert "grid-template-columns: minmax(0, 360px) auto minmax(0, 360px);" in sug
    assert "justify-content: center;" in sug


def _min_px(template):
    # sabit px + minmax(taban, ...) tabanlari
    fixed = re.findall(r"(?<![\w(])(\d+)px", template)
    floors = re.findall(r"minmax\((\d+)px,", template)
    return sum(int(x) for x in fixed + floors)


def test_match_row_spreads_extra_width_over_several_columns():
    main = rule(".mr-main")
    tpl = re.search(r"grid-template-columns: ([^;]+);", main).group(1)
    assert tpl == "minmax(92px, 0.9fr) 56px minmax(80px, 0.8fr) minmax(128px, 1.3fr) minmax(0, 3fr) 30px"
    # 880px'te (main ic 648px) tabanlar + 5 bosluk + dolgu sigar → eski duzen
    assert _min_px(tpl) + 5 * 10 + 10 <= 648
    solo = rule(".mr-has-pov.mr-no-teams .mr-main")
    assert "minmax(104px, 1fr) 56px minmax(80px, 1fr) minmax(0, 3fr) 30px" in solo
    assert "repeat(2, minmax(0, 1fr))" in rule(".mr-has-pov.mr-no-teams .mr-stats")
    # istatistik etiketi ile degeri yapisik (aralarinda esneyen bosluk yok)
    st = rule(".mr-st")
    assert "gap: 6px" in st and "space-between" not in st


# ── D) Statik tasma guvencesi ──────────────────────────────────


def test_grid_minimums_fit_the_narrowest_column():
    # 320px ekranda main ic genisligi 288px: hicbir auto-fill/auto-fit izi
    # bundan genis bir sabit taban istemez (min(100%, ...) sarmalayicisi hariç).
    floors = [int(v) for v in re.findall(r"repeat\(auto-(?:fill|fit), minmax\((\d+)px", CODE + SA_CODE)]
    assert floors and max(floors) <= 288, floors


def test_mobile_drawer_and_breakpoints_are_intact():
    assert "@media (max-width: 879px) {" in CODE and ".sb-app.sb-open .sb-nav { transform: translateX(0); }" in CODE
    assert ".sb-app::after { content: \"\"; flex: 0 0 var(--sb-w); }" in CODE
    assert "main { container: main / inline-size; }" in CODE
