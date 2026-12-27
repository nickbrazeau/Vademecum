import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { App } from '../src/App'

afterEach(() => vi.unstubAllGlobals())

type Sent = { call: string; body?: any }

/** A director's desk on made-up replies, by method and path. A reply can depend on what was sent, and can come late. */
function desk(replies: Record<string, unknown>) {
  const sent: Sent[] = []
  const all: Record<string, unknown> = {
    'GET /health': { pilot_enabled: true, tenancy: 'multi', model_mode: 'host' },
    'GET /pilot/access': { role: 'director', program: 'Training', last_day: null },
    'GET /director/readings': [],
    ...replies
  }
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    const call = `${init.method ?? 'GET'} ${String(url).replace('/api', '')}`
    const body = typeof init.body === 'string' ? JSON.parse(init.body) : undefined
    sent.push({ call, body })
    const reply = all[call]
    const value = await (typeof reply === 'function' ? reply(body) : reply)
    if (value instanceof Response) return value
    return new Response(JSON.stringify(value ?? {}), {
      status: value === undefined ? 404 : 200, headers: call === 'GET /pilot/access' ? { 'X-Vademecum-View': 'test-view' } : {}
    })
  }))
  return sent
}

function source(changes: Record<string, unknown> = {}) {
  return {
    id: 'one', title: 'Trial design', version: 1, latest_version: 1, source_kind: 'note', license: 'institution_owned',
    attribution: 'Training program', revision: 2, passage_count: 1, eligible_count: 1, status: 'active', ...changes
  }
}

