// sections/invites.js — Davetler (auth_contract §5.2; GÖREV 41 ile ana
// uygulamadan buraya TAŞINDI, admin_contract §9.1).
// Grup seç → oyuncu listesi (kayıtlı / davetli / uygun / uygun değil) → tekli
// davet (+ isteğe bağlı e-posta), toplu davet, yeni bağlantı, davet iptali,
// kayıtlı oyuncuya şifre sıfırlama bağlantısı. Üretilen bağlantılar BİR KEZ
// gösterilir (token sunucuda saklanmaz); depoya yazılmaz, kopyalanmamış
// bağlantı varken sayfadan çıkışta tarayıcı uyarır (SA.hold).
(function () {
  "use strict";
  const SA = window.SA;
  const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
  const inv = { groups: [], group: null, players: null, q: "", links: [], err: "", seq: 0, drafts: {} };
  let root = null;

  const invStatus = (p) => (p.account ? "registered" : p.invite ? "invited"
    : p.eligible ? "eligible" : "ineligible");
  const bulkCount = () => (inv.players || []).filter(p => invStatus(p) === "eligible").length;
  const groupLabel = () => {
    const g = inv.groups.find(x => x.name === inv.group);
    return g ? g.label || g.name : inv.group || "";
  };

  function invMatches(p) {
    const q = inv.q.trim().toLocaleLowerCase();
    if (!q) return true;
    return [p.display_name, p.riot_id, p.account && p.account.email, p.invite && p.invite.email]
      .some(v => v && String(v).toLocaleLowerCase().includes(q));
  }

  function invRowHtml(p) {
    const { esc, t, fmtDate } = SA;
    const st = invStatus(p);
    const pid = Number(p.player_id);
    const chip = {
      registered: ["ac-st-reg", t("sa.inv.st_registered")],
      invited: ["ac-st-inv", t("sa.inv.st_invited", { date: fmtDate(p.invite && p.invite.expires_at) })],
      eligible: ["ac-st-ok", t("sa.inv.st_eligible")],
      ineligible: ["ac-st-no", t("sa.inv.st_ineligible")],
    }[st];
    let sub = "", act = "";
    if (st === "registered") {
      sub = esc(p.account.email || "");
      act = `<button type="button" class="cp-btn" data-inv="reset" data-pid="${pid}">${esc(t("sa.inv.reset_btn"))}</button>`;
    } else if (st === "invited") {
      sub = p.invite.email ? esc(t("sa.inv.invite_email", { email: p.invite.email })) : "";
      act = `<button type="button" class="cp-btn" data-inv="reinvite" data-pid="${pid}">${esc(t("sa.inv.reinvite_btn"))}</button>` +
        `<button type="button" class="cp-btn cp-danger" data-inv="revoke" data-pid="${pid}">${esc(t("sa.inv.revoke_btn"))}</button>`;
    } else if (st === "eligible") {
      act = `<input type="email" class="cp-search ac-inv-email" data-pid="${pid}" autocomplete="off"` +
        ` maxlength="254" value="${esc(inv.drafts[pid] || "")}"` +
        ` placeholder="${esc(t("sa.inv.email_placeholder"))}" aria-label="${esc(t("sa.inv.email_aria", { name: p.display_name }))}">` +
        `<button type="button" class="cp-btn cm-primary" data-inv="invite" data-pid="${pid}">${esc(t("sa.inv.invite_btn"))}</button>`;
    } else {
      sub = `<span class="ac-reason">${esc(p.ineligible_reason || "")}</span>`;
    }
    return `<li class="ac-prow ac-prow-${st}">
        <div class="ac-prow-main">
          <span class="ac-prow-nm">${esc(p.display_name)}</span>
          ${p.riot_id ? `<span class="ac-prow-riot">${esc(p.riot_id)}</span>` : ""}
          <span class="ac-st ${chip[0]}">${esc(chip[1])}</span>
        </div>
        ${sub ? `<div class="ac-prow-sub">${sub}</div>` : ""}
        ${act ? `<div class="ac-prow-act">${act}</div>` : ""}
      </li>`;
  }

  const q = (sel) => (root ? root.querySelector(sel) : null);

  function renderList() {
    const { esc, t } = SA;
    const list = q(".sa-inv-list");
    if (!list) return;
    const bulk = q(".sa-inv-bulk");
    const count = q(".sa-inv-count");
    if (inv.err) {
      list.innerHTML = `<li class="ac-err" role="alert">${esc(inv.err)}</li>`;
      count.textContent = "";
      bulk.disabled = true;
      return;
    }
    if (!inv.players) {
      list.innerHTML = `<li class="ac-desc">${esc(t("common.loading"))}</li>`;
      count.textContent = "";
      bulk.disabled = true;
      return;
    }
    const rows = inv.players.filter(invMatches);
    const n = bulkCount();
    bulk.textContent = t("sa.inv.bulk_btn", { n });
    bulk.disabled = n === 0;
    count.textContent = t("sa.inv.count", { shown: rows.length, total: inv.players.length });
    list.innerHTML = rows.length ? rows.map(invRowHtml).join("")
      : `<li class="ac-desc">${esc(t(inv.players.length ? "sa.no_match" : "sa.inv.no_players"))}</li>`;
  }

  function renderLinks() {
    const box = q(".sa-inv-links");
    if (box) box.innerHTML = SA.ui.links(inv.links, "sa-inv");
    SA.hold("invites-links", inv.links.length > 0);
  }

  function render() {
    const { esc, t } = SA;
    const opts = inv.groups.map(g =>
      `<option value="${esc(g.name)}"${g.name === inv.group ? " selected" : ""}>` +
      `${esc(t("sa.inv.group_option", { label: g.label || g.name, reg: g.registered, n: g.players }))}</option>`).join("");
    root.innerHTML =
      `<div class="ac-inv-top">
         <label class="ac-lbl" for="sa-inv-group">${esc(t("sa.col.group"))}</label>
         <select id="sa-inv-group" class="cp-filter ac-inv-sel">${opts}</select>
       </div>
       <div class="sa-inv-links"></div>
       <div class="cp-head ac-inv-tools">
         <input class="cp-search sa-inv-q" type="search" autocomplete="off" value="${esc(inv.q)}"
                placeholder="${esc(t("sa.inv.search_placeholder"))}" aria-label="${esc(t("sa.inv.search_placeholder"))}">
         <span class="cp-count sa-inv-count" role="status"></span>
         <button type="button" class="cp-btn cm-primary sa-inv-bulk" data-inv="bulk" disabled></button>
       </div>
       <ul class="ac-plist sa-inv-list"></ul>`;
    renderLinks();
    renderList();
  }

  async function loadPlayers() {
    const seq = ++inv.seq;
    inv.players = null;
    inv.err = "";
    renderList();
    if (!inv.group) { inv.players = []; renderList(); return; }
    try {
      const rows = await SA.api(`/sys/groups/${encodeURIComponent(inv.group)}/players`);
      if (seq !== inv.seq) return;
      inv.players = Array.isArray(rows) ? rows : [];
    } catch (e) {
      if (seq !== inv.seq) return;
      inv.err = e.message;
    }
    if (SA.current() === "invites") renderList();
  }

  function addLink(l) {
    inv.links.push(Object.assign({}, l, { url: SA.absUrl(l.url) }));
    renderLinks();
  }

  // Eylem sürerken bölümdeki bütün denetimler kilitlenir.
  async function lockRun(run) {
    const all = root.querySelectorAll("button, input, select");
    all.forEach(el => { el.disabled = true; });
    try {
      await run();
    } catch (e) {
      if (e.status !== 401) SA.toast(e.message);
    } finally {
      all.forEach(el => { if (el.isConnected) el.disabled = false; });
      if (SA.current() === "invites") renderList();
    }
  }

  async function create(p, email) {
    const body = { group: inv.group, player_id: p.player_id };
    if (email) body.email = email;
    const r = await SA.api("/sys/invites", { method: "POST", body });
    addLink({
      kind: "invite", name: p.display_name, url: r.url, expires_at: r.expires_at,
      email: email || null, email_sent: !!r.email_sent,
    });
    SA.toast(SA.t("sa.inv.invite_done", { name: p.display_name }), "ok");
  }

  async function onClick(e) {
    const linkBtn = e.target.closest("[data-sa-link]");
    if (linkBtn) {
      await SA.ui.linkClick(linkBtn, inv.links, () => { inv.links = []; renderLinks(); });
      return;
    }
    const btn = e.target.closest("[data-inv]");
    if (!btn || btn.disabled) return;
    const { esc, t } = SA;
    const act = btn.dataset.inv;
    const p = (inv.players || []).find(x => x.player_id === Number(btn.dataset.pid));
    if (act === "bulk") {
      const n = bulkCount();
      if (!n) return;
      let rows = null;
      const ok = await SA.dialog({
        title: t("sa.inv.bulk_title"),
        body: `<p>${esc(t("sa.inv.bulk_confirm", { n, group: groupLabel() }))}</p>`,
        okLabel: t("sa.inv.bulk_ok"),
        async onOk() { rows = await SA.api("/sys/invites/bulk", { method: "POST", body: { group: inv.group } }); },
      });
      if (!ok) return;
      (rows || []).forEach(r => addLink({ kind: "invite", name: r.display_name, url: r.url, expires_at: r.expires_at }));
      SA.toast(t("sa.inv.bulk_done", { n: (rows || []).length }), "ok");
      await loadPlayers();
    } else if (act === "invite" && p) {
      const input = root.querySelector(`.ac-inv-email[data-pid="${Number(p.player_id)}"]`);
      const email = input ? input.value.trim() : "";
      if (email && !EMAIL_RE.test(email)) { SA.toast(t("auth.err_email"), "warn"); return; }
      await lockRun(async () => {
        await create(p, email);
        delete inv.drafts[p.player_id];
        await loadPlayers();
      });
    } else if (act === "reinvite" && p && p.invite) {
      const ok = await SA.dialog({
        title: t("sa.inv.reinvite_title"),
        body: `<p>${esc(t("sa.inv.reinvite_confirm", { name: p.display_name }))}</p>`,
        okLabel: t("sa.inv.reinvite_btn"),
        onOk: () => create(p, p.invite.email || ""),
      });
      if (ok) await loadPlayers();
    } else if (act === "revoke" && p && p.invite) {
      const ok = await SA.dialog({
        title: t("sa.inv.revoke_title"),
        body: `<p>${esc(t("sa.inv.revoke_confirm", { name: p.display_name }))}</p>`,
        okLabel: t("sa.inv.revoke_btn"), danger: true,
        onOk: () => SA.api(`/sys/invites/${Number(p.invite.id)}`, { method: "DELETE" }),
      });
      if (!ok) return;
      SA.toast(t("sa.inv.revoke_done"), "ok");
      await loadPlayers();
    } else if (act === "reset" && p && p.account) {
      let r = null;
      const ok = await SA.dialog({
        title: t("sa.usr.reset_title"),
        body: `<p>${esc(t("sa.inv.reset_confirm", { name: p.display_name }))}</p>`,
        okLabel: t("sa.inv.reset_btn"),
        async onOk() {
          r = await SA.api(`/sys/accounts/${Number(p.account.profile_id)}/reset-link`, { method: "POST" });
        },
      });
      if (!ok || !r) return;
      addLink({ kind: "reset", name: p.display_name, url: r.url, expires_at: r.expires_at });
      SA.toast(t("sa.inv.reset_done"), "ok");
    }
  }

  SA.register({
    id: "invites",
    titleKey: "sa.nav.invites",
    hintKey: "sa.inv.hint",
    mount(el) {
      root = el;
      el.addEventListener("click", (e) => { onClick(e); });
      el.addEventListener("input", (e) => {
        const x = e.target;
        if (x.classList.contains("sa-inv-q")) { inv.q = x.value; renderList(); }
        else if (x.classList.contains("ac-inv-email")) inv.drafts[Number(x.dataset.pid)] = x.value;
      });
      el.addEventListener("change", (e) => {
        if (e.target.id !== "sa-inv-group") return;
        inv.group = e.target.value;
        inv.drafts = {};
        loadPlayers();
      });
    },
    async show(el) {
      root = el;
      el.innerHTML = SA.ui.loading();
      inv.groups = await SA.groups(true);   // kayıtlı sayıları taze
      if (!inv.groups.some(g => g.name === inv.group)) inv.group = inv.groups[0] ? inv.groups[0].name : null;
      render();
      await loadPlayers();
    },
  });
})();
