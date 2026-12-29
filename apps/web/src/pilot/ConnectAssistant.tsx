import { useState } from 'react'
import { pilot } from '../lib/pilot'
import { useKept, useLookAgain } from './shared'

export const LOOK_MS = 60_000

export function Address({ address }: { address: string }) {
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
          <li><strong>Claude</strong> In <Page href="https://claude.ai/customize/connectors">Customize, Connectors</Page>, choose Add,
            then Add custom connector, paste the address, then Continue, Add and Connect. A free account may have one custom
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

// A connection that nobody uses ends after a while, and someone who comes back may think everything is gone.
const AGAIN = 'If your assistant says it is not connected, connect it again the same way. Your records are kept.'
// An app may keep the tools it was given when it was connected, also after an update has changed them.
const OUTDATED = 'If it says that Vademecum refuses what it sends, it may have an old list of tools. Refresh Vademecum where you '
  + 'added it, or remove it there and add it again. Then start a new chat.'

/** How a resident connects an assistant. Disconnecting it stands with the rest of their sign-in. */
export function ConnectAssistant({ signIn }: { signIn: () => void }) {
  const { value, result, pending, reload } = useKept(pilot.assistants)
  useLookAgain(reload, LOOK_MS)
  return <section className="card">
    <h3>Your assistant</h3>
    <p>Vademecum has no assistant of its own. Connect yours once, and it can build a study bundle for each gap you flag.</p>
    <p>Flag a gap in your assistant to start its bundle right away. For browser flags, open Vademecum in chat.
      If that desk offers <strong>Build browser flags here</strong> in Settings, turn it on and leave the desk open.</p>
    {result.state === 'failed' && !value && <p>The address for your assistant could not be loaded.</p>}
    {pending}
    {value && <>
      <Address address={value.address} />
      <Steps />
      <p>{AGAIN}</p>
      <p>{OUTDATED}</p>
      <p>What your assistant reads here becomes part of your conversation with it, under the terms of that account.</p>
      <p>{value.items.length ? `Connected now: ${[...new Set(value.items.map(item => item.name))].join(', ')}.`
        : 'No assistant is connected.'}</p>
    </>}
    <h4>Your sign-in</h4>
    <p className="small muted">Disconnect an assistant, change your passphrase or sign out everywhere.</p>
    <button className="button small ghost" onClick={signIn}>Open your sign-in</button>
  </section>
}

/** On Today while no assistant is connected. Nothing is shown while that is not known. */
export function ConnectCard({ settings }: { settings: () => void }) {
  const { value, reload } = useKept(pilot.assistants)
  const missing = value?.items.length === 0
  useLookAgain(reload, missing ? LOOK_MS : null)
  if (!missing) return null
  return <section className="card">
    <h3>Connect your assistant</h3>
    <p>Your own assistant builds the study bundles. None is connected now. {AGAIN}</p>
    <button className="button" onClick={settings}>How to connect it</button>
  </section>
}
