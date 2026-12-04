# Yönetim Contract'ı — roller, maç onayı, engelleme, süper yönetici paneli — v1 (GÖREV 41)

**Durum: ONAYLANDI** — Teoman kararları 2026-12-03 (`CHANGE_REQUESTS.md`). `auth_contract.md`'nin
üstüne biner; GÖREV 41 kapsamındaki konularda `api_contract.md` / `ingest_contract.md` /
`auth_contract.md` ile çelişki olursa BU dosya geçerlidir (o dosyaların başlıklarında işaret var).

## 0. Kapsam ve ilkeler

Kapsam:
1. **Grup admini rolü** — Kontrol Paneli şifresi (`X-Admin-Key`) KALKAR; yetki hesaba bağlanır.
2. **Maç onay katmanı** — gelen maç, bir admin onaylayana kadar "onay bekliyor"dur.
3. **Gönderen kaydı** ve "gönderen maçta olmalı" kuralı.
4. **Engelleme** (iki tür) + grup adminlerinin engelleme başvurusu.
5. **Süper yönetici paneli** — ayrı, zamanla büyüyecek bir sayfa.
6. **API anahtarının grup başına şalteri** (geçiş ve yeni grup kurulumu için).
7. **Collector** hesap-öncelikli; **sitede collector indirme** düğmesi.

Kapsam DIŞI: cihaz token'ının kapsamını daraltma (ayrı karar), yeni grup kurulumunun
anahtarsız hâli, panel grafikleri, mobil uygulama.

İlkeler (worker bunları BOZAMAZ):
- **Mimari kararlar aynen:** ham ingest immutable (`ingest_events` asla UPDATE/DELETE);
  idempotency DB seviyesinde `UNIQUE(source_game_id)`; rating türetilmiş veridir.
- **Onay bekleyen ya da reddedilen maç HİÇBİR şeyi etkilemez — yapı gereği:** maç tablolarına
  (`matches`, `match_participants`, `players`) yazılmaz. Rating, sıralama, istatistik, rozet,
  dengeleme, üyelik, davet uygunluğu ve sistem profili onu göremez; yeni oyuncu açılmaz, ad
  değişmez. Mevcut sorgulara "bekleyeni hariç tut" koşulu EKLENMEZ — gerek yoktur.
- **Tek işleme yolu:** onay, bugünkü ingest işleme yolunu (oyuncu çözümleme, void eşiği, rulet
  eşleşmesi, artımlı/sıra-dışı rating) çalıştırır; ikinci bir "maç yazma" yolu yazılmaz.
- **Grup DB'sine hesap kimliği yazılmaz** (GÖREV 39 ilkesi): gönderen, maçtaki `puuid`'iyle
  kaydedilir; hesap düzeyindeki olaylar `control.db`'deki denetim günlüğündedir.
- **Genişlemeye açık** (Teoman): engel türü, denetim eylemi ve grup ayarı serbest metin/
  anahtar-değer taşır; panel bölümleri birbirinden bağımsız modüllerdir.

## 1. Kavramlar

- **Süper yönetici** = `accounts.is_sysadmin = 1`. TEK kişidir (Teoman); yalnız
  `create-sysadmin` CLI'ıyla atanır, arayüzden verilemez. CLI'da `--group` + `--player-id`
  İSTEĞE BAĞLIDIR (ikisi birlikte ya da hiçbiri): verilmezse hesap oyuncu bağı OLMADAN açılır —
  boş bir sistemde ilk oyuncu ancak bir admin onayıyla doğduğu için ilk kurulum böyle yapılır;
  süper yönetici oyuncusunu sonradan normal davetle bağlar (bağsızken maç gönderemez, §4.1). Her grubun ÖRTÜK adminidir: bütün
  grup admini işlemlerini yapabilir ve otomatik onay kuralında admin sayılır.
- **Grup admini** = `group_admins` satırı olan hesap. Süper yönetici ELLE atar; bir grubun
  birden çok admini olabilir. Atama yapılmamış grupta admin yoktur (maçları yalnız süper
  yönetici onaylayabilir).
