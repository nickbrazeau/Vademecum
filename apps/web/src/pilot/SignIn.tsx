import { useEffect, useRef, useState, type FormEvent } from 'react'
import { LOGIN_PATH } from '../lib/api'
import { momentLabel } from '../lib/format'
import { pilot, type Assistants } from '../lib/pilot'
import { Address, LOOK_MS } from './ConnectAssistant'
import { TwoSteps, refused, useAction, useFocus, useKept, useLookAgain } from './shared'

/** The pressed button went with its row, so this line takes the focus, unless the person has already gone on to something else. */
function Disconnected({ name }: { name: string }) {
  const line = useRef<HTMLParagraphElement>(null)
  useEffect(() => { if (document.activeElement === document.body) line.current?.focus() }, [])
  return <p ref={line} tabIndex={-1}>{name} was disconnected.</p>
}

function Connected({ items, reload }: { items: Assistants['items']; reload: () => void }) {
  const action = useAction()
  const [ended, setEnded] = useState({ id: '', name: '' })
  const gone = ended.id !== '' && items.every(item => item.id !== ended.id)
  return <>
    {items.length ? <p>A disconnected assistant can no longer read or change anything here. What it has already read stays in
      your conversation with it. You can connect it again at any time.</p>
      : <p className="muted">No assistant is connected.</p>}
    <ul className="list">{items.map(({ id, name, site, last_used }) => <li key={id}>
      <strong>{name}</strong>
      <span className="muted small"> · {site} · last used {momentLabel(last_used)}</span>
      <div className="actions">
        <TwoSteps first="Disconnect" second="Disconnect now" name={`${name}, last used ${momentLabel(last_used)}`} busy={action.busy}
          run={() => void action.run(async () => {
            setEnded({ id, name })
            try {
              await pilot.endAssistant(id)
            } finally {
              reload()
            }
          })} />
      </div>
    </li>)}</ul>
    {!gone && action.alert}
    <div role="status">{gone && <Disconnected name={ended.name} />}</div>
  </>
}

function Secret({ label, name, kind }: { label: string; name: string; kind: 'current' | 'new' }) {
  return <label className="field"><span>{label}</span>
    <input type="password" name={name} required minLength={kind === 'new' ? 12 : undefined} autoComplete={kind + '-password'} />
  </label>
}

/** What is typed here is only ever in the fields themselves, and they are emptied once it was sent. */
function Passphrase({ changed }: { changed: () => void }) {
  const [done, setDone] = useState(false)
  // Without an answer nobody here knows which one holds, and the next try may be refused for it.
  const [unsure, setUnsure] = useState(false)
  const action = useAction(error => { if (error.status !== 401 && !refused(error)) setUnsure(true) })
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    setDone(false)
    void action.run(async () => {
      await pilot.changePassphrase(form)
      form.reset()
      setUnsure(false)
      setDone(true)
      changed()
    })
  }
  return <section className="card">
    <h3>Change your passphrase</h3>
    <p>A new passphrase signs you out of every other browser and disconnects every assistant. This browser stays signed in.
      Connect your assistants again afterwards.</p>
    <form onSubmit={submit}>
      <Secret label="Current passphrase" name="passphrase" kind="current" />
      <Secret label="New passphrase (at least 12 characters)" name="new_passphrase" kind="new" />
      <Secret label="The new passphrase again" name="new_passphrase_again" kind="new" />
      <button className="button primary" disabled={action.busy}>Change passphrase</button>
    </form>
    {action.alert}
    <div role="status">
      {done && <p>Your passphrase is changed. Other browsers are signed out and no assistant is connected.</p>}
      {unsure && <p>Your new passphrase may already work. If the current one is refused, sign in with the new one.</p>}
    </div>
    <p className="small muted">Forgot the current one? The person who invited you can give you a new code.</p>
  </section>
}

function Everywhere() {
  const action = useAction()
  return <section className="card">
    <h3>Sign out everywhere</h3>
    <p>After a lost phone or a shared computer. This ends your sign-in in every browser, this one too. Assistants stay connected.</p>
    <button className="button" disabled={action.busy} onClick={() => void action.run(async () => {
      await pilot.endBrowsers()
      window.location.replace(LOGIN_PATH)
    })}>Sign out of every browser</button>
    {action.alert}
  </section>
}

/** What someone can do about their own sign-in. One page for residents and directors. */
export function SignIn() {
  const { value, pending, reload } = useKept(pilot.assistants)
  useLookAgain(reload, LOOK_MS)
  return <div className="stack">
    <div className="pilot-heading"><h2 ref={useFocus<HTMLHeadingElement>()} tabIndex={-1}>Your sign-in</h2></div>
    <section className="card">
      <h3>Assistants you connected</h3>
      {pending}
      {value && <>
        <Connected items={value.items} reload={reload} />
        <p>To connect one, give it this address and sign in when it asks.</p>
        <Address address={value.address} />
      </>}
    </section>
    <Passphrase changed={reload} />
    <Everywhere />
  </div>
}
