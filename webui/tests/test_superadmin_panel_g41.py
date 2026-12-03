# test_superadmin_panel_g41.py — GOREV 41 web arayuzu, dilim W1: super yonetici
# paneli (/superadmin/, admin_contract §9.2) + ana uygulamadaki iki degisiklik
# (panel baglantisi, Davetler ekraninin panele tasinmasi; §9.1 son madde).
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir. Kilitlenenler:
#   1) Moduler yapi: cekirdek + bolum dosyalari; her bolum TEK SA.register ile
#      kaydolur, index.html'de tek <script> satiri; bolumler birbirine dokunmaz.
#   2) Kimlik katmani: tek api(); cerez, X-Requested-With, 401 -> giris,
#      429/503 Retry-After; X-API-Key / X-Group yok; yetkisiz hesap ekrani.
#   3) Yerel onay/uyari kutusu YOK (sayfa ici dialog); kacislama.
#   4) i18n: panelin kullandigi her anahtar iki sozlukte; Turkce karakter
#      yalniz yorumlarda; denetim eylemleri contract §8 listesiyle esit.
#   5) Gezinme adres cubugunda (#bolum); ana uygulamaya gecis (#yonetim, #profil=).
#   6) mock_api.js: §7 uclari + anonim sahte veri.
#   7) Ana uygulamada Davetler kalintisi yok.

import re
from pathlib import Path

from test_i18n import TURKISH_CHARS, load_dict, strip_html_comments, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
REPO = WEBUI.parent
SA_DIR = WEBUI / "superadmin"
SEC_DIR = SA_DIR / "sections"


def read(p):
    return p.read_text(encoding="utf-8")


HTML = read(SA_DIR / "index.html")
CORE = read(SA_DIR / "core.js")
CORE_CODE = strip_js_comments(CORE)
CSS = read(SA_DIR / "superadmin.css")
SECTIONS = {p.stem: read(p) for p in sorted(SEC_DIR.glob("*.js"))}
SEC_CODE = {k: strip_js_comments(v) for k, v in SECTIONS.items()}
ALL_JS = {"core.js": CORE, **{f"sections/{k}.js": v for k, v in SECTIONS.items()}}
ALL_CODE = {k: strip_js_comments(v) for k, v in ALL_JS.items()}
APP = read(WEBUI / "app.js")
APP_CODE = strip_js_comments(APP)
MAIN_HTML = read(WEBUI / "index.html")
MOCK = read(WEBUI / "mock_api.js")
ADMIN_CONTRACT = read(REPO / "docs" / "admin_contract.md")

V1_SECTIONS = ["overview", "groups", "users", "bans", "invites", "activity"]


def fn_body(sig, text):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


# ── 1) Moduler yapi ─────────────────────────────────────────────


def test_v1_sections_exist_and_load_in_order_after_the_core():
    scripts = re.findall(r'<script src="([^"]+)"></script>', HTML)
    assert scripts[:5] == ["../mock_api.js", "../i18n/tr.js", "../i18n/en.js", "../i18n/core.js", "core.js"]
    assert scripts[5:] == [f"sections/{s}.js" for s in V1_SECTIONS]
    assert sorted(SECTIONS) == sorted(V1_SECTIONS)
    # panel ana uygulamanin gorsel dilini paylasir, kendi kurallari ayri dosyada
    assert '<link rel="stylesheet" href="../style.css">' in HTML
    assert HTML.index('href="../style.css"') < HTML.index('href="superadmin.css"')


def test_each_section_registers_once_with_its_own_id_and_title_key():
    tr, en = load_dict("tr"), load_dict("en")
    for name, code in SEC_CODE.items():
        assert code.count("SA.register(") == 1, name
        reg = code[code.index("SA.register("):]
        m = re.search(r'id: "([a-z][a-z0-9-]*)",\s*titleKey: "([a-z0-9_.]+)"', reg)
        assert m, name
        assert m.group(1) == name, (name, m.group(1))
        assert m.group(2) in tr and m.group(2) in en, m.group(2)
        assert "async show(el" in reg, name


def test_registry_validates_and_rejects_duplicates():
    body = fn_body("function register(def)", CORE)
    assert "throw new Error(\"[sa] duplicate section: \" + def.id)" in body
    assert "typeof def.show !== \"function\"" in body
    assert "sections.push(def);" in body
    # mount bir kez, show her acilista
    show = fn_body("async function show(id)", CORE)
    assert "if (!mounted.has(id))" in show and "def.mount(el, SA)" in show
    assert "await def.show(el, SA);" in show