- **Gönderim (submission)** = bir maçın bir gruba gönderilmiş ham kaydı + onay durumu:
  `pending` → `approved` | `rejected` (`rejected` → `approved` mümkündür).

## 2. Depolama

### 2.1 `control.db` — migration `0003`
```sql
CREATE TABLE group_admins (
    id          INTEGER PRIMARY KEY,
    group_name  TEXT NOT NULL,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    granted_by  INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (group_name, account_id)
);

CREATE TABLE bans (
    id          INTEGER PRIMARY KEY,
    account_id  INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,              -- v1: 'submit' | 'access' (uygulamada doğrulanır)
    group_name  TEXT,                       -- v1'de hep NULL (= bütün gruplar); ileride grup bazlı
    reason      TEXT NOT NULL,
    created_by  INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    lifted_at   TEXT,                       -- NULL = etkin
    lifted_by   INTEGER REFERENCES accounts(id) ON DELETE SET NULL
);

CREATE TABLE ban_requests (
    id            INTEGER PRIMARY KEY,
    group_name    TEXT NOT NULL,            -- başvuruyu açan adminin grubu
    account_id    INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,  -- hedef
    requested_by  INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    kind          TEXT NOT NULL,            -- önerilen tür: 'submit' | 'access'
    reason        TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'open',   -- 'open' | 'accepted' | 'dismissed'
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    decided_at    TEXT,
    decided_by    INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
    ban_id        INTEGER REFERENCES bans(id) ON DELETE SET NULL
);

CREATE TABLE audit_log (
    id          INTEGER PRIMARY KEY,
    at          TEXT NOT NULL DEFAULT (datetime('now')),
    actor_id    INTEGER REFERENCES accounts(id) ON DELETE SET NULL,  -- NULL: anahtar/sistem
    group_name  TEXT,                       -- NULL: sistem düzeyi
    action      TEXT NOT NULL,              -- "alan.eylem" (§8); serbest metin
    target      TEXT,                       -- eylemin konusu (ör. "submission:12", "account:5")
    detail_json TEXT                        -- isteğe bağlı ek bilgi
);

CREATE TABLE group_settings (               -- anahtar-değer; yeni ayar = yeni anahtar
    group_name  TEXT NOT NULL,
    key         TEXT NOT NULL,
    value       TEXT NOT NULL,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (group_name, key)
);
```

### 2.2 Grup DB'leri — migration `0008`
```sql
CREATE TABLE submissions (
    id              INTEGER PRIMARY KEY,
    ingest_event_id INTEGER NOT NULL UNIQUE REFERENCES ingest_events(id),
    source_game_id  TEXT NOT NULL UNIQUE,
    played_at       TEXT NOT NULL,          -- Geçmiş'te sıralama için
    state           TEXT NOT NULL CHECK (state IN ('pending','approved','rejected')),
    via_key         INTEGER NOT NULL DEFAULT 0,   -- 1: API anahtarıyla geldi (gönderen bilinmiyor)
    auto_approved   INTEGER NOT NULL DEFAULT 0,
    positions_json  TEXT,                   -- adminin onay ÖNCESİ rol düzeltmesi
    preview_json    TEXT NOT NULL,          -- maç-biçimli önizleme (§4.3)
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    decided_at      TEXT,
    match_id        INTEGER REFERENCES matches(id)  -- approved olunca
);

CREATE TABLE submission_senders (
    submission_id  INTEGER NOT NULL REFERENCES submissions(id),
    puuid          TEXT NOT NULL,           -- gönderen hesabın O MAÇTAKİ puuid'i
    client_id      TEXT,
    sent_at        TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (submission_id, puuid)
);
```
GÖREV 41'den ÖNCE işlenmiş maçların `submissions` satırı yoktur; onaylanmış sayılırlar.

## 3. Roller ve yetki

- **`require_group_admin`** = oturum + `X-Group` + üyelik + (o grupta `group_admins` satırı
  YA DA `is_sysadmin`). Aksi 403 ("Bu işlem grup yöneticisine özeldir.").
