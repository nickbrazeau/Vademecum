# Vademecum

*Vade mecum* means “go with me”. Residents bring their own learning questions.
For each one their assistant reads the program's library, looks up current guidance and builds a study bundle.

## Hosted pilot

The approved next architecture is a server-hosted, multi-site learning service
for approximately 150 residents. Each resident owns a learning plan and
explicitly flags gaps. Each program has a director-only text library.
For each open flag the resident's assistant reads up to 20 passages from the library, looks up
what is missing or may have changed, and builds a study bundle: an explanation, flashcards and a
podcast that the server reads aloud. The server checks library quotes word for word and marks every
other line as the assistant's own. A second pass corrects the bundle before it is shown. Residents
have no direct library access. See [ADR 0045](docs/adr/0045-gap-bundles-built-from-sources.md) and
[ADR 0048](docs/adr/0048-library-first-then-look-up.md), which is on this branch and not yet adopted.

**Try the hosted workflow** with `./scripts/dev.sh --pilot`. The terminal gives
you a temporary URL and separate resident and director logins. Use two browser
profiles. Read the sample study bundle as resident. As director, add and activate the missing
source, open **New material** and hold a source to withdraw the bundle built on it. Ctrl-C removes
the temporary data. `./scripts/dev.sh --rehearse` exercises 150 synthetic
residents and a separate-site control. Follow the [local evaluation checklist](docs/local-evaluation.md)
to test both roles. The [rollout guide](docs/hosted-pilot.md) covers enrollment,
open release decisions and recovery.

**Open the saved director library** with `./scripts/dev.sh --library`. Use
the printed local director login. Ctrl-C keeps the library. The [director
guide](docs/director-library.md) covers importing approved folders in place,
reviewing original citations and testing a gap topic. Imports start on hold.
Slides, decks, images, article figures and patient material are excluded.
Imported machine text and restored citations need a second assistant's check and
a clear attribution. An original legacy card's sole title-line list may cover its
text. Edited sections cannot inherit an old card's references.
Use `./scripts/dev.sh --library --verify`, then `./scripts/dev.sh --library --audit`
to refresh the [ABIM topic inventory](docs/curriculum-coverage.md) outside the checkout.
If a matching local draft review is available, each worklist row links to that
dated director snapshot. Held drafts stay out of active counts.

**Host it from your Mac** with `./scripts/host.sh`. Vademecum runs in a virtual machine
that sees nothing of the Mac, and a tunnel ends inside it. The [hosting guide](docs/hosting.md)
has the steps, and [ADR 0047](docs/adr/0047-hosted-in-a-virtual-machine-behind-a-tunnel.md)
the protections and their limits. Before publication, `./scripts/host.sh open`
gives this Mac private access without a tunnel provider. The local and hosted
libraries are separate. `./scripts/host.sh library --replace` can refresh the
hosted copy only before the first enrollment. Make later changes and holds on
the hosted director desk.

**Resident desk** — Today, Tutor, Improvement Map, ArXive and Settings.
Read the study bundle for a gap or keep the question open. Cleared
topics appear in ArXive. Settings covers connecting an assistant, how you learn and
the podcast length, and literature topics where the server looks for papers.
Personal exam scores and reading outcomes stay separate from the flags and report
areas that guide the map. Once the program has approved it, Today offers an
optional weekly view of broad topics chosen by other residents.
The [group privacy rules](docs/adr/0043-director-library-and-review-topics.md)
exclude private questions and individual activity. Participation is optional.

**Director desk** — Stage, activate, replace or hold sources. Review machine-written new material. Check curriculum
objectives for partial or missing matches. Test a set of faculty questions
against specific source editions and locations using the
[sample spreadsheet](docs/pilot-reference-questions.tsv). No director route
opens a resident workspace.

**Current limits** — The hosted profile uses verified invitation enrollment.
Institutional sign-in and live rollout need approval. Flashcards and podcasts come
only as part of a checked bundle. ABIM-style questions remain gated on validated
assistant exchanges. Socratic tutoring remains experimental. The server holds no model
key and makes no model-provider calls. See [ADR 0041](docs/adr/0041-cloud-pilot-gap-centered-architecture.md)
and [ADR 0042](docs/adr/0042-hosted-pilot-workflow.md).

The original `./scripts/dev.sh` runs the personal compatibility workspace.
Historical records remain intact until migration and export are tested.

## Why this exists

Vademecum started while I was studying for my medicine boards.

On the wards I was constantly wanting to look something up, and there was rarely time to do
it properly. A question would come up on rounds, I would open a tab on my phone, then another,
and by the end of the week there were dozens of them. They sat there until they were skimmed
or closed. Whatever I meant to learn from them mostly went with them.

