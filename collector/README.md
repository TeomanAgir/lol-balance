# LCU Collector

LoL client'ın çalıştığı Windows PC'de koşan Python servisi. Biten **custom** maçların
end-of-game verisini LCU API'den çeker, `docs/ingest_contract.md` formatına normalize
eder ve backend'e POST eder.

> **Arkadaşlara dağıtım (Python gerektirmez):** tek dosyalık
> `LoLBalanceCollector.exe` — derleme ve kullanım talimatı
> [`packaging/README.md`](packaging/README.md). Exe ilk açılışta `.env` yoksa
> sihirbazla sorar ve tüm dosyalarını **exe'nin yanına** yazar.

> **0.5.0 (GÖREV 41): collector yalnız HESAPLA çalışır.** İlk açılışta giriş ekranı gelir
> (e-posta + şifre), gruplar hesaptan gelir. API anahtarı artık sorulmaz ve normal
> işleyişte kullanılmaz; tek kullanımı "Yeni grup kurulumu (anahtarla)" gelişmiş
> seçeneğidir. Gönderilen maçlar sitede **onaya düşer** (grup admini gönderdiyse
> kendiliğinden onaylanır). Ayrıntı: [Hesap-öncelikli çalışma](#hesap-öncelikli-çalışma-ve-maç-onayı-görev-41-sürüm-050).

## Kurulum

Gereksinim: Windows 10/11, Python 3.11+, LoL client kurulu.

```powershell
cd lol-balance
py -m pip install -r collector\requirements.txt
copy collector\.env.example collector\.env
notepad collector\.env   # LOL_DIR, BACKEND_URL doldurun
py -m collector login     # hesabınla giriş (e-posta + şifre)
```

### .env alanları

| Alan | Zorunlu | Açıklama |
|---|---|---|
| `LOL_DIR` | evet | LoL kurulum dizini (client açıkken içinde `lockfile` oluşur), ör. `C:\Riot Games\League of Legends` |
| `BACKEND_URL` | evet | Backend adresi, sondaki `/` olmadan, ör. `http://127.0.0.1:8000` |
| `API_KEY` | hayır (eski) | 0.4.0 anahtarlı kurulumdan kalabilir; 0.5.0'da **kullanılmaz** (silinmez de). Hesapla giriş: `account.dat` |
| `MIN_KNOWN` | hayır (6) | Backfill roster filtresi eşiği: 10 katılımcıdan en az kaçı bilinen oyuncu olmalı |
| `POLL_INTERVAL_S` | hayır (2.5) | Gameflow polling aralığı (saniye) |
| `CATCHUP_DAYS` | hayır (14) | Canlı modda açılışta koşan oto-yetişme penceresi (gün); `0` = kapalı |
| `CLIENT_ID` | hayır (hostname) | Cihaz adı; ingest gövdesine ve heartbeat'e girer. Trim'lenir, 64 karaktere kırpılır. Sihirbaz sorar; eski kurulumlarda alan yoksa çalışma zamanında hostname kullanılır (sihirbaz yeniden koşmaz) |
| `HEARTBEAT_MINUTES` | hayır (5) | Canlı modda backend'e sağlık bildirimi aralığı (dakika); `0` = kapalı |

Ortam değişkenleri `.env` dosyasındaki değerleri ezer.

`.env` arama sırası: **uygulama dizini** → çalışma dizini (`./.env`). Uygulama dizini
kaynaktan çalışırken `collector/`, paketlenmiş exe'de exe'nin bulunduğu klasördür
(`config.app_dir()`). `raw_archive/`, `outbox/` ve `seed_roster.json` de aynı köke bağlıdır.

### Kurulum sihirbazı

`.env` hiç yoksa (ve gerekli alanlar ortam değişkenlerinde de yoksa) program ilk
açılışta interaktif olarak sorar: backend adresi (varsayılan canlı URL), LoL klasörü —
önce kayıt defteri → Riot metadata → bilinen yollar sırasıyla otomatik aranır, bulunursa
yalnızca onaylatılır — ve cihaz adı (`CLIENT_ID`; varsayılan öneri bilgisayar adı,
Enter = kabul). **API anahtarı sorulmaz** (GÖREV 41); ardından hesapla giriş yapılır.
Sihirbazı sonradan tekrar çalıştırmak için `--setup`.

## Çalıştırma

### Arayüz (argümansız — GÖREV 16)

```powershell
cd lol-balance
py -m collector          # exe: çift tıklama
```

Argümansız çalıştırma **tkinter penceresini** açar (sıfır ek bağımlılık). Pencerede:

- **Durum bandı** — bağlantı/canlı durum (`LoL client bekleniyor`, `canlı — maç
  bekleniyor`, `bağlantı koptu, yeniden bağlanılıyor` ...) ve son işlenen maç.
- **Gömülü log alanı** — normalde terminale düşen tüm log satırları pencerenin
  içinde akar (logging handler → thread-safe kuyruk → Text widget). En eski
  satırlar 1500'ü aşınca kırpılır.
- **Hesap bandı** — giriş yoksa giriş paneli; giriş varsa e-posta + gruplar (oyuncu adın,
  admin olduğun gruplarda "yönetici") + `Çıkış`.
- **Grup bandı** — `Grup:` seçicisi: hesabının grupları (seçim kalıcıdır). GÖREV 41'den
  beri anahtar profili ekleme/adlandırma/silme düğmeleri YOK.
- **Düğmeler** — `Canlı Başlat/Durdur` · `Maçları Tara` (backfill) · `İlk Kurulum
  Taraması` · `Ayarlar` · sağda gelişmiş `Yeni grup kurulumu (anahtarla)...`.
  `Eşyaları Doldur` / `Rolleri Doldur` GÖREV 41'de kalktı (uçlar grup admini rolüne
  geçti; admin rol düzeltmesini sitedeki Yönetim sekmesinden yapar, CLI komutları duruyor).
