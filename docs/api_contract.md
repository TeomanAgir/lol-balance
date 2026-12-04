# Backend API Contract — v1

> **GÖREV 41 (Teoman, 2026-12-03) — `admin_contract.md` bu dosyanın üstüne biner:** (1) `X-Admin-Key` KALKTI; aşağıda "admin anahtarı ister" diye geçen her uç artık "grup admini rolü ister" diye okunur ("503 yapılandırılmamış" ve admin hız sınırı yok). (2) `PUT /matches/{id}/positions|items` da admin rolü ister. (3) `POST /ingest/match` maçı doğrudan işlemez: gönderim onaya düşer (yanıta `status`, `submission_id` eklendi; `match_id` onaylanana kadar `null`). (4) `GET /matches?include_pending=1` bekleyen gönderimleri de döner; yeni `/submissions/*`, `/admin/submissions/*`, `/admin/ban-requests` uçları. (5) `X-API-Key` grup başına şalterle ve yalnız dört uçta geçerlidir.

Base: `{BACKEND_URL}/api/v1` · Auth: **GÖREV 39'dan (Teoman, 2026-12-01) itibaren hesap oturumu + `X-Group`** — tek doğruluk kaynağı `auth_contract.md`. Bu dosyada "`X-API-Key` ister" diye geçen her uç artık "oturum + grup üyeliği ister" diye okunur; `X-API-Key` yalnız geçiş döneminde ve yalnız collector'ın altı ucunda geçerlidir (auth_contract §4). Grup DB'si, izolasyon ve `X-Admin-Key` kuralları aşağıda yazıldığı gibi sürer (admin anahtarı oturumun ÜSTÜNE biner). Oyuncu taşıyan yanıtlara `profile_id` eklenir (auth_contract §5.3). Tarihsel not: önceki model GRUP başına tek shared secret idi ve kullanıcı bazlı auth bilinçli olarak kapsam dışıydı.

**Çoklu grup (GÖREV 35, Teoman 2026-11-10):** Tek backend süreci birden fazla arkadaş
grubuna ("grup") hizmet eder. Her grubun KENDİ API anahtarı, KENDİ admin anahtarı ve KENDİ
SQLite dosyası vardır; isteğin grubunu yalnız `X-API-Key` belirler (URL, header veya gövdede
ayrı bir grup alanı YOKTUR; yanıt şekilleri DEĞİŞMEZ; yeni endpoint YOKTUR).
- **Ana grup:** `API_KEY` / `ADMIN_KEY` / `DB_PATH` env'leri (bu karardan önceki tek ortam;
  davranışı ve verisi birebir aynı kalır, veri taşınmaz).
- **Ek grup:** `GROUP_<AD>_API_KEY` (grubu tanımlar) + `GROUP_<AD>_ADMIN_KEY` (isteğe bağlı).
  `<AD>` = `[A-Z0-9]{1,32}`; grubun DB dosyası `DB_PATH` ile AYNI dizinde
  `group_<ad küçük harf>.db`'dir (yol env'den alınmaz — türetilir). Değerler k8s secret'ında
  yaşar, REPOYA YAZILMAZ. Yeni grup = secret'a anahtar ekle + yeniden başlat.
