/** Self-reported exam history and de-identified report lines are intentionally separate. */
import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { dayLabel } from '../lib/format'
import { inChat } from '../lib/host'
import { pilot } from '../lib/pilot'
import type { ReportArea } from '../lib/types'
import type { FlagActions } from './Today'
import { InBrowser, TwoSteps, useAction, useKept } from './shared'

export function Scores() {
  const { value, pending, reload } = useKept(pilot.scores)
  const [exam, setExam] = useState('')
  const [date, setDate] = useState('')
  const [score, setScore] = useState('')
  const action = useAction()
  return <section className="card">
    <h3>Board score history</h3>
    <p className="muted small">Scores are for your records only. They never create gaps or change your map.</p>
    {pending}
    {value && <ul className="list">{value.map(item => {
      const result = [item.score_value, item.score_label].filter(v => v !== null && v !== '').join(' ')
      const day = item.taken_on && dayLabel(item.taken_on)
      return <li key={item.id}>
        <strong>{item.exam_name}</strong> · {result}
        {day && <span className="muted small"> · {day}</span>}
        <div className="actions">
          <TwoSteps first="Remove" second="Delete result" name={[item.exam_name, result, day].filter(Boolean).join(', ')}
            busy={action.busy} run={() => void action.run(async () => { await pilot.removeScore(item.id); reload() })} />
        </div>
      </li>
    })}</ul>}
    <details className="pilot-details">
      <summary>Record an exam result</summary>
      <form autoComplete="off" onSubmit={e => {
        e.preventDefault()
        void action.run(async () => {
          const value = Number(score)
          const numeric = /^\d+(\.\d+)?$/.test(score.trim()) && value <= 1000
          await pilot.score({ exam_name: exam, score_value: numeric ? value : null,
            score_label: numeric ? '' : score, taken_on: date || null })
          setScore('')
          setExam('')
          setDate('')
          reload()
        })
      }}>
        <PhiWarning />
        <label className="field"><span>Exam</span>
          <input maxLength={200} required value={exam} onChange={e => setExam(e.target.value)} />
        </label>
        <label className="field"><span>Score or result</span>
          <input maxLength={100} required value={score} onChange={e => setScore(e.target.value)} />
        </label>
        <label className="field"><span>Exam date (optional)</span>
          <input type="date" value={date} onChange={e => setDate(e.target.value)} />
        </label>
        <button className="button" disabled={action.busy || !exam.trim() || !score.trim()}>Save result</button>
      </form>
    </details>
    {action.alert}
  </section>
}

export function ReportAreas({ areas, refresh, capture }: {
  areas: ReportArea[]; refresh: () => void; capture: FlagActions['capture']
}) {
  const [report, setReport] = useState('')
  const [topic, setTopic] = useState('')
  const [line, setLine] = useState('')
  const [standing, setStanding] = useState<ReportArea['standing'] | ''>('')
  const action = useAction()
  return <section className="card">
    <h3>Report areas</h3>
    <ul className="list">{areas.map(area => <li key={area.report_id}>
      <strong>{area.topic}</strong> · {area.standing} the mark
      <p className="muted small">{area.report} · “{area.quote}”</p>
      <div className="actions">
        <button className="button small" aria-label={`Flag a question about ${area.topic}, ${area.report}`}
          onClick={() => capture(area.topic)}>Flag a question</button>
        <TwoSteps first="Remove" second="Delete report line" name={`${area.topic}, ${area.report}`} busy={action.busy}
          run={() => void action.run(async () => { await pilot.removeArea(area.report_id); refresh() })} />
      </div>
    </li>)}</ul>
    {inChat() ? <InBrowser>Enter report areas in your browser.</InBrowser> :
      <details className="pilot-details">
        <summary>Add an area from a report</summary>
        <p className="muted small">Enter one line without names or identifiers. You choose the area and standing. This adds it to the map and leaves flagging up to you.</p>
        <form autoComplete="off" onSubmit={e => {
          e.preventDefault()
          if (!standing) return
          void action.run(async () => {
            await pilot.recordArea(report, topic, standing, line)
            setTopic('')
            setLine('')
            setStanding('')
            refresh()
          })
        }}>
          <PhiWarning />
          <label className="field"><span>Report label</span>
            <input required maxLength={200} value={report} onChange={e => setReport(e.target.value)} />
          </label>
          <label className="field"><span>Exact report line</span>
            <input required maxLength={200} value={line} onChange={e => setLine(e.target.value)} />
          </label>
          <label className="field"><span>Area as written</span>
            <input required maxLength={60} value={topic} onChange={e => setTopic(e.target.value)} />
          </label>
          <label className="field"><span>Reported standing</span>
            <select required value={standing} onChange={e => setStanding(e.target.value as typeof standing)}>
              <option value="">Choose standing</option><option value="below">Below the mark</option>
              <option value="at">At the mark</option><option value="above">Above the mark</option>
            </select>
          </label>
          <button className="button" disabled={action.busy || !standing || !topic.trim() || !line.trim() || !report.trim()}>
            Add report area
          </button>
        </form>
      </details>}
    {action.alert}
  </section>
}