- **Gönderim durumu** — her gönderilen maç için log'da ve durum bandındaki son maç
  satırında `onay bekliyor` / `işlendi` / `reddedilmiş`.
- **Sarı güncelleme bandı** — açılışta GitHub Releases'e tek bir istek atılır;
  yeni sürüm varsa "Yeni sürüm X.Y.Z — İndir" görünür ve düğme
  `https://github.com/TeomanAgir/lol-balance/releases/latest` adresini tarayıcıda
  açar. Erişilemezse (internet yok, GitHub 403 ...) **sessizce geçilir**;
  güncelleme kontrolü hiçbir koşulda programı etkilemez. Otomatik güncelleme
  YOKTUR (bilinçli: GÖREV 16 kararı, v2'ye ertelendi).

Aynı anda tek iş çalışır: bir iş sürerken diğer düğmeler kilitlenir (canlı mod
kendi düğmesini "Durdur" olarak açık tutar). İşler arka plan thread'indedir,
pencere donmaz; çalışan iş varken pencere kapatılmak istenirse onay sorulur.

İlk açılışta `.env` yoksa kurulum sihirbazı **tkinter diyaloglarıyla** koşar —
soru akışı, doğrulamalar ve `.env` yazımı konsol sihirbazıyla **aynı koddur**
(`wizard.run_wizard`, yalnız G/Ç uçları değişir).

> tkinter bulunamazsa (kaynaktan koşan minimal Python kurulumu) pencere yerine
> konsol canlı moduna düşülür ve bu durum ekrana yazılır.

### Canlı mod (konsol)

```powershell
cd lol-balance
py -m collector --console
```

`--console`, GÖREV 16 öncesindeki argümansız davranışın **birebir aynısıdır**
(pencere açılmaz, log terminale akar, Ctrl+C ile durur). Tüm diğer CLI komutları
(`backfill`, `backfill-positions`, `backfill-items`, `--setup`, `--dry-run`,
`--since`) da terminalden çalışır — GÖREV 41'den beri yalnız **hesapla giriş yapılmışken**
(`login`/`logout`/`--setup` hariç); giriş yoksa komut ne yapılacağını söyleyip çıkar.

- `gameflow-phase`'i poll'lar; `EndOfGame` fazına **geçişte** bir kez tetiklenir
  (aynı maç için gameId ile dedupe — restart'a dayanıklı, `raw_archive/` üzerinden).
- Yalnızca custom maçlar gönderilir. Karar `gameType == "CUSTOM_GAME"` ile verilir;
  `queueId == 0` yalnızca fallback'tir ve **gerçek veride güvenilmezdir** (canlı EOG
  bloğunda `queueId` alanı hiç gelmez ve `queueType` "NORMAL" yazar; match-history
  liste sayfasında custom'lar 3110/3100/3130 gibi queueId'lerle döner).
  Normal/ranked maçlar sessizce atlanır. Canlı modda roster filtresi **yoktur**;
  yanlışlıkla yakalanan bir custom, web UI'dan void edilebilir.
- Ham EOG payload'ı her durumda `collector/raw_archive/{gameId}.json` olarak saklanır.
- **Eşya envanteri (GÖREV 14):** her katılımcıya maç sonu envanteri (`items`) eklenir —
  canlı EOG'de oyuncunun `items` dizisinden, backfill'de `item0..item6` slotlarından.
  Ham sıra korunur (son eleman genelde trinket), boş slotlar (`0`) atılır, en fazla 7
  eşya gider. Kaynakta hiç eşya bilgisi yoksa alan gövdeye **hiç konmaz** (eski
  exe'lerle aynı davranış; backend `NULL` saklar). Envanteri gerçekten boş olan
  katılımcı `[]` ile gider — "bilgi yok" ile "boş envanter" farklı şeylerdir.
- `played_at` maçın **gerçek bitiş anıdır**: payload'daki `endOfGameTimestamp`'ten okunur
  (gerçek LCU şeması bu alanı taşır). Böylece proses gecikmesi, outbox retry ya da geç
  işleme maç zamanını kaydırmaz. Alan gelmeyen eski sürümlerde yakalama anına düşülür.
- Client kapalıysa bekler, bağlantı koparsa yeniden bağlanır.
- **Oto-yetişme:** LCU'ya her bağlandığında (ilk bağlantı ve yeniden bağlanmalar dahil)
  canlı döngüye geçmeden önce son `CATCHUP_DAYS` gün (varsayılan 14, `0` = kapalı)
  için sınırlı bir backfill koşar — collector kapalıyken oynanan custom'lar da
  toplanır. Aynı roster filtresi ve kronolojik gönderim kuralları geçerlidir; çift
  gönderim idempotency sayesinde zararsızdır. Yetişme herhangi bir nedenle
  başarısız olursa (backend erişilemez, roster boş, LCU hatası) **canlı mod
  engellenmez**: hata loglanır, döngü başlar.
- **Cihaz kimliği ve heartbeat (GÖREV 13):** gönderilen her maç gövdesinde üst
  seviye `client_id` alanı bulunur (`.env` `CLIENT_ID`, yoksa hostname). Ayrıca
  `POST /health/heartbeat` ile `{client_id, version, outbox_pending}` bildirilir:
  LCU'ya bağlanınca, canlı modda her `HEARTBEAT_MINUTES` dakikada (varsayılan 5,
  `0` = kapalı) ve backfill/yetişme bitiminde. Heartbeat **hiçbir koşulda** maç
  toplamayı engellemez: her hata loglanıp yutulur ve başarısız heartbeat
  `outbox/`'a yazılmaz (orası yalnız maç payload'ları içindir). GÖREV 13
  öncesinden kalmış `client_id`'siz outbox dosyaları olduğu gibi gönderilir.

