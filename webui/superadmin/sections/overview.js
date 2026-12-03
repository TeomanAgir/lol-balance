// sections/overview.js — Genel bakış (admin_contract §7 GET /sys/overview).
// Toplamlar (hesap, etkin engel, açık başvuru) + grup başına tek satır.
(function () {
  "use strict";
  const SA = window.SA;

  function adminsHtml(list) {
    const { esc, t } = SA;
    if (!list || !list.length) return `<span class="sa-muted">${esc(t("sa.ov.no_admin"))}</span>`;
    return list.map(a => `<span class="sa-name">${esc(a.display_name || t("sa.profile_n", { id: a.profile_id }))}</span>`)
      .join('<span class="sa-sep" aria-hidden="true">, </span>');
  }

  function render(el, data) {
    const { esc, t, ui, fmtDate, fmtNum } = SA;
    const tot = data.totals || {};
    const groups = data.groups || [];
    const stats = `<div class="cp-stats">
        ${ui.stat(t("sa.ov.accounts"), fmtNum(tot.accounts), "#users")}
        ${ui.stat(t("sa.ov.active_bans"), fmtNum(tot.active_bans), "#bans")}
        ${ui.stat(t("sa.ov.open_requests"), fmtNum(tot.open_ban_requests), "#bans")}
      </div>`;
    const cols = [
      { key: "group", label: t("sa.col.group") },
      { key: "players", label: t("sa.ov.players"), cls: "num" },
      { key: "registered", label: t("sa.ov.registered"), cls: "num" },
      { key: "matches", label: t("sa.ov.matches"), cls: "num" },
      { key: "pending", label: t("sa.ov.pending"), cls: "num" },
      { key: "rejected", label: t("sa.ov.rejected"), cls: "num" },
      { key: "last", label: t("sa.ov.last_match") },
      { key: "key", label: t("sa.ov.key") },
      { key: "admins", label: t("sa.ov.admins") },
    ];
    const rows = groups.map(g => {
      const m = g.matches || {};
      return {
        group: `<b class="sa-name">${esc(g.label || g.name)}</b><span class="sa-sub">${esc(g.name)}</span>`,
        players: esc(fmtNum(g.players)),
        registered: esc(fmtNum(g.registered)),
        matches: `<span title="${esc(t("sa.ov.matches_title"))}">${esc(fmtNum(m.valid))}` +
          `<span class="sa-sub">${esc(t("sa.ov.matches_sub", { void: fmtNum(m.void), roulette: fmtNum(m.roulette) }))}</span></span>`,
        pending: g.pending ? `<b class="sa-warnnum">${esc(fmtNum(g.pending))}</b>` : esc(fmtNum(g.pending)),
        rejected: esc(fmtNum(g.rejected)),
        last: esc(fmtDate(g.last_match_at)),
        key: g.key_ingest_open ? ui.chip(t("sa.key_open"), "ac-st-inv") : ui.chip(t("sa.key_closed"), "ac-st-reg"),
        admins: adminsHtml(g.admins),
      };
    });
    el.innerHTML = stats +
      `<h2 class="ac-sec-title sa-h2">${esc(t("sa.ov.groups_title"))}</h2>` +
      (rows.length ? ui.table(cols, rows) : ui.empty(t("sa.ov.no_groups")));
  }

  SA.register({
    id: "overview",
    titleKey: "sa.nav.overview",
    hintKey: "sa.ov.hint",
    async show(el) {
      el.innerHTML = SA.ui.loading();
      const data = await SA.api("/sys/overview");
      render(el, data || {});
    },
  });
})();
