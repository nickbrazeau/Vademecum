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

/** True while the line of the frame says why nobody answers. It speaks for every card. */
export const Unanswered = createContext(false)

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
  return <p role="alert" tabIndex={-1} className="failure">{error.status === 401 ? <SignInAgain /> : problem(error)}</p>
}

/** The last click, what it hit and whether it started an action that worked. One for the whole page, because each row of a list has its own. */
let click: { at: number; x: number; y: number; on: Element; worked?: boolean } | undefined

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
  const here = useRef(true)
  useEffect(() => { here.current = true; return () => { here.current = false } }, [])
  /** `next` leads on to another page. Not when the answer comes late and the person has already gone to one. */
  async function run<T>(task: () => Promise<T>, next?: (done: T) => void) {
    if (busy) return
    const started = click
    pressed.current = document.activeElement
    setBusy(true)
    setError(null)
    try {
      const done = await task()
      if (started) started.worked = true
      if (here.current) next?.(done)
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

/** Whether the last click would still hit the same thing. Not if it opened a page or a box, or the list has moved. */
function stillThere({ x, y, on }: NonNullable<typeof click>) {
  const hit = document.elementFromPoint(x, y)
  return on.contains(hit) || !!hit?.contains(on)
}

/**
 * A double click acts once. Between its two clicks another button may have come under the pointer: the one that takes the
 * action back, the same one of the next row, or one on the page that the first click opened.
 */
export function clickOnce(event: MouseEvent) {
  const { clientX: x, clientY: y } = event
  const at = performance.now()
  // The words of a label pass their click on to its field at once. Together they are one thing.
  const on = (event.target as Element).closest('label') ?? event.target as Element
  // A click made by a script has no place. Nor does a press of a key, so there the button has to be the same.
  const again = click && event.isTrusted && at - click.at < 600 && (event.detail === 0 ? click.worked && on === click.on
    : Math.hypot(x - click.x, y - click.y) < 10 && (click.worked || !stillThere(click)))
  if (again) {
    event.preventDefault()
    event.stopPropagation()
  } else click = { at, x, y, on }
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

/**
 * The same for a list that loses a row, and the button in it, once the row was dealt with. After the last row it is the
 * heading. `dealt` is called before the list is loaded again, also after a failure. A row that is still there then moves nothing.
 */
export function useNextRow(result: unknown) {
  const heading = useRef<HTMLHeadingElement>(null)
  const rows = useRef<HTMLUListElement>(null)
  const last = useRef<{ row?: Element; at: number }>({ at: 0 })
  useEffect(() => {
    const { row, at } = last.current
    last.current = { at }
    if (!row || row.isConnected || document.activeElement !== document.body) return
    const next = (rows.current?.children[at] ?? heading.current) as HTMLElement | null
    next?.focus()
  }, [result])
  const dealt = (at: number) => { last.current = { row: rows.current?.children[at], at } }
  return { heading, rows, dealt }
}

/**
 * The same for a card of a resident, whose rows are also saved or moved to another list. `changed` says what was done and
 * loads the card again. If the pressed button is gone by then, the focus goes on at the same place in the list, or at
 * these words where no row is left. The next press in the card takes them away.
 *
 * After a failure there are no words, only the look: the work may be done although its reply was lost. If the row is gone
 * then, and the reason with it, the card gives the reason.
 */
export function useRows(result: unknown, reload: () => void) {
  const place = useRef<{ on: Element; list?: Element | null; row: number } | null>(null)
  const line = useRef<HTMLDivElement>(null)
  const shown = useRef(result)
  shown.current = result
  // What was shown when something was changed in this card. Only the next answer moves the focus, and nothing in another card does.
  const before = useRef<{ result: unknown; failure?: ApiError } | null>(null)
  const [said, setSaid] = useState('')
  const [lost, setLost] = useState<ApiError | null>(null)
  useEffect(() => {
    if (!before.current) return
    const { result: old, failure } = before.current
    const { on, list, row } = place.current ?? {}
    const alert = line.current?.closest('section')?.querySelector('[role="alert"]')
    if (old !== result) {
      if (failure && !alert && lost !== failure) return setLost(failure)  // And once more with the reason in place.
      before.current = null
    }
    // After a failure this answer may come much later. It moves nothing if what was pressed is still there.
    if (document.activeElement !== document.body || failure && on?.isConnected) return
    // None of them is there if the server no longer shows the card. The page says why.
    const next = (list?.isConnected && list.children[row!] || line.current?.firstElementChild || alert) as HTMLElement | null
    next?.focus()
  }, [result, said, lost])
  return {
    press: ({ target }: MouseEvent) => {
      const on = target as Element
      const row = on.closest('li')
      const list = row?.parentElement
      place.current = { on, list, row: list ? [...list.children].indexOf(row!) : -1 }
      setSaid('')
      setLost(null)
    },
    changed: (words: string, failure?: ApiError) => {
      before.current = { result: shown.current, failure }
      setSaid(words)
      reload()
    },
    told: <>
      <div role="status" ref={line}>{said && <p tabIndex={-1} className="muted small">{said}</p>}</div>
      {lost && <Failure error={lost} />}
    </>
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

/** Whether an action that failed gives this reason already. A closed box keeps its own, which nobody sees. */
const given = (reason: string) => [...document.querySelectorAll('[role="alert"]')]
  .some(alert => alert.textContent === reason && !alert.closest('dialog:not([open])'))

/**
 * Load something and keep it on the page when a later look gets no answer. A refusal takes it away.
 *
 * `pending` stands in for a first answer that is missing. Later it only says that a look failed, unless the
 * action before it or the frame says so. The frame also says it when the sign-in has ended. A look without an
 * answer is repeated until there is one, so that a list is right again before someone saves the same thing twice.
 */
export function useKept<T>(load: () => Promise<T>, deps: unknown[] = [], closes = refused) {
  const { result, reload } = useLoad(load, deps)
  const last = useRef<T | undefined>(undefined)
  if (result.state === 'ready') last.current = result.value
  else if (result.state === 'loading' || closes(result.error)) last.current = undefined
  const value = last.current
  const failed = result.state === 'failed' && !closes(result.error)
  useLookAgain(reload, failed ? 15_000 : null)
  // What failed under that line was told. Once the frame gets an answer, the card looks again at once and does not
  // say the opposite meanwhile.
  const above = useContext(Unanswered)
  const told = useRef<unknown>(null)
  if (above) told.current = result
  useEffect(() => { if (failed && !above) reload() }, [above])
  const pending = result.state === 'ready' ? null : value === undefined ? <Pending result={result} reload={reload} />
    : result.state === 'failed' && result !== told.current && result.error.status !== 401 && !given(problem(result.error))
      && <p role="status" className="failure small">{problem(result.error)}</p>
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
