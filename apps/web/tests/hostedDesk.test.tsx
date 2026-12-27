/** The resident's desk through the ordinary troubles of a day: dead spots, releases, an ended sign-in. */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { dayLabel } from '../src/lib/format'
import { resetHost } from '../src/lib/host'
import { EMPTY_MAP, FLAG, READY, Refusal, comeBack, hostedServer, insideChat, watchMoves } from './hostedServer'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  Reflect.deleteProperty(navigator, 'mediaSession')
  resetHost()
})

const box = () => document.querySelector('dialog[open] textarea') as HTMLTextAreaElement
const again = () => screen.getByRole('link', { name: 'Sign in again' })
const later = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

async function writeQuestion(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.click(await screen.findByRole('button', { name: /Flag a gap/ }))
  await user.type(box(), text)
}

function playing(audio: Element) {
  Object.defineProperty(audio, 'paused', { value: false, configurable: true })
}

async function startPodcast(user: ReturnType<typeof userEvent.setup>) {
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:podcast'), revokeObjectURL: vi.fn() }))
  await user.click(await screen.findByRole('button', { name: FLAG.text }))
  await user.click(await screen.findByRole('button', { name: 'Listen' }))
  playing(await screen.findByLabelText('Podcast'))
}

describe('nothing typed or playing is lost', () => {
  const line = 'Vademecum is not answering right now. Everything on this page stays here.'

  // The bare 403, 200 and 204 are what a web filter sends in Vademecum's place.
  it.each(['no connection' as const, 502, 403, 200, 204, new Refusal(404, 'Pilot access is unavailable.', 'error')])(
    'keeps a typed question through a failed check (%j), says what is true and can save it', async (down) => {
      const moves = watchMoves()
      const server = hostedServer({ 'POST /api/flags': FLAG })
      const user = userEvent.setup()
      render(<App />)
      await writeQuestion(user, 'Half a question')
      server.down = down
      await comeBack()
      expect(await screen.findByText(line)).toBeInTheDocument()
      expect(screen.queryByText(/offline/i)).toBeNull()
      expect(box()).toHaveValue('Half a question')
      server.down = null
      await user.click(screen.getByRole('button', { name: /Save flag/ }))
      expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
      expect(moves.assign).not.toHaveBeenCalled()
    })

  it('looks again 15 seconds after a failed check, and the line goes by itself', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = hostedServer()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    await writeQuestion(user, 'Half a question')
    server.down = 502
    await comeBack()
    expect(await screen.findByText(line)).toBeInTheDocument()
    server.down = null
    await later(15_000)
    expect(screen.queryByText(line)).toBeNull()
    expect(box()).toHaveValue('Half a question')
  })

  it('says that the device is offline only when it is', async () => {
    const server = hostedServer()
    render(<App />)
    await screen.findByText(FLAG.text)
    const announced = document.querySelector('[aria-live="polite"]')  // It has to be there before its words are.
    vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false)
    server.down = 'no connection'
    act(() => { window.dispatchEvent(new Event('offline')) })
    const line = await screen.findByText(/^You’re offline\. Everything on this page stays here\./)
    expect(line).toBeVisible()
    expect(announced).toContainElement(line)
    expect(screen.getByText(FLAG.text)).toBeVisible()
  })

  it('closes the desk when the server refuses, and keeps it closed when the next check gets no answer', async () => {
    const server = hostedServer()
    render(<App />)
    await screen.findByText(FLAG.text)
    server.answers['/api/pilot/access'] = new Refusal(403, 'Your access is paused.', 'access_paused')
    await comeBack()
    expect(await screen.findByRole('alert')).toHaveTextContent('Your access is paused.')
    expect(screen.queryByText(FLAG.text)).toBeNull()
    server.answers['/api/pilot/access'] = 502
    await comeBack()
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeVisible()
    expect(screen.queryByText(FLAG.text)).toBeNull()
  })

  it('stays with a typed question when the sign-in has ended, and saves it after a new one', async () => {
    const moves = watchMoves()
    const server = hostedServer()
    const user = userEvent.setup()
    render(<App />)
    await writeQuestion(user, 'Half a question')
    server.down = 401
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    const alert = await within(document.querySelector('dialog')!).findByRole('alert')
    expect(alert).toHaveTextContent('Your sign-in ended. What you typed is still here. Sign in again')
    const link = within(alert).getByRole('link', { name: 'Sign in again' })
    expect(link).toHaveAttribute('href', '/login')
    expect(link).toHaveAttribute('target', '_blank')
    expect(box()).toHaveValue('Half a question')
    expect(moves.assign).not.toHaveBeenCalled()
    server.down = null
    server.answers['POST /api/flags'] = FLAG
    await comeBack()
    await waitFor(() => expect(screen.queryByText(/Your sign-in ended/)).toBeNull())
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
    expect(moves.assign).not.toHaveBeenCalled()
  })

  it('goes to the sign-in when nothing is typed or playing', async () => {
    const moves = watchMoves('/settings')
    const server = hostedServer({ '/api/learner-profile': { preferences: 'Tables, saved long ago', podcast_minutes: 5 } })
    render(<App />)
    await waitFor(() => expect(screen.getByLabelText('What helps you learn')).toHaveValue('Tables, saved long ago'))
    server.down = 401
    await comeBack()
    expect(moves.assign).toHaveBeenCalledWith('/login')
  })

  it.each([
    ['a number', 'Podcast length in minutes', '9'], ['a text', 'What helps you learn', 'Short sentences']
  ])('counts %s changed in Settings as typed', async (_, label, value) => {
    const moves = watchMoves('/settings')
    const server = hostedServer({ '/api/learner-profile': { preferences: '', podcast_minutes: 5 } })
    const user = userEvent.setup()
    render(<App />)
    await user.type(await screen.findByLabelText(label), value)
    server.down = 401
    await comeBack()
    expect(again()).toBeVisible()
    expect(moves.assign).not.toHaveBeenCalled()
  })

  it('counts a chosen date and a choice from a list as typed', async () => {
    const moves = watchMoves('/map')
    const server = hostedServer(EMPTY_MAP)
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByText('Record an exam result'))
    await user.type(screen.getByLabelText('Exam date (optional)'), '2026-10-01')
    server.down = 401
    await comeBack()
    expect(again()).toBeVisible()
    await user.clear(screen.getByLabelText('Exam date (optional)'))
    await user.click(screen.getByText('Add an area from a report'))
    await user.selectOptions(screen.getByLabelText('Reported standing'), 'below')
    await comeBack()
    expect(moves.assign).not.toHaveBeenCalled()
    await user.selectOptions(screen.getByLabelText('Reported standing'), '')
    await comeBack()
    expect(moves.assign).toHaveBeenCalledWith('/login')
  })

  it('lets a podcast play on when the sign-in has ended', async () => {
    const moves = watchMoves()
    const server = hostedServer({ '/api/flags/kgf_one/bundle/podcast': 'sound' })
    const user = userEvent.setup()
    render(<App />)
    await startPodcast(user)
    server.down = 401
    await comeBack()
    expect(again()).toBeVisible()
    expect(screen.getByLabelText('Podcast')).toBeInTheDocument()
    expect(screen.getByText('Give epinephrine first.')).toBeVisible()
    expect(moves.assign).not.toHaveBeenCalled()
  })

  it('keeps the words of a closed box until they are saved, in memory only', async () => {
    const server = hostedServer({
      '/api/learning-plan': { title: 'My plan', items: [
        { id: 'plan_1', title: 'Learn about sepsis', origin: 'resident', status: 'active', description: '' }] }
    })
    const user = userEvent.setup()
    render(<App />)
    await writeQuestion(user, 'Half a question')
    await user.type(within(document.querySelector('dialog')!).getByLabelText(/Topic/), 'Allergy')
    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(box()).toBeNull()
    await user.click(await screen.findByRole('button', { name: /^Flag a question/ }))
    expect(box()).toHaveValue('Learn about sepsis')
    await user.click(screen.getByRole('button', { name: 'Close' }))
    await user.click(screen.getByRole('link', { name: 'Tutor' }))
    await user.keyboard('{Control>}k{/Control}')
    expect(box()).toHaveValue('Half a question')
    expect(within(box().closest('dialog')!).getByLabelText(/Topic/)).toHaveValue('Allergy')
    expect(JSON.stringify(window.localStorage)).not.toContain('Half')
    server.answers['POST /api/flags'] = FLAG
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    await waitFor(() => expect(box()).toBeNull())
    await user.click(screen.getByRole('button', { name: /Flag a gap/ }))
    expect(box()).toHaveValue('')
  })

  it('opens a closed box again with its words and without the failure of last time', async () => {
    hostedServer({ 'POST /api/flags': 502 })
    const user = userEvent.setup()
    render(<App />)
    await writeQuestion(user, 'Half a question')
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    const dialog = document.querySelector('dialog')!
    expect(await within(dialog).findByRole('alert')).toBeVisible()
    fireEvent(dialog, new Event('cancel'))  // What the Escape key does in a browser.
    expect(box()).toBeNull()
    await user.click(screen.getByRole('button', { name: /Flag a gap/ }))
    expect(box()).toHaveValue('Half a question')
    expect(within(dialog).queryByRole('alert')).toBeNull()
  })

  it('starts a box with its topic again once the last question about it is saved', async () => {
    hostedServer({ 'POST /api/flags': FLAG, '/api/learning-plan': { title: 'My plan', items: [
      { id: 'plan_1', title: 'Learn about sepsis', origin: 'resident', status: 'active', description: '' }] } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /^Flag a question/ }))
    await user.type(box(), ' in children')
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    await user.click(await screen.findByRole('link', { name: 'Today' }))
    await user.click(await screen.findByRole('button', { name: /^Flag a question/ }))
    expect(box()).toHaveValue('Learn about sepsis')
  })

  it.each([502, 403])('keeps what a page shows, and what is typed in it, when a look after a save gets no answer (%s)', async (down) => {
    const server = hostedServer({ 'POST /api/learning-plan/items': {} })
    const user = userEvent.setup()
    render(<App />)
    await user.type(await screen.findByLabelText('Personal goal'), 'Learn about sepsis')
    server.answers['/api/learning-plan'] = down
    await user.click(screen.getByRole('button', { name: 'Add goal' }))
    await waitFor(() => expect(server.calls.filter(call => call === '/api/learning-plan')).toHaveLength(2))
    expect(await screen.findByLabelText('Personal goal')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'My plan' })).toBeVisible()
  })

  it('keeps a half-written source of the director through a failed check and an ended sign-in', async () => {
    const moves = watchMoves()
    const server = hostedServer({ '/api/director/sources': [] }, { role: 'director' })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Add source' }))
    await user.type(screen.getByLabelText('Passage text'), 'A long passage')
    // A second passage takes the place of the first one on the page. The first is still not saved.
    await user.click(screen.getByRole('button', { name: 'Add passage' }))
    for (const down of [502, 403, 200, 401]) {
      server.down = down
      await comeBack()
      await screen.findByText(down === 401 ? /Your sign-in ended/ : /not answering right now/)
    }
    expect(moves.assign).not.toHaveBeenCalled()
    await user.selectOptions(screen.getByLabelText('Passage to edit'), '0')
    expect(screen.getByLabelText('Passage text')).toHaveValue('A long passage')
  })
})

