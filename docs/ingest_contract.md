# Ingest Contract — LCU Collector → Backend — v1

> **GÖREV 41 (Teoman, 2026-12-03) — `admin_contract.md` §4 bu dosyanın üstüne biner.** Gövde DEĞİŞMEDİ. Değişenler: (1) gönderim doğrudan işlenmez, ONAYA düşer (admin gönderdiyse kendiliğinden onaylanır); (2) oturumla gönderen hesap maçın on oyuncusundan biri olmak ZORUNDADIR (aksi 403); (3) yanıt `{"match_id": int|null, "duplicate": bool, "status": "pending"|"approved"|"rejected", "submission_id": int|null}` — `match_id` yalnız onaylanınca dolar; (4) **"İsim tazeleme" duplicate gönderimde ARTIK UYGULANMAZ** — ad yalnız bir gönderim onaylanıp işlenirken tazelenir; (5) "Sıra-dışı geliş" kuralı onay anında uygulanır.

Collector, LCU'nun end-of-game verisini **normalize ederek** aşağıdaki forma çevirir ve backend'e gönderir. Backend LCU'nun ham EOG formatını BİLMEZ; tek bildiği bu contract'tır. (Neden: LCU şeması patch'lerde değişebilir; kırılganlık collector'da izole kalır.)

## Endpoint
```
POST {BACKEND_URL}/api/v1/ingest/match
Header: X-API-Key: <shared secret, .env'den>
Content-Type: application/json
```

## Request body
```json
{
  "source": "lcu_eog",
  "source_game_id": "6874231955",
  "played_at": "2026-08-11T20:41:03Z",
  "duration_s": 1874,
  "winner_team": 100,
  "participants": [
    {
      "puuid": "abc-123-...",
      "riot_id": "Teoman#TR1",
      "team": 100,
      "position": "MIDDLE",
      "champion": "Ahri",
      "stats": {
        "kills": 7, "deaths": 2, "assists": 9,
        "gold": 13250, "cs": 201,
        "damage_to_champs": 24810, "vision_score": 21
      }
    }
  ]
}
```