- Bugün `X-Admin-Key` isteyen BÜTÜN uçlar bu denetime geçer: `GET /admin/ping`,
  `POST /admin/replay`, `/admin/meta/*`, `POST /matches/{id}/void|unvoid`,
  `POST /matches/{id}/roulette/unlink`, `POST /players`, `PATCH /players/{id}`.
- **`PUT /matches/{id}/positions` ve `PUT /matches/{id}/items` de admin rolüne geçer** (bugün
  her üyeye açıktı): oyundan gelen veri elle düzeltilemez; rol gibi basit veriyi yalnız admin
  düzeltir (Teoman).
- **`GET /health/collectors` de admin rolüne geçer** [Teoman, 2026-12-04]: collector listesi
  (cihaz adları, sürümler, son gönderim) yalnız admine görünür; normal üyeye 403.
  `POST /health/heartbeat` her üyeye açık kalır.
- `X-Admin-Key` header'ı yok sayılır; `ADMIN_KEY` / `GROUP_<AD>_ADMIN_KEY` env'leri artık
  OKUNMAZ (tanımlı kalmaları zararsızdır; uygulama onlarsız başlar). "503 yapılandırılmamış"
  yanıtı ve admin anahtarı hız sınırı kalkar.
- `GET /auth/me` → `groups[]` öğelerine `is_admin: bool` eklenir (süper yönetici için hep `true`).
- Bir hesap yalnız ÜYESİ olduğu grubun admini yapılabilir (aksi 422).

## 4. Maç onay katmanı

### 4.1 Gönderim — `POST /ingest/match`
Gövde DEĞİŞMEZ (`ingest_contract.md`). İki kimlik yolu vardır:

**(a) Oturumla** (çerez ya da Bearer + `X-Group` + üyelik):
- Hesabın etkin `submit` ya da `access` engeli varsa 403 ("Bu hesabın maç göndermesi engellendi.").
- **Gönderen maçta olmalı:** hesabın bağlı `puuid`'lerinden en az biri `participants[].puuid`
  içinde bulunmalıdır; yoksa 403 ("Yalnız kendi oynadığın maçı gönderebilirsin."). Süper
  yönetici dahil İSTİSNA YOKTUR (Teoman: hesaplar arası gönderim işleri karıştırır).

**(b) API anahtarıyla** (oturum yok): yalnız o grubun anahtar şalteri açıksa (§5). Gönderen
bilinmez (`via_key = 1`), "maçta olmalı" kuralı uygulanamaz; gönderim HER ZAMAN `pending` kalır.

İşleme:
1. Şema ve kural doğrulaması bugünkü gibidir; geçersiz gövde 422 alır, HİÇBİR şey yazılmaz.
2. `source_game_id` ilk kez görülüyorsa: `ingest_events` (ham gövde, aynen) + `submissions`
   (`pending`) + gönderen satırı TEK transaction'da yazılır. Ardından §4.2 koşulu sağlanıyorsa
   aynı istek içinde onaylanır.
3. Daha önce görülmüşse (duplicate): maç verisine dokunulmaz. Gönderen (varsa)
   `submission_senders`'a eklenir (zaten kayıtlıysa yok sayılır). Gönderim `pending` ise ve
   §4.2 koşulu sağlanıyorsa onaylanır. GÖREV 41 öncesi maçta (`submissions` satırı yok)
   gönderen kaydedilmez.
4. Yanıt — `201` (yeni) / `200` (duplicate):
   ```
   {"match_id": 42 | null, "duplicate": false, "status": "pending" | "approved" | "rejected",
    "submission_id": 7 | null}
   ```
   `match_id` yalnız `approved`'da doludur; `submission_id` GÖREV 41 öncesi maçta `null`'dır.

### 4.2 Otomatik onay (Teoman: "admin yolladıysa onayla")
Gönderen hesap o grubun admini ya da süper yöneticiyse (ve §4.1(a) gereği maçın oyuncusuysa)
gönderim kendiliğinden onaylanır (`auto_approved = 1`). Hem yeni gönderimde hem de BEKLEYEN
bir gönderime adminden gelen duplicate'te uygulanır. `rejected` gönderim otomatik onaylanmaz.

