import { Fragment, useEffect, useRef, useState } from 'react'
import { asApiError } from '../lib/api'
import { count, dayLabel } from '../lib/format'
import { pilot, plainTitle, type Access, type DocumentDetail, type Objective, type SameWords } from '../lib/pilot'
import { SIGN_IN, pathFor, useRoute } from '../lib/router'
import { unsaved } from '../lib/unsaved'
import { Curriculum } from './Curriculum'
import { Entries } from './Entries'
import { HeldSearch } from './HeldSearch'
import { HoldList } from './HoldList'
import { NewMaterial } from './NewMaterial'
import { RandomSample, ReadBy, ReadingForm } from './Readings'
import { TopicPreview } from './TopicPreview'
import { SignIn } from './SignIn'
import { SourceEditor } from './SourceEditor'
import { StudyReferences } from './StudyReferences'
import { Arrived, AskFirst, Masthead, PageHeading, Visibility, states, useAction, useFocus, useKept } from './shared'

const pageSize = 25
const emptyFilters = { title: '', area: '', state: '', page: 0 }
type Filters = typeof emptyFilters

/** After a removal its page is gone. This says what became of the text and where its words still are, and is where a keyboard goes on. */
function Removed({ left, open }: { left?: SameWords[]; open: (id: string) => void }) {
  return <p ref={useFocus<HTMLParagraphElement>()} tabIndex={-1} className="pilot-callout">
    The text was removed for good.
    {!left && ' This time the desk cannot name other sources with its sentences.'}
    {left && left.length > 0 && <> Some of its sentences are still in: {left.map((source, n) => <Fragment key={source.document_id}>
      {n > 0 && ', '}<button className="pilot-link" onClick={() => open(source.document_id)}>{plainTitle(source.title)}</button>
    </Fragment>)}.</>} Another source may have the same in other words. Search for its topic to find it.
  </p>
}

function Library({ open, openLeft, add, filters, setFilters, removed, setReader }: {
  open: (id: string, index?: number, topic?: string) => void; openLeft: (id: string) => void; add: () => void
  filters: Filters; setFilters: (next: Filters) => void; removed?: Gone; setReader: (name: string) => void
}) {
  const { value, pending, reload } = useKept(pilot.sources)
  const [refreshed, setRefreshed] = useState(0)
  const { title, area, state } = filters
  const change = (next: Partial<Filters>) => setFilters({ ...filters, page: 0, ...next })
  if (!value) return pending
  const areas = [...new Set(value.flatMap(doc => doc.study_area ? [doc.study_area] : []))].sort()
  const search = title.trim().toLowerCase()
  const held = value.filter(d => d.status === 'held').length
  const replaced = value.filter(d => d.status === 'superseded').length
  const docs = value.filter(doc => (!state || state === doc.status
    || (state === 'eligible' && doc.eligible_count > 0)) && (!area || area === doc.study_area)
    && doc.title.toLowerCase().includes(search))
  const page = Math.max(0, Math.min(filters.page, Math.ceil(docs.length / pageSize) - 1))
  const start = page * pageSize
  const stop = Math.min(start + pageSize, docs.length)
  return <section className="stack">
    <div className="pilot-heading">
      <PageHeading>Program library</PageHeading>
      <div className="actions">
        <button className="button ghost" onClick={() => { reload(); setRefreshed(refreshed + 1) }}>Refresh library</button>
        <button className="button primary" onClick={add}>Add source</button>
      </div>
    </div>
    {pending}
    {removed && <Removed left={removed.left} open={openLeft} />}
    <p className="pilot-lead">Only directors can open sources. A resident’s assistant searches active sources with its own words and receives up to 20 matching sections to build a study bundle for a flagged gap. You never see who asked.</p>
    {value.length > 0 && <RandomSample refreshed={refreshed} open={open} setReader={setReader} />}
    {value.length === 0 ? <div className="card">
      <h3>Your library is empty</h3>
      <p>Add a teaching note or import a document you have permission to share.</p>
    </div> : <div className="card">
      <div className="pilot-row small muted">
        <strong>{count(value.length, 'source', 'sources')}</strong>
        <span>{held.toLocaleString()} on hold</span>
        <span>{value.filter(d => d.status === 'active').length.toLocaleString()} active</span>
        {replaced > 0 && <span>{replaced.toLocaleString()} replaced</span>}
        <span>{value.filter(d => d.eligible_count > 0).length.toLocaleString()} with eligible text</span>
        {areas.length > 0 && <span>{count(areas.length, 'specialty', 'specialties')}</span>}
      </div>
      <TopicPreview open={open} />
      {held > 0 && <HeldSearch open={open} />}
      <HoldList held={reload} />
      <div className={'pilot-filters' + (areas.length ? ' with-areas' : '')}>
        <label className="field"><span>Filter by title</span>
          <input type="search" value={title} onChange={e => change({ title: e.target.value })}
            autoComplete="off" placeholder="No patient identifiers" />
        </label>
        {areas.length > 0 && <label className="field"><span>Specialty</span>
          <select value={area} onChange={e => change({ area: e.target.value })}>
            <option value="">All specialties</option>
            {areas.map(name => <option key={name}>{name}</option>)}
          </select>
        </label>}
        <label className="field"><span>Visibility</span>
          <select value={state} onChange={e => change({ state: e.target.value })}>
            <option value="">All versions</option>
            <option value="eligible">With eligible text</option>
            {Object.entries(states).map(([value, label]) => <option value={value} key={value}>{label}</option>)}
          </select>
        </label>
      </div>
      <div className="pilot-heading small">
        <span role="status">{docs.length ? `Showing ${start + 1}–${stop} of ${docs.length.toLocaleString()}`
          : 'No titles match this filter.'}</span>
        {docs.length > pageSize && <div className="actions">
          <button className="button small" disabled={!page} onClick={() => change({ page: page - 1 })}>Previous</button>
          <button className="button small" disabled={stop >= docs.length} onClick={() => change({ page: page + 1 })}>Next</button>
        </div>}
      </div>
      <ul className="list">
        {docs.slice(start, stop).map(doc => <li key={doc.id} className="pilot-heading">
          <div>
            <button className="pilot-link" onClick={() => open(doc.id)}>{plainTitle(doc.title)}</button>
            <p className="muted small">Version {doc.version} · {doc.passage_count} passage{doc.passage_count === 1 ? '' : 's'} · {doc.attribution}</p>
          </div>
          <Visibility doc={doc} />
        </li>)}
      </ul>
    </div>}
  </section>
}

