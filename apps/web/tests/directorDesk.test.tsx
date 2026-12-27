import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { comeBack } from './hostedServer'

afterEach(() => vi.unstubAllGlobals())

type Sent = { call: string; body?: any }

/** A director's desk on made-up replies, by method and path. A reply can depend on what was sent, and can come late. */
function desk(replies: Record<string, unknown>) {
  const sent: Sent[] = []
  const all: Record<string, unknown> = {
    'GET /health': { pilot_enabled: true, tenancy: 'multi', model_mode: 'host' },
    'GET /pilot/access': { role: 'director', program: 'Training', last_day: null },
    'GET /director/readings': [],
    'GET /director/readers': [],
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

const note = (body: string) => ({
  id: body, kind: 'correction', body, status: 'proposed', created_on: '2026-12-23', beside: null, unsure: 1 })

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

  expect(screen.getByText(/^No resident’s assistant will receive/)).toHaveTextContent('open it and activate it. The bundles do not come back.')
  await user.click(screen.getByRole('button', { name: 'Put 2 sources on hold' }))
  expect(await screen.findByText(/2 sources put on hold\./)).toHaveFocus()  // The button that was pressed is gone.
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
  expect(screen.queryByText(/whom to call|every bundle/)).toBeNull()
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
  expect(screen.getByText(/^A new version stays on hold\./)).toHaveTextContent('withdraws every bundle that used that one.')
  expect(screen.getByLabelText('Source type')).toBeDisabled()
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  await waitFor(() => expect(sent.filter(s => s.call === 'POST /director/sources').map(s => [s.body.title, s.body.source_kind])).toEqual([
    ['Rapid response', 'local'], ['Rapid response', 'local']]))
})

