import { useState } from 'react'
import { PaperLink } from '../components/PaperLink'
import { PhiWarning } from '../components/PhiWarning'
import { api } from '../lib/api'
import { dayLabel } from '../lib/format'
import { inChat } from '../lib/host'
import { pilot, type Access, type BundleStatus, type Goal, type GoalChange } from '../lib/pilot'
import type { Flag } from '../lib/types'
import { ConnectCard } from './ConnectAssistant'
import { ReviewTopics } from './ReviewTopics'
import { TwoSteps, useAction, useKept, useLookAgain } from './shared'

const bundleTags: Record<BundleStatus, [string, string]> = {
  ready: ['active', 'Study bundle ready'], needs_check: ['none', 'Bundle waiting for its check'],
  held: ['held', 'Bundle held after its check'], outdated: ['held', 'Bundle needs rebuilding'],
  none: ['none', 'No study bundle yet']
}

export type FlagActions = {
  capture: (text?: string) => void
  review: (flag: Flag) => void
}

export function OpenFlags({ capture, review, title = 'Open questions' }: FlagActions & { title?: string }) {
  const [page, setPage] = useState(0)
  const { value, pending, reload } = useKept(() => pilot.gaps(page), [page])
  useLookAgain(reload, 60_000)
  return <section className="card">
    <div className="pilot-heading">
      <h3>{title}</h3>
      <button className="button ghost small" onClick={reload}>Refresh</button>
    </div>
    {pending}
    {value && <>
      {!value.items.length && page === 0 && <>
        <p>What did you need to look up today?</p>
        <p className="muted">Flag a question and ask your assistant to build its study bundle. Only you decide when to clear it.</p>
        <button className="button" onClick={() => capture()}>Write a question</button>
      </>}
      <ul className="list">
        {value.items.map(({ flag, bundle }) => <li key={flag.id}>
          {flag.topic && <h4>{flag.topic}</h4>}
          <button className="pilot-link" onClick={() => review(flag)}>{flag.text}</button>
          <div className="pilot-row">
            <span className={'pilot-tag ' + bundleTags[bundle][0]}>{bundleTags[bundle][1]}</span>
          </div>
        </li>)}
      </ul>
      <div className="actions">
        {page > 0 && <button className="button small" onClick={() => setPage(page - 1)}>Newer flags</button>}
        {value.more && <button className="button small" onClick={() => setPage(page + 1)}>Older flags</button>}
      </div>
    </>}
  </section>
}

/** The one step each state of a goal offers, and the state it leads to. */
const steps = {
  active: ['Complete goal', 'completed'], paused: ['Resume goal', 'active'], completed: ['Reopen goal', 'active']
} as const

function GoalRow({ goal, reload, capture }: { goal: Goal; reload: () => void; capture: FlagActions['capture'] }) {
  const { busy, run, alert } = useAction()
  const [edit, setEdit] = useState<GoalChange>()
  const [step, next] = steps[goal.status]
  async function change(fields: GoalChange) {
    await run(async () => {
      await pilot.editGoal(goal.id, fields)
      setEdit(undefined)
      reload()
    })
  }
  return <li>
    {edit ? <form autoComplete="off" onSubmit={e => { e.preventDefault(); void change(edit) }}>
      <PhiWarning />
      <label className="field"><span>Edit goal</span>
        <input required maxLength={300} value={edit.title ?? goal.title} onChange={e => setEdit({ ...edit, title: e.target.value })} />
      </label>
      <label className="field"><span>Note (optional)</span>
        <textarea rows={2} maxLength={2000} value={edit.description ?? goal.description}
          onChange={e => setEdit({ ...edit, description: e.target.value })} />
      </label>
      <label className="field"><span>Goal date (optional)</span>
        <input type="date" value={edit.due_on ?? goal.due_on ?? ''} onChange={e => setEdit({ ...edit, due_on: e.target.value })} />
      </label>
      <div className="actions">
        <button className="button small" disabled={busy || !(edit.title ?? goal.title).trim()}>Save goal</button>
        <button className="button small ghost" type="button" onClick={() => setEdit(undefined)}>Cancel</button>
      </div>
    </form> : <>
      <p>{goal.title}</p>
      {goal.description && <p className="muted small">{goal.description}</p>}
      {goal.due_on && <p className="muted small">By {dayLabel(goal.due_on)}</p>}
      {goal.status === 'paused' && <span className="pilot-tag">Paused</span>}
      <div className="actions">
        {goal.status !== 'completed' && <button className="button small" aria-label={`Flag a question about ${goal.title}`}
          onClick={() => capture(goal.title)}>Flag a question</button>}
        {goal.origin === 'resident' && <>
          <button className="button small ghost" disabled={busy} aria-label={`${step}: ${goal.title}`}
            onClick={() => void change({ status: next })}>{step}</button>
          <button className="button small ghost" disabled={busy} aria-label={`Edit goal: ${goal.title}`}
            onClick={() => setEdit({})}>Edit</button>
          <TwoSteps first="Remove" second="Delete goal" name={goal.title} busy={busy}
            run={() => void run(async () => { await pilot.removeGoal(goal.id); reload() })} />
        </>}
      </div>
    </>}
    {alert}
  </li>
}

