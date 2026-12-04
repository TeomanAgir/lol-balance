# Hesap ve Kimlik Contract — v1

> **GÖREV 41 (Teoman, 2026-12-03) — `admin_contract.md` bu dosyanın üstüne biner:** §4'teki
> `X-Admin-Key` maddesi KALKTI (yetki grup admini ROLÜNE bağlı); `X-API-Key` altı değil DÖRT
> uçta ve grup başına şalterle geçerlidir; `GET /auth/me` → `groups[].is_admin`; "sistem
> yöneticisi" = süper yönetici (her grubun örtük admini); `access` engeli olan hesap giremez ve
> oturumları geçersizdir; `/sys` uçlarına eklenenler `admin_contract §7`'dedir.

GÖREV 39 ("GÖREV IMPOSSIBLE"ın ilk dilimi). **Teoman onayı: 2026-12-01** (karar günlüğü:
CHANGE_REQUESTS 2026-12-01). Kimlik doğrulama, grup çözümleme ve hesap/profil uçlarında TEK
doğruluk kaynağı bu dosyadır; `api_contract.md`'nin `X-API-Key` ile ilgili kuralları §4'teki
kapsamla sınırlanmıştır. Base: `{BACKEND_URL}/api/v1`.

## 0. Kapsam

**Bu turda:** hesap (e-posta + şifre), davetle kayıt, oyuncu sahiplenme, grupların hesaptan
gelmesi, sistem profili (gruplar arası), collector'da hesapla giriş.
**Bu turda YOK:** Kontrol Paneli'nin role bağlanması (2. aşama), siteden grup açma (gruplar
yalnız sistem yöneticisince, bugünkü secret yöntemiyle açılır), `X-API-Key`'in tamamen
kaldırılması, e-posta doğrulaması, iki adımlı giriş, mobil uygulama, lobi, sohbet.

**Dokunulmayanlar (değişmez):** grup DB şeması, `ingest_events`, iki rating evreni, replay,
idempotency. Grup DB'leri hesaplara REFERANS VERMEZ; `control.db` silinse yalnız hesaplar
kaybolur, maç ve rating verisi eksiksiz kalır.

## 1. Kavramlar

- **Hesap:** bir e-posta + şifre. Sistem genelindedir, gruba ait değildir.
- **Sistem yöneticisi:** `is_sysadmin` bayraklı hesap (bugün yalnız Teoman). Davet oluşturur,
  bütün grupları görür.
- **Bağ:** hesap ↔ `puuid`. Bir hesaba birden çok `puuid` bağlanabilir (ikinci Riot hesabı);
  bir `puuid` en çok BİR hesaba bağlıdır.
- **Üyelik TÜRETİLİR:** hesabın bağlı `puuid`'lerinden biri bir grubun `players` tablosunda
  varsa hesap o grubun üyesidir. Ayrı üyelik kaydı ve "gruba katıl" adımı yoktur. Kişi yeni
  bir grupta ilk maçını oynadığında o grup kendiliğinden "gruplarım"a eklenir.
- **Davet:** belirli bir gruptaki belirli bir oyuncu için üretilen tek kullanımlık bağlantı.
  Sisteme girişin TEK yoludur.
- **Sistem profili:** hesabın gruplar üstü profili (§6). Grup profili (bugünkü oyuncu profili)
  aynen kalır.

## 2. Depolama — `control.db`

