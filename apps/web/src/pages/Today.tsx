/**
 * The cover sheet, and the first thing the owner sees.
 *
 * The encyclopedia and podcast actions first, then a page to review and
 * what is new in the literature. It counts
 * nothing down, asks for nothing back, and the same day gives the same page
 * however often you open it.
 */

import { useEffect, useState } from 'react'
import type { MouseEvent } from 'react'
import { EditablePage, reviewLine } from './Encyclopedia'
import { PaperLink } from '../components/PaperLink'
import { Unavailable } from '../components/Unavailable'
import { ApiError, api, asApiError } from '../lib/api'
import { dateLabel, momentLabel } from '../lib/format'
import type { CoverSheet, EncyclopediaEntry, Update, UpdateState } from '../lib/types'
import { useLoad } from '../lib/useLoad'
import type { RouteName } from '../lib/router'
import { Loading } from '../components/Loading'

function UpdateEntry({
  update,
  onSettled,
  onNext
}: {
  update: Update
  onSettled: (id: string) => void
  /** Next article: this one is set aside and another takes its place (feedback of 10 October). */
  onNext: (id: string) => void
}) {
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<ApiError | null>(null)
  const [rating, setRating] = useState(update.rating)
  const paper = update

  // Thumbs tune what comes next; pressing the same one again clears it.
  const rate = async (value: number) => {
    const next = rating === value ? 0 : value
    setFailure(null)
    try {
      await api.rateUpdate(update.id, next)
      setRating(next)
    } catch (error) {
      setFailure(asApiError(error))
    }
  }

  const settle = async (state: UpdateState) => {
    setBusy(true)
    setFailure(null)
    try {
      await api.setUpdateState(update.id, state)
      onSettled(update.id)
    } catch (error) {
      // It stays in the list, because it is still unread.
      setFailure(asApiError(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <li className="update">
      <p className="title"><PaperLink pmid={paper.pmid} title={paper.title} /></p>
      <p className="muted small">
        {paper.journal}
        {paper.published_on ? ` · published ${dateLabel(paper.published_on)}` : null}
        {paper.pmid ? ` · PMID ${paper.pmid}` : null}
        {paper.doi ? ` · DOI ${paper.doi}` : null}
      </p>

      <p className="badges">
        {/* Two different facts. A paper can be old to the world and new to you. */}
        {update.first_seen_at ? <span className="badge">First seen here {dateLabel(update.first_seen_at)}</span> : null}
        {paper.is_notice ? <span className="badge">Publication notice — review its linked record</span> : null}
        {paper.retracted ? (
          <span className="badge badge-retracted">Retracted — this paper has been withdrawn</span>
        ) : null}
        {paper.corrected ? (
          <span className="badge badge-corrected">
            Correction or concern notice — not a retraction
          </span>
        ) : null}
      </p>

      {paper.retracted ? (
        <p className="warn small">
          A retraction means the paper has been withdrawn. Do not rely on it.
        </p>
      ) : null}
      {paper.corrected && !paper.retracted ? (
        <p className="warn small">
          A correction or concern notice is associated with this paper. Review the notice before
          relying on the paper. This flag does not itself mean the paper was retracted.
        </p>
      ) : null}

      {update.why_relevant ? <p className="body">{update.why_relevant}</p> : null}
      <p className="muted small">
        Matched your topic <strong>{update.topic_label}</strong> · checked{' '}
        {momentLabel(update.checked_at)}
      </p>

      {failure ? (
        <p className="failure" role="alert">
          {failure.message} This is still unread.
        </p>
      ) : null}

      <div className="actions">
        <button type="button" className="button" disabled={busy} onClick={() => void settle('acknowledged')}>
          Reviewed it
        </button>
        <button
          type="button"
          className="button ghost"
          disabled={busy}
          onClick={() =>
            void (async () => {
              await settle('dismissed')
              onNext(update.id)
            })()
          }
        >
          Next article
        </button>
        <span className="thumbs" role="group" aria-label="More like this or less">
          <button type="button" className={`button ghost small${rating === 1 ? ' on' : ''}`} aria-pressed={rating === 1} aria-label="More like this" onClick={() => void rate(1)}>
            👍
          </button>
          <button type="button" className={`button ghost small${rating === -1 ? ' on' : ''}`} aria-pressed={rating === -1} aria-label="Less like this" onClick={() => void rate(-1)}>
            👎
          </button>
        </span>
      </div>
    </li>
  )
}

/** One page a day, the same page all day; another on request. Nothing is owed on it. */
function PageToReview({
  sheet,
  onNavigate
}: {
  sheet: CoverSheet
  onNavigate?: (name: RouteName) => void
}) {
  const [page, setPage] = useState<EncyclopediaEntry | null>(sheet.page)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<ApiError | null>(null)
  useEffect(() => setPage(sheet.page), [sheet.page])

  const go = (name: RouteName) => (event: MouseEvent) => {
    if (onNavigate === undefined) return
    event.preventDefault()
    onNavigate(name)
  }

  const another = async () => {
    setBusy(true)
    setFailure(null)
    try {
      const next = await api.encyclopediaPage({ random: true, not_id: page?.id })
      if (next.page) setPage(next.page)
    } catch (error) {
      setFailure(asApiError(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <details className="card toggle-card" aria-labelledby="page-heading">
      <summary>
        <h2 id="page-heading">A page to review</h2>
        <span className="muted small">{page ? page.title : 'none today'}</span>
      </summary>
      {page === null ? (
        <p className="muted">
          {sheet.encyclopedia.message || 'No page today.'}{' '}
          <a href="/encyclopedia" onClick={go('encyclopedia')}>
            Open the Encyclopedia
          </a>{' '}
          to compile pages from what a Build has made.
        </p>
      ) : (
        <>
          {/* Edit and delete right here (feedback of 10 October), as on the Encyclopedia tab. */}
          <EditablePage page={page} canEdit onSaved={setPage} onDeleted={() => void another()} />
          {failure ? (
            <p className="failure" role="alert">
              {failure.message}
            </p>
          ) : null}
          <div className="actions">
            <button type="button" className="button primary" disabled={busy || sheet.encyclopedia.entries < 2} onClick={() => void another()}>
              Next page
            </button>
            <a href="/encyclopedia" className="button ghost" onClick={go('encyclopedia')}>
              All {sheet.encyclopedia.entries} page{sheet.encyclopedia.entries === 1 ? '' : 's'}
            </a>
          </div>
          <p className="muted small">{reviewLine(sheet.encyclopedia.review)}</p>
        </>
      )}
    </details>
  )
}

export function Today({
  reloadToken,
  onNavigate
}: {
  reloadToken: number
  onNavigate?: (name: RouteName) => void
}) {
  const { result, reload } = useLoad(() => api.today(), [reloadToken])
  // Acknowledging removes an entry from this pass without re-reading the page
  // underneath the owner's hands.
  const [settled, setSettled] = useState<string[]>([])
  // Papers brought in by Next article, shown in place of the one set aside.
  const [extra, setExtra] = useState<Update[]>([])
  const [fetchingMore, setFetchingMore] = useState(false)

  useEffect(() => {
    setSettled([])
  }, [reloadToken])

  if (result.state === 'loading') {
    return <Loading />
  }
  if (result.state === 'failed') {
    return <Unavailable error={result.error} onRetry={reload} />
  }

  const sheet: CoverSheet = result.value
  const unread = [...sheet.literature.updates, ...extra].filter(
    (update) => update.state === 'unread' && !settled.includes(update.id)
  )
  const nextArticle = async (id: string) => {
    const shown = [...sheet.literature.updates, ...extra].map((update) => update.id).concat(id)
    try {
      const found = await api.nextUpdate(shown)
      if (found.update && !shown.includes(found.update.id)) setExtra((current) => [...current, found.update!])
      setFetchingMore(found.update === null && found.fetching)
    } catch {
      /* the one set aside is gone either way; nothing to add */
    }
  }
  const go = (name: RouteName) => (event: MouseEvent) => {
    if (onNavigate === undefined) return
    event.preventDefault()
    onNavigate(name)
  }

  return (
    <div className="stack">
      <section className="card" aria-labelledby="lite-heading">
        <h2 id="lite-heading">Your pages and podcasts</h2>
        <p className="muted">Build an encyclopedia from the sources you trust, then turn its topics into podcast episodes.</p>
        <div className="actions">
          <a className="button primary" href="/encyclopedia" onClick={go('encyclopedia')}>Open Encyclopedia</a>
          <a className="button" href="/podcasts" onClick={go('podcasts')}>Make a podcast</a>
          <a className="button ghost" href="/foundation" onClick={go('foundation')}>Manage sources</a>
        </div>
      </section>

      <PageToReview sheet={sheet} onNavigate={onNavigate} />

      <details className="card toggle-card" aria-labelledby="literature-heading">
        <summary>
          <h2 id="literature-heading">New in the literature</h2>
          <span className="muted small">{unread.length === 0 ? 'nothing unread' : `${unread.length} unread`}</span>
        </summary>
        {unread.length === 0 ? (
          <p className="muted">
            {sheet.literature.message === ''
              ? 'Nothing unread. New papers appear here only when a topic check finds them.'
              : sheet.literature.message}{' '}
            Topics and checks are in{' '}
            <a href="/settings" onClick={go('settings')}>
              Settings
            </a>
            .
          </p>
        ) : (
          <ul className="list">
            {unread.map((update) => (
              <UpdateEntry
                key={update.id}
                update={update}
                onSettled={(id) => setSettled((current) => [...current, id])}
                onNext={(id) => void nextArticle(id)}
              />
            ))}
          </ul>
        )}
        {fetchingMore ? (
          <p className="muted small" role="status">
            Looking for more papers on your topics; they appear here when found.
          </p>
        ) : null}
      </details>

    </div>
  )
}
