# test_ui_tur2_match_row.py — arayuz turu, madde 4 (Teoman, 2026-12-04):
# ortak "hibrit" mac satiri (mr- oneki). CHANGE_REQUESTS 2026-12-04 (4).
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir. Kilitlenenler:
#   A) TEK cizici (matchRowHtml) profil listelerinde: grup profili + sistem
#      profili; eski ince kart kodu ve stili temizlendi. Gecmis bu satiri
#      KULLANMAZ — onceki kart tasarimina dondu (CHANGE_REQUESTS 2026-12-04
#      Ek 3; kilitler test_ui_tur2b_history_card.py'de).
#   B) Bakis acisi secimi (pov) + sonuc sinifi (galibiyet mavi / maglubiyet
#      kirmizi / notr; bekleyen + void notr).
#   C) Skor satiri yedegi (yalniz Gecmis'e ozgu idi) Gecmis'le birlikte kalkti.
#   D) Ac/kapa erisilebilirligi: gercek <button>, aria-expanded/-controls,
#      satir ici detay. (Gecmis karti da satir ici acilir; bekleyen mac
#      /submissions/{id} — o mantik Gecmis kartinda yasiyor.)
#   E) Veri durustlugu: profil listesinde olmayan alanlar cizilmez.
#   F) Tasma kurallari (statik) + kontrast >= 4.5:1 (renkler hesaplanir).
#   G) i18n + mock senaryolari.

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


def media_body(query):
    i = CSS.index("@media (" + query + ") {\n  .mr-")
    depth, j = 0, CSS.index("{", i)
    for k in range(j, len(CSS)):
        if CSS[k] == "{":
            depth += 1
        elif CSS[k] == "}":
            depth -= 1
            if depth == 0:
                return CSS[j + 1:k]
    raise AssertionError(query)


# ── A) Tek cizici, iki liste; eski kod temiz ────────────────────


def test_one_renderer_feeds_the_profile_lists():
    assert APP_CODE.count("function matchRowHtml(") == 1
    assert "matchRowHtml(r, {" in fn_body("function pmRowHtml(m)")
    assert "return matchRowHtml(mrFromProfileItem(it, sp.prof ? sp.prof.profile_id : null), {" in fn_body("function spCardHtml(it, where)")
    # sabitlenen mac + birlesik gecmis + grup profili gecmisi (madde 5) ayni
    # liste kabini kullanir; Gecmis (Ek 3) artik kart cizer, mr-list degil
    assert APP_CODE.count('<ul class="mr-list">') == 3
    assert "function mhRowHtml(" not in APP_CODE


def test_old_history_card_and_thin_card_are_gone():
    # Gecmis karti (match-card / mc-) Ek 3 ile GERI geldi; ince sistem profili
    # karti ve ayri bekleyen-detay acici yine yok
    for gone in ("openPendingDetail", "md-open", "sp-card", "sp-detail", "sp-res", "sp-chev", "sp-list"):
        assert gone not in APP_CODE, gone
    for gone in (".md-open", ".sp-card", ".sp-res", ".sp-win", ".sp-chev", ".sp-list", ".sp-detail"):
        assert not re.search(re.escape(gone) + r"[\s,{:.]", CSS), gone
    # kullanilmayan anahtarlar silindi
    for k in ("matches.open_detail", "sysprofile.won", "sysprofile.lost"):
        assert k not in TR and k not in EN, k
    # mac detay GORUNUMU (baska yerlerden baglanan) silinmedi
    assert "function openMatchDetail(m, from)" in APP and 'id="view-matchdetail"' in (WEBUI / "index.html").read_text(encoding="utf-8")


def test_items_reuse_the_build_slots():
    # UI CHANGES v2 madde 2: BUILD hucresi mbPlayerHtml (eski mbSideHtml)
    side = fn_body("function mbPlayerHtml(p, side, pend)")
    assert "mbItemsHtml(p.items)" in side
    assert "mbItemsHtml(p.items)" in APP[APP.index("const mrItemsHtml"):APP.index("const mrItemsHtml") + 120]
    items = fn_body("function mbItemsHtml(items)")
    assert "while (slots.length < MB_SLOTS) slots.push(mbEmptySlot());" in items
    assert 'matchdetail.no_items' in items
    # eşya baloncugu satir kutusuna gore iceri cekilir
    assert 'el.closest(".mb-graph, .mr-row")' in fn_body("function openBuildTip(el)")


