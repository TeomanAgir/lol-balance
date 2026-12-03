# test_auth_ui_g39.py — GOREV 39 web arayuzu, 1. tur (auth_contract §3, §4, §5, §7).
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir — repodaki diger webui
# testlerinin yontemi. Kilitlenenler:
#   1) Kimlik katmani: tek sarmalayici; cerez (credentials), X-Group, X-Requested-With;
#      X-API-Key ve localStorage.apiKey tamamen kalkti; 401 -> giris ekrani; 429 Retry-After.
#   2) Token: adres cubugundan okunur okunmaz silinir, depoya yazilmaz, GOVDEDE gider.
#   3) Sifre alanlarinin autocomplete nitelikleri.
#   4) Grup degistirici, kendi satirim, sistem profili giris noktasi, Davetler ekrani.
#   5) mock_api.js oturum modeli + yeni uclar + profile_id.

import re
from pathlib import Path

from test_i18n import load_dict, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
MOCK = (WEBUI / "mock_api.js").read_text(encoding="utf-8")
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")
HTML = (WEBUI / "index.html").read_text(encoding="utf-8")


def fn_body(sig, text=APP):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


# ── 1) Kimlik katmani ───────────────────────────────────────────


def test_api_key_is_gone_from_code_and_markup():
    assert "X-API-Key" not in APP_CODE
    assert "state.apiKey" not in APP and "apiKey:" not in APP
    # Eski kayit yalniz TEMIZLENIR, okunmaz/yazilmaz.
    assert APP_CODE.count('"apiKey"') == 1
    assert 'localStorage.removeItem("apiKey")' in APP_CODE
    for gone in ('id="key-modal"', 'id="btn-key"', "keymodal."):
        assert gone not in HTML


def test_single_wrapper_sends_cookie_group_and_csrf_headers():
    body = fn_body("async function api(path")
    assert 'credentials: "same-origin"' in body
    assert 'const xGroup = group !== undefined ? group : state.group;' in body
    assert 'if (!AC_GROUPLESS.test(path) && xGroup) headers["X-Group"] = xGroup;' in body
    assert 'if (method !== "GET") headers["X-Requested-With"] = "lol-balance";' in body
    assert "const AC_GROUPLESS = /^\\/(auth|sys|profiles)(\\/|$)/;" in APP
    # admin anahtari oturumun USTUNE biner
    assert 'if (admin) headers["X-Admin-Key"]' in body


def test_no_direct_fetch_to_the_api_outside_the_wrapper():
    # window.fetch yalniz varlik dosyalari (ddragon/faq/rozet) icindir; API_BASE tek yerde.
    assert APP_CODE.count("CONFIG.API_BASE") == 1


def test_401_goes_to_login_and_auth_flows_handle_it_themselves():
    body = fn_body("async function api(path")
    assert re.search(r"res\.status === 401 && !authFlow\) \{\s*acSessionLost\(\);", body)
    lost = fn_body("function acSessionLost()")
    assert 'acShow("login", { notice: t("auth.session_expired") })' in lost
    # giris istegi 401'i kendisi "E-posta veya sifre hatali"ya cevirir
    assert 'api("/auth/login", { method: "POST", body: { email, password }, authFlow: true })' in APP
    assert 'e.status === 401 ? t("auth.err_login")' in APP


def test_429_shows_retry_after_seconds():
    body = fn_body("async function api(path")
    assert 'res.headers.get("Retry-After")' in body
    assert 't("auth.err_rate", { s: retryAfter })' in body


def test_relogin_after_a_started_app_reloads_the_page():
    body = fn_body("async function acAfterLogin()")
    assert "if (acAppStarted) { location.reload(); return; }" in body


# ── 2) Token'lar ────────────────────────────────────────────────


def test_tokens_are_read_from_the_hash_and_removed_immediately():
    body = fn_body("function acTakeHashToken()")
    assert "const AC_HASH_RE = /^#(davet|sifirla)=(.*)$/;" in APP
    read = body.index("AC_HASH_RE.exec(location.hash)")
    strip = body.index("history.replaceState(null, \"\", location.pathname + location.search)")
    use = body.index("acInviteToken = tok")
    assert read < strip < use


def test_tokens_never_touch_storage_or_logs():
    for line in APP_CODE.splitlines():
        if "Token" in line and ("Storage" in line or "console." in line):
            raise AssertionError(f"token depoya/log'a dokunuyor: {line.strip()}")
    assert "console.log" not in APP_CODE
    # localStorage'a yazilan tek sey dil (core.js) ve grup ADI
    writes = re.findall(r"localStorage\.setItem\(([^,]+),", APP_CODE)
    assert writes == ["AC_GROUP_STORE"], writes
    assert "sessionStorage" not in APP_CODE


