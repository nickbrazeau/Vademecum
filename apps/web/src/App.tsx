/** Resolve the service profile before mounting a desk or reading any personal state. */

import { useCallback, useEffect, useState } from 'react'
import { AddSourceDialog } from './components/AddSourceDialog'
import { ArXive } from './pages/ArXive'
import { Mark } from './components/Mark'
import { Nav } from './components/Nav'
import { NewerBuild } from './components/NewerBuild'
import { QuickFlagDialog } from './components/QuickFlagDialog'
import { api } from './lib/api'
import type { Health, Preferences } from './lib/types'
import { useLoad } from './lib/useLoad'
import { PilotDesk } from './pilot/PilotDesk'
import { Pending } from './pilot/shared'
import { inChat, onToolResult } from './lib/host'
import { typedSomething } from './lib/updateCheck'
import { openFlashcardsLater } from './lib/pageLink'
import { ROUTES, isRouteName, personalRoutes, useRoute } from './lib/router'
import { Foundation } from './pages/Foundation'
import { Notes } from './pages/Notes'
import { Encyclopedia } from './pages/Encyclopedia'
import { Experimental } from './pages/Experimental'
import { ImprovementMap } from './pages/ImprovementMap'
import { Podcasts } from './pages/Podcasts'
import { Settings, type PersonalSettings } from './pages/Settings'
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
  // Which copy this is, is not known yet. The words have to fit every one of them.
  if (result.state === 'failed') return <main className="app"><h1>Vademecum</h1><Pending result={result} reload={reload} /></main>
  if (result.value?.pilot_enabled) return <PilotDesk quickFlagShortcut={isQuickFlagShortcut} />
  if (result.value?.tenancy === 'single') return <PersonalWorkspace health={result.value} />
  if (result.value?.tenancy === 'multi') return <WorkspaceApp health={result.value} />
  return (
    <main className="app">
      <h1>Vademecum</h1>
      <p role="alert">We couldn’t identify this workspace. Check the connection and try again.</p>
      <button className="button" onClick={reload}>Try again</button>
    </main>
  )
}

function PersonalWorkspace({ health }: { health: Health }) {
  const { result, reload } = useLoad(api.preferences)
  const [saved, setSaved] = useState<Preferences>()
  const personal: PersonalSettings = {
    result: saved ? { state: 'ready', value: saved } : result,
    reload,
    onSaved: setSaved
  }
  return <WorkspaceApp health={health} personal={personal} />
}

function WorkspaceApp({ health, personal }: { health: Health; personal?: PersonalSettings }) {
  const [address, navigate] = useRoute()
  const route = address === 'sign-in' || (!personal && !ROUTES.some(item => item.name === address)) ? 'today' : address
  const [tutorKey, setTutorKey] = useState(0)
  const [flagOpen, setFlagOpen] = useState(false)
  const [sourceOpen, setSourceOpen] = useState(false)
  const [reloadToken, setReloadToken] = useState(0)
  const [online, setOnline] = useState(() => navigator.onLine)
  const behindGateway = health.tenancy === 'multi' || health.behind_gateway === true
  const isPersonal = personal !== undefined
  const sourceComputer = isPersonal && !behindGateway && !inChat()
  // Inside a conversation (ADR 0014) there is no Model page either: the
  // assistant on the other side of the frame is the model, and a sign-in code
  // must never pass through a chat host.
  const compact = inChat()

  // Older personal assistants still open Foundation by its former names.
  useEffect(() => {
    if (!compact) return undefined
    return onToolResult((result) => {
      const view = (result as { view?: unknown } | null)?.view
      if (isPersonal && (view === 'sources' || view === 'construction')) navigate('foundation')
      else if (isPersonal && view === 'flashcards') {
        openFlashcardsLater()
        setTutorKey(value => value + 1)
        navigate('tutor')
      } else if (isRouteName(view)) navigate(view)
    })
  }, [compact, navigate, isPersonal])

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
    <div className={personal ? 'app personal' : 'app'}>
      <NewerBuild busy={typedSomething} />
      <header className="header">
        <div className="header-row">
          <h1 className="brand">
            <Mark />
            <span>Vademecum</span>{' '}
            {personal && <span className="personal-label">Personal</span>}
          </h1>
          {/* Beside Flag a gap, on Source only: sources are added where the source folder is
              (feedback of 12 October). Not shown until the shell knows which copy this is. */}
          {sourceComputer ? (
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
          routes={personal ? personalRoutes(personal.result.state === 'ready' ? personal.result.value : undefined) : ROUTES}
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
        {route === 'tutor' ? <Tutor key={tutorKey} onNavigate={navigate} /> : null}
        {route === 'foundation' ? <Foundation local={sourceComputer} /> : null}
        {route === 'map' ? <ImprovementMap reloadToken={reloadToken} onNavigate={navigate} /> : null}
        {route === 'encyclopedia' ? <Encyclopedia /> : null}
        {route === 'experimental' ? <Experimental /> : null}
        {route === 'podcasts' ? <Podcasts onNavigate={navigate} /> : null}
        {route === 'notes' ? <Notes /> : null}
        {route === 'settings' ? <Settings personal={personal} local={sourceComputer} model={health.model_mode} /> : null}
        {route === 'arxive' ? <ArXive /> : null}
      </main>

      <footer className="footer">
        <p className="muted small">
          A personal tutor and learning workspace, augmented by AI. Educational only — not a substitute
          for clinical judgment.
        </p>
      </footer>

      <QuickFlagDialog open={flagOpen} onClose={() => setFlagOpen(false)} onSaved={onSaved} />
      {sourceComputer ? <AddSourceDialog open={sourceOpen} onClose={() => setSourceOpen(false)} onPhone={false} /> : null}
    </div>
  )
}
