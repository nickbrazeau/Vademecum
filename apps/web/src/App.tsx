/**
 * The shell: a header, five sections, and flag capture that is always one
 * action away.
 */

import { useCallback, useEffect, useState } from 'react'
import { AddSourceDialog } from './components/AddSourceDialog'
import { Mark } from './components/Mark'
import { Nav } from './components/Nav'
import { QuickFlagDialog } from './components/QuickFlagDialog'
import { api } from './lib/api'
import { inChat, onToolResult } from './lib/host'
import { freshAddress, newerBuild as servedNewerBuild, reloadTarget, typedSomething } from './lib/updateCheck'
import { FIXED_ROUTES, ROUTES, isRouteName, useRoute } from './lib/router'
import { Foundation } from './pages/Foundation'
import { Notes } from './pages/Notes'
import { Encyclopedia } from './pages/Encyclopedia'
import { Experimental } from './pages/Experimental'
import { openFlashcardsLater } from './lib/pageLink'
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
  settings: 'Settings'
} as const

/** The tabs in the owner's order; a tab the order does not name keeps its catalogue place. */
export function inOrder<T extends { name: string }>(routes: T[], order: string[]): T[] {
  if (order.length === 0) return routes
  const rank = (name: string) => {
    const at = order.indexOf(name)
    return at === -1 ? order.length + routes.findIndex((route) => route.name === name) : at
  }
  return [...routes].sort((a, b) => rank(a.name) - rank(b.name))
}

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
  // Behind the gateway (ADR 0011) the web app belongs to one learner among many:
  // there is a sign-out, and no Model page, because there is no model
  // connection of the learner's own to show. Until health answers, and on the
  // owner's Mac, nothing changes.
  const [behindGateway, setBehindGateway] = useState(false)
  // Source: the owner's computer, where the source folder is (not the cloud copy).
  const [sourceComputer, setSourceComputer] = useState(false)
  // In host mode the assistant in the conversation is the model: there is
  // no connection of this machine's own to show (ADR 0009).
  const [hostMode, setHostMode] = useState(false)
  // The tabs the owner chose to see (ADR 0024). Until preferences answer,
  // every tab shows; a tab hidden here is still reachable by its address.
  const [visibleTabs, setVisibleTabs] = useState<string[] | null>(null)
  const [tabOrder, setTabOrder] = useState<string[]>([])
  const applyPreferences = useCallback((preferences: { visible_tabs: string[]; order: string[] }) => {
    setVisibleTabs(preferences.visible_tabs)
    setTabOrder(preferences.order)
  }, [])

  useEffect(() => {
    let cancelled = false
    api
      .preferences()
      .then((preferences) => {
        if (!cancelled) applyPreferences(preferences)
      })
      .catch(() => {
        /* no preference is every tab */
      })
    return () => {
      cancelled = true
    }
  }, [])
  // Inside a conversation (ADR 0014) there is no Model page either: the
  // assistant on the other side of the frame is the model, and a sign-in code
  // must never pass through a chat host.
  const compact = inChat()

  useEffect(() => {
    let cancelled = false
    api
      .health()
      .then((health) => {
        if (!cancelled) {
          setBehindGateway(health.tenancy === 'multi' || health.behind_gateway === true)
          setSourceComputer(health.tenancy !== 'multi' && health.behind_gateway !== true)
          setHostMode(health.model_mode === 'host')
        }
      })
      .catch(() => {
        /* the pages report their own failures; the shell stays as it is */
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Inside a conversation, the tool that opened the dashboard may say which
  // page: open_vademecum(view="tutor") lands on the Tutor.
  useEffect(() => {
    if (!compact) return undefined
    return onToolResult((result) => {
      const view = (result as { view?: unknown } | null)?.view
      if (view === 'flashcards') {
        // Flashcards live inside the Tutor now (feedback of 16 October).
        openFlashcardsLater()
        navigate('tutor')
      } else if (isRouteName(view)) navigate(view)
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
          routes={inOrder(ROUTES, tabOrder).filter(
            (entry) =>
              // No preference, or a malformed one, is every tab: the server never answers fewer than the fixed two.
              (visibleTabs === null || visibleTabs.length === 0 || FIXED_ROUTES.includes(entry.name) || visibleTabs.includes(entry.name))
          )}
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
        {route === 'settings' ? <Settings onSaved={applyPreferences} showModel={!behindGateway && !compact && !hostMode} /> : null}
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
