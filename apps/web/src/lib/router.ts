/** A shared address book. Each desk chooses its own navigation. */

import { useCallback, useEffect, useState } from 'react'
import { inChat } from './host'
import type { Preferences } from './types'

export type RouteName =
  | 'today'
  | 'tutor'
  | 'encyclopedia'
  | 'map'
  | 'podcasts'
  | 'foundation'
  | 'notes'
  | 'experimental'
  | 'settings'
  | 'arxive'
  | 'sign-in'

/** The personal desk, in the default order from storage/preferences.py. */
export const PERSONAL_ROUTES: { name: RouteName; path: string; label: string }[] = [
  { name: 'today', path: '/', label: 'Today' },
  { name: 'tutor', path: '/tutor', label: 'Tutor' },
  { name: 'encyclopedia', path: '/encyclopedia', label: 'Encyclopedia' },
  { name: 'map', path: '/map', label: 'Improvement Map' },
  { name: 'arxive', path: '/arxive', label: 'ArXive' },
  { name: 'podcasts', path: '/podcasts', label: 'Podcast' },
  { name: 'notes', path: '/notes', label: 'Notes' },
  { name: 'experimental', path: '/experimental', label: 'Experimental' },
  { name: 'foundation', path: '/foundation', label: 'Foundation' },
  { name: 'settings', path: '/settings', label: 'Settings' }
]

/** The resident desk never uses the owner's tab preferences. */
export const ROUTES = PERSONAL_ROUTES.filter(({ name }) =>
  ['today', 'tutor', 'map', 'arxive', 'settings'].includes(name)
)

/** Hidden personal tabs remain reachable by bookmark. Keep a way back even if preferences fail. */
export function personalRoutes(preferences?: Preferences) {
  if (!preferences?.tabs.length) return PERSONAL_ROUTES
  const { order, visible_tabs } = preferences
  const middle = PERSONAL_ROUTES.filter(({ name }) =>
    name !== 'today' && name !== 'settings' && visible_tabs.includes(name)
  )
  const rank = (name: string) => order.includes(name) ? order.indexOf(name) : order.length
  middle.sort((a, b) => rank(a.name) - rank(b.name))
  return [PERSONAL_ROUTES[0]!, ...middle, PERSONAL_ROUTES[PERSONAL_ROUTES.length - 1]!]
}

/** Someone's own sign-in on the hosted desk. It is reached beside Sign out and from Settings, not from the navigation. */
export const SIGN_IN = { name: 'sign-in', path: '/sign-in', label: 'Your sign-in' } as const

const ALL_ROUTES = [...PERSONAL_ROUTES, SIGN_IN]

/**
 * Old addresses still land somewhere correct: Piles became Sources, and Sources and
 * Construction became Foundation (feedback of 10 October).
 */
export const ALIASES: Record<string, RouteName> = {
  '/piles': 'foundation',
  '/sources': 'foundation',
  '/construction': 'foundation',
  '/model': 'settings',
  '/cases': 'settings',
  '/flashcards': 'tutor'
}

export function isRouteName(value: unknown): value is RouteName {
  return typeof value === 'string' && ALL_ROUTES.some((route) => route.name === value)
}

export function routeFor(pathname: string): RouteName {
  const match = ALL_ROUTES.find((route) => route.path === pathname)
  if (match !== undefined) return match.name
  return ALIASES[pathname] ?? 'today'
}

export function pathFor(name: RouteName): string {
  return ALL_ROUTES.find((route) => route.name === name)?.path ?? '/'
}

export function useRoute(): [RouteName, (name: RouteName) => void] {
  // Inside a conversation (ADR 0014) the frame has no address of its own and
  // its history is not the owner's: the route lives in state only.
  const [route, setRoute] = useState<RouteName>(() => (inChat() ? 'today' : routeFor(window.location.pathname)))

  useEffect(() => {
    if (inChat()) return undefined
    const onPop = () => setRoute(routeFor(window.location.pathname))
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  const navigate = useCallback((name: RouteName) => {
    if (!inChat()) window.history.pushState({}, '', pathFor(name))
    setRoute(name)
  }, [])

  return [route, navigate]
}
