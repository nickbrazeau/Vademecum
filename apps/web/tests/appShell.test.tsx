/**
 * The shell: three sections, one keystroke to capture, and honest states when
 * the backend is not answering.
 */

import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App, isQuickFlagShortcut } from '../src/App'

const EMPTY_SHEET = {
  curated: {
    articles: [],
    source_configured: false,
    message:
      'No curated-article source is configured, so there is nothing here yet. Vademecum does not fetch or generate articles on its own.'
  },
  recall: { card: null, unit: null },
  recent_flags: [],
  tiers: [
    { tier: 'low', pile_count: 0, item_count: 0 },
    { tier: 'mid', pile_count: 0, item_count: 0 },
    { tier: 'high', pile_count: 0, item_count: 0 }
  ],
  open_flag_count: 0
}

const ROUTED: Record<string, unknown> = {
  '/api/today': EMPTY_SHEET,
  '/api/piles': [],
  '/api/flags': [],
  '/api/improvement-map': { topics: [], tiers: EMPTY_SHEET.tiers, unfiled_flag_count: 0 }
}

/** A stand-in for the local backend. No test here reaches a network. */
function stubApi() {
  const fetchMock = vi.fn(async (url: string) => {
    const path = String(url).split('?')[0] ?? ''
    return new Response(JSON.stringify(ROUTED[path] ?? {}), {
      status: 200,
      headers: { 'Content-Type': 'application/json' }
    })
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('the quick-flag shortcut', () => {
  it('is Cmd-K or Ctrl-K and nothing else', () => {
    const base = { key: 'k', metaKey: false, ctrlKey: false, altKey: false }
    expect(isQuickFlagShortcut({ ...base, metaKey: true })).toBe(true)
    expect(isQuickFlagShortcut({ ...base, ctrlKey: true })).toBe(true)
    expect(isQuickFlagShortcut({ ...base, key: 'K', metaKey: true })).toBe(true)
    expect(isQuickFlagShortcut(base)).toBe(false)
    expect(isQuickFlagShortcut({ ...base, key: 'j', metaKey: true })).toBe(false)
    expect(isQuickFlagShortcut({ ...base, metaKey: true, altKey: true })).toBe(false)
  })

  it('opens capture from anywhere in the app', async () => {
    stubApi()
    const user = userEvent.setup()
    render(<App />)
    await screen.findByRole('heading', { name: /your pages and podcasts/i })

    expect(screen.queryByRole('heading', { name: /flag a knowledge gap/i })).not.toBeInTheDocument()
    await user.keyboard('{Meta>}k{/Meta}')
    expect(await screen.findByRole('heading', { name: /flag a knowledge gap/i })).toBeVisible()
  })

  it('is also a thumb-sized button, because a phone has no Cmd key', async () => {
    stubApi()
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('button', { name: /flag a gap/i }))
    expect(await screen.findByRole('heading', { name: /flag a knowledge gap/i })).toBeVisible()
  })
})

describe('the shell', () => {
  it('offers the tabs in the owner’s order, with Foundation and Settings, and no Case Series tab', () => {
    stubApi()
    render(<App />)
    const nav = screen.getByRole('navigation', { name: /sections/i })
    expect(nav).toHaveTextContent('Today')
    expect(nav).toHaveTextContent('Foundation')
    expect(nav).not.toHaveTextContent('Sources')
    expect(nav).not.toHaveTextContent('Tutor')
    expect(nav).not.toHaveTextContent('Improvement Map')
    expect(nav).not.toHaveTextContent('Case Series')
    expect(nav).not.toHaveTextContent('Construction')
    expect(nav).toHaveTextContent('Encyclopedia')
    // Flashcards are inside the Tutor; the Socratic tutor is on Experimental (feedback of 16 October).
    expect(nav).not.toHaveTextContent('Flashcards')
    expect(nav).not.toHaveTextContent('Experimental')
    expect(nav).toHaveTextContent('Settings')
  })

  it.each(['/tutor', '/flashcards', '/map', '/experimental'])('opens a retired bookmark %s on the lite home', async (path) => {
    const calls = stubApi()
    window.history.pushState({}, '', path)
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Your pages and podcasts' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Recall one thing' })).not.toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Sections' })).not.toHaveTextContent(/Tutor|Flashcards|Improvement Map|Experimental/)
    expect(calls.mock.calls.map(([url]) => url).join(' ')).not.toMatch(/\/api\/(tutor|flashcards|improvement-map|socratic)/)
  })

  it('navigates without a page load', async () => {
    stubApi()
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('link', { name: 'Foundation' }))
    expect(window.location.pathname).toBe('/foundation')
    expect(await screen.findByRole('heading', { name: /an empty pile/i })).toBeVisible()
  })

  it('says it is educational, not a substitute for clinical judgment', () => {
    stubApi()
    render(<App />)
    expect(screen.getByRole('contentinfo')).toHaveTextContent(
      /not a substitute for clinical judgment/i
    )
  })
})

describe('unavailable states', () => {
  it('says the backend is not answering instead of showing nothing', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      })
    )
    render(<App />)
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(/not answering on source/i)
    expect(alert).toHaveTextContent(/outcome could not be confirmed/i)
  })

  it('offers to try again rather than reloading the page', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      })
    )
    render(<App />)
    expect(await screen.findByRole('button', { name: /try again/i })).toBeVisible()
  })

  it('shows an offline notice when the device is offline', async () => {
    stubApi()
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    render(<App />)
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent(/this device is offline/i)
    )
  })
})

describe('the cover sheet', () => {
  it('says the literature section is empty until a topic check finds papers', async () => {
    stubApi()
    render(<App />)
    // Collapsed by default (feedback of 5 October): present, behind its heading.
    expect(await screen.findByText(/new papers appear here only when a topic check finds them/i)).toBeInTheDocument()
  })

  it('does not invent anything to fill an empty workspace', async () => {
    stubApi()
    render(<App />)
    expect(await screen.findByRole('heading', { name: /your pages and podcasts/i })).toBeVisible()
    expect(screen.queryByRole('list', { name: /generated points/i })).not.toBeInTheDocument()
  })
})
