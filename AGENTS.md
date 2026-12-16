# Vademecum lite

## Product intent and version boundaries

This branch is **Vademecum lite**: a personal clinical-learning workspace centered on
**encyclopedia generation and podcasts** from sources the learner chooses. Source intake,
notes, gap flags, public literature, consent, citations, sync, export and backup support those
workflows. The web app exposes Today, Encyclopedia, Podcasts, Notes, Foundation and Settings.

The complete earlier product is bookmarked on branch `vademecum-version-1` and annotated tag
`vademecum-v1` at commit `9ec6541`. The lite branch is `vademecum-lite`, with its first completed
checkpoint tagged `vademecum-lite-v1`.

- Do not add question banks, board questions, flashcards, tutors, grading, exam reports, learner
  scores or the Improvement Map to this edition's active UI, API or assistant tools.
- Source builds make cited learning points and check evidence. They do not draft, assess or
  persist questions. Encyclopedia compilation makes pages, without board or card generation.
- Historical database tables, migrations and storage helpers may remain for readable exports,
  backups, sync compatibility and recovery. Their presence does not authorize exposing the
  retired features. Never delete or transform the learner's only copy of existing data.
- Historical ADRs and design mockups describe earlier versions. For current product scope,
  this file and ADR 0040 take precedence.

Vademecum is installed on the learner's Mac. Their assistant (Codex in the ChatGPT app or
Claude Desktop) performs every model turn on that assistant's own plan. Vademecum holds no
model API credential and calls no model provider directly. An optional cloud copy supports
reading and listening on the phone; it has no model of its own.

This is an educational product, not a medical device or patient-specific clinical
decision-support system. Never describe its output as a substitute for clinical judgment,
current institutional guidance or consultation with an appropriate specialist.

## Non-negotiable boundaries

