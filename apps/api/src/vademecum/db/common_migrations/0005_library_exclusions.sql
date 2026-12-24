-- Keep withdrawn originals out of repeat imports without retaining their text,
-- titles or locations. Identical bytes in another program are independent.
CREATE TABLE library_exclusions (
    site_id TEXT NOT NULL REFERENCES sites(id),
    file_hash TEXT NOT NULL CHECK(length(file_hash) = 64),
    removed_at TEXT NOT NULL,
    PRIMARY KEY (site_id, file_hash)
);