### Backfill modu

```powershell
py -m collector --backfill              # tüm geçmiş
py -m collector --backfill --since 2026-06-01
py -m collector backfill --since 2026-06-01   # aynısı (tiresiz alias)
```

Kendi hesabının LCU match history'sini sayfalayarak geriye tarar; custom olan ve
**roster filtresinden** geçen maçları normalize edip gönderir.

- Bilinen oyuncu kümesi = backend `GET /players` (riot_id) ∪ `collector/seed_roster.json`.
- `seed_roster.json` repo'da **boş** (`[]`) gelir; şablonu
  [`seed_roster.example.json`](seed_roster.example.json) dosyasındadır. Backend'de
  oyuncu varsa dosyaya hiç dokunmanız gerekmez (küme backend'den gelir); dosya boş
  ya da hiç yoksa collector düzgün çalışır.
- Sistem tamamen boşken (backend'de de oyuncu yokken) ilk backfill için dosyayı
  elle doldurun — düz riot_id listesi:
  ```powershell
  copy collector\seed_roster.example.json collector\seed_roster.json
  ```
  ```json
  ["Player01#TR1", "Player02#TR1", "Player03#EUW"]
  ```
  > Bu dosya arkadaşlarınızın gerçek Riot ID'lerini taşır; public bir fork'a
  > doldurulmuş halde commit etmeyin.
- Maçın 10 katılımcısından en az `MIN_KNOWN` (default 6) tanesi bilinen kümedeyse maç
  gönderilir. Bilinmeyen katılımcılar backend'de otomatik oyuncu kaydı oluşturur.
- Çift gönderim zararsızdır: idempotency backend'de `source_game_id` ile sağlanır;
  backfill'i istediğiniz kadar tekrar koşabilirsiniz.
- Gönderim kronolojiktir: adaylar önce toplanır, tarama bitince `played_at`'e göre
  eskiden-yeniye gönderilir; böylece incremental rating doğru sırayla işler ve
  backfill sonrası manuel `POST /admin/replay` gerekmez.
- Kazananı olmayan ve 300 saniyeden kısa süren maçlar **remake** sayılıp sessizce
  atlanır (hata değildir; backend zaten < 300 sn maçları void'ler).
- Bazı LCU sürümleri sayfalama indekslerini yok sayıp hep aynı listeyi döndürür;
  görülen gameId'ler izlenir ve yeni maç içermeyen ilk sayfada tarama sonlanır.

### Rol (position) backfill

```powershell
py -m collector backfill-positions --dry-run   # ne gönderileceğini göster
py -m collector backfill-positions             # backend'e yaz
```

> **GÖREV 41:** `PUT /matches/{id}/positions` grup admini rolü ister. Admin olmayan
> hesapta ilk maçta 403 alınır; komut "yalnız grup yöneticisi" mesajıyla durur.

`raw_archive/` altındaki **daha önce toplanmış** maçların rollerini çözüp canlı
backend'e yazar (LCU client'a ihtiyaç duymaz). Arşivde iki format bulunur ve ikisi de
desteklenir: backfill'den gelen match-history kaydında açık position alanı yoktur
(tahmin zinciri koşar), canlı EOG bloğunda vardır (`selectedPosition` doğrudan okunur,
10/10 rol; bazı patch'lerde boş string gelir — o zaman `detectedTeamPosition` devralır,
bkz. "Rol tahmini"). Akış: her ham maç için rol çözümü →
`GET /matches` ile `source_game_id → match.id` → `GET /players` ile `puuid → player_id`
→ `PUT /matches/{id}/positions`. Sadece çözülebilen roller gönderilir (kısmi güncelleme),
`null` kalanlar gönderilmez; böylece web UI'dan elle düzeltilmiş bir rol ezilmez.
Backend'de bulunmayan maç / eşleşmeyen oyuncu uyarı yazdırır, tarama devam eder.
Komut idempotenttir, tekrar tekrar koşturulabilir.

> `GET /matches` limiti 200'dür: 200'den eski maçlar bu komutla güncellenemez.

### Eşya (items) backfill

```powershell
py -m collector backfill-items --dry-run   # ne gönderileceğini göster
py -m collector backfill-items             # backend'e yaz
```

> **GÖREV 41:** rol backfill'i gibi yalnız grup admini (aksi 403 → anlaşılır mesajla durur).

Rol backfill'inin birebir aynı deseni, tek fark taşınan veri: `raw_archive/` altındaki
maçların **maç sonu envanterlerini** canlı backend'e yazar (GÖREV 14; LCU client'a
ihtiyaç duymaz). Her iki arşiv formatı da desteklenir — canlı EOG bloğunda oyuncunun
`items` dizisi, match-history kaydında `item0..item6` slotları. Akış: her ham maç için
envanter çözümü → `GET /matches` ile `source_game_id → match.id` → `GET /players` ile
`puuid → player_id` → `PUT /matches/{id}/items`.

- Arşivde eşya **bilgisi olmayan** katılımcı gönderilmez (kısmi güncelleme); envanteri
  boş olan `[]` ile gönderilir.
- Ham arşiv otoritedir: gönderilen değer backend'deki mevcut değerin üzerine yazar,
  komut idempotenttir, istendiği kadar tekrarlanabilir.
- **Rating'e etkisi yoktur**, replay tetiklemez (rol backfill'inden farkı budur).
- Backend'de bulunmayan maç / eşleşmeyen oyuncu uyarı yazdırır, tarama devam eder.
  `GET /matches` limiti burada da 200'dür.

