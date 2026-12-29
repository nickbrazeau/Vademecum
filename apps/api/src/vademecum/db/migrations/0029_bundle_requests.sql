-- A saved question asks for one bundle. The request survives a closed chat
-- and lost replies. It holds no question, search words, teaching text or token.
CREATE TABLE gap_bundle_requests (
    flag_id      TEXT PRIMARY KEY REFERENCES knowledge_gap_flags (id) ON DELETE CASCADE,
    ticket       TEXT NOT NULL UNIQUE,
    origin       TEXT NOT NULL CHECK (origin IN ('browser', 'chat', 'earlier')),
    requested_at TEXT NOT NULL,
    offered_at   TEXT,
    started_at   TEXT
);

-- Clearing is also possible through the review and archive paths. A rewording
-- retires the old request. Giving a question its first topic only files it.
CREATE TRIGGER retire_bundle_request AFTER UPDATE ON knowledge_gap_flags
WHEN NEW.status <> 'open' OR NEW.text <> OLD.text OR (OLD.topic IS NOT NULL AND NEW.topic IS NOT OLD.topic)
BEGIN
    DELETE FROM gap_bundle_requests WHERE flag_id = OLD.id;
    DELETE FROM gap_bundle_turns WHERE flag_id = OLD.id AND NEW.status <> 'open' AND status = 'pending';
END;