def test_sections_are_isolated_from_each_other():
    for name, code in SEC_CODE.items():
        # her bolum yalniz kendi IIFE'si + ortak SA nesnesi
        assert code.lstrip().startswith("(function () {"), name
        assert "const SA = window.SA;" in code, name
        others = re.findall(r"window\.([A-Za-z_]+)", code)
        assert set(others) == {"SA"}, (name, others)
        # diger bolumlerin kabina/durumuna erismez
        for other in V1_SECTIONS:
            if other != name:
                assert f'data-sa-section="{other}"' not in code, (name, other)
        # dogrudan ag cagrisi yok: hepsi SA.api uzerinden
        assert "fetch(" not in code, name
        assert "API_BASE" not in code, name


def test_core_exposes_the_shared_helpers_only_once():
    assert CORE_CODE.count("window.SA = SA;") == 1
    for helper in ("register,", "api,", "esc,", "toast,", "dialog,", "copyText,", "groups,", "go,", "ui,"):
        assert helper in CORE_CODE[CORE_CODE.index("const SA = {"):], helper
    assert 'document.addEventListener("DOMContentLoaded", () => { bind(); boot(); });' in CORE


# ── 2) Kimlik katmani ───────────────────────────────────────────


def test_single_wrapper_with_cookie_and_csrf_header_no_key_no_group():
    body = fn_body("async function api(path", CORE)
    assert 'credentials: "same-origin"' in body
    assert 'if (method !== "GET") headers["X-Requested-With"] = "lol-balance";' in body
    for code in ALL_CODE.values():
        assert "X-API-Key" not in code and "X-Group" not in code and "X-Admin-Key" not in code
    assert sum(c.count("CONFIG.API_BASE") for c in ALL_CODE.values()) == 1


def test_401_returns_to_login_and_retry_after_is_shown_for_429_and_503():
    body = fn_body("async function api(path", CORE)
    assert re.search(r"res\.status === 401 && !authFlow\) \{\s*sessionLost\(\);", body)
    assert "res.status === 429 || res.status === 503" in body
    assert 'res.headers.get("Retry-After")' in body
    assert 't("auth.err_rate", { s: retryAfter })' in body
    assert 't("sa.err_busy", { s: retryAfter })' in body
    lost = fn_body("function sessionLost()", CORE)
    assert 'showScreen("login", { notice: t("auth.session_expired") })' in lost


def test_login_form_uses_the_shared_account_and_non_sysadmin_is_refused():
    assert 'api("/auth/login", { method: "POST", body: { email, password }, authFlow: true })' in CORE
    assert 'api("/auth/me", { authFlow: true })' in CORE
    assert "err.status === 401 ? t(\"auth.err_login\")" in CORE
    enter = fn_body("function enter(me)", CORE)
    assert 'if (!me.is_sysadmin) { showScreen("forbidden"); return; }' in enter
    forb = CORE[CORE.index('if (s === "forbidden")'):]
    assert 'href="../"' in forb[:600]
    login = CORE[CORE.index('if (s === "login")'):CORE.index('if (s === "forbidden")')]
    assert 'autocomplete="username"' in login and 'autocomplete="current-password"' in login
    assert "/auth/register" not in CORE_CODE   # ayri kayit/hesap YOK
    assert 'api("/auth/logout", { method: "POST", authFlow: true })' in CORE


def test_panel_writes_no_credentials_to_storage():
    for name, code in ALL_CODE.items():
        assert "sessionStorage" not in code, name
        writes = re.findall(r"localStorage\.setItem\(([^,]+),", code)
        # yalniz ana uygulamaya geciste secili grubun ADI
        assert writes in ([], ["SA.MAIN_GROUP_STORE"]), (name, writes)
        assert "console.log" not in code, name


# ── 3) Onay kutulari, kacislama ─────────────────────────────────


def test_no_native_confirm_alert_or_prompt_anywhere_in_the_panel():
    for name, code in {**ALL_CODE, "index.html": strip_html_comments(HTML)}.items():
        for bad in ("confirm(", "alert(", "prompt("):
            assert not re.search(r"(?<![\w.])" + re.escape(bad), code), (name, bad)