## Rol tahmini (position)

LCU custom maçlarda gerçek rol atamasını **hiç vermez** ve ham veride görünen
`timeline.lane` alanı Riot'un tahminidir — custom'larda bozuktur (10 gerçek maçta 100
katılımcının 36'sı "JUNGLE" etiketli, oysa gerçek ormancı 20; "TOP" etiketi yalnızca 7
kez geçiyor). Buna karşılık **Smite** (spellId 11) kusursuz sinyaldir.

`role_infer.py` bu yüzden takım başına bir kısıt zinciri koşar:

| # | Rol | Kural |
|---|---|---|
| 1 | JUNGLE | Smite taşıyan |
| 2 | UTILITY | kalanlar içinde `lane=BOTTOM` + `role` destek türevi |
| 3 | BOTTOM | kalanlar içinde `lane=BOTTOM` + `role` carry türevi; yoksa tek kalan BOTTOM |
| 4 | MIDDLE | kalanlar içinde `lane=MIDDLE` |
| 5 | TOP | kalanlar içinde `lane=TOP` etiketli tam 1 kişi |
| 6 | eleme | atanmamış **tam 1 kişi** ve boş **tam 1 rol** kaldıysa eşle |

Her adım **tam bir aday** bulursa atar; 0 veya 2+ aday varsa o rol `null` kalır ve
adaylar havuzda kalır — **tahmin zorlanmaz**. Kısmi sonuç geçerlidir; eksik kalan
roller web UI'daki maç detayından düzeltilir (`PUT /matches/{id}/positions`).

