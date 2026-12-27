import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { pilot, type Objective } from '../lib/pilot'
import { ReferenceChecks } from './ReferenceChecks'
import { SeveralObjectives } from './SeveralObjectives'
import { useLoad } from '../lib/useLoad'
import { MatchLabel, Pending, Results, useAction } from './shared'

function Inspect({ terms }: { terms: string }) {
  const { result, reload } = useLoad(() => pilot.check(terms), [terms])
  return result.state === 'ready' ? <Results result={result.value} /> : <Pending result={result} reload={reload} />
}

function ObjectiveRow({ goal, addSource, refresh }: {
  goal: Objective; addSource: () => void; refresh: () => void
}) {
  const [open, setOpen] = useState(false)
  const [retiring, setRetiring] = useState(false)
  const action = useAction()
  return <li>
    <div className="pilot-heading">
      <h3>{goal.title}</h3>
      <MatchLabel status={goal.status} />
    </div>
    <p className="small muted">Search terms · {goal.terms}</p>
    {goal.missing.length > 0 && <p className="small warn">
      {goal.status === 'none' ? 'Unmatched' : 'Missing from the closest passage'} · {goal.missing.join(' · ')}
    </p>}
    <div className="actions">
      <button className="button small" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? 'Hide passages' : 'Inspect matches'}
      </button>
      {(goal.missing.length > 0 || open) && <button className="button small" onClick={addSource}>Add missing material</button>}
      <button className="button ghost small" onClick={() => setRetiring(!retiring)}>{retiring ? 'Cancel' : 'Retire'}</button>
    </div>
    {retiring && <div className="pilot-callout">
      <p>Remove this objective from all current program plans? Personal goals and flags will stay in place.</p>
      <button className="button" disabled={action.busy} onClick={() => void action.run(async () => {
        await pilot.retire(goal.id)
        refresh()
      })}>Retire objective</button>
      {action.alert}
    </div>}
    {open && <Inspect terms={goal.terms} />}
  </li>
}

export function Curriculum({ add }: { add: (objective: Objective) => void }) {
  const { result, reload } = useLoad(pilot.objectives)
  const [title, setTitle] = useState('')
  const [terms, setTerms] = useState('')
  const [query, setQuery] = useState('')
  const [needsWork, setNeedsWork] = useState(false)
  const { run, busy, alert } = useAction()

  return <div className="stack">
    <div className="pilot-heading">
      <h2>Curriculum coverage</h2>
      <button className="button small" onClick={reload}>Check again</button>
    </div>
    <p className="pilot-lead">Compare program objectives with eligible text using faculty terms. Matches are for source review. A resident’s assistant can receive eligible sections of active sources to build a study bundle.</p>
    <div className="pilot-columns">
      <section className="card">
        <h3>Program objectives</h3>
        {result.state !== 'ready' ? <Pending result={result} reload={reload} /> : result.value.length === 0 ?
          <p className="muted">Add an objective to see where teaching material is missing.</p> : <>
          <label className="pilot-consent">
            <input type="checkbox" checked={needsWork} onChange={e => setNeedsWork(e.target.checked)} />
            Show only partial or missing matches
          </label>
          {needsWork && result.value.every(g => g.status === 'all_terms') &&
            <p className="muted">Every objective has a passage matching all its terms.</p>}
          <ul className="list">{result.value.filter(g => !needsWork || g.status !== 'all_terms').map(goal =>
            <ObjectiveRow key={goal.id} goal={goal} addSource={() => add(goal)} refresh={reload} />)}</ul>
        </>}
      </section>
      <form className="card" autoComplete="off" onSubmit={e => {
        e.preventDefault()
        void run(async () => {
          await pilot.addObjective(title, terms)
          setTitle('')
          setTerms('')
          setQuery('')
          reload()
        })
      }}>
        <h3>Add an objective</h3>
        <p className="muted small">Each resident sees it in their plan. They decide whether to flag a gap.</p>
        <PhiWarning />
        <label className="field"><span>Learning objective</span>
          <input maxLength={300} required value={title} onChange={e => setTitle(e.target.value)} />
        </label>
        <label className="field"><span>Search terms</span>
          <input maxLength={200} required value={terms} onChange={e => { setTerms(e.target.value); setQuery('') }}
            placeholder="Up to 12 key words" />
        </label>
        <div className="actions">
          <button className="button" type="button" disabled={!terms.trim()} onClick={() => setQuery(terms.trim())}>Test search</button>
          <button className="button primary" disabled={busy || !title.trim() || !terms.trim()}>Add to program</button>
        </div>
        {alert}
        {query && <Inspect terms={query} />}
      </form>
    </div>
    <SeveralObjectives added={reload} />
    <ReferenceChecks />
  </div>
}
