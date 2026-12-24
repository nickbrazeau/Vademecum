import { useEffect, useState } from 'react'
import { inChat } from '../lib/host'
import { pilot } from '../lib/pilot'
import { useLoad } from '../lib/useLoad'
import { DirectorDesk } from './DirectorDesk'
import { ResidentDesk } from './ResidentDesk'
import { Pending, SignOut, useAction } from './shared'
import './pilot.css'

function RecordControls() {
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
  return <details className="pilot-details">
    <summary>Export or delete my records</summary>
    <p>Download a copy of your personal learning records. Store it somewhere secure.</p>
    <button className="button" disabled={busy} onClick={() => void run(download)}>Download JSON</button>
    <details className="pilot-details">
      <summary>Delete my workspace</summary>
      <p>Deletion permanently removes your Vademecum learning records and signs you out.
        Your program’s library and your conversations in Claude or ChatGPT remain.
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

export function PilotDesk({ quickFlagShortcut }: { quickFlagShortcut: (event: KeyboardEvent) => boolean }) {
  const { result, reload } = useLoad(pilot.access)
  const [offline, setOffline] = useState(() => !navigator.onLine)
  const chat = inChat()
  useEffect(() => {
    if (chat) return
    const check = () => { if (document.visibilityState === 'visible' && navigator.onLine) reload() }
    const update = () => { setOffline(!navigator.onLine); check() }
    const restore = (event: PageTransitionEvent) => { if (event.persisted) window.location.reload() }
    window.addEventListener('pageshow', restore)
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    window.addEventListener('focus', check)
    const timer = window.setInterval(check, 60_000)
    return () => {
      window.removeEventListener('pageshow', restore)
      window.removeEventListener('online', update)
      window.removeEventListener('offline', update)
      window.removeEventListener('focus', check)
      window.clearInterval(timer)
    }
  }, [chat, reload])
  if (result.state !== 'ready') return <main className="app pilot">
    <h1>Vademecum</h1>
    {result.state === 'failed' && result.error.status === 403 ? <section className="card">
      <h2>Program access required</h2>
      <p>Ask your program to verify your enrollment and access dates.</p>
      <button className="button primary" onClick={reload}>Check access</button>
    </section> : <Pending result={result} reload={reload} />}
    {result.state === 'failed' && <SignOut />}
  </main>
  const access = result.value
  return <div className="app pilot">
    {offline && <p role="status" className="offline">You’re offline. Reconnect to check for changes and save your work.</p>}
    {access.role === 'resident' ? <ResidentDesk access={access} quickFlagShortcut={quickFlagShortcut} />
      : access.role === 'director' && !chat ? <DirectorDesk access={access} />
      : <main id="main"><p>Open the browser desk to manage your program.</p></main>}
    <footer className="footer">
      {access.role === 'resident' && !chat && <RecordControls />}
      {access.access_ends_at && <p className="small muted">Access ends {new Date(access.access_ends_at).toLocaleString()}.</p>}
      <p className="small muted">For education only. Use clinical judgment, current institutional guidance and appropriate specialist consultation.</p>
      <p className="small muted">Vademecum stores learning records separately for each resident. What Claude or ChatGPT reads here becomes part of that conversation, under the terms of your own account.</p>
    </footer>
  </div>
}
