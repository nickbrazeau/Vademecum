-- 0007 source proposals (ADR 0045). Statements a checked bundle made beyond
-- the program sources, or a note that a source looks out of date. No resident,
-- flag, question or time of day is stored: only the text, the source it sits
-- beside and the date. A second assistant, signed in as a director, reviews
-- each one. An accepted proposal becomes an active source that is labelled as
-- machine written and machine reviewed. A director can also stage or dismiss.

CREATE TABLE source_proposals (
    id                TEXT PRIMARY KEY,
    site_id           TEXT NOT NULL REFERENCES sites (id),
    document_id       TEXT REFERENCES knowledge_documents (id) ON DELETE SET NULL,
    kind              TEXT NOT NULL CHECK (kind IN ('addition', 'correction')),
    body              TEXT NOT NULL,
    body_hash         TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'proposed'
                      CHECK (status IN ('proposed', 'accepted', 'rejected', 'staged', 'dismissed')),
    reason            TEXT NOT NULL DEFAULT '',
    added_document_id TEXT REFERENCES knowledge_documents (id) ON DELETE SET NULL,
    created_on        TEXT NOT NULL,
    decided_on        TEXT,
    UNIQUE (site_id, body_hash)
);

CREATE INDEX idx_source_proposals_site ON source_proposals (site_id, status, created_on DESC);

CREATE TABLE proposal_review_turns (
    id            TEXT PRIMARY KEY,
    site_id       TEXT NOT NULL REFERENCES sites (id),
    proposals     TEXT NOT NULL,
    material_hash TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'used')),
    expires_at    TEXT NOT NULL,
    created_at    TEXT NOT NULL
);