def test_destructive_actions_go_through_the_in_page_dialog():
    users, bans, groups, inv = (SEC_CODE[k] for k in ("users", "bans", "groups", "invites"))
    # engelle, engeli kaldir
    assert 'okLabel: t("sa.usr.ban_btn"), danger: true' in users
    assert users.count('okLabel: t("sa.ban.lift_btn"), danger: true') == 1
    assert bans.count('okLabel: t("sa.ban.lift_btn"), danger: true') == 1
    # admin kaldir, salter
    assert 'okLabel: t("sa.grp.revoke_btn"), danger: true' in groups
    assert 'act === "key"' in groups and "SA.dialog({" in groups[groups.index('act === "key"'):]
    # davet iptali, baglanti kutusunu kapatma
    assert 'okLabel: t("sa.inv.revoke_btn"), danger: true' in inv
    assert "await dialog({" in fn_body("async linkClick(btn, links, onClose)", CORE)
    d = fn_body("function dialog({", CORE)
    assert 'role="dialog" aria-modal="true"' in d and 'e.key === "Escape"' in d


def test_free_text_is_escaped_where_rendered():
    users, bans, act, inv, ov, grp = (SEC_CODE[k] for k in
                                      ("users", "bans", "activity", "invites", "overview", "groups"))
    for frag in ("esc(a.email)", "esc(l.riot_id", "esc(b.reason)", "esc(g.label || g.name)", "esc(nm)"):
        assert frag in users, frag
    for frag in ("esc(r.reason)", "esc(who(r.target))", "esc(r.target && r.target.email)", "esc(b.email)"):
        assert frag in bans, frag
    for frag in ("esc(detailText(r.detail))", "esc(targetText(r.target))", "esc(actionLabel(r.action))",
                 "esc(r.actor.display_name"):
        assert frag in act, frag
    for frag in ("esc(p.display_name)", "esc(p.account.email", "esc(p.riot_id)", "esc(p.ineligible_reason"):
        assert frag in inv, frag
    assert "esc(a.display_name" in ov and "esc(a.display_name" in grp
    # ham ara-degerleme yok
    for code in SEC_CODE.values():
        for raw in ("${a.email}", "${b.reason}", "${r.reason}", "${p.display_name}", "${l.url}", "${a.display_name}"):
            assert raw not in code, raw
    # ortak parcalar da kacislar
    assert "esc(title)" in fn_body("function dialog({", CORE)
    assert "<code class=\"ac-url\">${esc(l.url)}</code>" in CORE
    assert 'const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", \'"\': "&quot;", "\'": "&#39;" };' in CORE


def test_ban_rules_on_the_client():
    users = SEC_CODE["users"]
    # super yoneticinin satirinda engelle eylemi yok
    assert 'if (!a.is_sysadmin) acts.push(`<button type="button" class="cp-btn cp-danger" data-u="ban"' in users
    assert 'const KINDS = ["submit", "access"];' in users
    assert 'SA.api("/sys/bans", { method: "POST", body: { profile_id: pid, kind: sel.value, reason } })' in users
    assert "SA.api(`/sys/bans/${banId}`, { method: \"DELETE\" })" in users
    assert "SA.api(`/sys/accounts/${pid}/reset-link`, { method: \"POST\" })" in users
    reason = fn_body("reason(root)", CORE)
    assert 'if (!v) fail(t("sa.err_reason_required"));' in reason
    assert "REASON_MAX: 500," in CORE
    # kabul: tur degismediyse govde gonderilmez (backend basvurudaki turu kullanir)
    bans = SEC_CODE["bans"]
    assert 'kind !== r.kind ? { method: "POST", body: { kind } } : { method: "POST" }' in bans
    for ep in ('SA.api("/sys/ban-requests?status=open")', 'SA.api("/sys/bans?active=1")',
               'SA.api("/sys/bans?active=0")', 'SA.api("/sys/ban-requests")',
               "SA.api(`/sys/ban-requests/${id}/dismiss`, { method: \"POST\" })"):
        assert ep in bans, ep


def test_groups_section_uses_registered_members_and_the_main_app_switch():
    grp = SEC_CODE["groups"]
    cand = fn_body("function candidates(g)", grp)
    assert "a.is_sysadmin || admins.has(a.profile_id)" in cand
    assert "x.name === g.name && x.player_id != null" in cand
    assert 'Promise.all([SA.api("/sys/overview"), SA.api("/sys/accounts")])' in grp
    assert "SA.api(`/sys/groups/${enc(g.name)}/admins/${pid}`, { method: \"PUT\" })" in grp
    assert "SA.api(`/sys/groups/${enc(g.name)}/admins/${pid}`, { method: \"DELETE\" })" in grp
    assert "{ method: \"PUT\", body: { key_ingest_open: !open } }" in grp
    assert 'SA.openMain("#yonetim", g.name);' in grp


# ── 4) i18n ─────────────────────────────────────────────────────


