/**
 * The current pilot has a deliberately small desk. Legacy route names remain
 * available for direct/bookmarked compatibility URLs, but they are not part
 * of the active navigation.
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
  | 'arxive'
  | 'sign-in'

/** The resident desk. Director/source administration is a separate surface. */
export const ROUTES: { name: RouteName; path: string; label: string }[] = [
  { name: 'today', path: '/', label: 'Today' },
  { name: 'tutor', path: '/tutor', label: 'Tutor' },
  { name: 'map', path: '/map', label: 'Improvement Map' },
  { name: 'arxive', path: '/arxive', label: 'ArXive' },
  { name: 'settings', path: '/settings', label: 'Settings' }
]

/** Someone's own sign-in on the hosted desk. It is reached beside Sign out and from Settings, not from the navigation. */
export const SIGN_IN = { name: 'sign-in', path: '/sign-in', label: 'Your sign-in' } as const

const LEGACY_ROUTES: { name: RouteName; path: string; label: string }[] = [
  { name: 'encyclopedia', path: '/encyclopedia', label: 'Encyclopedia' },
  { name: 'podcasts', path: '/podcasts', label: 'Podcast' },
  { name: 'notes', path: '/notes', label: 'Notes' },
  { name: 'experimental', path: '/experimental', label: 'Experimental' },
  { name: 'foundation', path: '/foundation', label: 'Foundation' }
]

const ALL_ROUTES = [...ROUTES, SIGN_IN, ...LEGACY_ROUTES]

/**
 * Old addresses still land somewhere correct: Piles became Sources, and Sources and
 * Construction became Foundation (feedback of 10 October).
 */
export const ALIASES: Record<string, RouteName> = {
  // Retired desk URLs remain readable for migration and bookmarked links, but
  // no longer appear as navigation headers.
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