### 4.3 Önizleme
Bekleyen/reddedilen gönderim maç tablolarında olmadığı için gösterimi `preview_json`'dan
yapılır. Önizleme gönderim anında BİR KEZ üretilir, rol düzeltmesinde (§4.4) yenilenir:
- Şekil `GET /matches/{id}` yanıtıyla AYNIDIR; farklar: `id: null`, `status`
  `"pending"`/`"rejected"`, `submission_id` dolu, rating değişimi taşıyan alanlar `null`.
- Katılımcı grubun mevcut oyuncusuysa (`puuid` eşleşmesi) `player_id`/`display_name` onunkidir;
  değilse `player_id: null`, `is_new_player: true`, `display_name` `riot_id`'den türetilir.
- Önizlemedeki HER katılımcı `puuid` alanını taşır (gövdede yoksa `null`): onay öncesi rol
  düzeltmesinde yeni açılacak oyuncunun anahtarı budur (§4.4). (`GET /players` zaten `puuid`
  döndürür; gizli veri değildir.)
- `GET /matches` liste öğesinin şekli de aynı önizlemeden türetilir.
Öneri (bağlayıcı değil): grup DB'sinin bellek içi kopyasında normal işleme yolunu koşup mevcut
yanıt kurucularını çağırmak — ikinci bir "maç çizme" kodu yazılmaz, kopya atılır.

### 4.4 Uçlar (grup uçları — `X-Group`)
```
GET  /matches?include_pending=1       → mevcut liste + BEKLEYEN gönderimler, played_at sırasına
                                         harmanlanmış (öğe: id null, status "pending",
                                         submission_id). Parametre yokken davranış DEĞİŞMEZ.
GET  /submissions/{id}                → önizleme detayı. pending: her üye; rejected: yalnız
                                         admin (diğerlerine 404); approved: {state, match_id}.
                                         `senders` alanı yalnız adminlere dolar.
GET  /admin/submissions?state=pending|rejected        (admin)
       → [{submission_id, state, played_at, created_at, decided_at, via_key, auto_approved,
           senders: [{puuid, display_name, profile_id|null, sent_at}],
           new_players: [{riot_id, display_name}], preview: {…detay…}}]
PUT  /admin/submissions/{id}/positions                (admin) — gövde PUT /matches/{id}/positions
                                         ile AYNI biçim; anahtar katılımcının MEVCUT oyuncu
                                         id'si YA DA puuid'idir (yeni açılacak oyuncunun id'si
                                         olmadığı için puuid ile düzeltilir; eşleşmeyen anahtar
                                         422). Düzeltmeler birikir. Yalnız pending/rejected'ta;
                                         yeni önizlemeyi döner
POST /admin/submissions/{id}/approve                  (admin) → {match_id, status: "approved"}
                                         (pending ya da rejected'tan; approved'da 409)
POST /admin/submissions/{id}/reject                   (admin) → 204 (yalnız pending'den;
                                         approved'da 409 — onaylanmış maç void ile geri alınır)
```

### 4.5 Onay ve ret
- **Onay:** saklanan ham gövde + varsa rol düzeltmesi, bugünkü ingest işleme yoluyla TEK
  transaction'da işlenir (oyuncu çözümleme/oluşturma, isim tazeleme, void eşiği, rulet
  eşleşmesi; sıralıysa artımlı, sıra-dışıysa iki evren replay) ve gönderim
  `approved` + `match_id` + `decided_at` olur. İşleme hata verirse hiçbir şey yazılmaz, gönderim
  olduğu durumda kalır.
- **Ret:** `state = rejected`, `decided_at`. `ingest_events` satırı KALIR. Aynı maç yeniden
  gönderilirse duplicate'tir (`status: "rejected"`), kendiliğinden canlanmaz.
