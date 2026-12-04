# test_ui_filtre_paneli.py — mac gecmisi "Filtreler" paneli (Teoman 2026-12-05,
# CHANGE_REQUESTS ayni tarih; api_contract "Oyuncunun mac gecmisi" → Suzme ve siralama).
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir. Kilitlenenler:
#   A) TEK bilesen (mf-), iki yere takili: sistem profili (sp) + grup ici profil (pm);
#      ornek basina onekli kimlikler (iki govde ayni anda DOM'da olabilir).
#   B) Kapali hal: baslikta toplam + "Filtreler" dugmesi (sayi, aria-expanded/controls);
#      etiketler (x ile tek tek kaldirma), secim yokken yer kaplamaz.
#   C) Pencere: role=dialog + ad, "N maci goster", kapanma yollari (dugme, Esc, disari
#      tiklama / karartma, kapat), odak yonetimi, gorunum degisince kapali.
#   D) Duzen: genis ekranda acilir kutu, <640px alttan sayfa (+ arka sayfa kilidi),
#      oneri listesi pencerede akista (kirpilmaz).
#   E) Grup profili: sorgu parametreleri + total + imlec-sorgu baglantisi + yaris korumasi.
#   F) Mock ucu: ayni suzgec anlami, total, suzgece bagli imlec.

import re
from pathlib import Path

from test_i18n import load_dict, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")
MOCK = (WEBUI / "mock_api.js").read_text(encoding="utf-8")
TR, EN = load_dict("tr"), load_dict("en")


def fn_body(sig, text=APP):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


def css_block(sel, text=CSS):
    m = re.search(r"(?m)^\s*" + re.escape(sel) + r" \{(.*?)\}", text, re.S)
    assert m, sel
    return m.group(1)


def media_block(query, text=CSS, nth=0):
    starts = [m.start() for m in re.finditer(re.escape("@media " + query + " {"), text)]
    i = starts[nth]
    return text[i:text.index("\n}\n", i)]


# ── A) Tek bilesen, iki yer ─────────────────────────────────────


def test_one_component_two_instances_with_prefixed_ids():
    for fn in ("function mfHeadHtml(", "function mfDialogHtml(", "function mfSync(", "function mfBind(",
               "function mfOpen(", "function mfClose("):
        assert APP_CODE.count(fn) == 1, fn
    assert 'const spMf = mfCreate({ px: "spf", root: "#sysprofile-body", st: () => sp' in APP
    assert 'const pmMf = mfCreate({ px: "pmf", root: "#profile-body", st: () => pm' in APP
    sp_hist = fn_body("function spHistoryHtml()")
    assert "${mfHeadHtml(spMf)}" in sp_hist and "${mfChipsHtml(spMf)}" in sp_hist
    pm_rnd = fn_body("function pmRender()")
    assert "${mfHeadHtml(pmMf)}" in pm_rnd and "${mfChipsHtml(pmMf)}" in pm_rnd
    # kimlikler hep ornek onekiyle (sabit "spf-..." kimligi yok)
    comp = APP[APP.index("const MF_SORT_KEYS"):APP.index("// ── 2b1)")]
    for m in re.finditer(r'\bid="([^"]*)"', comp):
        assert m.group(1).startswith("${mf.px}") or m.group(1).startswith("${p}"), m.group(1)
    assert "mfEl = (mf, part) => document.getElementById(mf.px + \"-\" + part)" in APP


# ── B) Kapali hal: baslik satiri + etiketler ────────────────────


def test_header_has_total_and_filters_button():
    head = fn_body("function mfHeadHtml(mf)")
    for frag in ('data-mf="toggle"', 'aria-haspopup="dialog"', 'aria-expanded="${mf.open}"',
                 'aria-controls="${mf.px}-dlg"', "${MF_ICON}", 't("sysprofile.f_btn")', '" · " + n',
                 't("common.n_matches", { n: st.total })'):
        assert frag in head, frag
    assert 'aria-hidden="true"' in APP[APP.index("const MF_ICON"):APP.index("function mfKdaValue")]
    # baslik dar ekranda da TEK SATIR (profil kalibinin ID'li sutun kurali ezilir)
    assert ":is(#view-profile, #view-sysprofile) .k2-sec-hd.mf-hd { flex-direction: row; align-items: center;" in CSS
    assert "white-space: nowrap;" in css_block(".mf-toggle")


