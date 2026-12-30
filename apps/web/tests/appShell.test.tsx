/**
 * The personal shell, one keystroke to capture, and honest states when
 * the backend is not answering.
 */

import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App, isQuickFlagShortcut } from '../src/App'
import { Unavailable } from '../src/components/Unavailable'
import { ApiError } from '../src/lib/api'
import { detectHost, markInChat, resetHost } from '../src/lib/host'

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
  '/api/health': { status: 'ok', tenancy: 'single', pilot_enabled: false, model_mode: 'host' },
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

afterEach(() => {
  vi.unstubAllGlobals()
  resetHost()
})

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
    await screen.findByRole('heading', { name: /recall one thing/i })

    expect(screen.queryByRole('heading', { name: /flag a knowledge gap/i })).not.toBeInTheDocument()
    await user.keyboard('{Meta>}k{/Meta}')
    expect(await screen.findByRole('heading', { name: /flag a knowledge gap/i })).toBeVisible()
  })

  it('is also a thumb-sized button, because a phone has no Cmd key', async () => {
    stubApi()
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /flag a gap/i }))
    expect(await screen.findByRole('heading', { name: /flag a knowledge gap/i })).toBeVisible()
  })
})

describe('the shell', () => {
  it.each(['sources', 'construction', 'flashcards', 'settings'])('opens a personal %s request in chat without browser controls', async view => {
    markInChat()
    const calls: string[] = []
    const callTool = vi.fn(async (_name: string, { path }: { path: string }) => {
      calls.push(path)
      const body = path === '/api/health' ? { tenancy: 'single', model_mode: 'codex', pilot_enabled: false } : ROUTED[path] ?? {}
      return { structuredContent: { ok: true, status: 200, body } }
    })
    vi.stubGlobal('openai', { callTool, toolOutput: { view } })
    await detectHost()
    render(<App />)
    if (view === 'flashcards') {
      await waitFor(() => expect(calls.some(path => path.startsWith('/api/flashcards/next'))).toBe(true))
    } else if (view === 'settings') {
      expect(await screen.findByText('Where your data lives')).toBeInTheDocument()
    } else {
      expect(await screen.findByRole('heading', { name: 'Foundation' })).toBeInTheDocument()
    }
    expect(calls).not.toContain('/api/model/status')
    expect(screen.queryByText('Your local data')).toBeNull()
    expect(screen.queryByText('Model connection')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Add source' })).toBeNull()
    expect(window.location.pathname + window.location.search).toBe('/')
  })

  it('offers the full personal desk even when tab preferences are unavailable', async () => {
    stubApi()
    render(<App />)
    const nav = await screen.findByRole('navigation', { name: /sections/i })
    expect(screen.getByRole('heading', { name: /Vademecum Personal/i })).toBeVisible()
    for (const active of ['Today', 'Tutor', 'Improvement Map', 'Settings', 'ArXive', 'Encyclopedia', 'Podcast', 'Notes', 'Experimental', 'Foundation']) {
      expect(nav).toHaveTextContent(active)
    }
  })

  it('navigates without a page load', async () => {
    stubApi()
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('link', { name: 'Settings' }))
    expect(window.location.pathname).toBe('/settings')
    expect(await screen.findByRole('heading', { name: /literature settings/i })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Model connection' })).not.toBeInTheDocument()
    await user.click(screen.getByText('Where your data lives'))
    expect(screen.getByText(/to your connected assistant/)).toBeVisible()
  })

  it('shows Today at the address of a page that only the hosted desk has', async () => {
    stubApi()
    window.history.pushState({}, '', '/sign-in')
    render(<App />)
    expect(await screen.findByRole('heading', { name: /recall one thing/i })).toBeVisible()
  })

  it('says it is educational, not a substitute for clinical judgment', async () => {
    stubApi()
    render(<App />)
    expect(await screen.findByRole('contentinfo')).toHaveTextContent(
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
    // Before the first answer nobody knows which copy this is, so the words fit the hosted one, too.
    expect(alert).toHaveTextContent('Vademecum is not answering right now. Check what was saved, then try again in a few minutes.')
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

  it('speaks of an offline copy of the page only where there is one', () => {
    const page = () => render(<Unavailable error={new ApiError('unreachable', 'No answer.')} />).container
    expect(page()).not.toHaveTextContent(/No answer\.$/)
    markInChat()
    expect(page()).toHaveTextContent(/No answer\.$/)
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
    expect(await screen.findByRole('heading', { name: /recall one thing/i })).toBeVisible()
    expect(screen.queryByRole('list', { name: /generated points/i })).not.toBeInTheDocument()
  })
})