- Onaylanmış maçın geri alınması bugünkü void/unvoid'dir (değişmedi).
- **Ayrıntılar (backend raporu, orkestratör onayı):** denetim sırası önce 422 gövde kuralları,
  sonra 403 (engel, "maçta olmalı"). Hesabın maçta birden çok `puuid`'i varsa hepsi gönderen
  yazılır. `senders` admin olmayana `null` döner. Listeler `played_at` azalan (eşitlikte id
  azalan); aynı `played_at`'te bekleyen gönderim işlenmiş maçtan önce gelir. Otomatik onay
  hata verirse gönderim `pending` kalır ve hata döner. Önizlemede `roulette` `null`'dır (rulet
  eşleşmesi onay anında kurulur); mevcut oyuncunun adı onaydaki tazelemeden ÖNCEKİ adıdır.
- **Bilinen sınır:** replay sıra anahtarı `(played_at, id)`'dir; `played_at`'i BİREBİR aynı iki
  maçta `id`'yi onay sırası belirler. Farklı `played_at`'lerde onay sırası sonucu değiştirmez.

### 4.6 Görünürlük (Teoman)
- `pending`: grubun HER üyesi Geçmiş'te "onay bekliyor" olarak görür (liste + detay).
- `rejected`: üyelerden kaybolur; yalnız Yönetim sekmesindeki "Reddedilenler"de görünür.
- Onaylayabilen/reddedebilen yalnız admindir.

### 4.7 İsim tazeleme (ingest_contract değişikliği)
Duplicate gönderimde isim tazeleme ARTIK YAPILMAZ. Oyuncunun `riot_id`/adı yalnız bir gönderim
ONAYLANIP işlenirken tazelenir.

### 4.8 Hata kodları (makine-okur)
İstemcinin (collector) ayırt etmesi gereken retler, `detail` metninin YANINDA sabit bir `code`
alanı taşır — istemci metne değil koda bakar; metin serbestçe değişebilir:
```
{"detail": "…", "code": "<kod>"}
403 not_participant     — gönderen maçın oyuncusu değil (§4.1)
403 submit_banned       — hesabın maç göndermesi engelli (§6)
403 account_suspended   — giriş: hesap askıya alınmış (§6)
403 not_group_member    — oturum var ama o grubun üyesi değil
403 not_group_admin     — grup admini rolü gerekli (§3)
401 key_closed          — o grupta API anahtarı kapalı (§5)
403 device_scope        — cihaz (collector) oturumu bu uçta geçerli değil (auth_contract §3)
```
Diğer hata yanıtlarının şekli değişmez (`code` alanı yoktur).

## 5. API anahtarı şalteri

`group_settings` → `key_ingest_open` (`"1"`/`"0"`; satır yoksa AÇIK). Süper yönetici çevirir.
- **Açıkken** anahtar şu dört uçta geçerlidir: `POST /ingest/match` (→ hep `pending`,
  `via_key`), `POST /health/heartbeat`, `GET /players`, `GET /matches`.
- `PUT /matches/{id}/positions|items` anahtarla ARTIK ÇALIŞMAZ (§3).
- **Kapalıyken** anahtar o grupta hiçbir uçta geçerli değildir (401).
- Geçiş: mevcut gruplar açık başlar; herkes hesaplı collector'a geçince kapatılır. Yeni grup
  açık başlar (ilk kurulum taraması — Teoman: "şimdilik böyle durabilir, review katmanı var").

## 6. Engelleme

İki tür (Teoman); ikisini de YALNIZ süper yönetici uygular ve kaldırır:
- **`submit` — maç eklemeyi yasaklama:** hesap hiçbir gruba maç gönderemez (§4.1). Geri kalan
  her şey çalışır.
