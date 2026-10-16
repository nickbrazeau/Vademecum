/**
 * Seven views and a browser history entry each. A router library would be more
 * code than this and would not do anything else this app needs.
 */

import { useCallback, useEffect, useState } from 'react'
import { inChat } from './host'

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

/**
 * The tabs, in the owner's order (ADR 0026): Foundation second to last, Settings
 * last. The Model page lives inside Settings, and the Case Series reaches
 * Today when a new case is published, so neither is a tab of its own.
 */
export const ROUTES: { name: RouteName; path: string; label: string }[] = [
  { name: 'today', path: '/', label: 'Today' },
  { name: 'tutor', path: '/tutor', label: 'Tutor' },
  { name: 'encyclopedia', path: '/encyclopedia', label: 'Encyclopedia' },
  { name: 'map', path: '/map', label: 'Improvement Map' },
  { name: 'podcasts', path: '/podcasts', label: 'Podcast' },
  { name: 'notes', path: '/notes', label: 'Notes' },
  // The Socratic tutor (feedback of 16 October).
  { name: 'experimental', path: '/experimental', label: 'Experimental' },
  { name: 'foundation', path: '/foundation', label: 'Foundation' },
  { name: 'settings', path: '/settings', label: 'Settings' }
]

/** Tabs the owner cannot hide: the cover sheet, and the way back to this choice. */
export const FIXED_ROUTES: RouteName[] = ['today', 'settings']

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
  // Flashcards moved inside the Tutor (feedback of 16 October).
  '/flashcards': 'tutor'
}

export function isRouteName(value: unknown): value is RouteName {
  return typeof value === 'string' && ROUTES.some((route) => route.name === value)
}

export function routeFor(pathname: string): RouteName {
  const match = ROUTES.find((route) => route.path === pathname)
  if (match !== undefined) return match.name
  return ALIASES[pathname] ?? 'today'
}

export function pathFor(name: RouteName): string {
  return ROUTES.find((route) => route.name === name)?.path ?? '/'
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
