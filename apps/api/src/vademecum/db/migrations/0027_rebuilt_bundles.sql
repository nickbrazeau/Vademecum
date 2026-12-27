-- 0027 rebuilt bundles (ADR 0045). A bundle that passed its second check stays
-- until a newer one has passed, too. So a gap may have two bundles: one that is
-- ready and one that is not yet. The old rule of one per gap is part of the
-- table, so the table is made again and every bundle is copied as it is.

CREATE TABLE gap_bundles_new (
    id              TEXT PRIMARY KEY,
    flag_id         TEXT NOT NULL REFERENCES knowledge_gap_flags (id) ON DELETE CASCADE,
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

INSERT INTO gap_bundles_new SELECT * FROM gap_bundles;
DROP TABLE gap_bundles;
ALTER TABLE gap_bundles_new RENAME TO gap_bundles;

CREATE UNIQUE INDEX idx_gap_bundles_flag ON gap_bundles (flag_id, status = 'ready');