1. **No API, ever.** No OpenAI or Anthropic API key, no provider account, no model call from
   Vademecum's own code, and no provider abstraction that could hold one. Every model turn is an
   exchange between the learner's assistant and the tools. A test reads the whole codebase for a
   provider endpoint or a credential and fails on either. (The owner's original Codex-bridge
   mode still exists for the owner's Mac; it, too, holds no key.)
2. **Local first, one folder.** The product binds `127.0.0.1` and nothing else; the learner's
   data is one directory on their Mac; the only egress is PubMed. Personal workspaces only: no
   sharing, publishing, cohorts, leaderboards or author-curated libraries. In the optional hosted
   mode each learner has a directory and a SQLite database of their own and a request's
   connection can open only that one (ADR 0010); the storage layer does not know tenancy exists,
   and the operator has no interface that reads a learner's content.
3. **The model judges; the server checks.** A submission from ChatGPT is accepted only after
   schema validation with `additionalProperties: false`, and a citation only if its quote appears
   verbatim in the stored text it names; an evidence relation only if its quote appears in the
   abstract body the server itself retrieved, and its PMID is one the server retrieved. Support
   levels are computed by the server from those records. No schema has a field in which a model
   can assert support, verification or certainty.
4. **Bounded egress.** Literature requests go only to the allowlisted PubMed host, carrying
   short public topic phrases and public identifiers. Never a passage, a filename, a flag or
   private note. Sync and cloud backup contact only the learner's configured copy, under the
   existing ownership and authentication rules. The retired case-series watcher is not started.
5. **Explicit about the conversation.** Everything a tool returns is part of the learner's ChatGPT
   conversation, under OpenAI's terms for their edition. The documents, the app's instructions and
   the desk say so, and never call that path local or private.
6. **Consent to specific characters.** A build sends nothing until the learner has seen the exact
   excerpts, and `build_start` quotes back the preview's hash; a changed source, rating, exclusion
   or batch invalidates it. Unchanged from ADR 0007, now with the learner reading the preview in
   ChatGPT.
7. **No PHI.** Do not solicit or store names, dates of birth, medical-record numbers or other
   patient identifiers. Show a concise warning near free-text inputs; refuse patient-specific
   requests with the educational boundary and ask for a general restatement. Nothing tries to
   detect identifiers. No Business Associate Agreement is offered.
8. **Free text is never logged.** Diagnostics carry event names, timings, status codes and
   generated correlation ids. No response carries a filesystem path, an account identifier or
   another learner's anything.
9. **Deletion is real, export is readable.** A learner can export everything as JSON and delete
   everything, originals included. Deleting a workspace does not delete a ChatGPT transcript, and
   the desk says so.
10. **Isolation is tested, not asserted.** Learner A with a valid token can read, write or delete
    nothing of learner B's through any route or tool. This test class ships with tenancy, not
    after it.

## Architecture and model work

- Python 3.12+ and FastAPI; React, TypeScript and Vite; SQLite with forward-only, checksummed
  migrations. Protocol, storage, retrieval, verification, tenancy and HTTP stay separate.
- One records directory per learner, containing the database, originals, figures, audio,
  exports and backups. In multi-learner mode each request opens only its own directory and
  database; storage does not accept learner ids as query parameters.
- The source folder has one folder per pile under `piles/highconfidence`,
  `piles/mediumconfidence` or `piles/lowconfidence`. This is the learner's source-confidence
  judgment, never mastery, evidence strength or clinical verification. A scan never deletes.
- The MCP server is an API client and owns no workspace storage. The same web app is served in
  the browser, behind the authenticated gateway and inside the conversation as an MCP App.
  Its `app_request` allowlist must match the lite product scope.
- Host-driven model work uses pending/submit pairs. Pending results are fenced, labeled as
  data and use opaque handles. Submissions pass strict schemas, size limits and
  `additionalProperties: false`. Unknown, expired or replayed pending tokens are refused.
- Source quotes must occur verbatim in stored text. Evidence quotes must occur in the body of
  an abstract the server retrieved, with a PMID from that retrieval. The server computes
  support; no model field can assert verification, certainty or support.
- A failed schema, quote, evidence lookup or model check must not replace accepted material
  or advance processed-text coverage. Batches are bounded and resumable at character level.
- On the Mac the owner's existing signed-in Codex bridge and Claude CLI can perform model
  work; in a chat host the assistant performs the work in its conversation. No provider
  abstraction may acquire a model credential or call a provider endpoint.

## Retained product workflows

1. **Source to encyclopedia.** Preview exact excerpts and the transmission disclosure before a
   manual build. Consent hashes bind the specific characters, source names, confidence and
   exclusions. Build cited learning points, check evidence, then compile one encyclopedia
   page per subject. Each paragraph names the points and sources it rests on.
2. **Encyclopedia upkeep.** Keep source support and evidence support distinct. The strongest
   label is "evidence-supported, machine reviewed", never verified, human-approved or
   clinically validated. Preserve conflict and uncertainty reasons. Weekly review (ADR 0039)
   may merge pages or queue recompilation with a note; it never overwrites owner-edited text.
3. **Podcast generation.** Write a two-host script from selected encyclopedia pages and their
   cited points. Voice it on-device, with Kokoro when installed or the Mac's voices otherwise.
   Keep the existing listening/archive and cloud-audio retention rules (ADR 0027).
4. **Notes and gaps.** Keep Markdown notebooks and concise gap flags. Notes become sources
   only when the learner chooses that option. Flags can inform page and podcast topics;
   no recall schedule or learner-scoring interface is exposed.
5. **Today and Foundation.** Today is a reading/listening cover sheet with encyclopedia
   updates, public literature and generation status. Foundation manages source intake,
   extraction warnings, coverage and builds. Neither exposes question/card counts or study
   quotas.
6. **Scheduled builds.** Only under visible, withdrawable standing consent, in supported
   local model mode (ADR 0018). Every run is recorded per pile and visible on Today. Never
   add a scheduled send without showing it.
7. **Phone and sync.** Domi (the Mac) owns file-derived material; the cloud copy syncs pages,
   notes and podcast audio. Domi initiates sync. Shared records merge by later write or union;
   changes applied from a peer are not logged again. Do not start the retired Socratic relay.
8. **Pictures and schematics.** Keep pictures with their page or slide. The assistant sees
   them through `view_image`; Vademecum does not interpret them. Text-less pages are read on
   the Mac with system recognition and cited with an `(OCR)` locator. Schematics are checked
   SVG study aids, tied to a cited point and its support label; drawings are never evidence.

## Privacy, memory and user experience

The learner's workspace is durable memory; conversation memory is not. Pending results bound
what the model sees for a turn. Keep stable ids, timestamps, content hashes and source locators.
Use deterministic full-text retrieval before considering embeddings. Never imply full-text
literature access, clinical validation, diagram understanding or conversation-local privacy.

- Design for reading, generating and listening, with plain language and accessible keyboard,
  screen-reader and touch interactions.
- Show loading, offline, signed-out, held and unavailable states. No streaks, quotas, due counts,
  shame or fake urgency.
- Explain that tool results enter the learner's assistant conversation under that service's
  terms. Export or deletion of a workspace does not delete that conversation.
- No personal health identifiers. Put the concise warning near free-text inputs. Do not solicit
  patient-specific material or imply that identifier detection exists.
- Free text is never logged. Diagnostics contain event names, timings, status codes and generated
  correlation ids. Responses expose no filesystem path or account/other-learner identifier.

## Engineering and validation

- Parameterized SQL, strict HTTP and tool-boundary validation, and allowlisted network hosts.
  Put hosts, ports and storage configuration in settings. Only NCBI may have an API key.
- Add dependencies only when they remove meaningful risk or complexity; record the reason.
- No production model calls in tests. Feed scripted model results through the same validation
  used in production; refuse attempts to start a real assistant process.
- Test strict schema and quote/PMID validation, consent changes, token expiry and replay,
  isolation, deletion completeness, readable export, OAuth and retained user workflows.
- Include regression coverage that the lite product exposes no question/card/tutor endpoints
  or tools and that generation writes no questions or flashcards.
- Use the smallest relevant checks while working, then run the full applicable suite before
  handoff. Update this file and README when architectural assumptions change.
- Do not alter read-only predecessor/reference trees or remove historical migrations.
