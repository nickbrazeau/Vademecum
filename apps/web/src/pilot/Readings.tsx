import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { dateLabel } from '../lib/format'
import { pilot, plainTitle, type DocumentDetail, type Reading, type Sample, type Verdict } from '../lib/pilot'
import { useLoad } from '../lib/useLoad'
import { LocalTag, Pending, useAction } from './shared'

const verdicts: Record<Verdict, string> = { sound: 'sound', small_fault: 'small fault', serious_fault: 'serious fault' }
const sources = (n: number) => `${n} source${n === 1 ? '' : 's'}`

/** Whether a person read exactly this version. A machine's review is no reading. */
export function ReadBy({ reading }: { reading?: Reading | null }) {
  if (!reading) return <p>Not read by faculty</p>
  return <p>Read by {reading.reader} on {dateLabel(reading.read_at)}: {verdicts[reading.verdict]}{reading.note && `. ${reading.note}`}</p>
}

/** The reader's name is kept by the desk while it is open, so that it is typed once for a whole sample. */
export function ReadingForm({ doc, reader, setReader, saved }: {
  doc: DocumentDetail; reader: string; setReader: (name: string) => void; saved: () => void
}) {
  const [verdict, setVerdict] = useState<Verdict | ''>('')
  const [note, setNote] = useState('')
  const [done, setDone] = useState(false)
  const { busy, run, alert } = useAction()
  const edit = (change: () => void) => { change(); setDone(false) }
  return <form className="card" autoComplete="off" onSubmit={event => {
    event.preventDefault()
    if (verdict) void run(async () => {
      await pilot.recordReading(doc.id, { reader, verdict, note })
      setVerdict('')
      setNote('')
      setDone(true)
      saved()
    })
  }}>
    <h3>After reading</h3>
    <p className="small muted">Say what you found in this version. Only directors of your program see the name.
      {doc.reading && ' To correct a reading, save another one. The latest counts, in random samples as well.'}</p>
    <PhiWarning />
    <label className="field"><span>Read by</span>
      <input required maxLength={100} value={reader} disabled={busy} onChange={e => edit(() => setReader(e.target.value))} />
    </label>
    <label className="field"><span>What you found</span>
      <select required value={verdict} disabled={busy} onChange={e => edit(() => setVerdict(e.target.value as Verdict))}>
        <option value="">Choose one</option>
        <option value="sound">Sound</option>
        <option value="small_fault">Small fault, can stay in use</option>
        <option value="serious_fault">Serious fault, must not be used</option>
      </select>
    </label>
    <label className="field"><span>Short note</span>
      <input maxLength={500} value={note} disabled={busy} onChange={e => edit(() => setNote(e.target.value))} />
    </label>
    {verdict === 'serious_fault' && doc.status === 'active' &&
      <p className="small warn">Saving this puts the source on hold and withdraws every bundle that used it.</p>}
    <button className="button" disabled={busy || !reader.trim() || !verdict}>{busy ? 'Saving…' : 'Save reading'}</button>
    {done && <p role="status" className="small muted">Saved.</p>}
    {alert}
  </form>
}

function Drawn({ sample, open }: { sample: Sample; open: (id: string) => void }) {
  const { unread } = sample
  const links = (texts: Sample['unread']) => <ul>{texts.map(text => <li key={text.document_id}>
    <button className="pilot-link" onClick={() => open(text.document_id)}>{plainTitle(text.title)}</button> <LocalTag title={text.title} />
  </li>)}</ul>
  return <li>
    <strong>{sources(sample.texts)} drawn on {dateLabel(sample.drawn_at)}</strong>
    <p className="small muted">
      {sample.texts < sample.asked && 'There were no more in use. '}
      Read so far: {sample.texts - unread.length} · Sound: {sample.sound} · Small fault: {sample.small_fault} · Serious fault: {sample.serious_fault}
    </p>
    {unread.length === 0 && <p>{sample.at_most === null ? 'Every text in use then was read, so these counts are exact.'
      : `At most about ${sample.at_most} in 100 texts in use then are likely to have a serious fault.`}</p>}
    {unread.length > 0 && <>
      <p>Still to read: {unread.length}</p>
      {links(unread.slice(0, 5))}
      {unread.length > 5 && <details className="pilot-details">
        <summary>Show {unread.length - 5} more</summary>
        {links(unread.slice(5))}
      </details>}
    </>}
  </li>
}

/** Sources drawn by chance for faculty to read. Every sample stays listed, whatever it showed. */
export function RandomSample({ open }: { open: (id: string) => void }) {
  const { result, reload } = useLoad(pilot.samples)
  const [texts, setTexts] = useState(50)
  const [drawn, setDrawn] = useState<Sample>()
  const { busy, run, alert } = useAction()
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  return <div className="card">
    <h3>Random sample</h3>
    <p className="small muted">Nobody can read the whole library. Read sources drawn by chance to learn how sound it is. Every sample stays on this list.</p>
    <div className="actions">
      <label className="pilot-row"><span className="small">Sources to draw</span>
        <select value={texts} disabled={busy} onChange={e => setTexts(Number(e.target.value))}>
          {[20, 50, 100].map(n => <option key={n}>{n}</option>)}
        </select>
      </label>
      <button className="button" disabled={busy} onClick={() => void run(async () => {
        setDrawn(undefined)
        setDrawn((await pilot.drawSample(texts))[0])
        reload()
      })}>{busy ? 'Drawing…' : 'Draw a sample'}</button>
    </div>
    {alert}
    {drawn && <p role="status" className="small muted">{sources(drawn.texts)} drawn.</p>}
    <ul className="list">{result.value.map(sample => <Drawn key={sample.drawn_at} sample={sample} open={open} />)}</ul>
  </div>
}
