# test_ui_tur3_profile_history.py — arayuz turu 2026-12-04, madde 5, 5.a, 5.b, 6
# (+ "Satirda on oyuncu" ve detayda her oyuncunun puan degisimi).
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir. Kilitlenenler:
#   A) Grup profilinde mac gecmisi (GET /players/{id}/matches, ortak satir,
#      sayfalama, bos/hata durumu, ad → grup profili); "Diger" bolumu silindi.
#   A2) Kaide yerlesimi (5.a) ve simgeli sistem profili dugmesi (5.b).
#   B) Sistem profili suzgec + siralama (sunucu tarafi; imlec-suzgec baglantisi,
#      bekletme, yaris korumasi, total, bos durum, 422).
#   C) Sistem profili satirinda on oyuncu (participants / winner_team).
#   D) Mac detayinda her oyuncunun puan degisimi (tek cizici).
#   E) i18n eksiksiz + olu anahtar yok; mock contract sekilleri.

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


# ── A) Grup profilinde mac gecmisi ──────────────────────────────


def test_group_profile_history_uses_new_endpoint_and_paging():
    load = fn_body("async function pmLoad(pid)")
    assert "api(`/players/${Number(pid)}/matches?limit=${PM_PAGE}${pm.q}`)" in load
    assert "const PM_PAGE = 20;" in APP
    more = fn_body("async function pmMore()")
    assert "&before=${encodeURIComponent(pm.next)}${pm.q}" in more
    assert "pm.items = pm.items.concat(" in more
    # "Daha fazla" yalniz next varken
    assert "const pmMoreHtml = () => pm.next" in APP
    # yaris: profil degisirse eski yanit cizilmez
    assert "if (seq !== pm.seq) return;" in load
    # profil kalanini BEKLETMEZ: yuklemeden sonra ayri cagri
    assert "pmLoad(state.profileId);" in fn_body("async function loadProfile()")


def test_group_profile_section_sits_under_badges_and_other_is_gone():
    prof = fn_body("function profileHtml(s)")
    assert "${badgeSec}${matchSec}</div>" in prof
    assert 'id="prof-matches"' in prof
    for gone in ("otherSec", "profile.other_title", "favItemCard", "fi-card", "fi-row", "fi-name", "fi-sub"):
        assert gone not in APP_CODE, gone
    for gone in (".fi-row", ".fi-card", ".fi-name", ".fi-sub"):
        assert gone not in CSS, gone
    assert "profile.other_title" not in TR and "profile.other_title" not in EN


def test_group_profile_rows_use_shared_row_with_profile_owner_pov():
    row = fn_body("function pmRowHtml(m)")
    assert "mrFromGroupMatch(m, pm.pid)" in row
    assert "matchRowHtml(r, {" in row and 'names: "player"' in row and "isMe" in row
    assert "matchDetailHtml(m, o.stat)" in row   # oge tam mac → istek atilmaz
    rnd = fn_body("function pmListHtml()")
    for k in ("common.loading", "profile.matches_empty", "pm.err", '<ul class="mr-list">'):
        assert k in rnd, k


def test_group_profile_names_go_to_group_profile_keeping_back_chain():
    i = APP.index('$("#profile-body").addEventListener("click"')
    h = APP[i:APP.index("\n  });\n", i)]
    assert 'e.target.closest("#prof-matches")' in h
    # kaynak verilmez → openProfile "profile"den cagrildigini bilir, zincir korunur
    assert "openProfile(Number(nameBtn.dataset.player));" in h
    assert "mrToggleKey(e)" in h and "pmRerender(key" in h
    assert 'fresh.querySelector(".mr-toggle")' in fn_body("function pmRerender(key, focusSel)")


# ── A2) Kaide (5.a) + simge dugme (5.b) ─────────────────────────


