import { useEffect, useRef, useState } from 'react'
import { inChat } from '../lib/host'
import { pilot, type Bundle, type Recording } from '../lib/pilot'
import type { Flag } from '../lib/types'
import { ContinueBundle, requestTitle } from './BundleRequest'
import { Questions } from './Questions'
import { OpenFlags, type FlagActions } from './Today'
import { InBrowser, useAction, useFocus, useKept, useLookAgain } from './shared'

const waiting: Record<Exclude<Bundle['status'], 'ready'>, { title: string; text: string }> = {
  none: {
    title: 'No study bundle yet',
    text: 'Ask your assistant to build the study bundle for this gap. It reads your program’s library, looks up current guidance and writes an explanation, flashcards and a podcast.'
  },
  needs_check: {
    title: 'Waiting for its second check',
    text: 'Your assistant built a bundle and still has to check it and look its points up again. Ask it to finish checking this gap.'
  },
  held: {
    title: 'Held after the second check',
    text: 'The check found something wrong or missing, so this bundle is not shown. Ask your assistant to correct it.'
  },
  outdated: {
    title: 'A source changed',
    text: 'Your program changed, corrected or withdrew a source your assistant read for this bundle, so it is no longer shown. Ask your assistant to build it again.'
  }
}

/** What a screen reader hears when the bundle changes while its question is open. */
function announced(bundle: Bundle) {
  if (bundle.status !== 'ready') return waiting[bundle.status].title
  const { audio } = bundle.podcast
  return 'Study bundle ready.' + (audio === 'ready' ? ' You can listen to the podcast.' : audio === 'preparing' ? ' Its audio is being made.' : '')
    + (bundle.questions ? ' It has practice questions.' : '')
}

const CHECK_AGAIN_MS = 15_000
/** Also for a complete bundle. Its source can be withdrawn, and practice questions may still come. */
const NOTICE_CHANGE_MS = 60_000

/** A gap whose bundle is read again. ArXive lists cleared topics without their question. */
export type PastGap = Pick<Flag, 'id' | 'topic'> & Partial<Pick<Flag, 'text' | 'status' | 'bundle_request'>>

/** What to say of a question that is not open. */
const closed = {
  cleared: 'You cleared this gap. To have its bundle built again, go back and reopen the question.',
  deleted: 'This question was deleted.'
}

/** The recording. It is fetched when asked for, because a page's own requests carry its sign-in check. */
function Listen({ flag, audio }: { flag: PastGap; audio: Recording }) {
  const [sound, setSound] = useState<string | null>(null)
  const action = useAction()
  const player = useRef<HTMLAudioElement>(null)
  // The player takes the place of the button, and its focus unless something else has it by then.
  useEffect(() => { if (sound && document.activeElement === document.body) player.current?.focus({ preventScroll: true }) }, [sound])
  useEffect(() => () => { if (sound) URL.revokeObjectURL(sound) }, [sound])
  useEffect(() => {
    if (!sound || !('mediaSession' in navigator)) return
    // Others can read a lock screen, so it never names the topic.
    navigator.mediaSession.metadata = new MediaMetadata({ title: 'Study podcast', artist: 'Vademecum' })
    return () => { navigator.mediaSession.metadata = null }
  }, [sound])

  // What was fetched stays, whatever became of the copy on the server.
  if (!sound && audio === 'preparing') return <p>The audio is being made. This takes a few minutes. You can read the script now.</p>
  if (!sound && audio === 'unavailable') return <p>There is no audio for this podcast. You can read the script.</p>
  if (inChat()) return <InBrowser>The audio is ready. Open Vademecum in your browser to listen.</InBrowser>
  return <>
    {sound ? <>
      {/* Above the player, whose own controls would take the second click of a double click on Listen and stop it. */}
      <p><a className="button small" href={sound} download={`${(flag.topic || 'Podcast').replace(/[^\w -]+/g, ' ').trim()}.mp3`}>Save the audio</a></p>
      <audio ref={player} tabIndex={0} controls autoPlay src={sound} className="podcast-audio" aria-label="Podcast" />
    </> : <button className="button small" disabled={action.busy}
      onClick={() => void action.run(async () => setSound(URL.createObjectURL(await pilot.podcast(flag.id))))}>
      {action.busy ? 'Loading…' : 'Listen'}
    </button>}
    {action.alert}
  </>
}

