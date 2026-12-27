/** Connecting an assistant: the address, the steps, the ones already let in, and the way out. */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { resetHost } from '../src/lib/host'
import { EMPTY_MAP, FLAG, Refusal, comeBack, hostedServer, insideChat } from './hostedServer'

const address = 'https://study.example.org/mcp'
const claude = { id: 'fam_1', name: 'Claude', site: 'claude.ai', last_used: '2026-12-20T12:00:00Z' }
const chatgpt = { id: 'fam_2', name: 'ChatGPT', site: 'chatgpt.com', last_used: '2026-12-22T12:00:00Z' }
const settings = { '/api/learner-profile': { preferences: '', podcast_minutes: 5 } }

afterEach(() => {
  resetHost()
  vi.unstubAllGlobals()
})

async function openSettings(answers: Record<string, unknown>) {
  window.history.pushState({}, '', '/settings')
  const server = hostedServer({ ...settings, ...answers })
  render(<App />)
  await screen.findByRole('heading', { name: 'Your assistant' })
  return server
}

const card = () => within(screen.getByRole('heading', { name: 'Your assistant' }).closest('section')!)

it('gives the address, the steps and the makers’ help pages, and says who sees what is read', async () => {
  await openSettings({ '/api/assistants': { address, items: [] } })
  const user = userEvent.setup()
  const copy = vi.spyOn(navigator.clipboard, 'writeText')
  expect(await screen.findByText(address)).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Copy address' }))
  expect(copy).toHaveBeenCalledWith(address)
  expect(screen.getByText('Copied.')).toBeVisible()
  for (const [name, href] of [
    ['Customize, Connectors', 'https://claude.ai/customize/connectors'], ['Plugins', 'https://chatgpt.com/plugins'],
    ['Help for Claude', 'https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors-using-remote-mcp'],
    ['Help for ChatGPT', 'https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt']
  ]) {
    expect(screen.getByRole('link', { name })).toHaveAttribute('href', href)
  }
  expect(screen.getByText(/handle and passphrase/)).toBeVisible()
  expect(screen.getByText(/“Open my Vademecum study desk\.”/)).toBeVisible()
  expect(screen.getByText(/becomes part of your conversation with it, under the terms of that account/)).toBeVisible()
  expect(screen.getByText('No assistant is connected yet.')).toBeVisible()
})

it('says how to copy the address where the browser does not allow it', async () => {
  await openSettings({ '/api/assistants': { address, items: [] } })
  const user = userEvent.setup()
  vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('refused'))
  await user.click(await screen.findByRole('button', { name: 'Copy address' }))
  expect(await screen.findByText('Select the address and copy it.')).toBeVisible()
})

it('signs one assistant out in two steps and leaves the other', async () => {
  const server = await openSettings({ '/api/assistants': { address, items: [chatgpt, claude] }, 'DELETE /api/assistants/fam_1': 204 })
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: /^End: Claude/ }))
  await user.click(screen.getByRole('button', { name: /^Cancel: Claude/ }))
  expect(screen.queryByRole('button', { name: /^Sign this assistant out: Claude/ })).toBeNull()
  await user.click(screen.getByRole('button', { name: /^End: Claude/ }))
  expect(server.calls.some(call => call.startsWith('DELETE'))).toBe(false)
  server.answers['/api/assistants'] = { address, items: [chatgpt] }
  await user.click(screen.getByRole('button', { name: /^Sign this assistant out: Claude/ }))
  await waitFor(() => expect(screen.queryByRole('button', { name: /^End: Claude/ })).toBeNull())
  expect(screen.getByRole('button', { name: /^End: ChatGPT/ })).toBeVisible()
  expect(server.calls.filter(call => call.startsWith('DELETE'))).toEqual(['DELETE /api/assistants/fam_1'])
})

