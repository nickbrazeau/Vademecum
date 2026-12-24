import { useState } from 'react'
import { PaperLink } from '../components/PaperLink'
import { PhiWarning } from '../components/PhiWarning'
import { api } from '../lib/api'
import { pilot, type BundleStatus, type Goal } from '../lib/pilot'
import type { Flag } from '../lib/types'
import { useLoad } from '../lib/useLoad'
import { ReviewTopics } from './ReviewTopics'
import { Pending, useAction } from './shared'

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
  const { result, reload } = useLoad(() => pilot.gaps(page), [page])
  return <section className="card">
    <div className="pilot-heading">
      <h3>{title}</h3>
      <button className="button ghost small" onClick={reload}>Refresh</button>
    </div>
    {result.state !== 'ready' ? <Pending result={result} reload={reload} /> : <>
      {!result.value.items.length && page === 0 && <>
        <p>What did you need to look up today?</p>
        <p className="muted">Flag a question and ask your assistant to build its study bundle from your program’s sources. Only you decide when to clear it.</p>
        <button className="button" onClick={() => capture()}>Write a question</button>
      </>}
      <ul className="list">
        {result.value.items.map(({ flag, bundle }) => <li key={flag.id}>
          {flag.topic && <h4>{flag.topic}</h4>}
          <button className="pilot-link" onClick={() => review(flag)}>{flag.text}</button>
          <div className="pilot-row">
            <span className={'pilot-tag ' + bundleTags[bundle][0]}>{bundleTags[bundle][1]}</span>
          </div>
        </li>)}
      </ul>
      <div className="actions">
        {page > 0 && <button className="button small" onClick={() => setPage(page - 1)}>Newer flags</button>}
        {result.value.more && <button className="button small" onClick={() => setPage(page + 1)}>Older flags</button>}
      </div>
    </>}
  </section>
}

function GoalRow({ goal, reload, capture }: { goal: Goal; reload: () => void; capture: FlagActions['capture'] }) {
  const { busy, run, alert } = useAction()
  const [edit, setEdit] = useState(false)
  const [title, setTitle] = useState(goal.title)
  const completed = goal.status === 'completed'
  async function change(fields: Partial<Pick<Goal, 'title' | 'status'>>) {
    await run(async () => {
      await pilot.editGoal(goal.id, fields)
      setEdit(false)
      reload()
    })
  }
  return <li>
    {edit ? <form autoComplete="off" onSubmit={e => { e.preventDefault(); void change({ title }) }}>
      <PhiWarning />
      <label className="field"><span>Edit goal</span>
        <input required maxLength={300} value={title} onChange={e => setTitle(e.target.value)} />
      </label>
      <div className="actions">
        <button className="button small" disabled={busy || !title.trim()}>Save goal</button>
        <button className="button small ghost" type="button" onClick={() => { setEdit(false); setTitle(goal.title) }}>Cancel</button>
      </div>
    </form> : <>
      <p>{goal.title}</p>
      {goal.origin === 'program' && <p className="muted small">Program objective · {goal.description}</p>}
      <div className="actions">
        {!completed && <button className="button small" onClick={() => capture(goal.title)}>Flag a question</button>}
        {goal.origin === 'resident' && <>
          <button className="button small ghost" disabled={busy}
            onClick={() => void change({ status: completed ? 'active' : 'completed' })}>
            {completed ? 'Reopen goal' : 'Complete goal'}
          </button>
          <button className="button small ghost" disabled={busy} onClick={() => setEdit(true)}>Edit</button>
        </>}
      </div>
    </>}
    {alert}
  </li>
}

function Plan({ capture }: { capture: FlagActions['capture'] }) {
  const { result, reload } = useLoad(pilot.plan)
  const [title, setTitle] = useState('')
  const action = useAction()
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  const items = result.value.items
  const rows = (done: boolean) => items.filter(g => (g.status === 'completed') === done).map(g =>
    <GoalRow key={g.id} goal={g} reload={reload} capture={capture} />)
  return <section className="card">
    <h3>{result.value.title}</h3>
    <ul className="list">{rows(false)}</ul>
    {items.some(g => g.status === 'completed') && <details className="pilot-details">
      <summary>Completed goals</summary>
      <ul className="list">{rows(true)}</ul>
    </details>}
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
  const { result, reload } = useLoad(pilot.papers)
  const action = useAction()
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  return <section className="card">
    <div className="pilot-heading">
      <h3>Literature</h3>
      <button className="button small ghost" onClick={settings}>Choose topics</button>
    </div>
    {result.value.length === 0 && <p className="muted">Papers appear here when a topic check finds them.</p>}
    <ul className="list">{result.value.map(p => <li key={p.id}>
      <PaperLink pmid={p.pmid} title={p.title} />
      <p className="small muted">{p.journal} · {p.published_on} · {p.topic_label}</p>
      {p.retracted || p.is_notice || p.corrected ? <p className="warn small">Check the publication notice on PubMed.</p>
        : p.state === 'unread' && <button className="button small" disabled={action.busy}
          onClick={() => void action.run(async () => { await api.setUpdateState(p.id, 'acknowledged'); reload() })}>Mark read</button>}
    </li>)}</ul>
    {action.alert}
  </section>
}

export function Today({ settings, ...flags }: FlagActions & { settings: () => void }) {
  return <div className="stack">
    <div className="pilot-heading">
      <h2>Today</h2>
      <span className="small muted">{new Date().toLocaleDateString(undefined,
        { weekday: 'long', month: 'long', day: 'numeric' })}</span>
    </div>
    <div className="pilot-columns pilot-today">
      <div className="stack">
        <ReviewTopics capture={flags.capture} />
        <OpenFlags {...flags} />
      </div>
      <Plan capture={flags.capture} />
      <Literature settings={settings} />
    </div>
  </div>
}
