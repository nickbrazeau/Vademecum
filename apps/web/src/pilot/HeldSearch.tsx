import { useState } from 'react'
import { PhiWarning } from '../components/PhiWarning'
import { pilot, type HeldMatches } from '../lib/pilot'
import { useAction } from './shared'

export function HeldSearch({ open }: { open: (id: string, index: number) => void }) {
  const [terms, setTerms] = useState('')
  const [matches, setMatches] = useState<HeldMatches>()
  const action = useAction()
  return <details className="pilot-details">
    <summary>Search held passages</summary>
    <p className="small muted">Director review only. All search words must appear in one passage. Residents can’t search held text.</p>
    <form autoComplete="off" onSubmit={e => {
      e.preventDefault()
      setMatches(undefined)
      void action.run(async () => setMatches(await pilot.searchHeld(terms.trim())))
    }}>
      <label className="field"><span>Words in the passage</span>
        <input type="search" required maxLength={200} disabled={action.busy} value={terms}
          onChange={e => { setTerms(e.target.value); setMatches(undefined) }} />
      </label>
      <PhiWarning />
      <button className="button small" disabled={action.busy || !terms.trim()}>
        {action.busy ? 'Searching…' : 'Find passages'}
      </button>
    </form>
    {action.alert}
    {matches && <>
      <p className="small muted" role="status">{matches.more ? 'First 15 matches. Add words to narrow the search.'
        : matches.items.length ? matches.items.length + (matches.items.length === 1 ? ' matching passage' : ' matching passages')
          : 'No held passage contains all those words.'}</p>
      <ul className="list">{matches.items.map(item => <li key={item.id + '-' + item.chunk_index}>
        <button className="pilot-link" onClick={() => open(item.id, item.chunk_index)}>
          {item.title} · {item.locator} · Version {item.version}
        </button>
        <p>{item.excerpt}</p>
      </li>)}</ul>
    </>}
  </details>
}
