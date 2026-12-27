import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { count } from '../lib/format'
import { pilot, type HeldList } from '../lib/pilot'
import { useAction, useFocus } from './shared'

/** Take many sources out of use by title. The list is counted first and held only on a second press. */
export function HoldList({ held }: { held: () => void }) {
  const [list, setList] = useState('')
  const [result, setResult] = useState<HeldList & { done: boolean }>()
  const { busy, run, alert } = useAction(held)
  const told = useFocus<HTMLParagraphElement>(!!result?.done)  // By then the button that confirmed it is gone.
  // A file name from a Mac spells an accent as a second character. That alone must not make a title too long.
  const lines = list.split(/\r?\n/).map(line => line.trim().normalize())
  const titles = lines.filter(Boolean)
  const long = lines.findIndex(line => line.length > 200)
  const send = (confirmed: boolean) => void run(async () => {
    setResult({ ...await pilot.holdTitles(titles, confirmed), done: confirmed })
    if (confirmed) held()
  })
  return <details className="pilot-details">
    <summary>Hold a list</summary>
    <p className="small muted">Take many sources out of use at once. Paste one full title per line. A local practice title
      ends in “· Local practice”. Nothing changes until you confirm.</p>
    <PhiWarning />
    <label className="field"><span>Titles to hold</span>
      <textarea autoComplete="off" rows={6} value={list} disabled={busy}
        onChange={e => { setList(e.target.value); setResult(undefined) }} />
    </label>
    {long !== -1 && <p className="small warn">Line {long + 1} is longer than a title can be. Put each title on its own line.</p>}
    {titles.length > 5000 && <p className="small warn">Check up to 5,000 titles at a time.</p>}
    <button className="button small" disabled={busy || !titles.length || titles.length > 5000 || long !== -1}
      onClick={() => send(false)}>{busy ? 'Checking…' : 'Check the list'}</button>
    {alert}
    {result && <>
      <p role="status" ref={told} tabIndex={-1}>{result.done ? `${count(result.held, 'source', 'sources')} put on hold.`
        : `${count(result.held, 'active source', 'active sources')} would go on hold.`}
        {result.already_held > 0 && ` ${count(result.already_held, 'title was', 'titles were')} already on hold.`}
        {result.not_found.length > 0 && ` ${count(result.not_found.length, 'title is', 'titles are')} not in the library.`}</p>
      {!result.done && result.held > 0 && <div className="pilot-callout">
        <p>No resident’s assistant will receive these sources, and every bundle that used them is withdrawn. To use one again, open it and activate it. The bundles do not come back.</p>
        <button className="button primary" disabled={busy} onClick={() => send(true)}>Put {count(result.held, 'source', 'sources')} on hold</button>
      </div>}
      {result.not_found.length > 0 && <>
        <p>Not in the library:</p>
        <ul className="small">{result.not_found.map(title => <li key={title}>{title}</li>)}</ul>
      </>}
    </>}
  </details>
}