it('counts a pasted list of titles, names the ones it does not know and asks once before it holds them', async () => {
  const sent = desk({
    'GET /director/sources': [source()],
    'POST /director/sources/hold': { held: 2, already_held: 1, not_found: ['Withdrawn chapter'] }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByText('Hold a list'))
  expect(within(screen.getByText('Hold a list').closest('details')!).getByText(/No patient identifiers/)).toBeVisible()
  const check = screen.getByRole('button', { name: 'Check the list' })
  expect(check).toBeDisabled()
  const field = screen.getByLabelText('Titles to hold')
  await user.click(field)
  await user.paste('Trial design\r\n\r\n  Masking \nOld note\nWithdrawn chapter\n')
  await user.click(check)
  expect(await screen.findByText(/2 active sources would go on hold\. 1 title was already on hold\. 1 title is not in the library\./)).toBeVisible()
  expect(screen.getByText('Withdrawn chapter', { selector: 'li' })).toBeVisible()
  expect(screen.queryByRole('heading', { level: 4 })).toBeNull()  // The page has no heading for one to follow.
  const titles = ['Trial design', 'Masking', 'Old note', 'Withdrawn chapter']
  expect(sent.filter(s => s.call.endsWith('/hold')).map(s => s.body)).toEqual([{ titles, confirmed: false }])

  await user.click(screen.getByRole('button', { name: 'Put 2 sources on hold' }))
  expect(await screen.findByText(/2 sources put on hold\./)).toBeVisible()
  expect(sent.filter(s => s.call.endsWith('/hold')).map(s => s.body.confirmed)).toEqual([false, true])
  expect(screen.queryByRole('button', { name: 'Put 2 sources on hold' })).toBeNull()
  await waitFor(() => expect(sent.filter(s => s.call === 'GET /director/sources')).toHaveLength(2))
})

it('asks again after a list was edited and refuses a line that is no title', async () => {
  const sent = desk({
    'GET /director/sources': [source()],
    'POST /director/sources/hold': { held: 1, already_held: 0, not_found: [] }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByText('Hold a list'))
  const field = screen.getByLabelText('Titles to hold')
  await user.type(field, 'Trial design')
  await user.click(screen.getByRole('button', { name: 'Check the list' }))
  expect(await screen.findByRole('button', { name: 'Put 1 source on hold' })).toBeVisible()
  // Pasted from a file name on a Mac, where each accent is a second character.
  await user.click(field)
  await user.paste('\n' + 'é'.repeat(150).normalize('NFD'))
  await user.click(screen.getByRole('button', { name: 'Check the list' }))
  expect(sent.at(-1)?.body.titles).toEqual(['Trial design', 'é'.repeat(150)])
  await user.click(field)
  await user.paste('\n' + 'x'.repeat(201))
  expect(screen.queryByRole('button', { name: 'Put 1 source on hold' })).toBeNull()
  expect(screen.getByText(/Line 3 is longer than a title can be/)).toBeVisible()
  expect(screen.getByRole('button', { name: 'Check the list' })).toBeDisabled()
  expect(sent.filter(s => s.call.endsWith('/hold'))).toHaveLength(2)
})

it('stores how the hospital does something as local practice and shows a tag instead of the ending', async () => {
  const doc = source({ id: 'local', title: 'Rapid response · Local practice', status: 'held', revision: 1 })
  const detail = { ...doc, eligible: [], chunks: [{ locator: 'Entry', body: 'Call 5500.' }] }
  const sent = desk({
    'GET /director/sources': [doc, source({ title: 'Rapid response' })],
    'GET /director/sources/local': detail,
    'POST /director/sources': detail
  })
  const user = userEvent.setup()
  render(<App />)
  expect(await screen.findAllByRole('button', { name: 'Rapid response' })).toHaveLength(2)
  expect(screen.getAllByText('Local practice')).toHaveLength(1)
  expect(screen.queryByRole('button', { name: /Local practice/ })).toBeNull()

  await user.click(screen.getByRole('button', { name: 'Add source' }))
  expect(screen.queryByText(/whom to call/)).toBeNull()
  await user.selectOptions(screen.getByLabelText('Source type'), 'Local practice')
  expect(screen.getByText(/whom to call/)).toBeVisible()
  await user.type(screen.getByLabelText('Title'), 'Rapid response')
  await user.type(screen.getByLabelText('Attribution and permission'), 'Residency program')
  await user.type(screen.getByLabelText('Location'), 'Entry')
  await user.type(screen.getByLabelText('Passage text'), 'Call 5500.')
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  // A new version keeps the type, so its title stays the one that the earlier version has.
  await user.click(await screen.findByRole('button', { name: 'New version' }))
  expect(screen.getByLabelText('Title')).toHaveValue('Rapid response')
  expect(screen.getByLabelText('Source type')).toBeDisabled()
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  await waitFor(() => expect(sent.filter(s => s.call === 'POST /director/sources').map(s => [s.body.title, s.body.source_kind])).toEqual([
    ['Rapid response', 'local'], ['Rapid response', 'local']]))
})

it('does not offer to turn an ordinary source into local practice and keeps room for the mark', async () => {
  const doc = source({ title: 'x'.repeat(190) })
  desk({ 'GET /director/sources': [doc], 'GET /director/sources/one': { ...doc, eligible: [0], chunks: [{ locator: 'One', body: 'Text' }] } })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: doc.title }))
  await user.click(await screen.findByRole('button', { name: 'New version' }))
  expect(screen.queryByRole('option', { name: 'Local practice' })).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Cancel' }))
  await user.click(await screen.findByRole('button', { name: 'Back to library' }))
  await user.click(await screen.findByRole('button', { name: 'Add source' }))
  await user.click(screen.getByLabelText('Title'))
  await user.paste('x'.repeat(190))
  expect(screen.queryByText(/Shorten the title/)).toBeNull()
  await user.selectOptions(screen.getByLabelText('Source type'), 'Local practice')
  expect(screen.getByText('Shorten the title to 183 characters.')).toBeVisible()
})