## Kurallar
- `participants` tam 10 eleman içermelidir; 5 tanesi `team=100`, 5 tanesi `team=200`. Aksi halde backend `422` döner.
- `position` LCU'dan güvenilir alınamazsa `null` gönderilebilir (custom'larda position bazen boş gelir). `stats` alanları da nullable.
- **Rol önceliği (üç katman, 2026-08-13 revizyonu):** (a) oyuncunun AÇIK seçimi — `selectedPosition` / `position`, boş-olmayan — her şeyi kazanır; (b) açık alan boşsa Riot'un kendi tespiti **`detectedTeamPosition`** (boş-olmayan) kullanılır — bazı patch'lerde custom draft EOG'unda `selectedPosition` tüm oyuncular için boş string gelirken `detectedTeamPosition` 10/10 dolu gelir (kanıt: gameId 1734940206; Smite taşıyıcılarıyla ve takım başına tam rol setiyle tutarlı); (c) ikisi de yoksa KISIT-ÇÖZÜMLÜ tahmin zinciri. Aynı öncelik `backfill-positions` yolunda da geçerlidir.
- **Kısıt-çözümlü zincir (GÖREV 0):** Takım başına deterministik: (1) Smite taşıyan tam 1 kişi → JUNGLE; (2) Riot lane/role etiketleriyle UTILITY → BOTTOM → MIDDLE; (3) kalanlar içinde `lane=TOP` etiketli tam 1 kişi → TOP; (4) atanmamış tam 1 kişi ve boş tam 1 rol kaldıysa eleme ile eşle. Herhangi bir adım belirsizse (0 veya 2+ aday) ilgili slotlar null bırakılır — tahmin ZORLANMAZ. Backend değeri olduğu gibi kaydeder; düzeltme `PUT /matches/{id}/positions` iledir (api_contract §3). (Zincir revizyonu: CHANGE_REQUESTS lcu-collector 2026-08-11; detectedTeamPosition katmanı: 2026-08-13.)
- Tüm zamanlar UTC ISO8601.
- **`items` (GÖREV 14, opsiyonel):** Her katılımcıya `"items": [6697, 6676, 3036, 3031, 1055, 2523, 3340]`
  eklenebilir — maç SONU envanteri, 0-7 eleman, ham SIRA korunur (son eleman genelde
  trinket). Kaynak: canlı EOG'de oyuncunun `items` dizisi; MH kayıtlarında `item0..item6`.
  HER İKİ kaynakta da `0` değeri "boş slot" demektir ve ATILIR (gerçek EOG dizisi de
  boş slotu 0 taşır); int'e çevrilemeyen/negatif değerler de atılır, kalanların sırası korunur. Alan yoksa/null ise backend `NULL`
  saklar (eski exe'ler göndermez — geriye uyumlu). Manuel girişte alan yoktur.
- **`client_id` (GÖREV 13, opsiyonel):** Gövdeye üst seviyede `"client_id": "Ali-PC"`
  eklenebilir (string, ≤64, boş-olmayan; trim'lenir). Gönderen collector'ın cihaz
  kimliğidir (kaynak: `.env` `CLIENT_ID`, sihirbaz sorar; yoksa hostname). Backend
  bunu maç kaydına iliştirir (`matches.client_id`, db_schema migration 0004) —
  ham `ingest_events` yine olduğu gibi saklanır, alan yoksa `null`. ESKİ exe'ler
  alanı göndermeden çalışmaya devam eder (geriye uyumlu).
- Collector, gönderim başarısız olursa (network/5xx) payload'ı lokal `outbox/` klasörüne JSON olarak yazar ve bir sonraki çalışmada yeniden dener (at-least-once delivery). Idempotency backend tarafında `source_game_id` ile sağlanır, bu yüzden çift gönderim güvenlidir.
- **Oto-yetişme (2026-08-13):** Canlı mod, LCU'ya her bağlandığında canlı döngüye geçmeden ÖNCE match history'yi geriye doğru sınırlı tarar (varsayılan son 14 gün; `CATCHUP_DAYS` env ile ayarlanır, `0` = kapalı) ve collector kapalıyken oynanmış custom maçları gönderir. Bu, `--backfill` modunun sınırlı halidir; aynı roster filtresi ve kronolojik (eskiden-yeniye) gönderim kuralları geçerlidir. Yetişme taraması hata verirse canlı mod ENGELLENMEZ (logla, devam et). Çift gönderim idempotency sayesinde zararsızdır.
- **Sıra-dışı geliş (2026-08-13):** Backend, duplicate olmayan bir maç mevcut en yeni valid maçtan daha eski `played_at` ile gelirse incremental update yerine HER İKİ rating evrenini otomatik replay eder (bkz. api_contract §5). Yanıt şekli değişmez; collector'ın bilmesi gereken bir şey yoktur.
- **İsim tazeleme (2026-08-19, fix-2):** Oyuncu `puuid` ile eşleştiğinde gelen `riot_id`
  kayıttakinden farklıysa (case-sensitive karşılaştırma) `players.riot_id` GÜNCELLENİR —
  oyun içi yeniden adlandırmalar sisteme yansır. `display_name` yalnız ÖZELLEŞTİRİLMEMİŞSE
  güncellenir: mevcut `display_name`, ESKİ `riot_id`'nin `#` öncesi kısmına (türetilmiş ada)
  eşitse yeni türetilmiş ada çekilir; farklıysa (elle `PATCH /players/{id}` ile verilmiş
  özel ad) DOKUNULMAZ. Tazeleme DUPLICATE maçta da uygulanır (yanıt `duplicate: true`
  kalır; `ingest_events`'e yeni satır eklenmez, maç verisi değişmez — yalnız `players`
  satırı tazelenir; böylece `backfill` yeniden gönderimi adları onarır). `riot_id`'si
  boş/NULL gelen participant'ta tazeleme atlanır; rating'e sıfır etki (isimler rating dışı).

## Response
- `201 {"match_id": 42, "duplicate": false}` — yeni kayıt
- `200 {"match_id": 42, "duplicate": true}` — daha önce alınmış, işlem yok
- `401` — API key hatalı; `422` — şema ihlali (gövdede `detail` alanıyla)

## Manuel giriş
Aynı endpoint `source: "manual"` ve `source_game_id: "manual:<uuid4>"` ile de kullanılır (web UI'daki manuel maç girişi formu bunu çağırır). Manuel girişte `stats` ve `champion` alanları atlanabilir, `puuid` yerine `player_id` gönderilebilir:
```json
{ "player_id": 3, "team": 100, "position": "BOTTOM" }
```
Backend her participant'ta `puuid` VEYA `player_id`'den en az birini zorunlu tutar.

## Çoklu grup — collector tarafı (GÖREV 36, Teoman 2026-11-10)

Backend'de grup = API anahtarı (api_contract "Çoklu grup"). Collector birden fazla grubun
anahtarını yerelde saklayabilir; payload şeması ve uçlar DEĞİŞMEZ, yalnız "hangi anahtarla
gönderileceği" seçilir.

- **Grup profilleri:** her profil = kullanıcının verdiği etiket (varsayılan "Grup 1", "Grup 2"…)
  + API anahtarı. `BACKEND_URL` ortaktır. Mevcut tek anahtarlı `.env` DEĞİŞTİRİLMEDEN çalışmaya
  devam eder (o anahtar ilk profildir). Profiller pencereden eklenir/yeniden adlandırılır/silinir
  ve yerelde kalıcıdır; anahtar değeri log'a ve ekrana maskesiz YAZILMAZ. Pencerede bir
  "seçili grup" seçicisi vardır (seçim kalıcıdır).
- **Otomatik yönlendirme** (canlı EOG, MH fallback, oto-yetişme, normal tarama): bir maç, roster
  filtresini (`MIN_KNOWN`) geçtiği gruba gönderilir; filtre HER grubun kendi roster'ına
  (`GET /players`, o grubun anahtarıyla) karşı ayrı değerlendirilir. Tam bir grup geçerse oraya;
  birden fazlası geçerse seçili grup geçenler arasındaysa ona, değilse en çok tanınan oyuncusu
  olana (eşitlikte profil sırası); hiçbiri geçmezse maç bugünkü gibi atlanır. Bir maç aynı
  değerlendirmede en fazla BİR gruba gider. `seed_roster.json` yalnız İLK profil için sayılır.
  **Tek profilde hiçbir şey değişmez:** canlı EOG bugünkü gibi FİLTRESİZ gönderilir (roster
  filtresi yalnız tarama/yetişmededir). Canlı EOG'de roster filtresi YALNIZ birden fazla profil
  varken uygulanır; o durumda hiçbir grubun tanımadığı maç gönderilmez (ham kaydı arşivde kalır,
  sonraki yetişme/tarama yeniden değerlendirir; yeni grup için yol "İlk kurulum taraması"dır).
  Roster çekilemezse son başarılı roster kullanılır.
- **Profil kısıtları:** ilk profil (`.env` anahtarı) yeniden adlandırılabilir ama silinemez
  (anahtarı Ayarlar/`--setup` ile değişir); aynı API anahtarıyla ikinci profil reddedilir; iş
  koşarken (canlı mod dahil) seçici ve yönetim düğmeleri kilitlidir.
- **Outbox:** bekleyen her kayıt hedef grubunu taşır ve yalnız o gruba yeniden denenir. Hedefi
  olmayan eski kayıtlar ilk profile aittir. Hedef profili silinmiş kayıt gönderilmez, silinmez,
  uyarı verilir.
- **Heartbeat** her profile ayrı gönderilir (her grubun sağlık paneli cihazı görsün).
  `backfill-positions` / `backfill-items` seçili gruba karşı çalışır.
- **İlk kurulum taraması** (yeni/boş grup için; roster filtresi KAPALI): son özel SR maçlarını
  (remake hariç) geriye doğru tarar ve HİÇBİR ŞEY GÖNDERMEDEN tarih + süre + oyuncu adlarıyla
  listeler; kullanıcı gönderilecek maçları işaretler ve onaylar; işaretlenenler KRONOLOJİK sırayla
  SEÇİLİ gruba gönderilir (oyuncular backend'de auto-create olur). Otomatik akışların hiçbiri
  roster filtresini kapatmaz — filtresiz gönderim yalnız bu açık, onaylı akıştadır.
