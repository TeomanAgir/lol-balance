# test_management_ui_g41.py — GOREV 41 web arayuzu, dilim W2: ana uygulama.
# (admin_contract §3, §4.3-§4.6, §6, §9.1)
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir. Kilitlenenler:
#   1) Sifre kapisi / X-Admin-Key kalintisi yok (kod, isaretleme, stil, sozluk, mock).
#   2) Yonetim girisi ve sayfasi groups[].is_admin'e bagli.
#   3) Gecmis include_pending=1 kullanir; diger mac listesi cagrilari kullanmaz;
#      bekleyen kart/detay rating degisimi basmaz; yeni oyuncu baglantisiz + "yeni".
#   4) Onay / Reddedilenler / Engelleme basvurusu sekmeleri ve uclari; 409 akisi.
#   5) Yeni kodda yerel onay/uyari kutusu yok.
#   6) Collector indir: sabit adres, GitHub istegi kimlik bilgisi tasimaz.
#   7) i18n esligi + mock senaryolari.

import re
from pathlib import Path

from test_i18n import load_dict, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
HTML = (WEBUI / "index.html").read_text(encoding="utf-8")
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")
MOCK = (WEBUI / "mock_api.js").read_text(encoding="utf-8")
TR, EN = load_dict("tr"), load_dict("en")


def fn_body(sig, text=APP):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


# ── 1) Sifre kapisi kalkti ──────────────────────────────────────


def test_password_gate_is_gone_everywhere():
    for gone in ("X-Admin-Key", "adminKey", "/admin/ping", "renderControlGate", "cp-lock",
                 "cp-gate", "admin: true", "unlocked_badge"):
        assert gone not in APP_CODE, gone
    for gone in (".cp-gate", ".cp-lock", ".cp-badge"):
        assert gone not in CSS, gone
    for d in (TR, EN):
        left = [k for k in d if k.startswith(("control.gate_", "control.lock", "control.unlocked"))
                or k in ("control.err_wrong", "control.err_not_configured", "control.locked")]
        assert not left, left
    assert "X-Admin-Key" not in strip_js_comments(MOCK) and "MOCK_ADMIN_KEY" not in MOCK


# ── 2) Yonetim yalniz admine ────────────────────────────────────


def test_management_entry_and_page_follow_is_admin():
    body = fn_body("function isGroupAdmin()")
    assert "g.name === state.group && g.is_admin === true" in body
    assert "if (me.is_sysadmin) return true;" in body
    nav = fn_body("function acRenderNav(names)")
    assert "const admin = isGroupAdmin();" in nav
    assert '$(\'.sb-item[data-view="control"]\').hidden = !admin;' in nav
    assert ('<button class="sb-item"        data-view="control"     type="button" '
            'data-i18n="common.tab_control" hidden></button>') in HTML
    load = fn_body("async function loadControl()")
    assert 'if (!isGroupAdmin()) {' in load and 't("control.forbidden")' in load
    assert TR["common.tab_control"] == "Yönetim"


def test_tabs_and_default_is_approval_with_counter():
    m = re.search(r"const CP_TABS = \[(.*?)\];", APP, re.S)
    ids = re.findall(r'id: "([a-z]+)"', m.group(1))
    assert ids == ["approve", "rejected", "matches", "players", "maint", "meta", "banreq"]
    assert re.search(r"const cp = \{\s*tab: \"approve\",", APP)
    assert 't("control.tab_count", { label: t(tb.label), n })' in fn_body("function cpTabLabel(tb)")
    # #yonetim derin baglantisi Onay alt sekmesini acar
    assert 'else { cp.tab = "approve"; showView("control"); }' in APP


# ── 3) Gecmis + bekleyen mac ────────────────────────────────────


def test_only_history_reads_pending_submissions():
    assert APP_CODE.count("include_pending") == 1
    hist = fn_body("async function loadMatches()")
    assert "api(`/matches?paged=1&limit=${MH_PAGE}&include_pending=1`)" in hist
    assert "state.matches = list.filter(m => m.id != null);" in hist
    # diger liste cagrilari (profil endeksi, Yonetim) parametresiz kalir
    for call in re.findall(r'api\("/matches\?[^"]*"\)', APP_CODE):
        if "limit=20&" not in call:
            assert "include_pending" not in call, call


def test_pending_card_and_detail_show_no_rating_and_no_admin_buttons():
    # arayuz turu 2026-12-04: Gecmis satiri ortak mac satiridir (mr-); bekleyen
    # satir puan degisimi tasimaz, detayi satir icinde /submissions/{id}'den acar.
    conv = fn_body("function mrFromGroupMatch(m, povIds)")
    assert "delta: pending ? null : mrScoreDelta(pov.rating_change)," in conv
    assert "(r.pending ? pendBadgeHtml(r.status) : \"\")" in fn_body("function matchRowHtml(r, ctx)")
    det = fn_body("async function mhToggle(key)")
    assert "api(`/submissions/${Number(m.submission_id)}`)" in det
    assert 'd.state === "approved" && d.match_id != null' in det
    for admin_only in ("/approve", "/reject", "cp-sub", "/admin/"):
        assert admin_only not in det, admin_only
    md = fn_body("function matchDetailHtml(m, statKey)")
    assert "const pend = m.id == null;" in md and '"matchdetail.title_rejected" : "matchdetail.title_pending"' in md
    assert "cp-sub" not in md and "/admin/" not in md