it('opens a disputed source at the section in question and leads back to new material', async () => {
  const doc = source({ passage_count: 2, eligible_count: 2 })
  desk({
    'GET /director/sources': [doc],
    'GET /director/sources/one': { ...doc, eligible: [0, 1], chunks: [
      { locator: 'Page 1', body: 'Randomization balances the groups.' }, { locator: 'Page 2', body: 'Masking hides the treatment.' }] },
    'GET /director/proposals': {
      waiting: [
        { id: 'prop', kind: 'correction', body: 'Masking is now called blinding.', status: 'proposed', created_on: '2026-12-23',
          beside: { document_id: 'one', title: 'Trial design', chunk_index: 1 }, unsure: 0 },
        { id: 'own', kind: 'correction', body: 'Call another number.', status: 'proposed', created_on: '2026-12-22',
          beside: { document_id: 'two', title: 'Rapid response · Local practice', chunk_index: 0 }, unsure: 1 }],
      added: [], counts: { waiting: 2, added: 0, rejected: 0 }
    }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'New material' }))
  const [general, local] = (await screen.findAllByRole('listitem')).map(item => within(item))
  expect(general!.queryByText('Left for you')).toBeNull()
  expect(local!.getByText('Left for you')).toBeVisible()
  expect(local!.getByText('Local practice')).toBeVisible()
  expect(local!.getByRole('button', { name: 'Rapid response' })).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Trial design' }))
  const section = (await screen.findByText('Disputed section')).closest('article')!
  expect(within(section).getByRole('heading', { name: 'Page 2' })).toBeVisible()
  expect(section).toHaveFocus()
  expect(screen.queryByText('Search match')).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Back to new material' }))
  expect(await screen.findByText('Masking is now called blinding.')).toBeVisible()
})

it('keeps what a director staged on the list, with who chose it and whether it is in use', async () => {
  const added = (id: string, status: string, source_status: string) => ({
    id, kind: 'correction', body: 'Text ' + id, status, decided_on: '2026-12-23', document_id: id, title: 'Trial design · ' + id,
    source_status, beside: null })
  desk({
    'GET /director/sources': [source()],
    'GET /director/proposals': {
      waiting: [], counts: { waiting: 0, added: 3, rejected: 0 },
      added: [added('one', 'staged', 'held'), added('two', 'staged', 'superseded'), added('three', 'accepted', 'active')]
    }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'New material' }))
  expect(await screen.findByRole('heading', { name: 'Added to the library · 3' })).toBeVisible()
  const rows = ['one', 'two', 'three'].map(id => screen.getByText('Text ' + id).closest('li')!.textContent)
  expect(rows[0]).toMatch(/staged by a director.*On hold$/)
  expect(rows[1]).toMatch(/staged by a director.*Replaced$/)
  expect(rows[2]).toMatch(/accepted by the second assistant.*Active$/)
})

it('records what a reader found, says so on the page and keeps the name for the next source', async () => {
  const detail = (id: string) => ({
    ...source({ id, title: 'Chapter ' + id }), eligible: [0], chunks: [{ locator: 'Page 1', body: 'Text' }], reading: null as unknown })
  const docs = { one: detail('one'), two: detail('two') }
  const sent = desk({
    'GET /director/sources': [docs.one, docs.two],
    'GET /director/sources/one': () => docs.one,
    'GET /director/sources/two': () => docs.two,
    'POST /director/sources/one/readings': (body: any) =>
      (docs.one = { ...docs.one, status: 'held', reading: { ...body, read_at: '2026-12-26T12:00:00Z' } })
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Chapter one' }))
  expect(await screen.findByText('Not read by faculty')).toBeVisible()
  const save = screen.getByRole('button', { name: 'Save reading' })
  expect(within(save.closest('form')!).getByText(/No patient identifiers/)).toBeVisible()
  expect(screen.queryByText(/To correct a reading, save another one/)).toBeNull()
  await user.type(screen.getByLabelText('Read by'), 'Dr. Quill')
  expect(save).toBeDisabled()
  await user.selectOptions(screen.getByLabelText('What you found'), 'serious_fault')
  expect(screen.getByText('Saving this puts the source on hold and withdraws every bundle that used it.')).toBeVisible()
  await user.type(screen.getByLabelText('Short note'), 'Wrong dose')
  await user.click(save)
  expect(await screen.findByText(/^Read by Dr\. Quill on .*2026: serious fault\. Wrong dose$/)).toBeVisible()
  expect(screen.getByText('On hold')).toBeVisible()
  expect(screen.getByText('Saved.')).toBeVisible()
  expect(screen.getByText(/To correct a reading, save another one\. The latest counts, in random samples as well\./)).toBeVisible()
  expect(sent.find(s => s.call.endsWith('/readings') && s.body)?.body).toEqual({ reader: 'Dr. Quill', verdict: 'serious_fault', note: 'Wrong dose' })

  await user.click(screen.getByRole('button', { name: 'Back to library' }))
  await user.click(await screen.findByRole('button', { name: 'Chapter two' }))
  expect(await screen.findByLabelText('Read by')).toHaveValue('Dr. Quill')
  expect(screen.getByLabelText('What you found')).toHaveValue('')
  expect(screen.getByLabelText('Short note')).toHaveValue('')
  expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }])).not.toContain('Quill')
})

