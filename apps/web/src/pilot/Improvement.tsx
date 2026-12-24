import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { StrengthsView } from '../components/StrengthsView'
import { TopicGraph } from '../components/TopicGraph'
import { api } from '../lib/api'
import { momentLabel } from '../lib/format'
import { inChat } from '../lib/host'
import { pilot, type LearningEvent } from '../lib/pilot'
import type { Flag } from '../lib/types'
import { useLoad } from '../lib/useLoad'
import { ReportAreas, Scores } from './Records'
import type { FlagActions } from './Today'
import { Pending, useAction } from './shared'

function FlagRow({ flag, events, refresh, review }: {
  flag: Flag; events: LearningEvent[]; refresh: () => void; review: FlagActions['review']
}) {
  const [edit, setEdit] = useState(false)
  const [text, setText] = useState(flag.text)
  const [topic, setTopic] = useState(flag.topic || '')
  const [deleting, setDeleting] = useState(false)
  const action = useAction()
  return <li>
    {flag.topic && <h4>{flag.topic}</h4>}
    {flag.status === 'open' ? <button className="pilot-link" onClick={() => review(flag)}>{flag.text}</button>
      : <p>{flag.text}</p>}
    <div className="pilot-row">
      <span className="muted small">{flag.status === 'open' ? 'Open' : 'Cleared'} · {momentLabel(flag.updated_at)}</span>
      {flag.status === 'open' ? <button className="button ghost small" onClick={() => {
        setEdit(!edit); setText(flag.text); setTopic(flag.topic || ''); setDeleting(false)
      }}>{edit ? 'Cancel' : 'Edit flag'}</button> :
        <button className="button small" disabled={action.busy} onClick={() => void action.run(async () => {
          const reopened = await api.updateFlag(flag.id, { status: 'open' })
          review(reopened)
        })}>Reopen</button>}
    </div>
    {events.length > 0 && <details className="pilot-details">
      <summary>Learning history</summary>
      <ul className="list small">{events.map(e => <li key={e.id}>
        {e.event_type === 'review' ? 'Passage reviewed' : e.event_type + ' · ' + e.outcome.replaceAll('_', ' ')} · {momentLabel(e.created_at)}
      </li>)}</ul>
    </details>}
    {edit && <form autoComplete="off" onSubmit={e => {
      e.preventDefault()
      void action.run(async () => {
        await api.updateFlag(flag.id, { text, ...(topic.trim() ? { topic } : {}) })
        setEdit(false)
        refresh()
      })
    }}>
      <PhiWarning />
      <label className="field"><span>Question</span>
        <textarea maxLength={4000} required value={text} onChange={e => setText(e.target.value)} />
      </label>
      <label className="field"><span>Topic</span>
        <input maxLength={120} required={!!flag.topic} value={topic} onChange={e => setTopic(e.target.value)} />
      </label>
      <div className="actions">
        <button className="button small" disabled={action.busy || !text.trim() || (!!flag.topic && !topic.trim())}>Save changes</button>
        {!inChat() && <button type="button" className="button small ghost" onClick={() => setDeleting(!deleting)}>
          {deleting ? 'Keep flag' : 'Remove flag'}</button>}
      </div>
      {deleting && <button type="button" className="button" disabled={action.busy} onClick={() => void action.run(async () => {
        await api.deleteFlag(flag.id)
        refresh()
      })}>Delete flag and its learning history</button>}
    </form>}
    {action.alert}
  </li>
}

export function Improvement({ capture, review }: FlagActions) {
  const { result, reload } = useLoad(() => Promise.all([api.listFlags(), api.improvementMap(), api.strengths(), pilot.events()]))
  const [selected, setSelected] = useState<string | null>(null)
  const [view, setView] = useState('all')
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  const [flags, map, strengths, events] = result.value
  const visible = flags.filter(f => (view === 'all' || f.status === view) && (!selected || f.topic === selected))
  const hasTopics = map.topics.some(g => g.topic) || map.report_areas.length > 0
  return <div className="stack">
    <div className="pilot-heading"><h2>Improvement Map</h2></div>
    <div className="pilot-columns">
      <section className="card">
        <div className="pilot-heading"><h3>Everything you have flagged</h3>
          <select aria-label="Filter flags" value={view} onChange={e => setView(e.target.value)}>
            <option value="all">All flags</option><option value="open">Open</option><option value="addressed">Cleared</option>
          </select>
        </div>
        {selected && <button className="button small" onClick={() => setSelected(null)}>Show all topics · {selected} ×</button>}
        {!visible.length && <p className="muted">{flags.length ? 'No flags match this view.' : 'Your questions will appear here.'}</p>}
        <ul className="list">{visible.map(f => <FlagRow key={f.id} flag={f}
          events={events.filter(e => e.flag_id === f.id)} refresh={reload} review={review} />)}</ul>
      </section>
      <div className="stack">
        <section className="card">
          <h3>Improvement Finder</h3>
          <p className="muted small">Only your flags and report areas identify gaps. Board questions and flashcards reinforce them. Exam scores stay in your history.</p>
          {strengths.topic_count > 0 ? <StrengthsView strengths={strengths} compact /> :
            <p className="muted">Add a topic to a flag or enter a report area to see it here.</p>}
        </section>
        {hasTopics && <section className="card">
          <h3>Topics</h3>
          <TopicGraph topics={map.topics} covered={map.covered_topics} links={map.links} reports={map.report_areas}
            specialties={map.specialties} positions={map.positions} openOnly={false} selected={selected} onSelect={setSelected} />
          <p className="small muted">Select a topic to filter your flags.</p>
        </section>}
        <ReportAreas areas={map.report_areas} refresh={reload} capture={capture} />
        <Scores />
      </div>
    </div>
  </div>
}