def test_chips_cover_every_selection_and_remove_one_by_one():
    chips = fn_body("function mfChips(f)")
    for k in ('"champion"', '"result"', '"position"', '"min_kda"', '"sort"'):
        assert k in chips, k
    assert 'f.sort !== "newest"' in chips   # varsayilan siralama etiket olmaz
    inner = fn_body("function mfChipsInner(mf)")
    assert 'data-mf="chip"' in inner and 't("sysprofile.f_remove", { label })' in inner
    assert '<span class="mf-x" aria-hidden="true">×</span>' in inner
    # hata metni pencere kapaliyken etiket satirinda gorunur
    assert "st.fErr && !mf.open" in inner and 'role="alert"' in inner
    drop = fn_body("function mfDropChip(mf, k)")
    assert 'if (k === "sort") st.f.sort = "newest";' in drop and "mf.refetch();" in drop
    # secim yokken satir yer kaplamaz; etiketler sarar
    assert ".mf-chips:empty { display: none; }" in CSS
    assert "flex-wrap: wrap;" in css_block(".mf-chips")
    # odak etiketteyse yeniden cizimde korunur (yoksa sonraki etikete / dugmeye)
    assert 'box.querySelector(".mf-chip") || btn).focus(' in fn_body("function mfSync(mf)")


# ── C) Pencere: yapi, kapanma yollari, odak ─────────────────────


def test_dialog_structure_and_show_button():
    dlg = fn_body("function mfDialogHtml(mf)")
    assert 'role="dialog" aria-label="${esc(t("sysprofile.f_aria"))}"' in dlg
    assert 'data-mf="close" aria-label="${close}"' in dlg and 'const close = esc(t("common.close"));' in dlg
    assert 'class="cp-btn cm-primary mf-show"' in dlg and 'data-mf="show"' in dlg
    assert 'data-mf="clear"' in dlg
    show = APP[APP.index("const mfShowText"):APP.index("function mfHeadHtml")]
    assert 't("common.loading")' in show and 't("sysprofile.f_show", { n: st.total })' in show
    # pencere icerigi: bugunku denetimlerin aynisi
    for k in ("sysprofile.f_champion", "sysprofile.f_result", "sysprofile.f_position", "sysprofile.f_kda", "sysprofile.f_sort"):
        assert k in dlg, k


def test_close_paths_and_focus():
    click = fn_body("function mfClick(mf, e)")
    assert 'if (kind === "toggle") { if (mf.open) mfClose(mf, true); else mfOpen(mf); return true; }' in click
    assert 'if (kind === "close" || kind === "show" || kind === "scrim") { mfClose(mf, true); return true; }' in click
    i = APP.index('document.addEventListener("keydown"', APP.index("const mfOpenOne"))
    esc_h = APP[i:APP.index("\n  });\n", i)]
    assert 'e.key === "Escape"' in esc_h and "if (e.defaultPrevented) return;" in esc_h and "mfClose(mf, true);" in esc_h
    assert 'document.addEventListener("pointerdown"' in APP and "}, true);" in APP[APP.index('document.addEventListener("pointerdown"'):]
    assert "if (!mf || mfInside(mf, e.target)) return;" in APP
    assert 'document.addEventListener("focusin"' in APP
    # Esc oneri listesi acikken once listeyi kapatir (pencere acik kalir)
    bind = fn_body("function mfBind(mf)")
    assert 'e.key === "Escape" && list && !list.hidden' in bind and "e.preventDefault();" in bind
    # acilinca odak ilk gorunur denetime; kapaninca dugmeye
    op = fn_body("function mfOpen(mf)")
    assert 'querySelectorAll("button, input, select")' in op and "first.focus(" in op
    assert "if (focusBtn && btn) btn.focus(" in fn_body("function mfClose(mf, focusBtn)")
    # gorunumden cikinca pencere kapali baslar
    assert "mfCloseAll();" in fn_body("function showView(name, forceReload = false)")
    # tiklama dinleyicileri pencere icini satir acma/kapamaya karistirmaz
    for root in ('$("#sysprofile-body").addEventListener("click"', '$("#profile-body").addEventListener("click"'):
        i = APP.index(root)
        assert 'if (e.target.closest(".mf, [data-mf]")) return;' in APP[i:i + 600], root