def test_banner_tiles_order_and_fav_item_last():
    # [Profil kalibi 2026-12-04] 5.a'nin icerigi eş kutulara tasindi: mac (G/M alt
    # satirda) → oran → KDA → koridor → karakter → (varsa) favori esya.
    prof = fn_body("function profileHtml(s)")
    tiles = prof[prof.index("const tiles = ["):prof.index("const head =")]
    order = ['t("profile.nb_matches")', 't("profile.nb_winrate")', 't("profile.card_kda")',
             't("profile.card_role")', 't("profile.card_champion")', 't("profile.card_fav_item")']
    idx = [tiles.index(k) for k in order]
    assert idx == sorted(idx)
    assert "k2-g" in tiles and "k2-m" in tiles
    assert "if (fi) {" in tiles   # veri yoksa kutu cizilmez (eski kural)
    for k in ("itemIconSrc(iid)", "esc(itemName(iid))", "profile.fav_item_matches"):
        assert k in tiles, k
    assert "function favItemNb(" not in APP   # eski rakam blogu kalkti


def test_banner_narrow_screen_stacks_and_long_names_truncate():
    # Dar sutunda (<600px) baslik tek sutuna iner, vitrin ada'nin altina gecer.
    narrow = CSS[CSS.index("@container main (max-width: 599px) {\n  .p2-top"):]
    narrow = narrow[:narrow.index("\n}\n")]
    assert ".p2-top { grid-template-columns: minmax(0, 1fr);" in narrow
    assert "border-top: 1px solid var(--line)" in narrow   # .p2-show ustte cizgiyle ayrilir
    # Uzun esya / karakter adi kutuyu tasirmaz: kirpilir.
    txt = css_block(".p2-txt")
    assert "min-width: 0;" in txt and "text-overflow: ellipsis;" in txt and "white-space: nowrap;" in txt
    assert "min-width: 0;" in css_block(".p2-tile")


def test_sysprofile_button_is_an_icon_with_accessible_name():
    btn = fn_body("function acSysProfileBtnHtml(pid)")
    assert 'aria-label="${label}" title="${label}"' in btn
    assert 'const label = esc(t("account.sysprofile_btn"));' in btn
    assert "${AC_SYSPROF_ICON}" in btn
    assert 'aria-disabled="true"' in btn   # profile_id null → acilmaz, not cikar
    icon = APP[APP.index("const AC_SYSPROF_ICON"):APP.index("function acSysProfileBtnHtml")]
    assert 'aria-hidden="true"' in icon and "currentColor" in icon and "<img" not in icon
    css = css_block(".ac-sysprof-btn")
    assert "width: 46px;" in css and "height: 46px;" in css
    assert "border: 1.5px solid var(--brass);" in css
    assert ".ac-sysprof-btn:focus-visible" in CSS and ".ac-sysprof-btn:hover" in CSS
    # eski metin dugme stili kalkti
    assert not re.search(r"\.ac-btn[\s,{:.]", CSS)


# ── B) Suzgec + siralama ────────────────────────────────────────


def test_filter_query_uses_contract_params():
    q = fn_body("function mfQuery(f)")
    for p in ("champion=", "result=", "position=", "min_kda=", "sort="):
        assert p in q, p
    assert 'f.sort !== "newest"' in q   # varsayilan → parametresiz istek
    assert set(re.findall(r"(\w+): \"sysprofile\.sort_\1\"", APP)) == {
        "newest", "oldest", "kda_desc", "kda_asc", "duration_desc", "duration_asc"}


def test_refetch_resets_cursor_and_only_last_response_renders():
    rf = fn_body("async function spRefetch()")
    assert "const seq = ++sp.seq;" in rf
    assert "api(`/profiles/${id}/matches?limit=${SP_PAGE}${q}`)" in rf   # imlec YOK
    assert rf.count("if (seq !== sp.seq || sp.id !== id) return;") == 2
    assert "sp.q = q;" in rf and "sp.total = " in rf
    # 422: kisa hata, liste bozulmaz (items/next/q degismez)
    err = rf[rf.index("catch (e)"):rf.index("sp.items = ")]
    assert 'e.status === 422 ? t("sysprofile.f_invalid")' in err
    assert "sp.items" not in err and "sp.next" not in err


def test_more_sends_cursor_with_the_query_it_came_from():
    more = fn_body("async function spMore(btn)")
    assert "&before=${encodeURIComponent(sp.next)}${sp.q}" in more
    assert "const seq = sp.seq;" in more and "seq !== sp.seq" in more
    assert "sp.listBusy" in more


