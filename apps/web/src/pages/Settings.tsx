/** Resident preferences only. Director/source administration is a separate surface. */

import { LiteratureSettings } from '../components/LiteratureSettings'
import { HubSettings } from './CaseSeries'
export function Settings({ hosted = false }: { hosted?: boolean }) {
  return (
    <div className="stack">
      <LiteratureSettings onChecked={() => undefined} hosted={hosted} />
      <HubSettings onChanged={() => undefined} />
    </div>
  )
}
