# 20 — Collector haritası (LCU → backend, Windows exe)

Yazma izni: yalnız `collector/` (`packaging/.build_venv`, `raw_archive/`, `.env` HARİÇ).

## Modüller
- `__main__.py` — CLI: canlı mod (varsayılan), `--backfill` / pozisyonel `backfill`
  (alias), `backfill-positions [--dry-run]`, `--setup`. Frozen'da pencere bekletme + UTF-8.
- `live.py` — `LiveRunner.poll_forever` (EOG yakalama). `catchup.py` — `run_catchup`:
  her LCU bağlantısında canlı döngüden ÖNCE son `CATCHUP_DAYS` (varsayılan 14, 0=kapalı)
  günü `run_backfill` ile tarar; HER hata yutulur, canlı mod engellenmez.
- `backfill.py` — `run_backfill(since=...)`: MH taraması, roster filtresi
  (`roster.py`: backend GET /players ∪ seed), remake atlama, KRONOLOJİK gönderim.
- `normalizer.py` — LCU ham → ingest_contract. ROL ÖNCELİĞİ (3 katman, spec:
  ingest_contract "Kurallar"): açık `selectedPosition` > `detectedTeamPosition` >
  `role_infer.py` kısıt zinciri (Smite→JUNGLE...; belirsizse null, ZORLANMAZ).
  `played_at`: `endOfGameTimestamp` > captured_at. `is_summoners_rift` — yalnız SR
  custom'ları toplanır (gameMode CLASSIC ana sinyal, mapId!=11 ek eleme, alan
  yoksa tolerans); `is_custom` ile aynı üç çağrı noktasında (canlı EOG, MH
  fallback, backfill) uygulanır [Teoman, 2026-08-14].
- `backfill_positions.py` / `backfill_items.py` — raw_archive'dan mevcut maçlara
  PUT /positions (aynı öncelik) / PUT /items (GÖREV 14); ortak parçalar `backfill_common.py`.
  Normalizer artık `items` da üretir (EOG `items` / MH `item0..6`; 0=boş slot atılır).
- `sender.py` — gönderim + `outbox/` retry. `config.py` — `.env`; frozen'da
  (`is_frozen`/`app_dir`) tüm kalıcı yollar exe-bitişiği (PyInstaller `_MEIPASS` tuzağı!).
- `wizard.py` — ilk açılış sihirbazı (dil → API key → backend URL → LOL_DIR
  otomatik: registry → Riot product_settings.yaml → bilinen yollar). `i18n.py` — tr+en
  sözlükleri, `msg()`; eksik anahtar testi CI'da.
- `lcu.py` — endpoint sabitleri + `LcuClient` protokolü; testler `tests/fakes.py` sahteleriyle.

## Çoklu grup (GÖREV 36 — ingest_contract "Çoklu grup — collector tarafı")
- `groups.py` — profiller (`groups.json`, exe yanı; ilk profil = `.env` `API_KEY`, dosyaya
  YAZILMAZ), `choose_group` (yönlendirme kuralının TEK tanımı), `GroupRouter` (profil başına
  Sender + roster; Sender ile aynı flush/heartbeat/close arayüzü). Tek profilde düz `Sender`
  kullanılır ve davranış eskisiyle aynıdır (canlı EOG filtresiz).
- Ek grupların outbox'ı `outbox/groups/<id>/` (hedef = klasör); kök `outbox/*.json` ilk profilin.
- `backfill.scan_first_setup` (sender parametresi YOK — listeleme gönderemez) +
  `send_first_setup`; pencerede "İlk Kurulum Taraması" (işaretle → onayla → seçili gruba).
- Anahtar değeri log/ekranda yalnız maskeli (`groups.mask_key`); testle kilitli.

