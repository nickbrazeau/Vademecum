-- 0028 practice questions (ADR 0052). They rest on one bundle that has passed
-- its second check and are removed with it. The server puts the choices in
-- order, so the answer is stored as the letter it gave. 'chosen' is the
-- resident's first choice.

CREATE TABLE gap_questions (
    id          TEXT PRIMARY KEY,
    bundle_id   TEXT NOT NULL REFERENCES gap_bundles (id) ON DELETE CASCADE,
    number      INTEGER NOT NULL CHECK (number BETWEEN 1 AND 3),
    stem        TEXT NOT NULL,
    lead_in     TEXT NOT NULL,
    choices     TEXT NOT NULL,
    answer      TEXT NOT NULL CHECK (answer IN ('A', 'B', 'C', 'D', 'E')),
    rests_on    TEXT NOT NULL,
    state       TEXT NOT NULL DEFAULT 'written' CHECK (state IN ('written', 'solved', 'ready', 'dropped')),
    chosen      TEXT CHECK (chosen IN ('A', 'B', 'C', 'D', 'E')),
    created_at  TEXT NOT NULL,
    answered_at TEXT,
    UNIQUE (bundle_id, number)
);

-- A turn lasts thirty minutes, so nothing is lost when the table is made again
-- with one more kind. Whoever had one open is told to start it again.
DROP TABLE gap_bundle_turns;

CREATE TABLE gap_bundle_turns (
    id            TEXT PRIMARY KEY,
    flag_id       TEXT NOT NULL REFERENCES knowledge_gap_flags (id) ON DELETE CASCADE,
    kind          TEXT NOT NULL CHECK (kind IN ('build', 'check', 'questions')),
    material_hash TEXT NOT NULL,
    handles       TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'used')),
    expires_at    TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

CREATE INDEX idx_gap_bundle_turns_flag ON gap_bundle_turns (flag_id, created_at DESC);
