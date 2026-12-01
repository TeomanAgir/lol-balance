# DB Schema Contract — v1

DB: SQLite (WAL mode). Migration aracı: yalın SQL migration dosyaları (`backend/migrations/000X_*.sql`), uygulama başlangıcında sırayla uygulanır ve `schema_migrations` tablosuna işlenir.

**Çoklu grup (GÖREV 35):** Her grup AYNI şemayı taşıyan AYRI bir SQLite dosyasıdır (ana grup
`DB_PATH`, ek gruplar aynı dizinde `group_<ad>.db`; bkz. api_contract "Çoklu grup"). Şemada
grup/tenant kolonu YOKTUR ve eklenmez — izolasyon dosya seviyesindedir; bu yüzden aşağıdaki
tüm UNIQUE kısıtları ve değişmezler grup başına geçerlidir. `meta_snapshots` her dosyada
tablo olarak bulunur ama yalnız ANA grubun dosyasındaki kullanılır (meta ortaktır).

**Hesaplar (GÖREV 39):** hesap, oturum, davet ve hesap ↔ `puuid` bağları grup dosyalarında
DEĞİL, aynı dizindeki ayrı `control.db` dosyasında yaşar (şema: `auth_contract.md` §2, migration
dizini `backend/migrations_control/`). Grup şemasına hesap kolonu/tablosu EKLENMEZ; grup
dosyaları `control.db`'ye referans vermez — bağ yalnız `players.puuid` değeri üzerinden,
okuma anında kurulur.

## Tasarım ilkeleri (neden böyle)

1. **Ham veri immutable, rating türetilmiş veridir.** LCU'dan gelen payload olduğu gibi `ingest_events`'e yazılır ve asla değiştirilmez. Rating tabloları her an silinip `ingest_events` + `matches` üzerinden **replay** edilerek yeniden üretilebilir. Bu, rating algoritması değiştiğinde geçmişi yeniden hesaplamayı mümkün kılar.
2. **Idempotency anahtarı `source_game_id`.** LCU'nun gameId'si maç başına benziqsizdir; UNIQUE constraint çift kaydı DB seviyesinde engeller.
3. **`engine_version` her rating satırında bulunur.** Farklı algoritma/parametre setleriyle üretilen rating'ler yan yana yaşayabilir; aktif versiyon config'te tutulur.
4. **Rol verisi Faz 1'den itibaren toplanır** (Faz 2 pair-synergy için migration gerektirmemek adına). GÖREV 0 ile birlikte rol verisi AYRI rol rating evrenini besler (ana rating hâlâ position kullanmaz).
5. **`match_participants.position` küratörlü alandır (GÖREV 0).** Ham LCU gerçeği değil, "en iyi bilgi"dir: collector'ın kısıt-çözümlü tahmini + web UI'dan manuel düzeltme (`PUT /matches/{id}/positions`). `ingest_events.payload_json` yine immutable'dır; rol evreni replay'i her zaman `match_participants.position`'ın güncel değerinden okur, bu yüzden düzeltmeler replay'de kaybolmaz.

## DDL