- **`access` — sistemden kaldırma:** hesap sisteme giremez. Giriş, şifre DOĞRU girildikten sonra
  403 ("Bu hesap askıya alındı.") döner; hesabın bütün web ve cihaz oturumları geçersiz sayılır
  (401). Oyuncu satırları, maçlar, sıralamadaki ad ve sistem profili DURUR (Teoman: "sıralamadan
  adını silmez, sisteme erişmesini engeller"). Şifre sıfırlama isteği yine ayırt edilemez 204'tür.
- Süper yönetici engellenemez (422). Aynı türde etkin engel varken yenisi 409.
- v1'de engel GENELDİR (`group_name` NULL).

**Engelleme başvurusu** (grup admini → süper yönetici):
```
POST /admin/ban-requests   (admin) {profile_id, kind: "submit"|"access", reason} → 201 {id}
       -- hedef o grubun kayıtlı üyesi olmalı (422); süper yönetici hedef olamaz (422);
       -- aynı hedef için o grupta açık başvuru varken 409
GET  /admin/ban-requests   (admin) → [{id, target: {profile_id, display_name}, kind, reason,
                                       status, created_at, decided_at}]   -- yalnız o grubunkiler
```
Grup admini hiçbir yanıtta e-posta GÖRMEZ.

## 7. Süper yönetici API'si (`/sys` — yalnız `is_sysadmin`)

`auth_contract §5.2`'deki uçlar aynen kalır; eklenenler:
```
GET    /sys/overview
       → {groups: [{name, label, players, registered, matches: {valid, void, roulette},
                    pending, rejected, last_match_at, key_ingest_open,
                    admins: [{profile_id, display_name}]}],
          totals: {accounts, active_bans, open_ban_requests}}
GET    /sys/accounts
       → [{profile_id, email, is_sysadmin, created_at, last_login_at,
           links: [{puuid, riot_id}],
           groups: [{name, label, player_id, display_name, is_admin}],
           bans: [{id, kind, reason, created_at}],          -- yalnız etkin olanlar
           active_sessions: {web, device}}]
PUT    /sys/groups/{name}/admins/{profile_id}    → 204 (üye değilse 422)
DELETE /sys/groups/{name}/admins/{profile_id}    → 204
PUT    /sys/groups/{name}/settings               {key_ingest_open: bool} → 204
GET    /sys/bans?active=1                        → [{id, profile_id, display_name, email, kind,
                                                    reason, created_at, lifted_at}]
POST   /sys/bans                                 {profile_id, kind, reason} → 201 {id}
DELETE /sys/bans/{id}                            → 204 (engeli kaldırır)
GET    /sys/ban-requests?status=open             → [{id, group, kind, reason, status, created_at,
                                                    decided_at,
                                                    target: {profile_id, display_name, email},
                                                    requested_by: {profile_id, display_name}}]
POST   /sys/ban-requests/{id}/accept             {kind?} → 201 {ban_id}  (verilmezse başvurudaki tür)
POST   /sys/ban-requests/{id}/dismiss            → 204
GET    /sys/audit?group=&action=&limit=&before=  → [{id, at, group, action, target, detail,
                                                    actor: {profile_id, display_name}|null}]
```
Süper yönetici, bir grubun admin uçlarını (`/admin/*`) `X-Group` ile doğrudan kullanır (örtük
admin) — onay için ayrı bir `/sys` ucu YOKTUR.

## 8. Denetim günlüğü

`audit_log`'a hesap düzeyinde kim-ne-yaptı yazılır. v1 eylemleri: `submission.create`,
`submission.auto_approve`, `submission.approve`, `submission.reject`, `submission.positions`,
`match.void`, `match.unvoid`, `match.positions`, `match.items`, `match.roulette_unlink`,
`admin.replay`, `player.create`, `player.rename`, `meta.refresh`, `meta.activate`,
`group.admin_grant`, `group.admin_revoke`, `group.settings`, `ban.create`, `ban.lift`,
`ban_request.create`, `ban_request.accept`, `ban_request.dismiss`, `invite.create`,
`invite.bulk`, `invite.revoke`, `account.reset_link`.
- Günlüğe e-posta, şifre, token YAZILMAZ.
- Günlük yazımı en-iyi-çabadır: hatası asıl isteği BOZMAZ.
- v1'de satırlar silinmez.

## 9. Web UI

### 9.1 Ana uygulama
- **Geçmiş:** `include_pending=1` ile okur; bekleyen maç "Onay bekliyor" etiketiyle görünür,
  detayı `GET /submissions/{id}`'den açılır (rating değişimi gösterilmez).
- **Yönetim sekmesi** (eski Kontrol Paneli): şifre kapısı KALKAR; sekme yalnız o grubun
  adminine (ve süper yöneticiye) görünür. Bütün admin işlemleri BU sayfada toplanır — başka
  hiçbir ekranda admine özel düğme çıkmaz; admin sitenin geri kalanını herkes gibi görür
  (Teoman). Alt sekmeler: **Onay** (bekleyenler: maç görünümü, gönderenler, yeni açılacak
  oyuncular, rol düzeltme, Onayla/Reddet), **Reddedilenler**, Maçlar, Oyuncular, Bakım, Meta,
  **Engelleme başvurusu**.
- **Sağlık sekmesi** [Teoman, 2026-12-04]: yalnız o grubun adminine (ve süper yöneticiye)
  görünür — Yönetim sekmesiyle aynı koşul. Normal üyede sol panelde satır çıkmaz; adresle
  gidilirse varsayılan görünüme düşer. Bu, "admine özel düğme başka ekranda çıkmaz" kuralının
  istisnası değildir: Sağlık bir görünümdür, içinde admin eylemi yoktur. Normal üye "Collector
  indir" kutusuna Hesabım'dan ulaşır.
- **Collector indir:** düğme + sürüm numarası. Adres
  `https://github.com/TeomanAgir/lol-balance/releases/latest/download/LoLBalanceCollector.exe`
  (GitHub sayfası açılmadan doğrudan iner); sürüm tarayıcıdan GitHub API'siyle okunur, okunamazsa
  sürüm yazısı gizlenir. Altında imzasız uygulama uyarısına dair kısa not.
- Süper yöneticiye "Süper yönetici paneli" bağlantısı görünür; **Davetler ekranı panele taşınır**.

### 9.2 Süper yönetici paneli — `/superadmin/`
Ayrı sayfa (framework'süz; kendi html/js/css'i), ana uygulamayla AYNI hesap ve oturum: oturum
varsa doğrudan açılır, yoksa kendi e-posta + şifre giriş formunu gösterir (`/auth/login`); süper
yönetici olmayan hesaba "yetkin yok". Ayrı kayıt/hesap YOKTUR.
v1 bölümleri: **Genel bakış** (`/sys/overview`), **Ortamlar** (admin atama, anahtar şalteri,
bekleyen/reddedilen sayıları → ilgili grubun Yönetim sekmesine geçiş), **Kullanıcılar**
(`/sys/accounts`; engelle / engeli kaldır / sıfırlama bağlantısı), **Engelleme** (başvurular +
etkin engeller), **Davetler**, **Etkinlik** (`/sys/audit`).
Her bölüm bağımsız bir modüldür: yeni bölüm = yeni dosya + tek satırlık kayıt (grafikler ve
yeni izleme ekranları sonradan eklenecek). Metinler i18n'lidir (tr + en).

## 10. Collector (0.5.0)

- **Hesapla giriş birincil ve varsayılan yoldur**; ilk açılış giriş ekranıyla başlar, gruplar
  hesaptan gelir.
- Anahtar yolu yalnız "Yeni grup kurulumu (anahtarla)" gelişmiş seçeneği olarak kalır.
- Gönderim yanıtındaki `status` kullanıcıya gösterilir ("onay bekliyor" / "işlendi" /
  "reddedilmiş").
- `403` (engel ya da "kendi maçın değil") KALICI rettir: kayıt yeniden denenmez, sebebiyle
  birlikte `rejected/` altına taşınır.
- Anahtar modundan kalmış `outbox` kayıtları hesap modunda gönderilir (otomatik yönlendirme
  kurallarıyla).
- `backfill-positions` / `backfill-items` pencereden kaldırılır (uçlar admin rolüne geçti).

## 11. Canlıya alma
1. Merge (GÖREV 40'tan SONRA) → deploy; migration'lar açılışta uygulanır.
2. Süper yönetici panelinden her gruba admin ata (atanana kadar yalnız süper yönetici onaylar).
3. `ADMIN_KEY` secret'ları artık kullanılmaz (silinebilir).
4. Collector `v0.5.0` etiketi → release → sitedeki indirme düğmesi yeni sürümü verir.
5. Herkes hesaplı collector'a geçince panelden iki grubun anahtar şalterini kapat.
