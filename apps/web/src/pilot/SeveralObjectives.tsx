import { useState } from 'react'
import { pairs } from '../lib/paste'
import { pilot, type ObjectiveAnswer } from '../lib/pilot'
import { PasteField } from './PasteField'
import { useAction } from './shared'

/** Many objectives in one step. Every row gets its own answer, and those that were not added are named. */
export function SeveralObjectives({ added }: { added: () => void }) {
  const [paste, setPaste] = useState('')
  const [answers, setAnswers] = useState<ObjectiveAnswer[]>([])
  const { busy, run, alert } = useAction(added)
  const pasted = pairs(paste, 300)
  const count = (status: ObjectiveAnswer['status']) => answers.filter(answer => answer.status === status).length
  const rest = answers.filter(answer => answer.status !== 'added')
  return <details className="card pilot-details">
    <summary>Add several objectives</summary>
    <p className="small muted">Paste up to 300 spreadsheet rows without a header. Put the learning objective in the first column and up to
      12 key words for the search in the second. Each resident sees every objective in their plan.</p>
    <PasteField label="Objectives and search terms" value={paste} disabled={busy} pasted={pasted}
      change={value => { setPaste(value); setAnswers([]) }} />
    <button className="button" disabled={busy || !!pasted.problem || answers.length > 0} onClick={() => void run(async () => {
      setAnswers(await pilot.addObjectives(pasted.rows))
      added()
    })}>{busy ? 'Saving…' : 'Add these objectives'}</button>
    {alert}
    {answers.length > 0 && <p role="status">
      Added: {count('added')} · Already there: {count('already_there')} · Not added: {count('refused')}
    </p>}
    {rest.length > 0 && <ul className="list small">{rest.map(({ row, reason }) => <li key={row}>
      Row {row}. {pasted.rows[row - 1]![0]}
      <p className="muted">{reason ?? 'Already there. Its search terms stay as they are.'}</p>
    </li>)}</ul>}
  </details>
}
