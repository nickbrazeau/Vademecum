import { useCallback, useEffect, useState } from 'react'
import { Nav } from '../components/Nav'
import { QuickFlagDialog } from '../components/QuickFlagDialog'
import { inChat, onToolResult } from '../lib/host'
import type { Access } from '../lib/pilot'
import { ROUTES, useRoute, type RouteName } from '../lib/router'
import type { Flag } from '../lib/types'
import { ArXive } from '../pages/ArXive'
import { Settings } from '../pages/Settings'
import { Improvement } from './Improvement'
import { LearningProfile } from './LearningProfile'
import { Today } from './Today'
import { Tutor } from './Tutor'
import { Masthead } from './shared'

export function ResidentDesk({ access, quickFlagShortcut }: {
  access: Access; quickFlagShortcut: (event: KeyboardEvent) => boolean
}) {
  const [current, navigate] = useRoute()
  const route = ROUTES.find(item => item.name === current)?.name ?? 'today'
  const [draft, setDraft] = useState<string | null>(null)
  const [selected, setSelected] = useState<Flag | null>(null)
  const [cleared, setCleared] = useState(false)
  const go = useCallback((view: RouteName) => {
    setSelected(null)
    setCleared(false)
    navigate(view)
  }, [navigate])

  useEffect(() => {
    if (!inChat()) return
    return onToolResult(result => {
      const view = (result as { view?: unknown } | null)?.view
      const target = ROUTES.find(item => item.name === view)
      if (target) go(target.name)
    })
  }, [go])

  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if (quickFlagShortcut(event)) {
        event.preventDefault()
        setDraft(value => value ?? '')
      }
    }
    window.addEventListener('keydown', listener)
    return () => window.removeEventListener('keydown', listener)
  }, [quickFlagShortcut])

  function review(flag: Flag) {
    setCleared(false)
    setSelected(flag)
    if (route !== 'tutor') navigate('tutor')
  }
  const actions = { capture: (text = '') => setDraft(text), review }
  return <>
    <header className="header">
      <Masthead access={access}>
        <button className="button primary flag-button" onClick={() => actions.capture()}>
          Flag a gap <kbd aria-hidden="true">⌘K</kbd>
        </button>
      </Masthead>
      <Nav route={route} onNavigate={go} />
    </header>
    <main id="main">
      {route === 'today' && <Today {...actions} settings={() => go('settings')} />}
      {route === 'tutor' && <Tutor {...actions} selected={selected} back={() => setSelected(null)}
        cleared={() => { go('arxive'); setCleared(true) }} />}
      {route === 'map' && <Improvement {...actions} />}
      {route === 'arxive' && <>
        {cleared && <p className="pilot-callout" role="status">Gap cleared. Topics appear here once all their flags are cleared.</p>}
        <ArXive reopen={review} />
      </>}
      {route === 'settings' && <div className="stack"><LearningProfile /><Settings hosted /></div>}
    </main>
    {draft !== null && <QuickFlagDialog open hosted initialText={draft} onClose={() => setDraft(null)} onSaved={review} />}
  </>
}
