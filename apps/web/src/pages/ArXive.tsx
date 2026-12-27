/** The resident's cleared-topic shelf: reviewed topics with no open gap flag, and any with a source that was withdrawn. */

import { Loading } from '../components/Loading'
import { Unavailable } from '../components/Unavailable'
import { api, asApiError } from '../lib/api'
import { momentLabel } from '../lib/format'
import { useLoad } from '../lib/useLoad'
import type { ArXiveEntry, Flag } from '../lib/types'
import { Hosted, useProblem } from '../pilot/shared'
import { useContext, useState } from 'react'

export function ArXive({ reopen, readAgain }: { reopen?: (flag: Flag) => void; readAgain?: (entry: ArXiveEntry) => void }) {
  const { result, reload } = useLoad(() => api.arxive(), [])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const problem = useProblem()
  const hosted = useContext(Hosted)

  if (result.state === 'loading') return <Loading />
  if (result.state === 'failed') return <Unavailable error={result.error} onRetry={reload} />

  return (
    <div className="stack">
      <section className="card" aria-labelledby="arxive-heading">
        <h2 id="arxive-heading">ArXive</h2>
        <p className="muted small">
          Topics you have reviewed and cleared. Flag a topic again to return it to your open questions.
        </p>
        {error && <p role="alert" className="failure">{error}</p>}
        {result.value.entries.length === 0 ? (
          <p className="muted">Topics appear here once you have read their {hosted ? 'study bundle' : 'page'} and cleared them.</p>
        ) : (
          <ul className="list arxive-list">
            {result.value.entries.map((entry) => (
              <li key={entry.id}>
                <span className="title">{entry.title}</span>
                {entry.topic && entry.topic !== entry.title ? <span className="muted small"> · {entry.topic}</span> : null}
                <p className="muted small">
                  Reviewed {momentLabel(entry.reviewed_at)} · {entry.review_count} review{entry.review_count === 1 ? '' : 's'}
                </p>
                {entry.changed && <p className="warn small">Your program has withdrawn or changed a source of what you read here.
                  Reopen the question to build a new bundle.</p>}
                {readAgain && !entry.changed && <button className="button small ghost" disabled={busy} aria-label={`Read again: ${entry.title}`}
                  onClick={() => readAgain(entry)}>Read again</button>}
                {reopen && <button className="button small" disabled={busy} aria-label={`Reopen question: ${entry.title}`} onClick={() => {
                  setBusy(true)
                  setError('')
                  void api.updateFlag(entry.id, { status: 'open' }).then(reopen)
                    .catch(cause => setError(problem(asApiError(cause)))).finally(() => setBusy(false))
                }}>Reopen question</button>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
