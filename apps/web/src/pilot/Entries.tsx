import { useState } from 'react'
import { asApiError } from '../lib/api'
import { pilot, plainTitle, type DocumentDetail } from '../lib/pilot'
import { PageHeading, Visibility, problem } from './shared'

/** Entries that were saved together, in full. Each is activated by itself, so one that fails does not stop the others. */
export function Entries({ saved, back }: { saved: DocumentDetail[]; back: () => void }) {
  const [docs, setDocs] = useState(saved)
  const [left, setLeft] = useState<string[]>([])
  const [failed, setFailed] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const chosen = docs.filter(doc => doc.status === 'held' && !left.includes(doc.id))
  const wrong = docs.filter(doc => failed[doc.id])
  async function activate() {
    setBusy(true)
    const problems: Record<string, string> = {}
    for (const doc of chosen) {
      const show = (active: DocumentDetail) => setDocs(now => now.map(other => other.id === doc.id ? active : other))
      try {
        show(await pilot.change(doc, 'active'))
      } catch (cause) {
        // Only the answer may have been lost. A hold that a colleague set meanwhile is not taken over, or the next press would undo it.
        const now = await pilot.source(doc.id).catch(() => doc)
        if (now.status === 'active') show(now)
        else problems[doc.id] = problem(asApiError(cause))
      }
    }
    setFailed(problems)
    setBusy(false)
  }
  return <div className="stack">
    <div className="pilot-heading"><PageHeading>{docs.length === 1 ? '1 entry' : `${docs.length} entries`} saved on hold</PageHeading></div>
    <p className="pilot-lead">Read each entry here and activate them together. You cannot open this page again once you leave it, and in the
      library you can only activate one at a time.</p>
    <p className="muted small">Attribution · {docs[0]!.attribution}</p>
    {docs.map(doc => <article className="card pilot-passage" key={doc.id}>
      <div className="pilot-heading"><h3>{plainTitle(doc.title)}</h3><Visibility doc={doc} /></div>
      <blockquote>{doc.chunks[0]!.body}</blockquote>
      {doc.status === 'held' && <label className="pilot-consent">
        <input type="checkbox" checked={left.includes(doc.id)} disabled={busy}
          aria-label={`Leave this entry on hold: ${plainTitle(doc.title)}`}
          onChange={e => setLeft(e.target.checked ? [...left, doc.id] : left.filter(id => id !== doc.id))} />
        Leave this entry on hold
      </label>}
    </article>)}
    <div className="card">
      {wrong.length > 0 && <div role="alert" className="failure">
        <p>{wrong.length === 1 ? '1 entry was' : `${wrong.length} entries were`} not activated.</p>
        <ul>{wrong.map(doc => <li key={doc.id}>{plainTitle(doc.title)}: {failed[doc.id]}</li>)}</ul>
      </div>}
      {/* Said once at the end. A screen reader would otherwise read out the count after every entry. */}
      {!busy && <p role="status">{docs.filter(doc => doc.status === 'active').length} of {docs.length} active.
        Active text can be sent to a resident’s assistant.</p>}
      <div className="actions">
        <button className="button primary" disabled={busy || !chosen.length} onClick={() => void activate()}>
          {busy ? 'Activating…' : 'I read these entries. Activate them'}</button>
        <button className="button ghost" disabled={busy} onClick={back}>Back to library</button>
      </div>
    </div>
  </div>
}
