import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { Mark } from '../components/Mark'
import { LOGIN_PATH, asApiError, type ApiError } from '../lib/api'
import { inChat, onToolResult } from '../lib/host'
import { isLocal, type Access, type Coverage, type Match, type Passage, type Publication } from '../lib/pilot'
import { useLoad, type Loaded } from '../lib/useLoad'

/** Who can see what a resident writes here. No page hides it from whoever runs the computer it is stored on. */
export const OWN_RECORDS = 'Saved in your own records on your program’s server. No page shows them to your director, ' +
  'but the person who runs the server could open them.'

/** True while the sign-in has ended and the page stays open because something on it would be lost. */
export const SignedOut = createContext(false)

export function SignInAgain() {
  return <>Your sign-in ended. What you typed is still here.{' '}
    <a href={LOGIN_PATH} target="_blank" rel="noopener noreferrer">Sign in again</a></>
}

/** The server's own refusal, which always has a code. Without one it came from something in between, such as a web filter. */
export const refused = (error: ApiError) =>
  error.code !== '' && error.status >= 400 && error.status < 500 && error.status !== 401

/** What to say about a failure: the server's own reason, or that it did not answer. Nobody here has a server to look after. */
export function problem(error: ApiError) {
  if (error.status === 401) return 'Your sign-in ended.'
  if (refused(error)) return error.message
  return 'Vademecum is not answering right now. Check what was saved, then try again in a few minutes.'
}

/** True on the hosted desk. Pages it shares with the personal copy choose their words by it. */
export const Hosted = createContext(false)

export function useProblem() {
  return useContext(Hosted) ? problem : (error: ApiError) => error.message
}

/** What went wrong with the last action. The line about an ended sign-in goes once there is a new one. */
export function Failure({ error }: { error: ApiError }) {
  const signedOut = useContext(SignedOut)
  if (error.status === 401 && !signedOut) return null
  return <p role="alert" className="failure">{error.status === 401 ? <SignInAgain /> : problem(error)}</p>
}

export function useAction() {
  const [error, setError] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState(false)
  const pressed = useRef<Element | null>(null)
  // A button is out of use while it works, which takes the focus from it. It gets it back unless something else has it by then.
  useEffect(() => {
    if (busy || document.activeElement !== document.body) return
    if (pressed.current instanceof HTMLButtonElement) pressed.current.focus({ preventScroll: true })
  }, [busy])
  async function run(task: () => Promise<void>) {
    if (busy) return
    pressed.current = document.activeElement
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
    alert: error && <Failure error={error} />
  }
}

/** For what cannot be taken back: the second button does it. Not in a chat, where the server refuses it. */
export function TwoSteps({ first, second, name, busy, run }: {
  first: string; second: string; name: string; busy: boolean; run: () => void
}) {
  const [asked, setAsked] = useState(false)
  if (inChat()) return null
  const step = asked ? 'Cancel' : first
  return <>
    <button className="button ghost small" aria-label={`${step}: ${name}`} onClick={() => setAsked(!asked)}>{step}</button>
    {asked && <button className="button small" aria-label={`${second}: ${name}`} disabled={busy} onClick={run}>{second}</button>}
  </>
}

/** The same where the page has to say first what the second button does. Only for a director, whose pages no chat shows. */
export function AskFirst({ first, second, name, act, children }: {
  first: string; second: string; name?: string; act: () => Promise<void>; children: ReactNode
}) {
  const [asked, setAsked] = useState(false)
  const { busy, run, alert } = useAction()
  const step = asked ? 'Cancel' : first
  const label = (words: string) => name && `${words}: ${name}`
  return <>
    <div className="actions">
      <button className="button ghost small" aria-label={label(step)} onClick={() => setAsked(!asked)}>{step}</button>
    </div>
    {asked && <div className="pilot-callout">
      <p>{children}</p>
      <button className="button" aria-label={label(second)} disabled={busy} onClick={() => void run(act)}>{second}</button>
      {alert}
    </div>}
  </>
}

