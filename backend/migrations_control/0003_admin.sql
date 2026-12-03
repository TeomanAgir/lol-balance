-- GÖREV 41 (admin_contract §2.1): grup admini rolü, engelleme, engelleme
-- başvuruları, denetim günlüğü ve grup ayarları. Hepsi control.db'dedir; grup
-- DB'leri hesaplara referans vermez. Engel türü, denetim eylemi ve ayar
-- anahtarı serbest metindir (genişlemeye açık); geçerli değerler uygulamada
-- doğrulanır.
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
-- Oturum geçerliliği (accounts.LIVE_SESSION_SQL) her istekte etkin `access`
-- engelini sorar.
CREATE INDEX bans_account_active ON bans (account_id, kind) WHERE lifted_at IS NULL;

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
