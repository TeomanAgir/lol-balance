# 90 — Güncel durum (yaşayan dosya — orkestratör her görev sonunda tazeler)

Son güncelleme: 2026-12-05 (orkestratör, cihaz oturumu kapsamı PR'ı bekliyor)

## SIRADAKİ YÖN (Teoman, 2026-12-04) — ARAYÜZ TURU
Backend sağlamlaştırması bitti; Teoman kökteki `UI CHANGES` listesiyle (7 madde) arayüz turunu
açtı. Kararlar: `docs/CHANGE_REQUESTS.md` 2026-12-04 kaydı. Dilimler ve durum:
1. Madde 1-2-3 ("SEN" yazısı, Seçim sekmesi, Sağlık yalnız admin) — YAZILDI, PR bekliyor
   (branch `feat/ui-tur-1`, aşağıda).
2. Madde 4-5-6 (ortak maç satırı; grup içi profilde maç geçmişi + banner + simge düğme; sistem
   profili geçmişinde süzme/sıralama) — YAZILDI, taslak PR (branch `feat/ui-tur-2`, `ui-tur-1`
   üstüne), aşağıda. Doğrulandı, PR #99.
4. Madde 7 (collector arayüzü): Teoman beş taslaktan 2.'yi ("Client") seçti; yeni pencere,
   tek sayfa kurulum formu, dil düğmesi ayrı dalda yazıldı (`feat/collector-arayuz`, main
   tabanlı). i18n_contract §1/§3 o dalda revize edildi (dil sorulmaz).
"Tüm sistem geliştirmeye açık dizayn edilmek zorunda." (2026-12-03) geçerliliğini korur.

## 2026-12-05: cihaz (collector) oturumunun kapsamı — PR bekliyor (branch `fix/cihaz-oturumu-kapsam`)
- Filtreler paneli #107 MERGE EDİLDİ (main f593a3e).
- Teoman: "Collector uygulamasındaki yetkiyi sadece maç göndermekle sınırlayabiliriz."
  (CHANGE_REQUESTS 2026-12-05). Cihaz (Bearer) oturumu yalnız altı uçta geçerli, gerisi
  `403 device_scope`, varsayılan-ret. Yalnız backend; collector 0.5.0 değişmeden çalışır (olağan
  akışta çağırdığı uçların hepsi listede — kod okunarak doğrulandı, canlıda denenmedi).
  Haritalar: `10-backend.md`, `20-collector.md`.
- Doğrulama: backend 1138 geçti + 1 atlandı (taban 1117 + 1); tarama testi kayıtlı bütün rotaları
  süper yönetici ve üye cihaz oturumuyla dener. Testlerin varsayılan kimliği cihazdan web oturumuna
  çevrildi (beklenti gevşetilmedi, test silinmedi). YAPILMAYAN: gerçek collector ile canlı deneme.
- Bilinen sonuç: collector CLI `backfill-positions` / `backfill-items` artık çalışmaz (ölü kod;
  kaldırılması Teoman kararı + yeni collector sürümü).

## 2026-12-05: maç geçmişi "Filtreler" paneli (sistem profili + grup içi profil) — MERGE EDİLDİ (#107; branch `feat/gecmis-filtre-paneli`)
- #106 MERGE EDİLDİ ve canlıda (main 7464fb1; CI + deploy geçti).
- Teoman: sistem profilindeki süzgeç kutusu "kocaman, özellikle mobilde" → "Filtreler" düğmesi +
  açılan pencere; aynı panel grup içi profilin maç geçmişine de (CHANGE_REQUESTS 2026-12-05).
- Backend: `GET /players/{id}/matches` süzme + sıralama + `total` (kurallar sistem profiliyle ortak:
  `services/match_history.py`). Webui: ortak `mf-` bileşeni. Haritalar: `10-backend.md`, `30-webui.md`.
- Doğrulama: backend 1117 geçti + 1 atlandı (Windows venv'i; taban 1034), webui 370 (taban 360);
  mock ile başsız Chrome'da iki ekran × 1440/390/320: kapalı, açık, etiketli, boş durum; yatay taşma
  yok; aç-seç-kapat, Esc, dışarı tıklama, etiket × betikle sınandı. YAPILMAYAN: gerçek backend'e
  karşı tarayıcı denemesi, gerçek telefon/dokunmatik, Chrome dışı tarayıcı, İngilizce görünüm
  görüntüsü. Docker bu makinede yanıt vermiyordu; backend testleri venv'de koştu.
- Bekleyen küçük iş: `opentelemetry-api<1.46` sabitlemesi (`backend/requirements.txt`, #106) FastAPI
  uyumlu sürüm çıkarınca kaldırılacak.

## 2026-12-04 (gece): Build K/D/A sabit konum + kayıtsız oyuncu uyarısı — MERGE EDİLDİ (#106; branch `fix/build-kda-sabit-kayitsiz-uyari`)
- "Profil kalıbı" PR #105 MERGE EDİLDİ ve canlıda (main 8e7aef6); canlıdaki arayüz dosyaları main ile
  bayt bayt aynı, giriş ekranı hatasız açılıyor. Girişten sonraki ekranlar gerçek veriyle tarayıcıda
  DENENMEDİ (pencere açma izni yoktu); yeni kodun okuduğu alanlar backend koduyla karşılaştırıldı.
- **Collector `v0.5.0` YAYINLANDI** (Teoman'ın isteğiyle etiket main 8e7aef6'ya atıldı; release
  workflow'u geçti, exe + `.sha256` sürümde, `releases/latest` v0.5.0). Yayınlanan exe çalıştırılıp
  denenmedi. Tek tıkla güncellemenin uçtan uca denemesi 0.5.1 ile yapılabilir.
- Bu dal (Teoman canlıda iki sorun gösterdi, çözümü tarif etti; CHANGE_REQUESTS 2026-12-04 son kayıt):
  (1) maç detayı Build sekmesinde K/D/A adın uzunluğuna göre kayıyordu → sabit hücreler, iç kenara
  yaslı; (2) grup profilinde kayıtsız oyuncunun "Sistem profili" düğmesi uyarıyı adın yanına yazıp adı
  harf harf kırıyordu → uyarı `toast`. Harita: `30-webui.md`.
- Doğrulama: webui 360 (taban 355); mock ile başsız Chrome: K/D/A beş satırda aynı konumda (650px
  kapta mavi sol 560 / kırmızı sağ 847, dar kademede de sabit), kırpılan ad sayısı öncekiyle aynı
  (10 addan 4'ü, hepsi 14+ harf), yatay taşma yok; kayıtsız profilde başlık bozulmuyor, toast çıkıyor.
  Gerçek backend'e karşı tarayıcı denemesi YAPILMADI.

## 2026-12-04 (akşam): "profil kalıbı" — dört ekran — MERGE EDİLDİ (#105; branch `feat/profil-kalibi-dort-ekran`)
- #104 main'de. Gece 20 temalı taslak üretildi, Teoman tamamını reddetti; "mevcut tasarımı baz alarak
  iyileştir" dedi. Grup profili gerçek kod kopyası üstünde yeniden düzenlendi, öncesi/sonrası sunuldu,
  KABUL edildi; aynı kalıp sistem profili, Enler, Sıralama'ya uygulandı, o da kabul edildi.
  Kararlar: CHANGE_REQUESTS 2026-12-04 "Profil kalıbı". Harita: `30-webui.md` "Profil kalıbı".
- Doğrulama: webui 355 (taban 293); depodaki kodun mock görüntüsü onaylanan görüntülerle karşılaştırıldı
  (Enler, Sıralama, sistem profili bayt bayt aynı; grup profilinde yalnız rozet bağlantılarının noktalı
  alt çizgisinde belli belirsiz fark). Backend/collector/rating'e dokunulmadı, o testler koşulmadı.
  Gerçek backend'e karşı tarayıcı denemesi YAPILMADI.
- Sıradaki aday (Teoman açarsa): aynı kalıbın Geçmiş, maç detayı, Dengele ve öteki görünümlere yayılması;
  yazı tipleri hâlâ yalnız bu dört görünümde.

## 2026-12-04 (gece): arayüz v2 — PR #104 MERGE EDİLDİ (branch `feat/gecmis-eski-kart`)
- Önceki PR'lar main'de ve canlıda: #98/#99→#101 (arayüz turu 1-2), #100 (collector Client
  tasarımı), #102+#103 (3 adımlı kurulum, DPI, kendi kendini güncelleme). `v0.5.0` etiketi HENÜZ
  atılmadı (site indirmesi v0.4.0 veriyor); etiket Teoman'ın adımı.
- PR #104: Geçmiş ÖNCEKİ kart tasarımına döndü (satır içi açılma kaldı) · `GET /matches?paged=1`
  + "Daha fazla" · Build sekmesi "B" tasarımı · grup içi profil 720 sütuna indi · kaydırma çubuğu
  kayması düzeltildi. 1080px genişlik standardı denendi, Teoman beğenmedi, GERİ ALINDI.
- Orkestratör doğrulaması: webui 293, backend 1034; mock ile tarayıcıda bütün görünümlerin
  sütun kenarları aynı (profil dahil), 320–1440px'te taşma yok, Geçmiş kartı / "Daha fazla" /
  Build satırı / profil görüldü. Gerçek backend'e karşı tarayıcı denemesi YAPILMADI (yerel DB'de
  sayfalamayı gösterecek kadar maç yok).
- Teoman: "bu tasarımları komple değiştirmemiz gerekecek bir ara; o zaman düzgünce derin çalışma
  yapacağız." → parça parça görsel cila önerme; görsel değişikliği canlıdan ÖNCE göster, onay al.
- Açık: `collectorimg.png` (kökte, izlenmiyor; Collector eşyası görseli — logo isteği, karar yok),
  `signature` (imza koşulları notu; imza işi backlog), 28 Kasım Panthers maçı hâlâ sitede yok.

## 2026-12-04: arayüz turu 2. dilim — YAZILDI, PR #99 bekliyor (branch `feat/ui-tur-2`)
- Ortak maç satırı `mr-` (ayrıntı `context/30-webui.md`), Geçmiş satır içi açılmaya geçti.
- Yeni/ genişleyen uçlar: `GET /players/{id}/matches`, `GET /profiles/{id}/matches` süzme +
  sıralama + `total` + `participants` (ayrıntı `context/10-backend.md`; contract ekleri
  CHANGE_REQUESTS 2026-12-04 Ek 1-2).
- Testler: backend 901 → 1000, webui 223 → 257 (orkestratör tam koşuları).
- Orkestratör doğrulaması (Teoman uygun olduğunu söyleyince tamamlandı): mock ile 320/360/480/
  720/880/1200px'te Geçmiş (kapalı + açık satır), grup profili ve sistem profilinde yatay taşma
  0; gerçek backend'e karşı (Docker, yerel DB kopyası, `create-sysadmin` + oyuncu bağı) Geçmiş,
  grup profili geçmişi (sayfalar arası tekrar yok), sistem profili süzme + sıralama + `total`,
  imleç–süzgeç uyuşmazlığı 422, konsol hatasız.
- **DERS:** Teoman bilgisayardayken pencere/tarayıcı açan doğrulama (Chrome otomasyonu, tkinter
  penceresi, ekran görüntüsü) odağı çalar. Worker brief'lerine "pencere açma" kuralı yaz;
  görsel kontrolü Teoman'a sorup uygun zamanda orkestratör yapar.

## 2026-12-04: arayüz turu 1. dilim — YAZILDI, PR bekliyor (branch `feat/ui-tur-1`)
- **"SEN" yazısı kalktı:** hesap sahibi yalnız vurguyla (`ac-me`) gösterilir; ekran okuyucu için
  görsel-gizli ek `acMeSr()`. Yerler: Dengele kartı, Sıralama, Geçmiş, rol sıralaması penceresi,
  sistem profili başlığı (yazı yerine ad pirinç renge döndü).
- **Seçim sekmesi silindi** (GÖREV 21 danışmanı): görünüm, `pa-` stilleri, `pick.*` anahtarları,
  `advisor.js` analiz motoru. Eşleşme'nin kullandığı ortak parçalar kaldı (`context/30-webui.md`).
- **Sağlık yalnız admin:** sekme `isGroupAdmin()` koşuluna bağlandı; `GET /health/collectors`
  `require_group_admin` ister (normal üye 403; heartbeat değişmedi). api_contract §6,
  admin_contract §3/§9.1.
- Testler: backend 896 → 901, webui 214 → 223. Orkestratör doğrulaması: mock kopyasıyla
  tarayıcıda normal üye (Sağlık/Seçim yok, vurgu var, yazı yok) ve yönetici (Sağlık açılıyor,
  Eşleşme çalışıyor) kontrol edildi; gerçek backend'le tarayıcı E2E'si KOŞULMADI.

## 2026-12-03: collector — 10 oyunculu olmayan özel maç taramayı kesiyordu (branch `fix/collector-4v4-tarama`)
- Teoman 0.5.0 deneme exe'sini çalıştırdı, tarama hata verdi. Kök neden: son 14 gündeki bir 4v4
  özel maç `MatchPayload` doğrulamasında `ValidationError` attı; çağıranlar yalnız
  `NormalizeError` yakaladığı için tarama yarıda kesildi ve bulunan geçerli maçlar gönderilmedi.
  Hata 0.4.0'da da vardı (normalizer/models o sürümden beri aynı) — yeni değil, şimdi yakalandı.
- Düzeltme: maç başına yalıtım + 10 oyuncu dışı maç temiz atlama (`context/20-collector.md`
  "Tarama dayanıklılığı"). Collector testleri 642 → 648.
- Orkestratör doğrulaması: aynı akış kaynaktan, gerçek LoL client'ına karşı, gönderimler araya
  girilerek koşuldu — önce: çöküş; sonra: 4v4 atlandı, 3 geçerli maç gönderim aşamasına ulaştı.
- GÖREV 41 PR #96 merge edildi ve CANLIDA (aşağıdaki "PR bekliyor" başlığı tarihseldir).
  `v0.5.0` etiketi bu düzeltme main'e girdikten SONRA atılır.

## 2026-12-03: GÖREV 41 — yönetim katmanı — YAZILDI, PR bekliyor (branch `feat/g41-yonetim`)
- Spec: `docs/admin_contract.md` (ONAYLI; kararlar CHANGE_REQUESTS 2026-12-03).
- Testler: backend 805 → 896 · collector 584 → 642 · webui 174 → 214 · rating 179.
- Orkestratör doğrulaması: gerçek uvicorn sürecine karşı 50 kontrollük uçtan uca duman testi
  (ilk kurulum, anahtarla gelen maçın onayı/reddi, üye gönderimi, otomatik onay, "gönderen
  maçta olmalı", iki engel türü, şalter, replay tutarlılığı, hata kodları) + gerçek backend'e
  karşı tarayıcı E2E (süper yönetici paneli, başvuru kabulü, Yönetim sekmesinde rol düzeltme +
  onay, üye gözünden Geçmiş'te "onay bekliyor", indirme kutusu).
- DOĞRULANMADI: collector penceresi + LoL client (Teoman'da — deneme listesi PR gövdesinde);
  dar ekran görünümleri; canlı veride migration'lar (control 0003, grup 0008).
- Merge edilince: Kontrol Paneli şifresi kalkar; maçlar onaya düşer (yalnız süper yönetici ya
  da atanan admin onaylar; admin gönderirse kendiliğinden); 0.4.0 collector'lar anahtarla
  göndermeye devam eder ama maçları onay bekler; `backfill-*` komutları admin ister.
- Kapsam: grup admini ROLÜ (Kontrol Paneli şifresi kalkar) · maç ONAY katmanı (gönderim
  `pending` → admin onayı; admin gönderdiyse otomatik; bekleyen maç yapı gereği etkisiz) ·
  gönderen kaydı + "gönderen maçta olmalı" · iki tür ENGEL + adminin engelleme başvurusu ·
  ayrı SÜPER YÖNETİCİ PANELİ (`/superadmin/`) · API anahtarı grup başına şalter · collector
  hesap-öncelikli (0.5.0) · sitede collector indirme düğmesi.
- İcra sırası: backend A (roller/engel/denetim/`/sys`/şalter) → backend B (onay katmanı +
  ingest kuralları) → paralel: collector · webui ana uygulama (Geçmiş bekleyenler, Yönetim
  sekmesi, indirme) · webui süper yönetici paneli.
- Canlıya alma sırası: `admin_contract §11`.

## 2026-12-03: GÖREV 40 — hesap backend'i sağlamlaştırma (branch `fix/g40-hesap-sertlestirme`)
- GÖREV 39 canlıya alındıktan sonra iki bağımsız kaynak incelemesi (kimlik çekirdeği;
  yetkilendirme + grup yalıtımı). Kritik/yüksek bulgu yok; korumasız grup ucu yok.
- Dilim 1 (teknik — contract'ın dediğini yük altında da doğru kılar): hız sınırı atomik yer
  ayırmayla eşzamanlılıkta tutar; şifre özeti kuyruğu sınırlı (dolunca 503 + `Retry-After`,
  başarısız deneme sayılmaz); sayaç belleği sınırlı; `/docs`·`/redoc`·`/openapi.json` varsayılan
  kapalı (`API_DOCS=1`); "son görülme" yazım hatası isteği bozmaz.
- Dilim 2 (Teoman kararları, CHANGE_REQUESTS 2026-12-03): sıfırlama isteğinde hesap başına
  10 dk bekleme; davet `riot_id` anlık görüntüsü (control.db migration 0002) — önizleme canlı
  veriyi okumaz; web oturumuna 180 gün mutlak ömür; şifre değişince bekleyen sıfırlama
  bağlantıları geçersiz; 30 günden eski bitmiş oturum/sıfırlama kayıtlarının temizliği.
  Hesap başına deneme sınırı BİLİNÇLİ olarak eklenmedi (kilitleme ödünleşimi).
- Testler: backend 759 → 805 (rating 179 değişmedi). Tam backend koşusu Docker'da ~5 dk → ~1 dk
  (testlerde SQLite fsync'i kapatıldı; üretim kodu değişmedi).
- DOĞRULANMADI: gerçek yük altında davranış; canlı `control.db` üzerinde migration 0002
  (testte 0001'li kopya senaryosuyla sınandı).
- CANLIYA ALIRKEN: PR merge → deploy yeter (migration açılışta uygulanır; secret değişmez).
- Açık kalan, karar bekleyen sağlamlaştırma kalemleri public repoda TUTULMAZ — orkestratörün
  yerel hafızasında.

## 2026-12-01: GÖREV 39 — hesaplar, sahiplenme, sistem profili — CANLIDA (PR #94, 2026-12-03)
- CANLIYA ALINDI (2026-12-03): merge + deploy; secret'a `PUBLIC_URL`, `MAIN_GROUP_LABEL`,
  `GROUP_G2_LABEL` eklendi; sistem yöneticisi hesabı `create-sysadmin` ile açıldı. Site yalnız
  hesapla açılıyor. Kalan: Teoman'ın toplu davetleri dağıtması; SMTP (Resend + DNS) henüz yok;
  collector `v0.5.0` etiketi atılmadı (collector işi sonraya bırakıldı).
- "GÖREV IMPOSSIBLE"ın ilk dilimi; Teoman kararları + onay CHANGE_REQUESTS 2026-12-01, spec
  `docs/auth_contract.md`. Mobil uygulama, lobi, Kontrol Paneli rolleri KAPSAM DIŞI kaldı.
- Backend: `control.db` (hesap/oturum/davet/bağ; grup DB'lerinden bağımsız), `/auth/*`, `/sys/*`,
  `/profiles/*`, `create-sysadmin` CLI; grup çözümleme oturum + `X-Group` + üyelik
  (`deps.require_group`); `X-API-Key` yalnız collector'ın altı ucunda; oyuncu yanıtlarında `profile_id`.
- Web UI: giriş / davet / sıfırlama ekranları, grup değiştirici, Hesabım, Davetler (yalnız sistem
  yöneticisi), kendi satırım işareti, sistem profili (`sp-`; grup kartları, vitrin, birleşik maç
  geçmişi, kart içinde açılan maç detayı). API anahtarı modalı kalktı.
- Collector 0.5.0: hesapla giriş (`account.py`, token DPAPI'li `account.dat`), gruplar hesaptan;
  anahtar modu geriye uyumlu.
- Testler: backend 591 → 759 · webui 131 → 174 · collector 533 → 584 · rating 179 (değişmedi).
- Orkestratör doğrulaması: gerçek süreçte duman testleri (hesap çekirdeği 34/34, grup çözümleme,
  collector hesap katmanı) + gerçek backend'e karşı tarayıcı E2E (giriş, toplu davet, davetle
  kayıt, grup geçişi, kayıtsız oyuncu uyarısı, sistem profili + kart içi maç detayı).
- DOĞRULANMADI: collector penceresi + LoL client (Teoman'da — deneme listesi worker raporunda /
  PR gövdesinde); gerçek SMTP ile e-posta gönderimi; nginx ingress arkasında çerez davranışı.
- CANLIYA ALIRKEN (sıra önemli — merge anında hesabı olmayan kimse siteye GİREMEZ):
  (1) PR merge → deploy; (2) pod'da `python -m app.cli create-sysadmin --email … --group main
  --player-id …` → çıkan bağlantıyla şifre belirle; (3) Davetler → her grup için toplu davet →
  bağlantıları dağıt; (4) isteğe bağlı: secret'a `PUBLIC_URL`, `SMTP_*`, `MAIL_FROM`,
  `MAIN_GROUP_LABEL`, `GROUP_G2_LABEL` + restart; (5) `v0.5.0` etiketi → collector release.
- Bu makinede backend + rating testleri DOCKER'da koşar (tarif `00-ortak.md` Windows bölümü).

## 2026-11-11: GÖREV 38 — lol-balance dağıtım sertleştirmesi
- `deploy/k8s.yaml`: ingress'te IP başına hız/bağlantı sınırı (30 istek/sn, ani 300, 150 bağlantı),
  yedek CronJob'ında kaynak limiti, namespace'te `pod-security enforce=baseline` ve `ns-isolation`
  NetworkPolicy (giriş yalnız aynı namespace + monitoring). Hepsi kümede uygulandı ve doğrulandı.
- Sunucu geneli güvenlik notları bu repoda TUTULMAZ (repo public) — orkestratörün yerel hafızasında.

## 2026-11-10: GÖREV 37 — gruplar arası istemci tarafı yalıtım (branch `fix/g37-grup-gecisi`)
- Teoman bildirimi: G2 anahtarıyla bir oyuncunun profilinde diğer grubun istatistikleri.
  Teşhis: DB + API + taze sayfa yalıtımı SAĞLAM (canlıda doğrulandı); hata taze sayfada
  yeniden üretilemedi. Açık: anahtar modalı sayfayı yenilemiyordu → önceki grubun `state`'i,
  modül önbellekleri (`paGroupPromise` maç endeksi vb.) ve yoldaki yanıtlar yeni gruba taşınıyordu.
- Düzeltme: webui'de anahtar DEĞİŞİNCE tam sayfa yenileme (`reloadForKeyChange`); backend'de
  `/api/v1/*` yanıtlarına `Vary: X-API-Key` + varsayılan `Cache-Control: no-store`
  (`main.ApiCacheHeadersMiddleware`; meta `no-cache` ve statik mount aynen).
- Testler: backend 580 → 591, webui 126 → 131. İki gerçek anahtarla tarayıcı E2E YAPILMADI.
- Aynı gün: ana gruba yanlış giden 2 maç Teoman onayıyla KALICI silindi (tek seferlik istisna,
  CHANGE_REQUESTS); G2 panel şifresi ana grupla aynı yapıldı.

## 2026-11-10: GÖREV 36 — collector çoklu grup (branch `feat/g36-collector-gruplar`, sürüm 0.4.0)
- Teoman isteği: collector'da birden fazla grup anahtarı kayıtlı olsun, maç doğru gruba gitsin;
  yeni (boş) grup için son özel maçlardaki herkes sisteme çekilebilsin. Kararlar: CHANGE_REQUESTS.
- Profiller `groups.json` (exe yanı) + pencerede grup çubuğu; canlı/yetişme/taramada OTOMATİK
  yönlendirme (`MIN_KNOWN` grup başına; çakışmada seçili grup); "İlk Kurulum Taraması"
  (filtresiz listele → işaretle → onayla → seçili gruba). Tek profilli kurulumlar değişmedi.
- Doğrulama: collector 479 → 533 (mevcut testler değişmedi). GERÇEK PENCERE/EXE DOĞRULAMASI
  YAPILMADI (LoL client + iki gerçek anahtar gerekir) — Teoman'da: grup çubuğu görünümü, ilk
  kurulum listesi, iki anahtarla bir canlı maç.
- DAĞITIM: merge → `git checkout main && git pull && git tag v0.4.0 && git push origin v0.4.0`.
- CANLI (GÖREV 35 devamı): G2 grubu 2026-11-10'da açıldı (secret'ta `GROUP_G2_*`,
  `/data/group_g2.db`). Yedek CronJob'ı VPS'te güncellendi (`/data/*.db`, Teoman uyguladı,
  orkestratör tanımı doğruladı); G2'nin ilk yedeği bir sonraki 03:30 UTC koşusunda oluşur.
- Collector 0.4.0 yayında (etiket `v0.4.0`, exe Release'te).

## 2026-11-10: GÖREV 35 — çoklu grup: tek backend, grup başına SQLite (branch `feat/g35-coklu-grup`)
- Teoman isteği: farklı bir arkadaş grubu için ikinci API anahtarıyla ikinci ortam; ikinci pod
  YOK. Karar günlüğü (elenen seçenekler dahil): CHANGE_REQUESTS 2026-11-10.
- `X-API-Key` → grup → o grubun dosyası (`deps.get_db` tek nokta; sorgular/şema/uçlar değişmedi).
  Ana grup = eski tek ortam (veri taşınmadı). Ek grup = secret'a `GROUP_<AD>_API_KEY` +
  `GROUP_<AD>_ADMIN_KEY` + restart; dosya `/data/group_<ad>.db`. Web UI/collector kodu değişmedi.
- Meta ORTAK (Teoman): `meta_snapshots` yalnız ana DB'de; her grubun admini günceller.
- Doğrulama: backend 562 → 580 (mevcut testler değişmedi), webui 126; gerçek süreçte iki gruplu
  duman testi (8123): 401/200, çapraz admin anahtarı 403, oyuncu izolasyonu, ortak meta, replay.
- CANLIYA ALIRKEN: (1) PR merge → deploy; (2) VPS'te secret'a ek grup anahtarları + rollout
  restart; (3) `kubectl apply -f deploy/k8s.yaml` (yedek CronJob artık `/data/*.db`; CI deploy
  yalnız restart yapar); (4) yeni grup boş başlar — collector `MIN_KNOWN` yüzünden ilk maçlar
  için oyuncular Kontrol Paneli'nden eklenir ya da `seed_roster.json` doldurulur.
- Bilinen sonuç: admin hız sınırı IP başına ve gruplar arası ortak. Engine değişikliğinde
  `POST /admin/replay` her grup için AYRI koşulur.

## 2026-10-05: GÖREV 34 — META/counter verisi backend sahipli, Kontrol Paneli'nden tek tık (branch `feat/g34-meta-admin`)
- Teoman isteği: şampiyon meta + eşleşme (counter) verisi 7 haftadır 16.16'da kalmıştı; admin
  panelinden tek tıkla kontrol + çekme + güncelleme. Karar günlüğü: CHANGE_REQUESTS 2026-10-05.
- Veri artık DB'de: `meta_snapshots` (migration 0007, tek etkin satır partial UNIQUE); repodaki
  `webui/assets/meta/*.json` TOHUM/yedek (snapshot yoksa okunur). Dönüşüm kodu
  `backend/app/services/meta_source.py` (tek sahip); `deploy/fetch_meta.py` ince CLI, yalnız tohum yazar.
- Uçlar: `GET /meta/tiers|counters` (X-API-Key) + `/admin/meta/{status,refresh,history,activate/{id}}`
  (X-Admin-Key). Sağlamlık: süreç içi kilit 409, 30 sn zaman aşımı + 502'de sıfır yazma, guard
  (boş koridor / >%50 kayıp → yazılmaz, `force` aşar), already_current (aynı patch + ≤7 gün),
  ≤10 dk ham önbellek (Kontrol et → Güncelle kaynağa bir kez gider), saklama 5 + etkin silinmez.
- Web UI: META sayfası + Eşleşme Optimizasyonu API'den okur; Kontrol Paneli 4. sekme "Meta"
  (K2 "Karşılaştırma" — 3 artifact'tan Teoman seçti): Kontrol et (dry_run) → fark tablosu →
  Güncelle; anlık görüntü listesi + Geri al; `cm-` öneki.
- Orkestratör doğrulaması: gerçek OP.GG'ye karşı E2E (scratch DB, uvicorn 8123): tohum okuma →
  status (DD 16.19.1, update_available) → dry_run (16.19, guard ok, 837 ms) → yazma (önbellekten
  56 ms, #1) → already_current → force (#2) → activate(#1) → 404/422 yolları; rating tabloları
  boş kaldı. Orman koridorunda −31 kayıt KAYNAĞIN kendisinden (OP.GG orman S/A/B'de 25 şampiyon
  tutuyor), dönüşüm hatası değil. Playwright (gerçek backend): META 16.19, panel akışı; 360px'te
  `cm-warn` uzun yol taşması bulundu → düzeltildi (overflow-wrap) + backend warning'den mutlak yol
  kaldırıldı.
- CANLIYA ALIRKEN: (1) PR merge → deploy; (2) pod'un OP.GG + Data Dragon egress'i (NetworkPolicy
  varsa) doğrulanır; (3) Kontrol Paneli → Meta → Kontrol et → Güncelle (ilk snapshot). Vendored
  Data Dragon 16.16.1 eski: yeni şampiyonlar uyarıyla elenir → `deploy/fetch_ddragon.py`
  DDRAGON_VERSION yükselt + redeploy ayrı iş.

## 2026-10-04: geliştirme ortamı macOS'a taşındı (branch `env/mac-setup`)
- Repo artık `/Users/shadepb/Desktop/REPO/balance` yolunda macOS'ta da çalışıyor; venv'ler
  `uv` ile Python 3.12 (CI ile aynı). Tarif ve komutlar `00-ortak.md` "macOS" bölümünde.
- Dört test paketi bu makinede yeşil: rating 167 · backend 473 · collector 475+4 skip ·
  webui 118 — Windows'taki tabanla birebir aynı.
- Tek uyarı: starlette `TestClient` httpx kullanımını deprecated ilan etti (`httpx2`
  öneriyor) — test kırmıyor, bağımlılık işi; ayrı karar.
- context/ bayatlıkları giderildi: 40-rating aktif engine blend20→blend25, 10-backend
  (473 test, 28 rozet, 0006 migration, roulette/badges/health router'ları), 00-ortak
  akış satırı blend50→blend25 ve webui 32→118.
- Bu makinede YOK: `gh`, LoL client, `new_modules.md`/`modules/` görev listesi,
  `backend/data/lol_balance.db` eski kopyası. E2E için DB'yi Teoman sağlar.

## 2026-08-20: aktif engine `openskill-pl-blend25-v1` (W/L %25, sigma katsayısı 3)
- Teoman kararı: kaybetmenin bedeli artsın → W/L payı %20 → **%25** (`w=0.75`).
- **Önemli tarihçe:** önce `openskill-pl-blend30-s2-v1` (W/L %30 + sigma katsayısı 2)
  yazıldı, canlıya alındı, replay koşuldu — ardından **Teoman geri aldı** (PR #75 gösterim
  ofseti, PR #76 engine). İstenmeyen kısım sigma katsayısının 2'ye inmesiydi: tüm skorları
  ~+7.9 kaydırıyor, nötr skoru 0'dan 8.33'e taşıyor, telafi için gösterim ofseti gerektiriyordu.
  **S=3'e dokunma önerileri reddedilir** (contract'ta "TARTIŞMAYA KAPALI" olarak işlendi).
- Nötr skor **tam 0**'da kalır (`3*sigma_0 = mu_0`), skorlar kaymaz, gösterim ofseti gerekmez.
  Bir test bunu kilitler (`test_blend25_engine.py`, `score == 0.0` tam eşitlik).
- Ölçüm (canlı 37 valid maç, üretim `rating_change` kayıtlarından tam çözüm):
  kaybeden ort. −0.229 → −0.278, pozitif kalan kaybeden %30 → %24, kazanan +0.542 → +0.595;
  sıralamada 9/20 komşu takası, lider değişmiyor, ölçek korunuyor (8.84 → 8.72).
- **Geçiş REPLAY GEREKTİRDİ (iki evren)** — yeni version'ın rating_history'si boştu.
- Rafa kaldırılan öneri (2026-08-20): perf'i kariyer ortalaması yerine maç-içi havuza göre
  puanlama. Ölçüm destek dezavantajı varsayımını çürüttü (UTILITY 0.970 vs MIDDLE 0.914).

## 2026-08-19 gece: fix-3 + GÖREV 22 + GÖREV 24 (PR #68, #69, #70)
- **fix-3 (PR #68, CANLIDA):** idari yüzey sertleştirme — `roulette/unlink` + `POST/PATCH
  /players` admin'e alındı (`positions`/`items` BİLİNÇLİ AÇIK: collector `backfill-*`
  bağımlılığı, arayüz panele taşındı); ASCII olmayan `ADMIN_KEY` teşhis edici 503
  (ampirik: Türkçe karakterli doğru anahtar bile 403 — header latin-1); hız sınırı
  (IP başına 60 sn/10 deneme → 429 + Retry-After, 250 ms sabit gecikme); void/unvoid/
  unlink'te durum yazımı + iki evren replay TEK transaction. Kontrol Paneli sekmeli
  (Maçlar/Oyuncular/Bakım), tüm maçlar + arama + durum filtresi; rol düzeltme ve unlink
  arayüzü panele taşındı.
- **GÖREV 22 (PR #69, CANLIDA):** sinerji yeniden tanımlandı — eski ölçüt ölçülebilir
  gürültüydü (split-half −0.216, permütasyon p=0.70, %78 asimetri). Yeni: perf + W/L
  LIFT karması, shrinkage, eşik n≥4, yalnız pozitif skorlar; başlık "Birlikte en iyi
  oynadıkların"; boşsa "kayda değer sinerji yok". Karşılıklılık %22→%44.
- **GÖREV 24 (PR #70):** rozet sistemi rework — katalog **16 → 27**, hepsi canlı veriyle
  kalibre (2-12 sahip bandı; ölü rozet 0, tek-sahipli 0). 11 yeni rozet (anlatısal +
  ilişkisel + kişisel rekor + rol bazlı), 3 eşik düştü, `veteran_50` hedef olarak kaldı.
  Kademe YALNIZ 6 rekor rozetinde ve **maç başına orana** bağlı (gümüş 0.20 / altın 0.32,
  ≥8 maç şartı). Yeni alanlar: `matches_played`, `best_match_id`/`best_value`,
  `tier`/`rate`/`next_tier_rate`, `progress`, `?include_locked=`; YENİ `GET /badges`
  (katalog + `holders` nadirliği). Motor: 3 sorgu + tek kronolojik geçiş, per-player uç
  ile katalog ucu aynı çekirdeği kullanır.
  **GÖRSEL HATTI "UCU AÇIK" (Teoman, birkaç gün içinde çizecek):** madalyonlar
  `webui/assets/badges/<ID>.png|.webp`; ID = `badges/rozetler.md` sırası (DONDURULMUŞ).
  Dosya konur → deploy → rozet otomatik madalyona döner; görsel yoksa basit simge kalır.
  Kod/manifest güncellemesi GEREKMEZ. Bu tur basit simgelerle çalışır.
  **Rafta bekleyen:** vitrin konsept turu (4 mockup, `modules/g24-konsept/`) — görseller
  geldikten sonraki UI/UX turunda Teoman seçecek (worker önerisi: K2 Vitrin+Dolap).
- Test tabanı: **backend 406 · webui 32 · collector 479 · rating 156**.

## 2026-08-19: fix-2 — Kontrol Paneli + isim tazeleme + mobil stack (PR #64/#65/#66)
- Görev listesi artık `modules/` klasöründe (yerel-only; new_modules.md kalktı).
- **fix-2a (PR #64, CANLIDA):** puuid eşleşmesinde isim tazeleme — riot_id her zaman,
  display_name yalnız özelleştirilmemişse; DUPLICATE ingest'te de çalışır (backfill
  adları onarır). `refresh_player_name(s)` @ backend/app/services/ingest.py.
- **fix-2c (PR #65, CANLIDA):** Geçmiş kartında ≤420px'te takım sütunları alt alta
  (mavi üst) + `.match-teams > .team { min-width:0 }`. Eski "<410px taşma" kapandı;
  Sıralama ~330px taşması hâlâ AÇIK.
- **fix-2b (PR #66):** Kontrol Paneli — sol panelde şifreli sayfa (`cp-`); şifre yalnız
  bellekte, `GET /admin/ping` ile doğrulanır. `ADMIN_KEY` env (k8s secret, optional
  ref; DEĞER REPODA YOK — bkz. hafıza/CHANGE_REQUESTS) + `X-Admin-Key` katmanı:
  void (artık 422 void-üstüne-void) / YENİ unvoid (valid + iki evren replay) /
  /admin/replay / ping. Geçmiş kartındaki herkese açık void düğmesi KALDIRILDI.
  Panel v1: maç void/geri al listesi + tüm-replay + oyuncu adı düzeltme (PATCH).
  E2E tarayıcıda PASS (şifre kapısı 403/204, void↔unvoid+replay determinizmi,
  rename, 359px stack).
- **Tamamlandı:** ADMIN_KEY secret'ı VPS'te girildi ve doğrulandı (canlı `/admin/ping`
  204); canlı maç #22 (1736190243) unvoid ile geri getirildi (25/25 maç valid,
  iki evren replay). Kalan tek açık: oyuncu #5 "YETİ VE PİÇİ" yeni nick'i —
  arkadaşın backfill'i otomatik düzeltir (isim tazeleme fix-2a canlıda).

## 2026-08-19: fix-3 — panel sertleştirme + iç düzen (İNCELEME SONRASI)
- Tetikleyici: fix-2 sonrası iki bağımsız inceleme. Bulgular: (a) void kapatıldı ama
  `roulette/unlink` + `PATCH/POST /players` açık kalmıştı (aynı risk sınıfı),
  (b) ASCII olmayan `ADMIN_KEY` doğru girilse bile 403 → panel sessizce kilitli
  (header latin-1; ampirik doğrulandı), (c) status yazımı + replay atomik değildi,
  (d) `/admin/ping` sınırsız şifre oracle'ı, (e) panel tek uzun sayfaydı.
- Teoman kararları: kapsam genişletsin; `positions`/`items` AÇIK kalsın (collector
  `backfill-*` bağımlılığı — arayüz panele taşınır); panel sekmeli/aranabilir olsun,
  TÜM maçlar görünsün; hız sınırı gelsin. Ayrıntı: CHANGE_REQUESTS 2026-08-19 fix-3.

## 2026-08-17/19: GÖREV 18-23 (PR #56-#63) — hepsi CANLIDA
- 18 Geçmiş delta = efektif score farkı · 19 KDA gösterimi · 20 Manuel ekranı
  kaldırıldı (Sağlık kendi satırında) · 21 Seçim danışmanı (S3, advisor.js, rafta
  değil ama 21-FIX'e evrildi) · 21-FIX Eşleşme Optimizasyonu (M1 Sahne, mo-;
  S3 rafta) + negatif counter uyarısı · 22 sol panel gruplaması (GRUP ORTAMI /
  ŞAMPİYON SEÇİMİ) · 23 RULET (PR #63): çekiliş ekranı, migration 0006,
  /roulette uçları, oto-eşleşme/unlink, 3 rozet, `status='roulette'` rating dışı,
  void edilemez (409); eşya havuzu kanonik id düzeltmesi (132→112, mod
  varyantları elendi).

## 2026-08-16: aktif engine `openskill-pl-blend20-v1` — CANLIDA TAMAM
- Teoman kararı (simülasyon destekli, CHANGE_REQUESTS 2026-08-16): W/L %20 + perf %80
  (`mu_eff = 0.2*mu + 0.8*(25+20*(P_avg-1))`). blend50 tanımlı kaldı, aktif değil.
- Testler: rating 156 · backend 251 · collector 479; E2E scratch'te iki evren replay
  determinizmi + leaderboard formülü + eski engine satırlarının korunumu PASS.
- PR #47 merge + deploy + canlıda `POST /admin/replay` KOŞULDU (Teoman); canlı
  leaderboard simülasyonun w=0.20 kolonuyla birebir doğrulandı (Konna 7.45 ...).

## 2026-08-16: GÖREV 17 — sol navigasyon (K1 "Sade Ray") CANLIDA
- new_modules.md'de GÖREV 17 yeniden tanımlandı (frontend rebuild); eski sinerji
  maddesi artık GÖREV X. Teoman kararları (AskUserQuestion): 4 konsept artifact'ından
  K1; masaüstünde hep açık sabit panel; düz liste (gruplamaya hazır); dil/API
  kontrolleri panel altına. PR #49 merge + deploy edildi.
- webui kabuğu: `#sb-app` / `#sb-nav` / `#sb-scrim` / `#sb-burger`, `sb-` öneki;
  <880px çekmece + scrim + `body.sb-lock`; `.tab` → `.sb-item`. 2 yeni i18n anahtarı.
- Deploy sonrası olay: tarayıcı cache'i eski style.css'i tuttu → stilsiz görünüm
  (sunucu doğruydu, hard refresh çözdü). Kalıcı çözüm PR #52 (statik yanıtlara
  `Cache-Control: no-cache`, backend 260 test) — AÇIK, merge Teoman'da; merge
  sonrası 00-ortak test tabanı 260'a güncellenecek. Arkadaşlara bir defalık
  "bozuk görünürse Ctrl+F5" notu gerekir.
- Takip (GÖREV 17'den bağımsız, önceden var): Sıralama tablosu ≤~330px'te ~28px
  taşıyor (EN, rating-sub nowrap); Geçmiş kartlarının takım sütunları (200px×2)
  ~<410px'te taşıyor.

## Canlı sistem
- https://lol.teomanagir.com — K8s/VPS, TLS, günlük yedek. 18+ maç, 14+ oyuncu
  (grup büyüyor: utK, XqRahSe4d, STAJYERARKACİZGİ yeni).
- CI/CD: main push = test → GHCR image → SSH deploy (`cideploy@`, zorunlu-komut;
  anahtar `SSH_DEPLOY_KEY_B64` + `SSH_KNOWN_HOSTS` secret'ları; ssh öncesi
  sızdırmasız anahtar doğrulama adımı var). 6443 dışarıya KAPALI.
- Repo PUBLIC sürecinde: fixture'lar anonim, VPS raporları kaldırıldı, PR/issue
  metinleri tarandı (temiz). Teoman tarafı: ayarlar + visibility flip.
- Collector: tek exe (PyInstaller), ilk açılış sihirbazı, oto-yetişme
  (CATCHUP_DAYS=14), tiresiz `backfill` alias. SR-only filtre (yalnız Sihirdar
  Vadisi custom'ları; PR #24) canlıda; exe 2026-08-14'te yeniden derlendi,
  arkadaşlara dağıtım Teoman'da.
- Backend: sıra-dışı ingest'te iki evren otomatik replay (2026-08-13'te canlıya çıktı).

## Tamamlanan görevler (new_modules.md)
0 rol rating evreni · 1 oyuncu profili · 2 haftanın enleri · 3 nemesis ·
4 harita rol enleri · 5 collector exe · 6 i18n (tr/en) · 7 public repo hazırlığı ·
8 maç detay ekranı (PR #23) · 9 maç detayı KS1 modernizasyonu (global ölçek +
ibre + sade TOPLAM; 11 konsept + 5 varyant artifact'ından Teoman seçimi) ·
10 profilde rating tarihçesi grafiği (GET rating-history + GET /matches/{id}) ·
11+12 rozetler + MVP (13 rozetlik katalog + Sonsuz Bench; GET /players/{id}/badges,
salt-okur türetilmiş; profilde pb- vitrini) · 13 collector sağlık paneli
(heartbeat + CLIENT_ID + migration 0004; webui ch- görünümü Manuel'den girişli) ·
14 eşya build'leri (BUILD sekmesi + Data Dragon build-time vendoring
`deploy/fetch_ddragon.py` sürüm 16.16.1 + migration 0005 + backfill-items +
profilde favori eşya; varlıklar gitignore'lu, dd-/mb-/fi- blokları) ·
15 boş slot hatası (global .empty tuzağı, 4. kurban) · 16 Collector Remaster
(tkinter arayüz `gui.py`/`commands.py`/`updates.py`, sürüm 0.3.0, CI release
`release.yml`: v* etiketi → exe GitHub Release'e; güncelleme bildirimi bant+link) ·
17 sol navigasyon paneli (K1 "Sade Ray", PR #49; ayrıntı yukarıdaki bölümde).

## 2026-08-14/15 diğer işler
- META sekmesi (M1 tasarımı; `webui/assets/meta/tiers.json` + `deploy/fetch_meta.py`
  OP.GG'den yarı otomatik, --write onaylı; alt çubuk 6 sekme, vw-tabanlı punto).
- Geçmiş + maç detayında resmî rol ikonları (`pos-ico`, CommunityDragon vendored);
  Geçmiş kartlarında şampiyon portreleri; maç detayında ada tık → profil
  (backStack geri zinciri); trinket 7. slota sabit; favori karakter = en çok
  KAZANILAN (wins alanı); display_name XSS kaçışlaması (12 nokta, tam denetim).
- backfill-items canlıya koşuldu (15 maç/150 envanter); HANDOFF/ORCHESTRATION
  docs/ altına taşındı (CLAUDE.md kökte).

## Açık not
- İLK RELEASE bekleniyor: `git tag v0.3.0 && git push origin v0.3.0` → CI exe'yi
  Release'e ekler; arkadaşlara releases/latest linki gönderilir (GÖREV 13+14+16
  tek dağıtımda; sonraki sürümlerde pencere kendisi haber verir).
- Data Dragon patch güncellemesi: `deploy/fetch_ddragon.py` DDRAGON_VERSION +
  redeploy; META verisi: GÖREV 34'ten beri Kontrol Paneli → Meta (tohum dosya için
  `deploy/fetch_meta.py --write` hâlâ çalışır, isteğe bağlı).
- new_modules.md'de bekleyen: GÖREV X (sinerji seçiminde perf katkısı — tartışma
  aşamasında; eski "GÖREV 17 sinerji" maddesinin yeni adı).
Ayrıntı ve kararlar: `docs/CHANGE_REQUESTS.md`.

## Açık işler
Not: Görev listesi `new_modules.md` YEREL-ONLY'dir (gitignore'lu, public repo'da
yok — Teoman'ın PC'sinde repo kökünde durur; orkestratör oradan okur).
- Canlıda 2 eski maçın pozisyonları eksik (#16=1734940206, #17=1734956802;
  selectedPosition'ı boş gönderen client'ın exe-öncesi kayıtları). Çare: Teoman
  UI'dan elle giriyor / arkadaş `backfill-positions` koşuyor. Kod işi DEĞİL.
- İzleme: o client'tan MH-format yetişme maçı boş rolle gelirse ham
  `raw_archive/<gameId>.json` istenip MH'ye öncelik katmanı eklenecek (henüz gerekmedi).
- Uzak vizyon: GÖREV IMPOSSIBLE (mobil app, hesaplar, lobi oylaması) — başlamadı;
  savunulan kararların Teoman onayıyla revizyonunu gerektirir.
- Faz 2 pair-synergy rating modeli KAPSAM DIŞI (gösterim sinerjisi zaten var).

## Bilinen tuzaklar (özet — İŞLETİM DEFTERİ: docs/HANDOFF.md, mutlaka oku)
- Kritik üçlü: git commit ÇIKTISINI doğrula (sessiz düşebilir) · gh'a çok satırlı
  metin HEP --body-file ile · etiket daima güncel MAIN'de atılır (workflow tanımı
  etiketlenen commit'ten okunur). Tamamı + worker/doğrulama dersleri HANDOFF'ta.
- GitHub Actions pull_request bazen run üretmez → PR'ı close/reopen.
- Yerel `backend/data/lol_balance.db` ESKİ kopyadır (10 maç, pozisyonsuz) —
  canlı DB değil; E2E'de rol senaryosu için scratch kopyaya elle pozisyon yazılır.
- OneDrive altındaki repo yolu; PowerShell 5.1 tırnak tuzakları → çok satırlı
  python'ı dosyaya yazıp koş.
