# test_ui_v2_build_row.py — UI CHANGES v2 madde 2 (Teoman, 2026-12-04):
# mac detayinin BUILD sekmesi satiri "B — Iki satir, buyuk portre" taslagina
# gore yeniden duzenlendi. Tek cizici (matchDetailHtml) → Gecmis karti, grup ve
# sistem profili satirlari, ayri mac detayi gorunumu ayni anda degisir.
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir. Kilitlenenler:
#   A) Satir = mavi oyuncu · rol simgesi · kirmizi oyuncu; hucre IKI satir
#      (portre | ust: ad · K/D/A · delta, alt: esyalar).
#   B) K/D/A buyuk, olum sayisi AYRI oge; delta kurali; hesap sahibi vurgusu;
#      YENI etiketi.
#   C) Boyutlar: maket olculeri + kapsayici kademeleri; esya yuvasi DEGISMEDI.
#   D) Diger sekmelerin cizicisi (mdRowHtml) degismedi.
#   E) Tasma + kontrast.

import re
from pathlib import Path

from test_i18n import strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")


def fn_body(sig, text=APP):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


def css_block(sel, text=CSS):
    m = re.search(r"(?m)^\s*" + re.escape(sel) + r" \{(.*?)\}", text, re.S)
    assert m, sel
    return m.group(1)


def block_after(head, text=CSS):
    """`head {` ile baslayan (ic ice) blogun govdesi."""
    i = text.index(head)
    depth, j = 0, text.index("{", i)
    for k in range(j, len(text)):
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                return text[j + 1:k]
    raise AssertionError(head)


MID = block_after("@container mbgraph (max-width: 759px)")
NARROW = block_after("@container mbgraph (max-width: 519px)")
TINY = block_after("@container mbgraph (max-width: 299px)")


# ── A) Satir ve hucre yapisi ────────────────────────────────────


def test_row_is_blue_role_red_without_old_header():
    row = fn_body("function mbRowHtml(roleHtml, blue, red, pend)")
    i_b = row.index('mbPlayerHtml(blue, "blue", pend)')
    i_r = row.index("${roleHtml}")
    i_red = row.index('mbPlayerHtml(red, "red", pend)')
    assert i_b < i_r < i_red
    assert 'class="md-row mb-row"' in row
    # eski iki katli duzen (baslik satiri + ayri portre/esya satiri) yok
    assert "md-row-names" not in row and "mb-sides" not in row
    assert "function mbSideHtml(" not in APP_CODE
    for gone in (".mb-sides", ".mb-side"):
        assert not re.search(re.escape(gone) + r"[\s,{.]", CSS), gone
    # cagri yeri ayni (tek cizici)
    det = fn_body("function matchDetailHtml(m, statKey)")
    assert "mbRowHtml(mdRoleHtml(r.role), r.blue, r.red, pend)" in det


def test_player_cell_has_portrait_then_two_rows():
    cell = fn_body("function mbPlayerHtml(p, side, pend)")
    i_ch = cell.index("mbChampHtml(p.champion)")
    i_body = cell.index('<div class="mb-pl-body">')
    i_top = cell.index('<div class="mb-pl-top">')
    i_name = cell.index("mdNameHtml(side, p.player_id, name)")
    i_kda = cell.index("mbKdaHtml(p.stats)")
    i_delta = cell.index("mdDeltaHtml(mdDeltaOf(p, pend))")
    i_items = cell.index("mbItemsHtml(p.items)")
    # portre dis kenarda (DOM'da once; kirmizi taraf CSS ile aynalanir),
    # ust satir ad → K/D/A → delta, alt satir esyalar
    assert i_ch < i_body < i_top < i_name < i_kda < i_delta < i_items
    # esyalar ust satirin DISINDA (ikinci satir)
    assert cell.index("</div>", i_delta) < i_items
    # eslesmeyen taraf yalniz "—"
    assert 'if (!p) return `<div class="mb-pl ${side} mb-pl-none"><span class="md-name ${side}">—</span></div>`;' in cell


def test_red_side_is_mirrored_in_css():
    assert "flex-direction: row-reverse;" in css_block(".mb-pl.red")
    assert "flex-direction: row-reverse;" in css_block(".mb-pl.red .mb-pl-top")
    assert "flex-direction: row-reverse;" in css_block(".mb-pl.red .mb-items")
    assert "align-items: flex-end;" in css_block(".mb-pl.red .mb-pl-body")
    body = css_block(".mb-pl-body")
    assert "flex-direction: column;" in body and "min-width: 0;" in body


