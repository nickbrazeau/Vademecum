/**
 * The only thing in this app that talks to anything.
 *
 * Every request is same-origin, relative, and `cache: 'no-store'`: private
 * content must not sit in the HTTP cache any more than it may sit in the
 * service worker's (ADR 0002). There is no second base URL and no API key. Two
 * of these routes do cause content to leave this Mac -- building learning
 * material and grading an answer -- and both are reached only from a button
 * the owner presses after being shown what would be sent.
 */

import type {
  Attempt,
  BuildPreview,
  BuildState,
  CheckReport,
  CoverSheet,
  DeviceLogin,
  Flag,
  FlagStatus,
  GradeResult,
  Health,
  ImprovementMap,
  LearningItem,
  LearningPoint,
  LiteratureSettings,
  LoginCancelled,
  ModelSeen,
  ConstructionProgress,
  ModelStatus,
  Pile,
  Run,
  SelfAssessedOutcome,
  Source,
  Tier,
  Topic,
  TutorNext,
  TutorQuestion,
  Update,
  UpdateState,
  UploadReport,
  WrittenFile,
  TopicSpecialty,
  MapPosition,
  ExamReport
} from './types'
import * as normalize from './normalize'
import { callTool, inChat } from './host'
import { unsaved } from './unsaved'

export const API_ROOT = '/api'

export interface FieldProblem {
  field: string
  problem: string
}

/** Why a call failed, in terms the interface can be honest about. */
export type FailureKind =
  | 'unreachable'
  /** 401: no app session. The gateway's sign-in page is the answer (ADR 0011). */
  | 'unauthenticated'
  | 'invalid'
  | 'not_found'
  /** 409: the thing you acted on is no longer what you saw. */
  | 'conflict'
  /** 503: the model could not be reached. Nothing was graded or built. */
  | 'unavailable'
  | 'server'

/** Whom to ask, as the program wrote it, and the https address of its terms. Null is what nobody has set. */
export interface WhomToAsk {
  contact: string | null
  terms: string | null
}

export class ApiError extends Error {
  readonly kind: FailureKind
  readonly status: number
  readonly code: string
  readonly fields: FieldProblem[]
  /** Comes with the refusal of someone whom the hosted desk does not let in. */
  readonly about: WhomToAsk

  constructor(
    kind: FailureKind,
    message: string,
    status = 0,
    fields: FieldProblem[] = [],
    code = '',
    about: Partial<WhomToAsk> = {}
  ) {
    super(message)
    this.name = 'ApiError'
    this.kind = kind
    this.status = status
    this.code = code
    this.fields = fields
    this.about = { contact: about.contact ?? null, terms: about.terms ?? null }
  }
}

/** Whatever went wrong, as something the interface can say out loud. */
export function asApiError(error: unknown): ApiError {
  return error instanceof ApiError
    ? error
    : new ApiError('server', 'Something went wrong on this machine.')
}

export const UNREACHABLE_MESSAGE =
  'Vademecum is not answering on Source. The request’s outcome could not be confirmed. Reconnect and check its status before trying again.'
/** The same inside a conversation, in the gateway's words. Whoever reads it there may have no Source. */
export const NO_ANSWER = 'Vademecum is not answering right now. Check what was saved, then try again in a few minutes.'

interface ErrorBody {
  error?: { code?: string; message?: string; fields?: FieldProblem[] } & Partial<WhomToAsk>
}

/** Where the gateway's sign-in lives. Only ever reached behind the gateway. */
export const LOGIN_PATH = '/login'

/** Tells the hosted frame that the sign-in has ended while something on the page would be lost. */
export const SIGNED_OUT = 'vademecum:signed-out'

function kindFor(status: number): FailureKind {
  if (status === 401) return 'unauthenticated'
  if (status === 404) return 'not_found'
  if (status === 409) return 'conflict'
  if (status === 503) return 'unavailable'
  if (status === 422 || status === 400) return 'invalid'
  return 'server'
}

