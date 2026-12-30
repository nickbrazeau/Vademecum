/**
 * The built in-chat document (ADR 0014), run as a host would run it: one
 * HTML file, its script executed in a frame whose parent answers tool calls.
 * This is the only test that touches the build output, and it is skipped when
 * the output is not there.
 */

import { existsSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'

// vitest runs from apps/web; the built document lives in the MCP package.
const DOCUMENT = resolve(process.cwd(), '../mcp/src/vademecum_mcp/widgets/app.html')

const EMPTY_SHEET = {
  curated: { articles: [], source_configured: false, message: 'Nothing yet.' },
  recall: { card: null, unit: null },
  recent_flags: [],
  tiers: [
    { tier: 'low', pile_count: 0, item_count: 0 },
    { tier: 'mid', pile_count: 0, item_count: 0 },
    { tier: 'high', pile_count: 0, item_count: 0 }
  ],
  open_flag_count: 0,
  held: [],
  tutor: { eligible: 0, asked: 0, cycle_started_at: null },
  literature: { unread: 0 }
}

const ROUTES: Record<string, unknown> = {
  '/api/health': { status: 'ok', version: 't', schema_version: 6, database: 'ok', loopback_only: true, tenancy: 'single', model_mode: 'host' },
  '/api/today': EMPTY_SHEET,
  '/api/piles': [],
  '/api/flags': [],
  '/api/improvement-map': { topics: [], tiers: EMPTY_SHEET.tiers, unfiled_flag_count: 0 }
}

const FLAG = {
  id: 'kgf_one', text: 'How is anaphylaxis treated first?', topic: 'Anaphylaxis', pile_id: null, status: 'open',
  created_at: '2026-12-23T10:00:00.000Z', updated_at: '2026-12-23T10:00:00.000Z', addressed_at: null
}

/** The hosted server's answers to a resident. */
const RESIDENT: Record<string, unknown> = {
  '/api/health': { status: 'ok', pilot_enabled: true, tenancy: 'multi', model_mode: 'host' },
  '/api/pilot/access': { role: 'resident', program: 'Training', last_day: null },
  '/api/pilot/gaps': { items: [{ flag: FLAG, bundle: 'none' }], more: false },
  '/api/learning-plan': { title: 'My learning plan', items: [] },
  '/api/flags': [FLAG],
  '/api/improvement-map': { topics: [], report_areas: [] },
  '/api/improvement-map/strengths': { topic_count: 0, specialties: [] },
  '/api/learning-events': [],
  '/api/board-scores': [],
  '/api/arxive': { entries: [{ id: 'kgf_two', topic: 'Sepsis', title: 'Sepsis', specialty_id: null, reviewed_at: FLAG.created_at, review_count: 1 }] },
  '/api/learner-profile': { preferences: 'Short sentences', podcast_minutes: 5 },
  '/api/literature/updates': [],
  '/api/literature/topics': []
}

afterEach(() => {
  vi.restoreAllMocks()
  document.body.innerHTML = ''
  document.head.innerHTML = ''
})

/** Run the document in a frame. Its host answers from `routes` and keeps what was asked and through which tool. */
function openDocument(routes: Record<string, unknown>) {
  const html = readFileSync(DOCUMENT, 'utf8')
  const script = /<script type="module">([\s\S]*?)<\/script>\s*<\/body>/.exec(html)?.[1]
  const style = /<style>([\s\S]*?)<\/style>/.exec(html)?.[1]
  expect(script).toBeTruthy()
  expect(style).toContain(':root[data-theme="dark"]')

  const requested: { method: string; path: string }[] = []
  const tools: (string | undefined)[] = []
  const parent = {
    postMessage: (message: { id?: number; method: string; params?: { name?: string; arguments?: { method: string; path: string } } }) => {
      const reply = (result: unknown) =>
        window.dispatchEvent(
          new MessageEvent('message', { data: { jsonrpc: '2.0', id: message.id, result }, source: window.parent })
        )
      if (message.method === 'ui/initialize') reply({ protocolVersion: '2025-11-21', hostContext: { theme: 'dark' } })
      if (message.method === 'tools/call') {
        tools.push(message.params?.name)
        const args = message.params?.arguments
        if (args) requested.push({ method: args.method, path: args.path })
        const path = args?.path.split('?')[0] ?? ''
        reply({ structuredContent: { ok: true, status: 200, body: routes[path] ?? {} } })
      }
    }
  }
  vi.spyOn(window, 'parent', 'get').mockReturnValue(parent as unknown as Window)
  const fetchMock = vi.fn()
  vi.stubGlobal('fetch', fetchMock)

  document.body.innerHTML = '<div id="root"></div>'
  // The bundle is one self-contained module with no import or export left in
  // it, so it runs as a plain script.
  expect(script).not.toMatch(/^\s*(import|export)\s/m)
  new Function(script as string)()
  return { requested, tools, fetchMock }
}

describe.skipIf(!existsSync(DOCUMENT))('the in-chat document', () => {
  it('mounts in a frame and asks the host, not the network, for its data', async () => {
    const { requested, tools, fetchMock } = openDocument(ROUTES)
    await vi.waitFor(() => expect(document.querySelector('.app')).not.toBeNull())
    await vi.waitFor(() => expect(requested.some((r) => r.path === '/api/today')).toBe(true))
    expect(fetchMock).not.toHaveBeenCalled()
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark')
    expect(document.documentElement.getAttribute('data-host')).toBe('chat')
    expect(document.body.textContent).toContain('Educational only')
    // No Model section inside a conversation, and nothing but app_request was called.
    const nav = [...document.querySelectorAll('nav a')].map((a) => a.textContent)
    expect(nav).toEqual(['Today', 'Tutor', 'Encyclopedia', 'Improvement Map', 'ArXive', 'Podcast', 'Notes', 'Experimental', 'Foundation', 'Settings'])
    expect(requested.map(call => call.path)).toContain('/api/preferences')
    expect(requested.map(call => call.path)).not.toContain('/api/pilot/access')
    for (const call of requested) expect(call.path.startsWith('/api/')).toBe(true)
    expect(new Set(tools)).toEqual(new Set(['app_request']))

    // A later tool result can open flashcards even when the personal Tutor is already mounted.
    const show = (view: string) => window.dispatchEvent(
      new MessageEvent('message', {
        data: { jsonrpc: '2.0', method: 'ui/notifications/tool-result', params: { structuredContent: { app: 'vademecum', view } } },
        source: window.parent
      })
    )
    show('tutor')
    await vi.waitFor(() => expect(document.querySelector('nav a[aria-current="page"]')?.textContent).toBe('Tutor'))
    show('flashcards')
    await vi.waitFor(() => expect(requested.some(call => call.path.startsWith('/api/flashcards/next'))).toBe(true))
    expect([...document.querySelectorAll('nav a')].map((a) => a.textContent)).toEqual(nav)
    expect(fetchMock).not.toHaveBeenCalled()
    vi.unstubAllGlobals()
  })

  it('shows a resident of a hosted program the five pages, through app_request alone', async () => {
    const { requested, tools, fetchMock } = openDocument(RESIDENT)
    await vi.waitFor(() => expect(document.querySelector('nav a')).not.toBeNull())
    expect(document.querySelector('.app')!.textContent).toContain('Training · Resident')
    const pages = { Today: 'My learning plan', Tutor: FLAG.text, 'Improvement Map': 'Everything you have flagged', ArXive: 'Sepsis', Settings: 'What helps you learn' }
    expect([...document.querySelectorAll('nav a')].map((a) => a.textContent)).toEqual(Object.keys(pages))
    for (const [page, words] of Object.entries(pages)) {
      const link = [...document.querySelectorAll<HTMLAnchorElement>('nav a')].find((a) => a.textContent === page)!
      link.click()
      await vi.waitFor(() => expect(document.querySelector('main')!.textContent).toContain(words))
      expect(link.getAttribute('aria-current')).toBe('page')
      expect(document.querySelector('[role="alert"]')).toBeNull()
    }
    for (const path of Object.keys(RESIDENT).filter((path) => !path.startsWith('/api/literature'))) {
      expect(requested.map((call) => call.path.split('?')[0])).toContain(path)
    }
    expect(requested.every((call) => call.method === 'GET')).toBe(true)
    expect(new Set(tools)).toEqual(new Set(['app_request']))
    expect(fetchMock).not.toHaveBeenCalled()
    vi.unstubAllGlobals()
  })
})