def test_new_players_have_no_profile_link_and_a_new_tag():
    name = fn_body("function mdNameHtml(side, id, inner)")
    assert name.startswith("function mdNameHtml(side, id, inner) {\n    if (id == null || mdPlain) return `<span")
    assert "isNew: !!p.is_new_player" in APP
    assert APP_CODE.count("mdNewTagHtml()") >= 4   # gecmis karti, detay satiri (2 taraf), build satiri
    assert '.md-new-tag {' in CSS and '.pend-badge {' in CSS


# ── 4) Onay, Reddedilenler, Engelleme basvurusu ─────────────────


def test_submission_endpoints_and_review_card():
    assert 'api("/admin/submissions?state=pending")' in fn_body("async function cpFetchData()")
    assert "api(`/admin/submissions?state=${kind}`)" in APP
    assert "api(`/admin/submissions/${id}/positions`, { method: \"PUT\", body: { positions } })" in APP
    assert "api(`/admin/submissions/${id}/approve`, { method: \"POST\" })" in APP
    assert "api(`/admin/submissions/${id}/reject`, { method: \"POST\" })" in APP
    card = fn_body("function cpSubCardHtml(s, kind)")
    assert "matchDetailHtml(m, cp.subStat[id])" in card          # mevcut mac cizimi
    assert "mdPlain = true;" in card and "finally { mdPlain = false; }" in card
    assert 'if (kind === "approve") acts.push(' in card          # Reddedilenler'de ret yok
    assert 'if (s.via_key) return esc(t("control.sub_via_key"));' in APP
    # istatistik duzenleme alani yok
    assert "stats" not in card


def test_submission_role_fix_keys_new_player_by_puuid():
    # W3 (admin_contract §4.3/§4.4): mevcut oyuncu → oyuncu id'si; yeni oyuncu
    # (player_id null) → onizlemedeki puuid; puuid de null ise satir kilitli.
    ed = fn_body("function cpSubRoleEditorHtml(s)")
    assert ('const key = p.player_id != null ? String(p.player_id) : '
            '(p.puuid ? String(p.puuid) : null);') in ed
    assert '` data-subkey="${esc(key)}"`' in ed
    lock = 'const locked = s.preview.participants.some(p => p.player_id == null && !p.puuid);'
    assert lock in ed
    assert '${locked ? `<p class="cp-sec-note">${esc(t("control.sub_new_role_locked"))}</p>` : ""}' in ed
    save = fn_body("function cpSubSaveRoles(btn, box, id)")
    assert 'card.querySelectorAll(".role-editor select[data-subkey]")' in save
    assert 'positions[sel.dataset.subkey] = sel.value === "" ? null : sel.value;' in save
    # mock: her katilimci puuid tasir, yeni oyuncu puuid anahtariyla duzeltilir
    assert 'puuid: `mock-puuid-new-${n}`' in MOCK
    assert '(pp.puuid != null && pp.puuid === key)' in MOCK
    assert "_puuid" not in MOCK


def test_management_tab_has_no_native_dialogs():
    # W3: Yonetim sekmesinin TAMAMI (bolum basindan Hesaplar bolumune kadar)
    # yerel onay/uyari kutusu kullanmaz; hepsi sayfa ici cpAsk'tan gecer.
    start = APP_CODE.index("const CP_STATUS_KEY = {")
    end = APP_CODE.index("let acAppStarted = false;")
    block = APP_CODE[start:end]
    for bad in ("confirm(", "alert(", "prompt("):
        assert not re.search(r"(?<![\w.])" + re.escape(bad), block), bad
    ask = fn_body("function cpAsk({")
    assert 'role="alertdialog" aria-modal="true"' in ask and 'e.key === "Escape"' in ask
    for call in ('t("control.void_confirm", { id: matchId })', 't("control.unvoid_confirm", { id: matchId })',
                 't("roulette.unlink_confirm")', 't("control.replay_confirm")',
                 't("control.meta_force_confirm2")', 't("control.meta_revert_confirm", { id })'):
        assert f"await cpAsk({{ text: {call}" in APP, call
    for k in ("control.ask_title", "control.ask_ok", "control.ask_cancel", "control.ask_discard"):
        assert k in TR and k in EN


