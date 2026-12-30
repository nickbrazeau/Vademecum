# Personal workspace retirement plan withdrawn

On 30 December 2026 [ADR 0055](adr/0055-personal-and-program-workspaces.md) retained both
personal study and the resident/director service. Keep the personal code and records.
See [personal setup](../README.md#personal-study-on-a-mac) for current instructions.

<details>
<summary>Archived proposal from 26 December 2026. All steps below have been withdrawn.</summary>

**This is a plan for later, written on 26 December 2026. Nothing has been deleted, and nothing here starts the work.**

This repository holds two products. The hosted service for residents is the present one. The other is the personal product
of October 2026, a workspace for one person on their own Mac. [ADR 0041](adr/0041-cloud-pilot-gap-centered-architecture.md)
decided to retire it and to delete its code later, in a change of its own.

Residents cannot reach the old code, so the deletion changes nothing they see. It helps whoever has to read, test or
review the rest. The old product is about half of the API's files and more than a third of those of the gateway and the
desk. No step of this plan touches the records of a personal copy.

## What has to be decided first

| Question | Who decides | What to know |
| --- | --- | --- |
| Does the personal product leave the code, and when? | The program director | ADR 0041 set the aim. Nobody has given the word for the deletion itself. It touches more than 200 files, so no other work on the code may be open at that time |
| Is the old product's own export enough for its records? | The director, and everyone who has such records | ADR 0041 asks for a tested path for existing records first. The old product can export and back up its records. Nothing brings them into the hosted service |
| Which personal copies go on running? | Whoever uses one | Each needs the last complete version in a folder of its own, as described in the next section |
| Do the searches in PubMed and the case series go as well? | The director | The hosted service still contains the code. Both are switched off, and the firewall of the machine would refuse them |
| What happens to the website and the tutorials? | The director | They describe the old product, and the website says so on every page. They can stay like this, be replaced or be taken down. A push to `main` publishes the website |
| Does a copy on Cloudflare still run? | Whoever set one up | It has to be ended in that person's own account first. The code for it goes with the rest |

## The tag comes first

Nothing may be deleted before the last complete version has a tag and the tag is on GitHub.

1. Move the hosted checks out of the old test files, as listed [below](#hosted-checks-in-old-test-files). The old code is
   still there, and every test passes.
2. Put a tag on that commit, for example `vademecum-personal-last`.
3. Push the tag, and look on GitHub whether it arrived. Until then the last complete version may exist on one computer only.
   The push is the director's step.
4. Start the old product from the tag, in a folder of its own and with a copy of a records folder. Look whether everything
   opens.

The tags of October are not enough. `vademecum-v1` and `WorkingVersion1` know the migrations of a personal database up to
0023. Later versions have taken it further, and a version from October refuses to open it.

A personal copy that was installed with `./scripts/install.sh` runs from the folder it was installed from. It changes as
soon as the deletion reaches that folder. Before that, its owner makes a backup and installs it again from the tag:

```sh
git worktree add ../Vademecum-personal vademecum-personal-last
cd ../Vademecum-personal && ./scripts/install.sh
```

The installer connects the assistants with the new folder. The records stay where they are, in
`~/Library/Application Support/Vademecum`. Other people may have installed the old product from this public repository, so
the README has to name the tag before the deletion.

## What goes

The lists were compared with the code on 26 December 2026. Compare them again on the day, because the code goes on changing.

In `apps/api/src/vademecum/`, 76 files:

| Folder | Files |
| --- | --- |
| `api/` | `routes_encyclopedia`, `routes_flashcards`, `routes_maintenance`, `routes_media`, `routes_model`, `routes_notes`, `routes_piles`, `routes_podcasts`, `routes_reports`, `routes_schedule`, `routes_socratic`, `routes_sources`, `routes_sync`, `routes_tutor` |
| `appserver/`, `sync/` | Everything |
| `ingest/` | `backfill`, `folder`, `images`, `vision` |
| `literature/` | `cases` |
| `model/` | `build`, `case_hub`, `cases`, `claude_cli`, `dissection`, `encyclopedia`, `flags_filing`, `grading`, `host`, `podcasts`, `prompts`, `relay`, `reports`, `review`, `runner`, `schedule`, `schemas`, `service`, `socratic`, `subjects` |
| `storage/` | `activity`, `construction`, `encyclopedia`, `figure_copies`, `figures`, `flashcards`, `images`, `jobs`, `learner`, `learning`, `maintenance`, `model_seen`, `note_files`, `notes`, `page_changes`, `page_files`, `piles`, `podcasts`, `preferences`, `schedule`, `schematics`, `socratic`, `sources`, `srs`, `subjects`, `sync`, `tutor` |

In `apps/mcp/src/vademecum_mcp/`, 13 files:

| Folder | Files |
| --- | --- |
| The folder itself | `cloud_setup`, `local` |
| `auth/` | `passkeys` |
| `tools/` | `build`, `dashboard`, `encyclopedia`, `folder`, `library`, `literature`, `media`, `socratic`, `tutor` |
| `widgets/` | `tutor.html` |

In `apps/web/src/`, 37 files:

| Folder | Files |
| --- | --- |
| `components/` | `AddSourceDialog`, `BoardTutor`, `BuildPanel`, `BuildSchedule`, `ConfidenceBadge`, `ConstructionProgress`, `CoverageBar`, `DeletedPages`, `EncyclopediaPage`, `ExamReports`, `FolderDrop`, `LocalData`, `Markdown`, `PointCard`, `PrivacyNote`, `Pronunciations`, `ReviewDashboard`, `Scorecard`, `SocraticTutor`, `SourceList`, `SupportBadge`, `TodayRecall`, `UploadPanel` |
| `lib/` | `speech` |
| `pages/` | `CaseSeries`, `Encyclopedia`, `Experimental`, `Flashcards`, `Foundation`, `ImprovementMap`, `Model`, `Notes`, `Podcasts`, `Settings`, `Sources`, `Today`, `Tutor` |

Elsewhere:

- `deploy/cloudflare/` and `.dockerignore`
- `schemas/codex-app-server/`
- `docs/design/`
- `scripts/install.sh`, `scripts/mcp.sh`, `scripts/check_cloud.py` and `scripts/refresh-codex-schemas.py`
- `.mcp.json`, which offers the old server to whoever opens the repository in Claude Code
- `docs/tutorials/`, `site/` and `.github/workflows/pages.yml`, if the director takes the website down
- the tests of all these parts, once their hosted checks are moved

The decision records stay, also those of the old product. They explain why things are as they are.

## What stays although it looks old

| File | The hosted service needs it for |
| --- | --- |
| `apps/api/src/vademecum/keychain.py` | The key to the sealed copies, which the operator's command keeps in the Keychain |
| `scripts/voices.sh` | The voice files |
| `model/speech.py`, `kokoro.py`, `lexicon.py`, `sounds.py`, `speakable.py`, `narrate.py` and `narrator.py` | Reading podcasts aloud |
| `model/figures.py` | Comparing the figures of a bundle with its sources |
| `storage/coverage.py` | Searching the library |
| `storage/map.py`, `storage/reports.py` | The Improvement Map and the lines from exam reports |
| `storage/literature.py`, `storage/cases.py`, `literature/` without `cases.py` | The searches in PubMed. They go in the last step if the director decides so |
| `apps/web/src/lib/updateCheck.ts` | Telling an open page that there is a newer version |

## What has to be cut by hand

These files serve both products. The old half is taken out, and the hosted half stays.

- API: `app.py`, `config.py`, `main.py`, `tenancy.py`, in `api/` the files `deps.py`, `errors.py`, `routes_cases.py`,
  `routes_flags.py`, `routes_learning.py`, `routes_literature.py` and `routes_overview.py`, in `storage/` the files
  `overview.py` and `strengths.py`, and the `__init__.py` of `ingest/` and `model/`
- Gateway: `main.py`, `server.py`, `desk.py`, `config.py`, in `auth/` the files `consent.py`, `pages.py` and `store.py`, in
  `tools/` the files `__init__.py`, `app.py`, `gaps.py` and `learning.py`, and `widgets/__init__.py`
- Desk: `App.tsx`, `styles.css`, in `lib/` the files `api.ts`, `normalize.ts`, `pageLink.ts`, `router.ts` and `types.ts`, in
  `components/` the files `LiteratureSettings.tsx`, `StrengthsView.tsx`, `StudyNext.tsx`, `TopicGraph.tsx` and
  `TransmissionDisclosure.tsx`, and `pages/ArXive.tsx`
- `scripts/dev.sh`, which keeps `--pilot`, `--library` and `--rehearse`. `--check` has to stay too, because the operator uses
  it to prepare Python. Today it also starts the old product once, and that part goes

Files that stay whole take one thing from a file that goes: the class `ConflictError` in `storage/sources.py`. It moves to
`storage/common.py` first. `scripts/director_library.py` uses it as well.

## Hosted checks in old test files

Some rules that protect residents are tested only in files that were written for the old product. Deleting these files
would remove the tests without anybody noticing.

In `apps/api/tests/`:

| File | What to move |
| --- | --- |
| `conftest.py` | The shared set-up starts the old connection to Codex. Build it on `hosted.py` instead |
| `test_privacy.py` | No free text in a log, no path or account identifier in an answer, no connection of its own, no address of a model provider, no key, no question for patient details |
| `test_tenancy.py` | Nothing is read without a valid session, each person has a folder and a database of their own, deleting removes both |
| `test_config.py` | The API listens only on its own computer, and the records are never inside the checkout |
| `test_api.py` | Health, headers, unknown fields and long texts, questions and the map, one database connection for each request |
| `test_origin.py`, `test_spoken.py` | Everything |
| `test_lexicon.py` | Everything except the pronunciations over the API |
| `test_persistence.py`, `test_export_backup.py`, `test_gap_centered_learning.py` | Questions, real deletion, the download, the resident's plan, and residents kept apart |
| `test_hosted_pilot.py`, `test_director_library.py` | They are hosted tests and stay. They only borrow from old modules |
| `test_literature_provider.py`, `test_literature_ratings.py`, `test_literature_scheduler.py`, `test_literature_storage.py` | Everything, if the searches in PubMed stay |
| `test_browser_flows.py` | The run of a director and a resident through the hosted desk |

In `apps/mcp/tests/`:

| File | What to move |
| --- | --- |
| `conftest.py` | As above |
| `test_mcp_auth.py`, `test_mcp_desk.py`, `test_mcp_tenancy.py` | Nearly everything: how people and assistants sign in, sessions, requests from other sites, residents kept apart. Hosted tests borrow `sign_up`, `Assistant`, `_payload`, `pkce`, `register`, `start_authorization`, `dist` and `gateway` from them. These helpers belong in `mcp_support.py` |
| `test_mcp_privacy.py` | No model address, no key, no path in an answer, no free text in a log |
| `test_mcp_app.py`, `test_mcp_widgets.py` | The desk inside a conversation and the list of its requests |
| `test_passkeys.py` | Signing out everywhere, the public health check, and which pages answer without a session |
| `test_public_gateway.py` | It is a hosted test. The lost passphrase and signing out everywhere still run on the old profile there |

The other hosted test files stay as they are and only need the new shared set-up.

In `apps/web/tests/`, keep the check of the sign-out form in `gateway.test.tsx`, the forbidden words and addresses in
`sources.test.ts`, and the warning about patients in `privacy.test.tsx`.

## The order

After each step run the hosted tests, `./scripts/dev.sh --rehearse` and the browser tests. Commit each step by itself, so
that it can be taken back alone.

1. Move the hosted checks, set the tag and push it.
2. Correct the documents. Take the old product out of `AGENTS.md`, the README, the [technical overview](technical-overview.md)
   and the [local checklist](local-evaluation.md), and name the tag in the README. Delete `.mcp.json` and the test that asks
   for it in `apps/mcp/tests/test_mcp_script.py`.
3. Move `ConflictError`, cut the mixed files of the API, and delete the rest of the list.
4. Leave the migrations of the resident's database as they are. They also make tables that the hosted service does not use,
   and that does no harm. One new file could replace them only while no resident's database exists anywhere, sealed copies
   included. After that, an older copy could no longer be opened.
5. Cut and delete in the gateway.
6. Cut and delete in the desk. Then run `npm run build`, which also renews the page that is shown inside a conversation.
7. Delete the other folders and scripts. `deploy/cloudflare/tests` is also named in `.github/workflows/ci.yml` and in the
   [checks before a release](hosted-pilot.md#reproducible-preflight), and moved test files may be named in
   `.github/workflows/linux.yml`.
8. Take the packages out that only the old product uses: `pillow` and the two `pyobjc` packages in `apps/api/pyproject.toml`,
   and `webauthn` in `apps/mcp/pyproject.toml`. Then run `./scripts/host.sh lock` and the tests with the new list.
9. Delete the searches in PubMed and the case series if the director decided so. The settings for them go too.

The settings of the old product leave the code with the files that read them. `deploy/vm/vademecum.env` and the table in the
[technical overview](technical-overview.md#14-settings-of-the-hosted-service) then name fewer, and the test that compares the
table with the code says which. The hosted machine changes only when the operator installs a release from this version.

## What is no longer in the code afterwards

- The encyclopedia, the banks of board questions and flashcards, the tutor with open questions and the Socratic tutor
- The folder of sources with its pictures and text recognition, and the notebooks
- Builds with their checks against PubMed, the reading of exam reports, and the estimate of what is understood
- The connections to Codex and Claude Code, the local server with its tools, and signing in with Face ID
- The copy on Cloudflare and its exchange with the Mac, and the export and backup of a personal workspace

All of it remains in git under the tag.

</details>
