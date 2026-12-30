import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { StrengthsView } from '../src/components/StrengthsView'
import { FLAG_DRAFT_KEY } from '../src/lib/drafts'
import { parseExamples } from '../src/pilot/ReferenceChecks'

afterEach(() => vi.unstubAllGlobals())

function hosted(role?: 'resident' | 'director', extra: Record<string, unknown> = {}) {
  const paths: string[] = []
  const data: Record<string, unknown> = {
    '/api/health': { pilot_enabled: true, tenancy: 'multi', model_mode: 'host' },
    '/api/pilot/access': { role, program: 'Training', last_day: null },
    '/api/director/sources': [],
    '/api/learning-plan': { title: 'My plan', items: [] },
    '/api/literature/updates?limit=5': [],
    '/api/pilot/gaps?page=0': { items: [], more: false },
    '/api/flags/kgf_one': gap,
    ...extra
  }
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    const path = String(url)
    const access = path === '/api/pilot/access'
    paths.push(path)
    if (!access && path !== '/api/health' && new Headers(init.headers).get('X-Vademecum-View') !== 'test-view') {
      return new Response('{}', { status: 403 })
    }
    if (access && !role) {
      return new Response(JSON.stringify({ error: { code: 'not_enrolled', message: 'Your program has not let you in yet.' } }), { status: 403 })
    }
    return new Response(JSON.stringify(data[path] ?? {}), {
      status: path in data ? 200 : 404,
      headers: access ? { 'X-Vademecum-View': 'test-view' } : {}
    })
  }))
  return paths
}

it('withholds the workspace until operator enrollment, even for bookmarked compatibility paths', async () => {
  window.history.pushState({}, '', '/encyclopedia')
  const paths = hosted()
  render(<App />)
  expect(await screen.findByText('Your program has not let you in yet.')).toBeVisible()
  expect(paths).toEqual(['/api/health', '/api/pilot/access'])
  expect(screen.queryByRole('navigation')).toBeNull()
})

it('never asks for a resident record when the role is director', async () => {
  window.history.pushState({}, '', '/foundation')
  const paths = hosted('director')
  render(<App />)
  expect(await screen.findByText('Your library is empty')).toBeVisible()
  expect(paths).toEqual(['/api/health', '/api/pilot/access', '/api/director/sources'])
  expect(screen.queryByText('Export or delete my records')).toBeNull()
  expect(screen.queryByRole('heading', { name: 'Your local data' })).toBeNull()
  expect(screen.queryByText('Personal')).toBeNull()
})

it('keeps the hosted capture dialog out of the personal draft store', async () => {
  window.localStorage.setItem(FLAG_DRAFT_KEY, 'Unrelated draft')
  window.history.pushState({}, '', '/notes')
  const user = userEvent.setup()
  const paths = hosted('resident')
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Write a question' }))
  const question = document.querySelector('dialog textarea') as HTMLTextAreaElement
  expect(question).toHaveValue('')
  await user.type(question, 'Unsent example')
  expect(window.localStorage.getItem(FLAG_DRAFT_KEY)).toBe('Unrelated draft')
  await waitFor(() => expect(screen.getByRole('heading', { name: 'My plan' })).toBeVisible())
  expect(paths.some(path => /director|notes|piles|encyclopedia|preferences|model/.test(path))).toBe(false)
  const links = screen.getByRole('navigation', { name: 'Sections' }).querySelectorAll('a')
  expect([...links].map(link => link.textContent)).toEqual(['Today', 'Tutor', 'Improvement Map', 'ArXive', 'Settings'])
})

it('shows a report at the benchmark without turning it into a weak or mixed area', async () => {
  render(<StrengthsView compact strengths={{
    topic_count: 1,
    specialties: [{
      id: 'other', name: 'Other topics', weak: 0, strong: 0, score: 0, label: 'mixed',
      topics: [{
        topic: 'Methods', label: 'mixed', score: 0, specialty_id: null, learner: null, reasons: [],
        evidence: { missed_questions: [], flags: [], exam_areas: [{ standing: 'at', quote: 'Methods at benchmark' }] }
      }]
    }]
  }} />)
  await userEvent.click(screen.getByText('Other topics'))
  expect(screen.getByText('At benchmark')).toBeVisible()
  expect(screen.queryByText('Mixed')).toBeNull()
})