def _used_keys():
    # yorumlar haric; "sa.ban.kind_" gibi on ekler (dinamik kurulum) ve denetim
    # eylem ADLARI ("account.reset_link" — sozluk anahtari degil) ayiklanir
    text = "\n".join(ALL_CODE.values()) + strip_html_comments(HTML)
    act = SEC_CODE["activity"]
    actions = set(re.findall(r'"([a-z_]+\.[a-z_]+)"', act[act.index("const ACTIONS = ["):act.index("];", act.index("const ACTIONS = ["))]))
    keys = set(re.findall(r'"((?:sa|common|auth|account)\.[a-z0-9_.]+)"', text))
    keys = {k for k in keys if not k.endswith((".", "_")) and k not in actions}
    keys |= set(re.findall(r'data-i18n(?:-[a-z-]+)?="([a-z0-9_.]+)"', HTML))
    return keys


def test_every_panel_key_exists_in_both_languages():
    tr, en = load_dict("tr"), load_dict("en")
    keys = _used_keys()
    # dinamik kurulan anahtarlar
    keys |= {f"sa.ban.kind_{k}" for k in ("submit", "access")}
    keys |= {f"sa.ban.kind_{k}_desc" for k in ("submit", "access")}
    keys |= {f"sa.req.st_{k}" for k in ("open", "accepted", "dismissed")}
    keys |= {f"sa.bans.tab_{k}" for k in ("requests", "active", "history")}
    keys |= {f"sa.target.{k}" for k in ("match", "submission", "account", "player", "invite")}
    missing = sorted(k for k in keys if k not in tr or k not in en)
    assert not missing, missing
    assert len(keys) >= 150, len(keys)
    assert len([k for k in tr if k.startswith("sa.")]) >= 200


def test_panel_code_has_no_turkish_outside_comments():
    for name, code in ALL_CODE.items():
        bad = [ln for ln in code.splitlines() if TURKISH_CHARS.search(ln)]
        assert not bad, (name, bad)
    html = strip_js_comments(strip_html_comments(HTML))
    bad = [ln for ln in html.splitlines() if TURKISH_CHARS.search(ln)]
    assert not bad, bad


def test_language_preference_is_shared_with_the_main_app():
    # ayni sozlukler + ayni i18n/core.js (localStorage "lolbalance.lang")
    assert '<script src="../i18n/core.js"></script>' in HTML
    assert "window.I18n.setLang(window.I18n.getLang() === \"tr\" ? \"en\" : \"tr\")" in CORE
    assert "window.I18n.subscribe(" in CORE


def test_audit_actions_match_the_contract_and_unknown_actions_stay_raw():
    sec8 = ADMIN_CONTRACT[ADMIN_CONTRACT.index("## 8. Denetim"):ADMIN_CONTRACT.index("## 9.")]
    contract = re.findall(r"`([a-z_]+\.[a-z_]+)`", sec8)
    act = SEC_CODE["activity"]
    listed = re.findall(r'"([a-z_]+\.[a-z_]+)"', act[act.index("const ACTIONS = ["):act.index("];", act.index("const ACTIONS = ["))])
    assert listed == contract, (listed, contract)
    tr, en = load_dict("tr"), load_dict("en")
    for a in contract:
        key = "sa.act." + a.replace(".", "_")
        assert key in tr and key in en, key
    assert "const actionLabel = (a) => (SA.has(actKey(a)) ? SA.t(actKey(a)) : String(a));" in act
    # sayfalama: before = son satirin id'si, limit <= 100
    assert "st.rows[st.rows.length - 1].id" in act
    page = int(re.search(r"const PAGE = (\d+);", act).group(1))
    assert 1 <= page <= 100
    assert 'p.set("before", String(before));' in act


# ── 5) Gezinme + ana uygulamaya gecis ───────────────────────────


def test_navigation_is_reflected_in_the_address_bar():
    assert "window.addEventListener(\"hashchange\"" in CORE
    assert "const m = /^#([a-z][a-z0-9-]*)$/.exec(location.hash);" in CORE
    assert 'href="#${esc(s.id)}"' in CORE
    enter = fn_body("function enter(me)", CORE)
    assert "history.replaceState(null, \"\", location.pathname + location.search + \"#\" + id)" in enter


