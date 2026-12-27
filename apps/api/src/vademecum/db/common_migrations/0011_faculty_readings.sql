-- 0011 what faculty read, where a note disputes a source, and what a director removed.
-- A reading belongs to one exact text by its hash, so a new version starts
-- unread. The reader's name is a colleague's personal data. Only directors of
-- the same site ever see it.

-- Every random sample stays on record, so nobody can draw again until the
-- result looks good. Its texts are the readings that name it.
CREATE TABLE reading_draws (
    id       TEXT PRIMARY KEY,
    site_id  TEXT NOT NULL REFERENCES sites (id),
    asked    INTEGER NOT NULL CHECK (asked > 0),
    in_use   INTEGER NOT NULL,  -- how many it was drawn from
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
    -- The name can be taken off again. What was found stays.
    CHECK ((verdict IS NULL) = (read_at IS NULL) AND (verdict IS NOT NULL OR reader = ''))
);
CREATE INDEX idx_source_readings_text ON source_readings (site_id, text_hash);

-- The latest reading of a text is the one that counts, so a wrong one is corrected by another.
CREATE VIEW latest_readings AS
SELECT site_id, text_hash, verdict, reader, note, read_at FROM source_readings r
WHERE verdict IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM source_readings later WHERE later.site_id = r.site_id AND later.text_hash = r.text_hash
    AND (later.read_at, later.rowid) > (r.read_at, r.rowid));

-- The section a note is about. Notes from before this have none.
ALTER TABLE source_proposals ADD COLUMN chunk_index INTEGER;

-- From a text that was added back to the source it was added beside.
CREATE INDEX idx_source_proposals_added ON source_proposals (added_document_id);

-- All that stays of a text a director removed for good. The hash is of its words alone, without the title, so that the
-- same text is not added again unnoticed. The id takes it out of a restored copy as well.
CREATE TABLE removed_sources (
    document_id TEXT PRIMARY KEY,
    site_id     TEXT NOT NULL REFERENCES sites (id),
    text_hash   TEXT NOT NULL,
    removed_on  TEXT NOT NULL
);
