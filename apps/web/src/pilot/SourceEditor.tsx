import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { asApiError } from '../lib/api'
import { pairs } from '../lib/paste'
import { isLocal, pilot, plainTitle, type Chunk, type DocumentDetail, type Draft, type Objective, type Publication } from '../lib/pilot'
import { PasteField } from './PasteField'
import { PageHeading, Visibility, useAction } from './shared'

const blank = () => ({ locator: '', body: '' })
const licenses = {
  institution_owned: 'Institution-owned',
  open_license: 'Open license',
  public_domain: 'Public domain'
}

/** The latest version of the source that already has the title of a draft. */
async function namesake({ title, source_kind }: Draft) {
  const name = plainTitle(title.trim()).toLowerCase()
  return (await pilot.sources()).find(doc => doc.version === doc.latest_version && plainTitle(doc.title).toLowerCase() === name
    && isLocal(doc.title) === (source_kind === 'local' || isLocal(title.trim())))
}

export function SourceEditor({ previous, goal, cancel, saved, savedEntries, open }: {
  previous?: DocumentDetail
  goal?: Objective
  cancel: () => void
  saved: (document: DocumentDetail) => void
  savedEntries: (documents: DocumentDetail[]) => void
  open: (id: string) => void
}) {
  const local = isLocal(previous?.title ?? '')
  const [draft, setDraft] = useState<Draft>(() => ({
    title: plainTitle(previous?.title ?? ''),
    source_kind: local ? 'local' : previous?.source_kind ?? 'note',
    license: previous?.license ?? 'institution_owned',
    attribution: previous?.attribution ?? '',
    rights_confirmed: false,
    replaces_id: previous?.id,
    chunks: previous?.chunks ?? [blank()]
  }))
  const [several, setSeveral] = useState(false)
  const [paste, setPaste] = useState('')
  const pasted = pairs(paste, 200)
  const { busy, run, alert } = useAction()
  const [position, setPosition] = useState(0)
  const [file, setFile] = useState<File | null>(null)
  const [there, setThere] = useState<Publication>()
  const current = draft.chunks[position]!
  const edit = (fields: Partial<Draft>) => setDraft(prev => ({ ...prev, again: undefined, ...fields }))
  function change(fields: Partial<Chunk>) {
    edit({ chunks: draft.chunks.map((c, i) => i === position ? { ...c, ...fields } : c) })
  }
  const incomplete = draft.chunks.findIndex(c => !c.locator.trim() || !c.body.trim() ||
    c.body.length > 12000 || c.locator.length > 200)
  const tooLong = draft.chunks.reduce((n, c) => n + c.body.length, 0) > 500000
  const titleLimit = draft.source_kind === 'local' ? 183 : 200  // The server adds the mark for a local text.
  const longTitle = draft.title.trim().length > titleLimit
  const complete = several ? !pasted.problem : draft.title.trim() && !longTitle && incomplete === -1 && !tooLong
  const ready = draft.rights_confirmed && draft.attribution.trim() && complete

  async function save() {
    setThere(undefined)
    if (several) return savedEntries(await pilot.stageEntries(draft, pasted.rows))
    try {
      saved(await pilot.stage(draft))
    } catch (cause) {
      const { code } = asApiError(cause)
      if (code === 'removed_source') edit({ again: true })
      if (code === 'title_taken' || code === 'version_changed') setThere(await namesake(draft).catch(() => undefined))
      throw cause
    }
  }

  return <form autoComplete="off" className="stack" onSubmit={event => {
    event.preventDefault()
    if (ready) void run(save)
  }}>
    <div className="pilot-heading">
      <PageHeading>{previous ? 'Prepare a new version' : 'Add a source'}</PageHeading>
      <button type="button" className="button ghost" disabled={busy} onClick={cancel}>Cancel</button>
    </div>
    {!previous && <div className="chips" role="group" aria-label="What to add">
      {([[false, 'One source'], [true, 'Several short entries']] as const).map(([value, label]) => <button key={label} type="button"
        className={'chip' + (several === value ? ' on' : '')} aria-pressed={several === value} disabled={busy}
        onClick={() => setSeveral(value)}>{label}</button>)}
    </div>}
    {goal && <div className="pilot-callout">For {goal.title} · Check for {goal.missing.join(', ') || goal.terms}</div>}
    {previous?.study_area && <p className="warn">
      Only unchanged passages keep their original citations. Edited passages without citations stay out of matching.
      Review the whole version before activation, including any passages previously excluded.
    </p>}
    <fieldset disabled={busy} className="pilot-columns">
      <section className="card">
        <h3>Source details</h3>
        {!several && <>
          <PhiWarning />
          <label className="field"><span>Title</span>
            <input required maxLength={titleLimit} readOnly={!!previous} value={draft.title}
              onChange={e => edit({ title: e.target.value })} />
          </label>
          {longTitle && <p className="warn small">Shorten the title to {titleLimit} characters.</p>}
        </>}
        <label className="field"><span>Source type</span>
          <select value={draft.source_kind} disabled={local}
            onChange={e => edit({ source_kind: e.target.value as Draft['source_kind'] })}>
            <option value="guideline">Guideline</option>
            <option value="review">Review</option><option value="note">Teaching note</option><option value="other">Other</option>
            {(local || !previous) && <option value="local">Local practice</option>}
          </select>
        </label>
        {draft.source_kind === 'local' && <p className="muted small">
          How your hospital does something, such as whom to call or which protocol applies. It comes before other texts on the same topic.
        </p>}
        <label className="field"><span>Rights</span>
          <select value={draft.license} onChange={e => edit({ license: e.target.value as Draft['license'], rights_confirmed: false })}>
            {Object.entries(licenses).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <label className="field"><span>Attribution and permission</span>
          <textarea required maxLength={500} rows={3} value={draft.attribution}
            placeholder="Owner, edition and license or permission" onChange={e => edit({ attribution: e.target.value })} />
        </label>
        <label className="pilot-consent">
          <input type="checkbox" required checked={draft.rights_confirmed}
            onChange={e => edit({ rights_confirmed: e.target.checked })} />
          I confirm permission for educational and assistant use. This text contains no patient material, slides or figures.
        </label>
      </section>

      {several ? <section className="card">
        <h3>Short entries</h3>
        <p className="muted small">Paste up to 200 spreadsheet rows without a header. Put the topic in the first column and the text in
          the second, up to 3,000 characters. Each row becomes an entry of its own, with the topic as its title.</p>
        <PasteField label="Topics and texts" value={paste} change={setPaste} pasted={pasted} />
      </section> : <section className="card">
        <h3>Teaching passages</h3>
        <p className="muted small">Paste text below or import up to 10 MB. Only the text and locations you save will be kept.
          Make one entry per topic, because a document with many topics is rarely found.</p>
        <details className="pilot-details">
          <summary>Import from a document</summary>
          <label className="field"><span>Text PDF, DOCX, TXT or Markdown</span>
            <input type="file" accept=".pdf,.docx,.txt,.md" onChange={e => setFile(e.target.files?.[0] ?? null)} />
          </label>
          {!draft.rights_confirmed && <p className="muted small">Confirm sharing rights before importing.</p>}
          <button type="button" className="button" disabled={!file || !draft.rights_confirmed || file.size > 10485760}
            onClick={() => file && void run(async () => {
              const result = await pilot.extract(file)
              edit({ chunks: result.chunks })
              setPosition(0)
            })}>Replace draft passages with file text</button>
          {file && file.size > 10485760 && <p className="warn">Choose a file up to 10 MB.</p>}
        </details>
        {draft.chunks.length > 1 && <label className="field"><span>Passage to edit</span>
          <select value={position} onChange={e => setPosition(Number(e.target.value))}>
            {draft.chunks.map((c, i) => <option key={i} value={i}>{i + 1} · {c.locator || 'Untitled'}</option>)}
          </select>
        </label>}
        <label className="field"><span>Location</span>
          <input required maxLength={200} value={current.locator} placeholder="Section 8 or page 14"
            onChange={e => change({ locator: e.target.value })} />
        </label>
        <label className="field"><span>Passage text</span>
          <textarea required maxLength={12000} rows={8} value={current.body} onChange={e => change({ body: e.target.value })} />
        </label>
        <div className="actions">
          <button type="button" className="button small" disabled={draft.chunks.length >= 256}
            onClick={() => { edit({ chunks: [...draft.chunks, blank()] }); setPosition(draft.chunks.length) }}>Add passage</button>
          {draft.chunks.length > 1 && <button type="button" className="button small ghost"
            onClick={() => { edit({ chunks: draft.chunks.filter((_, i) => i !== position) }); setPosition(Math.max(0, position - 1)) }}>
            Remove this passage
          </button>}
        </div>
        {tooLong && <p role="alert">Split the source into documents of up to 500,000 characters.</p>}
        {incomplete !== -1 && (position !== incomplete || current.body.length > 12000 || current.locator.length > 200) &&
          <button className="button small" type="button" onClick={() => setPosition(incomplete)}>
            Check location and length of passage {incomplete + 1}
          </button>}
      </section>}
    </fieldset>
    {alert}
    {there && <div className="pilot-heading">
      <button type="button" className="pilot-link" onClick={() => open(there.id)}>{plainTitle(there.title)}</button>
      <Visibility doc={there} />
    </div>}
    <div className="pilot-heading">
      <span className="muted small">{previous
        ? 'A new version stays on hold. Once you activate it, it replaces the one in use and withdraws every bundle that used that one.'
        : 'A new source stays on hold. Once you activate it, its sections can be sent to a resident’s assistant.'}</span>
      <button className="button primary" disabled={!ready || busy}>
        {busy ? 'Working…' : draft.again && !several ? 'Add it again' : 'Save for review'}</button>
    </div>
  </form>
}