At the same time I noticed when I really had room to learn in residency. It wasn't long study
blocks. It was the drive home, a gap between admissions, ten minutes before sign-out. Those
minutes were real, but nothing I had was built for them. A textbook needs a desk. A question
bank needs a session. A tab I opened on Tuesday has no idea what I got wrong on Monday.

The hosted pilot fits those moments in four ways.

- **Catch the question when it comes up.** A thought on rounds becomes a *knowledge gap flag*
  in two taps (`⌘K` on the Mac), instead of another tab.
- **Learn from the library and from current guidance.** The resident's assistant reads the library
  first, then looks things up, and writes an explanation, flashcards and a podcast for each flag,
  shaped by how that resident learns. Library quotes are checked word for word, every other line is
  marked, and the bundle gets a second check.
- **Revisit open questions.** The resident decides when a gap has been answered and clears it.
- **Keep the library current.** When an assistant finds a library text out of date, the director
  gets a note. Nothing else from a resident's bundle goes into the library.
- **Remember the learning.** Residents can see their own history, export their records
  and delete their workspace. No score feed goes to the program.
- **Stay current.** Vademecum watches PubMed for the topics and subspecialties you choose, and
  shows new literature on Today with why it matters to you.

It is a learning tool. It is not clinical decision support.

## Personal Mac compatibility

Vademecum is installed on your own Mac. Your records stay there, in
`~/Library/Application Support/Vademecum`, with export and backup built in.

- **No API key, ever.** The model is the assistant you already have: Codex (the ChatGPT app)
  or Claude, on your own plan. On the Mac, Vademecum asks your signed-in assistant to do the
  model work. In ChatGPT or Claude, the assistant in the conversation does it, through
  Vademecum's MCP tools. Vademecum never holds a key and never calls a model provider itself.
- **Checked, not trusted.** Everything a model writes is checked on your Mac before you see it:
  quotes against the source, identifiers, schemas, and how well each claim is supported.
  Anything that fails is held back.
- **On the phone, too.** An optional always-awake copy on Cloudflare syncs with the Mac. You can
  open the web app on your phone, use it from ChatGPT or Claude (voice included), and listen to
  podcast episodes while the Mac is asleep.

### Install the personal workspace

```sh
git clone https://github.com/nickbrazeau/Vademecum.git
cd Vademecum
./scripts/install.sh
```

The installer sets up Python and the web app, asks where your source folder should be, and
registers Vademecum with Codex and Claude Desktop, whichever you have. It needs macOS 14 or
later and Python 3.12 or later; Node 20 or later is optional.

Then follow the tutorials, also on the [project website](https://nicholasbrazeau.com/Vademecum/):

1. [Install and connect your assistant](docs/tutorials/01-install.md)
2. [Add your first sources](docs/tutorials/02-first-sources.md)
3. [A day with Vademecum: ten minutes at a time](docs/tutorials/03-a-day-with-vademecum.md)
4. [On your phone, and in ChatGPT or Claude](docs/tutorials/04-phone-and-assistants.md)
5. [The Improvement Map and spaced repetition](docs/tutorials/05-improvement-map.md)
6. [Your data: where it lives and who can read it](docs/tutorials/06-your-data.md)

## Where things are

| | |
|---|---|
| `apps/api` | FastAPI, resident workspaces, site membership, curriculum, retrieval and verification |
| `apps/web` | The React resident and director desks |
| `apps/mcp` | The invitation gateway, browser sign-in and assistant tools |
| `docs/hosted-pilot.md` | Local demo, staging, evaluation, release gates and recovery |
| `docs/director-library.md` | Persistent local library, folder import, editorial review and integrity checks |
| `docs/local-evaluation.md` | Resident and director walkthrough with expected results |
| `deploy/cloudflare` | The optional always-awake copy ([how to deploy it](deploy/cloudflare/README.md)) |
| `docs/adr` | Every design decision, with its reasons |
| `docs/technical-overview.md` | The full technical description: privacy boundary, configuration, tests |
| `AGENTS.md` | The product's rules, for anyone (or any coding agent) changing it |

## Roadmap

1. Rehearse one site's curriculum and resident workflows with synthetic data. Real assistants
   have [built bundles for invented residents](docs/adr/0045-gap-bundles-built-from-sources.md#the-assistant-trial-of-december-2026)
   over the full library. No faculty member has read them yet.
2. Verify institutional sign-in, permissions, privacy, support, recovery and
   retrieval quality with program leadership and IT.
3. Invite 5 residents, then 25, then 150 as the [release checks](docs/hosted-pilot.md)
   pass. Introduce generated practice only after its separate evidence checks pass.

[CI](.github/workflows/ci.yml) runs the server and web suites plus the two-site
rehearsal. Run the Chrome workflows locally before release.

## Licence

[MIT](LICENSE).
