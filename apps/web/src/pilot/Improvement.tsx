import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { StrengthsView } from '../components/StrengthsView'
import { TopicGraph } from '../components/TopicGraph'
import { api } from '../lib/api'
import { momentLabel } from '../lib/format'
import { inChat } from '../lib/host'
import { pilot, type LearningEvent } from '../lib/pilot'
import type { Flag } from '../lib/types'
import { ReportAreas, Scores } from './Records'
import type { FlagActions } from './Today'
import type { PastGap } from './Tutor'
import { useAction, useKept } from './shared'

type MapActions = FlagActions & { readAgain: (gap: PastGap) => void }

/** One line of the learning history. In a chat it does not say how a practice question went. */
function happened({ event_type: kind, outcome }: LearningEvent) {
  if (kind === 'review') return 'Study bundle read and gap cleared'
  return (kind === 'practice' ? 'Practice question answered' : 'Podcast') + (outcome ? ' · ' + outcome.replaceAll('_', ' ') : '')
}

function FlagRow({ flag, events, refresh, review, readAgain }: Pick<MapActions, 'review' | 'readAgain'> & {
  flag: Flag; events: LearningEvent[]; refresh: () => void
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
      {flag.status === 'open' ? <button className="button ghost small" aria-label={`${edit ? 'Cancel' : 'Edit flag'}: ${flag.text}`} onClick={() => {
        setEdit(!edit); setText(flag.text); setTopic(flag.topic || ''); setDeleting(false)
      }}>{edit ? 'Cancel' : 'Edit flag'}</button> : <>
        <button className="button ghost small" disabled={action.busy} aria-label={`Read again: ${flag.text}`}
          onClick={() => readAgain(flag)}>Read again</button>
        <button className="button small" disabled={action.busy} aria-label={`Reopen: ${flag.text}`} onClick={() => void action.run(async () => {
          const reopened = await api.updateFlag(flag.id, { status: 'open' })
          review(reopened)
        })}>Reopen</button>
      </>}
    </div>
    {events.length > 0 && <details className="pilot-details">
      <summary aria-label={`Learning history: ${flag.text}`}>Learning history</summary>
      <ul className="list small">{events.map(e => <li key={e.id}>
        {happened(e)} · {momentLabel(e.created_at)}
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
      <p className="muted small">Changing the question or an existing topic puts its study bundle away. Ask your assistant to build a new one.</p>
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

export function Improvement({ capture, review, readAgain }: MapActions) {
  const { value, pending, reload } = useKept(() => Promise.all([api.listFlags(), api.improvementMap(), api.strengths(), pilot.events()]))
  const [selected, setSelected] = useState<string | null>(null)
  const [view, setView] = useState('all')
  if (!value) return pending
  const [flags, map, strengths, events] = value
  const visible = flags.filter(f => (view === 'all' || f.status === view) && (!selected || f.topic === selected))
  const hasTopics = map.topics.some(g => g.topic) || map.report_areas.length > 0
  return <div className="stack">
    <div className="pilot-heading"><h2>Improvement Map</h2></div>
    {pending}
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
          events={events.filter(e => e.flag_id === f.id)} refresh={reload} review={review} readAgain={readAgain} />)}</ul>
      </section>
      <div className="stack">
        <section className="card">
          <h3>Improvement Finder</h3>
          <p className="muted small">Only your flags and report areas identify gaps. Reading a study bundle does not change them. Exam scores stay in your history.</p>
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
