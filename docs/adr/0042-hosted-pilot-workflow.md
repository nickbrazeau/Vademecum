# ADR 0042 — A site library that answers a resident's flag

## Decision

Deliver a rehearsal of one complete teaching workflow before onboarding a program.
The first useful result is a resident finding a cited passage for a question they
chose, with control over when that question is resolved. The program can find
holes in its own teaching material without seeing who is studying what.

1. Start an explicitly enabled hosted pilot with an isolated data directory.
   Use the existing invitation gateway and a separate operator enrollment step.
   Resolve site, role, status and end of access before opening a workspace.
   There is no automatic site assignment. A director uses only shared storage.
2. Let a director manage versioned, rights-confirmed teaching material and
   shared required objectives. Compare those objectives to the published
   passages using the same search a resident uses. The director can add or
   replace material and check again. Faculty can test a reference sheet against
   the first five matches and check for unexpected results. These examples are
   transient. No resident search or flag feeds this view.
3. Let a resident start from a private flag, see where search terms matched,
   inspect the exact source and locator, and record a review. Keep a partial
   or missing match open for another search. Only an explicit resident action
   clears the gap. Show reviewed and cleared topics in ArXive.
4. Rehearse the full path on synthetic accounts, including cross-site denials,
   suspended and expired access, changed sources, private export and deletion.
   Include a repeatable 10,000-passage exercise with concurrent readers.
   Establish rollout gates and rollback steps before any live enrollment.

## Boundaries

This is a separate, opt-in hosted profile under ADR 0041. Personal workspaces
remain available in their original deployment. No automatic migration, copy of
resident text into the site database, model service, or publisher fetch is part
of this workflow. Program objectives are common curriculum projected into the
plan on read. They never require a director to open a resident's plan.

The pilot diagram's three branches are a retrieval decision. A term match
cannot establish that a passage answers the question, or that it is clinically
sound. Partial and absent matches must be visible. The resident can refine the
search or leave the gap open. A director can supply missing teaching material
against program objectives. A review records a reading action, never a grade.
Evidence-gated generation, institutional identity integration and live rollout
have separate release gates.
