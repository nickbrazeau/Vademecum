import type { DocumentDetail } from '../lib/pilot'

export function StudyReferences({ doc, index }: { doc: DocumentDetail; index: number }) {
  const credits = doc.credits?.filter(c => c.chunk_index === (doc.note_reference_list ? 0 : index)) ?? []
  if (!credits.length) return null
  return <details className="pilot-details small">
    <summary>{doc.note_reference_list ? 'References for this note' : 'Original citations'} · {credits.length}</summary>
    <ul className="list">{credits.map(c => <li key={c.paragraph}>
      {!doc.note_reference_list && <strong>Paragraph {c.paragraph} · </strong>}{c.credit}
    </li>)}</ul>
  </details>
}