it('drops an assistant from the list when it is already gone', async () => {
  const server = await openSettings({
    '/api/assistants': { address, items: [claude] },
    'DELETE /api/assistants/fam_1': new Refusal(404, 'That assistant is not connected any more.', 'not_found')
  })
  const user = userEvent.setup()
  await user.click(await screen.findByRole('button', { name: /^End: Claude/ }))
  server.answers['/api/assistants'] = { address, items: [] }
  await user.click(screen.getByRole('button', { name: /^Sign this assistant out: Claude/ }))
  expect(await screen.findByText('No assistant is connected yet.')).toBeVisible()
  expect(card().getByRole('alert')).toHaveTextContent('That assistant is not connected any more.')
})

it('signs out of every browser through the gateway’s own form', async () => {
  await openSettings({ '/api/assistants': { address, items: [] } })
  const form = screen.getByRole('button', { name: 'Sign out of every browser' }).closest('form')
  expect(form).toHaveAttribute('method', 'post')
  expect(form).toHaveAttribute('action', '/logout/everywhere')
})

it('says that the address could not be loaded and tries again, with nothing on Today', async () => {
  const server = await openSettings({ '/api/assistants': 502 })
  const user = userEvent.setup()
  expect(await screen.findByText('The address for your assistant could not be loaded.')).toBeVisible()
  await user.click(screen.getByRole('link', { name: 'Today' }))
  expect(await screen.findByRole('heading', { name: 'My plan' })).toBeVisible()
  expect(screen.queryByText('Connect your assistant')).toBeNull()
  await user.click(screen.getByRole('link', { name: 'Settings' }))
  const again = await card().findByRole('button', { name: 'Try again' })
  server.answers['/api/assistants'] = { address, items: [] }
  await user.click(again)
  expect(await screen.findByText(address)).toBeVisible()
})

it('leads a new resident from Today to the steps until an assistant is connected', async () => {
  const server = hostedServer({ ...settings, '/api/assistants': { address, items: [] } })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: 'How to connect it' }))
  expect(await screen.findByText(address)).toBeVisible()
  await user.click(screen.getByRole('link', { name: 'Today' }))
  expect(await screen.findByRole('heading', { name: 'Connect your assistant' })).toBeVisible()
  server.answers['/api/assistants'] = { address, items: [claude] }
  await comeBack()
  expect(screen.queryByRole('heading', { name: 'Connect your assistant' })).toBeNull()
})

it('leads from a question without a bundle to the steps', async () => {
  hostedServer({ ...settings, '/api/assistants': { address, items: [] }, '/api/flags/kgf_one/bundle': { status: 'none' } })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: FLAG.text }))
  await user.click(await screen.findByRole('button', { name: 'How to connect an assistant' }))
  expect(await screen.findByText(address)).toBeVisible()
})

it('shows none of it inside a chat, only where the browser desk is', async () => {
  const server = hostedServer({ ...settings, ...EMPTY_MAP })
  const chat = insideChat(server)
  const user = userEvent.setup()
  render(<App />)
  await screen.findByRole('button', { name: FLAG.text })
  chat.opened({ app: 'vademecum', view: 'today', in_browser: 'https://study.example.org' })
  await user.click(await screen.findByRole('button', { name: FLAG.text }))
  const listen = await screen.findByText(/Open Vademecum in your browser to listen/)
  expect(await within(listen).findByRole('link', { name: 'https://study.example.org' })).toHaveAttribute('href', 'https://study.example.org')
  await user.click(screen.getByRole('link', { name: 'Improvement Map' }))
  const areas = await screen.findByText(/Enter report areas in your browser/)
  expect(areas).toHaveTextContent('https://study.example.org')
  await user.click(screen.getByRole('link', { name: 'Settings' }))
  expect(await screen.findByRole('heading', { name: 'How you learn' })).toBeVisible()
  expect(screen.queryByRole('heading', { name: 'Your assistant' })).toBeNull()
  expect(server.calls.some(call => call.includes('assistants'))).toBe(false)
})

it('offers no such link in a chat beside a question without a bundle', async () => {
  insideChat(hostedServer({ '/api/flags/kgf_one/bundle': { status: 'none' } }))
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: FLAG.text }))
  expect(await screen.findByRole('heading', { name: 'No study bundle yet' })).toBeVisible()
  expect(screen.queryByRole('button', { name: 'How to connect an assistant' })).toBeNull()
})