describe('an open page notices news', () => {
  const bundle = '/api/flags/kgf_one/bundle'
  const gaps = '/api/pilot/gaps?page=0'

  async function openQuestion() {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
  }

  it('shows a bundle within 15 seconds and stops looking once its audio is ready too', async () => {
    const server = hostedServer({ [bundle]: { status: 'none' } })
    await openQuestion()
    expect(await screen.findByRole('heading', { name: 'No study bundle yet' })).toBeVisible()
    server.answers[bundle] = { ...READY, podcast: { ...READY.podcast, audio: 'preparing' } }
    await later(15_000)
    expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
    server.answers[bundle] = READY
    await later(15_000)
    expect(await screen.findByRole('button', { name: 'Listen' })).toBeVisible()
    const looks = server.calls.filter(call => call === bundle).length
    await later(120_000)
    await comeBack()
    expect(server.calls.filter(call => call === bundle)).toHaveLength(looks)
  })

  it('looks at once on return, and not while the tab is out of sight', async () => {
    const server = hostedServer({ [bundle]: { status: 'needs_check' } })
    await openQuestion()
    await screen.findByRole('heading', { name: 'Waiting for its second check' })
    const looks = () => server.calls.filter(call => call === bundle).length
    const before = looks()
    const sight = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden')
    await later(60_000)
    expect(looks()).toBe(before)
    sight.mockReturnValue('visible')
    server.answers[bundle] = READY
    await comeBack()
    expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
  })

  it.each(['no connection' as const, 502, 503, 403])('keeps the text through a look without an answer (%s)', async (down) => {
    const server = hostedServer({ [bundle]: { ...READY, podcast: { ...READY.podcast, audio: 'preparing' } } })
    await openQuestion()
    expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
    server.down = down
    await later(15_000)
    expect(screen.getByText('Give epinephrine first.')).toBeVisible()
    server.down = null
    server.answers[bundle] = READY
    await later(15_000)
    expect(await screen.findByRole('button', { name: 'Listen' })).toBeVisible()
  })

  it.each([[{ status: 'outdated' }, /no longer shown/], [new Refusal(404, 'No such flag.', 'not_found'), 'No such flag.']])(
    'takes the text away when the server answers %j', async (answer, shown) => {
      const server = hostedServer({ [bundle]: { ...READY, podcast: { ...READY.podcast, audio: 'preparing' } } })
      await openQuestion()
      expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
      server.answers[bundle] = answer
      await later(15_000)
      expect(await screen.findByText(shown)).toBeVisible()
      expect(screen.queryByText('Give epinephrine first.')).toBeNull()
    })

  it('refreshes the list of questions once a minute and on return, and keeps it when nobody answers', async () => {
    const server = hostedServer({ [gaps]: { items: [{ flag: FLAG, bundle: 'none' }], more: false } })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<App />)
    expect(await screen.findByText('No study bundle yet')).toBeVisible()
    server.answers[gaps] = { items: [{ flag: FLAG, bundle: 'needs_check' }], more: false }
    await later(60_000)
    expect(await screen.findByText('Bundle waiting for its check')).toBeVisible()
    server.answers[gaps] = { items: [{ flag: FLAG, bundle: 'ready' }], more: false }
    await comeBack()
    expect(await screen.findByText('Study bundle ready')).toBeVisible()
    server.down = 502
    await comeBack()
    expect(screen.getByRole('button', { name: FLAG.text })).toBeVisible()
  })
})

