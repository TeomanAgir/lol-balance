# test_ui_tur1_me_pick_health.py — UI turu 1 (Teoman, 2026-12-04).
# (admin_contract §9.1 "Sağlık sekmesi"; CHANGE_REQUESTS 2026-12-04)
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir. Kilitlenenler:
#   A) Gorunur "Sen" etiketi her yerden kalkti; vurgu (ac-me / rrp-me) kaldi,
#      ekran okuyucu bilgisi gorsel-gizli "(sen)" ekiyle (acMeSr) korunuyor.
#   B) "Secim" danismani (pick, pa-) tamamen kalkti; Meta + Esleşme sekmeleri
#      ve ortak yukleyiciler duruyor; eski "pick" adi varsayilan gorunume duser.
#   C) Saglik sekmesi yalniz grup adminine: menu satiri Yonetim'le ayni kosulla
#      acilir, admin olmayan icin yukleyici /health/collectors'i HIC cagirmaz.

import re
from pathlib import Path

from test_i18n import load_dict, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
HTML = (WEBUI / "index.html").read_text(encoding="utf-8")
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")
MOCK = (WEBUI / "mock_api.js").read_text(encoding="utf-8")
ADVISOR = (WEBUI / "advisor.js").read_text(encoding="utf-8")
TR, EN = load_dict("tr"), load_dict("en")


def fn_body(sig, text=APP):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


# ── A) "Sen" etiketi ────────────────────────────────────────────


def test_visible_me_tag_is_gone_and_its_keys_are_deleted():
    assert "acMeTag" not in APP
    assert "account.me_tag" not in APP and "profile.role_rank_you" not in APP
    for d in (TR, EN):
        assert "account.me_tag" not in d and "profile.role_rank_you" not in d
    # .ac-me-tag rozeti yalniz Hesabim'daki "Bu oturum" icin kaldi.
    uses = [ln for ln in APP_CODE.splitlines() if "ac-me-tag" in ln]
    assert len(uses) == 1 and 'account.session_current' in uses[0], uses
    for gone in (".rrp-sr", ".sp-own"):
        assert gone not in CSS, gone


def test_screen_reader_suffix_replaces_the_tag():
    body = fn_body("function acMeSr()")
    assert '<span class="ac-sr">${esc(t("account.me_sr"))}</span>' in body
    assert TR["account.me_sr"] == "(sen)" and EN["account.me_sr"] == "(you)"
    sr = re.search(r"\n\.ac-sr \{(.*?)\n\}", CSS, re.S)
    assert sr and "position: absolute" in sr.group(1) and "overflow: hidden" in sr.group(1)


def test_every_former_tag_spot_keeps_its_highlight_and_sr_text():
    # Dengele kadrosu
    assert 'card.classList.toggle("ac-me", isMe(p.id));' in APP
    assert '${isMe(p.id) ? acMeSr() : ""}' in APP
    # Siralama: satir vurgusu + ek dugmenin ICINDE (erisilebilir ada girer)
    assert 'btn.closest("tr").classList.add("ac-me");' in APP
    assert 'btn.insertAdjacentHTML("beforeend", acMeSr());' in APP
    # Mac satiri oyuncu sutunu (arayuz turu 2026-12-04, eski Gecmis karti)
    pl = fn_body("function mrPlayersHtml(r, c)")
    assert '${me ? " ac-me" : ""}' in pl and 'const name = esc(p.name) + (me ? acMeSr() : "");' in pl
    # Mac detayi (zaten yalniz vurgu + sr idi)
    assert 'class="ac-sr">${esc(t("account.me_sr"))}' in fn_body("function mdNameHtml(side, id, inner)")
    # Profil rol siralamasi penceresi
    rr = fn_body("function roleRankHtml(role, list, idx)")
    assert 'class="rrp-row${me ? " rrp-me" : ""}"' in rr and "acMeSr()" in rr
    # Sistem profili: etiket yerine adin kendisi vurgulu (yalniz yaziyla
    # isaretlenen tek yerdi) + sr eki
    hero = fn_body("function spHeroHtml(p)")
    # (profil kalibi 2026-12-04: baslik .p2-name; spIsOwn() bir kez `own`a alinir)
    assert "const own = spIsOwn();" in hero
    assert '<h2 class="p2-name${own ? " ac-me" : ""}">' in hero
    assert '${own ? acMeSr() : ""}</h2>' in hero
    assert ".sp2-head .p2-name.ac-me { color: var(--brass); }" in CSS
    for sel in (".board tr.ac-me", ".player-card.ac-me", ".mr-pl.ac-me", ".md-name-btn.ac-me", ".rrp-me"):
        assert sel in CSS, sel


