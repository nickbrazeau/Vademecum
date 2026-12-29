/** The resident's desk through the ordinary troubles of a day: dead spots, releases, an ended sign-in. */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { dayLabel, momentLabel } from '../src/lib/format'
import { resetHost } from '../src/lib/host'
import { EMPTY_MAP, FLAG, READ, READY, Refusal, comeBack, holdBack, hostedServer, insideChat, watchMoves } from './hostedServer'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  Reflect.deleteProperty(navigator, 'mediaSession')
  resetHost()
})

const box = () => document.querySelector('dialog[open] textarea') as HTMLTextAreaElement
const again = () => screen.getByRole('link', { name: 'Sign in again' })
const later = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })
/** What was sent to the server with a body. */
const sent = () => vi.mocked(fetch).mock.calls.flatMap(([url, init]) => init?.body ? [[init.method, url, JSON.parse(String(init.body))]] : [])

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

  it.each([
    ['how they learn', 'Settings', null, 'What helps you learn', 'Save preferences', 'Read them first.'],
    ['a goal', 'Today', null, 'Personal goal', 'Add goal', ''],
    ['an exam result', 'Improvement Map', 'Record an exam result', 'Exam', 'Save result', ''],
    ['a report line', 'Improvement Map', 'Add an area from a report', 'Exact report line', 'Add report area', '']
  ])('keeps what was typed about %s when the page is left, in memory only, until it is saved', async (_, page, fold, field, save, stood) => {
    const moves = watchMoves()
    const server = hostedServer({ ...EMPTY_MAP, '/api/learner-profile': { preferences: stood, podcast_minutes: 5 },
      'PUT /api/learner-profile': {}, 'POST /api/learning-plan/items': {}, 'POST /api/board-scores': {}, 'POST /api/pilot/report-areas': {} })
    const user = userEvent.setup()
    const go = (name: string) => user.click(screen.getByRole('link', { name }))
    render(<App />)
    await screen.findByRole('navigation')
    await go(page)
    if (fold) await user.click(await screen.findByText(fold))
    await user.type(await screen.findByLabelText(field), 'Half a thought')
    await go('Tutor')
    expect(screen.queryByLabelText(field)).toBeNull()
    server.down = 401
    await comeBack()
    expect(again()).toBeVisible()  // The words are out of sight and still count.
    expect(moves.assign).not.toHaveBeenCalled()
    server.down = null
    await comeBack()
    await go(page)
    expect(await screen.findByLabelText(field)).toHaveValue(stood + 'Half a thought')
    if (fold) expect(screen.getByText(fold).closest('details')).toHaveAttribute('open')
    expect(JSON.stringify(window.localStorage)).not.toContain('Half')
    for (const other of screen.getByLabelText(field).closest('form')!.querySelectorAll('input, select')) {
      if (other instanceof HTMLSelectElement) await user.selectOptions(other, 'below')
      else if ((other as HTMLInputElement).type === 'text' && !(other as HTMLInputElement).value) await user.type(other, 'ITE')
    }
    server.answers['/api/learner-profile'] = { preferences: stood + 'Half a thought', podcast_minutes: 5 }
    await user.click(screen.getByRole('button', { name: save }))
    await screen.findByText(/^Saved\./)
    await go('Tutor')
    server.answers['/api/learner-profile'] = { preferences: stood, podcast_minutes: 5 }
    await go(page)
    expect(await screen.findByLabelText(field)).toHaveValue(stood)
  })

  it('keeps the changes of a goal and of a flag when the page is left or the list goes on to another page', async () => {
    const flags = Array.from({ length: 11 }, (_, n) => ({ ...FLAG, id: `kgf_${n}`, text: `Question ${n}` }))
    const server = hostedServer({ ...EMPTY_MAP, '/api/flags': flags,
      '/api/learning-plan': { title: 'My plan', items: [{ id: 'plan_1', title: 'Read', origin: 'resident', status: 'active', description: '' }] } })
    const user = userEvent.setup()
    const press = async (name: string) => user.click(await screen.findByRole('button', { name }))
    render(<App />)
    await press('Edit goal: Read')
    await user.type(screen.getByLabelText('Note (optional)'), 'Half a thought')
    await user.click(screen.getByRole('link', { name: 'Improvement Map' }))
    await press('Edit flag: Question 3')
    await user.type(screen.getByLabelText('Question'), ' in children')
    await press('Older flags')
    expect(screen.queryByLabelText('Question')).toBeNull()
    await press('Newer flags')
    expect(screen.getByLabelText('Question')).toHaveValue('Question 3 in children')
    await press('Cancel: Question 3')
    await press('Edit flag: Question 5')
    await user.type(screen.getByLabelText('Question'), ' in adults')
    await user.click(screen.getByRole('link', { name: 'Today' }))
    expect(await screen.findByLabelText('Note (optional)')).toHaveValue('Half a thought')
    expect(screen.getByRole('link', { name: 'Today' })).toHaveFocus()
    server.answers['/api/flags'] = flags.map(flag => ({ ...flag, status: flag.id === 'kgf_5' ? 'addressed' : 'open' }))
    await user.click(screen.getByRole('link', { name: 'Improvement Map' }))
    // What was given up is gone, and a question that was cleared meanwhile has nothing to edit.
    expect(await screen.findByRole('button', { name: 'Edit flag: Question 3' })).toBeVisible()
    expect(screen.getByRole('button', { name: 'Reopen: Question 5' })).toBeVisible()
    expect(screen.queryByLabelText('Question')).toBeNull()
  })

  it('says where a question is that was saved after its box was closed, and leaves the page and another box as they are', async () => {
    const asthma = { ...FLAG, id: 'kgf_two', text: 'How is asthma graded?' }
    const server = hostedServer({ 'POST /api/flags': asthma, '/api/learning-plan': { title: 'My plan', items: [
      { id: 'plan_1', title: 'Learn about sepsis', origin: 'resident', status: 'active', description: '' }] } })
    const user = userEvent.setup()
    render(<App />)
    await writeQuestion(user, 'How is asthma graded?')
    const answered = holdBack('POST /api/flags')
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    await user.click(screen.getByRole('button', { name: 'Close' }))
    await user.click(await screen.findByRole('button', { name: /^Flag a question/ }))
    server.answers['/api/pilot/gaps?page=0'] = { items: [{ flag: asthma, bundle: 'none' }], more: false }
    await answered()
    expect(screen.getByText('Flag saved. You will find it on Today with your open questions.')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Today', hidden: true })).toBeInTheDocument()
    expect(box()).toHaveValue('Learn about sepsis')
    expect(await screen.findByRole('button', { name: asthma.text, hidden: true })).toBeInTheDocument()
  })

  it('says that a look failed, although a box that was closed says the same of its question', async () => {
    const server = hostedServer({ 'POST /api/flags': 502 })
    const user = userEvent.setup()
    render(<App />)
    await writeQuestion(user, 'How is asthma graded?')
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    const reason = await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: 'Close' }))
    server.answers['/api/pilot/gaps?page=0'] = 502
    const refresh = screen.getByRole('button', { name: 'Refresh' })
    await user.click(refresh)
    expect(await within(refresh.closest('section')!).findByText(reason.textContent!)).toBeVisible()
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

  it.each([401, 502])('keeps the list of titles a director typed when the library is refreshed without an answer (%s)', async (down) => {
    watchMoves()
    const source = { id: 'doc_1', title: 'Trial design', version: 1, latest_version: 1, source_kind: 'note', license: 'institution_owned',
      attribution: 'Training program', revision: 1, passage_count: 1, eligible_count: 1, status: 'active' }
    const server = hostedServer({ '/api/director/sources': [source], '/api/director/readings': [], '/api/director/readers': ['Dr. Quill'] },
      { role: 'director' })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByText('Hold a list'))
    await user.type(screen.getByLabelText('Titles to hold'), 'Trial design')
    server.down = down
    await user.click(screen.getByRole('button', { name: 'Refresh library' }))
    expect(await screen.findByText(down === 401 ? /^Your sign-in ended\./ : /^Vademecum is not answering right now\. Check/)).toBeVisible()
    expect(screen.getByLabelText('Titles to hold')).toHaveValue('Trial design')
    expect(screen.getByText('Names of readers')).toBeVisible()
    server.down = null
    server.answers['/api/director/sources'] = [source, { ...source, id: 'doc_2', title: 'Masking' }]
    await comeBack()
    expect(await screen.findByText('2 sources')).toBeVisible()
    expect(screen.getByLabelText('Titles to hold')).toHaveValue('Trial design')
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
  const question = '/api/flags/kgf_one'
  const bundle = question + '/bundle'
  const gaps = '/api/pilot/gaps?page=0'

  async function openQuestion() {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
  }

  it('shows a bundle within 15 seconds, and looks once a minute when its audio is ready too', async () => {
    const server = hostedServer({ [bundle]: { status: 'none' } })
    await openQuestion()
    expect(await screen.findByRole('heading', { name: 'No study bundle yet' })).toBeVisible()
    server.answers[bundle] = { ...READY, podcast: { ...READY.podcast, audio: 'preparing' } }
    await later(15_000)
    expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
    server.answers[bundle] = READY
    await later(15_000)
    expect(await screen.findByRole('button', { name: 'Listen' })).toBeVisible()
    const looks = () => server.calls.filter(call => call === bundle).length
    const before = looks()
    await later(45_000)
    expect(looks()).toBe(before)
    await later(15_000)
    expect(looks()).toBe(before + 1)
  })

  it.each([
    ['of an open question', '/', FLAG.text], ['that is read again', '/map', /^Read again/]
  ])('takes a complete bundle %s away within a minute of a source being withdrawn', async (_, path, open) => {
    watchMoves(path)
    const server = hostedServer({ ...EMPTY_MAP, '/api/flags': [{ ...FLAG, status: 'addressed' }], '/api/learning-events': [READ] })
    if (path === '/map') server.answers[question] = { ...FLAG, status: 'addressed' }
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    await user.click(await screen.findByRole('button', { name: open }))
    expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
    server.answers[bundle] = { status: 'outdated' }
    await later(60_000)
    expect(await screen.findByText(/no longer shown/)).toBeVisible()
    expect(screen.queryByText('Give epinephrine first.')).toBeNull()
  })

  it('lets a podcast play on through its looks, and puts it away when the bundle was built again', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = hostedServer({ [bundle + '/podcast']: 'sound' })
    render(<App />)
    await startPodcast(userEvent.setup({ advanceTimers: vi.advanceTimersByTime }))
    const player = screen.getByLabelText('Podcast')
    const audio = (state: string, built_at = READY.built_at) => ({ ...READY, built_at, podcast: { ...READY.podcast, audio: state } })
    for (const state of ['ready', 'preparing', 'unavailable']) {  // The server may have lost its copy meanwhile.
      server.answers[bundle] = audio(state)
      await later(60_000)
      expect(screen.getByLabelText('Podcast')).toBe(player)
    }
    // Only a spoken word was wrong, so the explanation is the same.
    server.answers[bundle] = audio('preparing', '2026-12-24T09:00:00.000Z')
    await later(60_000)
    expect(await screen.findByText(/^The audio is being made/)).toBeVisible()
    server.answers[bundle] = audio('ready', '2026-12-24T09:00:00.000Z')
    await later(15_000)
    expect(await screen.findByRole('button', { name: 'Listen' })).toBeVisible()
    expect(screen.queryByLabelText('Podcast')).toBeNull()
  })

  it('shows the words that a question has now, beside the bundle for them', async () => {
    const server = hostedServer({ [bundle]: { status: 'none' } })
    await openQuestion()
    await screen.findByRole('heading', { name: 'No study bundle yet' })
    server.answers[question] = { ...FLAG, text: 'How is it treated in a child?', topic: 'Anaphylaxis in children' }
    server.answers[bundle] = READY
    await later(15_000)
    expect(await screen.findByText('Give epinephrine first.')).toBeVisible()
    expect(screen.getByText('How is it treated in a child?')).toBeVisible()
    expect(screen.getByRole('heading', { name: 'Anaphylaxis in children' })).toBeVisible()
    expect(screen.queryByText(FLAG.text)).toBeNull()
  })

  it('notices that a gap was cleared in a chat, stops nothing, and leads to where it is reopened', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    const cleared = { ...FLAG, status: 'addressed' }
    const server = hostedServer({ [bundle + '/podcast']: 'sound', ...EMPTY_MAP, '/api/flags': [cleared] })
    render(<App />)
    await startPodcast(user)
    const player = screen.getByLabelText('Podcast')
    server.answers[question] = cleared
    server.answers[bundle] = { ...READY, podcast: { ...READY.podcast, audio: 'unavailable' } }
    await later(60_000)
    expect(await screen.findByText(/^You cleared this gap\./)).toHaveAttribute('role', 'status')
    expect(screen.queryByRole('button', { name: 'Clear this gap' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Check for a study bundle' })).toBeNull()
    expect(screen.getByText('Give epinephrine first.')).toBeVisible()
    expect(screen.getByLabelText('Podcast')).toBe(player)
    await user.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByRole('button', { name: `Reopen: ${FLAG.text}` })).toBeVisible()
  })

  it.each(['look', 'press'])('says that a question was deleted in another tab, and leads back to the others (%s)', async (how) => {
    const gone = new Refusal(404, 'No such flag.', 'not_found')
    const server = hostedServer()
    await openQuestion()
    await screen.findByText('Give epinephrine first.')
    Object.assign(server.answers, { [question]: gone, [bundle]: gone, [`POST ${question}/clear`]: gone, [gaps]: { items: [], more: false } })
    if (how === 'look') await later(60_000)
    else await userEvent.click(screen.getByRole('button', { name: 'Clear this gap' }))
    expect(await screen.findByText('This question was deleted.')).toHaveAttribute('role', 'status')
    expect(screen.getByRole('heading', { name: 'Anaphylaxis' })).toHaveFocus()
    expect(document.body).not.toHaveTextContent('No such flag.')
    expect(screen.queryByText('Give epinephrine first.')).toBeNull()
    expect(screen.queryByRole('button', { name: /Clear this gap|Check for|Try again/ })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Back to questions' }))
    expect(await screen.findByRole('heading', { name: 'Choose a question to review' })).toBeVisible()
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

  it.each([[{ status: 'outdated' }, /no longer shown/], [new Refusal(403, 'Your access is paused.', 'access_paused'), 'Your access is paused.']])(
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

  const goal = (title: string) => ({ title: 'My plan', items: [{ id: 'plan_1', title, origin: 'resident', status: 'active', description: '' }] })
  const shelf = (title: string) => ({ entries: [{ id: FLAG.id, topic: title, title, specialty_id: null, reviewed_at: FLAG.created_at, review_count: 1 }] })
  const flags = (text: string) => [{ ...FLAG, topic: null, text }]
  it.each([
    ['the map', '/map', '/api/flags', flags], ['the plan on Today', '/', '/api/learning-plan', goal], ['ArXive', '/arxive', '/api/arxive', shelf]
  ])('shows on %s what was done in a chat, within a minute and on return, and keeps it when nobody answers', async (_, path, call, saying) => {
    watchMoves(path)
    const server = hostedServer({ ...EMPTY_MAP, [call]: saying('Shock') })
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<App />)
    expect(await screen.findByText('Shock')).toBeVisible()
    server.answers[call] = saying('Sepsis')
    await later(60_000)
    expect(await screen.findByText('Sepsis')).toBeVisible()
    server.answers[call] = saying('Asthma')
    await comeBack()
    expect(await screen.findByText('Asthma')).toBeVisible()
    server.down = 502
    await comeBack()
    expect(screen.getByText('Asthma')).toBeVisible()
  })

  it('fills ArXive after a new sign-in when it was opened without one', async () => {
    const server = hostedServer({ '/api/arxive': shelf('Shock') })
    const user = userEvent.setup()
    render(<App />)
    await user.type(await screen.findByLabelText('Personal goal'), 'Read more')
    server.down = 401
    await user.click(screen.getByRole('link', { name: 'ArXive' }))
    expect(await screen.findByText('Your sign-in ended.')).toBeVisible()
    server.down = null
    await comeBack()
    expect(await screen.findByText('Shock')).toBeVisible()
    expect(screen.queryByText('Your sign-in ended.')).toBeNull()
  })
})

describe('how a resident learns, saved here or by their assistant', () => {
  const profile = '/api/learner-profile'
  const before = { preferences: 'Short sentences.', podcast_minutes: 5 }
  const meanwhile = { preferences: 'Short sentences. Tables.', podcast_minutes: 5 }

  async function openSettings() {
    watchMoves('/settings')
    const server = hostedServer({ [profile]: before, [`PUT ${profile}`]: {}, '/api/assistants': { address: 'https://desk.example/mcp', items: [] } })
    const user = userEvent.setup()
    render(<App />)
    const notes = await screen.findByLabelText('What helps you learn')
    return { server, user, notes, minutes: screen.getByLabelText('Podcast length in minutes'), save: screen.getByRole('button', { name: 'Save preferences' }) }
  }

  it('shows notes that were saved in a chat, and sends only what was changed here', async () => {
    const { server, user, notes, minutes, save } = await openSettings()
    await user.clear(minutes)
    await user.type(minutes, '8')
    server.answers[profile] = meanwhile
    await comeBack()
    expect(notes).toHaveValue('Short sentences. Tables.')
    expect(minutes).toHaveValue(8)
    server.answers[profile] = { ...meanwhile, podcast_minutes: 8 }
    await user.click(save)
    expect(await screen.findByText(/^Saved\./)).toBeVisible()
    expect(sent()).toEqual([['PUT', profile, { podcast_minutes: 8 }]])
    server.answers[profile] = { ...meanwhile, podcast_minutes: 12 }
    await comeBack()
    expect(minutes).toHaveValue(12)  // What was saved is no longer a change of this page.
  })

  it('says how long a podcast can be, leaves an emptied field empty, and lets the browser say what is wrong with a length', async () => {
    const { user, notes, minutes, save } = await openSettings()
    expect(minutes).toHaveAccessibleDescription('From 2 to 20 minutes.')
    await user.type(notes, ' Tables.')
    await user.clear(minutes)
    expect((minutes as HTMLInputElement).value).toBe('')
    for (const wrong of ['', '30', '1']) {
      if (wrong) await user.type(minutes, wrong)
      expect(save).toBeEnabled()
      await user.click(save)
      expect(minutes).toBeInvalid()
      expect(sent()).toEqual([])
      await user.clear(minutes)
    }
    await user.type(minutes, '8')
    expect((minutes as HTMLInputElement).value).toBe('8')
    await user.click(save)
    expect(sent()).toEqual([['PUT', profile, { podcast_minutes: 8, preferences: 'Short sentences. Tables.', replaces: before.preferences }]])
  })

  it('shows the notes that were saved meanwhile before it replaces them', async () => {
    const { server, user, notes, save } = await openSettings()
    await user.type(notes, ' One example each.')
    expect(screen.queryByText(/They now say/)).toBeNull()
    const why = 'Other notes were saved in the meantime. Read them before you replace them.'
    Object.assign(server.answers, { [profile]: meanwhile, [`PUT ${profile}`]: new Refusal(409, why, 'notes_changed') })
    await user.click(save)
    expect(await screen.findByRole('alert')).toHaveTextContent(why)
    expect(await screen.findByText(/^Your notes were changed meanwhile/)).toHaveTextContent(/They now say: Short sentences\. Tables\.$/)
    expect(notes).toHaveValue('Short sentences. One example each.')
    server.answers[`PUT ${profile}`] = {}
    await user.click(save)
    expect(await screen.findByText(/^Saved\./)).toBeVisible()
    const preferences = 'Short sentences. One example each.'
    expect(sent().map(([, , body]) => body)).toEqual([
      { preferences, replaces: before.preferences }, { preferences, replaces: meanwhile.preferences }])
  })

  it.each([['came late', {}], ['got lost', 502]])(
    'takes no words while it saves, keeps the next ones and knows its own notes again when the reply %s', async (_, reply) => {
      const { server, user, notes, minutes, save } = await openSettings()
      const own = { preferences: 'Short sentences. Mine.', podcast_minutes: 5 }
      await user.type(notes, ' Mine.')
      Object.assign(server.answers, { [`PUT ${profile}`]: reply, [profile]: own })
      const answered = holdBack(`PUT ${profile}`)
      await user.click(save)
      // Whatever went in now would be gone with the reply. The field says so by taking nothing, and it keeps the focus.
      await user.type(notes, ' Lost')
      await user.type(minutes, '1')
      expect(notes).toHaveValue(own.preferences)
      expect(minutes).toHaveValue(5)
      expect(minutes).toHaveFocus()
      const loaded = holdBack(profile)
      await answered()
      await user.type(notes, ' More.')
      await loaded()
      expect(notes).toHaveValue('Short sentences. Mine. More.')
      expect(screen.queryByText(/They now say/)).toBeNull()
      server.answers[profile] = meanwhile
      await comeBack()
      expect(screen.getByText(/^Your notes were changed meanwhile/)).toHaveTextContent(/They now say: Short sentences\. Tables\.$/)
      expect(notes).toHaveValue('Short sentences. Mine. More.')
    })
})

describe('a cleared gap', () => {
  const clear = 'POST /api/flags/kgf_one/clear'
  const cleared = { ...FLAG, status: 'addressed' }
  const map = { ...EMPTY_MAP, '/api/flags': [cleared] }
  const again = { ...map, '/api/flags/kgf_one': cleared, '/api/learning-events': [READ] }
  const shelf = { '/api/arxive': { entries: [
    { id: FLAG.id, topic: 'Anaphylaxis', title: 'Anaphylaxis', specialty_id: null, reviewed_at: FLAG.created_at, review_count: 1 }] } }
  const openQuestion = async (user: ReturnType<typeof userEvent.setup>) =>
    user.click(await screen.findByRole('button', { name: FLAG.text }))

  it.each([
    ['none', 'No study bundle yet'], ['needs_check', 'Waiting for its second check'], ['held', 'Held after the second check']
  ])('is found on the Improvement Map when no bundle was ready (%s), and is no strongly colored choice', async (status, title) => {
    hostedServer({ ...map, '/api/flags/kgf_one/bundle': { status }, [clear]: { id: null, reviewed_at: null, cleared: true } })
    const user = userEvent.setup()
    render(<App />)
    await openQuestion(user)
    await screen.findByRole('heading', { name: title })
    const button = screen.getByRole('button', { name: 'Clear this gap' })
    expect(button).not.toHaveClass('primary')
    await user.click(button)
    expect(await screen.findByRole('heading', { name: 'Improvement Map' })).toBeVisible()
    expect(screen.getByText('Gap cleared. It had no finished study bundle. You can reopen it here.')).toBeVisible()
    expect(await screen.findByRole('button', { name: /^Reopen/ })).toBeVisible()
    expect(screen.queryByRole('button', { name: /^Read again/ })).toBeNull()  // There is nothing to read.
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

  it.each([
    ['cleared', '/tutor', 'Clear this gap', clear], ['reopened on the map', '/map', /^Reopen: /, 'PATCH /api/flags/kgf_one'],
    ['reopened in ArXive', '/arxive', /^Reopen question: /, 'PATCH /api/flags/kgf_one']
  ])('leaves a resident on the page they went on to while a question was %s', async (_, path, name, call) => {
    watchMoves(path)
    hostedServer({ ...map, ...shelf, [clear]: { id: 'evt_1', reviewed_at: FLAG.created_at, cleared: true }, 'PATCH /api/flags/kgf_one': FLAG })
    const user = userEvent.setup()
    render(<App />)
    if (path === '/tutor') await openQuestion(user)
    const press = await screen.findByRole('button', { name })
    const answered = holdBack(call)
    await user.click(press)
    await user.click(screen.getByRole('link', { name: 'Today' }))
    await answered()
    expect(screen.getByRole('heading', { name: 'Today' })).toBeVisible()
  })

  it.each([['/map', 'Improvement Map'], ['/arxive', 'ArXive']])('is read again from %s without another decision', async (path, page) => {
    watchMoves(path)
    const bundle = { ...READY, podcast: { ...READY.podcast, audio: 'unavailable' } }
    const server = hostedServer({ ...again, ...shelf, '/api/flags/kgf_one/bundle': bundle })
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
    [{ status: 'outdated' }, 'A source changed, so this study bundle is no longer shown.']
  ])('says so when there is nothing to read again (%j)', async (answer, message) => {
    watchMoves('/map')
    hostedServer({ ...again, '/api/flags/kgf_one/bundle': answer })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /^Read again/ }))
    expect(await screen.findByText(message)).toBeVisible()
    expect(screen.getByText(FLAG.text)).toBeVisible()
    expect(screen.queryByRole('heading', { name: 'Explanation' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Back' })).toBeVisible()
  })

  it('stays open when a question is flagged while it is read again', async () => {
    watchMoves('/map')
    hostedServer({ ...again, 'POST /api/flags': { ...FLAG, id: 'kgf_two', text: 'How is asthma graded?' } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /^Read again/ }))
    await screen.findByText('Give epinephrine first.')
    await writeQuestion(user, 'How is asthma graded?')
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    expect(await screen.findByText(/^Flag saved\./)).toBeVisible()
    expect(screen.getByText('Give epinephrine first.')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Back' }))
    expect(await screen.findByRole('heading', { name: 'Improvement Map' })).toBeVisible()
  })

  it('says before a change that it puts the bundle away', async () => {
    watchMoves('/map')
    hostedServer({ ...map, '/api/flags': [FLAG] })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: /^Edit flag/ }))
    expect(screen.getByText('Changing the question or an existing topic requests a new study bundle from your assistant.'))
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
    expect(await screen.findByText(stored)).toHaveTextContent(
      'Your assistant uses these notes, and the topics or first words of your other flags, each time it builds a study bundle.')
    await user.click(screen.getByRole('button', { name: /Flag a gap/ }))
    expect(within(box().closest('dialog')!).getByText(stored)).toBeVisible()
    expect(box().closest('dialog')).toHaveTextContent('Your question, learning preferences, earlier topics and library excerpts enter that conversation.')
    expect(document.body).not.toHaveTextContent(/cannot see/)
  })

  it('says beside a bundle who decides, all that a build brings into the conversation, and that a director may guess who a note came from', async () => {
    hostedServer()
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    const small = await screen.findByText(/without your name, question or notes\. While few residents are enrolled, your director may still guess who it came from\./)
    expect(small).toBeVisible()
    expect(small).toHaveTextContent(/^Only you decide when to clear this gap\./)
    // Without a topic a build gets the first words of the question in its place.
    expect(small).toHaveTextContent('your assistant reads library texts, your learning notes and the topics or first words of your other flags, ' +
      'so all of these enter your assistant conversation.')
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
    hostedServer({ ...EMPTY_MAP, '/api/flags': [cleared], '/api/learning-events': [READ] })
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

  it.each(['not_enrolled', 'access_paused'])('shows the same to someone who is told to ask the program (%s)', async (code) => {
    const about = { contact: 'help@example.org', terms: 'https://example.org/terms' }
    const server = hostedServer({ '/api/pilot/access': new Refusal(403, 'Ask your program about it.', code, about) })
    render(<App />)
    expect(await screen.findByText('Ask your program about it.')).toBeVisible()
    expect(screen.getByText(/^Questions\? Ask/)).toHaveTextContent('Questions? Ask help@example.org')
    expect(screen.getAllByRole('link').map(link => link.textContent)).toEqual(
      ['What is kept here, and who can open it', 'Terms', 'help@example.org'])
    server.answers['/api/pilot/access'] = new Refusal(403, 'Ask your program about it.', code)  // The program has set neither.
    await comeBack()
    expect(screen.getAllByRole('link').map(link => link.textContent)).toEqual(['What is kept here, and who can open it'])
    expect(document.body).not.toHaveTextContent('Questions?')
  })

  it('shows no terms and no contact that nobody has set, and none of it in a chat', async () => {
    const about = { contact: 'help@example.org', terms: 'https://example.org/terms' }
    hostedServer()
    const { unmount } = render(<App />)
    const links = within(await screen.findByRole('contentinfo')).getAllByRole('link')
    expect(links.map(link => link.textContent)).toEqual(['What is kept here, and who can open it'])
    expect(document.body).not.toHaveTextContent('Questions?')
    unmount()
    const server = hostedServer({}, about)
    insideChat(server)
    const { unmount: close } = render(<App />)
    expect(within(await screen.findByRole('contentinfo')).queryAllByRole('link')).toEqual([])
    close()
    server.answers['/api/pilot/access'] = new Refusal(403, 'Ask your program about it.', 'access_paused', about)
    render(<App />)
    expect(await screen.findByText('Ask your program about it.')).toBeVisible()
    expect(screen.queryAllByRole('link')).toEqual([])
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

  it.each([
    ['a goal', '/', 'Personal goal', 'Add goal', 'POST /api/learning-plan/items', []],
    ['an exam result', '/map', 'Exam', 'Save result', 'POST /api/board-scores', ['Score or result']],
    ['a report line', '/map', 'Area as written', 'Add report area', 'POST /api/pilot/report-areas', ['Report label', 'Exact report line']]
  ])('shows %s that was saved although the reply got lost', async (_, path, field, add, call, more) => {
    watchMoves(path)
    const server = hostedServer({ ...EMPTY_MAP, [call]: 502 })
    const user = userEvent.setup()
    render(<App />)
    await user.type(await screen.findByLabelText(field), 'ITE')
    for (const name of more) await user.type(screen.getByLabelText(name), 'ITE')
    if (more.length === 2) await user.selectOptions(screen.getByLabelText('Reported standing'), 'below')
    Object.assign(server.answers, {
      '/api/learning-plan': { title: 'My plan', items: [{ id: 'plan_1', title: 'ITE', origin: 'resident', status: 'active', description: '' }] },
      '/api/board-scores': [{ id: 'score_1', exam_name: 'ITE', score_value: null, score_label: 'ITE', taken_on: null }],
      '/api/improvement-map': { ...EMPTY_MAP['/api/improvement-map'], report_areas: [{ report_id: 'rep_1', report: 'ITE', topic: 'ITE', quote: 'ITE', standing: 'below' }] }
    })
    await user.click(screen.getByRole('button', { name: add }))
    expect(await screen.findByRole('alert')).toHaveTextContent(plain)
    expect(await screen.findByRole('button', { name: /^Remove: ITE/ })).toBeVisible()
    expect(screen.getByLabelText(field)).toHaveValue('ITE')
  })

  it.each([
    ['the card', 'Add goal', 'POST /api/learning-plan/items'], ['a row of it', 'Complete goal: Read', 'PATCH /api/learning-plan/items/plan_1']
  ])('gives the reason once when an action in %s and the look after it both fail, and in the list when only the look does', async (_, name, call) => {
    const read = { id: 'plan_1', title: 'Read', origin: 'resident', status: 'active', description: '' }
    const server = hostedServer({ [call]: 502, '/api/learning-plan': { title: 'My plan', items: [read] } })
    const user = userEvent.setup()
    render(<App />)
    await user.type(await screen.findByLabelText('Personal goal'), 'Write')
    server.answers['/api/learning-plan'] = 502
    const press = async (look: number) => {
      await user.click(screen.getByRole('button', { name }))
      await waitFor(() => expect(server.calls.filter(made => made === '/api/learning-plan')).toHaveLength(look))
      await act(() => new Promise(resolve => setTimeout(resolve, 20)))
      return screen.getAllByText(plain).map(line => line.getAttribute('role'))
    }
    expect(await press(2)).toEqual(['alert'])
    server.answers[call] = {}
    expect(await press(3)).toEqual(['status'])
  })

  it.each(['/', '/tutor', '/map', '/arxive', '/settings'])(
    'lets the frame alone say on %s that nobody answers, and looks again in each card as soon as somebody does', async (path) => {
      watchMoves(path)
      const server = hostedServer({ ...EMPTY_MAP, '/api/arxive': { entries: [] },
        '/api/learner-profile': { preferences: '', podcast_minutes: 5 }, '/api/assistants': { address: 'https://desk.example/mcp', items: [] } })
      render(<App />)
      await screen.findByRole('navigation')
      await waitFor(() => expect(screen.queryAllByText('Loading…')).toEqual([]))
      const lines = () => screen.queryAllByText(/not answering right now/).map(line => !!line.closest('.pilot-line'))
      server.down = 502
      server.calls.length = 0
      await comeBack()
      const looks = new Set(server.calls)
      expect(looks.size).toBeGreaterThan(1)
      expect(lines()).toEqual([true])
      server.down = null
      server.calls.length = 0
      const loaded = [...looks].filter(call => call !== '/api/pilot/access').map(holdBack)
      // Only the frame listens to this. The page itself was not left.
      await act(async () => { window.dispatchEvent(new Event('online')); await new Promise(resolve => setTimeout(resolve, 20)) })
      expect(new Set(server.calls)).toEqual(looks)
      expect(lines()).toEqual([])
      for (const answered of loaded.reverse()) await answered()
      expect(lines()).toEqual([])
    })

  it('looks again until there is an answer, so that the list is right before a second try', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = hostedServer()
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    await user.type(await screen.findByLabelText('Personal goal'), 'Read more')
    server.answers['/api/learning-plan'] = { title: 'My plan', items: [{ id: 'plan_1', title: 'Read more', origin: 'resident', status: 'active', description: '' }] }
    server.down = 'no connection'
    await user.click(screen.getByRole('button', { name: 'Add goal' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(plain)
    expect(screen.queryByRole('button', { name: 'Remove: Read more' })).toBeNull()
    server.down = null
    await later(15_000)
    expect(screen.getByRole('button', { name: 'Remove: Read more' })).toBeVisible()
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

describe('a long list of flags', () => {
  const flags = Array.from({ length: 21 }, (_, n) => ({ ...FLAG, id: `kgf_${n}`, text: `Question ${n}`, topic: n === 20 ? 'Shock' : 'Sepsis' }))
  const topics = ['Sepsis', 'Shock'].map(topic => ({ topic, open_flags: 1, addressed_flags: 0, last_flagged_at: null, cluster: null, specialty: null }))
  const map = { topics, covered_topics: [], links: [], specialties: [], positions: [], report_areas: [] }
  const shown = () => screen.queryAllByRole('button', { name: /^Question/ }).map(found => found.textContent)
  const part = (from: number, to?: number) => flags.slice(from, to).map(flag => flag.text)
  const press = (name: string) => screen.getByRole('button', { name })

  it('leaves the map below it within reach, and goes on at its own top after each step', async () => {
    watchMoves('/map')
    const server = hostedServer({ ...EMPTY_MAP, '/api/flags': flags, '/api/improvement-map': map, 'DELETE /api/flags/kgf_20': 204 })
    const user = userEvent.setup()
    render(<App />)
    const heading = await screen.findByRole('heading', { name: 'Everything you have flagged' })
    expect(shown()).toEqual(part(0, 10))
    expect(screen.queryByRole('button', { name: 'Newer flags' })).toBeNull()
    await user.click(press('Older flags'))
    expect(heading).toHaveFocus()
    expect(shown()).toEqual(part(10, 20))
    await user.click(press('Older flags'))
    expect(shown()).toEqual(part(20))
    expect(screen.queryByRole('button', { name: 'Older flags' })).toBeNull()
    // The last page goes with its only flag.
    await user.click(press('Edit flag: Question 20'))
    await user.click(press('Remove flag'))
    server.answers['/api/flags'] = flags.slice(0, 20)
    await user.click(press('Delete flag and its learning history'))
    await waitFor(() => expect(shown()).toEqual(part(10, 20)))
    await user.selectOptions(screen.getByLabelText('Filter flags'), 'open')
    expect(shown()).toEqual(part(0, 10))
  })

  it('goes to the flags of a topic that was chosen in the graph, and back to all of them', async () => {
    watchMoves('/map')
    hostedServer({ ...EMPTY_MAP, '/api/flags': flags, '/api/improvement-map': map })
    const user = userEvent.setup()
    render(<App />)
    const heading = await screen.findByRole('heading', { name: 'Everything you have flagged' })
    expect(screen.getByText(/^Select a topic/).textContent).toBe('Select a topic to filter your flags.')
    await user.click(press('Older flags'))
    screen.getByRole('button', { name: /^Shock: 1 open/ }).focus()
    await user.keyboard('{Enter}')
    expect(shown()).toEqual(part(20))
    expect(heading).toHaveFocus()
    await user.click(press('Show all topics · Shock ×'))
    expect(shown()).toEqual(part(0, 10))
    expect(heading).toHaveFocus()
  })

  it('keeps a resident’s view of the map as long as nothing in it has changed', async () => {
    watchMoves('/map')
    const server = hostedServer({ ...EMPTY_MAP, '/api/flags': flags, '/api/improvement-map': map })
    const user = userEvent.setup()
    render(<App />)
    const view = (await screen.findByRole('group', { name: 'Topic graph' })).firstElementChild!
    const whole = view.getAttribute('transform')
    await user.click(press('Zoom in'))
    const closer = view.getAttribute('transform')
    expect(closer).not.toBe(whole)
    await comeBack()
    expect(view).toHaveAttribute('transform', closer)
    server.answers['/api/improvement-map'] = { ...map, topics: [...topics, { ...topics[0], topic: 'Asthma' }] }
    await comeBack()
    expect(screen.getByRole('button', { name: /^Asthma: 1 open/ })).toBeInTheDocument()
  })

  it('names the topics of the map in the words of the desk, and every specialty that has a color', async () => {
    watchMoves('/map')
    const area = { topic: 'Nephrology', specialty_id: 'nephrology', standing: 'above', note: '', quote: 'Nephrology above', report_id: 'rep_1', report: 'Practice exam', reported_at: 'now' }
    hostedServer({ ...EMPTY_MAP, '/api/flags': flags, '/api/improvement-map': { ...map, report_areas: [area],
      specialties: [{ id: 'cardiology', name: 'Cardiology' }, { id: 'nephrology', name: 'Nephrology' }] } })
    render(<App />)
    const graph = await screen.findByRole('group', { name: 'Topic graph' })
    expect(within(graph).getAllByRole('button').map(node => node.getAttribute('aria-label')).sort()).toEqual([
      'Nephrology: 0 open, 0 cleared, above the mark', 'Sepsis: 1 open, 0 cleared', 'Shock: 1 open, 0 cleared'])
    const legend = within(screen.getByRole('list', { name: 'Specialties shown' })).getAllByRole('listitem')
    expect(legend.map(entry => entry.textContent)).toEqual(['Nephrology', 'No specialty'])
    expect(screen.getByText(/^Select a topic/)).toHaveTextContent('An area below the mark on a report has an extra ring. One above it has a green outline.')
  })

  it('goes on at the top of the open questions on Today as well', async () => {
    const page = (n: number, more: boolean) => ({ [`/api/pilot/gaps?page=${n}`]: { items: flags.slice(n * 10, n * 10 + 10).map(flag => ({ flag, bundle: 'none' })), more } })
    hostedServer({ ...page(0, true), ...page(1, false) })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Older flags' }))
    await waitFor(() => expect(shown()).toEqual(part(10, 20)))
    expect(screen.getByRole('heading', { name: 'Open questions' })).toHaveFocus()
  })
})

describe('goals and scores', () => {
  const goal = { id: 'plan_1', title: 'Read about sepsis', origin: 'resident', status: 'active', description: 'Two reviews first', due_on: '2027-03-03' }
  const objective = { ...goal, id: 'obj_1', title: 'Trial design', origin: 'program', description: 'masking', due_on: null }
  const plan = (...items: object[]) => ({ title: 'My plan', items })
  const row = (words: string) => screen.getByText(words).closest('li')!
  const button = (name: string) => screen.getByRole('button', { name })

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

  it('sends only what was changed in a flag, so that newer words from a chat stay', async () => {
    watchMoves('/map')
    const plain = { ...FLAG, id: 'kgf_two', text: 'How is asthma graded?', topic: null }
    hostedServer({ ...EMPTY_MAP, '/api/flags': [FLAG, plain], 'PATCH /api/flags/kgf_one': {}, 'PATCH /api/flags/kgf_two': {} })
    const user = userEvent.setup()
    render(<App />)
    const edit = async (text: string, field: string, words: string) => {
      await user.click(await screen.findByRole('button', { name: `Edit flag: ${text}` }))
      await user.type(screen.getByLabelText(field), words)
      await user.click(screen.getByRole('button', { name: 'Save changes' }))
      await waitFor(() => expect(screen.queryByRole('button', { name: 'Save changes' })).toBeNull())
    }
    await edit(FLAG.text, 'Topic', ' and shock')
    await edit(FLAG.text, 'Question', ' And next?')
    await edit(plain.text, 'Topic', ' ')  // A topic of nothing is none.
    expect(sent().map(([, , body]) => body)).toEqual([{ topic: 'Anaphylaxis and shock' }, { text: `${FLAG.text} And next?` }, {}])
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

  it('gives the year of whatever was not this year, by the calendar of whoever reads it', () => {
    vi.stubEnv('TZ', 'America/New_York')
    vi.useFakeTimers({ now: new Date('2027-01-01T03:00:00Z') })  // Still the last evening of 2026 there.
    expect(momentLabel('2026-12-18T15:00:00.000Z')).toMatch(/^Dec 18, 10:00\sAM$/)
    expect(momentLabel('2025-12-19T15:00:00.000Z')).toMatch(/^Dec 19, 2025, 10:00\sAM$/)
    vi.setSystemTime(new Date('2027-01-01T05:00:00Z'))
    expect(momentLabel('2027-01-01T04:59:00.000Z')).toMatch(/^Dec 31, 2026, 11:59\sPM$/)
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
  const read = { ...READ, flag_id: 'kgf_three' }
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

  it('stays with an open question and its podcast when another one is flagged, and says where that is', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const server = hostedServer({ ...full, 'POST /api/flags': second, '/api/flags/kgf_one/bundle': READY, '/api/flags/kgf_one/bundle/podcast': {} })
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    await startPodcast(user)
    const audio = screen.getByLabelText('Podcast')
    await writeQuestion(user, second.text)
    await user.click(screen.getByRole('button', { name: /Save flag/ }))
    const line = await screen.findByText('Flag saved. You will find it on Today with your open questions.')
    expect(line.closest('[role=status]')).not.toBeNull()
    expect(box()).toBeNull()
    expect(screen.getByLabelText('Podcast')).toBe(audio)
    expect(server.calls).not.toContain('/api/flags/kgf_two')
    // It would cover the text for longer than it takes to read.
    await later(10_000)
    expect(line).not.toBeInTheDocument()
    expect(screen.getByLabelText('Podcast')).toBe(audio)
  })

  it('goes on at the question that was opened, saved or read again, and at the message after clearing', async () => {
    const asthma = { ...second, topic: 'Asthma' }
    hostedServer({ ...full, 'POST /api/flags': asthma, '/api/flags/kgf_two': asthma, '/api/flags/kgf_two/bundle': { status: 'none' },
      'POST /api/flags/kgf_two/clear': { id: null, reviewed_at: null, cleared: true },
      '/api/flags/kgf_three': cleared, '/api/flags/kgf_three/bundle': { status: 'none' } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    expect(screen.getByRole('heading', { name: 'Anaphylaxis' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Back to questions' }))
    await writeQuestion(user, second.text)
    await user.keyboard('{Control>}s{/Control}')
    expect(await screen.findByRole('heading', { name: 'Asthma' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Clear this gap' }))
    expect(await screen.findByText(/^Gap cleared/)).toHaveFocus()
    await user.click(await screen.findByRole('button', { name: `Read again: ${cleared.text}` }))
    expect(screen.getByRole('heading', { name: 'Anaphylaxis' })).toHaveFocus()
  })

  it('stays in a list of goals whose rows are opened, saved, moved or removed, and says what was done', async () => {
    const goals = ['Read', 'Write', 'Teach'].map((title, n) => ({ ...goal, id: `plan_${n}`, title }))
    const plan = (...items: object[]) => ({ '/api/learning-plan': { title: 'My plan', items } })
    const item = '/api/learning-plan/items/plan_'
    const server = hostedServer({ ...plan(...goals), [`PATCH ${item}0`]: {}, [`PATCH ${item}1`]: {}, [`DELETE ${item}2`]: 204 })
    const user = userEvent.setup()
    const press = (name: string) => user.click(screen.getByRole('button', { name }))
    const row = (title: string) => screen.getByText(title).closest('li')
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Edit goal: Read' }))
    expect(screen.getByLabelText('Edit goal')).toHaveFocus()
    await press('Cancel')
    expect(row('Read')).toHaveFocus()
    await press('Edit goal: Read')
    await user.type(screen.getByLabelText('Edit goal'), ' more')
    Object.assign(server.answers, plan({ ...goals[0], title: 'Read more' }, goals[1]!, goals[2]!))
    await press('Save goal')
    await waitFor(() => expect(row('Read more')).toHaveFocus())
    expect(within(screen.getByText('Saved.').closest('section')!).getByRole('status')).toHaveTextContent('Saved.')
    const completed = { ...goals[1], status: 'completed' }
    Object.assign(server.answers, plan(goals[0]!, completed, goals[2]!))
    await press('Complete goal: Write')
    await waitFor(() => expect(row('Teach')).toHaveFocus())
    expect(screen.getByText('Goal completed.')).toBeVisible()
    await press('Remove: Teach')
    expect(screen.queryByText('Goal completed.')).toBeNull()
    Object.assign(server.answers, plan(goals[0]!, completed))
    await press('Delete goal: Teach')
    await waitFor(() => expect(screen.getByText('Removed.')).toHaveFocus())  // No row stands in its place.
  })

  it.each([
    ['a flag', 'Edit flag: How is asthma graded?', 'Remove flag', 'Delete flag and its learning history', 'DELETE /api/flags/kgf_two', '/api/flags', cleared.text],
    ['an exam result', `Remove: ITE, 24, ${dayLabel('2026-05-12')}`, null, `Delete result: ITE, 24, ${dayLabel('2026-05-12')}`, 'DELETE /api/board-scores/score_1', '/api/board-scores', 'ITE'],
    ['a report line', 'Remove: Methods, Mock exam', null, 'Delete report line: Methods, Mock exam', 'DELETE /api/pilot/report-areas/rep_1', '/api/improvement-map', 'Methods']
  ])('goes on at the row after %s that was removed', async (_, first, second, last, call, list, next) => {
    watchMoves('/map')
    const server = hostedServer({ ...full, [call]: 204 })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: first }))
    if (second) await user.click(screen.getByRole('button', { name: second }))
    const left = { ...full, '/api/flags': full['/api/flags'].filter(flag => flag.id !== 'kgf_two'), '/api/board-scores': full['/api/board-scores'].slice(1),
      '/api/improvement-map': { topics: [], report_areas: full['/api/improvement-map'].report_areas.slice(1) } }
    server.answers[list] = left[list as keyof typeof left]
    await user.click(screen.getByRole('button', { name: last }))
    const card = within((await screen.findByText('Removed.')).closest('section')!)
    // The body also contains the next row's text while React moves focus after the refresh.
    await waitFor(() => expect(card.getByText(next).closest('li')).toHaveFocus())
    expect(card.getByRole('status')).toHaveTextContent('Removed.')
  })

  it('goes on in the card where something was changed, not in one that still says what was done there', async () => {
    watchMoves('/map')
    const server = hostedServer({ ...full, 'DELETE /api/pilot/report-areas/rep_1': 204, 'DELETE /api/flags/kgf_two': 204 })
    const user = userEvent.setup()
    const press = async (name: string) => user.click(await screen.findByRole('button', { name }))
    render(<App />)
    await press('Remove: Methods, Mock exam')
    server.answers['/api/improvement-map'] = { topics: [], report_areas: full['/api/improvement-map'].report_areas.slice(1) }
    await press('Delete report line: Methods, Mock exam')
    await waitFor(() => expect(screen.getByText(/Second exam/).closest('li')).toHaveFocus())
    await press(`Edit flag: ${second.text}`)
    await press('Remove flag')
    server.answers['/api/flags'] = full['/api/flags'].filter(flag => flag.id !== 'kgf_two')
    await press('Delete flag and its learning history')
    await waitFor(() => expect(screen.getByText(cleared.text).closest('li')).toHaveFocus())
    expect(screen.getAllByText('Removed.')).toHaveLength(2)
  })

  it.each([
    ['a goal that was completed', '/', 'PATCH /api/learning-plan/items/plan_1', ['Complete goal: Read about sepsis']],
    ['a goal that was removed', '/', 'DELETE /api/learning-plan/items/plan_1', ['Remove: Read about sepsis', 'Delete goal: Read about sepsis']],
    ['a flag', '/map', 'DELETE /api/flags/kgf_one', [`Edit flag: ${FLAG.text}`, 'Remove flag', 'Delete flag and its learning history']],
    ['an exam result', '/map', 'DELETE /api/board-scores/score_1', ['Remove: ', 'Delete result: '].map(step => `${step}ITE, 24, ${dayLabel('2026-05-12')}`)],
    ['a report line', '/map', 'DELETE /api/pilot/report-areas/rep_1', ['Remove: Methods, Mock exam', 'Delete report line: Methods, Mock exam']]
  ])('goes on in the card, which gives the reason, when the reply about %s got lost', async (_, path, call, steps) => {
    watchMoves(path)
    const { items } = full['/api/learning-plan'], { report_areas } = full['/api/improvement-map']
    const rows = (from: number, to: number) => ({ '/api/flags': [FLAG, second].slice(from, to), '/api/board-scores': full['/api/board-scores'].slice(from, to),
      '/api/learning-plan': { title: 'My plan', items: items.slice(from, to) }, '/api/improvement-map': { topics: [], report_areas: report_areas.slice(from, to) } })
    const user = userEvent.setup()
    for (const left of [1, 0]) {
      const server = hostedServer({ ...full, ...rows(0, 1 + left), [call]: 502 })
      const { unmount } = render(<App />)
      for (const [n, name] of steps.entries()) {
        const press = await screen.findByRole('button', { name })
        if (n === steps.length - 1) Object.assign(server.answers, rows(1, 1 + left))
        await user.click(press)
      }
      await waitFor(() => expect(screen.queryByRole('button', { name: steps[0] })).toBeNull())
      const reason = await screen.findByRole('alert')
      expect(reason).toHaveTextContent('Vademecum is not answering right now.')
      await waitFor(() => expect(left ? reason.closest('section')!.querySelector('li') : reason).toHaveFocus())
      unmount()
    }
  })

  it.each([
    ['a row', 'Complete goal: Read about sepsis', 'PATCH /api/learning-plan/items/plan_1', '/', '/api/learning-plan'],
    ['a form', 'Save result', 'POST /api/board-scores', '/map', '/api/board-scores']
  ])('moves no focus after a failure in %s when the pressed button is still there, however late the next answer comes', async (_, name, call, path, list) => {
    watchMoves(path)
    const server = hostedServer({ ...full, [call]: 502 })
    const user = userEvent.setup()
    render(<App />)
    if (path === '/map') for (const field of ['Exam', 'Score or result']) await user.type(await screen.findByLabelText(field), '61')
    const press = await screen.findByRole('button', { name })
    server.answers[list] = 502
    await user.click(press)
    expect(await screen.findByRole('alert')).toBeVisible()
    act(() => (document.activeElement as HTMLElement).blur())  // As on a phone, where a tap gives a button no focus.
    await comeBack()
    server.answers[list] = full[list as keyof typeof full]
    const looks = server.calls.filter(made => made === list).length
    await comeBack()
    expect(server.calls.filter(made => made === list).length).toBeGreaterThan(looks)
    expect(press).toBeInTheDocument()
    expect(document.body).toHaveFocus()
  })

  it('goes on at the row of a flag that was saved, and says so', async () => {
    watchMoves('/map')
    const server = hostedServer({ ...full, 'PATCH /api/flags/kgf_two': {} })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: `Edit flag: ${second.text}` }))
    await user.type(screen.getByLabelText('Question'), ' And when?')
    server.answers['/api/flags'] = [FLAG, { ...second, text: `${second.text} And when?` }]
    await user.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(document.activeElement).toHaveTextContent(`${second.text} And when?`))
    expect(document.activeElement!.tagName).toBe('LI')
    expect(screen.getByText('Saved.')).toBeVisible()
  })

  it.each([['a flag', '/map', 'Save changes'], ['a goal', '/', 'Delete goal: Read']])(
    'says why a list can no longer be shown when the enrollment ends right after %s was saved', async (_, path, last) => {
      watchMoves(path)
      const server = hostedServer({ ...full, '/api/learning-plan': { title: 'My plan', items: [{ ...goal, id: 'plan_0', title: 'Read' }] },
        'PATCH /api/flags/kgf_two': {}, 'DELETE /api/learning-plan/items/plan_0': 204 })
      const user = userEvent.setup()
      render(<App />)
      await user.click(await screen.findByRole('button', { name: path === '/map' ? `Edit flag: ${second.text}` : 'Remove: Read' }))
      server.answers['/api/flags'] = server.answers['/api/learning-plan'] = new Refusal(403, 'Your access has ended.', 'access_ended')
      await user.click(screen.getByRole('button', { name: last }))
      expect(await screen.findByText('Your access has ended.')).toBeVisible()
      expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
    })

  it.each([
    ['Personal goal', 'Add goal', 'POST /api/learning-plan/items', '/', []],
    ['Exam', 'Save result', 'POST /api/board-scores', '/map', [['Score or result', '61']]],
    ['Report label', 'Add report area', 'POST /api/pilot/report-areas', '/map', [['Exact report line', 'Methods 41'], ['Area as written', 'Methods']]]
  ])('says that what was added under “%s” is saved, until the next press', async (field, add, call, path, more) => {
    watchMoves(path)
    hostedServer({ ...full, [call]: {} })
    const user = userEvent.setup()
    render(<App />)
    await user.type(await screen.findByLabelText(field), 'ITE')
    for (const [name, words] of more) await user.type(screen.getByLabelText(name!), words!)
    if (more.length === 2) await user.selectOptions(screen.getByLabelText('Reported standing'), 'below')
    await user.click(screen.getByRole('button', { name: add }))
    expect(await screen.findByText('Saved.')).toBeVisible()
    await user.click(screen.getAllByRole('button', { name: /^Remove: / }).find(found => found.closest('section') === screen.getByLabelText(field).closest('section'))!)
    expect(screen.queryByText('Saved.')).toBeNull()
  })

  it('goes on at the heading of the page that a button led to, and leaves the focus in the navigation', async () => {
    watchMoves('/map')
    hostedServer({ ...full, '/api/flags/kgf_three': cleared, '/api/flags/kgf_three/bundle': { status: 'none' } }, { literature: true })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: `Read again: ${cleared.text}` }))
    await user.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByRole('heading', { name: 'Improvement Map' })).toHaveFocus()
    await user.click(screen.getByRole('link', { name: 'Today' }))
    expect(screen.getByRole('link', { name: 'Today' })).toHaveFocus()
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    await user.click(screen.getByRole('button', { name: 'Back to questions' }))
    expect(screen.getByRole('heading', { name: 'Tutor' })).toHaveFocus()
    await user.click(screen.getByRole('link', { name: 'Today' }))
    await user.click(await screen.findByRole('button', { name: 'Choose topics' }))
    expect(screen.getByRole('heading', { name: 'Settings' })).toHaveFocus()
  })

  it('goes on at the player that takes the place of its button, unless something is being typed by then', async () => {
    const server = hostedServer({ ...full, '/api/flags/kgf_one/bundle': READY, '/api/flags/kgf_one/bundle/podcast': {} })
    const user = userEvent.setup()
    const { unmount } = render(<App />)
    await startPodcast(user)
    await waitFor(() => expect(screen.getByLabelText('Podcast')).toHaveFocus())
    unmount()
    const answer = fetch
    let sound = () => {}
    vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
      if (url.endsWith('/podcast')) await new Promise<void>(resolve => { sound = resolve })
      return answer(url, init)
    }))
    render(<App />)
    await user.click(await screen.findByRole('button', { name: FLAG.text }))
    await user.click(await screen.findByRole('button', { name: 'Listen' }))
    await writeQuestion(user, 'Half')
    sound()
    await screen.findByLabelText('Podcast')
    expect(box()).toHaveFocus()
    expect(server.calls).toContain('/api/flags/kgf_one/bundle/podcast')
  })

  it.each([['came', 204], ['got lost', 502]])(
    'goes on at the words that a topic was shared when the reply %s, unless something is being typed by then', async (_, reply) => {
      const board = '/api/pilot/review-topics', topics = { topics: [], choices: ['Cardiology'], demo: false, shared: false }
      const user = userEvent.setup()
      const open = async () => user.click(await screen.findByRole('button', { name: /^See what other learners/ }))
      const done = () => screen.getByText('You’ve contributed this week.')
      for (const typing of [false, true]) {
        const server = hostedServer({ [board]: topics, [`POST ${board}`]: reply }, { review_topics: true })
        const { unmount } = render(<App />)
        await open()
        await user.selectOptions(await screen.findByRole('combobox', { name: /^Share one topic/ }), 'Cardiology')
        const answered = holdBack(`POST ${board}`)
        await user.click(screen.getByRole('button', { name: 'Share my topic' }))
        server.answers[board] = { ...topics, shared: true }
        const goal = screen.getByLabelText('Personal goal')
        if (typing) await user.click(goal)
        await answered()
        expect(typing ? goal : done()).toHaveFocus()
        unmount()
      }
      render(<App />)
      const loaded = holdBack(board)
      await open()
      act(() => (document.activeElement as HTMLElement).blur())  // As on a phone, where a tap gives a button no focus.
      await loaded()
      expect(done()).toBeVisible()
      expect(document.body).toHaveFocus()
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
    const ticket = 'ask_' + '3'.repeat(32)
    const server = hostedServer({
      ...EMPTY_MAP, '/api/flags': [FLAG], '/api/arxive': { entries: [] }, '/api/learner-profile': { preferences: '', podcast_minutes: 5 },
      '/api/learning-plan': { title: 'My plan', items: [{ id: 'plan_1', title: 'Read about sepsis', origin: 'resident', status: 'active', description: '', due_on: null }] },
      '/api/literature/updates?limit=5': [{ id: 'upd_1', pmid: '1', title: 'A trial', journal: 'J', published_on: '2026', topic_label: 'Sepsis', state: 'unread' }],
      '/api/literature/topics': [{ id: 'top_1', label: 'Sepsis', query: 'sepsis', enabled: true, consecutive_failures: 0 }],
      '/api/literature/settings': { enabled: true, weekly_enabled: false, interval_hours: 168, preferred_journals: [], guidelines_first: true },
      'POST /api/flags': { ...FLAG, bundle_request: { ticket, started: false } },
      'POST /api/pilot/bundle-requests/offer': { ticket },
      'POST /api/flags/kgf_one/clear': { id: null, reviewed_at: null, cleared: true }
    }, { literature: true, review_topics: true })
    const { tools } = insideChat(server, () => ({}))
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
    const page = '<!doctype html><title>Vademecum · My records</title>'
    const server = hostedServer({
      [access]: { ...welcome, ended: true }, 'DELETE /api/workspace': {},
      '/api/workspace/export': { tables: {} },
      '/api/workspace/export?format=page': new Response(page, { headers: { 'Content-Type': 'text/html; charset=utf-8' } })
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
    expect(files.map(file => file.type.split(';')[0])).toEqual(['text/html', 'application/json'])
    // Node's fetch can return a native Blob. Only jsdom's own blobs work with its FileReader.
    const words = (file: Blob) => {
      if (typeof file.text === 'function') return file.text()
      return new Promise<string>((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result as string)
        reader.onerror = () => reject(reader.error)
        reader.readAsText(file)
      })
    }
    expect(await Promise.all(files.map(words))).toEqual([page, '{\n  "tables": {}\n}'])
    await user.click(screen.getByText('Delete my workspace'))
    await user.type(screen.getByLabelText('Type “delete everything” to confirm'), 'delete everything')
    await user.click(screen.getByRole('button', { name: 'Permanently delete my records' }))
    await waitFor(() => expect(moves.replace).toHaveBeenCalledWith('/login'))
    expect(new Set(server.calls)).toEqual(new Set([
      '/api/health', access, '/api/workspace/export?format=page', '/api/workspace/export', 'DELETE /api/workspace'
    ]))
  })

  it.each(['Delete everything', 'delete everything ', '“delete everything”', '"Delete Everything"'])(
    'takes %j as the words that confirm a deletion, as a phone may write them', async (typed) => {
      const moves = watchMoves()
      hostedServer({ [access]: { ...welcome, ended: true }, 'DELETE /api/workspace': {} })
      const user = userEvent.setup()
      render(<App />)
      await user.click(await screen.findByText('Delete my workspace'))
      const field = screen.getByLabelText('Type “delete everything” to confirm')
      expect(field).toHaveAttribute('autocapitalize', 'none')
      await user.type(field, 'delete')
      expect(screen.getByRole('button', { name: 'Permanently delete my records' })).toBeDisabled()
      await user.clear(field)
      await user.type(field, typed)
      await user.click(screen.getByRole('button', { name: 'Permanently delete my records' }))
      await waitFor(() => expect(moves.replace).toHaveBeenCalledWith('/login'))
      expect(sent()).toEqual([['DELETE', '/api/workspace', { confirm: 'delete everything' }]])
    })

  it('closes an open desk on the last day, and says before it what is still possible after it', async () => {
    const server = hostedServer({ [access]: welcome })
    render(<App />)
    // Midnight of the first of July in London is still June in America.
    expect(await screen.findByText('Your access lasts through June 30, 2030. After that you can still download or delete your records.')).toBeVisible()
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

  it('sends a resident from a chat to the browser desk to download their records', async () => {
    const { opened } = insideChat(hostedServer({ [access]: welcome }))
    render(<App />)
    const line = await screen.findByText(
      /^Your access lasts through .+ After that you can still download or delete your records in your browser\.$/)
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
