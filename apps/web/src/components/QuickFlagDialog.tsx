/**
 * Knowledge Gap Flag capture.
 *
 * One textarea, one required field, reachable from anywhere with one keystroke
 * (⌘K / Ctrl-K) or one thumb-sized button. Filing it against a topic is the
 * system's job, not the owner's — the topic field is optional and last.
 *
 * Drafts stay in memory on a shared desk. Only the personal Mac persists
 * unsaved text between visits. Saving the flag is a deliberate act.
 */

import { useCallback, useEffect, useId, useRef, useState } from 'react'
import { ApiError, api } from '../lib/api'
import type { Flag } from '../lib/types'
import { FLAG_DRAFT_KEY, clearDraft, loadDraft, saveDraft } from '../lib/drafts'
import { keys } from '../lib/format'
import { inChat } from '../lib/host'
import { Failure, OWN_RECORDS } from '../pilot/shared'
import { PhiWarning } from './PhiWarning'

export const MAX_FLAG_LENGTH = 4000

function shut(dialog: HTMLDialogElement) {
  if (typeof dialog.close === 'function') dialog.close()
  else dialog.removeAttribute('open')
}

export function QuickFlagDialog({
  open,
  onClose,
  onSaved,
  hosted = false,
  initialText = ''
}: {
  open: boolean
  onClose: () => void
  /** `closed` if the box was put away before the answer came. */
  onSaved: (flag: Flag, closed: boolean) => void
  hosted?: boolean
  initialText?: string
}) {
  const heading = useId()
  const dialogRef = useRef<HTMLDialogElement>(null)
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const [text, setText] = useState(() => hosted ? initialText : loadDraft(FLAG_DRAFT_KEY))
  const [topic, setTopic] = useState('')
  const [saving, setSaving] = useState(false)
  const [failure, setFailure] = useState<ApiError | null>(null)

  useEffect(() => {
    const dialog = dialogRef.current
    if (dialog === null) return
    if (open) {
      setFailure(null)
      // `showModal` is the supported path; the attribute fallback keeps this
      // working anywhere the method is missing.
      if (typeof dialog.showModal === 'function') dialog.showModal()
      else dialog.setAttribute('open', '')
      textareaRef.current?.focus()
    } else if (dialog.hasAttribute('open')) shut(dialog)
  }, [open])

  const onChangeText = useCallback((value: string) => {
    setText(value)
    if (!hosted) saveDraft(FLAG_DRAFT_KEY, value)
  }, [hosted])

  const submit = useCallback(async () => {
    const trimmed = text.trim()
    if (trimmed === '' || saving) return
    setSaving(true)
    setFailure(null)
    try {
      const flag = await api.createFlag({
        text: trimmed,
        ...(topic.trim() === '' ? {} : { topic: topic.trim() })
      })
      if (!hosted) clearDraft(FLAG_DRAFT_KEY)
      setText('')
      setTopic('')
      // The hosted desk takes a saved box off the page. Closed before that, it gives the focus back to where it came from.
      const closed = !dialogRef.current!.hasAttribute('open')
      shut(dialogRef.current!)
      onSaved(flag, closed)
      if (!closed) onClose()
    } catch (error) {
      // The draft is deliberately kept: a failed save must not cost the words.
      setFailure(
        error instanceof ApiError
          ? error
          : new ApiError('server', 'Something went wrong on this machine.')
      )
    } finally {
      setSaving(false)
    }
  }, [text, topic, saving, onSaved, onClose, hosted])

  return (
    <dialog
      ref={dialogRef}
      className="quick-flag"
      aria-labelledby={heading}
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      <form
        method="dialog"
        onKeyDown={(event) => {
          // ⌘S (Ctrl-S elsewhere) saves the flag from any field, rather than the browser's Save Page.
          if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
            event.preventDefault()
            void submit()
          }
        }}
        onSubmit={(event) => {
          event.preventDefault()
          void submit()
        }}
      >
        <h2 id={heading}>Flag a knowledge gap</h2>
        {!hosted && <p className="muted">
          Whatever you were unsure about, in your own words. Nothing else is required.
        </p>}

        <PhiWarning />

        <label className="field">
          <span>What were you unsure about?</span>
          <textarea
            ref={textareaRef}
            name="text"
            rows={hosted ? 3 : 5}
            maxLength={MAX_FLAG_LENGTH}
            value={text}
            autoComplete="off"
            spellCheck
            placeholder="Had to look up…"
            onChange={(event) => onChangeText(event.target.value)}
            onKeyDown={(event) => {
              if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
                event.preventDefault()
                void submit()
              }
            }}
          />
        </label>

        <label className="field">
          <span>
            Topic <span className="muted">(optional)</span>
          </span>
          <input
            name="topic"
            type="text"
            maxLength={120}
            value={topic}
            autoComplete="off"
            onChange={(event) => setTopic(event.target.value)}
          />
        </label>

        {hosted && <p className="small">{inChat()
          ? 'Saving requests a study bundle from your assistant in this chat.'
          : 'Saving requests a study bundle in the chat where you open Vademecum or enable browser pickup.'}
          {' '}Your question, learning preferences, earlier topics and library excerpts enter that conversation.</p>}
        <p className="muted small">{hosted
          ? OWN_RECORDS
          : 'Saved on Source. Not sent anywhere.'}</p>

        {failure && (hosted ? <Failure error={failure} /> : (
          <p className="failure" role="alert">
            {failure.message} Your text is still here.
          </p>
        ))}

        <div className="actions">
          <button type="button" className="button ghost" onClick={onClose}>
            Close
          </button>
          <button type="submit" className="button primary" disabled={text.trim() === '' || saving}>
            {saving ? 'Saving…' : 'Save flag'}
            <kbd className="shortcut" aria-hidden="true">
              {keys('S')}
            </kbd>
          </button>
        </div>
      </form>
    </dialog>
  )
}