describe('a cleared gap', () => {
  const clear = 'POST /api/flags/kgf_one/clear'
  const cleared = { ...FLAG, status: 'addressed' }
  const map = { ...EMPTY_MAP, '/api/flags': [cleared] }
  const shelf = { '/api/arxive': { entries: [
    { id: FLAG.id, topic: 'Anaphylaxis', title: 'Anaphylaxis', specialty_id: null, reviewed_at: FLAG.created_at, review_count: 1 }] } }
  const openQuestion = async (user: ReturnType<typeof userEvent.setup>) =>
    user.click(await screen.findByRole('button', { name: FLAG.text }))

  it('is found on the Improvement Map when it had no bundle, and is no strongly colored choice', async () => {
    hostedServer({
      ...map, '/api/flags/kgf_one/bundle': { status: 'none' }, [clear]: { id: null, reviewed_at: null, cleared: true }
    })
    const user = userEvent.setup()
    render(<App />)
    await openQuestion(user)
    await screen.findByRole('heading', { name: 'No study bundle yet' })
    const button = screen.getByRole('button', { name: 'Clear this gap' })
    expect(button).not.toHaveClass('primary')
    await user.click(button)
    expect(await screen.findByRole('heading', { name: 'Improvement Map' })).toBeVisible()
    expect(screen.getByText('Gap cleared. It had no study bundle. You can reopen it here.')).toBeVisible()
    expect(screen.getByRole('button', { name: /^Reopen/ })).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'ArXive' })).toBeNull()
    await user.click(screen.getByRole('link', { name: 'Today' }))
    await user.click(screen.getByRole('link', { name: 'Improvement Map' }))
    expect(await screen.findByRole('heading', { name: 'Improvement Map' })).toBeVisible()
    expect(screen.queryByText(/^Gap cleared/)).toBeNull()
  })

  it('is found in ArXive when its bundle was ready', async () => {
    hostedServer({ ...shelf, [clear]: { id: 'evt_1', reviewed_at: FLAG.created_at, cleared: true } })
    const user = userEvent.setup()
    render(<App />)
    await openQuestion(user)
    await screen.findByText('Give epinephrine first.')
    expect(screen.getByRole('button', { name: 'Clear this gap' })).toHaveClass('primary')
    await user.click(screen.getByRole('button', { name: 'Clear this gap' }))
    expect(await screen.findByRole('heading', { name: 'ArXive' })).toBeVisible()
    expect(screen.getByText('Gap cleared. Topics appear here once all their flags are cleared.')).toBeVisible()
  })

  it.each([['/map', 'Improvement Map'], ['/arxive', 'ArXive']])('is read again from %s without another decision', async (path, page) => {
    watchMoves(path)
    const bundle = { ...READY, podcast: { ...READY.podcast, audio: 'unavailable' } }
    const server = hostedServer({ ...map, ...shelf, '/api/flags/kgf_one/bundle': bundle })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /^Read again/ }))
    expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Anaphylaxis' })).toBeVisible()
    expect(screen.getByText('You cleared this gap. To have its bundle built again, go back and reopen the question.')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Clear this gap' })).toBeNull()
    expect(screen.getByText('There is no audio for this podcast. You can read the script.')).toBeVisible()
    expect(screen.queryByText(/Two computer voices/)).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByRole('heading', { name: page })).toBeVisible()
    expect(screen.queryByText('Give epinephrine first.')).toBeNull()
    expect(server.calls.filter(call => /^[A-Z]/.test(call))).toEqual([])
  })

  it.each([
    [{ status: 'none' }, 'There is no study bundle to read for this gap.'],
    [{ status: 'held' }, 'There is no study bundle to read for this gap.'],
    [{ status: 'needs_check' }, 'There is no study bundle to read for this gap.'],
    [{ status: 'outdated' }, 'A source changed, so this study bundle is no longer shown.'],
    [new Refusal(404, 'That flag does not exist.', 'not_found'), 'That flag does not exist.']
  ])('says so when there is nothing to read again (%j)', async (answer, message) => {
    watchMoves('/map')
    hostedServer({ ...map, '/api/flags/kgf_one/bundle': answer })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /^Read again/ }))
    expect(await screen.findByText(message)).toBeVisible()
    expect(screen.getByText(FLAG.text)).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Explanation' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Back' })).toBeVisible()
  })

  it('gives way to a question that is flagged while it is read again', async () => {
    watchMoves('/map')
    const next = { ...FLAG, id: 'kgf_two', text: 'How is asthma graded?', topic: 'Asthma' }
    hostedServer({ ...map, 'POST /api/flags': next, '/api/flags/kgf_two/bundle': { status: 'none' } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /^Read again/ }))
    await screen.findByText('Give epinephrine first.')
    await writeQuestion(user, next.text)
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    expect(await screen.findByRole('heading', { name: 'Asthma' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Clear this gap' })).toBeVisible()
    expect(screen.queryByText('Give epinephrine first.')).toBeNull()
  })

  it('says before a change that it puts the bundle away', async () => {
    watchMoves('/map')
    hostedServer({ ...map, '/api/flags': [FLAG] })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /^Edit flag/ }))
    expect(screen.getByText('Changing the question or an existing topic puts its study bundle away. Ask your assistant to build a new one.'))
      .toBeVisible()
  })

  it('says when a source of what was read no longer holds, and leaves the reopening to the resident', async () => {
    const read = shelf['/api/arxive'].entries[0]!
    const server = hostedServer({
      '/api/arxive': { entries: [{ ...read, changed: true }, { ...read, id: 'kgf_two', topic: 'Sepsis', title: 'Sepsis', changed: false }] },
      'PATCH /api/flags/kgf_one': FLAG, '/api/flags/kgf_one/bundle': { status: 'outdated' }
    })
    const user = userEvent.setup()
    render(<App />)
    const line = await screen.findByText(/^Your program has withdrawn or changed a source of something you read and cleared\./)
    expect(line).not.toHaveTextContent(/\d/)
    await user.click(within(line).getByRole('button', { name: 'See it in ArXive' }))
    const row = (await screen.findByText('Anaphylaxis')).closest('li')!
    expect(row).toHaveTextContent('Your program has withdrawn or changed a source of what you read here. Reopen the question to build a new bundle.')
    expect(within(row).queryByRole('button', { name: /^Read again/ })).toBeNull()
    expect(screen.getByText('Sepsis').closest('li')).not.toHaveTextContent(/withdrawn/)
    expect(server.calls.filter(call => /^[A-Z]/.test(call))).toEqual([])
    await user.click(within(row).getByRole('button', { name: 'Reopen question: Anaphylaxis' }))
    expect(await screen.findByRole('heading', { name: 'A source changed' })).toBeVisible()
    expect(server.calls.filter(call => /^[A-Z]/.test(call))).toEqual(['PATCH /api/flags/kgf_one'])
  })

  it.each([['every source holds', shelf['/api/arxive']], ['nobody answers', 502]])('keeps quiet on Today while %s', async (_, answer) => {
    const server = hostedServer({ '/api/arxive': answer })
    render(<App />)
    await screen.findByRole('button', { name: FLAG.text })
    await waitFor(() => expect(server.calls).toContain('/api/arxive'))
    await comeBack()
    expect(document.body).not.toHaveTextContent(/withdrawn|not answering/)
  })

  it('tells an empty shelf how topics get there', async () => {
    watchMoves('/arxive')
    hostedServer({ '/api/arxive': { entries: [] } })
    render(<App />)
    expect(await screen.findByText('Topics appear here once you have read their study bundle and cleared them.')).toBeVisible()
  })
})