const listed = (titles: string[]) => titles.map(plainTitle).join(', ')

/** A correction follows its source to every resident, also after a director has rewritten the source. */
function Corrections({ doc, open }: { doc: DocumentDetail; open: (id: string) => void }) {
  if (!doc.corrections?.items.length) return null
  return <div className="card">
    <h3>{doc.corrections.instead ? 'Sent instead of this text:' : 'Always sent with this text:'}</h3>
    <ul className="list">{doc.corrections.items.map(item => <li key={item.document_id}>
      <button className="pilot-link" onClick={() => open(item.document_id)}>{item.title}</button>
      <p>{item.body}</p>
      <p className="small muted">Added {dayLabel(item.decided_on)}{item.also.length > 0 && ` · Also sent with ${listed(item.also)}`}</p>
    </li>)}</ul>
    <p className="small muted">
      Residents are taught the correction over this text. If it is wrong or no longer needed, open it and put it on hold.
    </p>
  </div>
}

async function remove(doc: DocumentDetail): Promise<Gone> {
  try {
    return { left: (await pilot.removeSource(doc)).still_under }
  } catch (cause) {
    // Only the answer may have been lost, or a colleague was faster. Then nobody can make that list again.
    const gone = await pilot.source(doc.id).then(() => false, later => asApiError(later).status === 404)
    if (!gone) throw cause
    return {}
  }
}

/** For a text that the program may no longer keep, for example because its owner withdraws permission. */
function Removal({ doc, removed }: { doc: DocumentDetail; removed: (what: Gone) => void }) {
  return <AskFirst first="Remove for good" second="Remove this text for good" act={async () => removed(await remove(doc))}>
    This removes every version of the text, with its readings and with the notes and corrections beside it. A correction stays if
    another source has the words it corrects. It cannot be undone.{doc.version > 1 &&
      ' If one version is sound, copy its text first and add it again afterwards.'} Bundles built on it stay withdrawn, but
    residents keep what these quoted in their own records. A random sample that had the text no longer says anything about the
    library. Backup copies keep the text until they expire. A file it came from stays where you keep it.
  </AskFirst>
}

