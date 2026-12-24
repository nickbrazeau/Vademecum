-- 0026 gap bundles (ADR 0045). A flag is answered by material the resident's
-- assistant builds from program sources: an explanation, flashcards and a
-- podcast script. Everything here belongs to one resident and is removed with
-- the flag. Source text is never copied into this database.

CREATE TABLE learner_profile (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    preferences     TEXT NOT NULL DEFAULT '',
    podcast_minutes INTEGER NOT NULL DEFAULT 5 CHECK (podcast_minutes BETWEEN 2 AND 20),
    updated_at      TEXT NOT NULL
);

CREATE TABLE gap_bundle_turns (
    id            TEXT PRIMARY KEY,
    flag_id       TEXT NOT NULL REFERENCES knowledge_gap_flags (id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('build', 'check')),
    material_hash TEXT NOT NULL,
    handles       TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'used')),
    expires_at    TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE INDEX idx_gap_bundle_turns_flag ON gap_bundle_turns (flag_id, created_at DESC);

CREATE TABLE gap_bundles (
    id              TEXT PRIMARY KEY,
    flag_id         TEXT NOT NULL UNIQUE REFERENCES knowledge_gap_flags (id) ON DELETE CASCADE,
    flag_hash       TEXT NOT NULL,
    handles         TEXT NOT NULL,
    explanation     TEXT NOT NULL,
    flashcards      TEXT NOT NULL,
    podcast_script  TEXT NOT NULL,
    pronunciations  TEXT NOT NULL DEFAULT '[]',
    podcast_minutes INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'unchecked' CHECK (status IN ('unchecked', 'ready', 'held')),
    created_at      TEXT NOT NULL,
    checked_at      TEXT
);