/** Where to go on after something opened or was saved. A keyboard or a screen reader starts again from here. */
export function useFocus<T extends HTMLElement>(needed = true) {
  const place = useRef<T>(null)
  useEffect(() => { if (needed) place.current?.focus() }, [needed])
  return place
}

/** The same for a list that loses a row, and the button in it, once the row was dealt with. After the last row it is the heading. */
export function useNextRow(result: unknown) {
  const heading = useRef<HTMLHeadingElement>(null)
  const rows = useRef<HTMLUListElement>(null)
  const gone = useRef<number | null>(null)
  useEffect(() => {
    if (gone.current === null) return
    const next = (rows.current?.children[gone.current] ?? heading.current) as HTMLElement | null
    next?.focus()
    gone.current = null
  }, [result])
  return { heading, rows, gone }
}

/** Whether a step on another page led to this one. The navigation keeps the focus itself, and the first page takes none. */
export const Arrived = createContext(false)

/** The heading of a page, where the focus goes on after such a step. */
export function PageHeading({ children }: { children: ReactNode }) {
  return <h2 ref={useFocus<HTMLHeadingElement>(useContext(Arrived))} tabIndex={-1}>{children}</h2>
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

/**
 * Load something and keep it on the page when a later look gets no answer. A refusal takes it away.
 *
 * `pending` stands in for a first answer that is missing. Later it only says that a look failed. The
 * frame says it when the sign-in has ended.
 */
export function useKept<T>(load: () => Promise<T>, deps: unknown[] = [], closes = refused) {
  const { result, reload } = useLoad(load, deps)
  const last = useRef<T | undefined>(undefined)
  if (result.state === 'ready') last.current = result.value
  else if (result.state === 'loading' || closes(result.error)) last.current = undefined
  const value = last.current
  const pending = result.state === 'ready' ? null : value === undefined ? <Pending result={result} reload={reload} />
    : result.state === 'failed' && result.error.status !== 401 && <p role="status" className="failure small">{problem(result.error)}</p>
  return { value, result, pending, reload }
}

/** Look again on return and every `ms` while the page can be seen. Not in a chat, where each look is a tool call. */
export function useLookAgain(look: () => void, ms: number | null) {
  useEffect(() => {
    if (ms === null || inChat()) return
    const again = () => { if (document.visibilityState === 'visible') look() }
    const timer = window.setInterval(again, ms)
    window.addEventListener('focus', again)
    document.addEventListener('visibilitychange', again)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener('focus', again)
      document.removeEventListener('visibilitychange', again)
    }
  }, [look, ms])
}

/** Inside a chat, for what only works in the browser. The tool that opened this card gave the address. */
export function InBrowser({ children }: { children: ReactNode }) {
  const [address, setAddress] = useState('')
  useEffect(() => onToolResult(result => {
    const found = (result as { in_browser?: unknown } | null)?.in_browser
    if (typeof found === 'string') setAddress(found)
  }), [])
  return <p>{children} {address && <a href={address} target="_blank" rel="noopener noreferrer">{address}</a>}</p>
}

/** Signing out, and beside it the way to the rest of one's own sign-in for whoever has a desk. */
export function SignOut({ signIn }: { signIn?: () => void }) {
  return inChat() ? null : <>
    {signIn && <button className="button ghost small to-sign-in" onClick={signIn}>Your sign-in</button>}
    <form method="post" action="/logout" className="sign-out">
      <button type="submit" className="button ghost small">Sign out</button>
    </form>
  </>
}

export function Masthead({ access, signIn, children }: { access: Access; signIn?: () => void; children?: ReactNode }) {
  return <div className="header-row">
    <h1 className="brand"><Mark /><span>Vademecum</span></h1>
    <span className="pilot-site">{access.program} · {access.role === 'director' ? 'Director' : 'Resident'}</span>
    {children}
    <SignOut signIn={signIn} />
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
