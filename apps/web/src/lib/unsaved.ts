/**
 * What leaving a hosted page would lose: words or choices that are not saved yet, or a podcast that
 * is playing. Asked when the sign-in has ended and before a newer app is loaded.
 *
 * A page fills in what was saved before, so a filled field alone tells nothing. Only the fields and
 * forms that someone changed count. Nothing is stored.
 */

import { useState } from 'react'

const changed = new WeakSet<Element>()

/** What was typed on a page that may have been left since. In memory only, because others may use the same computer. */
const drafts = new Map<string, unknown>()

const begun = (value: unknown) => typeof value === 'object' && value ? Object.values(value).some(Boolean) : !!value

/**
 * Like useState, but a page that is opened again starts with what was typed there and not saved yet.
 * `forget` says that it is saved while the page still shows it.
 */
export function useDraft<T>(name: string, start: T): [value: T, set: (value: T) => void, forget: () => void] {
  const [value, setValue] = useState<T>(() => drafts.has(name) ? drafts.get(name) as T : start)
  const forget = () => { drafts.delete(name) }
  // Not in an effect: a page that was left while it was saving still has to forget.
  return [value, (next) => {
    if (begun(next)) drafts.set(name, next)
    else forget()
    setValue(next)
  }, forget]
}

/** Notice every change from here on. Returns the way to stop, which also forgets what was typed. */
export function watchFields(): () => void {
  const note = (event: Event) => {
    const field = event.target as HTMLInputElement
    changed.add(field.form ?? field)
  }
  document.addEventListener('input', note, true)
  return () => {
    document.removeEventListener('input', note, true)
    drafts.clear()
  }
}

export function unsaved(): boolean {
  const fields = document.querySelectorAll<HTMLInputElement>('textarea, input:not([type="checkbox"]), form select')
  return drafts.size > 0 || [...fields].some((field) => field.value.trim() !== '' && changed.has(field.form ?? field))
    || [...document.querySelectorAll('audio')].some((audio) => !audio.paused && !audio.ended)
}
