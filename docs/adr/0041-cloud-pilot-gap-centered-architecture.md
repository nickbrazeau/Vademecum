# ADR 0041: cloud pilot, common knowledge and explicit-gap practice

**Status:** Accepted  
**Date:** 2026-12-21

**Amended 30 December 2026.** [ADR 0055](0055-personal-and-program-workspaces.md) withdraws the
decision to retire the personal workspace. The restrictions on the program service still apply.

## Decision

The first hosted release is a multi-site learning service for approximately 150
residents. Each resident has a sealed workspace containing their own learning
plan, flags, learning outcomes and board-score history. A site has one shared
knowledge repository containing only material the program is allowed to use and
has licensed or owns. Shared knowledge is indexed once and searched with a
site-scoped full-text index; it is not copied into an individual encyclopedia.

The resident owns the plan. The program may add required plan items, but a
resident may not edit or remove those items. A resident explicitly records a
knowledge-gap flag. Vademecum does not infer a new gap from a wrong answer,
usage pattern or generated content.

Board questions, flashcards and podcast work are ephemeral practice sessions
created only from an open resident flag. They are not reusable banks and are
not persisted as generated question/card artifacts. The durable records are:

- the flag that requested practice;
- the practice session metadata and its expiry;
- the learning outcome; and
- the resident's board-exam score and date/label, when supplied.

> **Note of 26 December 2026.** [ADR 0045](0045-gap-bundles-built-from-sources.md) replaced this part two days later.
> A resident now gets a study bundle with an explanation, flashcards and a podcast. It is stored with the flag it was
> built for and is deleted with it. [ADR 0052](0052-practice-questions-on-a-finished-bundle.md) adds practice questions
> to a finished bundle, kept in the same way. They are switched off.

The first release supports ABIM-style practice, podcasts, explicit outcomes and
board-score tracking. Socratic tutoring is experimental and is not part of the
primary release promise. The common repository accepts only public-domain,
open-license or institution-owned material; unlicensed copyrighted source
material is rejected at ingestion.

## Boundaries

The server remains a client of the learner's assistant for model work. It holds
no OpenAI or Anthropic key and makes no provider model call. A model-assisted
workflow must use the existing pending/submit contract, with the server
validating the returned structure and all source/evidence anchors. The cloud
pilot must not silently introduce a provider API as a shortcut for generation.
Before production pilot onboarding, the team must choose and document whether
the resident's assistant can reach the hosted MCP endpoint directly or whether
the service will use an approved institution-hosted model integration. That is
an explicit deployment decision, not an implementation detail.

Resident data is isolated by one workspace database and connection per
resident. The shared database stores site membership and site knowledge only.
The first slice uses the existing token resolver and host-driven MCP flow;
Duke NetID/SSO and invitation administration are the next authentication
vertical slice. The site identifier is configuration, not resident input, and
is never returned in resident-facing records.

## What changed from the old product

The individual encyclopedia, durable generated board-question bank, durable
flashcard bank, automatic gap discovery and regular Socratic tutor are retired
from the current product direction. Their historical tables and routes remain
temporarily for migration safety and compatibility while the replacement flows
are tested. No migration deletes or transforms the only copy of existing data.
Once the pilot flows have a data migration/export path, remove the old active
routes, MCP tools, web pages, storage modules and background jobs in a separate
deletion change. A code search for encyclopedia, flashcard, automatic filing,
learner-model scheduling and production Socratic dependencies is part of that
exit review.

## Consequences

The common repository has a clear operational owner: the site/program. It can
serve many residents without duplicating source text. Resident-specific
learning history remains portable and deletable. Generated practice is cheaper
to retain and easier to replace as models improve, but the service must retain
enough outcome metadata to evaluate learning and board-score change.

The current implementation adds the first vertical slice:

- `vademecum-common.sqlite3` for site membership and licensed knowledge;
- resident learning-plan and plan-item records;
- explicit-gap session records with a short expiry;
- durable learning events and board scores; and
- API/MCP tools for plans, gap practice, outcomes, scores and common-knowledge
  search.

The next slices are program administration (required objectives and source
ingestion), Duke NetID/invitation authentication, retention at graduation,
site-level reporting, and deletion of the retired product surface.
