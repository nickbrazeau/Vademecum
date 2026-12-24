-- Private receipts only. The exact teaching material stays in the program library.
ALTER TABLE learning_events ADD COLUMN source_chunk_id TEXT;
ALTER TABLE learning_events ADD COLUMN source_revision INTEGER;
ALTER TABLE learning_events ADD COLUMN review_key TEXT;
CREATE UNIQUE INDEX idx_learning_review_key ON learning_events(review_key)
    WHERE review_key IS NOT NULL;