const Own = () => <span className="pilot-tag held">From your assistant</span>

function Ready({ flag, bundle }: { flag: PastGap; bundle: Extract<Bundle, { status: 'ready' }> }) {
  const quoted = new Set(bundle.explanation.flatMap((line) => line.source ?? [])).size
  return <>
    <p className="pilot-callout small" role="note">{bundle.label}{!!bundle.read_by_faculty && <><br /><span>Faculty have read {
      quoted === 1 ? 'the library text' : `${bundle.read_by_faculty} of the ${quoted} library texts`} quoted here.</span></>}</p>
    <p className="small muted">If a line looks wrong, do not rely on it. Tell your assistant what is wrong and ask it to
      build this bundle again. Do the same for a word the voices say wrong. If the mistake is in a library text, your
      assistant can send your director a note about that text, without your name, question or notes.</p>
    <article className="card pilot-passage">
      <h3>Explanation</h3>
      <ol className="list pilot-statements">
        {bundle.explanation.map((line, index) => <li key={index}>
          <p>{line.text}</p>
          {line.source ? <details className="pilot-details">
            <summary>From {line.source}</summary>
            <blockquote>{line.quote}</blockquote>
          </details> : <Own />}
        </li>)}
      </ol>
      {bundle.abbreviations.length > 0 && <>
        <h4>Abbreviations</h4>
        <dl className="pilot-abbreviations small">
          {bundle.abbreviations.map(({ short, full }) => <div key={short}><dt>{short}</dt><dd>{full}</dd></div>)}
        </dl>
      </>}
    </article>
    <section className="card">
      <h3>Flashcards</h3>
      <ul className="list">
        {bundle.flashcards.map((card, index) => <li key={index}>
          <details className="pilot-details">
            <summary>{card.front}</summary>
            <p>{card.back}</p>
            {card.beyond && <Own />}
          </details>
        </li>)}
      </ul>
    </section>
    {/* A bundle that was built again has other questions and another recording. */}
    {!!bundle.questions && <Questions key={bundle.built_at} flag={flag.id} />}
    <section className="card">
      <h3>Podcast · about {bundle.podcast.minutes} minutes</h3>
      <Listen key={bundle.built_at} flag={flag} audio={bundle.podcast.audio} />
      <details className="pilot-details">
        <summary>Read the script</summary>
        {bundle.podcast.script.map((line, index) => <p key={index}>
          <strong>Host {line.speaker}</strong> {line.text} {line.beyond && <Own />}
        </p>)}
      </details>
      {bundle.podcast.audio !== 'unavailable' && <p className="small muted">Two computer voices on the program’s server
        read the script. They can misread a word or a number, so confirm any dose in writing.{bundle.podcast.script.some((line) => line.beyond) &&
        ' The script marks each line that comes from your assistant and not from your program’s library. The recording does not say so.'}</p>}
    </section>
  </>
}

