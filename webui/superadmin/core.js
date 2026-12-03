// superadmin/core.js — Süper yönetici paneli ÇEKİRDEĞİ (admin_contract §9.2, GÖREV 41).
//
// Çekirdek yalnız ortak işleri taşır: oturum (giriş / yetki / çıkış), TEK api()
// sarmalayıcısı, gezinme (adres çubuğunda #<bölüm>), i18n bağlantısı, toast,
// sayfa içi onay kutusu (dialog), kopyalama ve ortak tablo/biçim yardımcıları.
// Bölümler ayrı dosyalardır (sections/*.js) ve kendilerini TEK çağrıyla kaydeder:
//
//   SA.register({ id: "ornek", titleKey: "sa.nav.ornek", hintKey: "sa.ornek.hint",
//                 mount(el, SA) { ...dinleyiciler bir kez... },
//                 show(el, SA) { ...her açılışta veri çek + çiz (Promise)... } });
//
// Yeni bölüm = yeni dosya + index.html'de tek <script> satırı; gezinmedeki sıra
// script sırasıdır. Bölümler birbirinin iç durumuna ERİŞMEZ: her biri kendi
// kapanışında (closure) durum tutar, kendi kabına (el) çizer; ortak olan yalnız
// buradaki SA nesnesidir.
//
// Kimlik ana uygulamayla AYNIDIR: HttpOnly `lb_session` çerezi (JS görmez),
// credentials: "same-origin". Bu sayfa kimlik bilgisini hiçbir depoya YAZMAZ.
// Dil tercihi i18n/core.js'in localStorage anahtarıdır → ana uygulamayla ortak.
(function () {
  "use strict";

  const CONFIG = window.APP_CONFIG;
  const $ = (sel, root) => (root || document).querySelector(sel);
  const t = (key, params) => window.I18n.t(key, params);
  // Sözlükte anahtar var mı (t() eksik anahtarda konsola uyarı yazar; bilinmeyen
  // denetim eylemi gibi beklenen eksiklerde önce bu sorulur).
  const has = (key) => {
    const d = (window.I18N_DICTS || {})[window.I18n.getLang()] || {};
    return typeof d[key] === "string" && d[key] !== "";
  };
  const uiLocale = () => (window.I18n.getLang() === "tr" ? "tr-TR" : "en-GB");

  // innerHTML'e giren HER serbest metin (ad, e-posta, Riot ID, gerekçe, detail) için.
  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ESC[c]);

  const fmtDate = (iso) => {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return d.toLocaleString(uiLocale(),
      { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
  };
  const fmtNum = (n) => (n == null ? "—" : Number(n).toLocaleString(uiLocale()));

  // ── API (TEK sarmalayıcı; ana uygulamadaki api() ile aynı kurallar) ──
  //   · çerez oturumu → credentials: "same-origin"; X-API-Key / X-Group YOK
  //     (/auth ve /sys grup istemez);
  //   · GET dışı HER istek X-Requested-With: lol-balance (auth_contract §3);
  //   · 401 → oturum düştü: giriş formuna dönülür (authFlow:true olan giriş ve
  //     /auth/me yoklaması 401'i kendisi yorumlar);
  //   · 429 / 503 → Retry-After saniyesi hata mesajına girer.
  async function api(path, { method = "GET", body, authFlow = false } = {}) {
    const headers = {};
    if (method !== "GET") headers["X-Requested-With"] = "lol-balance";
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const doFetch = CONFIG.USE_MOCK ? window.mockFetch : window.fetch.bind(window);
    let res;
    try {
      res = await doFetch(CONFIG.API_BASE + path, {
        method, headers, credentials: "same-origin",
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch {
      throw new Error(t("common.err_network"));
    }
    if (res.status === 401 && !authFlow) {
      sessionLost();
      const e = new Error(t("auth.err_session"));
      e.status = 401;
      throw e;
    }
    if (!res.ok) {
      let detail = "";
      try { detail = (await res.json()).detail; } catch { /* gövde JSON değil */ }
      if (typeof detail !== "string") detail = "";
      let msg = detail || t("common.err_http", { status: res.status });
      let retryAfter = null;
      if (res.status === 429 || res.status === 503) {
        const ra = parseInt(res.headers.get("Retry-After"), 10);
        retryAfter = Number.isFinite(ra) && ra >= 0 ? ra : null;
        if (res.status === 429) {
          msg = retryAfter != null ? t("auth.err_rate", { s: retryAfter }) : t("auth.err_rate_unknown");
        } else {
          msg = retryAfter != null ? t("sa.err_busy", { s: retryAfter }) : t("sa.err_busy_unknown");
        }
      }
      const e = new Error(msg);
      e.status = res.status;
      e.detail = detail;
      e.retryAfter = retryAfter;
      throw e;
    }
    if (res.status === 204) return null;
    const txt = await res.text();
    return txt ? JSON.parse(txt) : null;
  }

  // ── Toast (ana uygulamanın canlı bölge deseni) ──
  let toastTimer, toastFrame;
  function toast(msg, kind = "error") {
    const el = $("#toast");
    const isErr = kind === "error";
    el.setAttribute("role", isErr ? "alert" : "status");
    el.setAttribute("aria-live", isErr ? "assertive" : "polite");
    el.className = "toast " + kind;
    el.textContent = "";
    el.hidden = false;
    cancelAnimationFrame(toastFrame);
    toastFrame = requestAnimationFrame(() => { el.textContent = msg; });
    clearTimeout(toastTimer);
    toastTimer = setTimeout(hideToast, 5000);
  }
  function hideToast() {
    const el = $("#toast");
    clearTimeout(toastTimer);
    cancelAnimationFrame(toastFrame);
    el.hidden = true;
    el.textContent = "";
  }

  // ── Sayfa içi onay kutusu ──
  // Tarayıcının yerel onay/uyarı kutuları BİLEREK kullanılmaz (otomasyonla
  // doğrulamayı kilitler). dialog() → Promise<boolean>:
  //   title, body (HAZIR HTML — çağıran kaçışlar), okLabel, danger,
  //   onOk(root): async; hata fırlatırsa mesajı kutuda gösterilir, kutu açık kalır.
  // Esc / Vazgeç / karartma tıkı → false. Odak kapanınca açan öğeye döner.
  let dialogClose = null;
  function dialog({ title, body = "", okLabel, danger = false, onOk } = {}) {
    if (dialogClose) dialogClose(false);
    const back = $("#sa-dialog");
    const opener = document.activeElement;
    back.innerHTML =
      `<form class="modal sa-dialog" role="dialog" aria-modal="true" aria-labelledby="sa-dialog-title" novalidate>
         <h2 id="sa-dialog-title">${esc(title)}</h2>
         <div class="sa-dialog-body">${body}</div>
         <p class="ac-err sa-dialog-err" role="alert" hidden></p>
         <div class="sa-dialog-act">
           <button type="button" class="cp-btn" data-sa-dialog="cancel">${esc(t("sa.cancel"))}</button>
           <button type="submit" class="cp-btn ${danger ? "sa-btn-danger" : "cm-primary"}">${esc(okLabel || t("sa.ok"))}</button>
         </div>
       </form>`;
    back.hidden = false;
    const form = back.querySelector("form");
    const errBox = form.querySelector(".sa-dialog-err");
    const first = form.querySelector(".sa-dialog-body input, .sa-dialog-body select, .sa-dialog-body textarea") ||
      form.querySelector('button[type="submit"]');
    if (first) first.focus();
    return new Promise((resolve) => {
      let busy = false;
      const close = (val) => {
        back.hidden = true;
        back.innerHTML = "";
        document.removeEventListener("keydown", onKey, true);
        back.removeEventListener("mousedown", onBack);
        dialogClose = null;
        if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus();
        resolve(val);
      };
      dialogClose = close;
      const onKey = (e) => {
        if (e.key === "Escape" && !busy) { e.preventDefault(); close(false); }
      };
      const onBack = (e) => { if (e.target === back && !busy) close(false); };
      document.addEventListener("keydown", onKey, true);
      back.addEventListener("mousedown", onBack);
      form.querySelector('[data-sa-dialog="cancel"]').addEventListener("click", () => { if (!busy) close(false); });
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (busy) return;
        errBox.hidden = true;
        busy = true;
        form.querySelectorAll("button, input, select, textarea").forEach(x => { x.disabled = true; });
        try {
          if (onOk) await onOk(form);
          close(true);
        } catch (err) {
          busy = false;
          if (!form.isConnected) return;
          form.querySelectorAll("button, input, select, textarea").forEach(x => { x.disabled = false; });
          if (err && err.status === 401) { close(false); return; }
          errBox.textContent = (err && err.message) || String(err);
          errBox.hidden = false;
        }
      });
    });
  }
  // Doğrulama hatası: dialog onOk içinden fırlatılır, kutuda gösterilir.
  const fail = (msg) => { throw new Error(msg); };

  // ── Kopyalama (pano izni yoksa gizli textarea yedeği) ──
  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.className = "ac-copy-buf";
      document.body.appendChild(ta);
      ta.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch { ok = false; }
      ta.remove();
      return ok;
    }
  }
  // PUBLIC_URL yoksa backend göreli bağlantı döner ("/#davet=…"); kopyalanan
  // metin tıklanabilsin diye mutlak yapılır.
  const absUrl = (u) => { try { return new URL(u, location.origin).href; } catch { return String(u); } };

  // ── Tek seferlik bağlantılar için çıkış uyarısı ──
  // Bölüm, kopyalanmamış bağlantı tutarken hold(id, true) der; sayfadan çıkışta
  // tarayıcı uyarır. Bağlantılar depoya YAZILMAZ.
  const holds = new Set();
  const hold = (id, on) => { if (on) holds.add(id); else holds.delete(id); };
  window.addEventListener("beforeunload", (e) => {
    if (!holds.size) return;
    e.preventDefault();
    e.returnValue = "";
  });

  // ── Ortak grup listesi (ad → etiket); /sys/groups bir kez çekilir ──
  let groupsP = null;
  let groupLabels = {};
  function groups(force) {
    if (!groupsP || force) {
      groupsP = api("/sys/groups").then((list) => {
        groupLabels = {};
        (list || []).forEach(g => { groupLabels[g.name] = g.label || g.name; });
        return list || [];
      }).catch((e) => { groupsP = null; throw e; });
    }
    return groupsP;
  }
  const groupLabel = (name) => groupLabels[name] || name || "";

  // ── Ortak arayüz parçaları ──
  const ui = {
    // Durum etiketi (ana uygulamanın .ac-st rozet dili)
    chip: (text, cls = "") => `<span class="ac-st${cls ? " " + cls : ""}">${esc(text)}</span>`,
    empty: (text) => `<p class="cp-none sa-empty">${esc(text)}</p>`,
    error: (text) => `<p class="ac-err sa-load-err" role="alert">${esc(text)}</p>`,
    loading: () => `<p class="cp-none sa-empty">${esc(t("common.loading"))}</p>`,
    // Sayaç kartı (ana uygulamanın .cp-stat dili)
    stat: (label, value, href) => href
      ? `<a class="cp-stat sa-stat-link" href="${esc(href)}"><b>${esc(value)}</b>${esc(label)}</a>`
      : `<span class="cp-stat"><b>${esc(value)}</b>${esc(label)}</span>`,
    // Tablo: cols = [{key, label, cls}], rows = [{key: HAZIR HTML}] — hücre
    // içeriğini çağıran kaçışlar. Dar ekranda kap yatay kayar; her hücre
    // data-label taşır (CSS dar ekranda satırı karta çevirir).
    table: (cols, rows, opts = {}) =>
      `<div class="sa-tablewrap"><table class="sa-table${opts.cls ? " " + opts.cls : ""}">
         <thead><tr>${cols.map(c => `<th class="${esc(c.cls || "")}" scope="col">${esc(c.label)}</th>`).join("")}</tr></thead>
         <tbody>${rows.map(r => `<tr${r._attrs || ""}>${cols.map(c =>
           `<td class="${esc(c.cls || "")}" data-label="${esc(c.label)}">${r[c.key] == null ? "" : r[c.key]}</td>`).join("")}</tr>`).join("")}</tbody>
       </table></div>`,
    // Bir kez gösterilen bağlantı kutusu (Davetler ve Kullanıcılar ortak).
    // links: [{name, kind, url, expires_at, email?, email_sent?}]
    links: (links, idPrefix) => {
      if (!links.length) return "";
      const kindText = (l) => t(l.kind === "reset" ? "sa.inv.kind_reset" : "sa.inv.kind_invite");
      const mailText = (l) => !l.email ? ""
        : t(l.email_sent ? "sa.inv.mail_sent" : "sa.inv.mail_failed", { email: l.email });
      return `<section class="ac-links" aria-labelledby="${idPrefix}-links-title">
          <h2 id="${idPrefix}-links-title" class="ac-sec-title">${esc(t("sa.inv.links_title", { n: links.length }))}</h2>
          <p class="ac-warn">${esc(t("sa.inv.links_once"))}</p>
          <ul class="ac-link-list">${links.map((l, i) =>
            `<li class="ac-link-row">
               <div class="ac-link-head"><b>${esc(l.name)}</b>
                 <span class="ac-st">${esc(kindText(l))}</span>
                 <span class="ac-link-exp">${esc(t("sa.inv.link_expires", { date: fmtDate(l.expires_at) }))}</span></div>
               ${l.email ? `<div class="ac-prow-sub">${esc(mailText(l))}</div>` : ""}
               <div class="ac-link-line"><code class="ac-url">${esc(l.url)}</code>
                 <button type="button" class="cp-btn" data-sa-link="copy" data-i="${i}">${esc(t("sa.inv.copy_btn"))}</button></div>
             </li>`).join("")}</ul>
          <div class="ac-links-act">
            ${links.length > 1 ? `<button type="button" class="cp-btn cm-primary" data-sa-link="copy-all">${esc(t("sa.inv.copy_all_btn"))}</button>` : ""}
            <button type="button" class="cp-btn" data-sa-link="close">${esc(t("sa.inv.links_close_btn"))}</button>
          </div>
        </section>`;
    },
    // Bağlantı kutusunun düğmeleri. true dönerse olay işlendi; onClose
    // kutunun kapatılması onaylanınca çağrılır.
    async linkClick(btn, links, onClose) {
      const act = btn.dataset.saLink;
      if (!act) return false;
      if (act === "copy") {
        const l = links[Number(btn.dataset.i)];
        if (!l) return true;
        const ok = await copyText(l.url);
        toast(t(ok ? "sa.inv.copied" : "sa.inv.copy_failed"), ok ? "ok" : "warn");
      } else if (act === "copy-all") {
        // WhatsApp'a yapıştırmaya uygun düz metin: satır başına "Ad: bağlantı".
        const ok = await copyText(links.map(l => `${l.name}: ${l.url}`).join("\n"));
        toast(t(ok ? "sa.inv.copied_all" : "sa.inv.copy_failed"), ok ? "ok" : "warn");
      } else if (act === "close") {
        const yes = await dialog({
          title: t("sa.inv.links_close_title"),
          body: `<p>${esc(t("sa.inv.links_close_confirm"))}</p>`,
          okLabel: t("sa.inv.links_close_btn"), danger: true,
        });
        if (yes) onClose();
      }
      return true;
    },
    // Gerekçe alanı (engel / başvuru): boş olamaz, en çok 500 karakter.
    REASON_MAX: 500,
    reason(root) {
      const ta = root.querySelector("[data-sa-reason]");
      const v = ta ? ta.value.trim() : "";
      if (!v) fail(t("sa.err_reason_required"));
      if (v.length > ui.REASON_MAX) fail(t("sa.err_reason_long", { n: ui.REASON_MAX }));
      return v;
    },
  };

  // ── Bölüm kaydı ──
  const sections = [];
  const byId = Object.create(null);
  function register(def) {
    if (!def || !/^[a-z][a-z0-9-]*$/.test(def.id || "")) throw new Error("[sa] invalid section id");
    if (byId[def.id]) throw new Error("[sa] duplicate section: " + def.id);
    if (typeof def.titleKey !== "string" || typeof def.show !== "function") {
      throw new Error("[sa] section needs titleKey + show: " + def.id);
    }
    sections.push(def);
    byId[def.id] = def;
  }

  // ── Panel durumu ──
  const st = { me: null, started: false, current: null, screen: null, err: "", notice: "", seq: 0 };
  const mounted = new Set();

  function sectionFromHash() {
    const m = /^#([a-z][a-z0-9-]*)$/.exec(location.hash);
    return m && byId[m[1]] ? m[1] : (sections[0] ? sections[0].id : null);
  }
  // Gezinme adres çubuğuna yansır (#overview, #groups…); yenilemede aynı bölüm açılır.
  function go(id) {
    if (!byId[id]) return;
    if (location.hash !== "#" + id) location.hash = id;   // → hashchange → show
    else show(id);
  }
  window.addEventListener("hashchange", () => { if (st.started) show(sectionFromHash()); });

  function renderNav() {
    $("#sa-nav-list").innerHTML = sections.map(s =>
      `<a class="sb-item" href="#${esc(s.id)}" data-sa-nav="${esc(s.id)}" data-i18n="${esc(s.titleKey)}">${esc(t(s.titleKey))}</a>`).join("");
  }

  async function show(id) {
    const def = byId[id];
    if (!def) return;
    st.current = id;
    hideToast();
    navClose();
    document.querySelectorAll("[data-sa-nav]").forEach(a => {
      const on = a.dataset.saNav === id;
      a.classList.toggle("active", on);
      if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
    });
    $("#sa-title").textContent = t(def.titleKey);
    const hint = $("#sa-hint");
    hint.textContent = def.hintKey ? t(def.hintKey) : "";
    hint.hidden = !def.hintKey;
    document.title = `${t(def.titleKey)} · ${t("sa.app_title")}`;
    const host = $("#sa-sections");
    let el = host.querySelector(`[data-sa-section="${id}"]`);
    if (!el) {
      el = document.createElement("section");
      el.className = "sa-section sa-sec-" + id;
      el.dataset.saSection = id;
      host.appendChild(el);
    }
    host.querySelectorAll("[data-sa-section]").forEach(x => { x.hidden = x !== el; });
    if (!mounted.has(id)) {
      mounted.add(id);
      if (def.mount) def.mount(el, SA);
    }
    window.scrollTo({ top: 0 });
    try {
      await def.show(el, SA);
    } catch (e) {
      if (e && e.status === 401) return;
      if (st.current === id) {
        el.innerHTML = ui.error((e && e.message) || String(e));
      }
    }
  }

  // ── Mobil çekmece (ana uygulamanın sb- kabuğu; <880px) ──
  const app = () => $("#sa-app");
  function navOpen() {
    app().classList.add("sb-open");
    $("#sb-burger").setAttribute("aria-expanded", "true");
    document.body.classList.add("sb-lock");
    const a = $("#sb-nav .sb-item.active") || $("#sb-nav .sb-item");
    if (a) a.focus();
  }
  function navClose(refocus) {
    if (!app().classList.contains("sb-open")) return;
    app().classList.remove("sb-open");
    $("#sb-burger").setAttribute("aria-expanded", "false");
    document.body.classList.remove("sb-lock");
    if (refocus) $("#sb-burger").focus();
  }

  // ── Oturumsuz ekranlar: giriş · yetkisiz · yükleniyor · hata ──
  function screenHtml() {
    const s = st.screen;
    const note = st.notice ? `<p class="ac-note" role="status">${esc(st.notice)}</p>` : "";
    const errP = `<p class="ac-err" role="alert"${st.err ? "" : " hidden"}>${esc(st.err)}</p>`;
    if (s === "loading") return `<p class="ac-desc">${esc(t("common.loading"))}</p>`;
    if (s === "login") {
      return `<form id="sa-login" class="ac-form" novalidate>
          <h1 class="ac-title">${esc(t("sa.login_title"))}</h1>${note}
          <p class="ac-desc">${esc(t("sa.login_desc"))}</p>
          <label class="ac-lbl" for="sa-email">${esc(t("auth.email"))}</label>
          <input id="sa-email" class="ac-input" type="email" name="email" autocomplete="username" maxlength="254" required>
          <label class="ac-lbl" for="sa-pw">${esc(t("auth.password"))}</label>
          <input id="sa-pw" class="ac-input" type="password" name="password" autocomplete="current-password" maxlength="128" required>
          ${errP}
          <button type="submit" class="btn-primary ac-submit">${esc(t("auth.login_btn"))}</button>
          <div class="ac-links-row"><a class="ac-link" href="../">${esc(t("sa.back_to_site"))}</a></div>
        </form>`;
    }
    if (s === "forbidden") {
      return `<h1 class="ac-title">${esc(t("sa.forbidden_title"))}</h1>
        <p class="ac-desc">${esc(t("sa.forbidden_desc"))}</p>
        <a class="btn-primary ac-submit sa-btn-link" href="../">${esc(t("sa.back_to_site"))}</a>
        <div class="ac-links-row"><button type="button" class="ac-link" data-sa-act="logout">${esc(t("account.logout_btn"))}</button></div>`;
    }
    // fatal
    return `<h1 class="ac-title">${esc(t("sa.fatal_title"))}</h1>${errP}
      <button type="button" class="btn-primary ac-submit" data-sa-act="retry">${esc(t("sa.retry_btn"))}</button>`;
  }
  function showScreen(screen, opts = {}) {
    st.screen = screen;
    st.err = opts.err || "";
    st.notice = opts.notice || "";
    navClose();
    if (dialogClose) dialogClose(false);
    $("#sa-app").hidden = true;
    $("#sa-screen").hidden = false;
    $("#sa-screen-body").innerHTML = screenHtml();
    const first = $("#sa-screen-body input");
    if (first) first.focus();
  }

  function sessionLost() {
    if (!st.started) return;
    st.started = false;
    st.me = null;
    showScreen("login", { notice: t("auth.session_expired") });
  }

  function enter(me) {
    st.me = me;
    if (!me.is_sysadmin) { showScreen("forbidden"); return; }
    st.started = true;
    $("#sa-screen").hidden = true;
    $("#sa-app").hidden = false;
    $("#sa-who").textContent = me.email || "";
    groups().catch(() => { /* etiket yoksa ad gösterilir */ });
    const id = sectionFromHash();
    if (location.hash !== "#" + id) {
      try { history.replaceState(null, "", location.pathname + location.search + "#" + id); } catch { /* kısıtlı ortam */ }
    }
    show(id);
  }

  async function boot() {
    renderNav();
    showScreen("loading");
    let me = null;
    try {
      me = await api("/auth/me", { authFlow: true });
    } catch (e) {
      if (e.status !== 401) { showScreen("fatal", { err: e.message }); return; }
    }
    if (!me) { showScreen("login"); return; }
    enter(me);
  }

  async function logout() {
    try { await api("/auth/logout", { method: "POST", authFlow: true }); }
    catch { /* çerez yine silinmiş sayılır */ }
    st.started = false;
    st.me = null;
    holds.clear();
    // Bellekteki bölüm durumları önceki oturuma aittir → temiz açılış.
    location.reload();
  }

  // ── Dinleyiciler (çekirdek düğümlerine BİR KEZ) ──
  function bind() {
    $("#sa-screen-body").addEventListener("submit", async (e) => {
      if (e.target.id !== "sa-login") return;
      e.preventDefault();
      const form = e.target;
      const email = form.email.value.trim();
      const password = form.password.value;
      const errBox = form.querySelector(".ac-err");
      const btn = form.querySelector('button[type="submit"]');
      const showErr = (m) => { errBox.textContent = m; errBox.hidden = false; };
      if (!email || !password) { showErr(t("auth.err_required")); return; }
      btn.disabled = true;
      try {
        await api("/auth/login", { method: "POST", body: { email, password }, authFlow: true });
        const me = await api("/auth/me", { authFlow: true });
        enter(me);
      } catch (err) {
        showErr(err.status === 401 ? t("auth.err_login") : err.message);
        if (btn.isConnected) btn.disabled = false;
      }
    });
    $("#sa-screen-body").addEventListener("click", (e) => {
      const b = e.target.closest("[data-sa-act]");
      if (!b) return;
      if (b.dataset.saAct === "logout") logout();
      else if (b.dataset.saAct === "retry") boot();
    });
    $("#sa-logout").addEventListener("click", logout);
    $("#sa-refresh").addEventListener("click", () => { if (st.current) show(st.current); });
    const flip = () => window.I18n.setLang(window.I18n.getLang() === "tr" ? "en" : "tr");
    $("#sa-lang").addEventListener("click", flip);
    $("#sa-screen-lang").addEventListener("click", flip);
    $("#sb-burger").addEventListener("click", () =>
      (app().classList.contains("sb-open") ? navClose(true) : navOpen()));
    $("#sb-scrim").addEventListener("click", () => navClose());
    document.addEventListener("keydown", (e) => {
      if (!app().classList.contains("sb-open")) return;
      if (e.key === "Escape") navClose(true);
    });
    // Dil değişince: statik data-i18n düğümlerini core.js apply() çevirdi;
    // JS'in kurduğu içerik (ekran ya da açık bölüm) yeniden çizilir.
    window.I18n.subscribe(() => {
      if (!$("#sa-screen").hidden && st.screen) {
        $("#sa-screen-body").innerHTML = screenHtml();
      }
      if (st.started && st.current) show(st.current);
    });
  }

  const SA = {
    register, api, t, has, esc, fmtDate, fmtNum, toast, dialog, fail, copyText, absUrl,
    hold, groups, groupLabel, go, ui,
    me: () => st.me,
    current: () => st.current,
    // Ana uygulamaya geçiş (GÖREV 41): grup seçimi ana uygulamanın kendi
    // mekanizmasıdır — localStorage'daki grup ADI (app.js AC_GROUP_STORE);
    // açılışta /auth/me'ye karşı doğrulanır. Hash açılacak görünümü söyler
    // ("#yonetim" Kontrol Paneli, "#profil=<id>" sistem profili).
    MAIN_GROUP_STORE: "lolbalance.group",
    openMain(hash, group) {
      if (group) {
        try { localStorage.setItem(SA.MAIN_GROUP_STORE, group); } catch { /* depo kapalı */ }
      }
      location.href = "../" + (hash || "");
    },
  };
  window.SA = SA;

  // Bölüm dosyaları bu dosyadan SONRA yüklenir ve kendilerini kaydeder;
  // açılış belge hazır olunca (bütün script'ler koştuktan sonra) yapılır.
  document.addEventListener("DOMContentLoaded", () => { bind(); boot(); });
})();
