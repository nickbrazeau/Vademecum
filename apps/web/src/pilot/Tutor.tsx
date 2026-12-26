import { useEffect, useState } from 'react'
import { inChat } from '../lib/host'
import { pilot, type Bundle, type Recording } from '../lib/pilot'
import type { Flag } from '../lib/types'
import { useLoad } from '../lib/useLoad'
import { OpenFlags, type FlagActions } from './Today'
import { Pending, useAction } from './shared'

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

const CHECK_AGAIN_MS = 15_000

/** The recording. It is fetched when asked for, because a page's own requests carry its sign-in check. */
function Listen({ flag, audio, reload }: { flag: Flag; audio: Recording; reload: () => void }) {
  const [sound, setSound] = useState<string | null>(null)
  const action = useAction()
  const waiting = audio === 'preparing' && !inChat()
  useEffect(() => () => { if (sound) URL.revokeObjectURL(sound) }, [sound])
  useEffect(() => {
    if (!waiting) return
    const timer = window.setInterval(reload, CHECK_AGAIN_MS)
    return () => window.clearInterval(timer)
  }, [waiting, reload])

  if (audio === 'preparing') return <p role="status">The audio is being made. This takes a few minutes. You can read the script now.</p>
  if (audio === 'unavailable') return <p>There is no audio for this podcast. You can read the script.</p>
  if (inChat()) return <p>The audio is ready. Open Vademecum in your browser to listen.</p>
  return <>
    {sound ? <>
      <audio controls autoPlay src={sound} className="podcast-audio" aria-label="Podcast" />
      <p><a className="button small" href={sound} download={`${(flag.topic || 'Podcast').replace(/[^\w -]+/g, ' ').trim()}.mp3`}>Save the audio</a></p>
    </> : <button className="button small" disabled={action.busy}
      onClick={() => void action.run(async () => setSound(URL.createObjectURL(await pilot.podcast(flag.id))))}>
      {action.busy ? 'Loading…' : 'Listen'}
    </button>}
    {action.alert}
  </>
}

const Own = () => <span className="pilot-tag held">From your assistant</span>

function Ready({ flag, bundle, reload }: { flag: Flag; bundle: Extract<Bundle, { status: 'ready' }>; reload: () => void }) {
  return <>
    <p className="pilot-callout small" role="note">{bundle.label}</p>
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
    <section className="card">
      <h3>Podcast · about {bundle.podcast.minutes} minutes</h3>
      <Listen flag={flag} audio={bundle.podcast.audio} reload={reload} />
      <details className="pilot-details">
        <summary>Read the script</summary>
        {bundle.podcast.script.map((line, index) => <p key={index}>
          <strong>Host {line.speaker}</strong> {line.text} {line.beyond && <Own />}
        </p>)}
      </details>
      <p className="small muted">Two computer voices on the program’s server read the script. They can misread a word
        or a number, so confirm any dose in writing.{bundle.podcast.script.some((line) => line.beyond) &&
        ' The script marks each line that comes from your assistant and not from your program’s library. The recording does not say so.'}</p>
    </section>
  </>
}

function Reading({ flag, back, cleared }: { flag: Flag; back: () => void; cleared: () => void }) {
  const { result, reload } = useLoad(() => pilot.bundle(flag.id), [flag.id])
  const action = useAction()
  return <div className="stack">
    <section className="card">
      <div className="pilot-heading">
        <h3>{flag.topic || 'Your question'}</h3>
        <button className="button small ghost" onClick={back} disabled={action.busy}>Back to questions</button>
      </div>
      <p className="pilot-question">{flag.text}</p>
      <button className="button small" disabled={action.busy} onClick={reload}>Check for a study bundle</button>
    </section>
    {result.state !== 'ready' ? <Pending result={result} reload={reload} /> :
      result.value.status === 'ready' ? <Ready flag={flag} bundle={result.value} reload={reload} /> : <section className="card">
        <h3>{waiting[result.value.status].title}</h3>
        <p>{waiting[result.value.status].text}</p>
      </section>}
    <div className="actions">
      <button className="button primary" disabled={action.busy}
        onClick={() => void action.run(async () => { await pilot.clearGap(flag.id); cleared() })}>Clear this gap</button>
    </div>
    {action.alert}
    <p className="muted small">Only you can clear this gap. Nothing here is graded. To build a bundle, your assistant
      reads library texts and your learning notes, so both enter your assistant conversation. It is told to search the
      web with general medical words only. If it finds a library text out of date, your director sees a note about that
      text, without your name, question or notes. Nothing else from a bundle leaves this workspace.</p>
  </div>
}

export function Tutor({ selected, back, cleared, ...actions }: FlagActions & {
  selected: Flag | null; back: () => void; cleared: () => void
}) {
  return <div className="stack">
    <div className="pilot-heading"><h2>Tutor</h2></div>
    {selected ? <Reading key={selected.id} flag={selected} back={back} cleared={cleared} /> : <>
      <OpenFlags {...actions} title="Choose a question to review" />
      <section className="card">
        <h3>How a study bundle is made</h3>
        <p>Each flagged gap gets an explanation, flashcards and a podcast you can listen to, written for you by your
          assistant. It reads your program’s library first and then looks up current guidance.</p>
        <p className="small muted">Ask your assistant to build the bundle for a gap. It is checked a second time
          before it appears here. Each line shows whether it quotes the library or comes from your assistant. It is
          machine written and not reviewed by faculty.</p>
      </section>
    </>}
  </div>
}
