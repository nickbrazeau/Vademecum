import { useEffect, useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { dateLabel } from '../lib/format'
import { pilot, plainTitle, type DocumentDetail, type Reading, type Sample, type Verdict } from '../lib/pilot'
import { AskFirst, LocalTag, useAction, useFocus, useKept, useNextRow } from './shared'

const verdicts: Record<Verdict, string> = { sound: 'sound', small_fault: 'small fault', serious_fault: 'serious fault' }
const sources = (n: number) => `${n} source${n === 1 ? '' : 's'}`

/** For a name that was typed wrong, or that someone does not want kept. */
function RemoveName({ name, removed }: { name: string; removed: () => void }) {
  return <AskFirst first="Remove this name" second="Remove it from every reading" name={name} act={async () => {
    await pilot.removeReader(name).catch(async cause => {
      // Only the answer may have been lost, or a colleague was faster.
      if ((await pilot.readers()).includes(name)) throw cause
    })
    removed()
  }}>
    This takes the name off every reading that has it. What was found, the notes and the dates stay as they are and count as before.
    It cannot be undone. Backup copies keep the name until they expire.
  </AskFirst>
}

/** Whether a person read exactly this version. A machine's review is no reading. */
export function ReadBy({ reading, removed }: { reading?: Reading | null; removed: () => void }) {
  const [asked, setAsked] = useState(false)
  const line = useFocus<HTMLParagraphElement>(asked && !reading?.reader)
  if (!reading) return <p>Not read by faculty</p>
  return <>
    <p ref={line} tabIndex={-1}>{reading.reader ? `Read by ${reading.reader}` : 'Name removed. Read by faculty'} on {
      dateLabel(reading.read_at)}: {verdicts[reading.verdict]}{reading.note && `. ${reading.note}`}</p>
    {reading.reader && <RemoveName name={reading.reader} removed={() => { setAsked(true); removed() }} />}
  </>
}

/** The reader's name is kept by the desk while it is open, so that it is typed once for a whole sample. */
export function ReadingForm({ doc, reader, setReader, saved }: {
  doc: DocumentDetail; reader: string; setReader: (name: string) => void; saved: () => void
}) {
  const [verdict, setVerdict] = useState<Verdict | ''>('')
  const [note, setNote] = useState('')
  const [done, setDone] = useState(false)
  const told = useFocus<HTMLParagraphElement>(done)  // The emptied form keeps its button out of use.
  // Only the answer may have been lost. Without the reading nothing else is taken over, or a press on Activate would undo
  // a hold that a colleague set meanwhile.
  const { busy, run, alert } = useAction(async () => {
    const { reading } = await pilot.source(doc.id).catch(() => doc)
    if (reading?.reader === reader.trim() && reading.read_at !== doc.reading?.read_at) saved()
  })
  const inUse = doc.versions?.find(other => other.status === 'active')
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
    {verdict === 'serious_fault' && inUse && <p className="small warn">Version {inUse.version} is in use and {inUse.same_words
      ? 'has the same words. Saving this puts it on hold and withdraws every bundle that used it.'
      : 'has other words, so it stays in use. Read it as well.'}</p>}
    <button className="button" disabled={busy || !reader.trim() || !verdict}>{busy ? 'Saving…' : 'Save reading'}</button>
    {done && <p role="status" ref={told} tabIndex={-1} className="small muted">Saved.</p>}
    {alert}
  </form>
}

function Drawn({ sample, open }: { sample: Sample; open: (id: string) => void }) {
  const { unread, removed = 0 } = sample
  const links = (texts: Sample['unread']) => <ul>{texts.map(text => <li key={text.document_id}>
    <button className="pilot-link" onClick={() => open(text.document_id)}>{plainTitle(text.title)}</button> <LocalTag title={text.title} />
  </li>)}</ul>
  return <li>
    <strong>{sources(sample.texts)} drawn on {dateLabel(sample.drawn_at)}</strong>
    <p className="small muted">
      {sample.texts < sample.asked && 'There were no more in use. '}
      Read so far: {sample.texts - removed - unread.length} · Sound: {sample.sound} · Small fault: {sample.small_fault} · Serious
      fault: {sample.serious_fault}{removed > 0 && ` · Removed since then: ${removed}`}
    </p>
    {removed > 0 && <p>Without what was removed, this sample says nothing about the library. Draw another one.</p>}
    {!removed && unread.length === 0 && <p>{sample.at_most === null ? 'Every text in use then was read, so these counts are exact.'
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

const samplesAndReaders = () => Promise.all([pilot.samples(), pilot.readers()])

/** Sources drawn by chance for faculty to read. Every sample stays listed, whatever it showed. */
export function RandomSample({ refreshed, open, setReader }: {
  refreshed: number; open: (id: string) => void; setReader: (name: string) => void
}) {
  const { value, pending, reload } = useKept(samplesAndReaders)
  useEffect(() => { if (refreshed) reload() }, [refreshed, reload])  // Together with the library. It counts the presses.
  const { heading, rows, dealt } = useNextRow(value)
  const [texts, setTexts] = useState(50)
  const [drawn, setDrawn] = useState<Sample>()
  const { busy, run, alert } = useAction(reload)
  if (!value) return pending  // Without a line about a later look. The library above has one.
  const [samples, readers] = value
  return <div className="card">
    <h3 ref={heading} tabIndex={-1}>Random sample</h3>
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
    <ul className="list">{samples.map(sample => <Drawn key={sample.drawn_at} sample={sample} open={open} />)}</ul>
    {readers.length > 0 && <details className="pilot-details">
      <summary>Names of readers</summary>
      <p className="small muted">Every name that is kept with a reading, also with one that was corrected since.</p>
      <ul className="list" ref={rows}>{readers.map((name, row) => <li key={name} tabIndex={-1}>
        {name}
        <RemoveName name={name} removed={() => { dealt(row); setReader(''); reload() }} />
      </li>)}</ul>
    </details>}
  </div>
}