def test_text_inputs_are_debounced_and_partial_champion_does_not_fetch():
    assert "const MF_DEBOUNCE_MS = 300;" in APP
    assert "st.timer = setTimeout(mf.refetch, MF_DEBOUNCE_MS);" in fn_body("function mfApplySoon(mf)")
    i = APP.index('root.addEventListener("input"')
    h = APP[i:APP.index("\n    });\n", i)]
    assert "if (!known) return;" in h and "mfApplySoon(mf);" in h
    kda = fn_body("function mfKdaValue(raw)")
    assert 'replace(",", ".")' in kda and "n >= 0 && n <= 99" in kda
    # gecersiz KDA'da istek atilmaz
    assert 'if (kda.err) { sp.fErr = t("sysprofile.f_kda_invalid"); mfSync(spMf); return; }' in fn_body("async function spRefetch()")


def test_bar_is_synced_not_rebuilt_and_uses_meta_pattern():
    # [Filtreler paneli 2026-12-05] Cubuk yerine ortak pencere (mf-); senkron ayni kural.
    sync = fn_body("function mfSync(mf)")
    assert 'b.setAttribute("aria-pressed", String(on));' in sync
    assert 'dlg.querySelector(".mf-clear").hidden = !mfFiltersActive(st.f);' in sync
    assert "dlg.innerHTML" not in sync and "btn.innerHTML" not in sync   # pencere/dugme yeniden kurulmaz
    dlg = fn_body("function mfDialogHtml(mf)")
    assert 'posIconHtml(r, roleAbbr(r), "mf-role-ico")' in dlg
    assert 'role="combobox"' in dlg and 'aria-controls="${p}-sug"' in dlg
    assert "<select" in dlg
    assert 'common.n_matches' in fn_body("function mfHeadHtml(mf)")
    # Temizle yalniz etkin suzgecte gorunur
    assert '${mfFiltersActive(f) ? "" : " hidden"}' in dlg
    # champion onerileri Data Dragon sozlugunden (yeni uc yok)
    assert "Object.keys(DD.champs)" in APP[APP.index("const mfChampNames"):APP.index("function mfCanonChamp")]


def test_filtered_empty_state_and_reset_on_profile_change():
    lst = fn_body("function spListHtml()")
    assert "mfEmptyHtml()" in lst
    empty = APP[APP.index("const mfEmptyHtml"):APP.index("function mfSync(mf)")]
    assert 'sysprofile.f_empty' in empty and 'data-mf="clear"' in empty
    reset = fn_body("function spResetFor(id)")
    assert "f: mfDefaultFilters()" in reset and 'q: ""' in reset and "seq: sp.seq + 1" in reset
    assert "mfClose(spMf, false);" in reset   # yeni profil: pencere kapali baslar
    # sabitlenen kart suzgecten bagimsiz (pinItem sp.items'tan ya da detaydan gelir)
    assert "spRefetch" not in fn_body("async function spLoadPinned()")
    # suzgec durumu kalici depoya yazilmaz (bilesen + iki host)
    for a, b in (("const MF_SORT_KEYS", "async function pmMore()"),
                 ("const sp = {", "function spAfterRender(root)")):
        sec = APP[APP.index(a):APP.index(b)]
        assert "localStorage" not in strip_js_comments(sec) and "sessionStorage" not in sec


def test_filter_bar_css_wraps_on_narrow_screens():
    assert "flex-wrap: wrap;" in css_block(".mf-chips")
    assert "min-width: 0;" in css_block(".mf-opt") and "text-overflow: ellipsis;" in css_block(".mf-opt")
    assert "min-height: 40px;" in css_block(".mf-opt")
    assert "pointer-events: none;" in css_block(".mf-list.mf-busy")
    # eski her zaman acik kutu ve kurallari kalkti (olu kod yok)
    assert ".spf" not in CSS and "spf-" not in CSS
    for gone in ("spFilterBarHtml", "spSyncBar", "spFilterClick", "spDefaultFilters", "spFiltersActive",
                 "SP_SORT_KEYS", "spKdaValue", "spQuery", "spChampNames", "spCloseSug", "#sp-filters"):
        assert gone not in APP_CODE, gone


