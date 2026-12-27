/** Someone's own sign-in: the assistants they connected, their passphrase, and signing out everywhere. */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { resetHost } from '../src/lib/host'
import { FLAG, Refusal, comeBack, hostedServer, insideChat, watchMoves } from './hostedServer'

const address = 'https://study.example.org/mcp'
const claude = { id: 'fam_1', name: 'Claude', site: 'claude.ai', last_used: '2026-12-20T12:00:00Z' }
const chatgpt = { id: 'fam_2', name: 'ChatGPT', site: 'chatgpt.com', last_used: '2026-12-22T12:00:00Z' }
const settings = { '/api/learner-profile': { preferences: '', podcast_minutes: 5 } }
const fields = ['Current passphrase', 'New passphrase (at least 12 characters)', 'The new passphrase again']

afterEach(() => {
  resetHost()
  vi.unstubAllGlobals()
})

async function openPage(answers: Record<string, unknown> = {}, access: Record<string, unknown> = {}) {
  const server = hostedServer({ '/api/assistants': { address, items: [] }, '/api/director/sources': [], ...answers }, access)
  render(<App />)
  await screen.findByRole('heading', { name: 'Your sign-in' })
  return server
}

const card = (name: string) => within(screen.getByRole('heading', { name }).closest('section')!)

it('is reached beside Sign out and from Settings, and is no tab of its own', async () => {
  window.history.pushState({}, '', '/')
  hostedServer({ ...settings, '/api/assistants': { address, items: [claude, { ...claude, id: 'fam_3' }, chatgpt] } })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'Your sign-in' }))
  expect(await screen.findByRole('heading', { name: 'Your sign-in' })).toHaveFocus()
  expect(window.location.pathname).toBe('/sign-in')
  expect(document.title).toBe('Your sign-in · Vademecum')
  const pages = within(screen.getByRole('navigation')).getAllByRole('link')
  expect(pages.map(page => page.textContent)).toEqual(['Today', 'Tutor', 'Improvement Map', 'ArXive', 'Settings'])
  expect(pages.some(page => page.hasAttribute('aria-current'))).toBe(false)
  await user.click(screen.getByRole('link', { name: 'Settings' }))
  expect(await screen.findByText('Connected now: Claude, ChatGPT.')).toBeVisible()
  expect(screen.queryByRole('button', { name: /^Disconnect/ })).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Open your sign-in' }))
  expect(screen.getByRole('heading', { name: 'Your sign-in' })).toHaveFocus()
  expect(await screen.findByText(address)).toBeVisible()
  expect(screen.getAllByRole('button', { name: /^Disconnect: / })).toHaveLength(3)
})

it('is the same page for a director, who comes back to the page they were on', async () => {
  window.history.pushState({}, '', '/sign-in')
  await openPage({ '/api/director/proposals': { waiting: [], added: [], counts: { waiting: 0, added: 0, rejected: 0 } } }, { role: 'director' })
  const nav = within(screen.getByRole('navigation'))
  expect(nav.getAllByRole('button').some(button => button.hasAttribute('aria-current'))).toBe(false)
  for (const part of ['Assistants you connected', 'Change your passphrase', 'Sign out everywhere']) {
    expect(screen.getByRole('heading', { name: part })).toBeVisible()
  }
  expect(await screen.findByText('No assistant is connected.')).toBeVisible()
  expect(screen.getByText(address)).toBeVisible()
  expect(document.title).toBe('Your sign-in · Vademecum')
  const user = userEvent.setup()
  await user.click(nav.getByRole('button', { name: 'New material' }))
  expect(await screen.findByRole('heading', { name: 'New material' })).toBeVisible()
  expect(window.location.pathname).toBe('/')
  expect(document.title).toBe('New material · Vademecum')
  await user.click(screen.getByRole('button', { name: 'Your sign-in' }))
  expect(await screen.findByRole('heading', { name: 'Your sign-in' })).toBeVisible()
  window.history.back()
  expect(await screen.findByRole('heading', { name: 'New material' })).toBeVisible()
})

it('disconnects one assistant in two steps and leaves the other', async () => {
  window.history.pushState({}, '', '/sign-in')
  const server = await openPage({ '/api/assistants': { address, items: [chatgpt, claude] }, 'DELETE /api/assistants/fam_1': 204 })
  const user = userEvent.setup()
  const first = () => screen.findByRole('button', { name: /^Disconnect: Claude, last used Dec 20/ })
  await user.click(await first())
  expect(screen.getByText(/^A disconnected assistant can no longer read or change anything here\./)).toBeVisible()
  await user.click(screen.getByRole('button', { name: /^Cancel: Claude/ }))
  expect(screen.queryByRole('button', { name: /^Disconnect now: Claude/ })).toBeNull()
  await user.click(await first())
  expect(server.calls.some(call => call.startsWith('DELETE'))).toBe(false)
  server.answers['/api/assistants'] = { address, items: [chatgpt] }
  await user.click(screen.getByRole('button', { name: /^Disconnect now: Claude/ }))
  await waitFor(() => expect(screen.queryByText('Claude')).toBeNull())
  const said = screen.getByText('Claude was disconnected.')
  await waitFor(() => expect(said).toHaveFocus())
  expect(said.closest('[role=status]')).toBeVisible()
  expect(screen.getByRole('button', { name: /^Disconnect: ChatGPT/ })).toBeVisible()
  expect(server.calls.filter(call => call.startsWith('DELETE'))).toEqual(['DELETE /api/assistants/fam_1'])
})