```sql
CREATE TABLE players (
    id            INTEGER PRIMARY KEY,
    puuid         TEXT UNIQUE,            -- LCU'dan; manuel oluşturulan oyuncuda ilk maçına
                                          -- kadar NULL olabilir, ingest'te riot_id ile bağlanır
    riot_id       TEXT,                   -- "GameName#TAG"
    display_name  TEXT NOT NULL,          -- grupta kullanılan isim
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Ham, immutable ingest kaydı. Asla UPDATE/DELETE edilmez.
CREATE TABLE ingest_events (
    id              INTEGER PRIMARY KEY,
    source          TEXT NOT NULL,              -- 'lcu_eog' | 'manual'
    source_game_id  TEXT NOT NULL UNIQUE,       -- LCU gameId; manuelde 'manual:<uuid>'
    payload_json    TEXT NOT NULL,              -- ingest_contract.md'deki gövdenin aynısı
    received_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE matches (
    id              INTEGER PRIMARY KEY,
    ingest_event_id INTEGER NOT NULL UNIQUE REFERENCES ingest_events(id),
    source_game_id  TEXT NOT NULL UNIQUE,
    played_at       TEXT NOT NULL,              -- maç bitiş zamanı (UTC ISO8601)
    duration_s      INTEGER,
    winner_team     INTEGER NOT NULL CHECK (winner_team IN (100, 200)),
    status          TEXT NOT NULL DEFAULT 'valid'
                    CHECK (status IN ('valid','void','roulette')),
                    -- void: remake/erken ff → rating'e girmez
                    -- roulette (migration 0006): rulet eğlence maçı → rating + valid
                    -- süzgeçli tüm istatistiklerin dışında, geçmişte görünür
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE match_participants (
    id          INTEGER PRIMARY KEY,
    match_id    INTEGER NOT NULL REFERENCES matches(id),
    player_id   INTEGER NOT NULL REFERENCES players(id),
    team        INTEGER NOT NULL CHECK (team IN (100, 200)),
    position    TEXT CHECK (position IN ('TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY')),
    champion    TEXT,
    -- İstatistikler: gösterim + openskill-pl-perf-v1'de performans çarpanı girdisi
    -- (bkz. rating_contract.md; Teoman kararı 2026-08-11, CHANGE_REQUESTS):
    kills INTEGER, deaths INTEGER, assists INTEGER,
    gold INTEGER, cs INTEGER, damage_to_champs INTEGER, vision_score INTEGER,
    UNIQUE (match_id, player_id)
);

CREATE TABLE rating_history (
    id             INTEGER PRIMARY KEY,
    player_id      INTEGER NOT NULL REFERENCES players(id),
    match_id       INTEGER NOT NULL REFERENCES matches(id),
    engine_version TEXT NOT NULL,               -- ör. 'openskill-pl-v1'
    mu_before  REAL NOT NULL, sigma_before REAL NOT NULL,
    mu_after   REAL NOT NULL, sigma_after  REAL NOT NULL,
    perf_score REAL,                            -- maç performans skoru (migration 0002;
                                                -- harman engine kullanır, eski satırlarda NULL)
    UNIQUE (player_id, match_id, engine_version)
);

-- Güncel rating = ilgili engine_version için oyuncunun son rating_history satırı.
-- Ayrı bir "current_ratings" tablosu YOK; view ile çözülür:
CREATE VIEW current_ratings AS
SELECT rh.player_id, rh.engine_version, rh.mu_after AS mu, rh.sigma_after AS sigma
FROM rating_history rh
JOIN matches m ON m.id = rh.match_id
WHERE m.status = 'valid'
GROUP BY rh.player_id, rh.engine_version
HAVING m.played_at = MAX(m.played_at);

-- ── GÖREV 0 (migration 0003) ───────────────────────────────────────────────
-- Rol rating evreni: ana rating_history'nin (player, role) bazlı simetriği.
-- Oyuncu maç başına TEK rol oynar → UNIQUE role içermez (rol, satırın verisidir).
CREATE TABLE role_rating_history (
    id             INTEGER PRIMARY KEY,
    player_id      INTEGER NOT NULL REFERENCES players(id),
    match_id       INTEGER NOT NULL REFERENCES matches(id),
    role           TEXT NOT NULL
                   CHECK (role IN ('TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY')),
    engine_version TEXT NOT NULL,
    mu_before  REAL NOT NULL, sigma_before REAL NOT NULL,
    mu_after   REAL NOT NULL, sigma_after  REAL NOT NULL,
    perf_score REAL,
    UNIQUE (player_id, match_id, engine_version)
);

CREATE VIEW current_role_ratings AS
SELECT rrh.player_id, rrh.role, rrh.engine_version,
       rrh.mu_after AS mu, rrh.sigma_after AS sigma
FROM role_rating_history rrh
JOIN matches m ON m.id = rrh.match_id
WHERE m.status = 'valid'
GROUP BY rrh.player_id, rrh.role, rrh.engine_version
HAVING m.played_at = MAX(m.played_at);
```

-- ── GÖREV 13 (migration 0004) ──────────────────────────────────────────────
-- Collector sağlık takibi. Heartbeat upsert'tir; ingest'ten bağımsız yaşar.
```sql
CREATE TABLE collector_health (
    client_id      TEXT PRIMARY KEY,           -- cihaz kimliği (sihirbaz/CLIENT_ID)
    last_seen      TEXT NOT NULL,              -- SUNUCU saati, UTC Z (client saatine güvenilmez)
    version        TEXT,                       -- collector sürümü (nullable)
    outbox_pending INTEGER                     -- son heartbeat'teki bekleyen outbox sayısı (nullable)
);

-- matches'a kaynak cihaz izi (nullable; eski kayıtlar ve eski exe'ler NULL kalır):
ALTER TABLE matches ADD COLUMN client_id TEXT;
```

-- ── GÖREV 14 (migration 0005) ──────────────────────────────────────────────
-- Maç sonu envanteri. JSON int dizisi (ham sıra korunur), NULL = bilinmiyor.
-- Rating'e GİRMEZ; gösterim/istatistik verisidir.
```sql
ALTER TABLE match_participants ADD COLUMN items_json TEXT;  -- ör. '[6697,6676,3036]'
```