def test_list_redraw_keeps_dialog():
    # liste ayri cizilir; baslik/pencere yalniz mfSync ile guncellenir
    for fn in ("async function spRefetch()", "async function pmRefetch()"):
        body = fn_body(fn)
        assert "mfSync(" in body, fn
        assert "spRender()" not in body and "pmRender()" not in body, fn
    assert "pmRenderList();" in fn_body("async function pmMore()")


# ── D) Duzen ────────────────────────────────────────────────────


def test_popover_on_wide_screens_sheet_on_phones():
    d = css_block(".mf-dlg")
    assert "position: absolute;" in d and "right: 0;" in d and "width: 360px;" in d
    assert "top: calc(100% + 8px);" in d and "box-shadow:" in d
    assert "position: relative;" in css_block(".mf")
    assert 'const MF_SHEET_MQ = "(max-width: 639px)";' in APP
    sheet = media_block("(max-width: 639px)")
    for frag in ("position: fixed;", "bottom: 0;", "max-height: 85dvh;", "overflow-y: auto;",
                 "border-radius: 14px 14px 0 0;", ".mf-scrim {", ".mf-close {", "width: 40px;", "height: 40px;"):
        assert frag in sheet, frag
    assert "body.mf-lock { overflow: hidden; }" in CSS
    assert 'document.body.classList.add("mf-lock")' in fn_body("function mfOpen(mf)")
    assert 'document.body.classList.remove("mf-lock")' in fn_body("function mfClose(mf, focusBtn)")
    # dokunma hedefleri
    assert "min-height: 40px;" in css_block(".mf-opt")
    # oneri listesi pencerede AKISTA → kayan sayfada kirpilmaz
    assert "position: static;" in css_block(".mf-sug")


# ── E) Grup profili ─────────────────────────────────────────────


def test_group_profile_filters_use_contract_params_and_total():
    rf = fn_body("async function pmRefetch()")
    assert "const seq = ++pm.seq;" in rf
    assert "const q = mfQuery(Object.assign({}, pm.f, { min_kda: kda.v }));" in rf
    assert "api(`/players/${Number(pid)}/matches?limit=${PM_PAGE}${q}`)" in rf   # imlec YOK
    assert rf.count("if (seq !== pm.seq || pm.pid !== pid) return;") == 2
    assert "pm.q = q;" in rf and "pm.total = " in rf
    assert "pm.open = new Map();" in rf   # acik satirlar suzgec degisince kapanir
    err = rf[rf.index("catch (e)"):rf.index("pm.items = ")]
    assert 'e.status === 422 ? t("sysprofile.f_invalid")' in err and "pm.items" not in err
    load = fn_body("async function pmLoad(pid)")
    assert 'keep ? {} : { f: mfDefaultFilters(), q: "" }' in load   # baska oyuncu → sifir
    assert "const keep = pm.pid === pid;" in load
    assert "pm.total = page && typeof page.total" in load
    more = fn_body("async function pmMore()")
    assert "if (!pm.next || pm.more || pm.listBusy) return;" in more
    lst = fn_body("function pmListHtml()")
    assert "mfFiltersActive(pm.f) ? mfEmptyHtml()" in lst


# ── F) Mock ucu + sozluk ────────────────────────────────────────


def test_mock_player_matches_filters_total_and_cursor_binding():
    i = MOCK.index("const pmPath = path.match(")
    blk = MOCK[i:MOCK.index("// Rozetler (GÖREV 11+12)", i)]
    for frag in ("const pfl = profileFilters(q);", "if (pfl.error) return err(422, pfl.error);",
                 "applyProfileFilters(rows, pfl)", "total: all.length",
                 'return err(422, "İmleç bu süzgeç/sıralamaya ait değil.")',
                 "won: me.team === m.winner_team", "matchWithProfiles(group, r.m)"):
        assert frag in blk, frag
    # parametresiz imlec eski bicimde kalir
    assert 'const sig = plain ? "" : "." + pfl.sig;' in blk


def test_new_texts_in_both_languages():
    assert TR["sysprofile.f_btn"] == "Filtreler" and EN["sysprofile.f_btn"] == "Filters"
    for k in ("sysprofile.f_show", "sysprofile.f_remove"):
        ph = "{n}" if k.endswith("show") else "{label}"
        assert ph in TR[k] and ph in EN[k], k
    for k in ("sysprofile.f_btn", "sysprofile.f_show", "sysprofile.f_done", "sysprofile.f_remove"):
        assert f'"{k}"' in APP_CODE, k
