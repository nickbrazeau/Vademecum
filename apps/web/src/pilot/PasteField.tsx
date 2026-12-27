import { PhiWarning } from '../components/PhiWarning'
import type { Pasted } from '../lib/paste'

/** A field for spreadsheet rows. It lists them as they were understood, so that a row can be found by its number. */
export function PasteField({ label, value, change, pasted, disabled }: {
  label: string; value: string; change: (value: string) => void; pasted: Pasted; disabled?: boolean
}) {
  const { rows, problem } = pasted
  return <>
    <PhiWarning />
    <label className="field"><span>{label}</span>
      <textarea autoComplete="off" rows={8} value={value} disabled={disabled} onChange={e => change(e.target.value)} />
    </label>
    {value.trim() && problem && <p role="status" className="small warn">{problem}</p>}
    {rows.length > 0 && <details className="pilot-details">
      <summary>{rows.length === 1 ? '1 row' : `${rows.length.toLocaleString()} rows`}</summary>
      <ol className="small">{rows.map(([first], i) => <li key={i}>{first}</li>)}</ol>
    </details>}
  </>
}
