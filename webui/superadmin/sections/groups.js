// sections/groups.js — Ortamlar (admin_contract §7, §9.2).
// Grup başına: adminler (ata / kaldır), API anahtarı şalteri, bekleyen /
// reddedilen sayıları ve ana uygulamadaki Yönetim görünümüne geçiş. Onay
// arayüzü burada YENİDEN YAZILMAZ — ana uygulamada o grubun Yönetim görünümü açılır.
// Veri: GET /sys/overview (grup + adminler) ve GET /sys/accounts (aday listesi:
// o grubun KAYITLI üyeleri; süper yönetici her grubun örtük adminidir, aday değildir).
(function () {
  "use strict";
  const SA = window.SA;
  let data = { groups: [], accounts: [] };

  // Grubun kayıtlı üyeleri (oyuncu satırı olan hesaplar), admin olmayanlar.
  function candidates(g) {
    const admins = new Set((g.admins || []).map(a => a.profile_id));
    const out = [];
    data.accounts.forEach(a => {
      if (a.is_sysadmin || admins.has(a.profile_id)) return;
      const rows = (a.groups || []).filter(x => x.name === g.name && x.player_id != null);
      if (!rows.length) return;
      out.push({ profile_id: a.profile_id, name: rows.map(r => r.display_name).filter(Boolean).join(" / "), email: a.email });
    });
    return out.sort((x, y) => String(x.name).localeCompare(String(y.name)));
  }

  function cardHtml(g) {
    const { esc, t, ui, fmtNum } = SA;
    const admins = g.admins || [];
    const cand = candidates(g);
    const adminRows = admins.length
      ? `<ul class="ac-list">${admins.map(a => `<li class="ac-row">
            <div class="ac-row-main"><span class="ac-row-nm">${esc(a.display_name || t("sa.profile_n", { id: a.profile_id }))}</span>
              <span class="sa-sub">#${esc(a.profile_id)}</span></div>
            <button type="button" class="cp-btn cp-danger ac-row-btn" data-g="revoke" data-group="${esc(g.name)}"
                    data-pid="${esc(a.profile_id)}">${esc(t("sa.grp.revoke_btn"))}</button>
          </li>`).join("")}</ul>`
      : `<p class="ac-desc">${esc(t("sa.grp.no_admin"))}</p>`;
    const grant = cand.length
      ? `<div class="sa-inline">
           <label class="ac-sr" for="sa-cand-${esc(g.name)}">${esc(t("sa.grp.candidate_label"))}</label>
           <select id="sa-cand-${esc(g.name)}" class="cp-filter sa-grow" data-g-cand="${esc(g.name)}">
             ${cand.map(c => `<option value="${esc(c.profile_id)}">${esc(c.name || c.email)} · ${esc(c.email)}</option>`).join("")}
           </select>
           <button type="button" class="cp-btn cm-primary" data-g="grant" data-group="${esc(g.name)}">${esc(t("sa.grp.grant_btn"))}</button>
         </div>`
      : `<p class="ac-desc">${esc(t("sa.grp.no_candidate"))}</p>`;
    const keyOpen = !!g.key_ingest_open;
    return `<section class="ac-sec sa-card" aria-labelledby="sa-g-${esc(g.name)}">
        <div class="sa-card-head">
          <h2 id="sa-g-${esc(g.name)}" class="ac-sec-title">${esc(g.label || g.name)}</h2>
          <span class="sa-sub">${esc(g.name)}</span>
        </div>
        <div class="cp-stats sa-stats-sm">
          ${ui.stat(t("sa.ov.pending"), fmtNum(g.pending))}
          ${ui.stat(t("sa.ov.rejected"), fmtNum(g.rejected))}
          ${ui.stat(t("sa.ov.registered"), `${fmtNum(g.registered)}/${fmtNum(g.players)}`)}
        </div>
        <div><button type="button" class="cp-btn" data-g="manage" data-group="${esc(g.name)}">${esc(t("sa.grp.manage_btn"))}</button>
          <p class="ac-hint sa-mt">${esc(t("sa.grp.manage_note"))}</p></div>

        <h3 class="sa-h3">${esc(t("sa.grp.admins_title"))}</h3>
        ${adminRows}
        ${grant}

        <h3 class="sa-h3">${esc(t("sa.grp.key_title"))}</h3>
        <div class="sa-inline">
          ${keyOpen ? ui.chip(t("sa.key_open"), "ac-st-inv") : ui.chip(t("sa.key_closed"), "ac-st-reg")}
          <span class="ac-desc sa-grow">${esc(t(keyOpen ? "sa.grp.key_open_desc" : "sa.grp.key_closed_desc"))}</span>
          <button type="button" class="cp-btn${keyOpen ? " cp-danger" : ""}" data-g="key" data-group="${esc(g.name)}"
                  data-open="${keyOpen ? "1" : "0"}">${esc(t(keyOpen ? "sa.grp.key_close_btn" : "sa.grp.key_open_btn"))}</button>
        </div>
      </section>`;
  }

  function render(el) {
    const { t, ui } = SA;
    el.innerHTML = data.groups.length
      ? `<div class="sa-cards">${data.groups.map(cardHtml).join("")}</div>`
      : ui.empty(t("sa.ov.no_groups"));
  }

  async function load(el) {
    const [ov, accts] = await Promise.all([SA.api("/sys/overview"), SA.api("/sys/accounts")]);
    data = { groups: (ov && ov.groups) || [], accounts: Array.isArray(accts) ? accts : [] };
    if (SA.current() === "groups") render(el);
  }

  const enc = encodeURIComponent;

  SA.register({
    id: "groups",
    titleKey: "sa.nav.groups",
    hintKey: "sa.grp.hint",
    mount(el) {
      el.addEventListener("click", async (e) => {
        const btn = e.target.closest("[data-g]");
        if (!btn || btn.disabled) return;
        const { esc, t } = SA;
        const g = data.groups.find(x => x.name === btn.dataset.group);
        if (!g) return;
        const label = g.label || g.name;
        const act = btn.dataset.g;
        let done = false;
        if (act === "manage") {
          SA.openMain("#yonetim", g.name);
          return;
        }
        if (act === "grant") {
          const sel = el.querySelector(`[data-g-cand="${CSS.escape(g.name)}"]`);
          const pid = sel ? Number(sel.value) : NaN;
          if (!Number.isInteger(pid)) return;
          const opt = sel.options[sel.selectedIndex];
          done = await SA.dialog({
            title: t("sa.grp.grant_title"),
            body: `<p>${esc(t("sa.grp.grant_confirm", { name: opt ? opt.textContent : pid, group: label }))}</p>`,
            okLabel: t("sa.grp.grant_btn"),
            onOk: () => SA.api(`/sys/groups/${enc(g.name)}/admins/${pid}`, { method: "PUT" }),
          });
          if (done) SA.toast(t("sa.grp.grant_done"), "ok");
        } else if (act === "revoke") {
          const pid = Number(btn.dataset.pid);
          const a = (g.admins || []).find(x => x.profile_id === pid);
          done = await SA.dialog({
            title: t("sa.grp.revoke_title"),
            body: `<p>${esc(t("sa.grp.revoke_confirm", {
              name: (a && a.display_name) || t("sa.profile_n", { id: pid }), group: label }))}</p>`,
            okLabel: t("sa.grp.revoke_btn"), danger: true,
            onOk: () => SA.api(`/sys/groups/${enc(g.name)}/admins/${pid}`, { method: "DELETE" }),
          });
          if (done) SA.toast(t("sa.grp.revoke_done"), "ok");
        } else if (act === "key") {
          const open = btn.dataset.open === "1";
          done = await SA.dialog({
            title: t(open ? "sa.grp.key_close_title" : "sa.grp.key_open_title"),
            body: `<p>${esc(t(open ? "sa.grp.key_close_confirm" : "sa.grp.key_open_confirm", { group: label }))}</p>`,
            okLabel: t(open ? "sa.grp.key_close_btn" : "sa.grp.key_open_btn"), danger: open,
            onOk: () => SA.api(`/sys/groups/${enc(g.name)}/settings`,
              { method: "PUT", body: { key_ingest_open: !open } }),
          });
          if (done) SA.toast(t("sa.grp.key_done"), "ok");
        }
        if (done) {
          try { await load(el); } catch (err) { if (err.status !== 401) SA.toast(err.message); }
        }
      });
    },
    async show(el) {
      el.innerHTML = SA.ui.loading();
      await load(el);
    },
  });
})();
