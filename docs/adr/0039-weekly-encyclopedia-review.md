# ADR 0039 — The weekly review of the encyclopedia

- Status: accepted
- Hosted service: replaced by [ADR 0041](0041-cloud-pilot-gap-centered-architecture.md) on 21 December 2026. This record holds for the personal Mac workspace only.
- Date: 2026-10-14
- Amends ADR 0023 (the encyclopedia), 0033 (building in the background) and 0035 (one page per subject).

## Context

The owner asked for a continual review, at least weekly, that looks over the encyclopedia for
chances to update, consolidate and optimise it. Until now a page was written again only when its
points changed or on "Compile now", and pages were regrouped only after a hundred new ones, so a
page written well once stayed as it was, and a literature section reviewed once stayed reviewed.

## Decisions

**The review decides what needs work; the compile writes it.** Once a week the pages are looked
over shelf by shelf (by subspecialty, up to forty pages a turn) from their contents view: title,
summary, section headings, point count, the date the literature was last searched, and whether
the owner edited the page. Never a paragraph. One checked turn per shelf returns:

- `merges`: pages a resident would expect on one page, folded exactly as ADR 0035 folds them
  (two pages the owner edited are never folded together; a fold stays under the page size);
- `rewrites`: a page, a kind (`update`, `consolidate`, `reorganise`) and a note of at most 240
  characters on organisation and scope. The request makes the page due; the ordinary compile
  writes it again with the note fenced beside the points, re-searches its literature, and
  clears the request only once the page is written.

No schema field lets the review write page text or assert anything about a fact; a rewrite says
only what the points and abstracts say, under the compile's own checks. Nothing is deleted.
Pages the owner edited are never sent to be rewritten. At most forty rewrites are asked per pass.

**When.** A pass is due when none has started in the last seven days, so the week runs from start to start. It runs inside the
encyclopedia refresh, before compiling, at most six turns a refresh, and resumes page by page; a
shelf whose turn failed is asked again next time. Because the refresh follows builds, an idle
background builder also runs it when it is due. It runs only on the Mac's own model connection,
under the background-building consent, whose disclosure and the Compile card's now say what the
review sends. Host mode never runs it.

**Visible.** The Encyclopedia's Compiling card and Today's page card carry one line: the last
review, how many pages it merged and sent to be written again, and how many still wait.

## Consequences

The first pass on a large encyclopedia is due at once: on 616 pages, about twenty-three review turns (one or more per
subspecialty) spread over a few refreshes, then up to forty recompiles. Seeing only the contents view keeps the
pass cheap but means the review judges a page by its outline; repetition inside paragraphs is
caught only when the outline shows it.