-- ── GÖREV 23 (migration 0006) ──────────────────────────────────────────────
-- Rulet eğlence modu (bkz. api_contract "Rulet"). Oturum + oyuncu başına atama.
-- matches.status CHECK'i ('valid','void','roulette') olarak GENİŞLETİLİR — SQLite'ta
-- CHECK değişikliği tablo yeniden kurma (rebuild + veri taşıma) gerektirir;
-- ingest_events'e dokunulmaz (immutable ilkesi korunur).
```sql
CREATE TABLE roulette_sessions (
    id         INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    status     TEXT NOT NULL DEFAULT 'open'
               CHECK (status IN ('open','linked','cancelled')),
    match_id   INTEGER UNIQUE REFERENCES matches(id)  -- yalnız linked'te dolu
);

CREATE TABLE roulette_assignments (
    id            INTEGER PRIMARY KEY,
    session_id    INTEGER NOT NULL REFERENCES roulette_sessions(id),
    player_id     INTEGER NOT NULL REFERENCES players(id),
    team          INTEGER NOT NULL CHECK (team IN (100, 200)),
    position      TEXT NOT NULL
                  CHECK (position IN ('TOP','JUNGLE','MIDDLE','BOTTOM','UTILITY')),
    champion      TEXT NOT NULL,
    item_ids_json TEXT NOT NULL,                      -- ör. '[3031,3026]' — tam 2 eleman
    UNIQUE (session_id, player_id)
);
```

-- ── GÖREV 34 (migration 0007) ──────────────────────────────────────────────
-- META tier + counter verisi (bkz. api_contract §8 "Meta verisi"). Her başarılı
-- güncelleme bir anlık görüntü satırıdır; tek etkin satır partial UNIQUE index ile
-- DB seviyesinde garanti edilir. Rating/ingest tablolarıyla İLİŞKİSİ YOKTUR;
-- replay'e girmez, yedek/geri alma için en fazla 5 satır tutulur (etkin olan silinmez).
```sql
CREATE TABLE meta_snapshots (
    id            INTEGER PRIMARY KEY,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    trigger       TEXT NOT NULL CHECK (trigger IN ('panel','cli')),
    source        TEXT NOT NULL,            -- ör. 'op.gg (global, platinum_plus)'
    source_patch  TEXT NOT NULL,            -- ör. '16.19' (belgelerin patch alanıyla aynı)
    dd_version    TEXT NOT NULL,            -- id→ad eşlemesinde kullanılan Data Dragon sürümü
    tiers_json    TEXT NOT NULL,            -- tiers belgesinin TAMAMI (api_contract §8 şeması)
    counters_json TEXT NOT NULL,            -- counters belgesinin TAMAMI
    warnings_json TEXT NOT NULL DEFAULT '[]',
    summary_json  TEXT NOT NULL DEFAULT '{}',  -- refresh.diff.summary + sayımlar
    is_active     INTEGER NOT NULL DEFAULT 0 CHECK (is_active IN (0,1))
);
CREATE UNIQUE INDEX meta_snapshots_single_active
    ON meta_snapshots(is_active) WHERE is_active = 1;
```

## Kenar durumlar
- **Remake / erken bitiş:** backend, `duration_s < 300` olan maçları otomatik `void` işaretler; `void` maçlar veri olarak saklanır ama rating replay'ine girmez.
- **Yeni oyuncu:** Misafir/üye ayrımı YOKTUR. Payload'daki puuid `players`'ta yoksa backend önce riot_id ile (case-insensitive) puuid'i NULL olan bir kayıt arar — bulursa puuid'i o kayda bağlar (manuel eklenen oyuncunun ilk maçı senaryosu). Bulamazsa yeni oyuncu oluşturur (display_name = riot_id'nin GameName kısmı). Aynı kişi için asla iki player satırı oluşmaz. Oyuncu havuzu ~13-14 kişi; maç günü hazır bulunanlar web UI'daki roster listesinden seçilir.
- **Aynı maçın tekrar gönderimi:** `source_game_id` UNIQUE ihlali → backend 200 + `duplicate: true` döner (bkz. api_contract).
- **Rol evrenine giriş (GÖREV 0):** valid bir maç rol evrenine yalnızca 10 katılımcının 10'unda da position dolu VE her takımda 5 farklı rol tam 1'er kez varsa girer (rating_contract "Rol Rating Evreni" §3). Uygun olmayan maç `role_rating_history`'de hiç satır üretmez.
- **Rulet maçı (GÖREV 23):** `status='roulette'` maç, `status='valid'` süzgeci kullanan
  HER sorgunun (rating replay/incremental, current_ratings view'ları, profil/rozet/enler/
  nemesis istatistikleri) dışında otomatik kalır. Rulet rozetleri `roulette_sessions`
  (status='linked') + maç verisinden türetilir. Unlink: maç `valid`'e döner, oturum
  `cancelled`, iki evren auto-replay. Aynı anda en fazla 1 `open` oturum (yeni POST
  öncekileri iptal eder). Auto-void kuralı ruletten önceliklidir (remake → void, oturum
  açık kalır).
- **Faz 2 için rezerv:** pair-synergy terimleri ayrı tabloda tutulacak (`pair_terms(player_a, player_b, engine_version, weight, ...)`); şimdi OLUŞTURULMAZ, sadece isim rezerve edilmiştir.
