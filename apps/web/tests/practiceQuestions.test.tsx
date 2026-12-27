/** Practice questions on a finished bundle (ADR 0052): the resident's side of them, on, off and in a chat. */
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { App } from '../src/App'
import { momentLabel } from '../src/lib/format'
import { resetHost } from '../src/lib/host'
import { EMPTY_MAP, FLAG, READ, READY, Refusal, comeBack, hostedServer, insideChat, watchMoves } from './hostedServer'

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  resetHost()
})

const BUNDLE = '/api/flags/kgf_one/bundle'
const QUESTIONS = BUNDLE + '/questions'
const NOTE = 'Invented patients. Written by your assistant, not reviewed by faculty.'
const texts = ['Inhaled albuterol', 'Intramuscular epinephrine', 'Intravenous diphenhydramine', 'Intravenous famotidine', 'Oral prednisone']
const reasons = [
  'It leaves the shock untreated.', 'Epinephrine comes first.', 'It does not treat shock.', 'It relieves itching only.', 'It acts too slowly.']
const letters = [...'ABCDE']
const first = {
  id: 'question_1', stem: 'A 34-year-old woman has hives and shock\nafter a bee sting.', lead_in: 'Which treatment comes first?',
  choices: letters.map((letter, index) => ({ letter, text: texts[index]! }))
}
const second = { ...first, id: 'question_2', stem: 'A 52-year-old man still wheezes 10 minutes later.', lead_in: 'What is the best next step?' }
/** What the server returns once a letter was chosen. */
const opened = (question: typeof first, chosen: string) => ({
  ...question, chosen, answer: 'B', choices: question.choices.map((choice, index) => ({ ...choice, why: reasons[index]! })),
  statements: [READY.explanation[0], { text: 'Watch the patient for at least 6 hours.', source: null, quote: null }]
})
const asked = (...questions: object[]) => ({ [BUNDLE]: { ...READY, questions: questions.length }, [QUESTIONS]: { note: NOTE, questions } })
/** What was sent to the server with a body. */
const sent = () => vi.mocked(fetch).mock.calls.flatMap(([url, init]) => init?.body ? [[init.method, url, JSON.parse(String(init.body))]] : [])

async function openQuestion(user = userEvent.setup()) {
  render(<App />)
  await user.click(await screen.findByRole('button', { name: FLAG.text }))
  await screen.findByRole('heading', { name: 'Explanation' })
  return user
}
const card = async () => (await screen.findByRole('heading', { name: 'Practice questions' })).closest('section')!

it('leaves no trace while they are off', async () => {
  const server = hostedServer()
  await openQuestion()
  expect(document.body).not.toHaveTextContent(/practice question|invented patient/i)
  expect(server.calls.filter(call => call.includes('questions'))).toEqual([])
})

it('shows each question between the cards and the podcast, without its answer', async () => {
  hostedServer(asked(first, second))
  await openQuestion()
  const questions = await card()
  expect(await within(questions).findByRole('note')).toHaveTextContent(NOTE)
  expect(questions).toHaveTextContent('Your first choice counts. It is no grade, it changes no gap, and Vademecum shows it to ' +
    'neither your assistant nor your director. The conversation in which your assistant wrote these questions holds the answers. ' +
    'If an answer looks wrong, do not rely on it, and ask your assistant to build this bundle again.')
  expect(screen.getAllByRole('heading', { level: 3 }).map(heading => heading.textContent)).toEqual([
    'Anaphylaxis', 'Explanation', 'Flashcards', 'Practice questions', 'Podcast · about 5 minutes'])
  expect(within(questions).getAllByRole('heading', { level: 4 }).map(heading => heading.textContent)).toEqual(['Question 1 of 2', 'Question 2 of 2'])
  const group = within(questions).getByRole('group', { name: 'Which treatment comes first?' })
  expect(within(group).getAllByRole('radio').map(radio => radio.closest('label')!.textContent)).toEqual(
    texts.map((text, index) => letters[index] + text))
  expect(questions).not.toHaveTextContent(/best choice|your choice|epinephrine comes first/i)
  expect(within(questions).getByRole('button', { name: 'Answer: Question 1 of 2' })).toBeDisabled()
  expect(document.querySelector('main [role="status"]')).toHaveTextContent(/It has practice questions\.$/)
})

it('is answered by keyboard, and goes on at the result, which says in words what was best', async () => {
  const server = hostedServer({ ...asked(first, second), [`POST ${QUESTIONS}/question_1`]: opened(first, 'C') })
  const user = await openQuestion()
  const questions = await card()
  const group = await within(questions).findByRole('group', { name: 'Which treatment comes first?' })
  act(() => within(group).getAllByRole('radio')[0]!.focus())
  await user.keyboard('[ArrowDown][ArrowDown]')
  expect(within(group).getByRole('radio', { name: /^C/ })).toBeChecked()
  expect(sent()).toEqual([])  // Moving through the choices is not answering.
  await user.tab()
  expect(within(questions).getByRole('button', { name: 'Answer: Question 1 of 2' })).toHaveFocus()
  await user.keyboard('[Enter]')
  const result = await within(questions).findByText(/^You chose C\./)
  expect(result).toHaveFocus()
  expect(result).toHaveTextContent('You chose C. That is not the best choice. The best choice is B: Intramuscular epinephrine')
  expect(result.previousElementSibling).toHaveTextContent(first.lead_in)
  expect(sent()).toEqual([['POST', `${QUESTIONS}/question_1`, { letter: 'C' }]])

  const answered = result.closest('li')!
  expect(within(answered).queryByRole('radio')).toBeNull()
  expect(texts.map(text => within(answered).getByText(text).closest('li')!.textContent)).toEqual([
    'A Inhaled albuterolIt leaves the shock untreated.', 'B Intramuscular epinephrineBest choiceEpinephrine comes first.',
    'C Intravenous diphenhydramineYour choiceIt does not treat shock.', 'D Intravenous famotidineIt relieves itching only.',
    'E Oral prednisoneIt acts too slowly.'])
  await user.click(within(answered).getByText('From Anaphylaxis'))
  expect(within(answered).getByText('Epinephrine is the first treatment.')).toBeVisible()
  expect(within(answered).getByText('Watch the patient for at least 6 hours.').closest('li')).toHaveTextContent('From your assistant')
  // The other one waits, and nothing is counted.
  expect(within(questions).getByRole('group', { name: 'What is the best next step?' })).toBeVisible()
  expect(questions).not.toHaveTextContent(/%|score|streak|\d (?:of \d )?(?:right|correct)/i)
  expect(server.calls.filter(call => call === QUESTIONS)).toHaveLength(1)
})