# ── B) Bakis acisi + sonuc sinifi ───────────────────────────────


def test_pov_is_a_parameter_and_history_uses_my_players():
    conv = fn_body("function mrFromGroupMatch(m, povIds)")
    assert ": povIds instanceof Set ? povIds : new Set([Number(povIds)]);" in conv
    assert "parts.find(p => p.player_id != null && ids.has(Number(p.player_id))) || null" in conv
    assert "won: m.winner_team === pov.team" in conv
    assert "mrFromGroupMatch(m, pm.pid)" in fn_body("function pmRowHtml(m)")
    # profil listesinde pov her zaman profil sahibi
    assert "pov: {" in fn_body("function mrFromProfileItem(it, ownerPid)")


def test_result_class_follows_pov_and_pending_void_are_neutral():
    row = fn_body("function matchRowHtml(r, ctx)")
    assert 'const tone = r.pending || voided || !pov ? "mr-neutral" : pov.won ? "mr-win" : "mr-loss";' in row
    assert 'if (r.pending) cls.push("mr-pending");' in row
    assert 't(pov.won ? "mr.win" : "mr.loss")' in row
    win = css_block(".mr-row.mr-win")
    assert "--mr-tone: var(--blue);" in win and "color-mix(in srgb, var(--blue) 14%, var(--surface))" in win
    loss = css_block(".mr-row.mr-loss")
    assert "--mr-tone: var(--red);" in loss and "color-mix(in srgb, var(--red) 14%, var(--surface))" in loss
    assert "border-left: 4px solid var(--mr-tone);" in css_block(".mr-row")
    assert "border-style: dashed; border-color: var(--brass-dim);" in css_block(".mr-row.mr-pending")


def test_own_and_pov_players_are_marked():
    pl = fn_body("function mrPlayersHtml(r, c)")
    assert '${p.pov ? " mr-pl-pov" : ""}${me ? " ac-me" : ""}' in pl
    assert "acMeSr()" in pl
    assert 'data-mr="player" data-player="${Number(p.id)}"' in pl
    assert "font-weight: 700;" in css_block(".mr-pl-pov .mr-pl-nm")


# ── C) Skor satiri yedegi ───────────────────────────────────────


def test_score_line_fallback_is_gone_with_the_history_row():
    # Ek 3: skor satiri yalniz Gecmis'te (bakis acisi oyuncusu yokken) ciziliyordu;
    # Gecmis karta donunce baska kullanicisi kalmadi → kod, stil, anahtar silindi.
    row = fn_body("function matchRowHtml(r, ctx)")
    assert 'const mid = pov ? mrChampHtml(pov) + mrKdaHtml(pov) + mrItemsHtml(pov) + mrStatsHtml(r) : "";' in row
    assert "mrScoreHtml" not in APP_CODE
    for gone in (".mr-score", ".mr-tk"):
        assert gone not in CSS, gone
    assert "mr.score_aria" not in APP and "mr.score_aria" not in TR and "mr.score_aria" not in EN
    # takim toplami profil satirindaki katilim (KP) icin yasiyor
    kills = fn_body("function mrTeamKills(parts, team)")
    assert 'side.some(p => !p.stats || typeof p.stats.kills !== "number")) return null;' in kills
    assert "kills: { 100: mrTeamKills(parts, 100), 200: mrTeamKills(parts, 200) }," in fn_body("function mrFromGroupMatch(m, povIds)")


# ── D) Ac/kapa erisilebilirligi ─────────────────────────────────


