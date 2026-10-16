/**
 * Experimental (feedback of 16 October): the Socratic tutor, on a tab of its own. Opened
 * on one page from the Improvement Map or a suggested step, or on everything.
 */

import { useState } from 'react'
import { SocraticTutor } from '../components/SocraticTutor'
import { takePendingTutor } from '../lib/pageLink'
import type { TutorFocus } from '../lib/pageLink'

export function Experimental() {
  const [focus, setFocus] = useState<TutorFocus | null>(() => {
    const asked = takePendingTutor()
    return asked?.mode === 'socratic' ? asked : null
  })
  return (
    <div className="stack">
      {focus ? (
        <p className="muted small tutor-focus" role="status">
          On one page{focus.title ? `: ${focus.title}` : ''}.{' '}
          <button type="button" className="link-button" onClick={() => setFocus(null)}>
            Everything instead
          </button>
        </p>
      ) : null}
      <SocraticTutor key={focus?.entryId ?? 'all'} entryId={focus?.entryId} />
    </div>
  )
}