export const IN_CHAT_FILES_MESSAGE =
  'In the conversation, files come in through your source folder on Source; ask the assistant to sync it.'
export const IN_CHAT_REMOVAL_MESSAGE =
  'Removing things is done in the browser dashboard, or by asking the assistant, which will confirm with you first.'

/** The host tool's reply: the API's status and body, or its refusal, as data. */
interface HostReply {
  ok: boolean
  status: number
  body?: unknown
  error?: { code?: string; message?: string; fields?: FieldProblem[] }
}

/**
 * Inside a conversation there is no network: the request becomes one call to
 * the server's `app_request` tool, which allows a fixed list of routes and
 * nothing else (ADR 0014). Uploads and removals are not on that list, and the
 * message says where they are done instead.
 */
async function requestThroughHost<T>(path: string, init: RequestInit): Promise<T> {
  const method = (init.method ?? 'GET').toUpperCase()
  if (init.body !== undefined && typeof init.body !== 'string') {
    throw new ApiError('invalid', IN_CHAT_FILES_MESSAGE)
  }
  if (method === 'DELETE') throw new ApiError('invalid', IN_CHAT_REMOVAL_MESSAGE)
  let result
  try {
    result = await callTool('app_request', {
      method,
      path: `${API_ROOT}${path}`,
      ...(typeof init.body === 'string' ? { body: JSON.parse(init.body) as unknown } : {})
    })
  } catch {
    throw new ApiError('unreachable', NO_ANSWER)
  }
  const reply = result.structuredContent as HostReply | undefined
  if (reply === undefined || typeof reply.ok !== 'boolean') {
    const text = result.content?.find((block) => block.type === 'text')?.text
    throw new ApiError(result.isError ? 'invalid' : 'server', text ?? NO_ANSWER)
  }
  if (!reply.ok) {
    throw new ApiError(
      reply.status === 0 ? 'unreachable' : kindFor(reply.status),
      reply.error?.message ?? NO_ANSWER,
      reply.status,
      reply.error?.fields ?? [],
      reply.error?.code ?? ''
    )
  }
  return reply.body as T
}

// In memory only. If a different login replaces this tab's cookie, the gateway
// refuses stale requests instead of applying the previous resident's edits.
let deskView: string | null = null

export async function request<T>(
  path: string, init: RequestInit = {}, read: (response: Response) => Promise<unknown> = (response) => response.json()
): Promise<T> {
  if (inChat()) return requestThroughHost<T>(path, init)
  let response: Response
  // Only a JSON string body gets a JSON content type; a FormData body has to
  // set its own multipart boundary.
  const isJsonBody = typeof init.body === 'string'
  try {
    response = await fetch(`${API_ROOT}${path}`, {
      ...init,
      // Same-origin only, and never stored by the browser.
      cache: 'no-store',
      credentials: 'same-origin',
      headers: {
        Accept: 'application/json',
        ...(deskView ? { 'X-Vademecum-View': deskView } : {}),
        ...(isJsonBody ? { 'Content-Type': 'application/json' } : {}),
        ...init.headers
      }
    })
  } catch {
    // A fetch that throws is a backend that is not there. Say that, rather
    // than showing something invented in its place.
    throw new ApiError('unreachable', UNREACHABLE_MESSAGE)
  }

  // The gateway says whose tab this is, also to someone who is not let in.
  const view = path === '/pilot/access' ? response.headers.get('X-Vademecum-View') : null
  if (view !== null) deskView = view

  if (!response.ok) {
    let body: ErrorBody = {}
    try {
      body = (await response.json()) as ErrorBody
    } catch {
      /* a non-JSON error body is still an error */
    }
    if (response.status === 401 && window.location.pathname !== LOGIN_PATH) {
      // Behind the gateway a 401 means the app session ended. The sign-in
      // page is a server-rendered page, so this is a navigation, not a route.
      // A hosted page with something unsaved stays, and its frame says why.
      if (deskView === null || !unsaved()) window.location.assign(LOGIN_PATH)
      else if (path !== '/pilot/access') window.dispatchEvent(new Event(SIGNED_OUT))
    }
    throw new ApiError(
      kindFor(response.status),
      body.error?.message ?? `The local service returned ${response.status}.`,
      response.status,
      body.error?.fields ?? [],
      body.error?.code ?? '',
      body.error
    )
  }

  // A reply that does not say it came from something in between, such as a web filter.
  if (path === '/pilot/access' && view === null) throw new ApiError('unreachable', UNREACHABLE_MESSAGE)
  if (response.status === 204) return undefined as T
  return (await read(response)) as T
}

