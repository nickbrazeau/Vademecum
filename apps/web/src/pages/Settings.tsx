/** Personal settings are mounted only after a single-owner health response. */

import { useState } from 'react'
import { LiteratureSettings } from '../components/LiteratureSettings'
import { Loading } from '../components/Loading'
import { PrivacyNote } from '../components/PrivacyNote'
import { Pronunciations } from '../components/Pronunciations'
import { Switch } from '../components/Switch'
import { Unavailable } from '../components/Unavailable'
import { ApiError, api, asApiError } from '../lib/api'
import type { ModelMode, Preferences, TabChoice } from '../lib/types'
import type { Loaded } from '../lib/useLoad'
import { HubSettings } from './CaseSeries'
import { Model } from './Model'

export interface PersonalSettings {
  result: Loaded<Preferences>
  reload: () => void
  onSaved: (preferences: Preferences) => void
}

function TabPicker({ result, reload, onSaved }: PersonalSettings) {
  const [chosen, setChosen] = useState<string[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<ApiError | null>(null)
  const [saved, setSaved] = useState(false)
  const [order, setOrder] = useState<TabChoice[] | null>(null)

  if (result.state === 'loading') return <Loading />
  if (result.state === 'failed') return <Unavailable error={result.error} onRetry={reload} />
  const preferences = result.value
  if (!preferences.tabs.length) {
    return (
      <section className="card">
        <p>Tab choices are unavailable.</p>
        <button className="button" onClick={reload}>Try again</button>
      </section>
    )
  }
  const visible = chosen ?? preferences.visible_tabs
  const tabs = order ?? preferences.tabs

  /** Move a tab up or down among the movable ones; Today and Settings stay put. */
  const move = (index: number, step: -1 | 1) => {
    const target = index + step
    if (target < 0 || target >= tabs.length || tabs[index]?.fixed || tabs[target]?.fixed) return
    const next = [...tabs]
    const [moved] = next.splice(index, 1)
    if (moved) next.splice(target, 0, moved)
    setSaved(false)
    setOrder(next)
  }

  const toggle = (name: string, on: boolean) => {
    setSaved(false)
    setChosen(on ? [...visible, name] : visible.filter((entry) => entry !== name))
  }

  const save = async () => {
    setBusy(true)
    setFailure(null)
    try {
      const next = await api.savePreferences(visible, tabs.map((tab) => tab.name))
      setChosen(next.visible_tabs)
      setOrder(next.tabs)
      setSaved(true)
      onSaved(next)
    } catch (error) {
      setFailure(asApiError(error))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-labelledby="tabs-heading">
      <h2 id="tabs-heading">Tabs</h2>
      <p className="muted">Choose which sections the app shows, and their order. Today is always first and Settings always last.</p>
      <fieldset className="tab-picker">
        <legend className="visually-hidden">Sections to show</legend>
        {tabs.map((tab, index) => (
          <div key={tab.name} className="tab-row">
            {tab.fixed ? (
              // Today and Settings are never switched off (feedback of 10 October): no switch to suggest otherwise.
              <span className="tab-fixed">
                <span>{tab.label}</span>
                <span className="muted small">Always shown, {tab.name === 'today' ? 'first' : 'last'}</span>
              </span>
            ) : (
              <Switch label={tab.label} checked={visible.includes(tab.name)} disabled={busy} onChange={(on) => toggle(tab.name, on)} />
            )}
            {tab.fixed ? null : (
              <span className="tab-move">
                <button
                  type="button"
                  className="button ghost small"
                  aria-label={`Move ${tab.label} up`}
                  disabled={busy || tabs[index - 1]?.fixed !== false}
                  onClick={() => move(index, -1)}
                >
                  ↑
                </button>
                <button
                  type="button"
                  className="button ghost small"
                  aria-label={`Move ${tab.label} down`}
                  disabled={busy || tabs[index + 1]?.fixed !== false}
                  onClick={() => move(index, 1)}
                >
                  ↓
                </button>
              </span>
            )}
          </div>
        ))}
      </fieldset>
      <div className="actions">
        <button type="button" className="button primary" disabled={busy} onClick={() => void save()}>
          {busy ? 'Saving…' : 'Save'}
        </button>
      </div>
      {saved ? (
        <p className="ok" role="status">
          Saved your tabs.
        </p>
      ) : null}
      {failure ? (
        <p className="failure" role="alert">
          {failure.message}
        </p>
      ) : null}
    </section>
  )
}

export function Settings({ personal, local, model }: { personal?: PersonalSettings; local?: boolean; model?: ModelMode }) {
  return (
    <div className="stack">
      {personal && <TabPicker {...personal} />}
      {personal && local && (model === 'codex' || model === 'claude') && <Model />}
      <LiteratureSettings onChecked={() => undefined} />
      {personal && local && <Pronunciations />}
      <HubSettings onChanged={() => undefined} personal={!!personal} />
      {personal && (
        <details className="card toggle-card">
          <summary><h2>Where your data lives</h2></summary>
          <PrivacyNote model={model ?? 'host'} />
        </details>
      )}
    </div>
  )
}
