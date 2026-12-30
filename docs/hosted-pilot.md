# From a resident question to a better program library

**Next release decision** — Let one program rehearse the private flag and shared library workflow with synthetic material. Advance to a small invited group only after the program has approved identity, content, storage, privacy and support arrangements. The current checkout supports the rehearsal. It has no live Duke integration or clinical content bundled with it.

**Changed 23 December 2026.** [ADR 0045](adr/0045-gap-bundles-built-from-sources.md) replaces study-note delivery. For each flagged gap the resident's assistant builds an explanation, flashcards and a podcast. The bundle is shown only after a second check. The server then [reads the podcast aloud](adr/0046-a-bundles-podcast-is-read-aloud-on-the-server.md). No person reads a bundle before the resident does.

**Changed 26 December 2026.** [ADR 0048](adr/0048-library-first-then-look-up.md) changes how a bundle is built. The assistant names search words, reads up to 20 sections of the library, looks up current guidance and then writes. The server checks each library quote word for word and marks every other line as from the assistant and not checked by Vademecum. The second check looks things up again and corrects faulty lines. Only notes that a source is out of date go to the director's **New material** page, where a second assistant reviews them. Residents are hosted in a [virtual machine behind a tunnel](hosting.md), not on the Cloudflare copy.

**Changed 28 December 2026.** [ADR 0053](adr/0053-a-flag-requests-a-study-bundle.md) makes saving a gap request its bundle. A connected assistant starts the reading in the same call. Browser saves wait for the resident to open Vademecum in a connected assistant or enable **Build browser flags here** in an open chat desk. An interrupted request can be continued in **Tutor**. The disposable demo has no connected assistant by default.

A resident flags a private question and reads a bundle built for it. A director improves the curriculum using independently selected topics and sees no resident queries. [ADR 0044](adr/0044-director-context-and-gap-notes.md) describes the source boundary.

## Try both roles locally

Use the [local evaluation checklist](local-evaluation.md) to test both roles in order, compare the expected results and record any issues.

Use `./scripts/dev.sh --library` for the [persistent director preparation copy](director-library.md). Keep its files and credentials separate from the disposable practice session below.

From the checkout, on a development machine with Python 3.12 or newer, Node and npm, run

```sh
./scripts/dev.sh --pilot
```

The launcher checks the local Python environment, builds the desk and starts the API and gateway on temporary loopback ports. It prints the URL and two randomly generated passphrases to your interactive terminal. Use separate browser profiles for **resident** and **north-director**. Both profiles use the normal sign-in form. Use only fictional, nonclinical material. Ctrl-C stops the servers and removes the temporary directory. A forced process kill can leave temporary data behind.

1. As the resident, open **Today**. There is a personal goal, three program objectives and three sample flags. **Recall before feedback** shows **Study bundle ready**. The practice session builds that one sample through the same requests an assistant makes. Open it and read the explanation, flashcards and podcast script. If the [voices](adr/0046-a-bundles-podcast-is-read-aloud-on-the-server.md) are installed and `VADEMECUM_VOICES_DIR` names their folder, the podcast also plays. **Comparison group** shows **Study bundle requested**. Leave it open.
2. As the director, open **Curriculum coverage**. Expand **Test reference questions**. Paste the four rows from the [demo reference sheet](pilot-reference-questions.tsv) and choose **Run reference check**. The first run should find three of the four expected results. The missing handout is deliberate.
3. Find **Describe a comparison group** and choose **Add missing material**. Enter “Methods handout”, location “Section 4”, attribution “Original program handout” and the fictional passage “Write down the comparison group before discussing the exercise.” Confirm rights and **Save for review**. Review the passage and choose **Activate source**. The reference sheet now returns four expected results.
4. In **Sources → Test a gap topic**, enter “Comparison group”. The new section is listed. This page looks up one topic. A resident's assistant names several words and may receive more sections.
5. Open **New material**. The sample bundle reported that one source is out of date. The note is waiting without the resident or the question. **Stage on hold** turns it into a held source. **Dismiss** closes it.
6. As the resident, open **Recall before feedback** and choose **Clear this gap**. The topic moves into **ArXive** when no open flag shares it. Its bundle can still be read, without the recording. Reopen the question there for the next step.
7. As the director, put **North teaching seminar** on hold. As the resident, choose **Check for a study bundle**. The page now says **A source changed** and the bundle is no longer shown. Had the question been cleared before, **Today** and **ArXive** would say it, and the question would stay cleared until you reopen it.
8. In **Settings**, fill in **How you learn** and a podcast length. In **Improvement Map**, add a fictional report area and score. Only flags and report areas affect the map. The footer offers the records as a page to read or as a data file, and their confirmed deletion.
9. As either role, open **Your sign-in** beside **Sign out**. It lists connected assistants, changes the passphrase and signs out of every browser.