it('draws a sample, leads to its unread sources and judges the library only when all were read', async () => {
  const unread = Array.from({ length: 7 }, (_, n) => ({ document_id: 'd' + n, title: 'Chapter ' + n + (n === 4 ? ' · Local practice' : '') }))
  const first = { drawn_at: '2026-10-02T12:00:00Z', asked: 50, texts: 3, sound: 3, small_fault: 0, serious_fault: 0, unread: [], at_most: null }
  const earlier = { drawn_at: '2026-11-02T12:00:00Z', asked: 20, texts: 20, sound: 18, small_fault: 1, serious_fault: 1, unread: [], at_most: 22 }
  const fresh = { drawn_at: '2026-12-26T12:00:00Z', asked: 20, texts: 20, sound: 13, small_fault: 0, serious_fault: 0, unread, at_most: null }
  let samples = [earlier, first] as unknown[]
  const sent = desk({
    'GET /director/sources': [source()],
    'GET /director/readings': () => samples,
    'POST /director/readings/draw': () => samples.length === 2 ? (samples = [fresh, earlier, first])
      : new Response(JSON.stringify({ error: { code: 'nothing_in_use', message: 'Nothing to draw from.' } }), { status: 409 })
  })
  const user = userEvent.setup()
  render(<App />)
  const says = 'At most about 22 in 100 texts in use then are likely to have a serious fault.'
  expect(await screen.findByText(says)).toBeVisible()
  expect(screen.getByText(/^Read so far: 20 · Sound: 18 · Small fault: 1 · Serious fault: 1/)).toBeVisible()
  const whole = screen.getByText('Every text in use then was read, so these counts are exact.').closest('li')
  expect(whole).toHaveTextContent('There were no more in use. Read so far: 3 · Sound: 3')
  await user.selectOptions(screen.getByLabelText('Sources to draw'), '20')
  expect(screen.queryByText('20 sources drawn.')).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Draw a sample' }))
  expect(await screen.findByText('Still to read: 7')).toBeVisible()
  expect(screen.getByText('20 sources drawn.')).toHaveAttribute('role', 'status')
  expect(sent.find(s => s.call.endsWith('/draw'))?.body).toEqual({ texts: 20 })
  // The new one says nothing yet.
  expect(screen.getAllByText(/in 100 texts/).map(p => p.textContent)).toEqual([says])
  expect(screen.getAllByText(/counts are exact/)).toHaveLength(1)
  expect(screen.getByRole('button', { name: 'Chapter 4' }).closest('li')).toHaveTextContent('Chapter 4 Local practice')
  expect(screen.getByText('Chapter 6')).not.toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Draw a sample' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Nothing to draw from.')
  expect(screen.queryByText('20 sources drawn.')).toBeNull()
  await user.click(screen.getByText('Show 2 more'))
  await user.click(screen.getByRole('button', { name: 'Chapter 6' }))
  await waitFor(() => expect(sent.at(-1)?.call).toBe('GET /director/sources/d6'))
})