function Plan({ capture }: { capture: FlagActions['capture'] }) {
  const { value, pending, reload } = useKept(pilot.plan)
  const [title, setTitle] = useState('')
  const action = useAction()
  if (!value) return pending
  const own = value.items.filter(g => g.origin === 'resident')
  const rows = (goals: Goal[]) => <ul className="list">{goals.map(g =>
    <GoalRow key={g.id} goal={g} reload={reload} capture={capture} />)}</ul>
  const folded = (title: string, goals: Goal[]) => goals.length > 0 && <details className="pilot-details">
    <summary>{title}</summary>
    {rows(goals)}
  </details>
  return <section className="card">
    <h3>{value.title}</h3>
    {pending}
    {rows(own.filter(g => g.status !== 'completed'))}
    {folded('Completed goals', own.filter(g => g.status === 'completed'))}
    {folded('Program objectives', value.items.filter(g => g.origin === 'program'))}
    <form autoComplete="off" onSubmit={e => {
      e.preventDefault()
      void action.run(async () => {
        await pilot.addGoal(title)
        setTitle('')
        reload()
      })
    }}>
      <label className="field"><span>Personal goal</span>
        <input required maxLength={300} value={title} onChange={e => setTitle(e.target.value)}
          placeholder="What do you want to learn?" />
      </label>
      <PhiWarning />
      <button className="button" disabled={!title.trim() || action.busy}>Add goal</button>
      {action.alert}
    </form>
  </section>
}

function Literature({ settings }: { settings: () => void }) {
  const { value, pending, reload } = useKept(pilot.papers)
  const action = useAction()
  if (!value) return pending
  return <section className="card">
    <div className="pilot-heading">
      <h3>Literature</h3>
      <button className="button small ghost" onClick={settings}>Choose topics</button>
    </div>
    {pending}
    {value.length === 0 && <p className="muted">Papers appear here when a topic check finds them.</p>}
    <ul className="list">{value.map(p => <li key={p.id}>
      <PaperLink pmid={p.pmid} title={p.title} />
      <p className="small muted">{p.journal} · {p.published_on} · {p.topic_label}</p>
      {p.retracted || p.is_notice || p.corrected ? <p className="warn small">Check the publication notice on PubMed.</p>
        : p.state === 'unread' && <button className="button small" disabled={action.busy} aria-label={`Mark read: ${p.title}`}
          onClick={() => void action.run(async () => { await api.setUpdateState(p.id, 'acknowledged'); reload() })}>Mark read</button>}
    </li>)}</ul>
    {action.alert}
  </section>
}

/** For someone who cleared a question and has no other reason to come back to it. Without a number, and silent without an answer. */
function Withdrawn({ archive }: { archive: () => void }) {
  const { value } = useKept(api.arxive)
  if (!value?.entries.some(entry => entry.changed)) return null
  return <p className="pilot-callout">Your program has withdrawn or changed a source of something you read and cleared.{' '}
    <button className="pilot-link" onClick={archive}>See it in ArXive</button></p>
}

export function Today({ access, settings, archive, ...flags }: FlagActions & { access: Access; settings: () => void; archive: () => void }) {
  return <div className="stack">
    <div className="pilot-heading">
      <h2>Today</h2>
      <span className="small muted">{new Date().toLocaleDateString(undefined,
        { weekday: 'long', month: 'long', day: 'numeric' })}</span>
    </div>
    {!inChat() && <ConnectCard settings={settings} />}
    <Withdrawn archive={archive} />
    <div className="pilot-columns pilot-today">
      <div className="stack">
        {access.review_topics && <ReviewTopics capture={flags.capture} />}
        <OpenFlags {...flags} />
      </div>
      <Plan capture={flags.capture} />
      {access.literature && <Literature settings={settings} />}
    </div>
  </div>
}
