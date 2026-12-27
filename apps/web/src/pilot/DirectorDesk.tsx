import { useEffect, useRef, useState } from 'react'
import { pilot, plainTitle, type Access, type DocumentDetail, type Objective } from '../lib/pilot'
import { useRoute } from '../lib/router'
import { useLoad } from '../lib/useLoad'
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
import { Masthead, Pending, Visibility, states, useAction } from './shared'

const pageSize = 25
const emptyFilters = { title: '', area: '', state: '', page: 0 }
type Filters = typeof emptyFilters

function Library({ open, add, filters, setFilters }: {
  open: (id: string, index?: number, topic?: string) => void; add: () => void; filters: Filters; setFilters: (next: Filters) => void
}) {
  const { result, reload } = useLoad(pilot.sources)
  const { title, area, state } = filters
  const change = (next: Partial<Filters>) => setFilters({ ...filters, page: 0, ...next })
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  const areas = [...new Set(result.value.flatMap(doc => doc.study_area ? [doc.study_area] : []))].sort()
  const search = title.trim().toLowerCase()
  const held = result.value.filter(d => d.status === 'held').length
  const docs = result.value.filter(doc => (!state || state === doc.status
    || (state === 'eligible' && doc.eligible_count > 0)) && (!area || area === doc.study_area)
    && doc.title.toLowerCase().includes(search))
  const page = Math.max(0, Math.min(filters.page, Math.ceil(docs.length / pageSize) - 1))
  const start = page * pageSize
  const stop = Math.min(start + pageSize, docs.length)
  return <section className="stack">
    <div className="pilot-heading">
      <h2>Program library</h2>
      <div className="actions">
        <button className="button ghost" onClick={reload}>Refresh library</button>
        <button className="button primary" onClick={add}>Add source</button>
      </div>
    </div>
    <p className="pilot-lead">Only directors can open sources. A resident’s assistant searches active sources with its own words and receives up to 20 matching sections to build a study bundle for a flagged gap. You never see who asked.</p>
    {result.value.length > 0 && <RandomSample open={open} />}
    {result.value.length === 0 ? <div className="card">
      <h3>Your library is empty</h3>
      <p>Add a teaching note or import a document you have permission to share.</p>
    </div> : <div className="card">
      <div className="pilot-row small muted">
        <strong>{result.value.length.toLocaleString()} sources</strong>
        <span>{held.toLocaleString()} on hold</span>
        <span>{result.value.filter(d => d.status === 'active').length.toLocaleString()} active</span>
        <span>{result.value.filter(d => d.eligible_count > 0).length.toLocaleString()} with eligible text</span>
        {areas.length > 0 && <span>{areas.length} specialties</span>}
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
      {docs.length === 0 && <p className="muted">No titles match this filter.</p>}
      {docs.length > 0 && <div className="pilot-heading small">
        <span role="status">Showing {start + 1}–{stop} of {docs.length.toLocaleString()}</span>
        {docs.length > pageSize && <div className="actions">
          <button className="button small" disabled={!page} onClick={() => change({ page: page - 1 })}>Previous</button>
          <button className="button small" disabled={stop >= docs.length} onClick={() => change({ page: page + 1 })}>Next</button>
        </div>}
      </div>}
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

function SourceReview({ id, index: match, note, reader, setReader, replace, back }: {
  id: string; index?: number; note?: boolean; reader: string; setReader: (name: string) => void
  replace: (doc: DocumentDetail) => void; back: () => void
}) {
  const { result, reload } = useLoad(() => pilot.source(id), [id])
  const action = useAction()
  const [confirmed, confirm] = useState(false)
  const target = useRef<HTMLElement>(null)
  useEffect(() => {
    if (result.state === 'ready' && target.current) target.current.focus()
  }, [result.state, match])
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  const doc = result.value
  const latest = doc.version === doc.latest_version
  const visible = doc.status === 'active'
  return <div className="stack">
    <div className="pilot-heading">
      <h2>{plainTitle(doc.title)}</h2>
      <Visibility doc={doc} />
    </div>
    <div className="card">
      <p>Version {doc.version} · {doc.source_kind} · {doc.study_area && 'Declared rights · '}{doc.license.replaceAll('_', ' ')}</p>
      <p className="muted">{doc.attribution}</p>
      <ReadBy reading={doc.reading} />
      {doc.study_area && <>
        <p className="small">Historical citations remain here for source review. Check the teaching text and permission against the original. The library excludes slides and figures.</p>
        {latest && !visible && <label className="pilot-consent">
          <input type="checkbox" checked={confirmed} onChange={e => confirm(e.target.checked)} />
          I checked this article and its references. Our program has permission for teaching and assistant use.
        </label>}
      </>}
      {latest && doc.status === 'held' && <p className="warn">
        Check each passage and its attribution before activation. Active text can be sent to a resident’s assistant.{doc.version > 1 && ' Activation replaces the earlier version.'}
      </p>}
      {visible && <p>A hold removes this version from matching and withdraws every bundle that used it, including ones residents have already read.</p>}
      <div className="actions">
        {(visible || latest && doc.status === 'held') &&
          <button className="button primary" disabled={action.busy || Boolean(doc.study_area && !visible && !confirmed)}
            onClick={() => void action.run(async () => {
              await pilot.change(doc, visible ? 'held' : 'active', confirmed)
              confirm(false)
              reload()
            })}>{visible ? 'Put on hold' : 'Activate source'}</button>}
        {latest && <button className="button" disabled={action.busy} onClick={() => replace(doc)}>New version</button>}
        <button className="button ghost" onClick={back}>Back to {note ? 'new material' : 'library'}</button>
      </div>
      {action.alert}
    </div>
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

type Page = { name: 'library' | 'coverage' | 'material' | 'sign-in' } |
  { name: 'review'; id: string; index?: number; topic?: string; note?: boolean } |  // `note` opened it from New material.
  { name: 'edit'; doc?: DocumentDetail; goal?: Objective } | { name: 'entries'; docs: DocumentDetail[] }

export function DirectorDesk({ access }: { access: Access }) {
  const [route, navigate] = useRoute()
  const [kept, keep] = useState<Page>({ name: 'library' })
  const page: Page = route === 'sign-in' ? { name: route } : kept  // The only page of this desk with an address of its own.
  const show = (next: Page) => {
    keep(next)
    if (route === 'sign-in') navigate('today')
  }
  const [filters, setFilters] = useState(emptyFilters)
  const [reader, setReader] = useState('')
  const library = () => show({ name: 'library' })
  const coverage = () => show({ name: 'coverage' })
  const material = () => show({ name: 'material' })
  const open = (id: string, index?: number, topic?: string) => show({ name: 'review', id, index, topic })
  return <>
    <header className="header">
      <Masthead access={access} signIn={() => navigate('sign-in')} />
      <nav className="nav" aria-label="Program">
        <button aria-current={['coverage', 'material', 'sign-in'].includes(page.name) ? undefined : 'page'} onClick={library}>Sources</button>
        <button aria-current={page.name === 'coverage' ? 'page' : undefined} onClick={coverage}>Curriculum coverage</button>
        <button aria-current={page.name === 'material' ? 'page' : undefined} onClick={material}>New material</button>
      </nav>
    </header>
    <main id="main">
      {page.name === 'library' && <Library open={open} add={() => show({ name: 'edit' })}
        filters={filters} setFilters={setFilters} />}
      {page.name === 'material' && <NewMaterial open={(id, index) => show({ name: 'review', id, index, note: true })} />}
      {page.name === 'coverage' && <Curriculum add={goal => show({ name: 'edit', goal })} />}
      {page.name === 'review' && <SourceReview id={page.id} index={page.index} note={page.note}
        reader={reader} setReader={setReader} back={page.note ? material : library} replace={doc => show({ name: 'edit', doc })} />}
      {page.name === 'edit' && <SourceEditor previous={page.doc} goal={page.goal}
        cancel={() => page.doc ? open(page.doc.id) : page.goal ? coverage() : library()}
        saved={doc => open(doc.id)} savedEntries={docs => show({ name: 'entries', docs })} />}
      {page.name === 'entries' && <Entries saved={page.docs} back={library} />}
      {page.name === 'sign-in' && <SignIn />}
    </main>
  </>
}
