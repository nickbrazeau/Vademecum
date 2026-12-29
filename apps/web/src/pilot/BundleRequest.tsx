import { createContext, useCallback, useEffect, useRef, useState } from 'react'
import { bundlePrompt, canFollowUp, inChat, sendBundleRequest } from '../lib/host'
import { pilot } from '../lib/pilot'
import type { Flag } from '../lib/types'

/** A save, never a read, asks the current chat to take the request. */
export const SavedGap = createContext<(flag: Flag) => void>(() => undefined)

const RETRY = 'Your gap is saved. The chat did not confirm delivery. Open the question in Tutor to continue.'

export function useBundleRequests() {
  const [listening, listen] = useState(false)
  const [notice, say] = useState('')
  const alive = useRef(true)
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => say(''), 10_000)
    return () => window.clearTimeout(timer)
  }, [notice])
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])

  const deliver = useCallback(async (ticket?: string, active: () => boolean = () => true) => {
    if (!canFollowUp()) return
    try {
      const offered = await pilot.offerBundle(ticket)
      if (!alive.current || !active() || !offered.ticket) return
      if (ticket && ticket !== offered.ticket) throw new Error('The study request changed.')
      await sendBundleRequest(offered.ticket)
      say('Study request sent to this chat. You can follow it in Tutor.')
    } catch {
      if (!alive.current || !active()) return
      if (!ticket) listen(false)
      say(ticket ? RETRY : 'Browser pickup paused. Open the saved question in Tutor to continue.')
    }
  }, [])

  // Only this desk, only after opting in here. No permission or ticket is stored on the device.
  useEffect(() => {
    if (!listening) return
    let active = true
    let timer: number | undefined
    const check = async () => {
      await deliver(undefined, () => active)
      if (active) timer = window.setTimeout(() => void check(), 20_000)
    }
    timer = window.setTimeout(() => void check(), 0)
    return () => { active = false; window.clearTimeout(timer) }
  }, [listening, deliver])

  const saved = useCallback((flag: Flag) => {
    const request = flag.bundle_request
    if (flag.status === 'open' && request && !request.started && inChat()) {
      say('')
      void deliver(request.ticket)
    }
  }, [deliver])

  const control = canFollowUp() && <section className="card">
    <h3>Study bundles in this chat</h3>
    <p>Pick up waiting requests and new gaps you save in your browser while this desk stays open.
      Your questions, learning preferences, earlier topics and library excerpts will enter this conversation.</p>
    <button className="button" role="switch" aria-checked={listening} onClick={() => listen(!listening)}>
      Build browser flags here</button>
    <p className="small muted">{listening ? 'On for this chat. Close the desk or switch this off to stop.' : 'Off'}</p>
  </section>
  return { saved, control, notice }
}

export function requestTitle(request: NonNullable<Flag['bundle_request']>) {
  return request.started ? 'Study bundle started' : 'Study bundle requested'
}

/** Sending a message is not evidence that the assistant used the tools. Only the API can say that. */
export function ContinueBundle({ request }: { request: NonNullable<Flag['bundle_request']> }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [manual, setManual] = useState(false)
  const { ticket } = request
  const chat = canFollowUp() && !manual
  async function send() {
    setBusy(true)
    try {
      if (chat) await sendBundleRequest(ticket)
      else await navigator.clipboard.writeText(bundlePrompt(ticket))
      setMessage(chat ? 'Request sent. Check this chat for any permission prompts.' : 'Copied. Paste it into your connected assistant.')
    } catch {
      setManual(true)
      setMessage(chat ? 'The chat did not confirm delivery. You can copy the request instead.' : 'Select and copy the request below.')
    } finally {
      setBusy(false)
    }
  }
  return <>
    {request.pickup && !inChat()
      ? <p>Open Vademecum in your assistant, or paste this request into your chat.</p>
      : <p>{chat ? 'If your assistant stopped, ask it to continue here.'
        : 'If your assistant stopped, paste this request into your connected chat.'}</p>}
    <button className="button small" onClick={() => void send()} disabled={busy}>
      {chat ? 'Continue in this chat' : 'Copy study request'}</button>
    {message && <p className="small" role="status">{message}</p>}
    {manual && !chat && <p className="pilot-address">{bundlePrompt(ticket)}</p>}
    {!inChat() && request.pickup && <details className="pilot-details">
      <summary>Start automatically from this browser</summary>
      <p>Open Vademecum in your assistant. In that desk’s Settings, turn on <strong>Build browser flags here</strong>.
        Keep it open while you save questions.</p>
    </details>}
  </>
}
