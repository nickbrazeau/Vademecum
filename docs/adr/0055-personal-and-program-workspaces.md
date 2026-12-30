# ADR 0055 — Keep personal study and program study separate

Accepted 30 December 2026. This amends the retirement decision in
[ADR 0041](0041-cloud-pilot-gap-centered-architecture.md).

## Decision

Support two ways to use Vademecum from one checkout. A person may use both.
The service configuration selects the workspace. A bookmark, assistant request or
browser preference cannot change that selection.

### Personal study

One learner keeps their original Mac workspace, including source piles, build history,
cited encyclopedia, board questions, flashcards, notes, podcasts and review history.
The learner decides what to build and sees the excerpts before consenting. Their assistant
uses the personal tools and instructions. The personal desk restores their saved tabs and
order, with Today and Settings always available.

Use `./scripts/dev.sh --personal` to open this workspace from a checkout. The default
`./scripts/dev.sh` still works with the original settings. The explicit personal command
checks the configured source computer and ports before starting. The local assistant
requires a single-owner API. Account controls stay in the local browser.

### Program study

Use `./scripts/dev.sh --pilot` for a disposable resident and director rehearsal.
For routine service use the [managed Linux deployment](../managed-linux.md).
The hosted profile requires multi tenancy, host mode, its own records directory and
an enrolled role. A resident owns their plan, flags, bundles and history. A director
manages the site's teaching text. Neither role can open personal builds or notebooks
through the program. A resident flag still requests its own study bundle under
[ADR 0053](0053-a-flag-requests-a-study-bundle.md).

## Consequences

- Keep the two record stores independent. There is no automatic import, account link
  or synchronization between them. Never open a marked program directory as personal
  or initialize a program over personal records.
- The personal assistant can search the owner's material. Residents request bundles
  without browsing the site library. The older shared configuration retains its own
  search tool for existing installations.
- The local assistant and the program gateway identify their required profile on
  requests, including after a restart. The desk resolves the server profile before
  reading a personal draft or loading preferences. Program access still requires the
  existing membership and role checks on every request.
- Test personal study and both program roles with separate synthetic data. Keep
  program assistant rules, network restrictions and rollout approvals in force.
