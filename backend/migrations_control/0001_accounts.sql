-- GÖREV 39 — control.db: hesap, bağ, davet, oturum, şifre sıfırlama, vitrin.
-- Şema auth_contract.md §2'nin BİREBİR aynısıdır. Bu dosya grup DB'lerine
-- UYGULANMAZ (dizini ayrı: backend/migrations_control/); grup DB'leri bu
-- tablolara referans vermez, bağ players.puuid değeriyle okuma anında kurulur.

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
