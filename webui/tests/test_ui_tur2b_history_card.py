# test_ui_tur2b_history_card.py — arayuz turu, madde 4'un REVIZYONU
# (CHANGE_REQUESTS 2026-12-04 Ek 3, Teoman): Gecmis sayfasi ONCEKI kart
# tasarimina doner (d836f92'deki kart); yeni mac satiri (mr-) yalniz
# profillerde kalir.
#
# Node YOK (CI'da yalniz pytest): kanit kaynak duzeyindedir. Kilitlenenler:
#   A) Gecmis eski sinif/olculerle cizilir; mr- satiri kullanmaz.
#   B) Kisisel sonuc rengi / skor / istatistik / esya YOK; her oyuncunun puan
#      degisimi VAR.
#   C) "Sen" yazisi yok — ac-me vurgusu + gorsel-gizli acMeSr().
#   D) Ac/kapa: kart basliginin tamami gercek <button> (aria-expanded /
#      aria-controls); kart icinde baska etkilesimli oge yok; detay kart icinde.
#   E) Profil listeleri hala matchRowHtml kullanir.
#   F) Rakam hizasi (tabular-nums + sabit en) ve dar ekran kurallari.

import re
from pathlib import Path

from test_i18n import load_dict, strip_js_comments

WEBUI = Path(__file__).resolve().parent.parent
APP = (WEBUI / "app.js").read_text(encoding="utf-8")
APP_CODE = strip_js_comments(APP)
CSS = (WEBUI / "style.css").read_text(encoding="utf-8")
TR, EN = load_dict("tr"), load_dict("en")

# Gecmis gorunumunun kodu: kart kurucusundan mac detayi bolumune kadar.
HIST = APP[APP.index("const mh = { list: [], open: new Map() };"):APP.index("// ── 3b) Maç detayı")]
HIST_CODE = strip_js_comments(HIST)


def fn_body(sig, text=APP):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


def css_block(sel, text=CSS):
    m = re.search(r"(?m)^\s*" + re.escape(sel) + r" \{(.*?)\}", text, re.S)
    assert m, sel
    return m.group(1)


def media_blocks(query):
    """Verilen @media sorgusunun TUM govdeleri (birlestirilmis)."""
    out = []
    for m in re.finditer(r"@media \(" + re.escape(query) + r"\) \{", CSS):
        depth, j = 0, m.end() - 1
        for k in range(j, len(CSS)):
            if CSS[k] == "{":
                depth += 1
            elif CSS[k] == "}":
                depth -= 1
                if depth == 0:
                    out.append(CSS[j + 1:k])
                    break
    return "\n".join(out)


# ── A) Eski kart, eski olculer ──────────────────────────────────


def test_history_draws_the_old_card_classes():
    card = fn_body("function mhCardHtml(m)")
    assert 'const cls = "match-card" + (m.status === "void" ? " voided" : "") +' in card
    assert '(m.id == null ? " pending" : "")' in card
    assert '<div class="match-teams">${mcTeamHtml(m, 100)}${mcTeamHtml(m, 200)}</div>' in card
    team = fn_body("function mcTeamHtml(m, team)")
    assert '<ul class="team ${team === 100 ? "blue" : "red"}${m.winner_team === team ? " won" : ""}">' in team
    assert "mcRoleHtml(p.position)" in team and "mcChampHtml(p.champion)" in team
    assert '<span class="p-who">${esc(p.display_name)}' in team
    assert '<span class="mc-kda">${kda}</span>' in team
    assert '${p.is_new_player ? " " + mdNewTagHtml() : ""}' in team   # YENI oyuncu etiketi
    # rol sirasi eski kartla ayni
    assert ".sort((a, b) => roleOrder(a.position) - roleOrder(b.position))" in team
    assert 'posIconHtml(pos, roleLabel(pos), "pos-tag")' in APP_CODE
    assert '`<span class="mc-champ mc-none" aria-hidden="true"></span>`' in APP_CODE
    # baslik: tarih · sure + cipler + kazanan etiketi
    head = fn_body("function mcHeadBadgeHtml(m)")
    assert '"matches.win_blue" : "matches.win_red"' in head
    assert "pendBadgeHtml(m.status)" in head and '"matches.void_badge"' in head and '"roulette.badge"' in head
    assert '<span class="mh-when">${esc(fmtDate(m.played_at))} · ${esc(fmtDuration(m.duration_s))}</span>' in card
    # Gecmis ortak mac satirini KULLANMAZ; liste kabi da eski (dogrudan kartlar)
    for gone in ("matchRowHtml", "mrFromGroupMatch", "mr-list", "mr-row"):
        assert gone not in HIST_CODE, gone
    assert "mh.list.map(mhCardHtml).join(\"\")" in fn_body("function mhRender()")


