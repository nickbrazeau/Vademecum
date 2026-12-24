import type { DocumentDetail } from '../lib/pilot'

export function StudyReferences({ doc, index }: { doc: DocumentDetail; index: number }) {
  const credits = doc.credits?.filter(c => c.chunk_index === index) ?? []
  if (!credits.length) return null
  return <details className="pilot-details small">
    <summary>Original citations · {credits.length}</summary>
    <ul className="list">{credits.map(c => <li key={c.paragraph}>
      <strong>Paragraph {c.paragraph}</strong> · {c.credit}
    </li>)}</ul>
  </details>
}