def test_conflict_is_explained_and_list_refreshed():
    act = fn_body("function cpSubAction(btn, box, busyKey, run)")
    assert "if (e.status !== 409) throw e;" in act
    assert 't("control.sub_conflict", { detail: e.message })' in act
    assert "cpAction(btn, box, busyKey" in act   # cpAction onbellekleri dusurur + tazeler


def test_ban_request_form():
    pane = fn_body("function cpBanReqPaneHtml()")
    assert 'maxlength="${BR_REASON_MAX}"' in pane
    assert "const BR_REASON_MAX = 500;" in APP
    targets = fn_body("function cpBanReqTargets()")
    assert "if (p.profile_id == null || p.profile_id === mine) return;" in targets
    click = fn_body("function cpBanReqClick(btn, box)")
    assert ('api("/admin/ban-requests",\n          { method: "POST", body: { profile_id: Number(d.target), '
            'kind: d.kind, reason } })') in click
    assert "fail(e.message);" in click   # 409 / 422 formda
    assert 'api("/admin/ban-requests")' in APP
    for code in (pane, targets, click):
        assert "email" not in code


# ── 5) Yerel onay kutusu yeni kodda yok ─────────────────────────


def test_new_code_uses_no_native_dialogs():
    for sig in ("function cpSubCardHtml(s, kind)", "function cpSubClick(btn, box)",
                "function cpSubAction(btn, box, busyKey, run)", "function cpSubSaveRoles(btn, box, id)",
                "function cpBanReqClick(btn, box)", "function cpBanReqPaneHtml()",
                "async function mhToggle(key)", "function dlRender(slot)",
                "async function loadControl()", "function cpFail(e)"):
        body = strip_js_comments(fn_body(sig))
        for bad in ("confirm(", "alert(", "prompt("):
            assert not re.search(r"(?<![\w.])" + re.escape(bad), body), (sig, bad)
    # ret iki adimli, kart icinde
    assert 'cp.subRejectAsk = id;' in APP and 'cp-subno-yes' in APP


# ── 6) Collector indir ──────────────────────────────────────────


def test_download_button_and_version_lookup():
    assert ('const DL_URL = "https://github.com/TeomanAgir/lol-balance/releases/latest/download/'
            'LoLBalanceCollector.exe";') in APP
    assert 'const DL_API = "https://api.github.com/repos/TeomanAgir/lol-balance/releases/latest";' in APP
    ver = fn_body("function dlVersion()")
    assert 'credentials: "omit"' in ver and 'referrerPolicy: "no-referrer"' in ver
    assert "CONFIG.USE_MOCK" in ver               # mock'ta GitHub'a istek yok
    assert ".catch(() => null)" in ver            # okunamazsa surum gizli kalir
    assert "if (!dlVersionPromise)" in ver        # oturum boyunca onbellek
    assert '<span class="dl-ver" hidden></span>' in fn_body("function dlHtml()")
    assert '<div id="dl-health"></div>' in HTML
    assert 'dlRender(box.querySelector(".acc-dl-slot"));' in APP
    assert "Daha fazla bilgi" in TR["dl.note"]


# ── 7) i18n + mock ──────────────────────────────────────────────


def test_new_keys_exist_in_both_languages():
    keys = set(re.findall(r'"((?:control|matches|matchdetail|dl)\.[a-z0-9_]+)"', APP_CODE))
    keys = {k for k in keys if not k.endswith("_")}
    keys |= {f"control.br_kind_{k}{s}" for k in ("submit", "access") for s in ("", "_desc")}
    keys |= {f"control.br_st_{k}" for k in ("open", "accepted", "dismissed")}
    missing = sorted(k for k in keys if (k not in TR or k not in EN)
                     and not k.startswith(("control.filter_", "control.meta_")))
    assert not missing, missing
    for k in ("control.tab_approve", "control.tab_rejected", "control.tab_banreq", "dl.btn",
              "matches.pending_badge", "matches.new_player_tag"):
        assert k in TR and k in EN


def test_mock_serves_the_approval_layer_with_scenarios():
    for frag in ("include_pending=(1|true)", r"/^\/submissions\/(\d+)$/",
                 r"/^\/admin\/submissions(?:\?(.*))?$/",
                 r"/^\/admin\/submissions\/(\d+)\/(positions|approve|reject)$/",
                 'path === "/admin/ban-requests"', "is_admin: isAdmin", "is_admin: true"):
        assert frag in MOCK, frag
    guard = MOCK[MOCK.index("const adminGuard"):MOCK.index("};", MOCK.index("const adminGuard"))]
    assert "isMockAdmin(cur.account" in guard
    subs = MOCK[MOCK.index("const mockSubs = ["):MOCK.index("];", MOCK.index("const mockSubs = ["))]
    assert 'state: "pending", via_key: true' in subs and "newSlots" in subs
    assert 'state: "rejected"' in subs
    assert "`Player${n}#FAKE`" in MOCK
