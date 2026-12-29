import { useCallback, useEffect, useRef, useState } from 'react'
import { LiteratureSettings } from '../components/LiteratureSettings'
import { Nav } from '../components/Nav'
import { QuickFlagDialog } from '../components/QuickFlagDialog'
import { keys } from '../lib/format'
import { inChat, onToolResult } from '../lib/host'
import type { Access } from '../lib/pilot'
import { ROUTES, SIGN_IN, useRoute, type RouteName } from '../lib/router'
import type { Flag } from '../lib/types'
import { ArXive } from '../pages/ArXive'
import { SavedGap, useBundleRequests } from './BundleRequest'
import { ConnectAssistant } from './ConnectAssistant'
import { Improvement } from './Improvement'
import { LearningProfile } from './LearningProfile'
import { SignIn } from './SignIn'
import { Today } from './Today'
import { Tutor, type PastGap } from './Tutor'
import { Masthead, useFocus } from './shared'

/** What to say after a gap was cleared, on the page that lists it from now on. */
const CLEARED = {
  arxive: 'Gap cleared. Topics appear here once all their flags are cleared.',
  map: 'Gap cleared. It had no finished study bundle. You can reopen it here.'
}

/** The button that cleared the gap is gone, so the message takes the focus. */
function Cleared({ children }: { children: string }) {
  return <p ref={useFocus<HTMLParagraphElement>()} tabIndex={-1} className="pilot-callout">{children}</p>
}

export function ResidentDesk({ access, quickFlagShortcut }: {
  access: Access; quickFlagShortcut: (event: KeyboardEvent) => boolean
}) {
  const [current, navigate] = useRoute()
  const requests = useBundleRequests()
  const { name: route, label } = [...ROUTES, SIGN_IN].find(item => item.name === current) ?? ROUTES[0]!
  // One box for each starting text. A closed box stays on the page, so its words wait there until they are saved.
  const [boxes, setBoxes] = useState<string[]>([])
  const [writing, setWriting] = useState<string | null>(null)
  const [selected, setSelected] = useState<Flag | null>(null)
  // A cleared gap whose bundle is read again, and the page to go back to.
  const [past, setPast] = useState<{ gap: PastGap; from: RouteName } | null>(null)
  const [cleared, setCleared] = useState<keyof typeof CLEARED | null>(null)
  // A flag that was saved beside an open question, which stays there with its podcast, or after its box was closed.
  const [beside, setBeside] = useState<string | null>(null)
  useEffect(() => {
    if (!beside) return
    // Long enough to read. The line stays in view above the text of the bundle and covers some of it.
    const timer = window.setTimeout(() => setBeside(null), 10_000)
    return () => window.clearTimeout(timer)
  }, [beside])
  const go = useCallback((view: RouteName) => {
    setSelected(null)
    setPast(null)
    setCleared(null)
    navigate(view)
  }, [navigate])

  useEffect(() => {
    document.title = `${label} · Vademecum`
    return () => { document.title = 'Vademecum' }
  }, [label])

  // A button that leads to another page goes with its own. The new page goes on at its heading, unless something on it has
  // the focus. The first page takes none.
  const main = useRef<HTMLElement>(null)
  const first = useRef(true)
  useEffect(() => {
    if (!first.current && document.activeElement === document.body) {
      const place = main.current!.querySelector('h2') ?? main.current!
      place.tabIndex = -1
      place.focus()
    }
    first.current = false
  }, [current, selected, past])

  useEffect(() => {
    if (!inChat()) return
    return onToolResult(result => {
      const view = (result as { view?: unknown } | null)?.view
      const target = ROUTES.find(item => item.name === view)
      if (target) go(target.name)
    })
  }, [go])

  const capture = useCallback((text = '') => {
    setBoxes(all => all.includes(text) ? all : [...all, text])
    setWriting(text)
  }, [])

  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if (quickFlagShortcut(event)) {
        event.preventDefault()
        if (writing === null) capture()
      }
    }
    window.addEventListener('keydown', listener)
    return () => window.removeEventListener('keydown', listener)
  }, [quickFlagShortcut, writing, capture])

  function review(flag: Flag) {
    setPast(null)
    setCleared(null)
    setSelected(flag)
    if (route !== 'tutor') navigate('tutor')
  }
  function readAgain(gap: PastGap) {
    go('tutor')
    setPast({ gap, from: route })
  }
  function leave(view: keyof typeof CLEARED) {
    go(view)
    setCleared(view)
  }
  const actions = { capture, review, saved: beside }
  const settings = () => go('settings')
  const signIn = () => go('sign-in')
  return <SavedGap.Provider value={requests.saved}>
    <header className="header">
      <Masthead access={access} signIn={signIn}>
        <button className="button primary flag-button" onClick={() => capture()}>
          Flag a gap <kbd aria-hidden="true">{keys('K')}</kbd>
        </button>
      </Masthead>
      <Nav route={route} onNavigate={go} />
    </header>
    <div role="status" className="pilot-line">{beside &&
      <p key={beside} className="pilot-callout">Flag saved. You will find it on Today with your open questions.</p>}</div>
    <main id="main" ref={main}>
      {requests.notice && <p role="status" className="small">{requests.notice}</p>}
      {cleared && cleared === route && <Cleared>{CLEARED[cleared]}</Cleared>}
      {route === 'today' && <Today {...actions} access={access} settings={settings} archive={() => go('arxive')} />}
      {route === 'tutor' && <Tutor {...actions} settings={settings} selected={selected} past={past && past.gap}
        back={done => past ? go(past.from) : done ? go('map') : setSelected(null)} cleared={read => leave(read ? 'arxive' : 'map')} />}
      {route === 'map' && <Improvement {...actions} readAgain={readAgain} />}
      {route === 'arxive' && <ArXive reopen={flag => { requests.saved(flag); review(flag) }} readAgain={readAgain} />}
      {route === 'settings' && <div className="stack">
        <div className="pilot-heading"><h2>Settings</h2></div>
        {!inChat() && <ConnectAssistant signIn={signIn} />}
        {requests.control}
        <LearningProfile />
        {access.literature && <LiteratureSettings onChecked={() => undefined} hosted />}
      </div>}
      {route === 'sign-in' && <SignIn />}
    </main>
    {boxes.map(start => <QuickFlagDialog key={start} open={writing === start} hosted initialText={start} onClose={() => setWriting(null)}
      onSaved={(flag, closed) => {
        requests.saved(flag)
        setBoxes(all => all.filter(text => text !== start))
        if (closed || route === 'tutor' && (past || selected)) setBeside(flag.id)
        else review(flag)
      }} />)}
  </SavedGap.Provider>
}
