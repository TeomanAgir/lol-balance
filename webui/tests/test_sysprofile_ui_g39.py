# test_sysprofile_ui_g39.py — GOREV 39 web arayuzu, 2. tur: sistem profili (auth_contract §6).
#
# Node YOK: kanit kaynak duzeyindedir. Kilitlenenler:
#   1) Tek giris noktasi openSystemProfile + geri zinciri (profilden profile ag).
#   2) Grup bagimsizlik: /profiles uclari X-Group tasimaz; rating'ler toplanmaz.
#   3) Grup karti: uye ise o gruba gecip (tam yenileme) grup profilini acar.
#   4) Vitrin: rozet karti yeniden kullanilir; duzenleyici en cok 6, kaynak her
#      grubun KENDI rozet ucu; sabitle/sabiti kaldir PUT /profiles/me/showcase.
#   5) Birlesik gecmis: ince kart + imlecli "daha fazla" + kart icinde TAM detay
#      (matchDetailHtml yeniden kullanilir, kopya yok); addan sistem profiline.
#   6) mock_api.js /profiles uclari.

import re
from pathlib import Path

from test_i18n import load_dict, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
MOCK = (WEBUI / "mock_api.js").read_text(encoding="utf-8")
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")


def fn_body(sig, text=APP):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


def section():
    return APP[APP.index("// ── Sistem profili (GÖREV 39 §6, 2. tur"):APP.index('// Grup profilindeki "Sistem profili" düğmesi')]


# ── 1) Giris noktasi + geri zinciri ─────────────────────────────


def test_single_entry_point_and_back_chain():
    assert APP_CODE.count("function openSystemProfile(") == 1
    body = fn_body("function openSystemProfile(profileId, fromNav)")
    assert 'if (from === "sysprofile") pushBack(sysFrame());' in body
    assert 'else if (from === "profile") pushBack(profileFrame());' in body
    assert 'showView("sysprofile")' in body
    restore = fn_body("function restoreFrame(f)")
    assert 'if (f.view === "sysprofile")' in restore and "state.sysProfileId = f.profileId;" in restore
    assert 'if (from === "sysprofile") { goBack("sysprofile", "balance"); return; }' in APP
    # grup profilinden geri: sistem profiline (zincirden)
    assert 'if (state.profileFrom === "sysprofile") { goBack("sysprofile", "balance"); return; }' in APP
    assert 'else if (src === "sysprofile") pushBack(sysFrame());' in fn_body("function openProfile(id, from)")
    assert '"sysprofile"' in APP[APP.index("const BACK_VIEWS"):APP.index("const BACK_VIEWS") + 120]


def test_nav_item_opens_own_profile():
    assert 'openSystemProfile(state.me ? state.me.profile_id : null, true)' in APP


# ── 2) Grup bagimsizlik, rating toplanmaz ──────────────────────


def test_profiles_endpoints_are_groupless():
    assert "const AC_GROUPLESS = /^\\/(auth|sys|profiles)(\\/|$)/;" in APP
    s = section()
    assert "api(`/profiles/${id}`)" in s
    assert "api(`/profiles/${id}/matches?limit=${SP_PAGE}`)" in s
    assert "api(`/profiles/${sp.id}/matches/${encodeURIComponent(group)}/${Number(matchId)}`)" in s
    # /profiles cagrilarinda grup ezilmez
    assert not re.search(r"api\(`/profiles[^)]*group:", s)


def test_ratings_are_never_combined():
    hero = fn_body("function spHeroHtml(p)")
    assert "p.totals" in hero
    assert "rating" not in hero.replace("sysprofile.totals_note", "")
    assert "score" not in hero
    # puan yalniz grup kartinda, kendi degeriyle
    card = fn_body("function spGroupCardHtml(g, i)")
    assert "fmtRating(r.score)" in card
    assert not re.search(r"reduce\([^)]*score", section())


# ── 3) Grup karti ───────────────────────────────────────────────


def test_group_card_enters_only_member_groups_with_full_reload():
    assert "const spCanEnter = (g) => !!(state.me && (state.me.groups || []).some(x => x.name === g.name));" in APP
    card = fn_body("function spGroupCardHtml(g, i)")
    assert 'data-sp="group"' in card and "sysprofile.group_not_member" in card
    go = fn_body("function spOpenGroup(g)")
    assert 'if (g.name === state.group) { openProfile(Number(g.player_id), "sysprofile"); return; }' in go
    assert 'reloadForGroupChange(g.name, "#oyuncu=" + Number(g.player_id));' in go
    enter = fn_body("function acEnterApp(me)")
    assert "/^#oyuncu=(\\d+)$/.exec(location.hash)" in enter
    assert 'openProfile(Number(op[1]), "leaderboard")' in enter
    rel = fn_body("function reloadForGroupChange(name, hash)")
    assert "if (hash) history.replaceState(null, \"\", location.pathname + location.search + hash);" in rel


# ── 4) Vitrin ───────────────────────────────────────────────────


def test_showcase_reuses_badge_card_and_tip():
    s = section()
    assert "badgeCard(spBadgeView(b))" in s
    assert "openBadgeTip(card, b)" in s
    assert "badgeBindImages(root)" in s
    # her rozetin hangi gruptan geldigi yazilir
    assert 'class="sp-badge-grp">${esc(b.group_label || b.group || "")}' in s


