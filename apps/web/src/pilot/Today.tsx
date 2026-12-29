import { useEffect, useRef, useState, type RefObject } from 'react'
import { PaperLink } from '../components/PaperLink'
import { PhiWarning } from '../components/PhiWarning'
import { api, type ApiError } from '../lib/api'
import { dayLabel } from '../lib/format'
import { inChat } from '../lib/host'
import { pilot, type Access, type BundleStatus, type Goal, type GoalChange } from '../lib/pilot'
import type { Flag } from '../lib/types'
import { useDraft } from '../lib/unsaved'
import { ConnectCard } from './ConnectAssistant'
import { requestTitle } from './BundleRequest'
import { ReviewTopics } from './ReviewTopics'
import { TwoSteps, useAction, useFocus, useKept, useLookAgain, useRows } from './shared'

const bundleTags: Record<BundleStatus, [string, string]> = {
  ready: ['active', 'Study bundle ready'], needs_check: ['none', 'Bundle waiting for its check'],
  held: ['held', 'Bundle held after its check'], outdated: ['held', 'Bundle needs rebuilding'],
  none: ['none', 'No study bundle yet']
}

export type FlagActions = {
  capture: (text?: string) => void
  review: (flag: Flag) => void
  /** A flag that was saved while this page stayed open. */
  saved?: string | null
}

/** The way through a long list. Each step goes on at `top`, its heading: the buttons are far below it, and one of them may be gone. */
export function Pages({ page, more, turn, top }: {
  page: number; more: boolean; turn: (page: number) => void; top: RefObject<HTMLElement | null>
}) {
  const go = (to: number) => { turn(to); top.current?.focus() }
  return <div className="actions">
    {page > 0 && <button className="button small" onClick={() => go(page - 1)}>Newer flags</button>}
    {more && <button className="button small" onClick={() => go(page + 1)}>Older flags</button>}
  </div>
}

export function OpenFlags({ capture, review, saved, title = 'Open questions' }: FlagActions & { title?: string }) {
  const [page, setPage] = useState(0)
  const top = useRef<HTMLHeadingElement>(null)
  const { value, pending, reload } = useKept(() => pilot.gaps(page), [page])
  useLookAgain(reload, 60_000)
  useEffect(() => { if (saved) reload() }, [saved])
  return <section className="card">
    <div className="pilot-heading">
      <h3 ref={top} tabIndex={-1}>{title}</h3>
      <button className="button ghost small" onClick={reload}>Refresh</button>
    </div>
    {pending}
    {value && <>
      {!value.items.length && page === 0 && <>
        <p>What did you need to look up today?</p>
        <p className="muted">Flag a question to request its study bundle. Only you decide when to clear it.</p>
        <button className="button" onClick={() => capture()}>Write a question</button>
      </>}
      <ul className="list">
        {value.items.map(({ flag, bundle }) => <li key={flag.id}>
          {flag.topic && <h4>{flag.topic}</h4>}
          <button className="pilot-link" onClick={() => review(flag)}>{flag.text}</button>
          <div className="pilot-row">
            <span className={'pilot-tag ' + bundleTags[bundle][0]}>
              {bundle === 'none' && flag.bundle_request ? requestTitle(flag.bundle_request) : bundleTags[bundle][1]}</span>
          </div>
        </li>)}
      </ul>
      <Pages page={page} more={value.more} turn={setPage} top={top} />
    </>}
  </section>
}

/** The one step each state of a goal offers, the state it leads to, and what to say then. */
const steps = {
  active: ['Complete goal', 'completed', 'Goal completed.'], paused: ['Resume goal', 'active', 'Goal resumed.'],
  completed: ['Reopen goal', 'active', 'Goal reopened.']
} as const