- **Rol önceliği üç katmandır** (ingest_contract "Rol önceliği", 2026-08-13 revizyonu):
  (a) ham veride **açık** bir position alanı (`selectedPosition`/`position`, boş olmayan)
  varsa o kazanır; (b) açık alan boşsa Riot'un kendi tespiti **`detectedTeamPosition`**
  kullanılır — bazı patch'lerde custom draft EOG'unda `selectedPosition` 10/10 boş string
  gelirken bu alan 10/10 dolu gelir (kanıt: gameId 1734940206, anonimleştirilmiş fixture
  `eog_custom_detected.json`); yalnızca kanonik rol adları kabul edilir, tanınmayan değer
  zincire düşer; (c) ikisi de yoksa kısıt zinciri. Boş string hiçbir katmanda değer
  değildir. Bu öncelik kuralı tek yerde, `normalizer.positions_from_raw()` içinde durur;
  hem normalize yolu hem `backfill-positions` onu kullanır.
- 10 gerçek maçta ölçüm: 20 takımın **19'u** 5/5 çözüldü (**98/100 pozisyon**), 20/20
  Smite taşıyıcısı doğru JUNGLE. Tek istisna 1734450310 / takım 200: kalan iki oyuncunun
  ikisi de `TOP/DUO` etiketli, ayırt edilemez → MIDDLE ve TOP null (bkz.
  `tests/test_role_infer.py`, ölçüm testle sabitlenmiştir).
- EOG bloğunda lane/role alanı yoktur → tahmin zinciri orada yalnızca JUNGLE'ı çözer.
  Ancak **gerçek EOG bloğu açık `selectedPosition` alanı taşır** (2026-08-11 tarihli
  canlı maç 1734664864'te 10/10 dolu ve `detectedTeamPosition` ile tutarlı), bu yüzden
  canlı modda pozisyonlar pratikte tahmine hiç düşmeden tam gelir; zincir yalnızca
  emniyet ağıdır. Match-history yolunda (`--backfill` / `backfill-positions`) açık alan
  yoktur, orada zincir çalışır.

## Çoklu grup (GÖREV 36)

> **GÖREV 41 notu:** aşağıdaki anahtar profilleri (`.env` `API_KEY` + `groups.json`) 0.4.0
> içindir; 0.5.0'da normal işleyişte KULLANILMAZ (dosyalar silinmez). Hesap modunda
> gruplar hesaptan gelir; **otomatik yönlendirme kuralı aynen geçerlidir**.

Spec: `docs/ingest_contract.md` "Çoklu grup — collector tarafı". Backend'de grup = API
anahtarı; collector birden fazla grubun anahtarını saklayıp her maçı doğru gruba yollar.
Payload ve uçlar değişmez.

- **Profiller:** ilk profil `.env`'deki `API_KEY`'dir (dosyaya dokunulmaz; eski tek
  anahtarlı kurulum hiçbir şey yapmadan aynen çalışır, sihirbaz yeniden açılmaz). Ek
  profiller (etiket + anahtar), etiketler ve seçili grup pencereden yönetilir ve
  `groups.json`'a (exe'nin yanında; kaynakta `collector/`, gitignore'lu) yazılır.
  İlk profil yeniden adlandırılabilir ama silinemez (anahtarı `Ayarlar`/`--setup` ile
  değişir). Anahtar ekrana yalnız maskeli (`abc*****`) yazılır, log'a hiç yazılmaz.
  `BACKEND_URL` ortaktır.
- **Otomatik yönlendirme** (canlı EOG, MH fallback, oto-yetişme, `Maçları Tara`):
  roster filtresi (`MIN_KNOWN`) her grubun kendi `GET /players` listesine karşı ayrı
  değerlendirilir; tek grup geçerse o, birden fazlası geçerse seçili grup (geçenler
  arasındaysa), değilse en çok tanınanı olan (eşitlikte profil sırası); hiçbiri
  geçmezse maç atlanır. Bir maç en fazla bir gruba gider. `seed_roster.json` yalnız
  ilk profile sayılır. **Tek profilde canlı mod eskisi gibi filtresizdir.** Çoklu
  grupta canlı maç hiçbir grubu geçmezse atlanır ama ham kaydı arşivdedir; sonraki
  yetişme/tarama onu yine değerlendirir.
- **Outbox:** ilk profilin kayıtları `outbox/*.json` (hedefsiz eski kayıtlar da ilk
  profile aittir); diğer grupların kayıtları `outbox/groups/<grup-kimliği>/` altındadır
  ve yalnız o grubun anahtarıyla yeniden denenir. Silinmiş bir grubun kayıtları
  gönderilmez, silinmez; pencere ve log uyarır.
- **Heartbeat** her profile ayrı gider (her grubun sağlık paneli cihazı görür).
  `Eşyaları/Rolleri Doldur` (`backfill-items` / `backfill-positions`) **seçili gruba**
  karşı çalışır.
- **İlk Kurulum Taraması** (yeni/boş grup için): roster filtresi KAPALI olarak son
  `max(CATCHUP_DAYS, 30)` günün özel Sihirdar Vadisi maçlarını (remake hariç, en fazla
  50) tarar ve **hiçbir şey göndermeden** tarih + süre + oyuncu adlarıyla listeler.
  İşaretlediğin maçlar onaydan sonra kronolojik sırayla **seçili gruba** gönderilir
  (oyuncular orada otomatik oluşur). Otomatik akışların hiçbiri filtreyi kapatmaz.
- Grup seçici/yönetimi bir iş (canlı mod dahil) çalışırken kilitlidir; seçimi
  değiştirmek için canlı modu durdur.

## Hesapla giriş (GÖREV 39, sürüm 0.5.0)

Spec: `docs/auth_contract.md` §3, §4, §8. API anahtarı yerine hesapla (e-posta + şifre)
giriş yapılır; gruplar hesaptan gelir (`groups.json` / anahtar gerekmez).

- **Giriş:** pencerede giriş paneli (e-posta, şifre, cihaz adı) ya da
  `python -m collector login [--email E] [--label CİHAZ]` → `POST /auth/device-login`.
  Şifre SAKLANMAZ ve log'a yazılmaz. Cihaz token'ı exe'nin yanında `account.dat`'ta
  Windows DPAPI ile (kullanıcıya bağlı) şifreli durur; başka PC/kullanıcıda açılmaz.
  Windows dışında güvenli saklama olmadığı için giriş kaydedilmez (düz metne düşülmez).
- **Hesap modu** (`account.dat` varsa): bütün istekler `Authorization: Bearer` + `X-Group`
  ile atılır, `X-API-Key` hiç gönderilmez. Gruplar `GET /auth/me`'den gelir (son liste
  önbellekte tutulur; ağ yoksa onunla devam edilir). Otomatik yönlendirme (GÖREV 36) aynen
  çalışır; seçili grup hesap kaydında saklanır. Outbox: `outbox/account/<grup>/`.