def test_old_card_css_is_back_unchanged():
    c = css_block(".match-card")
    for decl in ("background: var(--surface);", "border: 1px solid var(--line);", "border-radius: 12px;",
                 "padding: 14px 16px;", "margin-bottom: 12px;"):
        assert decl in c, decl
    h = css_block(".match-head")
    assert "font-size: 13px;" in h and "color: var(--muted);" in h and "justify-content: space-between;" in h
    assert "grid-template-columns: 1fr 1fr;" in css_block(".match-teams") and "gap: 14px;" in css_block(".match-teams")
    assert ".match-teams .team li { font-size: 14px; }" in CSS
    assert "font-size: 13px;" in css_block(".team .delta")
    kda = css_block(".team .mc-kda")
    assert "font-size: 12px;" in kda and "color: var(--muted);" in kda
    assert ".mc-champ { flex: 0 0 auto; align-self: center; width: 19px; height: 19px; }" in CSS
    assert ".mc-champ.mc-none { visibility: hidden; }" in CSS
    assert ".delta.none { color: var(--muted); }" in CSS
    assert ".match-card.pending { border-style: dashed; border-color: var(--brass-dim); }" in CSS
    assert ".match-card.voided:not(.open) { opacity: 0.55; }" in CSS
    assert ".match-teams .team li:hover .pos-ico { background-color: var(--brass); }" in CSS
    # yeni kalin sayi fontu (display) Gecmis kartinin satirlarinda YOK
    for sel in (".match-card", ".match-head", ".team .mc-kda", ".team .delta", ".match-teams .mc-kda",
                ".match-teams .delta"):
        assert "--display" not in css_block(sel), sel


# ── B) Kisisel sonuc yok, herkesin puan degisimi var ────────────


def test_no_personal_result_styling_in_history():
    for gone in ("mr-win", "mr-loss", "mr.win", "mr.loss", "mrStatsHtml", "mrItemsHtml", "mrKdaHtml",
                 "mrChampHtml", "mbItemsHtml", "state.myPlayerIds", "mrScore"):
        assert gone not in HIST_CODE.replace("mrScoreDelta", ""), gone


def test_every_player_shows_rating_delta():
    team = fn_body("function mcTeamHtml(m, team)")
    assert "const d = pending ? null : mrScoreDelta(p.rating_change);" in team
    assert '`<span class="delta ${d >= 0 ? "up" : "down"}">${fmtDelta(d)}</span>`' in team
    assert '`<span class="delta none">—</span>`' in team
    # bekleyen macta (rating yok) delta sutunu hic basilmaz
    assert "const deltaHtml = pending ? \"\"" in team
    assert "${kdaHtml}${deltaHtml}</li>" in team


# ── C) "Sen" yazisi yok ─────────────────────────────────────────


def test_own_row_is_highlight_plus_sr_only():
    team = fn_body("function mcTeamHtml(m, team)")
    assert "const me = isMe(p.player_id);" in team
    assert '`<li${me ? ` class="ac-me"` : ""}>' in team
    assert '${me ? acMeSr() : ""}' in team
    for gone in ("ac-me-tag", "account.me_tag", ">Sen<", ">SEN<"):
        assert gone not in HIST, gone
    assert re.search(r"\.team li\.ac-me,\s*\n\.mr-pl\.ac-me \{", CSS)
    assert "position: absolute;" in css_block(".ac-sr")


# ── D) Ac/kapa erisilebilirligi ─────────────────────────────────


def test_whole_header_is_the_toggle_button():
    card = fn_body("function mhCardHtml(m)")
    assert '<button type="button" class="match-head" aria-expanded="${!!o}" aria-controls="${pid}"' in card
    assert '<div class="mc-detail" id="${pid}"${o ? "" : " hidden"}>${o ? mhDetailHtml(m, o) : ""}</div>' in card
    assert 'const pid = ("mh-d-" + key).replace(/[^\\w-]/g, "_");' in card
    # kartta (detay disinda) TEK etkilesimli oge: baslik dugmesi. Ad duz metin.
    assert card.count("<button") == 1 and "<a " not in card
    team = fn_body("function mcTeamHtml(m, team)")
    assert "<button" not in team and "<a " not in team and "data-player" not in team
    # dugme icerigi yalniz metin/span (phrasing) — header/div yok
    btn = card[card.index('<button type="button" class="match-head"'):card.index("</button>")]
    assert "<div" not in btn and "<header" not in btn
    key = fn_body("function mhToggleKey(e)")
    assert 'if (e.target.closest(".mc-detail")) return null;' in key   # acik detayin ici kapatmaz
    assert 'if (ctl && !ctl.matches(".match-head")) return null;' in key
    # yeniden cizimde odak basliga iade edilir
    assert 'fresh.querySelector(".match-head")' in fn_body("function mhRerender(key, focusSel)")
    # dugme stili: tam genislik, sola yasli; odak halkasi global button kuralindan
    h = css_block(".match-head")
    assert "width: 100%;" in h and "text-align: left;" in h
    assert "button:focus-visible, input:focus-visible, a:focus-visible {" in CSS