## Fixture envanteri (`collector/fixtures/`)
Hepsi ANONİM (PlayerNN#FAKE; anonimlik testle kilitli: `test_real_fixtures.py`).
`eog_custom_real` (gerçek şema, patch A) · `eog_custom_detected` (selectedPosition boş +
detectedTeamPosition dolu patch'i, gameId 1734940206) · `mh_game_custom_real` ·
`mh_list_page_real` · `champion_summary_real` (Riot statik verisi, PII yok) + sentetikler.
Yeni gerçek fixture eklerken: ÖNCE anonimleştir (Player numaraları çakışmasın), teste bağla.

## Paketleme
`collector/packaging/build.bat` → `.build_venv` kurar, testleri koşar, PyInstaller
onefile → `dist/LoLBalanceCollector.exe` (~15MB). Exe repo'ya GİRMEZ; .env asla
exe'yle dağıtılmaz. Yeni collector özelliği merge edilince exe yeniden derlenip dağıtılır.

## Arayüz (GÖREV 16)
Argümansız açılış = tkinter penceresi (`gui.py`; tkinter YALNIZ orada, geç import —
AST testiyle kilitli). CLI/GUI ortak komut katmanı `commands.py`; güncelleme
kontrolü `updates.py` (GitHub releases/latest, her hata sessiz). `--console` eski
konsol canlı modu. Paketleme --windowed; çökme günlüğü `collector-error.log`.

## Sağlık (GÖREV 13)
`CLIENT_ID` (.env; sihirbaz sorar, yoksa hostname) her ingest payload'ına eklenir
(`sender.with_client_id`); heartbeat `sender.send_heartbeat` — anlar: LCU bağlantısı,
canlı modda HEARTBEAT_MINUTES (varsayılan 5, 0=kapalı), backfill/catchup bitimi.
Heartbeat hatası HER ZAMAN yutulur, outbox'a yazılmaz. Sürüm: `__init__.__version__`
(dağıtım öncesi yükselt).

## Test
533 test (2026-11-10, GÖREV 36 sonrası): `backend\.venv\Scripts\python.exe -m pytest collector`. Gerçek `.env`/backend'e
dokunmadan, fake/fixture tabanlı.

## Hesapla giriş (GÖREV 39 — `docs/auth_contract.md` §3, §4, §8; hedef sürüm 0.5.0)
- Giriş: `POST /api/v1/auth/device-login {email, password, label}` → `{token, expires_at}`. Şifre
  SAKLANMAZ; token exe yanında, Windows DPAPI ile kullanıcıya bağlı şifrelenmiş dosyada durur.
- İstekler `Authorization: Bearer <token>` + `X-Group: main|<ad>` ile (çerez yok → `X-Requested-With`
  gerekmez). Gruplar `GET /api/v1/auth/me` → `groups[{name, label, player_id, display_name}]`.
- 401 = token geçersiz/iptal → maç outbox'ta KALIR, yeniden giriş istenir (veri kaybı yok).
  403 = bu grubun üyesi değil. 429 → `Retry-After`.
- Eski anahtar modu (`.env` `API_KEY`, `groups.json` profilleri) ÇALIŞMAYA DEVAM EDER: hesapla
  giriş yapılmamış kurulum bugünkü gibi davranır; backend anahtarı yalnız collector'ın altı
  ucunda kabul eder. Otomatik yönlendirme (GÖREV 36, `MIN_KNOWN`) iki modda da aynıdır.
- `GET /players` ve `GET /matches` yanıtlarında ek `profile_id` alanı vardır (yok sayılabilir).

## Hesap-öncelikli çalışma ve maç onayı (GÖREV 41 — `docs/admin_contract.md` §4, §5, §10)
YUKARIDAKİ "eski anahtar modu çalışmaya devam eder" maddesi GEÇERSİZDİR:
- Hesapla giriş TEK normal yoldur; giriş yoksa işler başlamaz (pencere giriş paneli, CLI mesaj).
  `.env` `API_KEY` ve `groups.json` anahtar profilleri normal işleyişte KULLANILMAZ (silinmez).
- Anahtar yalnız "Yeni grup kurulumu (anahtarla)" gelişmiş akışında (`keysetup.py`): anahtar
  dosyaya yazılmaz, outbox kullanılmaz; gönderimler backend'de hep onay bekler.
- Gönderim yanıtında `status` (`pending`/`approved`/`rejected`) gösterilir; `match_id`'ye
  DAYANILMAZ (onaylanana kadar `null`).
- Ret sınıflandırması TEK yerde: `errors.py` (`rejection_code` — önce backend'in `code` alanı,
  kodsuz eski backend için metin yedeği). `not_participant` / `submit_banned` kalıcı rettir
  (`rejected/` + `.reason.txt`); tanınmayan her şey güvenli taraf (kayıt outbox'ta kalır).
- Anahtar modundan kalan outbox hesap modunda gönderilir (`groups._flush_legacy`; MIN_KNOWN tek
  grupta da uygulanır; eşleşmeyen kayıt silinmez).
- `backfill-positions` / `backfill-items` pencerede yok (uçlar admin rolü ister); CLI'da durur.
- **Cihaz oturumunun kapsamı (backend, 2026-12-05 — auth_contract §3):** collector'ın Bearer
  token'ı yalnız şu uçlarda geçerlidir: `POST /ingest/match`, `POST /health/heartbeat`,
  `GET /players`, `GET /auth/me`, `GET /auth/sessions` (yalnız kendi kaydı), `DELETE
  /auth/sessions/{id}` (yalnız kendi oturumu). Başka her uç `403` + `code: "device_scope"`.
  Collector'a yeni bir backend çağrısı eklenecekse ÖNCE sözleşme + backend listesi güncellenir
  (orkestratöre yaz). Sonuç: `backfill-positions` / `backfill-items` CLI araçları artık hiçbir
  kimlikle çalışmaz (`GET /matches` + `PUT` kapsam dışı) — kod duruyor, kaldırılması ayrı karar.

## Tarama dayanıklılığı (2026-12-03 düzeltmesi)
- **Tek maç taramayı ASLA kesmez.** Gönderim döngüsü taramanın SONUNDADIR; taramadan sızan tek
  istisna, bulunmuş geçerli maçların hiçbirinin gönderilmemesi demektir (canlıda yaşandı: son
  14 günde bir 4v4 özel maç → `pydantic.ValidationError` → hiçbir geçmiş maç gitmedi).
- 10 oyunculu olmayan SR özel maçı kapsam dışıdır, HATA DEĞİLDİR: `BackfillStats.skipped_not_5v5`
  + INFO log; arşive/outbox'a/backend'e gitmez, `stats.errors`'a yazılmaz.
- `MatchPayload` yalnız `normalizer._build_payload` ile kurulur: 10 oyuncu dışı →
  `NotFiveVFiveError` (`NormalizeError` alt sınıfı), diğer şema ihlali → `NormalizeError`.
  `pydantic.ValidationError` normalizer'dan dışarı SIZMAZ. Taramada normalizasyon
  `backfill._normalize_isolated` üzerinden çağrılır.
- Pencereli exe log'u dosyaya YAZMAZ (yalnız çökme `collector-error.log`); kullanıcı pencereyi
  kapatınca hata metni kaybolur — teşhis için akış kaynaktan, gönderim araya girilerek
  yeniden üretilir.

## Pencere yenilemesi ("Client" tasarımı — arayüz turu madde 7, 2026-12-04)
"Arayüz (GÖREV 16)" ve sihirbazla ilgili yukarıdaki satırların ÜSTÜNE biner:
- **Modüller:** `gui.py` (denetleyici), `gui_views.py` (tkinter görünümleri), `gui_theme.py`
  (palet/yazı tipi/Canvas çizimleri), `gui_model.py` (saf görünüm mantığı — tkinter YOK, testler
  buradan). tkinter yalnız `gui*.py`'de ve hiçbirinde modül düzeyinde import edilmez (AST testi).
- **Sayfalar:** üst çubuk (eğik CANLI BAŞLAT/DURDUR, sekmeler Ana Sayfa · Maçlar · Günlük, TR/EN,
  Ayarlar, hesap kutusu) + sağ panel (gruplar tıklanarak seçilir; bağlantı satırları; sürüm).
  İlk açılış ve Ayarlar AYNI pencere-içi 3 ADIMLI akıştır [Teoman, 2026-12-04 — tek sayfa form
  beğenilmedi]: 1) LoL klasörü, 2) Cihaz (+ Gelişmiş: sunucu adresi; Ayarlar kipinde anahtarla
  grup kurulumu), 3) Hesap. Üstte `StepBar` ilerleme çubuğu; İleri yalnız o adımı doğrular.
  Akış mantığı saf: `gui_model.SetupFlow`/`start_step`/`validate_step`. Diyalog zinciri
  (`DialogConsole`) YOK.
  Doğrulama/kaydetme tek yerde: `wizard.py` (`normalize_backend_url`, `check_lol_dir`,
  `client_id_or_default`, `save_settings`) — form ve CLI aynısını çağırır.
