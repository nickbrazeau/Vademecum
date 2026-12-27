import { useState, type ReactNode } from 'react'
import { Mark } from '../components/Mark'
import { asApiError, type ApiError } from '../lib/api'
import { inChat } from '../lib/host'
import { isLocal, type Access, type Coverage, type Match, type Passage, type Publication } from '../lib/pilot'
import type { Loaded } from '../lib/useLoad'

export function problem(error: ApiError) {
  if (error.kind === 'unreachable') return 'Connection lost. Reconnect and check what was saved before trying again.'
  if (error.status === 403) return 'Your program access is unavailable. Check your enrollment or sign in again.'
  return error.message
}

export function useAction() {
  const [error, setError] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState(false)
  async function run(task: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await task()
    } catch (cause) {
      setError(asApiError(cause))
    } finally {
      setBusy(false)
    }
  }
  return {
    busy, run,
    alert: error && <p role="alert" className="failure">{problem(error)}</p>
  }
}

export function Pending({ result, reload }: {
  result: Exclude<Loaded<unknown>, { state: 'ready' }>
  reload: () => void
}) {
  if (result.state === 'loading') return <p role="status" className="muted">Loading…</p>
  return <div className="card" role="alert">
    <p>{problem(result.error)}</p>
    <button className="button" onClick={reload}>Try again</button>
  </div>
}

export function SignOut() {
  return inChat() ? null : <form method="post" action="/logout" className="sign-out">
    <button type="submit" className="button ghost small">Sign out</button>
  </form>
}

export function Masthead({ access, children }: { access: Access; children?: ReactNode }) {
  return <div className="header-row">
    <h1 className="brand"><Mark /><span>Vademecum</span></h1>
    <span className="pilot-site">{access.program} · {access.role === 'director' ? 'Director' : 'Resident'}</span>
    {children}
    <SignOut />
  </div>
}

export function LocalTag({ title }: { title: string }) {
  return isLocal(title) ? <span className="pilot-tag">Local practice</span> : null
}

export const states = { active: 'Active', held: 'On hold', superseded: 'Replaced' }

export function Visibility({ doc }: { doc: Publication }) {
  return <div className="pilot-row">
    <LocalTag title={doc.title} />
    <span className={'pilot-tag ' + doc.status}>{states[doc.status]}</span>
  </div>
}

export const matchLabels: Record<Match, string> = {
  all_terms: 'All terms matched', partial: 'Partial match', none: 'No matching passage'
}

export function MatchLabel({ status }: { status: Match }) {
  return <span className={'pilot-tag ' + status}>{matchLabels[status]}</span>
}

/** Show the original passage as plain text, with provenance and per-passage limits. */
export function Results({ result, actions }: { result: Coverage; actions?: (passage: Passage) => ReactNode }) {
  return <div className="stack">
    <div aria-live="polite">
      <MatchLabel status={result.status} />
      {result.terms.length > 0 && <span className="small muted"> · {result.terms.join(' · ')}</span>}
      {result.truncated && <p className="warn small">Only the first 12 terms were searched. Try a shorter phrase.</p>}
      <p className="muted small">{result.passages.length
        ? 'A word match alone cannot tell you whether the passage answers the question.'
        : result.terms.length ? 'Try different terms or check again when the program adds material.'
          : 'Enter a specific topic or abbreviation to search.'}</p>
    </div>
    {result.passages.map(passage => {
      const missing = result.terms.filter(term => !passage.matched.includes(term))
      return <article className="card pilot-passage" key={passage.id}>
        <h3>{passage.title}</h3>
        <p className="small muted">{passage.locator} · Version {passage.version} · {passage.attribution}</p>
        <blockquote>{passage.body}</blockquote>
        {missing.length > 0 && <p className="small warn">Missing here · {missing.join(' · ')}</p>}
        {actions?.(passage)}
      </article>
    })}
  </div>
}
