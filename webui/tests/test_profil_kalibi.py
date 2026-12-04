# test_profil_kalibi.py — "profil kalibi" dort ekrana uygulandi (Teoman onayi 2026-12-04):
# grup profili, sistem profili, Enler, Siralama.
#
# Kanit iki katmanlidir:
#   * Kaynak duzeyi (her ortamda): isaretleme, CSS, i18n, olu sinif/anahtar yoklugu.
#   * Davranis (yalniz `node` varsa; yoksa SKIP): ilgili fonksiyon app.js'ten aynen
#     kesilip kucuk taklitlerle node'da calistirilir — lbSummary'nin uc kutusu,
#     nemesisSection'in hâlleri, grafik ekseninin yuvarlak adimi.

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_i18n import load_dict, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")
HTML = (WEBUI / "index.html").read_text(encoding="utf-8")
TR, EN = load_dict("tr"), load_dict("en")
NODE = shutil.which("node")


def fn_body(sig, text=APP, end="\n  }\n"):
    i = text.index(sig)
    return text[i:text.index(end, i) + len(end)]


def run_node(src):
    """src son ifadesi `out` degiskenine JSON-uyumlu bir deger yazar."""
    if not NODE:
        pytest.skip("node yok: davranis testi atlandi (kaynak testleri yine kosar)")
    prelude = (
        "const T = " + json.dumps(TR, ensure_ascii=False) + ";\n"
        "const t = (k, p) => { let s = T[k] == null ? k : T[k];"
        " for (const x in (p || {})) s = s.split('{' + x + '}').join(p[x]); return s; };\n"
        "const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');\n"
        "const fmtRating = (v) => Number(v).toFixed(1);\n"
        "let out;\n"
    )
    # Betik stdin'den verilir (sozluk komut satiri sinirini asar).
    r = subprocess.run([NODE, "-"], input=prelude + src + "\nprocess.stdout.write(JSON.stringify(out));",
                       capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ── Siralama ─────────────────────────────────────────────────────


def test_leaderboard_shell_is_static_markup():
    """Ozet kutusu + "Tum oyuncular" basligi + harita baglantisi index.html'de
    sabittir (JS dugum yaratmaz, harita dugmesini tasimaz)."""
    view = HTML[HTML.index('<section id="view-leaderboard"'):HTML.index("</section>", HTML.index('<section id="view-leaderboard"'))]
    i_sum = view.index('<div id="board-summary"></div>')
    i_hd = view.index('<div class="k2-sec-hd" id="board-head">')
    i_h3 = view.index('<h3 id="board-title" data-i18n="leaderboard.p2_all"></h3>')
    i_btn = view.index('id="btn-map-from-board"')
    i_tbl = view.index('<table class="board">')
    assert i_sum < i_hd < i_h3 < i_btn < i_tbl
    assert "map-entry" not in view and ".map-entry" not in CSS
    body = fn_body("function lbSummary(rows)")
    for gone in ("createElement", "insertBefore", "appendChild", ".remove()"):
        assert gone not in body, f"lbSummary iskelet kuruyor: {gone}"


LB_RUN = """
const els = { "#board-summary": { innerHTML: "" }, "#board-head": { hidden: false },
              "#view-leaderboard .board": { hidden: false } };
const $ = (s) => els[s];
let ME = new Set([1]);
const isMe = (id) => ME.has(id);
%s
const row = (id, name, score, delta, n) => ({ id, display_name: name, rating: { score }, rank_delta: delta, matches_played: n });
const base = () => [row(5, "Kaan", 19.2, -1, 25), row(1, "Teoman", 18.6, 0, 24), row(3, "Mert", 17.5, 3, 17), row(4, "Deniz", 16.8, 2, 21)];
const tiles = () => [...els["#board-summary"].innerHTML.matchAll(/<div class="p2-tile">(.*?)<\\/div>/g)].map(m => m[1].replace(/<[^>]+>/g, "|").replace(/\\|+/g, "|"));
const res = {};
lbSummary(base()); res.normal = tiles();
ME = new Set([99]); lbSummary(base()); res.notin = tiles();
ME = new Set([5]); lbSummary(base()); res.leader = tiles();
ME = new Set([1]); lbSummary(base().map(r => Object.assign(r, { rank_delta: r.rank_delta > 0 ? 0 : r.rank_delta }))); res.norise = tiles();
lbSummary([]); res.empty = { html: els["#board-summary"].innerHTML, head: els["#board-head"].hidden, table: els["#view-leaderboard .board"].hidden };
lbSummary(base()); res.back = { head: els["#board-head"].hidden, table: els["#view-leaderboard .board"].hidden };
out = res;
"""


def lb_results():
    return run_node(LB_RUN % fn_body("function lbSummary(rows)"))


def test_leaderboard_three_tiles_normal_case():
    r = lb_results()["normal"]
    assert len(r) == 3
    assert r[0] == "|Lider|Kaan|19.2 puan · 25 maç|"
    assert r[1] == "|Senin sıran|#2| / 4|lidere 0.6 puan|"
    assert r[2] == "|En çok yükselen|Mert|3 sıra yükseldi|"


def test_leaderboard_tiles_when_not_in_group_or_leader_or_no_riser():
    r = lb_results()
    assert r["notin"][1] == "|Senin sıran|—|bu grupta oyuncun yok|"
    assert r["leader"][1] == "|Senin sıran|#1| / 4|zirvedesin|"
    assert r["norise"][2] == "|En çok yükselen|—|kimse yükselmedi|"


def test_leaderboard_empty_group_shows_one_line_and_hides_table():
    r = lb_results()
    assert r["empty"]["html"] == '<p class="ps-empty lb-empty">Bu grupta henüz oyuncu yok.</p>'
    assert r["empty"]["head"] is True and r["empty"]["table"] is True
    # Veri gelince ikisi geri acilir (ayni oturumda grup dolabilir).
    assert r["back"] == {"head": False, "table": False}


# ── Enler: Nemesis ──────────────────────────────────────────────


NEM_RUN = """
const roleLabel = (r) => ({ top: "Üst", middle: "Orta" })[r] || r;
const posIconHtml = (r, l, c) => `<i class="${c}" data-r="${r}"></i>`;
%s
const P = (a, b, role, extra) => Object.assign({ role, encounters: 6, closeness: 1,
  players: [{ player_id: a, display_name: "A" + a, wins: 3 }, { player_id: b, display_name: "B" + b, wins: 3 }] }, extra || {});
const at = P(1, 5, "middle"), wk = P(2, 9, "top");
out = {
  none: nemesisSection(null),
  noat: nemesisSection({ all_time: null, weekly: null, active: null }),
  diff: nemesisSection({ all_time: at, weekly: wk, active: "weekly" }),
  same: nemesisSection({ all_time: at, weekly: P(5, 1, "middle"), active: "all_time" }),
  noactive: nemesisSection({ all_time: at, weekly: null, active: null }),
};
"""


def nem_results():
    consts = "\n".join(re.findall(r"^  const (?:nemKey|nemPct|nemLink|nemActiveBadge) =.*?;$", APP, re.M | re.S))
    return run_node(NEM_RUN % (consts + "\n" + fn_body("function nemesisSection(n)")))


def test_nemesis_section_states():
    r = nem_results()
    assert r["none"] == ""                                   # /nemesis dustu → bolum yok
    noat = r["noat"]
    assert 'class="ps-empty"' in noat and "nem-card" not in noat
    assert "k2-note" not in noat                             # yakinlik notu yok
    assert "btn-nemesis-setup" not in noat and "nem2-foot" not in noat
    diff = r["diff"]
    assert diff.index("nem-card") < diff.index('class="nem2-foot"')
    assert 'class="nem-weekly"' in diff and "Bu haftanın çifti" in diff
    assert diff.count('class="nem-active"') == 1             # etiket haftalik notta
    assert diff.index('class="nem-weekly"') < diff.index('id="btn-nemesis-setup"')
    same = r["same"]
    assert "nem-weekly" not in same                          # ayni cift: not tekrarlanmaz
    assert same.index('class="nem-active"') < same.index('class="nem-card"')   # etiket baslikta
    assert 'class="k2-note"' in same and "%100 başa baş" in same
    noact = r["noactive"]
    assert "btn-nemesis-setup" not in noact and "nem2-foot" not in noact
    assert "nem-active" not in noact
    # Rol simgesi kartta, normal boy dugme (eski tam genislik degil).
    assert 'posIconHtml(at.role, "", "nem-ico")' in APP
    assert re.search(r"\.nem2-foot \.btn-nemesis \{[^}]*width: auto;", CSS)


def test_highlights_header_and_role_tiles_handle_nulls():
    body = fn_body("async function loadHighlights()")
    half = body[body.index("const half ="):body.index("const roleTile =")]
    # d null → dokunma hedefi yok (<div>), "pencerede mac yok"
    assert '`<div class="hl2-half ${cls} hl-none">' in half
    assert 't("highlights.no_window_matches")' in half
    assert '`<button type="button" class="hl2-half ${cls}" data-player="${d.player_id}">' in half
    role = body[body.index("const roleTile ="):body.index("box.innerHTML = head +")]
    assert '<div class="p2-tile hl2-role hl-none">' in role and 't("highlights.role_not_played")' in role
    assert 'posIconHtml(role, "", "hl2-ico")' in role
    # Bes rol kutusu ROLES sirasiyla; rol verisi null olabilir (roles[r]).
    assert "ROLES.map(r => roleTile(r, roles[r]))" in body
    assert "function hlCard(" not in APP and "function hlRoleCard(" not in APP


# ── Grup profili ────────────────────────────────────────────────


def test_profile_rank_comes_from_roster_sorted_by_score():
    body = fn_body("function profileHtml(s)")
    rank = body[body.index("const rank = (() => {"):body.index("const tile =")]
    assert "state.roster" in rank and "typeof x.rating.score === \"number\"" in rank
    assert ".sort((a, b) => b.rating.score - a.rating.score)" in rank
    assert "i === -1 ? null : { n: i + 1, of: rows.length }" in rank
    assert "api(" not in rank                                  # yeni uc yok


def test_profile_tiles_five_or_six_plus_filler():
    body = fn_body("function profileHtml(s)")
    assert "if (fi) {" in body and "tiles.push(tile(t(\"profile.card_fav_item\")" in body
    assert 'while (tiles.length % 3) tiles.push(`<div class="p2-tile p2-tile-void" aria-hidden="true"></div>`);' in body
    # Bos kutu yalniz zemin: icerik yok, ekran okuyucuya gorunmez.
    assert re.search(r"\n\.p2-tile \{[^}]*background: var\(--surface\);", CSS)
    # 2 sutuna inen seritte tek kalan kutu satiri doldurur.
    assert ".p2-stats > .p2-tile:nth-child(odd):last-child { grid-column: 1 / -1; }" in CSS


def test_badge_tail_shows_first_12_and_toggle_resets_on_profile_change():
    assert "const P2_BADGE_LIM = 12;" in APP
    rb = fn_body("function renderBadges()")
    assert "const fold = rest.length > P2_BADGE_LIM;" in rb
    assert '`<div class="pb-grid${fold && !p2BadgesOpen ? " pb-collapsed" : ""}">' in rb
    assert 'aria-expanded="${p2BadgesOpen}"' in rb
    assert 't(p2BadgesOpen ? "profile.p2_badges_less" : "profile.p2_badges_all", { n: rest.length })' in rb
    assert "p2BadgesOpen = !p2BadgesOpen; renderBadges();" in rb
    # Kural notu yalniz liste tamamken (katlanmamis ya da acik) basilir.
    assert '(!fold || p2BadgesOpen ? `<p class="k2-gate">' in rb
    assert "#view-profile .pb-grid.pb-collapsed > .pb-cell:nth-child(n+13) { display: none; }" in CSS
    # Baska oyuncunun profiline gecince liste yeniden katlanir.
    op = fn_body("function openProfile(")
    reset = op[op.index("state.badges = null;"):op.index("state.profileId = id;")]
    assert "p2BadgesOpen = false;" in reset


def test_chart_axis_uses_round_steps():
    src = APP[APP.index("    const stepOf = (range) => {"):]
    src = src[:src.index("\n    };") + len("\n    };")]
    r = run_node(src + """
const ax = (lo, hi) => { const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const step = stepOf(hi - lo); lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
  const ticks = []; for (let v = lo; v <= hi + step / 1000; v += step) ticks.push(+v.toFixed(6)); return ticks; };
out = { a: ax(-0.8, 16.7), b: ax(2.1, 2.9), d: ax(0.7, 13.5), c: stepOf(37) };
""")
    # Adim 1 / 2 / 5 × 10^k; uclar adima yuvarlanir, veri araligi kapsanir.
    assert r["a"] == [-10, 0, 10, 20]
    assert r["b"] == [2, 2.5, 3]
    assert r["d"] == [-5, 0, 5, 10, 15]
    assert r["c"] == 10
    hist = fn_body("function renderHistoryChart(", end="\n  }\n") if "function renderHistoryChart(" in APP else APP
    assert "Math.abs(v - Math.round(v)) < 1e-9 ? String(Math.round(v)) : fmtRating(v)" in hist


def test_profile_header_has_showcase_label_and_sysprofile_button_by_name():
    body = fn_body("function profileHtml(s)")
    head = body[body.index("const head ="):]
    assert head.index('class="p2-name"') < head.index("acSysProfileBtnHtml(s.profile_id)") < head.index('class="p2-riot"')
    assert 't("profile.showcase_label")' in head


# ── Sistem profili ──────────────────────────────────────────────


def test_sysprofile_showcase_band_own_vs_other():
    hero = fn_body("function spHeroHtml(p)")
    assert "const band = badges.length || own" in hero        # bos + baskasi → bant yok
    assert 't("sysprofile.showcase_empty_own")' in hero       # bos + kendi → yonlendirme
    assert "const editBtn = own && !sp.editing" in hero       # duzenlerken dugme gizli
    assert hero.index("${band}") < hero.index('<div class="p2-stats">')
    assert '"sysprofile.showcase_empty"' not in APP_CODE
    assert "sysprofile.showcase_empty" not in TR and "sysprofile.showcase_empty" not in EN


def test_sysprofile_pinned_section_hidden_without_pin_and_editor_section():
    pin = fn_body("function spRenderPinned()")
    assert 'if (!pm || !sp.pinItem) { box.innerHTML = ""; box.hidden = true; return; }' in pin
    assert "box.hidden = false;" in pin
    assert '`<div class="k2-sec-hd"><h3>${esc(t("sysprofile.pinned_title"))}</h3></div>`' in pin
    sc = fn_body("function spShowcaseHtml(p)")
    assert '<section class="k2-sec" id="sp-pinned" hidden></section>' in sc
    assert "const ed = sp.editing" in sc and "spEditorHtml()" in sc


def test_pin_icon_button_keeps_an_accessible_name():
    card = APP[APP.index("const pinBtn = spIsOwn()"):]
    card = card[:card.index(': "";')]
    # Metin dugmenin ICINDE kalir (erisilebilir ad) ve title ile ayni.
    assert 'title="${esc(t(pinned ? "sysprofile.unpin_btn" : "sysprofile.pin_btn"))}"' in card
    assert 'aria-pressed="${pinned}">${esc(t(pinned ? "sysprofile.unpin_btn" : "sysprofile.pin_btn"))}</button>' in card
    # Simge yalniz genis ekranda; metin font-size 0 ile gorsel olarak gizlenir
    # (display:none / aria-hidden DEGIL → ad korunur).
    wide = CSS[CSS.index("@media (min-width: 880px) {\n  #view-sysprofile .mr-main { position: relative; }"):]
    wide = wide[:wide.index("\n}\n")]
    assert "font-size: 0;" in wide and "display: none" not in wide and "visibility" not in wide
    for k in ("sysprofile.pin_btn", "sysprofile.unpin_btn"):
        assert TR[k].strip() and EN[k].strip()


def test_sysprofile_group_cards_use_the_figure_pair():
    g = fn_body("function spGroupCardHtml(g, i)")
    assert 'class="p2-fig p2-fig-score"' in g and 'class="p2-fig p2-fig-rank"' in g
    assert 't("profile.p2_rank")' in g
    assert "sysprofile.rank" not in TR and '"sysprofile.rank"' not in APP_CODE


# ── Temizlik ────────────────────────────────────────────────────

DEAD_CLASSES = [
    "k2-hero", "k2-hero-in", "k2-cap", "k2-cap-nm", "k2-cap-sc", "k2-sc-u", "k2-riot", "k2-stage",
    "k2-nbs", "k2-nbs-l", "k2-nbs-r", "k2-nb", "k2-nb-v", "k2-nb-fi", "k2-nb-ico", "k2-floor",
    "k2-duo", "k2-duo-solo", "k2-card-hd", "k2-card-accent", "k2-txt", "k2-fi-ico", "k2-fi-nm",
    "k2-sep", "k2-dot", "k2-name", "hl-card", "hl-role", "hl-roles", "hl-label", "hl-name",
    "hl-sub", "hl-value", "hl-unit", "ps-head", "map-entry", "nem-close", "prof-section",
    "sp-nbs", "sp-champs", "sp-note-total", "sp-sub", "sp-g-rank", "sp-g-score",
]


@pytest.mark.parametrize("cls", DEAD_CLASSES)
def test_retired_classes_are_gone_from_css_and_code(cls):
    pat = re.compile(r"\." + re.escape(cls) + r"(?![\w-])")
    css = re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)
    assert not pat.search(css), f"style.css hala .{cls} kurali tasiyor"
    assert not re.search(r"[\"' ]" + re.escape(cls) + r"[\"' ]", APP_CODE), f"app.js hala {cls} basiyor"


def test_no_draft_markers_left():
    for text, name in ((CSS, "style.css"), (APP, "app.js")):
        assert "TASLAK" not in text and "PROFİL v2" not in text, name


NEW_KEYS = [
    "profile.p2_wins", "profile.p2_losses", "profile.p2_rank", "profile.p2_badges_all",
    "profile.p2_badges_less", "leaderboard.p2_all", "leaderboard.p2_leader", "leaderboard.p2_you",
    "leaderboard.p2_top", "leaderboard.p2_gap", "leaderboard.p2_not_in", "leaderboard.p2_riser",
    "leaderboard.p2_no_riser", "leaderboard.empty",
]
GONE_KEYS = ["profile.nb_matches_wl", "profile.nb_wl", "profile.rating_roles_title",
             "profile.role_ratings_unit", "sysprofile.rank", "sysprofile.showcase_empty"]


def test_new_keys_in_both_languages_and_used_retired_keys_gone():
    for k in NEW_KEYS:
        assert k in TR and k in EN, k
        assert f'"{k}"' in APP_CODE or f'data-i18n="{k}"' in HTML, f"olu anahtar: {k}"
    for k in GONE_KEYS:
        assert k not in TR and k not in EN, k
        assert f'"{k}"' not in APP_CODE, k
