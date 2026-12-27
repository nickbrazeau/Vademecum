import { useEffect, useId, useRef, useState } from 'react'
import { inChat } from '../lib/host'
import { pilot } from '../lib/pilot'
import { useAction, useKept } from './shared'

type Props = { capture: (text: string) => void }

function TopicDraw({ topics, capture }: Props & { topics: string[] }) {
  const [pick, setPick] = useState('')
  const draw = () => {
    const pool = topics.filter(topic => topic !== pick)
    setPick(pool[Math.floor(Math.random() * pool.length)] ?? topics[0]!)
  }
  return <>
    <div className="review-topic-list">
      {topics.map(topic => <button className="button small" key={topic}
        aria-pressed={topic === pick} onClick={() => setPick(topic)}>{topic}</button>)}
      {topics.length > 1 && <button className="button small ghost" onClick={draw}>
        {pick ? 'Draw another topic' : 'Surprise me'}
      </button>}
    </div>
    <div aria-live="polite">{pick && <div className="pilot-callout">
      <p>What would you like to look up about <strong>{pick}</strong>?</p>
      <button className="button small" onClick={() => capture(pick)}>Draft my question</button>
    </div>}</div>
  </>
}

function Board({ capture }: Props) {
  const { value, pending, reload } = useKept(pilot.reviewTopics)
  const [choice, choose] = useState('')
  const [example, showExample] = useState(false)
  const action = useAction(reload)
  // The form goes once its topic is shared, and the focus with it.
  const asked = useRef(false)
  const told = useRef<HTMLParagraphElement>(null)
  useEffect(() => { if (asked.current && document.activeElement === document.body) told.current?.focus() }, [value?.shared])
  if (!value) return pending
  const { topics, shared, choices, demo } = value
  return <div className="review-topic-board">
    {pending}
    {topics.length ? <>
      <p>Recent topics from your program</p>
      <TopicDraw topics={topics} capture={capture} />
    </> : <>
      <p>No topics to show yet. Small groups stay hidden.</p>
      {demo && <button className="button small ghost" aria-expanded={example}
        onClick={() => showExample(!example)}>{example ? 'Hide example' : 'Try a fictional example'}</button>}
      {demo && example && <>
        <p className="small muted">Sample topics only. No learner activity is shown.</p>
        <TopicDraw topics={['Clinical reasoning', 'Evidence appraisal', 'Medical education']} capture={capture} />
      </>}
    </>}
    <p className="small muted">Viewing shares nothing. Only broad topics appear, without names, questions, scores or rankings.</p>
    {shared ? <p ref={told} role="status" tabIndex={-1} className="small">You’ve contributed this week.</p> :
      choices.length ? <form className="review-topic-opt-in" onSubmit={e => {
        e.preventDefault()
        asked.current = true
        if (choice) void action.run(async () => {
          await pilot.shareTopic(choice)
          choose('')
          reload()
        })
      }}>
        <label className="field"><span>Share one topic you reviewed this week (optional)</span>
          <select required value={choice} onChange={e => choose(e.target.value)} disabled={action.busy}>
            <option value="">Choose a topic</option>
            {choices.map(topic => <option key={topic}>{topic}</option>)}
          </select>
        </label>
        <p className="small muted">Your choice adds to a group total. Once added, it can’t be withdrawn.</p>
        <button className="button small" disabled={!choice || action.busy}>Share my topic</button>
        {action.alert}
      </form> : <p className="small muted">After you clear a gap with its study bundle, you can choose a topic to share here.</p>}
    <details className="pilot-details">
      <summary>How group privacy works</summary>
      <p className="small">Each resident can contribute once per week. Results appear on Tuesday for the previous Monday to Sunday in UTC. At least 12 residents must take part, with at least five choosing the topic and five choosing something else.</p>
      <p className="small">The pilot keeps totals and a separate participation check in memory. Restarting the server clears both.</p>
    </details>
  </div>
}

export function ReviewTopics({ capture }: Props) {
  const [open, setOpen] = useState(false)
  const region = useId()
  if (inChat()) return null
  return <section className="review-topics">
    <button className="review-topics-toggle" aria-expanded={open} aria-controls={region} onClick={() => setOpen(!open)}>
      <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
        <path d="M5 21V4c5-4 9 4 15 0v10c-6 4-10-4-15 0" />
      </svg>
      <span>See what other learners are reviewing</span>
      <span aria-hidden="true">{open ? '−' : '+'}</span>
    </button>
    <div id={region} hidden={!open}>{open && <Board capture={capture} />}</div>
  </section>
}