def test_toggle_is_a_real_button_with_aria():
    row = fn_body("function matchRowHtml(r, ctx)")
    assert '<button type="button" class="mr-toggle" data-mr="toggle" aria-expanded="${!!c.open}"' in row
    assert 'aria-controls="${pid}" aria-label="${esc(label)}"' in row
    assert '<div class="mr-detail" id="${pid}"${c.open ? "" : " hidden"}>' in row
    assert '.replace(/[^\\w-]/g, "_")' in row   # id/IDREF bosluk tasimaz
    key = fn_body("function mrToggleKey(e)")
    assert "if (ctl && !ctl.matches('[data-mr=\"toggle\"]')) return null;" in key
    assert 'e.target.closest(".mr-main")' in key   # acik detayin ici satiri kapatmaz
    # odak, yeniden cizimden sonra satira iade edilir
    for sig in ("function pmRerender(key, focusSel)", "function spRerenderCard(key, focusSel)"):
        assert 'fresh.querySelector(".mr-toggle")' in fn_body(sig), sig
    assert '.mr-toggle[aria-expanded="true"] .mr-chev' in CSS


def test_history_opens_inline_and_pending_uses_submission():
    tog = fn_body("async function mhToggle(key)")
    assert "api(`/submissions/${Number(m.submission_id)}`)" in tog
    assert 'd.state === "approved" && d.match_id != null' in tog
    assert "if (m.id != null) return;" in tog   # islenmis mac verisi zaten listede
    det = fn_body("function mhDetailHtml(m, o)")
    assert "matchDetailHtml(d, o.stat)" in det
    # Gecmis artik ayri detay gorunumune gitmez; ad grup profiline gider
    hist = APP[APP.index("const mh = { list: [], open: new Map() };"):APP.index("// ── 3b) Maç detayı")]
    assert "openMatchDetail" not in strip_js_comments(hist)
    assert 'openProfile(Number(nameBtn.dataset.player), "matches")' in hist
    assert '"matches"' in APP[APP.index("const BACK_VIEWS"):APP.index("const BACK_VIEWS") + 120]
    # satir basina ayri stat secimi
    assert "o.stat = statBtn.dataset.stat;" in hist
    # backend sirasi korunur: liste yeniden SIRALANMAZ
    load = fn_body("async function loadMatches()")
    assert ".sort(" not in load and "mh.list = list;" in load
    assert ".sort(" not in fn_body("async function mhMore()")


def test_sysprofile_keeps_pin_more_and_toggle():
    s = APP[APP.index("// ── Olay delegasyonu: kutu kalıcı → dinleyici TEK KEZ"):]
    assert "const key = mrToggleKey(e);\n      if (key) spToggle(key);" in s
    assert 'if (act === "more") spMore(btn);' in s and 'act === "pin"' in s
    assert 'e.target.closest(".mr-detail .md-statbtn")' in s


# ── E) Veri durustlugu ──────────────────────────────────────────


def test_profile_rows_do_not_invent_missing_columns():
    conv = fn_body("function mrFromProfileItem(it, ownerPid)")
    # takim toplami (kills) hic bilinmez; oyuncu sutunlari yalniz participants
    # geldiyse (arayuz turu 2026-12-04 "Satirda on oyuncu"; eski backend → null)
    assert "kills: null," in conv
    assert "teams: parts ? [100, 200].map(" in conv
    assert "Array.isArray(it.participants) && it.participants.length ? it.participants : null" in conv
    row = fn_body("function matchRowHtml(r, ctx)")
    assert '${r.teams ? mrPlayersHtml(r, c) : ""}' in row
    stats = fn_body("function mrStatsHtml(r)")
    # katilim yalniz takim toplami bilinirse; eksik alan satiri cizilmez
    assert "if (k != null && a != null && tk) rows.push" in stats
    assert 'if (!rows.length) return "";' in stats
    for f in ("s.cs", "s.damage_to_champs", "s.vision_score"):
        assert f in stats, f


# ── F) Tasma + kontrast ─────────────────────────────────────────


def _px_cols(block):
    m = re.search(r"grid-template-columns: ([^;]+);", block)
    assert m, block
    return sum(int(x) for x in re.findall(r"(?<![\w(])(\d+)px", m.group(1)))


