import { useState } from 'react'
import { dateLabel } from '../lib/format'
import { pilot, type Assistants } from '../lib/pilot'
import { TwoSteps, useAction, useKept, useLookAgain } from './shared'

const LOOK_MS = 60_000

function Address({ address }: { address: string }) {
  const [copied, setCopied] = useState('')
  async function copy() {
    try {
      await navigator.clipboard.writeText(address)
      setCopied('Copied.')
    } catch {
      setCopied('Select the address and copy it.')
    }
  }
  return <div className="pilot-row">
    <code className="pilot-address">{address}</code>
    <button className="button small" onClick={() => void copy()}>Copy address</button>
    <span role="status" className="small">{copied}</span>
  </div>
}

const Page = ({ href, children }: { href: string; children: string }) =>
  <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>

/** What the makers' help pages said in December 2026. Their menus change, so the pages themselves are linked. */
function Steps() {
  return <>
    <ol className="pilot-steps">
      <li>Add Vademecum to your assistant with this address. Do it in a web browser, not in the phone app.
        <ul>
          <li><strong>Claude</strong> In <Page href="https://claude.ai/customize/connectors">Customize, Connectors</Page>, choose
            Add custom connector, paste the address, then Continue, Add and Connect. A free account may have one custom
            connector. In a Team or Enterprise organization, an owner has to add it first.{' '}
            <Page href="https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors-using-remote-mcp">Help for Claude</Page></li>
          <li><strong>ChatGPT</strong> In <Page href="https://chatgpt.com/plugins">Plugins</Page>, choose the plus sign and Add
            custom MCP server. Give it a name, paste the address and confirm. The help page describes this for Business,
            Enterprise and Edu workspaces, where an administrator may have to allow it.{' '}
            <Page href="https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt">Help for ChatGPT</Page></li>
        </ul>
      </li>
      <li>Sign in with your Vademecum handle and passphrase when it asks.</li>
      <li>Say to your assistant “Open my Vademecum study desk.”</li>
    </ol>
    <p className="small muted">These steps come from the help pages of December 2026. Menu names change, so follow the help page if they differ.</p>
  </>
}

function Connected({ items, reload }: { items: Assistants['items']; reload: () => void }) {
  const action = useAction()
  return <>
    <h4>Connected now</h4>
    {!items.length && <p className="muted">No assistant is connected yet.</p>}
    <ul className="list">{items.map(({ id, name, site, last_used }) => <li key={id}>
      <strong>{name}</strong>
      <span className="muted small"> · {site} · last used {dateLabel(last_used)}</span>
      <div className="actions">
        <TwoSteps first="End" second="Sign this assistant out" name={`${name}, last used ${dateLabel(last_used)}`} busy={action.busy}
          run={() => void action.run(async () => {
            try {
              await pilot.endAssistant(id)
            } finally {
              reload()
            }
          })} />
      </div>
    </li>)}</ul>
    {action.alert}
  </>
}

/** How a resident connects an assistant, and how they sign one out again. */
export function ConnectAssistant() {
  const { value, result, pending, reload } = useKept(pilot.assistants)
  useLookAgain(reload, LOOK_MS)
  return <section className="card">
    <h3>Your assistant</h3>
    <p>Vademecum has no assistant of its own. Connect yours once, and it can build a study bundle for each gap you flag.</p>
    {result.state === 'failed' && !value && <p>The address for your assistant could not be loaded.</p>}
    {pending}
    {value && <>
      <Address address={value.address} />
      <Steps />
      <p>What your assistant reads here becomes part of your conversation with it, under the terms of that account.</p>
      <Connected items={value.items} reload={reload} />
    </>}
    <h4>Browsers</h4>
    <form method="post" action="/logout/everywhere">
      <p className="small muted">After a lost phone or a shared computer. This ends your sign-in here too. Assistants stay connected.</p>
      <button className="button small ghost">Sign out of every browser</button>
    </form>
  </section>
}

/** On Today until the first assistant is connected. Nothing is shown while that is not known. */
export function ConnectCard({ settings }: { settings: () => void }) {
  const { value, reload } = useKept(pilot.assistants)
  const missing = value?.items.length === 0
  useLookAgain(reload, missing ? LOOK_MS : null)
  if (!missing) return null
  return <section className="card">
    <h3>Connect your assistant</h3>
    <p>Your own assistant builds the study bundles. It is not connected yet.</p>
    <button className="button" onClick={settings}>How to connect it</button>
  </section>
}
