-- 0023 Socratic topics ready in advance (feedback of 13 October). The Mac writes several
-- openings at once -- a case, or a guideline review, with its first question -- from the
-- top of the learner's priorities, so a session chosen from the list starts without waiting
-- for a model. The Mac's, like the pages; a session records the opening it began from and
-- whether it is a case or a guideline review. Additive.

CREATE TABLE socratic_openings (
    id            TEXT PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('case', 'guideline')),
    entry_id      TEXT,
    focus_flag_id TEXT,
    focus         TEXT NOT NULL DEFAULT '',
    topic         TEXT NOT NULL DEFAULT '',
    title         TEXT NOT NULL DEFAULT '',
    opening       TEXT NOT NULL,
    reason        TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL
);

CREATE INDEX idx_socratic_openings_created ON socratic_openings (created_at);

ALTER TABLE socratic_sessions ADD COLUMN kind TEXT NOT NULL DEFAULT 'case';
ALTER TABLE socratic_sessions ADD COLUMN opening_id TEXT;

CREATE TRIGGER sync_socratic_openings_insert AFTER INSERT ON socratic_openings
WHEN (SELECT applying FROM sync_state WHERE id = 1) = 0
BEGIN
    INSERT INTO sync_log (table_name, row_key, op, at) VALUES ('socratic_openings', json_array(NEW.id), 'upsert', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
END;
CREATE TRIGGER sync_socratic_openings_update AFTER UPDATE ON socratic_openings
WHEN (SELECT applying FROM sync_state WHERE id = 1) = 0
BEGIN
    INSERT INTO sync_log (table_name, row_key, op, at) VALUES ('socratic_openings', json_array(NEW.id), 'upsert', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
END;
CREATE TRIGGER sync_socratic_openings_delete AFTER DELETE ON socratic_openings
WHEN (SELECT applying FROM sync_state WHERE id = 1) = 0
BEGIN
    INSERT INTO sync_log (table_name, row_key, op, at) VALUES ('socratic_openings', json_array(OLD.id), 'delete', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
END;
