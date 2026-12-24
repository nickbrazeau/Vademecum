import { useEffect, useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { pilot } from '../lib/pilot'
import { useLoad } from '../lib/useLoad'
import { Pending, useAction } from './shared'

/** The resident's own notes on how they learn. Sent to their assistant with each build. */
export function LearningProfile() {
  const { result, reload } = useLoad(pilot.profile)
  const [preferences, setPreferences] = useState('')
  const [minutes, setMinutes] = useState(5)
  const [saved, setSaved] = useState(false)
  const action = useAction()
  useEffect(() => {
    if (result.state !== 'ready') return
    setPreferences(result.value.preferences)
    setMinutes(result.value.podcast_minutes)
  }, [result])
  if (result.state !== 'ready') return <Pending result={result} reload={reload} />
  return <section className="card">
    <h3>How you learn</h3>
    <p className="small muted">Your assistant uses these notes, and the topics of your other flags, each time it
      builds a study bundle. Your program director cannot see them.</p>
    <form autoComplete="off" onSubmit={e => {
      e.preventDefault()
      setSaved(false)
      void action.run(async () => {
        await pilot.saveProfile(preferences.trim(), minutes)
        setSaved(true)
      })
    }}>
      <label className="field"><span>What helps you learn</span>
        <textarea rows={4} maxLength={1200} value={preferences}
          onChange={e => { setPreferences(e.target.value); setSaved(false) }}
          placeholder="For example: mechanism first, then a comparison table. Short sentences." />
      </label>
      <PhiWarning />
      <label className="field"><span>Podcast length in minutes</span>
        <input type="number" min={2} max={20} required value={minutes}
          onChange={e => { setMinutes(Number(e.target.value)); setSaved(false) }} />
      </label>
      <button className="button" disabled={action.busy || minutes < 2 || minutes > 20}>Save preferences</button>
      {saved && <span className="small" role="status"> Saved. New bundles will use this.</span>}
      {action.alert}
    </form>
  </section>
}
