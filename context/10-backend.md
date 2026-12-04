# 10 — Backend haritası (FastAPI + SQLite)

Yazma izni: yalnız `backend/` (ama `backend/rating/` rating worker'ınındır, dokunma).

## Dizin
- `backend/app/routers/` — ingest, matches (GET /{id} tekil, PUT positions, void), players
  (+`/{id}/stats`, `/{id}/rating-history`, `/{id}/badges`), balance (`/balance`, `/balance/nemesis`),
  highlights, nemesis, admin (replay + ping; `X-Admin-Key`), roulette (GÖREV 23),
  badges (`GET /badges` katalog, GÖREV 24), health (heartbeat + collectors).
  meta (GÖREV 34): `GET /meta/tiers|counters` (herkese açık, etkin snapshot → tohum dosya)
  + `/admin/meta/{status,refresh,history,activate/{id}}` (`X-Admin-Key`).
- `backend/app/services/` — iş kuralları:
  - `ingest.py` — `ingest_match`: doğrulama, oyuncu auto-create, idempotency
    (DB UNIQUE source_game_id), incremental rating; SIRA-DIŞI maçta
    (`ratings.is_out_of_order`, replay sort-key'iyle hizalı) iki evreni replay eder.
  - `ratings.py` — ana evren: `apply_match_incremental`, `replay`,
    `effective_score` (blend dallanmasının TEK noktası), `is_out_of_order`, `STAT_FIELDS`,
    `replay_order_by` (replay sort-key'inin tek doğruluk noktası; rating_history de kullanır).
  - `rating_history.py` — GÖREV 10: tarihsel efektif score serisi (kümülatif P_avg).
  - `badges.py` — GÖREV 24: 28 rozetlik salt-okur katalog (DB'ye yazılmaz; ID sırası
    `badges/rozetler.md`'de dondurulmuş).
  - `roulette.py` (GÖREV 23) · `rank_delta.py` (sıra değişimi okları) · `tx.py`
    (`maybe_transaction`: durum yazımı + iki evren replay TEK transaction, fix-3).
  - `role_ratings.py` — rol evreni: `is_role_eligible` (10 pozisyon dolu + takım
    başına 5 farklı rol), `apply_match_incremental_roles`, `replay_roles`,
    `current_role_ratings`.
  - `player_stats.py` (profil) · `weekly.py` (`weekly_window` paylaşımlı) · `nemesis.py`.
- `backend/migrations/` — 0001 temel, 0002 perf_score, 0003 role_rating_history,
  0004 collector_health + matches.client_id, 0005 match_participants.items_json,
  0006 roulette (sessions/assignments + matches.status 'roulette').
  0007 meta_snapshots (GÖREV 34; tek etkin satır partial UNIQUE index).
  - `items.py` — GÖREV 14: items doğrulama/serileştirme kuralının tek tanımı.
  - `health.py` (services+routers) — GÖREV 13: heartbeat upsert + collectors listesi.
  - `meta_source.py` — GÖREV 34: OP.GG → tiers/counters belgesi dönüşümü + fark (saf, stdlib-only;
    `deploy/fetch_meta.py` bunu çağıran ince CLI'dır, kod kopyalanmaz). `meta_store.py` —
    okuma önceliği, status, refresh (süreç içi kilit 409, ≤10 dk ham önbellek, guard,
    already_current, tek transaction yazma + saklama 5), history, activate. Ağ `fetch`
    parametresiyle enjekte edilir; testler gerçek ağa çıkmaz.
- `backend/tests/` — 591 test (2026-11-10, GÖREV 37 sonrası). Kalıp: geçici DB fixture'ları, spy/monkeypatch ile
  "incremental yolu korunur" kanıtları, bit-bit replay eşitlikleri.

## Çoklu grup (GÖREV 35 — api_contract "Çoklu grup")
- Tek süreç, `X-API-Key` → grup → o grubun SQLite dosyası. Çözüm TEK noktada:
  `config.Settings.resolve_group` → `deps.require_api_key` (Group döner) → `deps.get_db`.
  Ana grup `API_KEY/ADMIN_KEY/DB_PATH`; ek grup `GROUP_<AD>_API_KEY/_ADMIN_KEY`,
  dosya `group_<ad>.db` (türetilir). Migration açılışta her dosyaya koşar (`main.py`).
- Yeni uç/servis yazarken DB'ye YALNIZ `Depends(get_db)` ile bağlan; `settings.db_path`'i
  doğrudan açmak izolasyonu deler. TEK istisna meta: `deps.get_meta_db` (ana grubun dosyası).
- Modül seviyesi önbellek/kilit grup verisi TUTAMAZ (bugün tutan yok; meta kilidi/önbelleği
  ortak veri olduğu için global). Testler: `tests/test_multi_group.py`.

## Hesaplar (GÖREV 39 + 40 — `docs/auth_contract.md`, CANLIDA 2026-12-03)
- Hesap verisi grup dosyalarında DEĞİL, `DB_PATH` dizinindeki `control.db`'de; migration'ları
  `backend/migrations_control/`. Grup DB'leri hesaplara referans vermez; bağ `players.puuid`
  değeriyle okuma anında kurulur. Replay/ingest/rating kodu `control.db`'ye DOKUNMAZ.
- Grup çözümünün TEK noktası artık `deps.require_group` (oturum + `X-Group` + üyelik; anahtar
  yalnız `deps.API_KEY_ROUTES`'taki altı uçta) → `deps.get_db`. Oturum: `auth_deps.py`
  (`optional_session` / `require_session` / `require_sysadmin` → `AuthSession`; `get_control_db`).
- Uçlar: `routers/auth.py` (`/auth/*`), `routers/sysadmin.py` (`/sys/*`), `cli.py`
  (`create-sysadmin`). Servisler: `accounts.py` (hesap/oturum/davet/sıfırlama, token özeti),
  `passwords.py` (scrypt), `membership.py` (puuid ↔ grup okuma; `profile_ids` toplu çözüm),
  `mailer.py` (SMTP; testte sahte). Hız sınırı: `deps.FailureLimiter` (admin + hesap, ayrı sayaç).
- Testler: `conftest.session_headers()` / `install_session()` (varsayılan `client` = sistem
  yöneticisinin WEB oturumu: çerez + `X-Requested-With` + `X-Group: main` — 2026-12-05'ten beri;
  cihaz oturumu isteyen test `install_session(..., kind="device")` + `bearer_headers()` kullanır),
  `acct_helpers.py`, `test_accounts_*.py`,
  `test_group_resolution.py`. Taban 736 (2026-12-01); tam koşu Docker'da ~4 dk.
- **Cihaz (collector) oturumunun kapsamı (2026-12-05, auth_contract §3):** cihaz (Bearer) oturumu
  yalnız `auth_deps.DEVICE_SCOPE_ROUTES`'taki altı uçta geçerlidir; diğer her uçta `403 device_scope`.
  VARSAYILAN-RET: yeni uç eklerken hiçbir şey yapmazsan cihaz oturumuna kapalıdır — collector'ın
  çağıracağı yeni bir uç için listeye giriş + sözleşme güncellemesi gerekir (Teoman kararı).
  Denetim TEK yerde: `optional_session`; oturum çözmeyen uçları uygulama seviyesindeki
  `device_scope_guard` (main.py) kapsar. Uçlara tek tek "cihaz olmasın" denetimi EKLEME.
  `test_device_scope.py` kayıtlı bütün rotaları tarar ve izinli listeyi birebir sabitler.
- `routers/profiles.py`: sistem profili (auth_contract §6) — kartlar, birleşik maç geçmişi, maç detayı, vitrin; mevcut servisleri çağırır, grup DB'lerine yazmaz. Taban 759.
- **GÖREV 40 (sağlamlaştırma) — yeni kimlik sınaması yazarken UYULACAK kalıplar:**
  - Hız sınırı: `auth_rate_guard`/`auth_failure` KALKTI. Her kimlik sınaması
    `with auth_deps.auth_attempt(request) as attempt:` içinde yapılır; başarısızlıkta
    `attempt.fail()` + `raise`. Kontrol + yer ayırma atomiktir (`deps.FailureLimiter.acquire/
    release`, `deps.limited_attempt`); admin anahtarı da aynı kalıbı kullanır (başarıda sıfırlar).
  - Şifre özeti: `passwords._derive` sınırlı kuyrukta bekler; dolunca `PasswordHashBusy` →
    `main.py` handler'ı 503 + `Retry-After`. Yavaş özet HER ZAMAN transaction'dan ÖNCE üretilir
    (kuyruk doluyken token tüketilmesin / yarım yazma olmasın).
  - Oturum geçerliliği TEK koşul parçasından okunur: `accounts.LIVE_SESSION_SQL` +
    `live_session_params()` (web'de 180 gün mutlak ömür). Oturum sorgusu yazan bunu kullanır.
  - Davet satırı `display_name` + `riot_id` anlık görüntüsü taşır (migration_control 0002);
    önizleme canlı grup verisini OKUMAZ.
  - Kayıt temizliği: `auth_deps.maybe_cleanup` (açılışta + günde en fazla bir; hata yutulur).
  - `/docs`, `/redoc`, `/openapi.json` varsayılan kapalı (`API_DOCS=1` açar).
  - Testler: `test_auth_hardening.py` (eşzamanlılık — Event/Barrier kapıları, uykuya dayalı
    değil), `test_accounts_rules.py`. Taban 805; tam koşu Docker'da ~1 dk.

## Değişmezler (worker bunları BOZAMAZ)
1. `ingest_events` immutable; rating her an replay ile yeniden üretilebilir.
2. Idempotency DB seviyesinde UNIQUE(source_game_id) — uygulama seviyesine taşınmaz.
3. "incremental sonuç == tam replay sonucu" — replay sıralaması `ORDER BY played_at, id`;
   bu anahtara dokunan her değişiklik `is_out_of_order` ile birlikte düşünülür.
4. `match_participants.position` KÜRATÖRLÜ alandır (PUT ile düzeltilir, ham veri değişmez);
   düzeltme yalnız ROL evrenini replay eder, ana rating'e dokunmaz.
5. Yanıt şekilleri `docs/api_contract.md`'de sabittir; hassasiyet: 2 ondalık göster,
   sıralama/kırılım ham değerle.

## Yönetim katmanı (GÖREV 41 — `docs/admin_contract.md`)
- **Admin yetkisi ROL:** `deps.require_group_admin` → `AdminContext` (oturum + grup; denetim
  günlüğünün aktörü). `X-Admin-Key`, `ADMIN_KEY` env'leri, admin hız sınırı ve 503 yolu YOK.
  Süper yönetici (`is_sysadmin`) her grubun örtük adminidir. Roller/engeller/ayarlar
  `services/admin.py`, tablolar `migrations_control/0003`.
- **Maç onayı:** `POST /ingest/match` maçı İŞLEMEZ; `services/submissions.py` gönderim yazar
  (`ingest_events` + `submissions` + `submission_senders`, grup migration 0008). TEK işleme yolu
  `services/ingest.process_match` — onay (`submissions.approve`) onu çağırır; ikinci bir maç
  yazma yolu YAZILMAZ. Önizleme: grup DB'si belleğe kopyalanır, kopyada `process_match` koşar,
  kopya atılır (gerçek DB'ye yazılmaz). Bekleyen/reddedilen gönderim maç tablolarında YOKTUR —
  mevcut sorgulara "bekleyeni hariç tut" koşulu eklenmez.
- **Testlerde ingest:** `conftest.ingest_auto_approve` (autouse) `POST /ingest/match` çağrılarını
  "anahtarla gönder + onayla" yapar — eski testler değişmeden çalışsın diye; ÜRETİM KODUNDA
  karşılığı YOK. Gerçek akışı sınayan test `@pytest.mark.raw_ingest` ile işaretlenir.
- **Hata kodları:** istemcinin ayırt ettiği retler `errors.CodedHTTPException` ile `code` taşır
  (admin_contract §4.8); yeni bir ayırt edilebilir ret eklerken bunu kullan.
- **Denetim günlüğü:** `services/audit.record(...)` — en-iyi-çaba, asıl işlem başarıyla bittikten
  sonra çağrılır; e-posta/token yazılmaz. Yeni idari eylem = bir `record` çağrısı.
- **API anahtarı:** dört uçta ve grup şalteri açıksa (`admin.key_ingest_open`); `deps.API_KEY_ROUTES`.
- **İlk kurulum:** `create-sysadmin` bağsız çalışır (`--group/--player-id` isteğe bağlı).

## Çalıştırma
`backend\.venv\Scripts\python.exe -m uvicorn app.main:app` (cwd: backend/), env:
`API_KEY`, `DB_PATH`. Prod imajı `backend/Dockerfile`; deploy CI'da SSH ile (worker ilgilenmez).

## Arayüz turu uçları (2026-12-04)
- `GET /health/collectors` → `require_group_admin` (heartbeat herkese açık kalır).
- **Maç geçmişi süzme + sıralama kurallarının TEK tanımı `services/match_history.py`** (2026-12-05):
  KDA oranı (`KDA_RATIO_SQL`), süzgeç SQL'i (`HistoryFilters`), altı sıralama
  (`build_sort_keys(tiebreak)` — eşitlik kırılımını uç verir), imleç bağlama/doğrulama, hata
  metinleri. İki uç kullanır; yeni süzgeç/sıralama BURAYA eklenir, uçlara kopyalanmaz.
- `GET /players/{id}/matches` (`routers/players.py`): öğeler `matches._serialize_match` ile (şekil
  kopyalanmaz); süzme + sıralama + `total` (api_contract "Oyuncunun maç geçmişi"); süzgeç yoldaki
  oyuncunun o maçtaki satırına bakar; kırılım `played_at` ↓ + maç id ↓. Parametresiz çağrının imleci
  eski biçimdedir: base64url `[played_at, match_id]`.
- `GET /profiles/{id}/matches` (`routers/profiles.py`): süzme + sıralama + `total` + `participants`
  + `winner_team`. Süzme/sıralama/`LIMIT` grup başına SQL'de, gruplar Python'da aynı
  karşılaştırıcıyla birleştirilir. Parametresiz çağrının
  imleci eski biçimdedir (geriye uyum); süzgeçli imleç sıralama + süzgeç parmak izi taşır.
- `GET /matches?paged=1` (2026-12-04): `{items, next}`; bekleyenlerin hepsi yalnız ilk sayfada;
  imleç yardımcıları `services/match_cursor.py` (players ucu da onu kullanır). Çıplak biçim değişmedi.
