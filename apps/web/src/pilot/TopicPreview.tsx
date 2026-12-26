import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { pilot, type StudyContext } from '../lib/pilot'
import { useAction } from './shared'

export function TopicPreview({ open }: { open: (id: string, index: number, topic: string) => void }) {
  const [topic, setTopic] = useState('')
  const [result, setResult] = useState<StudyContext>()
  const { busy, alert, run } = useAction()
  return <details className="pilot-details">
    <summary>Test a gap topic</summary>
    <p className="small muted">Try one phrase that an assistant might look for, such as a condition, a drug or a test.
      This shows the sections that come first for it. For a real gap an assistant names 5 to 20 such phrases and receives
      up to 20 sections. This page never reads resident questions.</p>
    <form autoComplete="off" onSubmit={e => {
      e.preventDefault()
      setResult(undefined)
      void run(async () => setResult(await pilot.previewTopic(topic.trim())))
    }}>
      <label className="field"><span>Program topic</span>
        <input type="search" required maxLength={200} disabled={busy} value={topic}
          onChange={e => { setTopic(e.target.value); setResult(undefined) }} />
      </label>
      <PhiWarning />
      <button className="button small" disabled={busy || !topic.trim()}>{busy ? 'Checking…' : 'Check topic'}</button>
    </form>
    {alert}
    {result && <>
      <p className="small" role="status">{result.sources.length
        ? 'These sections come first for this phrase. Open one to check it.'
        : 'No eligible section matched. Check the wording or add a source.'}</p>
      <ul className="list">{result.sources.map(s => <li key={s.document_id + '-' + s.chunk_index}>
        <button className="pilot-link" onClick={() => open(s.document_id, s.chunk_index, topic.trim())}>
          {s.title} · {s.locator} · Version {s.version}
        </button>
      </li>)}</ul>
    </>}
  </details>
}
