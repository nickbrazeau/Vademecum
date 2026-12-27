import { createContext, useContext, useEffect, useId, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from 'react'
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
  // A check of Vademecum's own says what to change. The others name a rule in the words of whoever wrote the program.
  const reasons = error.fields.flatMap(field => /^Value error, (.+)/.exec(field.problem)?.[1] ?? [])
  if (refused(error)) return [...new Set(reasons)].join(' ') || error.message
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

/** The last click, and whether it started an action that worked. One for the whole page, because each row of a list has its own. */
let click: { at: number; x: number; y: number; worked?: boolean } | undefined

/** `look` shows what the page is about again when an action failed: the reply may have been lost after the work was done. */
export function useAction(look?: (error: ApiError) => void) {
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
    const started = click
    pressed.current = document.activeElement
    setBusy(true)
    setError(null)
    try {
      await task()
      if (started) started.worked = true
    } catch (cause) {
      const failure = asApiError(cause)
      setError(failure)
      look?.(failure)
    } finally {
      setBusy(false)
    }
  }
  return {
    busy, run,
    alert: error && <Failure error={error} />
  }
}

/** An Enter key that is held down presses a button once. Otherwise it would press again each time the button gets the focus back. */
export function pressOnce(event: KeyboardEvent) {
  if (event.repeat && event.key === 'Enter' && event.target instanceof HTMLButtonElement) event.preventDefault()
}

/**
 * A double click acts once. Between its two clicks the answer may have put another button under the pointer: the one that
 * takes the action back, or the same one of the next row.
 */
export function clickOnce(event: MouseEvent) {
  const { clientX: x, clientY: y } = event
  const at = performance.now()
  // A click made by a script has no place. Every press of a key has the same one.
  if (click?.worked && at - click.at < 600 && Math.hypot(x - click.x, y - click.y) < 10 && event.isTrusted) {
    event.preventDefault()
    event.stopPropagation()
  } else click = { at, x, y }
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
  const told = useId()
  const step = asked ? 'Cancel' : first
  const label = (words: string) => name && `${words}: ${name}`
  return <>
    <div className="actions">
      <button className="button ghost small" aria-label={label(step)} aria-expanded={asked} onClick={() => setAsked(!asked)}>{step}</button>
    </div>
    {asked && <div className="pilot-callout">
      <p id={told}>{children}</p>
      <button className="button" aria-label={label(second)} aria-describedby={told} disabled={busy}
        onClick={() => void run(act)}>{second}</button>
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

/**
 * The same for a card of a resident, whose rows are also saved or moved to another list. `changed` says what was done and
 * loads the card again. If the pressed button is gone by then, the focus goes on at the same place in the list, or at
 * these words where no row is left. The next press in the card takes them away.
 */
export function useRows(result: unknown, reload: () => void) {
  const place = useRef<{ list: Element; row: number } | null>(null)
  const line = useRef<HTMLParagraphElement>(null)
  const [said, setSaid] = useState('')
  useEffect(() => {
    if (!said || document.activeElement !== document.body) return
    const { list, row } = place.current ?? {}
    // Neither is there if the server no longer shows the card. The page says why.
    const next = (list?.isConnected && list.children[row!] || line.current) as HTMLElement | null
    next?.focus()
  }, [result, said])
  return {
    press: ({ target }: MouseEvent) => {
      const row = (target as Element).closest('li')
      place.current = row && { list: row.parentElement!, row: [...row.parentElement!.children].indexOf(row) }
      setSaid('')
    },
    changed: (words: string) => { setSaid(words); reload() },
    told: <div role="status">{said && <p ref={line} tabIndex={-1} className="muted small">{said}</p>}</div>
  }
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
 * frame says it when the sign-in has ended. A look without an answer is repeated until there is one, so
 * that a list is right again before someone saves the same thing twice.
 */
export function useKept<T>(load: () => Promise<T>, deps: unknown[] = [], closes = refused) {
  const { result, reload } = useLoad(load, deps)
  const last = useRef<T | undefined>(undefined)
  if (result.state === 'ready') last.current = result.value
  else if (result.state === 'loading' || closes(result.error)) last.current = undefined
  const value = last.current
  useLookAgain(reload, result.state === 'failed' && !closes(result.error) ? 15_000 : null)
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
