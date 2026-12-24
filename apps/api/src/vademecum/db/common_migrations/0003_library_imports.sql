-- Only the original's digest and size cross the folder boundary. A large file
-- can become several reviewable documents. Never persist an input path.
CREATE TABLE library_imports (
    site_id       TEXT NOT NULL REFERENCES sites(id),
    file_hash     TEXT NOT NULL,
    byte_count    INTEGER NOT NULL CHECK (byte_count > 0),
    part          INTEGER NOT NULL CHECK (part > 0),
    document_id   TEXT NOT NULL UNIQUE REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    PRIMARY KEY (site_id, file_hash, part)
);