def test_breakpoints_hide_columns_and_keep_rows_narrow():
    assert "min-width: 0;" in css_block(".mr-row") and ".mr-main > * { min-width: 0; }" in CSS
    narrow = media_body("max-width: 879px")
    assert ".mr-players, .mr-stats { display: none; }" in narrow
    tiny = media_body("max-width: 479px")
    assert '"items items items tog"' in tiny and '"info  champ kda   tog"' in tiny
    # her sutun tanimi esnek bir kolon tasir (minmax(0, ...)) → icerik daralabilir
    for block in [css_block(".mr-main")] + [b for b in re.findall(r"grid-template-columns: [^;]+;", narrow + tiny)]:
        assert "minmax(0," in block, block
    # sabit px kolonlar ilgili kirilimda sigar (main ic genisligi: 880px'te
    # 648, 480px'te 448, 320px'te 288; satir kenarligi/dolgusu + bosluklar dahil)
    assert _px_cols(css_block(".mr-main")) + 5 * 10 + 15 <= 648 - 120
    assert _px_cols(re.search(r"\.mr-has-pov \.mr-main,\n\s+\.mr-has-pov\.mr-no-teams \.mr-main \{(.*?)\}", narrow, re.S).group(1)) + 30 + 15 <= 448 - 80
    assert _px_cols(re.search(r"\.mr-has-pov \.mr-main,\n\s+\.mr-has-pov\.mr-no-teams \.mr-main \{(.*?)\}", tiny, re.S).group(1)) + 24 + 13 <= 288 - 90
    # bilgi sutunundaki cipler ve tarih sarar, oyuncu adlari kirpilir
    assert "overflow-wrap: anywhere;" in css_block(".mr-chips > span")
    assert "white-space: normal;" in css_block(".mr-chips > span")
    nm = css_block(".mr-pl-nm")
    assert "text-overflow: ellipsis;" in nm and "overflow: hidden;" in nm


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


def test_text_contrast_is_at_least_4_5():
    row = css_block(".mr-row")
    bt = re.search(r"--mr-blue-txt: color-mix\(in srgb, var\(--blue\) (\d+)%, white\);", row)
    rt = re.search(r"--mr-red-txt: color-mix\(in srgb, var\(--red\) (\d+)%, white\);", row)
    assert bt and rt
    C = {k: _hex(v) for k, v in ROOT.items()}
    white = (255, 255, 255)
    blue_txt = _mix(C["blue"], int(bt.group(1)), white)
    red_txt = _mix(C["red"], int(rt.group(1)), white)
    win_bg = _mix(C["blue"], 14, C["surface"])
    loss_bg = _mix(C["red"], 14, C["surface"])
    pairs = []
    for bg in (win_bg, loss_bg, C["surface"]):
        for fg in (C["text"], C["muted"], C["brass"], C["ok"], blue_txt, red_txt):
            pairs.append((fg, bg))
    worst = min(_ratio(fg, bg) for fg, bg in pairs)
    assert worst >= 4.5, worst
    # duz --red / --blue tonlu zeminde yetmiyordu (turetilmis renklerin gerekcesi)
    assert _ratio(C["red"], loss_bg) < 4.5
    # ölüm ve sonuç türetilmiş renkleri kullanır
    assert "color: var(--mr-red-txt);" in css_block(".mr-d")
    assert ".mr-row .delta.down { color: var(--mr-red-txt); }" in CSS


# ── G) i18n + mock ──────────────────────────────────────────────


def test_new_keys_in_both_dictionaries():
    keys = set(re.findall(r'"(mr\.[a-z0-9_]+)"', APP))
    assert keys >= {"mr.win", "mr.loss", "mr.kda_ratio", "mr.kda_perfect", "mr.kp", "mr.kp_val",
                    "mr.cs", "mr.cs_val", "mr.dmg", "mr.vision", "mr.toggle"}
    missing = sorted(k for k in keys if k not in TR or k not in EN)
    assert not missing, missing
    # olu mr.* anahtari yok: sozlukteki her mr.* anahtari kodda kullaniliyor
    dead = sorted(k for d in (TR, EN) for k in d if k.startswith("mr.") and k not in keys)
    assert not dead, dead


def test_mock_covers_row_scenarios():
    # pov'un esyasiz iki maci (null + []), pov'suz maclar, bekleyen, rulet
    assert "if (m === 6 && pid === 1) part.items = null;" in MOCK
    assert "if (m === 7 && pid === 1) part.items = [];" in MOCK
    assert 'status: "roulette"' in MOCK
    assert '{ id: 1, state: "pending"' in MOCK
    assert "include_pending=(1|true)" in MOCK