def test_showcase_editor_limits_and_sources():
    s = section()
    assert "const SP_SHOWCASE_MAX = 6;" in s
    pool = fn_body("async function spLoadPool()")
    assert "api(`/players/${Number(g.player_id)}/badges`, { group: g.name })" in pool
    assert "badgeLocked(b)" in pool   # yalniz kazanilmis rozetler
    assert "else if (sp.draft.length < SP_SHOWCASE_MAX) sp.draft.push" in s
    save = fn_body("async function spSaveShowcase(badges, pinned)")
    assert 'api("/profiles/me/showcase", { method: "PUT", body: { badges, pinned_match: pinned } })' in save
    assert "toast(e.message)" in save   # 422 detail gosterilir
    # yalniz KENDI profilinde duzenleme ve sabitleme
    assert "const editBtn = own && !sp.editing" in s
    assert "const pinBtn = spIsOwn() && where !== \"pin\"" in s


def test_api_group_override_for_badge_sources():
    body = fn_body("async function api(path")
    assert "const xGroup = group !== undefined ? group : state.group;" in body


# ── 5) Birlesik gecmis ──────────────────────────────────────────


def test_history_row_is_the_shared_match_row():
    # arayuz turu 2026-12-04: ince kart yerine ortak mac satiri (mr-); pov profil sahibi.
    card = fn_body("function spCardHtml(it, where)")
    assert "return matchRowHtml(mrFromProfileItem(it, sp.prof ? sp.prof.profile_id : null), {" in card
    assert "extraHtml: pinBtn" in card and 'data-sp="pin"' in card
    conv = fn_body("function mrFromProfileItem(it, ownerPid)")
    for part in ("groupLabel: it.group_label || it.group", 'delta: rc && typeof rc.delta === "number" ? rc.delta : null',
                 "won: !!it.won", "kills: null,"):
        assert part in conv, part
    # rulet maci delta tasimaz (rating_change null -> puan degisimi hic cizilmez)
    assert 'typeof p.delta === "number"' in fn_body("function mrKdaHtml(p)")


def test_expanded_card_reuses_match_detail_renderer():
    det = fn_body("function spDetailHtml(it, o)")
    assert "matchDetailHtml(m, o.stat)" in det
    assert "mdCtx = {" in det and "mdCtx = null;" in det
    assert "bindBuildTips(root)" in fn_body("function spAfterRender(root)")
    assert "function matchDetailHtml(m, statKey)" in APP
    # mdNameHtml sistem baglaminda profile_id tasir
    name = fn_body("function mdNameHtml(side, id, inner)")
    assert 'data-profile="${pid == null ? "" : Number(pid)}"' in name


def test_name_in_expanded_detail_goes_to_system_profile_or_notes():
    s = section()
    assert "if (nameBtn.dataset.profile) { openSystemProfile(Number(nameBtn.dataset.profile)); return; }" in s
    assert 't("sysprofile.not_registered_name", { name: part ? part.display_name : "?" })' in s


def test_cursor_pagination():
    more = fn_body("async function spMore(btn)")
    assert "before=${encodeURIComponent(sp.next)}" in more
    assert "sp.items = sp.items.concat(" in more
    # madde 6: liste govdesi ayri cizilir (suzgec cubugu yerinde kalir)
    assert 'data-sp="more"' in fn_body("function spListHtml()")
    assert "${spListHtml()}" in fn_body("function spHistoryHtml()")


def test_escaping_of_server_text():
    s = section()
    for frag in ("esc(p.display_name", "esc(c.champion)", "esc(g.label || g.name)", "esc(g.display_name",
                 "(p.riot_ids || []).map(esc)"):
        assert frag in s, frag


# ── stil + i18n + mock ──────────────────────────────────────────


def test_sp_styles_exist_and_profile_fonts_stay_scoped():
    for sel in (".mr-row", ".mr-main", ".mr-detail", ".sp-pin", ".sp-gcard", ".sp-badge", ".sp-groups"):
        assert re.search(re.escape(sel) + r"\s*\{", CSS), sel
    blk = re.search(r"#view-sysprofile \{(.*?)\}", CSS, re.S).group(1)
    assert "font" not in blk and "--display" not in blk   # konsept fontlari yalniz grup profilinde


def test_new_keys_in_both_dictionaries():
    tr, en = load_dict("tr"), load_dict("en")
    keys = set(re.findall(r'"(sysprofile\.[a-z0-9_]+)"', APP)) | {"common.back_sysprofile"}
    missing = sorted(k for k in keys if k not in tr or k not in en)
    assert not missing, missing
    assert "sysprofile.soon_title" not in tr   # yer tutucu emekli


def test_mock_serves_profile_endpoints():
    for frag in ('path.startsWith("/profiles/")', 'path === "/profiles/me/showcase"',
                 "function profilePayload(acct)", "function profileHistory(acct)",
                 "function putShowcase(acct, body)", '"Vitrinde en çok 6 rozet olabilir."',
                 '"Aynı rozet vitrine iki kez eklenemez."', 'next: start + limit < all.length'):
        assert frag in MOCK, frag
