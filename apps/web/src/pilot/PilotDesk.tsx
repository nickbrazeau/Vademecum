import { useEffect, useState } from 'react'
import { NewerBuild } from '../components/NewerBuild'
import { SIGNED_OUT, type ApiError, type WhomToAsk } from '../lib/api'
import { dayLabel } from '../lib/format'
import { inChat } from '../lib/host'
import { contactAddress, pilot, type Access } from '../lib/pilot'
import { unsaved, watchFields } from '../lib/unsaved'
import { DirectorDesk } from './DirectorDesk'
import { SignIn } from './SignIn'
import { ResidentDesk } from './ResidentDesk'
import { Hosted, InBrowser, Masthead, SignInAgain, SignOut, SignedOut, Unanswered, clickOnce, pressOnce, problem, refused, useAction, useKept, useLookAgain } from './shared'
import './pilot.css'

/** Only this closes an open desk. A check without an answer leaves everything on the page. */
const turnedAway = (error: ApiError) => error.status === 403 && refused(error)

/** Why the server does not let someone in, in its own words, and whom to ask about it. */
function NotLetIn({ error, reload }: { error: ApiError; reload: () => void }) {
  const elsewhere = inChat() && ['browser_only', 'access_ended'].includes(error.code)
  return <>
    <section className="card" role="alert">
      {elsewhere ? <InBrowser>{problem(error)}</InBrowser> : <>
        <p>{problem(error)}</p>
        <button className="button" onClick={reload}>Check again</button>
      </>}
    </section>
    {!inChat() && <About access={error.about} />}
  </>
}

function save(name: string, content: Blob) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(content)
  link.download = name
  try {
    link.click()
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  }
}