def test_role_indicator_keeps_the_shared_icon():
    det = fn_body("function matchDetailHtml(m, statKey)")
    assert "mdRoleHtml(r.role)" in det
    assert 'const mdRoleHtml = (role) => posIconHtml(role, role ? roleAbbr(role) : "?", "md-role");' in APP
    assert "grid-template-columns: minmax(0, 1fr) 64px minmax(0, 1fr);" in css_block(".mb-row")


# ── B) K/D/A, delta, hesap sahibi, YENI etiketi ─────────────────


def test_kda_has_separate_death_element():
    kda = fn_body("function mbKdaHtml(stats)")
    assert 'if (!kdaText(stats)) return "";' in kda
    for cls, f in (("mb-k", "kills"), ("mb-d", "deaths"), ("mb-a", "assists")):
        assert f'<span class="{cls}">${{Number(stats.{f})}}</span>' in kda, cls
    assert kda.count("${sl}") == 2 and 'const sl = `<span class="mb-sl">/</span>`;' in kda
    k = css_block(".mb-kda")
    for rule in ("font-family: var(--display);", "font-size: var(--mb-big);", "font-weight: 700;",
                 "font-variant-numeric: tabular-nums;", "white-space: nowrap;", "flex: none;"):
        assert rule in k, rule
    sl = css_block(".mb-sl")
    assert "color: var(--muted);" in sl and "font-weight: 400;" in sl
    assert "color: var(--mb-red-txt);" in css_block(".mb-d")


def test_delta_rule_is_unchanged():
    cell = fn_body("function mbPlayerHtml(p, side, pend)")
    assert "mdDeltaHtml(mdDeltaOf(p, pend))" in cell
    # yoksa hicbir sey (number degilse bos string); bekleyen macta null
    assert 'const mdDeltaHtml = (d) => typeof d !== "number" ? ""' in APP
    assert "const mdDeltaOf = (p, pend) => (!p || pend ? null : mrScoreDelta(p.rating_change));" in APP
    assert "font-size: 12px;" in css_block(".mb-pl-top > .md-delta")
    assert "color: var(--mb-red-txt);" in css_block(".mb-graph .delta.down")


def test_account_owner_highlight():
    cell = fn_body("function mbPlayerHtml(p, side, pend)")
    assert '${mdMine(p.player_id) ? " mb-me" : ""}' in cell
    mine = fn_body("function mdMine(id)")
    assert "if (id == null || mdPlain) return false;" in mine
    assert "if (!mdCtx) return isMe(id);" in mine
    assert "return pid != null && pid === mdCtx.me;" in mine
    # ad dugmesi ayni sablon: ac-me + gorsel-gizli ek
    name = fn_body("function mdNameHtml(side, id, inner)")
    assert 'const mine = mdCtx ? pid != null && pid === mdCtx.me : isMe(id);' in name
    assert 'class="ac-sr">${esc(t("account.me_sr"))}' in name
    assert "--mb-ring: var(--brass);" in css_block(".mb-pl.mb-me")
    assert ".md-name-btn.ac-me > .md-name-txt { color: var(--brass); }" in CSS
    ring = css_block(".mb-pl > .mb-champ")
    assert "border: 2px solid var(--mb-ring);" in ring and "border-radius: 50%;" in ring
    assert "var(--blue)" in css_block(".mb-pl") and "var(--red)" in css_block(".mb-pl.red")


def test_new_player_tag_stays_with_the_name():
    cell = fn_body("function mbPlayerHtml(p, side, pend)")
    assert 'const name = esc(p.display_name) + (p.is_new_player ? " " + mdNewTagHtml() : "");' in cell


# ── C) Boyutlar ─────────────────────────────────────────────────


def test_wide_sizes_follow_the_mockup():
    g = css_block(".mb-graph")
    assert "--mb-champ: 60px;" in g and "--mb-big: 18px;" in g
    assert "container: mbgraph / inline-size;" in g
    top_name = css_block(".mb-pl-top > .md-name")
    assert "font-size: var(--mb-big);" in top_name and "font-weight: 700;" in top_name
    champ = css_block(".mb-pl > .mb-champ")
    assert "width: var(--mb-champ);" in champ and "height: var(--mb-champ);" in champ
    assert "gap: 14px;" in css_block(".mb-pl")
    assert "gap: 7px;" in css_block(".mb-pl-body")


