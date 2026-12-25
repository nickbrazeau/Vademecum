import { pilot, type Proposals } from '../lib/pilot'
import { useLoad } from '../lib/useLoad'
import { Pending, useAction } from './shared'

const kinds = { addition: 'New statement', correction: 'Possible correction' }

function Waiting({ item, reload }: { item: Proposals['waiting'][number]; reload: () => void }) {
  const action = useAction()
  const decide = (choice: 'stage' | 'dismiss') => void action.run(async () => {
    await pilot.decideProposal(item.id, choice)
    reload()
  })
  return <li>
    <div className="pilot-row">
      <span className="pilot-tag">{kinds[item.kind]}</span>
      {item.unsure ? <span className="pilot-tag held">Reviewer was unsure</span> : null}
      <span className="small muted">{item.created_on}{item.beside && ' · beside ' + item.beside}</span>
    </div>
    <p>{item.body}</p>
    <div className="actions">
      <button className="button small" disabled={action.busy} onClick={() => decide('stage')}>Stage on hold</button>
      <button className="button small ghost" disabled={action.busy} onClick={() => decide('dismiss')}>Dismiss</button>
    </div>
    {action.alert}
  </li>
}

/** Machine-written text offered to the library. No resident, question or time of day is shown. */
export function NewMaterial({ open }: { open: (id: string) => void }) {
  const { result, reload } = useLoad(pilot.proposals)
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  const { waiting, added, counts } = result.value
  const latest = (list: unknown[], all: number) => all > list.length && ` The latest ${list.length} are listed.`
  return <section className="stack">
    <div className="pilot-heading">
      <h2>New material</h2>
      <button className="button ghost" onClick={reload}>Refresh</button>
    </div>
    <p className="pilot-lead">When a resident’s assistant teaches something the sources do not say, or finds one out
      of date, the statement comes here without the resident or their question. A second assistant reviews it. What
      it accepts becomes an active source, labelled as machine written and not reviewed by faculty.</p>
    <div className="card">
      <h3>Waiting for review · {counts.waiting}</h3>
      <p className="small muted">Ask your own assistant to review new material, or decide here. Staging keeps the
        text on hold until you activate it from Sources.{latest(waiting, counts.waiting)}</p>
      {waiting.length === 0 && <p className="muted">Nothing is waiting.</p>}
      <ul className="list">{waiting.map(item => <Waiting key={item.id} item={item} reload={reload} />)}</ul>
    </div>
    <div className="card">
      <h3>Added by the second assistant · {counts.added}</h3>
      <p className="small muted">Check these during your source audit. Open one to read it or put it on hold.
        {latest(added, counts.added)}
        {counts.rejected > 0 && ` The second assistant rejected ${counts.rejected} other${counts.rejected === 1 ? '' : 's'}.`}</p>
      {added.length === 0 && <p className="muted">Nothing has been added.</p>}
      <ul className="list">{added.map(item => <li key={item.id} className="pilot-heading">
        <div>
          <button className="pilot-link" onClick={() => open(item.document_id)}>{item.title}</button>
          <p>{item.body}</p>
          <p className="small muted">{kinds[item.kind]} · {item.decided_on}{item.beside && ' · beside ' + item.beside}</p>
        </div>
        <span className={'pilot-tag ' + item.source_status}>{item.source_status === 'active' ? 'Active' : 'On hold'}</span>
      </li>)}</ul>
    </div>
  </section>
}
