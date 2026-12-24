/**
 * The shell: the active pilot desk and flag capture that is always one action
 * away. Retired pages remain outside the shell until their replacement flows
 * are ready.
 */

import { useCallback, useEffect, useState } from 'react'
import { AddSourceDialog } from './components/AddSourceDialog'
import { ArXive } from './pages/ArXive'
import { Mark } from './components/Mark'
import { Nav } from './components/Nav'
import { QuickFlagDialog } from './components/QuickFlagDialog'
import { api } from './lib/api'
import type { Health } from './lib/types'
import { useLoad } from './lib/useLoad'
import { Unavailable } from './components/Unavailable'
import { PilotDesk } from './pilot/PilotDesk'
import { inChat, onToolResult } from './lib/host'
import { freshAddress, newerBuild as servedNewerBuild, reloadTarget, typedSomething } from './lib/updateCheck'
import { ROUTES, isRouteName, useRoute } from './lib/router'
import { Foundation } from './pages/Foundation'
import { Notes } from './pages/Notes'
import { Encyclopedia } from './pages/Encyclopedia'
import { Experimental } from './pages/Experimental'
import { ImprovementMap } from './pages/ImprovementMap'
import { Podcasts } from './pages/Podcasts'
import { Settings } from './pages/Settings'
import { Today } from './pages/Today'
import { Tutor } from './pages/Tutor'

const TITLES = {
  today: 'Today',
  tutor: 'Tutor',
  encyclopedia: 'Encyclopedia',
  foundation: 'Foundation',
  map: 'Improvement Map',
  podcasts: 'Podcast',
  notes: 'Notes',
  experimental: 'Experimental',
  settings: 'Settings',
  arxive: 'ArXive'
} as const

/** ⌘K on macOS, Ctrl-K everywhere else. One keystroke, from anywhere. */
export function isQuickFlagShortcut(event: {
  key: string
  metaKey: boolean
  ctrlKey: boolean
  altKey: boolean
}): boolean {
  return (event.metaKey || event.ctrlKey) && !event.altKey && event.key.toLowerCase() === 'k'
}

export function App() {
  // Resolve the deployment before mounting a page or reading a personal draft.
  const { result, reload } = useLoad(api.health)
  if (result.state === 'loading') return <main className="app" role="status">Opening Vademecum…</main>
  if (result.state === 'failed') return <main className="app"><Unavailable error={result.error} onRetry={reload} /></main>
  if (result.value.pilot_enabled) return <PilotDesk quickFlagShortcut={isQuickFlagShortcut} />
  return <CompatibilityApp health={result.value} />
}