function body(payload: unknown): RequestInit {
  return { body: JSON.stringify(payload) }
}

function query(params: Record<string, string | boolean | number | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) search.set(key, String(value))
  }
  const text = search.toString()
  return text === '' ? '' : `?${text}`
}

export const api = {
  health: () => request<Health>('/health'),

  today: () => request<CoverSheet>('/today').then(normalize.coverSheet),
  improvementMap: () => request<ImprovementMap>('/improvement-map').then(normalize.improvementMap),
  /** The owner's call on a topic's specialty; `null` clears it. */
  setTopicSpecialty: (topic: string, specialtyId: string | null) =>
    request<{ topic: string; specialty: TopicSpecialty | null }>('/improvement-map/topics/specialty', {
      method: 'PUT',
      ...body({ topic, specialty_id: specialtyId })
    }),
  /** Every node the graph drew, so the next open starts from the same picture. */
  saveMapPositions: (positions: MapPosition[]) =>
    request<{ saved: number }>('/improvement-map/positions', { method: 'PUT', ...body({ positions }) }),

  listPiles: () => request<Pile[]>('/piles').then(normalize.piles),
  createPile: (input: { title: string; tier: Tier; description?: string }) =>
    request<Pile>('/piles', { method: 'POST', ...body(input) }).then(normalize.pile),
  updatePile: (pileId: string, input: { title?: string; tier?: Tier; description?: string }) =>
    request<Pile>(`/piles/${pileId}`, { method: 'PATCH', ...body(input) }).then(normalize.pile),
  // May refuse with 409 `pile_in_use`.
  deletePile: (pileId: string, everything = false) =>
    request<void>(`/piles/${pileId}${everything ? '?everything=true' : ''}`, { method: 'DELETE' }),

  // The older plain-text notes. Unchanged.
  listItems: (pileId: string) => request<LearningItem[]>(`/piles/${pileId}/items`).then(normalize.items),
  createItem: (pileId: string, input: { title: string; body?: string; source?: string }) =>
    request<LearningItem>(`/piles/${pileId}/items`, { method: 'POST', ...body(input) }).then(normalize.item),
  deleteItem: (itemId: string) => request<void>(`/items/${itemId}`, { method: 'DELETE' }),

  // --- uploaded sources ---
  listSources: (pileId: string) => request<Source[]>(`/piles/${pileId}/sources`).then(normalize.sources),
  uploadSources: (pileId: string, files: File[], confidence: Tier) => {
    const form = new FormData()
    for (const file of files) form.append('files', file)
    form.append('confidence', confidence)
    return request<UploadReport>(`/piles/${pileId}/sources`, { method: 'POST', body: form }).then(normalize.uploadReport)
  },
  dropIntoFolder: (pile: string, confidence: Tier, files: File[]) => {
    const form = new FormData()
    form.append('pile', pile)
    form.append('confidence', confidence)
    for (const file of files) form.append('files', file)
    return request<{ folder: string; files: { filename: string; status: string; message?: string }[] }>('/sources/folder-drop', {
      method: 'POST',
      body: form
    })
  },
  updateSource: (sourceId: string, input: { confidence?: Tier; excluded?: boolean }) =>
    request<Source>(`/sources/${sourceId}`, { method: 'PATCH', ...body(input) }).then(normalize.source),
  // May refuse with 409 `source_in_use`.
  deleteSource: (sourceId: string) => request<void>(`/sources/${sourceId}`, { method: 'DELETE' }),

  // --- building learning material ---
  //
  // The preview is a read. Only `startBuild` transmits, and it can only be
  // called with a batch and selection the owner has already been shown.
  buildPreview: (pileId: string) => request<BuildPreview>(`/piles/${pileId}/build/preview`).then(normalize.buildPreview),
  startBuild: (pileId: string, input: { batch_id: string; selection_hash: string }) =>
    request<{ run: Run }>(`/piles/${pileId}/build`, { method: 'POST', ...body(input) }).then(normalize.startedRun),
  buildStatus: (pileId: string) => request<BuildState>(`/piles/${pileId}/build/status`).then(normalize.buildState),
  cancelBuild: (pileId: string) =>
    request(`/piles/${pileId}/build/cancel`, { method: 'POST' }).then(normalize.cancelResult),
  recheckPile: (pileId: string) =>
    request(`/piles/${pileId}/recheck`, { method: 'POST' }).then(normalize.recheckResult),

  // --- builds on a timer (ADR 0018) ---
  //
  // Setting `enabled` is a standing consent to what every run sends; the
  // disclosure comes back with the schedule and is shown before the switch.
  buildSchedule: () => request<unknown>('/build/schedule').then(normalize.buildSchedule),
  saveBuildSchedule: (input: { enabled: boolean; times: string[]; batches_per_run?: number; continuous?: boolean; pause_hours?: number }) =>
    request<unknown>('/build/schedule', { method: 'PUT', ...body(input) }).then(normalize.buildSchedule),
  /** Transmits, for every pile with unbuilt passages, exactly as Build would. */
  runBuildsNow: () => request<unknown>('/build/schedule/run', { method: 'POST' }).then(normalize.buildSchedule),

  // --- exam reports for the map (ADR 0020) ---
  listExamReports: () => request<unknown>('/improvement-map/reports').then((value) => (Array.isArray(value) ? (value as ExamReport[]) : [])),
  uploadExamReport: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<ExamReport>('/improvement-map/reports', { method: 'POST', body: form })
  },
  parseExamReport: (reportId: string) => request<ExamReport>(`/improvement-map/reports/${reportId}/parse`, { method: 'POST' }),
  deleteExamReport: (reportId: string) => request<void>(`/improvement-map/reports/${reportId}`, { method: 'DELETE' }),

  listPoints: (params: { pile_id?: string; held?: boolean } = {}) =>
    request<LearningPoint[]>(`/points${query(params)}`).then(normalize.points),

  // --- tutor ---
  /** Idempotent: refreshing the page gives back the same question. */
  tutorNext: () => request<TutorNext>('/tutor/next').then(normalize.tutorNext),
  tutorAdvance: (questionId: string) =>
    request<TutorNext>('/tutor/advance', { method: 'POST', ...body({ question_id: questionId }) }).then(normalize.tutorNext),
  /** Transmits: this question, its reference answer and rubric, this answer. */
  tutorGrade: (questionId: string, answer: string) =>
    request<GradeResult>('/tutor/grade', {
      method: 'POST',
      ...body({ question_id: questionId, answer })
    }).then(normalize.gradeResult),
  tutorReveal: (questionId: string) =>
    request<{ question: TutorQuestion }>('/tutor/reveal', {
      method: 'POST',
      ...body({ question_id: questionId })
    }).then(normalize.revealed),
  tutorSelfAssess: (questionId: string, answer: string, outcome: SelfAssessedOutcome) =>
    request<{ attempt: Attempt }>('/tutor/self-assess', {
      method: 'POST',
      ...body({ question_id: questionId, answer, outcome })
    }).then(normalize.recordedAttempt),

  // --- literature ---
  literatureTopics: () => request<Topic[]>('/literature/topics').then(normalize.topics),
  literatureSuggestions: () => request('/literature/suggestions').then(normalize.topicSuggestions),
  createLiteratureTopic: (input: { label: string; query: string }) =>
    request<Topic>('/literature/topics', { method: 'POST', ...body(input) }).then(normalize.topic),
  updateLiteratureTopic: (
    topicId: string,
    input: { label?: string; query?: string; enabled?: boolean }
  ) => request<Topic>(`/literature/topics/${topicId}`, { method: 'PATCH', ...body(input) }).then(normalize.topic),
  deleteLiteratureTopic: (topicId: string) =>
    request<void>(`/literature/topics/${topicId}`, { method: 'DELETE' }),
  /** Transmits: the topic words only. Never material, notes or answers. */
  literatureCheck: (topicId?: string) =>
    request<CheckReport>('/literature/check', {
      method: 'POST',
      ...body(topicId === undefined ? {} : { topic_id: topicId })
    }).then(normalize.checkReport),
  // --- notes (ADR 0032) ---
  notes: () => request<{ notes: unknown[] }>('/notes').then((data) => (data.notes ?? []).map(normalize.noteSummary)),
  note: (noteId: string) => request<unknown>(`/notes/${noteId}`).then(normalize.note),
  searchNotes: (words: string) =>
    request<{ notes: unknown[] }>(`/notes/search${query({ q: words })}`).then((data) => (data.notes ?? []).map(normalize.noteSummary)),
  createNote: (input: { title: string; parent_id?: string | null; notebook?: boolean; body_md?: string }) =>
    request<unknown>('/notes', { method: 'POST', ...body(input) }).then(normalize.note),
  changeNote: (noteId: string, input: { title?: string; body_md?: string; use_as_source?: boolean; parent_id?: string; position?: number }) =>
    request<unknown>(`/notes/${noteId}`, { method: 'PATCH', ...body(input) }).then(normalize.note),
  deleteNote: (noteId: string) => request<{ deleted: number }>(`/notes/${noteId}`, { method: 'DELETE' }),
  // --- pronunciations for the podcast (feedback of 10 October) ---
  pronunciations: () =>
    request<{ built_in: string[]; yours: Record<string, string>; learned?: Record<string, string>; can_hear: boolean }>('/podcasts/pronunciations'),
  savePronunciations: (entries: Record<string, string>) =>
    request<{ built_in: string[]; yours: Record<string, string>; can_hear: boolean }>('/podcasts/pronunciations', { method: 'PUT', ...body({ entries }) }),
  /** A word as the podcast will say it, with a spelling being tried: audio, from this Mac. */
  hearPronunciation: async (word: string, said: string): Promise<Blob> => {
    let response: Response
    try {
      response = await fetch(`${API_ROOT}/podcasts/pronunciations/hear`, {
        method: 'POST',
        cache: 'no-store',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ word, said })
      })
    } catch {
      throw new ApiError('unreachable', UNREACHABLE_MESSAGE)
    }
    if (!response.ok) {
      let message = `The local service returned ${response.status}.`
      try {
        message = ((await response.json()) as ErrorBody).error?.message ?? message
      } catch {
        /* not JSON */
      }
      throw new ApiError(kindFor(response.status), message, response.status)
    }
    return response.blob()
  },
  /** Thumbs on a paper: 1, -1, or 0 to clear (feedback of 10 October). */
  rateUpdate: (updateId: string, rating: number) =>
    request<{ rating: number }>(`/literature/updates/${updateId}/rating`, { method: 'PUT', ...body({ rating }) }),
  /** Next article: the best unread paper not already shown; more are fetched when few remain. */
  nextUpdate: (exclude: string[]) =>
    request<{ update: unknown; fetching: boolean }>(`/literature/updates/next${query({ exclude: exclude.join(',') || undefined })}`).then((data) => ({
      update: data.update ? normalize.update(data.update) : null,
      fetching: data.fetching === true
    })),
  setUpdateState: (updateId: string, state: UpdateState) =>
    request<Update>(`/literature/updates/${updateId}`, { method: 'PATCH', ...body({ state }) }).then(normalize.update),
  literatureSettings: () => request<LiteratureSettings>('/literature/settings').then(normalize.literatureSettings),
  saveLiteratureSettings: (input: {
    weekly_enabled?: boolean
    interval_hours?: number
    preferred_journals?: string[]
    guidelines_first?: boolean
  }) => request<LiteratureSettings>('/literature/settings', { method: 'PUT', ...body(input) }).then(normalize.literatureSettings),

  listFlags: (status?: FlagStatus) =>
    request<Flag[]>(status === undefined ? '/flags' : `/flags?status=${status}`).then(normalize.flags),
  createFlag: (input: { text: string; topic?: string }) =>
    request<Flag>('/flags', { method: 'POST', ...body(input) }).then(normalize.flag),
  updateFlag: (flagId: string, input: { status?: FlagStatus; topic?: string; text?: string }) =>
    request<Flag>(`/flags/${flagId}`, { method: 'PATCH', ...body(input) }).then(normalize.flag),
  deleteFlag: (flagId: string) => request<void>(`/flags/${flagId}`, { method: 'DELETE' }),
  /** Transmits: the unfiled flags' text, once, to the Mac's model connection (ADR 0021). */
  fileFlags: () => request<{ started: boolean }>('/flags/file', { method: 'POST' }),

  // The encyclopedia and the board bank (ADR 0023). Reading and answering are
  // local; Compile now starts the two model turns the page's disclosure names.
  encyclopediaList: (q?: string) => request<unknown>(`/encyclopedia${query({ q })}`).then(normalize.encyclopediaList),
  construction: () => request<ConstructionProgress>('/construction'),
  deletePage: (entryId: string) => request<{ deleted: { topic: string; title: string } }>(`/encyclopedia/${entryId}`, { method: 'DELETE' }),
  deletedPages: () => request<{ deleted: { topic: string; title: string; deleted_at: string }[] }>('/encyclopedia/deleted'),
  restorePage: (topic: string) => request<{ restored: boolean }>('/encyclopedia/deleted/restore', { method: 'POST', ...body({ topic }) }),
  revealPageFile: (entryId: string, openIt = false) =>
    request<{ path: string }>(`/encyclopedia/${entryId}/reveal${openIt ? '?open_it=true' : ''}`, { method: 'POST' }),
  encyclopediaPage: (options: { random?: boolean; not_id?: string } = {}) =>
    request<unknown>(`/encyclopedia/page${query(options)}`).then(normalize.encyclopediaPage),
  encyclopediaEntry: (entryId: string) => request<unknown>(`/encyclopedia/${entryId}`).then(normalize.encyclopediaEntry),
  compileEncyclopedia: () => request<unknown>('/encyclopedia/compile', { method: 'POST' }).then(normalize.encyclopediaList),
  // The Socratic tutor and the podcast (ADR 0025). Answering a
  // Socratic question and writing an episode are the two that send; the
  // disclosure on each page says what. Rendering audio sends nothing.
  socraticOverview: () => request<unknown>('/socratic').then(normalize.socraticOverview),
  socraticStart: (entryId?: string, relay = false, flagId?: string, openingId?: string) =>
    request<unknown>('/socratic', {
      method: 'POST',
      ...body({
        ...(entryId ? { entry_id: entryId } : {}),
        ...(relay ? { relay: true } : {}),
        ...(flagId ? { flag_id: flagId } : {}),
        ...(openingId ? { opening_id: openingId } : {})
      })
    }).then(
      normalize.socraticReply
    ),
  socraticRead: (sessionId: string) => request<unknown>(`/socratic/${sessionId}`).then(normalize.socraticReply),
  socraticAnswer: (sessionId: string, answer: string) =>
    request<unknown>(`/socratic/${sessionId}/answer`, { method: 'POST', ...body({ answer }) }).then(normalize.socraticReply),
  socraticImport: (input: { text: string; title?: string }) =>
    request<unknown>('/socratic/import', { method: 'POST', ...body({ text: input.text, title: input.title ?? '', origin: 'pasted' }) }).then(normalize.socraticReply),
  socraticAssess: (sessionId: string) => request<unknown>(`/socratic/${sessionId}/assess`, { method: 'POST' }).then(normalize.socraticReply),
  /** Write Socratic topics now, on the Mac (feedback of 13 October). */
  socraticPrepare: () =>
    request<unknown>('/socratic/openings', { method: 'POST' }).then((raw) => {
      const data = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
      return {
        openings: (Array.isArray(data.openings) ? data.openings : []).map(normalize.socraticOpening),
        note: typeof data.note === 'string' ? data.note : ''
      }
    }),
  socraticRefill: (on: boolean) => request<{ refill: boolean }>('/socratic/openings/refill', { method: 'PUT', ...body({ on }) }),
  /** End a session and have it graded (feedback of 13 October); with no answer it is dropped. */
  socraticEnd: (sessionId: string) => request<unknown>(`/socratic/${sessionId}/end`, { method: 'POST' }).then(normalize.socraticReply),
  socraticAbandon: (sessionId: string) => request<unknown>(`/socratic/${sessionId}/abandon`, { method: 'POST' }).then(normalize.socraticReply),
  podcasts: () => request<unknown>('/podcasts').then(normalize.podcastList),
  podcastVoices: () => request<unknown>('/podcasts/voices').then(normalize.podcastVoices),
  createPodcast: (input: { entry_ids?: string[]; pick: 'chosen' | 'today' | 'improvement' | 'request'; title?: string; request?: string }) =>
    request<unknown>('/podcasts', { method: 'POST', ...body(input) }).then(normalize.podcastEpisode),
  rewritePodcast: (episodeId: string) => request<{ started: boolean }>(`/podcasts/${episodeId}/script`, { method: 'POST' }),
  renderPodcast: (episodeId: string, voices: { voice_a: string; voice_b: string }) =>
    request<unknown>(`/podcasts/${episodeId}/render`, { method: 'POST', ...body(voices) }).then(normalize.podcastEpisode),
  markPodcastListened: (episodeId: string, listened: boolean) =>
    request<unknown>(`/podcasts/${episodeId}/listened`, { method: 'POST', ...body({ listened }) }).then(normalize.podcastEpisode),
  deletePodcast: (episodeId: string) => request<void>(`/podcasts/${episodeId}`, { method: 'DELETE' }),

  // The feedback of 4 October (ADR 0026): local reads and writes, no model turn.
  scorecard: () => request<unknown>('/tutor/scorecard').then(normalize.scorecard),
  markPageReviewed: (entryId: string) =>
    request<unknown>('/activity/page', { method: 'POST', ...body({ entry_id: entryId }) }).then(normalize.dashboard),
  strengths: () => request<unknown>('/improvement-map/strengths').then(normalize.strengths),
  /** The learner model and the plan for the next few minutes (ADR 0031). */
  learner: () => request<unknown>('/learner').then(normalize.learnerModel),
  arxive: () => request<unknown>('/arxive').then(normalize.arxive),
  editPage: (entryId: string, bodyMd: string) =>
    request<unknown>(`/encyclopedia/${entryId}`, { method: 'PUT', ...body({ body_md: bodyMd }) }).then(normalize.encyclopediaEntry),
  revertPage: (entryId: string) => request<unknown>(`/encyclopedia/${entryId}/edit`, { method: 'DELETE' }).then(normalize.encyclopediaEntry),
  acknowledgeCase: (caseId: string) => request<{ acknowledged: boolean }>(`/cases/${caseId}/acknowledge`, { method: 'POST' }),

  // Flashcards and preferences (ADR 0024): local, no model turn.
  flashcardNext: (notId?: string, practise = false) =>
    request<unknown>(`/flashcards/next${query({ not_id: notId, practise: practise ? 'true' : undefined })}`).then(normalize.flashcardDraw),
  flashcardReview: (cardId: string, rating: 'again' | 'good', practise = false) =>
    request<{ review: unknown; next: unknown }>('/flashcards/review', { method: 'POST', ...body({ card_id: cardId, rating, practise }) }).then((data) =>
      normalize.flashcardDraw(data.next)
    ),
  preferences: () => request<unknown>('/preferences').then(normalize.preferencesPayload),
  setPodcastSpeed: (speed: number) =>
    request<unknown>('/preferences', { method: 'PUT', ...body({ podcast_speed: speed }) }).then(normalize.preferencesPayload),
  savePreferences: (visibleTabs: string[], order?: string[]) =>
    request<unknown>('/preferences', { method: 'PUT', ...body(order ? { visible_tabs: visibleTabs, order } : { visible_tabs: visibleTabs }) }).then(
      normalize.preferencesPayload
    ),
  saveDailyGoal: (goal: number) =>
    request<unknown>('/preferences', { method: 'PUT', ...body({ daily_goal: goal }) }).then(normalize.preferencesPayload),
  dissection: () => request<unknown>('/encyclopedia/dissection').then(normalize.dissection),
  startDissection: (pileId: string) =>
    request<unknown>('/encyclopedia/dissection', { method: 'POST', ...body({ pile_id: pileId }) }).then(normalize.dissection),
  stopDissection: () => request<unknown>('/encyclopedia/dissection/stop', { method: 'POST' }).then(normalize.dissection),
  boardNext: (entryId?: string, focus?: 'need') =>
    request<unknown>(`/tutor/board/next${query({ entry_id: entryId, focus: entryId ? undefined : focus })}`).then(normalize.boardNext),
  boardAnswer: (questionId: string, choice: number) =>
    request<unknown>('/tutor/board/answer', { method: 'POST', ...body({ question_id: questionId, choice }) }).then(normalize.boardAnswer),
  boardAdvance: (questionId: string, entryId?: string, focus?: 'need') =>
    request<unknown>('/tutor/board/advance', {
      method: 'POST',
      ...body({ question_id: questionId, ...(entryId ? { entry_id: entryId } : {}), ...(focus && !entryId ? { focus } : {}) })
    }).then(
      normalize.boardNext
    ),

  // The Case Series hub (ADR 0022). Listing reads this Mac; the switch and
  // "Refresh now" are the explicit acts behind the fixed public requests the
  // disclosure on the page describes.
  listCases: (params: { series?: string; q?: string; specialty?: string } = {}) =>
    request<unknown>(`/cases${query(params)}`).then(normalize.caseList),
  caseSettings: () => request<unknown>('/cases/settings').then(normalize.caseSettings),
  saveCaseSettings: (input: { enabled: boolean; interval_hours: number; series?: Record<string, boolean> }) =>
    request<unknown>('/cases/settings', { method: 'PUT', ...body(input) }).then(normalize.caseSettings),
  /** A feed of one's own: first only the host it would contact; then, confirmed, added. */
  proposeFeed: (url: string) => request<{ url: string; host: string; ask: string }>('/cases/feeds', { method: 'POST', ...body({ url }) }),
  addFeed: (url: string) => request<{ feed: unknown; new: number }>('/cases/feeds', { method: 'POST', ...body({ url, confirm: true }) }),
  removeFeed: (feedId: string) => request<{ removed: boolean }>(`/cases/feeds/${feedId}`, { method: 'DELETE' }),
  refreshCases: () => request<unknown>('/cases/refresh', { method: 'POST' }).then(normalize.caseSettings),

  createExport: () => request<WrittenFile>('/export', { method: 'POST' }).then(normalize.writtenFile),
  createBackup: () => request<WrittenFile>('/backup', { method: 'POST' }).then(normalize.writtenFile),

  // The model connection (ADR 0006). None of these sends learning content:
  // they read sign-in and usage state and perform ChatGPT device-code sign-in.
  modelStatus: () => request<ModelStatus>('/model/status'),
  modelLastSeen: () => request<{ seen: ModelSeen | null }>('/model/last-seen'),
  startModelLogin: () => request<DeviceLogin>('/model/login', { method: 'POST' }),
  // No body: the pending sign-in is held by the backend, so the browser never
  // has to keep a login id in order to cancel one.
  cancelModelLogin: () => request<LoginCancelled>('/model/login/cancel', { method: 'POST' }),
  restartModel: () => request<ModelStatus>('/model/restart', { method: 'POST' })
}