def test_tokens_travel_in_the_body_never_in_the_url():
    assert 'api("/auth/invite/preview",\n        { method: "POST", body: { token: acInviteToken }, authFlow: true })' in APP
    assert "body: { token: acResetToken, new_password: pw }" in APP
    assert "const body = { token: acInviteToken, password: pw };" in APP
    assert not re.search(r"api\([^)]*token=", APP_CODE)


def test_invalid_link_is_one_explanatory_screen():
    assert APP.count('acShow("bad_link")') >= 4
    assert 's === "bad_link"' in APP
    tr = load_dict("tr")
    assert "bad_link_desc" in "".join(tr) and tr["auth.bad_link_title"]


def test_locked_invite_email_is_prefilled_and_readonly():
    i = APP.index('if (s === "invite")')
    block = APP[i:APP.index('if (s === "link_confirm")', i)]
    assert 'value="${esc(p.email)}" readonly aria-readonly="true"' in block
    # kilitli davette gövdedeki adres gonderilmez
    assert "if (!locked) body.email = email;" in APP


def test_logged_in_user_gets_the_add_riot_account_confirmation():
    body = fn_body("async function acOpenInvite(me)")
    assert 'acShow(me ? "link_confirm" : "invite")' in body
    assert 'body: { token: acInviteToken }, authFlow: true }' in APP
    assert 't("auth.err_invite_other_email")' in APP


# ── 3) autocomplete ─────────────────────────────────────────────


def test_password_fields_have_correct_autocomplete():
    login = APP[APP.index('if (s === "login")'):APP.index('if (s === "forgot")')]
    assert 'autocomplete="username"' in login and 'autocomplete="current-password"' in login
    for screen in ('if (s === "reset")', 'if (s === "invite")'):
        i = APP.index(screen)
        block = APP[i:APP.index("</form>`", i)]
        assert block.count('autocomplete="new-password"') == 2, screen
        assert 'autocomplete="current-password"' not in block
    acc = fn_body("function accHtml()")
    assert acc.count('autocomplete="current-password"') == 2   # sifre degistir + hesap sil
    assert acc.count('autocomplete="new-password"') == 2
    assert 'name="username" autocomplete="username"' in acc
    # her type="password" alaninin autocomplete'i var
    for m in re.finditer(r'type="password"[^`]*?(?=`)', APP):
        assert "autocomplete=" in m.group(0), m.group(0)


# ── 4) Gezinme, kendi satirim, sistem profili, davetler ────────


def test_group_switcher_hidden_for_a_single_group_and_falls_back():
    nav = fn_body("function acRenderNav(names)")
    assert '$("#ac-groupbox").hidden = names.length < 2;' in nav
    assert "o.textContent = " in nav   # etiket kacislanmis olur
    enter = fn_body("function acEnterApp(me)")
    assert "state.group = names.includes(saved) ? saved : names[0];" in enter
    assert 'id="ac-groupbox" class="ac-groupbox" hidden' in HTML


def test_app_shell_stays_hidden_until_the_session_is_known():
    assert '<div id="sb-app" class="sb-app" hidden>' in HTML
    assert APP_CODE.rstrip().endswith("acBoot();\n})();") or "  acBoot();\n})();" in APP
    assert 'if (!faqRouteFromHash()) showView("balance");' in fn_body("function acEnterApp(me)")


def test_own_rows_are_marked_in_board_roster_matches_and_detail():
    assert 'card.classList.toggle("ac-me", isMe(p.id));' in APP
    assert 'btn.closest("tr").classList.add("ac-me");' in APP
    assert "const me = isMe(p.player_id);" in APP
    assert 'const mine = mdCtx ? pid != null && pid === mdCtx.me : isMe(id);' in fn_body("function mdNameHtml(side, id, inner)")
    assert "state.myPlayerIds = new Set(groups" in APP
    for sel in (".board tr.ac-me", ".player-card.ac-me", ".team li.ac-me", ".md-name-btn.ac-me", ".ac-me-tag"):
        assert sel in CSS, sel


def test_system_profile_has_a_single_entry_point():
    assert APP_CODE.count("function openSystemProfile(") == 1
    assert 'showView("sysprofile")' in fn_body("function openSystemProfile(profileId, fromNav)")
    btn = fn_body("function acSysProfileBtnHtml(pid)")
    assert 'aria-disabled="true"' in btn
    bind = fn_body("function acBindSysProfileBtn(box)")
    assert 'openSystemProfile(Number(btn.dataset.profile))' in bind
    assert 't("account.not_registered")' in bind
    assert "${acSysProfileBtnHtml(s.profile_id)}" in APP


