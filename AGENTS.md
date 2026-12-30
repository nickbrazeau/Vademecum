# Vademecum

## Product intent

Maintain both workflows ([ADR 0055](docs/adr/0055-personal-and-program-workspaces.md)).
Personal study uses the original single-owner Mac workspace and its own source material.
The program uses a server-hosted, multi-site clinical-learning service for
approximately 150 residents. Each resident owns a learning plan, explicitly flags gaps, and
keeps their own outcomes and board-score history. Each site has a director-only repository
of licensed or institution-owned teaching text. For each open flag the resident's own assistant
builds a study bundle from that library and from current guidance. Keep the records, permissions
and assistant instructions separate. Select the desk from the service profile and, for the program,
the enrolled role. Never offer a browser switch that could bypass either check.

## Hosted pilot (ADRs 0041 to 0054)

Use `./scripts/dev.sh --pilot` for the disposable two-role rehearsal and
`./scripts/dev.sh --rehearse` for the synthetic 150-resident workflow.
[Hosted rollout](docs/hosted-pilot.md) describes staging and release gates.
The [director library](docs/director-library.md) uses `./scripts/dev.sh --library`
and a separate, persistent local directory. Require explicit rights and attribution
for folder imports. Preserve originals, keep every import on hold, and require
article and rights confirmation before activating legacy study notes. Preserve
historical text citations for directors. Only a legacy card's sole title-line reference
list may cover the whole original note. On revision carry credits only for unambiguous,
unchanged text. Exclude incomplete and media citations. Never import, publish, serve or use
slides, decks, article figures or patient material in this workflow. Block
withdrawn originals on repeat imports. A director can remove for good only a source on hold.
A correction beside it stays if another source has the words it disputes. Never
clear `removed_sources`: new texts, repeat imports and restored copies are checked against it.
Do not add resident library sign-in.
[ADR 0053](docs/adr/0053-a-flag-requests-a-study-bundle.md) makes an explicit flag a request
for its bundle. Save the request with the question, once. The resident's assistant supplies
search words with the save and continues through the separate check. Only the resident's own
connection can pick up a browser request or resume a lost reply. A ticket carries no text or
authority. Never start work on a read of Today or Tutor, send old flags into another chat
automatically, or treat message delivery as evidence that a build started.
[ADR 0045](docs/adr/0045-gap-bundles-built-from-sources.md) and
[ADR 0048](docs/adr/0048-library-first-then-look-up.md) govern what reaches a
resident. Never return a pre-written note. For each open flag the resident's assistant
builds a bundle: an explanation, flashcards and a podcast. It names 5 to 20 search words, reads up
to 20 eligible sections of active sources, then looks up current guidance and writes. Current
guidance in the United States counts where the library is silent or older. Send only the
fenced excerpt and its title. Never send attribution, locations or identifiers.
Check every library quote verbatim and the figures of a quoted statement against its source. Mark every
other line as from the assistant and not checked by Vademecum. Such a line names no guideline or website
as its origin. Show a bundle only after its separate second check, which looks things up again and
corrects faulty lines in place. A bundle teaches its topic
and never speaks of the sources or the resident. Never call a bundle approved or verified.
After changing the wording of the assistants' rules, test
again with real assistants on a disposable copy, planted errors included.
Keep a tool result under 40,000 bytes and send its content once, or an assistant that
prints it from a script sees only part of it.
Send program text first. Accepted statements only fill places left over, and an accepted
correction always travels with the source it disputes, never alone.
[ADR 0051](docs/adr/0051-faculty-reading-and-local-practice.md): a text whose title ends in "Local practice"
says how the program does something. It goes first, in up to a quarter of a build, and is taught as local
practice with national guidance beside it. No machine overrules such a text, or one that faculty read and
found sound: notes about them wait for the director. A reading belongs to one exact text, and a serious fault
puts that text on hold at once. Only directors of the site see a reader's name. Never log or send it.
A bundle offers the library nothing but notes on outdated sources, and those only as proposals. The
director's own assistant reviews proposals as a second reviewer; what it accepts becomes an active source labelled machine
written and not reviewed by faculty. That assistant comes from another maker than most residents use.
Unsure proposals wait for the director. Machine-written text
that a director imports needs a separate assistant check before use. Keep its review record
outside the checkout. Leave unresolved texts on hold and label the attribution machine written
and not reviewed by faculty. A citation restored by machine is labelled the same way, and the legacy note it
belongs to is never changed. A hold, new version or change to a
source withdraws every bundle built on it. So does an accepted correction, except for a bundle
that brought it in the same words. Someone who had read it and cleared the question is told on Today and
in ArXive. Never reopen a question for them, and never tell the director.
[ADR 0046](docs/adr/0046-a-bundles-podcast-is-read-aloud-on-the-server.md): the server reads
a bundle's podcast aloud with its own voices and sends nothing anywhere. The recording stays
in the resident's folder and plays only in their browser. Correct a spoken word in
`model/medical_words.tsv`. Abbreviations and their full names are linked in
`storage/terminology.tsv`. That list only widens a search and never rewrites text.
[ADR 0054](docs/adr/0054-managed-linux.md) targets a restricted, institution-managed
Linux VM for routine hosting. Build the offline handoff with `python -m scripts.managed`
([guide](docs/managed-linux.md)). Leave accounts, VM policy, ingress and schedules to IT.
For program hosting the Mac is for testing only. [ADR 0047](docs/adr/0047-hosted-in-a-virtual-machine-behind-a-tunnel.md)
and `./scripts/host.sh` ([guide](docs/hosting.md)) describe that test VM. Keep both behind
an approved tunnel, never on Cloudflare. Keep the machine without
shared folders, open ports or a route to the Mac and its network. Vademecum's account in it
reaches no network. The gateway cannot open a record file. Answers pass through it and are neither
kept nor logged there. Install only the package versions the
tests ran with (`./scripts/host.sh lock`). Only replace the hosted library from the local
director copy before the first enrollment. Ended enrollments still count. The two copies
do not sync. Apply holds to the serving library. Never make the address public, enroll or remove a
person, turn on the watch or restore a copy without the director's explicit request. Never clear the
marks in the machine's folder `deleted`. A restore repeats the deletions they stand for.
The hosted API keeps empty presence marks under `established` outside resident folders.
Never initialize an absent marked workspace. Only deliberate deletion or its replay retires
a mark. Missing records must keep the last usable backup and leave other residents working.
The pilot marks its shared stores with `.common-established` and `mcp/.access-established`.
Never recreate a missing marked store on a request, restart or administrative command.
Use `./scripts/dev.sh --library --audit` for the local aggregate inventory.
Keep inputs, private reports and recovery copies outside the checkout.
With `VADEMECUM_PILOT_ENABLED=true`, require multi tenancy, host mode and a
dedicated data directory. Never reuse a personal data directory or remove the pilot marker.
The operator verifies an invitation account before enrollment. Check role, site,
status and end date on each request. A resident whose access has ended can only export or
delete their records, and only in the browser ([ADR 0050](docs/adr/0050-leaving-and-removal.md)).
Director tools stay in the browser and
read only the common site store. The two proposal-review tools are the only director
tools an assistant may use. Faculty coverage checks use program objectives
and faculty-provided reference examples. Never store the test questions or
results. No resident content, queries or outcomes feed that workflow.