# ── B) Secim danismani kalkti ───────────────────────────────────


def test_pick_view_is_gone_everywhere():
    assert 'data-view="pick"' not in HTML and 'id="view-pick"' not in HTML
    assert "pick-body" not in HTML
    for gone in ("loadPick", "ensurePickState", "state.pick", "renderPickShell", "bindPickRow",
                 "renderAnalysis", "paData", "paGroup", "paChampInfo", "PickAdvisor.analyze",
                 "buildGroupIndex", '"pick.', "common.tab_pick"):
        assert gone not in APP_CODE, gone
    assert not re.search(r"\bpick: load", APP_CODE)
    for d in (TR, EN):
        left = [k for k in d if k.startswith("pick.") or k == "common.tab_pick"]
        assert not left, left
    # pa- stilleri: yalniz Yonetim genislik sinifi kaldi (profilin pa-full'u
    # 2026-12-04'te kalkti — profil de 720px sutunda)
    assert set(re.findall(r"\.pa-[a-z-]+", CSS)) == {".pa-wide"}
    # advisor.js: yalniz Eslesme'nin kullandigi saf yardimcilar
    assert "window.PickAdvisor = { tierIndex, counterRecords, reverseCounterRecords };" in ADVISOR
    assert "function analyze(" not in ADVISOR and "function buildGroupIndex(" not in ADVISOR
    assert "MOCK_ADVISOR" not in MOCK and "champ_info" not in MOCK


def test_meta_and_matchup_stay_in_the_champselect_group():
    nav = HTML[HTML.index('data-i18n="common.nav_group_champselect"'):]
    nav = nav[:nav.index('<div class="sb-gap"')]
    assert re.findall(r'data-view="([a-z]+)"', nav) == ["meta", "matchup"]
    assert TR["common.nav_group_champselect"] == "Şampiyon Seçimi"
    assert "meta: loadMeta" in APP and "matchup: loadMatchup" in APP
    # Ortak veri katmani yerinde (Eslesme + Yonetim onbellek dusurme kullanir)
    assert "function fetchCounters()" in APP and "function paNames(tiers)" in APP
    assert "paCountersPromise = null;" in fn_body("function cpInvalidateCaches()")
    mo = fn_body("async function loadMatchup()")
    assert "fetchCounters()" in mo and "paNames(tiers)" in mo
    for key in ("matchup.champ_placeholder", "matchup.b_wr", "matchup.b_counter"):
        assert f't("{key}"' in APP and key in TR and key in EN, key
    # Genislik istisnasi artik yalniz Yonetim'de
    assert '$("#main").classList.toggle("pa-wide", name === "control");' in APP
    assert 'window.MOCK_META_FALLBACK || {}' in MOCK


def test_unknown_or_forbidden_view_falls_back_to_default():
    allowed = fn_body("function viewAllowed(name)")
    assert "Object.prototype.hasOwnProperty.call(loaders, name)" in allowed
    assert 'if (name === "health") return isGroupAdmin();' in allowed
    show = fn_body("function showView(name, forceReload = false)")
    first = show.splitlines()[1].strip()
    assert first == "if (!viewAllowed(name)) name = VIEW_FALLBACK;"
    assert 'const VIEW_FALLBACK = "balance";' in APP


# ── C) Saglik yalniz admine ─────────────────────────────────────


def test_health_entry_follows_the_same_rule_as_management():
    assert ('<button class="sb-item"        data-view="health"      type="button" '
            'data-i18n="common.tab_health" hidden></button>') in HTML
    nav = fn_body("function acRenderNav(names)")
    assert "const admin = isGroupAdmin();" in nav
    assert '$(\'.sb-item[data-view="control"]\').hidden = !admin;' in nav
    assert '$(\'.sb-item[data-view="health"]\').hidden = !admin;' in nav


def test_non_admin_never_requests_collector_health():
    load = fn_body("async function loadHealth()", APP_CODE)
    lines = [ln.strip() for ln in load.splitlines()[1:] if ln.strip()]
    assert lines[0] == "if (!isGroupAdmin()) return;"
    assert load.index("if (!isGroupAdmin()) return;") < load.index('api("/health/collectors")')
    # /health/collectors'i cagiran tek yer loadHealth
    assert APP_CODE.count('"/health/collectors"') == 1


def test_mock_health_list_is_admin_only_and_download_box_stays_in_account():
    i = MOCK.index('path === "/health/collectors"')
    seg = MOCK[i:i + 200]
    assert "const denied = adminGuard(opts);" in seg and "if (denied) return denied;" in seg
    # Normal uye "Collector indir" kutusunu Hesabim'da gormeye devam eder.
    assert 'dlRender(box.querySelector(".acc-dl-slot"));' in APP