it('saves pasted rows as entries, shows them in full and activates each one that was not left on hold', async () => {
  const entry = (id: string, title: string, body: string, status = 'held') => ({
    ...source({ id, title, status, revision: status === 'held' ? 1 : 2, attribution: 'Chief residents' }), eligible: [], chunks: [{ locator: 'Overview', body }] })
  let ready = false
  let refuse = (_: Response) => {}
  const late = new Promise<Response>(resolve => { refuse = resolve })
  const sent = desk({
    'GET /director/sources': [source()],
    'POST /director/sources/batch': [
      entry('a', 'Rapid response · Local practice', 'Call 5500.\nSay "code".'), entry('b', 'Masking', 'Hide it.'),
      entry('c', 'Bias', 'Any slant.'), entry('d', 'Chance', 'Luck.')],
    'PATCH /director/sources/a': entry('a', 'Rapid response · Local practice', 'Call 5500.\nSay "code".', 'active'),
    'PATCH /director/sources/b': () => ready ? entry('b', 'Masking', 'Hide it.', 'active') : late,
    'PATCH /director/sources/c': entry('c', 'Bias', 'Any slant.', 'active')
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Add source' }))
  expect(screen.getByText(/Make one entry per topic/)).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Several short entries' }))
  expect(screen.queryByLabelText('Title')).toBeNull()
  expect(screen.getAllByText(/No patient identifiers/)).toHaveLength(1)
  await user.selectOptions(screen.getByLabelText('Source type'), 'Local practice')
  await user.type(screen.getByLabelText('Attribution and permission'), 'Chief residents')
  await user.click(screen.getByRole('checkbox'))
  const save = screen.getByRole('button', { name: 'Save for review' })
  const field = screen.getByLabelText('Topics and texts')
  await user.click(field)
  await user.paste('Rapid response\n')
  expect(screen.getByText('Check row 1. Each row needs two columns and no more.')).toBeVisible()
  expect(save).toBeDisabled()
  await user.clear(field)
  await user.click(field)
  await user.paste('Rapid response\t"Call 5500.\nSay ""code""."\r\n\r\nMasking\tHide it.\r\nBias\tAny slant.\r\nChance\tLuck.\r\n')
  await user.click(screen.getByText('4 rows'))
  expect(screen.getAllByRole('listitem').map(item => item.textContent)).toEqual(['Rapid response', 'Masking', 'Bias', 'Chance'])
  await user.click(save)

  expect(await screen.findByRole('heading', { name: '4 entries saved on hold' })).toBeVisible()
  expect(sent.find(s => s.call.endsWith('/batch'))?.body).toEqual({
    source_kind: 'local', license: 'institution_owned', attribution: 'Chief residents', rights_confirmed: true,
    rows: [{ title: 'Rapid response', text: 'Call 5500.\nSay "code".' }, { title: 'Masking', text: 'Hide it.' },
      { title: 'Bias', text: 'Any slant.' }, { title: 'Chance', text: 'Luck.' }]
  })
  expect(screen.getByRole('heading', { name: 'Rapid response' })).toBeVisible()
  expect(screen.getByText(/Say "code"\./).textContent).toBe('Call 5500.\nSay "code".')
  const entries = screen.getAllByRole('article').map(entry => within(entry))
  for (const [n, title] of ['Rapid response', 'Masking', 'Bias', 'Chance'].entries()) {
    expect(entries[n]!.getByRole('checkbox', { name: 'Leave this entry on hold: ' + title })).toBeVisible()
  }
  await user.click(entries[3]!.getByRole('checkbox'))
  expect(screen.getByRole('status')).toHaveTextContent('0 of 4 active.')
  await user.click(screen.getByRole('button', { name: 'I read these entries. Activate them' }))
  // The first is active, and the second is on its way. A screen reader hears the count once, after the last.
  expect(await screen.findByText('Active')).toBeVisible()
  expect(screen.queryByRole('status')).toBeNull()
  refuse(new Response(JSON.stringify({ error: { code: 'version_changed', message: 'The source changed.' } }), { status: 409 }))
  const alert = await screen.findByRole('alert')
  expect(alert).toHaveTextContent('1 entry was not activated.Masking: The source changed.')
  expect(screen.getByText(/^2 of 4 active\./)).toBeVisible()
  const tried = () => sent.filter(s => s.call.startsWith('PATCH')).map(s => [s.call.at(-1), s.body.status, s.body.revision])
  expect(tried()).toEqual([['a', 'active', 1], ['b', 'active', 1], ['c', 'active', 1]])

  ready = true  // Only what is still on hold is tried again.
  await user.click(screen.getByRole('button', { name: 'I read these entries. Activate them' }))
  expect(await screen.findByText(/^3 of 4 active\./)).toBeVisible()
  expect(tried().slice(3)).toEqual([['b', 'active', 1]])
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByRole('button', { name: 'I read these entries. Activate them' })).toBeDisabled()
})

it('keeps the pasted rows when the server refuses some of them by number', async () => {
  const message = 'Nothing was saved. Row 2: this topic is in the library already.'
  desk({
    'GET /director/sources': [source()],
    'POST /director/sources/batch': () => new Response(JSON.stringify({ error: { code: 'rows_refused', message } }), { status: 409 })
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Add source' }))
  await user.click(screen.getByRole('button', { name: 'Several short entries' }))
  await user.type(screen.getByLabelText('Attribution and permission'), 'Chief residents')
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByLabelText('Topics and texts'))
  await user.paste('Masking\tHide it.\nTrial design\tText')
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(message)
  expect(screen.getByLabelText('Topics and texts')).toHaveValue('Masking\tHide it.\nTrial design\tText')
  // One source and several entries are written side by side. Neither choice loses the other.
  await user.click(screen.getByRole('button', { name: 'One source' }))
  await user.type(screen.getByLabelText('Title'), 'Bias')
  await user.click(screen.getByRole('button', { name: 'Several short entries' }))
  expect(screen.getByLabelText('Topics and texts')).toHaveValue('Masking\tHide it.\nTrial design\tText')
  await user.click(screen.getByRole('button', { name: 'One source' }))
  expect(screen.getByLabelText('Title')).toHaveValue('Bias')
})

it('adds pasted objectives in one step and names each row that was not added', async () => {
  const goal = (title: string) => ({ id: title, title, terms: 'masking', status: 'none', missing: [] })
  let goals = [goal('Trial design')]
  const sent = desk({
    'GET /director/sources': [source()],
    'GET /director/objectives': () => goals,
    'POST /director/objectives/batch': () => {
      goals = [...goals, goal('Explain masking')]
      return [{ row: 1, status: 'added' }, { row: 2, status: 'already_there' },
        { row: 3, status: 'refused', reason: 'Use one to twelve searchable terms.' }]
    }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Curriculum coverage' }))
  await user.click(await screen.findByText('Add several objectives'))
  const field = screen.getByLabelText('Objectives and search terms')
  const add = screen.getByRole('button', { name: 'Add these objectives' })
  expect(add).toBeDisabled()
  await user.click(field)
  await user.paste('Explain masking\tmasking\nTrial design\tallocation\n\nWeigh a cohort\tthe of')
  await user.click(add)
  expect(await screen.findByText('Added: 1 · Already there: 1 · Not added: 1')).toBeVisible()
  expect(sent.find(s => s.call.endsWith('/batch'))?.body).toEqual({ rows: [
    { title: 'Explain masking', terms: 'masking' }, { title: 'Trial design', terms: 'allocation' }, { title: 'Weigh a cohort', terms: 'the of' }] })
  expect(screen.getByText(/^Row 2\. Trial design/).textContent).toMatch(/Already there\. Its search terms stay as they are\.$/)
  expect(screen.getByText(/^Row 3\. Weigh a cohort/).textContent).toMatch(/Use one to twelve searchable terms\.$/)
  expect(screen.queryByText(/^Row 1\./)).toBeNull()
  expect(await screen.findByRole('heading', { name: 'Explain masking' })).toBeVisible()
  expect(add).toBeDisabled()  // The same rows are not sent twice.

  await user.click(field)
  await user.paste(' cohort')
  expect(screen.queryByText(/Already there/)).toBeNull()
  expect(add).toBeEnabled()
})
