/** Hosted curriculum and private learning. Site and role always come from the session. */
import { request } from './api'
import type { Flag, ReportArea } from './types'
import { update } from './normalize'

export interface Access {
  role: 'resident' | 'director'
  program: string
  access_ends_at: string | null
}

export interface Chunk { locator: string; body: string }
export interface Draft {
  title: string
  source_kind: 'guideline' | 'review' | 'note' | 'other'
  license: 'institution_owned' | 'open_license' | 'public_domain'
  attribution: string
  rights_confirmed: boolean
  replaces_id?: string
  chunks: Chunk[]
}

export interface Publication extends Pick<Draft, 'title' | 'license' | 'source_kind' | 'attribution'> {
  id: string
  status: 'active' | 'held' | 'superseded'
  revision: number
  version: number
  latest_version: number
  passage_count: number
  eligible_count: number
  study_area?: string | null
}

export type DocumentDetail = Publication & {
  chunks: Chunk[]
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
export interface Goal {
  id: string
  title: string
  origin: 'program' | 'resident'
  status: 'active' | 'paused' | 'completed'
  description: string
}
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
  outcome: string
}

/** The podcast read aloud: a file on the server, being made, or not possible there. */
export type Recording = 'ready' | 'preparing' | 'unavailable'
export type BundleStatus = 'none' | 'needs_check' | 'held' | 'outdated' | 'ready'
export interface OpenGap { flag: Flag; bundle: BundleStatus }
export type Bundle = { status: 'none' | 'needs_check' | 'held' | 'outdated' } | {
  status: 'ready'
  label: string
  explanation: { text: string; source: string | null; quote: string | null }[]
  abbreviations: { short: string; full: string }[]
  flashcards: { front: string; back: string; beyond?: true }[]
  podcast: { minutes: number; script: { speaker: 'A' | 'B'; text: string; beyond?: true }[]; audio: Recording }
}
export interface LearnerProfile { preferences: string; podcast_minutes: number }
interface Proposal { id: string; kind: 'addition' | 'correction'; body: string; beside: string | null }
export interface Proposals {
  waiting: (Proposal & { created_on: string; unsure: number })[]
  added: (Proposal & { decided_on: string; document_id: string; title: string; source_status: 'active' | 'held' | 'superseded' })[]
  counts: { waiting: number; added: number; rejected: number }  // The lists hold the latest 200.
}
export interface ReviewTopics { topics: string[]; shared: boolean; choices: string[]; demo: boolean }
export interface HeldMatches {
  items: { id: string; title: string; version: number; locator: string; chunk_index: number; excerpt: string }[]
  more: boolean
}
export interface StudyContext {
  sources: { document_id: string; title: string; version: number; chunk_index: number; locator: string }[]
}

function send<T>(path: string, data: unknown, method = 'POST') {
  return request<T>(path, { method, body: JSON.stringify(data) })
}

export const pilot = {
  access: () => request<Access>('/pilot/access'),
  gaps: (page: number) => request<{ items: OpenGap[]; more: boolean }>('/pilot/gaps?page=' + page),
  reviewTopics: () => request<ReviewTopics>('/pilot/review-topics'),
  shareTopic: (topic: string) => send<void>('/pilot/review-topics', { topic }),
  papers: () => request<unknown[]>('/literature/updates?limit=5').then(rows => rows.map(update)),
  sources: () => request<Publication[]>('/director/sources'),
  previewTopic: (terms: string) => send<StudyContext>('/director/study-context', { terms }),
  searchHeld: (terms: string) => send<HeldMatches>('/director/held-search', { terms }),
  source: (id: string) => request<DocumentDetail>('/director/sources/' + id),
  stage: (draft: Draft) => send<DocumentDetail>('/director/sources', draft),
  extract: (file: File) => {
    const body = new FormData()
    body.set('file', file)
    return request<{ chunks: Chunk[] }>('/director/extract', { method: 'POST', body })
  },
  change: (doc: Publication, status: 'active' | 'held', reviewConfirmed = false) =>
    send<DocumentDetail>('/director/sources/' + doc.id, {
      status, revision: doc.revision, review_confirmed: reviewConfirmed
    }, 'PATCH'),
  objectives: () => request<Objective[]>('/director/objectives'),
  addObjective: (title: string, terms: string) => send('/director/objectives', { title, terms }),
  retire: (id: string) => request<void>('/director/objectives/' + id, { method: 'DELETE' }),
  check: (terms: string) => send<Coverage>('/director/coverage', { terms }),
  checkExamples: (examples: ReferenceExample[]) =>
    send<{ results: ReferenceResult[] }>('/director/reference-check', { examples }),
  plan: () => request<{ title: string; items: Goal[] }>('/learning-plan'),
  addGoal: (title: string) => send<Goal>('/learning-plan/items', { title }),
  editGoal: (id: string, fields: Partial<Pick<Goal, 'status' | 'title'>>) =>
    send<Goal>('/learning-plan/items/' + id, fields, 'PATCH'),
  scores: () => request<Score[]>('/board-scores'),
  recordArea: (report: string, topic: string, standing: ReportArea['standing'], line: string) =>
    send('/pilot/report-areas', { report, topic, standing, line }),
  removeArea: (id: string) => request<void>('/pilot/report-areas/' + id, { method: 'DELETE' }),
  score: (data: Omit<Score, 'id'>) => send<Score>('/board-scores', data),
  events: () => request<LearningEvent[]>('/learning-events'),
  bundle: (id: string) => request<Bundle>('/flags/' + id + '/bundle'),
  podcast: (id: string) =>
    request<Blob>('/flags/' + id + '/bundle/podcast', { headers: { Accept: 'audio/mpeg' } }, (response) => response.blob()),
  clearGap: (id: string) => send<{ cleared: boolean }>('/flags/' + id + '/clear', {}),
  profile: () => request<LearnerProfile>('/learner-profile'),
  saveProfile: (preferences: string, podcast_minutes: number) =>
    send<LearnerProfile>('/learner-profile', { preferences, podcast_minutes }, 'PUT'),
  proposals: () => request<Proposals>('/director/proposals'),
  decideProposal: (id: string, action: 'stage' | 'dismiss') => send('/director/proposals/' + id, { action }),
  exportRecords: () => request<unknown>('/workspace/export'),
  removeWorkspace: (confirm: string) => send('/workspace', { confirm }, 'DELETE')
}
