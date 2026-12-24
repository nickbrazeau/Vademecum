-- Common, site-scoped knowledge and resident membership.
-- This database is separate from each resident's workspace database so a source
-- is indexed once and reused. Resident-specific flags, plans and outcomes stay
-- in the resident workspace.

CREATE TABLE sites (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'suspended')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE site_residents (
    resident_id    TEXT PRIMARY KEY,
    site_id        TEXT NOT NULL REFERENCES sites (id),
    status         TEXT NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'graduated', 'suspended')),
    access_ends_at TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX idx_site_residents_site ON site_residents (site_id, status);

CREATE TABLE knowledge_documents (
    id           TEXT PRIMARY KEY,
    site_id      TEXT NOT NULL REFERENCES sites (id),
    title        TEXT NOT NULL,
    source_kind  TEXT NOT NULL CHECK (source_kind IN ('guideline', 'lecture', 'review', 'note', 'other')),
    license     TEXT NOT NULL CHECK (license IN ('public_domain', 'open_license', 'institution_owned')),
    version     INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    status       TEXT NOT NULL DEFAULT 'active'
                 CHECK (status IN ('active', 'superseded', 'held')),
    content_hash TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    UNIQUE (site_id, title, version)
);

CREATE INDEX idx_knowledge_documents_site_status
    ON knowledge_documents (site_id, status, updated_at DESC);

CREATE TABLE knowledge_chunks (
    id          TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES knowledge_documents (id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    locator     TEXT NOT NULL,
    body        TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX idx_knowledge_chunks_document ON knowledge_chunks (document_id, chunk_index);

CREATE VIRTUAL TABLE knowledge_fts USING fts5(
    chunk_id UNINDEXED,
    site_id UNINDEXED,
    title,
    locator,
    body
);
