/** Resident preferences only. Director/source administration is a separate surface. */

import { LiteratureSettings } from '../components/LiteratureSettings'
import { HubSettings } from './CaseSeries'
export function Settings() {
  return (
    <div className="stack">
      <LiteratureSettings onChecked={() => undefined} />
      <HubSettings onChanged={() => undefined} />
    </div>
  )
}