it('tells two sign-ins of one assistant on the same day apart', async () => {
  window.history.pushState({}, '', '/sign-in')
  await openPage({ '/api/assistants': { address, items: [claude, { ...claude, id: 'fam_3', last_used: '2026-12-20T12:30:00Z' }] } })
  const rows = (await screen.findAllByRole('button', { name: /^Disconnect: Claude/ })).map(button => button.closest('li')!.textContent)
  expect(rows).toHaveLength(2)
  expect(rows[0]).not.toBe(rows[1])
})

it('drops an assistant from the list when it is already gone', async () => {
  window.history.pushState({}, '', '/sign-in')
  const server = await openPage({
    '/api/assistants': { address, items: [claude] },
    'DELETE /api/assistants/fam_1': new Refusal(404, 'That assistant is not connected any more.', 'not_found')
  })
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: /^Disconnect: Claude/ }))
  server.answers['/api/assistants'] = { address, items: [] }
  await user.click(screen.getByRole('button', { name: /^Disconnect now: Claude/ }))
  expect(await screen.findByText('No assistant is connected.')).toBeVisible()
  expect(card('Assistants you connected').getByRole('alert')).toHaveTextContent('That assistant is not connected any more.')
  await waitFor(() => expect(screen.getByText('Claude was disconnected.')).toHaveFocus())
})

it('looks at the list again on return, and takes nobody out of a field to say that an assistant is gone', async () => {
  window.history.pushState({}, '', '/sign-in')
  const server = await openPage({ '/api/assistants': { address, items: [claude] }, 'DELETE /api/assistants/fam_1': 502 })
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: /^Disconnect: Claude/ }))
  await user.click(screen.getByRole('button', { name: /^Disconnect now: Claude/ }))
  expect(await screen.findByRole('alert')).toHaveTextContent(/^Vademecum is not answering right now\./)
  expect(screen.queryByText('Claude was disconnected.')).toBeNull()
  const field = screen.getByLabelText(fields[0]!)
  await user.type(field, 'the old')
  server.answers['/api/assistants'] = { address, items: [] }
  await comeBack()
  expect(await screen.findByText('Claude was disconnected.')).toBeVisible()
  expect(field).toHaveFocus()
})

it('says what a new passphrase ends before it is sent, and empties the fields once it holds', async () => {
  window.history.pushState({}, '', '/sign-in')
  const server = await openPage({ '/api/assistants': { address, items: [claude] }, 'PUT /api/passphrase': 204 })
  const part = card('Change your passphrase')
  expect(part.getByText(/^A new passphrase signs you out of every other browser and disconnects every assistant\. This browser stays signed in\./)).toBeVisible()
  const [current, first, again] = fields.map(name => part.getByLabelText(name) as HTMLInputElement)
  expect([current, first, again].map(field => [field!.type, field!.autocomplete, field!.required, field!.minLength])).toEqual([
    ['password', 'current-password', true, -1], ['password', 'new-password', true, 12], ['password', 'new-password', true, 12]])
  const user = userEvent.setup()
  await user.type(current!, 'the old passphrase')
  await user.type(first!, 'the new passphrase')
  await user.type(again!, 'the new passphrase')
  server.answers['/api/assistants'] = { address, items: [] }
  await user.click(part.getByRole('button', { name: 'Change passphrase' }))
  expect(await part.findByText('Your passphrase is changed. Other browsers are signed out and no assistant is connected.')).toBeVisible()
  expect([current, first, again].map(field => field!.value)).toEqual(['', '', ''])
  expect(await screen.findByText('No assistant is connected.')).toBeVisible()
  const sent = vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === 'PUT')
  expect(sent.map(([url, init]) => [url, Object.fromEntries(init!.body as FormData)])).toEqual([['/api/passphrase',
    { passphrase: 'the old passphrase', new_passphrase: 'the new passphrase', new_passphrase_again: 'the new passphrase' }]])
  // The next change is refused, and nothing says any longer that one was made.
  server.answers['PUT /api/passphrase'] = new Refusal(422, 'Your current passphrase is not right.', 'not_changed')
  for (const field of [current, first, again]) await user.type(field!, 'a third passphrase')
  await user.click(part.getByRole('button', { name: 'Change passphrase' }))
  expect(await part.findByRole('alert')).toHaveTextContent('Your current passphrase is not right.')
  expect(part.getByRole('status')).toBeEmptyDOMElement()
})

