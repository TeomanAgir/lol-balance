# 30 — Web UI haritası (framework'süz)

Yazma izni: yalnız `webui/`. React/bundler/build zinciri ÖNERME (CLAUDE.md karar #5).

## Dosyalar
- `index.html` — tüm görünümlerin iskeleti (tek sayfa). GÖREV 17'den beri gezinme
  SOL PANELDİR (alt sekme çubuğu YOK): `#sb-app` flex kabuğu → `#sb-nav` (aside;
  marka + düz `.sb-item` listesi + alt blokta `#btn-lang`/`#btn-key`) + `#sb-scrim` +
  `.sb-content` (mobil `#sb-burger`'lı üst bar + `main`). <880px'te panel çekmecedir
  (`sb-open`/`body.sb-lock`, scrim/Esc kapatır, basit odak tuzağı app.js'te).
  Yeni gezinme metinleri `common.nav_aria`/`common.menu_btn`.
- `app.js` — tüm mantık. Görünümler: Sıralama (leaderboard; ada tık → profil),
  Maçlar (kartlar; "Rolleri düzenle" → PUT /positions; karta tık → maç detayı
  KS1: GLOBAL ölçekli karşılıklı barlar (statın en iyisi %100 + ⭐), koridor payı
  İBRESİ (%50 çentikli), TOPLAM'da bar yok — `MD_STATS`/`mdGlobalMax`/
  `mdGaugeHtml`/`openMatchDetail`; GÖREV 8+9), Dengele (normal + nemesis modu),
  Enler (haftalık kartlar + Nemesis bölümü; `TAB_OF`/`BACK_LABEL` detay-görünüm mekanizması),
  Harita (satır içi ~3KB özgün SVG, viewBox 0 0 100 100; HTML katmanında yüzde-konumlu
  baloncuk butonlar; `roleRanking`/`openRoleModal`). Profil: `openProfile` (+`esc()` XSS yardımcıcı).
- `style.css` — TEK global ad alanı: sınıf adları görünüm önekli seçilir
  (ders: global `.empty` çakışması iki kez yaşandı → `.hl-none`/`.rb-none`).
- `i18n/` — tr+en sözlükleri; `I18n.t()` + `data-i18n` kalıbı; dil düğmesi sağ üst,
  seçim localStorage'da; YENİ her metin iki sözlüğe de girer (CI'da pytest bütünlük testi).
- `mock_api.js` — backend'siz geliştirme; api_contract şekilleriyle senkron tutulur.
  GÖREV 34 senaryo bayrakları: `MOCK_META_EMPTY` / `MOCK_META_SOURCE_DOWN` /
  `MOCK_META_RUNNING` / `MOCK_META_GUARD_FAIL`.
- META + Eşleşme Optimizasyonu verisi (GÖREV 34): statik dosya DEĞİL, `api("/meta/tiers")` +
  `api("/meta/counters")` (`metaFetchDoc`, hata türü http/shape/network, 404 = yüklü veri yok).
  Kontrol Paneli 4. sekme "Meta" (`cm-` öneki, K2 Karşılaştırma): `cpMetaPaneHtml`,
  `cpMetaCheck` (dry_run) / `cpMetaApply(force)` / `cpMetaActivate`; refresh/activate sonrası
  `cpInvalidateCaches` meta önbelleklerini düşürür. Uyarı/gerekçe satırları `overflow-wrap:
  anywhere` taşır (360px taşma dersi, orkestratör doğrulaması 2026-10-05).
- Data Dragon varlık katmanı (GÖREV 14): `assets/ddragon/` (gitignore'lu, build-time
  vendoring) — `dd-` yardımcıları (tek yükleme, img hatasında 600ms tek retry,
  yer tutucu fallback; lazy-loading BİLEREK yok), BUILD sekmesi `mb-`, favori
  eşya kartı `fi-`.

## Konvansiyonlar
- API çağrıları `X-API-Key` ile; anahtar localStorage'da (modalla girilir), koda gömülmez.
- Sayı gösterimi 2 ondalık; sıralamayı backend verir, UI yeniden SIRALAMAZ.
- Yeni görünüm eklerken sol panele `.sb-item` satırı eklenir (dikey liste sayı
  kısıtını gevşetti; yine de mobil çekmecede taşma kontrol edilir). Tarihsel
  ≥320px alt-çubuk ölçüm kuralı tabbar'la birlikte emekli oldu (GÖREV 17).
- Doğrulama: worker kendi tarayıcı E2E'sini mock ile yapabilir; canlıya benzer doğrulamayı
  orkestratör scratchpad backend'i + Chrome ile koşar.

## Hesaplar (GÖREV 39 — `docs/auth_contract.md` §3, §4, §5, §7)
- Kimlik `lb_session` çerezindedir (HttpOnly — JS okuyamaz; `fetch` `credentials: "same-origin"`).
  `localStorage`'a kimlik bilgisi YAZILMAZ; eski `apiKey` kaydı temizlenir, `X-API-Key` HİÇ gönderilmez
  (geçersiz anahtar, oturum olsa bile 401 üretir).
- Her grup isteğinde `X-Group: main|<ad>`; GET dışı HER istekte `X-Requested-With: lol-balance`.
  `/auth/*`, `/sys/*`, `/profiles/*` `X-Group` istemez.
- Hata kodları: 401 oturum yok → giriş ekranı · 400 `X-Group` eksik · 404 grup yok · 403 üye değil
  ya da `X-Requested-With` eksik (detail'den ayırt edilir) · 429 `Retry-After`. Admin uçları:
  önce oturum, sonra `X-Admin-Key` (Kontrol Paneli şifresi aynen).
- Açılış: `GET /auth/me` → 401 ise yalnız giriş / davet (`#davet=<token>`) / sıfırlama
  (`#sifirla=<token>`) ekranları. Token URL parçasından okunur, hemen adres çubuğundan silinir
  (`history.replaceState`) ve uçlara GÖVDEDE gönderilir.
- Seçili grup değişince sayfa TAM yenilenir (GÖREV 37 kuralı; eski `reloadForKeyChange` deseni).
- `profile_id`: oyuncu nesnelerinde ve maç katılımcılarında; `/players/{id}/stats`'ta ÜST seviyede.
  `null` → "Bu oyuncu henüz kayıt olmadı".

## Yönetim katmanı (GÖREV 41 — `docs/admin_contract.md` §9)
- **Yönetim sekmesi** (eski Kontrol Paneli, `cp-`): şifre kapısı YOK; giriş `isGroupAdmin()`'e
  bağlı (`/auth/me` → `groups[].is_admin`). BÜTÜN admin işlemleri bu sayfadadır — başka ekrana
  admin'e özel düğme EKLENMEZ. Alt sekmeler: Onay, Reddedilenler, Maçlar, Oyuncular, Bakım, Meta,
  Engelleme başvurusu. Onay isteyen eylemler sayfa içi `cpAsk()` kullanır (yerel `confirm()` yok).
- **Geçmiş** `GET /matches?include_pending=1` okur (bu parametreyi YALNIZ Geçmiş kullanır);
  bekleyen kart/detay rating basmaz, detay `GET /submissions/{id}`.
- **Collector indir** kutusu: Sağlık görünümü + Hesabım; sürüm GitHub API'den (kimlik bilgisiz).
- **Süper yönetici paneli** `webui/superadmin/` (ayrı sayfa, aynı oturum): çekirdek `core.js`
  (`window.SA`), bölümler `sections/*.js`. YENİ BÖLÜM = yeni dosyada `SA.register({id, titleKey,
  hintKey, mount, show})` + `index.html`'e tek `<script>` satırı + i18n anahtarları (`sa.*`).
  Bölümler birbirinin durumuna erişmez. Davetler ekranı ana uygulamadan buraya taşındı.
- Panelden ana uygulamaya derin bağlantı: `#yonetim` (Yönetim sekmesi), `#profil=<id>`.

## Arayüz turu (2026-12-04 — CHANGE_REQUESTS aynı tarih)
- **Hesap sahibi vurgusu:** görünür "Sen" yazısı YOK; yalnız `ac-me` vurgusu + görsel-gizli
  `acMeSr()` eki (`.ac-sr`, `account.me_sr`). Yeni listede hesap sahibini işaretlerken aynı kalıp.
- **Seçim (danışman) sekmesi kaldırıldı.** `advisor.js`'te yalnız `tierIndex`, `counterRecords`,
  `reverseCounterRecords` kaldı (global ad `window.PickAdvisor` uyumluluk için duruyor);
  `fetchCounters`/`paCountersPromise`/`paNames` Eşleşme + `cpInvalidateCaches` içindir, SİLME.
  `main.pa-wide` yalnız Yönetim'de, `main.pa-full` profilde kullanılır (önek tarihsel).
- **Görünüm izni:** `showView` başında `viewAllowed()` — bilinmeyen ya da yetkisiz görünüm adı
  varsayılana (Dengele) düşer. Role bağlı yeni sekme buraya ve `acRenderNav`'a eklenir.
- **Sağlık** yalnız `isGroupAdmin()`; `loadHealth()` admin değilse isteği HİÇ atmaz.
- **Ortak maç satırı (`mr-`, 2. dilim):** `matchRowHtml(row, ctx)` TEK çizicidir; uç yanıtını satır
  modeline `mrFromGroupMatch(m, povIds)` (grup maç öğesi) ve `mrFromProfileItem(it, ownerPid)`
  (sistem profili öğesi) çevirir. Kullanıldığı yerler: Geçmiş, grup içi profil (`#prof-matches`,
  `GET /players/{id}/matches`), sistem profili geçmişi + sabitlenen maç. Satır, bakış açısı
  oyuncusunun sonucuna göre renklenir; bakış açısı yoksa skor satırı çizilir. Satır tıklanınca
  AŞAĞI açılır ve içinde `matchDetailHtml` çizilir (ayrı maç detayı görünümü duruyor ama listeler
  ona gitmez). YENİ maç listesi = bu bileşen; ayrı kart yazma.
- **Maç detayında puan değişimi:** `mdDeltaHtml` her oyuncunun K/D/A'sının yanında (bekleyen maçta yok).
- **Maç geçmişi süzgeç penceresi (`mf-`, 2026-12-05 — eski her zaman açık `spf` kutusu KALKTI):**
  TEK bileşen, iki yerde: sistem profili (`spMf`, durum `sp`) ve grup içi profil (`pmMf`, durum
  `pm`); `mfCreate({px, root, st, refetch})`. Bölüm başlığında toplam + "Filtreler" düğmesi
  (`mfHeadHtml`), altında etkin seçim etiketleri (`mfChipsHtml`; × tek seçimi kaldırır; seçim yoksa
  satır yer kaplamaz), pencere ≥640px düğmeye bağlı açılır kutu, <640px alttan açılan sayfa
  (karartma + `body.mf-lock`). Seçimler ANINDA uygulanır; "N maçı göster" / Esc / dışarı tıklama /
  kapat yalnız pencereyi kapatır. Süzme/sıralama SUNUCUDADIR (`auth_contract §6`, api_contract
  "Oyuncunun maç geçmişi"). Başlık/pencere yeniden KURULMAZ (`mfSync` günceller), yalnız liste
  çizilir (`#sp-hlist`, `#pm-hlist`); imleç üretildiği sorguyla (`sp.q` / `pm.q`) gider, yarışta
  yalnız son istek çizilir (`seq`). Kimlikler örnek önekli (`spf-…` / `pmf-…`): iki profil gövdesi
  aynı anda DOM'da olabilir. Metinler ortak: `sysprofile.f_*` / `sysprofile.sort_*`. "Temizle"
  sıralamayı silmez; düğmedeki sayı sıralama etiketini de sayar. Yeni maç listesine süzgeç
  gerekiyorsa bu bileşeni tak, ikinci panel yazma.
- **Grup profili başlığı:** aşağıdaki "Profil kalıbı" bölümüne bak (eski aynalı iki sütunlu banner
  KALKTI). Sistem profili düğmesi simgedir (`aria-label` = `account.sysprofile_btn`); kayıtsız oyuncuda
  uyarı `toast(..., "warn")` ile verilir (başlığa yazı basılmaz — ad sıkışıyordu).

## Arayüz v2 (2026-12-04 — `UI CHANGES v2` + Geçmiş revizyonu; CHANGE_REQUESTS aynı tarih Ek 3-5)
- **Sayfa genişliği:** `main` 720px (Yönetim `pa-wide` 1080px). 1080 standardı denendi ve Teoman
  tarafından GERİ ALINDI (CHANGE_REQUESTS 2026-12-04 Ek 6): yeni görünüm 720 sütuna göre
  tasarlanır, sayfayı genişletme önerme. Grup içi profil de 720 sütundadır: `pa-full` sınıfı ve
  1240px'lik `k2-` genişlikleri KALKTI (yukarıdaki `main.pa-full` ifadeleri geçersiz); rating grafiği
  tam genişlik + altında rol ratingleri. `html` üzerinde `scrollbar-gutter: stable` sayfalar arası
  kaymayı önler — kaldırma.
- **Geçmiş kartı ESKİ tasarımdır** (`.match-card`, `mhCardHtml`, iki takım sütunu; kişisel sonuç
  rengi YOK). `mr-` satırı yalnız profillerde. Kart başlığı `<button aria-expanded>`; detay kart
  içinde açılır (`.mc-detail`). Yukarıdaki "Ortak maç satırı ... Geçmiş" ifadesi bu maddeyle
  geçersizdir.
- **Geçmiş sayfalıdır:** `GET /matches?paged=1&limit=20&include_pending=1` → `{items, next}`;
  "Daha fazla" `before=next` ile SONA ekler (`mhMore`, `mhPg.seq`); ikinci sayfada
  `include_pending` gönderilmez. Yönetim çıplak `limit=200` biçimini kullanmaya devam eder.
- **Build sekmesi satırı ("B" tasarımı):** `mbPlayerHtml` — büyük portre + üstte ad/K-D-A/delta,
  altta eşyalar; `.mb-graph` sorgu kapsayıcısıdır (≥760 / 520–759 / <520 / <300px kademeleri).
  Diğer sekmeler `mdRowHtml` ile aynen. Gerçek kullanımda kap 650px'tir (main 720) → ORTA kademe.
  **K/D/A SABİT konumdadır** (Teoman 2026-12-04): ad kalan yeri alır ve kırpılır; K, D, A (2ch;
  K sağa, D ortalı, A sola) ve puan değişimi (2.9em) sabit hücrelerdir, iç kenara (koridor
  sütununa) yaslanır; değişim yoksa boş yer tutucu (`MB_DELTA_PH`) basılır. <520'de ad kendi
  satırında, K/D/A + değişim alt satırda. Hücreleri genişletmeden önce ölç: 650px kapta 10 harfli
  ad kırpılmadan sığmalı.

## Profil kalıbı (2026-12-04 — grup profili, sistem profili, Enler, Sıralama; CHANGE_REQUESTS aynı tarih)
- **Dört ekran aynı parçalardan kurulur; yeni ekran/bölüm eklerken bunları kullan, yeni kart dili icat etme:**
  `p2-head` (başlık kartı; `p2-top` + isteğe bağlı `p2-stats`), `p2-tile` (etiket · değer `p2-tv` ·
  alt satır `p2-ts`; şerit 3 sütun, tek kalan hücre dolgu kutusuyla kapanır), `p2-fig` (büyük rakam +
  etiket; `p2-fig-score` pirinç, `p2-fig-rank` sıra), `p2-flat` (başlıksız kutu şeridi), bölüm başlığı
  `k2-sec-hd` (h3 + sağında kısa not/denetim; uzun açıklama altta `p2-hint`).
- **Yazı:** bu dört görünümde `--display` Barlow Condensed, `--body` IBM Plex Sans; `--mono` gövdeye
  eşlenmiştir (eş aralıklı yazı YOK, sayılar `tabular-nums`). Öteki görünümler eski yığındadır.
- **Grup profili:** başlık = ad + sistem profili simgesi, puan + sıra (`state.roster` puana göre),
  sağda vitrin (3 eş boy madalyon); altında 6 kutu. Bölümler: rating tarihçesi (`histChart` ekseni
  yuvarlak adımda) · rol ratingleri (5 rol her genişlikte tek sıra) · sinerji · rozetler (ilk 12 +
  `p2BadgesOpen` ile tümü; profil değişince kapanır) · maç geçmişi.
- **Sıralama:** `#board-summary` (index.html'de sabit) içeriğini `lbSummary(rows)` doldurur: lider,
  senin sıran, en çok yükselen (`rank_delta`). Satır yoksa tablo gizlenir, tek satır boş durum.
- **Enler:** başlık kartı iki yarı (`hl2-main` haftanın oyuncusu, `hl2-side` yıldız rukisi), rol enleri
  `hl2-roles` şeridi, Nemesis `nem2` kartı (alt satırda haftalık not + düğme). Rol simgeleri için
  `loadAssets()` beklenir.
- **Sistem profili:** `spHeroHtml` vitrin bandını da çizer (`sp2-band`, en çok 6 rozet; düzenle düğmesi
  orada, düzenleyici ayrı bölüm); sabit maç `#sp-pinned` bölümü (yoksa `hidden`); "Sabitle" ≥880px'te
  simge (metin `font-size: 0` ile durur — erişilebilir ad kaybolmasın, `display:none` YAPMA).
- **Maç satırı (`mr-`) profillerde:** eşya sırası portre + K/D/A sütunlarına tam sığar (100px K/D/A
  sütunu); istatistikler iki sütunlu ızgara. Sütun genişliklerini değiştirirsen 7 yuvayı (166px) yeniden hesapla.
- `:has()` kullanılan yerler (boş vitrin sütunu, 4 kartlı sinerji) desteklemeyen tarayıcıda zararsızca düşer.
