-- A director may import a legacy Markdown collection into the shared staging
-- library. Area is an editorial label. Original references and figure links
-- are separate from searchable passage text and never projected to residents.
ALTER TABLE knowledge_documents ADD COLUMN study_area TEXT;

CREATE TABLE study_credits (
    document_id TEXT NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    paragraph INTEGER NOT NULL CHECK (paragraph > 0),
    credit TEXT NOT NULL,
    PRIMARY KEY (document_id, chunk_index, paragraph)
);

CREATE TABLE study_figures (
    id TEXT PRIMARY KEY,
    site_id TEXT NOT NULL REFERENCES sites(id),
    digest TEXT NOT NULL,
    byte_count INTEGER NOT NULL CHECK (byte_count > 0),
    UNIQUE (site_id, digest)
);

CREATE TABLE study_figure_links (
    document_id TEXT NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    paragraph INTEGER NOT NULL CHECK (paragraph > 0),
    position INTEGER NOT NULL CHECK (position >= 0),
    figure_id TEXT NOT NULL REFERENCES study_figures(id),
    PRIMARY KEY (document_id, chunk_index, position)
);

CREATE INDEX idx_study_figures_linked ON study_figure_links (figure_id);
