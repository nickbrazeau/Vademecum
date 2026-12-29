import { useContext, useEffect, useRef, useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { StrengthsView } from '../components/StrengthsView'
import { TopicGraph } from '../components/TopicGraph'
import { api, type ApiError } from '../lib/api'
import { momentLabel } from '../lib/format'
import { inChat } from '../lib/host'
import { pilot, type LearningEvent } from '../lib/pilot'
import type { Flag } from '../lib/types'
import { useDraft } from '../lib/unsaved'
import { SavedGap } from './BundleRequest'
import { ReportAreas, Scores } from './Records'
import { Pages, type FlagActions } from './Today'
import type { PastGap } from './Tutor'
import { useAction, useKept, useLookAgain, useRows } from './shared'

type MapActions = FlagActions & { readAgain: (gap: PastGap) => void }

/** Flags on one page of the list. The map itself comes after it on a phone and has to stay within reach. */
const SHOWN = 10

/** One line of the learning history. In a chat it does not say how a practice question went. */
function happened({ event_type: kind, outcome }: LearningEvent) {
  if (kind === 'review') return 'Study bundle read and gap cleared'
  return (kind === 'practice' ? 'Practice question answered' : 'Podcast') + (outcome ? ' · ' + outcome.replaceAll('_', ' ') : '')
}

function FlagRow({ flag, events, changed, review, readAgain }: Pick<MapActions, 'review' | 'readAgain'> & {
  flag: Flag; events: LearningEvent[]; changed: (words: string, failure?: ApiError) => void
}) {
  const [edit, setEdit] = useDraft<{ text?: string; topic?: string } | undefined>(flag.id, undefined)
  const { text = flag.text, topic = flag.topic || '' } = edit ?? {}
  const [deleting, setDeleting] = useState(false)
  const saved = useContext(SavedGap)
  const action = useAction(error => changed('', error))
  return <li tabIndex={-1}>
    {flag.topic && <h4>{flag.topic}</h4>}
    {flag.status === 'open' ? <button className="pilot-link" onClick={() => review(flag)}>{flag.text}</button>
      : <p>{flag.text}</p>}
    <div className="pilot-row">
      <span className="muted small">{flag.status === 'open' ? 'Open' : 'Cleared'} · {momentLabel(flag.updated_at)}</span>
      {flag.status === 'open' ? <button className="button ghost small" aria-label={`${edit ? 'Cancel' : 'Edit flag'}: ${flag.text}`} onClick={() => {
        setEdit(edit ? undefined : {}); setDeleting(false)
      }}>{edit ? 'Cancel' : 'Edit flag'}</button> : <>
        {events.some(e => e.event_type === 'review') && <button className="button ghost small" disabled={action.busy}
          aria-label={`Read again: ${flag.text}`} onClick={() => readAgain(flag)}>Read again</button>}
        <button className="button small" disabled={action.busy} aria-label={`Reopen: ${flag.text}`}
          onClick={() => void action.run(() => api.updateFlag(flag.id, { status: 'open' }), opened => {
            saved(opened)
            review(opened)
          })}>Reopen</button>
      </>}
    </div>
    {events.length > 0 && <details className="pilot-details">
      <summary aria-label={`Learning history: ${flag.text}`}>Learning history</summary>
      <ul className="list small">{events.map(e => <li key={e.id}>
        {happened(e)} · {momentLabel(e.created_at)}
      </li>)}</ul>
    </details>}
    {edit && flag.status === 'open' && <form autoComplete="off" onSubmit={e => {
      e.preventDefault()
      void action.run(async () => {
        // Only what was changed here. The rest may have been changed in a chat meanwhile.
        const changedFlag = await api.updateFlag(flag.id, { ...edit.text !== undefined && { text }, ...edit.topic?.trim() && { topic } })
        saved(changedFlag)
        setEdit(undefined)
        changed('Saved.')
      })
    }}>
      <PhiWarning />
      <label className="field"><span>Question</span>
        <textarea maxLength={4000} required value={text} onChange={e => setEdit({ ...edit, text: e.target.value })} />
      </label>
      <label className="field"><span>Topic</span>
        <input maxLength={120} required={!!flag.topic} value={topic} onChange={e => setEdit({ ...edit, topic: e.target.value })} />
      </label>
      <p className="muted small">Changing the question or an existing topic requests a new study bundle from your assistant.</p>
      <div className="actions">
        <button className="button small" disabled={action.busy || !text.trim() || (!!flag.topic && !topic.trim())}>Save changes</button>
        {!inChat() && <button type="button" className="button small ghost" onClick={() => setDeleting(!deleting)}>
          {deleting ? 'Keep flag' : 'Remove flag'}</button>}
      </div>
      {deleting && <button type="button" className="button" disabled={action.busy} onClick={() => void action.run(async () => {
        await api.deleteFlag(flag.id)
        changed('Removed.')
      })}>Delete flag and its learning history</button>}
    </form>}
    {action.alert}
  </li>
}

/** What came before, as long as the server says the same. A new map is drawn afresh, which undoes the resident's zoom and the
 * places they moved topics to. */
function useSame<T>(value: T) {
  const kept = useRef(value)
  if (JSON.stringify(value) !== JSON.stringify(kept.current)) kept.current = value
  return kept.current
}

export function Improvement({ capture, review, readAgain, saved }: MapActions) {
  const { value, pending, reload } = useKept(() => Promise.all([api.listFlags(), api.improvementMap(), api.strengths(), pilot.events()]))
  useLookAgain(reload, 60_000)
  useEffect(() => { if (saved) reload() }, [saved])
  const map = useSame(value?.[1])
  const [selected, setSelected] = useState<string | null>(null)
  const [view, setView] = useState('all')
  const [page, setPage] = useState(0)
  const top = useRef<HTMLHeadingElement>(null)
  const { press, changed, told } = useRows(value, reload)
  const title = <div className="pilot-heading"><h2>Improvement Map</h2></div>
  if (!value || !map) return <div className="stack">{title}{pending}</div>
  const [flags, , strengths, events] = value
  const visible = flags.filter(f => (view === 'all' || f.status === view) && (!selected || f.topic === selected))
  const last = Math.max(0, Math.ceil(visible.length / SHOWN) - 1)
  const at = Math.min(page, last)  // The page that was open goes with its only flag.
  const choose = (topic: string | null) => { setSelected(topic); setPage(0) }
  const toList = () => top.current?.focus()
  const hasTopics = map.topics.some(g => g.topic) || map.report_areas.length > 0
  return <div className="stack">
    {title}
    {pending}
    <div className="pilot-columns">
      <section className="card" onClick={press}>
        <div className="pilot-heading"><h3 ref={top} tabIndex={-1}>Everything you have flagged</h3>
          <select aria-label="Filter flags" value={view} onChange={e => { setView(e.target.value); setPage(0) }}>
            <option value="all">All flags</option><option value="open">Open</option><option value="addressed">Cleared</option>
          </select>
        </div>
        {selected && <button className="button small" onClick={() => { choose(null); toList() }}>Show all topics · {selected} ×</button>}
        {!visible.length && <p className="muted">{flags.length ? 'No flags match this view.' : 'Your questions will appear here.'}</p>}
        <ul className="list">{visible.slice(at * SHOWN, (at + 1) * SHOWN).map(f => <FlagRow key={f.id} flag={f}
          events={events.filter(e => e.flag_id === f.id)} changed={changed} review={review} readAgain={readAgain} />)}</ul>
        {told}
        <Pages page={at} more={at < last} turn={setPage} top={top} />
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
            specialties={map.specialties} positions={map.positions} openOnly={false} selected={selected}
            onSelect={topic => { choose(topic); if (topic) toList() }} />
          <p className="small muted">Select a topic to filter your flags.{map.report_areas.length > 0 &&
            ' An area below the mark on a report has an extra ring. One above it has a green outline.'}</p>
        </section>}
        <ReportAreas areas={map.report_areas} refresh={reload} capture={capture} />
        <Scores />
      </div>
    </div>
  </div>
}
