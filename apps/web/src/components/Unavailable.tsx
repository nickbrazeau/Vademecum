import { useContext } from 'react'
import type { ApiError } from '../lib/api'
import { inChat } from '../lib/host'
import { Hosted, problem } from '../pilot/shared'

/**
 * An honest failure. It names what could not be reached and offers to try
 * again. It never substitutes invented content for the owner's own.
 */
export function Unavailable({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  const hosted = useContext(Hosted)
  return (
    <div className="unavailable" role="alert">
      <h2>Not available</h2>
      <p>{hosted ? problem(error) : error.message}</p>
      {error.kind === 'unreachable' && !hosted && !inChat() ? (
        <p className="muted">
          This page is showing from the offline shell. Your saved work is on Source and is
          untouched.
        </p>
      ) : null}
      {onRetry ? (
        <button type="button" className="button" onClick={onRetry}>
          Try again
        </button>
      ) : null}
    </div>
  )
}