- **Yapılandırma hataları:** değeri boş `GROUP_<AD>_API_KEY` grubu TANIMLAMAZ (yok sayılır,
  uyarı log'u). `<AD>` biçime uymuyorsa (alt çizgi, küçük harf, 33+ karakter) değişken grup
  tanımı DEĞİLDİR (yok sayılır, uyarı log'u; o anahtar 401 alır). API anahtarı olmadan
  tanımlanan `GROUP_<AD>_ADMIN_KEY` de yok sayılır (uyarı log'u). İki grubun API anahtarı
  AYNIYSA (ana grup dahil) uygulama BAŞLAMAZ (hangi gruba ait olduğu belirsiz istek kabul
  edilemez); iki grup AYNI DB dosyasına düşüyorsa (ör. `DB_PATH`'in kendisi `group_x.db`)
  yine BAŞLAMAZ. Log'lara anahtar DEĞERİ yazılmaz.
- **Doğrulama:** `X-API-Key` hiçbir grupla eşleşmezse 401 (bugünkü yanıtın aynısı).
  `X-Admin-Key` YALNIZ isteğin grubunun admin anahtarıyla karşılaştırılır; o grubun admin
  anahtarı yoksa/ASCII değilse 503 (aşağıdaki kurallar grup başına uygulanır). Bir grubun
  admin anahtarı başka grubun API anahtarıyla birlikte ASLA geçerli değildir. Hız sınırı
  sayacı değişmez (IP başına, gruplar arası ortak).
- **İzolasyon:** bütün uçlar yalnız isteğin grubunun DB dosyasını açar — oyuncular, maçlar,
  ingest idempotency'si (`source_game_id` UNIQUE grup başınadır), iki rating evreni, replay,
  rulet, collector sağlığı ve bunlardan türeyen her şey grup başınadır. `POST /admin/replay`
  yalnız çağıranın grubunu yeniden üretir. Süreç içi durum (önbellek/kilit) gruplar arasında
  veri sızdıramaz.
- **TEK istisna — meta verisi ORTAKTIR:** `meta_snapshots` yalnız ANA grubun DB'sinde
  yaşar; `GET /meta/*` ve `/admin/meta/*` uçları hangi gruptan çağrılırsa çağrılsın o tabloyu
  okur/yazar. `/admin/meta/*` çağıranın KENDİ grubunun admin anahtarıyla doğrulanır; yani her
  grubun admini meta'yı güncelleyebilir/geri alabilir ve etkisi tüm gruplara yansır (Teoman
  kararı; veri herkese aynı kamuya açık kaynaktan gelir).
- Migration'lar açılışta her grubun DB dosyasına uygulanır (dosya yoksa oluşturulur).
- **İstemci tarafı yalıtım (GÖREV 37):** aynı URL farklı anahtarla farklı grubun verisini
  döndürdüğü için (a) `/api/v1/*` yanıtları `Vary: X-API-Key` taşır ve uç kendi
  `Cache-Control`'ünü koymadıysa `Cache-Control: no-store` alır (meta uçlarının `no-cache`'i
  aynen kalır; statik webui mount'u etkilenmez); (b) Web UI'da API anahtarı DEĞİŞTİĞİNDE sayfa
  TAM yeniden yüklenir — önceki grubun bellekteki durumu (oyuncu id'leri, açık profil, seçimler,
  geri zinciri, yoldaki yanıtlar) yeni gruba taşınamaz. Anahtar aynı kalırsa yeniden yükleme yok.

**Admin anahtarı (fix-2, Teoman 2026-08-19; kapsam fix-3'te genişletildi):** İdari uçlar
`X-API-Key`'e EK olarak `X-Admin-Key` header'ı ister. Değer backend'e `ADMIN_KEY` env
değişkeniyle verilir (k8s secret; REPOYA ASLA YAZILMAZ — repo public). `ADMIN_KEY`
yapılandırılmamışsa bu uçlar 503 döner (Türkçe `detail`: admin anahtarı
yapılandırılmamış); header yok/yanlışsa 403. Web UI'daki giriş noktası "Kontrol Paneli"
sayfasıdır: sayfa şifreyi her ziyarette sorar, yalnız bellekte tutar (localStorage'a
YAZILMAZ) ve `GET /admin/ping` ile doğrular.

**Korunan uçların TAM listesi (fix-3, Teoman 2026-08-19):**
`POST /matches/{id}/void` · `POST /matches/{id}/unvoid` ·
`POST /matches/{id}/roulette/unlink` · `POST /players` · `PATCH /players/{id}` ·
`POST /admin/replay` · `GET /admin/ping` · `GET /admin/meta/status` · `POST /admin/meta/refresh` ·
`GET /admin/meta/history` · `POST /admin/meta/activate/{id}` (son dördü GÖREV 34, bkz. §8 "Meta verisi").

**Bilinçli olarak AÇIK kalanlar** (yalnız `X-API-Key`) ve gerekçeleri:
- `PUT /matches/{id}/positions` ve `PUT /matches/{id}/items` — **collector bağımlılığı**:
  `backfill-positions` ve `backfill-items` komutları bu uçları arkadaşların PC'sinden
  çağırır (collector/backfill_positions.py, backfill_items.py). Admin'e alınsalardı
  arkadaşların exe'si 403 alırdı ve düzeltmenin tek yolu admin şifresini herkese dağıtmak
  olurdu — bu, şifrenin varlık sebebini yok ederdi. Karar: uç açık kalır, ancak WEB UI'daki
  rol düzeltme düğmesi Geçmiş'ten KALDIRILIP Kontrol Paneli'ne taşınır (asıl risk olan
  "yanlış tıklayan arkadaş" senaryosu böyle kapanır).
- `POST /roulette` ve `POST /roulette/clear` — eğlence modu yüzeyi, Teoman kararı.
- `POST /balance`, `POST /balance/nemesis` — salt hesap, veri değiştirmez.

**ADMIN_KEY yalnız ASCII olabilir (fix-3):** HTTP header'ları latin-1 ile taşınır ve
tarayıcı `fetch`'i kod birimi > 255 olan karakterde TypeError atar; ASCII olmayan anahtar
(ör. `ş`, `ğ`, `ı`) doğru girilse bile 403'e düşer ve panel sessizce kilitli kalır.
Backend, `ADMIN_KEY` ASCII olmayan karakter içeriyorsa idari uçlarda **503** döner ve
`detail` bunu açıkça söyler (uygulama BAŞLAMAYA devam eder — site geri kalanıyla ayakta
kalır). Yapılandıranın gördüğü mesaj teşhis edici olmalıdır.

**Hız sınırı (fix-3):** Admin doğrulaması başarısız olan istek en az ~250 ms geciktirilir
(sabit gecikme, sızıntısız) ve istemci IP'si başına kayan 60 sn penceresinde 10 başarısız
denemeden sonra uç **429** döner (`Retry-After` saniye cinsinden). Başarılı doğrulama
sayacı sıfırlar. Sayaç süreç belleğindedir (tek replica; kalıcılık gerekmez). Amaç
`GET /admin/ping`'in sınırsız bir şifre oracle'ı olmasını engellemektir.

## 1. Ingest
`POST /ingest/match` — bkz. `ingest_contract.md` (tek doğruluk kaynağı orası).

## 2. Oyuncular
```
GET  /players                      → [{id, display_name, riot_id, puuid,
                                       matches_played,
                                       rating: {mu, sigma, ordinal,
                                                perf_avg, score}}]      -- roster listesi; web UI'ın
                                                                        -- seçim ekranının kaynağı
                                     -- puuid nullable'dır (manuel eklenen oyuncu ilk maçına kadar
                                     -- NULL). Collector'ın backfill roster filtresi puuid ile
                                     -- eşleştirir; riot_id değişebilir, puuid kalıcıdır.
                                     -- (CHANGE_REQUESTS: lcu-collector 2026-08-11)
POST /players                      → {display_name, riot_id?}  → 201 {id}
                                     -- X-Admin-Key İSTER (fix-3; Kontrol Paneli)
                                     -- oyuncuyu ilk maçından önce roster'a eklemek için;
                                     -- ilk maçında puuid, riot_id eşleşmesiyle bu kayda bağlanır
                                     -- (bkz. db_schema "Yeni oyuncu")
PATCH /players/{id}                → kısmi güncelleme (display_name)
                                     -- X-Admin-Key İSTER (fix-3; ad düzeltme yalnız
                                     -- Kontrol Paneli'nden yapılır). Collector bu ucu
                                     -- KULLANMAZ (yalnız GET /players okur).
```
`ordinal = mu - 3*sigma` (W/L çekirdeğinin muhafazakâr tahmini). `perf_avg` ve `score`
harman engine alanlarıdır (bkz. rating_contract.md "Harman Engine"): aktif version bir
harman engine'i iken (bugün `openskill-pl-blend25-v1`) `score` efektif rating'dir ve
**leaderboard `score` ile sıralanır**; harman olmayan version'larda `perf_avg = null`,
`score = ordinal`.
Misafir/üye ayrımı yoktur; ingest'te bilinmeyen puuid otomatik oyuncu oluşturur (bkz. db_schema).

**Rol ratingleri (GÖREV 0):** `GET /players` ve `GET /leaderboard` her oyuncuda ek olarak
`role_ratings` nesnesi döner — 5 anahtar her zaman mevcut:
```json
"role_ratings": {
  "TOP":     {"mu": 25.0, "sigma": 8.333, "perf_avg": 1.0, "score": 0.0, "matches": 0},
  "JUNGLE":  {"mu": 26.4, "sigma": 7.1,  "perf_avg": 1.12, "score": 6.3, "matches": 4},
  "MIDDLE":  {"...": "..."}, "BOTTOM": {"...": "..."}, "UTILITY": {"...": "..."}
}
```
Hiç oynanmamış rol default döner (mu=25, sigma=25/3, perf_avg=1.0, score=0.0, matches=0).
Harman olmayan aktif version'da ana rating kuralının aynısı geçerlidir: `perf_avg = null`,
`score = mu - 3*sigma` (rol çekirdeğinin ordinal'i). Spec: rating_contract.md "Rol Rating Evreni".

### Oyuncu profili (GÖREV 1)
```
GET /players/{id}/stats
→ 200 {
  "player": {"id": 3, "display_name": "Teoman", "riot_id": "Teoman#TR1"},
  "totals": {"matches": 10, "wins": 6, "losses": 4, "winrate": 0.6},
  "kda": {"kills_avg": 5.2, "deaths_avg": 3.1, "assists_avg": 7.4, "ratio": 4.06},
  "favorite_champion": {"champion": "Ahri", "matches": 4, "winrate": 0.75},
  "favorite_role": {"role": "MIDDLE", "matches": 5},
  "synergy": [
    {"player_id": 7, "display_name": "Fugori",
     "matches_together": 5, "wins_together": 4, "winrate": 0.8}
  ]
}
```
Kurallar (tümü yalnız `status='valid'` maçlar üzerinden; GÖSTERİM istatistiğidir,
rating'e girmez — Faz 2 pair-synergy rating modeli AYRI ve hâlâ kapsam dışıdır):
- `totals`: oyuncunun valid maç sayısı ve W/L; `winrate = wins / matches` (maçsız oyuncuda
  `matches: 0`, `winrate: null`).
- `kda`: yalnız kills/deaths/assists ÜÇÜ DE null olmayan maçlardan; `*_avg` maç başına
  ortalama, `ratio = (ΣK + ΣA) / max(1, ΣD)`. Hiç statlı maç yoksa `kda: null`.
- `favorite_champion` [REVİZE Teoman, 2026-08-15]: champion null olanlar hariç,
  EN FAZLA MAÇ KAZANILAN şampiyon (galibiyet sayısı; oran değil). Kırılım: galibiyet
  çok → o şampiyonla maç sayısı çok → ad alfabetik küçük. Yanıta `wins` alanı eklendi:
  `{"champion": "Ahri", "matches": 4, "wins": 3, "winrate": 0.75}`. Hiç galibiyet yoksa
  (tüm şampiyonlarda 0 kazanç) kural aynı kırılımla 0-kazançlılar arasından seçer;
  hiç şampiyonlu maç yoksa `null`.
- `favorite_role`: position null hariç en çok oynanan rol; eşitlikte kanonik sıra
  (TOP < JUNGLE < MIDDLE < BOTTOM < UTILITY); hiç yoksa `null`.
- `synergy` [YENİDEN TANIMLANDI — GÖREV 22, Teoman 2026-08-19]: "birlikteyken daha iyi
  oynuyor musunuz" ölçüsü. Eski tanım (salt birlikte-winrate, eşik 2) canlı veride
  gürültü olduğu ölçülerek terk edildi (split-half korelasyon −0.22, permütasyon
  p=0.70, oyuncuların %39'unda birinci sıra 2-3 maça dayanıyordu; ayrıntı
  CHANGE_REQUESTS 2026-08-19). Yanıt şekli:
  ```json
  {"player_id": 7, "display_name": "Fugori", "matches_together": 5, "wins_together": 4,
   "winrate": 0.8, "score": 0.255, "perf_delta": 0.18}
  ```
  Tanım (X = oyuncu, Y = aday arkadaş; hepsi yalnız valid maçlar):
  - `together` = X ve Y'nin AYNI TAKIMDA olduğu maçlar, `n = |together|`;
    **aday olma eşiği `n >= 4`** (MIN_TOGETHER).
  - `solo(Z)` = Z'nin valid maçları EKSİ `together` (yani çiftin dışındaki maçları).
  - `perf_lift(Z) = ort(perf_score(Z, together)) − ort(perf_score(Z, solo(Z)))`;
    perf_score'u olmayan maç ortalamaya GİRMEZ; taraflardan birinde ortalama
    hesaplanamıyorsa (hiç perf'li maç yok) o oyuncunun lift'i `0` sayılır.
    `perf_delta = (perf_lift(X) + perf_lift(Y)) / 2`.
  - `wr_lift = wins(together)/n − (wr_solo(X) + wr_solo(Y))/2`, burada
    `wr_solo(Z) = wins(solo(Z))/|solo(Z)|`, `solo(Z)` boşsa `0.5`.
  - `score = n/(n+M) * (W_WR * wr_lift + W_PERF * PERF_SCALE * perf_delta)` —
    `M=4` (shrinkage; küçük örneklem ortalamaya çekilir), `W_WR=W_PERF=0.5`,
    `PERF_SCALE=3.4` (perf farkını winrate ölçeğine getiren katsayı).
  - Yanıta yalnız **`score > 0`** olanlar girer, en fazla 3 kayıt; sıralama `score`
    azalan → `matches_together` azalan → `display_name` alfabetik (hesap HAM değerle,
    yuvarlama yalnız yanıtta: `score` ve `perf_delta` 3 ve 2 ondalık). Uygun/pozitif
    kimse yoksa `[]` (UI "kayda değer sinerji yok" der; sahte birinci GÖSTERMEZ).
  - Bu bir GÖSTERİM katmanıdır: rating'e girmez, `perf_score` tanımına dokunmaz
    (rating paketinden okunur, kopyalanmaz), replay determinizmi şarttır. Katsayılar
    (`M`, `W_*`, `PERF_SCALE`, `MIN_TOGETHER`) gösterim ayarıdır — dondurulmuş rating
    spec'i DEĞİLDİR; değişmeleri replay gerektirmez, yalnız contract güncellemesi ister.
  - UI başlığı "en sinerjili takım arkadaşın" DEĞİL, "birlikte en iyi oynadıkların"
    dilindedir (modülün iddiası veriyle örtüşsün diye; Teoman kararı).
- `top_items` (GÖREV 14): oyuncunun `items` bilgisi DOLU valid maçlarındaki eşya
  sayımları — `[{"item_id": 3031, "matches": 5}]`, en fazla 10 kayıt, sıralama
  sayım azalan → item_id artan. Aynı maçta aynı eşya bir kez sayılır. Hiç items'lı
  maç yoksa `[]`. "Favori eşya" SEÇİMİ web UI'dadır: üretilmiş eşya haritasındaki
  `tags` ile trinket/tüketilebilir olanlar atlanır, kalan ilk kayıt favori gösterilir
  (backend eşya meta verisi bilmez).
- Bilinmeyen oyuncu → `404`.
- Hassasiyet: tüm oran/ortalama alanları (`*_avg`, `ratio`, `winrate`) 2 ondalığa
  yuvarlanır; sıralama ve eşitlik kırılımları yuvarlanmamış değerle yapılır.

### Rating tarihçesi (GÖREV 10)
```
GET /players/{id}/rating-history
→ 200 {
  "player_id": 3,
  "engine_version": "openskill-pl-blend25-v1",
  "points": [
    {"match_id": 12, "played_at": "2026-08-11T20:41:03Z", "win": true,
     "champion": "Ahri", "position": "MIDDLE",
     "score_after": 3.41,
     "stats": {"kills": 7, "deaths": 2, "assists": 9}}
  ]
}
```
Kurallar (salt-okur; rating'e etkisi yok):
- Yalnız `status='valid'` maçlar; sıra replay sort-key'iyle birebir aynı (kronolojik artan).
  Determinizm: `POST /admin/replay` sonrası yanıt bit-bit aynı kalmalıdır.
- `score_after` = o maç SONRASI efektif score (leaderboard `score` alanıyla aynı tanım):
  aktif engine harmansa `mu_eff - 3*sigma_after`, `mu_eff` o ana kadarki KÜMÜLATİF
  `P_avg` ile hesaplanır (o maç dahil, kronolojik önekteki perf_score'ların ortalaması;
  `perf_score` NULL satırlar ortalamaya katılmaz — rating_contract P_avg tanımıyla
  tutarlı). Hesap rating paketinin mevcut yardımcılarıyla yapılır, formül backend'e
  KOPYALANMAZ. Harman olmayan engine'de `score_after = mu_after - 3*sigma_after`.
- `win` = katılımcının takımı `winner_team` ile aynı mı. `champion`/`position` ve
  `stats` içindeki k/d/a alanları nullable'dır (ingest ile tutarlı); k/d/a'nın üçü de
  null ise `stats: null` döner.
- Hassasiyet: `score_after` 2 ondalığa yuvarlanır (leaderboard ile aynı).
- Bilinmeyen oyuncu → `404`; hiç valid maçı olmayan oyuncuda `points: []`.
- Zaman aralığı filtresi SUNUCUDA YOKTUR: yanıt tam tarihçedir, aralık seçimi web UI'da
  istemci tarafında yapılır (maç hacmi küçük; parametre gerekirse ayrı karar).

### Rozetler (GÖREV 11+12; katalog GÖREV 24'te yeniden tasarlandı)
```
GET /players/{id}/badges[?include_locked=false]
→ 200 {
  "player_id": 3,
  "matches_played": 22,
  "badges": [
    {"key": "mvp", "count": 7, "last_match_id": 42,
     "best_match_id": 37, "best_value": 1.62,
     "tier": "gold", "rate": 0.32, "next_tier_count": 9,
     "progress": null,
     "stellar_quest": {"target": 3, "best": 2, "met": false}},
    {"key": "veteran_20", "count": 1, "last_match_id": 40,
     "best_match_id": null, "best_value": null,
     "tier": null, "rate": null, "next_tier_count": null,
     "progress": {"current": 22, "target": 20},
     "stellar_quest": null}
  ]
}
```
Kurallar (salt-okur TÜRETİLMİŞ gösterim katmanı; DB'ye YAZILMAZ; rating'e etkisi yok;
determinizm: `POST /admin/replay` sonrası yanıt bit-bit aynı kalmalıdır — hiçbir tanım
`now()`, rastgelelik ya da ileriye bakma kullanamaz):
- **Kaynak:** rulet üçlüsü (`roulette_*`, `gambler`) `status='roulette'` maçlardan, geri
  kalan HEPSİ yalnız `status='valid'` maçlardan türetilir.
- **Katalog sırası SABİTTİR** ve `badges/rozetler.md`'deki ID sırasıyla birebir aynıdır
  (görsel dosya adları bu ID'lere bağlı — sıra DONDURULMUŞ, yeni rozet SONA eklenir):
  `mvp, vision, damage, cs_per_min, gold, role_duel, role_record, pr_perf, pr_damage,
  kill_20, kda_10, deathless, comeback, tragic_hero, marathon_5, win_streak_3,
  lose_streak_3, bench_2, nemesis_6, duo_6, versatile, veteran_10, veteran_20,
  veteran_50, roulette_complete, roulette_winner, gambler, perfect_quad` (28 rozet).
  NOT: `perfect_quad` katalog SONUNA eklenmiştir (ID 28) — sıra dondurulmuş olduğu için
  yeni rozet araya girmez, sona eklenir (görsel dosya adları ID'ye bağlı).
- **Varsayılan yanıt DEĞİŞMEZ anlamda kalır:** `include_locked=false` (varsayılan) iken
  yalnız `count > 0` rozetler döner. `include_locked=true` iken katalogdaki TÜM anahtarlar
  döner (`count: 0` olanlar dahil) — kilitli rozetin ilerlemesini göstermek için. Bilinmeyen
  oyuncu → `404`; rozetsiz oyuncuda `badges: []`.
- `last_match_id` = rozeti SON kazandıran maç (blok rozetlerinde bloğun son maçı, eşik
  rozetlerinde eşiği tamamlayan maç). `count: 0` kayıtlarda `null`.
- `best_match_id` / `best_value` = rozetin EN İYİ kazanıldığı an — yalnız ölçülebilir
  değeri olan sınıflarda (`record`, `role`, `personal`): rekor rozetlerinde o maçtaki
  metrik değeri, `role_duel`'de perf oranı, kişisel rekorlarda yeni rekor değeri.
  Eşitlikte replay sırasında İLK gelen maç. Diğer sınıflarda ikisi de `null`.
- `tier` / `rate` / `next_tier_count` / `stellar_quest`: yalnız KADEMELİ rozetlerde (aşağıya
  bkz.), diğerlerinde `null`. (`next_tier_rate` alanı GÖREV 24 kademe revizyonunda
  kaldırıldı — örnek 2026-10-04'te buna göre düzeltildi, CHANGE_REQUESTS.)
- `progress`: `{"current": int, "target": int}` — yalnız ilerlemesi tanımlı sınıflarda,
  diğerlerinde `null`. Kilometre (`veteran_*`) → valid maç sayısı / eşik; `versatile` →
  oynanan farklı rol / 5; ilişkisel (`nemesis_6`, `duo_6`) → en yüksek rakip/arkadaş
  galibiyet sayısı / 6; blok (`win_streak_3`, `lose_streak_3`, `bench_2`) → AÇIK serinin
  son maça kadarki uzunluğu / N; `gambler` → `roulette_winner` sayısı / 5. Maç-anı koşullu
  sınıflarda (rekor, anlatısal, kişisel, rol) `progress` YOKTUR (`null`).
- `matches_played` = oyuncunun valid maç sayısı (kademe oranının ve ilerlemenin paydası;
  istemci kendi hesaplamasın diye yanıtta verilir).
- **mvp** (GÖREV 12): maç başına, KAZANAN takımın aktif engine `rating_history`
  satırındaki en yüksek `perf_score`'lusu (yuvarlanmamış). Kırılım: perf → kills
  çok → assists çok → deaths az → player_id küçük. `perf_score` NULL satır aday
  değildir; kazanan takımda hiç perf yoksa o maçta MVP yoktur. Kırılımda NULL
  kills/assists en düşük, NULL deaths en yüksek sayılır (son anahtar player_id
  olduğundan sonuç her hâlükârda deterministiktir).
- **vision / damage / gold**: maçtaki 10 oyuncu içinde ilgili statın (vision_score /
  damage_to_champs / gold) en yükseği; NULL statlılar aday değildir; EŞİTLİKTE eşit
  olan HERKES rozeti alır; hiç non-null yoksa o maçta rozet yoktur. **cs_per_min**:
  aynı kural, metrik `cs / (duration_s/60)`; `duration_s` NULL veya `<= 0` olan maç
  bu rozet için dışıdır (diğer rekor rozetleri etkilenmez).
- **deathless**: `deaths == 0` (NULL değil) bitirilen her maç.
- **comeback**: oyuncu kazanan takımda + İKİ takımın da 5 oyuncusunun gold'u non-null
  + kazanan takımın gold toplamı kaybedenden KÜÇÜK.
- **win_streak_3** [GÖREV 24: eşik 5→3, çünkü grubun tarihindeki en uzun seri 4'tü ve rozet
  ÖLÜYDÜ]: oyuncunun kronolojik (replay sort-key) valid maçlarında her TAMAMLANAN ardışık
  3 galibiyet bloğu 1 rozet; bloklar ayrıktır (4-6. galibiyetler yeni bloğu doldurur),
  mağlubiyet sayacı sıfırlar.
- **lose_streak_3** ("Kara Seri", GÖREV 24 YENİ): `win_streak_3`'ün aynası — ardışık 3
  mağlubiyet bloğu; galibiyet sayacı sıfırlar. Ayrık bloklar.
- **bench_2** ("Sonsuz Bench") [GÖREV 24: blok 3→2]: oyuncunun kronolojik valid maçlarında,
  KENDİ takımının TEK BAŞINA en düşük `perf_score`'lusu olduğu her tamamlanan ardışık
  2 maç bloğu 1 rozet (ayrık bloklar). Karşılaştırılabilirlik: kendi takımının
  5 oyuncusunun da perf'i non-null olmalıdır; karşılaştırılamayan maç seriyi KIRAR.
  En düşükte eşitlik varsa o maç bench SAYILMAZ ve seriyi kırar (kırılım uygulanmaz).
- **perfect_quad** ("Kusursuz Dörtlük", Teoman 2026-08-19, KADEMELİ — NADİR ölçek):
  oyuncu AYNI MAÇTA dört şeyi birden yaparsa 1 rozet: maçın MVP'si olmak + maçın en yüksek
  şampiyon hasarı + maçın en çok gold'u + maçın en yüksek CS/dk'sı. Her bileşen kendi
  rozetinin kuralıyla ölçülür (`mvp`, `damage`, `gold`, `cs_per_min` tanımları birebir);
  dolayısıyla MVP tekliği (kazanan takımda tek başına en yüksek perf) ve `cs_per_min`'in
  `duration_s` şartı burada da geçerlidir. Dört bileşenden biri hesaplanamıyorsa o maç bu
  rozetin dışındadır. Tekrarlanabilir. Kalibrasyon (canlı 25 maç): **5 olay / 3 oyuncu**
  (Konna 3, SoSiSwithSaLaM 1, Śhade 1) — bileşenler güçlü korelasyonlu olduğu için
  beklenenden sık; zorluk NADİR kademe ölçeğinde ve `stellar` görevinde yaşar (3 maç üst
  üste Kusursuz Dörtlük fiilen ulaşılamazdır, bilinçli "efsane" eşiği).
- **role_duel** ("Koridor Hâkimi", GÖREV 24 YENİ, KADEMELİ): maç başına, oyuncunun
  `perf_score`'u kendi rolündeki RAKİBİNİN perf'inin **≥ 1.5 katı** ise 1 rozet.
  Şartlar: o maçta ilgili rolde KARŞI takımlarda tam 2 non-NULL `position` slotu olmalı
  (aksi hâlde o maç×rol bu rozetin dışındadır; diğer roller etkilenmez) ve iki oyuncunun
  da `perf_score`'u non-NULL olmalı. Rakip perf'i `<= 0` ise oran tanımsızdır → rozet yok.
  `best_value` = oran (perf_oyuncu / perf_rakip). Tekrarlanabilir.
- **role_record** ("Rolün Rekoru", GÖREV 24 YENİ): oyuncu, KENDİ ROLÜNDE grubun tek-maçlık
  `perf_score` rekorunu kırarsa 1 rozet. Rekor MAÇ-ÖNCESİ snapshot'tır: kronolojik sırada
  o maçtan ÖNCEKİ tüm valid maçlarda aynı rolde görülmüş en yüksek perf, kesin olarak (`>`)
  aşılmalıdır. Şart: o rolde ≥10 önceki slot bulunmalı (yeterli tarih olmadan "grup rekoru"
  anlamsızdır) — bu sayım YALNIZ `perf_score`'u non-NULL olan slotları içerir (perf'i
  olmayan slot "görülmüş en yüksek perf"in parçası olamaz; `pr_*` kuralının aynısı).
  Tekrarlanabilir; `best_value` = yeni rekor değeri.
- **pr_perf** ("Yeni Zirve") / **pr_damage** ("Kişisel Hasar Rekoru") — GÖREV 24 YENİ,
  KİŞİSEL REKOR sınıfı: oyuncu, kendi kronolojik geçmişindeki en iyi değeri kesin olarak
  (`>`) aşarsa 1 rozet. Metrikler: `pr_perf` → `perf_score`; `pr_damage` →
  `damage_to_champs / (duration_s/60)`. Şartlar: metriği hesaplanabilir (non-NULL;
  `pr_damage` için `duration_s > 0`) EN AZ **5 önceki karşılaştırılabilir maç** bulunmalı
  (6. maçtan itibaren rekor sayılır — aksi hâlde ilk maçlar otomatik rekor olurdu).
  Metriği hesaplanamayan maç ne rekor adayıdır ne de bu 5'lik sayaca girer. Marj YOKTUR
  (kesin aşma yeter). Tekrarlanabilir; `best_value` = en yüksek rekor değeri.
- **kill_20** ("Kıyım", YENİ): bir maçta `kills >= 20` (NULL aday değil). Tekrarlanabilir.
- **kda_10** ("Kusursuz Maç", YENİ): `(kills + assists) / max(1, deaths) >= 10`; k/d/a
  ÜÇÜ DE non-NULL olmalı. Tekrarlanabilir.
- **tragic_hero** ("Talihsiz Kahraman", YENİ): maç başına, KAYBEDEN takımın TEK BAŞINA en
  yüksek `perf_score`'lusu (`bench_2`'nin aynası). Kaybeden takımın 5 oyuncusunun da perf'i
  non-NULL olmalı; en yüksekte EŞİTLİK varsa o maçta rozet YOKTUR (kırılım uygulanmaz).
  Tekrarlanabilir.
- **marathon_5** ("Maraton", YENİ): oyuncunun bir OYUN GECESİNDE ≥5 valid maçı varsa, o gece
  için 1 rozet (tekrarlanabilir: her nitelikli gece 1). **Gece tanımı:** `played_at` (UTC)
  değerinden 6 saat çıkarılarak elde edilen tarih — yani sabaha kadar süren oturum tek gece
  sayılır. Duvar saati/yerel saat dilimi KULLANILMAZ (determinizm). `last_match_id` = o
  gecenin replay sırasındaki son maçı.
- **nemesis_6** ("Kabus", YENİ) / **duo_6** ("Kader Ortağı", YENİ): TEK SEFERLİK ilişkisel
  rozetler. `nemesis_6`: aynı RAKİBE karşı (aynı maçta karşı takımlarda) ≥6 galibiyet.
  `duo_6`: aynı TAKIM ARKADAŞIYLA ≥6 birlikte galibiyet. `last_match_id` = eşiği İLK
  dolduran maç (aynı maçta birden çok karşı/arkadaş eşiği doldurursa maç aynıdır).
  `progress.current` = o oyuncunun herhangi bir rakip/arkadaşla ulaştığı EN YÜKSEK sayı.
- **versatile**: 5 rolün hepsinde (position; NULL sayılmaz) ≥1 valid maç — tek seferlik.
- **veteran_10 / veteran_20 / veteran_50** [GÖREV 24: 25→20; 50 KORUNDU ama bugün kimsede
  yok — `include_locked` ile HEDEF olarak gösterilir (Teoman kararı)]: valid maç sayısı
  eşikleri — her biri tek seferlik ve bağımsız (50 maçlıda üçü de görünür).
- **roulette_complete / roulette_winner / gambler (GÖREV 23):** Katalogdaki TEK istisna
  olarak `status='roulette'` maçlardan türetilir (rulet maçları valid süzgeçli diğer TÜM
  rozetlerin zaten dışındadır). Kaynak: maça bağlı rulet oturumunun atamaları (bkz. "Rulet").
  **roulette_complete**: oyuncuya atanan 2 eşyanın İKİSİ DE o maçın final envanterinde
  (`items` alanı; karşılaştırma KÜME bazlıdır — sıra/yinelenme önemsiz; `items` NULL ise
  doğrulanamaz → rozet yok). **roulette_winner**: complete koşulu + oyuncunun takımı
  `winner_team`. **gambler**: oyuncunun roulette_winner sayısı `>= 5` — tek seferlik,
  `last_match_id` = 5.'yi tamamlayan maç. Kronoloji replay sort-key'iyle aynıdır;
  determinizm kuralı (replay sonrası aynı yanıt) bu üçü için de geçerlidir.
- Rozet adları/açıklamaları backend'de TUTULMAZ (yanıt yalnız `key` taşır); çeviri
  web UI i18n sözlüklerindedir (i18n_contract kuralı).
- **Görsel hattı (GÖREV 24, "ucu açık" — Teoman kararı 2026-08-19):** madalyon görselleri
  `webui/assets/badges/<ID>.png` (ID = katalog sırası, bkz. `badges/rozetler.md`; `.webp`
  de kabul). Görseller SONRADAN ve TEKER TEKER eklenir; arayüz görselin varlığını ÇALIŞMA
  ANINDA anlar (yükleme hatasında sessizce mevcut simge/metin görünümüne düşer) — yani
  yeni görsel eklemek için kod, liste veya manifest güncellemesi GEREKMEZ, dosyayı koyup
  deploy etmek yeterlidir. Backend bu görselleri BİLMEZ (yanıt yalnız `key` taşır);
  ID↔key eşlemesi web UI'da tek bir sabittedir. Şu an görseller HENÜZ YOK: sistem basit
  simge görünümüyle çalışır, madalyonlar geldikçe kendiliğinden devreye girer.

#### Kademe — ALTI SEVİYE (GÖREV 24; 3→6 genişletme: Teoman, 2026-08-19)
Yalnız **7 rozet kademelidir**: `mvp`, `vision`, `damage`, `cs_per_min`, `gold`, `role_duel`
(STANDART ölçek) ve `perfect_quad` (NADİR ölçek).
**Kademe KÜMÜLATİF SAYAÇLADIR ve ASLA DÜŞMEZ** [REVİZE — Teoman, 2026-08-19]. Ölçüt
rozetin kaç kez kazanıldığıdır (`count`); ORAN KULLANILMAZ. Gerekçe (Teoman): oran
ilerlemeyi paydaya bağlıyordu — oynadıkça payda büyüdüğü için kötü bir gece kademeyi
DÜŞÜREBİLİYOR ve yeni maç oynamak risk hâline geliyordu; ölçümle doğrulandı (aynı
oyuncunun MVP oranı 0.29 → 0.12'ye inip Platin'den Gümüş'e düşüyordu). Sayaç geri
gitmediği için kademe kalıcıdır ve her kazanım tartışmasız ileri taşır.

İki eşik ölçeği vardır (rozetin dağılım sıklığına göre; `GET /badges` katalogunda
`tier_scale` alanıyla bildirilir):

| `tier` | STANDART ölçek (`count >=`) | NADİR ölçek (`count >=`) |
|---|---|---|
| `bronze` | 1 | 1 |
| `silver` | 3 | 2 |
| `gold` | 5 | 3 |
| `platinum` | 8 | 4 |
| `diamond` | 12 | 6 |
| `stellar` | **sayaç YETMEZ — ÖZEL GÖREV ister, aşağıya bkz.** | aynı |

- **STANDART** ölçek: her maçta ~1 kez dağılan rozetler — `mvp`, `vision`, `damage`,
  `cs_per_min`, `gold`, `role_duel`. **NADİR** ölçek: seyrek olaylar — `perfect_quad`.
- Kalibrasyon (canlı 25 maç): standart ölçekte bugün Platin'de 4 kayıt var (vision 11,
  gold 11 ve 8, damage 10), **Elmas'ta kimse yok** ama iki oyuncu birer rozet uzakta —
  yani üst kademeler canlı hedef. Nadir ölçekte `perfect_quad` en yüksek sayaç 3 (Altın).
- `matches_played >= 8` şartı KALDIRILDI: sayaç bazlı sistemde gereksizdir (3 rozet
  kazanmak için zaten maç oynamış olmak gerekir).
- Yanıt alanları: `next_tier_count` = bir üst kademenin eşiği (en üstteyse `null`); UI
  "Platin'e 3 rozet kaldı" hesabını `next_tier_count - count` ile yapar. `rate`
  (`count / matches_played`) SALT BİLGİ olarak kalır — kademeyi ETKİLEMEZ, yalnız bilgi
  baloncuğunda gösterilebilir. `next_tier_rate` alanı KALDIRILDI.

**`stellar` = ELMAS + ÖZEL GÖREV (Teoman, 2026-08-19).** Sayaç eşiğiyle çıkılan en üst
kademe `diamond`'dır: "herkes elmasa kadar gelebilir". `stellar` yalnız şu İKİ şart birden
sağlanınca verilir:
1. `count` elmas eşiğinde olmalı (standart ölçekte ≥12, nadir ölçekte ≥6), VE
2. **GÖREV:** oyuncu o rozeti kariyerinde en az bir kez **ARDIŞIK 3 valid maçta** kazanmış
   olmalı. Ardışıklık oyuncunun kronolojik (replay sort-key) valid maçları üzerinden sayılır;
   rozetin değerlendirme kapsamına GİRMEYEN maç (ör. `cs_per_min` için `duration_s` NULL,
   `role_duel` için rolde tam 2 slot bulunmaması, `perfect_quad` için dört metrikten
  birinin hesaplanamaması) seriyi **KIRAR** (`bench_2` deseniyle
   tutarlı). Seri kariyerin herhangi bir yerinde olabilir ve GERİ ALINMAZ — sayaç gibi
   görev de kalıcıdır (kademe hiç düşmez).
   Görev rozete göre şudur: `mvp` → 3 maç üst üste MVP · `vision` → 3 maç üst üste maçın en
   yüksek vizyonu · `damage` → 3 maç üst üste en yüksek hasar · `cs_per_min` → 3 maç üst üste
   en yüksek CS/dk · `gold` → 3 maç üst üste en çok gold · `role_duel` → 3 maç üst üste rol
   rakibini ≥1.5× geçmek · `perfect_quad` → 3 maç üst üste Kusursuz Dörtlük (fiilen ulaşılamaz
   sayılır; bilinçli olarak "efsane" eşiğidir).
- Kalibrasyon (canlı 25 maç): en uzun ardışık seriler vision 8 ve 3, damage 4 ve 3, gold 4
  ve 3, cs_per_min 2. Sayaç eşiğiyle birleşince bugün `stellar` kaydı YOKTUR (Elmas'ta kimse
  yok), ama Konna Netlaka'nın `gold` sayacı 11 ve zaten 3'lük serisi var — bir Kasa rozeti
  daha alınca hem Elmas'a çıkıp hem görevi karşılayarak ilk `stellar`ı alacak. Yani en üst
  kademe oynanarak kazanılan canlı bir hedeftir.
- Kademeli rozetlerin yanıtına görev ilerlemesi eklenir:
  `"stellar_quest": {"target": 3, "best": 2, "met": false}` — `best` = oyuncunun o rozette
  kariyerdeki EN UZUN ardışık kazanım serisi, `met` = `best >= target`. Kademesiz rozetlerde
  `null`. UI bunu "Stellar görevi: en iyi seri 2/3" olarak gösterir.

- `rate` yanıtta 2 ondalığa yuvarlanır ve SALT BİLGİDİR (kademe hesabına girmez).
- **Kilitli kademeli rozet** (`include_locked=true` ile gelen `count: 0` kaydı): `tier`
  `null`, `rate` `0.0` (oyuncunun hiç valid maçı yoksa `null`), `next_tier_count` = bronz
  eşiği (`1`). Kademe yalnız KAZANILMIŞ rozette anlamlıdır.
- Kademe GÖRSEL GEREKTİRMEZ: her rozet için tek madalyon görseli vardır, altı kademe
  ayrımını web UI çerçeve/ışıma/etiketle verir (Teoman kararı — görsel yükü 27'de kalır).
  `stellar` kademesi web UI'da AYRICALIKLI bir işlem görür: gökkuşağı/CD kırınımı
  hissi veren devingen kenar (Clash Royale'in en nadir kart çerçevesi referansı).
- Diğer sınıflar (kişisel rekor, rol rekoru, anlatısal, blok, ilişkisel, kimlik, kilometre,
  rulet) KADEMELENMEZ. Gerekçe: kendi rekorunu kırmak deneyimle ZORLAŞIR, orana bağlı
  kademe çaylağı ödüllendirirdi; blok/tek-seferlik rozetlerde sayı zaten anlatıyı taşır.

#### Profil vitrini (GÖREV 24 UI turu, Teoman 2026-08-19)
Profilin en üstünde, puanın yanında **3 rozet** sergilenir. Seçim ölçütü **EN YÜKSEK
KADEME**dir (`stellar > diamond > platinum > gold > silver > bronze`; kademesiz rozetler
kademelilerden sonra gelir), eşitlikte `holders_pct` KÜÇÜK olan (grupta daha az kişide),
sonra `count` büyük olan, sonra katalog sırası. Gerekçe (Teoman): "sayfayı açan kişi
raf gibi duran Elmas/Stellar rozetleri görüp oyuncunun iyi olduğunu anlamalı; bu da
insanları profilini iyileştirmek için oynamaya iter."
- Vitrinde **çarpan (`×N`) belirgin okunur** — kaç kez kazanıldığı birincil bilgidir.
- Vitrinde **nadirlik yüzdesi YAZILMAZ** ve "en nadir 1/2/3" gibi sıra etiketi YOKTUR;
  nadirlik bilgisi hover/dokunma ile açılan bilgi baloncuğuna taşınır (aynı baloncuk
  aşağıdaki rozet kuyruğunda da çalışır).

#### Rozet kataloğu ucu (GÖREV 24 YENİ)
```
GET /badges
→ 200 {
  "roster_size": 18,
  "badges": [
    {"id": 1, "key": "mvp", "class": "record", "source": "valid",
     "tiered": true, "tier_scale": "standard", "one_time": false,
     "holders": 11, "holders_pct": 61.1}
  ]
}
```
- Salt-okur, türetilmiş, `X-API-Key` ister; DB'ye yazmaz. Katalog sırası yukarıdakiyle aynı.
- `class`: `record | role | personal | narrative | streak | relational | identity |
  milestone | roulette`. `source`: `valid | roulette`.
- `holders` = o rozetten en az 1 taşıyan oyuncu sayısı; `holders_pct` = `holders / roster_size`
  (1 ondalık). **`roster_size` = en az 1 valid maçı olan oyuncu sayısı** (hiç oynamamış kayıt
  nadirliği şişirmesin). `roster_size == 0` ise `holders_pct` `null`'dır (yalnız rulet maçı
  olan oyuncu rozet taşıyabilir ama kadroda sayılmaz — sıfıra bölme yok).
- Amaç iki yönlü: (a) web UI'da "bu rozet grupta N kişide" nadirlik göstergesi, (b) ileride
  "MVP kapışması" gibi modların makinece okunur katalog + sahiplik sorgusu (module-24-PLAN
  Faz C'nin karşılığı; ayrı bir `holders` listesi ucu GEREKMEDİ — mod, oyuncu bazlı uçla
  birleştirebilir).
- Maliyet global'dir (tüm oyuncuların rozetleri toplanır); replay-deterministiktir çünkü
  per-player hesapların saf toplamıdır.

### Haftanın enleri (GÖREV 2)
```
GET /highlights/weekly
→ 200 {
  "window": {"start": "2026-08-05T21:00:00Z", "end": "2026-08-12T21:00:00Z",
             "fallback": false},
  "best_player":  {"player_id": 3, "display_name": "Konna Netlaka",
                   "score": 5.5, "matches_in_window": 4} | null,
  "rising_star":  {"player_id": 7, "display_name": "Fugori",
                   "delta": 2.31, "matches_in_window": 4} | null,
  "best_by_role": {
    "TOP":     {"player_id": 9, "display_name": "SauronunAgzi",
                "score": 2.9, "matches_in_window": 2} | null,
    "JUNGLE": "... | null", "MIDDLE": "... | null",
    "BOTTOM": "... | null", "UTILITY": "... | null"
  }
}
```
Kurallar (tümü valid maçlar; salt-okur, rating'e etkisi yok):
- **Pencere:** `end` = şimdi (UTC), `start` = end − 7 gün; maç dahil olma koşulu
  `start < played_at <= end`. Bu pencerede hiç valid maç yoksa `end` = en son valid
  maçın `played_at`'i kabul edilir ve `fallback: true` döner (ekran veri varken asla
  boş kalmaz). Hiç valid maç yoksa üç alan da `null`/`null`'lu döner.
- **best_player:** pencerede ≥1 maç oynamışlar arasında GÜNCEL `score`
  (leaderboard değeri) en yüksek olan.
- **rising_star ("yıldız rukisi"):** pencerede ≥1 maç oynamışlar arasında pencere
  içi ordinal artışı en yüksek olan: `delta = (mu−3σ) son pencere maçı SONRASI −
  (mu−3σ) ilk pencere maçı ÖNCESİ` (ana evren `rating_history` satırlarından,
  aktif engine_version; 2 ondalık). Negatif de olabilir — yine en yüksek döner.
- **best_by_role:** her rol için pencerede o rolde ≥1 maç oynamışlar
  (role_rating_history) arasında GÜNCEL rol `score`'u en yüksek olan; o rolde kimse
  oynamadıysa `null`.
- Eşitlik kırılımları (hepsinde): ilgili değer azalan → pencere maç sayısı azalan →
  `display_name` alfabetik.
- `matches_in_window` = ilgili oyuncunun penceredeki valid maç sayısı (rol
  kartlarında o roldeki maç sayısı).
- Hiç valid maç yokken `window` rolling pencereyi (`now−7g`, `now`) ve
  `fallback: false` döner (çapalanacak maç yok). `score` ve `delta` 2 ondalığa
  yuvarlanır; sıralama/kırılımlar yuvarlanmamış değerle.
- UI: kartlara tıklanınca oyuncu profiline gider (GÖREV 1 görünümü).

### Nemesis (GÖREV 3)
```
GET /nemesis
→ 200 {
  "all_time": <pair | null>,
  "weekly":   <pair | null>,
  "active":   "weekly" | "all_time" | null    // maç önerisinin kullanacağı çift
}
pair = {
  "role": "MIDDLE",
  "players": [{"player_id": 1, "display_name": "A", "wins": 3},
              {"player_id": 7, "display_name": "B", "wins": 2}],
  "encounters": 5,
  "closeness": 0.8            // 1 - 2*|wins[0]/encounters - 0.5|; 1.0 = tam başa baş
}
```
Kurallar (salt-okur; Teoman kararları 2026-08-12, CHANGE_REQUESTS):
- **Karşılaşma:** valid bir maçta KARŞI takımlarda ve İKİSİ DE AYNI (non-null) position.
  Aday birim (çift, rol) üçlüsüdür; `encounters` o roldeki karşılaşma sayısıdır (aynı
  iki oyuncu farklı rollerde karşılaşmışsa bunlar ayrı adaylardır).
- **Uygunluk eşiği:** `encounters >= 3`. `all_time` tüm valid maçlardan; `weekly`,
  `GET /highlights/weekly` pencere kuralının AYNISI ile (son 7 gün + boşsa son maça
  çapa) pencere içi karşılaşmalardan hesaplanır.
- **Sıralama (önce başa-başlık):** `closeness` azalan → `encounters` azalan → rol
  kanonik sıra (TOP < JUNGLE < MIDDLE < BOTTOM < UTILITY) → (küçük player_id, büyük
  player_id) artan. `players` dizisi player_id küçük olan önce gelir.
- **active:** `weekly` doluysa "weekly", değilse `all_time` doluysa "all_time",
  ikisi de boşsa `null`.
- `closeness` 2 ondalığa yuvarlanır; sıralama ham değerle.

## 3. Maçlar
```
GET  /matches?limit=20             → son maçlar, katılımcılar ve rating değişimleriyle
                                     (`limit` 1..200; Kontrol Paneli "tüm maçlar" için
                                     üst sınırı kullanır — maç sayısı 200'ü aşarsa
                                     sayfalama AYRI karardır, fix-3)
GET  /matches?paged=1&limit=20[&before=<imleç>][&include_pending=1]
                                   → 200 {"items": [...], "next": "<imleç>"|null}
                                     SAYFALI biçim (Geçmiş ekranı, Teoman 2026-12-04: "neden az
                                     maç gösteriliyor" — ekran yalnız son 20 maçı çekiyordu).
                                     `paged` verilmezse yanıt yukarıdaki ÇIPLAK liste olarak
                                     kalır (eski collector'lar ve Yönetim bu biçimi kullanır).
                                     Kurallar aşağıda "Sayfalı maç listesi".
GET  /matches/{id}                 → tek maç; liste elemanıyla birebir aynı şekil,
                                     bilinmeyen id → 404 (GÖREV 10: profil grafiğinden
                                     maç detayına atlama)
PUT  /matches/{id}/items           → katılımcı envanterlerini yazar (GÖREV 14
                                     backfill-items; rating'e etkisi YOK, replay koşmaz)
POST /matches/{id}/void            → maçı void işaretler ve HER İKİ evrende replay
                                     tetikler. `X-Admin-Key` İSTER (fix-2 — herkese
                                     açık void kaldırıldı; web UI'da düğme yalnız
                                     Kontrol Paneli'ndedir). `status='roulette'` maçta
                                     409 — rulet maçı zaten rating dışıdır, void
                                     edilemez (Teoman, 2026-08-19; çözüm unlink'tir);
                                     `status='void'` maçta 422
POST /matches/{id}/unvoid          → void maçı `valid`'e döndürür + HER İKİ evrende
                                     replay (void'un simetriği; fix-2). `X-Admin-Key`
                                     İSTER. Bilinmeyen id → 404; `status != 'void'` →
                                     409 (Türkçe detail). Yanıt void'unkiyle birebir
                                     simetrik: {"match_id", "status": "valid",
                                     "matches_replayed", "role_matches_replayed",
                                     "engine_version"}
PUT  /matches/{id}/positions       → katılımcı rollerini günceller (GÖREV 0)
```

`PUT /matches/{id}/positions` (rol düzeltme — web UI'daki maç detayından):
```json
{ "positions": { "1": "TOP", "4": "JUNGLE", "7": null } }
```
- Anahtarlar bu maçın `player_id`'leri (string; JSON nesne anahtarı), değerler
  `TOP|JUNGLE|MIDDLE|BOTTOM|UTILITY|null`. Kısmi güncelleme serbesttir.
- Maçta olmayan `player_id` veya geçersiz rol → `422`. Bilinmeyen maç → `404`.
- Başarıda rol evreni replay'i koşar (ana rating ETKİLENMEZ);
  yanıt: `{"updated": 3, "role_matches_replayed": 7}`.
- Ham `ingest_events` değişmez; güncellenen yalnız `match_participants.position`'dır
  (bkz. db_schema "küratörlü alan" notu).

`PUT /matches/{id}/items` (GÖREV 14 — collector `backfill-items` raw_archive'dan çağırır):
```json
{ "items": { "1": [6697, 6676, 3036, 3031, 1055, 2523, 3340], "4": [] } }
```
- Anahtarlar bu maçın `player_id`'leri (string), değerler 0-7 elemanlı int dizisi
  (ham sıra; `[]` = "bilgi var, envanter boş"). Kısmi güncelleme serbest; mevcut
  değerin ÜZERİNE yazar (ham arşiv otoritedir). Maçta olmayan `player_id` veya
  7'den uzun/int-olmayan dizi → `422`; bilinmeyen maç → `404`.
- Yanıt: `{"updated": 2}`. Rating'e etkisi yoktur, hiçbir replay tetiklenmez;
  ham `ingest_events` değişmez (güncellenen yalnız `match_participants.items_json`).

**Sayfalı maç listesi (`GET /matches?paged=1`, Teoman 2026-12-04):**
- Öğe şekli `GET /matches` liste öğesiyle BİREBİR aynıdır; sıra `played_at` azalan, eşitlikte
  `id` azalan. `void` maçlar bugünkü gibi listede yer alır (Geçmiş onları soluk gösterir).
- `limit` 1–50 (varsayılan 20; dışı `422`). `before` opak imleçtir (bir önceki yanıtın `next`
  değeri aynen); bozuk imleç `422`. `paged` yalnız `1`/`true` kabul eder; `before` tek başına
  (`paged` olmadan) `422`.
- `next`: bu sayfadan sonra daha eski MAÇ varsa imleç, yoksa `null`. İmleç yalnız maçlar
  üzerinden ilerler (`played_at` + `id`).
- `include_pending=1`: onay bekleyen gönderimler YALNIZ ilk sayfada (`before` yokken) döner —
  HEPSİ (sayfa `limit`'ine sayılmazlar; en çok 50), o sayfanın maçlarıyla `played_at` sırasına
  harmanlanmış olarak (aynı `played_at`'te bekleyen önce). `before` verilmişken bekleyen
  gönderim dönmez. Böylece eski tarihli bir bekleyen gönderim sayfalar arasında kaybolmaz.
- Yetki ve diğer kurallar çıplak biçimle aynıdır. Salt okunur.

**Oyuncunun maç geçmişi (arayüz turu, Teoman 2026-12-04 — grup içi profilde maç geçmişi):**
```
GET /players/{id}/matches?limit=20&before=<imleç>
→ 200 {"items": [ <GET /matches liste öğesi>, ... ], "next": "<imleç>"|null, "total": <sayı>}
```
- Öğe şekli aşağıdaki `GET /matches` liste öğesiyle BİREBİR aynıdır (on katılımcının tamamı,
  `rating_change`, `items`, `roulette`, `profile_id` dahil) — UI aynı satır bileşenini kullanır.
- Yalnız bu oyuncunun YER ALDIĞI `valid` ve `roulette` maçlar; `void` ve onay bekleyen
  gönderimler girmez. Sıra `played_at` azalan, eşitlikte `id` azalan (deterministik).
- `limit` 1–50 (varsayılan 20; dışı `422`). `before` opak imleçtir: bir önceki yanıtın `next`
  değeri aynen geri gönderilir; bozuk imleç `422`. Son sayfada `next: null`.
- Bilinmeyen oyuncu `404`. Yetki diğer okuma uçlarıyla aynıdır (oturum + `X-Group` + üyelik).
  Salt okunur; rating'e etkisi yoktur.
- **Süzme ve sıralama [Teoman 2026-12-05 — süzgeç paneli grup içi profilde de]:** uç, sistem
  profili geçmişiyle (`auth_contract §6` "Süzme ve sıralama") AYNI isteğe bağlı parametreleri
  AYNI anlamla alır; "profil sahibi" yerine yoldaki oyuncu (`{id}`) okunur:
  `champion=<ad>` · `result=win|loss` · `position=TOP|JUNGLE|MIDDLE|BOTTOM|UTILITY` ·
  `min_kda=<sayı ≥ 0>` · `sort=newest|oldest|kda_desc|kda_asc|duration_desc|duration_asc`
  (varsayılan `newest`). KDA oranının tanımı, `null` kuralları (eşleşmez / sıralamada sona
  düşer), VE'leme, değer biçimleri ve `422` kuralları oradakiyle birebir aynıdır. Eşitlikte
  ikincil sıra her zaman `played_at` azalan + maç `id` azalandır.
  - Hiçbir parametre verilmezse sıra, sayfalama ve imleç biçimi yukarıdakiyle BİREBİR aynıdır.
  - İmleç üretildiği süzgeç + sıralamaya bağlıdır: başka süzgeç/sıralamayla gönderilen imleç `422`.
  - Yanıta her zaman `total` eklenir: geçerli süzgeçle eşleşen toplam maç sayısı (sayfadan
    bağımsız): `{"items": [...], "next": ..., "total": 37}`.

`GET /matches` yanıt örneği (CHANGE_REQUESTS: web-ui 2026-08-11 — kanonik şekil budur):
```json
[{
  "id": 42, "source_game_id": "6874231955", "played_at": "2026-08-11T20:41:03Z",
  "duration_s": 1874, "winner_team": 100, "status": "valid",
  "participants": [{
    "player_id": 1, "display_name": "Teoman", "team": 100,
    "position": "MIDDLE", "champion": "Ahri",
    "stats": {"kills": 7, "deaths": 2, "assists": 9, "gold": 13250,
              "cs": 201, "damage_to_champs": 24810, "vision_score": 21},
    "items": [6697, 6676, 3036, 3031, 1055, 2523, 3340],
    "rating_change": {"mu_before": 25.0, "sigma_before": 8.333,
                      "mu_after": 26.1, "sigma_after": 7.9,
                      "score_before": 0.0, "score_after": 1.86}
  }]
}]
```
- `stats` alanları nullable (ingest_contract ile tutarlı). `items` nullable: NULL =
  "bilinmiyor" (eski exe/eski maç), `[]` = "bilgi var, boş" (GÖREV 14).
- `status` üç değerlidir (GÖREV 23): `valid | void | roulette`. `roulette` maç rating'e
  girmez (`rating_change: null`) ve valid süzgeçli tüm gösterim istatistiklerinin
  dışındadır; geçmişte görünür.
- `roulette` alanı (GÖREV 23, liste + detay aynı şekil): maça bağlı rulet oturumu yoksa
  `null`; varsa:
  ```json
  "roulette": {"session_id": 5, "assignments": [
    {"player_id": 1, "champion": "Aatrox", "position": "TOP",
     "item_ids": [3031, 3026], "bought": true, "won": true}
  ]}
  ```
  `bought` = atanan 2 eşyanın ikisi de final envanterde (küme bazlı; `items` NULL ise
  `null` = doğrulanamadı). `won` = `bought == true` VE oyuncunun takımı `winner_team`
  (bought null/false iken `false`). Rozet tanımlarıyla birebir aynı mantık (§2).
- `rating_change` **nullable**: maç `void` ise veya bu maç için rating satırı yoksa `null` gelir.
  Rating değişimi düz alan olarak DEĞİL, bu iç nesnede taşınır — `null`, "rating'e girmedi"
  durumunu ifade edebilmek için gereklidir.
- `score_before`/`score_after` (GÖREV 18, Teoman 2026-08-16): katılımcının EFEKTİF
  score'u — bu maçtan önce / sonra. Tanım "Rating tarihçesi" (§2) `score_after` ile
  BİREBİR aynıdır: harman engine'de kümülatif P_avg'lı `mu_eff - 3*sigma` (o maç
  dahil kronolojik önek; `score_before` aynı önekten o maç HARİÇ, oyuncunun hiç
  önceki maçı yoksa default durumdan), harman olmayan engine'de `mu - 3*sigma`.
  Hesap rating paketinin yardımcılarıyla yapılır (formül backend'e kopyalanmaz);
  2 ondalığa yuvarlanır; `POST /admin/replay` sonrası bit-bit aynı kalmalıdır.
  Gösterim: web UI Geçmiş kartındaki delta `score_after - score_before`'dur (W/L
  çekirdek mu farkı DEĞİL — blend20'de mu payı %20'ye düşünce çekirdek delta
  kullanıcı algısındaki "puan"la ters düşebiliyordu; GÖREV 18 kaydı).

## 4. Dengeleme (çekirdek özellik) — HER ZAMAN rol bazlı (GÖREV 0)
```
POST /balance
Body: {
  "player_ids": [1,2,3,4,5,6,7,8,9,10],
  "top_n": 3                        // en dengeli kaç alternatif dönsün (default 3)
}
→ 200 {
  "engine_version": "openskill-pl-blend25-v1",
  "suggestions": [
    {
      "team_100": [{"player_id": 1, "position": "TOP"},
                   {"player_id": 4, "position": "JUNGLE"},
                   {"player_id": 5, "position": "MIDDLE"},
                   {"player_id": 8, "position": "BOTTOM"},
                   {"player_id": 9, "position": "UTILITY"}],
      "team_200": [{"player_id": 2, "position": "TOP"}, "..."],
      "p_win_team_100": 0.512,
      "quality": 0.988              // 1 - 2*|p_win - 0.5|; 1.0 = mükemmel denge
    }
  ]
}
```
- Tam 10 farklı `player_ids` zorunlu; aksi `422`.
- Dengeleme HER ZAMAN rol bazlıdır (Teoman kararı 2026-08-11; eski salt-rating modu
  kaldırıldı). Her takım için rol ataması, rol score'ları toplamını maksimize edecek
  şekilde seçilir; `p_win` atanmış rollerin `(mu_eff_role, sigma_role)` değerleriyle
  hesaplanır. Algoritma spec'i: rating_contract.md "Rol Rating Evreni → Dengeleme".
- Hiç rol verisi olmayan oyuncu her rolde default prior (score 0, nötr) ile hesaba
  katılır — az veriyle sistem "dümdüz" çalışır.
- Backend 126 ayrımın tamamını değerlendirir (brute force), `quality` azalan sırada döner.

### Nemesis maçı (GÖREV 3)
```
POST /balance/nemesis
Body: {"player_ids": [10 farklı id], "top_n": 3}
→ 200 { /balance yanıtının aynısı } + "nemesis": {"source": "weekly"|"all_time",
                                                  "role": "MIDDLE",
                                                  "player_ids": [1, 7]}
```
- Aktif nemesis çifti yoksa (`GET /nemesis.active == null`) → `409` (Türkçe detail).
- Çiftin iki üyesi de `player_ids` içinde değilse → `422`.
- Kısıt: çift KARŞI takımlara ayrılır ve İKİSİ DE nemesis rolüne sabitlenir; kalan
  8 oyuncu ve rol slotu normal rol-bazlı optimizasyonla dağıtılır (rating_contract
  "Dengeleme" kuralları; ayrım uzayı çifti ayıran 70 ayrım, atama araması takım
  başına kalan 4 rolün 24 permütasyonu). Sıralama/quality tanımı değişmez.

## 4.5 Rulet (GÖREV 23 — eğlence modu)

Rastgele seçim (takım, rol, şampiyon, oyuncu başına 2 tamamlanmış eşya) İSTEMCİ
tarafındadır: web UI, vendored `webui/assets/ddragon/` verisinden seçer (eşya havuzu =
items.json'da `completed: true` bayraklılar, bkz. §8; şampiyon havuzu = champions.json).
Backend eşya/şampiyon meta verisi BİLMEZ (mevcut ilke): atamayı yalnız saklar, şeklen
doğrular ve maçla eşler.

```
POST /roulette
Body: {
  "assignments": [
    {"player_id": 1, "team": 100, "position": "TOP",
     "champion": "Aatrox", "item_ids": [3031, 3026]},
    "... tam 10 kayıt ..."
  ]
}
→ 201 {"session_id": 5, "created_at": "2026-08-17T19:00:00Z"}

GET /roulette/current
→ 200 {"session": null}  |  {"session": {"session_id": 5, "created_at": "...",
                                          "assignments": ["POST gövdesindeki 10 kayıt"]}}

POST /matches/{id}/roulette/unlink          # X-Admin-Key İSTER (fix-3)
→ 200 {"status": "valid", "matches_replayed": 19, "role_matches_replayed": 19}

POST /roulette/clear
→ 200 {"deleted": 3}
```

Kurallar:
- **POST /roulette doğrulaması** (aksi `422`, Türkçe detail): tam 10 kayıt; `player_id`'ler
  farklı ve mevcut; takımlar 5/5; her takımda 5 rolün her biri tam 1 kez; `champion` boş
  olmayan string ve 10 kayıtta birbirinden farklı; `item_ids` tam 2 farklı pozitif int
  (backend "tamamlanmış eşya" kontrolü YAPMAZ — havuz süzgeci istemcidedir, ham id saklanır).
- **Tek açık oturum:** başarılı POST, o anda `open` durumdaki TÜM oturumları `cancelled`
  yapar (arkadaş grubu tek lobi; en fazla 1 açık oturum değişmezi).
- **Otomatik eşleşme (ingest'te):** duplicate olmayan VE auto-void olmayan yeni maçta,
  açık oturum varsa VE `created_at` son 24 saat içindeyse VE maçın 10 `player_id` kümesi
  oturumunkiyle birebir aynıysa → maç `status='roulette'` yazılır, oturum `linked` olur
  (`match_id` bağlanır). Koşullar sağlanmazsa oturum açık kalır. Rulet maçı HİÇBİR rating
  evrenine girmez (incremental de auto-replay de koşmaz); ingest yanıt şekli DEĞİŞMEZ.
  Auto-void (duration_s < 300) önceliklidir: remake maç `void` olur, oturum AÇIK kalır
  (maç yeniden oynanabilir).
- **Unlink (yanlış otomatik eşleşme):** maç `roulette` değilse `409`, bilinmeyen maç
  `404`. Başarıda maç `valid` olur, oturum `cancelled` olur ve HER İKİ evren auto-replay
  koşar (maç rating'e girer — sıra-dışı ingest replay'iyle aynı mekanizma).
- **Liste temizleme (Teoman, 2026-08-19):** `POST /roulette/clear`, maça BAĞLANMAMIŞ
  (`match_id IS NULL`, yani `open` + `cancelled`) TÜM oturum satırlarını SİLER ve silinen
  sayıyı döner (`{"deleted": n}`; hiç yoksa 0). `linked` oturumlara DOKUNULMAZ (maç
  detayındaki rulet bölümü ve rozetler onlardan türetilir). Rating'e/replay'e sıfır etki.
  Normal `X-API-Key` yeterlidir (çekiliş de herkese açık — eğlence modu yüzeyi; admin
  anahtarı GEREKMEZ). Kullanım: oynanmayan çekilişlerin birikimini ve açık oturumun
  24 saat penceresinde sonraki custom'a yanlış oto-bağlanma riskini temizler.
- Rozet türetimi §2 "Rozetler", maç yanıtındaki `roulette` alanı §3'tedir. Ters yönde
  manuel bağlama (valid → roulette) YOKTUR (bilinçli minimalizm; gerekirse ayrı karar).

## 5. Rating yönetimi
```
POST /admin/replay                 → HER İKİ evreni yeniden kurar: ana rating_history +
                                     role_rating_history (aktif engine_version için siler,
                                     valid maçları kronolojik sırayla yeniden işler).
                                     `X-Admin-Key` İSTER (fix-2; Kontrol Paneli'nden
                                     tetiklenir). Dönen: {matches_replayed,
                                     role_matches_replayed, engine_version}
GET  /admin/ping                   → 204; `X-Admin-Key` doğrulama ucu (fix-2 — Kontrol
                                     Paneli giriş şifresini bununla sınar; yan etkisiz)
GET  /admin/meta/status            → META/counter verisinin durumu (GÖREV 34; bkz. §8)
POST /admin/meta/refresh           → kaynaktan çek + doğrula + fark + (dry_run değilse) yaz
GET  /admin/meta/history           → son anlık görüntüler
POST /admin/meta/activate/{id}     → eski anlık görüntüye geri dön
                                     (dördü de `X-Admin-Key` ister; rating'e DOKUNMAZ)
GET  /leaderboard                  → score'a göre sıralı oyuncu listesi
                                     (harman olmayan version'da score = ordinal;
                                      role_ratings alanı burada da döner, bkz. §2;
                                      rank_delta alanı — aşağıya bkz.)
```
**Sıra değişimi `rank_delta` (Teoman, 2026-08-19):** `GET /leaderboard` her oyuncuda
`rank_delta` döndürür — **EN SON valid maçtan hemen ÖNCEKİ sıralamaya göre** kaç sıra
değiştiği. Pozitif = YÜKSELDİ (`+2` → iki sıra yukarı), negatif = DÜŞTÜ (`-1`), `0` =
değişmedi, `null` = karşılaştırma yapılamıyor.
- **Referans an:** aktif engine'in `rating_history`'sinde replay sort-key'ine göre EN YENİ
  valid maç; "önceki sıralama", o maç HARİÇ tüm maçlar işlenmiş hâldeki `score` sırasıdır
  (her oyuncu için o maçtan önceki son `score_after`; o maçta oynamamış oyuncunun score'u
  değişmez ama SIRASI değişebilir — bu doğru davranıştır ve gösterilir).
- Sıralama kuralı iki anda da leaderboard'un kendi kuralıyla AYNIdır (`score` azalan; aynı
  deterministik kırılımlar). Rulet maçları rating dışı olduğu için referans an yalnız
  `status='valid'` maçlara bakar.
- `null` hâlleri: hiç valid maç yoksa (referans an yok); oyuncunun önceki anda hiç
  rating satırı yoksa (yani ilk maçıyla listeye yeni girmiştir — "yeni" sayılır, sahte
  bir yükseliş gösterilmez).
- Salt-okur türetilmiştir, DB'ye yazılmaz; `POST /admin/replay` sonrası bit-bit aynı kalır.
- Web UI gösterimi (V1 "İnce Chevron", Teoman seçimi): oyuncu adının SAĞINDA çerçevesiz
  kalın rakam + küçük chevron; yükselişte yeşil (`--ok`) yukarı, düşüşte kırmızı (`--red`)
  aşağı, **rakam da renkli**; değişim yoksa soluk gri tire (yer tutar, satır kaymaz).
  Satır yüksekliği DEĞİŞMEZ, sıralama sayfasının teması korunur.

**Durum değişimi + replay ATOMİKTİR (fix-3):** `void`, `unvoid` ve `roulette/unlink`
uçlarında `matches.status` yazımı ile her iki evrenin replay'i TEK transaction'da yapılır.
Replay hata verirse durum yazımı da geri alınır — aksi hâlde maç `void` görünürken
rating'ler void öncesine dönmüş olur ve leaderboard sessizce yanlış kalırdı (istemci 500
görür, veri tutarlı kalır).

`replay`, engine parametresi/versiyonu değiştiğinde ve `void` işlemlerinden sonra çağrılır. Ingest sırasındaki normal akışta replay DEĞİL, incremental update yapılır (son rating'in üstüne tek maç uygulanır) — replay O(n_maç) olduğundan sadece gerektiğinde koşar.

**Sıra-dışı ingest auto-replay (2026-08-13):** Duplicate olmayan bir maç, rating'e girmiş mevcut en yeni valid maçtan daha ESKİ `played_at` ile gelirse (geriye dönük backfill senaryosu), backend incremental yerine HER İKİ evreni otomatik replay eder — sonuç, tüm maçlar kronolojik gelmiş gibi bire bir aynıdır (determinizm). Tetik koşulu, "incremental == replay" değişmezini koruyacak şekilde replay'in sıralama anahtarıyla hizalıdır. Ingest yanıt şekli DEĞİŞMEZ; elle `POST /admin/replay` yalnız engine değişimi ve olağandışı durumlar için kalır.

## 6. Collector sağlığı (GÖREV 13)
```
POST /health/heartbeat
Body: {"client_id": "Ali-PC", "version": "1.5.0", "outbox_pending": 0}
→ 200 {"ok": true}

GET /health/collectors
→ 200 [{
  "client_id": "Ali-PC", "last_seen": "2026-08-14T20:41:03Z",
  "version": "1.5.0", "outbox_pending": 0,
  "last_ingest_at": "2026-08-13T22:10:00Z", "last_ingest_game_id": "1734999999"
}]
```
Kurallar:
- Heartbeat: `client_id` zorunlu (string ≤64, trim sonrası boş olamaz → `422`);
  `version` ve `outbox_pending` opsiyonel/nullable. `last_seen` SUNUCUDA atanır
  (client saatine güvenilmez). Kayıt upsert'tir (`collector_health`, migration 0004).
- Collector heartbeat'i şu anlarda atar: LCU bağlantısı kurulunca, canlı modda her
  `HEARTBEAT_MINUTES` dakikada bir (varsayılan 5, `0` = kapalı) ve backfill/yetişme
  bitiminde. Heartbeat hatası collector'ı ASLA durdurmaz (logla, devam et).
- `GET /health/collectors`: `last_seen` azalan sıralı. `last_ingest_at` /
  `last_ingest_game_id` = o cihazın `matches.client_id` izinden en son maçı
  (yoksa `null`; void dahil — bu operasyonel izdir, rating süzgeci değil).
- **Yetki [Teoman, 2026-12-04]:** `GET /health/collectors` grup admini rolü ister
  (`require_group_admin`, admin_contract §3: o grubun admini ya da süper yönetici); normal
  üyeye `403`. `POST /health/heartbeat` DEĞİŞMEZ: her üyenin collector'ı (oturum/cihaz
  token'ı ya da geçiş dönemi anahtarıyla) durum bildirmeye devam eder.
- Yanıtlar gösterim içindir, rating'e etkisi yoktur.

## 7. Hata formatı
Tüm hatalar: `{"detail": "insan-okur açıklama"}` + uygun HTTP kodu. Web UI bu `detail`'i kullanıcıya aynen gösterebilir, o yüzden mesajlar Türkçe yazılır.

## 8. Statik servis
Backend, `webui/` dizinindeki dosyaları `/` altından servis eder (FastAPI StaticFiles). API `/api/v1` prefix'inde kaldığı için çakışma yoktur.

**Data Dragon varlıkları (GÖREV 14, build-time vendoring — Teoman kararı):** Eşya/şampiyon
görselleri ve adları Riot Data Dragon'dan DEPLOY imajı kurulurken indirilir; canlı sitede
tarayıcı DIŞARI istek atmaz, repo'ya görsel commit'lenmez. Yerleşim (`webui/assets/ddragon/`):
- `manifest.json` — `{"version": "16.19.1"}` (sabitlenmiş patch; güncelleme = sürümü değiştir + redeploy)
- `items.json` — `{"<item_id>": {"name_tr", "name_en", "desc_tr", "desc_en", "tags": ["Trinket", ...],
  "completed": true|false}}`
  (Data Dragon `item.json` tr_TR + en_US'ten üretilir; `desc_*` düz metin, HTML etiketleri temizlenir).
  `completed` (GÖREV 23): "tamamlanmış eşya" bayrağı — SR'da satın alınabilir, başka eşyaya
  DÖNÜŞMEYEN (`into` yok), bileşenlerden ÜRETİLEN (`from` var) eşyalar; trinket/tüketilebilir/bot
  eşyaları hariç; ayrıca DD'nin mod/kuyruk VARYANTI kayıtları (aynı eşyanın 6 haneli id'li
  ikizi — gerçek maç envanteri hep KANONİK id bildirir) hariç. Kesin sezgisel
  `fetch_ddragon.py`'dedir; kabul ölçütü: klasik efsanevi eşyalar (ör. 3031 Ebedi Kılıç,
  3026 Koruyucu Melek) `true`, bileşen/tüketilebilir/trinket/botlar ve mod varyantları
  `false`. Rulet eşya havuzu = `completed: true` olanlar (istemci süzer).
- `champions.json` — `{"<championName>": {"icon": "champion/<Name>.png"}}` (ad eşleşmesi
  participants.champion string'iyle)
- `item/<id>.png`, `champion/<Name>.png` — ikonlar
- `position/{top,jungle,middle,bottom,utility}.svg` — resmî pozisyon ikonları
  (Data Dragon'da yoktur; CommunityDragon `rcp-fe-lol-static-assets`'ten,
  DDRAGON_VERSION'ın major.minor'una sabitlenir — Teoman kararı: rol
  etiketleri resmî oyun simgeleriyle gösterilir)
İndirme betiği `deploy/fetch_ddragon.py`'dir; Dockerfile imaj kurulumunda koşturur.

**Meta tier + seçim danışmanı verisi (META sayfası ve Eşleşme Optimizasyonu) — GÖREV 34
(Teoman, 2026-10-05): backend sahipli, Kontrol Paneli'nden tek tıkla güncellenir.**
Tarihçe: 2026-08-15/17'de bu veri yalnız repodaki iki statik dosyaydı ve `deploy/fetch_meta.py`
→ fark → `--write` → commit akışıyla elle tazeleniyordu; backend bu veriyi bilmezdi. Canlıda
webui dosyaları imajın içinde olduğu için panelden güncelleme dosyaya yazarak YAPILAMAZ;
veri artık DB'de yaşar (`meta_snapshots`, db_schema migration 0007) ve backend servis eder.

*Belge şemaları (DEĞİŞMEDİ; dosya ve API aynı şekli taşır):*
- **tiers belgesi:** `{patch, updated, source, tiers: {top|jungle|middle|bottom|utility:
  {S|A|B: [{name, win_rate, pick_rate}]}}}` — adlar Data Dragon görünen adlarıdır, oranlar 0-1
  ve 4 ondalık; tier içi sıra kaynağın `rank`'i (eşitlikte ad alfabetik → deterministik).
  Kaynak tier eşlemesi: OP(0)/1 → S, 2 → A, 3 → B; 4-5 (C/D) alınmaz. Web UI eski düz-string
  biçimini (`[ad]`) de okumaya devam eder.
- **counters belgesi:** `{patch, updated, source, counters: {top|…|utility: {"<DD adı>":
  [{champion, games, win_rate_against}]}}}`. `win_rate_against` = listelenen `champion`'ın
  anahtar şampiyona KARŞI winrate'i (0-1; yüksekse iyi counter), kaynaktaki `(play-win)/play`.
  S/A/B şartı aranmaz; `is_rip` ve ad doğrulamasından elenenler girmez.
- Her iki belgede de adlar `webui/assets/ddragon/champions.json`'a karşı doğrulanır;
  eşleşmeyen kayıt belgeye GİRMEZ, uyarı olarak listelenir (yeni şampiyon vendored Data Dragon'da
  yoksa böyle görünür; çözümü `fetch_ddragon.py` sürümü + redeploy'dur, bu akışın işi değildir).

*Kaynak (tek istek, değişmedi):* OP.GG açık şampiyon tier ucu
(`https://lol-api-champion.op.gg/api/{region}/champions/ranked?tier={tier}`, varsayılan
`global` / `platinum_plus`), id→ad eşlemesi için Data Dragon `champion.json` (vendored
`manifest.json` sürümü; yoksa en yeni). Dönüşüm/fark kodunun TEK sahibi backend'dir
(`backend/app/services/meta_source.py`, saf fonksiyonlar); `deploy/fetch_meta.py` o modülü
çağıran ince CLI'dır ve yalnız repo dosyalarını (tohum) yazar.

*Veri kaynağı önceliği (okuma):* etkin `meta_snapshots` satırı varsa o; yoksa repodaki
**tohum** dosyalar `webui/assets/meta/tiers.json` + `counters.json` (commit'lenir, ilk kurulum ve
yedek). İkisi de yoksa 404. Tohum dosyalar statik olarak da servis edilmeye devam eder (mock
geliştirme); web UI artık API'yi kullanır.

```
GET  /meta/tiers                   → tiers belgesi + {origin: "snapshot"|"seed", snapshot_id|null}
GET  /meta/counters                → counters belgesi + aynı iki alan
                                     (yalnız X-API-Key; Cache-Control: no-cache; 404 = veri yok)

GET  /admin/meta/status            → {
                                       active: {origin, snapshot_id|null, patch, updated, source,
                                                created_at|null, trigger|null,
                                                tiers_entries, counters_anchors, counters_rows} | null,
                                       ddragon: {vendored: "16.16.1"|null, latest: "16.19.1"|null},
                                       age_days: int|null,          // active.updated'dan bugüne
                                       state: "up_to_date" | "update_available" | "empty" | "unknown",
                                       running: bool                // şu an bir refresh koşuyor mu
                                     }
                                     Hafif uçtur: OP.GG'ye GİTMEZ; yalnız Data Dragon versions.json
                                     (küçük, 5 sn zaman aşımı; erişilemezse latest=null, state
                                     "unknown"). update_available = Data Dragon latest'in
                                     major.minor'u active.patch'ten farklı VEYA age_days > 14.

POST /admin/meta/refresh           → gövde {dry_run: bool=false, force: bool=false,
                                            region: str="global", tier: str="platinum_plus"}
                                     Tek tık akışı: kaynak + Data Dragon çek → iki belgeye çevir →
                                     ad doğrula → etkin veriyle fark → güvenlik eşiği →
                                     (dry_run değilse ve eşik geçildiyse) yeni anlık görüntü yaz
                                     ve TEK transaction'da etkinleştir. Yanıt:
                                     {
                                       written: bool, dry_run: bool, snapshot_id: int|null,
                                       reason: null | "already_current" | "guard_rejected",
                                       before: {origin, snapshot_id|null, patch, updated,
                                                tiers_entries, counters_anchors, counters_rows} | null,
                                       after:  {patch, updated, source, dd_version,
                                                tiers_entries, counters_anchors, counters_rows},
                                       ddragon: {vendored, latest},
                                       diff: {
                                         tiers:    {lane: {added: [[name, tier]], removed: [[name, tier]],
                                                           moved: [[name, from, to]], counts: {S, A, B}}},
                                         counters: {lane: {added: [name], removed: [name],
                                                           changed: [name], anchors: int}},
                                         summary:  {tiers_added, tiers_removed, tiers_moved,
                                                    counters_added, counters_removed, counters_changed}
                                       },
                                       guard: {ok: bool, loss_ratio: float, empty_lanes: [lane],
                                               reasons: [str]},
                                       warnings: [str], duration_ms: int
                                     }
                                     Kurallar:
                                     - already_current: dry_run=false, force=false, kaynak patch ==
                                       etkin patch VE age_days <= 7 → hiçbir şey yazılmaz
                                       (kaynağa gereksiz yük bindirilmez). dry_run her zaman tam
                                       hesaplar, asla yazmaz.
                                     - Güvenlik eşiği (guard): herhangi bir koridorun S+A+B toplamı
                                       0 ise, herhangi bir koridorda counter anahtarı 0 ise, ya da yeni
                                       tiers_entries < etkin*0.5 veya yeni counters_anchors <
                                       etkin*0.5 ise `ok=false` → yazılmaz, reason guard_rejected.
                                       force=true eşiği aşar (dry_run'da yine yazmaz).
                                       loss_ratio = 1 - min(1, yeni_tiers_entries / etkin_tiers_entries)
                                       (etkin yoksa 0).
                                     - Eşzamanlılık: süreç içi kilit; ikinci istek 409
                                       (detail: "Meta güncellemesi zaten koşuyor.").
                                     - Kaynak hataları 502 (zaman aşımı 30 sn; boş `data`, HTTP
                                       hatası, bozuk JSON, Data Dragon alınamadı — Türkçe detail
                                       neyin düştüğünü söyler). 502'de DB'ye hiçbir şey yazılmaz.
                                     - Ham kaynak yanıtı süreç belleğinde ≤10 dk önbelleğe
                                       alınabilir (aynı region/tier): panelin "Kontrol et" (dry_run)
                                       → "Güncelle" ikilisi kaynağa iki kez gitmez. Anlam değişmez.
                                     - Saklama: yazımdan sonra etkin olmayan en eski satırlar silinir,
                                       en fazla 5 anlık görüntü kalır (etkin olan asla silinmez).
                                     - trigger = "panel". `updated` = sunucu UTC tarihi (YYYY-MM-DD);
                                       `created_at` ISO-8601 UTC.
                                     - Rating/replay/ingest ile HİÇBİR ilişkisi yoktur.

GET  /admin/meta/history           → {active_id: int|null, items: [{id, created_at, trigger, patch,
                                        updated, source, dd_version, is_active,
                                        tiers_entries, counters_anchors, counters_rows,
                                        summary: {…refresh.diff.summary}, warnings_count}]}
                                     id azalan (en yeni önce), en fazla 5.

POST /admin/meta/activate/{id}     → {active_id, patch}; eski anlık görüntü etkin olur (tek
                                     transaction, tek etkin satır DB'de partial UNIQUE index ile
                                     garanti). 404 = id yok. Zaten etkinse 200 (idempotent).
```

*Web UI:* META sayfası ve Eşleşme Optimizasyonu (advisor.js veri yükleyicileri) belgeleri
`GET /meta/tiers` + `GET /meta/counters`'tan alır (`X-API-Key` ile, `api()` yolundan; mock modunda
`mock_api.js` tohum dosyaları okur). Kontrol Paneli'ne dördüncü sekme **"Meta"** gelir (K2
"Karşılaştırma" konsepti, CHANGE_REQUESTS 2026-10-05): üst şerit durum + "Kontrol et" (dry_run) +
"Güncelle"; yüklü | kaynak kartları; koridor başına fark tablosu; anlık görüntü listesi + geri al.
Refresh/activate sonrası istemci meta önbellekleri düşürülür. Analiz (danışman) tamamen istemci
tarafında kalır; `champions.json` tags/info kullanımı değişmez.
