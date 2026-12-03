-- GÖREV 41 (admin_contract §2.2): maç onay katmanı — gönderim kaydı ve
-- gönderenler. Bekleyen/reddedilen maç maç tablolarına (matches,
-- match_participants, players) YAZILMAZ; ham gövde ingest_events'te (immutable)
-- durur, onay durumu burada. Grup DB'sine hesap kimliği yazılmaz: gönderen,
-- maçtaki puuid'iyle kaydedilir. GÖREV 41'den ÖNCE işlenmiş maçların satırı
-- yoktur; onaylanmış sayılırlar.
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