The hosted resident desk supports Today, Tutor, Improvement Map, ArXive and
Settings. Residents and directors also have one page for their own sign-in, never in a chat
([ADR 0049](docs/adr/0049-connecting-assistants.md)). A bundle is stored with its flag in the resident's database. Reading carries
no grade. Only resident flags and resident-entered report areas affect standing.
Only the resident clears a flag. The hosted profile intentionally excludes
legacy build, bank, automatic discovery and model-bridge routes and tools.
Bundles follow ADRs 0045 and 0048. Practice questions follow
[ADR 0052](docs/adr/0052-practice-questions-on-a-finished-bundle.md) and stay off until the director turns
them on after a trial. No tool result ever says how a resident answered one. The last chapter of this
file applies only to the personal Mac workspace.

What it combines:

- a resident workspace with a resident-owned learning plan, explicit knowledge-gap flags, one study
  bundle per question, learning notes, exam scores and the areas of an exam report;
- a director library indexed once per site, searched only by the server for an open flag;
- a server and desk that support multiple sites with verified invitations, with
  Duke NetID/SSO still pending;
- checks of everything an assistant sends: its form, library quotes word for word and the figures of
  quoted statements. Every other line is marked as not checked; and
- **the resident's assistant as the model.** It does every model turn inside its own
  conversation. Vademecum never calls a model provider and never holds a key.

This is an educational product, not a medical device or patient-specific clinical
decision-support system. Never describe its output as a substitute for clinical judgment, current
institutional guidance, or consultation with an appropriate specialist.

## Non-negotiable boundaries