- **Oturum düşerse (401):** maçlar outbox'ta KALIR, istek atılmaz; pencere giriş panelini
  açar. Yeniden girişten sonra bekleyenler kendiliğinden gönderilir (CLI'da başka bir
  terminalden `collector login` yeterli). **403** (grubun üyesi değil): kayıt outbox'ta
  kalır, aynı oturumda o grup yeniden denenmez. **429**: bekleyip yeniden dener.
- **Çıkış:** pencerede "Çıkış" ya da `python -m collector logout` — sunucudaki cihaz
  oturumu iptal edilmeye çalışılır, yerel `account.dat` her durumda silinir.
- İlk açılış sihirbazı API anahtarı SORMAZ; ardından giriş paneli açılır.
- Anahtar modunun akıbeti: bkz. aşağıdaki GÖREV 41 bölümü.

## Hesap-öncelikli çalışma ve maç onayı (GÖREV 41, sürüm 0.5.0)

Spec: `docs/admin_contract.md` §4, §5, §6, §10.

- **Hesapla giriş tek yoldur.** Giriş yoksa pencere yalnız giriş panelini gösterir, CLI
  komutları girişe yönlendirir. 0.4.0'dan yükselen (`.env`'de `API_KEY` olan) kurulum
  anahtarla **sessizce çalışmaz**: giriş paneli bir geçiş notuyla açılır. `.env`,
  `groups.json` ve outbox **silinmez, değiştirilmez** — yalnız kullanılmaz.
- **Maçlar onaya düşer.** Gönderim yanıtı `{match_id|null, duplicate, status,
  submission_id}`; `status` log'da ve durum bandında gösterilir: `onay bekliyor`
  (`pending`), `işlendi` (`approved` — grup admini/süper yönetici gönderdiyse
  kendiliğinden), `reddedilmiş` (`rejected`; aynı maç yeniden gönderilirse de öyle kalır).
  Hiçbir akış `match_id`'nin dolu olmasına dayanmaz. Tarama özetleri durum dağılımını yazar.
- **Gönderen maçta olmalı.** Backend, hesabın bağlı Riot hesaplarından hiçbiri maçta
  değilse 403 verir. Collector LoL client'ta açık hesabın puuid'ini `auth/me`'deki bağlı
  hesaplarla karşılaştırır ve bağlı değilse gönderimden ÖNCE uyarır (ör. bağlanmamış ikinci
  hesap).
- **Kalıcı retler (403):** "kendi maçın değil" ve "maç gönderme engeli" kayıtları yeniden
  denenmez; `rejected/` altına taşınır, yanına sebep dosyası (`<maç>.reason.txt`) yazılır.
  "Grubun üyesi değil" 403'ü ve 401 (oturum düştü / hesap askıya alındı) eskisi gibi
  kaydı outbox'ta tutar. Askıya alınmış hesabın girişi ayrı mesajla reddedilir.
