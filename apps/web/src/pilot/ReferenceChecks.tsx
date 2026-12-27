import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { pilot, type ReferenceExample, type ReferenceResult } from '../lib/pilot'
import { MatchLabel, useAction } from './shared'

/** Paste straight from a spreadsheet. A blank expected source is too easy to mistake for a negative case. */
export function parseExamples(input: string): ReferenceExample[] | string {
  const lines = input.split(/\r?\n/).filter(line => line.trim())
  if (!lines.length || lines.length > 50) return 'Paste between 1 and 50 rows.'
  const examples: ReferenceExample[] = []
  for (const line of lines) {
    const parts = line.split('\t').map(value => value.trim())
    const [question, title, version, locator] = parts
    const row = examples.length + 1
    if (!question || parts.some(value => value.length > 200)) return `Check row ${row}. Use up to 200 characters per cell.`
    if (title === 'NONE' && parts.slice(2).every(value => !value)) {
      examples.push({ question, expected: null })
    } else if (parts.length === 4 && title && version && /^[1-9]\d*$/.test(version) && Number.isSafeInteger(Number(version)) && locator) {
      examples.push({ question, expected: { title, version: Number(version), locator } })
    } else {
      return `Check row ${row}. Paste four columns or put NONE in the second column for an empty result.`
    }
  }
  return examples
}

export function ReferenceChecks() {
  const [draft, setDraft] = useState('')
  const [problem, setProblem] = useState('')
  const [rows, setRows] = useState<(ReferenceExample & ReferenceResult)[]>([])
  const { run, busy, alert } = useAction()
  function check() {
    setRows([])
    const examples = parseExamples(draft)
    if (typeof examples === 'string') { setProblem(examples); return }
    setProblem('')
    void run(async () => {
      const { results } = await pilot.checkExamples(examples)
      setRows(examples.map((item, i) => ({ ...item, ...results[i]! })))
    })
  }
  return <details className="card pilot-details">
    <summary>Test reference questions</summary>
    <p>Check whether the first five passages include the source you expect. Use faculty examples only. These checks are never saved.</p>
    <p className="small muted">Paste up to 50 spreadsheet rows without a header. Use four columns in this order: question, full title, version number and location. A local practice title ends in “· Local practice”. To expect no results, put NONE in the title column and leave the last two empty.</p>
    <PhiWarning />
    <label className="field"><span>Reference questions</span>
      <textarea autoComplete="off" rows={4} value={draft} maxLength={41000} disabled={busy}
        onChange={event => { setDraft(event.target.value); setProblem(''); setRows([]) }} />
    </label>
    <button className="button" disabled={busy || !draft.trim()} onClick={check}>{busy ? 'Checking…' : 'Run reference check'}</button>
    {problem && <p role="alert" className="failure">{problem}</p>}
    {alert}
    {!!rows.length && <>
      <p role="status">{rows.filter(row => row.passed).length} of {rows.length} searches returned the expected result.</p>
      <p className="small muted">This checks where a passage appears. Faculty still need to judge whether it answers the question.</p>
      <ol className="list">{rows.map((row, i) => <li key={i}>
        <p>{i + 1}. {row.question}</p>
        <p className="small muted">{row.expected ? `${row.expected.title} · Version ${row.expected.version} · ${row.expected.locator}` : 'Expected no passages'}</p>
        <div className="pilot-row">
          <span className={row.passed ? 'small' : 'small warn'}>{row.rank ? `Found at position ${row.rank}` :
            row.expected ? 'Missing from the first five' : row.passed ? 'No results as expected' : 'Unexpected match'}</span>
          <span className="small muted">Closest passage</span><MatchLabel status={row.status} />
        </div>
        {row.truncated && <p className="small warn">Only the first 12 terms were searched.</p>}
      </li>)}</ol>
    </>}
  </details>
}
