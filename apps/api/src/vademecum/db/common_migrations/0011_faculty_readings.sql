-- 0011 what faculty read, and where a note disputes a source.
-- A reading belongs to one exact text by its hash, so a new version starts
-- unread. The reader's name is a colleague's personal data. Only directors of
-- the same site ever see it.

-- Every random sample stays on record, so nobody can draw again until the
-- result looks good. Its texts are the readings that name it.
CREATE TABLE reading_draws (
    id       TEXT PRIMARY KEY,
    site_id  TEXT NOT NULL REFERENCES sites (id),
    asked    INTEGER NOT NULL CHECK (asked > 0),
    drawn_at TEXT NOT NULL
);

-- Without a verdict a drawn text still waits for its reader.
CREATE TABLE source_readings (
    id          TEXT PRIMARY KEY,
    site_id     TEXT NOT NULL REFERENCES sites (id),
    document_id TEXT NOT NULL REFERENCES knowledge_documents (id),
    text_hash   TEXT NOT NULL,
    draw_id     TEXT REFERENCES reading_draws (id),
    verdict     TEXT CHECK (verdict IN ('sound', 'small_fault', 'serious_fault')),
    reader      TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    read_at     TEXT,
    UNIQUE (draw_id, document_id),
    CHECK (verdict IS NOT NULL OR draw_id IS NOT NULL),
    CHECK ((verdict IS NULL) = (read_at IS NULL) AND (verdict IS NULL) = (reader = ''))
);
CREATE INDEX idx_source_readings_text ON source_readings (site_id, text_hash);

-- The section a note is about. Notes from before this have none.
ALTER TABLE source_proposals ADD COLUMN chunk_index INTEGER;