- **Dil:** sorulmaz; ayarda yoksa `tr` (`i18n.resolve_language`), pencerede TR/EN düğmesi
  (`persist_language`). `docs/i18n_contract.md` §1/§3 revize.
- **`history.json`** (exe yanı, `config.history_path`, gitignore'lu): son 50 gönderim kaydı —
  oyun no, zaman, süre, grup, sonuç, durum. Kimlik bilgisi/puuid/ad YOK. `history.py`; kayıt
  `GroupRouter`/`sender.on_result` üzerinden (CLI de besler). Atomik yazım, bozuk dosya yok sayılır.
- Giriş yapılmışken sunucu adresi değiştirilemez (token o sunucuya ait).
- **Test notu:** pencere testleri gerçek (gizli) Tk kökü kurar; Teoman bilgisayardayken
  `-k "not window"` ile koşulur, tam koşu ve ekran kontrolü ona sorularak yapılır.
- **Tk nesneleri YALNIZ ana iş parçacığında ölür (çökme dersi, 2026-12-04):** görünümler döngülü
  referans taşır; çöp toplayıcı onları tarama iş parçacığında toplarsa Tcl süreci düşürür
  (`0x80000003`). Kurallar: `gui*.py`'de `tkinter.Variable` türevleri ve `PhotoImage` YASAK (AST
  testi) — değerler `widget.configure` ile yazılır; yazı tipleri `delete_font = False`;
  `shutdown()`, dil değişimindeki yeniden kurulum ve seçici kapanışı Tk tutan alanları bırakıp
  ana iş parçacığında `gc.collect()` çağırır (`TK_ATTRS`). Yeni Tk tutan alan = `TK_ATTRS`'e ekle.
