-- 0009 one reference list for a whole note (ADR 0045).
-- Some director-supplied teaching notes give their references once, on the title
-- line, for the whole note, and cite nothing else. Such a note could supply nothing,
-- because only a paragraph with a citation of its own counted. That one citation now
-- covers every section of its note. Paragraph citations work as before: a citation
-- elsewhere in an article still never covers the text beside it.

-- A note's own reference list: the first paragraph of the first section is the note's
-- title, it is cited, and nothing else in the note is. These notes were stored that
-- way by an earlier import. Today's importer joins the title to the first paragraph,
-- so it writes no such note.
CREATE VIEW note_reference_lists AS
SELECT s.document_id, s.credit
FROM study_credits s
JOIN knowledge_documents d ON d.id=s.document_id
JOIN (SELECT document_id, substr(body, 1, instr(body || char(10,10), char(10,10)) - 1) AS line
      FROM knowledge_chunks WHERE chunk_index=0) f ON f.document_id=s.document_id
WHERE s.chunk_index=0 AND s.paragraph=1
  AND s.credit GLOB '*[A-Za-z0-9]*' AND f.line GLOB '*[A-Za-z0-9]*'
  AND substr(d.title || ' · ', 1, length(f.line) + 3) = f.line || ' · '
  AND NOT EXISTS (SELECT 1 FROM study_credits o WHERE o.document_id=s.document_id
                  AND (o.chunk_index<>0 OR o.paragraph<>1));

DROP VIEW context_passages;
CREATE VIEW context_passages AS
SELECT c.* FROM knowledge_chunks c
JOIN program_documents d ON c.document_id=d.id
WHERE d.status='active' AND trim(d.rights_confirmed_at)<>'' AND trim(d.attribution)<>''
  AND EXISTS (SELECT 1 FROM sites t WHERE t.id=d.site_id AND t.status='active')
  AND (NOT EXISTS (SELECT 1 FROM study_credits s WHERE s.document_id=c.document_id)
       OR EXISTS (SELECT 1 FROM note_reference_lists n WHERE n.document_id=c.document_id)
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
  )
  -- A reference list decides for a whole note and is written by hand, so any word for
  -- a deck or a picture in it keeps the whole note out, however it is spelled.
  AND NOT EXISTS (
    SELECT 1 FROM note_reference_lists n
    WHERE n.document_id=c.document_id
      AND (n.credit LIKE '%slide%' OR n.credit LIKE '%deck%' OR n.credit LIKE '%powerpoint%'
           OR n.credit LIKE '%power point%' OR n.credit LIKE '%keynote%' OR n.credit LIKE '%presentation%'
           OR n.credit LIKE '%lecture%' OR n.credit LIKE '%speaker notes%' OR n.credit LIKE '%image%'
           OR n.credit LIKE '%figure%' OR n.credit LIKE '%picture%' OR n.credit LIKE '%photograph%'
           OR n.credit LIKE '%(OCR)%' OR n.credit LIKE '%.ppt%' OR n.credit LIKE '%.pps%'
           OR n.credit LIKE '%.pot%' OR n.credit LIKE '%.odp%' OR n.credit LIKE '%.key%'
           OR n.credit LIKE '%.png%' OR n.credit LIKE '%.jpg%' OR n.credit LIKE '%.jpeg%'
           OR n.credit LIKE '%.webp%' OR n.credit LIKE '%.gif%' OR n.credit LIKE '%.tif%'
           OR n.credit LIKE '%.svg%' OR n.credit LIKE '%.hei%' OR n.credit LIKE '%.bmp%')
  );
