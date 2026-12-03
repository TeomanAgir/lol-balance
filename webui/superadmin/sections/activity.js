// sections/activity.js — Etkinlik (admin_contract §7 GET /sys/audit, §8).
// Kim-ne-yaptı akışı, yeniden eskiye. Süzgeçler (grup, eylem) sunucu tarafında
// TAM eşleşmedir; "daha fazla" son satırın id'sini `before` olarak verir.
// Eylem adı okunur metne çevrilir (sa.act.<alan>_<eylem>); sözlükte olmayan
// (yeni eklenmiş) eylem HAM adıyla gösterilir — ekran bozulmaz.
(function () {
  "use strict";
  const SA = window.SA;
  const PAGE = 50;   // backend üst sınırı 100
  // admin_contract §8 v1 eylemleri (süzgeç listesi; akış bunlarla sınırlı değildir)
  const ACTIONS = [
    "submission.create", "submission.auto_approve", "submission.approve", "submission.reject",
    "submission.positions", "match.void", "match.unvoid", "match.positions", "match.items",
    "match.roulette_unlink", "admin.replay", "player.create", "player.rename", "meta.refresh",
    "meta.activate", "group.admin_grant", "group.admin_revoke", "group.settings", "ban.create",
    "ban.lift", "ban_request.create", "ban_request.accept", "ban_request.dismiss",
    "invite.create", "invite.bulk", "invite.revoke", "account.reset_link",
  ];
  const st = { rows: null, groups: [], group: "", action: "", more: false, busy: false, err: "", seq: 0 };

  const actKey = (a) => "sa.act." + String(a).replace(/[^a-z0-9_]/gi, "_").toLowerCase();
  const actionLabel = (a) => (SA.has(actKey(a)) ? SA.t(actKey(a)) : String(a));

  // "match:42" → "Maç #42"; bilinmeyen tür ya da biçim ham gösterilir.
  function targetText(target) {
    if (target == null || target === "") return "";
    const m = /^([a-z_]+):(.+)$/.exec(String(target));
    if (!m) return String(target);
    const key = "sa.target." + m[1];
    return SA.has(key) ? SA.t(key, { id: m[2] }) : String(target);
  }
  // detail: serbest JSON → kısa "anahtar: değer" metni (kaçışlanarak basılır).
  function detailText(d) {
    if (d == null) return "";
    if (typeof d !== "object") return String(d);
    return Object.keys(d).map(k => {
      const v = d[k];
      const s = v != null && typeof v === "object" ? JSON.stringify(v) : String(v);
      return `${k}: ${s}`;
    }).join(" · ");
  }

  function rowsHtml() {
    const { esc, t, ui, fmtDate } = SA;
    const cols = [
      { key: "at", label: t("sa.act_col.at") },
      { key: "actor", label: t("sa.act_col.actor") },
      { key: "group", label: t("sa.col.group") },
      { key: "action", label: t("sa.act_col.action") },
      { key: "target", label: t("sa.act_col.target") },
      { key: "detail", label: t("sa.act_col.detail") },
    ];
    return ui.table(cols, st.rows.map(r => ({
      at: esc(fmtDate(r.at)),
      actor: r.actor
        ? `<span class="sa-name">${esc(r.actor.display_name || t("sa.profile_n", { id: r.actor.profile_id }))}</span>`
        : `<span class="sa-muted">${esc(t("sa.act_system"))}</span>`,
      group: r.group ? esc(SA.groupLabel(r.group)) : `<span class="sa-muted">—</span>`,
      action: `<span class="sa-action" title="${esc(r.action)}">${esc(actionLabel(r.action))}</span>`,
      target: esc(targetText(r.target)),
      detail: `<span class="sa-detail">${esc(detailText(r.detail))}</span>`,
    })), { cls: "sa-table-audit" });
  }

  function render(el) {
    const { esc, t, ui } = SA;
    const groupOpts = [`<option value="">${esc(t("sa.all_groups"))}</option>`]
      .concat((st.groups || []).map(g =>
        `<option value="${esc(g.name)}"${st.group === g.name ? " selected" : ""}>${esc(g.label || g.name)}</option>`));
    const actOpts = [`<option value="">${esc(t("sa.act_all"))}</option>`]
      .concat(ACTIONS.map(a => `<option value="${esc(a)}"${st.action === a ? " selected" : ""}>${esc(actionLabel(a))}</option>`));
    let body;
    if (st.err && !st.busy) body = ui.error(st.err);
    else if (!st.rows) body = ui.loading();
    else if (!st.rows.length) body = ui.empty(t(st.group || st.action ? "sa.no_match" : "sa.act_empty"));
    else body = rowsHtml();
    el.innerHTML = `<div class="cp-tools">
        <select class="cp-filter sa-a-group" aria-label="${esc(t("sa.col.group"))}">${groupOpts.join("")}</select>
        <select class="cp-filter sa-a-action" aria-label="${esc(t("sa.act_col.action"))}">${actOpts.join("")}</select>
      </div>
      <div class="sa-a-list">${body}</div>
      ${st.more ? `<div class="sa-more"><button type="button" class="cp-btn" data-a="more"${st.busy ? " disabled" : ""}>${esc(t("sa.act_more"))}</button></div>` : ""}`;
  }

  function url(before) {
    const p = new URLSearchParams();
    if (st.group) p.set("group", st.group);
    if (st.action) p.set("action", st.action);
    p.set("limit", String(PAGE));
    if (before) p.set("before", String(before));
    return "/sys/audit?" + p.toString();
  }

  async function load(el, append) {
    const seq = ++st.seq;
    const before = append && st.rows && st.rows.length ? st.rows[st.rows.length - 1].id : null;
    st.busy = true;
    if (!append) st.rows = null;
    render(el);
    try {
      const rows = await SA.api(url(before));
      if (seq !== st.seq) return;
      const list = Array.isArray(rows) ? rows : [];
      st.rows = append ? (st.rows || []).concat(list) : list;
      st.more = list.length === PAGE;
      st.err = "";
    } catch (e) {
      if (seq === st.seq) st.err = e.message;
      throw e;
    } finally {
      if (seq === st.seq) {
        st.busy = false;
        if (SA.current() === "activity") render(el);
      }
    }
  }

  SA.register({
    id: "activity",
    titleKey: "sa.nav.activity",
    hintKey: "sa.act_hint",
    mount(el) {
      el.addEventListener("change", (e) => {
        if (e.target.classList.contains("sa-a-group")) st.group = e.target.value;
        else if (e.target.classList.contains("sa-a-action")) st.action = e.target.value;
        else return;
        load(el, false).catch(err => { if (err.status !== 401) SA.toast(err.message); });
      });
      el.addEventListener("click", (e) => {
        const b = e.target.closest('[data-a="more"]');
        if (!b || b.disabled) return;
        load(el, true).catch(err => { if (err.status !== 401) SA.toast(err.message); });
      });
    },
    async show(el) {
      st.groups = await SA.groups().catch(() => []);
      await load(el, false);
    },
  });
})();