- **DPI (bulanıklık dersi, 2026-12-04):** `dpi.enable_dpi_awareness()` Tk kökünden ÖNCE çağrılır
  (`gui.run_gui`; sırası testle kilitli). Piksel cinsinden HER ölçü `gui_theme.px()`/`pxf()` ile
  yazılır (ölçek `install_scale(root)` ile bir kez okunur); çıplak piksel sabiti ekleme. Yazı
  tipleri punto. Yeni modül eklenince `packaging/collector.spec` hiddenimports'a da yazılır.

## Kendi kendini güncelleme (2026-12-04 — sözleşme: CHANGE_REQUESTS aynı tarih, 7 kural)
- `selfupdate.py` (saf; ağ/süreç/exe yolu/saat enjekte edilir). Adresler koda gömülü kalıptan
  (`releases/download/v<sürüm>/LoLBalanceCollector.exe` + `.exe.sha256`); API yanıtındaki URL
  KULLANILMAZ. Yönlendirme elle izlenir, host beyaz listesi her adımda (`github.com`,
  `*.githubusercontent.com`). Sürüm metni `fullmatch` ile denetlenir.
- Akış: `prepare` (biçim, daha yeni mi, yazma izni) → iş parçacığında indir (`.update.part`,
  akışta SHA-256, 60 MB sınırı, iptal edilebilir) → ana iş parçacığında yer değiştir (çalışan exe
  → `.old.exe`, yenisi asıl ada) → `Popen([exe, "--updated-from", pid], shell=False)` → kapanış.
  Her adımda geri alma; asıl ad hep çalışan bir exe gösterir.
- Yeni süreç `__main__` başında `selfupdate.startup`: eski PID bitene ve `.old.exe` silinebilene
  kadar bekler (en çok 30 sn), artıkları siler. Pencerede iş durumu `JOB_UPDATE`.
- Yalnız frozen exe'de kurar; kaynaktan çalışırken düğme sürüm sayfasını açar. CLI'da kurulum yok.
- Release workflow sürüme `.exe.sha256` ekler (64 hex + satır sonu) — biçim değişirse İKİSİ birlikte.
- Orkestratör gerçek exe ile doğruladı: çalışan onefile exe yeniden adlandırılabiliyor; yeni
  süreç eskisi yaşarken pencere açmıyor, bitince açıyor ve `.old.exe`'yi siliyor; GitHub sürüm
  indirmesi `release-assets.githubusercontent.com`'a yönleniyor (beyaz listede). Uçtan uca
  gerçek güncelleme (düğmeye basıp yeni sürüme geçiş) ancak iki sürüm yayınlanınca denenebilir.