`DB_PATH` ile AYNI dizinde, sabit adla `control.db` (yol env'den alınmaz). Kendi migration
dizini: `backend/migrations_control/000X_*.sql`. Dosya varsa migration'lar açılışta uygulanır;
yoksa dosya İLK hesap isteğinde ya da `create-sysadmin` ile oluşturulur (hesap kullanılmayan
kurulumda veri dizinine dosya eklenmez). Yedek CronJob'ı `/data/*.db` aldığı için kapsam
kendiliğinden genişler. Bir grup `control` ya da `main` adını ALAMAZ
(`GROUP_CONTROL_API_KEY` / `GROUP_MAIN_API_KEY` → uygulama başlamaz; `main` ana grubun
`X-Group` adıdır).

```sql
CREATE TABLE accounts (
    id             INTEGER PRIMARY KEY,
    email          TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash  TEXT NOT NULL,           -- "scrypt$<log2N>$<r>$<p>$<salt_b64>$<hash_b64>"
    is_sysadmin    INTEGER NOT NULL DEFAULT 0 CHECK (is_sysadmin IN (0,1)),
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    last_login_at  TEXT
);

CREATE TABLE account_links (
    id          INTEGER PRIMARY KEY,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    puuid       TEXT NOT NULL UNIQUE,       -- bir puuid tek hesaba
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE invites (
    id            INTEGER PRIMARY KEY,
    token_hash    TEXT NOT NULL UNIQUE,     -- SHA-256(token); token'ın kendisi SAKLANMAZ
    puuid         TEXT NOT NULL,
    group_name    TEXT NOT NULL,            -- davetin kesildiği grup (gösterim için)
    display_name  TEXT NOT NULL,            -- kesildiği andaki ad (gösterim için)
    riot_id       TEXT,                     -- kesildiği andaki Riot kimliği (migration 0002;
                                            --   öncesinde kesilmiş davetlerde NULL)
    email         TEXT,                     -- verildiyse kayıt bu adrese KİLİTLENİR
    created_by    INTEGER NOT NULL REFERENCES accounts(id),
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at    TEXT NOT NULL,
    used_at       TEXT,
    revoked_at    TEXT,
    account_id    INTEGER REFERENCES accounts(id) ON DELETE SET NULL  -- kabul eden hesap
);

CREATE TABLE sessions (
    id            INTEGER PRIMARY KEY,
    token_hash    TEXT NOT NULL UNIQUE,     -- SHA-256(token)
    account_id    INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('web','device')),
    label         TEXT,                     -- device: "Ali-PC"; web: tarayıcı özeti
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen_at  TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at    TEXT NOT NULL,
    revoked_at    TEXT
);

CREATE TABLE password_resets (
    id          INTEGER PRIMARY KEY,
    token_hash  TEXT NOT NULL UNIQUE,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);

CREATE TABLE profile_showcase (
    account_id      INTEGER PRIMARY KEY REFERENCES accounts(id) ON DELETE CASCADE,
    badges_json     TEXT NOT NULL DEFAULT '[]',  -- [{"group": "g2", "badge": "<katalog anahtarı>"}]
    pinned_group    TEXT,                        -- sabitlenen maçın grubu
    pinned_game_id  TEXT,                        -- o maçın source_game_id'si
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);
```

## 3. Kimlik doğrulama kuralları

- **Şifre:** 8–128 karakter. Özet: standart kütüphane `hashlib.scrypt` (N=2^15, r=8, p=3,
  16 bayt tuz, 32 bayt çıktı) — ek bağımlılık YOK. Parametreler özet metninde taşınır; ileride
  değişirse eski özetler girişte yeniden üretilir. Karşılaştırma sabit zamanlıdır.
- **Token'lar** (oturum, cihaz, davet, sıfırlama): `secrets.token_urlsafe(32)`. DB'de yalnız
  SHA-256 özeti durur; token'ın kendisi yalnız üretildiği yanıtta/e-postada görünür ve LOG'A
  YAZILMAZ.
- **Web oturumu:** çerez `lb_session` — `HttpOnly; Secure; SameSite=Lax; Path=/`. Ömür 30 gün,
  kullanıldıkça uzar; ancak oluşturulmasından itibaren EN FAZLA 180 gün yaşar (mutlak ömür —
  sonra yeniden giriş gerekir; Teoman, 2026-12-03). JavaScript token'a erişemez;
  `localStorage`'a hiçbir kimlik bilgisi yazılmaz.
- **İstek sahteciliği koruması:** çerezle doğrulanan ve `GET` olmayan her istek
  `X-Requested-With: lol-balance` header'ı taşımalıdır; yoksa 403.
- **Cihaz token'ı (collector):** `Authorization: Bearer <token>`. Ömür 180 gün, kullanıldıkça
  uzar (mutlak ömrü YOKTUR — collector tarafına bu aşamada dokunulmadı); hesap sayfasından
  cihaz cihaz iptal edilir. Collector şifreyi SAKLAMAZ.
- **Cihaz oturumunun kapsamı (Teoman, 2026-12-05 — "collector yalnız maç göndersin"):** cihaz
  (Bearer) oturumu YALNIZ şu uçlarda geçerlidir:
  `POST /ingest/match` · `POST /health/heartbeat` · `GET /players` · `GET /auth/me` ·
  `GET /auth/sessions` · `DELETE /auth/sessions/{id}`.
  - Bunların dışındaki HER uçta cihaz oturumu `403` + `code: "device_scope"` alır — hesabın rolü
    ne olursa olsun (süper yönetici ve grup admini uçları dahil). Yetki denetimlerinden ÖNCE
    uygulanır: kapsam dışı uçta 404/422/403-rol yerine hep bu yanıt döner.
  - Kural varsayılan-reddir: yeni eklenen bir uç bu listeye yazılmadıkça cihaz oturumuna kapalıdır.
  - `GET /auth/sessions` cihaz oturumuna yalnız KENDİ oturum kaydını döner (tek öğeli liste,
    `current: true`); `DELETE /auth/sessions/{id}` cihaz oturumuyla yalnız kendi oturumunu siler
    (başka `id` → `403 device_scope`). Böylece collector'ın "çıkış yap" akışı aynen çalışır.
  - Listedeki uçlarda davranış DEĞİŞMEZ (üyelik, "gönderen maçta olmalı", engeller aynen).
  - Web (çerez) oturumu ve API anahtarı yolu bu kuraldan etkilenmez.
  - Sonuç: collector'ın komut satırındaki `backfill-positions` / `backfill-items` araçları
    (grup admini uçları) artık çalışmaz; rol düzeltme web arayüzünden yapılır.
- **Hız sınırı:** giriş, cihaz girişi, davet önizleme ve kabulü, sıfırlama isteği, sıfırlama,
  şifre değiştirme ve hesap silme — başarısız denemede ~250 ms sabit gecikme; IP başına
  60 sn'de 10 başarısız denemeden sonra 429 + `Retry-After`. Başarılı deneme sayacı SIFIRLAMAZ
  (aksi hâlde kendi hesabıyla araya giriş serpiştiren biri başka hesaba sınırsız deneme
  yapabilirdi). (GÖREV 41: admin anahtarı ve onun ayrı sayacı kalktı.)
  Sıfırlama isteği her çağrıda sayaca yazılır ve gecikme alır (yanıt süresi adresin kayıtlı
  olup olmadığını ele vermez). Sınır EŞZAMANLI isteklerde de tutar: süren (henüz sonuçlanmamış)
  denemeler pencereye sayılır — bir IP'nin aynı anda gönderdiği istekler sınırı aşamaz. Başarıyla
  biten deneme hakkı tüketmez (ve sayacı sıfırlamaz).
- **Şifre özeti kuyruğu:** eşzamanlı şifre özeti sayısı sınırlıdır (bellek tavanı) ve sırada
  bekleyen istek sayısı ile bekleme süresi de sınırlıdır; sınır dolunca istek bekletilmez,
  `503` + `Retry-After` döner ("sunucu yoğun"). 503 başarısız deneme SAYILMAZ.
  Girişte parametre yükseltme (eski özetin yeniden üretilmesi) en-iyi-çabadır: kuyruk doluysa
  atlanır, doğru şifreyle giriş yine başarılıdır.
- **Sıfırlama bağlantısının ömrü** 24 saattir (e-posta, `/sys` elle bağlantısı ve
  `create-sysadmin` için aynı).
- **Sıfırlama isteğinde bekleme süresi (Teoman, 2026-12-03):** hesabın son 10 dakika içinde
  üretilmiş, kullanılmamış bir sıfırlama kaydı varsa `POST /auth/password/reset-request`
  yenisini ÜRETMEZ ve e-posta GÖNDERMEZ; yanıt yine 204'tür ve diğer durumlardan ayırt
  edilemez (aynı sayaç yazımı, aynı gecikme). Sistem yöneticisinin elle ürettiği bağlantı
  (§5.2) ve `create-sysadmin` bu beklemeye TABİ DEĞİLDİR (her zaman üretir).
- **Çerez yalnız web, Bearer yalnız cihaz oturumunu** taşır; istekte Bearer varsa çereze
  bakılmaz. Şifre değiştirme diğer oturumları iptal ETMEZ (sıfırlama eder); ancak hesabın
  bekleyen (kullanılmamış) sıfırlama bağlantılarını GEÇERSİZ kılar (Teoman, 2026-12-03).
- **Kayıt temizliği (Teoman, 2026-12-03):** bitişinin (süre sonu ya da iptal) üzerinden 30 gün
  geçmiş oturum kayıtları ile kullanılmış ya da süresi dolmuş olup üzerinden 30 gün geçmiş
  sıfırlama kayıtları SİLİNİR. Uygulama açılışında ve sonrasında süreç içinde en fazla günde
  bir kez yapılır; ayrı zamanlayıcı yoktur. Temizlik hatası hiçbir isteği bozmaz. Davet
  kayıtları SİLİNMEZ (sistem yöneticisinin geçmişidir).
- **Hesap başına deneme sınırı YOKTUR** (Teoman, 2026-12-03 — bilinçli): düz bir hesap kilidi,
  e-postayı bilen birinin sahibini yeni girişlere kilitlemesine izin verirdi. Sınır yalnız IP
  başınadır.
- **Bilgi sızdırmama:** yanlış giriş her zaman aynı yanıtı verir ("E-posta veya şifre hatalı");
  sıfırlama isteği adres kayıtlı olsun olmasın 204 döner; geçersiz/süresi dolmuş/kullanılmış
  davet ve sıfırlama token'ları ayırt edilemez tek bir 404 döner.
- **E-posta gizliliği:** bir hesabın e-postası yalnız (a) sahibine `GET /auth/me`'de ve
  (b) sistem yöneticisine `/sys/*` uçlarında ve (c) davet bir e-postaya kilitliyse o davetin
  token'ını elinde tutana `POST /auth/invite/preview`'de (§5.1) döner. Başka HİÇBİR yanıtta
  e-posta bulunmaz.
- **Önbellek:** `/api/v1/*` yanıtları `Vary: Cookie, Authorization, X-Group, X-API-Key` taşır;
  varsayılan `Cache-Control: no-store` kuralı (GÖREV 37) aynen geçerlidir.

## 4. Grup çözümleme ve erişim

Site YALNIZ hesapla açılır (Teoman, 2026-12-01): oturumsuz ziyaretçi yalnız giriş, davet
kabul ve şifre sıfırlama ekranlarını görür. Otomatik API belgeleri (`/docs`, `/redoc`,
`/openapi.json`) varsayılan olarak KAPALIDIR (404); yalnız `API_DOCS=1` ortam değişkeniyle
(yerel geliştirme) açılır.

- **Grup seçimi:** istek `X-Group: <ad>` header'ı taşır — ana grup için `main`, ek gruplar
  için küçük harfli ad (`g2`). Oturum (çerez ya da Bearer) + üyelik denetimi → o grubun DB'si
  (`deps.get_db` tek nokta olmaya devam eder). Üye değilse 403; grup yoksa 404.
- **Sistem yöneticisi** her grubun üyesi sayılır (kendi oyuncusu olmayan grupta da davet
  kesebilmesi için).
- **Grup etiketi:** gösterim adı `GROUP_<AD>_LABEL` env'inden (ana grup: `MAIN_GROUP_LABEL`);
  yoksa grubun adı.
- **`X-API-Key` (GEÇİŞ DÖNEMİ):** yalnız collector'ın kullandığı altı uçta geçerli kalır —
  `POST /ingest/match`, `POST /health/heartbeat`, `GET /players`, `GET /matches`,
  `PUT /matches/{id}/positions`, `PUT /matches/{id}/items`. Diğer bütün uçlarda anahtar tek
  başına 401 alır. Web UI anahtar sormaz, saklamaz. Anahtarın tamamen kaldırılması collector
  0.5.0 yaygınlaştıktan sonra AYRI karardır.
- **Kimlik öncelik sırası (grup uçları):** istekte `X-API-Key` VARSA geçerli olmalıdır (geçersiz
  anahtar, geçerli oturum olsa bile 401). Bu kural grup çözümlemesi yapan uçlar içindir;
  `/auth/*`, `/sys/*` ve `/profiles/*` anahtara hiç bakmaz. Oturum varsa grubu `X-Group`
  belirler, anahtar belirlemez.
  Oturum yoksa anahtar yalnız altı uçta grubu belirler. `X-Group` eksik 400.
- **`X-Admin-Key`:** bu aşamada aynen kalır (Kontrol Paneli şifresi), ancak artık oturumun
  ÜSTÜNE biner: önce oturum + üyelik, sonra admin anahtarı.
- **Grup değişimi (web):** GÖREV 37 kuralı sürer — seçili grup değişince sayfa TAM yenilenir.

## 5. Uçlar

### 5.1 Hesap (`/auth`)
```
POST   /auth/login                 {email, password} → 204 + Set-Cookie
POST   /auth/logout                → 204 (oturumu iptal eder, çerezi siler)
GET    /auth/me                    → {profile_id, email, is_sysadmin,
                                      links: [{puuid, riot_id}],
                                      groups: [{name, label, player_id, display_name}]}
POST   /auth/invite/preview        {token} → {display_name, riot_id, group_label, email: str|null}
                                      -- kayıt ekranının "Bu sen misin?" bilgisi
POST   /auth/invite/accept         {token, email?, password} → 201 + Set-Cookie
                                      -- davette e-posta varsa gövdedeki yok sayılır
                                      -- OTURUM AÇIKKEN çağrılırsa yalnız {token} yeter: puuid
                                      --   mevcut hesaba eklenir (ikinci Riot hesabı) → 204;
                                      --   davet başka bir e-postaya kilitliyse 403
                                      -- Token HİÇBİR uçta URL yolunda/sorgusunda taşınmaz
                                      --   (ingress erişim log'una düşmesin); hep gövdededir.
POST   /auth/password/change       {current_password, new_password} → 204
POST   /auth/password/reset-request {email} → 204 (her zaman)
POST   /auth/password/reset        {token, new_password} → 204 (tüm oturumları iptal eder)
POST   /auth/device-login          {email, password, label} → {token, expires_at}
GET    /auth/sessions              → [{id, kind, label, created_at, last_seen_at, current}]
DELETE /auth/sessions/{id}         → 204
DELETE /auth/account               {password} → 204
```
- **Davet önizlemesi ANLIK GÖRÜNTÜ gösterir (Teoman, 2026-12-03):** `display_name` ve `riot_id`
  davetin KESİLDİĞİ andaki değerlerdir (`invites` satırından); sonradan değişen grup verisinden
  OKUNMAZ — davet edilen kişi, sistem yöneticisinin daveti keserken gördüğü kimliği görür.
  Anlık görüntüsü olmayan eski davette (`riot_id` NULL) güncel değere düşülür. Davet e-postası
  da aynı anlık görüntüyü kullanır.
- **Davet kabulü atomiktir:** hesap oluşturma + bağ + davetin `used_at`'i tek transaction.
  E-posta zaten kayıtlıysa 409 ("bu e-postayla hesap var; giriş yapıp bağlantıyı tekrar aç").
- **Hesap silme:** hesap, bağlar, oturumlar, vitrin silinir. Grup verisine DOKUNULMAZ: oyuncu
  satırları, maçlar ve ratingler kalır; oyuncu yeniden "kayıt olmamış" görünür ve yeniden
  davet edilebilir. Son sistem yöneticisi kendini silemez (409). Silinen hesabın KESTİĞİ
  davetler de silinir (`invites.created_by` başıboş kalamaz).
- `GET /auth/me` → `groups`: sistem yöneticisi, oyuncusu olmadığı grupları `player_id: null`
  ile görür. Hesabın aynı grupta iki `puuid`'si varsa o grup iki satır döner.
- **E-posta doğrulaması YOKTUR:** güvenin kökü davet bağlantısıdır. Yanlış yazılmış adres
  yalnız şifre sıfırlamayı etkiler; çaresi sistem yöneticisinin elle sıfırlama bağlantısı
  üretmesidir (§5.2).

### 5.2 Sistem yönetimi (`/sys` — yalnız `is_sysadmin`, aksi 403)
```
GET    /sys/groups                 → [{name, label, players, eligible, registered}]
GET    /sys/groups/{name}/players  → [{player_id, display_name, riot_id, matches_played,
                                       eligible: bool, ineligible_reason: str|null,
                                       account: {profile_id, email}|null,
                                       invite: {id, email, created_at, expires_at}|null}]
POST   /sys/invites                {group, player_id, email?} → 201 {id, url, expires_at, email_sent}
POST   /sys/invites/bulk           {group} → 201 [{player_id, display_name, id, url, expires_at}]
                                      -- uygun + kayıtsız + etkin daveti olmayan HERKES için
DELETE /sys/invites/{id}           → 204 (iptal)
POST   /sys/accounts/{profile_id}/reset-link → {url, expires_at}
```
- **Davet koşulu (Teoman kuralı — "yalnız maçta yer almış oyuncu katılabilir"):** oyuncunun
  `puuid`'si dolu VE o grupta en az bir `match_participants` satırı olmalı; `puuid` başka bir
  hesaba bağlı olmamalı. Aksi 422 + sebep (`ineligible_reason` ile aynı metin).
- Bir `puuid` için aynı anda en çok BİR etkin davet vardır: yenisi eskisini iptal eder.
- Davet ömrü 14 gün. `url` = `{PUBLIC_URL}/#davet=<token>` (token URL parçasında taşınır,
  sunucu log'una düşmez). Token saklanmadığı için bağlantı SONRADAN yeniden gösterilemez;
  kaybolursa yeni davet kesilir.
- `email` verilirse davet e-postası gönderilir; `email_sent` gönderimin sonucudur. E-posta
  hatası isteği BAŞARISIZ YAPMAZ — bağlantı her durumda yanıtta döner (WhatsApp ile iletilebilir).
- **İlk sistem yöneticisi:** `python -m app.cli create-sysadmin --email ... --group ... --player-id ...`
  (pod içinde bir kez). Hesabı şifresiz oluşturur, oyuncuya bağlar ve şifre belirleme
  bağlantısını konsola basar. Sistem yöneticisi atamanın başka yolu yoktur.

### 5.3 Var olan grup uçlarına ek
Oyuncu taşıyan bütün yanıtlara (`GET /players`, `GET /leaderboard`, `GET /players/{id}/stats`,
maç katılımcıları) eklenir:
```
"profile_id": 17 | null      -- bağlı hesabın sistem profili; null = henüz kayıt olmadı
```
`GET /players/{id}/stats`'ta alan yanıtın ÜST seviyesindedir (`player` bloğu değişmez).
Yalnız oyuncu referansı (`player_id` + `display_name`) taşıyan iç nesnelere (sinerji, haftanın
enleri, nemesis, rulet, dengeleme yuvaları) EKLENMEZ. Değer istek başına tek toplu okumayla
çözülür; `control.db` yoksa `null` döner.
Ek alandır; mevcut alanlar değişmez. `null` iken Web UI "Sistem profili" düğmesini gösterir
ama açmaz: "Bu oyuncu henüz kayıt olmadı" uyarısı çıkar.

## 6. Sistem profili (`/profiles`)

Oturumu olan HERKES, HERHANGİ bir hesabın sistem profilini görebilir — ortak grup şartı
yoktur (Teoman, 2026-12-01: profilden profile geçilebilen bir ağ). Gizleme seçeneği YOKTUR:
hesabın üyesi olduğu bütün gruplar ve yer aldığı bütün maçlar görünür. Bu uçlar `X-Group`
İSTEMEZ.

```
GET /profiles/{profile_id}
→ {profile_id, display_name, riot_ids: [..],
   groups: [{name, label, player_id, display_name, rank, of, matches_played, wins, losses,
             kda: {k, d, a, ratio}, rating: {score, perf_avg}}],
   totals: {matches_played, wins, losses, kda: {...}, top_champions: [{champion, games, wins}]},
   showcase: {badges: [{group, group_label, ...rozet nesnesi}],
              pinned_match: {group, match_id}|null}}

GET /profiles/{profile_id}/matches?limit=20&before=<imleç>
→ {items: [{group, group_label, match_id, played_at, duration_s, status,
            won: bool, team, position, champion, items: [..],
            stats: {kills, deaths, assists, ...},
            rating_change: {score_before, score_after, delta}|null}],
   next: "<imleç>"|null}

GET /profiles/{profile_id}/matches/{group}/{match_id}
→ o grubun `GET /matches/{id}` yanıtının AYNISI (katılımcılarda `profile_id` ile)

PUT /profiles/me/showcase   {badges: [{group, badge}], pinned_match: {group, match_id}|null} → 204
```
- **Rating gruplar arasında BİRLEŞTİRİLMEZ.** Her grubun rating'i yalnız kendi kartında,
  kendi oyuncu havuzuna göre gösterilir. `totals` yalnız rating DIŞI toplamlardır.
- **Birleşik maç geçmişi:** hesabın bütün `puuid`'lerinin bütün gruplardaki maçları, `played_at`
  azalan tek liste. `valid` ve `roulette` maçlar girer (`roulette`'te `rating_change: null`);
  `void` maçlar girmez. `rating_change`, grup Geçmiş ekranındaki efektif score farkıyla
  (GÖREV 18) AYNI tanımdır. İmleç opak ve kararlıdır (`played_at` + grup + maç id).
- **Süzme ve sıralama [arayüz turu, Teoman 2026-12-04]:** `GET /profiles/{profile_id}/matches`
  isteğe bağlı şu parametreleri alır; hiçbiri verilmezse davranış yukarıdakiyle BİREBİR aynıdır:
  - `champion=<ad>` — profil sahibinin o maçta oynadığı şampiyon (tam ad, büyük/küçük harf
    duyarsız).
  - `result=win|loss` — profil sahibinin sonucu.
  - `position=TOP|JUNGLE|MIDDLE|BOTTOM|UTILITY` — profil sahibinin koridoru (`null` koridorlu
    maç bu süzgeçle hiç eşleşmez).
  - `min_kda=<sayı ≥ 0>` — profil sahibinin o maçtaki KDA oranı ≥ değer. Oran
    `(kills + assists) / max(1, deaths)`; K/D/A'dan biri `null` ise maç bu süzgeçle eşleşmez.
  - `sort=newest|oldest|kda_desc|kda_asc|duration_desc|duration_asc` (varsayılan `newest`).
    Eşitlikte ikincil sıra her zaman `played_at` azalan + grup + maç id'dir (deterministik);
    KDA sıralarında oranı hesaplanamayan, süre sıralarında `duration_s`'i `null` olan maçlar
    (iki yönde de) sona düşer. `result`, `position`, `sort` değerleri tam eşleşir (büyük/küçük
    harf duyarlı); `champion` 1–64 karakter.
  Süzgeçler VE'lenir. Geçersiz değer `422`. İmleç opaktır ve üretildiği süzgeç + sıralamaya
  bağlıdır: başka süzgeç/sıralamayla gönderilen imleç `422`. Yanıta `total` eklenir: geçerli
  süzgeçle eşleşen toplam maç sayısı (sayfadan bağımsız; UI "N maç" yazısı için).
- **Satırda on oyuncu [arayüz turu, 2026-12-04]:** her geçmiş öğesi ek olarak
  `participants: [{player_id, profile_id, display_name, team, champion, position}]` taşır (on
  oyuncu; takım, sonra grup maç yanıtındaki sıra). Yeni bilgi açmaz: aynı veri profil maç
  detayı ucundan zaten okunabilir. `winner_team` de öğeye eklenir.
- **Maç detayı erişimi:** profil sahibinin o maçta YER ALMASI şartıyla, izleyenin o gruba üye
  olması GEREKMEZ. Sahibin yer almadığı maç bu uçtan 404 döner (bir grubun bütün geçmişi
  profil üzerinden dolaşılamaz).
- **Vitrin:** en çok 6 rozet (yalnız hesabın o grupta GERÇEKTEN kazandığı rozetler; aksi 422)
  ve en çok 1 sabitlenmiş maç (yalnız yer aldığı maç; aksi 422). Rozet nesnesi grup rozet
  ucunun şekliyle aynıdır.
- **Alan ayrıntıları:** profil `display_name` = ilk grup kartının adı (ana grup önce; kart yoksa
  `null`). Kart `kda` = `{k, d, a, ratio}` (istatistik yoksa `null`); kart `rating.score` leaderboard'daki
  ham değerdir. `top_champions`: yalnız valid maçlar, en çok 5 (maç sayısı ↓, galibiyet ↓, ad ↑).
  Geçmiş satırında `stats` ve `items` grup maç yanıtındaki katılımcı alanlarıyla aynıdır;
  `delta = round(score_after − score_before, 2)`. `limit` 1–100 (varsayılan 20); bozuk imleç 422;
  aynı `played_at`'te sıra kararlıdır. `void` maç, profil maç detayında da 404'tür.
- **Vitrin ayrıntıları:** aynı rozet iki kez gönderilemez (422). Sonradan geçersizleşen giriş
  (maç void edildi, bağ silindi) yanıttan sessizce düşer, hata üretmez. Sistem yöneticisinin
  oyuncusu olmadığı gruplar profilde görünmez.
- Hepsi salt-okur türetilmiştir (vitrin tercihi hariç): grup DB'lerine yazılmaz, rating'e
  etkisi yoktur, replay sonrası aynı kalır.

## 7. Web UI (özet — ayrıntılı tasarım ayrı turda)

- Oturum yoksa yalnız: giriş · davet kabul (`#davet=`) · şifre sıfırlama (`#sifirla=`).
- API anahtarı modalı KALKAR; yerine sol panelde grup değiştirici (hesabın grupları).
  Tek grubu olan kullanıcı seçim görmez.
- Sol panelde hesap bölümü: sistem profilim · oturumlar/cihazlar · şifre değiştir · çıkış.
- Grup profilinde "Sistem profili" düğmesi (§5.3). Listelerde kullanıcının KENDİ satırı işaretlenir.
- Sistem profili: grup kartları + vitrin + birleşik maç geçmişi (ince kartlar: şampiyon,
  build, KDA, sonuç, rating değişimi; tıklayınca kart aşağı doğru açılır ve maçın tam
  görünümünü gösterir). Görsel dil mevcut ekranlardan türetilir.
- Sistem yöneticisine özel "Davetler" ekranı: grup seç → oyuncu listesi (kayıtlı / davetli /
  uygun / uygun değil) → tek tek ya da toplu davet → bağlantıyı kopyala.
- Framework'süz kalır (savunulan karar #5); bütün yeni metinler i18n (tr/en).

## 8. Collector (sürüm 0.5.0)

- İlk açılışta giriş ekranı (e-posta + şifre) → `POST /auth/device-login`; token exe yanında,
  Windows DPAPI ile kullanıcıya bağlı şifrelenmiş dosyada durur.
- Gruplar `GET /auth/me`'den gelir; `groups.json` ve elle anahtar girme gerekmez. Pencerede
  hesabın profili + grupları görünür; kullanıcı grup seçip "Maçları tara" der.
- Otomatik yönlendirme (GÖREV 36) aynen: maç, oyuncuları tanıyan gruba gider.
- İstekler `Authorization: Bearer` + `X-Group` ile atılır. Token geçersizse (401) collector
  maçı outbox'ta TUTAR ve yeniden giriş ister; veri kaybı olmaz.
- Eski sürümler (≤0.4.x) `X-API-Key` ile çalışmaya devam eder (§4 geçiş dönemi).

## 9. E-posta

- Standart SMTP (stdlib `smtplib`, TLS): `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`,
  `SMTP_PASSWORD`, `MAIL_FROM`, ayrıca bağlantı üretimi için `PUBLIC_URL`. Değerler k8s
  secret'ında; REPOYA YAZILMAZ. Sağlayıcı önerisi: Resend (SMTP arayüzüyle) — sağlayıcı
  değişimi yalnız ayar değişikliğidir.
- SMTP yapılandırılmamışsa uygulama ÇALIŞIR: e-posta gönderilmez, `email_sent: false` döner,
  şifre sıfırlama isteği 204 döner ama posta çıkmaz (sistem yöneticisi elle bağlantı üretir).
- İki şablon: davet, şifre sıfırlama (tr + en tek gövdede). Davet gönderimi senkrondur
  (`email_sent` gerçek sonucu taşır; 10 sn zaman aşımı, hata isteği bozmaz); sıfırlama postası
  arka planda gönderilir. `SMTP_HOST` + `MAIL_FROM` zorunlu; port varsayılanı 587 (STARTTLS
  zorunlu), 465 doğrudan TLS. `PUBLIC_URL` yoksa bağlantılar görelidir (`/#davet=…`).

## 10. Canlıya geçiş

1. Deploy (site o andan itibaren yalnız hesapla açılır; hesabı olmayan giremez).
2. `create-sysadmin` → Teoman şifresini belirler.
3. Davetler ekranı → her grup için toplu davet → bağlantılar dağıtılır.
4. Collector 0.5.0 yayınlanır; eski sürümler anahtarla göndermeyi sürdürür.
Geri dönüş: önceki imaja dönmek yeterlidir (`control.db` grup verisinden bağımsızdır).
