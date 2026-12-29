/** A stand-in for the hosted server, for tests of the desk that change what it answers along the way. */
import { act } from '@testing-library/react'
import { vi } from 'vitest'
import { markInChat, resetHost } from '../src/lib/host'

export interface HostedServer {
  /** The body for "/api/path" (GET) or "POST /api/path". A number answers with that status and a page that is not Vademecum's own. */
  answers: Record<string, unknown>
  /** Every request is met this way: no connection, a status such as 502, 401 or a web filter's 403 or 200, or a refusal in words. */
  down: 'no connection' | number | Refusal | null
  calls: string[]
}

/** What the server says when it refuses. */
export class Refusal {
  constructor(readonly status: number, readonly message = '', readonly code = '', readonly about: object = {}) {}
}

export const FLAG = {
  id: 'kgf_one', text: 'How is anaphylaxis treated first?', topic: 'Anaphylaxis', pile_id: null, status: 'open',
  created_at: '2026-12-23T10:00:00.000Z', updated_at: '2026-12-23T10:00:00.000Z', addressed_at: null
}

export const READY = {
  status: 'ready', label: 'Built by your assistant and machine checked. Not reviewed by faculty.',
  explanation: [{ text: 'Give epinephrine first.', source: 'Anaphylaxis', quote: 'Epinephrine is the first treatment.' }],
  abbreviations: [], flashcards: [],
  podcast: { minutes: 5, audio: 'ready', script: [{ speaker: 'A', text: 'Today we cover anaphylaxis.' }] },
  built_at: '2026-12-23T11:00:00.000Z'
}

/** The line in the learning history of a gap that was cleared with a finished bundle. */
export const READ = { id: 'evt_1', flag_id: FLAG.id, event_type: 'review', outcome: 'completed', created_at: FLAG.created_at }

/** What the Improvement Map asks for, with nothing in it yet. */
export const EMPTY_MAP = {
  '/api/flags': [], '/api/board-scores': [], '/api/learning-events': [],
  '/api/improvement-map': { topics: [], report_areas: [] }, '/api/improvement-map/strengths': { topic_count: 0, specialties: [] }
}

/** How many tabs there were. Each server marks its own, because the desk keeps the mark from one test to the next. */
let tabs = 0

export function hostedServer(answers: Record<string, unknown> = {}, access: Record<string, unknown> = {}): HostedServer {
  const view = `tab ${++tabs}`
  const server: HostedServer = {
    answers: {
      '/api/health': { pilot_enabled: true, tenancy: 'multi', model_mode: 'host' },
      '/api/pilot/access': { role: 'resident', program: 'Training', last_day: null, literature: false, review_topics: false,
        contact: null, terms: null, ...access },
      '/api/learning-plan': { title: 'My plan', items: [] },
      '/api/literature/updates?limit=5': [],
      '/api/pilot/gaps?page=0': { items: [{ flag: FLAG, bundle: 'ready' }], more: false },
      '/api/flags/kgf_one': FLAG,
      '/api/flags/kgf_one/bundle': READY,
      ...answers
    },
    down: null,
    calls: []
  }
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const { status, body } = reply(server, init.method, String(url))
    if (!status) throw new TypeError('Failed to fetch')
    if (!body) return new Response(status === 204 ? null : '<title>Not Vademecum</title>', { status })
    // Like the gateway, which serves only these two to a tab that does not say whose it is.
    const known = new Headers(init.headers).get('X-Vademecum-View') === view || ['/api/health', '/api/pilot/access'].includes(url)
    const headers = url === '/api/pilot/access' && [200, 403].includes(status) ? { 'X-Vademecum-View': view } : undefined
    if (!known) return new Response(null, { status: 401 })
    if (body instanceof Response) return body.clone()
    return new Response(JSON.stringify(body), { status, headers })
  }))
  return server
}

function reply(server: HostedServer, method = 'GET', path: string): { status: number; body?: unknown; error?: object } {
  const call = method === 'GET' ? path : `${method} ${path}`
  server.calls.push(call)
  if (server.down === 'no connection') return { status: 0 }
  const answer = server.down ?? server.answers[call] ?? 404
  if (answer instanceof Refusal) {
    const error = { code: answer.code, message: answer.message, fields: [], ...answer.about }
    return { status: answer.status, body: { error }, error }
  }
  return typeof answer === 'number' ? { status: answer } : { status: 200, body: answer }
}

/**
 * The same server behind a chat, where every request is one call of a tool. Returns the names of the
 * tools that were called, and a way to deliver the result of the tool that opened the card.
 */
export function insideChat(server: HostedServer, messages?: (params: unknown) => unknown) {
  resetHost()
  markInChat()
  const tools: string[] = []
  const send = (data: object) =>
    window.dispatchEvent(new MessageEvent('message', { data: { jsonrpc: '2.0', ...data }, source: window.parent }))
  const postMessage = ({ id, method, params }: { id?: number; method: string; params?: { name: string; arguments: { method: string; path: string } } }) => {
    if (method === 'ui/initialize') send({ id, result: messages ? { hostCapabilities: { message: { text: {} } } } : {} })
    if (method === 'ui/message' && messages) send({ id, result: messages(params) })
    if (method !== 'tools/call' || !params) return
    tools.push(params.name)
    const answer = reply(server, params.arguments.method, params.arguments.path)
    send({ id, result: { structuredContent: { ok: answer.status >= 200 && answer.status < 300, ...answer } } })
  }
  vi.spyOn(window, 'parent', 'get').mockReturnValue({ postMessage } as unknown as Window)
  const opened = (structuredContent: object) =>
    act(() => { send({ method: 'ui/notifications/tool-result', params: { structuredContent } }) })
  return { tools, opened }
}

/** From here on the server does what *call* asks for, and its answer waits until the returned function is called. */
export function holdBack(call: string) {
  const answer = fetch
  const waiting: (() => void)[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const reply = await answer(url, init)
    if (call === (init.method ? `${init.method} ` : '') + url) await new Promise<void>(resolve => waiting.push(resolve))
    return reply
  }))
  return () => act(async () => {
    vi.stubGlobal('fetch', answer)
    waiting.forEach(go => go())
    await new Promise(resolve => setTimeout(resolve, 20))
  })
}

/** Come back to the tab, which makes the desk look again, and give it time for the answers. */
export async function comeBack() {
  await act(async () => {
    window.dispatchEvent(new Event('focus'))
    await new Promise(resolve => setTimeout(resolve, 20))
  })
}

/** Open the desk at `path` and catch the moves to another page, which jsdom cannot make. */
export function watchMoves(path = '/') {
  window.history.pushState({}, '', path)
  const moves = { assign: vi.fn(), replace: vi.fn(), reload: vi.fn() }
  vi.stubGlobal('location', { ...window.location, ...moves })
  return moves
}