/** The server wants exactly these words. A phone may add a capital letter or a space, and some people type the marks around them. */
const CONFIRMATION = 'delete everything'
const confirms = (typed: string) => typed.replace(/["“”]/g, '').trim().toLowerCase() === CONFIRMATION

function RecordControls({ open }: { open?: boolean }) {
  const [confirm, setConfirm] = useState('')
  const { run, busy, alert } = useAction()
  // The normal request path binds both downloads to this tab's signed-in resident.
  const page = async () => save('vademecum.html', await pilot.recordsPage())
  const data = async () =>
    save('vademecum.json', new Blob([JSON.stringify(await pilot.exportRecords(), null, 2)], { type: 'application/json' }))
  return <details className="pilot-details" open={open}>
    <summary>Export or delete my records</summary>
    <p>Download a copy of your personal learning records. Store it somewhere secure.</p>
    <p className="pilot-row">
      <button className="button" disabled={busy} onClick={() => void run(page)}>Download as a page</button> To read, print and keep.
    </p>
    <p className="pilot-row">
      <button className="button" disabled={busy} onClick={() => void run(data)}>Download as a data file</button> For use in another program.
    </p>
    <details className="pilot-details">
      <summary>Delete my workspace</summary>
      <p>Deletion permanently removes your Vademecum learning records and signs you out.
        Your sign-in, your program’s library and your conversations with an assistant remain.
        Your program’s backups may hold a copy for a few weeks more.</p>
      <label className="field"><span>Type “delete everything” to confirm</span>
        <input autoComplete="off" autoCapitalize="none" value={confirm} onChange={event => setConfirm(event.target.value)} />
      </label>
      <button className="button" disabled={busy || !confirms(confirm)} onClick={() =>
        void run(async () => { await pilot.removeWorkspace(CONFIRMATION); window.location.replace('/login') })}>
        Permanently delete my records
      </button>
    </details>
    {alert}
  </details>
}

/** What is kept, the terms and whom to ask. What the program has not set is not shown. Each opens beside the desk. */
function About({ access: { contact, terms } }: { access: WhomToAsk }) {
  const address = contact && contactAddress(contact)
  return <p className="pilot-row small">
    <a href="/what-is-kept" target="_blank" rel="noopener noreferrer">What is kept here, and who can open it</a>
    {terms && <a href={terms} target="_blank" rel="noopener noreferrer">Terms</a>}
    {contact && <span>Questions? Ask {address
      ? <a href={address} target={/^https/.test(address) ? '_blank' : undefined} rel="noopener noreferrer">{contact}</a> : contact}</span>}
  </p>
}

/** What is left for a resident once their last day has passed. */
function Ended({ access }: { access: Access }) {
  return <>
    <header className="header"><Masthead access={access} /></header>
    <main id="main"><section className="card">
      <p role="alert">Your access has ended. You can still download or delete your records.</p>
      <RecordControls open />
    </section></main>
  </>
}

export function PilotDesk({ quickFlagShortcut }: { quickFlagShortcut: (event: KeyboardEvent) => boolean }) {
  const { value: access, result, pending, reload } = useKept(pilot.access, [], turnedAway)
  const [offline, setOffline] = useState(() => !navigator.onLine)
  const [signIn, setSignIn] = useState(false)
  const chat = inChat()
  const failed = result.state === 'failed'
  const signedOut = failed && result.error.status === 401
  useLookAgain(reload, 60_000)
  useEffect(watchFields, [])
  useEffect(() => {
    if (chat) return
    const update = () => { setOffline(!navigator.onLine); reload() }
    const restore = (event: PageTransitionEvent) => { if (event.persisted) window.location.reload() }
    window.addEventListener('pageshow', restore)
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    window.addEventListener(SIGNED_OUT, reload)
    return () => {
      window.removeEventListener('pageshow', restore)
      window.removeEventListener('online', update)
      window.removeEventListener('offline', update)
      window.removeEventListener(SIGNED_OUT, reload)
    }
  }, [chat, reload])
  if (!access) {
    // Whoever is not let in can still look after their own sign-in. Once open, it stays when a later look gets no answer.
    const closed = failed && turnedAway(result.error)
    return <main className="app pilot stack">
      <h1>Vademecum</h1>
      {closed ? <NotLetIn error={result.error} reload={reload} /> : pending}
      {failed && <div className="pilot-row"><SignOut signIn={closed ? () => setSignIn(true) : undefined} /></div>}
      {signIn && <SignIn />}
    </main>
  }
  const resident = access.role === 'resident' && !access.ended
  const lasts = access.last_day && !access.ended && `Your access lasts through ${dayLabel(access.last_day)}.`
  const line = signedOut ? <SignInAgain />
    : offline ? 'You’re offline. Everything on this page stays here. Reconnect to save your work.'
      : failed && 'Vademecum is not answering right now. Everything on this page stays here.'
  return <Hosted.Provider value={true}><SignedOut.Provider value={signedOut}><Unanswered.Provider value={!!line}><div className="app pilot" onKeyDown={pressOnce} onClickCapture={clickOnce}>
    {!chat && <a className="button small pilot-skip" href="#main">Skip to content</a>}
    <NewerBuild busy={unsaved}> Reload when you are done here.</NewerBuild>
    <div aria-live="polite" className="pilot-line">{line && <p className="offline">{line}</p>}</div>
    {access.ended ? <Ended access={access} />
      : resident ? <ResidentDesk access={access} quickFlagShortcut={quickFlagShortcut} />
      : chat ? <main id="main"><InBrowser>Open the browser desk to manage your program.</InBrowser></main>
      : <DirectorDesk access={access} reload={reload} />}
    <footer className="footer">
      {resident && !chat && <RecordControls />}
      {lasts && <div className="small muted">{resident && chat
        ? <InBrowser>{lasts} After that you can still download or delete your records in your browser.</InBrowser>
        : <p>{lasts}{resident && ' After that you can still download or delete your records.'}</p>}</div>}
      <p className="small muted">For education only. Use clinical judgment, current institutional guidance and appropriate specialist consultation.</p>
      <p className="small muted">Vademecum stores learning records separately for each resident. What your assistant reads here becomes part of your conversation with it, under the terms of your own account.</p>
      {!chat && <About access={access} />}
    </footer>
  </div></Unanswered.Provider></SignedOut.Provider></Hosted.Provider>
}