def test_invites_screen_is_sysadmin_only_and_uses_the_sys_endpoints():
    assert '$(\'.sb-item[data-view="invites"]\').hidden = !state.me.is_sysadmin;' in APP
    assert "if (!state.me || !state.me.is_sysadmin)" in fn_body("async function loadInvites()")
    for call in ('api("/sys/groups")', "api(`/sys/groups/${encodeURIComponent(inv.group)}/players`)",
                 'api("/sys/invites/bulk", { method: "POST", body: { group: inv.group } })',
                 'api("/sys/invites", { method: "POST", body })',
                 'api(`/sys/invites/${Number(p.invite.id)}`, { method: "DELETE" })',
                 "api(`/sys/accounts/${Number(p.account.profile_id)}/reset-link`, { method: \"POST\" })"):
        assert call in APP, call


def test_generated_links_are_shown_once_with_copy_and_copy_all():
    links = fn_body("function invLinksHtml()")
    assert 't("invites.links_once")' in links
    assert 'data-inv="copy"' in links and 'data-inv="copy-all"' in links
    assert "inv.links.length > 1" in links
    # WhatsApp'a uygun duz metin: satir basina "Ad: baglanti"
    assert 'inv.links.map(l => `${l.name}: ${l.url}`).join("\\n")' in APP
    # baglantilar depoya yazilmaz, cikista uyarilir
    assert 'window.addEventListener("beforeunload"' in APP


def test_emails_and_names_are_escaped_where_rendered():
    row = fn_body("function invRowHtml(p)")
    assert "esc(p.account.email" in row and "esc(p.display_name)" in row
    assert "esc(p.ineligible_reason" in row and "esc(p.riot_id)" in row
    who = APP[APP.index("const acWhoHtml"):APP.index("function acScreenHtml()")]
    assert "esc(p.display_name)" in who and "esc(p.riot_id)" in who
    acc = fn_body("function accHtml()")
    assert "esc(me.email)" in acc
    assert "esc(s.label" in fn_body("function accSessionsHtml()")


def test_account_deletion_needs_password_and_an_explicit_confirmation():
    body = fn_body("async function loadAccount()")
    assert "if (!$(\"#acc-del-ok\").checked) acFail(t(\"account.delete_need_check\"));" in body
    assert 'api("/auth/account", { method: "DELETE", body: { password: pw } })' in body
    assert 'id="acc-del" class="ac-form ac-del" novalidate hidden' in APP


def test_new_screens_are_wired_as_views():
    for v in ("account", "invites", "sysprofile"):
        assert f'id="view-{v}"' in HTML
        assert f'data-view="{v}"' in HTML
    assert "account: loadAccount, invites: loadInvites, sysprofile: loadSysProfile," in APP


def test_every_new_dictionary_key_exists_in_both_languages():
    tr, en = load_dict("tr"), load_dict("en")
    keys = set(re.findall(r'"((?:auth|account|invites|sysprofile)\.[a-z0-9_]+)"', APP + HTML))
    keys |= set(re.findall(r'data-i18n="(common\.[a-z_]+)"', HTML))
    missing = sorted(k for k in keys if k not in tr or k not in en)
    assert not missing, missing
    assert len([k for k in tr if k.split(".")[0] in ("auth", "account", "invites", "sysprofile")]) >= 120


def test_ac_styles_exist_and_long_text_wraps():
    for sel in (".ac-screen", ".ac-card", ".ac-input", ".ac-sec", ".ac-prow", ".ac-links", ".ac-url"):
        assert re.search(re.escape(sel) + r"\s*\{", CSS), sel
    url = re.search(r"\.ac-url \{[^}]*\}", CSS).group(0)
    assert "overflow-wrap: anywhere" in url and "min-width: 0" in url


# ── 5) mock_api.js ──────────────────────────────────────────────


def test_mock_serves_the_auth_and_sys_endpoints():
    for route in ('"/auth/login"', '"/auth/logout"', '"/auth/me"', '"/auth/invite/preview"',
                  '"/auth/invite/accept"', '"/auth/password/change"', '"/auth/password/reset-request"',
                  '"/auth/password/reset"', '"/auth/sessions"', '"/auth/account"',
                  '"/sys/groups"', '"/sys/invites"', '"/sys/invites/bulk"'):
        assert route in MOCK, route
    assert r"/^\/sys\/accounts\/(\d+)\/reset-link$/" in MOCK


def test_mock_enforces_the_session_model():
    layer = MOCK[MOCK.index("async function mockAuthLayer"):MOCK.index("window.mockFetch =")]
    assert 'h["X-Requested-With"] !== "lol-balance"' in layer
    assert 'err(400, "X-Group' in layer
    assert 'err(401, "Oturum gerekli' in layer
    assert '"Retry-After": String(wait)' in MOCK
    # eski anahtar kapisi kalkti
    assert 'if (!key) return err(401' not in MOCK


def test_mock_adds_profile_id_to_player_carrying_responses():
    assert "players.map(p => withProfile(group, p))" in MOCK
    assert "...withProfile(group, p), rank_delta" in MOCK
    assert "profile_id: profileOf(group, Number(statsPath[1]))" in MOCK
    assert "matches.map(m => matchWithProfiles(group, m))" in MOCK
