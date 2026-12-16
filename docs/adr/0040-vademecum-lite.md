# 0040 — Vademecum lite: encyclopedia and podcasts

Status: accepted, 2026-12-16.

## Decision

Preserve the complete current product at commit `9ec6541` on branch
`vademecum-version-1` and annotated tag `vademecum-v1`. Develop the smaller edition on
`vademecum-lite`, and tag its initial completed checkpoint `vademecum-lite-v1`.

Lite centers on generating a cited encyclopedia from the learner's sources, then generating
podcast scripts and audio from those pages. Source intake, evidence checks, notes, gap flags,
public literature, model connection, settings, sync, export and backup support that work.

Remove active question banks, flashcards, board and Socratic tutors, grading, exam reports,
learner scores and the Improvement Map. Remove their navigation, API and assistant-tool
entry points. Source synthesis must not draft or store questions, and encyclopedia refresh
must not generate board questions or flashcards. Background jobs must follow the same scope.

## Data and compatibility

This is a code edition, not a destructive data migration. Preserve historical tables,
checksummed migrations and stored records so exports, backups and recovery continue to work.
Some internal helpers and historical ADRs remain; they do not expose those features in lite.
Opening lite against a workspace must not delete its questions, cards, attempts or sessions.

The safety boundaries stay: signed-in assistants perform model work without a model API key,
source quotes and evidence are checked, consent covers specific excerpts, and learner records
remain isolated. No deployment or replacement of a running cloud copy is part of this fork.

## Consequences

The app presents Today, Encyclopedia, Podcasts, Notes, Foundation and Settings. Today supports
reading and generation rather than recall practice. The source-to-page-to-podcast path receives
the product's attention. The full learning product remains recoverable from its version-1
bookmark and its original branch.
