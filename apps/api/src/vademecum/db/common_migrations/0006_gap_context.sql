-- Old snapshots can contain slides and image-only OCR. Exclude these even
-- from the director catalog. A note's text can stand apart from its figures.
CREATE VIEW program_documents AS
SELECT d.* FROM knowledge_documents d
WHERE d.source_kind <> 'lecture'
  AND d.title NOT LIKE '% · Illustration (OCR)%'
  AND d.title NOT LIKE '% · Lecture excerpts%'
  AND d.attribution NOT LIKE '%Text recognized on this Mac from a study illustration%'
  AND NOT EXISTS (
    SELECT 1 FROM knowledge_chunks p WHERE p.document_id=d.id
      AND (trim(p.locator) LIKE 'slide %' OR trim(p.locator) LIKE 'image% (OCR)')
  )
  AND NOT EXISTS (
    SELECT 1 FROM library_imports i JOIN library_exclusions x
    ON x.site_id=i.site_id AND x.file_hash=i.file_hash WHERE i.document_id=d.id
  );

-- Never infer permission to reuse a slide or image from permission for
-- the surrounding article. Mixed paragraphs exclude the whole passage.
CREATE VIEW context_passages AS
SELECT c.* FROM knowledge_chunks c
JOIN program_documents d ON c.document_id=d.id
WHERE d.status='active' AND trim(d.rights_confirmed_at)<>'' AND trim(d.attribution)<>''
  AND EXISTS (SELECT 1 FROM sites t WHERE t.id=d.site_id AND t.status='active')
  -- Legacy articles store one credit row per numbered paragraph and join
  -- those paragraphs with two newlines. A credit elsewhere in the article
  -- or on only part of a section cannot qualify the remaining text.
  AND (NOT EXISTS (SELECT 1 FROM study_credits s WHERE s.document_id=c.document_id)
       OR EXISTS (SELECT 1 FROM study_credits s WHERE s.document_id=c.document_id
                  AND s.chunk_index=c.chunk_index AND trim(s.credit)<>''
                  GROUP BY s.document_id,s.chunk_index
                  HAVING min(s.paragraph)=1 AND max(s.paragraph)=count(*)
                  AND count(*)=1+(length(c.body)-length(replace(c.body,char(10,10),'')))/2))
  AND NOT EXISTS (
    SELECT 1 FROM study_credits s
    WHERE s.document_id=c.document_id AND s.chunk_index=c.chunk_index
      AND (s.credit LIKE '%.ppt%' OR s.credit LIKE '%.png%' OR s.credit LIKE '%.jpg%'
           OR s.credit LIKE '%.jpeg%' OR s.credit LIKE '%.webp%' OR s.credit LIKE '%.gif%'
           OR s.credit LIKE '%.tif%' OR s.credit LIKE '%.svg%' OR s.credit LIKE '%.heic%'
           OR s.credit LIKE '%.pps%' OR s.credit LIKE '%.odp%' OR s.credit LIKE '%.key,%'
           OR s.credit LIKE '% slide %' OR s.credit LIKE 'slide %' OR s.credit LIKE '%image (OCR)%')
  );

-- Only independently authored teaching text may leave the director library.
-- A revision or a hold invalidates approval. No flag or resident id here.
CREATE TABLE study_addenda (
    id TEXT PRIMARY KEY,
    chunk_id TEXT NOT NULL REFERENCES knowledge_chunks(id) ON DELETE CASCADE,
    source_revision INTEGER NOT NULL,
    source_hash TEXT NOT NULL,
    passage_hash TEXT NOT NULL,
    focus TEXT NOT NULL,
    focus_key TEXT NOT NULL,
    teaching_text TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    content_hash TEXT NOT NULL
);
CREATE INDEX study_addenda_key ON study_addenda(focus_key);
CREATE INDEX study_addenda_passage ON study_addenda(chunk_id);
CREATE TRIGGER invalidate_study_addenda AFTER UPDATE ON knowledge_documents
BEGIN
    DELETE FROM study_addenda WHERE chunk_id IN (
        SELECT id FROM knowledge_chunks WHERE document_id=OLD.id
    );
END;
