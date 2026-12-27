/**
 * A tab left open across an update keeps the old app while its data comes from the new server
 * (feedback of 6 October): look for a newer build on return and every ten minutes.
 */

import { useEffect, useState, type ReactNode } from 'react'
import { inChat } from '../lib/host'
import { freshAddress, newerBuild, reloadTarget } from '../lib/updateCheck'

export function NewerBuild({ busy, children }: { busy: () => boolean; children?: ReactNode }) {
  const [newer, setNewer] = useState(false)
  useEffect(() => {
    if (inChat()) return undefined
    // Coming back to the app with a newer build served, it reloads itself at once, unless
    // something would be lost; then it offers the reload (feedback of 8 October).
    // At most one look a minute: focus comes and goes (a microphone prompt, a dialog), and
    // each look is a request to the server.
    let lastLook = 0
    const look = (returning: boolean) => {
      if (Date.now() - lastLook < 60_000) return
      lastLook = Date.now()
      void newerBuild().then((served) => {
        if (served === null) return
        const target = returning && !busy() ? reloadTarget(served) : null
        if (target !== null) window.location.replace(target)
        else setNewer(true)
      })
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') look(true)
    }
    document.addEventListener('visibilitychange', onVisible)
    window.addEventListener('focus', onVisible)
    const first = window.setTimeout(() => look(true), 3000)
    const timer = window.setInterval(() => look(document.visibilityState !== 'visible'), 10 * 60 * 1000)
    return () => {
      document.removeEventListener('visibilitychange', onVisible)
      window.removeEventListener('focus', onVisible)
      window.clearTimeout(first)
      window.clearInterval(timer)
    }
  }, [busy])
  if (!newer) return null
  return (
    <div className="update-banner" role="status">
      <span>A newer Vademecum is ready.{children}</span>
      <button type="button" className="button small primary" onClick={() => window.location.replace(freshAddress())}>
        Reload
      </button>
    </div>
  )
}