function CompatibilityApp({ health }: { health: Health }) {
  const [route, navigate] = useRoute()
  const [flagOpen, setFlagOpen] = useState(false)
  const [sourceOpen, setSourceOpen] = useState(false)
  // A tab left open across an update keeps the old app while its data comes from the new
  // server (feedback of 6 October): look for a newer build on return and every ten minutes.
  const [newerBuild, setNewerBuild] = useState(false)
  useEffect(() => {
    if (inChat()) return undefined
    // Coming back to the app with a newer build served, it reloads itself at once, unless
    // something typed would be lost; then it offers the reload (feedback of 8 October).
    // At most one look a minute: focus comes and goes (a microphone prompt, a dialog), and
    // each look is a request to the server.
    let lastLook = 0
    const look = (returning: boolean) => {
      if (Date.now() - lastLook < 60_000) return
      lastLook = Date.now()
      void servedNewerBuild().then((served) => {
        if (served === null) return
        const target = returning && !typedSomething() ? reloadTarget(served) : null
        if (target !== null) window.location.replace(target)
        else setNewerBuild(true)
      })
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') look(true)
    }
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('focus', onVisible)
    const first = window.setTimeout(() => look(true), 3000)
    const timer = window.setInterval(() => look(document.visibilityState !== 'visible'), 10 * 60 * 1000)
    return () => {
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('focus', onVisible)
      window.clearTimeout(first)
      window.clearInterval(timer)
    }
  }, [])
  const [reloadToken, setReloadToken] = useState(0)
  const [online, setOnline] = useState(() => navigator.onLine)
  const behindGateway = health.tenancy === 'multi' || health.behind_gateway === true
  const sourceComputer = !behindGateway
  const hostMode = health.model_mode === 'host'
  // Inside a conversation (ADR 0014) there is no Model page either: the
  // assistant on the other side of the frame is the model, and a sign-in code
  // must never pass through a chat host.
  const compact = inChat()

  // Inside a conversation, only active pilot views may change the desk.
  useEffect(() => {
    if (!compact) return undefined
    return onToolResult((result) => {
      const view = (result as { view?: unknown } | null)?.view
      if (isRouteName(view)) navigate(view)
    })
  }, [compact, navigate])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!isQuickFlagShortcut(event)) return
      // Capture must work while typing in a field, so this deliberately does
      // not exempt inputs.
      event.preventDefault()
      setFlagOpen(true)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  useEffect(() => {
    const update = () => setOnline(navigator.onLine)
    window.addEventListener('online', update)
    window.addEventListener('offline', update)
    return () => {
      window.removeEventListener('online', update)
      window.removeEventListener('offline', update)
    }
  }, [])

  const onSaved = useCallback(() => setReloadToken((value) => value + 1), [])

  return (
    <div className="app">
      {newerBuild ? (
        <div className="update-banner" role="status">
          <span>A newer Vademecum is ready.</span>
          <button type="button" className="button small primary" onClick={() => window.location.replace(freshAddress())}>
            Reload
          </button>
        </div>
      ) : null}
      <header className="header">
        <div className="header-row">
          <h1 className="brand">
            <Mark />
            <span>Vademecum</span>
          </h1>
          {/* Beside Flag a gap, on Source only: sources are added where the source folder is
              (feedback of 12 October). Not shown until the shell knows which copy this is. */}
          {!inChat() && sourceComputer ? (
            <button type="button" className="button add-source-button" onClick={() => setSourceOpen(true)}>
              Add source
            </button>
          ) : null}
          <button
            type="button"
            className="button primary flag-button"
            onClick={() => setFlagOpen(true)}
          >
            Flag a gap
            <kbd aria-hidden="true">⌘K</kbd>
          </button>
          {behindGateway ? (
            // A plain form to the gateway: the session is an HttpOnly cookie
            // this script cannot see, so signing out is the server's act.
            <form method="post" action="/logout" className="sign-out">
              <button type="submit" className="button">
                Sign out
              </button>
            </form>
          ) : null}
        </div>
        <Nav
          route={route}
          onNavigate={navigate}
          routes={ROUTES}
        />
        {online || compact ? null : (
          <p className="offline" role="status">
            This device is offline. The app shell is showing from the local cache; your saved work
            is on Source and is untouched.
          </p>
        )}
      </header>

      <main id="main">
        <h2 className="visually-hidden">{TITLES[route]}</h2>
        {route === 'today' ? <Today reloadToken={reloadToken} onNavigate={navigate} /> : null}
        {route === 'tutor' ? <Tutor onNavigate={navigate} /> : null}
        {route === 'foundation' ? <Foundation /> : null}
        {route === 'map' ? <ImprovementMap reloadToken={reloadToken} onNavigate={navigate} /> : null}
        {route === 'encyclopedia' ? <Encyclopedia /> : null}
        {route === 'experimental' ? <Experimental /> : null}
        {route === 'podcasts' ? <Podcasts onNavigate={navigate} /> : null}
        {route === 'notes' ? <Notes /> : null}
        {route === 'settings' ? <Settings /> : null}
        {route === 'arxive' ? <ArXive /> : null}
      </main>

      <footer className="footer">
        <p className="muted small">
          A personal tutor and learning workspace, augmented by AI. Educational only — not a substitute
          for clinical judgment.
        </p>
      </footer>

      <QuickFlagDialog open={flagOpen} onClose={() => setFlagOpen(false)} onSaved={onSaved} />
      {sourceComputer ? <AddSourceDialog open={sourceOpen} onClose={() => setSourceOpen(false)} onPhone={hostMode} /> : null}
    </div>
  )
}