it('says when the choice was the best one', async () => {
  hostedServer({ ...asked(first), [`POST ${QUESTIONS}/question_1`]: opened(first, 'B') })
  const user = await openQuestion()
  await user.click(await screen.findByRole('radio', { name: /^B/ }))
  await user.click(screen.getByRole('button', { name: 'Answer: Question 1 of 1' }))
  expect(await screen.findByText(/^Right\./)).toHaveTextContent('Right. The best choice is B: Intramuscular epinephrine')
  expect(screen.getByText('Best choice').closest('li')).toHaveTextContent(/Your choice/)
})

it('shows an earlier answer when the bundle is opened again, and does not jump to it', async () => {
  hostedServer(asked(opened(first, 'A'), second))
  await openQuestion()
  expect(await screen.findByText(/^You chose A\./)).toBeVisible()
  expect(screen.getByRole('heading', { name: 'Anaphylaxis' })).toHaveFocus()
  expect(screen.getAllByRole('button', { name: /^Answer/ })).toHaveLength(1)
})

it('keeps the choice when the server does not answer, and says why when the question is gone', async () => {
  const send = `POST ${QUESTIONS}/question_1`
  const server = hostedServer({ ...asked(first), [send]: 502 })
  const user = await openQuestion()
  await user.click(await screen.findByRole('radio', { name: /^A/ }))
  await user.click(screen.getByRole('button', { name: /^Answer/ }))
  expect(await screen.findByRole('alert')).toHaveTextContent(/^Vademecum is not answering right now\./)
  expect(screen.getByRole('radio', { name: /^A/ })).toBeChecked()
  const why = 'Your program changed, corrected or withdrew a source, so these questions are no longer shown. '
    + 'Ask your assistant to build the bundle again.'
  server.answers[send] = new Refusal(409, why, 'material_changed')
  await user.click(screen.getByRole('button', { name: /^Answer/ }))
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(why))
  expect(document.body).not.toHaveTextContent(/best choice/i)
})

it('notices questions that are written while the bundle is open, and those of a newer bundle', async () => {
  const server = hostedServer({ [BUNDLE]: { ...READY, questions: 0 } })
  vi.useFakeTimers({ shouldAdvanceTime: true })
  const user = await openQuestion(userEvent.setup({ advanceTimers: vi.advanceTimersByTime }))
  expect(screen.queryByRole('heading', { name: 'Practice questions' })).toBeNull()
  Object.assign(server.answers, asked(first))
  await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
  expect(await screen.findByText(/hives and shock/)).toBeVisible()
  await user.click(screen.getByRole('radio', { name: /^A/ }))
  await comeBack()
  expect(screen.getByRole('radio', { name: /^A/ })).toBeChecked()  // A look that finds nothing new leaves the choice.
  // Only a question was wrong, so the explanation of the newer bundle is the same.
  Object.assign(server.answers, asked(second))
  Object.assign(server.answers[BUNDLE] as object, { built_at: '2026-12-24T09:00:00.000Z' })
  await comeBack()
  expect(await screen.findByText(second.stem)).toBeVisible()
  expect(screen.queryByText(/hives and shock/)).toBeNull()
})

it('sends a chat to the browser desk, and asks for no question there', async () => {
  const server = hostedServer(asked(first, second))
  const { opened: result } = insideChat(server)
  await openQuestion()
  const questions = await card()
  result({ app: 'vademecum', view: 'tutor', in_browser: 'https://desk.example' })
  await waitFor(() => expect(screen.queryByRole('heading', { name: 'Practice questions' })).toBeNull())  // The card opens another page.
  expect(questions).toHaveTextContent(/^Practice questionsOpen Vademecum in your browser to answer the practice questions on this topic\./)
  expect(server.calls).not.toContain(QUESTIONS)
})

it('is there for a cleared gap as well', async () => {
  watchMoves('/map')
  const cleared = { ...FLAG, status: 'addressed' }
  hostedServer({ ...EMPTY_MAP, ...asked(first), '/api/flags': [cleared], '/api/flags/kgf_one': cleared, '/api/learning-events': [READ] })
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByRole('button', { name: /^Read again/ }))
  expect(await screen.findByRole('group', { name: 'Which treatment comes first?' })).toBeVisible()
})

it.each([['incorrect', 'Practice question answered · incorrect · '], [null, 'Practice question answered · ']])(
  'keeps one line in the learning history (%s)', async (outcome, line) => {
    watchMoves('/map')
    const event = { id: 'evt_1', flag_id: FLAG.id, event_type: 'practice', outcome, created_at: FLAG.created_at }
    hostedServer({ ...EMPTY_MAP, '/api/flags': [FLAG], '/api/learning-events': [event] })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByText('Learning history'))
    expect(screen.getByText(line + momentLabel(FLAG.created_at))).toBeVisible()
  })
