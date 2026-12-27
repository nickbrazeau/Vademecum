/** Small shared formatters. An unparseable value shows as itself, never as a guess. */

/** A date in local words, or the raw string if it cannot be read. */
export function dateLabel(value: string | null): string {
  if (!value) return 'not recorded'
  const when = new Date(value)
  if (Number.isNaN(when.getTime())) return value
  return when.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' })
}

/** A day stored as YYYY-MM-DD, in words: "March 3, 2027" for an American reader. */
export function dayLabel(value: string): string {
  const when = new Date(value + 'T00:00')  // Without a time it would be read as UTC, which is the day before in America.
  if (Number.isNaN(when.getTime())) return value
  return when.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' })
}

/** A date and time, for things that happen more than once a day. The year stands with any that is not from this one. */
export function momentLabel(value: string | null): string {
  if (!value) return 'not yet'
  const when = new Date(value)
  if (Number.isNaN(when.getTime())) return value
  return when.toLocaleString(undefined, {
    year: when.getFullYear() === new Date().getFullYear() ? undefined : 'numeric',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit'
  })
}

/** A number and its noun: "1 source", "4,034 sources". */
export const count = (n: number, one: string, more: string) => `${n.toLocaleString()} ${n === 1 ? one : more}`

export function byteLabel(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

/** A shortcut in the words of this computer's keyboard. */
export function keys(letter: string): string {
  return (/^(Mac|iP)/.test(navigator.platform) ? '⌘' : 'Ctrl ') + letter
}