def test_history_opens_inline_not_in_a_separate_view():
    assert "openMatchDetail" not in HIST_CODE
    tog = fn_body("async function mhToggle(key)")
    assert "api(`/submissions/${Number(m.submission_id)}`)" in tog
    assert 'toast(t("matches.pending_gone"), "warn");' in tog
    assert "matchDetailHtml(d, o.stat)" in fn_body("function mhDetailHtml(m, o)")
    # kart basina ayri stat secimi + detaydaki ad grup profiline
    assert 'e.target.closest(".mc-detail .md-statbtn")' in HIST
    assert 'openProfile(Number(nameBtn.dataset.player), "matches")' in HIST


def test_open_card_detail_joins_the_frame():
    d = css_block(".mc-detail")
    assert "margin: 12px -16px -14px;" in d          # kartin dolgusunu (14px 16px) asar
    assert "border-radius: 0 0 11px 11px;" in d      # 12px kart − 1px cerceve
    assert "border-top: 1px solid var(--line);" in d and "min-width: 0;" in d
    assert ".match-card.open { border-color: var(--brass-dim); }" in CSS
    # acik void kartta detay soluklasmaz
    assert ".match-card.voided.open > .match-head,\n.match-card.voided.open > .match-teams { opacity: 0.55; }" in CSS


# ── E) Profil listeleri ortak satirda kaldi ─────────────────────


def test_profile_lists_still_use_match_row():
    assert "return matchRowHtml(r, {" in fn_body("function pmRowHtml(m)")
    assert "return matchRowHtml(mrFromProfileItem(" in fn_body("function spCardHtml(it, where)")
    assert '<ul class="mr-list">${pm.items.map(pmRowHtml).join("")}</ul>' in APP
    assert "function mrToggleKey(e)" in APP_CODE


# ── F) Rakam hizasi + dar ekran ─────────────────────────────────


def test_kda_and_delta_digits_line_up():
    assert "font-variant-numeric: tabular-nums;" in css_block(".team .mc-kda")
    assert "font-variant-numeric: tabular-nums;" in css_block(".team .delta")
    assert ".match-teams .mc-kda { min-width: 7.5ch; text-align: right; }" in CSS
    assert ".match-teams .delta { flex: 0 0 auto; min-width: 4.5ch; text-align: right; }" in CSS


def test_narrow_screen_rules_are_back_and_nothing_overflows():
    assert ".match-teams .mc-kda { display: none; }" in media_blocks("max-width: 479px")
    n420 = media_blocks("max-width: 420px")
    assert ".match-teams { grid-template-columns: 1fr; }" in n420
    assert ".match-teams .pos-ico { --pos-ico: 16px; }" in n420
    assert ".match-teams .mc-champ { width: 16px; height: 16px; }" in n420
    assert ".mc-detail { padding: 10px 4px; }" in media_blocks("max-width: 479px")
    # baslik ve rozet grubu sarar; sutunlar daralabilir; ad kirpilir
    assert "flex-wrap: wrap;" in css_block(".match-head")
    assert "flex-wrap: wrap;" in css_block(".mh-badges")
    assert "min-width: 0;" in css_block(".match-card")
    assert ".match-teams > .team { min-width: 0; }" in CSS
    assert "overflow-wrap: anywhere;" in css_block(".mh-when")
    who = css_block(".team li .p-who")
    assert "text-overflow: ellipsis;" in who and "overflow: hidden;" in who


# ── i18n ────────────────────────────────────────────────────────


def test_history_card_keys_exist_in_both_dictionaries():
    keys = set(re.findall(r'"((?:matches|mr|roulette|common)\.[a-z0-9_]+)"', HIST))
    assert {"matches.win_blue", "matches.win_red", "matches.void_badge", "mr.toggle",
            "matches.empty", "matches.pending_gone"} <= keys
    missing = sorted(k for k in keys if k not in TR or k not in EN)
    assert not missing, missing