/** One question with its study bundle. That of a cleared gap is there to read and nothing more. */
function Reading({ gap, back, cleared, settings }: Leaving & { gap: PastGap }) {
  // Start each question at the top, even when it was reopened from far down the archive.
  // Keep the reader's place on checks and while the podcast plays.
  useEffect(() => { if (window.scrollY) window.scrollTo({ top: 0 }) }, [gap.id])
  // With each look comes the question, too. A chat or another tab may have reworded, cleared or deleted it.
  const { value, result, pending, reload } = useKept(() => Promise.all([pilot.flag(gap.id), pilot.bundle(gap.id)]), [gap.id])
  const [flag, bundle]: [PastGap, Bundle?] = value ?? [gap]
  const state = result.state === 'failed' && result.error.code === 'not_found' ? 'deleted' : flag.status === 'open' ? 'open' : 'cleared'
  const finished = bundle?.status === 'ready' && bundle.podcast.audio !== 'preparing'
  const requested = bundle?.status === 'none' && flag.bundle_request ? requestTitle(flag.bundle_request) : null
  useLookAgain(reload, finished || state !== 'open' ? NOTICE_CHANGE_MS : CHECK_AGAIN_MS)
  const action = useAction(reload)
  const heading = useFocus<HTMLHeadingElement>()
  // The buttons of an open question go with it. Whoever stood on one goes on at the top.
  useEffect(() => {
    if (state !== 'open' && document.activeElement === document.body) heading.current?.focus({ preventScroll: true })
  }, [state, heading])
  return <div className="stack">
    <section className="card">
      <div className="pilot-heading">
        <h3 ref={heading} tabIndex={-1}>{flag.topic || 'Your question'}</h3>
        <button className="button small ghost" onClick={() => back(state === 'cleared')} disabled={action.busy}>
          {state === 'cleared' ? 'Back' : 'Back to questions'}</button>
      </div>
      {flag.text && <p className="pilot-question">{flag.text}</p>}
      <p role="status" className={state === 'open' ? 'visually-hidden' : 'muted small'}>
        {state !== 'open' ? closed[state] : requested ?? (bundle && announced(bundle))}</p>
      {state === 'open' && <button className="button small" disabled={action.busy} onClick={reload}>Check for a study bundle</button>}
    </section>
    {state !== 'deleted' && pending}
    {bundle && (bundle.status === 'ready' ? <Ready flag={flag} bundle={bundle} /> : <section className="card">
      {state === 'open' ? <>
        <h3>{requested ?? waiting[bundle.status].title}</h3>
        {!requested && <p>{waiting[bundle.status].text}</p>}
        {flag.bundle_request && <ContinueBundle key={flag.bundle_request.ticket} request={flag.bundle_request} />}
        {bundle.status === 'none' && !inChat() &&
          <button className="button small ghost" onClick={settings}>How to connect an assistant</button>}
      </> : <p>{bundle.status === 'outdated' ? 'A source changed, so this study bundle is no longer shown.'
        : 'There is no study bundle to read for this gap.'}</p>}
    </section>)}
    {state === 'open' && <>
      <div className="actions">
        <button className={bundle?.status === 'ready' ? 'button primary' : 'button'} disabled={action.busy}
          onClick={() => void action.run(() => pilot.clearGap(gap.id), done => cleared(done.reviewed_at !== null))}>Clear this gap</button>
      </div>
      {action.alert}
      <p className="muted small">Only you decide when to clear this gap. Nothing here is graded. To build a bundle, your
        assistant reads library texts, your learning notes and the topics or first words of your other flags, so all of
        these enter your assistant conversation. It is told to search the web with general medical words only. If it finds
        a library text out of date, your director sees a note about that text, without your name, question or notes. While
        few residents are enrolled, your director may still guess who it came from. Nothing else from a bundle leaves this
        workspace.</p>
    </>}
  </div>
}

/** The ways out of a question. The list of open questions has no cleared one, so from there it goes back to the map. */
interface Leaving { back: (cleared: boolean) => void; cleared: (read: boolean) => void; settings: () => void }

export function Tutor({ selected, past, back, cleared, settings, ...actions }: FlagActions & Leaving & {
  selected: Flag | null; past: PastGap | null
}) {
  const gap = past ?? selected
  return <div className="stack">
    <div className="pilot-heading"><h2>Tutor</h2></div>
    {gap ? <Reading key={gap.id} gap={gap} back={back} cleared={cleared} settings={settings} /> : <>
      <OpenFlags {...actions} title="Choose a question to review" />
      <section className="card">
        <h3>How a study bundle is made</h3>
        <p>Each flagged gap gets an explanation, flashcards and a podcast you can listen to, written for you by your
          assistant. It reads your program’s library first and then looks up current guidance.</p>
        <p className="small muted">Saving a flag requests its bundle. It is checked a second time
          before it appears here. Each line shows whether it quotes the library or comes from your assistant. It is
          machine written and not reviewed by faculty.</p>
      </section>
    </>}
  </div>
}
