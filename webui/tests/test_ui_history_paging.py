# test_ui_history_paging.py — Gecmis gorunumu SAYFALI mac listesi (api_contract §3
# "Sayfali mac listesi", Teoman 2026-12-04: "Gecmis sayfasinda neden az mac
# gosteriliyor?"). Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir.
#   A) Ilk yukleme ve devam cagrilarinin parametreleri.
#   B) "Daha fazla": ekleme (bastan cizmeme), kilit/cift tiklama, hata, yaris.
#   C) next null -> dugme yok; i18n; mock'un sayfali bicimi.

import re
from pathlib import Path

from test_i18n import load_dict, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
MOCK = (WEBUI / "mock_api.js").read_text(encoding="utf-8")
HTML = (WEBUI / "index.html").read_text(encoding="utf-8")
TR, EN = load_dict("tr"), load_dict("en")


def fn_body(sig, text=APP_CODE):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


# ── A) Cagri parametreleri ──────────────────────────────────────


def test_first_page_is_paged_with_pending():
    load = fn_body("async function loadMatches()")
    assert "api(`/matches?paged=1&limit=${MH_PAGE}&include_pending=1`)" in load
    assert "const MH_PAGE = 20;" in APP_CODE
    assert "mhPg.next = (page && page.next) || null;" in load
    # her giriste ilk sayfadan: sayfalama durumu sifirlanir, sira backend'indir
    assert "Object.assign(mhPg, { next: null, more: false });" in load
    assert ".sort(" not in load


def test_next_page_uses_cursor_and_never_include_pending():
    more = fn_body("async function mhMore()")
    assert "api(`/matches?paged=1&limit=${MH_PAGE}&before=${encodeURIComponent(mhPg.next)}`)" in more
    assert "include_pending" not in more
    # include_pending uygulamada yalniz ILK sayfa cagrisinda gecer
    assert APP_CODE.count("include_pending") == 1


# ── B) Ekleme, kilit, hata, yaris ───────────────────────────────


def test_more_appends_without_redrawing_the_list():
    more = fn_body("async function mhMore()")
    assert "mh.list = mh.list.concat(items);" in more
    assert "box.append(...tmp.children);" in more
    assert "mhAfterRender(tmp);" in more
    # liste baştan cizilmez: acik kart/stat secimi (mh.open) korunur
    assert "mhRender()" not in more and "innerHTML = " not in more.replace("tmp.innerHTML = ", "")
    assert "mh.open" not in more
    # profil grafigi onbellegi yalniz islenmis maclarla buyur
    assert "state.matches = state.matches.concat(items.filter(m => m.id != null));" in more


def test_more_button_lock_double_click_and_error_path():
    more = fn_body("async function mhMore()")
    assert "if (!mhPg.next || mhPg.more) return;" in more
    assert more.index("mhPg.more = true;") < more.index("await api(")
    assert "toast(e.message);" in more
    # hata listeyi bozmaz: next korunur (yeniden denenebilir), kilit finally'de acilir
    assert "mhPg.next = null" not in more.split("catch")[1]
    assert "} finally {" in more and "if (seq === mhPg.seq) mhPg.more = false;" in more
    html = APP_CODE[APP_CODE.index("const mhMoreHtml = () =>"):][:400]
    assert 'data-mh="more"' in html and '${mhPg.more ? " disabled" : ""}' in html
    assert 't(mhPg.more ? "common.loading" : "matches.more")' in html
    assert 'class="cp-btn pm-more"' in html   # mevcut "Daha fazla" dugmesiyle ayni stil


def test_stale_responses_are_dropped_with_seq():
    load = fn_body("async function loadMatches()")
    more = fn_body("async function mhMore()")
    assert "const seq = ++mhPg.seq;" in load and "if (seq !== mhPg.seq) return;" in load
    assert "const seq = mhPg.seq;" in more
    assert more.count("if (seq !== mhPg.seq) return;") == 2   # basari + hata yolu
    assert 'if (seq === mhPg.seq && currentView === "matches") mhRenderMore();' in more


# ── C) Dugme gorunurlugu, i18n, mock ────────────────────────────


def test_button_only_when_next_and_wired_once():
    assert "const mhMoreHtml = () => mhPg.next" in APP_CODE
    assert 'w.innerHTML = mh.list.length ? mhMoreHtml() : "";' in fn_body("function mhRenderMore()")
    assert "mhRenderMore();" in fn_body("function mhRender()")   # dil degisimi/yeniden cizimde de
    assert '<div id="match-more" class="pm-more-wrap"></div>' in HTML
    assert APP_CODE.count('$("#match-more").addEventListener("click"') == 1
    # onay/ret sonrasi tazeleme ayni yukleyiciyi (ilk sayfa) kullanir
    assert "loadMatches().catch(err => toast(err.message))" in APP_CODE


def test_i18n_keys_both_languages():
    assert TR["matches.more"] == "Daha fazla" and EN["matches.more"] == "Load more"
    for dead in ("matches.more_loading", "matches.more_error"):
        assert dead not in TR and dead not in EN
    assert APP_CODE.count('"matches.more"') == 1


def test_mock_paged_shape_follows_contract():
    i = MOCK.index("const pagedM = ")
    block = MOCK[i:MOCK.index("// ── Onay katmanı", i)]
    assert "paged=(1|true)" in block
    assert "limit < 1 || limit > 50" in block and "422" in block
    assert 'err(422, "Geçersiz imleç.")' in block
    assert re.search(r"before=.*err\(422", block, re.S)          # before tek basina 422
    # bekleyenler yalniz ilk sayfada, limit'e sayilmadan
    assert 'start === 0 && q.get("before") == null' in block and 'include_pending' in block
    assert "next: start + limit < all.length" in block
    # yeterli maç yoksa turetilmis eski maclar eklenir (deterministik: Date.now/random yok)
    assert "all.length < 47" in block and "Math.random" not in block and "Date.now" not in block
    # ciplak bicim (paged yok) yerinde: Yonetim limit=200 ile onu kullanir
    assert "if (!/[?&]include_pending=(1|true)(&|$)/.test(path)) return json(list);" in MOCK
