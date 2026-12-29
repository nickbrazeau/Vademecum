import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { bundlePrompt, detectHost, markInChat, resetHost, sendBundleRequest } from '../src/lib/host'
import { FLAG, hostedServer, insideChat } from './hostedServer'

const ticket = 'ask_' + 'a'.repeat(32)
const waiting = { ...FLAG, bundle_request: { ticket, started: false, pickup: true } }
const offer = 'POST /api/pilot/bundle-requests/offer'
const answers = {
  'POST /api/flags': waiting, [offer]: { ticket },
  '/api/flags/kgf_one': waiting, '/api/flags/kgf_one/bundle': { status: 'none' },
  '/api/learner-profile': { preferences: '', podcast_minutes: 5 }
}
const prompt = { role: 'user', content: [{ type: 'text', text: bundlePrompt(ticket) }] }

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  resetHost()
})

async function save(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: /Flag a gap/ }))
  await user.type(screen.getByLabelText('What were you unsure about?'), FLAG.text)
  await user.click(screen.getByRole('button', { name: /Save flag/ }))
  await screen.findByRole('heading', { name: 'Study bundle requested' })
}

it('hands one save to this chat, with no question or flag id in the message, and never sends on refresh', async () => {
  const server = hostedServer(answers)
  const messages = vi.fn(() => ({}))
  insideChat(server, messages)
  const user = userEvent.setup()
  render(<App />)
  await save(user)
  expect(messages).toHaveBeenCalledExactlyOnceWith(prompt)
  expect(JSON.stringify(prompt)).not.toContain(FLAG.id)
  expect(JSON.stringify(prompt)).not.toContain(FLAG.text)
  expect(server.calls.indexOf(offer)).toBeGreaterThan(server.calls.indexOf('POST /api/flags'))
  server.answers['/api/flags/kgf_one'] = { ...FLAG, bundle_request: { ticket, started: true } }
  await user.click(screen.getByRole('button', { name: 'Check for a study bundle' }))
  expect(await screen.findByRole('heading', { name: 'Study bundle started' })).toBeVisible()
  expect(messages).toHaveBeenCalledTimes(1)
  expect(fetch).not.toHaveBeenCalled()
})

it('does not dispatch or re-save a flag that was refused', async () => {
  const server = hostedServer({ ...answers, 'POST /api/flags': 502 })
  const messages = vi.fn(() => ({}))
  insideChat(server, messages)
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: /Flag a gap/ }))
  await user.type(screen.getByLabelText('What were you unsure about?'), FLAG.text)
  await user.click(screen.getByRole('button', { name: /Save flag/ }))
  await screen.findByRole('alert')
  expect(server.calls).not.toContain(offer)
  expect(messages).not.toHaveBeenCalled()
  expect(screen.getByLabelText('What were you unsure about?')).toHaveValue(FLAG.text)
})

it('keeps the saved gap and offers an explicit retry if the host declines the message', async () => {
  const server = hostedServer(answers)
  const messages = vi.fn().mockReturnValueOnce({ isError: true }).mockReturnValue({})
  insideChat(server, messages)
  const user = userEvent.setup()
  render(<App />)
  await save(user)
  expect(await screen.findByText(/chat did not confirm delivery/)).toBeVisible()
  await user.click(screen.getByRole('button', { name: 'Continue in this chat' }))
  expect(messages).toHaveBeenCalledTimes(2)
  expect(server.calls.filter(call => call === 'POST /api/flags')).toHaveLength(1)
})

it.each(['browser', 'unsupported chat'])('allows a single-question handoff from the %s without claiming a second delivery', async where => {
  const server = hostedServer(answers)
  if (where === 'unsupported chat') insideChat(server)
  const user = userEvent.setup()
  render(<App />)
  await save(user)
  await user.click(screen.getByRole('button', { name: 'Copy study request' }))
  expect(await navigator.clipboard.readText()).toBe(bundlePrompt(ticket))
  expect(server.calls).not.toContain(offer)
})

it('picks up browser flags only in an opted-in desk and stops when switched off', async () => {
  const server = hostedServer(answers)
  const messages = vi.fn(() => ({}))
  insideChat(server, messages)
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('link', { name: 'Settings' }))
  const toggle = await screen.findByRole('switch', { name: 'Build browser flags here' })
  expect(server.calls).not.toContain(offer)
  await user.click(toggle)
  await waitFor(() => expect(messages).toHaveBeenCalledExactlyOnceWith(prompt))
  expect(toggle).toHaveAttribute('aria-checked', 'true')
  await user.click(toggle)
  expect(toggle).toHaveAttribute('aria-checked', 'false')
})

it('uses the ChatGPT bridge, bounds a silent host and rejects untrusted text in a ticket', async () => {
  vi.useFakeTimers()
  const sendFollowUpMessage = vi.fn().mockResolvedValueOnce(undefined).mockReturnValue(new Promise(() => {}))
  vi.stubGlobal('openai', { callTool: vi.fn(), sendFollowUpMessage })
  markInChat()
  expect(await detectHost()).toBe('chatgpt')
  await sendBundleRequest(ticket)
  expect(sendFollowUpMessage).toHaveBeenCalledExactlyOnceWith({ prompt: bundlePrompt(ticket) })
  await expect(sendBundleRequest(ticket + ' extra')).rejects.toThrow()
  const timeout = expect(sendBundleRequest(ticket)).rejects.toThrow('did not answer')
  await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })
  await timeout
  expect(sendFollowUpMessage).toHaveBeenCalledTimes(2)
})