- **Anahtar modundan kalan outbox** (`outbox/*.json`, `outbox/groups/<id>/*.json`): hesap
  modunda hesabın grupları üzerinden **otomatik yönlendirmeyle** (`MIN_KNOWN` eşiği, tek
  grupta da) gönderilir. Grubu belirlenemeyen kayıt yerinde kalır, sayısı log'a/pencereye
  yazılır; hiçbir kayıt silinmez. Deneme en çok 5 dakikada bir yapılır (roster çekimi).
- **Yeni grup kurulumu (anahtarla)** — gelişmiş düğme, yalnız üyelerinin henüz hesabı
  olmayan YENİ bir grubu başlatmak için (hesapla giriş YAPMADAN da çalışır). Anahtar
  girilir → anahtar doğrulanır (hatalıysa ya da grupta anahtar kapalıysa anlaşılır mesaj,
  LCU taranmaz) → İlk Kurulum Taraması listesi → işaretlenenler anahtarla gönderilir.
  Bu maçlar sitede **her zaman onay bekler ve "gönderen bilinmiyor"** görünür. Anahtar
  hiçbir dosyaya yazılmaz; outbox kullanılmaz (gönderilemeyen sayılır, tarama
  tekrarlanabilir); 401'de gönderim hemen durur.

## Teslimat garantisi (outbox)

Gönderim başarısız olursa (ağ hatası / 5xx) payload `collector/outbox/`'a JSON olarak
yazılır; başlangıçta ve her polling döngüsünde yeniden denenir, başarılı olunca dosya
silinir (at-least-once delivery). Backend'in **reddettiği** payload'lar (422; hesap
modunda 403 "kendi maçın değil"/engel) tekrar denenmez, kaydın dizinindeki `rejected/`
altına taşınır ve yanına sebep dosyası (`<maç>.reason.txt`) yazılır — sorunu giderdikten
sonra dosyayı bir üst klasöre geri taşıyarak yeniden deneyebilirsiniz. Hesap modunda 401
(oturum) kaydı outbox'ta tutar; yeniden girişten sonra gönderilir.

## Windows başlangıcında otomatik çalıştırma (Task Scheduler)

1. Başlat → "Task Scheduler" (Görev Zamanlayıcı) → **Create Task…**
2. **General:** Ad: `LoL Collector`. "Run only when user is logged on" seçili kalsın
   (LCU kullanıcı oturumunda çalışır).
3. **Triggers:** New… → Begin the task: **At log on** → OK.
4. **Actions:** New… →
   - Program/script: `py` (veya tam yol: `C:\...\Python312\python.exe`)
   - Add arguments: `-m collector`
   - Start in: repo kök dizini, ör. `C:\Users\teoma\OneDrive\Desktop\lol-balance`
5. **Settings:** "Stop the task if it runs longer than" işaretini KALDIRIN;
   "If the task fails, restart every" → 1 minute önerilir.
6. OK ile kaydedin. Test: göreve sağ tık → Run; log'lar görünmez çalışır, doğrulamak
   için `raw_archive/` ve backend'e düşen maçlara bakın.

## İşletme notları

- **Kapsam:** Collector yalnızca kurulu olduğu hesabın oynadığı (ve gördüğü) maçları
  yakalayabilir. Tam kapsam için grubun düzenli oynayan **2-3 oyuncusunun PC'sine**
  kurulması önerilir — idempotency sayesinde aynı maçın birden çok PC'den gönderilmesi
  güvenlidir, çift kayıt oluşmaz.
- **Canlı doğrulama (TAMAMLANDI):** EOG yolu 2026-08-11 gecesi oynanan gerçek custom
  maçla (gameId **1734664864**) uçtan uca doğrulandı: 10/10 pozisyon, 7/7 stat alanı,
  kazanan takım ve süre doğru işlendi. Ham payload `fixtures/eog_custom_real.json`
  olarak dondurularak `tests/test_real_fixtures.py::TestNormalizeRealEog` ile regresyona
  kapatıldı. Match-history yolu daha önce `mh_game_custom_real.json` (gameId 1734450310)
  ile doğrulanmıştı. Artık **bekleyen canlı doğrulama yoktur**.
- **Patch kırılganlığı:** LCU endpoint'leri ve alan adları patch'lerde yine de
  değişebilir. Yeni bir kurulumda ilk custom maçtan sonra `raw_archive/`'daki ham JSON'a
  bakıp alan adlarının `collector/fixtures/*_real.json` örnekleriyle uyuştuğunu
  doğrulayın; normalizer hem eski `UPPER_SNAKE` hem yeni `camelCase` stat anahtarlarını
  dener. Uyuşmazlık görürseniz yeni ham maçı fixture olarak ekleyip testi çoğaltın.
- Nadir bir pencerede (maç arşivlendi ama gönderim öncesi proses öldü) canlı maç
  atlanmış olabilir; `--backfill` bu boşluğu telafi eder.

## Geliştirme ve test

