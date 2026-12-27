import { useContext } from 'react'
import { Hosted } from '../pilot/shared'

/** The one loading line (feedback of 10 October): the records are being read from their source. */
export function Loading() {
  return <p className="muted">{useContext(Hosted) ? 'Loading…' : 'Reading from source…'}</p>
}