it('adds a text that was removed for good only on a second press, and asks again after a change', async () => {
  const detail = { ...source({ status: 'held' }), eligible: [], chunks: [{ locator: 'Page 1', body: 'Text' }] }
  let refusal = { error: { code: 'version_changed', message: 'Open the latest version before adding a revision.' } }
  const sent = desk({
    'GET /director/sources': [],
    'GET /director/sources/one': detail,
    'POST /director/sources': (body: any) => body.again ? detail : new Response(JSON.stringify(refusal), { status: 409 })
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Add source' }))
  await user.type(screen.getByLabelText('Title'), 'Rounds')
  await user.type(screen.getByLabelText('Attribution and permission'), 'Residency program')
  await user.type(screen.getByLabelText('Location'), 'Page 1')
  await user.type(screen.getByLabelText('Passage text'), 'Text')
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Open the latest version')
  refusal = { error: { code: 'removed_source', message: 'This text was removed for good on May 2, 2026.' } }
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  expect(await screen.findByText('This text was removed for good on May 2, 2026.')).toBeVisible()
  expect(screen.getByRole('button', { name: 'Add it again' })).toHaveFocus()
  await user.type(screen.getByLabelText('Title'), ' 2')
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  await user.click(await screen.findByRole('button', { name: 'Add it again' }))
  expect(await screen.findByRole('heading', { name: 'Trial design' })).toBeVisible()
  expect(sent.filter(s => s.call === 'POST /director/sources').map(s => [s.body.title, s.body.again])).toEqual([
    ['Rounds', undefined], ['Rounds', undefined], ['Rounds 2', undefined], ['Rounds 2', true]])
})

it('leads to the source that has the title already, and asks before the text that was written is left', async () => {
  const asked = vi.fn(() => true)
  vi.stubGlobal('confirm', asked)
  const title = 'Rounds · Local practice'
  const latest = source({ id: 'two', title, version: 2, latest_version: 2, status: 'held' })
  const said = 'This title is in the library already.'
  desk({
    'GET /director/sources': [source({ title: 'Rounds' }), source({ id: 'first', title, latest_version: 2 }), latest],
    'GET /director/sources/two': { ...latest, eligible: [], chunks: [{ locator: 'Entry', body: 'Call 5500.' }] },
    'POST /director/sources': () => new Response(JSON.stringify({ error: { code: 'title_taken', message: said } }), { status: 409 })
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Add source' }))
  await user.selectOptions(screen.getByLabelText('Source type'), 'Local practice')
  await user.type(screen.getByLabelText('Title'), ' rounds')
  for (const label of ['Attribution and permission', 'Location', 'Passage text']) await user.type(screen.getByLabelText(label), 'Text')
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(said)
  const there = screen.getByRole('button', { name: 'Rounds' })
  expect(there.parentElement).toHaveTextContent(/^RoundsLocal practiceOn hold$/)
  await user.click(there)
  expect(asked).toHaveBeenCalledOnce()
  expect(await screen.findByText('Call 5500.')).toBeVisible()
})

it('counts one source of one specialty and many of several in words that fit', async () => {
  const doc = source({ study_area: 'Renal' })
  let docs = [doc]
  desk({ 'GET /director/sources': () => docs })
  const user = userEvent.setup()
  render(<App />)
  expect(await screen.findByText('1 source')).toBeVisible()
  expect(screen.getByText('1 specialty')).toBeVisible()
  expect(screen.queryByText(/\d replaced$/)).toBeNull()
  docs = Array.from({ length: 3600 }, (_, n) => ({
    ...doc, id: `doc_${n}`, study_area: n ? 'Renal' : 'Cardiology', status: ['active', 'held', 'superseded'][n % 3]! }))
  await user.click(screen.getByRole('button', { name: 'Refresh library' }))
  expect(await screen.findByText('3,600 sources')).toBeVisible()
  for (const part of ['1,200 on hold', '1,200 active', '1,200 replaced', '2 specialties']) expect(screen.getByText(part)).toBeVisible()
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
  expect(general!.getByText('December 23, 2026 · beside')).toBeVisible()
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

it('lists what is always sent with a text, opens it to be put on hold and leads back to the text', async () => {
  const fix = source({ id: 'fix', title: 'Trial design · Correction 1a2b3c' })
  const goes = { document_id: 'fix', title: fix.title, body: 'Masking is now called blinding.', decided_on: '2026-12-23',
    also: ['Follow-up', 'Night calls · Local practice'] }
  let status = 'active'
  const page = (doc: object, items: object[], sent_with: string[] = []) => ({
    ...doc, eligible: [0], chunks: [{ locator: 'Page 1', body: 'Text' }], corrections: { instead: false, items, sent_with } })
  const sent = desk({
    'GET /director/sources': [source()],
    'GET /director/sources/one': () => page(source(), status === 'active' ? [goes] : []),
    'GET /director/sources/fix': () => page({ ...fix, status }, [], ['Follow-up', 'Trial design']),
    'PATCH /director/sources/fix': (body: any) => { status = body.status; return page({ ...fix, status }, []) }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  const list = (await screen.findByRole('heading', { name: 'Always sent with this text:' })).closest('.card')!
  expect(list).toHaveTextContent('Masking is now called blinding.Added December 23, 2026 · Also sent with Follow-up, Night calls')
  expect(screen.queryByText(/Activation does not end a correction|without this correction/)).toBeNull()
  await user.click(within(list as HTMLElement).getByRole('button', { name: fix.title }))
  expect(await screen.findByText(/^A hold removes this version/)).toHaveTextContent('have already read. ' +
    'They do not come back if you activate it again. These texts then go out without this correction: Follow-up, Trial design.')
  await user.click(screen.getByRole('button', { name: 'Put on hold' }))
  expect(await screen.findByText('On hold')).toBeVisible()
  expect(screen.getByText(/^Check each passage/)).toHaveTextContent('From then on it is always sent with: Follow-up, Trial design. ' +
    'Bundles built on the words it corrects are withdrawn, unless they already have the correction.')
  expect(screen.queryByText(/Always sent with this text/)).toBeNull()
  expect(sent.filter(s => s.call.startsWith('PATCH')).map(s => [s.call, s.body.status])).toEqual([['PATCH /director/sources/fix', 'held']])
  await user.click(screen.getByRole('button', { name: 'Back to the source' }))
  expect(await screen.findByRole('heading', { name: 'Trial design' })).toBeVisible()
  expect(screen.queryByText(/Always sent with this text/)).toBeNull()
  expect(screen.getByRole('button', { name: 'Back to library' })).toBeVisible()
})

it('names what will still be sent before a new version is activated, and what goes instead of a corrected correction', async () => {
  const goes = (id: string, also: string[] = []) => ({
    document_id: id, title: 'Trial design · Correction ' + id, body: 'Text ' + id, decided_on: '2026-12-23', also })
  const page = (id: string, corrections: object) => ({
    ...source({ id, title: 'Version ' + id, status: 'held', version: 2, latest_version: 2 }),
    eligible: [], chunks: [{ locator: 'Page 1', body: 'Text' }], corrections })
  const docs = [page('new', { instead: false, items: [goes('a1', ['Journal club']), goes('b2', ['Follow-up', 'Journal club'])], sent_with: [] }),
    page('fix', { instead: true, items: [goes('c3')], sent_with: [] })]
  desk({ 'GET /director/sources': docs, 'GET /director/sources/new': docs[0], 'GET /director/sources/fix': docs[1] })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Version new' }))
  expect(await screen.findByText(/^Activation does not end a correction\./)).toHaveTextContent('Still sent with this text: ' +
    'Trial design · Correction a1, Trial design · Correction b2. Put a correction on hold if the new text settles its point. ' +
    'These texts then go out without it, too: Journal club, Follow-up.')
  expect(screen.getByRole('button', { name: 'Activate source' })).toBeEnabled()
  await user.click(screen.getByRole('button', { name: 'Back to library' }))
  await user.click(await screen.findByRole('button', { name: 'Version fix' }))
  expect(await screen.findByRole('heading', { name: 'Sent instead of this text:' })).toBeVisible()
  expect(screen.getByText(/Still sent instead of this text: Trial design · Correction c3\..* settles its point\.$/)).toBeVisible()
})

it('names the newer version on the page of an older one and says that a hold on that one is for good', async () => {
  const first = source({ latest_version: 3 })
  const page = (doc: object, versions: object[]) => ({ ...doc, eligible: [0], chunks: [{ locator: 'Page 1', body: 'Text' }], versions })
  const other = (id: string, version: number, status: string) => ({ document_id: id, version, status, same_words: false })
  desk({
    'GET /director/sources': [first],
    'GET /director/sources/one': page(first, [other('three', 3, 'held')]),
    'GET /director/sources/three': page(source({ id: 'three', version: 3, latest_version: 3, status: 'held' }), [other('one', 1, 'active')])
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  const newer = await screen.findByRole('button', { name: 'Version 3' })
  expect(newer.parentElement).toHaveTextContent(/^Version 3 is on hold\.$/)
  expect(screen.getByText(/^A hold removes this version/)).toHaveTextContent(
    'have already read. It is not the latest version, so you cannot activate it again.')
  await user.click(newer)
  expect(await screen.findByText(/^Version 3 · note/)).toBeVisible()
  expect(screen.getByText(/^Check each passage/)).toHaveTextContent(
    'Activation replaces version 1 and withdraws every bundle that used it, including ones residents have already read.')
  expect(screen.getByRole('button', { name: 'Version 1' }).parentElement).toHaveTextContent(/^Version 1 is in use\.$/)
  await user.click(screen.getByRole('button', { name: 'Back to the source' }))
  expect(await screen.findByText(/^Version 1 · note/)).toBeVisible()
})

it('says in the navigation how many notes wait, and one less after a decision', async () => {
  let waiting = [note('first'), note('second')]
  desk({
    'GET /pilot/access': () => ({ role: 'director', program: 'Training', last_day: null, waiting: waiting.length }),
    'GET /director/sources': [source()],
    'GET /director/proposals': () => ({ waiting, added: [], counts: { waiting: waiting.length, added: 0, rejected: 0 } }),
    'POST /director/proposals/first': () => { waiting = [note('second')]; return {} },
    'POST /director/proposals/second': () => { waiting = []; return {} }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'New material (2)' }))
  await user.click(await screen.findByRole('button', { name: 'Dismiss: first' }))
  expect(await screen.findByRole('button', { name: 'New material (1)' })).toBeVisible()
  expect(screen.getByText('second').closest('li')).toHaveFocus()  // The button went with its note.
  await user.click(screen.getByRole('button', { name: 'Stage on hold: second' }))
  expect(await screen.findByRole('button', { name: 'New material' })).toBeVisible()  // No number once nothing waits.
  expect(screen.getByRole('heading', { name: 'Waiting for review · 0' })).toHaveFocus()
  expect(screen.getByText('Nothing is waiting.')).toBeVisible()
})

it('shows what a colleague added as soon as the library is refreshed or the number in the navigation changes', async () => {
  let waiting = [note('first')]
  let samples: unknown[] = []
  const sent = desk({
    'GET /pilot/access': () => ({ role: 'director', program: 'Training', last_day: null, waiting: waiting.length }),
    'GET /director/sources': [source()],
    'GET /director/readings': () => samples,
    'GET /director/proposals': () => ({ waiting, added: [], counts: { waiting: waiting.length, added: 0, rejected: 0 } })
  })
  const user = userEvent.setup()
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Random sample' })).toBeVisible()
  samples = [{ drawn_at: '2026-12-26T12:00:00Z', asked: 20, texts: 1, sound: 1, small_fault: 0, serious_fault: 0, unread: [], at_most: null }]
  await user.click(screen.getByRole('button', { name: 'Refresh library' }))
  expect(await screen.findByText(/^1 source drawn on/)).toBeVisible()

  const listed = () => sent.filter(s => s.call === 'GET /director/proposals').length
  await user.click(screen.getByRole('button', { name: 'New material (1)' }))
  await screen.findByText('first')
  await comeBack()
  expect(listed()).toBe(1)  // Nothing changed.
  screen.getByText('first').closest('li')!.focus()  // Where a keyboard is after a decision. That alone holds nothing up.
  waiting = [note('second'), ...waiting]
  await comeBack()
  expect(await screen.findByRole('heading', { name: 'Waiting for review · 2' })).toBeVisible()
  expect(screen.getByRole('button', { name: 'New material (2)' })).toBeVisible()
  // The rows do not move while someone is about to press one of their buttons. That would decide about another note.
  screen.getByRole('button', { name: 'Dismiss: first' }).focus()
  waiting = [note('third'), ...waiting]
  await comeBack()
  expect(await screen.findByRole('button', { name: 'New material (3)' })).toBeVisible()
  expect(screen.getByRole('heading', { name: 'Waiting for review · 2' })).toBeVisible()
  screen.getByRole('button', { name: 'Refresh' }).focus()
  await comeBack()
  expect(await screen.findByRole('heading', { name: 'Waiting for review · 3' })).toBeVisible()
  expect(listed()).toBe(3)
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
  expect(rows[0]).toMatch(/staged by a director · December 23, 2026On hold$/)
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
  expect(screen.getByText('Saved.')).toHaveFocus()
  expect(screen.getByText(/To correct a reading, save another one\. The latest counts, in random samples as well\./)).toBeVisible()
  expect(sent.find(s => s.call.endsWith('/readings') && s.body)?.body).toEqual({ reader: 'Dr. Quill', verdict: 'serious_fault', note: 'Wrong dose' })

  await user.click(screen.getByRole('button', { name: 'Back to library' }))
  await user.click(await screen.findByRole('button', { name: 'Chapter two' }))
  expect(await screen.findByLabelText('Read by')).toHaveValue('Dr. Quill')
  expect(screen.getByLabelText('What you found')).toHaveValue('')
  expect(screen.getByLabelText('Short note')).toHaveValue('')
  expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }])).not.toContain('Quill')
})

it('says before a serious fault is saved what becomes of the version that took the place of the text', async () => {
  let same_words = true
  desk({
    'GET /director/sources': [source()],
    'GET /director/sources/one': () => ({
      ...source({ status: 'superseded', latest_version: 2 }), eligible: [], chunks: [{ locator: 'Page 1', body: 'Text' }],
      versions: [{ document_id: 'two', version: 2, status: 'active', same_words }] })
  })
  const user = userEvent.setup()
  render(<App />)
  for (const says of ['Version 2 is in use and has the same words. Saving this puts it on hold and withdraws every bundle that used it.',
    'Version 2 is in use and has other words, so it stays in use. Read it as well.']) {
    await user.click(await screen.findByRole('button', { name: 'Trial design' }))
    await user.selectOptions(await screen.findByLabelText('What you found'), 'small_fault')
    expect(screen.queryByText(/^Version 2 is in use and/)).toBeNull()
    await user.selectOptions(screen.getByLabelText('What you found'), 'serious_fault')
    expect(screen.getByText(/^Version 2 is in use and/)).toHaveTextContent(says)
    expect(screen.queryByText(/^Saving this puts the source on hold/)).toBeNull()
    same_words = false
    await user.click(screen.getByRole('button', { name: 'Back to library' }))
  }
})

const gone = () => new Response(null, { status: 204 })
const off = 'Remove it from every reading: '

it('removes the name of a reader where it stands, on a second press, and keeps what was found', async () => {
  let reader = 'Dr. Quill'
  let answer = () => new Response(JSON.stringify({ error: { code: 'not_found', message: 'No such reader.' } }), { status: 404 })
  const sent = desk({
    'GET /director/sources': [source()],
    'GET /director/sources/one': () => ({ ...source(), eligible: [0], chunks: [{ locator: 'Page 1', body: 'Text' }],
      reading: { reader, verdict: 'small_fault', note: 'Page 4 says days', read_at: '2026-12-26T12:00:00Z' } }),
    'GET /director/readers': () => reader ? [reader] : [],
    'DELETE /director/readers': () => answer()
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  const line = await screen.findByText(/^Read by Dr\. Quill on .*2026: small fault\. Page 4 says days$/)
  await user.type(screen.getByLabelText('Read by'), 'Dr. Quill')
  await user.click(screen.getByRole('button', { name: 'Remove this name: Dr. Quill' }))
  expect(screen.getByText(/It cannot be undone\. Backup copies keep the name until they expire\./)).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Cancel: Dr. Quill' }))
  expect(screen.queryByRole('button', { name: off + 'Dr. Quill' })).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Remove this name: Dr. Quill' }))
  expect(sent.some(s => s.call.startsWith('DELETE'))).toBe(false)
  await user.click(screen.getByRole('button', { name: off + 'Dr. Quill' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('No such reader.')
  expect(line).toHaveTextContent('Read by Dr. Quill')

  answer = () => { reader = ''; return gone() }
  await user.click(screen.getByRole('button', { name: off + 'Dr. Quill' }))
  await waitFor(() => expect(line).toHaveTextContent(/^Name removed\. Read by faculty on .*2026: small fault\. Page 4 says days$/))
  expect(line).toHaveFocus()
  expect(sent.filter(s => s.call.startsWith('DELETE')).map(s => s.body)).toEqual([{ reader: 'Dr. Quill' }, { reader: 'Dr. Quill' }])
  expect(screen.queryByText(/It cannot be undone/)).toBeNull()
  expect(screen.getByLabelText('Read by')).toHaveValue('')  // Or the next reading would bring it back.
})

it('lists every name of a reader, also from a corrected reading, and goes on at the next one after a removal', async () => {
  let readers: string[] = []
  const sent = desk({
    'GET /director/sources': [source()],
    'GET /director/sources/one': { ...source(), eligible: [0], chunks: [{ locator: 'Page 1', body: 'Text' }], reading: null },
    'GET /director/readers': () => readers,
    'DELETE /director/readers': (body: any) => { readers = readers.filter(name => name !== body.reader); return gone() }
  })
  const user = userEvent.setup()
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Random sample' })).toBeVisible()
  expect(screen.queryByText('Names of readers')).toBeNull()
  readers = ['Dr. Ink', 'Dr. Quill']
  await user.click(screen.getByRole('button', { name: 'Trial design' }))
  await user.type(await screen.findByLabelText('Read by'), 'Dr. Ink')
  await user.click(screen.getByRole('button', { name: 'Back to library' }))
  await user.click(await screen.findByText('Names of readers'))
  for (const [name, next] of [['Dr. Ink', () => screen.getByText('Dr. Quill').closest('li')],
    ['Dr. Quill', () => screen.getByRole('heading', { name: 'Random sample' })]] as const) {
    await user.click(screen.getByRole('button', { name: 'Remove this name: ' + name }))
    await user.click(screen.getByRole('button', { name: off + name }))
    await waitFor(() => expect(screen.queryByText(name)).toBeNull())
    await waitFor(() => expect(next()).toHaveFocus())
  }
  expect(sent.filter(s => s.call.startsWith('DELETE')).map(s => s.body)).toEqual([{ reader: 'Dr. Ink' }, { reader: 'Dr. Quill' }])
  expect(screen.queryByText('Names of readers')).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Trial design' }))
  expect(await screen.findByLabelText('Read by')).toHaveValue('')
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

it('draws no conclusion from a sample that lost a text', async () => {
  desk({
    'GET /director/sources': [source()],
    'GET /director/readings': [{ drawn_at: '2026-11-02T12:00:00Z', asked: 20, texts: 20, removed: 2, sound: 18, small_fault: 0,
      serious_fault: 0, unread: [], at_most: null }]
  })
  render(<App />)
  const line = (await screen.findByText(/^20 sources drawn on/)).closest('li')
  expect(line).toHaveTextContent('Read so far: 18 · Sound: 18 · Small fault: 0 · Serious fault: 0 · Removed since then: 2')
  expect(line).toHaveTextContent('Without what was removed, this sample says nothing about the library.')
  expect(screen.queryByText(/counts are exact|in 100 texts/)).toBeNull()
})

it('removes a text on hold for good only on a second press, after it said what that does', async () => {
  const doc = source({ status: 'held', revision: 3, version: 2, latest_version: 2 })
  const page = { ...doc, eligible: [], chunks: [{ locator: 'Page 1', body: 'Text' }] }
  const refusal = { error: { code: 'in_use', message: 'Put on hold first: Trial design, version 1.' } }
  let answer = () => new Response(JSON.stringify(refusal), { status: 409 })
  const sent = desk({
    'GET /director/sources': [doc, source({ id: 'two', title: 'In use' })],
    'GET /director/sources/one': page,
    'GET /director/sources/two': { ...page, ...source({ id: 'two', title: 'In use' }) },
    'DELETE /director/sources/one': () => answer()
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'In use' }))
  expect(await screen.findByRole('button', { name: 'Put on hold' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Remove for good' })).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Back to library' }))
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  await user.click(await screen.findByRole('button', { name: 'Remove for good', expanded: false }))
  const said = screen.getByText(/^This removes every version of the text/)
  expect(said).toHaveTextContent('A correction stays if another source has the ' +
    'words it corrects. It cannot be undone. If one version is sound, copy its text first and add it again afterwards. Bundles built ' +
    'on it stay withdrawn, but residents keep what these quoted in their own records. A random sample that had the text no longer says ' +
    'anything about the library. Backup copies keep the text until they expire. A file it came from stays where you keep it.')
  expect(screen.getByRole('button', { name: 'Remove this text for good' })).toHaveAccessibleDescription(said.textContent!)
  await user.click(screen.getByRole('button', { name: 'Cancel', expanded: true }))
  expect(screen.queryByRole('button', { name: 'Remove this text for good' })).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Remove for good' }))
  expect(sent.some(s => s.call.startsWith('DELETE'))).toBe(false)
  await user.click(screen.getByRole('button', { name: 'Remove this text for good' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Put on hold first: Trial design, version 1.')

  answer = () => new Response(JSON.stringify({ still_under: [] }))
  await user.click(screen.getByRole('button', { name: 'Remove this text for good' }))
  const gone = 'The text was removed for good. Another source may have the same in other words. Search for its topic to find it.'
  expect(await screen.findByText(gone)).toHaveFocus()
  expect(screen.getByRole('heading', { name: 'Program library' })).toBeVisible()
  expect(sent.filter(s => s.call.startsWith('DELETE')).map(s => s.body)).toEqual([{ revision: 3 }, { revision: 3 }])
  await user.click(screen.getByRole('button', { name: 'Curriculum coverage' }))
  await user.click(screen.getByRole('button', { name: 'Sources' }))
  expect(await screen.findByRole('heading', { name: 'Program library' })).toBeVisible()
  expect(screen.queryByText(gone)).toBeNull()
})

it('says that a text was removed also when the answer was lost, and that it cannot name the others with its sentences', async () => {
  const doc = source({ status: 'held' })
  let gone = false
  desk({
    'GET /director/sources': () => gone ? [] : [doc],
    'GET /director/sources/one': () => gone ? undefined : { ...doc, eligible: [], chunks: [{ locator: 'Page 1', body: 'Text' }] },
    'DELETE /director/sources/one': () => { gone = true; throw new TypeError('Failed to fetch') }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  await user.click(await screen.findByRole('button', { name: 'Remove for good' }))
  await user.click(screen.getByRole('button', { name: 'Remove this text for good' }))
  expect(await screen.findByText(/^The text was removed for good\./)).toHaveTextContent('The text was removed for good. This time ' +
    'the desk cannot name other sources with its sentences. Another source may have the same in other words. Search for its topic to find it.')
  expect(screen.getByRole('heading', { name: 'Program library' })).toBeVisible()
})

/** The server did what was asked, and its answer never came. */
const lost = () => new Response(null, { status: 502 })

it('shows on the page of a source what was done although the answer was lost, and keeps a typed reading when nobody answers at all', async () => {
  let status = 'held'
  let reading: object | null = null
  let down = false
  const sent = desk({
    'GET /director/sources': () => [source({ status })],
    'GET /director/sources/one': () => down ? lost()
      : { ...source({ status }), study_area: 'Methods', eligible: [0], chunks: [{ locator: 'Page 1', body: 'Text' }], reading },
    'PATCH /director/sources/one': (body: any) => { if (!down) status = body.status; return lost() },
    'POST /director/sources/one/readings': (body: any) => { reading = { ...body, read_at: '2026-12-26T12:00:00Z' }; return lost() }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  await user.type(await screen.findByLabelText('Read by'), 'Dr. Quill')
  await user.type(screen.getByLabelText('Short note'), 'Fine')
  const sure = () => screen.getByRole('checkbox', { name: /^I checked this article/ })
  await user.click(sure())
  await user.click(screen.getByRole('button', { name: 'Activate source' }))
  expect(await screen.findByRole('button', { name: 'Put on hold' })).toHaveFocus()
  expect(screen.queryByRole('alert')).toBeNull()  // Whoever tried again would take it back.
  await user.click(screen.getByRole('button', { name: 'Put on hold' }))
  expect(await screen.findByRole('button', { name: 'Activate source' })).toBeDisabled()
  expect(sure()).not.toBeChecked()
  expect(screen.queryByRole('alert')).toBeNull()
  await user.selectOptions(screen.getByLabelText('What you found'), 'sound')
  await user.click(screen.getByRole('button', { name: 'Save reading' }))
  expect(await screen.findByText(/^Read by Dr\. Quill on .*: sound\. Fine$/)).toBeVisible()
  down = true
  const looks = sent.filter(({ call }) => call === 'GET /director/sources/one').length
  await user.click(sure())
  await user.click(screen.getByRole('button', { name: 'Activate source' }))
  await waitFor(() => expect(sent.filter(({ call }) => call === 'GET /director/sources/one').length).toBeGreaterThan(looks))
  await comeBack()
  const card = within(screen.getByRole('button', { name: 'Activate source' }).closest<HTMLElement>('.card')!)
  expect(card.getByRole('alert')).toHaveTextContent(/^Vademecum is not answering right now\./)
  expect(screen.getByLabelText('Short note')).toHaveValue('Fine')
})

it('shows in each list of the director what was done although the answer was lost, and goes on there', async () => {
  const sample = { drawn_at: '2026-12-26T12:00:00Z', asked: 50, texts: 3, sound: 3, small_fault: 0, serious_fault: 0, unread: [], at_most: null }
  const objective = (title: string) => ({ id: title, title, terms: title, status: 'all_terms', missing: [] })
  const there = { samples: [] as object[], readers: ['Dr. Ink', 'Dr. Quill'], goals: ['Allocation', 'Blinding'].map(objective), waiting: [note('first'), note('second')] }
  desk({
    'GET /director/sources': [source()],
    'GET /director/readings': () => there.samples,
    'POST /director/readings/draw': () => { there.samples = [sample]; return lost() },
    'GET /director/readers': () => there.readers,
    'DELETE /director/readers': () => { there.readers = ['Dr. Quill']; return lost() },
    'GET /director/objectives': () => there.goals,
    'POST /director/objectives': (body: any) => { there.goals = [...there.goals, objective(body.title)]; return lost() },
    'DELETE /director/objectives/Allocation': () => { there.goals = there.goals.slice(1); return lost() },
    'GET /director/proposals': () => ({ waiting: there.waiting, added: [], counts: { waiting: there.waiting.length, added: 0, rejected: 0 } }),
    'POST /director/proposals/first': () => { there.waiting = [note('second')]; return lost() }
  })
  const user = userEvent.setup()
  const press = async (name: string) => user.click(await screen.findByRole('button', { name }))
  const row = (text: string) => screen.getByText(text).closest('li')
  render(<App />)
  await press('Draw a sample')
  expect(await screen.findByText(/^3 sources drawn on/)).toBeVisible()
  await user.click(screen.getByText('Names of readers'))
  await press('Remove this name: Dr. Ink')
  await press(off + 'Dr. Ink')
  await waitFor(() => expect(row('Dr. Quill')).toHaveFocus())
  expect(screen.queryByText('Dr. Ink')).toBeNull()

  await press('New material')
  await press('Dismiss: first')
  await waitFor(() => expect(row('second')).toHaveFocus())
  expect(screen.getByRole('heading', { name: 'Waiting for review · 1' })).toBeVisible()

  await press('Curriculum coverage')
  await user.type(await screen.findByLabelText('Learning objective'), 'Cohorts')
  await user.type(screen.getByLabelText('Search terms'), 'cohort')
  await press('Add to program')
  expect(await screen.findByRole('heading', { name: 'Cohorts' })).toBeVisible()
  expect(screen.getByLabelText('Learning objective')).toHaveValue('Cohorts')
  await press('Retire: Allocation')
  await press('Retire objective: Allocation')
  await waitFor(() => expect(screen.getByRole('heading', { name: 'Blinding' }).closest('li')).toHaveFocus())
  expect(screen.queryByRole('heading', { name: 'Allocation' })).toBeNull()
})

const refusal = (code: string, message: string) => new Response(JSON.stringify({ error: { code, message } }), { status: 409 })

/** A source on hold. A press on an earlier state of it is refused, as by the real server. While `away`, nothing arrives there. */
function onHold(study_area: string | null) {
  const server = { doc: source({ status: 'held', revision: 1 }), away: false }
  const page = () => ({ ...server.doc, study_area, eligible: [0], chunks: [{ locator: 'Page 1', body: 'Text' }] })
  const sent = desk({
    'GET /director/sources': [server.doc],
    'GET /director/sources/one': page,
    'POST /director/sources/one/readings': () => server.away ? lost() : page(),
    'PATCH /director/sources/one': ({ status, revision }: any) => {
      if (server.away) return lost()
      if (revision !== server.doc.revision) return refusal('version_changed', 'The source changed. Refresh the library and check it again.')
      server.doc = source({ status, revision: revision + 1 })
      return page()
    }
  })
  return { server, sent }
}
const usedAndHeldAgain = source({ status: 'held', revision: 3 })  // A colleague used it and found a serious fault.

it.each([
  ['refuses', 'an imported study note', 'Methods'], ['never gets', 'an imported study note', 'Methods'],
  ['refuses', 'a note of the program', null], ['never gets', 'a note of the program', null]
])('undoes no hold that a colleague set meanwhile when the server %s the first press on %s', async (first, _, study_area) => {
  const { server, sent } = onHold(study_area)
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  const activate = await screen.findByRole('button', { name: 'Activate source' })
  if (study_area) await user.click(screen.getByRole('checkbox', { name: /^I checked this article/ }))
  server.doc = usedAndHeldAgain
  server.away = first === 'never gets'
  for (let press = 1; press <= 3; press++) {
    await user.click(activate)
    expect(await screen.findByRole('alert')).toHaveTextContent(server.away ? /^Vademecum is not answering right now\./ : /^The source changed\./)
    server.away = false
    await comeBack()  // By then the page has an answer to whatever it looked up.
  }
  expect(server.doc.status).toBe('held')
  expect(sent.filter(s => s.call.startsWith('PATCH')).map(s => s.body.revision)).toEqual([1, 1, 1])
})

it('undoes no hold that a colleague set meanwhile after a reading that never arrived', async () => {
  const { server } = onHold(null)
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  await user.type(await screen.findByLabelText('Read by'), 'Dr. Quill')
  await user.selectOptions(screen.getByLabelText('What you found'), 'sound')
  server.doc = { ...usedAndHeldAgain, reading: { reader: 'Dr. Ink', verdict: 'serious_fault', note: '', read_at: '2026-12-26T12:00:00Z' } } as typeof server.doc
  server.away = true
  await user.click(screen.getByRole('button', { name: 'Save reading' }))
  expect(await screen.findByText(/^Vademecum is not answering right now\./)).toBeVisible()
  await comeBack()
  server.away = false
  await user.click(screen.getByRole('button', { name: 'Activate source' }))
  expect(await screen.findByText(/^The source changed\./)).toBeVisible()
  expect(server.doc.status).toBe('held')
})

it('asks again whether the article was checked when a colleague has used it and put it on hold since', async () => {
  const { server } = onHold('Methods')
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  const checked = await screen.findByRole('checkbox', { name: /^I checked this article/ })
  await user.click(checked)
  await user.type(screen.getByLabelText('Read by'), 'Dr. Quill')
  for (const doc of [server.doc, usedAndHeldAgain]) {  // A reading alone changes nothing about it.
    expect(checked).toBeChecked()
    server.doc = doc
    await user.selectOptions(screen.getByLabelText('What you found'), 'small_fault')
    await user.click(screen.getByRole('button', { name: 'Save reading' }))
    expect(await screen.findByText('Saved.')).toBeVisible()
    await comeBack()
  }
  expect(checked).not.toBeChecked()
  expect(screen.getByRole('button', { name: 'Activate source' })).toBeDisabled()
})

it.each(['Dismiss', 'Stage on hold'])('keeps a note with the reason after %s if the second assistant was faster, and lets it go if only the answer was lost', async (choice) => {
  let waiting = [note('first'), note('second')]
  let added: object[] = []
  let arrives = false
  const add = (body: string, status: string, source_status: string) => {
    waiting = waiting.filter(other => other.body !== body)
    if (status !== 'dismissed') added = [...added, { ...note(body), status, source_status, decided_on: '2026-12-26', document_id: body, title: 'Added ' + body }]
  }
  desk({
    'GET /director/sources': [source()],
    'GET /director/proposals': () => ({ waiting, added, counts: { waiting: waiting.length, added: added.length, rejected: 0 } }),
    'POST /director/proposals/first': () => arrives ? refusal('already_decided', 'This proposal was already handled.') : lost(),
    'POST /director/proposals/second': ({ action }: any) => { add('second', action === 'stage' ? 'staged' : 'dismissed', 'held'); return lost() }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'New material' }))
  const press = await screen.findByRole('button', { name: choice + ': first' })
  add('first', 'accepted', 'active')
  for (const says of [/^Vademecum is not answering right now\./, 'This proposal was already handled.']) {
    await user.click(press)
    expect(await within(press.closest('li')!).findByRole('alert')).toHaveTextContent(says)
    await comeBack()
    expect(press).toHaveFocus()
    arrives = true
  }
  await user.click(screen.getByRole('button', { name: choice + ': second' }))
  expect(await screen.findByRole('heading', { name: 'Waiting for review · 0' })).toHaveFocus()
  expect(screen.queryByRole('alert')).toBeNull()
})

it('offers no removal for an earlier version', async () => {
  const doc = source({ title: 'Rounds', status: 'held', latest_version: 2 })
  desk({
    'GET /director/sources': [doc],
    'GET /director/sources/one': { ...doc, eligible: [], chunks: [{ locator: 'Page 1', body: 'Text' }] }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Rounds' }))
  expect(await screen.findByText('On hold')).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Remove for good' })).toBeNull()  // All versions go together, from the latest.
})

it('says after a removal where the same words still are, opens each source and leads back to the list', async () => {
  const doc = source({ status: 'held' })
  const other = source({ id: 'two', title: 'Trial design 2' })
  const page = (one: object) => ({ ...one, eligible: [], chunks: [{ locator: 'Page 1', body: 'Text' }] })
  desk({
    'GET /director/sources': [doc, other],
    'GET /director/sources/one': page(doc),
    'GET /director/sources/two': page(other),
    'DELETE /director/sources/one': {
      still_under: [{ document_id: 'two', title: 'Trial design 2' }, { document_id: 'three', title: 'Night calls · Local practice' }] }
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Trial design' }))
  await user.click(await screen.findByRole('button', { name: 'Remove for good' }))
  expect(screen.queryByText(/If one version is sound/)).toBeNull()  // It has only one.
  await user.click(screen.getByRole('button', { name: 'Remove this text for good' }))
  const said = await screen.findByText(/^The text was removed for good\./)
  expect(said).toHaveTextContent(/^The text was removed for good\. Some of its sentences are still in: Trial design 2, Night calls\. Another source may/)
  expect(said).toHaveFocus()
  await user.click(within(said).getByRole('button', { name: 'Trial design 2' }))
  expect(await screen.findByRole('heading', { name: 'Trial design 2' })).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Back to library' }))
  expect(await screen.findByText(/^The text was removed for good\./)).toHaveTextContent('Night calls')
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

  expect(await screen.findByRole('heading', { name: '4 entries saved on hold' })).toHaveFocus()
  expect(screen.getByText(/You cannot open this page again once you leave it/)).toBeVisible()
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

it('counts an entry as active when only the answer was lost, and never takes back a hold that a colleague set meanwhile', async () => {
  const entry = (id: string, title: string, changes = {}) => ({
    ...source({ id, title, status: 'held', revision: 1, ...changes }), eligible: [], chunks: [{ locator: 'Overview', body: 'Text' }] })
  const sent = desk({
    'GET /director/sources': [source()],
    'POST /director/sources/batch': [entry('a', 'Masking'), entry('b', 'Bias')],
    'GET /director/sources/a': entry('a', 'Masking', { status: 'active', revision: 2 }),
    'GET /director/sources/b': entry('b', 'Bias', { revision: 3 }),
    'PATCH /director/sources/a': () => { throw new TypeError('Failed to fetch') },
    'PATCH /director/sources/b': () => new Response(JSON.stringify({ error: { code: 'version_changed', message: 'The source changed.' } }), { status: 409 })
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Add source' }))
  await user.click(screen.getByRole('button', { name: 'Several short entries' }))
  await user.type(screen.getByLabelText('Attribution and permission'), 'Chief residents')
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByLabelText('Topics and texts'))
  await user.paste('Masking\tText\nBias\tText')
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  await user.click(await screen.findByRole('button', { name: 'I read these entries. Activate them' }))
  expect((await screen.findByRole('alert')).textContent).toBe('1 entry was not activated.Bias: The source changed.')
  expect(screen.getByText(/^1 of 2 active\./)).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'I read these entries. Activate them' }))
  await screen.findByText(/^1 of 2 active\./)
  // The hold that the page has not shown is not undone. The server refuses the older number again.
  expect(sent.filter(s => s.call.startsWith('PATCH')).map(s => [s.call.at(-1), s.body.revision])).toEqual([['a', 1], ['b', 1], ['b', 1]])
})

it('asks before a text that is being written would be lost, wherever the way leads', async () => {
  let answer = false
  const asked = vi.fn((_: string) => answer)
  vi.stubGlobal('confirm', asked)
  const closes = () => fireEvent(window, new Event('beforeunload', { cancelable: true }))
  desk({ 'GET /director/sources': [source()], 'GET /director/proposals': { waiting: [], added: [], counts: { waiting: 0, added: 0, rejected: 0 } } })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Your sign-in' }))
  await user.click(screen.getByRole('button', { name: 'Sources' }))
  await user.click(await screen.findByRole('button', { name: 'Add source' }))
  expect(closes()).toBe(true)
  await user.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(await screen.findByRole('heading', { name: 'Program library' })).toBeVisible()
  expect(asked).not.toHaveBeenCalled()  // Nothing was written.

  await user.click(screen.getByRole('button', { name: 'Add source' }))
  await user.click(screen.getByLabelText('Passage text'))
  await user.paste('Masking hides the treatment.')
  for (const name of ['Sources', 'Curriculum coverage', 'New material', 'Your sign-in', 'Cancel']) {
    await user.click(screen.getByRole('button', { name }))
    expect(screen.getByLabelText('Passage text')).toHaveValue('Masking hides the treatment.')
  }
  window.history.back()  // To the sign-in page, the only one with an address of its own.
  await waitFor(() => expect(asked).toHaveBeenCalledTimes(6))
  expect(screen.getByLabelText('Passage text')).toHaveValue('Masking hides the treatment.')
  expect(window.location.pathname).toBe('/')
  expect(new Set(asked.mock.calls.flat())).toEqual(new Set(['Leave this page? What you entered here is not saved. Choose Cancel to stay.']))
  expect(closes()).toBe(false)  // The browser asks in its own words.
  await user.click(screen.getByRole('link', { name: 'Skip to content' }))  // It changes the address, too, and opens no page.
  expect(asked).toHaveBeenCalledTimes(6)
  expect(window.location.hash).toBe('#main')
  answer = true
  await user.click(screen.getByRole('button', { name: 'New material' }))
  expect(await screen.findByRole('heading', { name: 'New material' })).toBeVisible()
  expect(closes()).toBe(true)
})

it('says why a text was refused in the words of the check that refused it, and nothing that only a programmer understands', async () => {
  let fields = [{ field: 'chunks', problem: 'Value error, Passage 1 names a slide.' }, { field: 'title', problem: 'String should match a pattern' }]
  desk({
    'GET /director/sources': [source()],
    'POST /director/sources': () => new Response(
      JSON.stringify({ error: { code: 'invalid_request', message: 'That request could not be accepted.', fields } }), { status: 422 })
  })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Add source' }))
  for (const label of ['Title', 'Attribution and permission', 'Location', 'Passage text']) {
    await user.type(screen.getByLabelText(label), 'Text')
  }
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  expect((await screen.findByRole('alert')).textContent).toBe('Passage 1 names a slide.')
  fields = [fields[1]!]
  await user.click(screen.getByRole('button', { name: 'Save for review' }))
  await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('That request could not be accepted.'))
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

it('counts an Enter key that is held down on a button once, and lets it repeat in a text', async () => {
  desk({ 'GET /director/sources': [source()] })
  render(<App />)
  const button = await screen.findByRole('button', { name: 'Draw a sample' })
  expect(fireEvent.keyDown(button, { key: 'Enter' })).toBe(true)
  expect(fireEvent.keyDown(button, { key: 'Enter', repeat: true })).toBe(false)  // The browser does not press the button again.
  expect(fireEvent.keyDown(button, { key: 'Tab', repeat: true })).toBe(true)
  await userEvent.setup().click(screen.getByText('Hold a list'))
  expect(fireEvent.keyDown(screen.getByLabelText('Titles to hold'), { key: 'Enter', repeat: true })).toBe(true)
})

describe('names, focus and announcements', () => {
  const goal = (title: string) => ({ id: title, title, terms: title, status: 'none', missing: [title] })
  const page = (changes: Record<string, unknown> = {}) => ({
    ...source(changes), eligible: [0], chunks: [{ locator: 'Page 1', body: 'Text' }] })
  const full = {
    'GET /director/sources': [source()], 'GET /director/sources/one': page(),
    'GET /director/objectives': [goal('Masking'), goal('Allocation')],
    'GET /director/proposals': { waiting: [note('first'), note('second')], added: [], counts: { waiting: 2, added: 0, rejected: 0 } }
  }

  it('names the open page in the title of the tab but no text, and nothing once the desk is closed', async () => {
    let refused = false
    const paused = { error: { code: 'access_paused', message: 'Your access is paused.' } }
    desk({ ...full, 'GET /pilot/access': () => refused ? new Response(JSON.stringify(paused), { status: 403 })
      : { role: 'director', program: 'Training', last_day: null } })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Trial design' }))
    expect(document.title).toBe('Source · Vademecum')  // A title may stay in the history of the browser.
    await user.click(await screen.findByRole('button', { name: 'New version' }))
    expect(document.title).toBe('New version · Vademecum')
    for (const name of ['Curriculum coverage', 'New material', 'Sources']) {
      await user.click(screen.getByRole('button', { name }))
      expect(document.title).toBe(`${name} · Vademecum`)
    }
    await user.click(await screen.findByRole('button', { name: 'Add source' }))
    expect(document.title).toBe('Add a source · Vademecum')
    refused = true
    await comeBack()
    expect(document.title).toBe('Vademecum')
  })

  it('goes on at the heading of a page that a step on another one opened, and leaves the navigation where it is', async () => {
    desk(full)
    const user = userEvent.setup()
    render(<App />)
    const title = await screen.findByRole('button', { name: 'Trial design' })
    expect(document.body).toHaveFocus()  // So that the Tab key starts at the link to the content.
    await user.click(title)
    expect(await screen.findByRole('heading', { name: 'Trial design' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'New version' }))
    expect(screen.getByRole('heading', { name: 'Prepare a new version' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    await user.click(await screen.findByRole('button', { name: 'Back to library' }))
    expect(await screen.findByRole('heading', { name: 'Program library' })).toHaveFocus()

    const tab = screen.getByRole('button', { name: 'Curriculum coverage' })
    await user.click(tab)
    const add = await screen.findByRole('button', { name: 'Add missing material: Masking' })
    expect(tab).toHaveFocus()
    await user.click(add)
    expect(screen.getByRole('heading', { name: 'Add a source' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('heading', { name: 'Curriculum coverage' })).toHaveFocus()
  })

  it('goes on at the next objective after one was retired, and at the heading after the last', async () => {
    let goals = [goal('Allocation'), goal('Blinding'), goal('Masking')]
    const retired = (title: string) => () => {
      goals = goals.filter(one => one.id !== title)
      return new Response(null, { status: 204 })
    }
    desk({ ...full, 'GET /director/objectives': () => goals,
      'DELETE /director/objectives/Blinding': retired('Blinding'), 'DELETE /director/objectives/Masking': retired('Masking') })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Curriculum coverage' }))
    for (const title of ['Blinding', 'Masking']) {
      await user.click(await screen.findByRole('button', { name: 'Retire: ' + title }))
      await user.click(screen.getByRole('button', { name: 'Retire objective: ' + title }))
      await waitFor(() => expect(screen.queryByRole('heading', { name: title })).toBeNull())
      const next = title === 'Blinding' ? screen.getByRole('heading', { name: 'Masking' }).closest('li')
        : screen.getByRole('heading', { name: 'Program objectives' })
      expect(next).toHaveFocus()
    }
  })

  it.each(['the button', 'the last field'])('says that an objective was added from %s and goes on in the first field', async (from) => {
    const sent = desk({ ...full, 'POST /director/objectives': goal('Cohorts') })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Curriculum coverage' }))
    const first = screen.getByLabelText('Learning objective')
    for (const title of ['Weigh a cohort', 'Judge a survey']) {
      await user.type(first, title)
      expect(screen.queryByText('Added.')).toBeNull()  // It would seem to speak of what is being typed.
      await user.type(screen.getByLabelText('Search terms'), 'cohort' + (from === 'the button' ? '' : '{Enter}'))
      if (from === 'the button') await user.click(screen.getByRole('button', { name: 'Add to program' }))
      expect(await screen.findByText('Added.')).toHaveAttribute('role', 'status')
      await waitFor(() => expect(first).toHaveFocus())
      expect(first).toHaveValue('')
    }
    await user.type(screen.getByLabelText('Search terms'), 'x')
    expect(screen.queryByText('Added.')).toBeNull()
    expect(sent.filter(({ call }) => call.startsWith('POST ')).map(({ body }) => body.title)).toEqual(['Weigh a cohort', 'Judge a survey'])
  })

  it.each(['Curriculum coverage', 'New material'])('gives every button on %s its own name', async (tab) => {
    const sent = desk(full)
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: tab }))
    const main = within(document.querySelector('main')!)
    await waitFor(() => expect(main.getAllByRole('listitem')).toHaveLength(2))
    for (const first of main.queryAllByRole('button', { name: /^Retire: / })) await user.click(first)
    const names = main.getAllByRole('button').map(button => {
      const name = button.getAttribute('aria-label') ?? button.textContent!
      expect(name).toContain(button.textContent)
      return name
    })
    expect(names.length).toBeGreaterThan(4)
    expect(names.filter((name, index) => names.indexOf(name) !== index)).toEqual([])
    expect(sent.every(({ call }) => call.startsWith('GET '))).toBe(true)
  })

  it('announces that a source is on hold and that a filter finds nothing', async () => {
    let status = 'active'
    desk({ ...full, 'GET /director/sources/one': () => page({ status }),
      'PATCH /director/sources/one': () => { status = 'held'; return {} } })
    const user = userEvent.setup()
    render(<App />)
    const line = await screen.findByText('Showing 1–1 of 1')
    await user.type(screen.getByLabelText('Filter by title'), 'x')
    expect(line).toHaveTextContent('No titles match this filter.')
    expect(line).toHaveAttribute('role', 'status')
    await user.clear(screen.getByLabelText('Filter by title'))
    await user.click(screen.getByRole('button', { name: 'Trial design' }))
    const shown = await screen.findByRole('status')
    expect(shown).toHaveTextContent('Active')
    await user.click(screen.getByRole('button', { name: 'Put on hold' }))
    await waitFor(() => expect(shown).toHaveTextContent('On hold'))
  })
})
