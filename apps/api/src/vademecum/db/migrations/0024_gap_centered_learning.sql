-- 0024 gap-centered learning: resident-owned plans, explicit-gap sessions and
-- durable outcomes. Generated questions and flashcards are deliberately absent:
-- they are session material, not a bank (architecture reset, 2026-12).

CREATE TABLE resident_learning_plans (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'paused', 'completed')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE resident_plan_items (
    id          TEXT PRIMARY KEY,
    plan_id     TEXT NOT NULL REFERENCES resident_learning_plans (id) ON DELETE CASCADE,
    origin      TEXT NOT NULL CHECK (origin IN ('resident', 'program')),
    title       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'active'
                CHECK (status IN ('active', 'completed', 'paused')),
    due_on      TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX idx_resident_plan_items_plan
    ON resident_plan_items (plan_id, status, created_at);

CREATE TABLE gap_sessions (
    id           TEXT PRIMARY KEY,
    flag_id      TEXT NOT NULL REFERENCES knowledge_gap_flags (id) ON DELETE CASCADE,
    mode         TEXT NOT NULL CHECK (mode IN ('board_question', 'flashcard', 'podcast')),
    status       TEXT NOT NULL DEFAULT 'active'
                 CHECK (status IN ('active', 'completed', 'expired')),
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    completed_at TEXT
);

CREATE INDEX idx_gap_sessions_flag_created
    ON gap_sessions (flag_id, created_at DESC);

CREATE TABLE learning_events (
    id         TEXT PRIMARY KEY,
    flag_id    TEXT NOT NULL REFERENCES knowledge_gap_flags (id) ON DELETE CASCADE,
    session_id TEXT REFERENCES gap_sessions (id) ON DELETE SET NULL,
    event_type TEXT NOT NULL CHECK (event_type IN ('practice', 'podcast', 'review')),
    outcome    TEXT NOT NULL CHECK (outcome IN (
        'completed', 'correct', 'partially_correct', 'incorrect',
        'unable_to_grade', 'self_assessed'
    )),
    score      REAL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_learning_events_flag_created
    ON learning_events (flag_id, created_at DESC);

CREATE TABLE board_scores (
    id          TEXT PRIMARY KEY,
    exam_name   TEXT NOT NULL,
    score_value REAL,
    score_label TEXT NOT NULL DEFAULT '',
    taken_on    TEXT,
    created_at  TEXT NOT NULL
);

CREATE INDEX idx_board_scores_taken ON board_scores (taken_on DESC, created_at DESC);
