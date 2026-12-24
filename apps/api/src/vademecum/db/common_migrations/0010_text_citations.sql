-- 0009 is already recorded in a director library. Tighten the text-only
-- boundary for both kinds of citation without changing any historical credit.
-- The reference list is the original card's Sources field. It is not proof
-- of authorship. These are exclusion patterns, not a guarantee about origin.
CREATE VIEW media_credits AS
SELECT document_id, chunk_index FROM study_credits s
WHERE credit LIKE '%slide%' OR credit LIKE '%deck%' OR credit LIKE '%powerpoint%'
   OR credit LIKE '%power point%' OR credit LIKE '%keynote%' OR credit LIKE '%presentation%'
   OR credit LIKE '%lecture%' OR credit LIKE '%speaker notes%' OR credit LIKE '%image%'
   OR credit LIKE '%figure%' OR credit LIKE '%picture%' OR credit LIKE '%photo%'
   OR credit LIKE '%grepmed%' OR credit LIKE '%infographic%' OR credit LIKE '%screenshot%'
   OR credit LIKE '%diagram%' OR credit LIKE '%illustration%' OR credit LIKE '%grand rounds%'
   OR lower(' ' || credit || ' ') GLOB '*[^a-z]poster[^a-z]*'
   OR credit LIKE '%ppt%' OR credit LIKE '%.pps%'
   OR credit LIKE '%.pot%' OR credit LIKE '%.odp%' OR credit LIKE '%.key%'
   OR credit LIKE '%.png%' OR credit LIKE '%.jpg%' OR credit LIKE '%.jpeg%'
   OR credit LIKE '%.webp%' OR credit LIKE '%.gif%' OR credit LIKE '%.tif%'
   OR credit LIKE '%.svg%' OR credit LIKE '%.hei%' OR credit LIKE '%.bmp%'
   OR credit LIKE '%.avif%' OR credit LIKE '%.sld%' OR credit LIKE '%.mp4%'
   OR lower(' ' || credit || ' ') GLOB '*[^a-z]fig[^a-z]*'
   OR lower(' ' || credit || ' ') GLOB '*[^a-z]figs[^a-z]*'
   -- Accept a recognized PDF page only as a paragraph locator, never as a
   -- whole-note reference. Keep the title paragraph itself out too.
   OR (lower(' ' || credit || ' ') GLOB '*[^a-z]ocr[^a-z]*'
       AND (lower(credit) NOT GLOB '*.pdf, page [0-9]*'
           OR EXISTS (SELECT 1 FROM note_reference_lists n WHERE n.document_id=s.document_id)));

DROP VIEW context_passages;
CREATE VIEW context_passages AS
SELECT c.* FROM knowledge_chunks c
JOIN program_documents d ON c.document_id=d.id
WHERE d.status='active' AND trim(d.rights_confirmed_at)<>'' AND trim(d.attribution)<>''
  AND EXISTS (SELECT 1 FROM sites t WHERE t.id=d.site_id AND t.status='active')
  AND (
    -- An independently supplied document has source-level rights. Dropping
    -- every credit on a study note must never turn it into such a document.
    ((d.study_area IS NULL OR EXISTS (
        SELECT 1 FROM knowledge_documents first
        WHERE first.site_id=d.site_id AND first.title=d.title COLLATE NOCASE AND first.version=1
          AND first.source_kind<>'note'
          AND NOT EXISTS (SELECT 1 FROM study_credits s WHERE s.document_id=first.id)))
        AND NOT EXISTS (SELECT 1 FROM study_credits s WHERE s.document_id=c.document_id))
    OR (d.version=1 AND d.source_kind='note' AND d.study_area IS NOT NULL
        AND EXISTS (SELECT 1 FROM note_reference_lists n WHERE n.document_id=c.document_id)
        AND NOT EXISTS (SELECT 1 FROM media_credits m WHERE m.document_id=c.document_id))
    OR (EXISTS (
        SELECT 1 FROM study_credits s
        WHERE s.document_id=c.document_id AND s.chunk_index=c.chunk_index
        GROUP BY s.document_id,s.chunk_index
        HAVING min(s.paragraph)=1 AND max(s.paragraph)=count(*)
           AND min(s.credit GLOB '*[A-Za-z0-9]*')=1
           AND count(*)=1+(length(c.body)-length(replace(c.body,char(10,10),'')))/2)
        AND NOT EXISTS (SELECT 1 FROM media_credits m
                        WHERE m.document_id=c.document_id AND m.chunk_index=c.chunk_index))
  );
