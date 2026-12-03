// sections/users.js — Kullanıcılar (admin_contract §7 GET /sys/accounts).
// Tablo + istemci tarafı arama/süzme; satır eylemleri: engelle (POST /sys/bans),
// engeli kaldır (DELETE /sys/bans/{id}), şifre sıfırlama bağlantısı
// (POST /sys/accounts/{id}/reset-link — bağlantı BİR KEZ gösterilir), sistem
// profiline git (ana uygulama "#profil=<id>"). Süper yöneticinin satırında
// engelle eylemi YOKTUR (backend de 422 verir).
(function () {
  "use strict";
  const SA = window.SA;
  const st = { rows: null, q: "", filter: "all", group: "", links: [] };
  const KINDS = ["submit", "access"];

  const kindLabel = (k) => (SA.has("sa.ban.kind_" + k) ? SA.t("sa.ban.kind_" + k) : String(k));
  const nameOf = (a) => {
    const n = (a.groups || []).map(g => g.display_name).filter(Boolean);
    return n.length ? n[0] : null;
  };

  function matches(a) {
    if (st.filter === "banned" && !(a.bans || []).length) return false;
    if (st.filter === "admins" && !(a.groups || []).some(g => g.is_admin)) return false;
    if (st.filter === "nogroup" && (a.groups || []).some(g => g.player_id != null)) return false;
    if (st.group && !(a.groups || []).some(g => g.name === st.group && (g.player_id != null || a.is_sysadmin))) return false;
    const q = st.q.trim().toLocaleLowerCase();
    if (!q) return true;
    const hay = [a.email, "#" + a.profile_id,
      ...(a.links || []).map(l => l.riot_id),
      ...(a.groups || []).flatMap(g => [g.display_name, g.label, g.name])];
    return hay.some(v => v && String(v).toLocaleLowerCase().includes(q));
  }

  function rowHtml(a) {
    const { esc, t, ui, fmtDate } = SA;
    const pid = Number(a.profile_id);
    const nm = nameOf(a);
    const email = `<b class="sa-name">${esc(a.email)}</b>` +
      (a.is_sysadmin ? " " + ui.chip(t("sa.usr.sysadmin"), "ac-st-inv") : "") +
      `<span class="sa-sub">#${pid}${nm ? " · " + esc(nm) : ""}</span>`;
    const riot = (a.links || []).length
      ? (a.links || []).map(l => `<span class="sa-line">${esc(l.riot_id || t("sa.usr.riot_unknown"))}</span>`).join("")
      : `<span class="sa-muted">—</span>`;
    // Süper yönetici her grubun örtük üyesidir (oyuncu satırı olmayan grup
    // satırları); onlar listede gösterilmez, "her grubun admini" notu yeter.
    const realGroups = (a.groups || []).filter(g => g.player_id != null);
    const groups = (realGroups.length
      ? realGroups.map(g => `<span class="sa-line">${esc(g.label || g.name)}` +
          (g.display_name ? ` <span class="sa-sub-in">(${esc(g.display_name)})</span>` : "") +
          (g.is_admin && !a.is_sysadmin ? " " + ui.chip(t("sa.usr.admin"), "ac-st-ok") : "") + `</span>`).join("")
      : `<span class="sa-muted">${esc(t("sa.usr.no_group"))}</span>`) +
      (a.is_sysadmin ? `<span class="sa-sub">${esc(t("sa.usr.all_groups_admin"))}</span>` : "");
    const sess = a.active_sessions || {};
    const sessions = esc(t("sa.usr.sessions_val", { web: sess.web || 0, device: sess.device || 0 }));
    const bans = (a.bans || []).length
      ? (a.bans || []).map(b => `<span class="sa-line sa-ban">${ui.chip(kindLabel(b.kind), "sa-st-ban")}
            <button type="button" class="cp-btn cp-danger sa-btn-sm" data-u="lift" data-pid="${pid}" data-ban="${esc(b.id)}">${esc(t("sa.ban.lift_btn"))}</button>
            <span class="sa-sub sa-reason">${esc(b.reason)}</span></span>`).join("")
      : `<span class="sa-muted">—</span>`;
    const acts = [];
    if (!a.is_sysadmin) acts.push(`<button type="button" class="cp-btn cp-danger" data-u="ban" data-pid="${pid}">${esc(t("sa.usr.ban_btn"))}</button>`);
    acts.push(`<button type="button" class="cp-btn" data-u="reset" data-pid="${pid}">${esc(t("sa.usr.reset_btn"))}</button>`);
    acts.push(`<button type="button" class="cp-btn" data-u="profile" data-pid="${pid}">${esc(t("sa.usr.profile_btn"))}</button>`);
    return {
      email, riot, groups,
      last: esc(fmtDate(a.last_login_at)) + `<span class="sa-sub">${esc(t("sa.usr.created", { date: fmtDate(a.created_at) }))}</span>`,
      sessions, bans,
      acts: `<div class="sa-acts">${acts.join("")}</div>`,
      _attrs: (a.bans || []).length ? ' class="sa-row-banned"' : "",
    };
  }

  function renderList(el) {
    const box = el.querySelector(".sa-u-list");
    const count = el.querySelector(".sa-u-count");
    if (!box) return;
    const { t, ui } = SA;
    const rows = (st.rows || []).filter(matches);
    count.textContent = t("sa.usr.count", { shown: rows.length, total: (st.rows || []).length });
    const cols = [
      { key: "email", label: t("sa.usr.col_account") },
      { key: "riot", label: t("sa.usr.col_riot") },
      { key: "groups", label: t("sa.col.groups") },
      { key: "last", label: t("sa.usr.col_last_login") },
      { key: "sessions", label: t("sa.usr.col_sessions") },
      { key: "bans", label: t("sa.usr.col_bans") },
      { key: "acts", label: t("sa.col.actions"), cls: "sa-col-acts" },
    ];
    box.innerHTML = rows.length ? ui.table(cols, rows.map(rowHtml), { cls: "sa-table-users" })
      : ui.empty(t(st.rows.length ? "sa.no_match" : "sa.usr.empty"));
  }

  function renderLinks(el) {
    const box = el.querySelector(".sa-u-links");
    if (box) box.innerHTML = SA.ui.links(st.links, "sa-u");
    SA.hold("users-links", st.links.length > 0);
  }

  function render(el) {
    const { esc, t } = SA;
    const groupOpts = [`<option value="">${esc(t("sa.all_groups"))}</option>`];
    const seen = new Set();
    (st.rows || []).forEach(a => (a.groups || []).forEach(g => {
      if (seen.has(g.name)) return;
      seen.add(g.name);
      groupOpts.push(`<option value="${esc(g.name)}"${st.group === g.name ? " selected" : ""}>${esc(g.label || g.name)}</option>`);
    }));
    const f = (v, key) => `<option value="${v}"${st.filter === v ? " selected" : ""}>${esc(t(key))}</option>`;
    el.innerHTML = `<div class="sa-u-links"></div>
      <div class="cp-tools">
        <input class="cp-search sa-u-q" type="search" autocomplete="off" value="${esc(st.q)}"
               placeholder="${esc(t("sa.usr.search"))}" aria-label="${esc(t("sa.usr.search"))}">
        <select class="cp-filter sa-u-filter" aria-label="${esc(t("sa.filter_aria"))}">
          ${f("all", "sa.usr.f_all")}${f("banned", "sa.usr.f_banned")}${f("admins", "sa.usr.f_admins")}${f("nogroup", "sa.usr.f_nogroup")}
        </select>
        <select class="cp-filter sa-u-group" aria-label="${esc(t("sa.col.group"))}">${groupOpts.join("")}</select>
        <span class="cp-count sa-u-count" role="status"></span>
      </div>
      <div class="sa-u-list"></div>`;
    renderLinks(el);
    renderList(el);
  }

  async function load(el) {
    const rows = await SA.api("/sys/accounts");
    st.rows = Array.isArray(rows) ? rows : [];
    if (SA.current() === "users") render(el);
  }

  // Engel kutusu: tür seçimi (iki tür, açıklamalı) + gerekçe (zorunlu, ≤500).
  function banBody(a) {
    const { esc, t, ui } = SA;
    const active = new Set((a.bans || []).map(b => b.kind));
    const first = KINDS.find(k => !active.has(k)) || KINDS[0];
    return `<p>${esc(t("sa.usr.ban_intro", { email: a.email }))}</p>
      <fieldset class="sa-fieldset"><legend class="ac-lbl">${esc(t("sa.ban.kind_label"))}</legend>
        ${KINDS.map(k => `<label class="ac-check sa-radio"><input type="radio" name="kind" value="${k}"${k === first ? " checked" : ""}${active.has(k) ? " disabled" : ""}>
          <span><b>${esc(kindLabel(k))}</b><span class="sa-sub">${esc(t("sa.ban.kind_" + k + "_desc"))}${active.has(k) ? " · " + esc(t("sa.ban.already")) : ""}</span></span></label>`).join("")}
      </fieldset>
      <label class="ac-lbl" for="sa-ban-reason">${esc(t("sa.ban.reason_label"))}</label>
      <textarea id="sa-ban-reason" class="ac-input sa-textarea" data-sa-reason maxlength="${ui.REASON_MAX}" rows="3" required></textarea>
      <p class="ac-hint">${esc(t("sa.ban.reason_hint", { n: ui.REASON_MAX }))}</p>`;
  }

  async function onClick(el, e) {
    const linkBtn = e.target.closest("[data-sa-link]");
    if (linkBtn) {
      await SA.ui.linkClick(linkBtn, st.links, () => { st.links = []; renderLinks(el); });
      return;
    }
    const btn = e.target.closest("[data-u]");
    if (!btn || btn.disabled) return;
    const { esc, t } = SA;
    const pid = Number(btn.dataset.pid);
    const a = (st.rows || []).find(x => x.profile_id === pid);
    if (!a) return;
    const act = btn.dataset.u;
    let reload = false;
    if (act === "profile") {
      SA.openMain("#profil=" + pid);
      return;
    }
    if (act === "ban") {
      if (a.is_sysadmin) return;
      reload = await SA.dialog({
        title: t("sa.usr.ban_title"),
        body: banBody(a),
        okLabel: t("sa.usr.ban_btn"), danger: true,
        async onOk(root) {
          const sel = root.querySelector('input[name="kind"]:checked');
          if (!sel) SA.fail(t("sa.ban.err_kind"));
          const reason = SA.ui.reason(root);
          await SA.api("/sys/bans", { method: "POST", body: { profile_id: pid, kind: sel.value, reason } });
        },
      });
      if (reload) SA.toast(t("sa.ban.create_done"), "ok");
    } else if (act === "lift") {
      const banId = Number(btn.dataset.ban);
      const b = (a.bans || []).find(x => x.id === banId);
      reload = await SA.dialog({
        title: t("sa.ban.lift_title"),
        body: `<p>${esc(t("sa.ban.lift_confirm", { email: a.email, kind: kindLabel(b ? b.kind : "") }))}</p>`,
        okLabel: t("sa.ban.lift_btn"), danger: true,
        onOk: () => SA.api(`/sys/bans/${banId}`, { method: "DELETE" }),
      });
      if (reload) SA.toast(t("sa.ban.lift_done"), "ok");
    } else if (act === "reset") {
      let res = null;
      const ok = await SA.dialog({
        title: t("sa.usr.reset_title"),
        body: `<p>${esc(t("sa.usr.reset_confirm", { email: a.email }))}</p>`,
        okLabel: t("sa.usr.reset_btn"),
        async onOk() { res = await SA.api(`/sys/accounts/${pid}/reset-link`, { method: "POST" }); },
      });
      if (ok && res) {
        st.links.push({ kind: "reset", name: nameOf(a) || a.email, url: SA.absUrl(res.url), expires_at: res.expires_at });
        renderLinks(el);
        SA.toast(t("sa.inv.reset_done"), "ok");
      }
      return;
    }
    if (reload) {
      try { await load(el); } catch (err) { if (err.status !== 401) SA.toast(err.message); }
    }
  }

  SA.register({
    id: "users",
    titleKey: "sa.nav.users",
    hintKey: "sa.usr.hint",
    mount(el) {
      el.addEventListener("click", (e) => { onClick(el, e); });
      el.addEventListener("input", (e) => {
        if (e.target.classList.contains("sa-u-q")) { st.q = e.target.value; renderList(el); }
      });
      el.addEventListener("change", (e) => {
        if (e.target.classList.contains("sa-u-filter")) { st.filter = e.target.value; renderList(el); }
        else if (e.target.classList.contains("sa-u-group")) { st.group = e.target.value; renderList(el); }
      });
    },
    async show(el) {
      if (!st.rows) el.innerHTML = SA.ui.loading();
      await load(el);
    },
  });
})();