def test_container_tiers():
    assert "--mb-champ: 48px;" in MID and "--mb-big: 16px;" in MID
    assert "--mb-champ: 40px;" in NARROW and "--mb-big: 15px;" in NARROW
    # dar kademede ad tam satir (kirpilir), K/D/A + delta alt satirda ic kenara yasli
    assert "flex-wrap: wrap;" in NARROW and "flex: 1 0 100%;" in NARROW
    assert "flex-direction: column;" in TINY   # 320px: portre ustte


def test_item_slot_size_is_unchanged():
    assert "--mb-slot: 26px;" in css_block(".mb-graph")
    assert ".mb-graph { --mb-slot: 23px; }" in CSS
    assert ".mb-graph { --mb-slot: 20px; }" in CSS
    for blk in (MID, NARROW, TINY):
        assert "--mb-slot" not in blk
    slot = css_block(".mb-slot")
    assert "width: var(--mb-slot);" in slot and "height: var(--mb-slot);" in slot
    items = fn_body("function mbItemsHtml(items)")
    assert 'if (items == null) return `<span class="mb-none">${t("matchdetail.no_items")}</span>`;' in items
    assert "while (slots.length < MB_SLOTS) slots.push(mbEmptySlot());" in items
    assert "gap: 3px;" in css_block(".mb-items")
    # tooltip davranisi ayni
    assert 'el.closest(".mb-graph, .mr-row")' in fn_body("function openBuildTip(el)")


# ── D) Diger sekmeler ───────────────────────────────────────────


def test_other_tabs_renderer_unchanged():
    row = fn_body("function mdRowHtml(roleHtml, left, right, stat, gmax)")
    assert '<div class="md-row-names">' in row
    assert 'mdKdaHtml(left.kda, "blue", left.delta)' in row and 'mdKdaHtml(right.kda, "red", right.delta)' in row
    assert '<div class="md-bars">' in row and "mdGaugeHtml(lv, rv" in row
    assert "mb-" not in row
    det = fn_body("function matchDetailHtml(m, statKey)")
    assert "mdRowHtml(mdRoleHtml(r.role), mdSide(r.blue, stat.key, pend), mdSide(r.red, stat.key, pend), stat, gmax)" in det
    assert "font-size: 11px;" in css_block(".md-kda")


# ── E) Tasma + kontrast ─────────────────────────────────────────


def test_no_horizontal_overflow_rules():
    for blk in (css_block(".mb-row"), MID, NARROW):
        cols = re.findall(r"grid-template-columns: ([^;]+);", blk)
        assert cols, blk
        for c in cols:
            assert c.count("minmax(0, 1fr)") == 2, c
    assert "min-width: 0;" in css_block(".mb-pl")
    top = css_block(".mb-pl-top")
    assert "min-width: 0;" in top and "max-width: 100%;" in top
    assert "min-width: 0;" in css_block(".mb-pl-top > .md-name")
    assert "max-width: 100%;" in css_block(".mb-pl .mb-items")
    # sabit olculer kademe alt sinirina sigar: rol + 2*(portre + bosluk) + sutun boslugu
    def px(blk, name):
        return int(re.search(re.escape(name) + r": (\d+)px", blk).group(1))
    assert 64 + 2 * (60 + 14) + 2 * 8 <= 760 - 2 * 200   # gövdelere en az 200px (7 yuva)
    assert 40 + 2 * (px(MID, "--mb-champ") + 10) + 2 * 8 <= 520 - 2 * 140
    assert 28 + 2 * (px(NARROW, "--mb-champ") + 6) + 2 * 4 <= 300 - 2 * 80


ROOT = dict(re.findall(r"--([a-z0-9-]+): (#[0-9a-fA-F]{6});", CSS[CSS.index(":root {"):CSS.index("}", CSS.index(":root {"))]))


def _hex(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a, pct, b):
    p = pct / 100
    return tuple(a[i] * p + b[i] * (1 - p) for i in range(3))


def _lum(c):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(x) for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _ratio(fg, bg):
    hi, lo = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_text_contrast_at_least_4_5():
    m = re.search(r"--mb-red-txt: color-mix\(in srgb, var\(--red\) (\d+)%, white\);", css_block(".mb-graph"))
    assert m
    C = {k: _hex(v) for k, v in ROOT.items()}
    red_txt = _mix(C["red"], int(m.group(1)), (255, 255, 255))
    # grafik zemini --surface; acilan satirda/kartta cevre --bg
    for bg in (C["surface"], C["bg"]):
        for fg in (C["text"], C["muted"], C["brass"], C["ok"], red_txt):
            assert _ratio(fg, bg) >= 4.5, (fg, bg)
    # duz --red yetmiyordu (turetilmis rengin gerekcesi)
    assert _ratio(C["red"], C["surface"]) < 4.5