it('accepts the rehearsal spreadsheet and requires an explicit no-match expectation', () => {
  const path = resolve('../../docs/pilot-reference-questions.tsv')
  const rows = parseExamples(readFileSync(path, 'utf8').replaceAll('\n', '\r\n'))
  expect(rows).toHaveLength(4)
  expect(rows[2]).toEqual({ question: 'Comparison group', expected: { title: 'Methods handout', version: 1, locator: 'Section 4' } })
  expect(rows[3]).toEqual({ question: 'Unlisted word', expected: null })
  expect(parseExamples('Question\tNONE\t\t')).toEqual([{ question: 'Question', expected: null }])
  for (const input of ['Question', '\tTitle\t1\tSlide 4', 'Question\tNONE\t1\t', 'Question\tTitle\t0\tPage 1',
    'Question\tTitle\t2\t', 'Question\tNONE\n'.repeat(51)]) {
    expect(typeof parseExamples(input)).toBe('string')
  }
})

it('only fetches the group list on request and draws an unsaved private question', async () => {
  window.history.pushState({}, '', '/')
  const paths = hosted('resident', {
    '/api/pilot/access': { role: 'resident', program: 'Training', last_day: null, review_topics: true },
    '/api/pilot/review-topics': { topics: ['Cardiology', 'Geriatrics'], choices: [], demo: false, shared: false }
  })
  const user = userEvent.setup()
  render(<App />)
  const show = await screen.findByRole('button', { name: 'See what other learners are reviewing' })
  expect(paths).not.toContain('/api/pilot/review-topics')
  await user.click(show)
  await user.click(await screen.findByRole('button', { name: 'Surprise me' }))
  await user.click(screen.getByRole('button', { name: 'Draft my question' }))
  const draft = document.querySelector('dialog textarea') as HTMLTextAreaElement
  expect(['Cardiology', 'Geriatrics']).toContain(draft.value)
  expect(paths.filter(path => path.includes('review-topics'))).toEqual(['/api/pilot/review-topics'])
  expect(paths).not.toContain('/api/flags')
  expect(screen.queryByRole('button', { name: 'Share my topic' })).toBeNull()
})