LCU'ya bağımlı her şey `LcuClient` interface'inin arkasında; testler
`collector/fixtures/` altındaki örnek JSON'larla, client'sız çalışır:

```powershell
cd lol-balance
py -m pytest collector -q
```

Fixture'lar iki sınıftır:

| Dosya | Ne belgeler |
|---|---|
| `eog_custom.json`, `mh_game_custom.json`, ... | **sentetik** — yapıyı ve uç durumları (eksik stat, ms süre, dengesiz takım) belgeler |
| `eog_custom_real.json` (gameId 1734664864) | **gerçek şema** canlı EOG bloğu: UPPER_SNAKE statlar, dolu `selectedPosition`, `championName`, `queueId` yokluğu, oyuncu başına `items` dizisi (boş slotlar `0`) |
| `eog_custom_detected.json` (gameId 1734940206) | **gerçek şema** EOG bloğu (yeni patch şekli): `selectedPosition` 10/10 BOŞ string, `detectedTeamPosition` 10/10 dolu — tespit katmanının kanıt maçı |
| `mh_game_custom_real.json` (gameId 1734450310) | **gerçek şema** match-history kaydı: camelCase statlar, açık position yok, `stats.item0..item6` slotları |
| `mh_list_page_real.json`, `champion_summary_real.json` | **gerçek** liste sayfası / champion özeti |

**Anonimlik (GÖREV 7, repo public):** fixture'ların hiçbirinde gerçek PII yoktur.
`*_real.json` ve `eog_custom_detected.json` dosyalarında yalnız KİMLİKLER
deterministik olarak sahtelenmiştir: puuid `00000000-0000-4000-8000-{N:012d}`,
riot_id `PlayerNN#FAKE`, summonerId `1000+N`, accountId `2000+N`; chat JWT'leri
`FAKE.FAKE.FAKE`. Aynı kişi dosyalar arasında aynı `N`'yi taşır
(`eog_custom_detected.json` başka bir maç olduğu için 01-10'u, ortak grup maçları
11+'yı kullanır). Şema/alan sırası, gameId'ler, zaman damgaları, statlar,
şampiyon/spell/position alanları **hiç değişmedi** — gerçek şemayı belgeleme
amacı korunur. Bu değişmezler `tests/test_real_fixtures.py::TestFixtureAnonymity`
ile kilitlidir. `champion_summary_real.json` Riot'un statik şampiyon verisidir,
kimlik taşımaz.
Sentetik fixture'lar mevcut davranışı sabitler — gerçek şemayla farkları bilinçlidir,
gerçek doğrulama `tests/test_real_fixtures.py` üzerinden yapılır.

## Dizin yapısı

```
collector/
  __main__.py      # CLI: python -m collector [--backfill|backfill [--since ...] | backfill-positions | backfill-items]
  config.py        # .env + ortam değişkenleri
  lockfile.py      # LCU lockfile parse
  lcu.py           # LcuClient interface + HttpLcuClient (tek LCU bağımlılığı)
  models.py        # ingest contract pydantic modelleri (10 kişi / 5v5 garantisi)
  normalizer.py    # ham EOG / match-history → contract
  role_infer.py    # kısıt-çözümlü rol (position) tahmini
  sender.py        # backend POST + outbox retry
  keysetup.py      # "Yeni grup kurulumu (anahtarla)": anahtar doğrulama + anahtarla gönderim (GÖREV 41)
  account.py       # hesapla giriş: cihaz token'ı (DPAPI), auth/me, AuthState (GÖREV 39)
  groups.py        # çoklu grup: profiller (groups.json), yönlendirme kuralı, GroupRouter
  gui.py           # tkinter penceresi (tkinter YALNIZ burada)
  commands.py      # CLI/arayüz ortak komut katmanı
  roster.py        # backfill roster filtresi
  live.py          # canlı polling döngüsü
  backfill.py      # geçmiş tarama
  catchup.py       # canlı moddan önce koşan sınırlı backfill (oto-yetişme)
  backfill_positions.py  # arşivdeki maçların rollerini backend'e yazma
  backfill_items.py      # arşivdeki maçların eşya envanterlerini backend'e yazma
  backfill_common.py     # iki arşiv backfill'inin ortak parçaları (maç/oyuncu indeksi)
  archive.py       # raw_archive yazımı
  fixtures/        # örnek LCU payload'ları (test verisi)
  tests/           # pytest
  raw_archive/     # (runtime) ham payload arşivi
  outbox/          # (runtime) gönderilemeyen payload'lar (ek gruplar: outbox/groups/<id>/)
  groups.json      # (runtime) ek grup profilleri + etiketler + seçili grup (gitignore'lu)
  seed_roster.json # ilk backfill için elle doldurulan riot_id listesi (repo'da boş)
  seed_roster.example.json  # şablon (2-3 sahte kayıt)
```