function SourceReview({ id, index: match, from, reader, setReader, open, replace, removed, back }: {
  id: string; index?: number; from?: Page; reader: string; setReader: (name: string) => void
  open: (id: string) => void; replace: (doc: DocumentDetail) => void; removed: (what: Gone) => void; back: () => void
}) {
  const { value: doc, pending, reload } = useKept(() => pilot.source(id), [id])
  const action = useAction()
  // What the last press was for. Once the source has that state, nobody should try again: the same button takes it back.
  const [wanted, want] = useState('')
  const [confirmed, confirm] = useState(false)
  useEffect(() => confirm(false), [doc?.status, doc?.revision])  // A colleague may have used it and put it on hold again.
  const target = useRef<HTMLElement>(null)
  useEffect(() => { target.current?.focus() }, [!doc, match])
  if (!doc) return pending
  const latest = doc.version === doc.latest_version
  const visible = doc.status === 'active'
  const inUse = doc.versions?.find(other => other.status === 'active')
  const goesAlong = doc.corrections?.items ?? []
  const others = [...new Set(goesAlong.flatMap(item => item.also))]
  const sentWith = doc.corrections?.sent_with ?? []
  const note = from?.name === 'material'
  return <div className="stack">
    <div className="pilot-heading">
      <PageHeading>{plainTitle(doc.title)}</PageHeading>
      <div role="status"><Visibility doc={doc} /></div>
    </div>
    {pending}
    <div className="card">
      <p>Version {doc.version} · {doc.source_kind} · {doc.study_area && 'Declared rights · '}{doc.license.replaceAll('_', ' ')}</p>
      <p className="muted">{doc.attribution}</p>
      {doc.versions?.map(other => <p key={other.document_id}>
        <button className="pilot-link" onClick={() => open(other.document_id)}>Version {other.version}</button> is {
          other.status === 'active' ? 'in use' : 'on hold'}.</p>)}
      <ReadBy reading={doc.reading} removed={() => { setReader(''); reload() }} />
      {doc.study_area && <>
        <p className="small">Historical citations remain here for source review. Check the teaching text and permission against the original. The library excludes slides and figures.</p>
        {latest && !visible && <label className="pilot-consent">
          <input type="checkbox" checked={confirmed} onChange={e => confirm(e.target.checked)} />
          I checked this article and its references. Our program has permission for teaching and assistant use.
        </label>}
      </>}
      {latest && doc.status === 'held' && <p className="warn">
        Check each passage and its attribution before activation. Active text can be sent to a resident’s assistant.
        {inUse && ` Activation replaces version ${inUse.version} and withdraws every bundle that used it, including ones residents have already read.`}
        {sentWith.length > 0 && ` From then on it is always sent with: ${listed(sentWith)}. Bundles built on the words it corrects are withdrawn, unless they already have the correction.`}
      </p>}
      {latest && doc.status === 'held' && goesAlong.length > 0 && <p className="warn">
        Activation does not end a correction. Still sent {doc.corrections?.instead ? 'instead of' : 'with'} this text: {
          goesAlong.map(item => item.title).join(', ')}. Put a correction on hold if the new text settles its point.
        {others.length > 0 && ` These texts then go out without it, too: ${listed(others)}.`}
      </p>}
      {visible && <p>
        A hold removes this version from matching and withdraws every bundle that used it, including ones residents have already read.
        {latest ? ' They do not come back if you activate it again.' : ' It is not the latest version, so you cannot activate it again.'}
        {sentWith.length > 0 && ` These texts then go out without this correction: ${listed(sentWith)}.`}</p>}
      <div className="actions">
        {(visible || latest && doc.status === 'held') &&
          <button className="button primary" disabled={action.busy || Boolean(doc.study_area && !visible && !confirmed)}
            onClick={() => void action.run(async () => {
              const status = visible ? 'held' : 'active'
              want(status)
              await pilot.change(doc, status, confirmed).catch(async cause => {
                // Only the answer may have been lost. A hold that a colleague set meanwhile is not taken over,
                // or the next press would undo it.
                if ((await pilot.source(id)).status !== status) throw cause
              })
              reload()
            })}>{visible ? 'Put on hold' : 'Activate source'}</button>}
        {latest && <button className="button" disabled={action.busy} onClick={() => replace(doc)}>New version</button>}
        <button className="button ghost" onClick={back}>
          Back to {note ? 'new material' : from?.name === 'review' ? 'the source' : 'library'}</button>
      </div>
      {doc.status !== wanted && action.alert}
      {latest && doc.status === 'held' && <Removal doc={doc} removed={removed} />}
    </div>
    <Corrections doc={doc} open={open} />
    {doc.chunks.map((chunk, index) => <article className="card pilot-passage" key={index}
      ref={index === match ? target : null} tabIndex={index === match ? -1 : undefined}>
      {index === match && <div className="pilot-heading">
        <span className="pilot-tag active">{note ? 'Disputed section' : 'Search match'}</span>
        <button className="button small ghost" onClick={back}>Return to {note ? 'new material' : 'sources'}</button>
      </div>}
      <h3>{chunk.locator}</h3>
      <blockquote>{chunk.body}</blockquote>
      {doc.study_area && <StudyReferences doc={doc} index={index} />}
      {visible && !doc.eligible?.includes(index) && <p className="muted small">
        Excluded from matching. Check the original text references for this section or the whole note.
      </p>}
    </article>)}
    <ReadingForm doc={doc} reader={reader} setReader={setReader} saved={reload} />
  </div>
}

