-- 0008 no prepared notes (ADR 0045). A resident's answer is built from sources
-- when they flag a gap, so the table of faculty-written notes and the trigger
-- that kept it current go. Sources, their credits and imports are unchanged.
-- No library had approved a note when this was written. One that has stops here,
-- unchanged, so that nobody's writing is dropped unread.
CREATE TEMP TABLE prepared_notes (left_here INTEGER CONSTRAINT approved_notes_exist_see_adr_0045 CHECK (left_here = 0));
INSERT INTO prepared_notes SELECT count(*) FROM study_addenda;
DROP TABLE prepared_notes;
DROP TRIGGER invalidate_study_addenda;
DROP TABLE study_addenda;
