/** Hosted curriculum and private learning. Site and role always come from the session. */
import { request, type WhomToAsk } from './api'
import type { Flag, ReportArea } from './types'
import { flag, update } from './normalize'

export interface Access extends WhomToAsk {
  role: 'resident' | 'director'
  program: string
  /** The last full day of access, as YYYY-MM-DD. */
  last_day: string | null
  /** A resident whose access has ended may still download and delete their records, and nothing else. */
  ended: boolean
  /** Whether this server looks for papers, and whether the program uses the weekly topics. */
  literature: boolean
  review_topics: boolean
  /** For a director, how many notes about sources wait under New material. */
  waiting?: number
}

/** Where a contact leads, by the rules of the sign-in page. Null where it is only words. */
export function contactAddress(contact: string): string | null {
  if (/^[\w.+-]+@[\w-]+(\.[\w-]+)+$/.test(contact)) return 'mailto:' + contact
  if (/^\+?[\d ().-]{7,20}$/.test(contact)) return 'tel:' + contact.replace(/[^\d+]/g, '')
  return /^https:\/\/[\w.-]+(:\d+)?([/?#][^\s<>"'\\]*)?$/.test(contact) ? contact : null
}

// How the server marks a text on the way this program does something. The desk shows a tag instead.
const LOCAL = / · local practice$/i
export const isLocal = (title: string) => LOCAL.test(title)
export const plainTitle = (title: string) => title.replace(LOCAL, '')

export interface Chunk { locator: string; body: string }
type SourceKind = 'guideline' | 'review' | 'note' | 'other'
export interface Draft {
  title: string
  source_kind: SourceKind | 'local'  // The server keeps a local text as a note and marks its title.
  license: 'institution_owned' | 'open_license' | 'public_domain'
  attribution: string
  rights_confirmed: boolean
  replaces_id?: string
  chunks: Chunk[]
  again?: boolean  // The server said that this very text was removed for good, and it is to come back.
}

export interface Publication extends Pick<Draft, 'title' | 'license' | 'attribution'> {
  id: string
  source_kind: SourceKind
  status: 'active' | 'held' | 'superseded'
  revision: number
  version: number
  latest_version: number
  passage_count: number
  eligible_count: number
  study_area?: string | null
}

export type Verdict = 'sound' | 'small_fault' | 'serious_fault'
/** `reader` is empty once the name was removed. */
export interface Reading { reader: string; verdict: Verdict; note: string; read_at: string }
/** Sources drawn by chance. Once all were read, `at_most` is how many in 100 may have a serious fault. None if all in use were drawn. */
export interface Sample extends Record<Verdict, number> {
  drawn_at: string
  asked: number
  texts: number
  /** How many of them were removed for good since. They took their readings along. */
  removed?: number
  unread: { document_id: string; title: string }[]
  at_most: number | null
}

export type DocumentDetail = Publication & {
  chunks: Chunk[]
  reading?: Reading | null
  /** What else under this title is in use or on hold, the latest first. */
  versions?: { document_id: string; version: number; status: Publication['status']; same_words: boolean }[]
  /** Sent with this text wherever it goes, or `instead` of it when the text is a correction itself. The titles are of other sources. */
  corrections?: {
    instead: boolean
    items: { document_id: string; title: string; body: string; decided_on: string; also: string[] }[]
    sent_with: string[]
  }
  credits?: { chunk_index: number; paragraph: number; credit: string }[]
  note_reference_list?: boolean
  eligible: number[]
}
export interface Passage extends Chunk {
  id: string
  title: string
  version: number
  revision: number
  attribution: string
  matched: string[]
}

export type Match = 'all_terms' | 'partial' | 'none'
export interface ReferenceExample {
  question: string
  expected: { title: string; version: number; locator: string } | null
}
export interface ReferenceResult { rank: number | null; status: Match; truncated: boolean; passed: boolean }
export interface Coverage {
  terms: string[]
  truncated: boolean
  status: Match
  passages: Passage[]
}
export interface Objective {
  id: string
  title: string
  terms: string
  status: Match
  missing: string[]
}
/** What became of a pasted row, by its number. */
export interface ObjectiveAnswer { row: number; status: 'added' | 'already_there' | 'refused'; reason?: string }
export interface Goal {
  id: string
  title: string
  origin: 'program' | 'resident'
  status: 'active' | 'paused' | 'completed'
  description: string
  due_on: string | null
}
/** Only what was changed is sent. An empty date takes the date away. */
export type GoalChange = Partial<Pick<Goal, 'title' | 'status' | 'description' | 'due_on'>>
export interface Score {
  id: string
  exam_name: string
  score_label: string
  score_value: number | null
  taken_on: string | null
}
export interface LearningEvent {
  id: string
  flag_id: string
  created_at: string
  event_type: 'practice' | 'podcast' | 'review'
  outcome: string | null  // In a chat a practice question leaves it out.
}

/** The podcast read aloud: a file on the server, being made, or not possible there. */
export type Recording = 'ready' | 'preparing' | 'unavailable'
export type BundleStatus = 'none' | 'needs_check' | 'held' | 'outdated' | 'ready'
export interface OpenGap { flag: Flag; bundle: BundleStatus }
interface Statement { text: string; source: string | null; quote: string | null }
export type Bundle = { status: 'none' | 'needs_check' | 'held' | 'outdated' } | {
  status: 'ready'
  label: string
  explanation: Statement[]
  abbreviations: { short: string; full: string }[]
  flashcards: { front: string; back: string; beyond?: true }[]
  podcast: { minutes: number; script: { speaker: 'A' | 'B'; text: string; beyond?: true }[]; audio: Recording }
  built_at: string  // Another one for every bundle, also when the words are the same.
  read_by_faculty?: number  // So many of the library texts that the explanation quotes.
  questions?: number  // Only where the program has turned on practice questions.
}
/** A practice question. The best choice, the reasons and the statements come once the resident has chosen. */
export interface Practice {
  id: string
  stem: string
  lead_in: string
  choices: { letter: string; text: string; why?: string }[]
  chosen?: string
  answer?: string
  statements?: Statement[]
}
export interface LearnerProfile { preferences: string; podcast_minutes: number }
/** Where an assistant connects, and the ones this person has let in. */
export interface Assistants { address: string; items: { id: string; name: string; site: string; last_used: string }[] }
export interface Proposal {
  id: string
  kind: 'addition' | 'correction'
  body: string
  beside: { document_id: string; title: string; chunk_index: number | null } | null  // Older notes name no section.
}
export interface Proposals {
  waiting: (Proposal & { created_on: string; unsure: number })[]
  added: (Proposal & {
    status: 'accepted' | 'staged'; decided_on: string; document_id: string; title: string; source_status: Publication['status']
  })[]
  counts: { waiting: number; added: number; rejected: number }  // The lists hold the latest 200.
}
export interface ReviewTopics { topics: string[]; shared: boolean; choices: string[]; demo: boolean }
export interface HeldMatches {
  items: { id: string; title: string; version: number; locator: string; chunk_index: number; excerpt: string }[]
  more: boolean
}
/** A source that still has words of a text that was removed. */
export interface SameWords { document_id: string; title: string }
/** `held` sources go on hold, or went. The other two count titles on the list. */
export interface HeldList { held: number; already_held: number; not_found: string[] }
export interface StudyContext {
  sources: { document_id: string; title: string; version: number; chunk_index: number; locator: string }[]
}

function send<T>(path: string, data: unknown, method = 'POST') {
  return request<T>(path, { method, body: JSON.stringify(data) })
}

export const pilot = {
  access: () => request<Access>('/pilot/access'),
  gaps: (page: number) => request<{ items: OpenGap[]; more: boolean }>('/pilot/gaps?page=' + page),
  offerBundle: (ticket?: string) => send<{ ticket: string | null }>('/pilot/bundle-requests/offer', { ticket }),
  reviewTopics: () => request<ReviewTopics>('/pilot/review-topics'),
  shareTopic: (topic: string) => send<void>('/pilot/review-topics', { topic }),
  papers: () => request<unknown[]>('/literature/updates?limit=5').then(rows => rows.map(update)),
  sources: () => request<Publication[]>('/director/sources'),
  previewTopic: (terms: string) => send<StudyContext>('/director/study-context', { terms }),
  searchHeld: (terms: string) => send<HeldMatches>('/director/held-search', { terms }),
  source: (id: string) => request<DocumentDetail>('/director/sources/' + id),
  stage: (draft: Draft) => send<DocumentDetail>('/director/sources', draft),
  stageEntries: ({ source_kind, license, attribution, rights_confirmed }: Draft, rows: [string, string][]) =>
    send<DocumentDetail[]>('/director/sources/batch', {
      source_kind, license, attribution, rights_confirmed, rows: rows.map(([title, text]) => ({ title, text }))
    }),
  extract: (file: File) => {
    const body = new FormData()
    body.set('file', file)
    return request<{ chunks: Chunk[] }>('/director/extract', { method: 'POST', body })
  },
  change: (doc: Publication, status: 'active' | 'held', reviewConfirmed = false) =>
    send<DocumentDetail>('/director/sources/' + doc.id, {
      status, revision: doc.revision, review_confirmed: reviewConfirmed
    }, 'PATCH'),
  /** Every version, for good. */
  removeSource: (doc: Publication) =>
    send<{ still_under: SameWords[] }>('/director/sources/' + doc.id, { revision: doc.revision }, 'DELETE'),
  recordReading: (id: string, reading: Omit<Reading, 'read_at'>) =>
    send<DocumentDetail>('/director/sources/' + id + '/readings', reading),
  readers: () => request<string[]>('/director/readers'),
  /** Off every reading. */
  removeReader: (reader: string) => send<void>('/director/readers', { reader }, 'DELETE'),
  samples: () => request<Sample[]>('/director/readings'),
  drawSample: (texts: number) => send<Sample[]>('/director/readings/draw', { texts }),
  holdTitles: (titles: string[], confirmed: boolean) => send<HeldList>('/director/sources/hold', { titles, confirmed }),
  objectives: () => request<Objective[]>('/director/objectives'),
  addObjective: (title: string, terms: string) => send('/director/objectives', { title, terms }),
  addObjectives: (rows: [string, string][]) =>
    send<ObjectiveAnswer[]>('/director/objectives/batch', { rows: rows.map(([title, terms]) => ({ title, terms })) }),
  retire: (id: string) => request<void>('/director/objectives/' + id, { method: 'DELETE' }),
  check: (terms: string) => send<Coverage>('/director/coverage', { terms }),
  checkExamples: (examples: ReferenceExample[]) =>
    send<{ results: ReferenceResult[] }>('/director/reference-check', { examples }),
  plan: () => request<{ title: string; items: Goal[] }>('/learning-plan'),
  addGoal: (title: string) => send<Goal>('/learning-plan/items', { title }),
  editGoal: (id: string, fields: GoalChange) => send<Goal>('/learning-plan/items/' + id, fields, 'PATCH'),
  removeGoal: (id: string) => request<void>('/learning-plan/items/' + id, { method: 'DELETE' }),
  scores: () => request<Score[]>('/board-scores'),
  recordArea: (report: string, topic: string, standing: ReportArea['standing'], line: string) =>
    send('/pilot/report-areas', { report, topic, standing, line }),
  removeArea: (id: string) => request<void>('/pilot/report-areas/' + id, { method: 'DELETE' }),
  score: (data: Omit<Score, 'id'>) => send<Score>('/board-scores', data),
  removeScore: (id: string) => request<void>('/board-scores/' + id, { method: 'DELETE' }),
  events: () => request<LearningEvent[]>('/learning-events'),
  flag: (id: string) => request<unknown>('/flags/' + id).then(flag),
  bundle: (id: string) => request<Bundle>('/flags/' + id + '/bundle'),
  podcast: (id: string) =>
    request<Blob>('/flags/' + id + '/bundle/podcast', { headers: { Accept: 'audio/mpeg' } }, (response) => response.blob()),
  questions: (id: string) => request<{ note: string; questions: Practice[] }>('/flags/' + id + '/bundle/questions'),
  choose: (id: string, question: string, letter: string) => send<Practice>('/flags/' + id + '/bundle/questions/' + question, { letter }),
  /** The receipt. It has no date when there was no finished bundle to read. */
  clearGap: (id: string) => send<{ reviewed_at: string | null }>('/flags/' + id + '/clear', {}),
  profile: () => request<LearnerProfile>('/learner-profile'),
  /** Only what was changed is sent. `replaces` are the notes that were shown: others are not replaced unseen. */
  saveProfile: (change: Partial<LearnerProfile> & { replaces?: string }) => send<LearnerProfile>('/learner-profile', change, 'PUT'),
  assistants: () => request<Assistants>('/assistants'),
  endAssistant: (id: string) => request<void>('/assistants/' + id, { method: 'DELETE' }),
  changePassphrase: (form: HTMLFormElement) => request<void>('/passphrase', { method: 'PUT', body: new FormData(form) }),
  endBrowsers: () => request<void>('/browsers', { method: 'DELETE' }),
  proposals: () => request<Proposals>('/director/proposals'),
  decideProposal: (id: string, action: 'stage' | 'dismiss') => send('/director/proposals/' + id, { action }),
  exportRecords: () => request<unknown>('/workspace/export'),
  recordsPage: () => request<Blob>('/workspace/export?format=page', {}, response => response.blob()),
  removeWorkspace: (confirm: string) => send('/workspace', { confirm }, 'DELETE')
}
