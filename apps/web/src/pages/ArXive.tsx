/** The resident's cleared-topic shelf: reviewed topics with no open gap flag. */

import { Loading } from '../components/Loading'
import { Unavailable } from '../components/Unavailable'
import { api, asApiError } from '../lib/api'
import { momentLabel } from '../lib/format'
import { useLoad } from '../lib/useLoad'
import type { Flag } from '../lib/types'
import { useState } from 'react'

export function ArXive({ reopen }: { reopen?: (flag: Flag) => void }) {
  const { result, reload } = useLoad(() => api.arxive(), [])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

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
          <p className="muted">Nothing has been cleared yet.</p>
        ) : (
          <ul className="list arxive-list">
            {result.value.entries.map((entry) => (
              <li key={entry.id}>
                <span className="title">{entry.title}</span>
                {entry.topic && entry.topic !== entry.title ? <span className="muted small"> · {entry.topic}</span> : null}
                <p className="muted small">
                  Reviewed {momentLabel(entry.reviewed_at)} · {entry.review_count} review{entry.review_count === 1 ? '' : 's'}
                </p>
                {reopen && <button className="button small" disabled={busy} onClick={() => {
                  setBusy(true)
                  setError('')
                  void api.updateFlag(entry.id, { status: 'open' }).then(reopen)
                    .catch(cause => setError(asApiError(cause).message)).finally(() => setBusy(false))
                }}>Reopen question</button>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