type Gone = { left?: SameWords[] }  // The sources that still have some of its sentences, if they are known.
type Page = { name: 'library'; removed?: Gone } | { name: 'coverage' | 'material' | 'sign-in' } |
  { name: 'review'; id: string; index?: number; topic?: string; from?: Page } |  // Without `from` it was opened in the library.
  { name: 'edit'; doc?: DocumentDetail; goal?: Objective } | { name: 'entries'; docs: DocumentDetail[] }

/** The title of the tab for each page, and what the navigation calls the first three. */
const names = {
  library: 'Sources', coverage: 'Curriculum coverage', material: 'New material',
  review: 'Source', edit: 'Add a source', entries: 'Saved entries', 'sign-in': SIGN_IN.label
}

/** Until it is saved, what is written in the editor is kept nowhere else. Returns a question to ask before another page opens. */
function useLeave(writing: { current: boolean }) {
  const loses = () => writing.current && unsaved()
  const leave = () => !loses() || window.confirm('Leave this page? What you entered here is not saved. Choose Cancel to stay.')
  useEffect(() => {
    const close = (event: Event) => { if (loses()) event.preventDefault() }  // The browser asks in its own words.
    // To the sign-in page. Nothing is loaded then, so the browser does not ask. The skip link comes here, too, and opens no page.
    const back = (event: Event) => {
      if (window.location.pathname !== SIGN_IN.path || leave()) return
      event.stopImmediatePropagation()
      window.history.pushState({}, '', pathFor('today'))
    }
    window.addEventListener('beforeunload', close)
    window.addEventListener('popstate', back)
    return () => {
      window.removeEventListener('beforeunload', close)
      window.removeEventListener('popstate', back)
    }
  }, [])
  return leave
}

export function DirectorDesk({ access, reload }: { access: Access; reload: () => void }) {
  const writing = useRef(false)
  const leave = useLeave(writing)  // Before useRoute, which would show the other page first.
  const [route, navigate] = useRoute()
  const [kept, keep] = useState<{ page: Page; arrived: boolean }>({ page: { name: 'library' }, arrived: false })
  // The only page of this desk with an address of its own.
  const { page, arrived }: typeof kept = route === 'sign-in' ? { page: { name: route }, arrived: false } : kept
  const go = (next: typeof kept) => {
    keep(next)
    if (route === 'sign-in') navigate('today')
  }
  const show = (next: Page) => go({ page: next, arrived: true })
  writing.current = page.name === 'edit'
  const [filters, setFilters] = useState(emptyFilters)
  const [reader, setReader] = useState('')
  const library = () => show({ name: 'library' })
  const open = (id: string, index?: number, topic?: string) => show({ name: 'review', id, index, topic })
  const section = page.name === 'coverage' || page.name === 'material' || page.name === 'sign-in' ? page.name : 'library'
  const title = page.name === 'edit' && page.doc ? 'New version' : names[page.name]
  useEffect(() => {
    document.title = `${title} · Vademecum`
    return () => { document.title = 'Vademecum' }
  }, [title])
  return <Arrived.Provider value={arrived}>
    <header className="header">
      <Masthead access={access} signIn={() => leave() && navigate('sign-in')} />
      <nav className="nav" aria-label="Program">
        {(['library', 'coverage', 'material'] as const).map(name => <button key={name}
          aria-current={section === name ? 'page' : undefined} onClick={() => leave() && go({ page: { name }, arrived: false })}>
          {names[name]}{name === 'material' && access.waiting ? ` (${access.waiting.toLocaleString()})` : ''}
        </button>)}
      </nav>
    </header>
    <main id="main">
      {page.name === 'library' && <Library open={open} add={() => show({ name: 'edit' })}
        filters={filters} setFilters={setFilters} setReader={setReader}
        removed={page.removed} openLeft={id => show({ name: 'review', id, from: page })} />}
      {page.name === 'material' && <NewMaterial access={access} loaded={reload}
        open={(id, index) => show({ name: 'review', id, index, from: page })} />}
      {page.name === 'coverage' && <Curriculum add={goal => show({ name: 'edit', goal })} />}
      {page.name === 'review' && <SourceReview key={page.id} id={page.id} index={page.index} from={page.from}
        reader={reader} setReader={setReader} open={id => show({ name: 'review', id, from: page })}
        back={() => show(page.from ?? { name: 'library' })} replace={doc => show({ name: 'edit', doc })}
        removed={removed => show({ name: 'library', removed })} />}
      {page.name === 'edit' && <SourceEditor previous={page.doc} goal={page.goal}
        cancel={() => leave() && (page.doc ? open(page.doc.id) : show({ name: page.goal ? 'coverage' : 'library' }))}
        saved={doc => open(doc.id)} savedEntries={docs => show({ name: 'entries', docs })} open={id => leave() && open(id)} />}
      {page.name === 'entries' && <Entries saved={page.docs} back={library} />}
      {page.name === 'sign-in' && <SignIn />}
    </main>
  </Arrived.Provider>
}
