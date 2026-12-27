/**
 * What leaving a hosted page would lose: words or choices that are not saved yet, or a podcast that
 * is playing. Asked when the sign-in has ended and before a newer app is loaded.
 *
 * A page fills in what was saved before, so a filled field alone tells nothing. Only the fields and
 * forms that someone changed count. Nothing is stored.
 */

const changed = new WeakSet<Element>()

/** Notice every change from here on. Returns the way to stop. */
export function watchFields(): () => void {
  const note = (event: Event) => {
    const field = event.target as HTMLInputElement
    changed.add(field.form ?? field)
  }
  document.addEventListener('input', note, true)
  return () => document.removeEventListener('input', note, true)
}

export function unsaved(): boolean {
  const fields = document.querySelectorAll<HTMLInputElement>('textarea, input:not([type="checkbox"]), form select')
  return [...fields].some((field) => field.value.trim() !== '' && changed.has(field.form ?? field))
    || [...document.querySelectorAll('audio')].some((audio) => !audio.paused && !audio.ended)
}
