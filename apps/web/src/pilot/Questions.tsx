import { useEffect, useRef, useState } from 'react'
import { inChat } from '../lib/host'
import { pilot, type Practice } from '../lib/pilot'
import { InBrowser, useAction, useKept } from './shared'

/** Every choice with its reason, and the statements of the bundle behind them. */
function Reasons({ question }: { question: Practice }) {
  return <>
    <ul className="list">
      {question.choices.map(({ letter, text, why }) => <li key={letter}>
        <div className="pilot-row">
          <span><strong>{letter}</strong> {text}</span>
          {letter === question.answer && <span className="pilot-tag active">Best choice</span>}
          {letter === question.chosen && <span className={letter === question.answer ? 'pilot-tag' : 'pilot-tag held'}>Your choice</span>}
        </div>
        <p className="small">{why}</p>
      </li>)}
    </ul>
    <p className="small muted">The question rests on these statements of the explanation:</p>
    <ul className="list">
      {question.statements?.map((line, index) => <li key={index}>
        <p>{line.text}</p>
        {line.source ? <details className="pilot-details">
          <summary>From {line.source}</summary>
          <blockquote>{line.quote}</blockquote>
        </details> : <span className="pilot-tag held">From your assistant</span>}
      </li>)}
    </ul>
  </>
}

function Question({ flag, title, asked }: { flag: string; title: string; asked: Practice }) {
  const [question, setQuestion] = useState(asked)
  const [choice, setChoice] = useState('')
  const action = useAction()
  const result = useRef<HTMLParagraphElement>(null)
  // The button that was pressed is gone, so the result takes the focus and a screen reader says it.
  useEffect(() => { if (choice) result.current?.focus() }, [choice, question])
  const best = question.choices.find(({ letter }) => letter === question.answer)
  return <li>
    <h4>{title}</h4>
    <p className="board-stem">{question.stem}</p>
    {best ? <>
      <p>{question.lead_in}</p>
      <p ref={result} tabIndex={-1} className="pilot-callout">
        {question.chosen === best.letter ? 'Right.' : `You chose ${question.chosen}. That is not the best choice.`} The best
        choice is {best.letter}: {best.text}
      </p>
      <Reasons question={question} />
    </> : <form onSubmit={event => {
      event.preventDefault()
      void action.run(async () => setQuestion(await pilot.choose(flag, question.id, choice)))
    }}>
      <fieldset className="board-options" disabled={action.busy}>
        <legend>{question.lead_in}</legend>
        {question.choices.map(({ letter, text }) => <label key={letter} className={'board-option' + (choice === letter ? ' chosen' : '')}>
          <input type="radio" name={question.id} value={letter} checked={choice === letter} onChange={() => setChoice(letter)} />
          <span className="board-letter">{letter}</span>
          <span>{text}</span>
        </label>)}
      </fieldset>
      <button className="button small" aria-label={`Answer: ${title}`} disabled={action.busy || !choice}>Answer</button>
      {action.alert}
    </form>}
  </li>
}

function Asked({ flag }: { flag: string }) {
  const { value, pending } = useKept(() => pilot.questions(flag), [flag])
  return <section className="card pilot-passage">
    <h3>Practice questions</h3>
    {pending}
    {value && <>
      <p className="pilot-callout small" role="note">{value.note}</p>
      <p className="small muted">Your first choice counts. It is no grade, it changes no gap, and Vademecum shows it to neither
        your assistant nor your director. The conversation in which your assistant wrote these questions holds the answers.
        If an answer looks wrong, do not rely on it, and ask your assistant to build this bundle again.</p>
      <ol className="list">
        {value.questions.map((question, index) =>
          <Question key={question.id} flag={flag} asked={question} title={`Question ${index + 1} of ${value.questions.length}`} />)}
      </ol>
    </>}
  </section>
}

/** Practice questions on a finished bundle (ADR 0052). In a chat the answers would stay in the conversation. */
export function Questions({ flag }: { flag: string }) {
  if (!inChat()) return <Asked flag={flag} />
  return <section className="card">
    <h3>Practice questions</h3>
    <InBrowser>Open Vademecum in your browser to answer the practice questions on this topic.</InBrowser>
  </section>
}