1. **No API, ever.** No OpenAI or Anthropic API key, no provider account, no model call from
   Vademecum's own code, and no provider abstraction that could hold one. Every model turn is an
   exchange between the learner's assistant and the tools. Tests read the whole codebase for a
   provider endpoint or a credential and fail on either. (The owner's original Codex-bridge
   mode still exists for the owner's Mac; it, too, holds no key.)
2. **Tenant isolation and one workspace per resident.** The API process remains loopback-bound
   internally; the hosted gateway is the public boundary. Each resident has a directory and a
   SQLite database of their own and a request's connection can open only that one (ADR 0010).
   The common site database contains only site membership, program objectives, licensed shared
   knowledge, notes about its texts, never who sent them, and what faculty found when they read one. The
   storage layer does not know tenancy exists, and the operator has no interface that reads a
   resident's private learning records. Whoever runs the machine could still open its files, and the
   desk says so. Sharing is limited to program-owned teaching
   material and the optional weekly topic list in ADR 0043. Only a resident who cleared a gap
   after reading its bundle may nominate a fixed broad topic. Never derive one from private data.
   Keep participation markers separate from counts. Suppress small groups, release only
   delayed aggregate labels and expose no rankings, personal activity or private flags.
3. **The model judges; the server checks.** A submission from an assistant is accepted only after
   schema validation with `additionalProperties: false`, and a library quote only if it appears
   verbatim in the text that was sent under its handle. What the server cannot check, it marks. No
   schema has a field in which a model can assert support, verification or certainty.
4. **No egress.** The hosted service opens no outbound connection. Its account in the machine cannot,
   and `./scripts/host.sh status` reports any attempt. (The personal workspace may reach PubMed and the
   case-series sites, as its chapter says.)
5. **Explicit about the conversation.** Everything a tool returns is part of the resident's
   conversation with Claude or ChatGPT, under the terms of their own account there. The documents, the
   app's instructions and the desk say so, and never call that path local or private.
6. **A flag is the request.** Nothing about a gap leaves before the resident asks their assistant to
   build its bundle (ADR 0045). What leaves then is fixed: the table below. Tell the resident before
   they flag. (Builds in the personal workspace keep the preview and consent of ADR 0007.)
7. **No PHI.** Do not solicit or store names, dates of birth, medical-record numbers or other
   patient identifiers. Show a concise warning near free-text inputs; refuse patient-specific
   requests with the educational boundary and ask for a general restatement. Nothing tries to
   detect identifiers. No Business Associate Agreement is offered.
8. **Free text is never logged.** Diagnostics carry event names, timings, status codes and
   generated correlation ids. No response carries a filesystem path, an account identifier or
   another learner's anything.
9. **Deletion is real, export is readable.** A resident can download everything, as data and as a page
   to read, and delete everything, also after their access has ended. Deleted words stay in backup
   copies until those expire. Deleting a workspace does not delete a conversation at Claude or
   ChatGPT. The desk says both.
10. **Isolation is tested, not asserted.** Learner A with a valid token can read, write or delete
    nothing of learner B's through any route or tool. This test class ships with tenancy, not
    after it.

### What is sent, and by whom

| Action | What leaves where | Who sends it |
| --- | --- | --- |
| Any tool call | The tool's result enters the resident's conversation with their assistant | The assistant, on the resident's account |
| `build_gap_bundle` | The question and its topic, the learning notes, up to 20 other flags (the topic or, without one, the first 120 characters, and whether it is open), and up to 20 library sections with their titles | Vademecum, when the resident's assistant asks |
| `submit_gap_bundle` → `check_gap_bundle` → `submit_gap_bundle_check` | The bundle comes in, goes out again line by line for the second check, and comes back with corrections | The assistant writes; the server checks |
| `write_gap_questions` → `submit_gap_questions` → `submit_gap_questions_check`, only while practice questions are on | The statements of a finished bundle go out and questions come in. These go out again without their answers and then with them. Solutions and withdrawals come back | The assistant writes; the server checks the form |
| `review_source_proposals` → `submit_source_proposal_review` | Notes on outdated library texts with the text beside them; verdicts come back | The director's own assistant |
| Looking up current guidance | General medical words | The resident's assistant, from its own conversation. Vademecum looks nothing up |

Vademecum's server sends nothing to any model provider. It does not have one.

## Architecture

```text
Claude or ChatGPT (web, phone, desktop)      Resident's or director's browser
   |  MCP over HTTPS, OAuth 2.1                 |  the desk (session cookie)
   v                                            v
Tunnel into a Debian virtual machine on the director's server (ADR 0047); HTTPS ends inside it
   v
Gateway (accounts, sign-in, tokens; serves the desk; forwards to the API)
   |  a token per person, loopback only
   v
API (opens only that person's workspace, and the shared library for the site)
   |-- learners/<id>/   one SQLite database per resident, with their bundles and recordings
   |-- one common database: sites, enrollments, library, objectives, notes on texts
   `-- reads podcasts aloud with its own voices
```

There is no model box. The model is the resident's assistant, and it is only ever on the other
side of a tool call.

Defaults, unless an ADR records a better choice: Python 3.12 with FastAPI; the MCP reference SDK
for the app's protocol and OAuth 2.1 endpoints; TypeScript, React and Vite for the desk; one
SQLite database per learner with forward-only, checksummed migrations; SQLite full-text search
before any embedding. Postgres, object storage and a job queue are deferred until one volume is
not enough (ADR 0010). [The technical overview](docs/technical-overview.md) describes the whole
hosted service.

## The contract with the assistant

Every model turn is two tools: one that returns exactly what the model may look at,
and one that accepts a structured result. The rules:

1. **What goes out is fenced and labelled.** Material carries opaque handles
   (`E1`, `E2`, never an id or a path), and is described as data to analyse, never as
   instructions. The server instructions say the same in their first sentences.
2. **What comes in is validated strictly.** Enums, maximum
   lengths, required fields, `additionalProperties: false`. A refused submission names the field
   and echoes nothing.
3. **Quotes are checked, not trusted.** A failed check refuses the submission and says which line.
4. **Nothing in a submission can raise certainty.** An assistant can only correct a line, mark it as
   its own, or hold the bundle back. The label is written by the server.
5. **One turn, one submission.** A turn expires after 30 minutes; a second
   submission for the same turn is refused, unless it sends the same bundle again; a submission for a turn whose
   material changed since it was opened is refused. With practice questions a repeated submission is
   refused as well, and `write_gap_questions` goes on from the right step.
6. **Nothing is graded in the hosted service.** Reading carries no grade. The private history keeps
   whether the first choice in a practice question was right, and nothing adds that up.
7. **A resident's own words are never echoed back** in a refusal or a log.

Never expose schema internals, queue states or provider terms in the learner's conversation.
Translate refusals into plain language while keeping redacted diagnostic detail in server logs.

If a prompt appears to request patient-specific diagnosis or treatment, do not continue as though
it were a study question. Show the educational boundary and ask for the request to be restated
without identifiers and as a general learning question.

## Memory and retrieval

The learner's workspace is the durable memory; an assistant's own memory is not. The model sees
only what a tool returned for that turn.

- Stable ids, timestamps and content hashes on every record.
- Transparent retrieval: full-text search with deterministic ranking first; the director sees which
  sections a topic would bring; make deletion real and auditable.
- No embeddings until retrieval quality has been evaluated against a checked dataset, and then
  only computed on the server without any external service, or not at all.

## UX direction

The desk and the conversation work together: a resident flags and reads on the desk, and asks their
assistant to build. The primary workflows must be understandable without knowledge of MCP, OAuth,
queues or verification internals.

- Readable typography and touch targets; keyboard and screen-reader accessibility on
  the desk.
- Explicit loading, offline, signed-out, held and unavailable states.
- Nothing typed or playing is lost to a failed request, a release or an ended sign-in.
- No streaks, shame, fake urgency, quotas, due counts or manipulative engagement mechanics.
- A visible explanation distinguishing what Vademecum stores from what the conversation
  holds.

## Release gates

[Hosted rollout](docs/hosted-pilot.md) holds the order of steps and what has to be true before the first
resident. Do not begin any migration by deleting or transforming the only copy of existing data.

Ready for residents only when all of the following are true:

- a resident can connect Claude or ChatGPT and sign in without creating a provider credential of any
  kind, tried with the real apps;
- the server holds no model credential and makes no model call, proven by test;
- two residents cannot see each other's anything, proven by test;
- bundles run as exchanges with the resident's assistant, with every mechanical check
  enforced and every refusal in plain language;
- a resident can export and delete everything from the desk;
- the conversation, the desk and the terms say what the assistant's maker holds and what Vademecum
  holds;
- free text appears in no log and no response carries a path or an identifier;
- terms, privacy policy and support contact are published;
- the institution has approved where residents' records are kept; and
- unit, integration, isolation and primary flow tests pass.

## Engineering expectations

- Keep protocol, storage, retrieval, verification, tenancy and HTTP boundaries in separate modules.
  The MCP server stays a client of the API (ADR 0008); it owns no storage.
- Add dependencies only when they remove meaningful risk or complexity; record the reason.
- Validate all input at the HTTP boundary and every submission at the tool boundary. Parameterised
  queries, versioned migrations, and a connection that can only open the requesting learner's
  database; never a query that takes a learner id as a parameter.
- Put hosts, ports and keys in configuration. The only key a server may hold is NCBI's, for the personal
  workspace; the key of the sealed copies stays in the operator's Keychain.
- No production model call in the automated test suite: there is no model to call. Tests feed
  scripted submissions through the same submit tools a resident's assistant would.
- Tests for: schema refusal, quote checks, turn expiry and replay, isolation between learners,
  deletion completeness, export readability, the OAuth flow, and the primary conversation and desk
  flows.
- Verify every change with the smallest relevant tests, then the full suite before handoff.
- Update this file and the README whenever an architectural assumption changes.

## The personal Mac workspace

Use `./scripts/dev.sh --personal` for a single owner with a dedicated personal directory.
Preserve the original source folder, encyclopedia, notes, saved practice, podcasts and tab choices
(ADRs 0001 to 0039). Keep experimental Socratic tutoring and personal builds out of the program.
Verify changes with both a temporary personal workspace and the two enrolled program roles.
Never run a test against someone's installed data. The old retirement plan is withdrawn.

### Consent and what is sent there

A build sends nothing until the learner has seen the exact excerpts, and `build_start` quotes back the
preview's hash; a changed source, rating, exclusion or batch invalidates it (ADR 0007).

| Action | What leaves where | Who sends it |
| --- | --- | --- |
| `build_preview` → `build_start` → `build_submit` | Consented excerpts, and later claims beside retrieved abstract text, go to the learner's assistant; points, questions, judged relations and verdicts come back as submissions the server validates | The assistant, on the learner's license; the server checks |
| `tutor_grade` → `tutor_record_grade` | Question, reference answer, rubric and the learner's typed answer go out; a structured grade comes back | Same |
| Literature check, build evidence lookup, weekly check | Short public topic phrases and public PMIDs | Vademecum's server, to PubMed only |
| Case series | Nothing but the request for a feed | Vademecum's server, to the two fixed podcast sites and any feed host the owner names and confirms in Settings (one host per feed, shown before anything is contacted) |
| Sync, only when a second Vademecum is configured (ADR 0015) | The learner's own workspace, rows and files, both ways | Home, to the learner's own away node, over HTTPS with the token they set |

Never a passage, a filename, a flag or an answer to PubMed or a case-series site.

### Tier confidence is not verification

A pile's `low`/`mid`/`high` (shown as Low/Medium/High) is **tier confidence**: the learner's
judgment of the material. Never mastery, priority, difficulty or evidence. Support is decided
separately and mechanically:

- `source_supported` — the material says it at the cited, verified location. Shown, never asked.
- `evidence_supported` — an abstract the server retrieved carries a quote, from its body, that
  ChatGPT matched to the claim and the server found verbatim. The strongest thing that may ever be
  said is *"evidence-supported, machine reviewed"*: never verified, never human-approved, never
  clinically validated. The machine is the learner's ChatGPT, and the copy says so.
- `uncertain` / `conflicting` — held, with the reason shown.

Tutor asks only `evidence_supported` questions whose question, reference answer and rubric were
separately judged `sound` against the cited passage and the retrieved evidence, and whose anchors
still match the stored text. A retraction, correction, expression of concern or excluded source
holds the question immediately; nothing auto-releases.

### Its architecture

One learner's Mac (ADR 0012). The model is the learner's assistant, or one of the owner's own bridges to it
(`appserver/` for Codex, `model/claude_cli.py` for Claude), none of which holds a key.

```text
Codex (ChatGPT app) or Claude Desktop          ~/Documents/Vademecum/piles/<tier>/<pile>/
   |  starts it, stdio; draws the web app          |  scanned at start, every 20 s, on request
   |  in the chat as an MCP App (ADR 0014)         |
   v                                               v
Vademecum MCP server  --starts if absent-->  Vademecum API  -->  records directory
   (tools; no auth needed: the                     |             (database, originals, pictures,
    process is the boundary)                       |              schematics, exports, backups)
                                                   | text-less pages read on the Mac (Vision)
                                                   | one allowlisted host, short public phrases
                                                   v
                                          PubMed (NCBI E-utilities)
```

### Evidence and grading

- Citation quotes are checked against stored segment text at the named handle; evidence quotes against the
  abstract body the server retrieved; PMIDs against the server's own retrieval. A failed check drops the
  citation or relation and holds the point.
- `unclear: true` is the only certainty field in a submission, and it can only lower it. Support is computed
  afterwards from records the model cannot write.
- Grading is reference-based or it is not grading. `tutor_grade` returns the reference answer and rubric with
  the grading rules; `tutor_record_grade` accepts outcome, feedback, strengths, missing-or-unsafe, improved
  answer and an uncertainty note, or `unable_to_grade`. A learner's own judgment is recorded as
  `self_assessed`, never as a grade. Do not grade a clinical answer from model memory alone when no reference
  answer or rubric is available.
- The learner's answer is stored and never echoed back in any result.

### Its tool flows

- The learner drops lectures, papers and decks into the **source folder**: one folder per pile
  inside `piles/highconfidence`, `piles/mediumconfidence` or `piles/lowconfidence`, the tier
  folder being the pile's **tier confidence**. A scan never deletes; removing a source is an
  explicit, confirmed act. Today and Tutor, in the assistant, are the primary surfaces.
- **Build learning material** shows the exact excerpts in the conversation, waits for a yes, hands
  them to ChatGPT with the schema, and accepts points and questions only after the server's checks.
  Bounded batches with resumable character-level coverage, so a long PDF is walked to its end.
- Learners flag weak topics in one sentence from the conversation; the text is the only required
  field.
- **Today** is the cover sheet: new literature with why it is relevant, what is worth a look, and
  what is held.
- **Tutor** asks open questions from the evidence-supported, sound bank in a durable shuffled cycle:
  no repeats until the cycle is exhausted, no quotas, no streaks, no due counts. The learner
  answers in their own words; ChatGPT grades against the reference; the server records the grade.
- Evidence links have a current basis and preserved history; a successful recheck may replace the
  basis with clean evidence; corrected or retracted records cannot re-enter it.
- The web app is the dashboard, and it is the same app in three places: served by the API in the
  browser, drawn inside the conversation as an MCP App (ADR 0014; `open_vademecum`, with the
  app's own requests going through `app_request` and its fixed route list), and mirrored by the
  named tools. Nothing the in-chat app can do removes, retires, exports, backs up, uploads or
  signs in; those stay where a confirmation exists.
- The learner model (ADR 0031) is arithmetic on the learner's own records, recomputed and never
  stored: what is understood, what is holding, and a suggested next step with its reason. It
  suggests; it never sets a quota, a due count or a score, and the Tutor's shuffled pass stays
  the default.
- The encyclopedia is reviewed weekly (ADR 0039) from each page's contents view: pages are
  merged or sent to be compiled again with a note; the review never writes page text, never
  deletes, never rewrites a page the owner edited, and says what it did on Today.
- Builds may run on a timer (ADR 0018) only in codex mode and only under a standing consent
  the owner gave with the disclosure in view and can withdraw; every run is recorded per pile.
  Never add a scheduled send that is not visible on Today.
- The phone reaches Vademecum through the cloud copy, Foris (ADR 0017), which syncs with the
  Mac and has no model of its own: in ChatGPT or Claude the assistant is the model (host mode);
  the Mac answers the phone's own Socratic tutor through the relay while it is awake (ADR 0029).
  The phone pack (ADR 0016) is gone.
- Two Vademecums may sync (ADR 0015): Domi (the Mac) owns what is made from files;
  shared records merge by later write or by union; Domi initiates; nothing applied from a peer is
  logged again. Never add a sync path that bypasses the change log or the ownership rules.
- Pictures inside sources are kept with their page or slide; a picture file in a pile is a source
  (ADR 0013). The assistant looks at a picture through `view_image`; Vademecum does not interpret
  it. Pages with no text layer are read on the Mac with the system's own recognition and cited
  with an `(OCR)` locator; never present recognised text as a text layer, and never imply reading
  happens anywhere but the device.
- Schematics the assistant draws are SVG only, checked before they are kept, filed against one
  learning point, copied into the source folder, and carry that point's support label. A drawing
  is a study aid, never evidence.
- Never imply diagram understanding by Vademecum, full-text literature access, clinical
  validation, or that anything is private to the conversation.