describe('what the pages say', () => {
  const profile = { '/api/learner-profile': { preferences: '', podcast_minutes: 5 } }
  const stored = /^Saved in your own records on your program’s server\. No page shows them to your director, but the person who runs the server could open them\./

  it('says who could read a question or the learning notes, and promises no more', async () => {
    watchMoves('/settings')
    hostedServer(profile)
    const user = userEvent.setup()
    render(<App />)
    expect(await screen.findByText(stored)).toHaveTextContent('Your assistant uses these notes')
    await user.click(screen.getByRole('button', { name: /Flag a gap/ }))
    expect(within(box().closest('dialog')!).getByText(stored)).toHaveTextContent('What your assistant reads enters your conversation with it.')
    expect(document.body).not.toHaveTextContent(/cannot see/)
  })

  it('says beside a bundle that a director may guess who a note came from', async () => {
    hostedServer()
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    expect(await screen.findByText(/without your name, question or notes\. While few residents are enrolled, your director may still guess who it came from\./))
      .toBeVisible()
  })

  it('says under the label of a finished bundle what to do about a wrong line', async () => {
    const server = hostedServer({ '/api/flags/kgf_one/bundle': { status: 'held' } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    await screen.findByRole('heading', { name: 'Held after the second check' })
    expect(screen.queryByText(/looks wrong/)).toBeNull()
    server.answers['/api/flags/kgf_one/bundle'] = READY
    await comeBack()
    expect((await screen.findByText(READY.label)).nextElementSibling).toHaveTextContent(
      'If a line looks wrong, do not rely on it. Tell your assistant what is wrong and ask it to build this bundle again. ' +
      'Do the same for a word the voices say wrong. If the mistake is in a library text, your assistant can send your ' +
      'director a note about that text, without your name, question or notes.')
  })

  it('says how many of the quoted library texts faculty read, and nothing when they read none', async () => {
    const quoting = (read: number, ...titles: string[]) => ({
      ...READY, read_by_faculty: read, explanation: titles.map((source, n) => ({ text: `Line ${n + 1}.`, source, quote: 'Quoted.' }))
    })
    const server = hostedServer({ '/api/flags/kgf_one/bundle': quoting(0, 'Anaphylaxis', 'Asthma') })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    const label = await screen.findByText(READY.label)
    expect(screen.queryByText(/faculty have read/i)).toBeNull()
    for (const [read, titles, said] of [
      [1, ['Anaphylaxis', 'Asthma', 'Asthma'], 'Faculty have read 1 of the 2 library texts quoted here.'],
      [2, ['Anaphylaxis', 'Asthma'], 'Faculty have read 2 of the 2 library texts quoted here.'],
      [1, ['Asthma', 'Asthma'], 'Faculty have read the library text quoted here.']
    ] as const) {
      server.answers['/api/flags/kgf_one/bundle'] = quoting(read, ...titles)
      await user.click(screen.getByRole('button', { name: 'Check for a study bundle' }))
      expect(label).toContainElement(await screen.findByText(said))
    }
  })

  it('speaks only of what the map uses, and of a bundle that was read', async () => {
    watchMoves('/map')
    const cleared = { ...FLAG, status: 'addressed' }
    const read = { id: 'evt_1', flag_id: FLAG.id, event_type: 'review', outcome: 'completed', created_at: FLAG.created_at }
    hostedServer({ ...EMPTY_MAP, '/api/flags': [cleared], '/api/learning-events': [read] })
    const user = userEvent.setup()
    render(<App />)
    expect(await screen.findByText(/^Only your flags and report areas identify gaps\./)).toBeVisible()
    await user.click(screen.getByText('Learning history'))
    expect(screen.getByText(/^Study bundle read and gap cleared/)).toBeVisible()
    expect(document.body).not.toHaveTextContent(/board question|passage/i)
  })

  it.each(['/', '/tutor', '/map', '/arxive', '/settings', '/sign-in'])('names no single assistant on %s', async (path) => {
    watchMoves(path)
    hostedServer({ ...EMPTY_MAP, ...profile, '/api/arxive': { entries: [] } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /Flag a gap/ }))
    await user.click(screen.getByText('Delete my workspace'))
    expect(document.body).toHaveTextContent(/assistant/)
    expect(document.body).not.toHaveTextContent(/Claude|ChatGPT|Codex/)
  })

  it.each([
    ['a resident', {}], ['a director', { role: 'director' }], ['someone whose access has ended', { ended: true }]
  ])('shows %s what is kept, the terms and whom to ask, beside the desk', async (_, who) => {
    hostedServer({ '/api/director/sources': [] }, { ...who, contact: 'help@example.org', terms: 'https://example.org/terms' })
    render(<App />)
    const links = within(await screen.findByRole('contentinfo')).getAllByRole('link')
    expect(links.map(link => [link.textContent, link.getAttribute('href'), link.getAttribute('target')])).toEqual([
      ['What is kept here, and who can open it', '/what-is-kept', '_blank'],
      ['Terms', 'https://example.org/terms', '_blank'],
      ['help@example.org', 'mailto:help@example.org', null]
    ])
  })

  it('shows no terms and no contact that nobody has set, and none of it in a chat', async () => {
    hostedServer()
    const { unmount } = render(<App />)
    const links = within(await screen.findByRole('contentinfo')).getAllByRole('link')
    expect(links.map(link => link.textContent)).toEqual(['What is kept here, and who can open it'])
    expect(document.body).not.toHaveTextContent('Questions?')
    unmount()
    insideChat(hostedServer({}, { contact: 'help@example.org', terms: 'https://example.org/terms' }))
    render(<App />)
    expect(within(await screen.findByRole('contentinfo')).queryAllByRole('link')).toEqual([])
  })

  // The examples of the gateway's own test. The sign-in page shows the same contact.
  it.each([
    ['https://example.org/help', 'https://example.org/help'], ['(919) 555-0100', 'tel:9195550100'],
    ['+1 919 555 0100', 'tel:+19195550100'], ['The chief residents, room 4', null], ['http://example.org/help', null],
    ['javascript:alert(1)', null], ['help@example.org?bcc=other@example.org', null], ['https://example.org/" onclick="alert(1)', null]
  ])('makes a contact a link only where that is safe (%s)', async (contact, address) => {
    hostedServer({}, { contact })
    render(<App />)
    const line = await screen.findByText(/^Questions\? Ask/)
    expect(line).toHaveTextContent(`Questions? Ask ${contact}`)
    expect(within(line).queryByRole('link')?.getAttribute('href') ?? null).toBe(address)
  })

  it('describes itself in words that fit every copy', () => {
    for (const file of ['index.html', 'public/manifest.webmanifest']) {
      const text = readFileSync(resolve(file), 'utf8')
      expect(text).toContain('A workspace for clinical learning.')
      expect(text).not.toMatch(/Mac\b/)
    }
  })
})

describe('when the server does not answer', () => {
  const plain = 'Vademecum is not answering right now. Check what was saved, then try again in a few minutes.'
  const technical = /\bSource\b|script|this machine|offline|local|\/login|\b50\d\b/i
  const crash = new Refusal(500, 'Something went wrong on this machine. The correlation id matches the local log line.', 'internal_error')
  // The last one is a bare answer from something between the browser and Vademecum.
  const failures = ['no connection' as const, crash, 502, new Refusal(503, 'Start it there with ./scripts/dev.sh.', 'unreachable'), 404]

  it.each(failures)('says so in plain words on the first screen', async (down) => {
    for (const chat of [false, true]) {
      const server = hostedServer()
      if (chat) insideChat(server)
      server.down = down
      const { unmount } = render(<App />)
      expect(await screen.findByText(plain)).toBeVisible()
      expect(document.body).not.toHaveTextContent(technical)
      server.down = null
      await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
      expect(await screen.findByRole('button', { name: FLAG.text })).toBeVisible()
      unmount()
    }
  })

  it.each([...failures, 200])('says so in plain words on every page and in the flag box', async (down) => {
    const server = hostedServer()
    const user = userEvent.setup()
    render(<App />)
    await screen.findByText(FLAG.text)
    server.down = down
    for (const page of ['Tutor', 'Improvement Map', 'ArXive', 'Settings', 'Today']) {
      await user.click(screen.getByRole('link', { name: page }))
      expect((await screen.findAllByText(plain))[0]).toBeVisible()
      expect(document.body).not.toHaveTextContent(technical)
    }
    await writeQuestion(user, 'Half a question')
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    expect(await within(document.querySelector('dialog')!).findByRole('alert')).toHaveTextContent(plain)
    expect(box()).toHaveValue('Half a question')
    expect(document.body).not.toHaveTextContent(technical)
  })

  it('does not name a place while a shared page loads', async () => {
    watchMoves('/arxive')
    hostedServer()
    const answer = fetch
    vi.stubGlobal('fetch', vi.fn((url: string, init: RequestInit) => url === '/api/arxive' ? new Promise(() => {}) : answer(url, init)))
    render(<App />)
    const page = (await screen.findByRole('navigation')).closest('.app')!
    expect(page.querySelector('main')).toHaveTextContent('Loading…')
    expect(document.body).not.toHaveTextContent(/from source/)
  })

  it.each([
    ['/arxive', 'Reopen question', 'PATCH /api/flags/kgf_one'],
    ['/settings', 'Check for new literature now', 'POST /api/literature/check'],
    ['/settings', 'Stop watching', 'PATCH /api/literature/topics/top_1']
  ])('says so after an action on %s (%s)', async (path, button, call) => {
    watchMoves(path)
    const server = hostedServer({
      '/api/arxive': { entries: [{ id: FLAG.id, topic: 'Anaphylaxis', title: 'Anaphylaxis', specialty_id: null, reviewed_at: FLAG.created_at, review_count: 1 }] },
      '/api/learner-profile': { preferences: '', podcast_minutes: 5 }, '/api/assistants': { address: 'https://desk.example/mcp', items: [] },
      '/api/literature/settings': { enabled: true, weekly_enabled: false, interval_hours: 168, preferred_journals: [], guidelines_first: true },
      '/api/literature/topics': [{ id: 'top_1', label: 'Sepsis', query: 'sepsis', enabled: true, consecutive_failures: 0 }]
    }, { literature: true })
    const user = userEvent.setup()
    render(<App />)
    if (button === 'Stop watching') await user.click(await screen.findByText('Watched topics'))
    const press = await screen.findByRole('button', { name: new RegExp('^' + button) })
    server.answers[call] = crash
    await user.click(press)
    expect(await screen.findByText(new RegExp('^' + plain))).toBeVisible()
    expect(document.body).not.toHaveTextContent(/this machine|local/)
  })

  it('gives the reason when the server refuses, and no address when the sign-in ended', async () => {
    watchMoves()
    const server = hostedServer({ 'POST /api/flags': new Refusal(409, 'Flag a general learning question without a personal source.', 'personal') })
    const user = userEvent.setup()
    render(<App />)
    await writeQuestion(user, 'Half a question')
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    expect(await screen.findByText('Flag a general learning question without a personal source.')).toBeInTheDocument()
    server.down = new Refusal(401, 'You are not signed in to Vademecum. Sign in at /login.', 'unauthenticated')
    await user.click(screen.getByRole('button', { name: 'Close' }))
    await user.click(screen.getByRole('link', { name: 'Tutor' }))
    expect(await screen.findByText('Your sign-in ended.')).toBeVisible()
    expect(document.body).not.toHaveTextContent('/login')
  })
})

describe('only what works on this server', () => {
  const optional = ['Literature', 'See what other learners are reviewing', 'Literature settings', 'Subspecialties to watch', 'Case series']

  /** The optional headings and switches found on Today and in Settings. */
  async function found(access: Record<string, unknown>) {
    const server = hostedServer({
      ...EMPTY_MAP, '/api/learner-profile': { preferences: '', podcast_minutes: 5 },
      '/api/improvement-map': { topics: [], report_areas: [], specialties: [{ id: 'cardiology', name: 'Cardiology' }] }
    }, access)
    const user = userEvent.setup()
    const { unmount } = render(<App />)
    const seen: string[] = []
    for (const page of ['Today', 'Settings']) {
      await user.click(await screen.findByRole('link', { name: page }))
      await screen.findByRole('heading', { name: page })
      await waitFor(() => expect(document.querySelector('main')).not.toHaveTextContent(/Loading|Reading…/))
      seen.push(...optional.filter(words => screen.queryByText(words)))
    }
    unmount()
    return { seen, asked: server.calls.filter(call => /literature|cases|review-topics/.test(call)) }
  }

  it('shows neither papers nor weekly topics where both are off, and does not ask for them', async () => {
    expect(await found({ literature: false, review_topics: false })).toEqual({ seen: [], asked: [] })
  })

  it('brings each of them back where it is on, and never the case series', async () => {
    const papers = await found({ literature: true, review_topics: false })
    expect(papers.seen).toEqual(['Literature', 'Literature settings', 'Subspecialties to watch'])
    expect(papers.asked.join()).not.toContain('cases')
    expect((await found({ literature: false, review_topics: true })).seen).toEqual(['See what other learners are reviewing'])
  })
})

describe('goals and scores', () => {
  const goal = { id: 'plan_1', title: 'Read about sepsis', origin: 'resident', status: 'active', description: 'Two reviews first', due_on: '2027-03-03' }
  const objective = { ...goal, id: 'obj_1', title: 'Trial design', origin: 'program', description: 'masking', due_on: null }
  const plan = (...items: object[]) => ({ title: 'My plan', items })
  const row = (words: string) => screen.getByText(words).closest('li')!
  const button = (name: string) => screen.getByRole('button', { name })
  /** What was sent to the server with a body. */
  const sent = () => vi.mocked(fetch).mock.calls.flatMap(([url, init]) => init?.body ? [[init.method, url, JSON.parse(String(init.body))]] : [])

  it('shows the note, the date and the pause of a goal, and calls no date late', async () => {
    const paused = { ...goal, id: 'plan_2', title: 'Lead a journal club', status: 'paused', description: '', due_on: '2020-01-31' }
    const server = hostedServer({ '/api/learning-plan': plan(goal, paused), 'PATCH /api/learning-plan/items/plan_2': {} })
    const user = userEvent.setup()
    render(<App />)
    await screen.findByText('Read about sepsis')
    expect(row('Read about sepsis')).toHaveTextContent(/Two reviews first.*By March 3, 2027/)
    expect(row('Read about sepsis')).not.toHaveTextContent('Paused')
    expect(row('Lead a journal club').textContent).toBe('Lead a journal clubBy January 31, 2020PausedFlag a questionResume goalEditRemove')
    server.answers['/api/learning-plan'] = plan(goal, { ...paused, status: 'active' })
    await user.click(button('Resume goal: Lead a journal club'))
    expect(await screen.findByRole('button', { name: 'Complete goal: Lead a journal club' })).toBeVisible()
    expect(sent()).toEqual([['PATCH', '/api/learning-plan/items/plan_2', { status: 'active' }]])
  })

  it('shows the day of an exam in words, and an exam without a day as it is', async () => {
    watchMoves('/map')
    const score = { id: 'score_1', exam_name: 'ITE', score_value: 24, score_label: '', taken_on: '2026-10-01' }
    hostedServer({ ...EMPTY_MAP, '/api/board-scores': [score, { ...score, id: 'score_2', exam_name: 'Shelf exam', taken_on: null }] })
    render(<App />)
    await screen.findByText('ITE')
    expect(row('ITE').textContent).toBe(`ITE · 24 · ${dayLabel('2026-10-01')}Remove`)
    expect(row('Shelf exam').textContent).toBe('Shelf exam · 24Remove')
  })

  it('sends only what was changed in a goal, and an emptied date as empty', async () => {
    const server = hostedServer({ '/api/learning-plan': plan(goal), 'PATCH /api/learning-plan/items/plan_1': {} })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Edit goal: Read about sepsis' }))
    await user.type(screen.getByLabelText('Note (optional)'), ' and more')
    await user.click(button('Cancel'))
    expect(row('Read about sepsis')).toHaveTextContent(/Two reviews firstBy/)
    await user.click(button('Edit goal: Read about sepsis'))
    expect(screen.getByLabelText('Edit goal')).toHaveValue('Read about sepsis')
    expect(screen.getByLabelText('Note (optional)')).toHaveValue('Two reviews first')
    expect(screen.getByLabelText('Goal date (optional)')).toHaveValue('2027-03-03')
    await user.clear(screen.getByLabelText('Goal date (optional)'))
    server.answers['/api/learning-plan'] = plan({ ...goal, due_on: null })
    await user.click(button('Save goal'))
    await waitFor(() => expect(screen.queryByText(/^By /)).toBeNull())
    expect(sent()).toEqual([['PATCH', '/api/learning-plan/items/plan_1', { due_on: '' }]])
  })

  it('folds the objectives of the program below the own goals, with nothing to change them', async () => {
    hostedServer({ '/api/learning-plan': plan(goal, objective) })
    render(<App />)
    const fold = (await screen.findByText('Program objectives')).closest('details')!
    expect(fold).not.toHaveAttribute('open')
    expect(row('Read about sepsis').compareDocumentPosition(fold)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    expect(fold).toHaveTextContent(/Trial designmasking/)
    expect([...fold.querySelectorAll('button')].map(found => found.textContent)).toEqual(['Flag a question'])
  })

  it.each([
    ['a goal', 'Today', 'DELETE /api/learning-plan/items/plan_1', 'Read about sepsis', 'Delete goal'],
    ['an exam score', 'Improvement Map', 'DELETE /api/board-scores/score_1', `ITE, 24, ${dayLabel('2026-05-12')}`, 'Delete result'],
    ['a report area', 'Improvement Map', 'DELETE /api/pilot/report-areas/rep_1', 'Methods, Mock exam', 'Delete report line']
  ])('removes %s in two steps, in the browser only, and says when it did not work', async (_, page, call, name, last) => {
    const filled = { ...EMPTY_MAP, '/api/learning-plan': plan(goal), '/api/board-scores': [
      { id: 'score_1', exam_name: 'ITE', score_value: 24, score_label: '', taken_on: '2026-05-12' }],
      '/api/improvement-map': { topics: [], report_areas: [{ report_id: 'rep_1', report: 'Mock exam', topic: 'Methods', quote: 'Methods below', standing: 'below' }] } }
    const server = hostedServer({ ...filled, [call]: 502 })
    const user = userEvent.setup()
    const { unmount } = render(<App />)
    await user.click(await screen.findByRole('link', { name: page }))
    await user.click(await screen.findByRole('button', { name: `Remove: ${name}` }))
    await user.click(button(`Cancel: ${name}`))
    expect(screen.queryByRole('button', { name: `${last}: ${name}` })).toBeNull()
    await user.click(button(`Remove: ${name}`))
    expect(server.calls).not.toContain(call)
    await user.click(button(`${last}: ${name}`))
    expect(await screen.findByRole('alert')).toBeVisible()
    Object.assign(server.answers, { [call]: 204, '/api/learning-plan': plan(), ...EMPTY_MAP })
    await user.click(button(`${last}: ${name}`))
    await waitFor(() => expect(screen.queryByRole('button', { name: `Cancel: ${name}` })).toBeNull())
    expect(screen.queryByRole('alert')).toBeNull()
    expect(server.calls.filter(made => made.startsWith('DELETE'))).toEqual([call, call])
    unmount()
    insideChat(hostedServer(filled))
    render(<App />)
    await user.click(await screen.findByRole('link', { name: page }))
    expect((await screen.findAllByText(name.split(',')[0]!)).length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: /^Remove/ })).toBeNull()
  })

  it.each(['America/Los_Angeles', 'UTC', 'Pacific/Auckland'])('names the same day in %s, and shows what it cannot read as it is', zone => {
    vi.stubEnv('TZ', zone)
    expect(dayLabel('2027-03-03')).toBe('March 3, 2027')
    expect(dayLabel('sometime after Easter')).toBe('sometime after Easter')
    vi.unstubAllEnvs()
  })
})

