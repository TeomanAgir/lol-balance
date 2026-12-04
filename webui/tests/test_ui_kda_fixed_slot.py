# test_ui_kda_fixed_slot.py — 2026-12-04 iki arayuz duzeltmesi (kaynak duzeyinde kanit):
#   1) Mac detayi BUILD satiri: K/D/A her satirda AYNI yatay konumda (ad kalan yeri
#      alir, K/D/A + delta ic kenara yasli; K, D, A ve delta sabit genislikli hucre).
#   2) Grup profili: kayitsiz oyuncuda sistem profili dugmesi uyariyi toast ile verir;
#      baslikta yazi paragrafi yok, ad harf harf kirilmaz.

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


def test_kda_cells_are_fixed_width_and_name_takes_the_rest():
    # ad kalan yeri alir (icerik genisligine gore degil) → K/D/A konumu adla degismez
    assert "flex: 1 1 0;" in css_block(".mb-pl-top > .md-name")
    # K, D, A ayri sabit genislikli hucreler: egik cizgiler alt alta hizalanir
    cell = css_block(".mb-k, .mb-d, .mb-a")
    assert "width: 2ch;" in cell and "text-align: center;" in cell
    # slash'a gore hizali tablo: K saga, A sola yasli
    assert "text-align: right;" in css_block(".mb-k") and "text-align: left;" in css_block(".mb-a")
    assert "display: inline-flex;" in css_block(".mb-kda")
    # delta hucresi sabit genislik ("+0.0" ile "−1.2" ayni yer)
    delta = css_block(".mb-pl-top > .md-delta")
    assert "width: 2.9em;" in delta and "flex: none;" in delta


def test_missing_delta_keeps_an_empty_cell_and_missing_kda_prints_nothing():
    cell = fn_body("function mbPlayerHtml(p, side, pend)")
    assert "mdDeltaHtml(mdDeltaOf(p, pend)) || MB_DELTA_PH" in cell
    # yer tutucu .md-delta sinifini tasir (ayni sabit genislik), ekran okuyucudan gizli
    assert 'const MB_DELTA_PH = `<span class="md-delta mb-delta-ph" aria-hidden="true"></span>`;' in APP
    # K/D/A yoksa bugunku gibi hic basilmaz
    assert 'if (!kdaText(stats)) return "";' in fn_body("function mbKdaHtml(stats)")


def test_narrow_tier_puts_name_on_its_own_line_and_numbers_on_the_inner_edge():
    narrow = block_after("@container mbgraph (max-width: 519px)")
    assert "flex-wrap: wrap;" in narrow and "flex: 1 0 100%;" in narrow
    assert "width: 2.9em;" in narrow and narrow.count(".mb-pl-top {") == 1
    assert ".mb-pl-top > .mb-kda," in narrow and "margin-left: auto;" in narrow
    assert "margin-left: 0; margin-right: auto;" in narrow   # kirmizi taraf ayna


def test_unregistered_sysprofile_button_uses_toast_not_a_paragraph():
    btn = fn_body("function acSysProfileBtnHtml(pid)")
    assert "ac-sysprof-note" not in btn and "<p" not in btn
    bind = fn_body("function acBindSysProfileBtn(box)")
    assert 'toast(t("account.not_registered"), "warn");' in bind
    assert "ac-sysprof-note" not in APP and "ac-sysprof-note" not in CSS
    # dugme soluk ama tiklanabilir (uyariyi o acar)
    assert 'aria-disabled="true"' in btn and "ac-off" in btn
    assert "pointer-events: none" not in css_block(".ac-sysprof-btn.ac-off")


def test_profile_name_never_breaks_letter_by_letter():
    row = css_block(".p2-name-row")
    assert "flex-wrap: wrap;" in row
    # ad icerik kadar yer tutar (min-width sifir: baslik gorunumu degismez); duğme sigmazsa alt satira iner
    assert "min-width: 0;" in css_block(".p2-name") and "min-width: min(" not in CSS
