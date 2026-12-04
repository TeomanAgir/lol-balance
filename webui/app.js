// app.js — api_contract.md'nin ince istemcisi. İş mantığı yok: rating, dengeleme,
// doğrulama tamamı backend'de; burada yalnızca seçim/gösterim var.
// Görünen HER metin i18n sözlüğünden gelir (docs/i18n_contract.md, GÖREV 6):
// statik düğümler index.html'de data-i18n taşır, dinamik metin t() üzerinden kurulur.
// Backend'in döndürdüğü `detail` metni contract gereği lokalize EDİLMEZ, aynen geçer.
(function () {
  "use strict";

  const CONFIG = window.APP_CONFIG;
  const $ = (sel) => document.querySelector(sel);
  // Kısayol: sözlük çevirisi. profileHtml içindeki "totals" değişkeni bu yüzden
  // "tot" adını taşır — t adı görünürde yalnız çeviriye aittir.
  const t = (key, params) => window.I18n.t(key, params);
  const uiLocale = () => (window.I18n.getLang() === "tr" ? "tr-TR" : "en-GB");

  const state = {
    // GÖREV 39 (auth_contract §3-4): kimlik HttpOnly `lb_session` çerezindedir,
    // JS onu GÖRMEZ ve hiçbir kimlik bilgisini depoya yazmaz. Bellekte yalnız
    // GET /auth/me yanıtı ve seçili grubun ADI (X-Group) tutulur.
    me: null,                   // GET /auth/me yanıtı (null = oturum yok / henüz sorulmadı)
    group: null,                // seçili grup adı ("main" | "g2" ...) — X-Group değeri
    myPlayerIds: new Set(),     // bu gruptaki KENDİ oyuncu id'lerim (iki Riot hesabı → iki id)
    sysProfileId: null,         // açık sistem profili (openSystemProfile; bu turda yer tutucu)
    sysProfileFrom: null,       // sistem profili hangi görünümden açıldı (null = sol panelden)
    sysProfileTab: null,        // yanan sekme için kök görünüm (sistem profilleri arası geçişte korunur)
    roster: [],                 // GET /players sonucu
    board: [],                  // GET /leaderboard sonucu (harita ekranı, GÖREV 4)
    selected: new Set(),        // dengeleme seçimi (player_id)
    profileId: null,            // açık olan oyuncu profili (GÖREV 1)
    profileFrom: "leaderboard", // profil hangi görünümden açıldı (sıralama | enler | harita | maç detayı)
    mapFrom: "highlights",      // harita hangi görünümden açıldı (enler | sıralama)
    meta: null,                 // GET /meta/tiers belgesi (GÖREV 16/34; null = henüz çekilmedi)
    metaFilter: "ALL",          // META süzgeci: "ALL" | ROLES elemanı
    faqSlug: null,              // açık olan SSS maddesinin slug'ı (SSS görevi; #faq/<slug>)
    nemesis: null,              // son GET /nemesis yanıtı (GÖREV 3)
    nemesisMode: null,          // açık nemesis modu: {source, role, players:[{player_id, display_name}]}
    matches: [],                // son GET /matches yanıtı (GÖREV 10: grafikten detaya atlarken önbellek)
    matchDetail: null,          // açık maç detayı: GET /matches listesinden gelen maç nesnesi (GÖREV 8)
    matchStat: "gold",          // maç detayında seçili stat (MD_STATS anahtarı)
    matchFrom: "matches",       // maç detayı hangi görünümden açıldı (geçmiş | profil, GÖREV 10)
    ratingHistory: null,        // GET /players/{id}/rating-history yanıtı (GÖREV 10; null = çekilemedi)
    badges: null,               // GET /players/{id}/badges yanıtı (GÖREV 11+12; null = çekilemedi)
    historyRange: "all",        // grafikteki zaman aralığı: PH_RANGES anahtarı (istemci tarafı)
    histOpen: null,             // grafikte popup'ı açık olan noktanın match_id'si
    backStack: [],              // profil ⇄ maç detayı geri zinciri (bkz. pushBack)
    matchup: null,               // Eşleşme ekranı seçimleri (GÖREV 21-FIX; ensureMatchupState kurar)
    roulette: null,             // RULET sonucu (GÖREV 23): {assignments, phase, sessionId, createdAt, detail}
  };

  // ── API istemcisi (GÖREV 39: TEK sarmalayıcı) ─────────────────
  // Bütün API çağrıları buradan geçer (auth_contract §3-4):
  //   · kimlik çerezdedir → credentials: "same-origin"; X-API-Key HİÇ gönderilmez
  //     (geçersiz anahtar oturum olsa bile 401 üretirdi);
  //   · grup uçları X-Group taşır; /auth, /sys, /profiles grup istemez;
  //   · GET dışı HER istek X-Requested-With taşır (istek sahteciliği koruması);
  //   · idari uçların yetkisi HESABIN grup admini rolündedir (GÖREV 41,
  //     admin_contract §3): ek başlık YOK, Kontrol Paneli şifresi kalktı.
  // 401 → oturum düştü: giriş ekranına dönülür. authFlow:true olan çağrılar
  // (giriş, davet, sıfırlama, /auth/me yoklaması) 401'i KENDİLERİ yorumlar.
  // 429 → hata nesnesi retryAfter (saniye) taşır, mesaj bekleme süresini söyler.
  const AC_GROUPLESS = /^\/(auth|sys|profiles)(\/|$)/;
  // group: X-Group'u bu çağrı için ezer (GÖREV 39 2. tur: vitrin düzenleyicisi
  // her grubun rozet ucunu KENDİ grubuyla çağırır; seçili grup değişmez).
  async function api(path, { method = "GET", body, authFlow = false, group } = {}) {
    const headers = {};
    const xGroup = group !== undefined ? group : state.group;
    if (!AC_GROUPLESS.test(path) && xGroup) headers["X-Group"] = xGroup;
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
      acSessionLost();
      const e = new Error(t("auth.err_session"));
      e.status = 401;
      throw e;
    }
    if (!res.ok) {
      let detail = "";
      try { detail = (await res.json()).detail; } catch { /* gövde JSON değil */ }
      // status hata nesnesinde taşınır: çağıran yer duruma göre davranabilsin
      // (ör. nemesis modunda 409 = aktif çift kalmadı → modu kapat).
      let msg = detail || t("common.err_http", { status: res.status });
      let retryAfter = null;
      if (res.status === 429) {
        const ra = parseInt(res.headers.get("Retry-After"), 10);
        retryAfter = Number.isFinite(ra) && ra >= 0 ? ra : null;
        msg = retryAfter != null ? t("auth.err_rate", { s: retryAfter }) : t("auth.err_rate_unknown");
      }
      const e = new Error(msg);
      e.status = res.status;
      e.detail = detail;
      e.retryAfter = retryAfter;
      throw e;
    }
    // 204 (ping, çıkış...) ve 201'in gövdesiz hâli (davet kabulü) — res.json()
    // boş gövdede patlardı.
    if (res.status === 204) return null;
    const txt = await res.text();
    return txt ? JSON.parse(txt) : null;
  }

  // ── Toast + yardımcılar ───────────────────────────────────────
  // GÖREV 31: toast bir canlı bölgedir — bilgi/uyarı role="status"
  // (aria-live polite), hata role="alert" (assertive). Metin, bölge GÖRÜNÜR
  // olduktan sonraki karede yazılır: gizliyken doldurulan bölgeyi bazı ekran
  // okuyucular duyurmaz. Görünüm değişince (showView) kapanır.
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

  // Birincil değer rating.score'dur (harman engine; harman-dışı version'da score = ordinal).
  const fmtRating = (x) => x.toFixed(1);
  // İkincil bilgi: W/L çekirdeği (ordinal) + kariyer performans çarpanı.
  // perf_avg null ise (harman-dışı version) gösterilmez — score zaten ordinal'dir.
  const ratingSub = (r) =>
    r.perf_avg == null
      ? ""
      : t("common.rating_sub", { wl: fmtRating(r.ordinal), perf: r.perf_avg.toFixed(2) });
  const fmtDelta = (d) => (d >= 0 ? "+" : "−") + Math.abs(d).toFixed(1);
  // Haftanın enleri delta'sı contract'ta 2 ondalıklı gelir ("+2.31") — o hassasiyet korunur.
  const fmtDelta2 = (d) => (d >= 0 ? "+" : "−") + Math.abs(d).toFixed(2);
  const fmtDate = (iso) =>
    new Date(iso).toLocaleString(uiLocale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const fmtDuration = (s) => (s == null ? "—" : t("common.minutes_short", { n: Math.round(s / 60) }));
  // innerHTML'e giren serbest metin (oyuncu adı, riot_id, şampiyon, hata detayı) için.
  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ESC[c]);
  const playerName = (id) => {
    const p = state.roster.find(x => x.id === id);
    return p ? p.display_name : "#" + id;
  };

  // ── Roller (GÖREV 0) ──────────────────────────────────────────
  // Sıra contract'taki kanonik sıradır; gösterim her yerde bu sırayı izler.
  // Ad ve kısaltmalar sözlükten gelir (common.role_* / common.role_abbr_*).
  const ROLES = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"];
  const roleName = (r) => t("common.role_" + r.toLowerCase());
  const roleAbbr = (r) => t("common.role_abbr_" + r.toLowerCase());
  // Bilinmeyen pozisyon değeri (ileri sürüm backend'i) olduğu gibi gösterilir.
  const roleLabel = (pos) =>
    pos == null ? "—" : (ROLES.includes(pos) ? roleName(pos) : pos);
  const roleOrder = (pos) => { const i = ROLES.indexOf(pos); return i === -1 ? ROLES.length : i; };

  // role_ratings kompakt şeridi (oyuncu kartı). matches === 0 olan rol soluk
  // gösterilir (default prior, gerçek veri değil).
  // NOT: profilde bu şerit KULLANILMAZ — orada resmî rol simgeli yay görünümü
  // vardır (profRoleGrid, GÖREV 24 / K2-2), o yüzden eski "long" geniş yerleşim
  // varyantı kaldırıldı.
  function roleCells(rr) {
    if (!rr) return ""; // backend eski şekli dönüyorsa şerit hiç çizilmez
    const cells = ROLES.map(r => {
      const v = rr[r];
      if (!v || typeof v.score !== "number") return "";
      const zero = !v.matches;
      const title = t("common.role_cell_title",
        { role: roleName(r), score: fmtRating(v.score), matches: v.matches });
      return `<div class="role-cell${zero ? " zero" : ""}" title="${title}">
          <span class="rc-role">${roleAbbr(r)}</span>
          <span class="rc-score">${fmtRating(v.score)}</span>
          <span class="rc-matches">${v.matches}</span>
        </div>`;
    }).join("");
    return cells ? `<div class="role-strip">${cells}</div>` : "";
  }

  // ── Rol sıralaması: ORTAK türetim (harita pop-up'ı + profil penceresi) ──
  // Yeni endpoint YOKTUR: sıralama, oyuncu listesindeki `role_ratings` alanından
  // İSTEMCİDE türetilir. Kaynak liste çağıranındır — harita ekranı state.board
  // (GET /leaderboard), profil state.roster (GET /players) verir; contract §2'ye
  // göre role_ratings İKİ uçta da aynı şekilde döner, sıralamayı zaten burada
  // biz kuruyoruz, dolayısıyla iki ekran BİREBİR aynı sırayı görür.
  //
  // Kural (api_contract §2 + CHANGE_REQUESTS 2026-08-19): o rolde ≥1 maçı
  // olanlar; rol score azalan → o roldeki maç azalan → ad alfabetik.
  // matches === 0 default prior'dır (gerçek veri değil) → sıralamaya girmez.
  function roleRanking(rows, role) {
    return rows
      .map(p => ({ p, r: (p.role_ratings || {})[role] }))
      .filter(x => x.r && typeof x.r.score === "number" && x.r.matches > 0)
      .sort((a, b) =>
        b.r.score - a.r.score ||
        b.r.matches - a.r.matches ||
        a.p.display_name.localeCompare(b.p.display_name, window.I18n.getLang()));
  }

  // Profil penceresinin satır planı (Teoman, CHANGE_REQUESTS 2026-08-19):
  //   lider → silik ayraç → oyuncunun ±RR_R komşuluğu → silik ayraç → sonuncu
  // SAF fonksiyon: n = sıralamadaki oyuncu sayısı, idx = oyuncunun 0-tabanlı
  // sırası. Dönen dizi 0-tabanlı satır indeksleri ve "gap" (ayraç) taşır.
  //
  // Kenar durumları — hepsi TEK kuralın doğal sonucudur, özel dal değil:
  //   · idx ≤ RR_R  → lo = 0: lider zaten pencerede, tepede TEKRARLANMAZ ve
  //     üst ayraç çizilmez (1., 2., 3. ve 4. sıradaki oyuncu).
  //   · lo === 1    → lider komşuluğa BİTİŞİK: satır var ama ayraç yok
  //     (ayraç "atlanan satır" demektir; atlanan yoksa çizilmez).
  //   · hi ≥ n-2    → sonuncu pencerede ya da bitişik: alt ayraç/tekrar yok.
  //   · n ≤ RR_MAX  → pencereye zaten sığıyor: liste TAM, hiç ayraç yok.
  const RR_R = 3;                // komşuluk yarıçapı (±3)
  const RR_MAX = 2 * RR_R + 3;   // en çok satır: lider + 7 komşu + sonuncu = 9
  function roleRankPlan(n, idx) {
    const out = [];
    if (n <= RR_MAX) {
      for (let i = 0; i < n; i++) out.push(i);
      return out;
    }
    const lo = Math.max(0, idx - RR_R);
    const hi = Math.min(n - 1, idx + RR_R);
    if (lo > 0) out.push(0);
    if (lo > 1) out.push("gap");
    for (let i = lo; i <= hi; i++) out.push(i);
    if (hi < n - 2) out.push("gap");
    if (hi < n - 1) out.push(n - 1);
    return out;
  }

  // ── Data Dragon varlıkları (GÖREV 14) ─────────────────────────
  // api_contract §8: eşya/şampiyon görselleri ve adları DEPLOY sırasında
  // webui/assets/ddragon/ altına indirilir; tarayıcı dışarı istek atmaz.
  // Varlıklar hiç yoksa (yerel geliştirme, indirme yarım) ya da bir id sözlükte
  // değilse KIRIK GÖRSEL gösterilmez: sessizce yer tutucu moduna düşülür.
  //
  // JSON'lar bir kez çekilir ve önbelleğe alınır: loadAssets() ikinci çağrıda
  // istek atmaz, aynı promise'i döner ve ASLA reject etmez (varlık yokluğu
  // hata değil, gösterim modudur — profil/maç detayı bu yüzden bloke olmaz).
  const DD = { loaded: false, version: null, items: null, champs: null, positions: false };
  const DD_BASE = "assets/ddragon/";
  let ddPromise = null;

  function loadAssets() {
    if (ddPromise) return ddPromise;
    // Varlık dosyaları API DEĞİLDİR: oturum başlıkları taşımaz, USE_MOCK yolundan geçmez.
    const grab = (name) =>
      window.fetch(DD_BASE + name)
        .then(r => (r.ok ? r.json() : null))
        .catch(() => null);
    // Pozisyon ikonları (GÖREV 15) sözlüklerde LİSTELENMEZ, dosya olarak durur:
    // varlıkları TEK yoklamayla anlaşılır. Beş ikon için beş istek atılmaz —
    // indirme betiği beşini aynı döngüde yazar, biri varsa hepsi vardır. Yoklanan
    // dosya ikonun kendisidir, yani istek boşa gitmez: mask onu önbellekten okur.
    const probe = (name) => window.fetch(DD_BASE + name).then(r => r.ok).catch(() => false);
    ddPromise = Promise.all([
      grab("manifest.json"), grab("items.json"), grab("champions.json"), probe("position/top.svg"),
    ])
      .then(([man, items, champs, hasPos]) => {
        DD.version = man && typeof man.version === "string" ? man.version : null;
        DD.items = items && typeof items === "object" ? items : null;
        DD.champs = champs && typeof champs === "object" ? champs : null;
        DD.positions = hasPos === true;
        DD.loaded = true;
      });
    return ddPromise;
  }

  const itemMeta = (id) => (DD.items ? DD.items[String(id)] || null : null);
  // Ad/açıklama aktif dile göre okunur (name_tr/name_en, desc_tr/desc_en);
  // alan yoksa diğer dile düşülür, o da yoksa boş döner.
  function ddText(meta, field) {
    if (!meta) return "";
    const order = window.I18n.getLang() === "tr" ? ["_tr", "_en"] : ["_en", "_tr"];
    for (const suffix of order) {
      const v = meta[field + suffix];
      if (typeof v === "string" && v) return v;
    }
    return "";
  }
  // Sözlükte olmayan/kaldırılmış eşya adı "Esya #id" olarak gösterilir.
  const itemName = (id) => ddText(itemMeta(id), "name") || t("common.item_unknown", { id });
  const itemDesc = (id) => ddText(itemMeta(id), "desc");
  // Etiketler yalnız dd varlıkları yüklüyken bilinir; varlık yoksa BOŞ dizi
  // döner → etikete dayalı her karar (eleme, totem tespiti) devre dışı kalır.
  const itemTags = (id) => {
    const meta = itemMeta(id);
    return meta && Array.isArray(meta.tags) ? meta.tags : [];
  };
  // Favori eşya seçiminde atlanan etiketler (api_contract §2 "top_items":
  // eleme backend'de DEĞİL burada yapılır, backend eşya meta verisi bilmez).
  const SKIP_TAGS = ["Trinket", "Consumable"];
  const itemSkipped = (id) => itemTags(id).some(x => SKIP_TAGS.indexOf(x) !== -1);
  // Ziynet eşyası (totem): "Trinket" etiketi. Kontrol totemi (2055) Consumable'dır,
  // Trinket DEĞİL — bilerek taşınmaz, normal eşya gibi sırasında kalır.
  const itemIsTrinket = (id) => itemTags(id).indexOf("Trinket") !== -1;
  const itemIconSrc = (id) =>
    itemMeta(id) ? DD_BASE + "item/" + encodeURIComponent(String(id)) + ".png" : null;
  const champIconSrc = (name) => {
    const c = DD.champs && name ? DD.champs[name] : null;
    return c && typeof c.icon === "string" ? DD_BASE + c.icon : null;
  };
  // Yer tutucu metni: eşyada id'nin son 2 hanesi, şampiyonda baş harf, ikisi de
  // çıkmazsa soru işareti.
  const itemPh = (id) => {
    const s = String(id);
    return /^\d+$/.test(s) ? s.slice(-2) : "?";
  };
  const champPh = (name) => (name ? String(name).slice(0, 1).toUpperCase() : "?");

  // Yer tutucu kutusu HER ZAMAN çizilir, görsel onun ÜSTÜNE biner: dosya 404
  // verirse img kaldırılır ve altındaki kutu görünür → kırık görsel imkânsız.
  // alt: görselin erişilebilir adı. VARSAYILAN BOŞTUR — build slotları ve favori
  // eşya kartı adı zaten saran öğenin aria-label'ında taşır, orada alt yazmak
  // ekran okuyucuya aynı adı iki kez okuturdu. Sarmalayıcısı olmayan yerlerde
  // (maç kartı satırındaki şampiyon portresi) ad buraya verilir.
  function ddIconHtml(src, ph, cls, alt = "") {
    // Yer tutucu metni SALT GÖRSELDİR (aria-hidden): erişilebilir adı slot'un
    // aria-label'ı ya da kartın kendi metni taşır, "58" gibi ekler okunmaz.
    return `<span class="dd-ico ${cls}">` +
      `<span class="dd-ph" aria-hidden="true">${esc(ph)}</span>` +
      // loading="lazy" KULLANILMAZ: ikonlar aynı container'dan gelen ~5KB'lık
      // dosyalar, tembel yükleme kazanç getirmiyor; buna karşılık arka plandaki
      // sekmede istek hiç başlamayabiliyor (yer tutucu takılı kalırdı).
      (src ? `<img class="dd-img" src="${esc(src)}" alt="${esc(alt)}">` : "") +
      `</span>`;
  }
  // Yükleme hatasında HEMEN yer tutucuya düşülmez: tek prosesli sunucuda ilk
  // açılışta ~80 ikon isteği aynı ana denk gelince bir kısmı GEÇİCİ olarak
  // düşebiliyor (dosyalar aslında 200 dönüyor). Bu yüzden kısa gecikmeyle AYNI
  // URL bir kez daha denenir — cache-buster parametresi YOKTUR, yoksa her
  // yeniden çizim önbelleği ıskalar. İkinci hatada img kaldırılır, altındaki
  // yer tutucu görünür (kırık görsel yine imkânsız).
  const DD_RETRY_MS = 600;

  function ddRetryImage(img) {
    if (img.dataset.ddRetried === "1") { img.remove(); return; }
    img.dataset.ddRetried = "1";
    const src = img.getAttribute("src");
    setTimeout(() => {
      // Sekme/dil değişimiyle yeniden çizildiyse düğüm artık DOM'da değildir.
      if (!img.isConnected || !src) return;
      // Aynı URL'yi yeniden istemenin güvenilir yolu: src'yi düşürüp geri koymak
      // (aynı değeri yeniden atamak bazı tarayıcılarda yeni istek doğurmuyor).
      img.removeAttribute("src");
      img.setAttribute("src", src);
    }, DD_RETRY_MS);
  }

  // innerHTML sonrası çağrılır: yüklenemeyen görselleri tek denemeden sonra kaldırır.
  function ddBindImages(root) {
    (root || document).querySelectorAll(".dd-img").forEach(img => {
      img.addEventListener("error", () => ddRetryImage(img));
      // Dinleyici bağlanmadan önce düşmüş olabilir (önbellekten gelen hata).
      if (img.complete && img.naturalWidth === 0) ddRetryImage(img);
    });
  }

  // ── Resmî rol simgesi (GÖREV 15) — ORTAK yardımcı ─────────────
  // Simge <img> DEĞİL, CSS mask'idir: tek renkli SVG kapsayıcının metin rengiyle
  // (currentColor) boyanır, yani kullanıldığı yerin paletine uyar; img olsaydı
  // dosyanın sabit altın rengi temadan bağımsız yanardı.
  // Varlık katmanının "yoksa yer tutucu" ilkesi burada da geçerli — iki katmanlı
  // emniyet, kırık/boş kutu imkânsız:
  //   1) İkonlar indirilmemişse (DD.positions false) ya da rol bilinmiyorsa
  //      pos-ico sınıfı HİÇ basılmaz, ETİKET DÜZ METİN kalır.
  //   2) Tarayıcı mask desteklemiyorsa style.css'teki @supports bloğu hiç
  //      uygulanmaz; içerideki metin görünür kaldığı için yine etiket okunur.
  // Bu yüzden metin DOM'da HER ZAMAN durur, yalnız simge çizilebilirken gizlenir.
  // text  = simge çizilemezse görünecek etiket (çağıranın kendi biçimi: maç
  //         kartında tam ad, maç detayında kısaltma, eşleşmeyen satırda "?").
  // cls   = çağıranın kendi sınıfı (maç kartı "pos-tag", maç detayı "md-role");
  //         boyut/renk oradan gelir, yardımcı yerleşime karışmaz.
  const POS_FILE = { TOP: "top", JUNGLE: "jungle", MIDDLE: "middle", BOTTOM: "bottom", UTILITY: "utility" };
  function posIconHtml(pos, text, cls) {
    const file = pos == null ? null : POS_FILE[pos];
    if (!file || !DD.positions) return `<span class="${cls}">${esc(text)}</span>`;
    // role="img" + aria-label: simge görsel olarak metnin yerine geçtiğinde ekran
    // okuyucu rolü yine TAM ADIYLA duyar (sözlükteki common.role_*), title de
    // aynı adı fare ucunda gösterir — kısaltmayla yetinilmez.
    const name = roleName(pos);
    return `<span class="${cls} pos-ico pos-ico-${file}" role="img"` +
      ` aria-label="${esc(name)}" title="${esc(name)}">` +
      `<span class="pos-ico-txt">${esc(text)}</span></span>`;
  }

  // ── Grup değişimi → TAM yeniden yükleme (GÖREV 37 kuralı, GÖREV 39) ──
  // Oyuncu/maç id'leri gruplar arasında çakışır. Bellekteki her şey (state,
  // modül önbellekleri, yoldaki yanıtlar) önceki gruba ait olabilir → ayıklamak
  // yerine TAM yeniden yükleme. Seçim localStorage'da YALNIZ grup ADI olarak
  // durur (kimlik bilgisi değildir); açılışta /auth/me'ye karşı doğrulanır.
  const AC_GROUP_STORE = "lolbalance.group";
  // hash: yenilemeden sonra açılacak hedef (ör. "#oyuncu=12" — sistem profilindeki
  // grup kartından o grubun oyuncu profiline geçiş). Yalnız id taşır, kimlik değil.
  function reloadForGroupChange(name, hash) {
    try { localStorage.setItem(AC_GROUP_STORE, name); } catch { /* depo kapalı */ }
    // Adres çubuğunda yalnız SSS (#faq/..) hash'i anlamlı ve gruptan bağımsız;
    // başka her hash önceki gruba ait bir id taşıyabilir → temizle.
    try {
      if (location.hash && !FAQ_HASH_RE.test(location.hash)) {
        history.replaceState(null, "", location.pathname + location.search);
      }
      if (hash) history.replaceState(null, "", location.pathname + location.search + hash);
    } catch { /* file:// vb. kısıtlı ortam */ }
    location.reload();
  }

  // ── Sol gezinme kabuğu (GÖREV 17, K1 "Sade Ray") ──────────────
  // Masaüstünde (≥880px) panel hep açıktır; bu blok yalnız mobil çekmeceyi
  // sürer. Açıkken: scrim tıkı ve Esc kapatır, odak çekmecede döner (basit
  // odak tuzağı), body scroll'u kilitlenir (body.sb-lock). Kapatan etkileşim
  // klavyeden geldiyse odak hamburger düğmesine iade edilir.
  const sbApp = $("#sb-app");
  const sbNav = $("#sb-nav");
  const sbBurger = $("#sb-burger");
  const sbIsOpen = () => sbApp.classList.contains("sb-open");
  function sbOpenNav() {
    sbApp.classList.add("sb-open");
    sbBurger.setAttribute("aria-expanded", "true");
    document.body.classList.add("sb-lock");
    const target = sbNav.querySelector(".sb-item.active") || sbNav.querySelector("button");
    if (target) target.focus();
  }
  function sbCloseNav(refocus = false) {
    if (!sbIsOpen()) return;
    sbApp.classList.remove("sb-open");
    sbBurger.setAttribute("aria-expanded", "false");
    document.body.classList.remove("sb-lock");
    if (refocus) sbBurger.focus();
  }
  sbBurger.addEventListener("click", () => (sbIsOpen() ? sbCloseNav(true) : sbOpenNav()));
  $("#sb-scrim").addEventListener("click", () => sbCloseNav());
  document.addEventListener("keydown", (e) => {
    if (!sbIsOpen()) return;
    if (e.key === "Escape") { sbCloseNav(true); return; }
    if (e.key !== "Tab") return;
    // Basit odak tuzağı: Tab sırası çekmecedeki düğmeler arasında döner.
    const focusables = sbNav.querySelectorAll("button:not([disabled]), a[href]:not([hidden])");
    if (!focusables.length) return;
    const first = focusables[0], last = focusables[focusables.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    else if (!sbNav.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
  });
  // Çekmece açıkken pencere masaüstü genişliğine dönerse durum sıfırlanır
  // (panel zaten sabit görünür; kilit/scrim asılı kalmasın).
  const sbMq = window.matchMedia("(min-width: 880px)");
  const sbOnMq = () => { if (sbMq.matches) sbCloseNav(); };
  if (sbMq.addEventListener) sbMq.addEventListener("change", sbOnMq);
  else sbMq.addListener(sbOnMq); // eski Safari yedeği

  // ── Sekme yönlendirme ─────────────────────────────────────────
  const loaders = {
    balance: loadBalance, leaderboard: loadLeaderboard, highlights: loadHighlights,
    map: loadMap, matches: loadMatches, profile: loadProfile,
    matchdetail: loadMatchDetail, health: loadHealth, meta: loadMeta,
    faq: loadFaq, faqdetail: loadFaqDetail, matchup: loadMatchup,
    control: loadControl,
    account: loadAccount, sysprofile: loadSysProfile,
  };
  // Sekmesi olmayan "detay" görünümleri (GÖREV 1: profil, GÖREV 4: harita) hangi sekmeyi
  // aktif tutar. İkisi de birden çok yerden açılır → geldiği görünümün sekmesi yanar,
  // zincir (harita → profil) özyinelemeyle gerçek sekmeye çözülür.
  // Maç detayı (GÖREV 8) iki yerden açılır: Geçmiş kartı ve (GÖREV 10) profil
  // grafiğindeki nokta → geldiği görünümün sekmesi yanar, profilden gelişte zincir
  // profile → profileFrom olarak çözülür.
  // META (GÖREV 16) ve Sağlık (GÖREV 13, GÖREV 20 ile kendi sekmesine taşındı)
  // burada YOKTUR → normal sekme gibi çözülür, geri düğmesi yoktur.
  //
  // Zincir artık ÇİFT YÖNLÜ olabilir (GÖREV 15: maç detayı satırındaki addan
  // profile) → profile→matchdetail→profile sonsuz özyinelemeye girerdi. Bu yüzden
  // çözüm döngüsel yürütülür: bir ad ikinci kez gelirse zincirin GERÇEK kökü
  // geri yığınının dibindeki karedir (zincire ilk girilen görünüm), o da yoksa
  // maç detayının doğal sekmesi ("matches") kullanılır.
  const DETAIL_FROM = {
    profile: () => state.profileFrom,
    map: () => state.mapFrom,
    matchdetail: () => state.matchFrom,
    faqdetail: () => "faq",   // SSS detayı TEK yerden açılır (SSS listesi) → sabit eşleme
    // Sistem profili (GÖREV 39): sol paneldeki "Sistem profilim"den açıldıysa
    // kendi sekmesidir (null → zincir burada durur), grup profilinden açıldıysa
    // geldiği görünümün sekmesi yanar.
    sysprofile: () => state.sysProfileTab,
  };
  function tabOf(name, seen) {
    seen = seen || new Set();
    while (DETAIL_FROM[name] && !seen.has(name)) {
      const next = DETAIL_FROM[name]();
      if (!next) return name;
      seen.add(name);
      name = next;
    }
    if (!DETAIL_FROM[name]) return name;
    const root = state.backStack[0];
    return root && !seen.has(root.from) ? tabOf(root.from, seen) : "matches";
  }
  let currentView = "balance";

  // Açılamayan görünüm VARSAYILANA düşer (hata/boş sayfa yok): bilinmeyen ad
  // (ör. 2026-12-04'te kaldırılan "pick" — eski yer imi/kod yolu) ve yetkisiz
  // görünüm. Sağlık yalnız grup adminine açıktır (admin_contract §9.1, Teoman
  // 2026-12-04) — Yönetim'le AYNI koşul (isGroupAdmin); normal üyede yükleyici
  // hiç koşmaz, yani GET /health/collectors çağrılmaz.
  const VIEW_FALLBACK = "balance";
  function viewAllowed(name) {
    if (!Object.prototype.hasOwnProperty.call(loaders, name)) return false;
    if (name === "health") return isGroupAdmin();
    return true;
  }

  function showView(name, forceReload = false) {
    if (!viewAllowed(name)) name = VIEW_FALLBACK;
    currentView = name;
    hideToast(); // GÖREV 31: önceki görünümün bildirimi yeni görünümde kalmaz
    // Açık kutular görünüm değişimini/yeniden çizimi atlatmamalı: profil yeniden
    // kurulduğunda pencerenin düğümü zaten silinir, durumu da burada sıfırlanır.
    closeRoleRank(false);
    mfCloseAll();   // maç geçmişi süzgeç penceresi yeni görünümde kapalı başlar
    // Görünüm-bazlı genişlik istisnası (fix-3): Kontrol Paneli 1080px kullanır —
    // maç satırı (#id + tarih + durum + iki takım + eylemler) 720px'te sarılıp
    // okunmaz hale geliyordu; diğer görünümler 720px'te kalır. (Sınıf adı
    // GÖREV 21'in kaldırılan "Seçim" ekranından miras: .pa-wide.)
    $("#main").classList.toggle("pa-wide", name === "control");
    // Grup içi profil de 720px sütundadır (Teoman 2026-12-04): eski tam genişlik
    // istisnası ("pa-full" sınıfı) kalktı — Sıralama'dan profile geçince sütun değişmez.
    syncFaqHash(name);
    const tab = tabOf(name);
    document.querySelectorAll(".view").forEach(v => { v.hidden = v.id !== "view-" + name; });
    document.querySelectorAll(".sb-item").forEach(tb => tb.classList.toggle("active", tb.dataset.view === tab));
    window.scrollTo({ top: 0 });
    // 401: giriş ekranı zaten "oturum sona erdi" notunu gösterir (GÖREV 39) — toast tekrarlamaz.
    loaders[name](forceReload).catch(e => { if (e.status !== 401) toast(e.message); });
  }
  // Sekmeye basmak zinciri TERK ETMEKTİR: birikmiş geri kareleri düşer
  // (yeni zincir sıfırdan kurulur, bayat kare geri düğmesine karışmaz).
  // Mobil çekmece seçimden sonra kapanır (masaüstünde sbCloseNav no-op).
  // "Sistem profilim" (GÖREV 39) ortak giriş noktasından geçer: hep KENDİ profilim.
  // data-view taşımayan .sb-item (GÖREV 41: süper yönetici paneli bağlantısı)
  // görünüm değil, düz sayfa bağlantısıdır → burada dinlenmez.
  document.querySelectorAll(".sb-item[data-view]").forEach(tb =>
    tb.addEventListener("click", () => {
      clearBack();
      if (tb.dataset.view === "sysprofile") openSystemProfile(state.me ? state.me.profile_id : null, true);
      else showView(tb.dataset.view);
      sbCloseNav(true);
    }));

  async function fetchRoster(force = false) {
    if (state.roster.length && !force) return state.roster;
    state.roster = await api("/players");
    return state.roster;
  }

  // ── 1) Dengeleme ──────────────────────────────────────────────
  async function loadBalance(force) {
    await fetchRoster(force);
    const grid = $("#roster");
    grid.innerHTML = "";
    // Nemesis modunda çiftin iki üyesi kartta işaretlenir (ikisi de seçilmek zorunda).
    const nemIds = new Set(state.nemesisMode ? state.nemesisMode.players.map(x => x.player_id) : []);
    for (const p of state.roster) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "player-card";
      card.classList.toggle("nem-pick", nemIds.has(p.id));
      card.classList.toggle("selected", state.selected.has(p.id));
      card.classList.toggle("ac-me", isMe(p.id));   // GÖREV 39: kendi kartım
      card.innerHTML =
        `<span class="p-name">${esc(p.display_name)}${isMe(p.id) ? acMeSr() : ""}</span>` +
        `<span class="p-meta">${fmtRating(p.rating.score)} · ${t("common.n_matches", { n: p.matches_played })}</span>` +
        roleCells(p.role_ratings);
      card.addEventListener("click", () => {
        if (state.selected.has(p.id)) state.selected.delete(p.id);
        else if (state.selected.size < 10) state.selected.add(p.id);
        else { toast(t("balance.err_max_players"), "warn"); return; }
        card.classList.toggle("selected", state.selected.has(p.id));
        updatePickCounter();
      });
      grid.appendChild(card);
    }
    updatePickCounter();
    // RULET (GÖREV 23): yerel sonuç varsa yeniden çizilir (dil değişimi vb.);
    // yoksa açık oturum sorulur — uç yoksa/düşerse bölüm sessizce boş kalır
    // (nemesis'teki desen: eğlence modu dengeleme ekranını asla bloke etmez).
    renderRoulette();
    if (!state.roulette) {
      api("/roulette/current").then(async res => {
        const s = res && res.session;
        if (!s || !Array.isArray(s.assignments) || state.roulette) return;
        // Varlık sözlükleri ÇİZİMDEN ÖNCE yüklenir: sayfa açılışında bu yol
        // dd- katmanından önce koşuyordu ve kartlar kalıcı yer tutucuya
        // düşüyordu (bölüm bir daha çizilmediği için düzelmiyordu).
        // loadAssets() önbelleklidir; ikinci çağrı bedavadır.
        await loadAssets();
        if (state.roulette) return;   // bu arada çark çevrildiyse ona dokunma
        state.roulette = {
          assignments: s.assignments, phase: "current",
          sessionId: s.session_id, createdAt: s.created_at, detail: "",
        };
        if (currentView === "balance") renderRoulette();
      }).catch(() => { /* eski backend / ağ hatası: bölüm çizilmez */ });
    }
  }

  function updatePickCounter() {
    const n = state.selected.size;
    $("#pick-counter").innerHTML = `${n}<span>${t("balance.pick_suffix")}</span>`;
    $("#btn-balance").disabled = n !== 10;
    $("#btn-roulette").disabled = n !== 10;   // RULET de tam 10 seçim ister (GÖREV 23)
    renderNemesisBadge();
  }

  // ── 1b) Nemesis modu (GÖREV 3) ────────────────────────────────
  // Mod yalnız Enler ekranındaki "Nemesis maçı kur" ile açılır; açıkken Dengele
  // düğmesi POST /balance/nemesis'e gider (çift karşı takımlara + sabit rol).
  function renderNemesisBadge() {
    const box = $("#nemesis-mode");
    const nm = state.nemesisMode;
    if (!nm) { box.hidden = true; return; }
    box.hidden = false;
    const [a, b] = nm.players;
    $("#nem-mode-pair").textContent = t("balance.nem_pair",
      { a: a.display_name, b: b.display_name, role: roleLabel(nm.role) });
    const missing = nm.players.filter(x => !state.selected.has(x.player_id));
    const hint = $("#nem-mode-hint");
    hint.textContent = missing.length
      ? t("balance.nem_missing", { names: missing.map(x => x.display_name).join(", ") })
      : t("balance.nem_locked");
    hint.classList.toggle("warn", missing.length > 0);
  }

  function startNemesisMode(n) {
    const pair = n && n.active ? n[n.active] : null;
    if (!pair) { toast(t("balance.err_no_active_pair"), "warn"); return; }
    state.nemesisMode = {
      source: n.active,
      role: pair.role,
      players: pair.players.map(x => ({ player_id: x.player_id, display_name: x.display_name })),
    };
    $("#suggestions").innerHTML = "";   // önceki (nemesissiz) öneriler artık geçersiz
    showView("balance");
  }

  function exitNemesisMode() {
    if (!state.nemesisMode) return;
    state.nemesisMode = null;
    $("#suggestions").innerHTML = "";
    renderNemesisBadge();
    if (currentView === "balance") loadBalance().catch(e => toast(e.message)); // işaretleri kaldır
  }
  $("#btn-nemesis-off").addEventListener("click", exitNemesisMode);

  $("#btn-balance").addEventListener("click", async () => {
    const btn = $("#btn-balance");
    const nm = state.nemesisMode;
    btn.disabled = true;
    btn.textContent = t("balance.calculating");
    try {
      const res = await api(nm ? "/balance/nemesis" : "/balance", {
        method: "POST",
        body: { player_ids: [...state.selected], top_n: 3 },
      });
      renderSuggestions(res.suggestions, res.nemesis);
    } catch (e) {
      // 409 = backend'de artık aktif nemesis çifti yok (veri değişmiş olabilir);
      // modda kalmanın anlamı kalmaz, kapatıp normal dengelemeye dönülür.
      if (e.status === 409 && state.nemesisMode) {
        exitNemesisMode();
        toast(e.message + " " + t("balance.nem_mode_closed"));
      } else {
        toast(e.message);
      }
    } finally {
      btn.textContent = t("balance.balance_btn");
      btn.disabled = state.selected.size !== 10;
    }
  });

  // Dengeleme yanıtı artık rol atamalı: team_100/team_200 = [{player_id, position}].
  // Eski salt-id şekli gelirse (backend güncellenmemişse) rolsüz gösterilir.
  const teamEntry = (e) =>
    (e !== null && typeof e === "object") ? e : { player_id: e, position: null };
  const teamList = (members, side, nemIds) =>
    `<ul class="team ${side}">` +
    [...members].map(teamEntry)
      .sort((a, b) => roleOrder(a.position) - roleOrder(b.position))
      .map(m => `<li${nemIds && nemIds.has(m.player_id) ? ' class="nem-row"' : ""}>` +
                `<span class="pos-tag">${esc(roleLabel(m.position))}</span>` +
                `<span class="p-who">${esc(playerName(m.player_id))}</span></li>`)
      .join("") + "</ul>";

  // nemesis: yalnız POST /balance/nemesis yanıtında gelir ({source, role, player_ids}) —
  // öneri çizimi aynıdır, çiftin satırları vurgulanır.
  function renderSuggestions(suggestions, nemesis) {
    const box = $("#suggestions");
    const nemIds = nemesis ? new Set(nemesis.player_ids) : null;
    box.innerHTML = `<h2 class='sug-title'>${t("balance.suggestions_title")}</h2>` +
      (nemesis && suggestions.length
        ? `<p class="sug-note">` + t("balance.nem_match_note", {
            pair: esc(nemesis.player_ids.map(playerName).join(" vs ")),
            role: esc(roleLabel(nemesis.role)),
            source: t(nemesis.source === "weekly" ? "balance.pair_weekly" : "balance.pair_alltime"),
          }) + `</p>`
        : "");
    suggestions.forEach((s, i) => {
      const best = i === 0;
      const bluePct = Math.round(s.p_win_team_100 * 100);
      const card = document.createElement("article");
      card.className = "sug-card" + (best ? " best" : "");
      card.innerHTML =
        (best ? `<div class="best-badge">${t("balance.best_badge")}</div>` : "") +
        `<div class="sug-teams">
           ${teamList(s.team_100, "blue", nemIds)}
           <div class="sug-mid">
             <div class="quality">${t("common.percent", { n: (s.quality * 100).toFixed(1) })}</div>
             <div class="quality-label">${t("balance.quality_label")}</div>
           </div>
           ${teamList(s.team_200, "red", nemIds)}
         </div>
         <div class="winbar" role="img" aria-label="${t("balance.winbar_aria", { pct: bluePct })}">
           <div class="winbar-blue" style="width:${bluePct}%"></div>
         </div>
         <div class="winbar-caption"><span>${t("balance.win_blue", { pct: bluePct })}</span><span>${t("balance.win_red", { pct: 100 - bluePct })}</span></div>`;
      box.appendChild(card);
    });
    box.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  // ── 1b2) RULET (GÖREV 23 — eğlence modu) ──────────────────────
  // Rastgele seçim İSTEMCİDEDİR (api_contract §4.5): takımlar 5/5, takım başına
  // 5 rol 1'er, 10 oyuncuya BİRBİRİNDEN FARKLI şampiyon, oyuncu başına 2 FARKLI
  // tamamlanmış eşya (items.json'da completed: true — oyuncular arası tekrar
  // serbest). Havuzlar vendored ddragon verisinden gelir; varlıklar yoksa
  // açıklayıcı hata gösterilir, uygulama düşmez (dd- katmanının ilkesi).
  // Backend yalnız saklar ve şeklen doğrular: POST /roulette açık oturumları
  // iptal edip yenisini açar (en fazla 1 açık oturum değişmezi backend'dedir).
  function shuffled(arr) {
    const a = [...arr];
    for (let i = a.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      const tmp = a[i]; a[i] = a[j]; a[j] = tmp;
    }
    return a;
  }

  const completedItemIds = () =>
    DD.items
      ? Object.keys(DD.items).filter(id => DD.items[id] && DD.items[id].completed === true)
      : [];

  // null döner = havuz kurulamadı (varlık yok / yetersiz) → çağıran hata gösterir.
  function drawRoulette(ids10) {
    const champPool = DD.champs ? Object.keys(DD.champs) : [];
    const itemPool = completedItemIds();
    if (champPool.length < 10 || itemPool.length < 2) return null;
    const ids = shuffled(ids10);
    const champs = shuffled(champPool).slice(0, 10);
    const roles = [shuffled(ROLES), shuffled(ROLES)];
    return ids.map((pid, i) => ({
      player_id: pid,
      team: i < 5 ? 100 : 200,
      position: roles[i < 5 ? 0 : 1][i % 5],
      champion: champs[i],
      item_ids: shuffled(itemPool).slice(0, 2).map(Number),
    }));
  }

  const rlItemHtml = (id) =>
    `<span class="rlt-item">${ddIconHtml(itemIconSrc(id), itemPh(id), "item")}` +
    `<span class="rlt-item-name">${esc(itemName(id))}</span></span>`;

  // i = kart sırası (giriş animasyonunun kademesi buradan gelir).
  function rlPlayerCard(a, i) {
    return `<li class="rlt-card" style="animation-delay:${i * 90}ms">
        <div class="rlt-top">
          <span class="rlt-champ">${ddIconHtml(champIconSrc(a.champion), champPh(a.champion), "champ")}</span>
          <div class="rlt-who">
            <span class="rlt-name">${esc(playerName(a.player_id))}</span>
            <span class="rlt-champname">${esc(a.champion)}</span>
          </div>
          ${posIconHtml(a.position, roleAbbr(a.position), "rlt-role")}
        </div>
        <div class="rlt-items">${a.item_ids.map(rlItemHtml).join("")}</div>
      </li>`;
  }

  // Durum satırı ayrı güncellenir: POST yanıtı geldiğinde kartlar yeniden
  // çizilmez (giriş animasyonu baştan oynamaz), yalnız not değişir.
  function rlStatus(r) {
    switch (r.phase) {
      case "saving": return { cls: "", text: t("roulette.saving") };
      case "saved": return { cls: "ok", text: t("roulette.saved_note", { id: r.sessionId }) };
      case "failed": return { cls: "err", text: t("roulette.failed_note", { detail: r.detail }) };
      default: return {  // "current": sayfa açılışında bulunan açık oturum
        cls: "",
        text: t("roulette.current_note", { id: r.sessionId, date: r.createdAt ? fmtDate(r.createdAt) : "—" }),
      };
    }
  }

  function updateRouletteStatus() {
    const el = $("#rlt-status");
    if (!el || !state.roulette) return;
    const st = rlStatus(state.roulette);
    el.className = "rlt-note" + (st.cls ? " " + st.cls : "");
    el.textContent = st.text;
  }

  function renderRoulette() {
    const box = $("#roulette-box");
    const r = state.roulette;
    if (!r) { box.innerHTML = ""; return; }
    const team = (tn) => {
      const list = r.assignments.filter(a => a.team === tn)
        .sort((a, b) => roleOrder(a.position) - roleOrder(b.position));
      return `<section class="rlt-team ${tn === 100 ? "blue" : "red"}">
          <h3 class="rlt-team-title">${t(tn === 100 ? "matchdetail.blue_team" : "matchdetail.red_team")}</h3>
          <ul class="rlt-list">${list.map((a, i) => rlPlayerCard(a, (tn === 200 ? 5 : 0) + i)).join("")}</ul>
        </section>`;
    };
    box.innerHTML =
      `<div class="rlt-head">
         <h2 class="sug-title rlt-title">${t("roulette.title")}</h2>
         <span id="rlt-status"></span>
       </div>
       <div class="rlt-teams">${team(100)}${team(200)}</div>
       <p class="rlt-mission">${t("roulette.mission_note")}</p>
       <button id="btn-rlt-clear" class="btn-rlt-unlink" type="button">${t("roulette.clear_btn")}</button>`;
    updateRouletteStatus();
    ddBindImages(box);
    // "Listeyi temizle" (Teoman, 2026-08-19): bağlanmamış (open+cancelled)
    // TÜM oturumları siler (api_contract §4.5); ekrandaki çekiliş de sıfırlanır
    // — görünürlük mevcut rulet bölümü mantığıyla aynıdır (state.roulette
    // truthy olduğu her an, açık oturum ekranda hiç çekiliş yapılmadan
    // yüklenmiş olsa bile).
    const clearBtn = $("#btn-rlt-clear");
    if (clearBtn) clearBtn.addEventListener("click", async () => {
      if (!confirm(t("roulette.clear_confirm"))) return;
      clearBtn.disabled = true;
      try {
        const res = await api("/roulette/clear", { method: "POST" });
        toast(t("roulette.clear_done", { n: res.deleted }), "ok");
        state.roulette = null;
        renderRoulette();
      } catch (e) {
        clearBtn.disabled = false;
        toast(e.message);
      }
    });
  }

  $("#btn-roulette").addEventListener("click", async () => {
    if (state.selected.size !== 10) return;
    await loadAssets();   // önbellekliyse anında döner; havuzlar buradan okunur
    const assignments = drawRoulette([...state.selected]);
    if (!assignments) { toast(t("roulette.err_no_assets"), "warn"); return; }
    state.roulette = { assignments, phase: "saving", sessionId: null, createdAt: null, detail: "" };
    renderRoulette();
    $("#roulette-box").scrollIntoView({ behavior: "smooth", block: "start" });
    try {
      const res = await api("/roulette", { method: "POST", body: { assignments } });
      state.roulette.phase = "saved";
      state.roulette.sessionId = res.session_id;
      state.roulette.createdAt = res.created_at;
      toast(t("roulette.saved", { id: res.session_id }), "ok");
    } catch (e) {
      // 422/ağ hatası: atama ekranda kalır, kaydedilemediği notta ve toast'ta yazar.
      state.roulette.phase = "failed";
      state.roulette.detail = e.message;
      toast(e.message);
    }
    updateRouletteStatus();
  });

  // ── 1c) Eşleşme verisi: counter belgesi + şampiyon adları ────
  // (GÖREV 21'in "Seçim" danışmanı 2026-12-04'te kaldırıldı — Teoman kararı;
  // buradaki iki yardımcı Eşleşme ekranına hizmet ettiği için kaldı.)
  //   - counters belgesi GET /meta/counters (GÖREV 34: veri backend sahipli;
  //     api() yolundan, oturum + X-Group ile; bir kez çekilir, hata TÜRÜ
  //     saklanır, asla reject etmez; bkz. metaFetchDoc). Yönetim'deki meta
  //     güncellemesi cpInvalidateCaches ile önbelleği düşürür.
  let paCountersPromise = null;

  function fetchCounters() {
    if (paCountersPromise) return paCountersPromise;
    paCountersPromise = metaFetchDoc("/meta/counters", "counters")
      .then(r => { if (r.err) paCountersPromise = null; return r; });
    return paCountersPromise;
  }

  // Otomatik tamamlama adları: DD sözlüğü ∪ tier listeleri. İkisi de yoksa boş
  // liste kalır → seçici SERBEST METİN girişi gibi davranır.
  function paNames(tiers) {
    const set = new Set();
    if (DD.champs) Object.keys(DD.champs).forEach(n => set.add(n));
    if (tiers && typeof tiers === "object") Object.keys(tiers).forEach(rk => {
      const cell = tiers[rk];
      if (!cell || typeof cell !== "object") return;
      ["S", "A", "B"].forEach(tier => {
        (Array.isArray(cell[tier]) ? cell[tier] : []).forEach(x => {
          const name = typeof x === "string" ? x
            : x && typeof x === "object" && typeof x.name === "string" ? x.name : "";
          if (name.trim()) set.add(name.trim());
        });
      });
    });
    return [...set].sort((a, b) => a.localeCompare(b, "en"));
  }

  // ── 1d) Eşleşme optimizasyonu (GÖREV 21-FIX, tasarım M1 "Sahne") ──
  // Hafif akış: rol seç → sahne daralır → rakip şampiyonu gir (opsiyonel) →
  // META ya da counter listesi. fetchMeta()/loadAssets() ortaktır,
  // fetchCounters()/paNames() hemen yukarıdadır; tier/counter ayrıştırması
  // advisor.js'in tierIndex()/counterRecords()/reverseCounterRecords() saf
  // yardımcılarıyla yapılır. Yalnız tier + winrate + counter verisi gösterilir.
  const MO_DECK_META = 8;
  const MO_DECK_COUNTER = 10;
  let moData = null; // {tiers, counters, names}

  function ensureMatchupState() {
    if (!state.matchup) state.matchup = { role: null, enemy: null };
    return state.matchup;
  }

  const moPortHtml = (champ) =>
    ddIconHtml(champ ? champIconSrc(champ) : null, champPh(champ), "champ");

  // Serbest metni bilinen ada çözer (büyük/küçük harf duyarsız); bilinmeyen ad
  // OLDUĞU GİBİ kabul edilir (sinyalsiz kalır, portresi yer tutucuya düşer).
  function moCanonName(text) {
    const q = String(text || "").trim();
    if (!q) return null;
    const ln = q.toLowerCase();
    const hit = moData && moData.names.find(n => n.toLowerCase() === ln);
    return hit || q;
  }

  // Tier + winrate sıralaması: kademe önce (S→A→B), sonra winrate azalan
  // (bilinmeyen winrate en sona düşer), son kırılım ad — dosya/girdi sırasından
  // bağımsız DETERMİNİSTİK sonuç.
  function moSortTierWr(a, b) {
    return (META_TIERS.indexOf(a.tier) - META_TIERS.indexOf(b.tier)) ||
      ((b.wr == null ? -1 : b.wr) - (a.wr == null ? -1 : a.wr)) ||
      (a.name < b.name ? -1 : 1);
  }

  // Bir koridorun TAM tier+winrate listesi (moSortTierWr sırasıyla, kesilmemiş)
  // — moMetaItems ilk 8'ini gösterir, moCounterItems dolgu için tamamını tarar.
  function moSortedTierList(tiers, roleKey) {
    const idx = window.PickAdvisor.tierIndex(tiers, roleKey);
    return [...idx.entries()]
      .map(([name, e]) => ({ name, tier: e.tier, wr: e.win_rate }))
      .sort(moSortTierWr);
  }

  function moMetaItems(tiers, roleKey) {
    return moSortedTierList(tiers, roleKey).slice(0, MO_DECK_META);
  }

  // Rakip biliniyorsa: gerçek counter kayıtları (win_rate_against yüksekten,
  // yalnız ≥%50) ÖNCE, ardından tier dolgusu ~DECK büyüklüğüne tamamlar.
  // Kayıttaki/tierdeki aynı ad iki kez düşmez (taken kümesi rakibi de kapsar).
  // Doğrudan (counterRecords) + ters yön (reverseCounterRecords) kayıtları
  // BİRLEŞTİRİLİR: aynı ad iki kaynakta da geçerse doğrudan kayıt kazanır,
  // birleşik liste win_rate_against azalana sıralanır.
  function moCounterItems(tiers, counters, roleKey, enemyName) {
    const taken = new Set([enemyName.toLowerCase()]);
    const out = [];
    if (counters) {
      const direct = window.PickAdvisor.counterRecords(counters, roleKey, enemyName)
        .filter(r => r.win_rate_against >= 0.5);
      const reverse = window.PickAdvisor.reverseCounterRecords(counters, roleKey, enemyName)
        .filter(r => r.win_rate_against >= 0.5);
      const merged = new Map(); // ad(lower) -> kayıt; doğrudan önce eklenir → kazanır
      direct.forEach(r => merged.set(r.champion.toLowerCase(), r));
      reverse.forEach(r => {
        const key = r.champion.toLowerCase();
        if (!merged.has(key)) merged.set(key, r);
      });
      [...merged.values()]
        .sort((a, b) => b.win_rate_against - a.win_rate_against)
        .forEach(r => {
          const key = r.champion.toLowerCase();
          if (taken.has(key)) return;
          taken.add(key);
          out.push({ name: r.champion, counterPct: Math.round(r.win_rate_against * 100) });
        });
    }
    // Dolgu adayları temiz/uyarı olarak ikiye ayrılır: aday şampiyon RAKİBİN
    // kendisi tarafından counter'lanıyorsa (counters[roleKey][aday] listesinde
    // rakip win_rate_against≥0.5 ile geçiyorsa) NEGATİF — sessizce düşürülmez,
    // temiz dolgu kartlarının ALTINA (kendi aralarında w artan) kırmızı uyarı
    // rozetiyle eklenir (GÖREV 21-FIX eki, CHANGE_REQUESTS "negatif kullanım").
    // NOT: uyarılı kartlar temiz kartlarla AYNI MO_DECK_COUNTER tavanı için
    // yarışmaz — gerçek veride (bkz. verify) temiz dolgu her zaman tavanı
    // doldurmaya yeter ve uyarılı kartlar hiç görünmezdi ("sessizce düşürme"
    // ihlali); bu yüzden ayrı, kendi tavanına sahip bir kuyruk olarak eklenir.
    if (tiers) {
      const clean = [];
      const warn = [];
      moSortedTierList(tiers, roleKey).forEach(c => {
        const key = c.name.toLowerCase();
        if (taken.has(key)) return;
        taken.add(key);
        const neg = counters
          ? window.PickAdvisor.counterRecords(counters, roleKey, c.name)
              .find(r => r.champion === enemyName && r.win_rate_against >= 0.5)
          : null;
        if (neg) warn.push({ ...c, warnWr: neg.win_rate_against });
        else clean.push(c);
      });
      warn.sort((a, b) => a.warnWr - b.warnWr || (a.name < b.name ? -1 : 1));
      clean.forEach(c => { if (out.length < MO_DECK_COUNTER) out.push(c); });
      warn.forEach(c => { if (out.length < MO_DECK_COUNTER * 2) out.push(c); });
    }
    return out;
  }

  // Counter kaydından gelen adayın kendi kademesi biliniyorsa gösterilir
  // (bonus bilgi); bilinmiyorsa boş rozet ("–") — kart hizası bozulmaz.
  function moTierLetter(tiers, roleKey, name) {
    if (!tiers) return null;
    const e = window.PickAdvisor.tierIndex(tiers, roleKey).get(name);
    return e ? e.tier : null;
  }

  function moItemHtml(item, roleKey) {
    const tier = item.tier || moTierLetter(moData.tiers, roleKey, item.name);
    const tierHtml = tier
      ? `<span class="mo-item-tier mo-t-${tier.toLowerCase()}">${tier}</span>`
      : `<span class="mo-item-tier mo-t-none" aria-hidden="true">–</span>`;
    let badgeHtml = "";
    if (item.counterPct != null) {
      badgeHtml = `<span class="mo-item-badge mo-data">` +
        `${t("matchup.b_counter", { name: esc(state.matchup.enemy), n: item.counterPct })}</span>`;
    } else if (item.warnWr != null) {
      badgeHtml = `<span class="mo-item-badge mo-warn">` +
        `${t("matchup.warn_counter", { enemy: esc(state.matchup.enemy), n: Math.round(item.warnWr * 100) })}</span>`;
    } else if (item.wr != null) {
      const pct = Math.round(item.wr * 100);
      badgeHtml = `<span class="mo-item-badge${pct >= 54 ? " mo-hi" : ""}">${t("matchup.b_wr", { n: pct })}</span>`;
    }
    return `<article class="mo-item${item.warnWr != null ? " mo-item-warn" : ""}">
        ${tierHtml}
        <span class="mo-item-port">${moPortHtml(item.name)}</span>
        <span class="mo-item-name">${esc(item.name)}</span>
        ${badgeHtml}
      </article>`;
  }

  function renderMoResult() {
    const titleEl = $("#mo-result-title");
    const listEl = $("#mo-list");
    const role = state.matchup.role;
    if (!role) { titleEl.textContent = ""; listEl.innerHTML = ""; return; }
    const rk = META_ROLE_KEY[role];
    const enemy = state.matchup.enemy;
    const hasData = !!(moData && (moData.tiers || moData.counters));
    titleEl.textContent = enemy
      ? t("matchup.counter_title", { role: roleName(role), enemy })
      : t("matchup.meta_title", { role: roleName(role) });
    if (!hasData) {
      listEl.innerHTML = `<p class="mo-none">${t("matchup.no_data")}</p>`;
      return;
    }
    const items = enemy
      ? moCounterItems(moData.tiers, moData.counters, rk, enemy)
      : (moData.tiers ? moMetaItems(moData.tiers, rk) : []);
    listEl.innerHTML = items.length
      ? items.map(it => moItemHtml(it, rk)).join("")
      : `<p class="mo-none">${t("matchup.no_data")}</p>`;
    ddBindImages(listEl);
  }

  function moSyncEnemyState() {
    $("#mo-enemy-state").textContent = state.matchup.enemy
      ? t("matchup.enemy_state_picked", { name: state.matchup.enemy })
      : t("matchup.enemy_state_none");
  }

  // Arama kutusu (autocomplete: yaz → aç, ok tuşları gezinir, Enter/tıklama seçer, dışarı
  // tıklama/Enter boş bırakırsa rakip TEMİZLENİR). Kutu her renderMatchupShell
  // çağrısında TAZE kurulur (innerHTML ile) — dinleyici birikmesi olmaz.
  function moSearchWrapHtml() {
    return `<div class="mo-search">
        <span class="mo-search-port">${moPortHtml(state.matchup.enemy)}</span>
        <span class="mo-search-box">
          <input type="text" id="mo-search-input" class="mo-input" autocomplete="off" spellcheck="false"
                 value="${esc(state.matchup.enemy || "")}"
                 placeholder="${esc(t("matchup.champ_placeholder"))}"
                 aria-label="${esc(t("matchup.search_aria"))}">
          <ul id="mo-search-list" class="mo-search-list" hidden></ul>
        </span>
      </div>`;
  }

  function moBindSearch() {
    $("#mo-search-wrap").innerHTML = moSearchWrapHtml();
    ddBindImages($("#mo-search-wrap"));
    const input = $("#mo-search-input");
    const list = $("#mo-search-list");
    const port = $("#mo-search-wrap .mo-search-port");
    let active = -1;

    const closeList = () => { list.hidden = true; list.innerHTML = ""; active = -1; };
    const commit = (name) => {
      const canon = moCanonName(name);
      state.matchup.enemy = canon;
      input.value = canon || "";
      port.innerHTML = moPortHtml(canon);
      ddBindImages(port);
      closeList();
      moSyncEnemyState();
      renderMoResult();
    };
    const openList = () => {
      const q = input.value.trim().toLowerCase();
      if (!q || !moData || !moData.names.length) { closeList(); return; }
      const starts = [], contains = [];
      for (const n of moData.names) {
        const ln = n.toLowerCase();
        if (ln.startsWith(q)) starts.push(n);
        else if (ln.indexOf(q) !== -1) contains.push(n);
        if (starts.length >= 8) break;
      }
      const found = starts.concat(contains).slice(0, 8);
      if (!found.length) { closeList(); return; }
      list.innerHTML = found.map(n =>
        `<li><button type="button" class="mo-opt" data-name="${esc(n)}">${moPortHtml(n)}<span>${esc(n)}</span></button></li>`).join("");
      ddBindImages(list);
      list.hidden = false;
      active = -1;
      list.querySelectorAll(".mo-opt").forEach(btn =>
        btn.addEventListener("mousedown", (e) => { e.preventDefault(); commit(btn.dataset.name); }));
    };
    input.addEventListener("input", openList);
    input.addEventListener("keydown", (e) => {
      const opts = list.querySelectorAll(".mo-opt");
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (list.hidden || !opts.length) return;
        e.preventDefault();
        active = e.key === "ArrowDown"
          ? (active + 1) % opts.length : (active - 1 + opts.length) % opts.length;
        opts.forEach((o, j) => o.classList.toggle("on", j === active));
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (!list.hidden && opts.length) commit(opts[active === -1 ? 0 : active].dataset.name);
        else commit(input.value);
      } else if (e.key === "Escape") {
        closeList();
      }
    });
    input.addEventListener("blur", () => {
      setTimeout(() => {
        if (!input.isConnected) return;
        closeList();
        if (input.value.trim() !== (state.matchup.enemy || "")) commit(input.value);
      }, 120);
    });
  }

  function moRoleButtonHtml(role) {
    const sel = state.matchup.role === role;
    return `<button type="button" class="mo-role${sel ? " sel" : ""}" data-role="${role}"
              aria-pressed="${sel}" aria-label="${esc(roleName(role))}">
        <span class="mo-role-glow" aria-hidden="true"></span>
        ${posIconHtml(role, roleAbbr(role), "mo-role-ico")}
        <span class="mo-role-label" aria-hidden="true">${esc(roleName(role))}</span>
      </button>`;
  }

  function renderMatchupRoles() {
    const box = $("#mo-roles");
    box.innerHTML = ROLES.map(moRoleButtonHtml).join("");
    box.querySelectorAll(".mo-role").forEach(btn =>
      btn.addEventListener("click", () => selectMoRole(btn.dataset.role)));
  }

  // Rol seçimi sahneyi daraltır (mo-picked) ve sonuç panelini yumuşak kaydırarak
  // görünüre getirir; çubuk yeniden KURULMAZ, yalnız durum güncellenir (odak
  // korunur — meta süzgeci deseniyle aynı fikir).
  function selectMoRole(role) {
    state.matchup.role = role;
    $("#mo-app").classList.add("mo-picked");
    $("#mo-roles").querySelectorAll(".mo-role").forEach(b => {
      const on = b.dataset.role === role;
      b.classList.toggle("sel", on);
      b.setAttribute("aria-pressed", String(on));
    });
    renderMoResult();
    const target = $("#mo-stepwrap");
    setTimeout(() => target.scrollIntoView({ behavior: "smooth", block: "start" }), 320);
  }

  function renderMatchupShell() {
    $("#mo-app").classList.toggle("mo-picked", !!state.matchup.role);
    renderMatchupRoles();
    moBindSearch();
    moSyncEnemyState();
    renderMoResult();
  }

  // Yükleyici hiç THROW ETMEZ (META deseni): veri dosyası eksikse ilgili
  // taraf sessizce atlanır, ekranın kalanı çalışır (matchup.no_data mesajı).
  async function loadMatchup() {
    ensureMatchupState();
    const box = $("#mo-list");
    if (!box.firstChild) box.innerHTML = `<p class="mo-none">${t("common.loading")}</p>`;
    await loadAssets();
    const [mRes, cRes] = await Promise.all([fetchMeta(), fetchCounters()]);
    const tiers = !mRes.err && mRes.data && mRes.data.tiers ? mRes.data.tiers : null;
    const counters = !cRes.err && cRes.data && cRes.data.counters ? cRes.data.counters : null;
    moData = { tiers, counters, names: paNames(tiers) };
    renderMatchupShell();
  }

  // ── 2) Leaderboard ────────────────────────────────────────────
  // Oyuncu adı artık profili açar (GÖREV 1). Eski satır-içi rol açılırı kaldırıldı:
  // rol şeridi profilde daha geniş biçimde zaten var, iki ayrı açılır tekrar olurdu.
  // Sira degisimi gostergesi (api_contract §5 `rank_delta`; V1 "Ince Chevron").
  // Rakam ve chevron adin SAGINDA, cercevesiz; yukselis --ok, dusus --red.
  // Gorsel kisim aria-hidden, anlami sr-only metin tasir (i18n).
  const RD_CHEVRON = {
    up: '<svg viewBox="0 0 10 10" width="9" height="9" aria-hidden="true"><path d="M1.6 6.6 L5 3.2 L8.4 6.6" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    down: '<svg viewBox="0 0 10 10" width="9" height="9" aria-hidden="true"><path d="M1.6 3.4 L5 6.8 L8.4 3.4" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  };

  const rdSpan = (cls, visual, label) =>
    `<span class="rd ${cls}"><span class="rd-vis" aria-hidden="true">${visual}</span>` +
    `<span class="sr-only">${esc(label)}</span></span>`;

  // rank_delta: pozitif = yukseldi, negatif = dustu, 0 = degismedi,
  // null = karsilastirilamaz (ilk maciyla giren ya da hic maci olmayan oyuncu).
  // null ve 0 AYNI notr gorunumu (soluk tire) paylasir — yer tutar, satir kaymaz —
  // ama ekran okuyucuda ayrilir: "degismedi" ile "hesaplanamadi" ayni sey degildir.
  function rankDeltaHtml(delta) {
    const n = typeof delta === "number" && isFinite(delta) ? delta : null;
    if (n === null) return rdSpan("rd-flat", "&mdash;", t("leaderboard.rank_delta_none"));
    if (n > 0) return rdSpan("rd-up", RD_CHEVRON.up + n, t("leaderboard.rank_up", { n }));
    if (n < 0) return rdSpan("rd-down", RD_CHEVRON.down + -n, t("leaderboard.rank_down", { n: -n }));
    return rdSpan("rd-flat", "&mdash;", t("leaderboard.rank_same"));
  }

  // Profil kalıbı: tablonun üstünde üç eş kutu (lider · senin sıran · en çok
  // yükselen). Kabuk (#board-summary + "Tüm oyuncular" başlığı + harita
  // bağlantısı) index.html'de sabittir; burada yalnız kutuların içi çizilir.
  // Veri yeni uç istemez: hepsi GET /leaderboard satırlarından türetilir.
  function lbSummary(rows) {
    const box = $("#board-summary");
    // Oyuncusu olmayan grup: kutular ve boş tablo yerine tek satır boş durum.
    $("#board-head").hidden = !rows.length;
    $("#view-leaderboard .board").hidden = !rows.length;
    if (!rows.length) { box.innerHTML = `<p class="ps-empty lb-empty">${t("leaderboard.empty")}</p>`; return; }
    const tile = (label, value, sub) =>
      `<div class="p2-tile"><span class="k2-lbl">${label}</span>` +
      `<span class="p2-tv">${value}</span><span class="p2-ts">${sub || ""}</span></div>`;
    const top = rows[0];
    const mi = rows.findIndex(x => isMe(x.id));
    const me = mi === -1 ? null : rows[mi];
    let riser = null;
    rows.forEach(x => { if (typeof x.rank_delta === "number" && x.rank_delta > 0 && (!riser || x.rank_delta > riser.rank_delta)) riser = x; });
    box.innerHTML = `<div class="p2-head p2-flat"><div class="p2-stats">` +
      tile(t("leaderboard.p2_leader"), `<span class="p2-txt p2-brass">${esc(top.display_name)}</span>`,
        `${fmtRating(top.rating.score)} ${t("common.points_word")} · ${t("common.n_matches", { n: top.matches_played })}`) +
      tile(t("leaderboard.p2_you"), me ? `#${mi + 1}<small> / ${rows.length}</small>` : "—",
        me ? (mi === 0 ? t("leaderboard.p2_top")
          : t("leaderboard.p2_gap", { v: fmtRating(top.rating.score - me.rating.score) })) : t("leaderboard.p2_not_in")) +
      tile(t("leaderboard.p2_riser"), riser ? `<span class="p2-txt">${esc(riser.display_name)}</span>` : "—",
        riser ? `<span class="k2-g">${t("leaderboard.rank_up", { n: riser.rank_delta })}</span>` : t("leaderboard.p2_no_riser")) +
      `</div></div>`;
  }

  async function loadLeaderboard() {
    const rows = await api("/leaderboard"); // backend score'a göre sıralı döner
    const body = $("#board-body");
    body.innerHTML = rows.map((p, i) => {
      const sub = ratingSub(p.rating);
      // GÖREV 31: parçalar (.rs-part) bölünmez; dar ekranda satır yalnız "·"
      // ayracından SONRA kırılır (ayraç önceki parçayla birlikte kalır).
      const parts = sub ? sub.split(" · ") : [];
      const subHtml = sub
        ? `<span class="rating-sub">` + parts.map((x, k) =>
            `<span class="rs-part">${x}${k < parts.length - 1 ? " ·" : ""}</span>`).join(" ") + `</span>`
        : "";
      return `<tr>
         <td class="rank">${i + 1}</td>
         <td class="player"><span class="pname"><button type="button" class="name-link" data-player="${p.id}">${esc(p.display_name)}</button>${rankDeltaHtml(p.rank_delta)}</span></td>
         <td class="num strong">${fmtRating(p.rating.score)}${subHtml}</td>
         <td class="num">${p.matches_played}</td>
       </tr>`;
    }).join("");

    body.querySelectorAll(".name-link").forEach(btn =>
      btn.addEventListener("click", () => openProfile(Number(btn.dataset.player))));
    lbSummary(rows);
    // GÖREV 39: kendi satırım. Satır şablonu (4 hücre, ad + sıra göstergesi
    // aynı kabukta) değişmesin diye işaret çizimden SONRA eklenir.
    body.querySelectorAll(".name-link[data-player]").forEach(btn => {
      if (!isMe(Number(btn.dataset.player))) return;
      btn.closest("tr").classList.add("ac-me");
      btn.insertAdjacentHTML("beforeend", acMeSr());   // düğmenin erişilebilir adına girer
    });
  }

  // ── 2a) Detaylar arası geri zinciri (GÖREV 15) ────────────────
  // Profil grafiğindeki nokta maç detayını, maç detayı satırındaki ad da profili
  // açar. İki yön AYNI iki görünümü kullandığı için tek bir "nereden geldim"
  // alanı (profileFrom/matchFrom) zincirde döngüye giriyordu: profil A → maç →
  // profil B → geri → maç → geri → profil B → geri → maç ... (A'ya hiç dönülmez).
  //
  // Çözüm: detaydan detaya geçerken TERK EDİLEN görünümün TAM bağlamı (hangi
  // oyuncu / hangi maç + o görünümün kendi geri hedefi) bir yığına konur; geri
  // düğmesi kareyi yığından ÇEKER. Kare tüketildiği için döngü kapanmaz ve
  // zincir derinlikten bağımsız tutarlıdır (profil A → maç → profil B → geri →
  // maç → geri → profil A → geri → Sıralama). Sekmeye basmak zinciri terk eder.
  //
  // Yığın "tarayıcı geçmişi" DEĞİLDİR: yalnız profil ⇄ maç detayı geçişlerinde
  // kare birikir. Profilden profile (sinerji linki) eski davranışını korur —
  // çıkış noktası ilk giriş yeridir, o yüzden orada kare konmaz.
  const BACK_MAX = 20;   // makul zincir sınırı; taşarsa en eski kare düşer
  const clearBack = () => { state.backStack.length = 0; };
  function pushBack(frame) {
    state.backStack.push(frame);
    if (state.backStack.length > BACK_MAX) state.backStack.shift();
  }
  const profileFrame = () => ({
    view: "profile", from: state.profileFrom,
    playerId: state.profileId, range: state.historyRange,
  });
  // GÖREV 39 2. tur: sistem profili de zincire girer (profilden profile ağ).
  const sysFrame = () => ({
    view: "sysprofile", from: state.sysProfileFrom, tab: state.sysProfileTab,
    profileId: state.sysProfileId,
  });
  const matchFrame = () => ({
    view: "matchdetail", from: state.matchFrom,
    match: state.matchDetail, stat: state.matchStat,
  });

  function restoreFrame(f) {
    if (f.view === "sysprofile") {
      state.sysProfileId = f.profileId;
      state.sysProfileFrom = f.from;
      state.sysProfileTab = f.tab;
    } else if (f.view === "profile") {
      state.profileId = f.playerId;
      state.profileFrom = f.from;
      state.historyRange = f.range;
      // Önbellekler başka oyuncuya ait olabilir: profil zaten her açılışta taze çeker.
      state.ratingHistory = null;
      state.badges = null;
    } else {
      state.matchDetail = f.match;
      state.matchStat = f.stat;
      state.matchFrom = f.from;
    }
    showView(f.view);
  }

  // Geri: yığının tepesi beklenen görünümse ona KENDİ bağlamıyla dönülür.
  // Kare yoksa (zincir sekme değişimiyle kopmuş ya da BACK_MAX'ı taşmış) zincir
  // temizlenip güvenli sekmeye düşülür — asla döngüye girilmez.
  function goBack(expect, fallback) {
    const top = state.backStack[state.backStack.length - 1];
    if (top && top.view === expect) { restoreFrame(state.backStack.pop()); return; }
    clearBack();
    showView(fallback);
  }

  // ── 2b) Oyuncu profili (GÖREV 1) ──────────────────────────────
  // Alt sekmelerin dışında bir "detay" görünümü: sıralamadan açılır, geri döner.
  // Geri düğmesi metinleri sözlükten gelir; dil değişince abone yeniden yazar.
  // "matches" (arayüz turu 2026-12-04): Geçmiş kartında açılan detaydaki ad doğrudan profile gider.
  const BACK_VIEWS = ["leaderboard", "highlights", "map", "matches", "matchdetail", "sysprofile"];
  const backLabel = (from) =>
    t("common.back_" + (BACK_VIEWS.includes(from) ? from : "leaderboard"));

  // from: profilin hangi görünümden açıldığı (varsayılan: açık görünüm).
  // Yalnız maç detayı satırındaki ad (GÖREV 15) bunu açıkça verir.
  function openProfile(id, from) {
    // Yeni oyuncu → tarihçe grafiği baştan başlar (aralık seçimi taşınmaz),
    // rozet vitrini de önceki oyuncunun verisiyle bir an görünmesin diye sıfırlanır.
    if (id !== state.profileId) {
      state.historyRange = "all";
      state.ratingHistory = null;
      state.badges = null;
      p2BadgesOpen = false;
    }
    state.profileId = id;
    const src = from || currentView;
    // Maç detayından geliniyorsa detayın kendi bağlamı saklanır (geri o maça döner).
    if (src === "matchdetail") pushBack(matchFrame());
    // Sistem profilinden (grup kartı) geliniyorsa o profilin bağlamı saklanır.
    else if (src === "sysprofile") pushBack(sysFrame());
    // Profilden profile geçilebilir (sinerji linkleri) — çıkış noktası ilk giriş yeridir.
    else if (src !== "profile") clearBack();
    if (src !== "profile") state.profileFrom = src;
    showView("profile");
  }
  $("#btn-profile-back").addEventListener("click", () => {
    if (state.profileFrom === "matchdetail") { goBack("matchdetail", "matches"); return; }
    if (state.profileFrom === "sysprofile") { goBack("sysprofile", "balance"); return; }
    clearBack();
    showView(state.profileFrom);
  });

  const num1 = (x) => (typeof x === "number" ? x.toFixed(1) : "—");
  const num2 = (x) => (typeof x === "number" ? x.toFixed(2) : "—");
  // winrate contract'ta 0..1 oran ve null olabilir. Yüzde biçimi dile göre değişir
  // (tr "%50", en "50%") — common.percent anahtarı taşır.
  const pctText = (x) => (typeof x === "number" ? t("common.percent", { n: Math.round(x * 100) }) : "—");

  // ── Favori eşya kartı (GÖREV 14) ──────────────────────────────
  // Veri: GET /players/{id}/stats → top_items (sayım azalan, en fazla 10 kayıt).
  // Contract §2: "favori eşya" SEÇİMİ web UI'dadır — totem/tüketilebilir etiketli
  // kayıtlar atlanır, kalan İLK kayıt favoridir. Uygun kayıt yoksa kart çizilmez.
  // Varlıklar yoksa tags bilinemez → eleme yapılamaz, ilk kayıt olduğu gibi alınır
  // (ad "Esya #id", ikon yer tutucu; kartı gizlemek veriyi büsbütün saklardı).
  function favItem(list) {
    if (!Array.isArray(list)) return null;
    const rows = list.filter(x => x && Number.isFinite(Number(x.item_id)));
    const usable = DD.items ? rows.filter(x => !itemSkipped(x.item_id)) : rows;
    return usable.length ? usable[0] : null;
  }

  // ── Rol yayları (konsept: .gauges / .gg) ──────────────────────
  // Yerleşim, ölçü ve %46'lık simge oranı konseptten birebir. İki fark:
  //   · Simge konseptin çizimi DEĞİL, PROJENİN RESMÎ rol ikonudur (ortak
  //     posIconHtml → assets/ddragon/position/*.svg; Geçmiş kartı ve maç
  //     detayıyla aynı varlık ve sınıf, yeni varlık eklenmedi). İkon
  //     çizilemezse etiket düz metin kalır.
  //   · Yayın DOLGU ORANI oyuncunun KENDİ rolleri arasındadır: score mu_eff−3σ
  //     olduğu için mutlak bir tavan yoktur; kendi en iyi rolü %100 sayılır
  //     (kartın altındaki not bunu yazar).
  // 270°'lik yay: r=26 → çevrenin %75'i = 122.5 birim; boşluk aşağıda kalsın
  // diye grup 135° döndürülür. Hiç oynanmamış rol SOLUK ve yaysızdır.
  function k2Gauges(rr) {
    if (!rr) return "";
    const rows = ROLES.map(r => ({ r, v: rr[r] }))
      .filter(x => x.v && typeof x.v.score === "number");
    if (!rows.length) return "";
    const top = rows.reduce((m, x) => (x.v.matches && x.v.score > m ? x.v.score : m), 0);
    const R = 26, ARC = 2 * Math.PI * R * 0.75;
    const cells = rows.map(({ r, v }) => {
      const off = !v.matches;
      const f = off || !(top > 0) ? 0 : Math.max(0, Math.min(1, v.score / top));
      const dial =
        `<svg class="k2-gg-svg" viewBox="0 0 64 64" aria-hidden="true" focusable="false">
            <g transform="rotate(135 32 32)">
              <circle class="k2-g-bg" cx="32" cy="32" r="${R}" stroke-dasharray="${ARC.toFixed(1)} 999"/>
              <circle class="k2-g-fg" cx="32" cy="32" r="${R}" stroke-dasharray="${(ARC * f).toFixed(1)} 999"/>
            </g>
          </svg>
          <span class="k2-gg-ic">${posIconHtml(r, roleAbbr(r), "k2-ri")}</span>`;
      // SİMGE TIKLANIR (2026-08-19): o roldeki sıralama penceresini açar.
      // Oynanmamış rolde (matches === 0) sıralama YOKTUR → düğme hiç kurulmaz,
      // kutu düz bir div kalır: aria-disabled + imleç bunu belli eder (devre dışı
      // bir <button> odak sırasında sessiz bir tuzak olurdu).
      const wrap = off
        ? `<div class="k2-gg-w" aria-disabled="true" title="${esc(t("profile.role_rank_none"))}">${dial}</div>`
        : `<button type="button" class="k2-gg-w k2-gg-btn" data-role="${r}"
             aria-haspopup="dialog" aria-expanded="false"
             aria-label="${esc(t("profile.role_rank_open", { role: roleName(r) }))}">${dial}</button>`;
      return `<div class="k2-gg${off ? " k2-off" : ""}">${wrap}
        <span class="k2-gg-v">${off ? "—" : fmtRating(v.score)}</span>
        <span class="k2-gg-n">${off ? t("profile.role_unplayed") : t("common.n_matches", { n: v.matches })}</span>
      </div>`;
    }).join("");
    return `<div class="k2-gauges">${cells}</div>` +
      `<p class="k2-role-foot">${t("profile.role_ratings_hint")}</p>`;
  }

  // ── Rol sıralaması penceresi (Teoman, 2026-08-19) ──────────────
  // Rol simgesine basınca SAYFA DEĞİŞMEZ: tıklanan simgenin altından küçük bir
  // pencere açılır ve oyuncunun O ROLDEKİ yerini gösterir (plan: roleRankPlan).
  //
  // Veri: YENİ UÇ YOK. state.roster (GET /players) zaten profil için çekilmiştir
  // ve contract §2 gereği role_ratings'i taşır → ek istek atılmaz, harita
  // ekranıyla ORTAK roleRanking() kullanılır (sıra birebir aynı).
  //
  // Etkileşim deseni rozet baloncuğundan (openBadgeTip) DEVRALINDI: kenar
  // taşması ölçülüp içeri çekilir, Esc / dışına tıklama / tekrar tıklama kapatır,
  // aynı anda tek kutu açık kalır. Tek fark: bu kutu TIKLANABİLİR (satırdaki ad
  // o oyuncunun profiline gider), yani pointer-events kapalı DEĞİLDİR.
  let roleRankOpen = null;   // penceresi açık olan rol düğmesi (yoksa null)

  function roleRankHtml(role, list, idx) {
    const rows = roleRankPlan(list.length, idx).map(x => {
      if (x === "gap") return `<li class="rrp-gap" aria-hidden="true"></li>`;
      const { p } = list[x];
      const me = x === idx;
      // Kendi satırı bağlantı DEĞİLDİR (zaten o profildeyiz); diğer adlar o
      // oyuncunun profiline gider.
      const name = me
        ? `<span class="rrp-name rrp-name-me">${esc(p.display_name)}${acMeSr()}</span>`
        : `<button type="button" class="rrp-name" data-player="${p.id}">${esc(p.display_name)}</button>`;
      return `<li class="rrp-row${me ? " rrp-me" : ""}"${me ? ' aria-current="true"' : ""}>
          <span class="rrp-rank">${x + 1}</span>${name}
        </li>`;
    }).join("");
    return `<div class="rrp" role="dialog" aria-label="${esc(t("map.role_ranking_title", { role: roleName(role) }))}">
        <div class="rrp-hd">${t("map.role_ranking_title", { role: roleName(role) })}</div>
        <ul class="rrp-list">${rows}</ul>
      </div>`;
  }

  function openRoleRank(btn) {
    const role = btn.dataset.role;
    const list = roleRanking(state.roster, role);
    let idx = -1;
    for (let i = 0; i < list.length; i++) if (list[i].p.id === state.profileId) idx = i;
    // O rolde hiç oynayan yoksa (ya da oyuncu listede değilse) pencere AÇILMAZ.
    if (!list.length || idx === -1) return;
    closeRoleRank(false);
    closeBadgeTip();    // aynı anda tek kutu: rozet baloncuğu açıksa kapanır
    closeHistPopup(false);
    closeBuildTip();
    const cell = btn.closest(".k2-gg");
    if (!cell) return;
    cell.insertAdjacentHTML("beforeend", roleRankHtml(role, list, idx));
    btn.setAttribute("aria-expanded", "true");
    roleRankOpen = btn;
    // Satırdaki ad → o oyuncunun profili. openProfile profilden çağrıldığında
    // geri yığınını ve "nereden gelindi" bilgisini KORUR (bkz. openProfile),
    // yani sinerji bağlantılarıyla aynı geçiş; geri düğmesi bozulmaz.
    const box = cell.querySelector(".rrp");
    box.querySelectorAll(".rrp-name[data-player]").forEach(a =>
      a.addEventListener("click", () => {
        const id = Number(a.dataset.player);
        closeRoleRank(false);
        openProfile(id);
      }));
    // Kenar taşması: kutu simgeden geniştir, ızgaranın kenarındaki rolde kartın
    // dışına taşabilir → ölçülüp içeri çekilir (rozet baloncuğundaki desen).
    // Referans kutu kartın kendisidir; kart her zaman ekranın içinde olduğu için
    // bu, 390px'de de yatay taşmayı imkânsız kılar.
    const ref = cell.closest(".k2-card") || cell.closest(".k2-gauges");
    if (!ref) return;
    const br = box.getBoundingClientRect();
    const rr = ref.getBoundingClientRect();
    const shift = br.left < rr.left ? rr.left - br.left
      : br.right > rr.right ? rr.right - br.right : 0;
    if (shift) box.style.marginLeft = Math.round(shift) + "px";
  }

  function closeRoleRank(restoreFocus = true) {
    if (!roleRankOpen) return;
    document.querySelectorAll(".rrp").forEach(x => x.remove());
    const btn = roleRankOpen;
    roleRankOpen = null;
    btn.setAttribute("aria-expanded", "false");
    if (restoreFocus && document.contains(btn)) btn.focus();
  }

  // innerHTML sonrası çağrılır (profil her çizimde yeniden kurulur).
  function bindRoleRankButtons(root) {
    root.querySelectorAll(".k2-gg-btn").forEach(btn => {
      // Tıklama TEKRARDA kapatır (Teoman: "tekrar tıklama kapatır").
      btn.addEventListener("click", () => {
        if (roleRankOpen === btn) closeRoleRank();
        else openRoleRank(btn);
      });
      // Klavye odağı da açar. FARE odağı açmaz: fare tıklamasında focus + click
      // ard arda gelir, ikisi de açsaydı toggle hemen kapatırdı (rozet
      // baloncuğundaki tuzağın aynısı) — ayrımı :focus-visible yapar.
      btn.addEventListener("focus", () => {
        if (roleRankOpen === btn) return;
        let kb = false;
        try { kb = btn.matches(":focus-visible"); } catch { kb = false; }
        if (kb) openRoleRank(btn);
      });
    });
  }

  // DIŞINA TIKLAMA kapatır. Düğmenin kendi dinleyicisi önce koştuğu için
  // (olay ondan buraya kabarır) burada düğme ve kutu içi tıklamalar es geçilir.
  document.addEventListener("click", (e) => {
    if (!roleRankOpen) return;
    if (e.target.closest && e.target.closest(".rrp, .k2-gg-btn")) return;
    closeRoleRank(false);
  });

  // s = GET /players/{id}/stats yanıtı. kda / favoriler null, synergy boş,
  // winrate null olabilir — hepsi "—" ya da kısa notla gösterilir.
  //
  // YERLEŞİM (profil kalıbı, Teoman 2026-12-04; eski K2-2 "Kaidenin İki Yanı"
  // sahnesinin yerini aldı):
  //   .p2-head > .p2-top(.p2-id: ad + sistem profili düğmesi, puan + sıra | .p2-show: vitrin)
  //            + .p2-stats (3'lü eş kutular)
  //   .k2-body > rating tarihçesi → rol ratingleri → sinerji → rozet kuyruğu → maç geçmişi
  //   (her bölüm aynı .k2-sec-hd başlık kalıbıyla; "Rating ve roller" çatı başlığı yok)
  // K2-2 konseptinde OLUP bilinçli olarak ALINMAYANLAR (Teoman'ın düzeltmeleri):
  //   · puanın altındaki `openskill-pl-blend25-v1 · mu_eff − 3σ` satırı (.cap-eng)
  //   · vitrindeki "EN NADİR 1/2/3" sıra etiketleri (.pl-rank)
  //   · vitrindeki nadirlik yüzdesi ve çubuğu (.pl-meta / .rar-cells) — nadirlik
  //     yalnız bilgi baloncuğunda
  //   · konseptin kendi rol simgesi çizimleri (yerine ortak posIconHtml)
  function profileHtml(s) {
    const p = s.player || {};
    const rp = state.roster.find(x => x.id === p.id); // rol yayları + puan roster'dan
    const tot = s.totals || {};
    const played = tot.matches || 0;
    const k = s.kda, fc = s.favorite_champion, fr = s.favorite_role;
    const syn = s.synergy || [];
    const fi = favItem(s.top_items);

    // ── Profil kalıbı (Teoman 2026-12-04): kompakt başlık + eş kutulu gösterge şeridi ──
    // Kutular 3'lü satırlara dizilir; favori eşya yoksa (5 kutu) son hücre dolgu kutusudur.
    // Sıra yeni uç istemez: state.roster puana göre dizilir (Sıralama ile aynı ölçüt).
    const rank = (() => {
      const rows = state.roster
        .filter(x => x.rating && typeof x.rating.score === "number")
        .slice().sort((a, b) => b.rating.score - a.rating.score);
      const i = rows.findIndex(x => x.id === p.id);
      return i === -1 ? null : { n: i + 1, of: rows.length };
    })();
    const tile = (label, value, sub) =>
      `<div class="p2-tile"><span class="k2-lbl">${label}</span>` +
      `<span class="p2-tv">${value}</span>` +
      `<span class="p2-ts">${sub || ""}</span></div>`;
    const wr = played && tot.winrate != null ? Math.round(tot.winrate * 100) : null;
    const tiles = [
      tile(t("profile.nb_matches"), played ? String(played) : "—",
        played ? `<span class="k2-g">${t("profile.p2_wins", { n: tot.wins })}</span> · ` +
                 `<span class="k2-m">${t("profile.p2_losses", { n: tot.losses })}</span>` : ""),
      tile(t("profile.nb_winrate"), wr != null ? pctText(tot.winrate) : "—",
        wr != null ? `<span class="p2-bar" aria-hidden="true"><i style="width:${wr}%"></i></span>` : ""),
      tile(t("profile.card_kda"), k ? num2(k.ratio) : "—",
        k ? `${num1(k.kills_avg)} / ${num1(k.deaths_avg)} / ${num1(k.assists_avg)}` : ""),
      tile(t("profile.card_role"), fr
        ? posIconHtml(fr.role, "", "p2-ico") + `<span class="p2-txt">${esc(roleLabel(fr.role))}</span>` : "—",
        fr ? t("common.n_matches", { n: fr.matches }) : ""),
      tile(t("profile.card_champion"), fc
        ? ddIconHtml(champIconSrc(fc.champion), champPh(fc.champion), "champ p2-dd") +
          `<span class="p2-txt">${esc(fc.champion)}</span>` : "—",
        fc ? t("profile.champ_line", { w: fc.wins, n: fc.matches }) : ""),
    ];
    if (fi) {
      const iid = Number(fi.item_id);
      const n = Number.isFinite(Number(fi.matches)) ? Number(fi.matches) : 0;
      tiles.push(tile(t("profile.card_fav_item"),
        ddIconHtml(itemIconSrc(iid), itemPh(iid), "item p2-dd") + `<span class="p2-txt">${esc(itemName(iid))}</span>`,
        t("profile.fav_item_matches", { n })));
    }
    while (tiles.length % 3) tiles.push(`<div class="p2-tile p2-tile-void" aria-hidden="true"></div>`);

    // Vitrin (3 madalyon) yalnız YER AÇAR; içeriğini renderBadges() doldurur.
    const head =
      `<header class="p2-head">
         <div class="p2-top">
           <div class="p2-id">
             <div class="p2-name-row">
               <h2 class="p2-name">${esc(p.display_name)}</h2>
               ${acSysProfileBtnHtml(s.profile_id)}
             </div>
             ${p.riot_id ? `<span class="p2-riot">${esc(p.riot_id)}</span>` : ""}
             <div class="p2-figs">
               ${rp ? `<div class="p2-fig p2-fig-score"><b>${fmtRating(rp.rating.score)}</b>` +
                 `<span class="k2-lbl">${t("common.points_word")}</span></div>` : ""}
               ${rank ? `<div class="p2-fig p2-fig-rank"><b>#${rank.n}<small> / ${rank.of}</small></b>` +
                 `<span class="k2-lbl">${t("profile.p2_rank")}</span></div>` : ""}
             </div>
           </div>
           <div class="p2-show"><span class="k2-lbl">${t("profile.showcase_label")}</span>` +
             `<div class="pb-plinth" id="prof-showcase"></div></div>
         </div>
         <div class="p2-stats">${tiles.join("")}</div>
       </header>`;

    // Her bölüm AYNI kalıp: başlık satırı (sağında kısa not ya da denetim) + içerik.
    const histSec = `<section class="k2-sec" id="prof-history" hidden></section>`;
    const roleG = rp ? k2Gauges(rp.role_ratings) : "";
    const roleSec = roleG
      ? `<section class="k2-sec"><div class="k2-sec-hd"><h3>${t("profile.role_ratings_title")}</h3>
           <span class="k2-note">${t("profile.rating_roles_note")}</span></div>
           <div class="k2-card">${roleG}</div></section>`
      : "";

    const synCard = (x) => {
      const losses = x.matches_together - x.wins_together;
      const perfTxt = typeof x.perf_delta === "number" ? fmtDelta2(x.perf_delta) : "—";
      return `<div class="k2-syn-c">
          <span class="k2-syn-d" title="${esc(t("profile.syn_score_title", { val: perfTxt }))}">${fmtDelta2(x.score)}</span>
          <span><button type="button" class="syn-link k2-syn-nm" data-player="${x.player_id}">${esc(x.display_name)}</button>
          <span class="k2-syn-m">${t("profile.syn_meta", { n: x.matches_together, w: x.wins_together, l: losses })}</span></span>
        </div>`;
    };
    const synSec =
      `<section class="k2-sec"><div class="k2-sec-hd"><h3>${t("profile.synergy_title")}</h3></div>` +
      (syn.length
        ? `<p class="p2-hint">${t("profile.synergy_hint")}</p><div class="k2-syn">${syn.map(synCard).join("")}</div>`
        : `<p class="ps-empty">${t("profile.synergy_empty", { n: played })}</p>`) +
      `</section>`;

    const badgeSec = `<section class="k2-sec" id="prof-badges" hidden></section>`;
    const matchSec = `<section class="k2-sec" id="prof-matches"></section>`;

    return head + `<div class="k2-body">${histSec}${roleSec}${synSec}${badgeSec}${matchSec}</div>`;
  }

  async function loadProfile() {
    // Geri düğmesi metni burada yazılır (maç detayındaki desenin aynısı): profil
    // hem openProfile'dan hem geri zincirinden (restoreFrame) açılıyor, dil de
    // değişebiliyor — tek yer yazarsa etiket her yolda doğru kalır.
    $("#btn-profile-back").textContent = backLabel(state.profileFrom);
    const box = $("#profile-body");
    if (state.profileId == null) {
      box.innerHTML = `<p class='empty'>${t("profile.no_player")}</p>`;
      return;
    }
    box.innerHTML = `<p class='empty'>${t("common.loading")}</p>`;
    try {
      await fetchRoster(); // rol şeridi + puan için; önbellekliyse istek gitmez
      // rating-history ve badges ayrı uçlardır (GÖREV 10, 11+12): düşerlerse
      // profilin kalanı çalışsın — /nemesis'teki desenin aynısı, o bölüm çizilmez.
      // loadAssets (GÖREV 14) reject etmez: varlık yoksa favori eşya kartı yer
      // tutucuyla çizilir, profil beklemez.
      // include_locked=true (GÖREV 24): kilitli rozetler de gelir (count: 0) ve
      // vitrinin sonunda soluk + ilerlemeli gösterilir. Parametreyi bilmeyen eski
      // backend onu yok sayar → yalnız kazanılmışlar döner, vitrin yine çalışır.
      const [s, h, b] = await Promise.all([
        api(`/players/${state.profileId}/stats`),
        api(`/players/${state.profileId}/rating-history`).catch(() => null),
        api(`/players/${state.profileId}/badges?include_locked=true`).catch(() => null),
        fetchBadgeCatalog(),
        loadAssets(),
      ]);
      state.ratingHistory = h;
      state.badges = b;
      box.innerHTML = profileHtml(s);
      ddBindImages(box);
      renderHistory();
      renderBadges();
      // Sinerji listesindeki isimler o oyuncunun profiline geçer.
      box.querySelectorAll(".syn-link").forEach(btn =>
        btn.addEventListener("click", () => openProfile(Number(btn.dataset.player))));
      bindRoleRankButtons(box); // rol simgesi → o roldeki sıralama penceresi
      acBindSysProfileBtn(box);  // GÖREV 39: "Sistem profili" düğmesi
    } catch (e) {
      box.innerHTML = `<p class='empty'>${esc(e.message)}</p>`;
      throw e; // toast'ı showView gösterir
    }
    pmLoad(state.profileId);   // maç geçmişi ayrı uçtur; profil onu BEKLEMEZ
  }

  // ── 2b0) Maç geçmişi süzgeç penceresi (mf-; Teoman 2026-12-05, CHANGE_REQUESTS) ──
  // TEK bileşen, iki yerde: sistem profili (sp, auth_contract §6) ve grup içi
  // profil (pm, api_contract "Oyuncunun maç geçmişi"). Bölüm başlığında toplam +
  // "Filtreler" düğmesi; altında etkin seçim etiketleri (her biri tek tıkla
  // kalkar); düğme pencereyi açar: ≥640px düğmeye bağlı açılır kutu (listenin
  // üstüne biner), <640px alttan açılan sayfa (karartma + arka sayfa kilidi).
  // Süzme/sıralama SUNUCUDADIR: seçimler ANINDA uygulanır (yazı bekletilir),
  // "N maçı göster" yalnız pencereyi kapatır. Başlık/pencere her değişimde
  // YENİDEN KURULMAZ (Meta süzgeç çubuğundaki ders): mfSync yalnız durum ve
  // metinleri günceller, liste ayrı çizilir → odak ve yazılan metin kaybolmaz.
  // Durumun sahibi (host) sp ya da pm'dir: f, total, listBusy, fErr, timer.
  // Kimlikler örnek önekiyle basılır (iki profil gövdesi aynı anda DOM'da olabilir).
  // Sıralama değeri → sözlük anahtarı (anahtarlar düz yazılır: i18n testleri onları arar).
  const MF_SORT_KEYS = {
    newest: "sysprofile.sort_newest", oldest: "sysprofile.sort_oldest",
    kda_desc: "sysprofile.sort_kda_desc", kda_asc: "sysprofile.sort_kda_asc",
    duration_desc: "sysprofile.sort_duration_desc", duration_asc: "sysprofile.sort_duration_asc",
  };
  const MF_SORTS = Object.keys(MF_SORT_KEYS);
  const MF_DEBOUNCE_MS = 300;
  const MF_SHEET_MQ = "(max-width: 639px)";   // CSS'teki alttan sayfa kırılımıyla AYNI
  const mfDefaultFilters = () => ({ champion: "", result: "", position: "", min_kda: "", sort: "newest" });
  // "Temizle" kapsamı: süzgeçler (sıralama hariç — bugünkü kural).
  const mfFiltersActive = (f) => !!(f.champion || f.result || f.position || f.min_kda);
  const MF_ICON =
    `<svg class="mf-ico" viewBox="0 0 16 16" aria-hidden="true" focusable="false">` +
    `<path d="M2 3.2h12L9.3 8.7v3.9l-2.6 1.4V8.7Z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>`;

  // KDA eşiği: boş = süzgeç yok; 0–99, ondalıklı (virgül de kabul). Geçersizse
  // hata — istek ATILMAZ.
  function mfKdaValue(raw) {
    const s = String(raw || "").trim().replace(",", ".");
    if (!s) return { v: "" };
    if (!/^\d{1,2}(\.\d+)?$/.test(s)) return { err: true };
    const n = Number(s);
    return n >= 0 && n <= 99 ? { v: String(n) } : { err: true };
  }

  // Sorgu eki: yalnız etkin süzgeçler (+ varsayılan dışı sıralama). Boş ek =
  // parametresiz istek (contract: davranış BİREBİR eskisi).
  function mfQuery(f) {
    const q = [];
    if (f.champion) q.push("champion=" + encodeURIComponent(f.champion));
    if (f.result) q.push("result=" + encodeURIComponent(f.result));
    if (f.position) q.push("position=" + encodeURIComponent(f.position));
    if (f.min_kda) q.push("min_kda=" + encodeURIComponent(f.min_kda));
    if (f.sort && f.sort !== "newest") q.push("sort=" + encodeURIComponent(f.sort));
    return q.length ? "&" + q.join("&") : "";
  }

  // Etkin seçimler → etiketler [tür, görünen metin]; düğmedeki sayı da budur.
  function mfChips(f) {
    const out = [];
    if (f.champion) out.push(["champion", f.champion]);
    if (f.result) out.push(["result", t(f.result === "win" ? "mr.win" : "mr.loss")]);
    if (f.position) out.push(["position", roleName(f.position)]);
    if (f.min_kda) out.push(["min_kda", t("sysprofile.f_kda") + " " + f.min_kda]);
    if (f.sort && f.sort !== "newest" && MF_SORT_KEYS[f.sort]) out.push(["sort", t(MF_SORT_KEYS[f.sort])]);
    return out;
  }

  const mfAll = [];
  // cfg: px (kimlik öneki), root (kalıcı gövde seçicisi), st () → host, refetch.
  function mfCreate(cfg) {
    const mf = Object.assign({ open: false, sug: -1 }, cfg);
    mfAll.push(mf);
    mfBind(mf);
    return mf;
  }
  const mfEl = (mf, part) => document.getElementById(mf.px + "-" + part);
  const mfBusy = (st) => !!(st.listBusy || st.loading);
  const mfShowText = (st) => mfBusy(st) ? t("common.loading")
    : st.total == null ? t("sysprofile.f_done") : t("sysprofile.f_show", { n: st.total });

  // Başlığın sağ yanı: toplam + düğme + pencere. Pencere düğmeyle AYNI kapta
  // durur (geniş ekranda düğmenin altına, sağa hizalı açılır).
  function mfHeadHtml(mf) {
    const st = mf.st();
    const n = mfChips(st.f).length;
    return `<div class="mf" id="${mf.px}">` +
      `<span class="mf-total" id="${mf.px}-total" role="status">${st.total == null ? "" : esc(t("common.n_matches", { n: st.total }))}</span>` +
      `<button type="button" class="mf-toggle${n ? " on" : ""}" id="${mf.px}-btn" data-mf="toggle" aria-haspopup="dialog"` +
      ` aria-expanded="${mf.open}" aria-controls="${mf.px}-dlg">${MF_ICON}<span>${esc(t("sysprofile.f_btn"))}</span>` +
      `<span class="mf-n" id="${mf.px}-n">${n ? " · " + n : ""}</span></button>` +
      `<div class="mf-scrim" id="${mf.px}-scrim" data-mf="scrim"${mf.open ? "" : " hidden"}></div>` +
      mfDialogHtml(mf) + `</div>`;
  }

  // Başlığın altındaki etiket satırı; seçim yoksa BOŞ kalır (:empty → yer kaplamaz).
  const mfChipsHtml = (mf) => `<div class="mf-chips" id="${mf.px}-chips">${mfChipsInner(mf)}</div>`;
  function mfChipsInner(mf) {
    const st = mf.st();
    // Hata metni pencere kapalıyken burada görünür (açıkken pencerenin altında).
    return mfChips(st.f).map(([k, label]) =>
      `<button type="button" class="mf-chip" data-mf="chip" data-k="${k}" aria-label="${esc(t("sysprofile.f_remove", { label }))}">` +
      `<span class="mf-chip-t">${esc(label)}</span><span class="mf-x" aria-hidden="true">×</span></button>`).join("") +
      (st.fErr && !mf.open ? `<span class="mf-err" role="alert">${esc(st.fErr)}</span>` : "");
  }

  function mfDialogHtml(mf) {
    const st = mf.st(), f = st.f, p = mf.px;
    const seg = (kind, val, inner, label, cls) =>
      `<button type="button" class="mf-opt${cls ? " " + cls : ""}${f[kind] === val ? " on" : ""}" data-mf="${kind}"` +
      ` data-v="${esc(val)}" aria-pressed="${f[kind] === val}"${label ? ` aria-label="${esc(label)}" title="${esc(label)}"` : ""}>${inner}</button>`;
    const results = [["", "sysprofile.f_all"], ["win", "mr.win"], ["loss", "mr.loss"]]
      .map(([v, k]) => seg("result", v, esc(t(k)), "", "")).join("");
    const roles = seg("position", "", esc(t("sysprofile.f_all")), "", "mf-all") +
      ROLES.map(r => seg("position", r, posIconHtml(r, roleAbbr(r), "mf-role-ico"), roleName(r), "")).join("");
    const sorts = MF_SORTS.map(s =>
      `<option value="${s}"${f.sort === s ? " selected" : ""}>${esc(t(MF_SORT_KEYS[s]))}</option>`).join("");
    const close = esc(t("common.close"));
    return `<div class="mf-dlg" id="${p}-dlg" role="dialog" aria-label="${esc(t("sysprofile.f_aria"))}"${mf.open ? "" : " hidden"}>
        <div class="mf-dlg-hd">
          <span class="mf-ttl" aria-hidden="true">${esc(t("sysprofile.f_btn"))}</span>
          <button type="button" class="mf-close" data-mf="close" aria-label="${close}" title="${close}">×</button>
        </div>
        <div class="mf-body">
          <div class="mf-field">
            <label class="mf-lbl" for="${p}-champ">${esc(t("sysprofile.f_champion"))}</label>
            <input type="text" id="${p}-champ" class="mo-input" data-mf="champ" autocomplete="off" spellcheck="false"
                   value="${esc(f.champion)}" placeholder="${esc(t("sysprofile.f_champion_ph"))}"
                   role="combobox" aria-autocomplete="list" aria-expanded="false" aria-controls="${p}-sug">
            <ul id="${p}-sug" class="mo-search-list mf-sug" role="listbox" aria-label="${esc(t("sysprofile.f_champion"))}" hidden></ul>
          </div>
          <div class="mf-field">
            <span class="mf-lbl" id="${p}-res-l">${esc(t("sysprofile.f_result"))}</span>
            <div class="mf-seg" role="group" aria-labelledby="${p}-res-l">${results}</div>
          </div>
          <div class="mf-field">
            <span class="mf-lbl" id="${p}-pos-l">${esc(t("sysprofile.f_position"))}</span>
            <div class="mf-seg" role="group" aria-labelledby="${p}-pos-l">${roles}</div>
          </div>
          <div class="mf-pair">
            <div class="mf-field">
              <label class="mf-lbl" for="${p}-kda">${esc(t("sysprofile.f_kda"))}</label>
              <input type="text" id="${p}-kda" class="mo-input" data-mf="kda" inputmode="decimal" autocomplete="off"
                     value="${esc(f.min_kda)}" placeholder="${esc(t("sysprofile.f_kda_ph"))}">
            </div>
            <div class="mf-field">
              <label class="mf-lbl" for="${p}-sort">${esc(t("sysprofile.f_sort"))}</label>
              <select id="${p}-sort" class="mo-input" data-mf="sort">${sorts}</select>
            </div>
          </div>
        </div>
        <div class="mf-foot">
          <span class="mf-err" id="${p}-err" role="alert">${esc(st.fErr)}</span>
          <button type="button" class="cp-btn mf-clear" data-mf="clear"${mfFiltersActive(f) ? "" : " hidden"}>${esc(t("sysprofile.f_clear"))}</button>
          <button type="button" class="cp-btn cm-primary mf-show" id="${p}-show" data-mf="show"${mfBusy(st) ? ' aria-busy="true"' : ""}>${esc(mfShowText(st))}</button>
        </div>
      </div>`;
  }

  // Süzgece uyan maç yokken (liste gövdesi): bugünkü boş durum + "Temizle".
  const mfEmptyHtml = () =>
    `<div class="mf-empty"><p class="ps-empty">${esc(t("sysprofile.f_empty"))}</p>` +
    `<button type="button" class="cp-btn" data-mf="clear">${esc(t("sysprofile.f_clear"))}</button></div>`;

  // Başlık + etiketler + pencere durumunu YENİDEN KURMADAN günceller (etiket
  // satırı küçük olduğu için yeniden yazılır; odak oradaysa korunur).
  function mfSync(mf) {
    const st = mf.st();
    const btn = mfEl(mf, "btn");
    if (!btn) return;
    const chips = mfChips(st.f);
    btn.classList.toggle("on", chips.length > 0);
    btn.setAttribute("aria-expanded", String(mf.open));
    mfEl(mf, "n").textContent = chips.length ? " · " + chips.length : "";
    mfEl(mf, "total").textContent = st.total == null ? "" : t("common.n_matches", { n: st.total });
    mfEl(mf, "scrim").hidden = !mf.open;
    const dlg = mfEl(mf, "dlg");
    dlg.hidden = !mf.open;
    dlg.querySelectorAll(".mf-opt").forEach(b => {
      const on = st.f[b.dataset.mf] === b.dataset.v;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
    });
    dlg.querySelector(".mf-clear").hidden = !mfFiltersActive(st.f);
    const show = mfEl(mf, "show");
    show.textContent = mfShowText(st);
    if (mfBusy(st)) show.setAttribute("aria-busy", "true"); else show.removeAttribute("aria-busy");
    mfEl(mf, "err").textContent = st.fErr;
    const sort = mfEl(mf, "sort");
    if (sort.value !== st.f.sort) sort.value = st.f.sort;
    const box = mfEl(mf, "chips");
    const html = mfChipsInner(mf);
    if (box.dataset.html !== html) {
      const focusK = box.contains(document.activeElement) ? document.activeElement.dataset.k : null;
      box.innerHTML = html;
      box.dataset.html = html;
      if (focusK) (box.querySelector(`[data-k="${focusK}"]`) || box.querySelector(".mf-chip") || btn).focus({ preventScroll: true });
    }
  }

  // Açılınca odak pencerenin İLK görünür denetimine gider (telefonda kapat
  // düğmesi → klavye kendiliğinden açılmaz; geniş ekranda şampiyon araması).
  function mfOpen(mf) {
    if (mf.open) return;
    mfAll.forEach(o => { if (o !== mf) mfClose(o, false); });
    mf.open = true;
    mfSync(mf);
    if (window.matchMedia(MF_SHEET_MQ).matches) document.body.classList.add("mf-lock");
    const first = [...mfEl(mf, "dlg").querySelectorAll("button, input, select")].find(x => x.offsetParent && !x.disabled);
    if (first) first.focus({ preventScroll: true });
  }
  function mfClose(mf, focusBtn) {
    if (!mf.open) return;
    mf.open = false;
    mfCloseSug(mf);
    document.body.classList.remove("mf-lock");
    mfSync(mf);
    const btn = mfEl(mf, "btn");
    if (focusBtn && btn) btn.focus({ preventScroll: true });
  }
  // Görünüm değişince pencere kapalı başlar (showView).
  function mfCloseAll() { mfAll.forEach(o => mfClose(o, false)); }

  function mfApplySoon(mf) {
    const st = mf.st();
    clearTimeout(st.timer);
    st.timer = setTimeout(mf.refetch, MF_DEBOUNCE_MS);
  }

  function mfClear(mf) {
    const st = mf.st();
    st.f = Object.assign(mfDefaultFilters(), { sort: st.f.sort });
    const champ = mfEl(mf, "champ"), kda = mfEl(mf, "kda");
    if (champ) champ.value = "";
    if (kda) kda.value = "";
    mfCloseSug(mf);
    mf.refetch();
  }

  // Etiketin ×'i: o seçim kalkar (sıralama "En yeni"ye döner), liste yeniden çekilir.
  function mfDropChip(mf, k) {
    const st = mf.st();
    if (k === "sort") st.f.sort = "newest";
    else if (Object.prototype.hasOwnProperty.call(st.f, k)) st.f[k] = "";
    else return;
    if (k === "champion") { const c = mfEl(mf, "champ"); if (c) c.value = ""; mfCloseSug(mf); }
    if (k === "min_kda") { const c = mfEl(mf, "kda"); if (c) c.value = ""; }
    mfSync(mf);
    mf.refetch();
  }

  // ── Şampiyon girişi: Eşleşme ekranındaki arama kutusu kalıbı (moBindSearch) ──
  // Ad kaynağı Data Dragon şampiyon sözlüğüdür (yeni veri ucu YOK). Sözlük
  // yoksa giriş serbest metindir. Yarım yazılmış ad istek DOĞURMAZ (sunucu tam
  // ad eşler → boş liste yanıltırdı): yalnız boş metin ya da bilinen bir ad
  // bekletilerek uygulanır; Enter / seçim / odaktan çıkış metni uygular.
  // Öneri listesi pencerenin içinde AKIŞTADIR (kayan sayfada kırpılmaz).
  const mfChampNames = () => (DD.champs ? Object.keys(DD.champs).sort((a, b) => a.localeCompare(b, "en")) : []);
  function mfCanonChamp(text) {
    const q = String(text || "").trim();
    if (!q) return "";
    const ln = q.toLowerCase();
    return mfChampNames().find(n => n.toLowerCase() === ln) || q;
  }
  function mfCloseSug(mf) {
    const list = mfEl(mf, "sug");
    const input = mfEl(mf, "champ");
    if (list) { list.hidden = true; list.innerHTML = ""; }
    if (input) { input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); }
    mf.sug = -1;
  }
  function mfOpenSug(mf) {
    const input = mfEl(mf, "champ");
    const list = mfEl(mf, "sug");
    if (!input || !list) return;
    const q = input.value.trim().toLowerCase();
    const names = mfChampNames();
    if (!q || !names.length) { mfCloseSug(mf); return; }
    const starts = [], contains = [];
    for (const n of names) {
      const ln = n.toLowerCase();
      if (ln.startsWith(q)) starts.push(n);
      else if (ln.indexOf(q) !== -1) contains.push(n);
      if (starts.length >= 8) break;
    }
    const found = starts.concat(contains).slice(0, 8);
    if (!found.length) { mfCloseSug(mf); return; }
    list.innerHTML = found.map((n, i) =>
      `<li role="presentation"><button type="button" class="mo-opt" role="option" id="${mf.px}-opt-${i}" tabindex="-1"` +
      ` data-mf="pick" data-name="${esc(n)}">${moPortHtml(n)}<span>${esc(n)}</span></button></li>`).join("");
    ddBindImages(list);
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    mf.sug = -1;
  }
  function mfCommitChamp(mf, text) {
    const st = mf.st();
    const canon = mfCanonChamp(text);
    const input = mfEl(mf, "champ");
    if (input) input.value = canon;
    mfCloseSug(mf);
    if (canon === st.f.champion && !st.timer) return;
    st.f.champion = canon;
    mfSync(mf);
    mf.refetch();
  }

  // Düğmeler (aç/kapa, sonuç/koridor, temizle, etiket). true → olay işlendi.
  function mfClick(mf, e) {
    const b = e.target.closest("[data-mf]");
    if (!b) return false;
    const st = mf.st();
    const kind = b.dataset.mf;
    if (kind === "toggle") { if (mf.open) mfClose(mf, true); else mfOpen(mf); return true; }
    if (kind === "close" || kind === "show" || kind === "scrim") { mfClose(mf, true); return true; }
    if (kind === "clear") { mfClear(mf); return true; }
    if (kind === "chip") { mfDropChip(mf, b.dataset.k); return true; }
    if (kind === "result" || kind === "position") {
      if (st.f[kind] !== b.dataset.v) {
        st.f[kind] = b.dataset.v;
        mfSync(mf);
        mf.refetch();
      }
      return true;
    }
    return true;   // pick (mousedown işledi), champ/kda/sort girişleri
  }

  // Olaylar kalıcı gövdeye TEK KEZ bağlanır (başlık/pencere yeniden kurulabilir).
  function mfBind(mf) {
    const root = $(mf.root);
    root.addEventListener("click", (e) => { mfClick(mf, e); });
    root.addEventListener("input", (e) => {
      const kind = e.target.dataset && e.target.dataset.mf;
      const st = mf.st();
      if (kind === "champ") {
        const raw = e.target.value.trim();
        mfOpenSug(mf);
        const names = mfChampNames();
        const known = !raw || !names.length || names.some(n => n.toLowerCase() === raw.toLowerCase());
        if (!known) return;   // yarım ad: yalnız öneri listesi
        st.f.champion = mfCanonChamp(raw);
        mfSync(mf);
        mfApplySoon(mf);
      } else if (kind === "kda") {
        st.f.min_kda = e.target.value.trim();
        const kda = mfKdaValue(st.f.min_kda);
        st.fErr = kda.err ? t("sysprofile.f_kda_invalid") : "";
        mfSync(mf);
        if (kda.err) { clearTimeout(st.timer); st.timer = null; return; }
        mfApplySoon(mf);
      }
    });
    root.addEventListener("change", (e) => {
      if (!e.target.dataset || e.target.dataset.mf !== "sort") return;
      if (MF_SORTS.indexOf(e.target.value) === -1) return;
      mf.st().f.sort = e.target.value;
      mfSync(mf);
      mf.refetch();
    });
    root.addEventListener("keydown", (e) => {
      if (!e.target.dataset || e.target.dataset.mf !== "champ") return;
      const list = mfEl(mf, "sug");
      const opts = list ? list.querySelectorAll(".mo-opt") : [];
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (!list || list.hidden || !opts.length) return;
        e.preventDefault();
        mf.sug = e.key === "ArrowDown"
          ? (mf.sug + 1) % opts.length : (mf.sug - 1 + opts.length) % opts.length;
        opts.forEach((o, j) => o.classList.toggle("on", j === mf.sug));
        e.target.setAttribute("aria-activedescendant", opts[mf.sug].id);
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (list && !list.hidden && opts.length) mfCommitChamp(mf, opts[mf.sug === -1 ? 0 : mf.sug].dataset.name);
        else mfCommitChamp(mf, e.target.value);
      } else if (e.key === "Escape" && list && !list.hidden) {
        // Önce öneri listesi kapanır; pencere ikinci Esc'te (belge dinleyicisi).
        e.preventDefault();
        mfCloseSug(mf);
      }
    });
    // Öneriye fare basışı odağı girişten ALMAZ (blur'dan önce seçer).
    root.addEventListener("mousedown", (e) => {
      const opt = e.target.closest('[data-mf="pick"]');
      if (!opt || !mfEl(mf, "sug") || !mfEl(mf, "sug").contains(opt)) return;
      e.preventDefault();
      mfCommitChamp(mf, opt.dataset.name);
    });
    root.addEventListener("focusout", (e) => {
      if (!e.target.dataset || e.target.dataset.mf !== "champ") return;
      const input = e.target;
      setTimeout(() => {
        if (!input.isConnected || document.activeElement === input) return;
        mfCloseSug(mf);
        if (mfCanonChamp(input.value) !== mf.st().f.champion) mfCommitChamp(mf, input.value);
      }, 120);
    });
  }

  // Belge düzeyi kapanma yolları (TEK KEZ): Esc, dışarı tıklama / karartma,
  // odağın pencereden çıkması (geniş ekran); telefonda Tab pencerede döner.
  const mfOpenOne = () => mfAll.find(o => o.open);
  const mfInside = (mf, node) => {
    const dlg = mfEl(mf, "dlg"), btn = mfEl(mf, "btn");
    return !!((dlg && dlg.contains(node)) || (btn && btn.contains(node)));
  };
  document.addEventListener("keydown", (e) => {
    const mf = mfOpenOne();
    if (!mf) return;
    if (e.key === "Escape") {
      if (e.defaultPrevented) return;
      e.preventDefault();
      mfClose(mf, true);
    } else if (e.key === "Tab" && window.matchMedia(MF_SHEET_MQ).matches) {
      const f = [...mfEl(mf, "dlg").querySelectorAll("button, input, select")].filter(x => x.offsetParent && !x.disabled && x.tabIndex !== -1);
      if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    }
  });
  document.addEventListener("pointerdown", (e) => {
    const mf = mfOpenOne();
    if (!mf || mfInside(mf, e.target)) return;
    // Tıklanan yer odak alabiliyorsa odak oraya gider; karartma vb. → düğmeye döner.
    const focusable = e.target.closest && e.target.closest("button, a, input, select, textarea, [tabindex]");
    mfClose(mf, !focusable);
  }, true);
  document.addEventListener("focusin", (e) => {
    const mf = mfOpenOne();
    if (mf && !mfInside(mf, e.target)) mfClose(mf, false);
  });

  // ── 2b1) Grup profilinde maç geçmişi (arayüz turu 2026-12-04, madde 5) ──
  // Veri: GET /players/{id}/matches?limit=20&before=<imleç> → {items, next, total}
  // (api_contract §3). Öğe GET /matches liste öğesiyle aynıdır → satırı ortak
  // matchRowHtml çizer, bakış açısı profil sahibidir (mrFromGroupMatch(m, id)).
  // Satır içi aç/kapa Geçmiş'teki gibidir; maç verisi öğede TAM durduğu için
  // açınca istek atılmaz. Uç düşerse yalnız bu bölüm hata metni gösterir.
  // Süzgeç penceresi (mf-, Teoman 2026-12-05) sistem profilindekiyle aynıdır:
  // süzgeç/sıralama değişince liste baştan çekilir (açık satırlar kapanır),
  // "Daha fazla" imleci ÜRETİLDİĞİ sorguyla (pm.q) gider, yarışta yalnız son
  // istek çizilir (pm.seq). Başka oyuncuya geçince süzgeçler sıfırlanır.
  const PM_PAGE = 20;
  const pm = {
    pid: null, items: [], next: null, err: "", loading: false, more: false, seq: 0, open: new Map(),
    f: mfDefaultFilters(), q: "", total: null, listBusy: false, fErr: "", timer: null,
  };
  const pmMf = mfCreate({ px: "pmf", root: "#profile-body", st: () => pm, refetch: () => pmRefetch() });

  async function pmLoad(pid) {
    const seq = ++pm.seq;
    clearTimeout(pm.timer);
    // Aynı oyuncu (dil değişimi, geri dönüş) süzgeçlerini korur; başkası sıfırlar.
    const keep = pm.pid === pid;
    Object.assign(pm, { pid, items: [], next: null, err: "", loading: true, more: false, open: new Map(),
      total: null, listBusy: false, fErr: "", timer: null }, keep ? {} : { f: mfDefaultFilters(), q: "" });
    mfClose(pmMf, false);
    pmRender();
    try {
      const page = await api(`/players/${Number(pid)}/matches?limit=${PM_PAGE}${pm.q}`);
      if (seq !== pm.seq) return;
      pm.items = (page && page.items) || [];
      pm.next = (page && page.next) || null;
      pm.total = page && typeof page.total === "number" ? page.total : null;
    } catch (e) {
      if (seq !== pm.seq) return;
      pm.err = e.message;
    }
    pm.loading = false;
    if (currentView === "profile" && state.profileId === pid) { mfSync(pmMf); pmRenderList(); }
  }

  // Süzgeç/sıralama değişti → liste BAŞTAN çekilir (sistem profilindeki desen).
  async function pmRefetch() {
    clearTimeout(pm.timer);
    pm.timer = null;
    const kda = mfKdaValue(pm.f.min_kda);
    if (kda.err) { pm.fErr = t("sysprofile.f_kda_invalid"); mfSync(pmMf); return; }
    const pid = pm.pid;
    const seq = ++pm.seq;
    const q = mfQuery(Object.assign({}, pm.f, { min_kda: kda.v }));
    pm.fErr = "";
    pm.more = false;
    pm.listBusy = true;
    pm.open = new Map();
    mfSync(pmMf);
    pmRenderList();
    let page;
    try {
      page = await api(`/players/${Number(pid)}/matches?limit=${PM_PAGE}${q}`);
    } catch (e) {
      if (seq !== pm.seq || pm.pid !== pid) return;
      // 422: kısa hata, liste BOZULMAZ (son başarılı sorgunun listesi ve imleci kalır).
      pm.listBusy = false;
      pm.fErr = e.status === 422 ? t("sysprofile.f_invalid") : e.message;
      if (currentView === "profile") { mfSync(pmMf); pmRenderList(); }
      return;
    }
    if (seq !== pm.seq || pm.pid !== pid) return;
    pm.items = (page && page.items) || [];
    pm.next = (page && page.next) || null;
    pm.total = page && typeof page.total === "number" ? page.total : null;
    pm.q = q;
    pm.err = "";
    pm.loading = false;
    pm.listBusy = false;
    if (currentView === "profile") { mfSync(pmMf); pmRenderList(); }
  }

  async function pmMore() {
    if (!pm.next || pm.more || pm.listBusy) return;
    const seq = pm.seq;
    pm.more = true;
    pmRenderMore();
    try {
      const page = await api(`/players/${Number(pm.pid)}/matches?limit=${PM_PAGE}&before=${encodeURIComponent(pm.next)}${pm.q}`);
      if (seq !== pm.seq) return;
      pm.items = pm.items.concat((page && page.items) || []);
      pm.next = (page && page.next) || null;
      if (page && typeof page.total === "number") pm.total = page.total;
    } catch (e) {
      if (seq !== pm.seq) return;
      toast(e.message);
    } finally {
      if (seq === pm.seq) pm.more = false;
    }
    if (seq === pm.seq && currentView === "profile") { mfSync(pmMf); pmRenderList(); }
  }

  function pmRowHtml(m) {
    const r = mrFromGroupMatch(m, pm.pid);
    const o = pm.open.get(r.key);
    return matchRowHtml(r, {
      open: !!o, panelId: "pm-d-" + r.key, detailHtml: o ? matchDetailHtml(m, o.stat) : "",
      isMe, names: "player",
    });
  }

  const pmMoreHtml = () => pm.next
    ? `<button type="button" class="cp-btn pm-more" data-pm="more"${pm.more || pm.listBusy ? " disabled" : ""}>` +
      `${esc(t(pm.more ? "common.loading" : "profile.matches_more"))}</button>` : "";

  // Liste gövdesi (#pm-hlist): süzgeç değişince YALNIZ bu kısım yeniden çizilir.
  function pmListHtml() {
    let body;
    if (pm.loading) body = `<p class="ps-empty">${esc(t("common.loading"))}</p>`;
    else if (pm.err) body = `<p class="ps-empty">${esc(pm.err)}</p>`;
    else if (!pm.items.length) body = mfFiltersActive(pm.f) ? mfEmptyHtml() : `<p class="ps-empty">${esc(t("profile.matches_empty"))}</p>`;
    else body = `<ul class="mr-list">${pm.items.map(pmRowHtml).join("")}</ul>`;
    return body + `<div class="pm-more-wrap">${pm.loading || pm.err ? "" : pmMoreHtml()}</div>`;
  }

  // Bölümün tamamı (profil yüklenince): başlık + etiketler + liste.
  function pmRender() {
    const sec = $("#prof-matches");
    if (!sec) return;
    closeBuildTip();
    sec.innerHTML = `<div class="k2-sec-hd mf-hd"><div class="mf-title"><h3>${esc(t("profile.matches_title"))}</h3></div>` +
      `${mfHeadHtml(pmMf)}</div>${mfChipsHtml(pmMf)}` +
      `<div id="pm-hlist" class="mf-list${pm.listBusy ? " mf-busy" : ""}"${pm.listBusy ? ' aria-busy="true"' : ""}>${pmListHtml()}</div>`;
    ddBindImages(sec);
    bindBuildTips(sec);
  }

  function pmRenderList() {
    const box = $("#pm-hlist");
    if (!box) return;
    closeBuildTip();
    box.classList.toggle("mf-busy", pm.listBusy);
    if (pm.listBusy) box.setAttribute("aria-busy", "true"); else box.removeAttribute("aria-busy");
    box.innerHTML = pmListHtml();
    ddBindImages(box);
    bindBuildTips(box);
  }

  function pmRenderMore() {
    const w = $("#prof-matches .pm-more-wrap");
    if (w) w.innerHTML = pmMoreHtml();
  }

  // Tek satırın yeniden çizimi (Geçmiş'teki mhRerender deseni): odak satıra döner.
  function pmRerender(key, focusSel) {
    const li = document.querySelector(`#prof-matches .mr-row[data-key="${CSS.escape(key)}"]`);
    const m = pm.items.find(x => mrKeyOf(x) === key);
    if (!li || !m) return;
    closeBuildTip();
    const hadFocus = li.contains(document.activeElement);
    const tmp = document.createElement("ul");
    tmp.innerHTML = pmRowHtml(m);
    const fresh = tmp.firstElementChild;
    li.replaceWith(fresh);
    ddBindImages(fresh);
    bindBuildTips(fresh);
    if (hadFocus) {
      const target = (focusSel && fresh.querySelector(focusSel)) || fresh.querySelector(".mr-toggle");
      target.focus({ preventScroll: true });
    }
  }

  // Olay delegasyonu: #profile-body kalıcıdır → dinleyici TEK KEZ; yalnız
  // #prof-matches içindeki tıklamalar işlenir.
  $("#profile-body").addEventListener("click", (e) => {
    const sec = e.target.closest("#prof-matches");
    if (!sec) return;
    if (e.target.closest(".mf, [data-mf]")) return;   // süzgeç penceresi kendi dinleyicisinde (mfBind)
    if (e.target.closest('[data-pm="more"]')) { pmMore(); return; }
    const statBtn = e.target.closest(".mr-detail .md-statbtn");
    if (statBtn) {
      const key = statBtn.closest(".mr-row").dataset.key;
      const o = pm.open.get(key);
      if (o) {
        o.stat = statBtn.dataset.stat;
        pmRerender(key, `.md-statbtn[data-stat="${CSS.escape(o.stat)}"]`);
      }
      return;
    }
    // Ad → o oyuncunun grup profili. Profilden profile geçiş geri zincirini
    // korur (openProfile, kaynak "profile").
    const nameBtn = e.target.closest('[data-mr="player"], .mr-detail .md-name-btn');
    if (nameBtn) {
      if (nameBtn.dataset.player) openProfile(Number(nameBtn.dataset.player));
      return;
    }
    const key = mrToggleKey(e);
    if (!key) return;
    if (pm.open.has(key)) pm.open.delete(key);
    else pm.open.set(key, { stat: MD_STATS[0].key });
    pmRerender(key);
  });

  // ── 2b2) Rating tarihçesi grafiği (GÖREV 10) ──────────────────
  // Veri: GET /players/{id}/rating-history — contract §2: yanıt TAM tarihçedir,
  // sunucuda zaman aralığı filtresi YOKTUR; "Tümü / 30 gün / 7 gün" seçimi burada,
  // istemci tarafında uygulanır (maç hacmi küçük).
  //
  // Çizim framework'süz satır içi SVG'dir. viewBox sabit, genişlik %100 → grafik
  // kapsayıcıya oranlı ölçeklenir, 320px'de yatay taşma olmaz. Eksen etiketleri
  // SVG'de DEĞİL HTML katmanındadır: SVG ölçeklenince yazı boyu da ölçeklenirdi
  // (harita ekranındaki baloncuk deseninin aynısı).
  //
  // Renk TEK BAŞINA taşıyıcı değildir: nokta mavi/kırmızı ama G/M bilgisi popup'ta
  // metin olarak ve noktanın aria-label'ında da vardır.
  // W/H oranı grafiğin en-boyudur: 320px ekranda ~125px, geniş ekranda ~300px yüksek.
  // Ölçüler K2-2 konseptinden (640×210): grafik artık geniş bir kartın içinde
  // duruyor, eski 320×160 (2:1) oranı o kartta gereğinden yüksek kalıyordu.
  // Tüm geometri bu sabitlerden türer — çizim mantığı değişmedi.
  const PH = { W: 640, H: 210, PADX: 8, TOP: 10, BOT: 12 };
  const PH_RANGES = [
    { key: "all", label: "profile.range_all", days: null },
    { key: "30", label: "profile.range_30d", days: 30 },
    { key: "7", label: "profile.range_7d", days: 7 },
  ];
  const DAY_MS = 24 * 60 * 60 * 1000;
  const fmtDay = (iso) =>
    new Date(iso).toLocaleDateString(uiLocale(), { day: "numeric", month: "short" });

  let histLayout = null;  // son çizimin geometrisi ({xy}) — popup konumu buradan okunur
  let histReturn = null;  // popup kapanınca odağın döneceği nokta (klavye erişimi)

  const histAll = () => (state.ratingHistory && state.ratingHistory.points) || [];

  function histPoints() {
    const all = histAll();
    const r = PH_RANGES.find(x => x.key === state.historyRange) || PH_RANGES[0];
    if (!r.days) return all;
    const from = Date.now() - r.days * DAY_MS;
    return all.filter(p => Date.parse(p.played_at) >= from);
  }

  const histNum = (v) => (typeof v === "number" ? String(v) : "—");
  // stats null olabilir (contract: k/d/a'nın üçü de null ise stats null); tek tek
  // alanlar da nullable → her biri ayrı ayrı "—" düşer.
  const histKda = (s) =>
    s ? `${histNum(s.kills)} / ${histNum(s.deaths)} / ${histNum(s.assists)}` : "—";
  const histResult = (p) => t(p.win ? "profile.hist_win" : "profile.hist_loss");

  // Tek nokta → çizgi ve alan dolgusu yoktur, yalnız nokta çizilir.
  function histChart(pts) {
    const x0 = PH.PADX, x1 = PH.W - PH.PADX;
    const y0 = PH.TOP, y1 = PH.H - PH.BOT;
    const vals = pts.map(p => Number(p.score_after));
    let lo = Math.min(...vals), hi = Math.max(...vals);
    if (!(hi > lo)) { lo -= 1; hi += 1; }          // tek nokta ya da düz seri
    const pad = (hi - lo) * 0.08;
    lo -= pad; hi += pad;
    // Profil kalıbı: eksen yuvarlak sayılarda durur (16.7 / 7.9 / −0.8 yerine 0 · 5 · 10 · 15 · 20).
    const stepOf = (range) => {
      const raw = range / 4, pow = Math.pow(10, Math.floor(Math.log10(raw))), f = raw / pow;
      return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * pow;
    };
    const step = stepOf(hi - lo);
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
    const ticks = [];
    for (let v = lo; v <= hi + step / 1000; v += step) ticks.push(v);
    const ts = pts.map(p => Date.parse(p.played_at));
    // Bozuk/eksik zaman damgası gelirse eşit aralıklı yerleşime düşülür.
    const okTs = ts.every(v => !isNaN(v));
    const t0 = Math.min(...ts), t1 = Math.max(...ts);
    const span = x1 - x0;
    const xAt = (i) =>
      pts.length < 2 ? (x0 + x1) / 2
        : !okTs || t1 <= t0 ? x0 + (i / (pts.length - 1)) * span
        : x0 + ((ts[i] - t0) / (t1 - t0)) * span;
    const xy = pts.map((p, i) => ({
      x: xAt(i),
      y: y1 - ((Number(p.score_after) - lo) / (hi - lo)) * (y1 - y0),
      p,
    }));

    const gridY = ticks.map(v => y1 - ((v - lo) / (hi - lo)) * (y1 - y0));
    const grid = gridY.map(y =>
      `<line class="ph-grid" x1="${x0}" y1="${y.toFixed(1)}" x2="${x1}" y2="${y.toFixed(1)}"/>`
    ).join("");
    const chain = xy.map(q => `${q.x.toFixed(1)},${q.y.toFixed(1)}`).join(" ");
    const area = xy.length > 1
      ? `<polygon class="ph-area" points="${xy[0].x.toFixed(1)},${y1} ${chain} ${xy[xy.length - 1].x.toFixed(1)},${y1}"/>`
      : "";
    const line = xy.length > 1 ? `<polyline class="ph-line" points="${chain}"/>` : "";
    const dots = xy.map((q, i) => {
      const last = i === xy.length - 1;
      return `<circle class="ph-dot ${q.p.win ? "win" : "loss"}${last ? " last" : ""}"
          cx="${q.x.toFixed(1)}" cy="${q.y.toFixed(1)}" r="${last ? 4.6 : 3.4}"/>`;
    }).join("");
    // Dokunma hedefi noktadan büyüktür ve saydamdır; en sona çizilir ki tıklama
    // hep hedefe gitsin. GÖREV 31: viewBox genişliği 640'a çıkınca r=10 ekranda
    // yarıya inmişti (~7px çap @320px). r=22 viewBox birimi: grafik 224px
    // (@320px ekran) → ~15px çap, 594px (@1440px) → ~41px çap. Dar ekranda
    // açığı aşağıdaki "en yakın nokta" yedeği kapatır (renderHistory: 20px).
    const hits = xy.map((q, i) =>
      `<circle class="ph-hit" cx="${q.x.toFixed(1)}" cy="${q.y.toFixed(1)}" r="22"
         tabindex="0" role="button" data-i="${i}"
         aria-label="${esc(t("profile.hist_point_aria", {
           date: fmtDate(q.p.played_at),
           result: histResult(q.p),
           score: fmtRating(Number(q.p.score_after)),
         }))}"/>`).join("");

    const yaxis = gridY.map((y, i) => {
      const v = ticks[i];
      const txt = Math.abs(v - Math.round(v)) < 1e-9 ? String(Math.round(v)) : fmtRating(v);
      return `<span class="ph-ytick" style="top:${(y / PH.H * 100).toFixed(2)}%">${txt}</span>`;
    }).join("");
    const xaxis = `<div class="ph-xaxis"><span>${esc(fmtDay(pts[0].played_at))}</span>` +
      (pts.length > 1 ? `<span>${esc(fmtDay(pts[pts.length - 1].played_at))}</span>` : "") +
      `</div>`;

    // Gösterge satırı (konsept: .ph-key). Renk TEK BAŞINA taşıyıcı değildir:
    // G/M bilgisi künyede metin olarak ve noktanın aria-label'ında da vardır —
    // bu satır o eşlemeyi görünür kılar.
    const key = `<div class="ph-key">
         <span><b class="ph-k-w"></b>${t("profile.hist_win")}</span>
         <span><b class="ph-k-l"></b>${t("profile.hist_loss")}</span>
         <span><b class="ph-k-n"></b>${t("profile.hist_last")}</span>
         <span>${t("profile.hist_legend_hint")}</span>
       </div>`;
    const html =
      `<div class="ph-chart">
         <div class="ph-yaxis">${yaxis}</div>
         <div class="ph-plot">
           <svg class="ph-svg" viewBox="0 0 ${PH.W} ${PH.H}" role="group"
                aria-label="${esc(t("profile.hist_chart_aria", { n: pts.length }))}">
             ${grid}${area}${line}${dots}${hits}
           </svg>
         </div>
       </div>${xaxis}${key}`;
    return { xy, html };
  }

  function renderHistory() {
    const sec = $("#prof-history");
    if (!sec) return;
    histLayout = null;
    histReturn = null;
    state.histOpen = null;
    // Uç yoksa/düştüyse bölüm hiç görünmez (profilin kalanı etkilenmez).
    if (!state.ratingHistory) { sec.hidden = true; sec.innerHTML = ""; return; }
    sec.hidden = false;

    // Kart kabuğu konseptten (K2-2): üstte küçük etiket, sağında aralık
    // düğmeleri; altında "N maç · aralık" notu, sonra grafik.
    const head = (extra) =>
      `<div class="k2-sec-hd"><h3>${t("profile.history_title")}</h3>${extra}</div>`;
    // Hiç maç yok → aralık düğmeleri de anlamsız, tek satır boş durum.
    if (!histAll().length) {
      sec.innerHTML = head("") + `<p class="ps-empty">${t("profile.history_empty")}</p>`;
      return;
    }
    const pills = `<div class="ph-ranges" role="group" aria-label="${esc(t("profile.range_aria"))}">` +
      PH_RANGES.map(r =>
        `<button type="button" class="ph-pill${r.key === state.historyRange ? " active" : ""}"
           data-range="${r.key}" aria-pressed="${r.key === state.historyRange}">${t(r.label)}</button>`
      ).join("") + `</div>`;

    const pts = histPoints();
    let body;
    if (!pts.length) {
      body = `<p class="ps-empty ph-empty">${t("profile.history_range_empty")}</p>`;
    } else {
      histLayout = histChart(pts);
      body = histLayout.html;
    }
    const rangeLbl = (PH_RANGES.find(r => r.key === state.historyRange) || PH_RANGES[0]).label;
    const note = `<div class="k2-lbl ph-note">${t("common.n_matches", { n: pts.length })} · ${t(rangeLbl)}</div>`;
    sec.innerHTML = head(pills) + `<div class="k2-card p2-chart">` + note + body + `</div>`;

    sec.querySelectorAll(".ph-pill").forEach(btn =>
      btn.addEventListener("click", () => {
        state.historyRange = btn.dataset.range;
        renderHistory();
      }));
    sec.querySelectorAll(".ph-hit").forEach(node => {
      const i = Number(node.dataset.i);
      node.addEventListener("click", () => histActivate(i, node));
      // SVG öğesi <button> değildir: Enter/Space'i kendimiz bağlarız.
      node.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); histActivate(i, node); }
      });
    });
    // GÖREV 31 — dar ekran dokunma yedeği: hedef dairesi ekranda küçük kalır
    // (büyütülse komşu noktaları örterdi). Dairenin DIŞINA düşen dokunuş, ekranda
    // 20px içindeki EN YAKIN noktaya gider → her nokta ~40px'lik hedefe sahip,
    // yakın noktalar birbirini yutmaz. Olay işaretlenir ki popup'ı "dışarı
    // tıklama" dinleyicisi aynı tıkta kapatmasın.
    const svg = sec.querySelector(".ph-svg");
    if (svg) svg.addEventListener("click", (e) => {
      if (e.target.closest(".ph-hit")) return;
      let best = null, bestD = 20;
      sec.querySelectorAll(".ph-hit").forEach(node => {
        const r = node.getBoundingClientRect();
        const d = Math.hypot(e.clientX - (r.left + r.width / 2), e.clientY - (r.top + r.height / 2));
        if (d <= bestD) { bestD = d; best = node; }
      });
      if (!best) return;
      e.phHit = true;
      histActivate(Number(best.dataset.i), best);
    });
  }

  // Teoman'ın tarifi: noktaya İLK tık popup'ı açar, AYNI noktaya (ya da popup'a)
  // İKİNCİ tık o maçın detayına gider.
  function histActivate(i, node) {
    const q = histLayout && histLayout.xy[i];
    if (!q) return;
    if (state.histOpen === q.p.match_id) { openMatchFromHistory(q.p.match_id); return; }
    openHistPopup(q, node);
  }

  function histPopHtml(q) {
    const p = q.p;
    const above = q.y > PH.H * 0.45;   // grafiğin alt yarısındaki nokta → popup üstte
    return `<button type="button" class="ph-pop ${above ? "above" : "below"}"
        style="left:${(q.x / PH.W * 100).toFixed(2)}%;top:${(q.y / PH.H * 100).toFixed(2)}%">
        <span class="ph-pop-date">${esc(fmtDate(p.played_at))}</span>
        <span class="ph-pop-line">${esc(p.champion || "—")} · ${esc(roleLabel(p.position))}</span>
        <span class="ph-pop-line">${esc(histKda(p.stats))}</span>
        <span class="ph-pop-foot">
          <span class="ph-pop-res ${p.win ? "win" : "loss"}">${histResult(p)}</span>
          <span class="ph-pop-score">${fmtRating(Number(p.score_after))}<small>${t("common.points_word")}</small></span>
        </span>
        <span class="ph-pop-hint">${t("profile.hist_pop_hint")}</span>
      </button>`;
  }

  function openHistPopup(q, node) {
    closeHistPopup(false);
    const plot = $("#prof-history .ph-plot");
    if (!plot) return;
    plot.insertAdjacentHTML("beforeend", histPopHtml(q));
    const pop = plot.querySelector(".ph-pop");
    state.histOpen = q.p.match_id;
    histReturn = node || null;
    pop.addEventListener("click", () => openMatchFromHistory(q.p.match_id));
    // Kenardaki noktalarda popup kutusu grafiğin dışına taşabilir: ölçüp içeri çekilir
    // (320px'de yatay taşma yok kuralı). marginLeft translateX(-50%)'den önce uygulanır.
    const pr = pop.getBoundingClientRect();
    const wr = plot.getBoundingClientRect();
    const shift = pr.left < wr.left ? wr.left - pr.left
      : pr.right > wr.right ? wr.right - pr.right : 0;
    if (shift) pop.style.marginLeft = Math.round(shift) + "px";
    pop.focus();
  }

  function closeHistPopup(restoreFocus = true) {
    const pop = document.querySelector("#prof-history .ph-pop");
    if (pop) pop.remove();
    state.histOpen = null;
    if (restoreFocus && histReturn && document.contains(histReturn)) histReturn.focus();
    histReturn = null;
  }

  // Maça atlama: maç Geçmiş ekranından zaten yüklüyse önbellekten, değilse
  // GET /matches/{id} ile çekilir (contract §3, GÖREV 10 notu).
  async function openMatchFromHistory(matchId) {
    closeHistPopup(false);
    const cached = state.matches.find(m => m.id === matchId);
    if (cached) { openMatchDetail(cached, "profile"); return; }
    try {
      openMatchDetail(await api(`/matches/${matchId}`), "profile");
    } catch (e) {
      toast(e.message);
    }
  }

  // Popup dışına tıklama kapatır (rol pop-up'ıyla aynı desen; Esc aşağıdaki
  // ortak keydown dinleyicisinde).
  document.addEventListener("click", (e) => {
    if (state.histOpen == null) return;
    if (e.phHit) return; // GÖREV 31: en-yakın-nokta yedeği bu tıkı zaten işledi
    if (e.target.closest && e.target.closest(".ph-pop, .ph-hit")) return;
    closeHistPopup(false);
  });

  // ── 2b3) Rozet vitrini (GÖREV 11+12; katalog GÖREV 24'te 27 rozete çıktı) ──
  // Veri: GET /players/{id}/badges?include_locked=true — yanıt yalnız `key` +
  // sayısal alanlar taşır; ad ve açıklama BURADA, sözlüktedir (api_contract §2
  // "Rozetler"). Nadirlik için ayrıca GET /badges kataloğu çekilir (uç yoksa
  // gösterim sessizce atlanır — eski backend'le geriye uyumluluk).
  // Sıra contract'ta SABİT katalog sırasıdır; yine de burada katalog sırasına göre
  // dizilir (ileri sürüm backend'i sırayı değiştirirse vitrin bozulmasın diye).
  // Bilinmeyen anahtar SESSİZCE atlanır: backend yeni rozet eklediğinde eski UI
  // "profile.badge_xxx" anahtar adını ekrana yazmaz.
  //
  // İkon emoji değil, satır içi SVG'dir (tema rengini currentColor ile alır,
  // platformdan platforma değişmez). Renk tek başına anlam taşımaz: rozet adı
  // her kartçıkta yazılıdır, açıklama da ekran okuyucuya .pb-sr ile verilir.
  // GÖREV 23: roulette_complete / roulette_winner / gambler katalog sırasının
  // SONUNDADIR (api_contract §2 — status='roulette' maçlardan türetilen tek üçlü).
  //
  // BU LİSTENİN SIRASI DONDURULMUŞTUR: dizideki konum + 1 = rozetin katalog
  // ID'sidir (badges/rozetler.md) ve madalyon görsel dosyasının adıdır. Yeni
  // rozet SONA eklenir, araya girmez — aksi hâlde tüm görseller kayar.
  const BADGE_KEYS = [
    "mvp", "vision", "damage", "cs_per_min", "gold", "role_duel",
    "role_record", "pr_perf", "pr_damage",
    "kill_20", "kda_10", "deathless", "comeback", "tragic_hero", "marathon_5",
    "win_streak_3", "lose_streak_3", "bench_2",
    "nemesis_6", "duo_6",
    "versatile", "veteran_10", "veteran_20", "veteran_50",
    "roulette_complete", "roulette_winner", "gambler",
    // ID 28 (GÖREV 24, Teoman 2026-08-19): katalog SONUNA eklendi — sıra
    // dondurulmuş olduğu için yeni rozet araya GİRMEZ (görsel dosya adları
    // dizideki konuma bağlı).
    "perfect_quad",
  ];
  // ID↔key eşlemesi TEK yerde: görsel dosya adı buradan türer, manifest yoktur.
  const badgeId = (key) => BADGE_KEYS.indexOf(key) + 1;

  // Nötr gri kalan (kıracak vurgusu olmayan) esprili rozetler.
  const BADGE_MUTED = ["bench_2", "lose_streak_3"];
  // Kademe ALTI SEVİYE (api_contract §2 "Kademe — ALTI SEVİYE", Teoman 2026-08-19).
  // Sıra ARTAN'dır: dizideki konum = kademe rütbesi (vitrin seçimi ve "bir üst
  // kademe" hesabı bu sıradan okunur). `stellar` en üstte ve AYRICALIKLIDIR
  // (gökkuşağı/CD kırınımı çerçevesi — style.css `.pb-t-stellar`).
  const BADGE_TIERS = ["bronze", "silver", "gold", "platinum", "diamond", "stellar"];

  // 24×24 viewBox, tek renk çizgi grafikleri (pb-fill sınıfı dolu parçalar için).
  const BADGE_ICONS = {
    mvp: `<path class="pb-fill" d="M12 3.2l2.6 5.4 5.9.9-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9-4.3-4.1 5.9-.9z"/>`,
    vision: `<path d="M2.5 12s3.6-5.5 9.5-5.5S21.5 12 21.5 12s-3.6 5.5-9.5 5.5S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.6"/>`,
    damage: `<circle cx="12" cy="12" r="3.2"/><path d="M12 2.6v3.5M12 17.9v3.5M2.6 12h3.5M17.9 12h3.5M5.4 5.4l2.5 2.5M16.1 16.1l2.5 2.5M18.6 5.4l-2.5 2.5M7.9 16.1l-2.5 2.5"/>`,
    cs_per_min: `<circle cx="12" cy="12" r="8.6"/><path d="M12 6.8v5.4l3.4 2"/>`,
    gold: `<ellipse cx="12" cy="6.4" rx="7.4" ry="2.9"/><path d="M4.6 6.4v5c0 1.6 3.3 2.9 7.4 2.9s7.4-1.3 7.4-2.9v-5"/><path d="M4.6 11.4v5c0 1.6 3.3 2.9 7.4 2.9s7.4-1.3 7.4-2.9v-5"/>`,
    // GÖREV 24 — yeni sınıflar: rol düellosu (çapraz kılıçlar), rekor kırma
    // (bayrak / zirve / şimşek), anlatısal (kurukafa, mücevher, gece), kara seri
    // (yağmur bulutu), ilişkisel (hedef tahtası, iki figür).
    role_duel: `<path d="M5.2 5.2l8.4 8.4M18.8 5.2l-8.4 8.4"/><path class="pb-fill" d="M3.4 18.6l3.6-3.6 1.8 1.8-3.6 3.6zM20.6 18.6l-3.6-3.6-1.8 1.8 3.6 3.6z"/>`,
    role_record: `<path d="M6.4 20.6V4"/><path d="M6.4 5.2h11l-2.4 3.6 2.4 3.6h-11z"/>`,
    pr_perf: `<path d="M2.6 19.4l6.2-9.4 3.3 4.4 2.5-3.3 6.8 8.3z"/><path d="M12 3.2v4.4"/><path class="pb-fill" d="M12 3.2l4 1.5-4 1.5z"/>`,
    pr_damage: `<path class="pb-fill" d="M13.6 2.6L5.4 13.8h4.9l-1.5 7.6 8.4-11.4h-5z"/>`,
    kill_20: `<path d="M12 3.2c-3.8 0-6.8 2.9-6.8 6.6 0 2.2 1.1 3.6 1.9 4.6.5.6.7 1 .7 1.8v1.2h8.4v-1.2c0-.8.2-1.2.7-1.8.8-1 1.9-2.4 1.9-4.6 0-3.7-3-6.6-6.8-6.6z"/><circle class="pb-fill" cx="9.6" cy="10.2" r="1.3"/><circle class="pb-fill" cx="14.4" cy="10.2" r="1.3"/><path d="M8.8 20.6h6.4"/>`,
    kda_10: `<path d="M12 3.2l8.4 5.6-8.4 12L3.6 8.8z"/><path d="M3.6 8.8h16.8M12 3.2L8.6 8.8 12 20.8l3.4-12z"/>`,
    deathless: `<path d="M12 2.8l7.4 2.7v6c0 4.4-3 8-7.4 9.7-4.4-1.7-7.4-5.3-7.4-9.7v-6z"/><path d="M8.8 12.1l2.3 2.3 4.1-4.5"/>`,
    comeback: `<path d="M4.8 19.5V13a5.6 5.6 0 0 1 11.2 0v6.5"/><path d="M12.4 16.3l3.6 3.4 3.6-3.4"/>`,
    tragic_hero: `<path d="M6.4 3.8c2.6.5 4.5 2.2 5.6 4.8 1.1-2.6 3-4.3 5.6-4.8"/><path d="M12 9.4v8.4"/><path class="pb-fill" d="M12 21.2l-3.2-3.6h6.4z"/>`,
    marathon_5: `<path d="M15.4 3.4a8.4 8.4 0 1 0 4.9 12.5A9 9 0 0 1 15.4 3.4z"/><circle class="pb-fill" cx="17.8" cy="6.6" r="1"/><circle class="pb-fill" cx="20.4" cy="10.4" r="0.8"/>`,
    win_streak_3: `<path d="M12 21c3.5 0 6-2.4 6-5.6 0-4.2-4.1-5.9-3.3-11.4-2.9 1.2-5.2 4-5.2 6.4 0 1.2.4 2 .4 2S8.1 11.6 7 10c-.6 1.2-1 2.9-1 4.6C6 18.3 8.5 21 12 21z"/>`,
    lose_streak_3: `<path d="M7.2 14.4a3.6 3.6 0 0 1 .4-7.2 5 5 0 0 1 9.4 1.2 3 3 0 0 1-.6 6z"/><path d="M8.6 17.2l-1 3M12 17.2l-1 3M15.4 17.2l-1 3"/>`,
    bench_2: `<path d="M3.6 9.6h16.8M3.6 13.1h16.8"/><path d="M5.8 13.1v6.1M18.2 13.1v6.1M5.8 9.6V5.4M18.2 9.6V5.4"/>`,
    nemesis_6: `<circle cx="12" cy="12" r="8.6"/><circle cx="12" cy="12" r="4.4"/><circle class="pb-fill" cx="12" cy="12" r="1.5"/>`,
    duo_6: `<circle cx="9" cy="9.2" r="2.9"/><circle cx="16.4" cy="11" r="2.3"/><path d="M3.6 19.8c.6-2.7 2.8-4.5 5.4-4.5s4.8 1.8 5.4 4.5"/><path d="M15.6 15.4c2.1.3 3.8 1.9 4.3 4.1"/>`,
    versatile: `<path d="M12 3.1l8.6 6.2-3.3 10.1H6.7L3.4 9.3z"/><circle class="pb-fill" cx="12" cy="12" r="1.7"/>`,
    veteran_10: `<path d="M4.8 15.2L12 9l7.2 6.2"/>`,
    veteran_20: `<path d="M4.8 12.4L12 6.2l7.2 6.2M4.8 18L12 11.8l7.2 6.2"/>`,
    veteran_50: `<path d="M4.8 10.2L12 4l7.2 6.2M4.8 15L12 8.8l7.2 6.2M4.8 19.8L12 13.6l7.2 6.2"/>`,
    roulette_complete: `<circle cx="12" cy="12" r="8.6"/><circle cx="12" cy="12" r="2.4"/><path d="M12 3.4v6.2M12 14.4v6.2M3.4 12h6.2M14.4 12h6.2M5.9 5.9l4.4 4.4M18.1 18.1l-4.4-4.4M18.1 5.9l-4.4 4.4M5.9 18.1l4.4-4.4"/>`,
    roulette_winner: `<circle cx="12" cy="12" r="8.6"/><path class="pb-fill" d="M12 7.4l1.4 2.9 3.2.5-2.3 2.2.5 3.2-2.8-1.5-2.8 1.5.5-3.2-2.3-2.2 3.2-.5z"/>`,
    gambler: `<rect x="4.5" y="4.5" width="15" height="15" rx="3.2"/><circle class="pb-fill" cx="8.7" cy="8.7" r="1.3"/><circle class="pb-fill" cx="15.3" cy="8.7" r="1.3"/><circle class="pb-fill" cx="12" cy="12" r="1.3"/><circle class="pb-fill" cx="8.7" cy="15.3" r="1.3"/><circle class="pb-fill" cx="15.3" cy="15.3" r="1.3"/>`,
    // Kusursuz Dörtlük (ID 28): dört köşesi de dolu bir dörtlü — dört bileşenin
    // (MVP + hasar + gold + CS) AYNI maçta birden tamamlanması.
    perfect_quad: `<rect x="3.6" y="3.6" width="7.4" height="7.4" rx="1.4"/><rect x="13" y="3.6" width="7.4" height="7.4" rx="1.4"/><rect x="3.6" y="13" width="7.4" height="7.4" rx="1.4"/><rect x="13" y="13" width="7.4" height="7.4" rx="1.4"/><path class="pb-fill" d="M5.4 5.4h3.8v3.8H5.4zM14.8 5.4h3.8v3.8h-3.8zM5.4 14.8h3.8v3.8H5.4zM14.8 14.8h3.8v3.8h-3.8z"/>`,
  };

  // ── Madalyon silueti (GÖREV 24-fix, tasarım K2-2 birebir) ──────
  // Rozet artık "yuvarlak köşeli kart" değil MADALYONDUR: sekizgen plaka
  // (altın kenar) + merkeze giden faset çizgileri + iç halka + ortada rozetin
  // simgesi. Geometri mockup'tan birebir alındı (512×512 viewBox).
  // Simge yolları 24'lük viewBox'ta çizilidir (BADGE_ICONS); iç halkanın içine
  // ortalanarak ölçeklenir: 24 × 9.17 ≈ 220 birim, 146..366 aralığı, merkez 256.
  // Çizgi kalınlıkları da bu ölçekle büyür (görsel oran eski 24'lük kutuyla aynı).
  const MEDAL_PLATE = "M256 22 418 96 492 258 418 420 256 494 94 420 20 258 94 96Z";
  const MEDAL_FACET = "M256 22 256 258M418 96 256 258M492 258 256 258M418 420 256 258" +
    "M256 494 256 258M94 420 256 258M20 258 256 258M94 96 256 258";
  const MEDAL_RING = "M256 74 380 130 436 258 380 386 256 442 132 386 76 258 132 130Z";
  const badgeIcon = (key) =>
    `<svg class="pb-icon" viewBox="0 0 512 512" aria-hidden="true" focusable="false">` +
    `<path class="pb-plate" d="${MEDAL_PLATE}"/>` +
    `<path class="pb-facet" d="${MEDAL_FACET}"/>` +
    `<path class="pb-ring" d="${MEDAL_RING}"/>` +
    `<g class="pb-gl" transform="translate(146 146) scale(9.17)">${BADGE_ICONS[key] || ""}</g>` +
    `</svg>`;

  // Çarpan madeni (Teoman'ın açık isteği: "çarpan rahatça görülebilsin"):
  // madalyonun sağ alt köşesinden DIŞA taşan yuvarlak pirinç sayaç. Plakanın
  // dışına taşırılır ki gerçek PNG geldiğinde madalyonun üstünü kapatmasın.
  // "×" işareti ayrı bir katmandır (sayı ile yarışmasın); erişilebilir metin
  // sözlükten gelir (aria-label), görünen kısım salt biçimdir.
  const badgeCoin = (n) =>
    `<span class="pb-coin" role="img" aria-label="${esc(t("profile.badge_count_aria", { n }))}">` +
    `<i aria-hidden="true">&times;</i><b>${n}</b></span>`;

  // ── Madalyon görsel hattı (GÖREV 24, "ucu açık") ───────────────
  // Rozet görselleri SONRADAN, teker teker eklenir: `webui/assets/badges/<ID>.png`
  // (`.webp` de denenir). Kod/liste/manifest güncellemesi GEREKMEZ — dosyanın
  // varlığı ÇALIŞMA ANINDA anlaşılır: <img> yüklenirse madalyon simgenin üstüne
  // biner, yüklenemezse img DOM'dan kaldırılır ve altındaki SVG simge kalır
  // (dd- varlık katmanındaki "yer tutucu altta, görsel üstte" deseninin aynısı;
  // kırık görsel imkânsız, kullanıcıya hata gösterilmez, konsola BİZ yazmayız).
  //
  // Sonuç oturum boyunca ID başına ÖNBELLEKLENİR: aynı profil yeniden çizilince
  // (dil değişimi, geri gelme) olmayan dosya bir daha istenmez. İki uzantı da
  // denendikten sonra ID `null` işaretlenir; başarılı uzantı bir sonraki rozette
  // İLK deneme olur (hepsi .webp ise tek istek yeter).
  const BADGE_IMG_DIR = "assets/badges/";
  const BADGE_IMG_EXT = ["png", "webp"];   // sıra: rozetler.md önerisi .png
  let badgeImgPref = 0;                    // son BAŞARILI uzantının indeksi
  const badgeImgSeen = new Map();          // ID -> çalışan src | null (ikisi de yok)

  function badgeImgHtml(id) {
    if (!id) return "";
    const known = badgeImgSeen.get(id);
    if (known === null) return "";          // bu oturumda denendi, dosya yok
    const src = known || BADGE_IMG_DIR + id + "." + BADGE_IMG_EXT[badgeImgPref];
    return `<img class="pb-img" alt="" src="${esc(src)}" data-bid="${id}"` +
      (known ? ` data-known="1"` : ` data-tried="${BADGE_IMG_EXT[badgeImgPref]}"`) + `>`;
  }

  function badgeImgFail(img) {
    const id = Number(img.dataset.bid);
    // Daha önce YÜKLENMİŞ bir dosya düştüyse (geçici hata) işaretleme yapılmaz:
    // yalnız bu çizimde simgeye düşülür, dosya "yok" sayılmaz.
    if (img.dataset.known === "1") { img.remove(); return; }
    const tried = (img.dataset.tried || "").split(",").filter(Boolean);
    const next = BADGE_IMG_EXT.filter(x => tried.indexOf(x) === -1)[0];
    if (!next) { badgeImgSeen.set(id, null); img.remove(); return; }
    img.dataset.tried = tried.concat(next).join(",");
    img.setAttribute("src", BADGE_IMG_DIR + id + "." + next);
  }

  function badgeImgOk(img) {
    const id = Number(img.dataset.bid);
    const src = img.getAttribute("src");
    badgeImgSeen.set(id, src);
    const i = BADGE_IMG_EXT.indexOf(String(src).split(".").pop());
    if (i !== -1) badgeImgPref = i;
    const medal = img.closest(".pb-medal");
    if (medal) medal.classList.add("pb-has-img");
  }

  function badgeBindImages(root) {
    root.querySelectorAll(".pb-img").forEach(img => {
      img.addEventListener("error", () => badgeImgFail(img));
      img.addEventListener("load", () => badgeImgOk(img));
      // Dinleyici bağlanmadan önce sonuçlanmış olabilir (önbellek).
      if (img.complete) {
        if (img.naturalWidth === 0) badgeImgFail(img); else badgeImgOk(img);
      }
    });
  }

  // ── Rozet kataloğu (GET /badges) — nadirlik göstergesi ─────────
  // Global ve oyuncudan bağımsız: oturumda BİR kez çekilir. Uç yoksa (eski
  // backend) null kalır ve nadirlik satırı hiç basılmaz; yeniden denenmez.
  let badgeCat = null;
  let badgeCatTried = false;

  async function fetchBadgeCatalog() {
    if (badgeCatTried) return badgeCat;
    badgeCatTried = true;
    try {
      badgeCat = await api("/badges");
    } catch (err) {
      badgeCat = null;
    }
    return badgeCat;
  }

  const badgeCatEntry = (key) => {
    const rows = badgeCat && Array.isArray(badgeCat.badges) ? badgeCat.badges : [];
    return rows.filter(x => x && x.key === key)[0] || null;
  };

  // Yanıttaki rozetler → KAZANILMIŞLAR önce, ardından İLERLEMESİ BAŞLAMIŞ
  // kilitliler; her grup katalog sırasında, tanınmayan anahtarlar atılmış.
  // Kazanılmamış rozetler vitrinde LİSTELENMEZ (Teoman kararı, GÖREV 24-fix):
  // yalnızca `progress` var VE `progress.current > 0` olan kilitliler görünür
  // (ör. "Demirbaş 22/50"). progress yoksa (maç-anı koşullu sınıflar) ya da
  // current 0 ise ("Kumarbaz 0/5") kart hiç basılmaz. include_locked=true
  // isteği KALIR — bu filtre istemcide uygulanır (backend'den ilerlemeli
  // kilitliler yine gelmesi gerektiği için).
  function badgeList() {
    const raw = (state.badges && state.badges.badges) || [];
    return raw
      .filter(b => b && BADGE_KEYS.indexOf(b.key) !== -1)
      .filter(badgeVisible)
      .sort((a, b) =>
        (badgeLocked(a) ? 1 : 0) - (badgeLocked(b) ? 1 : 0) ||
        BADGE_KEYS.indexOf(a.key) - BADGE_KEYS.indexOf(b.key));
  }

  // count: 0 kayıt = KİLİTLİ (yalnız include_locked=true iken gelir).
  const badgeLocked = (b) => !(Number(b.count) > 0);
  // Kazanılmış rozet her zaman görünür; kilitli rozet YALNIZCA ilerlemesi
  // başlamışsa (progress.current > 0) görünür. badgeProgress() zaten
  // current/target'ı sayıya çevirip target > 0 şartını uygular; current 0
  // dahil geçerli bir progress objesi döner, bu yüzden c > 0 burada ayrıca
  // kontrol edilir (Number(null)===0 tuzağı badgeProgress içinde çözülmüştür).
  const badgeVisible = (b) => {
    if (!badgeLocked(b)) return true;
    const p = badgeProgress(b);
    return !!p && p.c > 0;
  };
  const badgeCount = (b) => (typeof b.count === "number" && b.count > 1 ? b.count : 0);
  // DİKKAT: Number(null) === 0 — bu yüzden null/undefined ayrıca süzülür, yoksa
  // kilitli rozette maç kimliği "#0" olarak görünürdü.
  const numOrNull = (v) =>
    v == null || v === "" || !Number.isFinite(Number(v)) ? null : Number(v);
  // last_match_id kazanılmış rozette doludur; count: 0 kayıtlarda null → satır düşer.
  const badgeLast = (b) => {
    const id = numOrNull(b.last_match_id);
    return id == null ? "" : t("profile.badge_last", { id });
  };
  // best_match_id yalnız ölçülebilir sınıflarda (rekor/rol/kişisel) doludur.
  const badgeBestId = (b) => numOrNull(b.best_match_id);
  const badgeBest = (b) => {
    const id = badgeBestId(b);
    if (id == null) return "";
    const v = numOrNull(b.best_value);
    // best_value sınıfa göre ölçek değiştirir (oran 1.62 · vizyon 44 · hasar
    // 30969): büyük değerlerde 2 ondalık gürültüdür, tam sayıya yuvarlanır.
    return v == null
      ? t("profile.badge_best", { id })
      : t("profile.badge_best_value",
        { id, v: Math.abs(v) >= 100 ? String(Math.round(v)) : num2(v) });
  };
  const badgeTier = (b) =>
    BADGE_TIERS.indexOf(b.tier) !== -1 ? b.tier : null;
  // Kademeli rozette bir üst kademenin ADI (altında yoktur).
  const badgeNextTier = (b) => {
    const i = BADGE_TIERS.indexOf(badgeTier(b));
    return i >= 0 && i + 1 < BADGE_TIERS.length ? BADGE_TIERS[i + 1] : null;
  };
  // Vitrin sıralaması için kademe rütbesi; kademesiz rozet -1 (en sonda).
  const badgeTierRank = (b) => BADGE_TIERS.indexOf(badgeTier(b));

  // stellar_quest (api_contract §2, Teoman 2026-08-19): `stellar` ORANLA
  // kazanılmaz — elmas eşiği + o rozeti ARDIŞIK 3 valid maçta kazanma görevi.
  // Alan gelmiyorsa (eski backend) null döner ve baloncuk satırı SESSİZCE atlanır.
  const badgeQuest = (b) => {
    const q = b && b.stellar_quest;
    if (!q) return null;
    const target = numOrNull(q.target), best = numOrNull(q.best);
    if (target == null || target <= 0 || best == null) return null;
    return { target, best, met: q.met === true || best >= target };
  };
  const badgeProgress = (b) => {
    const p = b && b.progress;
    if (!p) return null;
    const c = numOrNull(p.current), tg = numOrNull(p.target);
    return c != null && tg != null && tg > 0 ? { c, tg } : null;
  };

  // Kademe hedefi: "Platin kademesine 3 rozet kaldı".
  // [REVİZE — Teoman, 2026-08-19] Kademe artık ORAN DEĞİL KÜMÜLATİF SAYAÇTIR ve
  // ASLA DÜŞMEZ; hedef de oran değil SAYAÇTIR (oran ifadesi "boğucu ve itici"
  // bulundu, sayaç somut ve motive edici). Eşikler BURADA YAZILI DEĞİL — sayı
  // backend'in `next_tier_count`'undan gelir (`next_tier_rate` KALDIRILDI).
  // ELMASTA sayaç hedefi YOKTUR (next_tier_count null): sıradaki basamak sayaçla
  // değil GÖREVLE açılır → onun yerine görev satırı basılır (badgeQuestText).
  function badgeTierTargetText(b) {
    const next = numOrNull(b.next_tier_count);
    if (next == null) return "";
    const have = numOrNull(b.count) || 0;
    const left = next - have;
    if (left <= 0) return "";
    // Kilitli kademeli rozette tier null'dır: sıradaki basamak ilk kademedir.
    const name = badgeNextTier(b) || (badgeTier(b) == null ? BADGE_TIERS[0] : null);
    if (!name) return "";
    return t("profile.badge_tier_next",
      { tier: t("profile.badge_tier_" + name), n: left });
  }

  // Stellar görev satırı: elmasta "Stellar görevi: 3 maç üst üste — en iyi serin
  // 2/3", stellar'da "Stellar görevi tamamlandı". Alt kademelerde (oran hedefi
  // hâlâ anlamlı) ve alan yoksa hiç basılmaz.
  function badgeQuestText(b) {
    const q = badgeQuest(b);
    if (!q) return "";
    const tier = badgeTier(b);
    if (tier === "stellar") return t("profile.badge_quest_done");
    if (tier !== "diamond") return "";
    return t("profile.badge_quest", { tg: q.target, best: q.best });
  }

  // Nadirlik: GET /badges kataloğundaki holders / holders_pct. Uç yoksa "".
  function badgeHoldersText(key) {
    const row = badgeCatEntry(key);
    if (!row) return "";
    const n = numOrNull(row.holders);
    if (n == null) return "";
    if (n <= 0) return t("profile.badge_holders_none");
    const size = numOrNull(badgeCat.roster_size);
    const given = numOrNull(row.holders_pct);
    const pct = given != null ? given : (size != null && size > 0 ? (n / size) * 100 : null);
    return pct == null ? t("profile.badge_holders", { n, p: "?" })
      : t("profile.badge_holders", { n, p: pct.toFixed(1) });
  }

  // ── Profil vitrini (api_contract §2 "Profil vitrini", GÖREV 24) ─
  // Seçim ölçütü artık "EN NADİR 3" DEĞİL, **EN YÜKSEK KADEMELİ 3** rozettir
  // (Teoman'ın mentalitesi: "sayfayı açan kişi raf gibi duran Elmas/Stellar
  // rozetleri görüp oyuncunun iyi olduğunu anlamalı"). Sıra:
  //   kademe rütbesi BÜYÜK (stellar > … > bronze; kademesizler en sonda)
  //   → holders_pct KÜÇÜK (grupta daha az kişide) → count BÜYÜK → katalog sırası.
  // Kilitli rozet vitrine GİRMEZ. Katalog ucu yoksa nadirlik bilinmez: o rozet
  // eşitlik kırılımında en sona düşer (101 > her yüzde), sıra yine deterministiktir.
  const SHOWCASE_N = 3;
  const badgeHoldersPct = (key) => {
    const row = badgeCatEntry(key);
    if (!row) return 101;
    const v = numOrNull(row.holders_pct);
    return v == null ? 101 : v;
  };
  function badgeShowcase() {
    const raw = (state.badges && state.badges.badges) || [];
    return raw
      .filter(b => b && BADGE_KEYS.indexOf(b.key) !== -1 && !badgeLocked(b))
      .sort((a, b) =>
        badgeTierRank(b) - badgeTierRank(a) ||
        badgeHoldersPct(a.key) - badgeHoldersPct(b.key) ||
        Number(b.count) - Number(a.count) ||
        BADGE_KEYS.indexOf(a.key) - BADGE_KEYS.indexOf(b.key))
      .slice(0, SHOWCASE_N);
  }

  // Ekran okuyucu metni (görsel baloncuk aria-hidden'dır: aynı bilgi düğmenin
  // erişilebilir adına girer). Vitrin ve kuyruk AYNI metni kullanır.
  function badgeSrText(b) {
    const locked = badgeLocked(b);
    const tier = locked ? null : badgeTier(b);
    const prog = badgeProgress(b);
    const n = badgeCount(b);
    return [
      t("profile.badge_" + b.key + "_desc"),
      locked ? t("profile.badge_locked") : "",
      tier ? t("profile.badge_tier_aria", { tier: t("profile.badge_tier_" + tier) }) : "",
      n ? t("profile.badge_count_aria", { n }) : "",
      locked && prog ? t("profile.badge_progress_aria", { c: prog.c, tg: prog.tg }) : "",
      locked ? "" : badgeTierTargetText(b),
      locked ? "" : badgeQuestText(b),
      locked ? "" : badgeBest(b),
      locked ? "" : badgeLast(b),
    ].filter(Boolean).join(" ");
  }

  // "En iyi an" çipi: düğmenin İÇİNDE olamaz (button içinde button geçersizdir),
  // hücreye kardeş olarak biner. Vitrinde de aynı çip kullanılır.
  // Konseptte madalyonun üstünde yüzen bir çip YOKTUR: bağlantı sütunun
  // ALTINDA, noktalı alt çizgili küçük bir satır olarak durur (nadirlik
  // yüzdesinin kaldırılmasıyla boşalan yere oturur).
  const badgeGoChip = (id) =>
    `<button type="button" class="pb-go" data-match="${id}"
       title="${esc(t("profile.badge_best_go", { id }))}"
       aria-label="${esc(t("profile.badge_best_go", { id }))}">#${id}</button>`;

  // ── Vitrin madalyonu (büyük) ───────────────────────────────────
  // Kaidenin ortasındaki 3 rozet. Farklar (Teoman düzeltmeleri 3 ve 4):
  //   · "EN NADİR 1/2/3" sıra etiketi YOK,
  //   · "grupta %X kişide" nadirlik satırı YOK (baloncuğa taşındı),
  //   · ÇARPAN (×N) madalyonun köşesine oturan pirinç sayaç madeni olarak
  //     BELİRGİN okunur (kaç kez kazanıldığı birincil bilgidir).
  // DOM sırası RÜTBE sırasıdır (ekran okuyucu 1-2-3 duyar); en iyisinin ortada
  // ve yükseltilmiş durması yalnız CSS `order`/`transform` işidir.
  function badgeBigCard(b) {
    const id = badgeId(b.key);
    const tier = badgeTier(b);
    const n = typeof b.count === "number" && b.count > 0 ? b.count : 0;
    const bestId = badgeBestId(b);
    const cls = ["pb-big"];
    if (tier) cls.push("pb-t-" + tier);
    else if (BADGE_MUTED.indexOf(b.key) !== -1) cls.push("pb-bench");
    return `<div class="pb-big-cell">
      <button type="button" class="${cls.join(" ")}" data-key="${b.key}">
        <span class="pb-glow">
          <span class="pb-medal pb-medal-lg">${badgeIcon(b.key)}${badgeImgHtml(id)}</span>
          ${n ? badgeCoin(n) : ""}
        </span>
        <span class="pb-name pb-big-name">${t("profile.badge_" + b.key)}</span>
        ${tier ? `<span class="pb-tier" aria-hidden="true">${t("profile.badge_tier_" + tier)}</span>` : ""}
        <span class="pb-sr">${badgeSrText(b)}</span>
      </button>
      ${bestId != null ? badgeGoChip(bestId) : ""}
    </div>`;
  }

  function badgeCard(b) {
    const id = badgeId(b.key);
    const locked = badgeLocked(b);
    const tier = locked ? null : badgeTier(b);
    // Kademe rengi kartın çerçevesini/ışımasını belirler (AYRI GÖRSEL YOK —
    // Teoman kararı); kademesiz esprili rozetler nötr gri kalır.
    const cls = ["pb-card"];
    if (locked) cls.push("pb-locked");
    if (tier) cls.push("pb-t-" + tier);
    else if (!locked && BADGE_MUTED.indexOf(b.key) !== -1) cls.push("pb-bench");
    const n = badgeCount(b);
    const prog = badgeProgress(b);
    const bestId = locked ? null : badgeBestId(b);
    const pct = prog ? Math.max(0, Math.min(100, (prog.c / prog.tg) * 100)) : 0;
    // .pb-cell sarmalayıcı: "en iyi maça git" çipi düğmenin İÇİNDE olamaz
    // (button içinde button geçersizdir), kartın köşesine kardeş olarak biner.
    // Kuyruktaki madalyon da vitrinle AYNI silueti taşır (mockup'ta da öyle);
    // çarpan burada da madenin küçük halidir, kartın dibindeki metin satırı değil.
    return `<div class="pb-cell">
      <button type="button" class="${cls.join(" ")}" data-key="${b.key}">
        <span class="pb-glow">
          <span class="pb-medal">${badgeIcon(b.key)}${badgeImgHtml(id)}</span>
          ${n ? badgeCoin(n) : ""}
        </span>
        <span class="pb-name">${t("profile.badge_" + b.key)}</span>
        ${tier ? `<span class="pb-tier" aria-hidden="true">${t("profile.badge_tier_" + tier)}</span>` : ""}
        ${locked && prog ? `<span class="pb-prog" aria-hidden="true">
             <span class="pb-bar"><span class="pb-bar-fill" style="width:${pct.toFixed(1)}%"></span></span>
             <span class="pb-prog-txt">${t("profile.badge_progress", { c: prog.c, tg: prog.tg })}</span>
           </span>` : ""}
        <span class="pb-sr">${badgeSrText(b)}</span>
      </button>
      ${bestId != null ? badgeGoChip(bestId) : ""}
    </div>`;
  }

  let badgeOpen = null;   // tooltip'i açık olan kartçık düğümü
  let p2BadgesOpen = false; // profil kalıbı: rozet kuyruğu açık mı (varsayılan: ilk 12)
  const P2_BADGE_LIM = 12;

  function renderBadges() {
    const sec = $("#prof-badges");
    const plinth = $("#prof-showcase");
    if (!sec) return;
    badgeOpen = null;
    // Uç yoksa/düştüyse bölüm hiç görünmez (profilin kalanı etkilenmez).
    if (!state.badges) {
      sec.hidden = true;
      sec.innerHTML = "";
      if (plinth) plinth.innerHTML = "";
      return;
    }
    sec.hidden = false;

    const list = badgeList();
    // Vitrin: en yüksek kademeli 3 rozet kaidenin ortasına. Kuyrukta TEKRAR
    // listelenmezler (aynı rozeti iki kez göstermek raf hissini bozardı).
    const top = badgeShowcase();
    const topKeys = top.map(x => x.key);
    if (plinth) {
      plinth.innerHTML = top.map(badgeBigCard).join("");
      badgeBindImages(plinth);
      badgeBindCards(plinth, top);
    }
    // Bölüm başlığı konseptin .sec-hd kabuğudur: solda başlık, sağda not.
    const head = (note) =>
      `<div class="k2-sec-hd"><h3>${
        t(topKeys.length ? "profile.badges_rest_title" : "profile.badges_title")}</h3>` +
      (note ? `<span class="k2-note">${note}</span>` : "") + `</div>`;
    if (!list.length) {
      sec.innerHTML = head("") + `<p class="ps-empty">${t("profile.badges_empty")}</p>`;
      return;
    }
    // Özet satırı vitrin/kuyruk ayrımından BAĞIMSIZDIR: n = kazanılmış sayısı,
    // total = katalog toplamı (görünen kart sayısı değil).
    const earned = list.filter(x => !badgeLocked(x)).length;
    const sum = t("profile.badges_summary",
      { n: earned, total: BADGE_KEYS.length });
    const rest = list.filter(x => topKeys.indexOf(x.key) === -1);
    // Kuyruğun altındaki kural notu (konsept: .gate): kilitli rozetlerin neden
    // eksik göründüğünü açıklar — kazanılmamış ve ilerlemesi başlamamış rozet
    // hiç listelenmez (Teoman kararı, GÖREV 24-fix).
    const fold = rest.length > P2_BADGE_LIM;
    sec.innerHTML = head(sum) +
      (rest.length ? `<div class="pb-grid${fold && !p2BadgesOpen ? " pb-collapsed" : ""}">${rest.map(badgeCard).join("")}</div>` : "") +
      (fold ? `<button type="button" class="cp-btn p2-more" data-p2="badges" aria-expanded="${p2BadgesOpen}">` +
        `${t(p2BadgesOpen ? "profile.p2_badges_less" : "profile.p2_badges_all", { n: rest.length })}</button>` : "") +
      (!fold || p2BadgesOpen ? `<p class="k2-gate">${t("profile.badges_gate")}</p>` : "");
    const p2tg = sec.querySelector('[data-p2="badges"]');
    if (p2tg) p2tg.addEventListener("click", () => { p2BadgesOpen = !p2BadgesOpen; renderBadges(); });
    badgeBindImages(sec);
    badgeBindCards(sec, rest);
  }

  // Baloncuk tetikleyicileri (GÖREV 24 düzeltme 6): HOVER, DOKUNMA (click) ve
  // KLAVYE ODAĞI — üçü de açar. Vitrindeki büyük madalyonlar ile kuyruktaki
  // kartçıklar aynı bağlayıcıyı kullanır, davranış tek yerde tanımlıdır.
  // Tıklama ve odak AÇAR (kapatmaz): fare tıklamasında odak+tık ard arda gelir,
  // "toggle" olsaydı baloncuk açılıp hemen kapanırdı. Fare çıkışında yalnız
  // odak kartta DEĞİLSE kapanır (klavye kullanıcısının kutusu fareyle silinmesin).
  function badgeBindCards(root, list) {
    root.querySelectorAll(".pb-card, .pb-big").forEach(card => {
      const b = list.filter(x => x.key === card.dataset.key)[0];
      card.addEventListener("mouseenter", () => openBadgeTip(card, b));
      card.addEventListener("mouseleave", () => {
        if (badgeOpen === card && document.activeElement !== card) closeBadgeTip();
      });
      card.addEventListener("click", () => openBadgeTip(card, b));
      card.addEventListener("focus", () => openBadgeTip(card, b));
      card.addEventListener("blur", () => { if (badgeOpen === card) closeBadgeTip(); });
    });
    // "En iyi an" çipi: maç detayına atlama deseni tarihçe grafiğiyle aynıdır
    // (önbellekte varsa oradan, yoksa GET /matches/{id}).
    root.querySelectorAll(".pb-go").forEach(go => {
      go.addEventListener("click", () => {
        closeBadgeTip();
        openMatchFromHistory(Number(go.dataset.match));
      });
    });
  }

  function openBadgeTip(card, b) {
    if (!card || !b || badgeOpen === card) return;
    closeBadgeTip();
    closeRoleRank(false); // aynı anda tek kutu: rol sıralaması penceresi kapanır
    const locked = badgeLocked(b);
    const prog = badgeProgress(b);
    const tier = locked ? null : badgeTier(b);
    const n = badgeCount(b);
    // İçerik (Teoman düzeltmeleri 4 ve 6): ad + ×N başlıkta, sonra açıklama,
    // sonra kademe + oran/görev → ilerleme → NADİRLİK ("grupta 7 kişide" —
    // kartın üstünde YAZMAZ, buraya taşındı) → en iyi an → son maç.
    const rows = [
      [tier ? t("profile.badge_tier_" + tier) : "", locked ? "" : badgeTierTargetText(b)]
        .filter(Boolean).join(" · "),
      locked ? "" : badgeQuestText(b),
      locked && prog ? t("profile.badge_progress", { c: prog.c, tg: prog.tg }) : "",
      badgeHoldersText(b.key),
      locked ? "" : badgeBest(b),
      locked ? "" : badgeLast(b),
    ].filter(Boolean);
    card.insertAdjacentHTML("beforeend",
      `<span class="pb-tip" aria-hidden="true">
         <span class="pb-tip-hd">
           <span class="pb-tip-nm">${t("profile.badge_" + b.key)}</span>
           ${n ? `<span class="pb-tip-x">${t("profile.badge_count", { n })}</span>` : ""}
         </span>
         <span>${t("profile.badge_" + b.key + "_desc")}</span>
         ${rows.map(x => `<span class="pb-tip-last">${x}</span>`).join("")}
       </span>`);
    badgeOpen = card;
    // Kenardaki kartçıkta kutu kapsayıcının dışına taşabilir: ölçüp içeri
    // çekilir (390px'de yatay taşma yok kuralı; tarihçe popup'ındaki desenin
    // aynısı). Kapsayıcı kuyrukta ızgara, vitrinde kaidenin rozet sütunudur.
    const tip = card.querySelector(".pb-tip");
    const box = card.closest(".pb-grid, .pb-plinth");
    if (!tip || !box) return;
    const tr = tip.getBoundingClientRect();
    const gr = box.getBoundingClientRect();
    const shift = tr.left < gr.left ? gr.left - tr.left
      : tr.right > gr.right ? gr.right - tr.right : 0;
    if (shift) tip.style.marginLeft = Math.round(shift) + "px";
  }

  // Esc ile kapanır; odak kartçıkta KALIR (tetikleyici zaten kartçığın kendisi).
  function closeBadgeTip() {
    document.querySelectorAll(".pb-tip").forEach(tip => tip.remove());
    badgeOpen = null;
  }

  // DOKUNMATİK: baloncuk hover'a bağımlı değildir (dokunuşta click ile açılır),
  // rozetin DIŞINA dokunmak da kapatır — parmakla açılan kutu ekranda kalmasın
  // (tarihçe künyesindeki desenin aynısı).
  document.addEventListener("click", (e) => {
    if (!badgeOpen) return;
    if (e.target.closest && e.target.closest(".pb-card, .pb-big")) return;
    closeBadgeTip();
  });

  // ── 2c) Haftanın enleri (GÖREV 2) ─────────────────────────────
  // Salt-okur ekran: GET /highlights/weekly. Contract'taki her alan null olabilir;
  // dolu kartlar tıklanabilir (profile gider), null kartlar soluk "—" olarak kalır.

  // Pencere metni: tr "5–12 Ağu arası" / en "Aug 5–12"; ay sınırını aşarsa
  // tr "29 Tem – 5 Ağu arası" / en "Jul 29 – Aug 5". Biçim sözlük anahtarındadır.
  function windowText(w) {
    const s = new Date(w.start), e = new Date(w.end);
    if (isNaN(s) || isNaN(e)) return "";
    const day = (d) => d.toLocaleDateString(uiLocale(), { day: "numeric" });
    const mon = (d) => d.toLocaleDateString(uiLocale(), { month: "short" });
    return s.getFullYear() === e.getFullYear() && s.getMonth() === e.getMonth()
      ? t("highlights.window_same", { d1: day(s), d2: day(e), m: mon(e) })
      : t("highlights.window_cross", { d1: day(s), m1: mon(s), d2: day(e), m2: mon(e) });
  }

  // ── 2d) Nemesis (GÖREV 3) ─────────────────────────────────────
  // GET /nemesis: (çift, rol) adaylarından en başa baş geçen rekabet. Ekranda
  // TÜM ZAMANLARIN çifti büyük gösterilir; weekly farklıysa tek satır not düşülür.
  // Maç kurma her zaman `active` çiftle olur — hangisi olduğu ekranda işaretlenir.
  const nemKey = (p) =>
    p ? p.role + ":" + p.players.map(x => x.player_id).sort((a, b) => a - b).join("-") : "";
  const nemPct = (c) => t("common.percent", { n: Math.round((c || 0) * 100) });
  const nemLink = (x, cls) =>
    `<button type="button" class="${cls}" data-player="${x.player_id}">${esc(x.display_name)}</button>`;
  const nemActiveBadge = () => `<span class="nem-active">${t("highlights.active_badge")}</span>`;

  // Profil kalıbı: bölüm başlığı (sağında yakınlık + etiket) + tek kart
  // (iki ad, ortada skor) + kartın alt satırında haftalık not ve maç düğmesi.
  function nemesisSection(n) {
    if (!n) return "";
    const at = n.all_time, wk = n.weekly;
    let card = "", aside = "", foot = "";
    if (!at) {
      card = `<p class="ps-empty">${t("highlights.nemesis_empty")}</p>`;
    } else {
      const [a, b] = at.players;
      aside = `<span class="k2-note">${t("highlights.close", { pct: nemPct(at.closeness) })}${
        n.active === "all_time" ? nemActiveBadge() : ""}</span>`;
      card = `<div class="nem-card">
          ${nemLink(a, "nem-who")}
          <div class="nem-mid">
            <span class="nem-role">${posIconHtml(at.role, "", "nem-ico")}${esc(roleLabel(at.role))}</span>
            <span class="nem-score">${a.wins}–${b.wins}</span>
            <span class="nem-sub">${t("highlights.encounters", { n: at.encounters })}</span>
          </div>
          ${nemLink(b, "nem-who")}
        </div>`;
      if (wk && nemKey(wk) !== nemKey(at)) {
        const [wa, wb] = wk.players;
        foot = `<p class="nem-weekly">` + t("highlights.weekly_pair", {
            a: nemLink(wa, "nem-link"),
            b: nemLink(wb, "nem-link"),
            role: esc(roleLabel(wk.role)),
            enc: t("highlights.encounters", { n: wk.encounters }),
            close: t("highlights.close", { pct: nemPct(wk.closeness) }),
          }) +
          (n.active === "weekly" ? nemActiveBadge() : "") + `</p>`;
      }
    }
    const btn = n.active
      ? `<button type="button" id="btn-nemesis-setup" class="btn-primary btn-nemesis">${t("highlights.nemesis_setup_btn")}</button>`
      : "";
    return `<section class="k2-sec nem-section"><div class="k2-sec-hd"><h3>${t("highlights.nemesis_title")}</h3>${aside}</div>` +
      `<div class="k2-card nem2">${card}` +
      (foot || btn ? `<div class="nem2-foot">${foot || "<span></span>"}${btn}</div>` : "") + `</div></section>`;
  }

  async function loadHighlights() {
    const box = $("#highlights-body");
    box.innerHTML = `<p class='empty'>${t("common.loading")}</p>`;
    try {
      // /nemesis ayrı bir uçtur: düşerse Enler ekranının kalanı çalışmaya devam etsin.
      const [h, n] = await Promise.all([
        api("/highlights/weekly"),
        api("/nemesis").catch(() => null),
        loadAssets(),   // rol simgeleri (kutu etiketleri) için; reject etmez
      ]);
      state.nemesis = n;
      const roles = h.best_by_role || {};
      // Hiç valid maç yoksa contract üç alanı da null döner → tek satır boş durum.
      if (!h.best_player && !h.rising_star && !ROLES.some(r => roles[r])) {
        box.innerHTML = `<p class='empty'>${t("highlights.empty")}</p>`;
        return;
      }
      const w = h.window || {};
      const head = windowText(w)
        ? `<div class="hl-window">` + windowText(w) +
          (w.fallback ? `<span class="hl-fb">${t("highlights.fallback_note")}</span>` : "") + `</div>`
        : "";
      const rs = h.rising_star;
      const up = rs && rs.delta >= 0;
      const bp = h.best_player;
      // Başlık kartı: solda haftanın oyuncusu (ad + puan), sağda yıldız rukisi.
      // d null ise dokunma hedefi üretilmez: <button> yerine soluk <div> çizilir.
      const half = (cls, label, d, nameCls, figHtml) => d
        ? `<button type="button" class="hl2-half ${cls}" data-player="${d.player_id}">
             <span class="k2-lbl">${label}</span>
             <span class="${nameCls}">${esc(d.display_name)}</span>
             <span class="p2-riot">${t("highlights.in_window", { n: d.matches_in_window })}</span>
             ${figHtml}
           </button>`
        : `<div class="hl2-half ${cls} hl-none"><span class="k2-lbl">${label}</span>
             <span class="${nameCls}">—</span>
             <span class="p2-riot">${t("highlights.no_window_matches")}</span></div>`;
      // Rol kutusu: etiket sözlükteki rol adıdır; d null ise o rolde pencerede kimse oynamamıştır.
      const roleTile = (role, d) => {
        const lbl = `<span class="k2-lbl hl2-rl">${posIconHtml(role, "", "hl2-ico")}${roleName(role)}</span>`;
        return d
          ? `<button type="button" class="p2-tile hl2-role" data-player="${d.player_id}">${lbl}
               <span class="p2-tv"><span class="p2-txt">${esc(d.display_name)}</span></span>
               <span class="p2-ts"><b class="hl2-sc">${num1(d.score)}</b> · ${t("common.n_matches", { n: d.matches_in_window })}</span>
             </button>`
          : `<div class="p2-tile hl2-role hl-none">${lbl}<span class="p2-tv">—</span>
               <span class="p2-ts">${t("highlights.role_not_played")}</span></div>`;
      };
      box.innerHTML = head +
        `<header class="p2-head hl2-head"><div class="p2-top">` +
          half("hl2-main", t("highlights.best_player"), bp, "p2-name",
            bp ? `<span class="p2-figs"><span class="p2-fig p2-fig-score"><b>${num1(bp.score)}</b>` +
                 `<span class="k2-lbl">${t("common.points_word")}</span></span></span>` : "") +
          half("hl2-side", t("highlights.rising_star"), rs, "hl2-nm",
            rs ? `<span class="p2-figs"><span class="p2-fig hl2-delta"><b class="delta ${up ? "up" : "down"}">${fmtDelta2(rs.delta)}</b>` +
                 `<span class="k2-lbl">${t("common.points_word")}</span></span></span>` : "") +
        `</div></header>` +
        `<section class="k2-sec">
           <div class="k2-sec-hd">
             <h3>${t("highlights.role_bests")}</h3>
             <button type="button" id="btn-map-from-hl" class="map-link">${t("highlights.map_link")}</button>
           </div>
           <div class="p2-head p2-flat"><div class="p2-stats hl2-roles">${ROLES.map(r => roleTile(r, roles[r])).join("")}</div></div>
         </section>` +
        nemesisSection(n);

      // Nemesis bölümündeki isimler de data-player taşır → aynı kayıtla profile gider.
      box.querySelectorAll("button[data-player]").forEach(btn =>
        btn.addEventListener("click", () => openProfile(Number(btn.dataset.player))));
      const setup = box.querySelector("#btn-nemesis-setup");
      if (setup) setup.addEventListener("click", () => startNemesisMode(state.nemesis));
      // "Haritada gör →" (GÖREV 4): rol enlerini harita görünümünde açar.
      box.querySelector("#btn-map-from-hl").addEventListener("click", openMap);
    } catch (e) {
      box.innerHTML = `<p class='empty'>${esc(e.message)}</p>`;
      throw e; // toast'ı showView gösterir
    }
  }

  // ── 2e) Harita: rol enleri (GÖREV 4) ──────────────────────────
  // Yeni endpoint yok: veri GET /leaderboard'un role_ratings alanından gelir
  // (sıralama ekranıyla aynı istek şekli; her görünüşte taze çekilir, diğer
  // ekranlarla tutarlı — void/ingest sonrası bayat kalmaz).
  //
  // Baloncuk konumları: SVG viewBox'ıyla aynı yüzde uzayında [sol %, üst %].
  // ÜST üst koridorun ortasında, ORMAN üst-sol orman bölgesinde, ORTA harita
  // merkezinde, ALT alt koridorun ortasında, DESTEK alt koridorun yanında.
  const RIFT_SPOTS = {
    TOP: [24, 15], JUNGLE: [22, 42], MIDDLE: [50, 50], BOTTOM: [80, 80], UTILITY: [48, 86],
  };

  // Sıralama kuralı burada DEĞİL, ortak roleRanking() yardımcısındadır (bölüm 1):
  // profildeki rol sıralaması penceresi de aynı fonksiyonu çağırır, iki ekranın
  // sırası kopyalanmış iki mantıkla ayrışamaz (2026-08-19).

  function riftBubble(role, top) {
    const [x, y] = RIFT_SPOTS[role];
    const pos = `left:${x}%;top:${y}%`;
    if (!top) {
      // Sınıf adı "rb-none": global ".empty" (ortalı boş-durum paragrafı, padding 40px)
      // baloncuğun kutusunu bozuyordu — enler ekranındaki ".hl-none" ile aynı desen.
      return `<button type="button" class="rift-bub rb-none" style="${pos}" data-role="${role}"
                aria-label="${t("map.bubble_none_aria", { role: roleName(role) })}">
          <span class="rb-role">${roleAbbr(role)}</span>
          <span class="rb-name">—</span>
        </button>`;
    }
    const score = fmtRating(top.r.score);
    return `<button type="button" class="rift-bub" style="${pos}" data-role="${role}"
              aria-label="${t("map.bubble_aria", { role: roleName(role), name: esc(top.p.display_name), score })}">
        <span class="rb-role">${roleAbbr(role)}</span>
        <span class="rb-name">${esc(top.p.display_name)}</span>
        <span class="rb-score">${score}</span>
      </button>`;
  }

  // Harita alt çubukta sekme DEĞİLDİR: 320px'de 6. sekme "SIRALAMA" etiketini
  // kesiyordu (ölçüm README'de), bu yüzden profil gibi "detay" görünümü olarak
  // Enler ve Sıralama ekranlarından açılır.
  function openMap() {
    if (currentView !== "map") {
      const from = currentView === "profile" ? state.profileFrom : currentView;
      // Kendine dönen geri düğmesi olmasın; maç detayı da harita için geri hedefi
      // DEĞİLDİR (o zincir yığınla yürür, harita zincire girmez).
      state.mapFrom = (from === "map" || from === "matchdetail") ? "highlights" : from;
    }
    $("#btn-map-back").textContent = backLabel(state.mapFrom);
    showView("map");
  }
  $("#btn-map-back").addEventListener("click", () => showView(state.mapFrom));
  $("#btn-map-from-board").addEventListener("click", openMap);

  async function loadMap() {
    const box = $("#rift-bubbles");
    try {
      state.board = await api("/leaderboard");
    } catch (e) {
      box.innerHTML = `<p class="rift-err">${esc(e.message)}</p>`;
      throw e; // toast'ı showView gösterir
    }
    box.innerHTML = ROLES.map(r => riftBubble(r, roleRanking(state.board, r)[0])).join("");
    box.querySelectorAll(".rift-bub").forEach(btn =>
      btn.addEventListener("click", () => openRoleModal(btn.dataset.role, btn)));
  }

  // Pop-up: o rolün tam sıralaması. Kapatma: × / dışına tıklama / Esc.
  let roleModalReturn = null; // pop-up kapanınca odağın döneceği baloncuk

  function roleModalHtml(role) {
    const list = roleRanking(state.board, role);
    if (!list.length) return `<p class="ps-empty">${t("map.role_empty")}</p>`;
    return `<ol class="rr-list">` + list.map(({ p, r }, i) =>
      `<li class="rr-row">
         <span class="rr-rank">${i + 1}</span>
         <button type="button" class="rr-name" data-player="${p.id}">${esc(p.display_name)}</button>
         <span class="rr-score">${fmtRating(r.score)}</span>
         <span class="rr-matches">${t("common.n_matches", { n: r.matches })}</span>
       </li>`).join("") + `</ol>`;
  }

  function openRoleModal(role, fromBtn) {
    roleModalReturn = fromBtn || null;
    $("#role-modal-title").textContent = t("map.role_ranking_title", { role: roleName(role) });
    const body = $("#role-modal-body");
    body.innerHTML = roleModalHtml(role);
    body.querySelectorAll(".rr-name").forEach(btn =>
      btn.addEventListener("click", () => {
        const id = Number(btn.dataset.player);
        closeRoleModal(false);
        openProfile(id); // pop-up kapanır, profile gidilir
      }));
    $("#role-modal").hidden = false;
    $("#role-modal-close").focus();
  }

  function closeRoleModal(restoreFocus = true) {
    if ($("#role-modal").hidden) return;
    $("#role-modal").hidden = true;
    if (restoreFocus && roleModalReturn && document.contains(roleModalReturn)) roleModalReturn.focus();
    roleModalReturn = null;
  }

  $("#role-modal-close").addEventListener("click", () => closeRoleModal());
  // Dışına tıklama: yalnız backdrop'un kendisi (modal içi tıklamalar sayılmaz).
  $("#role-modal").addEventListener("click", (e) => {
    if (e.target === $("#role-modal")) closeRoleModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    closeRoleModal();
    closeHistPopup();   // GÖREV 10: tarihçe popup'ı da Esc ile kapanır
    closeBadgeTip();    // GÖREV 11+12: rozet tooltip'i (klavye erişimi)
    closeBuildTip();    // GÖREV 14: build ikonu tooltip'i (klavye erişimi)
    closeRoleRank();    // 2026-08-19: profildeki rol sıralaması penceresi
  });

  // ── 2f) META: şampiyon kademeleri (GÖREV 16; veri kaynağı GÖREV 34) ──
  // Veri backend'den gelir: GET /meta/tiers (api_contract §8 "Meta tier + seçim
  // danışmanı verisi") — etkin anlık görüntü, yoksa repodaki tohum dosya
  // (`origin` alanı söyler). İstek api() yolundan geçer (oturum + X-Group; mock modunda
  // mock_api.js tohum dosyaları okur), bir kez çekilip önbelleğe alınır ve ASLA
  // reject etmez — 404 "veri yok" bu görünümün hata durumudur, uygulamanın değil.
  // Kontrol Paneli › Meta güncelleme/geri alma sonrası bu önbelleği düşürür
  // (cpInvalidateCaches), sayfa bir sonraki açılışta yeni veriyi çeker.
  const META_TIERS = ["S", "A", "B"];
  // Dosyadaki rol anahtarları küçük harftir; kanonik ROLES sırasına eşlenir.
  const META_ROLE_KEY = {
    TOP: "top", JUNGLE: "jungle", MIDDLE: "middle", BOTTOM: "bottom", UTILITY: "utility",
  };
  let metaPromise = null;

  // Ortak belge yükleyici (tiers + counters). api() hatası TÜRE çevrilir:
  // status taşıyan hata http (404 = veri yok), JSON ayrıştırma hatası shape,
  // gerisi network. Hata METNİ değil TÜRÜ saklanır: dil değişince mesaj yeniden
  // üretilebilsin (metin saklansaydı eski dilde donardı). Statik dosya dönemine
  // göre tek fark: hata sonucu ÖNBELLEĞE ALINMAZ (çağıranlar promise'i düşürür) —
  // anahtar yenilendiğinde ya da sunucu ayağa kalktığında görünüm kendini
  // toparlar, sayfa yenilemek gerekmez.
  function metaFetchDoc(path, field) {
    return api(path).then(
      d => (d && typeof d === "object" && d[field] && typeof d[field] === "object"
        ? { data: d } : { err: { kind: "shape" } }),
      e => ({ err: e && e.status ? { kind: "http", status: e.status }
        : e instanceof SyntaxError ? { kind: "shape" } : { kind: "network" } }));
  }

  function fetchMeta() {
    if (metaPromise) return metaPromise;
    metaPromise = metaFetchDoc("/meta/tiers", "tiers")
      .then(r => { if (r.err) metaPromise = null; return r; });
    return metaPromise;
  }

  // Çoğul kuralı sözlüktedir (sağlık ekranındaki desen): <base>_one / _other.
  const metaPlural = (n) => t("meta.n_champs" + (n === 1 ? "_one" : "_other"), { n });

  const metaErrText = (e) =>
    e.kind === "http" ? (e.status === 404 ? t("meta.err_none") : t("meta.err_http", { status: e.status }))
      : e.kind === "shape" ? t("meta.err_shape")
      : t("meta.err_network");

  // Bir (rol, kademe) hücresinin adları. Şema dışı değerler (sayı, boş dize,
  // eksik anahtar) sessizce elenir: bozuk tek hücre ekranı düşürmez.
  // GÖREV 21 şema genişlemesi (api_contract §8): tier listeleri düz string YA DA
  // {name, win_rate, pick_rate} nesnesi taşıyabilir — META ekranı yalnız adı
  // kullanır, iki biçim de okunur (geriye uyum contract gereği).
  function metaList(tiers, role, tier) {
    const cell = tiers[META_ROLE_KEY[role]];
    const arr = cell && Array.isArray(cell[tier]) ? cell[tier] : [];
    return arr
      .map(x => (typeof x === "string" ? x
        : x && typeof x === "object" && typeof x.name === "string" ? x.name : ""))
      .filter(x => x.trim() !== "");
  }

  // TÜMÜ görünümü: şampiyon EN İYİ kademesinde BİR KEZ görünür, adının altındaki
  // rol rozetleri O KADEMEYİ tuttuğu koridorlardır (daha düşük kademedeki rolleri
  // burada göstermek sütunun anlamıyla çelişirdi — o bilgi rol süzgecinde durur).
  function metaBestIndex(tiers) {
    const best = new Map();
    ROLES.forEach(role => META_TIERS.forEach((tier, ti) => {
      metaList(tiers, role, tier).forEach(name => {
        const cur = best.get(name);
        if (!cur || ti < cur.ti) best.set(name, { ti, roles: [role] });
        else if (ti === cur.ti && cur.roles.indexOf(role) === -1) cur.roles.push(role);
      });
    }));
    return best;
  }

  // Sütun içeriği kademe-öncelikli gezilir (rol kanonik sırada, rol içinde dosya
  // sırası korunur) → aynı dosya her zaman aynı sırayı üretir.
  function metaColumnItems(tiers, tier) {
    if (state.metaFilter !== "ALL") {
      return metaList(tiers, state.metaFilter, tier).map(name => ({ name, roles: [] }));
    }
    const best = metaBestIndex(tiers);
    const ti = META_TIERS.indexOf(tier);
    const seen = new Set();
    const out = [];
    ROLES.forEach(role => metaList(tiers, role, tier).forEach(name => {
      const b = best.get(name);
      if (!b || b.ti !== ti || seen.has(name)) return;
      seen.add(name);
      out.push({ name, roles: b.roles });
    }));
    return out;
  }

  // Portre yuvarlaktır (dd- sözleşmesi: ölçüyü kapsayıcı verir). champions.json'da
  // olmayan ad da LİSTELENİR, yalnız portre yer tutucuya düşer (veri onay akışı
  // adları zaten deploy/fetch_meta.py'de doğruluyor).
  function metaChampHtml(item) {
    const badges = item.roles.length
      ? `<span class="mt-roles">` +
        item.roles.map(r => posIconHtml(r, roleAbbr(r), "mt-role")).join("") + `</span>`
      : "";
    return `<li class="mt-champ">
        <span class="mt-portrait">${ddIconHtml(champIconSrc(item.name), champPh(item.name), "champ")}</span>
        <span class="mt-name">${esc(item.name)}</span>
        ${badges}
      </li>`;
  }

  function metaColumnHtml(tier, items) {
    return `<section class="mt-col mt-${tier.toLowerCase()}"
              aria-label="${esc(t("meta.tier_aria", { tier }))}">
        <h3 class="mt-col-head">
          <span class="mt-tier">${tier}</span>
          <span class="mt-count">${metaPlural(items.length)}</span>
        </h3>
        ${items.length
          ? `<ul class="mt-list">${items.map(metaChampHtml).join("")}</ul>`
          : `<p class="mt-empty">${t("meta.tier_empty")}</p>`}
      </section>`;
  }

  // Süzgeç düğmeleri gerçek <button>'dır (Tab + Enter/Space); seçili olan
  // aria-pressed taşır. Rol düğmesinin içeriği ortak posIconHtml'dir: ikonlar
  // indirilmemişse kendiliğinden kısaltma metnine düşer.
  function metaFiltersHtml() {
    const btn = (val, cls, inner, label) =>
      `<button type="button" class="mt-filter ${cls}${state.metaFilter === val ? " on" : ""}"
         data-filter="${val}" aria-pressed="${state.metaFilter === val}"
         aria-label="${esc(label)}">${inner}</button>`;
    return btn("ALL", "mt-all",
        `<span class="mt-star" aria-hidden="true">★</span>` +
        `<span class="mt-all-txt">${t("meta.filter_all")}</span>`, t("meta.filter_all")) +
      ROLES.map(r => btn(r, "mt-frole",
        posIconHtml(r, roleAbbr(r), "mt-fico"), roleName(r))).join("");
  }

  // patch / updated eksik ya da bozuksa o parça hiç yazılmaz (başlık boş kalır).
  function metaHeadText(d) {
    const parts = [];
    if (typeof d.patch === "string" && d.patch.trim()) parts.push(t("meta.patch", { patch: d.patch }));
    // Tarih YEREL saatle kurulur: new Date("2026-08-15") UTC gece yarısıdır ve
    // negatif ofsetli cihazda bir gün geriye kayardı.
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(d.updated || ""));
    if (m) {
      const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
      if (!isNaN(dt.getTime())) parts.push(dt.toLocaleDateString(uiLocale(), { day: "numeric", month: "short" }));
    }
    return parts.join(" · ");
  }

  // Süzgeç değişiminde ÇUBUK YENİDEN KURULMAZ, yalnız durumu güncellenir: innerHTML
  // ile kurulsaydı basılan düğme DOM'dan silinir ve klavye odağı body'ye düşerdi
  // (Tab yeniden sayfanın başından başlardı).
  function syncMetaFilters() {
    $("#meta-filters").querySelectorAll(".mt-filter").forEach(b => {
      const on = b.dataset.filter === state.metaFilter;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", String(on));
    });
  }

  function renderMetaBody() {
    const box = $("#meta-body");
    const lists = META_TIERS.map(tier => metaColumnItems(state.meta.tiers, tier));
    const cols = META_TIERS.map((tier, i) => metaColumnHtml(tier, lists[i])).join("");
    // Hiçbir kademede ad yoksa (boş ya da tanınmayan rol anahtarlı dosya) sütun
    // iskeleti yerine tek satır boş durum yazılır.
    const total = lists.reduce((n, l) => n + l.length, 0);
    box.innerHTML = total
      ? `<div class="mt-cols">${cols}</div>` +
        (state.metaFilter === "ALL" ? `<p class="mt-note">${t("meta.all_note")}</p>` : "")
      : `<p class='empty'>${t("meta.empty")}</p>`;
    ddBindImages(box);
  }

  function renderMeta() {
    const filters = $("#meta-filters");
    $("#meta-patch").textContent = metaHeadText(state.meta);
    filters.hidden = false;
    filters.innerHTML = metaFiltersHtml();
    filters.querySelectorAll(".mt-filter").forEach(b =>
      b.addEventListener("click", () => {
        if (state.metaFilter === b.dataset.filter) return;
        state.metaFilter = b.dataset.filter;
        syncMetaFilters();
        renderMetaBody();
      }));
    renderMetaBody();
  }

  // Yükleyici hiç THROW ETMEZ: hata bu görünümün içinde yazılı durur (toast'a
  // gerek yok, sağlık ekranı deseni); 404 "henüz veri yok" da aynı kutudadır.
  async function loadMeta() {
    const box = $("#meta-body");
    box.innerHTML = `<p class='empty'>${t("common.loading")}</p>`;
    $("#meta-filters").hidden = true;
    $("#meta-patch").textContent = "";
    const [res] = await Promise.all([fetchMeta(), loadAssets()]);
    if (res.err) {
      state.meta = null;
      box.innerHTML = `<div class="mt-error">
          <p class="mt-err-title">${t("meta.error_title")}</p>
          <p class="mt-err-detail">${esc(metaErrText(res.err))}</p>
          <p class="mt-err-hint">${t("meta.error_hint")}</p>
        </div>`;
      return;
    }
    state.meta = res.data;
    renderMeta();
  }

  // ── 2g) SSS (FAQ) — statik içerikli sekme + madde detayı ──────
  // Veri backend'den DEĞİL statik dosyalardan gelir (META deseni): manifest
  // assets/faq/index.json kartları, assets/faq/{tr,en}/*.md dosyaları içeriği
  // taşır. İstekler oturum başlıkları TAŞIMAZ, USE_MOCK yolundan geçmez, bir kez çekilip
  // önbelleğe alınır ve ASLA reject etmez — dosya yokluğu bu görünümün hata
  // durumudur, uygulamanın değil.
  //
  // Madde detayının KALICI adresi vardır: #faq/<slug>. Uygulamanın kalanı hash
  // kullanmadığı için kural dardır: yalnız #faq ve #faq/<slug> tanınır, diğer
  // görünümlere geçerken FAQ hash'i temizlenir (başka hash'e dokunulmaz).
  // Adres yazımı replaceState iledir (hashchange tetiklemez, geçmişi şişirmez);
  // hashchange dinleyicisi yalnız DIŞ değişimi (elle yazılan/yapıştırılan adres)
  // yakalar. Geri düğmesi health desenidir: her zaman SSS listesine döner.
  const FAQ_URL = "assets/faq/index.json";
  const FAQ_BASE = "assets/faq/";
  const FAQ_SLUG_RE = /^[a-z0-9-]+$/;
  const FAQ_HASH_RE = /^#faq(?:\/([a-z0-9-]+))?$/;
  let faqPromise = null;
  const faqDocCache = new Map(); // md yolu -> Promise<{text} | {err}>

  // Şema dışı madde (slug yok/bozuk, title/file nesne değil, slug tekrarı)
  // sessizce elenir: bozuk tek kayıt listeyi düşürmez (META hücre deseni).
  function faqParseItems(d) {
    if (!d || typeof d !== "object" || !Array.isArray(d.items)) return null;
    const seen = new Set();
    const out = [];
    for (const it of d.items) {
      if (!it || typeof it !== "object") continue;
      if (typeof it.slug !== "string" || !FAQ_SLUG_RE.test(it.slug) || seen.has(it.slug)) continue;
      if (!it.title || typeof it.title !== "object") continue;
      if (!it.file || typeof it.file !== "object") continue;
      seen.add(it.slug);
      out.push(it);
    }
    return out;
  }

  // Hata METNİ değil TÜRÜ önbelleğe alınır (fetchMeta dersi): dil değişince
  // mesaj yeniden üretilir.
  function fetchFaq() {
    if (faqPromise) return faqPromise;
    faqPromise = window.fetch(FAQ_URL)
      .then(r => {
        if (!r.ok) return { err: { kind: "http", status: r.status } };
        return r.json().then(
          d => {
            const items = faqParseItems(d);
            return items ? { items } : { err: { kind: "shape" } };
          },
          () => ({ err: { kind: "shape" } }));
      })
      .catch(() => ({ err: { kind: "network" } }));
    return faqPromise;
  }

  function fetchFaqDoc(path) {
    if (!faqDocCache.has(path)) {
      faqDocCache.set(path, window.fetch(FAQ_BASE + path)
        .then(r => (r.ok
          ? r.text().then(text => ({ text }))
          : { err: { kind: "http", status: r.status } }))
        .catch(() => ({ err: { kind: "network" } })));
    }
    return faqDocCache.get(path);
  }

  const faqErrText = (e) =>
    e.kind === "http" ? t("faq.err_http", { status: e.status })
      : e.kind === "shape" ? t("faq.err_shape")
      : t("faq.err_network");

  const faqErrorHtml = (title, e) =>
    `<div class="fq-error">
       <p class="fq-err-title">${title}</p>
       <p class="fq-err-detail">${esc(faqErrText(e))}</p>
     </div>`;

  // Manifest'teki {tr, en} nesnesinden aktif dilin metni; yoksa diğer dile
  // düşülür (ddText deseni), o da yoksa boş döner.
  function faqLangText(obj) {
    if (!obj || typeof obj !== "object") return "";
    const order = window.I18n.getLang() === "tr" ? ["tr", "en"] : ["en", "tr"];
    for (const k of order) {
      const v = obj[k];
      if (typeof v === "string" && v.trim()) return v;
    }
    return "";
  }
  const faqFilePath = (item) => faqLangText(item.file) || null;

  // ── SSS: markdown → HTML (mini, framework'süz) ────────────────
  // GÜVENLİK: kaynak metnin TAMAMI önce esc() ile kaçışlanır; dönüşüm kaçışlanmış
  // metin üzerinde çalışır ve yalnız kendi ürettiği etiketleri ekler → md dosyası
  // içine gömülü HTML asla çalışmaz (display_name XSS dersindeki disiplin).
  // Kapsam bilinçli dar: başlık, paragraf, **kalın**, *italik*, `kod`, ``` blok,
  // tablo, alıntı, sıralı/sırasız liste, [link](url). Alt çizgi italik BİLEREK
  // yok: P_avg / mu_eff gibi adlar metinde geçiyor, _..._ kuralı onları bozardı.

  // Yalnız güvenli hedefler: http(s), mailto, sayfa içi #, göreli yol.
  // javascript: gibi şema taşıyan diğer URL'ler linke ÇEVRİLMEZ (düz metin kalır).
  function fqHref(u) {
    if (/^(https?:\/\/|mailto:|#)/i.test(u)) return u;
    if (!/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(u)) return u; // şemasız = göreli
    return null;
  }

  function mdInline(s) {
    // Kod parçaları önce ayrılır: içlerinde * [ ] gibi imler biçimlendirilmez.
    const codes = [];
    s = s.replace(/`([^`]+)`/g, (m, c) => {
      codes.push(c);
      return "\x00" + (codes.length - 1) + "\x00";
    });
    s = s.replace(/\[([^\]]+)\]\(([^()\s]+)\)/g, (m, txt, url) => {
      const href = fqHref(url);
      if (!href) return txt;
      const ext = /^https?:\/\//i.test(href) ? ` target="_blank" rel="noopener"` : "";
      return `<a href="${href}"${ext}>${txt}</a>`;
    });
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    // Tek yıldız italik: ** artıklarıyla çakışmasın diye solunda * olmayan eş.
    s = s.replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
    return s.replace(/\x00(\d+)\x00/g, (m, i) => `<code>${codes[Number(i)]}</code>`);
  }

  // Tablo = hücreli satır + hemen altında ayraç satırı (|---|---|).
  const fqIsSepRow = (s) =>
    typeof s === "string" && /^\s*\|?[\s|:-]+\|[\s|:-]*$/.test(s) && s.indexOf("-") !== -1;
  const fqIsTableAt = (lines, i) =>
    lines[i].indexOf("|") !== -1 && i + 1 < lines.length && fqIsSepRow(lines[i + 1]);
  // Paragraf biriktirmeyi kesen blok başlangıçları (alıntı imi kaçış sonrası &gt;).
  const FQ_BLOCK_RE = /^(#{1,6}\s|```|&gt;( |$)|[-*+]\s|\d+\.\s)/;

  function mdBlocks(lines) {
    const out = [];
    const blank = (s) => !s || !s.trim();
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (blank(line)) { i++; continue; }
      // ``` çitli kod bloğu: içerik OLDUĞU GİBİ (satır içi biçim yok)
      if (/^```/.test(line)) {
        const buf = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
        i++; // kapanış çiti (dosya sonunda eksikse sorun değil)
        out.push(`<pre class="fq-pre"><code>${buf.join("\n")}</code></pre>`);
        continue;
      }
      const h = /^(#{1,6})\s+(.*)$/.exec(line);
      if (h) {
        const n = h[1].length;
        out.push(`<h${n}>${mdInline(h[2])}</h${n}>`);
        i++;
        continue;
      }
      // Alıntı: ardışık &gt; satırları toplanır, içeriği yeniden blok işlenir.
      if (/^&gt;( |$)/.test(line)) {
        const buf = [];
        while (i < lines.length && /^&gt;( |$)/.test(lines[i]))
          buf.push(lines[i++].replace(/^&gt; ?/, ""));
        out.push(`<blockquote>${mdBlocks(buf)}</blockquote>`);
        continue;
      }
      // Liste: madde imiyle başlar; 2+ boşluk girintili satırlar maddenin devamıdır.
      if (/^[-*+]\s+/.test(line) || /^\d+\.\s+/.test(line)) {
        const ordered = /^\d+\.\s+/.test(line);
        const startRe = ordered ? /^\d+\.\s+/ : /^[-*+]\s+/;
        const items = [];
        while (i < lines.length && startRe.test(lines[i])) {
          let item = lines[i].replace(startRe, "");
          i++;
          while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !startRe.test(lines[i].trim()))
            item += " " + lines[i++].trim();
          items.push(`<li>${mdInline(item)}</li>`);
        }
        out.push(ordered ? `<ol>${items.join("")}</ol>` : `<ul>${items.join("")}</ul>`);
        continue;
      }
      if (fqIsTableAt(lines, i)) {
        const cells = (s) =>
          s.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map(c => mdInline(c.trim()));
        const head = cells(line);
        i += 2; // başlık + ayraç
        const rows = [];
        while (i < lines.length && !blank(lines[i]) && lines[i].indexOf("|") !== -1)
          rows.push(cells(lines[i++]));
        // Sarmalayıcı yatay kaydırır: dar ekranda tablo sayfayı genişletmez.
        out.push(`<div class="fq-tablewrap"><table><thead><tr>` +
          head.map(c => `<th>${c}</th>`).join("") + `</tr></thead><tbody>` +
          rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("") +
          `</tbody></table></div>`);
        continue;
      }
      // Paragraf: boş satıra ya da yeni blok başlangıcına dek biriktirilir.
      const buf = [line.trim()];
      i++;
      while (i < lines.length && !blank(lines[i]) && !FQ_BLOCK_RE.test(lines[i]) && !fqIsTableAt(lines, i))
        buf.push(lines[i++].trim());
      out.push(`<p>${mdInline(buf.join(" "))}</p>`);
    }
    return out.join("");
  }

  const mdToHtml = (src) =>
    mdBlocks(esc(String(src).replace(/\r\n?/g, "\n")).split("\n"));

  // ── SSS: liste + detay görünümleri ────────────────────────────
  // Yükleyiciler hiç THROW ETMEZ (META deseni): hata görünümün içinde yazılı durur.
  async function loadFaq() {
    const box = $("#faq-list");
    box.innerHTML = `<p class='empty'>${t("common.loading")}</p>`;
    const res = await fetchFaq();
    if (res.err) {
      box.innerHTML = faqErrorHtml(t("faq.error_title"), res.err);
      return;
    }
    if (!res.items.length) {
      box.innerHTML = `<p class='empty'>${t("faq.empty")}</p>`;
      return;
    }
    // Kartlar GitHub issue listesi hissinde: başlık + tek cümlelik özet.
    box.innerHTML = res.items.map(it =>
      `<button type="button" class="fq-card" data-slug="${esc(it.slug)}">
         <span class="fq-card-title">${esc(faqLangText(it.title))}</span>
         <span class="fq-card-sum">${esc(faqLangText(it.summary))}</span>
       </button>`).join("");
    box.querySelectorAll(".fq-card").forEach(btn =>
      btn.addEventListener("click", () => openFaqItem(btn.dataset.slug)));
  }

  function openFaqItem(slug) {
    state.faqSlug = slug;
    clearBack();
    showView("faqdetail");
  }
  $("#btn-faqdetail-back").addEventListener("click", () => showView("faq"));

  // Geri düğmesi metni burada yazılır → dil değişiminde kendiliğinden tazelenir.
  // Deep-link ile ilk giriş bu görünüm olabilir: manifest burada da çekilir.
  async function loadFaqDetail() {
    $("#btn-faqdetail-back").textContent = t("common.back_faq");
    const box = $("#faqdetail-body");
    box.innerHTML = `<p class='empty'>${t("common.loading")}</p>`;
    const res = await fetchFaq();
    if (res.err) {
      box.innerHTML = faqErrorHtml(t("faq.error_title"), res.err);
      return;
    }
    const item = res.items.find(x => x.slug === state.faqSlug);
    if (!item) {
      // Bayat/bozuk deep-link: madde yok — kısa mesaj, liste geri düğmesi duruyor.
      box.innerHTML = `<p class='empty'>${t("faq.not_found")}</p>`;
      return;
    }
    const path = faqFilePath(item);
    const doc = path ? await fetchFaqDoc(path) : { err: { kind: "shape" } };
    if (doc.err) {
      box.innerHTML = faqErrorHtml(t("faq.item_error"), doc.err);
      return;
    }
    box.innerHTML = `<article class="fq-doc">${mdToHtml(doc.text)}</article>`;
  }

  // ── SSS: kalıcı adres (#faq, #faq/<slug>) ─────────────────────
  const fqSetUrl = (u) => {
    try { history.replaceState(null, "", u); } catch { /* file:// vb. kısıtlı ortam */ }
  };
  // showView her geçişte çağırır: SSS görünümleri adresi yazar, diğerleri
  // yalnız FAQ hash'ini temizler (uygulamanın başka hash'i yok, ona dokunulmaz).
  function syncFaqHash(name) {
    const h = name === "faq" ? "#faq"
      : name === "faqdetail" && state.faqSlug ? "#faq/" + state.faqSlug
      : null;
    if (h) {
      if (location.hash !== h) fqSetUrl(h);
    } else if (FAQ_HASH_RE.test(location.hash)) {
      fqSetUrl(location.pathname + location.search);
    }
  }
  // Adresteki FAQ hash'ini görünüme çevirir; FAQ hash'i değilse false döner
  // (başlangıçta varsayılan görünüme düşülür).
  function faqRouteFromHash() {
    const m = FAQ_HASH_RE.exec(location.hash);
    if (!m) return false;
    if (m[1]) state.faqSlug = m[1];
    clearBack();
    showView(m[1] ? "faqdetail" : "faq");
    return true;
  }
  // Yalnız DIŞ hash değişimi (adres çubuğuna yazma, tarayıcı geri'si): kendi
  // yazdığımız replaceState bu olayı tetiklemez. Zaten açık görünümse dokunulmaz.
  window.addEventListener("hashchange", () => {
    const m = FAQ_HASH_RE.exec(location.hash);
    if (!m || !acAppStarted) return;   // oturumsuz ekranda SSS açılmaz (GÖREV 39)
    const already = m[1]
      ? currentView === "faqdetail" && state.faqSlug === m[1]
      : currentView === "faq";
    if (!already) faqRouteFromHash();
  });

  // ── 3) Maç geçmişi ────────────────────────────────────────────
  // Ham K/D/A metni (GÖREV 19) — Geçmiş kartı ve maç detayının beş sekmesi
  // aynı yardımcıyı kullanır. Kural (CHANGE_REQUESTS 2026-08-17): k/d/a'nın
  // ÜÇÜNDEN HERHANGİ BİRİ null ise KDA HİÇ gösterilmez — kısmi değer de "—" de
  // basılmaz (çağıran null'da span'ı atlar). Etiketsiz salt sayıdır ("7/2/9"),
  // bu yüzden i18n anahtarı gerekmez (KDA gösterimi evrensel).
  const kdaText = (stats) =>
    stats && stats.kills != null && stats.deaths != null && stats.assists != null
      ? `${stats.kills}/${stats.deaths}/${stats.assists}`
      : null;

  // GÖREV 41 (admin_contract §4.6): onay bekleyen / reddedilmiş gönderim etiketi.
  const pendBadgeHtml = (status) => status === "rejected"
    ? `<span class="pend-badge rejected">${esc(t("matches.rejected_badge"))}</span>`
    : `<span class="pend-badge">${esc(t("matches.pending_badge"))}</span>`;

  // ── Maç satırı (arayüz turu 2026-12-04, madde 4) — "mr-" öneki ──
  // PROFİLLERİN maç listeleri (grup içi profil, sistem profilinin birleşik
  // geçmişi + sabitlenen maç) TEK çiziciyi kullanır: matchRowHtml(row, ctx).
  // Geçmiş sayfası bu satırı KULLANMAZ — önceki kart tasarımına döndü
  // (CHANGE_REQUESTS 2026-12-04 Ek 3; aşağıda "mc-" kartı). Çizici veri
  // kaynağını bilmez; iki uyarlayıcı (mrFromGroupMatch / mrFromProfileItem)
  // uç yanıtını ortak satır modeline çevirir. Model YALNIZ yanıtta olan
  // alanları taşır — olmayan bölüm (ör. profil listesinde katılımcılar) hiç
  // çizilmez, uydurulmaz.
  //
  // Bakış açısı (pov) oyuncusu (profil sahibi) satırın rengini ve orta
  // bölümünü belirler: galibiyet → mavi ton, mağlubiyet → kırmızı ton.
  // Bekleyen ve void maç nötrdür.
  //
  // Satır modeli:
  //   { key, status, pending, played_at, duration_s, winner_team, groupLabel,
  //     pov: {id, team, won, champion, position, items, stats, delta}|null,
  //     kills: {100: n|null, 200: n|null}|null,
  //     teams: [[oyuncu ×5 mavi], [oyuncu ×5 kırmızı]]|null }
  const mrKeyOf = (m) => (m.id == null ? "s" + Number(m.submission_id) : "m" + Number(m.id));

  // Puan değişimi (GÖREV 18): EFEKTİF score farkı. Eski önbellekli yanıtta score
  // alanları yoksa W/L çekirdek mu farkına düşülür; hiçbiri yoksa null.
  const mrScoreDelta = (rc) => !rc ? null
    : rc.score_after != null && rc.score_before != null ? rc.score_after - rc.score_before
    : rc.mu_after != null && rc.mu_before != null ? rc.mu_after - rc.mu_before
    : null;

  // Takımın toplam öldürmesi: bir oyuncunun bile kills'i null ise toplam
  // BİLİNMEZ (null) — kısmi toplamla katılım yüzdesi şişmesin.
  function mrTeamKills(parts, team) {
    const side = parts.filter(p => p.team === team);
    if (!side.length || side.some(p => !p.stats || typeof p.stats.kills !== "number")) return null;
    return side.reduce((a, p) => a + p.stats.kills, 0);
  }

  // povIds: bakış açısı adayı player_id'ler (Set ya da tek id). Maçta İLK
  // eşleşen katılımcı pov olur (grup profili: profil sahibi). Eşleşme yoksa
  // pov null.
  function mrFromGroupMatch(m, povIds) {
    const parts = m.participants || [];
    const ids = povIds == null ? new Set()
      : povIds instanceof Set ? povIds : new Set([Number(povIds)]);
    const pov = parts.find(p => p.player_id != null && ids.has(Number(p.player_id))) || null;
    const pending = m.id == null;
    return {
      key: mrKeyOf(m), status: m.status, pending,
      played_at: m.played_at, duration_s: m.duration_s, winner_team: m.winner_team, groupLabel: null,
      pov: pov ? {
        id: pov.player_id, team: pov.team, won: m.winner_team === pov.team,
        champion: pov.champion, position: pov.position, items: pov.items, stats: pov.stats,
        // Bekleyen maçta rating değişimi YOKTUR (§4.3).
        delta: pending ? null : mrScoreDelta(pov.rating_change),
      } : null,
      kills: { 100: mrTeamKills(parts, 100), 200: mrTeamKills(parts, 200) },
      teams: [100, 200].map(team => parts.filter(p => p.team === team)
        .sort((a, b) => roleOrder(a.position) - roleOrder(b.position))
        .map(p => ({ id: p.player_id, name: p.display_name, champion: p.champion,
                     isNew: !!p.is_new_player, pov: p === pov }))),
    };
  }

  // Sistem profili satırı (auth_contract §6): pov HER ZAMAN profil sahibidir.
  // Liste öğesi takım toplamı TAŞIMAZ (katılımcıda stats yok) → öldürmeye
  // katılım bu listede çizilmez. "Satırda on oyuncu" (§6, 2026-12-04): öğe
  // `participants` (player_id, profile_id, display_name, team, champion,
  // position) taşıyorsa oyuncu sütunları çizilir; oyuncu kimliği profile_id'dir
  // (ad → SİSTEM profili; null → düz metin). Alan yoksa (eski backend) sütun
  // sessizce çizilmez. ownerPid: profil sahibinin profile_id'si (kalın satır).
  function mrFromProfileItem(it, ownerPid) {
    const rc = it.rating_change;
    const parts = Array.isArray(it.participants) && it.participants.length ? it.participants : null;
    const isPov = (p) => ownerPid != null && p.profile_id != null && Number(p.profile_id) === Number(ownerPid);
    return {
      key: spKey(it.group, it.match_id), status: it.status, pending: false,
      played_at: it.played_at, duration_s: it.duration_s,
      winner_team: it.winner_team === 100 || it.winner_team === 200 ? it.winner_team : null,
      groupLabel: it.group_label || it.group,
      pov: {
        id: null, team: it.team, won: !!it.won, champion: it.champion, position: it.position,
        items: it.items, stats: it.stats,
        delta: rc && typeof rc.delta === "number" ? rc.delta : null,
      },
      kills: null,
      // Takım içinde grup maç satırıyla AYNI rol sırası (mrFromGroupMatch); sort
      // kararlıdır → rolü null olanlar contract sırasını korur.
      teams: parts ? [100, 200].map(team => parts.filter(p => p.team === team)
        .sort((a, b) => roleOrder(a.position) - roleOrder(b.position))
        .map(p => ({ id: p.profile_id == null ? null : Number(p.profile_id), name: p.display_name,
                     champion: p.champion, isNew: false, pov: isPov(p) }))) : null,
    };
  }

  const mrNum = (v) => (typeof v === "number" && isFinite(v) ? v : null);

  // Portre + rol simgesi (ortak dd-/posIconHtml yardımcıları). Simge portrenin
  // köşesindeki yuvarlak rozettir (örnekteki seviye rozetinin yeri); maske
  // simgesi kendi kutusunu boyadığı için zemin ayrı bir sarmalayıcıdadır.
  const mrChampHtml = (p) =>
    `<div class="mr-champ"><span class="mr-portrait">` +
    ddIconHtml(champIconSrc(p.champion), champPh(p.champion), "champ", p.champion || t("matchdetail.champ_unknown")) +
    `</span><span class="mr-pos-wrap">${posIconHtml(p.position, p.position ? roleAbbr(p.position) : "—", "mr-pos")}</span></div>`;

  // Büyük K / D / A (ölüm kırmızı), altında KDA oranı ve varsa puan değişimi.
  function mrKdaHtml(p) {
    const s = p.stats || {};
    const k = mrNum(s.kills), d = mrNum(s.deaths), a = mrNum(s.assists);
    const delta = typeof p.delta === "number"
      ? `<span class="delta ${p.delta >= 0 ? "up" : "down"}">${fmtDelta(p.delta)}</span>` : "";
    if (k == null || d == null || a == null) return `<div class="mr-kda"><span class="mr-kda-n mr-na">—</span>${delta}</div>`;
    const ratio = d === 0 && k + a > 0 ? t("mr.kda_perfect")
      : t("mr.kda_ratio", { r: ((k + a) / Math.max(d, 1)).toFixed(2) });
    return `<div class="mr-kda"><span class="mr-kda-n">${k}<span class="mr-sl">/</span>` +
      `<span class="mr-d">${d}</span><span class="mr-sl">/</span>${a}</span>` +
      `<span class="mr-ratio">${esc(ratio)}</span>${delta}</div>`;
  }

  // Eşya satırı: maç detayındaki BUILD çizicisinin aynı slotları (mbItemsHtml).
  const mrItemsHtml = (p) => `<div class="mr-items">${mbItemsHtml(p.items)}</div>`;

  // İstatistik sütunu: yalnız yanıtta olan alanlar; olmayan satır çizilmez.
  function mrStatsHtml(r) {
    const p = r.pov;
    const s = p.stats || {};
    const k = mrNum(s.kills), a = mrNum(s.assists), cs = mrNum(s.cs);
    const dmg = mrNum(s.damage_to_champs), vis = mrNum(s.vision_score);
    const tk = r.kills ? r.kills[p.team] : null;
    const rows = [];
    if (k != null && a != null && tk) rows.push(["mr.kp", t("mr.kp_val", { n: Math.round(((k + a) / tk) * 100) })]);
    if (cs != null) {
      rows.push(["mr.cs", r.duration_s > 0
        ? t("mr.cs_val", { n: cs, m: (cs / (r.duration_s / 60)).toFixed(1) }) : String(cs)]);
    }
    if (dmg != null) rows.push(["mr.dmg", t("matchdetail.thousands", { n: (dmg / 1000).toFixed(1) })]);
    if (vis != null) rows.push(["mr.vision", String(vis)]);
    if (!rows.length) return "";
    return `<dl class="mr-stats">` + rows.map(([l, v]) =>
      `<div class="mr-st"><dt>${esc(t(l))}</dt><dd>${esc(v)}</dd></div>`).join("") + `</dl>`;
  }

  // İki sütun × 5 oyuncu. pov kalın; hesap sahibi ac-me + ekran okuyucu eki.
  // c.names === "player" → ad, grup oyuncu profiline giden gerçek düğmedir
  // (p.id = player_id). c.names === "profile" → sistem profili satırı: p.id
  // profile_id'dir, ad o hesabın SİSTEM profiline gider; c.isMe profile_id alır.
  function mrPlayersHtml(r, c) {
    const meFn = c.isMe || (() => false);
    const li = (p) => {
      const me = p.id != null && meFn(p.id);
      const name = esc(p.name) + (me ? acMeSr() : "");
      const nm = p.id != null && c.names === "player"
        ? `<button type="button" class="mr-pl-nm" data-mr="player" data-player="${Number(p.id)}"` +
          ` title="${esc(t("matchdetail.open_profile"))}">${name}</button>`
        : p.id != null && c.names === "profile"
        ? `<button type="button" class="mr-pl-nm" data-mr="sysprofile" data-profile="${Number(p.id)}"` +
          ` title="${esc(t("sysprofile.open_profile"))}">${name}</button>`
        : `<span class="mr-pl-nm">${name}${p.isNew ? " " + mdNewTagHtml() : ""}</span>`;
      return `<li class="mr-pl${p.pov ? " mr-pl-pov" : ""}${me ? " ac-me" : ""}">` +
        `<span class="mr-pl-ch">${ddIconHtml(champIconSrc(p.champion), champPh(p.champion), "champ")}</span>${nm}</li>`;
    };
    return `<div class="mr-players">` + r.teams.map((list, i) =>
      `<ul class="mr-team ${i ? "red" : "blue"}" aria-label="${esc(t(i ? "common.red" : "common.blue"))}">` +
      list.map(li).join("") + `</ul>`).join("") + `</div>`;
  }

  // ctx: { open, panelId, detailHtml, extraHtml, isMe(id), names: "player"|"profile"|"plain" }
  // Aç/kapa gerçek <button> + aria-expanded/aria-controls; satırın düğme DIŞI
  // bir yerine tıklamak da aynı düğmeyi çalıştırır (mrToggleKey).
  function matchRowHtml(r, ctx) {
    const c = ctx || {};
    const pov = r.pov;
    const voided = r.status === "void";
    const tone = r.pending || voided || !pov ? "mr-neutral" : pov.won ? "mr-win" : "mr-loss";
    const cls = ["mr-row", tone, pov ? "mr-has-pov" : "mr-no-pov", r.teams ? "mr-has-teams" : "mr-no-teams"];
    if (r.pending) cls.push("mr-pending");
    if (voided) cls.push("mr-void");
    if (c.open) cls.push("mr-open");
    const chips = (r.pending ? pendBadgeHtml(r.status) : "") +
      (voided ? `<span class="void-badge">${esc(t("matches.void_badge"))}</span>` : "") +
      (r.status === "roulette" ? `<span class="rlt-badge">${esc(t("roulette.badge"))}</span>` : "") +
      (r.groupLabel ? `<span class="mr-grp">${esc(r.groupLabel)}</span>` : "");
    const info = `<div class="mr-info">` +
      (pov ? `<span class="mr-res">${esc(t(pov.won ? "mr.win" : "mr.loss"))}</span>` : "") +
      `<span class="mr-date">${esc(fmtDate(r.played_at))}</span>` +
      `<span class="mr-dur">${esc(fmtDuration(r.duration_s))}</span>` +
      (chips ? `<span class="mr-chips">${chips}</span>` : "") + (c.extraHtml || "") + `</div>`;
    // Profillerde pov hep vardır (profil sahibi). Yine de yoksa orta bölüm boş
    // kalır — skor satırı yedeği Geçmiş'le birlikte kalktı (Ek 3, 2026-12-04).
    const mid = pov ? mrChampHtml(pov) + mrKdaHtml(pov) + mrItemsHtml(pov) + mrStatsHtml(r) : "";
    const label = t("mr.toggle");
    const pid = String(c.panelId || "mr-d-" + r.key).replace(/[^\w-]/g, "_");
    return `<li class="${cls.join(" ")}" data-key="${esc(r.key)}">` +
      `<div class="mr-main">${info}${mid}${r.teams ? mrPlayersHtml(r, c) : ""}` +
      `<button type="button" class="mr-toggle" data-mr="toggle" aria-expanded="${!!c.open}"` +
      ` aria-controls="${pid}" aria-label="${esc(label)}" title="${esc(label)}">` +
      `<span class="mr-chev" aria-hidden="true"></span></button></div>` +
      `<div class="mr-detail" id="${pid}"${c.open ? "" : " hidden"}>${c.open ? (c.detailHtml || "") : ""}</div>` +
      `</li>`;
  }

  // Satır tıklaması → aç/kapa anahtarı. Düğme/bağlantı (ad, sabitle) ve açık
  // detayın içi satırı AÇIP KAPATMAZ; aç/kapa düğmesi ve satırın geri kalanı açar.
  function mrToggleKey(e) {
    const ctl = e.target.closest("button, a, select, input, label");
    if (ctl && !ctl.matches('[data-mr="toggle"]')) return null;
    const main = e.target.closest(".mr-main");
    const row = main && main.closest(".mr-row");
    return row ? row.dataset.key : null;
  }

  // ── Geçmiş görünümü: ÖNCEKİ kart tasarımı + kart içinde açılan maç detayı ──
  // CHANGE_REQUESTS 2026-12-04 Ek 3 (Teoman): Geçmiş, maçta olmayan biri için
  // de okunur olsun diye GENEL karttır — kişinin sonucuna göre renklenme, skor
  // satırı, istatistik sütunu, eşya satırı YOK; görünüm d836f92'deki kartın
  // birebir aynısıdır ("mc-"/"match-" sınıfları). Eskiden üç fark:
  //   (a) görünür "Sen" yazısı yok — ac-me vurgusu + görsel-gizli acMeSr() eki,
  //   (b) karta tıklamak ayrı maç detayı görünümüne GİTMEZ; kart aşağı açılır,
  //       içinde maç detayı çizilir (kart başına ayrı stat seçimi; bekleyen
  //       maçta GET /submissions/{id}),
  //   (c) K/D/A ve puan değişimi rakamları alt alta hizalanır (CSS).
  // Aç/kapa: kart başlığının TAMAMI gerçek <button> (aria-expanded /
  // aria-controls). Kartta başka etkileşimli öğe yok (ad eskisi gibi düz
  // metin) → iç içe etkileşim sorunu yok; başlık dışı bir yere tıklamak da
  // aynı düğmeyi çalıştırır (mhToggleKey). Açık kartlar yeniden çizimde (dil
  // değişimi, profilden geri dönüş) korunur.
  const mh = { list: [], open: new Map() };
  // Sayfalama durumu: next = sonraki sayfa imleci, more = "Daha fazla" isteği
  // sürüyor (çift tıklama koruması), seq = yarış koruması (yeni yükleme eskiyi geçersiz kılar).
  const MH_PAGE = 20;
  const mhPg = { next: null, more: false, seq: 0 };

  // Kart satırındaki şampiyon portresi (GÖREV 14 uzantısı): kartlar arasında
  // gezerken aranan maç yüzlerden tanınsın diye adın ÖNÜNE küçük portre girer.
  // champion null (manuel giriş) ise görünmez bir kutu çizilir: satır yüksekliği
  // ve adların hizası şampiyonu bilinen satırlarla birebir aynı kalır.
  const mcChampHtml = (champ) => champ
    ? `<span class="mc-champ">${ddIconHtml(champIconSrc(champ), champPh(champ), "champ", champ)}</span>`
    : `<span class="mc-champ mc-none" aria-hidden="true"></span>`;

  // Kart satırındaki ROL sütunu (GÖREV 15): resmi oyun içi pozisyon simgesi.
  // Rol bilinmiyorsa (position null) "—" kalır: simgesi yoktur.
  const mcRoleHtml = (pos) => posIconHtml(pos, roleLabel(pos), "pos-tag");

  // Takım sütunu: rol simgesi · portre · ad (+ YENİ) · K/D/A · puan değişimi.
  function mcTeamHtml(m, team) {
    const pending = m.id == null;
    const members = (m.participants || []).filter(p => p.team === team)
      .sort((a, b) => roleOrder(a.position) - roleOrder(b.position));
    return `<ul class="team ${team === 100 ? "blue" : "red"}${m.winner_team === team ? " won" : ""}">` +
      members.map(p => {
        // GÖREV 18: delta = EFEKTİF score farkı (mrScoreDelta). Bekleyen maçta
        // rating değişimi YOKTUR (§4.3): sütun hiç basılmaz; void maç / rating
        // satırı yok → soluk "—".
        const d = pending ? null : mrScoreDelta(p.rating_change);
        const deltaHtml = pending ? ""
          : d != null
            ? `<span class="delta ${d >= 0 ? "up" : "down"}">${fmtDelta(d)}</span>`
            : `<span class="delta none">—</span>`;
        // GÖREV 19: ham K/D/A adla delta ARASINDA ayrı (soluk) bir sütundur;
        // null'da span hiç basılmaz.
        const kda = kdaText(p.stats);
        const kdaHtml = kda ? `<span class="mc-kda">${kda}</span>` : "";
        const me = isMe(p.player_id);
        return `<li${me ? ` class="ac-me"` : ""}>${mcRoleHtml(p.position)}` +
          mcChampHtml(p.champion) +
          `<span class="p-who">${esc(p.display_name)}${me ? acMeSr() : ""}` +
          `${p.is_new_player ? " " + mdNewTagHtml() : ""}</span>${kdaHtml}${deltaHtml}</li>`;
      }).join("") + "</ul>";
  }

  // Başlık rozetleri (eski kartla aynı): GÖREV 23 rulet, GÖREV 41 bekleyen,
  // void maçta kazanan yazılmaz.
  function mcHeadBadgeHtml(m) {
    const winTag = `<span class="win-tag ${m.winner_team === 100 ? "blue" : "red"}">` +
      `${esc(t(m.winner_team === 100 ? "matches.win_blue" : "matches.win_red"))}</span>`;
    if (m.id == null) return `<span class="mh-badges">${pendBadgeHtml(m.status)}${winTag}</span>`;
    if (m.status === "void") return `<span class="void-badge">${esc(t("matches.void_badge"))}</span>`;
    if (m.status === "roulette") {
      return `<span class="mh-badges"><span class="rlt-badge">${esc(t("roulette.badge"))}</span>${winTag}</span>`;
    }
    return winTag;
  }

  function mhCardHtml(m) {
    const key = mrKeyOf(m);
    const o = mh.open.get(key);
    const pid = ("mh-d-" + key).replace(/[^\w-]/g, "_");
    const cls = "match-card" + (m.status === "void" ? " voided" : "") +
      (m.id == null ? " pending" : "") + (o ? " open" : "");
    return `<article class="${cls}" data-key="${esc(key)}">` +
      `<button type="button" class="match-head" aria-expanded="${!!o}" aria-controls="${pid}"` +
      ` title="${esc(t("mr.toggle"))}">` +
      `<span class="mh-when">${esc(fmtDate(m.played_at))} · ${esc(fmtDuration(m.duration_s))}</span>` +
      `${mcHeadBadgeHtml(m)}</button>` +
      `<div class="match-teams">${mcTeamHtml(m, 100)}${mcTeamHtml(m, 200)}</div>` +
      `<div class="mc-detail" id="${pid}"${o ? "" : " hidden"}>${o ? mhDetailHtml(m, o) : ""}</div>` +
      `</article>`;
  }

  async function loadMatches() {
    await fetchRoster();
    // Sözlükler bir kez yüklenir ve reject etmez; yoksa portreler yer tutucu
    // moduna düşer (maç listesi varlık yokluğunda BLOKE OLMAZ).
    await loadAssets();
    // GÖREV 41 (admin_contract §4.6): Geçmiş BEKLEYEN gönderimleri de gösterir
    // (id null, status "pending", submission_id). Yalnız burada — diğer maç
    // listesi çağrıları include_pending KULLANMAZ. Sıra backend'indir.
    // Sayfalı biçim (api_contract §3, Teoman 2026-12-04): {items, next}. Her
    // yükleme İLK sayfadan başlar; devamı "Daha fazla" (mhMore) ile gelir.
    const seq = ++mhPg.seq;
    Object.assign(mhPg, { next: null, more: false });
    const page = await api(`/matches?paged=1&limit=${MH_PAGE}&include_pending=1`);
    if (seq !== mhPg.seq) return;   // daha yeni bir yükleme başladı
    const list = (page && page.items) || [];
    mhPg.next = (page && page.next) || null;
    // GÖREV 10: profil grafiğinden detaya atlarken önbellek — yalnız işlenmiş maçlar.
    state.matches = list.filter(m => m.id != null);
    mh.list = list;
    const keys = new Set(list.map(mrKeyOf));
    for (const k of [...mh.open.keys()]) if (!keys.has(k)) mh.open.delete(k);
    mhRender();
  }

  // "Daha fazla": sonraki sayfa listenin SONUNA eklenir (baştan çizilmez → açık
  // kartlar ve stat seçimleri korunur). include_pending GÖNDERİLMEZ (bekleyenler
  // yalnız ilk sayfada). Hata listeyi bozmaz; düğme yeniden denenebilir.
  const mhMoreHtml = () => mhPg.next
    ? `<button type="button" class="cp-btn pm-more" data-mh="more"${mhPg.more ? " disabled" : ""}>` +
      `${esc(t(mhPg.more ? "common.loading" : "matches.more"))}</button>` : "";

  function mhRenderMore() {
    const w = $("#match-more");
    if (w) w.innerHTML = mh.list.length ? mhMoreHtml() : "";
  }

  async function mhMore() {
    if (!mhPg.next || mhPg.more) return;
    const seq = mhPg.seq;
    mhPg.more = true;
    mhRenderMore();
    try {
      const page = await api(`/matches?paged=1&limit=${MH_PAGE}&before=${encodeURIComponent(mhPg.next)}`);
      if (seq !== mhPg.seq) return;
      const items = (page && page.items) || [];
      mh.list = mh.list.concat(items);
      state.matches = state.matches.concat(items.filter(m => m.id != null));
      mhPg.next = (page && page.next) || null;
      const box = $("#match-list");
      if (box && currentView === "matches") {
        const tmp = document.createElement("div");
        tmp.innerHTML = items.map(mhCardHtml).join("");
        mhAfterRender(tmp);
        box.append(...tmp.children);
      }
    } catch (e) {
      if (seq !== mhPg.seq) return;
      toast(e.message);
    } finally {
      if (seq === mhPg.seq) mhPg.more = false;
    }
    if (seq === mhPg.seq && currentView === "matches") mhRenderMore();
  }

  function mhDetailHtml(m, o) {
    if (o.err) return `<p class="ps-empty">${esc(o.err)}</p>`;
    const d = m.id == null ? o.m : m;
    if (!d) return `<p class="ps-empty">${esc(t("common.loading"))}</p>`;
    return matchDetailHtml(d, o.stat);
  }

  function mhAfterRender(root) {
    ddBindImages(root);
    bindBuildTips(root);
  }

  function mhRender() {
    const box = $("#match-list");
    closeBuildTip();
    box.innerHTML = mh.list.length
      ? mh.list.map(mhCardHtml).join("")
      : `<p class='empty'>${t("matches.empty")}</p>`;
    mhAfterRender(box);
    mhRenderMore();
  }

  // Tek kartın yeniden çizimi: liste baştan kurulmaz, klavye odağı karta iade edilir.
  function mhRerender(key, focusSel) {
    const card = document.querySelector(`#match-list .match-card[data-key="${CSS.escape(key)}"]`);
    const m = mh.list.find(x => mrKeyOf(x) === key);
    if (!card || !m) return;
    closeBuildTip();
    const hadFocus = card.contains(document.activeElement);
    const tmp = document.createElement("div");
    tmp.innerHTML = mhCardHtml(m);
    const fresh = tmp.firstElementChild;
    card.replaceWith(fresh);
    mhAfterRender(fresh);
    if (hadFocus) {
      const target = (focusSel && fresh.querySelector(focusSel)) || fresh.querySelector(".match-head");
      target.focus({ preventScroll: true });
    }
  }

  async function mhToggle(key) {
    if (mh.open.has(key)) { mh.open.delete(key); mhRerender(key); return; }
    const m = mh.list.find(x => mrKeyOf(x) === key);
    if (!m) return;
    const o = { stat: MD_STATS[0].key, err: "", m: null };
    mh.open.set(key, o);
    mhRerender(key);
    if (m.id != null) return;
    // Bekleyen maç (GÖREV 41, §4.4): bu arada onaylandıysa yanıt {state:
    // "approved", match_id} → işlenmiş maç çizilir; reddedildiyse üyeye 404
    // döner → liste tazelenir.
    let d;
    try {
      d = await api(`/submissions/${Number(m.submission_id)}`);
      if (d && d.state === "approved" && d.match_id != null) d = await api(`/matches/${Number(d.match_id)}`);
    } catch (e) {
      if (mh.open.get(key) !== o) return;
      if (e.status === 401) return;
      if (e.status === 404) {
        mh.open.delete(key);
        toast(t("matches.pending_gone"), "warn");
        if (currentView === "matches") loadMatches().catch(err => toast(err.message));
        return;
      }
      o.err = e.message;
    }
    if (mh.open.get(key) !== o) return;
    o.m = d || null;
    if (currentView === "matches") mhRerender(key);
  }

  // Kart tıklaması → aç/kapa anahtarı. Açık detayın içi ve başlık dışındaki
  // denetimler kartı AÇIP KAPATMAZ; başlık düğmesi ve kartın geri kalanı açar.
  function mhToggleKey(e) {
    if (e.target.closest(".mc-detail")) return null;
    const ctl = e.target.closest("button, a, select, input, label");
    if (ctl && !ctl.matches(".match-head")) return null;
    const card = e.target.closest(".match-card");
    return card ? card.dataset.key : null;
  }

  $("#match-more").addEventListener("click", (e) => {
    if (e.target.closest('[data-mh="more"]')) mhMore();
  });

  // Olay delegasyonu: #match-list kalıcıdır → dinleyici TEK KEZ bağlanır.
  $("#match-list").addEventListener("click", (e) => {
    const statBtn = e.target.closest(".mc-detail .md-statbtn");
    if (statBtn) {
      const key = statBtn.closest(".match-card").dataset.key;
      const o = mh.open.get(key);
      if (o) {
        o.stat = statBtn.dataset.stat;
        mhRerender(key, `.md-statbtn[data-stat="${CSS.escape(o.stat)}"]`);
      }
      return;
    }
    // Açık detaydaki ad → grup oyuncu profili (kart satırındaki ad düz metindir).
    const nameBtn = e.target.closest(".mc-detail .md-name-btn");
    if (nameBtn) {
      if (nameBtn.dataset.player) openProfile(Number(nameBtn.dataset.player), "matches");
      return;
    }
    const key = mhToggleKey(e);
    if (key) mhToggle(key);
  });

  // ── 3b) Maç detayı (GÖREV 8) ──────────────────────────────────
  // Yeni endpoint YOK: veri, Geçmiş ekranının zaten çektiği GET /matches
  // yanıtındaki `participants[].stats` alanından gelir; kart tıklanınca o maç
  // nesnesi state'e konur ve görünüm ondan çizilir (yeniden istek atılmaz).
  //
  // Gösterim (tasarım KS1, GÖREV 9): 4 stat düğmesi (gold / hasar / CS / vizyon)
  // + rol eşleşmeli satırlar (sol mavi = team 100, sağ kırmızı = team 200).
  // Her oyuncu satırında:
  //   (a) karşılıklı bar — ölçek GLOBAL'dir: seçili statta maçtaki 10 oyuncunun
  //       en büyük değeri %100'dür, herkes ona oranlanır; en iyi bar pirinç
  //       çerçeve + parıltı, değeri de ⭐ alır (eşitlikte hepsi alır),
  //   (b) ibre — koridor payı mavi/(mavi+kırmızı); %50 çentikli ray üzerinde
  //       önde olan takımın renginde üçgen iğne (fark <%2 ise nötr gri).
  // TOPLAM satırında bar YOKTUR: iki büyük takım değeri + büyütülmüş takım
  // ibresi. Toplamlar global ölçeğe DAHİL EDİLMEZ (yoksa 10 oyuncu barı
  // toplamın yanında ezilirdi).
  // BUILD (GÖREV 14) düğmelerin İLKİDİR ve bar/ibre çizmez: aynı rol-eşleşmeli
  // satırlarda iki tarafın şampiyon portresi + eşya ikonları gösterilir.
  const MD_STATS = [
    { key: "build", label: "matchdetail.stat_build", build: true },
    { key: "gold", label: "matchdetail.stat_gold", big: true },
    { key: "damage_to_champs", label: "matchdetail.stat_damage", big: true },
    { key: "cs", label: "matchdetail.stat_cs", big: false },
    { key: "vision_score", label: "matchdetail.stat_vision", big: false },
  ];

  // Değerler nullable (contract: stats alanları nullable) → "—" ve 0 genişlikte bar.
  const mdFmt = (stat, v) =>
    v == null ? "—"
      : stat.big ? t("matchdetail.thousands", { n: (v / 1000).toFixed(1) })
      : String(v);
  const mdValue = (p, key) => {
    const v = p && p.stats ? p.stats[key] : null;
    return typeof v === "number" ? v : null;
  };

  // Satır eşleştirme: önce kanonik rol sırasıyla İKİ tarafta da bulunan roller
  // eşlenir (mükerrer rol olursa listede ilk gelen eşlenir), artakalanlar
  // listelenme sırasıyla kalan satırlara düşer ve rol etiketi "?" olur.
  // Canlıda position'ı null/mükerrer olan eski maçlar bu yolu kullanır.
  function mdRows(m) {
    const blue = m.participants.filter(p => p.team === 100);
    const red = m.participants.filter(p => p.team === 200);
    const rows = [];
    for (const role of ROLES) {
      const bi = blue.findIndex(p => p.position === role);
      const ri = red.findIndex(p => p.position === role);
      if (bi === -1 || ri === -1) continue;
      rows.push({ role, blue: blue.splice(bi, 1)[0], red: red.splice(ri, 1)[0] });
    }
    while (blue.length || red.length)
      rows.push({ role: null, blue: blue.shift() || null, red: red.shift() || null });
    return rows;
  }

  // side: {id, name, champ, value} — eşleşmeyen satırda taraf boş olabilir.
  // id = player_id (contract §3 katılımcı alanı): ad düğmesi profili buradan açar.
  // Oyuncunun bu maçtaki puan değişimi (arayüz turu 2026-12-04, D): eski Geçmiş
  // kartı herkesinkini gösteriyordu, ortak satır yalnız bakış açısınınkini →
  // açılan detayda her oyuncuya geri geldi. Bekleyen maçta (id null) yoktur;
  // rating_change null (rulet) ise hiçbir şey çizilmez.
  const mdDeltaOf = (p, pend) => (!p || pend ? null : mrScoreDelta(p.rating_change));
  const mdSide = (p, key, pend) =>
    p ? { id: p.player_id, name: p.display_name, champ: p.champion, value: mdValue(p, key),
          kda: kdaText(p.stats), delta: mdDeltaOf(p, pend), isNew: !!p.is_new_player }
      : { id: null, name: "—", champ: null, value: null, kda: null, delta: null, isNew: false };

  // KDA parçası (GÖREV 19) — oyuncu satırı ad hücresinin KALICI parçasıdır:
  // beş sekmenin ortak satır başlığında durur, sekme değişince kaybolmaz.
  // Ayna düzen: mavi tarafta adın/alt yazının SONUNA, kırmızı tarafta BAŞINA
  // eklenir (merkeze en yakın uç). null → boş string (hiç gösterilmez).
  // Puan değişimi (D) KDA'nın merkeze bakan yanında küçük renkli ektir
  // (mevcut delta biçimi fmtDelta + .delta up/down); KDA yoksa da tek başına durur.
  const mdDeltaHtml = (d) => typeof d !== "number" ? ""
    : `<span class="md-delta delta ${d >= 0 ? "up" : "down"}">${fmtDelta(d)}</span>`;
  const mdKdaHtml = (kda, side, delta) => {
    const k = kda ? `<span class="md-kda">${kda}</span>` : "";
    const d = mdDeltaHtml(delta);
    if (!k && !d) return "";
    return side === "blue" ? " " + k + (k && d ? " " : "") + d : d + (k && d ? " " : "") + k + " ";
  };
  // Takım toplamı: null'lar toplama girmez; hepsi null ise toplam da null'dır.
  const mdTeamSum = (parts, key) => {
    const vals = parts.map(p => mdValue(p, key)).filter(v => v != null);
    return vals.length ? vals.reduce((a, b) => a + b, 0) : null;
  };
  // Global ölçek: yalnız OYUNCU değerleri (toplam hariç), null'lar yok sayılır.
  // Hiç değer yoksa 0 → tüm barlar boş kalır, değerler "—" gösterilir.
  const mdGlobalMax = (m, key) => {
    const vals = m.participants.map(p => mdValue(p, key)).filter(v => v != null);
    return vals.length ? Math.max(...vals) : 0;
  };
  const mdLead = (a, b) => (a != null && a >= (b == null ? -1 : b) ? " lead" : "");

  // İbre: pay = mavi/(mavi+kırmızı), null = 0 sayılır. İki değer de null/0 ise
  // gösterilecek pay yoktur → boş string döner (satır gizlenir).
  function mdGaugeHtml(lv, rv, cls, titleKey) {
    const sum = (lv || 0) + (rv || 0);
    if (sum <= 0) return "";
    const pct = ((lv || 0) / sum) * 100;
    const side = Math.abs(pct - 50) < 2 ? "neutral" : (pct >= 50 ? "blue" : "red");
    const title = t(titleKey, { pct: pct.toFixed(0) });
    return `<div class="${cls}">
          <div class="md-rail"></div><div class="md-notch"></div>
          <div class="md-needle ${side}" style="left:${pct.toFixed(1)}%" title="${esc(title)}"></div>
        </div>`;
  }

  // Satır ortasındaki rol göstergesi: Geçmiş kartlarıyla AYNI resmî simge
  // (ortak posIconHtml). Simge çizilemezse ya da satır eşleşmemişse (role null,
  // etiket "?") eski metin kısaltma aynen kalır. Beş sekme de bunu kullanır.
  const mdRoleHtml = (role) => posIconHtml(role, role ? roleAbbr(role) : "?", "md-role");

  // Satır başlığındaki ad hücresi — BEŞ sekmenin de (build dahil) ortak şablonu.
  // Oyuncu biliniyorsa profile giden GERÇEK düğmedir (Sıralama'daki .name-link
  // deseni: Tab ile odaklanır, Enter/Space çalışır), eşleşmeyen taraf ("—") ve
  // TOPLAM satırı düz metin kalır. Şampiyon alt yazısı tıklama alanına dahildir.
  // inner ZATEN kaçırılmış HTML'dir (esc çağıranda yapılır).
  // mdCtx (GÖREV 39 2. tur): maç detayı SİSTEM PROFİLİ kartının içinde çizilirken
  // maç başka bir grubundur — player_id seçili grubun oyuncusu DEĞİLDİR. O an
  // kimlik profile_id'den okunur: düğme data-profile taşır, "kendi satırım"
  // izleyenin profile_id'siyle eşleşir. Yalnız spDetailHtml çizim süresince doludur.
  let mdCtx = null;   // { profiles: Map(player_id → profile_id|null), me: profile_id }
  // mdPlain (GÖREV 41): Yönetim › Onay kartında maç görünümü profil bağlantısız
  // çizilir (inceleme kartından sayfa değişmez). Yalnız kart çizimi süresince true.
  let mdPlain = false;
  // Onay bekleyen maçta grupta YENİ açılacak oyuncu (player_id null,
  // is_new_player): profil bağlantısı yok, küçük "yeni" işareti var.
  const mdNewTagHtml = () => `<span class="md-new-tag">${esc(t("matches.new_player_tag"))}</span>`;
  // BUILD portresinin pirinç çerçevesi: mdNameHtml'in "kendi satırım" kuralının
  // AYNISI (mdCtx varsa profile_id, yoksa isMe; mdPlain'de ve id yoksa vurgu yok).
  function mdMine(id) {
    if (id == null || mdPlain) return false;
    if (!mdCtx) return isMe(id);
    const pid = mdCtx.profiles.get(id);
    return pid != null && pid === mdCtx.me;
  }
  function mdNameHtml(side, id, inner) {
    if (id == null || mdPlain) return `<span class="md-name ${side}">${inner}</span>`;
    // GÖREV 39: kendi satırım (beş sekmede de aynı şablon → tek yerde işaretlenir).
    const pid = mdCtx ? mdCtx.profiles.get(id) : undefined;
    const mine = mdCtx ? pid != null && pid === mdCtx.me : isMe(id);
    const me = mine ? " ac-me" : "";
    const prof = mdCtx ? ` data-profile="${pid == null ? "" : Number(pid)}"` : "";
    const title = t(mdCtx ? "sysprofile.open_profile" : "matchdetail.open_profile");
    return `<button type="button" class="md-name md-name-btn ${side}${me}" data-player="${id}"${prof}` +
      ` title="${esc(title)}"><span class="md-name-txt">${inner}</span>` +
      (mine ? `<span class="ac-sr">${esc(t("account.me_sr"))}</span>` : "") + `</button>`;
  }

  function mdRowHtml(roleHtml, left, right, stat, gmax) {
    const lv = left.value, rv = right.value;
    const width = (v) => (gmax > 0 && v != null ? (v / gmax) * 100 : 0).toFixed(1);
    const isMax = (v) => gmax > 0 && v === gmax;
    // ⭐ yeri HER satırda ayrılır (en iyi değilse görünmez): değer sütunları eşit
    // genişlikte kalır, barlar ve ibre rayları satırdan satıra hizalı durur.
    const star = (on) => on
      ? `<span class="md-star" title="${esc(t("matchdetail.best_title"))}">⭐</span>`
      : `<span class="md-star off" aria-hidden="true">⭐</span>`;
    return `<div class="md-row">
        <div class="md-row-names">
          ${mdNameHtml("blue", left.id,
            esc(left.name) + (left.isNew ? " " + mdNewTagHtml() : "") + (left.champ ? ` <span class="md-champ">· ${esc(left.champ)}</span>` : "")
            + mdKdaHtml(left.kda, "blue", left.delta))}
          ${roleHtml}
          ${mdNameHtml("red", right.id,
            mdKdaHtml(right.kda, "red", right.delta)
            + (right.champ ? `<span class="md-champ">${esc(right.champ)} · </span>` : "") + esc(right.name)
            + (right.isNew ? " " + mdNewTagHtml() : ""))}
        </div>
        <div class="md-bars">
          <span class="md-val left${mdLead(lv, rv)}">${star(isMax(lv))} ${mdFmt(stat, lv)}</span>
          <div class="md-track">
            <div class="md-half left"><div class="md-fill${isMax(lv) ? " best" : ""}" style="width:${width(lv)}%"></div></div>
            <div class="md-center-line"></div>
            <div class="md-half right"><div class="md-fill${isMax(rv) ? " best" : ""}" style="width:${width(rv)}%"></div></div>
          </div>
          <span class="md-val right${mdLead(rv, lv)}">${mdFmt(stat, rv)} ${star(isMax(rv))}</span>
        </div>
        ${mdGaugeHtml(lv, rv, "md-gauge", "matchdetail.gauge_title")}
      </div>`;
  }

  // TOPLAM: bar yok — yatay karşılaştırmayı iki büyük sayı + takım ibresi yapar.
  // İbre gizlenirse yerine boş bir esnek alan kalır (sayılar kenarlarda durur).
  function mdTotalHtml(m, stat) {
    const bv = mdTeamSum(m.participants.filter(p => p.team === 100), stat.key);
    const rv = mdTeamSum(m.participants.filter(p => p.team === 200), stat.key);
    const gauge = mdGaugeHtml(bv, rv, "md-team-gauge", "matchdetail.team_gauge_title")
      || `<div class="md-team-gauge"></div>`;
    return `<div class="md-row md-total">
        <div class="md-row-names">
          <span class="md-name">&nbsp;</span>
          <span class="md-role">${t("matchdetail.total")}</span>
          <span class="md-name">&nbsp;</span>
        </div>
        <div class="md-team-vals">
          <span class="md-team-val blue${mdLead(bv, rv)}">${mdFmt(stat, bv)}<small>${t("matchdetail.blue_team")}</small></span>
          ${gauge}
          <span class="md-team-val red${mdLead(rv, bv)}">${mdFmt(stat, rv)}<small>${t("matchdetail.red_team")}</small></span>
        </div>
      </div>`;
  }

  // ── Maç detayı: BUILD satırları (GÖREV 14, "mb-" = match build) ──
  // Slot sayısı EOG envanteriyle aynıdır: 6 eşya + son slotta totem. Eksik slotlar
  // boş kutu olarak çizilir ki satırlar hizada kalsın.
  // items alanı üç durumu ayırır (api_contract §3): NULL = bilinmiyor (kısa metin),
  // [] = bilgi var/envanter boş (boş slotlar), dolu dizi = HAM sıra.
  const MB_SLOTS = 7;

  // Ziynet eşyası HER ZAMAN 7. (son) slotta durur. EOG envanteri totemi ortada
  // bırakabiliyor (oyuncu envanterinde nereye düştüyse orada); satırlar arasında
  // göz karşılaştırması yapılabilsin diye görüntü sırası sabitlenir.
  // SADECE GÖRÜNTÜ SIRASIDIR: API/mock verisi ve tooltip içerikleri değişmez.
  // Varlıklar yoksa etiket bilinmez → tahmin YOK, ham sıra aynen korunur.
  // Dönüş dizisinde null = boş kutu (boşluklar totemden ÖNCE, sona doğru toplanır).
  function mbOrderItems(list) {
    if (!DD.items) return list;
    const i = list.findIndex(itemIsTrinket);
    // Totem yoksa ham sıra: 7 eşya da yerinde kalır, eksikler sonda boş kutu olur.
    if (i === -1) return list;
    // Birden çok Trinket etiketli eşya varsa yalnız İLKİ sona taşınır, diğerleri
    // normal sırasında kalır. i çıkarıldığı için rest en fazla MB_SLOTS-1 uzundur.
    const rest = list.slice(0, i).concat(list.slice(i + 1));
    while (rest.length < MB_SLOTS - 1) rest.push(null);
    rest.push(list[i]);
    return rest;
  }

  // Tooltip taşıyan slot: role="img" + tabindex → klavyeyle odaklanır ama
  // TIKLANABİLİR DEĞİLDİR (button değil, bir yere gitmez). Ad/açıklama data-*
  // özniteliklerinde taşınır: tooltip açılırken yeniden çeviri gerekmez.
  const mbSlotHtml = (cls, label, name, desc, icon) =>
    `<span class="mb-slot ${cls}" tabindex="0" role="img" aria-label="${esc(label)}"` +
    ` data-name="${esc(name)}" data-desc="${esc(desc)}">${icon}</span>`;

  function mbItemHtml(id) {
    const name = itemName(id);
    const desc = itemDesc(id);
    // Erişilebilir ad açıklamayı da taşır: tooltip aria-hidden'dır (rozet deseni).
    return mbSlotHtml("mb-item", desc ? name + " — " + desc : name, name, desc,
      ddIconHtml(itemIconSrc(id), itemPh(id), "item"));
  }

  // Sınıf adı "mb-empty"dir, "empty" DEĞİL: global `.empty` (ortalı boş-durum
  // paragrafı, padding: 40px 0) slotu 26x26 yerine 26x82 çiziyor, satırı
  // şişiriyordu. Bu tuzağa dördüncü düşüş (.hl-none / .rb-none / .mc-none).
  const mbEmptySlot = () => `<span class="mb-slot mb-empty" aria-hidden="true"></span>`;

  function mbChampHtml(champ) {
    const name = champ || t("matchdetail.champ_unknown");
    return mbSlotHtml("mb-champ", name, name, "",
      ddIconHtml(champIconSrc(champ), champPh(champ), "champ"));
  }

  // Eşya gövdesi (7 yuva): BUILD satırı ve maç satırı (mr-items) ORTAK kullanır.
  function mbItemsHtml(items) {
    if (items == null) return `<span class="mb-none">${t("matchdetail.no_items")}</span>`;
    const list = mbOrderItems(Array.isArray(items) ? items.slice(0, MB_SLOTS) : []);
    const slots = list.map(id => (id == null ? mbEmptySlot() : mbItemHtml(id)));
    while (slots.length < MB_SLOTS) slots.push(mbEmptySlot());
    return `<span class="mb-items">${slots.join("")}</span>`;
  }

  // BUILD K/D/A (UI CHANGES v2 madde 2, "B — İki satır, büyük portre"): başlık
  // yazı tipinde büyük sayı; eğik çizgiler soluk/ince, ÖLÜM sayısı AYRI öğedir
  // (kırmızı metin tonu). k/d/a'dan biri null → hiç basılmaz (kdaText kuralı).
  // Puan değişimi HÜCRESİ sabit genişliklidir (CSS .md-delta); değişim yoksa
  // (bekleyen maç vb.) boş yer tutucu basılır → K/D/A yerinden oynamaz.
  const MB_DELTA_PH = `<span class="md-delta mb-delta-ph" aria-hidden="true"></span>`;
  function mbKdaHtml(stats) {
    if (!kdaText(stats)) return "";
    const sl = `<span class="mb-sl">/</span>`;
    return `<span class="mb-kda"><span class="mb-k">${Number(stats.kills)}</span>${sl}` +
      `<span class="mb-d">${Number(stats.deaths)}</span>${sl}` +
      `<span class="mb-a">${Number(stats.assists)}</span></span>`;
  }

  // Oyuncu hücresi İKİ satırdır: dış kenarda büyük portre (mbChampHtml — ipucu
  // davranışı aynı), yanında üst satır AD · K/D/A · puan değişimi, alt satır
  // EŞYALAR (mbItemsHtml — yuva boyutu/boş yuva/"Eşya bilgisi yok" aynen).
  // Kırmızı taraf CSS ile aynalanır (row-reverse): DOM sırası iki tarafta aynı.
  // Ad hücresi beş sekmenin ortak şablonudur (mdNameHtml: profil düğmesi,
  // mdCtx/mdPlain bağlamı, ac-me + acMeSr); YENİ etiketi adın içinde kalır.
  // Eşleşmeyen taraf (p null) yalnız "—" taşır.
  function mbPlayerHtml(p, side, pend) {
    if (!p) return `<div class="mb-pl ${side} mb-pl-none"><span class="md-name ${side}">—</span></div>`;
    const name = esc(p.display_name) + (p.is_new_player ? " " + mdNewTagHtml() : "");
    return `<div class="mb-pl ${side}${mdMine(p.player_id) ? " mb-me" : ""}">` +
      mbChampHtml(p.champion) +
      `<div class="mb-pl-body">` +
        `<div class="mb-pl-top">${mdNameHtml(side, p.player_id, name)}` +
          `${mbKdaHtml(p.stats)}${mdDeltaHtml(mdDeltaOf(p, pend)) || MB_DELTA_PH}</div>` +
        mbItemsHtml(p.items) +
      `</div></div>`;
  }

  // Koridor satırı: sol (mavi) oyuncu · ortada rol simgesi · sağ (kırmızı) oyuncu.
  // Diğer dört sekmenin satırı (mdRowHtml) bundan BAĞIMSIZDIR, değişmedi.
  function mbRowHtml(roleHtml, blue, red, pend) {
    return `<div class="md-row mb-row">${mbPlayerHtml(blue, "blue", pend)}` +
      `${roleHtml}${mbPlayerHtml(red, "red", pend)}</div>`;
  }

  // Tooltip: rozet vitrinindeki (pb-tip) desenin aynısı — hover VE odakta açılır,
  // ayrılınca/Esc ile kapanır, kutu kenardan taşarsa ölçülüp içeri çekilir.
  let buildTipOwner = null;

  function openBuildTip(el) {
    if (!el || buildTipOwner === el) return;
    closeBuildTip();
    const name = el.dataset.name || "";
    const desc = el.dataset.desc || "";
    if (!name) return;
    el.insertAdjacentHTML("beforeend",
      `<span class="mb-tip" aria-hidden="true">
         <span class="mb-tip-name">${esc(name)}</span>
         ${desc ? `<span class="mb-tip-desc">${esc(desc)}</span>` : ""}
       </span>`);
    buildTipOwner = el;
    const tip = el.querySelector(".mb-tip");
    // Maç satırında (mr-) eşyalar .mb-graph dışında durur: kutu satırın kendisidir.
    const box = el.closest(".mb-graph, .mr-row");
    if (!tip || !box) return;
    const tr = tip.getBoundingClientRect();
    const br = box.getBoundingClientRect();
    const shift = tr.left < br.left ? br.left - tr.left
      : tr.right > br.right ? br.right - tr.right : 0;
    if (shift) tip.style.marginLeft = Math.round(shift) + "px";
  }

  function closeBuildTip() {
    const tip = document.querySelector(".mb-tip");
    if (tip) tip.remove();
    buildTipOwner = null;
  }

  // ── Maç detayı: RULET bölümü (GÖREV 23, "rlt-" öneki) ─────────
  // Veri maç yanıtındaki `roulette` alanından gelir (api_contract §3): oturum
  // yoksa null → bölüm hiç çizilmez. Atama kaydı team/ad taşımaz; ikisi de
  // participants'tan player_id ile çözülür (contract iki kümenin birebir aynı
  // olduğunu garanti eder; yine de eşleşmeyen kayıt savunmalı "?" gösterir).
  // bought üç değerlidir: true ✓ / false ✗ / null ? ("items" NULL → doğrulanamadı).
  function rlMark(v) {
    return v === true ? `<span class="rlt-mk ok" aria-hidden="true">✓</span>`
      : v === false ? `<span class="rlt-mk no" aria-hidden="true">✗</span>`
      : `<span class="rlt-mk unk" aria-hidden="true">?</span>`;
  }

  function rlDetailRow(a, part) {
    const side = part && part.team === 200 ? "red" : "blue";
    const name = part ? part.display_name : "#" + a.player_id;
    const boughtKey = a.bought === true ? "roulette.bought_yes"
      : a.bought === false ? "roulette.bought_no" : "roulette.bought_unknown";
    return `<li class="rlt-mrow ${side}">
        <div class="rlt-mtop">
          ${posIconHtml(a.position, a.position ? roleAbbr(a.position) : "?", "rlt-role")}
          <span class="rlt-mname">${esc(name)}</span>
          <span class="rlt-mchamp">${ddIconHtml(champIconSrc(a.champion), champPh(a.champion), "champ")}<span>${esc(a.champion)}</span></span>
        </div>
        <div class="rlt-items">${(a.item_ids || []).map(rlItemHtml).join("")}</div>
        <div class="rlt-mflags">
          <span>${rlMark(a.bought)} ${t(boughtKey)}</span>
          <span>${rlMark(a.won === true)} ${t(a.won === true ? "roulette.won_yes" : "roulette.won_no")}</span>
        </div>
      </li>`;
  }

  function rouletteSectionHtml(m) {
    const r = m.roulette;
    if (!r || !Array.isArray(r.assignments)) return "";
    const byId = new Map(m.participants.map(p => [p.player_id, p]));
    const rows = [...r.assignments]
      .sort((a, b) => {
        const ta = (byId.get(a.player_id) || {}).team || 0;
        const tb = (byId.get(b.player_id) || {}).team || 0;
        return (ta - tb) || (roleOrder(a.position) - roleOrder(b.position));
      })
      .map(a => rlDetailRow(a, byId.get(a.player_id)));
    // fix-3: "Rulet bağlantısını çöz" düğmesi buradan KALDIRILDI — uç artık
    // idaridir (POST /matches/{id}/roulette/unlink, grup admini) ve arayüzü
    // Kontrol Paneli'nin Maçlar sekmesindedir.
    return `<section class="rlt-sec">
        <h3 class="ps-title">${t("roulette.section_title")}</h3>
        <ul class="rlt-mlist">${rows.join("")}</ul>
      </section>`;
  }

  // statKey: sistem profilindeki her açık kart KENDİ stat seçimini tutar
  // (verilmezse maç detay ekranının state.matchStat'ı).
  function matchDetailHtml(m, statKey) {
    const stat = MD_STATS.find(s => s.key === (statKey || state.matchStat)) || MD_STATS[0];
    const voided = m.status === "void";
    // Void maç kazananını değil void rozetini taşır (Geçmiş kartıyla aynı kural).
    // Rulet maçı (GÖREV 23) kazanan etiketinin yanında RULET rozeti de taşır.
    const outcome = voided
      ? `<span class="md-void">${t("matches.void_badge")}</span>`
      : `<span class="${m.winner_team === 100 ? "win-blue" : "win-red"}">${
          m.winner_team === 100 ? t("matches.win_blue") : t("matches.win_red")}</span>`;
    const rltTag = m.status === "roulette"
      ? ` <span class="rlt-badge">${t("roulette.badge")}</span>` : "";
    // GÖREV 41: onay bekleyen / reddedilmiş gönderimin önizlemesi (id null) —
    // maç numarası yoktur; rating değişimi alanları null'dır (zaten çizilmez).
    const pend = m.id == null;
    const head =
      `<header class="md-head">
         <div class="md-title">${pend ? esc(t(m.status === "rejected" ? "matchdetail.title_rejected" : "matchdetail.title_pending"))
           : t("matchdetail.title", { id: m.id })} — ${outcome}${rltTag}${pend ? " " + pendBadgeHtml(m.status) : ""}</div>
         <div class="md-meta">${fmtDate(m.played_at)} · ${fmtDuration(m.duration_s)}</div>
       </header>`;
    const statbar =
      `<div class="md-statbar">` +
      MD_STATS.map(s =>
        `<button type="button" class="md-statbtn${s.key === stat.key ? " active" : ""}" data-stat="${s.key}">${t(s.label)}</button>`
      ).join("") + `</div>`;
    // RULET bölümü (GÖREV 23) beş sekmenin de altında kalıcıdır (roulette null → boş).
    const rltSec = rouletteSectionHtml(m);
    // BUILD: bar/ibre/TOPLAM yok, gösterge yerine ikon satırları (GÖREV 14).
    if (stat.build) {
      const buildRows = mdRows(m)
        .map(r => mbRowHtml(mdRoleHtml(r.role), r.blue, r.red, pend)).join("");
      return head + statbar + `<div class="md-graph mb-graph">${buildRows}</div>` +
        `<p class="md-hint">${t("matchdetail.build_hint")}</p>` + rltSec;
    }
    const gmax = mdGlobalMax(m, stat.key);
    const rows = mdRows(m).map(r =>
      mdRowHtml(mdRoleHtml(r.role), mdSide(r.blue, stat.key, pend), mdSide(r.red, stat.key, pend), stat, gmax)
    ).join("");
    const keys =
      `<div class="md-keys">
         <span><i class="md-sw blue"></i>${t("common.blue")}</span>
         <span><i class="md-sw red"></i>${t("common.red")}</span>
         <span><span class="md-star">⭐</span> ${t("matchdetail.legend_best")}</span>
         <span><span class="md-key-needle">▼</span> ${t("matchdetail.legend_gauge")}</span>
       </div>`;
    return head + statbar + `<div class="md-graph">${rows}${mdTotalHtml(m, stat)}</div>` +
      keys + `<p class="md-hint">${t("matchdetail.hint")}</p>` + rltSec;
  }

  // from: detayın hangi görünümden açıldığı — "matches" (Geçmiş kartı) ya da
  // "profile" (GÖREV 10: rating tarihçesi grafiğindeki nokta). Geri düğmesi ve
  // yanan sekme (tabOf) buna bakar.
  function openMatchDetail(m, from) {
    // Profilden geliniyorsa profilin bağlamı (kim, kendi geri hedefi, grafik
    // aralığı) yığına konur: detayın geri düğmesi TAM o profile döner (GÖREV 15).
    if (from === "profile") pushBack(profileFrame());
    else clearBack();   // Geçmiş kartı: yeni zincirin başı
    state.matchDetail = m;
    state.matchFrom = from === "profile" ? "profile" : "matches";
    showView("matchdetail");
  }
  $("#btn-matchdetail-back").addEventListener("click", () => {
    if (state.matchFrom === "profile") { goBack("profile", "leaderboard"); return; }
    clearBack();
    showView(state.matchFrom);
  });

  // Geri düğmesi metni burada yazılır → dil değişiminde de kendiliğinden tazelenir.
  async function loadMatchDetail() {
    $("#btn-matchdetail-back").textContent =
      t(state.matchFrom === "profile" ? "common.back_profile" : "common.back_matches");
    const box = $("#matchdetail-body");
    const m = state.matchDetail;
    closeBuildTip();   // yeniden çizim açık tooltip'in düğümünü siler
    if (!m) {
      box.innerHTML = `<p class='empty'>${t("matchdetail.no_match")}</p>`;
      return;
    }
    // Varlık sözlükleri bir kez yüklenir; yoksa yer tutucu modunda çizilir (GÖREV 14).
    await loadAssets();
    box.innerHTML = matchDetailHtml(m);
    ddBindImages(box);
    bindBuildTips(box);
    // Stat değişimi salt gösterimdir: istek atılmaz, aynı maç nesnesi yeniden çizilir.
    box.querySelectorAll(".md-statbtn").forEach(btn =>
      btn.addEventListener("click", () => {
        state.matchStat = btn.dataset.stat;
        loadMatchDetail();
      }));
    // Satır başlığındaki ad → o oyuncunun profili (GÖREV 15). "matchdetail"
    // kaynağı geri zincirine bu maçın bağlamını koydurur.
    box.querySelectorAll(".md-name-btn").forEach(btn =>
      btn.addEventListener("click", () => openProfile(Number(btn.dataset.player), "matchdetail")));
  }

  // Fare ve klavye aynı tooltip'i açar; ayrılmak (mouseleave/blur) kapatır.
  // Açma "toggle" DEĞİLDİR: fare tıklamasında focus+click ard arda gelir, toggle
  // olsaydı tooltip açılıp hemen kapanırdı (rozet vitrinindeki ders).
  function bindBuildTips(root) {
    root.querySelectorAll(".mb-slot[tabindex]").forEach(el => {
      const close = () => { if (buildTipOwner === el) closeBuildTip(); };
      el.addEventListener("mouseenter", () => openBuildTip(el));
      el.addEventListener("mouseleave", close);
      el.addEventListener("focus", () => openBuildTip(el));
      el.addEventListener("blur", close);
    });
  }

  // ── 4) Collector sağlığı (GÖREV 13; GÖREV 20 ile kendi sekmesine taşındı) ──
  // Veri: GET /health/collectors (api_contract §6). Normal sekme gibi çözülür
  // (META deseni, GÖREV 17), geri düğmesi yoktur. Otomatik polling YOK —
  // görünüm açılınca bir kez çekilir, "Yenile" elle tazeler (basit kalsın;
  // heartbeat aralığı zaten dakikalar mertebesinde).
  //
  // EŞİKLER UI SABİTİDİR: contract'ta yoktur, backend bu ayrımı bilmez. Değişirse
  // yalnız burası değişir (yanıt şekli aynı kalır).
  //   < 15 dk → çevrimiçi · < 24 sa → bugün görüldü · ≥ 24 sa → uzun süredir yok
  // Renk TEK BAŞINA taşıyıcı değildir: üç durumun üçünde de durum METNİ değişir
  // (nokta rengi yalnız aynı bilgiyi tekrarlar).
  const CH_ONLINE_MS = 15 * 60 * 1000;      // "çevrimiçi" eşiği (UI sabiti)
  const CH_TODAY_MS = 24 * 60 * 60 * 1000;  // "bugün görüldü" eşiği (UI sabiti)

  // Çoğul kuralı sözlüktedir: <base>_one / <base>_other. İngilizce'de "1 minute
  // ago" ≠ "3 minutes ago"; Türkçe'de iki anahtar da aynı metni taşır.
  const chPlural = (base, n) => t(base + (n === 1 ? "_one" : "_other"), { n });

  // Göreli zaman: "az önce" / "3 dk önce" / "2 sa önce" / "3 gün önce".
  // Bozuk/eksik zaman damgası → "bilinmiyor" (uydurma bir süre gösterilmez).
  function chAgo(iso) {
    const ms = Date.now() - Date.parse(iso);
    if (isNaN(ms)) return t("health.unknown");
    if (ms < 60 * 1000) return t("health.ago_now");
    if (ms < 60 * 60 * 1000) return chPlural("health.ago_min", Math.floor(ms / 60000));
    if (ms < CH_TODAY_MS) return chPlural("health.ago_hour", Math.floor(ms / 3600000));
    return chPlural("health.ago_day", Math.floor(ms / CH_TODAY_MS));
  }

  function chStatus(iso) {
    const ms = Date.now() - Date.parse(iso);
    if (isNaN(ms)) return { cls: "unknown", label: t("health.status_unknown") };
    if (ms < CH_ONLINE_MS) return { cls: "online", label: t("health.status_online") };
    if (ms < CH_TODAY_MS) return { cls: "today", label: t("health.status_today") };
    return { cls: "stale", label: t("health.status_stale") };
  }

  const chRow = (key, valHtml, cls) =>
    `<div class="ch-row">
       <span class="ch-key">${key}</span>
       <span class="ch-val${cls ? " " + cls : ""}">${valHtml}</span>
     </div>`;

  // d = /health/collectors listesinin bir elemanı. version / outbox_pending /
  // last_ingest_* contract'ta nullable → her biri ayrı ayrı soluk metne düşer.
  function chCard(d) {
    const st = chStatus(d.last_seen);
    const pending = typeof d.outbox_pending === "number" ? d.outbox_pending : null;
    const outbox = pending == null ? { cls: "dim", text: t("health.unknown") }
      : pending > 0 ? { cls: "warn", text: chPlural("health.outbox_pending", pending) }
      : { cls: "dim", text: t("health.outbox_none") };
    // game_id küçük mono: sayı dizisi gövde fontunda okunmuyor, ayrıca bu bir
    // kimliktir (metin değil) — kopyalanıp log'da aranır.
    const ingest = d.last_ingest_at
      ? chAgo(d.last_ingest_at) +
        (d.last_ingest_game_id ? `<span class="ch-gid">#${esc(d.last_ingest_game_id)}</span>` : "")
      : t("health.no_ingest");
    return `<article class="ch-card ${st.cls}">
        <header class="ch-head">
          <span class="ch-name">${esc(d.client_id)}</span>
          <span class="ch-status ${st.cls}"><i class="ch-dot" aria-hidden="true"></i>${st.label}</span>
        </header>
        ${chRow(t("health.last_seen"), chAgo(d.last_seen))}
        ${chRow(t("health.version"), d.version ? esc(d.version) : t("health.unknown"),
                d.version ? "" : "dim")}
        ${chRow(t("health.outbox"), outbox.text, outbox.cls)}
        ${chRow(t("health.last_ingest"), ingest, d.last_ingest_at ? "" : "dim")}
      </article>`;
  }

  // ── Collector indir (GÖREV 41, admin_contract §9.1) ───────────
  // Düğme doğrudan GitHub'daki SON sürümün exe'sini indirir (sayfa açılmaz).
  // Sürüm numarası tarayıcıdan GitHub API'siyle okunur: kimlik bilgisi/çerez
  // TAŞIMAZ (credentials: "omit"), sonuç oturum boyunca bellekte önbelleklenir;
  // okunamazsa (hız sınırı, ağ) sürüm yazısı GİZLENİR, düğme yine çalışır.
  // Mock modunda GitHub'a istek atılmaz (sahte sürüm).
  const DL_URL = "https://github.com/TeomanAgir/lol-balance/releases/latest/download/LoLBalanceCollector.exe";
  const DL_API = "https://api.github.com/repos/TeomanAgir/lol-balance/releases/latest";
  let dlVersionPromise = null;
  function dlVersion() {
    if (!dlVersionPromise) {
      dlVersionPromise = CONFIG.USE_MOCK
        ? Promise.resolve("v0.5.0-mock")
        : window.fetch(DL_API, { credentials: "omit", referrerPolicy: "no-referrer",
                                 headers: { Accept: "application/vnd.github+json" } })
          .then(r => (r.ok ? r.json() : null))
          .then(j => (j && typeof j.tag_name === "string" ? j.tag_name : null))
          .catch(() => null);
    }
    return dlVersionPromise;
  }
  function dlHtml() {
    return `<div class="dl-box">
        <div class="dl-row">
          <a class="btn-primary dl-btn" href="${DL_URL}" rel="noopener">${esc(t("dl.btn"))}</a>
          <span class="dl-ver" hidden></span>
        </div>
        <p class="dl-note">${esc(t("dl.note"))}</p>
      </div>`;
  }
  // Kutuyu çizer; sürüm gelince yazar (gelmezse gizli kalır).
  function dlRender(slot) {
    if (!slot) return;
    slot.innerHTML = dlHtml();
    dlVersion().then(v => {
      const el = slot.querySelector(".dl-ver");
      if (!el || !v) return;
      el.textContent = t("dl.version", { v });
      el.hidden = false;
    });
  }

  async function loadHealth() {
    // Yalnız grup admini (admin_contract §9.1; showView zaten varsayılana
    // düşürür — bu ikinci kilit, yenile düğmesi gibi doğrudan yollar için).
    // Normal üyeye uç 403 döner; istek HİÇ atılmaz.
    if (!isGroupAdmin()) return;
    dlRender($("#dl-health"));
    const box = $("#health-body");
    const btn = $("#btn-health-refresh");
    const count = $("#health-count");
    box.innerHTML = `<p class='empty'>${t("common.loading")}</p>`;
    count.textContent = "";
    btn.disabled = true;
    btn.textContent = t("health.refreshing");
    let list;
    try {
      list = await api("/health/collectors");
    } catch (e) {
      // Bu görünümün TEK içeriği cihaz listesidir: uç düşerse ekran boş kalmaz,
      // ne olduğu ve ne yapılacağı yazılı durur (toast'ı showView ayrıca atar).
      box.innerHTML = `<div class="ch-error">
          <p class="ch-err-title">${t("health.error_title")}</p>
          <p class="ch-err-detail">${esc(e.message)}</p>
          <p class="ch-err-hint">${t("health.error_hint")}</p>
        </div>`;
      throw e;
    } finally {
      btn.disabled = false;
      btn.textContent = t("health.refresh");
    }
    // Sıralamayı backend verir (contract §6: last_seen azalan) — UI yeniden SIRALAMAZ.
    const devices = Array.isArray(list) ? list : [];
    if (!devices.length) {
      box.innerHTML = `<div class="ch-empty">
          <p class="ch-empty-title">${t("health.empty")}</p>
          <p class="ch-empty-note">${t("health.empty_note")}</p>
        </div>`;
      return;
    }
    count.textContent = chPlural("health.devices", devices.length);
    box.innerHTML = `<div class="ch-list">${devices.map(chCard).join("")}</div>`;
  }

  // Elle yenileme: görünüm zaten açık, sekme değiştirmeden aynı yükleyici koşar.
  $("#btn-health-refresh").addEventListener("click", () =>
    loadHealth().catch(e => toast(e.message)));

  // ── 5) Yönetim (eski Kontrol Paneli; fix-2/fix-3 iç düzeni, GÖREV 41 rolü) ──
  // İDARİ yüzey. GÖREV 41 (admin_contract §3, §9.1): yetki HESABIN grup admini
  // rolündedir (/auth/me → groups[].is_admin; süper yönetici her grupta admin).
  // Şifre kapısı, bellekteki anahtar ve X-Admin-Key KALKTI. Menü girişi yalnız
  // seçili grubun adminine görünür; adresle gelen admin olmayana düz "yetkin yok".
  // Bütün admin işlemleri BU sayfadadır — başka ekranda admine özel düğme yok.
  //
  // fix-3 iç mimarisi (Teoman: "verileri rahat görebildiğimiz, sayfayı sürekli
  // aşağı kaydırmak zorunda olmadığımız bir yapı; geçmişteki TÜM maçlar"):
  //   cp-top  — sticky SEKME şeridi
  //   cp-pane — aynı anda TEK bölüm; uzun liste .cp-scroll içinde KENDİ
  //             alanında kayar, böylece sayfanın kendisi kısa kalır.
  // Sekmeler (GÖREV 41): Onay (varsayılan) · Reddedilenler · Maçlar · Oyuncular
  // · Bakım · Meta · Engelleme başvurusu. Seçili sekme, aramalar ve açık rol
  // düzenleyici `cp` nesnesinde (bellekte) tutulur → panel yeniden çizilince
  // kullanıcı aynı yerde kalır.
  //
  // Paneldeki uçların hepsi grup admini ister (require_group_admin): void ·
  // unvoid · roulette/unlink · PUT positions · PATCH /players/{id} ·
  // admin/replay · admin/meta/* · admin/submissions/* · admin/ban-requests.
  const CP_STATUS_KEY = {
    valid: "control.status_valid",
    void: "control.status_void",
    roulette: "control.status_roulette",
  };
  const cpStatusLabel = (s) => (CP_STATUS_KEY[s] ? t(CP_STATUS_KEY[s]) : s);

  const CP_TABS = [
    { id: "approve", label: "control.tab_approve" },
    { id: "rejected", label: "control.tab_rejected" },
    { id: "matches", label: "control.tab_matches" },
    { id: "players", label: "control.tab_players" },
    { id: "maint", label: "control.tab_maint" },
    { id: "meta", label: "control.tab_meta" },
    { id: "banreq", label: "control.tab_banreq" },
  ];
  const CP_FILTERS = ["all", "valid", "void", "roulette"];

  // Panel oturum durumu. BİLEREK state'e girmez: grup değişimi sayfayı TAM
  // yenilediği için sıfırlanması doğru davranıştır.
  const cp = {
    tab: "approve",
    q: "",             // maç araması: oyuncu adı veya #id (istemci tarafı)
    status: "all",     // durum süzgeci: CP_FILTERS elemanı
    pq: "",            // oyuncu araması
    roleOpen: null,    // rol düzenleyicisi açık maç id'si (aynı anda tek satır)
    // Kaydedilmemiş rol seçimleri: maç id → { player_id: rol } ("" = rolsüz).
    // DOM'da DEĞİL burada yaşarlar; panelin her yeniden çizimi (arama, süzgeç,
    // sekme, idari eylem sonrası tazeleme, dil değişimi) düzenleyiciyi baştan
    // basar ve seçimler sessizce sıfırlanırdı (fix: "roller kaydedilmiyor").
    roleDraft: {},
    matches: [],
    players: [],
    busy: false,       // panel düzeyinde meşgul kilidi
    // Meta sekmesi (GÖREV 34): status/history sunucudan (sekme her açılışta
    // yeniden çeker); check = son refresh yanıtı (dry_run ya da guard reddi) —
    // fark tablosu ve "Güncelle" kapısı ondan okunur. Yazma/geri alma sonrası
    // check DÜŞER: fark, artık değişmiş etkin veriye göre bayattır.
    meta: { status: null, history: null, check: null, err: null },
    // GÖREV 41 — onay katmanı (admin_contract §4.4): bekleyen / reddedilen
    // gönderimler (null = henüz çekilmedi), kart başına stat seçimi, açık rol
    // düzenleyicisi + taslağı (gönderim id → { anahtar: rol }; anahtar mevcut
    // oyuncunun id'si), ret onayı bekleyen kart.
    subs: { pending: null, rejected: null, err: "" },
    subStat: {},
    subRoleOpen: null,
    subDraft: {},
    subRejectAsk: null,
    // Engelleme başvurusu (admin_contract §6): bu grubun başvuruları + form taslağı.
    banreq: { list: null, err: "", draft: { target: "", kind: "submit", reason: "" } },
  };
  const cpMetaFresh = () => ({ status: null, history: null, check: null, err: null });

  // Aramada büyük/küçük harf katlaması dile duyarlıdır (TR'de I/İ tuzağı).
  const cpNorm = (v) => String(v == null ? "" : v).toLocaleLowerCase(uiLocale());

  // Seçili grupta admin miyim (menü girişi + sayfa erişimi). Süper yönetici
  // için backend is_admin'i zaten hep true döner; yine de açıkça sayılır.
  function isGroupAdmin() {
    const me = state.me;
    if (!me) return false;
    if (me.is_sysadmin) return true;
    return (me.groups || []).some(g => g.name === state.group && g.is_admin === true);
  }

  async function loadControl() {
    const box = $("#control-body");
    if (!isGroupAdmin()) {
      box.innerHTML = `<p class="empty cp-forbidden">${esc(t("control.forbidden"))}</p>`;
      return;
    }
    await renderControlPanel(box);
  }

  // Hata: mesaj toast'ta. 403 = bu arada adminlik kalktı → sayfa "yetkin yok"a
  // döner (bellekteki /auth/me bayattır; yenileme rolü yeniden okur).
  function cpFail(e) {
    if (e.status === 401) return;   // giriş ekranı zaten açıldı
    toast(e.message);
    if (e.status === 403) {
      $("#control-body").innerHTML = `<p class="empty cp-forbidden">${esc(t("control.forbidden"))}</p>`;
    }
  }

  // ── Veri ──────────────────────────────────────────────────────
  // Liste uçları idari DEĞİLDİR (normal oturum) — panel yalnız eylemleri
  // kapı arkasına alır. limit=200 contract'ın ÜST SINIRIDIR (api_contract §3:
  // "Kontrol Paneli tüm maçlar için üst sınırı kullanır"); 200 aşılırsa
  // sayfalama ayrı bir karardır, burada sessizce kırpma yapılmaz.
  // GÖREV 41: bekleyen gönderimler de çekilir (Onay sekmesi varsayılandır ve
  // sekme adındaki sayaç her tazelemede doğru kalmalı). Reddedilenler ve
  // başvurular yalnız kendi sekmeleri açıldığında çekilir. Maç listesi
  // include_pending KULLANMAZ: bekleyen maçlar yalnız Geçmiş'te görünür.
  async function cpFetchData() {
    const [matches, players, pending] = await Promise.all([
      api("/matches?limit=200"),
      api("/players"),
      api("/admin/submissions?state=pending"),
    ]);
    cp.matches = matches;
    cp.players = players;
    cp.subs.pending = Array.isArray(pending) ? pending : [];
    if (cp.tab === "rejected") await cpSubsFetch("rejected");
    if (cp.tab === "banreq") await cpBanReqFetch();
  }

  // Takım özeti: rol sırasına göre adlar (maç kartlarındaki sırayla aynı kural).
  function cpTeamNames(m, team) {
    return m.participants
      .filter(p => p.team === team)
      .sort((a, b) => roleOrder(a.position) - roleOrder(b.position))
      .map(p => p.display_name)
      .join(", ");
  }

  // Arama + durum süzgeci tamamen İSTEMCİ tarafındadır: sunucuya yeni parametre
  // eklenmez (contract'ta yok). "#42"/"42" id önekiyle, diğer her şey katılımcı
  // adında arar.
  function cpFilteredMatches() {
    const q = cpNorm(cp.q).trim();
    const idq = q.replace(/^#/, "");
    const byId = idq !== "" && /^[0-9]+$/.test(idq);
    return cp.matches.filter(m => {
      if (cp.status !== "all" && m.status !== cp.status) return false;
      if (!q) return true;
      if (byId && String(m.id).indexOf(idq) === 0) return true;
      return (m.participants || []).some(p => cpNorm(p.display_name).includes(q));
    });
  }

  function cpFilteredPlayers() {
    const q = cpNorm(cp.pq).trim();
    const idq = q.replace(/^#/, "");
    const byId = idq !== "" && /^[0-9]+$/.test(idq);
    return cp.players.filter(p => {
      if (!q) return true;
      if (byId && String(p.id).indexOf(idq) === 0) return true;
      return cpNorm(p.display_name).includes(q) || cpNorm(p.riot_id).includes(q);
    });
  }

  // ── İskelet + sekmeler ────────────────────────────────────────
  // Onay sekmesinin adı bekleyen sayısını taşır ("Onay (2)").
  function cpTabLabel(tb) {
    const n = tb.id === "approve" && cp.subs.pending ? cp.subs.pending.length : 0;
    return n ? t("control.tab_count", { label: t(tb.label), n }) : t(tb.label);
  }

  function cpShellHtml() {
    const tabs = CP_TABS.map(tb => {
      const on = tb.id === cp.tab;
      return `<button class="cp-tab${on ? " active" : ""}" type="button" role="tab"
                id="cp-tab-${tb.id}" data-tab="${tb.id}" data-fk="tab-${tb.id}"
                aria-selected="${on}" aria-controls="cp-pane"
                tabindex="${on ? 0 : -1}">${esc(cpTabLabel(tb))}</button>`;
    }).join("");
    return `<div class="cp-shell">
        <div class="cp-top">
          <div class="cp-tabs" role="tablist" aria-label="${esc(t("control.tabs_aria"))}">${tabs}</div>
        </div>
        <div class="cp-pane" id="cp-pane" role="tabpanel" tabindex="-1"
             aria-labelledby="cp-tab-${cp.tab}"></div>
      </div>`;
  }

  function cpMatchesPaneHtml() {
    const opts = CP_FILTERS.map(f =>
      `<option value="${f}"${f === cp.status ? " selected" : ""}>${esc(t("control.filter_" + f))}</option>`
    ).join("");
    return `<p class="cp-sec-note">${t("control.sec_matches_note")}</p>
      <div class="cp-tools">
        <input class="cp-search" type="search" value="${esc(cp.q)}" data-fk="search"
               placeholder="${esc(t("control.search_ph"))}"
               aria-label="${esc(t("control.search_ph"))}">
        <select class="cp-filter" data-fk="filter"
                aria-label="${esc(t("control.filter_aria"))}">${opts}</select>
        <span class="cp-count" role="status"></span>
      </div>
      <div class="cp-scroll"><div class="cp-list"></div></div>`;
  }

  function cpPlayersPaneHtml() {
    return `<p class="cp-sec-note">${t("control.players_note")}</p>
      <div class="cp-tools">
        <input class="cp-psearch" type="search" value="${esc(cp.pq)}" data-fk="psearch"
               placeholder="${esc(t("control.player_search_ph"))}"
               aria-label="${esc(t("control.player_search_ph"))}">
        <span class="cp-count" role="status"></span>
      </div>
      <div class="cp-scroll"><ul class="cp-players"></ul></div>`;
  }

  function cpMaintPaneHtml() {
    const n = (s) => cp.matches.filter(m => m.status === s).length;
    const stat = (key, val) => `<span class="cp-stat"><b>${val}</b>${t(key)}</span>`;
    return `<div class="cp-stats">
        ${stat("control.stat_matches", cp.matches.length)}
        ${stat("control.stat_valid", n("valid"))}
        ${stat("control.stat_void", n("void"))}
        ${stat("control.stat_roulette", n("roulette"))}
        ${stat("control.stat_players", cp.players.length)}
      </div>
      <p class="cp-sec-note">${t("control.replay_note")}</p>
      <button class="cp-btn cp-replay" type="button" data-fk="replay">${t("control.replay_btn")}</button>`;
  }

  // ── Satırlar ──────────────────────────────────────────────────
  function cpMatchRow(m) {
    // Rulet maçında void/unvoid anlamsızdır (backend ikisine de 409 verir):
    // oradaki çözüm rulet bağını çözmektir (api_contract §4.5).
    const acts = [];
    if (m.status === "void") {
      acts.push(`<button class="cp-btn cp-unvoid" type="button" data-match="${m.id}"
          data-fk="unvoid-${m.id}">${t("control.unvoid_btn")}</button>`);
    } else if (m.status === "roulette") {
      acts.push(`<span class="cp-no-act">${t("control.roulette_note")}</span>`);
      acts.push(`<button class="cp-btn cp-unlink" type="button" data-match="${m.id}"
          data-fk="unlink-${m.id}">${t("roulette.unlink_btn")}</button>`);
    } else {
      acts.push(`<button class="cp-btn cp-danger cp-void" type="button" data-match="${m.id}"
          data-fk="void-${m.id}">${t("control.void_btn")}</button>`);
    }
    const open = cp.roleOpen === m.id;
    acts.push(`<button class="cp-btn cp-rolebtn" type="button" data-match="${m.id}"
        data-fk="roles-${m.id}" aria-expanded="${open}">${
      t(open ? "matches.close_editor" : "matches.edit_roles")}</button>`);
    return `<article class="cp-row${m.status === "void" ? " cp-voided" : ""}" data-match="${m.id}">
        <div class="cp-row-head">
          <span class="cp-mid">#${m.id}</span>
          <span class="cp-date">${esc(fmtDate(m.played_at))}</span>
          <span class="cp-status cp-st-${esc(m.status)}">${esc(cpStatusLabel(m.status))}</span>
        </div>
        <div class="cp-teams">
          <span class="cp-team blue">${esc(cpTeamNames(m, 100))}</span>
          <span class="cp-vs">${t("control.vs")}</span>
          <span class="cp-team red">${esc(cpTeamNames(m, 200))}</span>
        </div>
        <div class="cp-row-act">${acts.join("")}</div>
        ${open ? cpRoleEditorHtml(m) : ""}
      </article>`;
  }

  // Rol düzeltme paneli (PUT /matches/{id}/positions): yalnız DEĞİŞEN roller
  // gönderilir (kısmi güncelleme serbest). Yalnız açık satır için çizilir —
  // 200 maç × 10 <select> baştan basılsaydı liste ağırlaşırdı.
  function cpRoleEditorHtml(m) {
    // data-original SUNUCUDAKİ değerdir (kısmi güncellemenin ölçütü); seçili
    // görünen değer varsa taslaktan gelir — yeniden çizim seçimi yutmasın.
    const draft = cp.roleDraft[m.id] || {};
    const rows = [...m.participants]
      .sort((a, b) => (a.team - b.team) || (roleOrder(a.position) - roleOrder(b.position)))
      .map(p => {
        const cur = p.position == null ? "" : p.position;
        const sel = Object.prototype.hasOwnProperty.call(draft, p.player_id)
          ? draft[p.player_id] : cur;
        const opts = `<option value=""${sel === "" ? " selected" : ""}>—</option>` +
          ROLES.map(r => `<option value="${r}"${sel === r ? " selected" : ""}>${esc(roleName(r))}</option>`).join("");
        return `<li class="re-row ${p.team === 100 ? "blue" : "red"}">
            <span class="p-who">${esc(p.display_name)}</span>
            <select class="${sel === cur ? "" : "re-dirty"}"
                    data-player="${p.player_id}" data-original="${esc(cur)}"
                    aria-label="${esc(t("matches.role_select_aria", { name: p.display_name }))}">${opts}</select>
          </li>`;
      }).join("");
    return `<div class="role-editor">
        <ul class="re-list">${rows}</ul>
        <button class="cp-btn cp-rsave" type="button" data-match="${m.id}"
                data-fk="rsave-${m.id}">${t("matches.save_roles")}</button>
      </div>`;
  }

  function cpPlayerRow(p) {
    const name = esc(p.display_name);
    return `<li class="cp-prow" data-player="${p.id}">
        <span class="cp-pid">#${p.id}</span>
        <input class="cp-pname" type="text" maxlength="64" value="${name}"
               data-player="${p.id}" data-original="${name}" data-fk="name-${p.id}"
               aria-label="${esc(t("control.name_aria", { name: p.display_name }))}">
        <button class="cp-btn cp-psave" type="button" data-player="${p.id}"
                data-fk="psave-${p.id}">${t("control.name_save")}</button>
      </li>`;
  }

  // ── Çizim ─────────────────────────────────────────────────────
  // Liste gövdesi ARAÇ ÇUBUĞUNDAN ayrı çizilir: arama yazılırken yalnız
  // .cp-list yenilenir, arama kutusu (ve içindeki imleç) yerinde kalır.
  function cpRenderList(box) {
    const list = box.querySelector(".cp-list");
    if (!list) return;
    const rows = cpFilteredMatches();
    const count = box.querySelector(".cp-count");
    if (count) count.textContent =
      t("control.match_count", { shown: rows.length, total: cp.matches.length });
    list.innerHTML = rows.length
      ? rows.map(cpMatchRow).join("")
      : `<p class="cp-none">${cp.matches.length ? t("control.no_result") : t("control.matches_empty")}</p>`;
  }

  function cpRenderPlayers(box) {
    const list = box.querySelector(".cp-players");
    if (!list) return;
    const rows = cpFilteredPlayers();
    const count = box.querySelector(".cp-count");
    if (count) count.textContent =
      t("control.player_count", { shown: rows.length, total: cp.players.length });
    list.innerHTML = rows.length
      ? rows.map(cpPlayerRow).join("")
      : `<li class="cp-none">${cp.players.length ? t("control.no_result") : t("control.players_empty")}</li>`;
  }

  function cpRenderPane(box) {
    const pane = box.querySelector(".cp-pane");
    if (!pane) return;
    box.querySelectorAll(".cp-tab").forEach(tb => {
      const on = tb.dataset.tab === cp.tab;
      tb.classList.toggle("active", on);
      tb.setAttribute("aria-selected", String(on));
      tb.tabIndex = on ? 0 : -1;
      const def = CP_TABS.find(x => x.id === tb.dataset.tab);
      if (def) tb.textContent = cpTabLabel(def);
    });
    pane.setAttribute("aria-labelledby", "cp-tab-" + cp.tab);
    pane.innerHTML = cp.tab === "players" ? cpPlayersPaneHtml()
      : cp.tab === "maint" ? cpMaintPaneHtml()
        : cp.tab === "meta" ? cpMetaPaneHtml()
          : cp.tab === "approve" || cp.tab === "rejected" ? cpSubsPaneHtml(cp.tab)
            : cp.tab === "banreq" ? cpBanReqPaneHtml()
              : cpMatchesPaneHtml();
    if (cp.tab === "approve" || cp.tab === "rejected") cpBindSubs(box);
    if (cp.tab === "matches") cpRenderList(box);
    else if (cp.tab === "players") cpRenderPlayers(box);
    // Meta verisi yoksa (ilk açılış / sekmeye dönüş / yeniden dene) çekilir;
    // yükleme bitince pane yeniden çizilir.
    else if (cp.tab === "meta" && !cp.meta.status && !cp.meta.err) cpMetaLoad(box);
    else if (cp.tab === "rejected" && !cp.subs.rejected && !cp.subs.err) cpSubsLoad(box, "rejected");
    else if (cp.tab === "banreq" && !cp.banreq.list && !cp.banreq.err) cpBanReqLoad(box);
  }

  async function renderControlPanel(box) {
    box.innerHTML = `<p class='empty'>${t("common.loading")}</p>`;
    try {
      await cpFetchData();
    } catch (e) {
      // Ekran boş kalmasın, sebep yazılı dursun (403'te cpFail "yetkin yok" çizer).
      box.innerHTML = `<p class='cp-none'>${esc(e.message)}</p>`;
      cpFail(e);
      return;
    }
    box.innerHTML = cpShellHtml();
    cpRenderPane(box);
  }

  // ── Odak, meşgul kilidi, kaydedilmemiş değişiklik ─────────────
  // Yeniden çizim odağı yok ederdi (klavye kullanıcısı belge başına düşer):
  // her etkileşimli öğe data-fk kimliği taşır; çizimden önce odaktaki kimlik
  // saklanır, sonra aynı kimlik geri odaklanır. Kimlik kaybolduysa (ör. Void
  // düğmesi Geri Al'a dönüştü) aynı satırın ilk düğmesine, o da yoksa panelin
  // kendisine düşülür.
  function cpFocusKey(box) {
    const el = document.activeElement;
    return el && el.dataset && box.contains(el) ? (el.dataset.fk || "") : "";
  }

  function cpRestoreFocus(box, fk) {
    if (!fk) return;
    let el = box.querySelector(`[data-fk="${fk}"]`);
    if (!el) {
      const m = /-([0-9]+)$/.exec(fk);
      if (m) {
        el = box.querySelector(`.cp-row[data-match="${m[1]}"] button`) ||
          box.querySelector(`.cp-prow[data-player="${m[1]}"] button`);
      }
    }
    if (!el) el = box.querySelector(".cp-pane");
    if (el) el.focus({ preventScroll: true });
  }

  // Meşgul kilidi: bir idari eylem sürerken paneldeki TÜM düğme ve süzgeçler
  // kapalıdır. İki replay'in ya da void+unvoid'in iç içe geçmesi backend'de
  // sıra garantisi olmayan bir yarıştır — istemci tarafında serileştirilir.
  function cpSetBusy(box, on) {
    cp.busy = on;
    const shell = box.querySelector(".cp-shell");
    if (shell) shell.classList.toggle("cp-busy", on);
    // data-lock taşıyan düğme (Meta › Güncelle: başarılı kontrol olmadan)
    // kilit kalkınca da KAPALI kalır — aksi hâlde her eylem sonu onu açardı.
    box.querySelectorAll(".cp-shell button, .cp-shell select")
      .forEach(el => { el.disabled = on || el.hasAttribute("data-lock"); });
  }

  // Yazılmakta olan ad düzeltmesi sessizce kaybolmasın. Eylem sonrası yeniden
  // çizim zaten YALNIZ aktif bölümü tazeler (başka sekmedeki kutular hiç
  // yeniden çizilmez); geriye kalan risk bölümü terk etmektir → onay sorulur.
  function cpHasUnsavedNames(box) {
    return [...box.querySelectorAll(".cp-pname")]
      .some(i => i.value.trim() !== (i.dataset.original || ""));
  }

  // Rol taslağı: bir katılımcının SUNUCUDAKİ rolü ("" = rolsüz). Taslak DOM'a
  // değil cp.matches'e karşı ölçülür — düzenleyici o an çizili olmasa bile
  // (başka sekmedeyken) "kaydedilmemiş değişiklik var mı?" sorusu yanıtlanır.
  function cpRoleOriginal(matchId, playerId) {
    const m = cp.matches.find(x => String(x.id) === String(matchId));
    const p = m && (m.participants || [])
      .find(pt => String(pt.player_id) === String(playerId));
    return p && p.position != null ? p.position : "";
  }

  function cpHasUnsavedRoles() {
    return Object.keys(cp.roleDraft).some(mid =>
      Object.keys(cp.roleDraft[mid])
        .some(pid => cp.roleDraft[mid][pid] !== cpRoleOriginal(mid, pid)));
  }

  // ── Sayfa içi onay kutusu (GÖREV 41 W3) ───────────────────────
  // Yönetim sekmesinin BÜTÜN onayları buradan geçer; tarayıcının yerel onay
  // kutusu kullanılmaz (otomasyonla doğrulamayı kilitler). cpAsk → Promise<bool>.
  // Esc / Vazgeç / karartma tıkı = false. Odak kapanınca açan öğeye döner —
  // cpAction odak kimliğini (data-fk) ondan okur.
  let cpAskClose = null;
  function cpAsk({ text, okKey = "control.ask_ok", danger = false }) {
    if (cpAskClose) cpAskClose(false);
    let back = $("#cp-ask");
    if (!back) {
      back = document.createElement("div");
      back.id = "cp-ask";
      back.className = "modal-backdrop";
      back.hidden = true;
      document.body.appendChild(back);
    }
    const opener = document.activeElement;
    back.innerHTML =
      `<div class="modal cp-ask" role="alertdialog" aria-modal="true"
            aria-labelledby="cp-ask-title" aria-describedby="cp-ask-text">
         <h2 id="cp-ask-title">${esc(t("control.ask_title"))}</h2>
         <p id="cp-ask-text">${esc(text)}</p>
         <div class="cp-ask-act">
           <button type="button" class="cp-btn" data-ask="no">${esc(t("control.ask_cancel"))}</button>
           <button type="button" class="cp-btn ${danger ? "cp-danger cp-ask-danger" : "cm-primary"}" data-ask="yes">${esc(t(okKey))}</button>
         </div>
       </div>`;
    back.hidden = false;
    // Yıkıcı onayda varsayılan odak Vazgeç'tedir (yanlışlıkla Enter'a karşı).
    back.querySelector(`[data-ask="${danger ? "no" : "yes"}"]`).focus();
    return new Promise((resolve) => {
      const close = (val) => {
        back.hidden = true;
        back.innerHTML = "";
        document.removeEventListener("keydown", onKey, true);
        back.removeEventListener("click", onClick);
        cpAskClose = null;
        if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus();
        resolve(val);
      };
      const onKey = (e) => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(false); }
      };
      const onClick = (e) => {
        if (e.target === back) { close(false); return; }
        const b = e.target.closest("[data-ask]");
        if (b) close(b.dataset.ask === "yes");
      };
      cpAskClose = close;
      document.addEventListener("keydown", onKey, true);
      back.addEventListener("click", onClick);
    });
  }

  // Yalnız rol seçimleri için onay (düzenleyiciyi kapatma / başka maçın
  // düzenleyicisini açma). Onaylanırsa taslak atılır, iptalde yerinde kalır.
  async function cpConfirmDropRoles() {
    if (!cpHasUnsavedRoles()) return true;
    if (!(await cpAsk({ text: t("control.unsaved_roles_confirm"), okKey: "control.ask_discard", danger: true }))) return false;
    cp.roleDraft = {};
    return true;
  }

  // Bölümü terk etme (sekme değişimi, paneli kilitleme): ad kutuları ve rol
  // seçimleri aynı onay kapısından geçer; hangisi kaydedilmemişse o söylenir.
  async function cpConfirmLeave(box) {
    const names = cpHasUnsavedNames(box);
    const roles = cpHasUnsavedRoles();
    if (!names && !roles) return true;
    const key = names && roles ? "control.unsaved_both_confirm"
      : roles ? "control.unsaved_roles_confirm" : "control.unsaved_confirm";
    if (!(await cpAsk({ text: t(key), okKey: "control.ask_discard", danger: true }))) return false;
    cp.roleDraft = {};
    return true;
  }

  // ── Eylemler ──────────────────────────────────────────────────
  // Void/unvoid/unlink/replay/rol sonrası TÜM önbellekler geçersizdir: rating
  // evrenleri yeniden kuruldu (roster skorları, maç listesi, profil serileri).
  // matchDetail + backStack da düşer — aksi halde void'lenen maça geri dönen
  // kullanıcı bayat delta'ları görüyordu (fix-3 inceleme bulgusu).
  function cpInvalidateCaches() {
    state.roster = [];
    state.matches = [];
    state.ratingHistory = null;
    state.badges = null;
    state.matchDetail = null;
    state.backStack = [];
    // GÖREV 34: meta belgeleri de düşer — panelden güncelleme/geri alma META
    // sayfasını ve danışmanı bir sonraki açılışta ANINDA etkilesin.
    metaPromise = null;
    paCountersPromise = null;
    state.meta = null;
  }

  async function cpRefresh(box, fk) {
    await cpFetchData();
    if (cp.tab === "meta") await cpMetaFetch();
    cpRenderPane(box);
    cpRestoreFocus(box, fk);
  }

  // fk EN BAŞTA okunur: düğme disabled olduğu anda tarayıcı odağı gövdeye
  // atar, sonradan okunsa hep boş çıkardı.
  async function cpAction(btn, box, busyKey, run) {
    if (cp.busy) return;
    const fk = cpFocusKey(box) || btn.dataset.fk || "";
    const label = btn.textContent;
    cpSetBusy(box, true);
    btn.textContent = t(busyKey);
    try {
      await run();
      cpInvalidateCaches();
      await cpRefresh(box, fk);
    } catch (e) {
      btn.textContent = label;
      cpFail(e);
    } finally {
      cpSetBusy(box, false);
      // Hata yolunda pane yeniden çizilmez; odak yine de düğmeye geri döner
      // (kilitlenip giriş ekranına düşüldüyse cpFail zaten şifre kutusunu
      // odaklamıştır → panel artık yok, restore no-op).
      if (box.querySelector(".cp-shell")) cpRestoreFocus(box, fk);
    }
  }

  async function cpVoid(btn, matchId, box) {
    if (!(await cpAsk({ text: t("control.void_confirm", { id: matchId }), okKey: "control.void_btn", danger: true }))) return;
    cpAction(btn, box, "control.working", async () => {
      const res = await api(`/matches/${matchId}/void`, { method: "POST" });
      toast(t("control.void_done", { id: matchId, replayed: res.matches_replayed }), "ok");
    });
  }

  async function cpUnvoid(btn, matchId, box) {
    if (!(await cpAsk({ text: t("control.unvoid_confirm", { id: matchId }), okKey: "control.unvoid_btn" }))) return;
    cpAction(btn, box, "control.working", async () => {
      const res = await api(`/matches/${matchId}/unvoid`, { method: "POST" });
      toast(t("control.unvoid_done", { id: matchId, replayed: res.matches_replayed }), "ok");
    });
  }

  // Rulet bağını çözme (api_contract §4.5): maç valid olur ve HER İKİ evren
  // backend'de auto-replay koşar. Uç idaridir (GÖREV 41'den beri grup admini rolü).
  async function cpUnlink(btn, matchId, box) {
    if (!(await cpAsk({ text: t("roulette.unlink_confirm"), okKey: "roulette.unlink_btn", danger: true }))) return;
    cpAction(btn, box, "control.working", async () => {
      const res = await api(`/matches/${matchId}/roulette/unlink`,
        { method: "POST" });
      toast(t("roulette.unlink_done", { n: res.matches_replayed }), "ok");
    });
  }

  async function cpReplay(btn, box) {
    if (!(await cpAsk({ text: t("control.replay_confirm"), okKey: "control.replay_btn" }))) return;
    cpAction(btn, box, "control.replay_running", async () => {
      const res = await api("/admin/replay", { method: "POST" });
      toast(t("control.replay_done",
        { matches: res.matches_replayed, roles: res.role_matches_replayed }), "ok");
    });
  }

  // Rol kaydetme: GÖREV 41'den beri grup admini rolü ister (admin_contract §3);
  // arayüzü paneldedir. Rol evreni replay'i koştuğu için önbellekler düşer.
  function cpSaveRoles(btn, box, matchId) {
    const row = box.querySelector(`.cp-row[data-match="${matchId}"]`);
    if (!row) return;
    const positions = {};
    row.querySelectorAll(".role-editor select[data-player]").forEach(sel => {
      if (sel.value !== sel.dataset.original)
        positions[sel.dataset.player] = sel.value === "" ? null : sel.value;
    });
    if (!Object.keys(positions).length) { toast(t("matches.no_changes"), "warn"); return; }
    cpAction(btn, box, "common.saving", async () => {
      const res = await api(`/matches/${matchId}/positions`,
        { method: "PUT", body: { positions } });
      toast(t("matches.roles_saved",
        { updated: res.updated, replayed: res.role_matches_replayed }), "ok");
      cp.roleOpen = null;               // kaydedilen düzenleyici kapanır
      delete cp.roleDraft[matchId];     // taslak sunucuya geçti → artık yok
    });
  }

  // Oyuncu adı düzeltme: PATCH /players/{id} fix-3'te İDARİ uç oldu
  // (GÖREV 41: grup admini rolü; değilse 403). Panel yeniden ÇİZİLMEZ —
  // yalnız o satır ve bellekteki kopyalar güncellenir, kullanıcı listede kalır.
  async function cpSaveName(btn, box) {
    if (cp.busy) return;
    const pid = btn.dataset.player;
    const input = box.querySelector(`.cp-pname[data-player="${pid}"]`);
    if (!input) return;
    const name = input.value.trim();
    if (!name) { toast(t("control.name_empty"), "warn"); return; }
    if (name === input.dataset.original) { toast(t("control.name_unchanged"), "warn"); return; }
    // Odak kimliği disabled'dan ÖNCE okunur (bkz. cpAction notu): Enter ile
    // kaydeden kullanıcı ad kutusunda, düğmeyle kaydeden düğmede kalır.
    const fk = cpFocusKey(box) || btn.dataset.fk || "";
    const label = btn.textContent;
    cpSetBusy(box, true);
    btn.textContent = t("common.saving");
    try {
      const res = await api(`/players/${pid}`,
        { method: "PATCH", body: { display_name: name } });
      input.dataset.original = res.display_name;
      input.value = res.display_name;
      const p = cp.players.find(x => String(x.id) === String(pid));
      if (p) p.display_name = res.display_name;
      cp.matches.forEach(m => (m.participants || []).forEach(pt => {
        if (String(pt.player_id) === String(pid)) pt.display_name = res.display_name;
      }));
      state.roster = [];   // ad her ekranda görünür → roster önbelleği geçersiz
      state.matches = [];
      toast(t("control.name_saved", { name: res.display_name }), "ok");
    } catch (e) {
      cpFail(e);
    } finally {
      cpSetBusy(box, false);
      btn.textContent = label;
      if (box.querySelector(".cp-shell")) cpRestoreFocus(box, fk);
    }
  }

  // ── Meta sekmesi (GÖREV 34; K2 "Karşılaştırma", sınıf öneki cm-) ──
  // Üst şerit: durum pili + özet + "Kontrol et" (dry_run, yazmaz) + "Güncelle"
  // (yalnız başarılı kontrol sonrası açık; data-lock). Altında YÜKLÜ | KAYNAK
  // kartları, koridor başına fark tablosu (kendi yatay kaydırma kabında),
  // uyarılar ve anlık görüntü listesi (geri al). Tüm uçlar grup admini ister;
  // eylemler cpAction kalıbından geçer (meşgul kilidi, odak iadesi, cpFail).
  // Veri kaynağı rating'den bağımsızdır: hiçbir meta eylemi replay koşturmaz.
  const CM_LANES = ["top", "jungle", "middle", "bottom", "utility"];
  const CM_PILL = {
    up_to_date: "cm-fresh", update_available: "cm-stale", empty: "cm-none", unknown: "cm-none",
  };
  const cmLaneName = (lane) => roleName(lane.toUpperCase());
  const cmNum = (v) => (v == null ? "—" : esc(v));
  const cmDate = (iso) => (iso
    ? new Date(iso).toLocaleString(uiLocale(),
      { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
    : "—");
  const cmTok = (kind, text) => `<span class="cm-tok cm-${kind}">${esc(text)}</span>`;
  const cmPlural = (base, n) => t(base + (n === 1 ? "_one" : "_other"), { n });

  async function cpMetaFetch() {
    const [status, history] = await Promise.all([
      api("/admin/meta/status"),
      api("/admin/meta/history"),
    ]);
    cp.meta.status = status;
    cp.meta.history = history;
    cp.meta.err = null;
  }

  // Sekme açılışındaki yükleme. Sıra sayacı: kullanıcı sekme değiştirdiyse ya
  // da bu arada bir eylem (kendi tazelemesiyle) koştuysa bayat yanıt pane'e
  // yazılmaz. 403/503 cpFail ile paneli kilitler; diğer hatalar pane'de
  // yazılı durur ve "Yeniden dene" sunulur.
  let cmLoadSeq = 0;
  async function cpMetaLoad(box) {
    const seq = ++cmLoadSeq;
    try {
      await cpMetaFetch();
    } catch (e) {
      if (seq !== cmLoadSeq || cp.tab !== "meta") return;
      cp.meta.err = e.message;
      cpFail(e);
      if (!box.querySelector(".cp-shell")) return;
    }
    if (seq !== cmLoadSeq || cp.tab !== "meta") return;
    const fk = cpFocusKey(box);
    cpRenderPane(box);
    cpRestoreFocus(box, fk);
  }

  function cmAgeText(st) {
    const n = st.age_days;
    if (n == null) return "";
    return n === 0 ? t("control.meta_bar_age_today") : cmPlural("control.meta_bar_age", n);
  }

  function cmBarHtml(st, chk) {
    const a = st.active;
    const pill = `<span class="cm-pill ${CM_PILL[st.state] || "cm-none"}">${
      t("control.meta_state_" + (CM_PILL[st.state] ? st.state : "unknown"))}</span>`;
    const text = a
      ? `${t("control.meta_bar_installed")} <b>${esc(a.patch)}</b> · ${t("control.meta_bar_game")} <b>${
        cmNum(st.ddragon && st.ddragon.latest)}</b>${a.updated ? " · " + esc(cmAgeText(st)) : ""}`
      : t("control.meta_bar_none");
    const running = !!st.running;
    const guardOk = !!(chk && chk.guard && chk.guard.ok);
    const canApply = !!chk && guardOk && !running;
    const needForce = !!chk && !!chk.guard && !guardOk && !running;
    return `<div class="cm-bar">
        ${pill}
        <span class="cm-bar-text">${text}${running ? ` · <i>${t("control.meta_running")}</i>` : ""}</span>
        <div class="cm-actions">
          <button class="cp-btn cm-check" type="button" data-fk="meta-check"${running ? " disabled data-lock" : ""}>${
            t(chk ? "control.meta_recheck_btn" : "control.meta_check_btn")}</button>
          <button class="cp-btn cm-primary cm-apply" type="button" data-fk="meta-apply"${
            canApply ? "" : " disabled data-lock"}>${t("control.meta_apply_btn")}</button>
          ${needForce ? `<button class="cp-btn cp-danger cm-force" type="button" data-fk="meta-force">${
            t("control.meta_force_btn")}</button>` : ""}
        </div>
      </div>`;
  }

  function cmCardsHtml(st, chk) {
    const a = st.active;
    const dd = st.ddragon || {};
    const row = (key, val, cls = "") =>
      `<div><span>${t(key)}</span><b${cls ? ` class="${cls}"` : ""}>${val}</b></div>`;
    const tag = !a ? "" : a.origin === "snapshot" && a.snapshot_id != null
      ? t("control.meta_active_tag", { id: a.snapshot_id }) : t("control.meta_active_seed");
    const cur = `<div class="cm-card">
        <div class="cm-card-eyebrow"><span>${t("control.meta_card_installed")}</span><span>${esc(tag)}</span></div>
        <div class="cm-patch">${a ? esc(a.patch) : "—"}</div>
        <div class="cm-sub">${a ? `${esc(a.updated)} · ${esc(a.source)}` : t("control.meta_no_active")}</div>
        <div class="cm-rows">
          ${row("control.meta_row_tiers", cmNum(a && a.tiers_entries))}
          ${row("control.meta_row_anchors", cmNum(a && a.counters_anchors))}
          ${row("control.meta_row_rows", cmNum(a && a.counters_rows))}
          ${row("control.meta_row_dd_vendored", cmNum(dd.vendored))}
        </div>
      </div>`;
    const af = chk && chk.after;
    // Değişen sayı yeşil (up), değişmeyen soluk (dim) — kaynağın "ne kadar
    // farklı" olduğu kartta da okunur.
    const cls = (field) => (!af ? "cm-dim" : a && a[field] === af[field] ? "cm-dim" : "cm-up");
    const src = `<div class="cm-card cm-src">
        <div class="cm-card-eyebrow"><span>${t("control.meta_card_source")}</span><span>${
          t(af ? "control.meta_src_checked" : "control.meta_src_unchecked")}</span></div>
        <div class="cm-patch">${af ? esc(af.patch) : `<span class="cm-skel">—</span>`}</div>
        <div class="cm-sub">${af ? `${esc(af.updated)} · ${esc(af.source)}` : (a ? esc(a.source) : "")}</div>
        <div class="cm-rows">
          ${row("control.meta_row_tiers", cmNum(af && af.tiers_entries), cls("tiers_entries"))}
          ${row("control.meta_row_anchors", cmNum(af && af.counters_anchors), cls("counters_anchors"))}
          ${row("control.meta_row_rows", cmNum(af && af.counters_rows), cls("counters_rows"))}
          ${row("control.meta_row_dd_latest", cmNum(af ? af.dd_version : dd.latest),
            af && af.dd_version === dd.vendored ? "cm-dim" : (af ? "cm-up" : "cm-dim"))}
        </div>
      </div>`;
    return `<div class="cm-cmp">${cur}${src}</div>`;
  }

  const cmSumTotal = (sm) => (!sm ? 0
    : (sm.tiers_added | 0) + (sm.tiers_removed | 0) + (sm.tiers_moved | 0)
      + (sm.counters_added | 0) + (sm.counters_removed | 0) + (sm.counters_changed | 0));

  // Fark tablosu satırı: S/A/B sayıları, tier +/−/~ jetonları, counter
  // +/−/~ jetonları, öne çıkan adlar (eklenen/taşınan/çıkan ilk ikişer ad).
  function cmLaneRow(lane, d) {
    const tr = (d.tiers && d.tiers[lane]) || { added: [], removed: [], moved: [], counts: {} };
    const co = (d.counters && d.counters[lane]) || { added: [], removed: [], changed: [] };
    const c = tr.counts || {};
    const toks = (p, m, v) => cmTok("p", "+" + p) + cmTok("m", "−" + m) + cmTok("v", "~" + v);
    const names = []
      .concat((tr.added || []).slice(0, 2).map(x => cmTok("p", "+" + x[1]) + esc(x[0])))
      .concat((tr.moved || []).slice(0, 2).map(x => cmTok("v", x[1] + "→" + x[2]) + esc(x[0])))
      .concat((tr.removed || []).slice(0, 2).map(x => cmTok("m", "−" + x[1]) + esc(x[0])));
    return `<tr>
        <td class="cm-lane">${esc(cmLaneName(lane))}</td>
        <td class="cm-num">${cmNum(c.S)} / ${cmNum(c.A)} / ${cmNum(c.B)}</td>
        <td>${toks((tr.added || []).length, (tr.removed || []).length, (tr.moved || []).length)}</td>
        <td>${toks((co.added || []).length, (co.removed || []).length, (co.changed || []).length)}</td>
        <td class="cm-names">${names.length ? names.join(" ") : "—"}</td>
      </tr>`;
  }

  function cmDiffHtml(st, chk) {
    const d = chk && chk.diff;
    const sm = d && d.summary;
    const total = cmSumTotal(sm);
    let sumText;
    if (!chk) sumText = t("control.meta_diff_pending");
    else if (!total) sumText = t("control.meta_diff_none");
    else sumText = t("control.meta_diff_sum", {
      ta: sm.tiers_added, tr: sm.tiers_removed, tm: sm.tiers_moved,
      ca: sm.counters_added, cr: sm.counters_removed, cc: sm.counters_changed,
    });
    if (chk && chk.guard) sumText += " · " + t(chk.guard.ok ? "control.meta_guard_ok" : "control.meta_guard_fail");
    const head = ["lane", "counts", "tier", "counter", "names"]
      .map(k => `<th>${t("control.meta_col_" + k)}</th>`).join("");
    const body = !chk
      ? `<tr><td colspan="5" class="cm-empty">${t("control.meta_table_unchecked")}</td></tr>`
      : !total
        ? `<tr><td colspan="5" class="cm-empty">${t("control.meta_table_same", { patch: chk.after ? chk.after.patch : "—" })}</td></tr>`
        : CM_LANES.map(l => cmLaneRow(l, d)).join("");
    const warns = [];
    if (chk && chk.guard && !chk.guard.ok) {
      warns.push(`<p class="cm-warn cm-guard">${esc(t("control.meta_guard_reasons",
        { reasons: (chk.guard.reasons || []).join(" · ") || "—" }))}</p>`);
    }
    (chk && Array.isArray(chk.warnings) ? chk.warnings : []).forEach(w => {
      warns.push(`<p class="cm-warn">${esc(w)}</p>`);
    });
    return `<div class="cm-sec">
        <h3>${t("control.meta_diff_title")} <small>${esc(sumText)}</small></h3>
        <div class="cm-tablewrap"><table class="cm-table">
          <thead><tr>${head}</tr></thead><tbody>${body}</tbody>
        </table></div>
        ${warns.join("")}
      </div>`;
  }

  function cmHistHtml(hist) {
    const items = hist && Array.isArray(hist.items) ? hist.items : [];
    const rows = items.map(it => {
      const sm = it.summary || {};
      const parts = [
        cmDate(it.created_at),
        it.trigger === "panel" ? t("control.meta_trigger_panel") : (it.trigger || "—"),
        t("control.meta_hist_sum", { a: sm.tiers_added | 0, r: sm.tiers_removed | 0, m: sm.tiers_moved | 0 }),
      ];
      if (it.warnings_count) parts.push(cmPlural("control.meta_hist_warn", it.warnings_count));
      const act = it.is_active
        ? `<span class="cm-tag">${t("control.meta_active_badge")}</span>`
        : `<button class="cp-btn cm-revert" type="button" data-id="${it.id}"
              data-fk="meta-revert-${it.id}">${t("control.meta_revert_btn")}</button>`;
      return `<li class="cm-hrow${it.is_active ? " cm-active" : ""}">
          <span class="cm-hid">#${esc(it.id)}</span>
          <div class="cm-hmain"><b>${esc(it.patch)}</b> · <span>${esc(parts.join(" · "))}</span></div>
          <div class="cm-hact">${act}</div>
        </li>`;
    });
    return `<div class="cm-sec">
        <h3>${t("control.meta_hist_title")} <small>${t("control.meta_hist_note")}</small></h3>
        <ul class="cm-hist">${rows.length ? rows.join("") : `<li class="cp-none">${t("control.meta_hist_empty")}</li>`}</ul>
      </div>`;
  }

  function cpMetaPaneHtml() {
    const note = `<p class="cp-sec-note">${t("control.meta_note")}</p>`;
    if (cp.meta.err) {
      return `${note}<p class="cp-none">${esc(t("control.meta_load_err", { msg: cp.meta.err }))}</p>
        <button class="cp-btn cm-retry" type="button" data-fk="meta-retry">${t("control.meta_retry_btn")}</button>`;
    }
    if (!cp.meta.status) return `${note}<p class="cp-none">${t("common.loading")}</p>`;
    const st = cp.meta.status;
    const chk = cp.meta.check;
    return note + cmBarHtml(st, chk) + cmCardsHtml(st, chk) + cmDiffHtml(st, chk) + cmHistHtml(cp.meta.history);
  }

  // "Kontrol et": dry_run — kaynağı çeker, farkı hesaplar, HİÇBİR ŞEY yazmaz.
  function cpMetaCheck(btn, box) {
    cpAction(btn, box, "control.meta_checking", async () => {
      const res = await api("/admin/meta/refresh",
        { method: "POST", body: { dry_run: true } });
      cp.meta.check = res;
      toast(t("control.meta_check_done", { patch: res.after ? res.after.patch : "—" }), "ok");
    });
  }

  // "Güncelle" / "Yine de güncelle": yazar + etkinleştirir. force yalnız guard
  // reddinden sonra sunulur ve İKİ onay ister. already_current / guard_rejected
  // açık mesajla gösterilir; guard yanıtı check olarak saklanır (gerekçeler
  // fark tablosunun altında, force düğmesi şeritte belirir).
  async function cpMetaApply(btn, box, force) {
    const chk = cp.meta.check;
    if (!chk) return;
    const patch = chk.after ? chk.after.patch : "—";
    if (!(await cpAsk({ text: t(force ? "control.meta_force_confirm" : "control.meta_apply_confirm", { patch }),
      danger: !!force }))) return;
    // Zorla yazma İKİ onay ister (ikincisi ayrı metinle).
    if (force && !(await cpAsk({ text: t("control.meta_force_confirm2"), danger: true }))) return;
    cpAction(btn, box, "control.meta_writing", async () => {
      const res = await api("/admin/meta/refresh",
        { method: "POST", body: { dry_run: false, force: !!force } });
      if (res.written) {
        cp.meta.check = null;
        toast(t("control.meta_apply_done",
          { patch: res.after ? res.after.patch : patch, id: res.snapshot_id }), "ok");
      } else if (res.reason === "already_current") {
        toast(t("control.meta_already_current", { patch }), "warn");
      } else if (res.reason === "guard_rejected") {
        cp.meta.check = res;
        toast(t("control.meta_guard_toast"), "warn");
      } else {
        toast(t("control.meta_not_written"), "warn");
      }
    });
  }

  // "Geri al": eski anlık görüntüyü etkinleştirir (tek UPDATE, rating'e dokunmaz).
  async function cpMetaActivate(btn, box, id) {
    if (!(await cpAsk({ text: t("control.meta_revert_confirm", { id }) }))) return;
    cpAction(btn, box, "control.working", async () => {
      const res = await api(`/admin/meta/activate/${id}`, { method: "POST" });
      cp.meta.check = null;   // fark artık başka bir etkin veriye göre
      toast(t("control.meta_revert_done", { id: res.active_id, patch: res.patch }), "ok");
    });
  }

  // ── Onay katmanı: Onay + Reddedilenler sekmeleri (GÖREV 41, admin_contract §4) ──
  // Kart = bir gönderim: üst satır (gönderim no, oynanma, gönderilme), gönderenler
  // (via_key → "API anahtarıyla geldi — gönderen bilinmiyor"), grupta YENİ
  // açılacak oyuncular, rol düzeltme, Onayla / Reddet ve maçın TAM görünümü
  // (matchDetailHtml'in kendisi; önizleme şekli GET /matches/{id} ile aynıdır).
  // İstatistik alanı YOK: oyundan gelen veri elle düzeltilemez (§3).
  // Ret, yerel onay kutusu yerine kart içinde iki adımlıdır (Reddet → Evet, reddet).
  async function cpSubsFetch(kind) {
    const rows = await api(`/admin/submissions?state=${kind}`);
    cp.subs[kind] = Array.isArray(rows) ? rows : [];
  }

  async function cpSubsLoad(box, kind) {
    try {
      await cpSubsFetch(kind);
      cp.subs.err = "";
    } catch (e) {
      cp.subs.err = e.message;
      cpFail(e);
    }
    if (cp.tab === kind && box.querySelector(".cp-shell")) cpRenderPane(box);
  }

  function cpSubSendersHtml(s) {
    if (s.via_key) return esc(t("control.sub_via_key"));
    const list = s.senders || [];
    if (!list.length) return esc(t("control.sub_no_sender"));
    const names = list.map(x => esc(x.display_name || t("control.sub_unknown_name"))).join(", ");
    return esc(t("control.sub_senders", { n: list.length })) + " " + names;
  }

  // Rol düzeltme (PUT /admin/submissions/{id}/positions, §4.4): anahtar
  // katılımcının MEVCUT oyuncu id'si; yeni açılacak oyuncuda (player_id null)
  // önizlemedeki `puuid`'i (§4.3, W3). puuid'i de null olan katılımcı (gövdede
  // yoksa) anahtarsızdır → satır kilitli kalır, not yalnız o durumda görünür.
  function cpSubRoleEditorHtml(s) {
    const id = s.submission_id;
    const draft = cp.subDraft[id] || {};
    const rows = [...s.preview.participants]
      .sort((a, b) => (a.team - b.team) || (roleOrder(a.position) - roleOrder(b.position)))
      .map(p => {
        const cur = p.position == null ? "" : p.position;
        const key = p.player_id != null ? String(p.player_id) : (p.puuid ? String(p.puuid) : null);
        const sel = key != null && Object.prototype.hasOwnProperty.call(draft, key) ? draft[key] : cur;
        const opts = `<option value=""${sel === "" ? " selected" : ""}>—</option>` +
          ROLES.map(r => `<option value="${r}"${sel === r ? " selected" : ""}>${esc(roleName(r))}</option>`).join("");
        const lock = key == null
          ? ` disabled title="${esc(t("control.sub_new_role_locked"))}"` : ` data-subkey="${esc(key)}"`;
        return `<li class="re-row ${p.team === 100 ? "blue" : "red"}">
            <span class="p-who">${esc(p.display_name)}${p.is_new_player ? " " + mdNewTagHtml() : ""}</span>
            <select class="${sel === cur ? "" : "re-dirty"}" data-original="${esc(cur)}"${lock}
                    aria-label="${esc(t("matches.role_select_aria", { name: p.display_name }))}">${opts}</select>
          </li>`;
      }).join("");
    const locked = s.preview.participants.some(p => p.player_id == null && !p.puuid);
    return `<div class="role-editor">
        <ul class="re-list">${rows}</ul>
        ${locked ? `<p class="cp-sec-note">${esc(t("control.sub_new_role_locked"))}</p>` : ""}
        <button class="cp-btn cp-subrsave" type="button" data-sub="${id}"
                data-fk="subrsave-${id}">${esc(t("matches.save_roles"))}</button>
      </div>`;
  }

  function cpSubCardHtml(s, kind) {
    const id = Number(s.submission_id);
    const m = s.preview;
    const newp = s.new_players || [];
    const open = cp.subRoleOpen === id;
    const acts = [`<button class="cp-btn cp-subroles" type="button" data-sub="${id}" data-fk="subroles-${id}"
        aria-expanded="${open}">${esc(t(open ? "matches.close_editor" : "matches.edit_roles"))}</button>`];
    if (cp.subRejectAsk === id) {
      acts.push(`<span class="cp-no-act">${esc(t("control.sub_reject_ask"))}</span>`,
        `<button class="cp-btn cp-danger cp-subno-yes" type="button" data-sub="${id}" data-fk="subnoyes-${id}">${esc(t("control.sub_reject_yes"))}</button>`,
        `<button class="cp-btn cp-subno-no" type="button" data-sub="${id}" data-fk="subnono-${id}">${esc(t("control.sub_reject_no"))}</button>`);
    } else {
      acts.push(`<button class="cp-btn cm-primary cp-subok" type="button" data-sub="${id}" data-fk="subok-${id}">${esc(t("control.sub_approve"))}</button>`);
      if (kind === "approve") acts.push(`<button class="cp-btn cp-danger cp-subno" type="button" data-sub="${id}" data-fk="subno-${id}">${esc(t("control.sub_reject"))}</button>`);
    }
    // Maç görünümü: profil bağlantısız (mdPlain) — inceleme kartından sayfa değişmez.
    mdPlain = true;
    let detail;
    try { detail = matchDetailHtml(m, cp.subStat[id]); } finally { mdPlain = false; }
    return `<article class="cp-row cp-sub" data-sub="${id}">
        <div class="cp-row-head">
          <span class="cp-mid">${esc(t("control.sub_no", { id }))}</span>
          <span class="cp-date">${esc(fmtDate(s.played_at))}</span>
          ${pendBadgeHtml(s.state)}
          <span class="cp-date">${esc(t("control.sub_sent_at", { date: fmtDate(s.created_at) }))}</span>
        </div>
        <div class="cp-sub-info">
          <p><b>${esc(t("control.sub_senders_label"))}</b> ${cpSubSendersHtml(s)}</p>
          <p><b>${esc(t("control.sub_new_label"))}</b> ${newp.length
            ? newp.map(x => `${esc(x.display_name)}${x.riot_id ? ` <span class="cp-date">${esc(x.riot_id)}</span>` : ""}`).join(", ")
            : esc(t("control.sub_new_none"))}</p>
        </div>
        <div class="cp-row-act">${acts.join("")}</div>
        ${open ? cpSubRoleEditorHtml(s) : ""}
        <div class="cp-sub-md">${detail}</div>
      </article>`;
  }

  function cpSubsPaneHtml(kind) {
    const list = cp.subs[kind === "approve" ? "pending" : "rejected"];
    const note = `<p class="cp-sec-note">${esc(t(kind === "approve" ? "control.approve_note" : "control.rejected_note"))}</p>`;
    if (cp.subs.err && !list) return note + `<p class="cp-none">${esc(cp.subs.err)}</p>`;
    if (!list) return note + `<p class="cp-none">${esc(t("common.loading"))}</p>`;
    if (!list.length) {
      return note + `<p class="cp-none">${esc(t(kind === "approve" ? "control.approve_empty" : "control.rejected_empty"))}</p>`;
    }
    return note + `<div class="cp-list cp-subs">${list.map(s => cpSubCardHtml(s, kind)).join("")}</div>`;
  }

  // Kartlardaki portreler ve BUILD ipuçları (maç detay ekranının bağlamaları).
  function cpBindSubs(box) {
    const pane = box.querySelector(".cp-pane");
    if (!pane || !pane.querySelector(".cp-sub")) return;
    ddBindImages(pane);
    bindBuildTips(pane);
  }

  const cpSubFind = (id) =>
    (cp.subs.pending || []).concat(cp.subs.rejected || []).find(s => Number(s.submission_id) === id);

  // Onay / ret / rol sonrası: rating ve listeler değişti → cpAction önbellekleri
  // düşürüp paneli tazeler. 409 (bu arada başkası karar verdi) anlatılır ve
  // liste yine tazelenir; diğer hatalar cpFail'e gider.
  function cpSubAction(btn, box, busyKey, run) {
    cpAction(btn, box, busyKey, async () => {
      try {
        await run();
      } catch (e) {
        if (e.status !== 409) throw e;
        toast(t("control.sub_conflict", { detail: e.message }), "warn");
      }
      cp.subRejectAsk = null;
      if (cp.tab === "rejected" || cp.subs.rejected) cp.subs.rejected = null;
      if (cp.tab === "rejected") await cpSubsFetch("rejected");
    });
  }

  function cpSubSaveRoles(btn, box, id) {
    const card = box.querySelector(`.cp-sub[data-sub="${id}"]`);
    if (!card) return;
    const positions = {};
    card.querySelectorAll(".role-editor select[data-subkey]").forEach(sel => {
      if (sel.value !== sel.dataset.original)
        positions[sel.dataset.subkey] = sel.value === "" ? null : sel.value;
    });
    if (!Object.keys(positions).length) { toast(t("matches.no_changes"), "warn"); return; }
    cpSubAction(btn, box, "common.saving", async () => {
      await api(`/admin/submissions/${id}/positions`, { method: "PUT", body: { positions } });
      toast(t("control.sub_roles_saved"), "ok");
      cp.subRoleOpen = null;
      delete cp.subDraft[id];
    });
  }

  // true = olay işlendi (click delegasyonu).
  function cpSubClick(btn, box) {
    const card = btn.closest(".cp-sub");
    if (!card) return false;
    const id = Number(card.dataset.sub);
    if (btn.classList.contains("md-statbtn")) {
      cp.subStat[id] = btn.dataset.stat;
      cpRenderPane(box);
      cpRestoreFocus(box, "subroles-" + id);
    } else if (btn.classList.contains("cp-subroles")) {
      cp.subRoleOpen = cp.subRoleOpen === id ? null : id;
      cpRenderPane(box);
      cpRestoreFocus(box, "subroles-" + id);
    } else if (btn.classList.contains("cp-subrsave")) {
      cpSubSaveRoles(btn, box, id);
    } else if (btn.classList.contains("cp-subok")) {
      if (!cpSubFind(id)) return true;
      cpSubAction(btn, box, "control.working", async () => {
        const res = await api(`/admin/submissions/${id}/approve`, { method: "POST" });
        delete cp.subDraft[id];
        toast(t("control.sub_approved", { id: res.match_id }), "ok");
      });
    } else if (btn.classList.contains("cp-subno")) {
      cp.subRejectAsk = id;
      cpRenderPane(box);
      cpRestoreFocus(box, "subnono-" + id);
    } else if (btn.classList.contains("cp-subno-no")) {
      cp.subRejectAsk = null;
      cpRenderPane(box);
      cpRestoreFocus(box, "subno-" + id);
    } else if (btn.classList.contains("cp-subno-yes")) {
      cpSubAction(btn, box, "control.working", async () => {
        await api(`/admin/submissions/${id}/reject`, { method: "POST" });
        delete cp.subDraft[id];
        toast(t("control.sub_rejected"), "ok");
      });
    } else {
      return false;
    }
    return true;
  }

  // ── Engelleme başvurusu (GÖREV 41, admin_contract §6) ─────────
  // Hedef: grubun KAYITLI üyeleri (oyuncu listesindeki profile_id dolu olanlar;
  // bir hesabın iki oyuncusu varsa tek seçenek). E-posta bu ekranda YOKTUR.
  const BR_KINDS = ["submit", "access"];
  const BR_REASON_MAX = 500;
  const brKindLabel = (k) => (BR_KINDS.includes(k) ? t("control.br_kind_" + k) : String(k));
  const brStatusLabel = (s) => (["open", "accepted", "dismissed"].includes(s) ? t("control.br_st_" + s) : String(s));

  async function cpBanReqFetch() {
    const rows = await api("/admin/ban-requests");
    cp.banreq.list = Array.isArray(rows) ? rows : [];
  }

  async function cpBanReqLoad(box) {
    try {
      await cpBanReqFetch();
      cp.banreq.err = "";
    } catch (e) {
      cp.banreq.err = e.message;
      cpFail(e);
    }
    if (cp.tab === "banreq" && box.querySelector(".cp-shell")) cpRenderPane(box);
  }

  function cpBanReqTargets() {
    const seen = new Map();
    const mine = state.me ? state.me.profile_id : null;
    cp.players.forEach(p => {
      if (p.profile_id == null || p.profile_id === mine) return;
      const prev = seen.get(p.profile_id);
      seen.set(p.profile_id, prev ? prev + " / " + p.display_name : p.display_name);
    });
    return [...seen.entries()].sort((a, b) => String(a[1]).localeCompare(String(b[1]), uiLocale()));
  }

  function cpBanReqPaneHtml() {
    const d = cp.banreq.draft;
    const targets = cpBanReqTargets();
    const opts = `<option value="">${esc(t("control.br_target_ph"))}</option>` +
      targets.map(([pid, name]) => `<option value="${Number(pid)}"${String(pid) === d.target ? " selected" : ""}>${esc(name)}</option>`).join("");
    const kinds = BR_KINDS.map(k => `<option value="${k}"${k === d.kind ? " selected" : ""}>${esc(brKindLabel(k))}</option>`).join("");
    const form = `<form class="cp-brform" novalidate>
        <p class="cp-sec-note">${esc(t("control.br_note"))}</p>
        <label class="ac-lbl" for="cp-br-target">${esc(t("control.br_target"))}</label>
        <select id="cp-br-target" class="cp-filter cp-br-target">${opts}</select>
        <label class="ac-lbl" for="cp-br-kind">${esc(t("control.br_kind"))}</label>
        <select id="cp-br-kind" class="cp-filter cp-br-kind">${kinds}</select>
        <p class="cp-sec-note">${esc(t("control.br_kind_" + (BR_KINDS.includes(d.kind) ? d.kind : "submit") + "_desc"))}</p>
        <label class="ac-lbl" for="cp-br-reason">${esc(t("control.br_reason"))}</label>
        <textarea id="cp-br-reason" class="ac-input cp-br-reason" rows="3" maxlength="${BR_REASON_MAX}">${esc(d.reason)}</textarea>
        <p class="ac-hint">${esc(t("control.br_reason_hint", { n: BR_REASON_MAX }))}</p>
        <p class="ac-err cp-br-err" role="alert" hidden></p>
        <button class="cp-btn cm-primary cp-brsend" type="button" data-fk="brsend">${esc(t("control.br_send"))}</button>
      </form>`;
    let list;
    if (cp.banreq.err && !cp.banreq.list) list = `<p class="cp-none">${esc(cp.banreq.err)}</p>`;
    else if (!cp.banreq.list) list = `<p class="cp-none">${esc(t("common.loading"))}</p>`;
    else if (!cp.banreq.list.length) list = `<p class="cp-none">${esc(t("control.br_empty"))}</p>`;
    else {
      list = `<ul class="ac-list cp-brlist">${cp.banreq.list.map(r => `<li class="ac-row">
          <div class="ac-row-main">
            <span class="ac-row-nm">${esc((r.target && r.target.display_name) || t("control.sub_unknown_name"))}</span>
            <span class="ac-st">${esc(brKindLabel(r.kind))}</span>
            <span class="ac-st${r.status === "open" ? " ac-st-inv" : r.status === "accepted" ? " ac-st-reg" : ""}">${esc(brStatusLabel(r.status))}</span>
          </div>
          <div class="ac-row-sub">${esc(r.reason)}</div>
          <div class="ac-row-sub">${esc(t("control.br_dates", { created: fmtDate(r.created_at),
            decided: r.decided_at ? fmtDate(r.decided_at) : "—" }))}</div>
        </li>`).join("")}</ul>`;
    }
    return form + `<h3 class="ps-title cp-br-title">${esc(t("control.br_list_title"))}</h3>` + list;
  }

  function cpBanReqClick(btn, box) {
    if (!btn.classList.contains("cp-brsend")) return false;
    const d = cp.banreq.draft;
    const errBox = box.querySelector(".cp-br-err");
    const fail = (msg) => { if (errBox) { errBox.textContent = msg; errBox.hidden = false; } };
    const reason = d.reason.trim();
    if (!d.target) { fail(t("control.br_err_target")); return true; }
    if (!reason) { fail(t("control.br_err_reason")); return true; }
    if (reason.length > BR_REASON_MAX) { fail(t("control.br_err_long", { n: BR_REASON_MAX })); return true; }
    if (cp.busy) return true;
    const fk = btn.dataset.fk;
    cpSetBusy(box, true);
    const label = btn.textContent;
    btn.textContent = t("common.saving");
    (async () => {
      try {
        await api("/admin/ban-requests",
          { method: "POST", body: { profile_id: Number(d.target), kind: d.kind, reason } });
        cp.banreq.draft = { target: "", kind: "submit", reason: "" };
        toast(t("control.br_sent"), "ok");
        await cpBanReqFetch();
        cpRenderPane(box);
      } catch (e) {
        btn.textContent = label;
        if (e.status === 401) return;
        // 409 (açık başvuru var) ve 422 (kayıtlı üye değil, süper yönetici…) formda.
        fail(e.message);
      } finally {
        cpSetBusy(box, false);
        cpRestoreFocus(box, fk);
      }
    })();
    return true;
  }

  // Sekme değişimi: kaydedilmemiş ad/rol varsa sayfa içi onaydan geçer.
  async function cpSwitchTab(box, to) {
    if (!(await cpConfirmLeave(box))) return;
    cp.tab = to;
    // Meta sekmesi her açılışta durumu yeniden çeker (başka sekmedeyken
    // güncelleme koşmuş olabilir); son kontrol sonucu (check) korunur.
    if (to === "meta") { cp.meta.status = null; cp.meta.history = null; cp.meta.err = null; }
    // GÖREV 41: Reddedilenler ve başvurular her açılışta taze çekilir.
    if (to === "rejected") { cp.subs.rejected = null; cp.subs.err = ""; }
    if (to === "banreq") { cp.banreq.list = null; cp.banreq.err = ""; }
    cpRenderPane(box);
    const active = box.querySelector(".cp-tab.active");
    if (active) active.focus({ preventScroll: true });
  }

  // Rol düzenleyicisini aç/kapat: kapatmak da BAŞKA maçınkini açmak da açık
  // seçimleri atar → önce sayfa içi onay (iptalde seçimler yerinde kalır).
  async function cpToggleRoles(box, id) {
    if (!(await cpConfirmDropRoles())) return;
    cp.roleOpen = cp.roleOpen === id ? null : id;
    cpRenderList(box);
    cpRestoreFocus(box, "roles-" + id);
  }

  // ── Olay delegasyonu ──────────────────────────────────────────
  // Dinleyiciler #control-body'ye TEK KEZ bağlanır: kutu kalıcı bir düğümdür,
  // her çizimde bağlansaydı dinleyiciler birikir ve tek tıklama birden çok
  // isteğe dönüşürdü (giriş formu kendi taze düğümüne bağlanır).
  $("#control-body").addEventListener("click", (e) => {
    const box = $("#control-body");
    const btn = e.target.closest("button");
    if (!btn || !box.contains(btn) || btn.disabled) return;
    if (btn.classList.contains("cp-tab")) {
      const to = btn.dataset.tab;
      if (to === cp.tab) return;
      cpSwitchTab(box, to);
      return;
    }
    if (cp.busy) return;
    if (cpSubClick(btn, box) || cpBanReqClick(btn, box)) {
      // GÖREV 41: onay kartları ve başvuru formu kendi işleyicilerindedir
    } else if (btn.classList.contains("cm-check")) {
      cpMetaCheck(btn, box);
    } else if (btn.classList.contains("cm-apply")) {
      cpMetaApply(btn, box, false);
    } else if (btn.classList.contains("cm-force")) {
      cpMetaApply(btn, box, true);
    } else if (btn.classList.contains("cm-revert")) {
      cpMetaActivate(btn, box, Number(btn.dataset.id));
    } else if (btn.classList.contains("cm-retry")) {
      cp.meta.err = null;
      cpRenderPane(box);
    } else if (btn.classList.contains("cp-void")) {
      cpVoid(btn, Number(btn.dataset.match), box);
    } else if (btn.classList.contains("cp-unvoid")) {
      cpUnvoid(btn, Number(btn.dataset.match), box);
    } else if (btn.classList.contains("cp-unlink")) {
      cpUnlink(btn, Number(btn.dataset.match), box);
    } else if (btn.classList.contains("cp-rolebtn")) {
      const id = Number(btn.dataset.match);
      // Düzenleyiciyi kapatmak da BAŞKA maçınkini açmak da açık seçimleri
      // atar → ad düzenlemesindeki desenle önce onay sorulur.
      cpToggleRoles(box, id);
    } else if (btn.classList.contains("cp-rsave")) {
      cpSaveRoles(btn, box, Number(btn.dataset.match));
    } else if (btn.classList.contains("cp-replay")) {
      cpReplay(btn, box);
    } else if (btn.classList.contains("cp-psave")) {
      cpSaveName(btn, box);
    }
  });

  // Arama: istemci tarafı süzgeç, yalnız liste gövdesini yeniler.
  $("#control-body").addEventListener("input", (e) => {
    const box = $("#control-body");
    const el = e.target;
    if (!el.classList) return;
    if (el.classList.contains("cp-search")) { cp.q = el.value; cpRenderList(box); }
    else if (el.classList.contains("cp-br-reason")) cp.banreq.draft.reason = el.value;
    else if (el.classList.contains("cp-psearch")) { cp.pq = el.value; cpRenderPlayers(box); }
  });

  $("#control-body").addEventListener("change", (e) => {
    const el = e.target;
    if (!el.classList) return;
    // GÖREV 41: başvuru formu taslağı (yeniden çizimde kaybolmasın)
    if (el.classList.contains("cp-br-target")) { cp.banreq.draft.target = el.value; return; }
    if (el.classList.contains("cp-br-kind")) {
      cp.banreq.draft.kind = el.value;
      cpRenderPane($("#control-body"));
      return;
    }
    // Gönderim kartındaki rol seçimi → gönderim taslağı (anahtar: oyuncu id'si)
    if (el.matches && el.matches(".cp-sub select[data-subkey]")) {
      const sid = el.closest(".cp-sub").dataset.sub;
      const draft = cp.subDraft[sid] || (cp.subDraft[sid] = {});
      const original = el.dataset.original || "";
      if (el.value === original) delete draft[el.dataset.subkey];
      else draft[el.dataset.subkey] = el.value;
      if (!Object.keys(draft).length) delete cp.subDraft[sid];
      el.classList.toggle("re-dirty", el.value !== original);
      return;
    }
    if (el.classList.contains("cp-filter")) {
      cp.status = el.value;
      cpRenderList($("#control-body"));
      return;
    }
    // Rol seçimi ANINDA taslağa yazılır: bir sonraki yeniden çizim (arama,
    // süzgeç, sekme, idari eylem) seçimi buradan geri yükler.
    const row = el.closest && el.closest(".cp-row");
    if (!row || !el.matches(".role-editor select[data-player]")) return;
    const mid = row.dataset.match;
    const pid = el.dataset.player;
    const draft = cp.roleDraft[mid] || (cp.roleDraft[mid] = {});
    const original = el.dataset.original || "";
    // Sunucudaki değere geri dönüldüyse taslaktan DÜŞER: yoksa hiçbir şeyi
    // değiştirmemiş kullanıcıya "kaydedilmemiş değişiklik" onayı sorulurdu.
    if (el.value === original) delete draft[pid];
    else draft[pid] = el.value;
    if (!Object.keys(draft).length) delete cp.roleDraft[mid];
    el.classList.toggle("re-dirty", el.value !== original);
  });

  $("#control-body").addEventListener("keydown", (e) => {
    const box = $("#control-body");
    const el = e.target;
    if (!el.classList) return;
    // Ad kutusunda Enter = Kaydet (form yok; düğmeye gitmek gerekmesin).
    if (el.classList.contains("cp-pname") && e.key === "Enter") {
      e.preventDefault();
      const row = el.closest(".cp-prow");
      const btn = row && row.querySelector(".cp-psave");
      if (btn && !btn.disabled) cpSaveName(btn, box);
      return;
    }
    // Sekme şeridi klavyeyle gezilir (WAI-ARIA tablist deseni: ok tuşları
    // sekmeler arasında dolaşır, Home/End uçlara gider).
    if (el.classList.contains("cp-tab")) {
      const STEP = { ArrowLeft: -1, ArrowRight: 1, Home: "first", End: "last" };
      const step = STEP[e.key];
      if (step === undefined) return;
      e.preventDefault();
      const tabs = [...box.querySelectorAll(".cp-tab")];
      const i = tabs.indexOf(el);
      const next = step === "first" ? tabs[0]
        : step === "last" ? tabs[tabs.length - 1]
          : tabs[(i + step + tabs.length) % tabs.length];
      if (next && !next.disabled) next.click();
    }
  });

  // ══ Hesaplar (GÖREV 39 — auth_contract §3, §4, §5, §7; sınıf öneki ac-) ══
  // Site YALNIZ hesapla açılır. Açılışta GET /auth/me sorulur: 401 → yalnız
  // oturumsuz ekranlar (giriş · davet · şifremi unuttum · sıfırlama · geçersiz
  // bağlantı); 200 → grup çözülür, uygulama kabuğu açılır.
  let acAppStarted = false;
  // Davet / sıfırlama token'ı adres çubuğundan okunur okunmaz SİLİNİR ve yalnız
  // bu kapanışta yaşar: log'a, depoya, DOM'a yazılmaz; uçlara GÖVDEDE gider.
  let acInviteToken = null;
  let acResetToken = null;
  let acBadLink = false;
  const ac = { screen: "loading", notice: "", err: "", preview: null };

  // Kendi satırım (sıralama, roster, maç katılımcıları): /auth/me → seçili
  // grubun player_id'leri. "Sen" etiketi rengi tek taşıyıcı bırakmaz.
  function isMe(id) { return id != null && state.myPlayerIds.has(Number(id)); }
  // Kendi satırım/adım: GÖRÜNÜR "Sen" etiketi KALDIRILDI (Teoman, 2026-12-04) —
  // işaret yalnız vurgudur (.ac-me ve benzerleri). Renk tek taşıyıcı kalmasın
  // diye ekran okuyucuya görsel-gizli "(sen)" eki gider.
  function acMeSr() { return `<span class="ac-sr">${esc(t("account.me_sr"))}</span>`; }

  const AC_HASH_RE = /^#(davet|sifirla)=(.*)$/;
  function acTakeHashToken() {
    const m = AC_HASH_RE.exec(location.hash);
    if (!m) return;
    try { history.replaceState(null, "", location.pathname + location.search); }
    catch { location.hash = ""; }
    let tok = "";
    try { tok = decodeURIComponent(m[2]).trim(); } catch { tok = ""; }
    if (!tok) { acBadLink = true; return; }
    if (m[1] === "davet") acInviteToken = tok;
    else acResetToken = tok;
  }
  // Sayfa açıkken yeni bir davet/sıfırlama bağlantısı yapıştırılırsa açılış
  // akışı baştan koşar (token yine okunur okunmaz silinir).
  window.addEventListener("hashchange", () => {
    if (AC_HASH_RE.test(location.hash)) location.reload();
  });

  const acFail = (msg) => { throw new Error(msg); };
  function acCheckNewPassword(pw, pw2) {
    if (pw.length < 8 || pw.length > 128) acFail(t("auth.err_pw_length"));
    if (pw !== pw2) acFail(t("auth.err_pw_mismatch"));
  }
  const AC_EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

  // Form gönderimi: düğme kilitlenir, hata formun kendi uyarı satırına yazılır.
  function acBindForm(form, run) {
    const btn = form.querySelector('[type="submit"]');
    const errBox = form.querySelector(".ac-err");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (btn.disabled) return;
      errBox.hidden = true;
      btn.disabled = true;
      try {
        await run();
      } catch (err) {
        errBox.textContent = err.message;
        errBox.hidden = false;
      } finally {
        if (btn.isConnected) btn.disabled = false;
      }
    });
  }

  // ── Açılış ────────────────────────────────────────────────────
  async function acBoot() {
    // Eski sürümün anahtar kaydı temizlenir: X-API-Key artık hiç gönderilmez.
    try { localStorage.removeItem("apiKey"); } catch { /* depo kapalı */ }
    acTakeHashToken();
    acShow("loading");
    let me = null;
    try {
      me = await api("/auth/me", { authFlow: true });
    } catch (e) {
      if (e.status !== 401) { acShow("fatal", { err: e.message }); return; }
    }
    state.me = me;
    if (acBadLink) { acBadLink = false; acShow("bad_link"); return; }
    if (acResetToken) { acShow("reset"); return; }
    if (acInviteToken) { acOpenInvite(me); return; }
    if (!me) { acShow("login"); return; }
    acEnterApp(me);
  }

  function acEnterApp(me) {
    state.me = me;
    const groups = me.groups || [];
    const names = [];
    groups.forEach(g => { if (!names.includes(g.name)) names.push(g.name); });
    if (!names.length) { acShow("no_groups"); return; }
    let saved = null;
    try { saved = localStorage.getItem(AC_GROUP_STORE); } catch { /* depo kapalı */ }
    // Kayıtlı ad artık hesabın grupları arasında değilse ilk gruba düşülür.
    state.group = names.includes(saved) ? saved : names[0];
    state.myPlayerIds = new Set(groups
      .filter(g => g.name === state.group && g.player_id != null)
      .map(g => Number(g.player_id)));
    acRenderNav(names);
    $("#ac-screen").hidden = true;
    $("#sb-app").hidden = false;
    acAppStarted = true;
    // Sistem profilindeki grup kartından gelinen yenileme: "#oyuncu=<id>" o grubun
    // oyuncu profilini açar (hash hemen silinir).
    const op = /^#oyuncu=(\d+)$/.exec(location.hash);
    if (op) {
      try { history.replaceState(null, "", location.pathname + location.search); } catch { /* kısıtlı ortam */ }
      openProfile(Number(op[1]), "leaderboard");
      return;
    }
    // Süper yönetici panelinden geçiş (GÖREV 41): "#yonetim" Kontrol Paneli'ni
    // (grup, panelin localStorage'a yazdığı ADDIR — yukarıdaki doğrulamadan
    // geçti), "#profil=<id>" sistem profilini açar. Hash hemen silinir.
    const sa = /^#(?:yonetim|profil=(\d+))$/.exec(location.hash);
    if (sa) {
      try { history.replaceState(null, "", location.pathname + location.search); } catch { /* kısıtlı ortam */ }
      if (sa[1]) openSystemProfile(Number(sa[1]), true);
      else { cp.tab = "approve"; showView("control"); }
      return;
    }
    // Deep-link: adres #faq ya da #faq/<slug> ise doğrudan o SSS görünümü açılır.
    if (!faqRouteFromHash()) showView("balance");
  }

  function acRenderNav(names) {
    const sel = $("#ac-group");
    sel.innerHTML = "";
    names.forEach(n => {
      const g = state.me.groups.find(x => x.name === n);
      const o = document.createElement("option");
      o.value = n;
      o.textContent = (g && g.label) || n;   // textContent: etiket kaçışlanmış olur
      sel.appendChild(o);
    });
    sel.value = state.group;
    $("#ac-groupbox").hidden = names.length < 2;   // tek grupta seçim gösterilmez
    $("#sb-superadmin").hidden = !state.me.is_sysadmin;
    // GÖREV 41: Yönetim girişi yalnız seçili grubun adminine görünür (§9.1).
    // Sağlık da AYNI koşulla (Teoman, 2026-12-04; admin_contract §9.1).
    const admin = isGroupAdmin();
    $('.sb-item[data-view="control"]').hidden = !admin;
    $('.sb-item[data-view="health"]').hidden = !admin;
  }
  $("#ac-group").addEventListener("change", (e) => {
    if (e.target.value && e.target.value !== state.group) reloadForGroupChange(e.target.value);
  });

  // Oturum düştü (herhangi bir uçtan 401): bellekteki yetkiler bırakılır,
  // giriş ekranına dönülür. Yeniden girişte sayfa TAM yenilenir (acAfterLogin).
  function acSessionLost() {
    if (!acAppStarted || !$("#ac-screen").hidden) return;
    acShow("login", { notice: t("auth.session_expired") });
  }

  async function acAfterLogin() {
    // Uygulama daha önce başladıysa bellek önceki oturuma aittir → temiz açılış.
    if (acAppStarted) { location.reload(); return; }
    const me = await api("/auth/me", { authFlow: true });
    state.me = me;
    if (acInviteToken) { acOpenInvite(me); return; }
    acEnterApp(me);
  }

  async function acOpenInvite(me) {
    state.me = me || null;
    acShow("loading");
    try {
      ac.preview = await api("/auth/invite/preview",
        { method: "POST", body: { token: acInviteToken }, authFlow: true });
    } catch (e) {
      if (e.status === 404) { acInviteToken = null; acShow("bad_link"); return; }
      acShow("fatal", { err: e.message });
      return;
    }
    acShow(me ? "link_confirm" : "invite");
  }

  async function acLogout() {
    try { await api("/auth/logout", { method: "POST", authFlow: true }); }
    catch { /* çerez yine silinmiş sayılır; ekran girişe döner */ }
    state.me = null;
    acShow("login", { notice: t("auth.logged_out") });
  }
  $("#btn-logout").addEventListener("click", () => { sbCloseNav(); acLogout(); });

  // ── Oturumsuz ekranlar ────────────────────────────────────────
  function acShow(screen, opts = {}) {
    ac.screen = screen;
    ac.err = opts.err || "";
    ac.notice = opts.notice || "";
    sbCloseNav();
    closeRoleModal(false);
    $("#sb-app").hidden = true;
    $("#ac-screen").hidden = false;
    acRender();
  }

  const acTitle = (key) => `<h1 class="ac-title">${esc(t(key))}</h1>`;
  const acDesc = (key, params) => `<p class="ac-desc">${esc(t(key, params))}</p>`;
  const acErrP = () => `<p class="ac-err" role="alert"${ac.err ? "" : " hidden"}>${esc(ac.err)}</p>`;
  const acLink = (act, key) => `<button type="button" class="ac-link" data-ac="${act}">${esc(t(key))}</button>`;
  const acInput = (id, key, attrs) =>
    `<label class="ac-lbl" for="${id}">${esc(t(key))}</label><input id="${id}" class="ac-input" ${attrs}>`;
  const acWhoHtml = (p) =>
    `<div class="ac-who">
       <span class="ac-kicker">${esc(t("auth.invite_who"))}</span>
       <b class="ac-who-nm">${esc(p.display_name)}</b>
       ${p.riot_id ? `<span class="ac-who-sub">${esc(p.riot_id)}</span>` : ""}
       <span class="ac-who-sub">${esc(t("auth.invite_group", { group: p.group_label }))}</span>
     </div>`;

  function acScreenHtml() {
    const s = ac.screen;
    const note = ac.notice ? `<p class="ac-note" role="status">${esc(ac.notice)}</p>` : "";
    if (s === "loading") return acDesc("common.loading");
    if (s === "fatal") {
      return acTitle("auth.fatal_title") + `<p class="ac-desc">${esc(ac.err)}</p>` +
        `<button type="button" class="btn-primary ac-submit" data-ac="retry">${esc(t("auth.retry_btn"))}</button>`;
    }
    if (s === "login") {
      return `<form id="ac-login" class="ac-form" novalidate>` + acTitle("auth.login_title") + note +
        acInput("ac-email", "auth.email", `type="email" name="email" autocomplete="username" maxlength="254" required`) +
        acInput("ac-pw", "auth.password", `type="password" name="password" autocomplete="current-password" maxlength="128" required`) +
        acErrP() +
        `<button type="submit" class="btn-primary ac-submit">${esc(t("auth.login_btn"))}</button>` +
        `<div class="ac-links-row">${acLink("forgot", "auth.forgot_link")}` +
        (acInviteToken && ac.preview ? acLink("invite", "auth.back_to_invite") : "") + `</div>` +
        acDesc("auth.invite_only") + `</form>`;
    }
    if (s === "forgot") {
      return `<form id="ac-forgot" class="ac-form" novalidate>` + acTitle("auth.forgot_title") +
        acDesc("auth.forgot_desc") +
        acInput("ac-email", "auth.email", `type="email" name="email" autocomplete="username" maxlength="254" required`) +
        acErrP() +
        `<button type="submit" class="btn-primary ac-submit">${esc(t("auth.forgot_btn"))}</button>` +
        `<div class="ac-links-row">${acLink("login", "auth.back_to_login")}</div></form>`;
    }
    if (s === "forgot_sent") {
      return acTitle("auth.forgot_sent_title") + acDesc("auth.forgot_sent_desc") +
        `<button type="button" class="btn-primary ac-submit" data-ac="login">${esc(t("auth.back_to_login"))}</button>`;
    }
    if (s === "reset") {
      return `<form id="ac-reset" class="ac-form" novalidate>` + acTitle("auth.reset_title") +
        acDesc("auth.reset_desc") +
        acInput("ac-pw", "auth.new_password", `type="password" name="new-password" autocomplete="new-password" maxlength="128" required`) +
        acInput("ac-pw2", "auth.new_password2", `type="password" name="new-password-2" autocomplete="new-password" maxlength="128" required`) +
        acErrP() +
        `<button type="submit" class="btn-primary ac-submit">${esc(t("auth.reset_btn"))}</button>` +
        `<div class="ac-links-row">${acLink("leave", state.me ? "auth.back_to_site" : "auth.back_to_login")}</div></form>`;
    }
    if (s === "invite") {
      const p = ac.preview || {};
      const locked = !!p.email;
      return `<form id="ac-invite" class="ac-form" novalidate>` + acTitle("auth.invite_title") +
        acWhoHtml(p) + acDesc("auth.invite_desc") +
        acInput("ac-email", "auth.email", `type="email" name="email" autocomplete="username" maxlength="254" required` +
          (locked ? ` value="${esc(p.email)}" readonly aria-readonly="true"` : "")) +
        (locked ? `<p class="ac-hint">${esc(t("auth.invite_email_locked"))}</p>` : "") +
        acInput("ac-pw", "auth.new_password", `type="password" name="new-password" autocomplete="new-password" maxlength="128" required`) +
        acInput("ac-pw2", "auth.new_password2", `type="password" name="new-password-2" autocomplete="new-password" maxlength="128" required`) +
        acErrP() +
        `<button type="submit" class="btn-primary ac-submit">${esc(t("auth.invite_btn"))}</button>` +
        `<div class="ac-links-row">${acLink("login", "auth.have_account")}</div></form>`;
    }
    if (s === "link_confirm") {
      const p = ac.preview || {};
      return acTitle("auth.link_title") + acWhoHtml(p) +
        acDesc("auth.link_desc", { email: state.me ? state.me.email : "" }) + acErrP() +
        `<button type="button" class="btn-primary ac-submit" data-ac="link">${esc(t("auth.link_btn"))}</button>` +
        `<div class="ac-links-row">${acLink("skip", "auth.link_skip")}</div>`;
    }
    if (s === "bad_link") {
      return acTitle("auth.bad_link_title") + acDesc("auth.bad_link_desc") +
        `<button type="button" class="btn-primary ac-submit" data-ac="leave">` +
        `${esc(t(state.me ? "auth.back_to_site" : "auth.back_to_login"))}</button>`;
    }
    if (s === "no_groups") {
      return acTitle("auth.no_groups_title") + acDesc("auth.no_groups_desc") +
        `<button type="button" class="btn-primary ac-submit" data-ac="logout">${esc(t("account.logout_btn"))}</button>`;
    }
    return "";
  }

  function acRender() {
    const box = $("#ac-body");
    box.innerHTML = acScreenHtml();
    const val = (id) => { const el = box.querySelector("#" + id); return el ? el.value : ""; };
    const form = box.querySelector("form");
    if (form && form.id === "ac-login") {
      acBindForm(form, async () => {
        const email = val("ac-email").trim(), password = val("ac-pw");
        if (!email || !password) acFail(t("auth.err_required"));
        try {
          await api("/auth/login", { method: "POST", body: { email, password }, authFlow: true });
        } catch (e) {
          acFail(e.status === 401 ? t("auth.err_login") : e.message);
        }
        await acAfterLogin();
      });
    } else if (form && form.id === "ac-forgot") {
      acBindForm(form, async () => {
        const email = val("ac-email").trim();
        if (!AC_EMAIL_RE.test(email)) acFail(t("auth.err_email"));
        await api("/auth/password/reset-request", { method: "POST", body: { email }, authFlow: true });
        acShow("forgot_sent");
      });
    } else if (form && form.id === "ac-reset") {
      acBindForm(form, async () => {
        const pw = val("ac-pw");
        acCheckNewPassword(pw, val("ac-pw2"));
        try {
          await api("/auth/password/reset",
            { method: "POST", body: { token: acResetToken, new_password: pw }, authFlow: true });
        } catch (e) {
          if (e.status === 404) { acResetToken = null; acShow("bad_link"); return; }
          throw e;
        }
        // Sıfırlama TÜM oturumları iptal eder (§5.1) → yeni şifreyle giriş.
        acResetToken = null;
        state.me = null;
        acShow("login", { notice: t("auth.reset_done") });
      });
    } else if (form && form.id === "ac-invite") {
      acBindForm(form, async () => {
        const locked = !!(ac.preview && ac.preview.email);
        const email = val("ac-email").trim(), pw = val("ac-pw");
        if (!locked && !AC_EMAIL_RE.test(email)) acFail(t("auth.err_email"));
        acCheckNewPassword(pw, val("ac-pw2"));
        const body = { token: acInviteToken, password: pw };
        if (!locked) body.email = email;   // kilitli davette gövdedeki adres yok sayılır
        try {
          await api("/auth/invite/accept", { method: "POST", body, authFlow: true });
        } catch (e) {
          if (e.status === 404) { acInviteToken = null; acShow("bad_link"); return; }
          // 409: bu e-postayla hesap var → giriş; token bellekte kalır, girişten
          // sonra "hesabıma ekle" onayı açılır.
          if (e.status === 409) { acShow("login", { notice: t("auth.invite_email_taken") }); return; }
          throw e;
        }
        acInviteToken = null;
        await acAfterLogin();
      });
    }
    const first = box.querySelector("input:not([readonly]), .ac-submit");
    if (first) first.focus();
  }

  // Ekran düğmeleri: kutu kalıcıdır → dinleyici TEK KEZ bağlanır.
  $("#ac-body").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-ac]");
    if (!btn || btn.disabled) return;
    const act = btn.dataset.ac;
    if (act === "retry") acBoot();
    else if (act === "login") acShow("login", { notice: ac.screen === "invite" ? t("auth.invite_login_notice") : "" });
    else if (act === "forgot") acShow("forgot");
    else if (act === "invite") acShow("invite");
    else if (act === "logout") acLogout();
    else if (act === "leave") {
      if (state.me) acEnterApp(state.me);
      else acShow("login");
    } else if (act === "skip") {
      acInviteToken = null;
      acEnterApp(state.me);
    } else if (act === "link") {
      btn.disabled = true;
      try {
        await api("/auth/invite/accept", { method: "POST", body: { token: acInviteToken }, authFlow: true });
      } catch (err) {
        btn.disabled = false;
        if (err.status === 404) { acInviteToken = null; acShow("bad_link"); return; }
        if (err.status === 401) { state.me = null; acShow("invite"); return; }   // oturum bu arada düştü
        acShow("link_confirm", { err: err.status === 403 ? t("auth.err_invite_other_email") : err.message });
        return;
      }
      acInviteToken = null;
      // Yeni grup "gruplarım"a eklenmiş olabilir → /auth/me tazelenir.
      try { await acAfterLogin(); } catch (err) { acShow("fatal", { err: err.message }); return; }
      toast(t("auth.link_done"), "ok");
    }
  });

  // ── Sistem profili (GÖREV 39 §6, 2. tur; sınıf öneki sp-) ─────
  // TEK giriş noktası openSystemProfile(profileId). Grup BAĞIMSIZDIR: /profiles
  // uçları X-Group taşımaz (api() AC_GROUPLESS), grup değişimi içeriği değiştirmez.
  // Rating'ler gruplar arasında ASLA toplanmaz/ortalanmaz: her grubun puanı
  // yalnız kendi kartında durur; kaidedeki toplamlar rating DIŞIdır (totals).
  // Görsel dil TÜRETİLMİŞTİR, kopya render yoktur:
  //   başlık kartı → grup profilinin p2- kalıbı (p2-head / p2-tile / p2-fig),
  //     vitrin rozetleri başlık kartının içindeki bantta,
  //   rozetler → badgeCard (pb- madalyon kartı) + openBadgeTip,
  //   ince maç kartı → Geçmiş'in portre/rol/KDA/delta parçaları + mbItemsHtml (build),
  //   açılan detay → matchDetailHtml + bindBuildTips (maç detay ekranının kendisi).
  const SP_PAGE = 20;
  const SP_SHOWCASE_MAX = 6;
  // Süzgeç + sıralama (madde 6): yalnız bellekte; profil değişince sıfırlanır,
  // sayfa yenilemesinde saklanmaz. q = mevcut liste/imlecin ÜRETİLDİĞİ sorgu
  // eki — "Daha fazla" imleci HER ZAMAN onunla gönderir (imleç süzgece bağlıdır).
  // Süzgeç penceresi ortak bileşendir (mf-, bkz. 2b0); sp onun durum sahibidir.
  const sp = {
    id: null, prof: null, items: [], next: null, more: false, pinItem: null,
    open: new Map(),      // açık kartlar: "grup/maç" → { stat, err, note }
    details: new Map(),   // maç detayı önbelleği: "grup/maç" → GET /profiles/{id}/matches/{g}/{m}
    editing: false, draft: null, pool: null, poolErr: "", busy: false,
    f: mfDefaultFilters(), q: "", total: null, seq: 0, listBusy: false, fErr: "", timer: null,
  };
  const spMf = mfCreate({ px: "spf", root: "#sysprofile-body", st: () => sp, refetch: () => spRefetch() });
  const spKey = (g, id) => g + "/" + id;
  const spIsOwn = () => !!(state.me && sp.prof && state.me.profile_id === sp.prof.profile_id);

  function openSystemProfile(profileId, fromNav) {
    if (profileId == null) return;
    const from = fromNav ? null : currentView;
    // Geri zinciri: profilden profile (ağ) ve grup profilinden geçişte terk edilen
    // görünümün TAM bağlamı yığına konur; sol panelden açılış zinciri sıfırlar.
    if (from === "sysprofile") pushBack(sysFrame());
    else if (from === "profile") pushBack(profileFrame());
    else clearBack();
    // Yanan sekme: sistem profilleri arasında gezinirken kök korunur.
    if (from !== "sysprofile") state.sysProfileTab = from;
    state.sysProfileFrom = from;
    state.sysProfileId = Number(profileId);
    showView("sysprofile");
  }
  $("#btn-sysprofile-back").addEventListener("click", () => {
    const from = state.sysProfileFrom;
    if (from === "sysprofile") { goBack("sysprofile", "balance"); return; }
    if (from === "profile") { goBack("profile", "leaderboard"); return; }
    clearBack();
    showView(from || "balance");
  });

  function spResetFor(id) {
    clearTimeout(sp.timer);
    Object.assign(sp, {
      id, prof: null, items: [], next: null, more: false, pinItem: null,
      open: new Map(), details: new Map(), editing: false, draft: null, pool: null, poolErr: "",
      f: mfDefaultFilters(), q: "", total: null, seq: sp.seq + 1, listBusy: false, fErr: "", timer: null,
    });
    mfClose(spMf, false);   // yeni profil: pencere kapalı başlar
  }

  async function loadSysProfile(force) {
    const back = $("#btn-sysprofile-back");
    const from = state.sysProfileFrom;
    back.hidden = !from;
    if (from) back.textContent = from === "profile" ? t("common.back_profile") : backLabel(from);
    closeBuildTip();
    closeBadgeTip();
    const box = $("#sysprofile-body");
    const id = state.sysProfileId;
    if (id == null) {
      box.innerHTML = `<p class="empty">${esc(t("sysprofile.none"))}</p>`;
      return;
    }
    // Aynı profil yeniden çiziliyorsa (dil değişimi) açık kartlar korunur.
    if (sp.id !== id || !sp.prof || force) {
      spResetFor(id);
      box.innerHTML = `<p class="empty">${esc(t("common.loading"))}</p>`;
      let prof, page;
      try {
        [prof, page] = await Promise.all([
          api(`/profiles/${id}`),
          api(`/profiles/${id}/matches?limit=${SP_PAGE}`),
          loadAssets(),
        ]);
      } catch (e) {
        if (state.sysProfileId !== id) return;
        sp.id = null;
        box.innerHTML = `<p class="empty">${esc(e.status === 404 ? t("sysprofile.not_found") : e.message)}</p>`;
        if (e.status === 404) return;
        throw e;
      }
      if (state.sysProfileId !== id || currentView !== "sysprofile") return;
      sp.prof = prof;
      sp.items = (page && page.items) || [];
      sp.next = (page && page.next) || null;
      sp.total = page && typeof page.total === "number" ? page.total : null;
    }
    spRender();
    spLoadPinned();
  }

  // ── Kaide: ad, Riot ID'ler, rating DIŞI toplamlar ─────────────
  function spHeroHtml(p) {
    const tot = p.totals || {};
    const played = tot.matches_played || 0;
    const wins = Number(tot.wins) || 0, losses = Number(tot.losses) || 0;
    const k = tot.kda;
    const own = spIsOwn();
    const tile = (label, value, sub, cls) =>
      `<div class="p2-tile${cls ? " " + cls : ""}"><span class="k2-lbl">${label}</span>` +
      `<span class="p2-tv">${value}</span><span class="p2-ts">${sub || ""}</span></div>`;
    const wr = played ? Math.round((wins / played) * 100) : null;
    const champs = (tot.top_champions || []).map(c =>
      `<li class="sp-champ">${ddIconHtml(champIconSrc(c.champion), champPh(c.champion), "champ")}` +
      `<span class="sp-champ-nm">${esc(c.champion)}</span>` +
      `<span class="sp-champ-n">${esc(t("sysprofile.champ_line", { n: c.games, w: c.wins }))}</span></li>`).join("");
    // Vitrin: en çok 6 rozet, başlık kartının içinde tam genişlik bir bant.
    const sc = p.showcase || {};
    const badges = (sc.badges || []).filter(b => b && BADGE_KEYS.indexOf(b.key) !== -1);
    const editBtn = own && !sp.editing
      ? `<button type="button" class="cp-btn sp-edit" data-sp="edit">${esc(t("sysprofile.edit_btn"))}</button>` : "";
    const band = badges.length || own
      ? `<div class="sp2-band"><div class="sp2-band-hd"><span class="k2-lbl">${esc(t("sysprofile.showcase_title"))}</span>${editBtn}</div>` +
        (badges.length
          ? `<div class="pb-plinth sp-badges sp2-plinth" data-badges="shown">${badges.map((b, i) => spBadgeCellHtml(b, i)).join("")}</div>`
          : `<p class="ps-empty">${esc(t("sysprofile.showcase_empty_own"))}</p>`) + `</div>`
      : "";
    return `<header class="p2-head sp2-head">
        <div class="p2-top">
          <div class="p2-id">
            <span class="k2-lbl">${esc(t("sysprofile.kicker"))}</span>
            <h2 class="p2-name${own ? " ac-me" : ""}">${esc(p.display_name || t("sysprofile.no_name"))}${own ? acMeSr() : ""}</h2>
            ${(p.riot_ids || []).length ? `<span class="p2-riot">${(p.riot_ids || []).map(esc).join(" · ")}</span>` : ""}
          </div>
          <p class="sp2-note">${esc(t("sysprofile.totals_note"))}</p>
        </div>
        ${band}
        <div class="p2-stats">
          ${tile(t("profile.nb_matches"), played ? String(played) : "—",
            played ? `<span class="k2-g">${t("profile.p2_wins", { n: wins })}</span> · <span class="k2-m">${t("profile.p2_losses", { n: losses })}</span>` : "")}
          ${tile(t("profile.nb_winrate"), wr != null ? t("common.percent", { n: wr }) : "—",
            wr != null ? `<span class="p2-bar" aria-hidden="true"><i style="width:${wr}%"></i></span>` : "")}
          ${tile(t("profile.card_kda"), k ? num2(k.ratio) : "—", k ? `${num1(k.k)} / ${num1(k.d)} / ${num1(k.a)}` : "")}
          ${champs ? `<div class="p2-tile sp2-wide"><span class="k2-lbl">${esc(t("sysprofile.top_champions"))}</span>` +
            `<ul class="sp-champ-list">${champs}</ul></div>` : ""}
        </div>
      </header>`;
  }

  // ── Grup kartları: sıra, puan, maç, G/M, KDA — rating yalnız kendi kartında ──
  const spCanEnter = (g) => !!(state.me && (state.me.groups || []).some(x => x.name === g.name));
  function spGroupCardHtml(g, i) {
    const k = g.kda;
    const r = g.rating || {};
    const inner =
      `<span class="sp-g-top"><span class="sp-g-lbl">${esc(g.label || g.name)}</span>` +
      `<span class="sp-g-nm">${esc(g.display_name || "")}</span></span>` +
      `<span class="p2-figs"><span class="p2-fig p2-fig-score"><b>${typeof r.score === "number" ? fmtRating(r.score) : "—"}</b>` +
      `<span class="k2-lbl">${esc(t("common.points_word"))}</span></span>` +
      `<span class="p2-fig p2-fig-rank"><b>#${g.rank == null ? "—" : g.rank}<small> / ${g.of == null ? "—" : g.of}</small></b>` +
      `<span class="k2-lbl">${esc(t("profile.p2_rank"))}</span></span></span>` +
      `<span class="sp-g-meta">${esc(t("common.n_matches", { n: g.matches_played || 0 }))} · ` +
      `<span class="k2-g">${Number(g.wins) || 0}</span>/<span class="k2-m">${Number(g.losses) || 0}</span> · ` +
      `${esc(t("profile.card_kda"))} ${k ? `${num2(k.ratio)} <small>${num1(k.k)}/${num1(k.d)}/${num1(k.a)}</small>` : "—"}</span>`;
    // İzleyen o grubun üyesiyse kart o grubun oyuncu profiline götürür; değilse tıklanamaz.
    return spCanEnter(g)
      ? `<button type="button" class="sp-gcard sp-gcard-btn" data-sp="group" data-i="${i}"` +
        ` title="${esc(t("sysprofile.group_open", { group: g.label || g.name }))}">${inner}</button>`
      : `<div class="sp-gcard">${inner}<span class="sp-g-lock">${esc(t("sysprofile.group_not_member"))}</span></div>`;
  }
  function spGroupsHtml(p) {
    const gs = p.groups || [];
    return `<section class="k2-sec"><div class="k2-sec-hd"><h3>${esc(t("sysprofile.groups_title"))}</h3>` +
      `<span class="k2-note">${esc(t("sysprofile.groups_note"))}</span></div>` +
      (gs.length ? `<div class="sp-groups">${gs.map(spGroupCardHtml).join("")}</div>`
        : `<p class="ps-empty">${esc(t("sysprofile.groups_empty"))}</p>`) + `</section>`;
  }
  function spOpenGroup(g) {
    if (!g || !spCanEnter(g) || g.player_id == null) return;
    // Aynı gruptaysak yenileme gerekmez; başka grupsa TAM yenileme (GÖREV 37 kuralı)
    // ve yenilemeden sonra o oyuncunun grup profili açılır.
    if (g.name === state.group) { openProfile(Number(g.player_id), "sysprofile"); return; }
    reloadForGroupChange(g.name, "#oyuncu=" + Number(g.player_id));
  }

  // ── Vitrin: sergilenen rozetler (hangi gruptan) + sabitlenen maç ──
  // Rozet "en iyi maç" çipi burada GÖSTERİLMEZ: çip seçili grubun maç ucuna gider,
  // rozet başka gruptan olabilir.
  const spBadgeView = (b) => Object.assign({}, b, { best_match_id: null });
  function spBadgeCellHtml(b, i, attrs) {
    return `<div class="sp-badge"${attrs || ""} data-i="${i}">${badgeCard(spBadgeView(b))}` +
      `<span class="sp-badge-grp">${esc(b.group_label || b.group || "")}</span></div>`;
  }
  // Profil kalıbı: vitrin rozetleri başlık kartındadır (spHeroHtml). Burada yalnız
  // düzenleyici (açıksa) ve sabitlenen maç bölümünün yeri kalır.
  function spShowcaseHtml(p) {
    const ed = sp.editing
      ? `<section class="k2-sec"><div class="k2-sec-hd"><h3>${esc(t("sysprofile.edit_btn"))}</h3></div>${spEditorHtml()}</section>` : "";
    return ed + `<section class="k2-sec" id="sp-pinned" hidden></section>`;
  }

  function spRenderPinned() {
    const box = $("#sp-pinned");
    if (!box) return;
    const pm = sp.prof && sp.prof.showcase && sp.prof.showcase.pinned_match;
    if (!pm || !sp.pinItem) { box.innerHTML = ""; box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = `<div class="k2-sec-hd"><h3>${esc(t("sysprofile.pinned_title"))}</h3></div>` +
      `<ul class="mr-list">${spCardHtml(sp.pinItem, "pin")}</ul>`;
    spAfterRender(box);
  }

  async function spLoadPinned() {
    const pm = sp.prof && sp.prof.showcase && sp.prof.showcase.pinned_match;
    sp.pinItem = null;
    if (pm) {
      sp.pinItem = sp.items.find(x => x.group === pm.group && x.match_id === pm.match_id) || null;
      if (!sp.pinItem) {
        const id = sp.id;
        try {
          const m = await spFetchDetail(pm.group, pm.match_id);
          if (sp.id !== id) return;
          sp.pinItem = spItemFromMatch(pm.group, m);
        } catch { sp.pinItem = null; }
      }
    }
    if (currentView === "sysprofile") spRenderPinned();
  }

  // Sabitlenen maç listenin yüklü sayfasında yoksa ince kartı maç detayından türetilir
  // (profil sahibinin katılımcı satırı; delta tanımı contract §6 ile aynı).
  function spItemFromMatch(group, m) {
    const me = (m.participants || []).find(x => x.profile_id === sp.prof.profile_id);
    if (!me) return null;
    const g = (sp.prof.groups || []).find(x => x.name === group);
    const rc = me.rating_change;
    const hasRc = m.status !== "roulette" && rc && rc.score_after != null && rc.score_before != null;
    return {
      group, group_label: g ? g.label : group, match_id: m.id, played_at: m.played_at,
      duration_s: m.duration_s, status: m.status, won: m.winner_team === me.team, team: me.team,
      position: me.position, champion: me.champion, items: me.items, stats: me.stats,
      rating_change: hasRc ? { score_before: rc.score_before, score_after: rc.score_after,
        delta: Math.round((rc.score_after - rc.score_before) * 100) / 100 } : null,
      // Liste öğesindeki "on oyuncu" alanları (§6) detaydan aynı şekilde türetilir.
      winner_team: m.winner_team,
      participants: (m.participants || []).map(x => ({
        player_id: x.player_id, profile_id: x.profile_id == null ? null : x.profile_id,
        display_name: x.display_name, team: x.team, champion: x.champion, position: x.position,
      })),
    };
  }

  // ── Vitrin düzenleyicisi (yalnız KENDİ profilinde) ─────────────
  // Rozet havuzu: hesabın her grup kartı için o grubun rozet ucu, KENDİ X-Group'uyla
  // (GET /players/{id}/badges). Yalnız kazanılmış rozetler (count > 0) seçilebilir.
  async function spLoadPool() {
    const id = sp.id;
    sp.pool = null;
    sp.poolErr = "";
    const cards = (sp.prof.groups || []).filter(g => g.player_id != null);
    const byKey = new Map();
    try {
      const rows = await Promise.all(cards.map(g =>
        api(`/players/${Number(g.player_id)}/badges`, { group: g.name })
          .then(r => ({ g, list: (r && r.badges) || [] }))));
      for (const { g, list } of rows) {
        for (const b of list) {
          if (!b || BADGE_KEYS.indexOf(b.key) === -1 || badgeLocked(b)) continue;
          const k = spKey(g.name, b.key);
          const prev = byKey.get(k);
          // Aynı grupta iki Riot hesabı: daha çok kazanılmış kayıt temsil eder.
          if (!prev || Number(b.count) > Number(prev.count)) {
            byKey.set(k, Object.assign({}, b, { group: g.name, group_label: g.label || g.name }));
          }
        }
      }
    } catch (e) {
      if (sp.id === id) sp.poolErr = e.message;
    }
    if (sp.id !== id) return;
    sp.pool = [...byKey.values()].sort((a, b) =>
      a.group_label.localeCompare(b.group_label, window.I18n.getLang()) ||
      BADGE_KEYS.indexOf(a.key) - BADGE_KEYS.indexOf(b.key));
    if (sp.editing && currentView === "sysprofile") spRender();
  }

  const spDraftHas = (g, key) => sp.draft.some(x => x.group === g && x.badge === key);
  function spEditorHtml() {
    const n = sp.draft.length;
    let body;
    if (sp.poolErr) body = `<p class="ac-err" role="alert">${esc(sp.poolErr)}</p>`;
    else if (!sp.pool) body = `<p class="ps-empty">${esc(t("common.loading"))}</p>`;
    else if (!sp.pool.length) body = `<p class="ps-empty">${esc(t("sysprofile.pool_empty"))}</p>`;
    else {
      body = `<div class="pb-grid sp-badges sp-pool" data-badges="pool">` + sp.pool.map((b, i) => {
        const on = spDraftHas(b.group, b.key);
        const full = !on && n >= SP_SHOWCASE_MAX;
        return spBadgeCellHtml(b, i, ` data-on="${on ? 1 : 0}"`).replace(
          `<span class="sp-badge-grp">`,
          `<button type="button" class="sp-pick${on ? " on" : ""}" data-sp="pick" data-i="${i}"` +
          ` aria-pressed="${on}"${full ? " disabled" : ""}>${esc(t(on ? "sysprofile.pick_on" : "sysprofile.pick_off"))}</button>` +
          `<span class="sp-badge-grp">`);
      }).join("") + `</div>`;
    }
    return `<div class="sp-editor">
        <p class="sp-ed-hint">${esc(t("sysprofile.edit_hint", { max: SP_SHOWCASE_MAX }))}</p>
        <p class="cp-count" role="status">${esc(t("sysprofile.picked", { n, max: SP_SHOWCASE_MAX }))}</p>
        ${body}
        <div class="sp-ed-act">
          <button type="button" class="cp-btn cm-primary" data-sp="save"${sp.busy ? " disabled" : ""}>${esc(t("sysprofile.save_btn"))}</button>
          <button type="button" class="cp-btn" data-sp="cancel">${esc(t("sysprofile.cancel_btn"))}</button>
        </div>
      </div>`;
  }

  const spCurrentBadges = () => ((sp.prof.showcase || {}).badges || [])
    .map(b => ({ group: b.group, badge: b.key }));
  const spCurrentPin = () => (sp.prof.showcase || {}).pinned_match || null;

  // Vitrin kaydı: PUT tüm vitrini yazar → rozetler ya da sabit maç değişince
  // diğer yarı mevcut değeriyle gönderilir. 422'de backend detail'i gösterilir.
  async function spSaveShowcase(badges, pinned) {
    sp.busy = true;
    try {
      await api("/profiles/me/showcase", { method: "PUT", body: { badges, pinned_match: pinned } });
      const prof = await api(`/profiles/${sp.id}`);
      sp.prof = prof;
      return true;
    } catch (e) {
      toast(e.message);
      return false;
    } finally {
      sp.busy = false;
    }
  }

  // ── Birleşik maç geçmişi: ortak maç satırı (mr-) + satır içinde açılan TAM detay ──
  // Satırı matchRowHtml çizer (arayüz turu 2026-12-04); pov profil sahibidir.
  // Liste öğesi katılımcı taşımadığı için oyuncu sütunları ve öldürmeye katılım
  // burada çizilmez. "Sabitle" düğmesi bilgi sütununa ek olarak girer.
  function spCardHtml(it, where) {
    const key = spKey(it.group, it.match_id);
    const open = sp.open.get(key);
    const pm = spCurrentPin();
    const pinned = !!(pm && pm.group === it.group && pm.match_id === it.match_id);
    const pinBtn = spIsOwn() && where !== "pin"
      ? `<button type="button" class="sp-pin${pinned ? " on" : ""}" data-sp="pin" data-key="${esc(key)}"` +
        ` title="${esc(t(pinned ? "sysprofile.unpin_btn" : "sysprofile.pin_btn"))}" aria-pressed="${pinned}">${esc(t(pinned ? "sysprofile.unpin_btn" : "sysprofile.pin_btn"))}</button>` : "";
    return matchRowHtml(mrFromProfileItem(it, sp.prof ? sp.prof.profile_id : null), {
      open: !!open, panelId: `sp-d-${where}-${it.group}-${Number(it.match_id)}`,
      detailHtml: open ? spDetailHtml(it, open) : "", extraHtml: pinBtn,
      names: "profile", isMe: spIsMeProfile,
    });
  }
  const spIsMeProfile = (pid) => !!(state.me && state.me.profile_id != null && Number(pid) === Number(state.me.profile_id));

  function spDetailHtml(it, o) {
    const m = sp.details.get(spKey(it.group, it.match_id));
    if (o.err) return `<p class="ps-empty">${esc(o.err)}</p>`;
    if (!m) return `<p class="ps-empty">${esc(t("common.loading"))}</p>`;
    // Maç başka bir grubundur: ad düğmeleri SİSTEM profiline gider (mdCtx).
    mdCtx = {
      profiles: new Map((m.participants || []).map(x => [x.player_id, x.profile_id == null ? null : x.profile_id])),
      me: state.me ? state.me.profile_id : null,
    };
    try {
      return matchDetailHtml(m, o.stat) +
        (o.note ? `<p class="sp-note" role="status">${esc(o.note)}</p>` : `<p class="sp-note" role="status"></p>`);
    } finally {
      mdCtx = null;
    }
  }

  // Liste gövdesi (#sp-hlist): süzgeç değişince YALNIZ bu kısım yeniden çizilir;
  // süzgeç çubuğu yerinde kalır (odak ve yazılan metin kaybolmaz).
  function spListHtml() {
    const list = sp.items.length
      ? `<ul class="mr-list">${sp.items.map(it => spCardHtml(it, "list")).join("")}</ul>`
      : mfFiltersActive(sp.f)
        ? mfEmptyHtml()
        : `<p class="ps-empty">${esc(t("sysprofile.history_empty"))}</p>`;
    const more = sp.next
      ? `<button type="button" class="cp-btn sp-more" data-sp="more"${sp.more || sp.listBusy ? " disabled" : ""}>` +
        `${esc(t(sp.more ? "common.loading" : "sysprofile.more_btn"))}</button>` : "";
    return list + more;
  }

  function spHistoryHtml() {
    return `<section class="k2-sec" id="sp-history"><div class="k2-sec-hd mf-hd"><div class="mf-title"><h3>${esc(t("sysprofile.history_title"))}</h3>` +
      `<span class="k2-note">${esc(t("sysprofile.history_note"))}</span></div>${mfHeadHtml(spMf)}</div>${mfChipsHtml(spMf)}` +
      `<div id="sp-hlist" class="mf-list${sp.listBusy ? " mf-busy" : ""}"${sp.listBusy ? ' aria-busy="true"' : ""}>${spListHtml()}</div></section>`;
  }

  // ── Süzme ve sıralama (madde 6; auth_contract §6 "Süzme ve sıralama") ──
  // Süzme/sıralama SUNUCUDADIR: değişiklik → liste baştan çekilir (imleç
  // sıfırlanır). Denetimler ortak süzgeç penceresindedir (mf-, bkz. 2b0);
  // başlık/pencere yeniden KURULMAZ (mfSync), yalnız liste çizilir.
  function spRenderList() {
    const box = $("#sp-hlist");
    if (!box) return;
    closeBuildTip();
    box.classList.toggle("mf-busy", sp.listBusy);
    if (sp.listBusy) box.setAttribute("aria-busy", "true"); else box.removeAttribute("aria-busy");
    box.innerHTML = spListHtml();
    spAfterRender(box);
  }

  // Süzgeç/sıralama değişti → liste BAŞTAN çekilir. seq yarış korumasıdır:
  // yalnız SON isteğin yanıtı çizilir; yoldaki "Daha fazla" da düşer.
  async function spRefetch() {
    clearTimeout(sp.timer);
    sp.timer = null;
    const kda = mfKdaValue(sp.f.min_kda);
    if (kda.err) { sp.fErr = t("sysprofile.f_kda_invalid"); mfSync(spMf); return; }
    const id = sp.id;
    const seq = ++sp.seq;
    const q = mfQuery(Object.assign({}, sp.f, { min_kda: kda.v }));
    sp.fErr = "";
    sp.more = false;
    sp.listBusy = true;
    mfSync(spMf);
    spRenderList();
    let page;
    try {
      page = await api(`/profiles/${id}/matches?limit=${SP_PAGE}${q}`);
    } catch (e) {
      if (seq !== sp.seq || sp.id !== id) return;
      // 422 (geçersiz değer / imleç uyuşmazlığı): kısa hata, liste BOZULMAZ
      // (son başarılı sorgunun listesi ve imleci aynen kalır).
      sp.listBusy = false;
      sp.fErr = e.status === 422 ? t("sysprofile.f_invalid") : e.message;
      if (currentView === "sysprofile") { mfSync(spMf); spRenderList(); }
      return;
    }
    if (seq !== sp.seq || sp.id !== id) return;
    sp.items = (page && page.items) || [];
    sp.next = (page && page.next) || null;
    sp.total = page && typeof page.total === "number" ? page.total : null;
    sp.q = q;
    sp.listBusy = false;
    if (currentView === "sysprofile") { mfSync(spMf); spRenderList(); }
  }

  function spAfterRender(root) {
    ddBindImages(root);
    badgeBindImages(root);
    bindBuildTips(root);
    spBindBadges(root);
  }

  function spRender() {
    const box = $("#sysprofile-body");
    if (!sp.prof) return;
    closeBuildTip();
    closeBadgeTip();
    box.innerHTML = spHeroHtml(sp.prof) +
      `<div class="k2-body sp-body">${spGroupsHtml(sp.prof)}${spShowcaseHtml(sp.prof)}${spHistoryHtml()}</div>`;
    spAfterRender(box);
    spRenderPinned();
  }

  // Tek kartın yeniden çizimi (aç/kapat, stat sekmesi): liste baştan kurulmaz,
  // klavye odağı kartın başlığına iade edilir.
  function spRerenderCard(key, focusSel) {
    document.querySelectorAll(`#sysprofile-body .mr-row[data-key="${CSS.escape(key)}"]`).forEach(li => {
      const where = li.closest("#sp-pinned") ? "pin" : "list";
      const it = where === "pin" ? sp.pinItem : sp.items.find(x => spKey(x.group, x.match_id) === key);
      if (!it) return;
      const hadFocus = li.contains(document.activeElement);
      const tmp = document.createElement("ul");
      tmp.innerHTML = spCardHtml(it, where);
      const fresh = tmp.firstElementChild;
      li.replaceWith(fresh);
      spAfterRender(fresh);
      if (hadFocus) {
        const target = (focusSel && fresh.querySelector(focusSel)) || fresh.querySelector(".mr-toggle");
        target.focus({ preventScroll: true });
      }
    });
  }

  function spFetchDetail(group, matchId) {
    const key = spKey(group, matchId);
    if (sp.details.has(key)) return Promise.resolve(sp.details.get(key));
    return api(`/profiles/${sp.id}/matches/${encodeURIComponent(group)}/${Number(matchId)}`)
      .then(m => { sp.details.set(key, m); return m; });
  }

  async function spToggle(key) {
    if (sp.open.has(key)) { sp.open.delete(key); spRerenderCard(key); return; }
    const [group, mid] = [key.slice(0, key.lastIndexOf("/")), Number(key.slice(key.lastIndexOf("/") + 1))];
    const o = { stat: MD_STATS[0].key, err: "", note: "" };
    sp.open.set(key, o);
    spRerenderCard(key);
    const id = sp.id;
    try {
      await spFetchDetail(group, mid);
    } catch (e) {
      o.err = e.status === 404 ? t("sysprofile.match_gone") : e.message;
    }
    if (sp.id === id && sp.open.get(key) === o) spRerenderCard(key);
  }

  // İmleç, ÜRETİLDİĞİ sorguyla (sp.q) gönderilir — çubukta henüz uygulanmamış
  // bir değer olsa bile eski imleç yeni süzgeçle ASLA eşleşmez. Bu arada süzgeç
  // değişirse (seq artar) yanıt atılır.
  async function spMore(btn) {
    if (!sp.next || sp.more || sp.listBusy) return;
    sp.more = true;
    btn.disabled = true;
    btn.textContent = t("common.loading");
    const id = sp.id;
    const seq = sp.seq;
    try {
      const page = await api(`/profiles/${id}/matches?limit=${SP_PAGE}&before=${encodeURIComponent(sp.next)}${sp.q}`);
      if (sp.id !== id || seq !== sp.seq) return;
      sp.items = sp.items.concat((page && page.items) || []);
      sp.next = (page && page.next) || null;
      if (page && typeof page.total === "number") sp.total = page.total;
    } catch (e) {
      if (sp.id !== id || seq !== sp.seq) return;
      toast(e.message);
    } finally {
      if (seq === sp.seq) sp.more = false;
    }
    if (sp.id !== id || seq !== sp.seq || currentView !== "sysprofile") return;
    mfSync(spMf);
    spRenderList();
  }

  // Rozet baloncuğu: grup profilindeki openBadgeTip AYNEN kullanılır. Nadirlik
  // satırı (GET /badges kataloğu) SEÇİLİ grubundur, rozet başka gruptan olabilir →
  // baloncuk çizilirken katalog geçici olarak görünmez kılınır (satır düşer).
  function spOpenTip(card, b) {
    const saved = badgeCat;
    badgeCat = null;
    try { openBadgeTip(card, b); } finally { badgeCat = saved; }
  }
  function spBindBadges(root) {
    root.querySelectorAll(".sp-badges").forEach(grid => {
      const src = grid.dataset.badges === "pool" ? (sp.pool || [])
        : (((sp.prof || {}).showcase || {}).badges || []).filter(b => b && BADGE_KEYS.indexOf(b.key) !== -1);
      grid.querySelectorAll(".sp-badge").forEach(cell => {
        const card = cell.querySelector(".pb-card");
        const b = src[Number(cell.dataset.i)];
        if (!card || !b) return;
        const view = spBadgeView(b);
        card.addEventListener("mouseenter", () => spOpenTip(card, view));
        card.addEventListener("mouseleave", () => {
          if (badgeOpen === card && document.activeElement !== card) closeBadgeTip();
        });
        card.addEventListener("click", () => spOpenTip(card, view));
        card.addEventListener("focus", () => spOpenTip(card, view));
        card.addEventListener("blur", () => { if (badgeOpen === card) closeBadgeTip(); });
      });
    });
  }

  // ── Olay delegasyonu: kutu kalıcı → dinleyici TEK KEZ ─────────
  $("#sysprofile-body").addEventListener("click", async (e) => {
    // Süzgeç penceresi, etiketler ve boş durumdaki "Temizle" kendi dinleyicisinde (mfBind).
    if (e.target.closest(".mf, [data-mf]")) return;
    // Satırdaki oyuncu adı (on oyuncu, §6) → o hesabın sistem profili.
    const rowName = e.target.closest('[data-mr="sysprofile"]');
    if (rowName) {
      const pid = Number(rowName.dataset.profile);
      if (pid !== sp.id) openSystemProfile(pid);
      return;
    }
    // Açılan detayın içi: stat sekmesi ve oyuncu adı (→ o oyuncunun SİSTEM profili).
    const statBtn = e.target.closest(".mr-detail .md-statbtn");
    if (statBtn) {
      const li = statBtn.closest(".mr-row");
      const o = sp.open.get(li.dataset.key);
      if (o) {
        o.stat = statBtn.dataset.stat;
        spRerenderCard(li.dataset.key, `.md-statbtn[data-stat="${CSS.escape(o.stat)}"]`);
      }
      return;
    }
    const nameBtn = e.target.closest(".mr-detail .md-name-btn");
    if (nameBtn) {
      const li = nameBtn.closest(".mr-row");
      if (nameBtn.dataset.profile) { openSystemProfile(Number(nameBtn.dataset.profile)); return; }
      const o = sp.open.get(li.dataset.key);
      if (o) {
        // Ad, düğme metninden (şampiyon/KDA eki taşır) değil maçın katılımcı satırından okunur.
        const m = sp.details.get(li.dataset.key);
        const part = m && (m.participants || []).find(x => x.player_id === Number(nameBtn.dataset.player));
        o.note = t("sysprofile.not_registered_name", { name: part ? part.display_name : "?" });
        const note = li.querySelector(".sp-note");
        if (note) note.textContent = o.note;
      }
      return;
    }
    const btn = e.target.closest("[data-sp]");
    if (!btn) {
      // Maç satırı aç/kapa: ok düğmesi ya da satırın düğme dışı bir yeri.
      const key = mrToggleKey(e);
      if (key) spToggle(key);
      return;
    }
    if (btn.disabled) return;
    const act = btn.dataset.sp;
    if (act === "more") spMore(btn);
    else if (act === "group") spOpenGroup((sp.prof.groups || [])[Number(btn.dataset.i)]);
    else if (act === "edit") {
      sp.editing = true;
      sp.draft = spCurrentBadges();
      spRender();
      spLoadPool();
    } else if (act === "cancel") {
      sp.editing = false;
      sp.draft = null;
      spRender();
    } else if (act === "pick") {
      const b = (sp.pool || [])[Number(btn.dataset.i)];
      if (!b) return;
      if (spDraftHas(b.group, b.key)) sp.draft = sp.draft.filter(x => !(x.group === b.group && x.badge === b.key));
      else if (sp.draft.length < SP_SHOWCASE_MAX) sp.draft.push({ group: b.group, badge: b.key });
      spRender();
      const again = $(`#sysprofile-body .sp-pick[data-i="${Number(btn.dataset.i)}"]`);
      if (again) again.focus({ preventScroll: true });
    } else if (act === "save") {
      if (sp.busy) return;
      btn.disabled = true;
      if (await spSaveShowcase(sp.draft, spCurrentPin())) {
        sp.editing = false;
        sp.draft = null;
        toast(t("sysprofile.saved"), "ok");
      }
      if (currentView === "sysprofile") { spRender(); spLoadPinned(); }
    } else if (act === "pin") {
      if (sp.busy) return;
      const key = btn.dataset.key;
      const it = sp.items.find(x => spKey(x.group, x.match_id) === key);
      if (!it) return;
      const pm = spCurrentPin();
      const unpin = !!(pm && pm.group === it.group && pm.match_id === it.match_id);
      btn.disabled = true;
      const ok = await spSaveShowcase(spCurrentBadges(),
        unpin ? null : { group: it.group, match_id: it.match_id });
      if (ok) toast(t(unpin ? "sysprofile.unpinned" : "sysprofile.pinned"), "ok");
      if (currentView === "sysprofile") { spRender(); spLoadPinned(); }
    }
  });

  // Grup profilindeki "Sistem profili" düğmesi (§5.3): profile_id null ise
  // görünür ama AÇILMAZ, "henüz kayıt olmadı" uyarısı çıkar.
  // Madde 5.b (2026-12-04): yazı yerine özgün SİMGE — pirinç çerçeveli altıgen
  // arma içinde kişi silueti (satır içi SVG, currentColor; oyun varlığı değil).
  // Erişilebilir ad aria-label + title'da aynen durur (account.sysprofile_btn).
  const AC_SYSPROF_ICON =
    `<svg class="ac-sysprof-ico" viewBox="0 0 24 24" aria-hidden="true" focusable="false">` +
    `<path d="M12 1.8 20.8 6.9v10.2L12 22.2 3.2 17.1V6.9Z" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>` +
    `<path d="M12 4.6 18.4 8.3v7.4L12 19.4 5.6 15.7V8.3Z" fill="currentColor" opacity="0.14"/>` +
    `<circle cx="12" cy="9.9" r="2.7" fill="currentColor"/>` +
    `<path d="M7.4 16.6c.8-2.4 2.6-3.6 4.6-3.6s3.8 1.2 4.6 3.6" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/>` +
    `</svg>`;
  function acSysProfileBtnHtml(pid) {
    const has = pid != null;
    const label = esc(t("account.sysprofile_btn"));
    return `<div class="ac-sysprof"><button type="button" class="ac-sysprof-btn${has ? "" : " ac-off"}"` +
      (has ? ` data-profile="${Number(pid)}"` : ` aria-disabled="true"`) +
      ` aria-label="${label}" title="${label}">${AC_SYSPROF_ICON}</button>` +
      `</div>`;
  }
  function acBindSysProfileBtn(box) {
    const btn = box.querySelector(".ac-sysprof-btn");
    if (!btn) return;
    btn.addEventListener("click", () => {
      if (btn.dataset.profile) { openSystemProfile(Number(btn.dataset.profile)); return; }
      toast(t("account.not_registered"), "warn");  // başlık düzenini bozmaz (sayfanın bildirim kutusu)
    });
  }

  // ── Hesabım ───────────────────────────────────────────────────
  const acc = { sessions: null, err: "" };

  function accSessionsHtml() {
    if (acc.err) return `<p class="ac-err" role="alert">${esc(acc.err)}</p>`;
    if (!acc.sessions) return acDesc("common.loading");
    if (!acc.sessions.length) return acDesc("account.sessions_empty");
    return `<ul class="ac-list">` + acc.sessions.map(s =>
      `<li class="ac-row${s.current ? " ac-row-cur" : ""}">
         <div class="ac-row-main">
           <span class="ac-st">${esc(t(s.kind === "device" ? "account.kind_device" : "account.kind_web"))}</span>
           <span class="ac-row-nm">${esc(s.label || t("account.label_none"))}</span>
           ${s.current ? `<span class="ac-me-tag">${esc(t("account.session_current"))}</span>` : ""}
         </div>
         <div class="ac-row-sub">${esc(t("account.session_meta",
           { seen: fmtDate(s.last_seen_at), created: fmtDate(s.created_at) }))}</div>
         ${s.current ? "" : `<button type="button" class="cp-btn cp-danger ac-row-btn" data-acc="revoke"` +
           ` data-id="${Number(s.id)}">${esc(t("account.revoke_btn"))}</button>`}
       </li>`).join("") + `</ul>`;
  }

  function accHtml() {
    const me = state.me;
    // Parola yöneticileri için gizli kullanıcı adı alanı (autocomplete=username).
    const user = `<input type="email" name="username" autocomplete="username" value="${esc(me.email)}" hidden readonly>`;
    const riot = (me.links || []).map(l => esc(l.riot_id || l.puuid)).join("<br>") || "—";
    return `<section class="ac-sec">
        <h2 class="ac-sec-title">${esc(t("account.sec_account"))}</h2>
        <dl class="ac-dl">
          <dt>${esc(t("auth.email"))}</dt><dd>${esc(me.email)}${me.is_sysadmin
            ? ` <span class="ac-st ac-st-reg">${esc(t("account.sysadmin_badge"))}</span>` : ""}</dd>
          <dt>${esc(t("account.riot_ids"))}</dt><dd>${riot}</dd>
        </dl>
      </section>
      <section class="ac-sec">
        <h2 class="ac-sec-title">${esc(t("dl.title"))}</h2>
        <div class="acc-dl-slot"></div>
      </section>
      <section class="ac-sec">
        <h2 class="ac-sec-title">${esc(t("account.sec_sessions"))}</h2>
        ${acDesc("account.sessions_desc")}
        <div id="acc-sessions">${accSessionsHtml()}</div>
      </section>
      <section class="ac-sec">
        <h2 class="ac-sec-title">${esc(t("account.sec_password"))}</h2>
        <form id="acc-pw" class="ac-form" novalidate>${user}
          ${acInput("acc-pw-cur", "account.current_password", `type="password" name="current-password" autocomplete="current-password" maxlength="128" required`)}
          ${acInput("acc-pw-new", "auth.new_password", `type="password" name="new-password" autocomplete="new-password" maxlength="128" required`)}
          ${acInput("acc-pw-new2", "auth.new_password2", `type="password" name="new-password-2" autocomplete="new-password" maxlength="128" required`)}
          <p class="ac-err" role="alert" hidden></p>
          <button type="submit" class="btn-primary ac-submit">${esc(t("account.password_btn"))}</button>
        </form>
      </section>
      <section class="ac-sec">
        <h2 class="ac-sec-title">${esc(t("account.sec_logout"))}</h2>
        <button type="button" class="cp-btn" data-acc="logout">${esc(t("account.logout_btn"))}</button>
      </section>
      <section class="ac-sec ac-sec-danger">
        <h2 class="ac-sec-title">${esc(t("account.sec_delete"))}</h2>
        ${acDesc("account.delete_desc")}
        <button type="button" class="cp-btn cp-danger" data-acc="del-open" aria-expanded="false"
                aria-controls="acc-del">${esc(t("account.delete_open_btn"))}</button>
        <form id="acc-del" class="ac-form ac-del" novalidate hidden>${user}
          <p class="ac-warn">${esc(t("account.delete_warn"))}</p>
          ${acInput("acc-del-pw", "auth.password", `type="password" name="password" autocomplete="current-password" maxlength="128" required`)}
          <label class="ac-check"><input type="checkbox" id="acc-del-ok"> <span>${esc(t("account.delete_check"))}</span></label>
          <p class="ac-err" role="alert" hidden></p>
          <div class="ac-links-row">
            <button type="submit" class="cp-btn cp-danger ac-del-btn">${esc(t("account.delete_btn"))}</button>
            <button type="button" class="ac-link" data-acc="del-cancel">${esc(t("account.delete_cancel"))}</button>
          </div>
        </form>
      </section>`;
  }

  async function accLoadSessions() {
    try { acc.sessions = await api("/auth/sessions"); acc.err = ""; }
    catch (e) { acc.sessions = null; acc.err = e.message; }
    const box = $("#acc-sessions");
    if (box && currentView === "account") box.innerHTML = accSessionsHtml();
  }

  async function loadAccount() {
    const box = $("#account-body");
    if (!state.me) return;
    acc.sessions = null;
    acc.err = "";
    box.innerHTML = accHtml();
    dlRender(box.querySelector(".acc-dl-slot"));
    acBindForm(box.querySelector("#acc-pw"), async () => {
      const cur = $("#acc-pw-cur").value, pw = $("#acc-pw-new").value;
      if (!cur) acFail(t("auth.err_required"));
      acCheckNewPassword(pw, $("#acc-pw-new2").value);
      try {
        await api("/auth/password/change",
          { method: "POST", body: { current_password: cur, new_password: pw } });
      } catch (e) {
        acFail(e.status === 403 ? t("account.err_current_password") : e.message);
      }
      box.querySelector("#acc-pw").reset();
      toast(t("account.password_done"), "ok");
    });
    acBindForm(box.querySelector("#acc-del"), async () => {
      const pw = $("#acc-del-pw").value;
      if (!pw) acFail(t("auth.err_required"));
      if (!$("#acc-del-ok").checked) acFail(t("account.delete_need_check"));
      try {
        await api("/auth/account", { method: "DELETE", body: { password: pw } });
      } catch (e) {
        acFail(e.status === 403 ? t("account.err_current_password") : e.message);
      }
      state.me = null;
      acShow("login", { notice: t("account.deleted_notice") });
    });
    await accLoadSessions();
  }

  $("#account-body").addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-acc]");
    if (!btn || btn.disabled) return;
    const act = btn.dataset.acc;
    if (act === "logout") { acLogout(); return; }
    if (act === "del-open" || act === "del-cancel") {
      const form = $("#acc-del");
      const open = act === "del-open";
      form.hidden = !open;
      $('[data-acc="del-open"]').setAttribute("aria-expanded", String(open));
      if (open) $("#acc-del-pw").focus();
      else { form.reset(); form.querySelector(".ac-err").hidden = true; }
      return;
    }
    if (act === "revoke") {
      const s = (acc.sessions || []).find(x => x.id === Number(btn.dataset.id));
      if (!s || !confirm(t("account.revoke_confirm", { label: s.label || t("account.label_none") }))) return;
      btn.disabled = true;
      try {
        await api(`/auth/sessions/${Number(s.id)}`, { method: "DELETE" });
        toast(t("account.revoke_done"), "ok");
      } catch (err) {
        btn.disabled = false;
        toast(err.message);
        return;
      }
      await accLoadSessions();
    }
  });

  // ── Dil (GÖREV 6) ─────────────────────────────────────────────
  // Panelin alt bloğundaki düğme (GÖREV 17'de sağ üstten taşındı) hedef dili
  // gösterir (sözlük değeri: tr'de "EN", en'de "TR");
  // apply() data-i18n taşıdığı için metni de kendiliğinden günceller.
  $("#btn-lang").addEventListener("click", () =>
    window.I18n.setLang(window.I18n.getLang() === "tr" ? "en" : "tr"));
  // Dil değişince: statik data-i18n düğümlerini core.js apply() zaten çevirdi;
  // JS'in kurduğu içerik aktif görünüm yeniden çizilerek tazelenir, sekmesiz
  // görünümlerin geri düğmeleri state'ten yeniden yazılır.
  $("#ac-lang").addEventListener("click", () =>
    window.I18n.setLang(window.I18n.getLang() === "tr" ? "en" : "tr"));
  window.I18n.subscribe(() => {
    // GÖREV 39: oturumsuz ekran açıksa o yeniden çizilir; uygulama hiç
    // başlamadıysa görünüm çizilmez (veri istekleri oturumsuz 401 alırdı).
    if (!$("#ac-screen").hidden) acRender();
    if (!acAppStarted) return;
    $("#btn-profile-back").textContent = backLabel(state.profileFrom);
    $("#btn-map-back").textContent = backLabel(state.mapFrom);
    showView(currentView);
  });

  // ── Başlangıç ─────────────────────────────────────────────────
  // GÖREV 39: önce oturum (GET /auth/me) — uygulama yalnız hesapla açılır.
  // Deep-link (#faq, #faq/<slug>) acEnterApp içinde çözülür.
  acBoot();
})();