it('keeps the director search separate from curriculum coverage and requires article approval', async () => {
  window.history.pushState({}, '', '/')
  const doc = {
    id: 'doc1', title: 'Design · Research', version: 1, latest_version: 1,
    source_kind: 'note', license: 'public_domain', attribution: 'Training',
    revision: 1, passage_count: 1, status: 'held', study_area: 'Research'
  }
  const paths = hosted('director', {
    '/api/director/sources': [doc],
    '/api/director/held-search': { items: [{ id: doc.id, title: doc.title, version: 1,
      locator: 'Introduction', chunk_index: 0, excerpt: 'Compare the two groups.' }], more: false },
    '/api/director/sources/doc1': { ...doc, chunks: [{ locator: 'Introduction', body: 'Compare the two groups.' }] }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByText('Search held passages'))
  await user.type(screen.getByLabelText('Words in the passage'), 'groups')
  await user.click(screen.getByRole('button', { name: 'Find passages' }))
  await user.click(await screen.findByRole('button', { name: /Design · Research · Introduction/ }))
  expect(await screen.findByText('Search match')).toBeVisible()
  const publish = screen.getByRole('button', { name: 'Activate source' })
  expect(publish).toBeDisabled()
  await user.click(screen.getByRole('checkbox'))
  expect(publish).toBeEnabled()
  expect(paths).not.toContain('/api/director/coverage')
  expect(paths).not.toContain('/api/pilot/review-topics')
})

it('tests a program topic and opens the section an assistant would receive, with no note editor', async () => {
  const doc = {
    id: 'example', title: 'Workshop', version: 1, latest_version: 1, source_kind: 'note',
    license: 'institution_owned', attribution: 'Department', revision: 2,
    passage_count: 1, eligible_count: 1, note_count: 0, status: 'active'
  }
  const paths = hosted('director', {
    '/api/director/sources': [doc],
    '/api/director/study-context': { sources: [
      { document_id: doc.id, title: doc.title, version: 1, locator: 'Methods', chunk_index: 0 }
    ] },
    '/api/director/sources/example': { ...doc, eligible: [0], notes: [],
      chunks: [{ locator: 'Methods', body: 'Review masking.' }] }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByText('Test a gap topic'))
  await user.type(screen.getByLabelText('Program topic'), 'masking')
  await user.click(screen.getByRole('button', { name: 'Check topic' }))
  expect(await screen.findByText('These sections come first for this phrase. Open one to check it.')).toBeVisible()
  await user.click(await screen.findByRole('button', { name: /Workshop · Methods/ }))
  expect(await screen.findByText('Review masking.')).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Approve study note' })).toBeNull()
  expect(paths.some(p => /flags|gaps|learner|review-topics/.test(p))).toBe(false)
})

const gap = {
  id: 'kgf_one', text: 'How is anaphylaxis treated first?', topic: 'Anaphylaxis', pile_id: null,
  status: 'open', created_at: '2026-12-23T10:00:00.000Z', updated_at: '2026-12-23T10:00:00.000Z', addressed_at: null
}
const ready = {
  status: 'ready', label: 'Built by your assistant and machine checked. Not reviewed by faculty. 1 of its 2 statements quotes your program’s library.',
  explanation: [
    { text: 'Give epinephrine first.', source: 'Anaphylaxis', quote: 'Epinephrine is the first treatment.' },
    { text: 'Observe afterwards.', source: null, quote: null, note: 'From your assistant. Not checked by Vademecum.' }
  ],
  abbreviations: [{ short: 'IM', full: 'intramuscular' }],
  flashcards: [
    { front: 'First drug?', back: 'Epinephrine' },
    { front: 'What comes after?', back: 'A period of observation', beyond: true }
  ],
  podcast: {
    minutes: 5, audio: 'ready',
    script: [
      { speaker: 'A', text: 'Today we cover anaphylaxis.' }, { speaker: 'B', text: 'What comes first?' },
      { speaker: 'A', text: 'Then a period of observation.', beyond: true }
    ]
  }
}

it('shows a checked bundle with its label, its sources and what comes from the assistant, then clears on request', async () => {
  const paths = hosted('resident', {
    '/api/pilot/gaps?page=0': { items: [{ flag: gap, available: false, bundle: 'ready' }], more: false },
    '/api/flags/kgf_one/bundle': ready,
    '/api/flags/kgf_one/clear': { id: 'evt_one', reviewed_at: '2026-12-23T11:00:00.000Z', cleared: true }
  })
  const user = userEvent.setup()
  render(<App />)
  expect(await screen.findByText('Study bundle ready')).toBeVisible()
  await user.click(screen.getByRole('button', { name: gap.text }))
  expect(await screen.findByText(ready.label)).toBeVisible()
  expect(screen.getByText('Give epinephrine first.')).toBeVisible()
  expect(screen.getByText('From Anaphylaxis')).toBeVisible()
  const own = 'From your assistant'
  expect(screen.getByText('Observe afterwards.').closest('li')).toHaveTextContent(own)
  expect(screen.getByText('Give epinephrine first.').closest('li')).not.toHaveTextContent(own)
  expect(screen.getByText('First drug?').closest('li')).not.toHaveTextContent(own)
  expect(screen.getByText('What comes after?').closest('li')).toHaveTextContent(own)
  expect(screen.getByText(/Then a period of observation/)).toHaveTextContent(own)
  expect(screen.getAllByText(own)).toHaveLength(3)
  expect(screen.getByText(/Nothing else from a bundle leaves this workspace/)).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Podcast · about 5 minutes' })).toBeVisible()
  expect(screen.getByText(/The recording does not say so/)).toBeVisible()
  expect(screen.getByText('intramuscular')).toBeVisible()
  expect(screen.queryByText(/verified|approved/i)).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Clear this gap' }))
  expect(await screen.findByText('Gap cleared. Topics appear here once all their flags are cleared.')).toBeVisible()
  expect(paths).toContain('/api/flags/kgf_one/clear')
  expect(paths).toContain('/api/arxive')
  expect(paths.some(p => /\/study|\/reviews|director/.test(p))).toBe(false)
})

it('plays the podcast only when asked, and names the hosts in the script', async () => {
  const audio = '/api/flags/kgf_one/bundle/podcast'
  const paths = hosted('resident', {
    '/api/pilot/gaps?page=0': { items: [{ flag: gap, bundle: 'ready' }], more: false },
    '/api/flags/kgf_one/bundle': ready, [audio]: 'sound'
  })
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:podcast'), revokeObjectURL: vi.fn() }))
  const user = userEvent.setup()
  const { unmount } = render(<App />)
  await user.click(await screen.findByRole('button', { name: gap.text }))
  const listen = await screen.findByRole('button', { name: 'Listen' })
  expect(paths).not.toContain(audio)
  await user.click(listen)
  expect(await screen.findByLabelText('Podcast')).toHaveAttribute('src', 'blob:podcast')
  expect(screen.getByRole('link', { name: 'Save the audio' })).toHaveAttribute('download', 'Anaphylaxis.mp3')
  expect(paths.filter(path => path === audio)).toHaveLength(1)
  await user.click(screen.getByText('Read the script'))
  expect(screen.getByText('Host B').parentElement).toHaveTextContent('Host B What comes first?')
  unmount()
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:podcast')
})

it('waits for a podcast that is still being made and says when there is no audio', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    const bundle = { ...ready, podcast: { ...ready.podcast, audio: 'preparing' } }
    hosted('resident', {
      '/api/pilot/gaps?page=0': { items: [{ flag: gap, bundle: 'ready' }], more: false },
      '/api/flags/kgf_one/bundle': bundle
    })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    await user.click(await screen.findByRole('button', { name: gap.text }))
    expect(await screen.findByText(/The audio is being made/)).toBeVisible()
    bundle.podcast.audio = 'ready'
    await vi.advanceTimersByTimeAsync(15_000)
    expect(await screen.findByRole('button', { name: 'Listen' })).toBeVisible()
    bundle.podcast.audio = 'unavailable'
    await user.click(screen.getByRole('button', { name: 'Check for a study bundle' }))
    expect(await screen.findByText(/There is no audio for this podcast/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Listen' })).toBeNull()
  } finally {
    vi.useRealTimers()
  }
})

it.each([
  ['none', 'No study bundle yet'], ['needs_check', 'Waiting for its second check'], ['held', 'Held after the second check'],
  ['outdated', 'A source changed']
])('explains a %s bundle without showing any text', async (status, title) => {
  hosted('resident', {
    '/api/pilot/gaps?page=0': { items: [{ flag: gap, available: false, bundle: status }], more: false },
    '/api/flags/kgf_one/bundle': { status }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: gap.text }))
  expect(await screen.findByRole('heading', { name: title })).toBeVisible()
  expect(screen.queryByText('Explanation')).toBeNull()
  expect(screen.getByRole('button', { name: 'Clear this gap' })).toBeEnabled()
})

it('saves how the resident learns from Settings', async () => {
  window.history.pushState({}, '', '/settings')
  const paths = hosted('resident', { '/api/learner-profile': { preferences: 'Tables', podcast_minutes: 8 } })
  const user = userEvent.setup()
  render(<App />)
  const box = await screen.findByLabelText('What helps you learn')
  await waitFor(() => expect(box).toHaveValue('Tables'))
  expect(screen.getByLabelText('Podcast length in minutes')).toHaveValue(8)
  await user.type(box, ' first')
  await user.click(screen.getByRole('button', { name: 'Save preferences' }))
  expect(await screen.findByText(/Saved\. New bundles will use this\./)).toBeVisible()
  const save = vi.mocked(fetch).mock.calls.find(([url, init]) => url === '/api/learner-profile' && init?.method === 'PUT')
  expect(JSON.parse(String(save?.[1]?.body))).toEqual({ preferences: 'Tables first', replaces: 'Tables' })
  expect(paths.some(p => p.includes('director'))).toBe(false)
  window.history.pushState({}, '', '/')
})

it('lists new material for the director with no resident detail and opens what was added', async () => {
  const doc = {
    id: 'added', title: 'Anaphylaxis · Addition 1a2b3c', version: 1, latest_version: 1, source_kind: 'note',
    license: 'institution_owned', attribution: 'Machine written. Not reviewed by faculty.', revision: 2,
    passage_count: 1, eligible_count: 1, note_count: 0, status: 'active'
  }
  const paths = hosted('director', {
    '/api/director/proposals': {
      waiting: [{ id: 'prop_1', kind: 'correction', body: 'A newer guideline changed the dose.', status: 'proposed',
        created_on: '2026-12-23', beside: null, unsure: 1 }],
      added: [{ id: 'prop_2', kind: 'addition', body: 'Observe afterwards.', status: 'accepted', decided_on: '2026-12-23',
        beside: { document_id: 'one', title: 'Anaphylaxis', chunk_index: null },
        document_id: 'added', title: doc.title, source_status: 'active', revision: 2 }],
      counts: { waiting: 1, added: 640, rejected: 3 }
    },
    '/api/director/proposals/prop_1': { id: 'prop_1', status: 'dismissed', document_id: null },
    '/api/director/sources/added': { ...doc, eligible: [0], notes: [], chunks: [{ locator: 'Addition', body: 'Observe afterwards.' }] }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'New material' }))
  expect(await screen.findByRole('heading', { name: 'Waiting for review · 1' })).toBeVisible()
  expect(screen.getByText('Left for you')).toBeVisible()
  expect(screen.getByRole('heading', { name: 'Added to the library · 640' })).toBeVisible()
  expect(screen.getByText(/The latest 1 are listed\. The second assistant rejected 3 others/)).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Dismiss: A newer guideline changed the dose.' }))
  await waitFor(() => expect(paths).toContain('/api/director/proposals/prop_1'))
  await user.click(screen.getByRole('button', { name: doc.title }))
  expect(await screen.findByRole('button', { name: 'Put on hold' })).toBeVisible()
  expect(paths.some(p => /flags|gaps|learner/.test(p))).toBe(false)
})

it('shows the note reference list on every passage and explains holds and revisions', async () => {
  const doc = {
    id: 'source', title: 'Study methods', version: 1, latest_version: 1, source_kind: 'note', study_area: 'Design',
    license: 'institution_owned', attribution: 'Training program', revision: 2, status: 'active',
    passage_count: 2, eligible_count: 2, eligible: [0, 1], note_reference_list: true,
    chunks: [{ locator: 'Introduction', body: 'Study methods' }, { locator: 'Design', body: 'Masking' }],
    credits: [{ chunk_index: 0, paragraph: 1, credit: 'Handbook, 2026' }]
  }
  hosted('director', { '/api/director/sources': [doc], '/api/director/sources/source': doc })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: doc.title }))
  expect(await screen.findByText(/withdraws every bundle/)).toBeVisible()
  const references = screen.getAllByText(/References for this note/)
  expect(references).toHaveLength(2)
  await user.click(references[1]!)
  expect(screen.getAllByText('Handbook, 2026')[1]).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'New version' }))
  expect(screen.getByText(/Only unchanged passages keep their original citations/)).toBeVisible()
  expect(screen.getByRole('button', { name: 'Save for review' })).toBeDisabled()
})