No assistant is connected to the practice session, so only the sample flag has a bundle. Building one for another flag, and the second assistant's review of new material, need an assistant signed in to a staging instance.

The demo has no live PubMed access, so the resident's desk shows nothing about literature. It uses the real invitation store, two application servers, the real database migrations and the same browser assets as the hosted desk. It never uses your configured records directory. For the separate [personal Mac workspace](adr/0055-personal-and-program-workspaces.md), use `./scripts/dev.sh --personal`. That workspace keeps your records between runs.

The **See what other learners are reviewing** panel is optional. The demo turns it on. A hosted server leaves it off until `./scripts/host.sh setting topics on` is run. Elsewhere set `VADEMECUM_REVIEW_TOPICS_ENABLED=true`. Try its labelled fictional example in the demo. A resident can choose one broad topic after recording a review. The [weekly release policy](adr/0043-director-library-and-review-topics.md) keeps participation in one process, discards it on restart and withholds small groups. Assess disclosure risk and obtain program approval before using the panel with real residents.

## Delivery plan and current scope

| Step | What ships or needs approval | Acceptance check |
| --- | --- | --- |
| 1. Enroll a program | Implemented with invitations, verified operator enrollment, one role and one site per account, dated access, suspension and graduation | A registered account has no records access until enrolled. A director cannot open a resident workspace. |
| 2. Establish the shared curriculum | Implemented with attributed passages, held drafts, revisions, activation, shared objectives and a queue of notes on outdated sources | Held and replaced versions disappear from new builds, and bundles already built on them stop being shown. A stale tab cannot activate an outdated source. |
| 3. Close a learning gap | Implemented for private flags, learning preferences, study bundles with a second check, ArXive, manually entered report lines, outcomes, exam history and resident export and deletion. Tried with real assistants and invented residents over the full library in the [December 2026 trial](adr/0045-gap-bundles-built-from-sources.md#the-assistant-trial-of-december-2026). No faculty member has read a bundle yet | A resident controls every flag and clearing decision. No shared copy of a question, preference, score or bundle is created. A note on an outdated source reaches the director with no resident or question attached. |
| 4. Rehearse the rollout | Local synthetic workflows and browser checks are included below | Confirm isolation, recovery from suspension and stable behavior with the program's own environment and representative corpus before expansion. |
| 5. Approve a live pilot | Still open. Institutional identity, infrastructure, content review, consent, privacy, support and restore rehearsal need owners and sign-off | Use the staged rollout below. Do not treat successful local tests as a launch decision. |
| 6. Introduce verified reinforcement | Partly implemented. Flashcards and a spoken podcast are part of each bundle. Practice questions are built and switched off | Use only open flags. Verify quotes, mark every line from the assistant and keep the second check. No automatic gap discovery. |

**Matching limits.** Faculty coverage uses up to twelve distinct terms and five candidate passages, including partial matches. An exact title or section improves ranking. A bundle build takes only an owned, open flag and 5 to 20 search words that the resident's assistant names. Each word is looked up by itself, and the best sections are taken in turn. A section qualifies when it carries every word of a short phrase or most of a longer one, and passes the site, revision, rights, credit and section checks. Up to 20 sections are sent, each with its title and text only, and no more text than one result can hold, about 31,000 characters. Statements accepted from earlier bundles only fill places left over. An accepted correction always comes with the source it disputes, whatever its words. With no qualifying section the assistant builds from what it looks up, and every line is marked as its own. Residents have no search access and receive no attribution, location or identifier. **Test a gap topic** looks up a single topic for a director. The [curriculum inventory](curriculum-coverage.md) uses public topics independently of resident activity.

**Data boundaries.** The access database holds credentials and invites, the common database holds enrollment and site teaching material, and each resident has a separate database. Shared objectives are projected into the plan when read. A bundle, the resident's learning preferences and the clearing receipt stay in the resident database and leave with its export or deletion. A bundle keeps source titles and the quotes it used. No other source text is copied there. A proposal in the common database holds a statement, the source beside it and a date. A director sees no learner dashboard. There is no program score feed. Score reporting for evaluation needs a separate consent and privacy decision. A resident may enter a short line from their own exam report, leaving out names and identification numbers, and select its standing. The desk shows these lines in a conversation as well, so the assistant can read them there. No report parsing or original report upload is enabled here. The [technical overview](technical-overview.md#7-what-leaves-the-service) lists everything that can leave the service.

**Conversation boundary.** In ChatGPT, each tool result becomes part of the resident's conversation under the terms for their edition. That now includes the source sections sent for a build, the resident's learning preferences and the topics or first words of their other flags. Deleting the workspace does not remove that transcript. The assistant can open the resident desk, read or update a plan, work with explicit flags, save stated learning preferences, build and check a bundle for an open gap, and clear a gap when asked. A director's assistant can only review machine-written proposals, and that text enters the director's conversation. Source administration, file uploads, export, workspace deletion and report entry stay in the browser. The server has no model credentials and makes no provider model calls. No production Socratic tool is registered.

**Practice questions.** They are built and switched off. Where they are on, the resident's assistant writes two or three questions in the style of the ABIM examination on a finished bundle and checks them in two steps, and the resident answers them in the browser. The server cannot see a wrong answer, so `./scripts/host.sh setting questions on` comes only after the trial in [ADR 0052](adr/0052-practice-questions-on-a-finished-bundle.md#turning-them-on), held on a disposable copy: no planted error may get through, a physician reads every question on which the assistants of two makers disagree, and then the director decides.

**What is kept, deleted and downloaded.** Anyone can read `/what-is-kept` without signing in. It says what Vademecum stores, who can open it, how long copies last and how to leave. The sign-in and consent pages and the foot of the desk link to it. It states facts and stands in for neither the program's terms nor its approval. `VADEMECUM_SUPPORT_CONTACT` takes an email address, a phone number or a web address, and `VADEMECUM_TERMS_URL` takes an https address. Both appear in the same places once they are set, and also on the page of someone who waits for enrollment or is paused. A release never changes the settings of a machine that already exists. Set them there with `./scripts/host.sh setting contact "name@example.org"` and `./scripts/host.sh setting terms "https://example.org/terms"`.

Deleting a question removes it from the resident's live database. If its bundle sent the director a note about an outdated library text, that note stays, without the question. A hosted database keeps no log of changes, and what is deleted is overwritten. The server's own log keeps the question's random number, and when it was used, for up to 30 days. Backup copies keep the question for as long as the page says. A resident downloads their records in the browser as one page to read, print and keep, or as a JSON file for other programs. Each question stands with its study bundle, and with one sentence where the desk would not show that bundle. Both forms name what they leave out. After someone deleted everything, the sign-in page says once what remains.

## Reproducible preflight

```sh
./scripts/dev.sh --rehearse
(cd apps/web && npm ci && npm test && npm run build)
apps/api/.venv/bin/python -m pytest -o addopts='' -q apps/api/tests/test_browser_flows.py
apps/api/.venv/bin/python -m pytest -o addopts='' -q --ignore=apps/api/tests/test_browser_flows.py apps/api/tests apps/mcp/tests deploy/cloudflare/tests deploy/vm/tests
```

The rehearsal goes through a year with invented people and texts in about two minutes. It uses free loopback ports and one temporary folder. No model runs. A stand-in makes the requests that a resident's assistant would make.

| Part | What happens and is checked | Seconds |
| --- | --- | --- |
| Residents | 150 residents at one site and a control resident at another, twelve at a time. Each signs in, creates a personal plan item and flag, makes the build and check requests an assistant would make, reads the bundle, clears the gap and checks the archive. Each receives only their own site's sections. 150 identical notes on an outdated source reach the director as one proposal. Another resident's flag is refused. Suspension and reactivation work. | 45 |
| Library | The director activates another 10,000 synthetic passages through the normal review and activation routes. The first result is right for 50 known source locations. Twelve residents at once request a page of their own 20 open questions and then the sections for each. The line gives the median and slowest gateway request, without sign-in, seeding and browser rendering. | 13 |
| Assistants | Twelve residents connect an assistant at once, with discovery, registration, PKCE, approval in the browser, tokens and their renewal. Each assistant flags, builds, corrects and checks through `/mcp`. It sees only its own resident's flags, and another's is refused. No tool result reaches 40,000 bytes, even with as many statements and cards as a bundle can have and a podcast of 20 minutes. A lost reply to a new flag, a new bundle, the last answer to a check or a renewal is given again, and nothing is saved twice. After a lost reply to corrections, the assistant starts the check again. | 11 |
| Restart | Both services stop and start again on the same folder. Nobody has to sign in again. What was handed out before can still be answered. No bundle is built twice. | 14 |
| Copy | `deploy/vm/backup.py` makes a copy while twelve residents write. No database is missing from it. | 9 |
| People who leave | One resident graduates and can only download and delete. Their assistant gets nothing, even when it signs in again. One deletes everything. The operator removes one. The other 148 and their nine assistants stay signed in, and their records stay as they are. | 14 |
| Restored copy | The copy is restored in a second folder, twice in a row, and both services start on it. Everyone has to sign in again and finds exactly the records from the time of the copy. Every source and bundle opens. What was deleted since the copy stays deleted. | 17 |

The report has one line for each part, with counts and the time. The seconds above are from one run on a Mac that was also doing other work. A failure ends the run with a nonzero exit. It names the part and what was expected, and shows no record. An answer that takes over a minute is a failure, too. A very busy computer can cause one. Ctrl-C stops the run and removes the folder. Timing thresholds belong to the program's staging review.

The separate browser tests use installed Chrome at desktop and 390-pixel widths with external requests blocked. These tests do not establish performance for 150 simultaneous users, a representative clinical library, the real assistant apps, an actual phone, a hospital network or an institutional login.

### Evaluate the program library

Before using the program's library, ask faculty to write original questions for a reference set. Include acronyms, negations, ambiguous phrasing, outdated editions, the same titles at different sites and questions that should have no match. Keep this set separate from resident flags. Agree with faculty on minimum retrieval performance and how to assess misleading results before running it.

In **Curriculum coverage → Test reference questions**, paste 1 to 50 rows from a spreadsheet. Leave out the header and use at most 200 characters per cell. The four columns are the question, the full title of an active source, its version number and the location. Capital letters do not matter. A local practice title ends in "· Local practice". For an expected empty result enter `NONE` in the title column and leave version and location empty. The browser sends these examples to the site's API in one request. The API checks a single snapshot and saves neither questions nor results.

A positive example passes if its title, version and location appear together in the first five results, even if only some question terms matched. A negative example passes only if the search found no passages. The label describes the closest passage. Check the actual text separately with **Test search**. Inspect misleading matches as well as missing ones. Correct the program material or terminology and rerun the same examples. Keep a dated record of aggregate results and faculty review outside resident workspaces. Never infer mastery from a match.

## Run an isolated staging instance

On the director's Mac, use the [hosting guide](hosting.md) and `./scripts/host.sh`, which do all of this in a virtual machine. The rest of this section is for another server.

Use a dedicated service account with a new private directory on a local volume. Keep the same environment for the API, gateway and enrollment commands. Use a separately built desk from the same revision. The sample origin below is for a local rehearsal. Staging needs an approved HTTPS origin forwarding only to the gateway. Do not expose the API port or point any command at an existing personal installation.

```sh
export VADEMECUM_DATA_DIR="$HOME/vademecum-pilot-staging"
export VADEMECUM_TENANCY=multi
export VADEMECUM_MODEL_PROVIDER=host
export VADEMECUM_PILOT_ENABLED=true
export VADEMECUM_LITERATURE_ENABLED=false
export VADEMECUM_MCP_PUBLIC_URL=http://127.0.0.1:8766
export VADEMECUM_MCP_DESK_DIST="$PWD/apps/web/dist"
python_bin="$PWD/apps/api/.venv/bin/python"
"$python_bin" -m vademecum.pilot --site north create-site --name "North Teaching Program"
```

Start the API first. After its loopback `/api/health` reports the hosted profile, start the gateway. Use one process per command under a supervisor or in separate terminals with the same environment and `python_bin` path.

```sh
"$python_bin" -m vademecum
"$python_bin" -m vademecum_mcp serve --http
```

Only the gateway serves the hosted desk. Use the configured origin to sign in. A directory marked `.hosted-pilot` refuses a compatibility-mode restart. Never remove the marker to work around an error. Keep request bodies, query strings, credentials, handles and private paths out of proxy and application logs. Serve one API and one gateway per volume for this rehearsal.

### Operator enrollment and offboarding

Generate one short-lived invitation per person. Deliver codes through an approved private channel. The invite creates a sign-in only. Independently verify the redeemed handle, role, program and dates with the program roster before granting access. The example handles below are fictional. The last day must be today or later and counts in full: access ends at noon UTC on the day after it, which is early morning in America. Repeating enrollment renews the date only for the same active site and role.

```sh
"$python_bin" -m vademecum_mcp invite
"$python_bin" -m vademecum.pilot --site north enroll --role director --handle faculty-demo
"$python_bin" -m vademecum.pilot --site north enroll --role resident --handle resident-demo --through 2028-06-30
"$python_bin" -m vademecum.pilot --site north member-status --handle resident-demo suspended
"$python_bin" -m vademecum.pilot --site north member-status --handle resident-demo active
"$python_bin" -m vademecum.pilot --site north member-status --handle resident-demo graduated
"$python_bin" -m vademecum.pilot --site north remove --handle resident-demo
```

Suspension and graduation deny subsequent record access and revoke that member's existing tokens. Date expiry is checked on each request. A resident who has graduated or whose last day has passed can still sign in to the browser desk to download or delete their records, and nothing else. A suspended account and every account of a suspended site can open no record, and neither can their assistants. The page they get says that access is paused and names the contact. They can still end the assistants they connected, change their passphrase and sign out everywhere. Expiry does not delete records. Establish retention, deletion of backup copies, recovery and post-graduation export procedures before onboarding. A role or site transfer requires a separate reviewed procedure.

`remove` deletes everything of one person for good. Stop the API, the gateway and any backup first. It ends the enrollment and keeps it as a graduated one, removes the workspace without opening it, and deletes the sign-in with its codes, its sessions and the assistants that only this person approved. An interrupted removal is completed by running it again. A removal, and a deletion by the resident, leave a mark in the directory's `deleted` folder with the account identifier and the time. Never clear that folder, because a restore needs the marks.

## Proposed rollout gates

For routine hosting, begin with the [managed Linux handoff](managed-linux.md). The Mac VM is a private test
environment. A passing local rehearsal supplies evidence for the target-host review and cannot authorize enrollment.

**Current decision — synthetic rehearsal only.** Before the first invited resident, record the release revision, named owners, review dates and evidence for each open item below. Store the sign-off with the program's deployment records. Leave resident records and credentials out of it.

| Proposed owner | Evidence required before a live pilot |
| --- | --- |
| Program leadership and identity team | Approved Duke NetID/SSO integration or a documented invitation exception. Demonstrate identity proofing, separate roles, correct entitlement dates, immediate suspension and graduation with test accounts. |
| Faculty lead and content owner | Document rights for each source including assistant use. Review teaching quality, currency and location accuracy. Read a sample of study bundles built from the library. Accept a reference set with empty, partial and misleading matches. Assign responsibility for withdrawals and updates. |
| Privacy and institutional IT | Approve the hosting boundary, assistant edition, transcript disclosure, consent, retention, secure deletion, access logging and incident process. Publish terms, privacy information and a support contact. |
| Infrastructure team | Demonstrate HTTPS, loopback isolation, encrypted storage, disk monitoring, a timed restore and a rollback on the target host. Resolve the brief's 100 GB per resident assumption. At full allocation 150 residents would require 15 TB before shared content, backups and overhead. The rehearsal reserves no capacity and enforces no quota. |
| Pilot lead | Record faculty acceptance, a support owner and a decision to proceed or pause. For any isolation failure or publication without permission, stop enrollment and use the withdrawal steps below. |

### Expand in stages

- **First 5 residents** — One site and one trained director. Observe flagging, bundle reading, gaps with no bundle, reopening, export and voluntary deletion. Review interviews and voluntary feedback without collecting flags or scores. Verify support and revocation with a test account. Continue only if isolation, rights and deletion checks remain clean and faculty accept retrieval quality.
- **Expand to 25** — Exercise simultaneous sign-ins, publication during reading, warm and cold starts, connection loss, long documents, device accessibility and restore on staging. Record request latency, lock errors, disk growth and recovery time without free text. Have IT approve target limits and a rollback owner.
- **Expand to 150** — Rehearse peak concurrent use and the projected corpus on the intended host, repeat the cross-site tests, and sign off on monitoring, support and graduation offboarding. The operator's program serves one site so far. Once it serves more, add them one at a time. Keep practice questions off until they have passed their own trial.

## Withdrawal and recovery

For questionable material, choose **Put on hold** in Sources. Every bundle built on it stops being shown at once, on a page that is already open within a minute, and is built again on request. Review the corrected draft before activating a new version. For suspected access failures, stop enrollment and suspend the affected site immediately.

```sh
"$python_bin" -m vademecum.pilot --site north site-status suspended
```

Confirm denial from an already signed-in browser and assistant. If containment is uncertain, stop the gateway. Preserve redacted event logs. A site pause preserves every resident workspace and can be reversed with `site-status active` after review. It does not erase information already read or revoke every cookie.

Before a release, drain traffic and stop both processes. Take a consistent protected snapshot of the whole dedicated directory, including the marker, access store, shared database, individual databases and any journals. Restore a synthetic snapshot to a different directory, verify migrations, revoke restored sessions and test both roles, site isolation, changed publications, JSON export and deletion. Apply the deletion and offboarding records made since the snapshot before reconnecting any restored service, as described below. Never overwrite the only copy or run an old compatibility build against a pilot directory. Roll back to a tested pilot build with a compatible schema or keep service suspended until the recovery drill passes.

Run the automated recovery drill with isolated synthetic installations using

```sh
apps/api/.venv/bin/python -m pytest -o addopts='' -q apps/mcp/tests/test_pilot_gateway.py -k offline_restore
```

On an offline recovery copy only, set `VADEMECUM_DATA_DIR` to the restored directory and run `"$python_bin" -m vademecum_mcp revoke-all` before starting the gateway. This ends every browser and assistant session. Assistants stay registered, so residents sign in again and do not have to add Vademecum anew. An assistant first connected after the snapshot is unknown to the copy, and its resident has to add Vademecum there again. Verify that an old session is refused and sign in afresh. The local drill does not exercise an institution's backup service or its retention rules.

**Keep out who left since the snapshot.** On the recovery copy, with `VADEMECUM_DATA_DIR` still set to it, name the directory it will replace and the time of the snapshot in UTC.

```sh
"$python_bin" -m vademecum.recovery "$HOME/vademecum-pilot-staging" 20270115T033000Z
```

This repeats in the copy every deletion marked since then, and every suspension, graduation, earlier last day, source on hold, and source or reader's name removed for good from the current shared database. It prints how many. A passphrase that was replaced since then stays replaced, and a used code and a closed account stay so. Someone who was resumed or renewed since then needs that again, and so does a source that was activated. Whoever is named under `shut_out` was let in after the snapshot and shut out again. They only look as if they still wait, so do not enroll them.

Then copy the whole `deleted` folder into the restored directory. The hidden file `.since` in it says since when every deletion was marked. If the command prints `"known": false`, the current directory cannot know everything that ended. Someone or a source in the copy is unknown to it, one of its databases does not open, or its marks began after the snapshot. Compare the enrollments with the program roster by hand before the service starts, and look at the sources as soon as it runs. Texts and readers' names that were removed for good may be back as well.

Keep the `established` directory, `.common-established` and `mcp/.access-established` with a whole-directory snapshot. The service uses these empty files to identify missing resident, library and sign-in databases. The VM backup format rebuilds them from the restored databases at startup. A deletion replayed against a whole-directory snapshot must retire its matching workspace mark as well.

On the hosted machine, `./scripts/host.sh backup --test` and `./scripts/host.sh restore` do these steps in order. When something cannot be known there, the desk stays off until the operator has seen to it.
