/**
 * Opening one encyclopedia page from elsewhere in the app (feedback of 5 October):
 * a flashcard, a question or a map node names its page, and a tap opens it. The
 * page to open is held here across the tab change, and also put in the address
 * (`/encyclopedia?page=<id>`) so a reload or a shared link opens it too.
 */

import { inChat } from './host'

let pending: string | null = null

export function openPageLater(entryId: string): void {
  pending = entryId
  if (inChat()) return
  try {
    window.history.pushState(null, '', `/encyclopedia?page=${encodeURIComponent(entryId)}`)
  } catch {
    /* a test document without history */
  }
}

/** The page asked for, once: from a link in the app, or from the address. */
export function takePendingPage(): string | null {
  const asked = pending
  pending = null
  if (asked) return asked
  try {
    return new URLSearchParams(window.location.search).get('page')
  } catch {
    return null
  }
}


/** The Tutor, opened on one page in one mode (feedback of 6 October: Tutor mode from the map). */
export interface TutorFocus {
  mode: 'questions' | 'socratic'
  entryId: string
  title: string
}

let pendingTutor: TutorFocus | null = null

/** Where a mode lives (feedback of 16 October): the Socratic tutor on Experimental, the rest on the Tutor. */
export function tutorRoute(mode: TutorFocus['mode']): 'tutor' | 'experimental' {
  return mode === 'socratic' ? 'experimental' : 'tutor'
}

/** The address for a page in one mode. */
export function tutorHref(mode: TutorFocus['mode'], entryId: string): string {
  return `/${tutorRoute(mode)}?mode=${mode}&page=${encodeURIComponent(entryId)}`
}

export function openTutorLater(focus: TutorFocus): void {
  pendingTutor = focus
  if (inChat()) return
  try {
    window.history.pushState(null, '', tutorHref(focus.mode, focus.entryId))
  } catch {
    /* a test document without history */
  }
}

let pendingFlashcards = false

/** The Tutor opened on its flashcards (feedback of 16 October). */
export function openFlashcardsLater(): void {
  pendingFlashcards = true
  if (inChat()) return
  try {
    window.history.pushState(null, '', '/tutor?mode=flashcards')
  } catch {
    /* a test document without history */
  }
}

/** Whether the Tutor was asked to open on its flashcards: from a link, an old /flashcards address, or ?mode=flashcards. */
export function takePendingFlashcards(): boolean {
  const asked = pendingFlashcards
  pendingFlashcards = false
  if (asked) return true
  try {
    return window.location.pathname === '/flashcards' || new URLSearchParams(window.location.search).get('mode') === 'flashcards'
  } catch {
    return false
  }
}

/** The focus asked for, once: from a link in the app, or from the address. */
export function takePendingTutor(): TutorFocus | null {
  const asked = pendingTutor
  pendingTutor = null
  if (asked) return asked
  try {
    const params = new URLSearchParams(window.location.search)
    const mode = params.get('mode')
    const entryId = params.get('page')
    if ((mode === 'questions' || mode === 'socratic') && entryId) return { mode, entryId, title: '' }
  } catch {
    /* no address to read */
  }
  return null
}