# ── C) On oyuncu ────────────────────────────────────────────────


def test_profile_rows_draw_participants_linking_to_system_profiles():
    conv = fn_body("function mrFromProfileItem(it, ownerPid)")
    assert "id: p.profile_id == null ? null : Number(p.profile_id)" in conv
    assert "pov: isPov(p)" in conv and "it.winner_team === 100 || it.winner_team === 200" in conv
    pl = fn_body("function mrPlayersHtml(r, c)")
    assert 'data-mr="sysprofile" data-profile="${Number(p.id)}"' in pl
    card = fn_body("function spCardHtml(it, where)")
    assert 'names: "profile", isMe: spIsMeProfile' in card
    i = APP.index('$("#sysprofile-body").addEventListener("click"')
    h = APP[i:i + 900]
    assert 'if (e.target.closest(".mf, [data-mf]")) return;' in h
    assert "if (pid !== sp.id) openSystemProfile(pid);" in h
    # sabitlenen kartin ogesi de ayni alanlari detaydan turetir
    pin = fn_body("function spItemFromMatch(group, m)")
    assert "participants: (m.participants || []).map(" in pin and "winner_team: m.winner_team" in pin


# ── D) Detayda her oyuncunun puan degisimi ──────────────────────


def test_match_detail_shows_every_players_delta_once():
    assert "const mdDeltaOf = (p, pend) => (!p || pend ? null : mrScoreDelta(p.rating_change));" in APP
    assert 'fmtDelta(d)' in APP[APP.index("const mdDeltaHtml"):APP.index("const mdKdaHtml")]
    det = fn_body("function matchDetailHtml(m, statKey)")
    assert "const pend = m.id == null;" in det
    assert "mdSide(r.blue, stat.key, pend), mdSide(r.red, stat.key, pend)" in det
    assert "mbRowHtml(mdRoleHtml(r.role), r.blue, r.red, pend)" in det
    assert 'mdKdaHtml(left.kda, "blue", left.delta)' in APP and 'mdKdaHtml(right.kda, "red", right.delta)' in APP
    assert APP_CODE.count("function matchDetailHtml(") == 1   # tek cizici
    assert ".md-delta {" in CSS


# ── E) i18n + mock ──────────────────────────────────────────────

NEW_KEYS = {
    "profile.matches_title", "profile.matches_empty", "profile.matches_more",
    "sysprofile.f_aria", "sysprofile.f_champion", "sysprofile.f_champion_ph", "sysprofile.f_result",
    "sysprofile.f_position", "sysprofile.f_all", "sysprofile.f_kda", "sysprofile.f_kda_ph",
    "sysprofile.f_kda_invalid", "sysprofile.f_sort", "sysprofile.sort_newest", "sysprofile.sort_oldest",
    "sysprofile.sort_kda_desc", "sysprofile.sort_kda_asc", "sysprofile.sort_duration_desc",
    "sysprofile.sort_duration_asc", "sysprofile.f_clear", "sysprofile.f_empty", "sysprofile.f_invalid",
    # Filtreler paneli (2026-12-05)
    "sysprofile.f_btn", "sysprofile.f_show", "sysprofile.f_done", "sysprofile.f_remove",
}


def test_new_keys_exist_in_both_languages_and_are_used():
    for k in NEW_KEYS:
        assert k in TR and k in EN, k
        assert f'"{k}"' in APP_CODE, k   # olu anahtar yok


def test_mock_player_matches_endpoint():
    assert r"/^\/players\/(\d+)\/matches(?:\?(.*))?$/" in MOCK
    assert 'limit < 1 || limit > 50' in MOCK
    assert '(m.status === "valid" || m.status === "roulette")' in MOCK
    assert "b.id - a.id" in MOCK


def test_mock_profile_filters_total_participants_and_cursor_binding():
    for frag in ("function profileFilters(q)", "function applyProfileFilters(rows, f)", "total: all.length",
                 'if (cm[2] !== fl.sig) return err(422', "winner_team: m.winner_team",
                 "participants: [100, 200].flatMap(", "Math.max(1, s.deaths)"):
        assert frag in MOCK, frag
