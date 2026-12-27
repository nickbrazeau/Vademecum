import { useEffect, useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { pilot } from '../lib/pilot'
import { useDraft } from '../lib/unsaved'
import { OWN_RECORDS, useAction, useKept, useLookAgain } from './shared'

/** The resident's own notes on how they learn. Sent to their assistant with each build, and it can save them as well. */
export function LearningProfile() {
  const { value, pending, reload } = useKept(pilot.profile)
  useLookAgain(reload, 60_000)
  // Only what was changed here, the notes that stood there before and those that were sent. Everything else shows what is saved.
  const [edit, setEdit, forget] = useDraft<{ preferences?: string; minutes?: string; before?: string; sent?: string }>('how I learn', {})
  const [saved, setSaved] = useState(false)
  const action = useAction(reload)
  useEffect(() => { if (saved) setEdit({}) }, [value])  // Not sooner, or the old notes would show again for a moment.
  if (!value) return pending
  const { preferences, minutes, before, sent } = edit
  const change = (fields: typeof edit) => { setEdit({ ...edit, ...fields }); setSaved(false) }
  return <section className="card">
    <h3>How you learn</h3>
    {pending}
    <p className="small muted">{OWN_RECORDS} Your assistant uses these notes, and the topics or first words of your other
      flags, each time it builds a study bundle.</p>
    <form autoComplete="off" onSubmit={e => {
      e.preventDefault()
      setSaved(false)
      setEdit({ ...edit, sent: preferences?.trim() })  // Also if the reply gets lost, nobody else wrote these.
      void action.run(async () => {
        await pilot.saveProfile({
          ...minutes !== undefined && { podcast_minutes: Number(minutes) },
          ...preferences !== undefined && { preferences: preferences.trim(), replaces: value.preferences }
        })
        forget()
        setSaved(true)
        reload()
      })
    }}>
      <label className="field"><span>What helps you learn</span>
        <textarea rows={4} maxLength={1200} readOnly={action.busy} value={preferences ?? value.preferences}
          onChange={e => change({ preferences: e.target.value, before: before ?? value.preferences })}
          placeholder="For example: mechanism first, then a comparison table. Short sentences." />
      </label>
      {before !== undefined && ![before, sent, preferences?.trim()].includes(value.preferences) && <p className="warn small">Your notes
        were changed meanwhile, for example in a chat. If you save now, yours replace them. They now say: {value.preferences || 'nothing'}</p>}
      <PhiWarning />
      <label className="field"><span>Podcast length in minutes</span>
        <input type="number" min={2} max={20} required readOnly={action.busy} value={minutes ?? value.podcast_minutes}
          aria-describedby="podcast-length" onChange={e => change({ minutes: e.target.value })} />
      </label>
      <p className="small muted" id="podcast-length">From 2 to 20 minutes.</p>
      <button className="button" disabled={action.busy}>Save preferences</button>
      {saved && <span className="small" role="status"> Saved. New bundles will use this.</span>}
      {action.alert}
    </form>
  </section>
}