def test_main_app_switch_uses_the_main_group_store_and_deep_links():
    assert 'MAIN_GROUP_STORE: "lolbalance.group",' in CORE
    assert 'const AC_GROUP_STORE = "lolbalance.group";' in APP
    assert 'location.href = "../" + (hash || "");' in CORE
    assert 'SA.openMain("#profil=" + pid);' in SEC_CODE["users"]
    enter = fn_body("function acEnterApp(me)", APP)
    assert "const sa = /^#(?:yonetim|profil=(\\d+))$/.exec(location.hash);" in enter
    assert "if (sa[1]) openSystemProfile(Number(sa[1]), true);" in enter
    assert 'else { cp.tab = "approve"; showView("control"); }' in enter
    # grup dogrulamasindan SONRA (kayitli ad gecersizse ilk gruba dusulur)
    assert enter.index("state.group = names.includes(saved)") < enter.index("const sa = /^#")


def test_unsaved_links_warn_before_leaving_and_are_never_stored():
    assert 'window.addEventListener("beforeunload"' in CORE
    assert 'SA.hold("invites-links", inv.links.length > 0);' in SEC_CODE["invites"]
    assert 'SA.hold("users-links", st.links.length > 0);' in SEC_CODE["users"]
    assert "links.map(l => `${l.name}: ${l.url}`).join(\"\\n\")" in CORE


def test_invites_moved_to_the_panel_with_all_endpoints():
    inv = SEC_CODE["invites"]
    for call in ("SA.groups(true)", "SA.api(`/sys/groups/${encodeURIComponent(inv.group)}/players`)",
                 'SA.api("/sys/invites/bulk", { method: "POST", body: { group: inv.group } })',
                 'SA.api("/sys/invites", { method: "POST", body })',
                 "SA.api(`/sys/invites/${Number(p.invite.id)}`, { method: \"DELETE\" })",
                 "SA.api(`/sys/accounts/${Number(p.account.profile_id)}/reset-link`, { method: \"POST\" })"):
        assert call in inv, call
    assert 'data-sa-link="copy-all"' in CORE and "links.length > 1" in CORE


# ── 6) mock_api.js ──────────────────────────────────────────────


def test_mock_serves_the_panel_endpoints():
    panel = MOCK[MOCK.index("function sysPanel("):MOCK.index("// Hesap + grup")]
    for frag in ('path === "/sys/overview"', 'path === "/sys/accounts"',
                 r"/^\/sys\/groups\/([^/]+)\/admins\/(\d+)$/", r"/^\/sys\/groups\/([^/]+)\/settings$/",
                 'path === "/sys/bans"', r"/^\/sys\/bans\/(\d+)$/", 'path === "/sys/ban-requests"',
                 r"/^\/sys\/ban-requests\/(\d+)\/(accept|dismiss)$/", 'path === "/sys/audit"'):
        assert frag in panel, frag
    assert 'return err(422, "Süper yönetici engellenemez.");' in MOCK
    assert 'return err(409, "Bu hesabın bu türde etkin bir engeli zaten var.");' in MOCK
    assert '"future.something"' in MOCK   # bilinmeyen eylem senaryosu


def test_new_mock_data_is_anonymous():
    block = MOCK[MOCK.index("// ── Süper yönetici paneli (GÖREV 41"):MOCK.index("function sysPanel(")]
    emails = re.findall(r'"([^"\s]+@[^"\s]+)"', block)
    assert emails and all(re.fullmatch(r"user\d{2}@example\.com", e) for e in emails), emails


# ── 7) Ana uygulamada Davetler kalintisi yok ────────────────────


def test_main_app_has_no_invites_leftovers():
    tr, en = load_dict("tr"), load_dict("en")
    assert not [k for k in tr if k.startswith("invites.")]
    assert not [k for k in en if k.startswith("invites.")]
    assert "common.tab_invites" not in tr and "common.tab_superadmin" in tr
    for gone in ('data-view="invites"', 'id="view-invites"', "invites-body", "invites."):
        assert gone not in MAIN_HTML, gone
    for gone in ("invites", "loadInvites", "inv.", "/sys/invites"):
        assert gone not in APP_CODE, gone
    # panel baglantisi gorunum degildir: sekme dinleyicisi yalniz data-view'lilari baglar
    assert 'document.querySelectorAll(".sb-item[data-view]").forEach(tb =>' in APP
    assert 'a[href]:not([hidden])' in APP


def test_panel_styles_are_prefixed_and_tables_collapse_on_narrow_screens():
    selectors = re.findall(r"^([.#][^{,\s]+)", CSS, flags=re.M)
    for sel in selectors:
        assert sel.startswith((".sa-", "#sa-", ".cp-btn.sa-")), sel
    assert "@media (max-width: 720px)" in CSS and "content: attr(data-label);" in CSS
