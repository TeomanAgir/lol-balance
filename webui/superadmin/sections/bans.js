// sections/bans.js — Engelleme (admin_contract §6, §7).
// Üç sekme: açık başvurular (GET /sys/ban-requests?status=open; kabul — tür
// değiştirilebilir — / reddet), etkin engeller (GET /sys/bans?active=1; kaldır)
// ve geçmiş (kaldırılmış engeller GET /sys/bans?active=0 + sonuçlanmış
// başvurular GET /sys/ban-requests). Yeni engel Kullanıcılar bölümünden açılır.
(function () {
  "use strict";
  const SA = window.SA;
  const TABS = ["requests", "active", "history"];
  const st = { tab: "requests", requests: null, bans: null, liftedBans: null, decided: null };

  const kindLabel = (k) => (SA.has("sa.ban.kind_" + k) ? SA.t("sa.ban.kind_" + k) : String(k));
  const statusLabel = (s) => (SA.has("sa.req.st_" + s) ? SA.t("sa.req.st_" + s) : String(s));
  const who = (p) => (p ? (p.display_name || SA.t("sa.profile_n", { id: p.profile_id })) : SA.t("sa.unknown"));

  function tabsHtml() {
    const { esc, t } = SA;
    const n = { requests: st.requests ? st.requests.length : null, active: st.bans ? st.bans.length : null };
    return `<div class="cp-tabs sa-tabs" role="tablist" aria-label="${esc(t("sa.nav.bans"))}">${TABS.map(id => {
      const on = id === st.tab;
      const c = n[id] != null ? ` (${n[id]})` : "";
      return `<button class="cp-tab${on ? " active" : ""}" type="button" role="tab" aria-selected="${on}"
                data-b-tab="${id}">${esc(t("sa.bans.tab_" + id) + c)}</button>`;
    }).join("")}</div>`;
  }

  function requestsHtml() {
    const { esc, t, ui, fmtDate } = SA;
    if (!st.requests.length) return ui.empty(t("sa.req.empty"));
    return `<div class="cp-list">${st.requests.map(r => `<article class="cp-row sa-req">
        <div class="cp-row-head">
          <span class="cp-mid">#${esc(r.id)}</span>
          <span class="cp-date">${esc(fmtDate(r.created_at))}</span>
          ${ui.chip(kindLabel(r.kind), "sa-st-ban")}
          <span class="sa-sub-in">${esc(t("sa.req.group", { group: SA.groupLabel(r.group) }))}</span>
        </div>
        <div class="sa-req-body">
          <div><span class="ac-lbl">${esc(t("sa.req.target"))}</span>
            <b class="sa-name">${esc(who(r.target))}</b>
            <span class="sa-sub">${esc(r.target && r.target.email)} · #${esc(r.target && r.target.profile_id)}</span></div>
          <div><span class="ac-lbl">${esc(t("sa.req.requested_by"))}</span>
            <span class="sa-name">${esc(who(r.requested_by))}</span></div>
          <div class="sa-reason-box"><span class="ac-lbl">${esc(t("sa.ban.reason_label"))}</span>
            <p class="sa-reason">${esc(r.reason)}</p></div>
        </div>
        <div class="cp-row-act">
          <button type="button" class="cp-btn cp-danger" data-b="accept" data-id="${esc(r.id)}">${esc(t("sa.req.accept_btn"))}</button>
          <button type="button" class="cp-btn" data-b="dismiss" data-id="${esc(r.id)}">${esc(t("sa.req.dismiss_btn"))}</button>
        </div>
      </article>`).join("")}</div>`;
  }

  function bansTable(list, lifted) {
    const { esc, t, ui, fmtDate } = SA;
    const cols = [
      { key: "who", label: t("sa.usr.col_account") },
      { key: "kind", label: t("sa.ban.kind_label") },
      { key: "reason", label: t("sa.ban.reason_label") },
      { key: "at", label: t("sa.ban.created_at") },
    ];
    if (lifted) cols.push({ key: "lifted", label: t("sa.ban.lifted_at") });
    else cols.push({ key: "acts", label: t("sa.col.actions"), cls: "sa-col-acts" });
    return ui.table(cols, list.map(b => ({
      who: `<b class="sa-name">${esc(who({ display_name: b.display_name, profile_id: b.profile_id }))}</b>` +
        `<span class="sa-sub">${esc(b.email)} · #${esc(b.profile_id)}</span>`,
      kind: ui.chip(kindLabel(b.kind), "sa-st-ban"),
      reason: `<span class="sa-reason">${esc(b.reason)}</span>`,
      at: esc(fmtDate(b.created_at)),
      lifted: esc(fmtDate(b.lifted_at)),
      acts: `<button type="button" class="cp-btn cp-danger" data-b="lift" data-id="${esc(b.id)}">${esc(t("sa.ban.lift_btn"))}</button>`,
    })));
  }

  function historyHtml() {
    const { esc, t, ui, fmtDate } = SA;
    if (!st.liftedBans || !st.decided) return ui.loading();
    const reqCols = [
      { key: "id", label: "#" },
      { key: "target", label: t("sa.req.target") },
      { key: "group", label: t("sa.col.group") },
      { key: "kind", label: t("sa.ban.kind_label") },
      { key: "reason", label: t("sa.ban.reason_label") },
      { key: "status", label: t("sa.req.status") },
      { key: "at", label: t("sa.req.created_at") },
    ];
    const reqRows = st.decided.map(r => ({
      id: esc(r.id),
      target: `<span class="sa-name">${esc(who(r.target))}</span><span class="sa-sub">${esc(r.target && r.target.email)}</span>`,
      group: esc(SA.groupLabel(r.group)),
      kind: ui.chip(kindLabel(r.kind)),
      reason: `<span class="sa-reason">${esc(r.reason)}</span>`,
      status: ui.chip(statusLabel(r.status), r.status === "accepted" ? "sa-st-ban" : ""),
      at: esc(fmtDate(r.created_at)),
    }));
    return `<h2 class="ac-sec-title sa-h2">${esc(t("sa.bans.lifted_title"))}</h2>` +
      (st.liftedBans.length ? bansTable(st.liftedBans, true) : ui.empty(t("sa.bans.lifted_empty"))) +
      `<h2 class="ac-sec-title sa-h2">${esc(t("sa.bans.decided_title"))}</h2>` +
      (reqRows.length ? ui.table(reqCols, reqRows) : ui.empty(t("sa.bans.decided_empty")));
  }

  function render(el) {
    const { t, ui } = SA;
    let body;
    if (st.tab === "requests") body = st.requests ? requestsHtml() : ui.loading();
    else if (st.tab === "active") body = st.bans ? (st.bans.length ? bansTable(st.bans, false) : ui.empty(t("sa.bans.active_empty"))) : ui.loading();
    else body = historyHtml();
    el.innerHTML = tabsHtml() + `<div class="sa-tabpane" role="tabpanel">${body}</div>`;
  }

  async function load(el) {
    const [reqs, bans] = await Promise.all([
      SA.api("/sys/ban-requests?status=open"), SA.api("/sys/bans?active=1"),
      SA.groups().catch(() => null)]);   // grup etiketleri (çekirdek önbelleği)
    st.requests = Array.isArray(reqs) ? reqs : [];
    st.bans = Array.isArray(bans) ? bans : [];
    if (st.tab === "history") await loadHistory();
    if (SA.current() === "bans") render(el);
  }
  async function loadHistory() {
    const [lifted, all] = await Promise.all([SA.api("/sys/bans?active=0"), SA.api("/sys/ban-requests")]);
    st.liftedBans = Array.isArray(lifted) ? lifted : [];
    st.decided = (Array.isArray(all) ? all : []).filter(r => r.status !== "open");
  }

  async function onClick(el, e) {
    const tab = e.target.closest("[data-b-tab]");
    if (tab) {
      st.tab = tab.dataset.bTab;
      render(el);
      if (st.tab === "history") {
        st.liftedBans = null;
        st.decided = null;
        render(el);
        try { await loadHistory(); } catch (err) { if (err.status !== 401) SA.toast(err.message); return; }
        if (SA.current() === "bans" && st.tab === "history") render(el);
      }
      return;
    }
    const btn = e.target.closest("[data-b]");
    if (!btn || btn.disabled) return;
    const { esc, t } = SA;
    const id = Number(btn.dataset.id);
    const act = btn.dataset.b;
    let done = false;
    if (act === "accept") {
      const r = st.requests.find(x => x.id === id);
      if (!r) return;
      done = await SA.dialog({
        title: t("sa.req.accept_title"),
        body: `<p>${esc(t("sa.req.accept_confirm", { name: who(r.target), email: (r.target && r.target.email) || "" }))}</p>
          <label class="ac-lbl" for="sa-req-kind">${esc(t("sa.ban.kind_label"))}</label>
          <select id="sa-req-kind" class="cp-filter sa-full">${["submit", "access"].map(k =>
            `<option value="${k}"${k === r.kind ? " selected" : ""}>${esc(kindLabel(k))}</option>`).join("")}</select>
          <p class="ac-hint">${esc(t("sa.req.accept_hint"))}</p>`,
        okLabel: t("sa.req.accept_btn"), danger: true,
        async onOk(root) {
          const kind = root.querySelector("#sa-req-kind").value;
          // Tür değişmediyse gövde gönderilmez: backend başvurudaki türü kullanır.
          await SA.api(`/sys/ban-requests/${id}/accept`,
            kind !== r.kind ? { method: "POST", body: { kind } } : { method: "POST" });
        },
      });
      if (done) SA.toast(t("sa.req.accept_done"), "ok");
    } else if (act === "dismiss") {
      const r = st.requests.find(x => x.id === id);
      if (!r) return;
      done = await SA.dialog({
        title: t("sa.req.dismiss_title"),
        body: `<p>${esc(t("sa.req.dismiss_confirm", { name: who(r.target) }))}</p>`,
        okLabel: t("sa.req.dismiss_btn"),
        onOk: () => SA.api(`/sys/ban-requests/${id}/dismiss`, { method: "POST" }),
      });
      if (done) SA.toast(t("sa.req.dismiss_done"), "ok");
    } else if (act === "lift") {
      const b = st.bans.find(x => x.id === id);
      if (!b) return;
      done = await SA.dialog({
        title: t("sa.ban.lift_title"),
        body: `<p>${esc(t("sa.ban.lift_confirm", { email: b.email, kind: kindLabel(b.kind) }))}</p>`,
        okLabel: t("sa.ban.lift_btn"), danger: true,
        onOk: () => SA.api(`/sys/bans/${id}`, { method: "DELETE" }),
      });
      if (done) SA.toast(t("sa.ban.lift_done"), "ok");
    }
    if (done) {
      try { await load(el); } catch (err) { if (err.status !== 401) SA.toast(err.message); }
    }
  }

  SA.register({
    id: "bans",
    titleKey: "sa.nav.bans",
    hintKey: "sa.bans.hint",
    mount(el) {
      el.addEventListener("click", (e) => { onClick(el, e); });
    },
    async show(el) {
      if (!st.requests) el.innerHTML = SA.ui.loading();
      await load(el);
    },
  });
})();
