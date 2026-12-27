import { useEffect, useState } from 'react'
import { NewerBuild } from '../components/NewerBuild'
import { SIGNED_OUT, type ApiError } from '../lib/api'
import { dateLabel } from '../lib/format'
import { inChat } from '../lib/host'
import { pilot, type Access } from '../lib/pilot'
import { unsaved, watchFields } from '../lib/unsaved'
import { DirectorDesk } from './DirectorDesk'
import { ResidentDesk } from './ResidentDesk'
import { Hosted, InBrowser, Masthead, SignInAgain, SignOut, SignedOut, problem, useAction, useKept, useLookAgain } from './shared'
import './pilot.css'

/** Why the server does not let someone in, in its own words. */
function NotLetIn({ error, reload }: { error: ApiError; reload: () => void }) {
  const elsewhere = inChat() && ['browser_only', 'access_ended'].includes(error.code)
  return <section className="card" role="alert">
    {elsewhere ? <InBrowser>{problem(error)}</InBrowser> : <>
      <p>{problem(error)}</p>
      <button className="button" onClick={reload}>Check again</button>
    </>}
  </section>
}

function RecordControls({ open }: { open?: boolean }) {
  const [confirm, setConfirm] = useState('')
  const { run, busy, alert } = useAction()
  async function download() {
    // The normal request path binds the export to this tab's signed-in resident.
    const records = await pilot.exportRecords()
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([JSON.stringify(records, null, 2)], { type: 'application/json' }))
    link.download = 'vademecum.json'
    try {
      link.click()
    } finally {
      window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
    }
  }
  return <details className="pilot-details" open={open}>
    <summary>Export or delete my records</summary>
    <p>Download a copy of your personal learning records. Store it somewhere secure.</p>
    <button className="button" disabled={busy} onClick={() => void run(download)}>Download JSON</button>
    <details className="pilot-details">
      <summary>Delete my workspace</summary>
      <p>Deletion permanently removes your Vademecum learning records and signs you out.
        Your program’s library and your conversations with an assistant remain.
        Your program’s backups may hold a copy for a few weeks more.</p>
      <label className="field"><span>Type “delete everything” to confirm</span>
        <input autoComplete="off" value={confirm} onChange={event => setConfirm(event.target.value)} />
      </label>
      <button className="button" disabled={busy || confirm !== 'delete everything'} onClick={() =>
        void run(async () => { await pilot.removeWorkspace(confirm); window.location.replace('/login') })}>
        Permanently delete my records
      </button>
    </details>
    {alert}
  </details>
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
  // Only the server's refusal closes an open desk. A check without an answer leaves everything on the page.
  const { value: access, result, pending, reload } = useKept(pilot.access, [], error => error.status === 403)
  const [offline, setOffline] = useState(() => !navigator.onLine)
  const chat = inChat()
  const failed = result.state === 'failed'
  const signedOut = failed && result.error.status === 401
  useLookAgain(reload, failed && access ? 15_000 : 60_000)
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
  if (!access) return <main className="app pilot">
    <h1>Vademecum</h1>
    {failed && result.error.status === 403 ? <NotLetIn error={result.error} reload={reload} /> : pending}
    {failed && <SignOut />}
  </main>
  const resident = access.role === 'resident' && !access.ended
  const lasts = access.access_ends_at && !access.ended && `Access ends ${dateLabel(access.access_ends_at)}.`
  const line = signedOut ? <SignInAgain />
    : offline ? 'You’re offline. Everything on this page stays here. Reconnect to save your work.'
      : failed && 'Vademecum is not answering right now. Everything on this page stays here.'
  return <Hosted.Provider value={true}><SignedOut.Provider value={signedOut}><div className="app pilot">
    {!chat && <a className="button small pilot-skip" href="#main">Skip to content</a>}
    <NewerBuild busy={unsaved}> Reload when you are done here.</NewerBuild>
    <div role="status" className="pilot-line">{line && <p className="offline">{line}</p>}</div>
    {access.ended ? <Ended access={access} />
      : resident ? <ResidentDesk access={access} quickFlagShortcut={quickFlagShortcut} />
      : chat ? <main id="main"><InBrowser>Open the browser desk to manage your program.</InBrowser></main>
      : <DirectorDesk access={access} />}
    <footer className="footer">
      {resident && !chat && <RecordControls />}
      {lasts && <div className="small muted">{resident && chat
        ? <InBrowser>{lasts} Open Vademecum in your browser to download your records before then.</InBrowser>
        : <p>{lasts}{resident && ' Download your records before then.'}</p>}</div>}
      <p className="small muted">For education only. Use clinical judgment, current institutional guidance and appropriate specialist consultation.</p>
      <p className="small muted">Vademecum stores learning records separately for each resident. What your assistant reads here becomes part of your conversation with it, under the terms of your own account.</p>
    </footer>
  </div></SignedOut.Provider></Hosted.Provider>
}