it('gives the reason for a refused passphrase and keeps what was typed', async () => {
  const moves = watchMoves('/sign-in')
  const server = await openPage({ 'PUT /api/passphrase': new Refusal(422, 'Your current passphrase is not right.', 'not_changed') })
  const part = card('Change your passphrase')
  const user = userEvent.setup()
  for (const name of fields) await user.type(part.getByLabelText(name), 'a long passphrase')
  await user.click(part.getByRole('button', { name: 'Change passphrase' }))
  expect(await part.findByRole('alert')).toHaveTextContent('Your current passphrase is not right.')
  expect(part.getByLabelText(fields[1]!)).toHaveValue('a long passphrase')
  expect(part.getByRole('status')).toBeEmptyDOMElement()
  // It counts as typed, so an ended sign-in does not take the page away.
  server.down = 401
  await comeBack()
  expect(moves.assign).not.toHaveBeenCalled()
})

it('says that the new passphrase may already work when the reply got lost, also beside the refusal of a second try', async () => {
  window.history.pushState({}, '', '/sign-in')
  const server = await openPage({ 'PUT /api/passphrase': 502 })
  const part = card('Change your passphrase')
  const user = userEvent.setup()
  const lost = 'Your new passphrase may already work. If the current one is refused, sign in with the new one.'
  for (const name of fields) await user.type(part.getByLabelText(name), 'a long passphrase')
  expect(part.queryByText(lost)).toBeNull()
  await user.click(part.getByRole('button', { name: 'Change passphrase' }))
  expect(await part.findByText(lost)).toBeVisible()
  server.answers['PUT /api/passphrase'] = new Refusal(422, 'Your current passphrase is not right.', 'not_changed')
  await user.click(part.getByRole('button', { name: 'Change passphrase' }))
  await waitFor(() => expect(part.getByRole('alert')).toHaveTextContent('Your current passphrase is not right.'))
  expect(part.getByText(lost)).toBeVisible()
  server.answers['PUT /api/passphrase'] = 204
  await user.click(part.getByRole('button', { name: 'Change passphrase' }))
  await waitFor(() => expect(part.queryByText(lost)).toBeNull())
})

it('signs out of every browser and goes to the sign-in page, and stays where that failed', async () => {
  const moves = watchMoves('/sign-in')
  const server = await openPage({ 'DELETE /api/browsers': 502 })
  const part = card('Sign out everywhere')
  expect(part.getByText(/This ends your sign-in in every browser, this one too\. Assistants stay connected\.$/)).toBeVisible()
  const user = userEvent.setup()
  await user.click(part.getByRole('button', { name: 'Sign out of every browser' }))
  expect(await part.findByRole('alert')).toHaveTextContent(/^Vademecum is not answering right now\./)
  expect(moves.replace).not.toHaveBeenCalled()
  server.answers['DELETE /api/browsers'] = 204
  await user.click(part.getByRole('button', { name: 'Sign out of every browser' }))
  await waitFor(() => expect(moves.replace).toHaveBeenCalledWith('/login'))
})

it('is there for someone who is not let in, below the reason, and stays through a look without an answer', async () => {
  const moves = watchMoves()
  const server = hostedServer({
    '/api/pilot/access': new Refusal(403, 'Your access is paused.', 'access_paused'),
    '/api/assistants': { address, items: [claude] }, 'DELETE /api/assistants/fam_1': 204
  })
  const user = userEvent.setup()
  render(<App />)
  const open = await screen.findByRole('button', { name: 'Your sign-in' })
  expect(server.calls).toEqual(['/api/health', '/api/pilot/access'])
  await user.click(open)
  await user.click(await screen.findByRole('button', { name: /^Disconnect: Claude/ }))
  server.answers['/api/assistants'] = { address, items: [] }
  await user.click(screen.getByRole('button', { name: /^Disconnect now: Claude/ }))
  expect(await screen.findByText('No assistant is connected.')).toBeVisible()
  expect(screen.getByText('Your access is paused.')).toBeVisible()
  await user.type(screen.getByLabelText(fields[0]!), 'the old')
  server.down = 502
  await comeBack()
  expect(await screen.findByRole('button', { name: 'Try again' })).toBeVisible()
  expect(screen.getByLabelText(fields[0]!)).toHaveValue('the old')
  expect(moves.assign).not.toHaveBeenCalled()
})

it('is never opened in a chat, not even when the assistant asks for it', async () => {
  window.history.pushState({}, '', '/sign-in')
  const chat = insideChat(hostedServer())
  render(<App />)
  expect(await screen.findByRole('button', { name: FLAG.text })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'Your sign-in' })).toBeNull()
  chat.opened({ app: 'vademecum', view: 'sign-in' })
  expect(screen.getByRole('button', { name: FLAG.text })).toBeVisible()
  expect(screen.queryByRole('heading', { name: 'Your sign-in' })).toBeNull()
})