function GoalRow({ goal, changed, capture }: {
  goal: Goal; changed: (words: string, failure?: ApiError) => void; capture: FlagActions['capture']
}) {
  const { busy, run, alert } = useAction(error => changed('', error))
  const [edit, setEdit] = useDraft<GoalChange | undefined>(goal.id, undefined)
  const [step, next, done] = steps[goal.status]
  const field = useFocus<HTMLInputElement>(!!edit && !Object.keys(edit).length)  // Just opened, not found open again.
  async function change(fields: GoalChange, words: string) {
    await run(async () => {
      await pilot.editGoal(goal.id, fields)
      setEdit(undefined)
      changed(words)
    })
  }
  return <li tabIndex={-1}>
    {edit ? <form autoComplete="off" onSubmit={e => { e.preventDefault(); void change(edit, 'Saved.') }}>
      <PhiWarning />
      <label className="field"><span>Edit goal</span>
        <input ref={field} required maxLength={300} value={edit.title ?? goal.title} onChange={e => setEdit({ ...edit, title: e.target.value })} />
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
        <button className="button small ghost" type="button" onClick={e => {
          e.currentTarget.closest('li')!.focus()
          setEdit(undefined)
        }}>Cancel</button>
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
            onClick={() => void change({ status: next }, done)}>{step}</button>
          <button className="button small ghost" disabled={busy} aria-label={`Edit goal: ${goal.title}`}
            onClick={() => setEdit({})}>Edit</button>
          <TwoSteps first="Remove" second="Delete goal" name={goal.title} busy={busy}
            run={() => void run(async () => { await pilot.removeGoal(goal.id); changed('Removed.') })} />
        </>}
      </div>
    </>}
    {alert}
  </li>
}

function Plan({ capture }: { capture: FlagActions['capture'] }) {
  const { value, pending, reload } = useKept(pilot.plan)
  useLookAgain(reload, 60_000)
  const { press, changed, told } = useRows(value, reload)
  const [title, setTitle] = useDraft('goal', '')
  const action = useAction(reload)
  if (!value) return pending
  const own = value.items.filter(g => g.origin === 'resident')
  const rows = (goals: Goal[]) => <ul className="list">{goals.map(g =>
    <GoalRow key={g.id} goal={g} changed={changed} capture={capture} />)}</ul>
  const folded = (title: string, goals: Goal[]) => goals.length > 0 && <details className="pilot-details">
    <summary>{title}</summary>
    {rows(goals)}
  </details>
  return <section className="card" onClick={press}>
    <h3>{value.title}</h3>
    {pending}
    {rows(own.filter(g => g.status !== 'completed'))}
    {folded('Completed goals', own.filter(g => g.status === 'completed'))}
    {folded('Program objectives', value.items.filter(g => g.origin === 'program'))}
    {told}
    <form autoComplete="off" onSubmit={e => {
      e.preventDefault()
      void action.run(async () => {
        await pilot.addGoal(title)
        setTitle('')
        changed('Saved.')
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
  const { press, changed, told } = useRows(value, reload)
  const action = useAction(error => changed('', error))
  if (!value) return pending
  return <section className="card" onClick={press}>
    <div className="pilot-heading">
      <h3>Literature</h3>
      <button className="button small ghost" onClick={settings}>Choose topics</button>
    </div>
    {pending}
    {value.length === 0 && <p className="muted">Papers appear here when a topic check finds them.</p>}
    <ul className="list">{value.map(p => <li key={p.id} tabIndex={-1}>
      <PaperLink pmid={p.pmid} title={p.title} />
      <p className="small muted">{p.journal} · {p.published_on} · {p.topic_label}</p>
      {p.retracted || p.is_notice || p.corrected ? <p className="warn small">Check the publication notice on PubMed.</p>
        : p.state === 'unread' && <button className="button small" disabled={action.busy} aria-label={`Mark read: ${p.title}`}
          onClick={() => void action.run(async () => { await api.setUpdateState(p.id, 'acknowledged'); changed('Marked as read.') })}>Mark read</button>}
    </li>)}</ul>
    {told}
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
