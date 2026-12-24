-- Membership from compatibility mode confers no hosted privileges.
ALTER TABLE site_residents ADD COLUMN role TEXT NOT NULL DEFAULT 'unassigned'
    CHECK (role IN ('unassigned', 'resident', 'director'));

CREATE TABLE program_objectives (
    id          TEXT PRIMARY KEY,
    site_id     TEXT NOT NULL REFERENCES sites(id),
    title       TEXT NOT NULL,
    terms       TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('active', 'retired')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE UNIQUE INDEX idx_program_objectives_active
    ON program_objectives (site_id, title COLLATE NOCASE) WHERE status = 'active';

-- Provenance is retained with each version, including ones subsequently held.
ALTER TABLE knowledge_documents ADD COLUMN attribution TEXT NOT NULL DEFAULT '';
ALTER TABLE knowledge_documents ADD COLUMN rights_confirmed_at TEXT;
ALTER TABLE knowledge_documents ADD COLUMN revision INTEGER NOT NULL DEFAULT 1;
CREATE INDEX idx_knowledge_site_title
    ON knowledge_documents (site_id, title COLLATE NOCASE, version DESC);