describe('names, focus and announcements', () => {
  const second = { ...FLAG, id: 'kgf_two', text: 'How is asthma graded?' }
  const cleared = { ...FLAG, id: 'kgf_three', text: 'How is sepsis found early?', status: 'addressed' }
  const goal = { id: 'plan_1', title: 'Read about sepsis', origin: 'resident', status: 'active', description: '' }
  const area = { report_id: 'rep_1', report: 'Mock exam', topic: 'Methods', quote: 'Methods below', standing: 'below' }
  const shelved = { id: 'kgf_three', topic: 'Sepsis', title: 'Sepsis', specialty_id: null, reviewed_at: FLAG.created_at, review_count: 1 }
  const paper = { id: 'upd_1', pmid: '1', title: 'A trial', journal: 'J', published_on: '2026', topic_label: 'Sepsis', state: 'unread' }
  const topic = { id: 'top_1', label: 'Sepsis', query: 'sepsis', enabled: true, consecutive_failures: 0 }
  const score = { id: 'score_1', exam_name: 'ITE', score_value: 24, score_label: '', taken_on: '2026-05-12' }
  const read = { id: 'evt_1', flag_id: 'kgf_three', event_type: 'review', outcome: 'completed', created_at: FLAG.created_at }
  // Two or more of everything that a page lists.
  const full = {
    ...EMPTY_MAP, '/api/flags': [FLAG, second, cleared, { ...cleared, id: 'kgf_four', text: 'How is shock treated?' }],
    '/api/learning-events': [read, { ...read, id: 'evt_2', flag_id: 'kgf_four' }],
    '/api/pilot/gaps?page=0': { items: [{ flag: FLAG, bundle: 'none' }, { flag: second, bundle: 'none' }], more: false },
    '/api/learning-plan': { title: 'My plan', items: [goal, { ...goal, id: 'plan_2', title: 'Practice statistics' },
      { ...goal, id: 'plan_3', title: 'Lead a journal club', status: 'completed' }, { ...goal, id: 'plan_4', title: 'Present a case', status: 'completed' },
      { ...goal, id: 'plan_5', title: 'Teach a session', status: 'paused' }, { ...goal, id: 'plan_6', title: 'Write a report', status: 'paused' },
      { ...goal, id: 'obj_1', title: 'Trial design', origin: 'program' }, { ...goal, id: 'obj_2', title: 'Cohorts', origin: 'program' }] },
    '/api/board-scores': [score, { ...score, id: 'score_2', taken_on: null }],
    '/api/improvement-map': { topics: [], report_areas: [area, { ...area, report_id: 'rep_2', report: 'Second exam' }] },
    '/api/arxive': { entries: [shelved, { ...shelved, id: 'kgf_four', topic: 'Shock', title: 'Shock' }] },
    '/api/literature/updates?limit=5': [paper, { ...paper, id: 'upd_2', pmid: '2', title: 'A review' }],
    '/api/literature/topics': [topic, { ...topic, id: 'top_2', label: 'Shock' }],
    '/api/learner-profile': { preferences: '', podcast_minutes: 5 },
    '/api/assistants': { address: 'https://desk.example/mcp', items: [
      { id: 'one', name: 'Claude', site: 'claude.ai', last_used: '2026-12-20T10:00:00Z' },
      { id: 'two', name: 'Claude', site: 'claude.ai', last_used: '2026-12-20T10:30:00Z' }] }
  }

  it('names the open page in the title of the tab, and nothing once the desk is closed', async () => {
    const server = hostedServer({ ...full, '/api/flags/kgf_one/bundle': { status: 'none' } })
    const user = userEvent.setup()
    render(<App />)
    await screen.findByRole('navigation')
    for (const page of ['Tutor', 'Improvement Map', 'ArXive', 'Settings', 'Today']) {
      await user.click(screen.getByRole('link', { name: page }))
      expect(document.title).toBe(`${page} · Vademecum`)
      expect((await screen.findAllByRole('heading', { level: 2 }))[0]).toHaveTextContent(page)
    }
    server.answers['/api/pilot/access'] = new Refusal(403, 'Your access is paused.', 'access_paused')
    await comeBack()
    expect(document.title).toBe('Vademecum')
  })

  it.each(['/', '/tutor', '/map', '/arxive', '/settings', '/sign-in'])('gives every button on %s its own name', async (path) => {
    watchMoves(path)
    const server = hostedServer(full, { literature: true, review_topics: true })
    const user = userEvent.setup()
    render(<App />)
    await screen.findByRole('navigation')
    await waitFor(() => expect(document.querySelector('main')).not.toHaveTextContent(/Loading|Reading…/))
    for (const details of document.querySelectorAll('main details')) details.setAttribute('open', '')
    for (const first of screen.queryAllByRole('button', { name: /^(Remove|Disconnect): / })) await user.click(first)
    const names = within(document.querySelector('main')!).getAllByRole('button').map(button => {
      const words = button.textContent!
      const name = button.getAttribute('aria-label') ?? words
      if (/^\w/.test(words)) expect(name).toContain(words)
      return name
    })
    expect(names.length).toBeGreaterThan(2)
    // What opens a fold is a button too, for a screen reader.
    for (const fold of document.querySelectorAll('main summary')) names.push(fold.getAttribute('aria-label') ?? fold.textContent!)
    expect(names.filter((name, index) => names.indexOf(name) !== index)).toEqual([])
    expect(server.calls.filter(call => /^[A-Z]/.test(call))).toEqual([])
  })

  it('names the goal and the report line that a new question is about', async () => {
    hostedServer(full)
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Flag a question about Read about sepsis' }))
    expect(box()).toHaveValue('Read about sepsis')
  })

  it('goes on at the question that was opened, saved or read again, and at the message after clearing', async () => {
    hostedServer({ ...full, 'POST /api/flags': { ...second, topic: 'Asthma' }, '/api/flags/kgf_two/bundle': { status: 'none' },
      'POST /api/flags/kgf_two/clear': { id: null, reviewed_at: null, cleared: true }, '/api/flags/kgf_three/bundle': { status: 'none' } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    expect(screen.getByRole('heading', { name: 'Anaphylaxis' })).toHaveFocus()
    await writeQuestion(user, second.text)
    await user.keyboard('{Control>}s{/Control}')
    expect(await screen.findByRole('heading', { name: 'Asthma' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Clear this gap' }))
    expect(await screen.findByText(/^Gap cleared/)).toHaveFocus()
    await user.click(await screen.findByRole('button', { name: `Read again: ${cleared.text}` }))
    expect(screen.getByRole('heading', { name: 'Anaphylaxis' })).toHaveFocus()
  })

  it('announces what happened to the bundle of an open question', async () => {
    const bundle = '/api/flags/kgf_one/bundle'
    const server = hostedServer({ [bundle]: { status: 'none' } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    const line = document.querySelector('main [role="status"]')
    await waitFor(() => expect(line).toHaveTextContent(/^No study bundle yet$/))
    for (const [answer, words] of [
      [{ status: 'needs_check' }, 'Waiting for its second check'],
      [{ ...READY, podcast: { ...READY.podcast, audio: 'preparing' } }, 'Study bundle ready. Its audio is being made.'],
      [READY, 'Study bundle ready. You can listen to the podcast.']
    ] as const) {
      server.answers[bundle] = answer
      await comeBack()
      await waitFor(() => expect(line!.textContent).toBe(words))
      expect(line).toBeInTheDocument()
    }
  })

  it.each([['MacIntel', '⌘'], ['iPhone', '⌘'], ['Win32', 'Ctrl '], ['Linux x86_64', 'Ctrl ']])(
    'writes the shortcuts as a %s keyboard has them', async (platform, key) => {
      vi.spyOn(navigator, 'platform', 'get').mockReturnValue(platform)
      hostedServer()
      const user = userEvent.setup()
      render(<App />)
      await user.click(await screen.findByRole('button', { name: 'Flag a gap' }))
      expect([...document.querySelectorAll('kbd')].map(hint => hint.textContent)).toEqual([key + 'K', key + 'S'])
    })

  it('never names the topic on a lock screen', async () => {
    const mediaSession: { metadata: object | null } = { metadata: null }
    Object.defineProperty(navigator, 'mediaSession', { value: mediaSession, configurable: true })
    vi.stubGlobal('MediaMetadata', class { constructor(details: object) { Object.assign(this, details) } })
    hostedServer({ '/api/flags/kgf_one/bundle/podcast': 'sound' })
    const user = userEvent.setup()
    render(<App />)
    await startPodcast(user)
    expect(mediaSession.metadata).toEqual({ title: 'Study podcast', artist: 'Vademecum' })
    expect(document.title).not.toContain('Anaphylaxis')
    await user.click(screen.getByRole('link', { name: 'Today' }))
    expect(mediaSession.metadata).toBeNull()
  })

  it('starts the Tab key at a link to the content', async () => {
    const server = hostedServer()
    const user = userEvent.setup()
    const { unmount } = render(<App />)
    await screen.findByRole('navigation')
    await user.tab()
    expect(screen.getByRole('link', { name: 'Skip to content' })).toHaveFocus()
    expect(document.querySelector(document.activeElement!.getAttribute('href')!)).toBe(screen.getByRole('main'))
    unmount()
    // Inside a chat the address of the page belongs to the chat, so nothing points into it.
    insideChat(server)
    render(<App />)
    await screen.findByRole('navigation')
    expect(screen.queryByRole('link', { name: 'Skip to content' })).toBeNull()
  })
})

describe('the card in a chat', () => {
  /** What the gateway lets through from a chat, from its own list in Python. A pattern with choices counts once for each. */
  function letThrough(): { method: string; path: RegExp }[] {
    const source = readFileSync(resolve('../mcp/src/vademecum_mcp/tools/app.py'), 'utf8')
    const id = /^ID = r"(.+)"$/m.exec(source)![1]!
    const lines = /^PILOT_ALLOWED = \(\n([^]*?)\n\)$/m.exec(source)![1]!.split('\n')
    const each = (pattern: string): string[] => {
      const [group, choices, optional] = /\(\?:(.*?)\)(\??)/.exec(pattern) ?? []
      return group === undefined ? [pattern]
        : [...choices!.split('|'), ...optional ? [''] : []].flatMap(choice => each(pattern.replace(group, choice)))
    }
    return lines.flatMap(line => {
      const [, method, pattern] = /^ {4}\("(\w+)", rf?"(.+)"\),$/.exec(line)!
      return each(pattern!).map(path => ({ method: method!, path: new RegExp(`^${path.replace('{ID}', id)}$`) }))
    })
  }

  it('asks for what the gateway lets through, for all of it and for nothing else', async () => {
    const server = hostedServer({
      ...EMPTY_MAP, '/api/flags': [FLAG], '/api/arxive': { entries: [] }, '/api/learner-profile': { preferences: '', podcast_minutes: 5 },
      '/api/learning-plan': { title: 'My plan', items: [{ id: 'plan_1', title: 'Read about sepsis', origin: 'resident', status: 'active', description: '', due_on: null }] },
      '/api/literature/updates?limit=5': [{ id: 'upd_1', pmid: '1', title: 'A trial', journal: 'J', published_on: '2026', topic_label: 'Sepsis', state: 'unread' }],
      '/api/literature/topics': [{ id: 'top_1', label: 'Sepsis', query: 'sepsis', enabled: true, consecutive_failures: 0 }],
      '/api/literature/settings': { enabled: true, weekly_enabled: false, interval_hours: 168, preferred_journals: [], guidelines_first: true },
      'POST /api/flags': FLAG, 'POST /api/flags/kgf_one/clear': { id: null, reviewed_at: null, cleared: true }
    }, { literature: true, review_topics: true })
    const { tools } = insideChat(server)
    const user = userEvent.setup()
    render(<App />)
    const open = async (page: string) => user.click(await screen.findByRole('link', { name: page }))
    const write = (label: string, words: string) => user.type(screen.getByLabelText(label), words)
    const press = async (name: string, role = 'button') => user.click(await waitFor(() => {
      for (const fold of document.querySelectorAll('main details')) fold.setAttribute('open', '')
      const found = screen.getByRole(role, { name })
      expect(found).toBeEnabled()
      return found
    }))
    await press('Complete goal: Read about sepsis')
    expect(screen.queryByText('See what other learners are reviewing')).toBeNull()
    await write('Personal goal', 'Lead a journal club')
    await press('Add goal')
    await press('Mark read: A trial')
    await writeQuestion(user, FLAG.text)
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    await press('Clear this gap')
    await press(`Edit flag: ${FLAG.text}`)
    await press('Save changes')
    await write('Exam', 'ITE')
    await write('Score or result', '24')
    await press('Save result')
    await open('ArXive')
    await open('Settings')
    await press('Save preferences')
    await press('Check weekly while Vademecum is running', 'switch')
    await press('Check for new literature now')
    await press('Stop watching: Sepsis')
    await write('Topic name', 'Shock')
    await write('Search words', 'shock')
    await press('Add topic')
    const list = letThrough()
    const asked = server.calls.map(call => call.startsWith('/') ? `GET ${call}` : call)
    const meets = (call: string, entry: typeof list[number]) => call.startsWith(entry.method + ' ') && entry.path.test(call.split(' ')[1]!)
    expect(asked.filter(call => !list.some(entry => meets(call, entry)))).toEqual([])
    expect(list.filter(entry => !asked.some(call => meets(call, entry)))).toEqual([])
    expect(new Set(tools)).toEqual(new Set(['app_request']))
    expect(fetch).not.toHaveBeenCalled()
  })
})

describe('who is not let in, and who has left', () => {
  const access = '/api/pilot/access'
  const welcome = { role: 'resident', program: 'Training', last_day: '2030-06-30', ended: false }

  it('says in the server’s words that a program has not let someone in yet, and opens by itself', async () => {
    const waiting = 'You are signed in, but your program has not let you in yet. Tell them the handle you chose. This page opens by itself.'
    const server = hostedServer({ [access]: new Refusal(403, waiting, 'not_enrolled') })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<App />)
    expect(await screen.findByText(waiting)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Sign out' })).toBeVisible()
    expect(screen.queryByText('Export or delete my records')).toBeNull()
    server.answers[access] = welcome
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(await screen.findByRole('button', { name: FLAG.text })).toBeVisible()
  })

  it('leaves a resident whose access has ended the record controls and nothing else', async () => {
    const moves = watchMoves()
    const server = hostedServer({
      [access]: { ...welcome, ended: true }, 'DELETE /api/workspace': {},
      '/api/workspace/export': { tables: {} }, '/api/workspace/export?format=page': 'the page as it was sent'
    })
    const files: Blob[] = []
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: (file: Blob) => `blob:${files.push(file)}`, revokeObjectURL: vi.fn() }))
    const saved: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download) })
    const user = userEvent.setup()
    render(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent(/^Your access has ended\. You can still download or delete your records\.$/)
    expect(screen.getByRole('banner')).toContainElement(screen.getByRole('button', { name: 'Sign out' }))
    for (const [role, name] of [['navigation', undefined], ['button', 'Your sign-in']] as const) {
      expect(screen.queryByRole(role, { name })).toBeNull()
    }
    expect(screen.queryByText(/access lasts/)).toBeNull()
    expect(screen.getAllByText('Export or delete my records')).toHaveLength(1)
    const toRead = screen.getByRole('button', { name: 'Download as a page' })
    expect(toRead.parentElement).toHaveTextContent(/To read, print and keep\.$/)
    await user.click(toRead)
    const forPrograms = screen.getByRole('button', { name: 'Download as a data file' })
    expect(forPrograms.parentElement).toHaveTextContent(/For use in another program\.$/)
    await user.click(forPrograms)
    await waitFor(() => expect(saved).toEqual(['vademecum.html', 'vademecum.json']))
    const words = (file: Blob) => new Promise(done => {
      const reader = Object.assign(new FileReader(), { onload: () => done(reader.result) })
      reader.readAsText(file)
    })
    expect(await Promise.all(files.map(words))).toEqual(['"the page as it was sent"', '{\n  "tables": {}\n}'])
    await user.click(screen.getByText('Delete my workspace'))
    await user.type(screen.getByLabelText('Type “delete everything” to confirm'), 'delete everything')
    await user.click(screen.getByRole('button', { name: 'Permanently delete my records' }))
    await waitFor(() => expect(moves.replace).toHaveBeenCalledWith('/login'))
    expect(new Set(server.calls)).toEqual(new Set([
      '/api/health', access, '/api/workspace/export?format=page', '/api/workspace/export', 'DELETE /api/workspace'
    ]))
  })

  it('closes an open desk on the last day, and says before it to download the records', async () => {
    const server = hostedServer({ [access]: welcome })
    render(<App />)
    // Midnight of the first of July in London is still June in America.
    expect(await screen.findByText('Your access lasts through June 30, 2030. Download your records by then.')).toBeVisible()
    server.answers[access] = { ...welcome, ended: true }
    await comeBack()
    expect(await screen.findByText(/^Your access has ended/)).toBeVisible()
    expect(screen.queryByText(FLAG.text)).toBeNull()
  })

  it.each([
    ['browser_only', 'Open the browser desk to manage your program.'],
    ['access_ended', 'Your access has ended. You can still download or delete your records.']
  ])('names the address of the browser desk in a chat (%s)', async (code, message) => {
    const { opened } = insideChat(hostedServer({ [access]: new Refusal(403, message, code) }))
    render(<App />)
    expect(await screen.findByText(message)).toBeVisible()
    opened({ app: 'vademecum', view: 'today', in_browser: 'https://desk.example' })
    expect(await screen.findByRole('link', { name: 'https://desk.example' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Check again' })).toBeNull()
  })

  it('sends a resident from a chat to the browser desk to download their records before the last day', async () => {
    const { opened } = insideChat(hostedServer({ [access]: welcome }))
    render(<App />)
    const line = await screen.findByText(/^Your access lasts through .+ Open Vademecum in your browser to download your records by then\.$/)
    expect(screen.queryByText('Export or delete my records')).toBeNull()
    opened({ app: 'vademecum', view: 'today', in_browser: 'https://desk.example' })
    expect(await within(line).findByRole('link', { name: 'https://desk.example' })).toBeVisible()
  })

  it('lets someone in a chat ask again, because no page looks by itself there', async () => {
    const server = hostedServer({ [access]: new Refusal(403, 'Your program has not let you in yet.', 'not_enrolled') })
    insideChat(server)
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const looksOnlyWhenAsked = async () => {
      const asked = server.calls.length
      await later(60_000)
      await comeBack()
      expect(server.calls).toHaveLength(asked)
    }
    render(<App />)
    const again = await screen.findByRole('button', { name: 'Check again' })
    await looksOnlyWhenAsked()
    server.answers[access] = welcome
    await user.click(again)
    expect(await screen.findByRole('button', { name: FLAG.text })).toBeVisible()
    await looksOnlyWhenAsked()
  })
})

describe('a tab left open across a release', () => {
  const page = (build: string) => new Response(`<script type="module" src="/assets/main-${build}.js"></script>`)

  /** The app on screen is build AAAA1111. The server has BBBB2222 now. */
  function released() {
    const script = document.createElement('script')
    script.setAttribute('src', '/assets/main-AAAA1111.js')
    script.type = 'text/plain'
    document.head.append(script)
    const answer = fetch
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) =>
      String(url).startsWith('/?build-check=') ? page('BBBB2222') : answer(url, init)))
    return () => script.remove()
  }

  it('loads the new app by itself on return when nothing would be lost', async () => {
    const moves = watchMoves()
    hostedServer()
    const undo = released()
    render(<App />)
    await screen.findByText(FLAG.text)
    await comeBack()
    await waitFor(() => expect(moves.replace).toHaveBeenCalledWith(expect.stringContaining('build=BBBB2222')))
    undo()
  })

  it.each(['typed', 'playing'])('offers it in one line while something is %s', async (what) => {
    const moves = watchMoves()
    hostedServer({ '/api/flags/kgf_one/bundle/podcast': 'sound' })
    const undo = released()
    const user = userEvent.setup()
    render(<App />)
    if (what === 'typed') await writeQuestion(user, 'Half a question')
    else await startPodcast(user)
    await comeBack()
    expect(await screen.findByText('A newer Vademecum is ready. Reload when you are done here.')).toBeInTheDocument()
    expect(moves.replace).not.toHaveBeenCalled()
    undo()
  })
})
