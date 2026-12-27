import { useEffect } from 'react'
import { dayLabel } from '../lib/format'
import { pilot, plainTitle, type Access, type Proposal, type Proposals } from '../lib/pilot'
import { useLoad } from '../lib/useLoad'
import { LocalTag, PageHeading, Pending, refused, states, useAction, useNextRow } from './shared'

type Open = (id: string, index?: number) => void
const kinds = { addition: 'New statement', correction: 'Possible correction' }
const chosen = { accepted: 'accepted by the second assistant', staged: 'staged by a director' }

/** When a text came and the source it is about. The title opens that source at the section in question. */
function Origin({ words, beside, open }: { words: string; beside: Proposal['beside']; open: Open }) {
  return <>
    <span className="small muted">{words}{beside && ' · beside'}</span>
    {beside && <>
      <button className="pilot-link" onClick={() => open(beside.document_id, beside.chunk_index ?? undefined)}>{plainTitle(beside.title)}</button>
      <LocalTag title={beside.title} />
    </>}
  </>
}

/** Whether a note became what the director chose. If the second assistant was faster, its text may be in use instead. */
const decided = ({ waiting, added }: Proposals, id: string, choice: 'stage' | 'dismiss') => choice === 'stage'
  ? added.some(note => note.id === id && note.status === 'staged') : ![...waiting, ...added].some(note => note.id === id)

function Waiting({ item, open, reload }: { item: Proposals['waiting'][number]; open: Open; reload: () => void }) {
  const action = useAction()
  const decide = (choice: 'stage' | 'dismiss') => void action.run(async () => {
    await pilot.decideProposal(item.id, choice).catch(async cause => {
      // Only the answer may have been lost. Otherwise the note stays here with the reason.
      if (refused(cause) || !decided(await pilot.proposals(), item.id, choice)) throw cause
    })
    reload()
  })
  return <li tabIndex={-1}>
    <div className="pilot-row">
      <span className="pilot-tag">{kinds[item.kind]}</span>
      {item.unsure ? <span className="pilot-tag held">Left for you</span> : null}
      <Origin words={dayLabel(item.created_on)} beside={item.beside} open={open} />
    </div>
    <p>{item.body}</p>
    <div className="actions">
      <button className="button small" disabled={action.busy} aria-label={`Stage on hold: ${item.body}`}
        onClick={() => decide('stage')}>Stage on hold</button>
      <button className="button small ghost" disabled={action.busy} aria-label={`Dismiss: ${item.body}`}
        onClick={() => decide('dismiss')}>Dismiss</button>
    </div>
    {action.alert}
  </li>
}

/** Machine-written text offered to the library. No resident, question or time of day is shown. */
export function NewMaterial({ access, open, loaded }: { access: Access; open: Open; loaded: () => void }) {
  const { result, reload } = useLoad(pilot.proposals)
  const { heading, rows, dealt } = useNextRow(result)
  useEffect(() => { if (result.state === 'ready') loaded() }, [result, loaded])  // The number in the navigation follows this list.
  useEffect(() => {  // And this list follows the number, because a colleague or an assistant may have dealt with a note.
    if (result.state !== 'ready' || access.waiting === undefined || access.waiting === result.value.counts.waiting) return
    // Not while someone is about to press a button in it. The rows would move, and the press would decide about another note.
    if (!rows.current?.querySelector('button:hover, button:focus')) reload()
  }, [access])
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  const { waiting, added, counts } = result.value
  const latest = (list: unknown[], all: number) => all > list.length && ` The latest ${list.length} are listed.`
  return <section className="stack">
    <div className="pilot-heading">
      <PageHeading>New material</PageHeading>
      <button className="button ghost" onClick={reload}>Refresh</button>
    </div>
    <p className="pilot-lead">When a resident’s assistant finds a source out of date, its note comes here without the
      resident or their question. A second assistant reviews it. What it accepts becomes a correction that is always
      sent with that source, labelled as machine written and not reviewed by faculty.</p>
    <div className="card">
      <h3 ref={heading} tabIndex={-1}>Waiting for review · {counts.waiting}</h3>
      <p className="small muted">Ask your own assistant to review new material, or decide here. It is never asked about
        local practice, a source that is out of use or a text that faculty found sound. Those notes, and any it was
        unsure of, are left for you. A staged text is listed below. It stays on hold until you open and activate it.{latest(waiting, counts.waiting)}</p>
      {waiting.length === 0 && <p className="muted">Nothing is waiting.</p>}
      <ul className="list" ref={rows}>{waiting.map((item, row) => <Waiting key={item.id} item={item} open={open}
        reload={() => { dealt(row); reload() }} />)}</ul>
    </div>
    <div className="card">
      <h3>Added to the library · {counts.added}</h3>
      <p className="small muted">The second assistant accepted these or a director staged them. Check them during your
        source audit. Open one to read it, activate it or put it on hold.
        {latest(added, counts.added)}
        {counts.rejected > 0 && ` The second assistant rejected ${counts.rejected} other${counts.rejected === 1 ? '' : 's'}.`}</p>
      {added.length === 0 && <p className="muted">Nothing has been added.</p>}
      <ul className="list">{added.map(item => <li key={item.id} className="pilot-heading">
        <div>
          <button className="pilot-link" onClick={() => open(item.document_id)}>{item.title}</button>
          <p>{item.body}</p>
          <div className="pilot-row"><Origin beside={item.beside} open={open}
            words={`${kinds[item.kind]} · ${chosen[item.status]} · ${dayLabel(item.decided_on)}`} /></div>
        </div>
        <span className={'pilot-tag ' + item.source_status}>{states[item.source_status]}</span>
      </li>)}</ul>
    </div>
  </section>
}
