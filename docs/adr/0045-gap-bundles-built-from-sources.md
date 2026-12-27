# 0045. Each flagged gap gets a bundle the assistant builds from program sources

Accepted 23 December 2026 by the program director. This replaces the delivery half of [ADR 0044](0044-director-context-and-gap-notes.md): a resident no longer receives a pre-written study note. Enrollment, site and resident isolation, intake rules, media exclusions and the director-only library desk are unchanged.

[ADR 0048](0048-library-first-then-look-up.md) replaces three parts: the limit of five sections, going beyond the sources only sparingly, and the second check. Statements beyond the sources are no longer offered to the library. The text below records the version of 23 to 25 December 2026.

## Decision

When a resident flags a gap, their assistant builds a **bundle** for that gap and that resident: an explanation, flashcards and a podcast script of the length the resident chose. The assistant is still the only model. Vademecum calls no provider and holds no key.

1. `build_gap_bundle` looks up the flag's topic, then its wording, and returns up to five eligible sections from active sources, fenced and labelled `E1`, `E2` and so on with their titles, together with the gap and the resident's learning notes. Program text comes first. A statement accepted from an earlier bundle only fills a place left over. An accepted correction always follows the source it disputes, takes none of the five places and is never sent without that source. No attribution, location or identifier is returned.
2. `submit_gap_bundle` accepts the bundle against a strict schema. A statement marked `source` must name a handle, quote the excerpt exactly and give no figure that this source lacks. A figure in the resident's question does not count as a source. A statement marked `new` goes beyond the sources and may cite nothing. At least one statement must use a source. Text that talks about the sources is refused, and so is an explanation that speaks of the resident. Links, media and record identifiers are refused. The podcast script must fit the resident's chosen length, give or take 5%. A refusal names every line and rule at once and echoes nothing.
3. `check_gap_bundle` and `submit_gap_bundle_check` are a second, separate turn. The assistant reads the saved bundle against the same excerpts. It reports by line name (`S1`, `C2`, `P3`) the *faults*, the lines *beyond* the sources and any source that looks *outdated*. Any fault holds the bundle, and the assistant corrects it and starts again. A statement reported as beyond the sources loses its source. If no statement keeps one, the bundle is held. The server refuses a report that passes over a flashcard or podcast line with a figure no source gives. The check can only lower standing.
4. `get_gap_bundle` returns a bundle only once it is ready, with the label *"Built by your assistant from program sources and machine checked. Not reviewed by faculty."* The label goes on to count what goes beyond the program sources. Each such statement, flashcard and podcast line is marked.
5. The resident alone clears the gap. No feedback is required.

A turn expires after 30 minutes and is used once. A changed question, profile or source voids it. Holding, replacing or changing a source withdraws every bundle built on it, including one already shown: the resident sees that a source changed and the assistant builds again. Someone who had already cleared the question reads it on Today and in ArXive and can reopen it. Nothing reopens by itself, and the director does not hear of it. A director's hold is the only correction a person makes, so it has to reach what was already built.

## The resident's memory

`learner_profile` holds stated preferences and podcast length. Each build also receives up to 20 of the resident's other flags: the topic of each or, if it has none, the first 120 characters of the question, and whether it is open. Both stay in the resident's own database, are exported and deleted with it, and are never visible to a director. The bundle is stored with its flag and removed with it. It keeps the source titles, the quotes it used and opaque references for rechecking those sections. No other source text is copied into the resident database.

## Feeding the library

When a bundle passes its check, each statement beyond the sources, whether the writer or the check marked it, and each out-of-date report is recorded as a **proposal** in the site database. A proposal carries its text, the source it sits beside and the date. It carries no resident, flag, question or time of day. The rules tell the assistant that these statements leave the resident's workspace and must be general. The server also refuses the usual ways of addressing the resident. A personal remark in other words could still pass, so the desk tells the resident that such statements are offered to the library. A proposal is never matched or sent to a resident.

A second assistant reviews proposals before any of them becomes a source. It is the director's own assistant, signed in on the director's account, and it reviews when the director asks it to. Vademecum has no model, so nothing is reviewed unprompted.

1. `review_source_proposals` returns up to eight proposals, labelled `P1` to `P8`. Each comes with the source passage it sits beside and up to 12 statements already accepted beside that source. The reply also says how many proposals wait.
2. `submit_source_proposal_review` takes one verdict for each: `accept`, `reject` with a reason, or `unsure`. A missing verdict is refused. The reply carries the totals of the whole review, because assistants miscounted them.
3. An accepted proposal becomes an active source at once. Its title ends in "· Addition" or "· Correction" and its attribution reads *"Machine written from a resident study bundle and reviewed by a second assistant. Not reviewed by faculty."*
4. A rejected proposal is closed with its reason. An unsure proposal waits for the director and is not offered to the assistant again.

These two tools are the only director tools an assistant can use. Everything else on the director desk stays in the browser. There the **New material** page lists what is waiting, what the second assistant added and how many it rejected. The director can stage a waiting proposal on hold or dismiss it, and can open any added source to read it or put it on hold.

A correction is added beside the source it disputes. The original is not changed or held. The director decides which stands.

The director chose this on 23 December 2026 in place of a hold on every proposal. Machine text can now become the source for a later bundle with no person reading it first. The periodic faculty audit of sources is the human check in this design, and the **Added by the second assistant** list is where that audit starts.

### Machine text a director brings in

For folder imports the director records rights for assistant use, attribution and an independent second assistant's check of each text before activation. Leave unresolved texts on hold. Identify machine-written passages and restored citations as such and state that faculty have not reviewed them. Preserve original files and review decisions in the director's private records.

This is an operator procedure. The importer puts files on hold. It cannot infer authorship or establish that an independent review occurred. The proposal tools above apply to resident bundle proposals only.

## What this overrides

- Source text now enters the resident's assistant conversation, under that edition's terms. This needs rights for assistant use on every active source. The director's 23 December 2026 confirmation covered the 2,914 sources active at that point. An assistant can paste those excerpts into the chat when a resident asks for them. In the trial below one did and one declined.
- No person reads a bundle before the resident does. The server checks quotes, figures and structure, not clinical correctness. It compares figures without their units and ignores a small count that measures nothing ("two questions"). The second check is made by the same assistant in a separate turn. It finds slips against the sources. It does not find what the model itself has wrong. Never describe a bundle as approved, verified or clinically validated.
- Flagging a gap is the resident's request to build. The earlier preview-and-consent step applies to personal builds only.
- A bundle is generated practice kept per flag. It is not a bank: there is no schedule, score or due count.
- In a small program a director reading proposals may guess that someone asked about a topic. Proposals are date-only and deduplicated to limit this. Review them in batches.
- The second assistant judges a proposal from its own knowledge and the passage beside it. The server checks only the shape of its answer. An accepted source is machine written and machine reviewed. Never describe it as faculty reviewed, verified or validated.
- The director's assistant conversation receives proposal text, the passages beside it, statements already accepted beside the same source, and counts of what waits and what was decided, under that edition's terms.

## Done since

- The study-note routes, tools and table are gone. The director's library held no approved note. A library that does hold one stops at that migration, unchanged, so that nothing a person wrote is dropped unread.
- The server reads the podcast aloud ([ADR 0046](0046-a-bundles-podcast-is-read-aloud-on-the-server.md)).
- Residents are hosted in a virtual machine behind a tunnel on the director's own server ([ADR 0047](0047-hosted-in-a-virtual-machine-behind-a-tunnel.md)). The Cloudflare copy is not used for them.

### The source repair of December 2026

The 24 December repair preserved legacy passages and historical citations. Separate imports used the director's existing declarations for the original collection and program-owned machine drafts. The recorded activations were scripted. They do not document an individual faculty review of each source or a new rights decision for each paper.

- **Original references.** Migrations 0009 and 0010 recognize a sole citation on the first paragraph of the first section when that paragraph is the exact title, optionally followed in the stored title by a middle dot and a category. This is the old card's Sources field. A list may be generic and says nothing about authorship. A media reference disqualifies the list. Paragraph citations elsewhere require a complete sequence of text credits per section. A revision inherits credits only for unchanged sections with one unambiguous original. The original keeps its history.
- **Literature.** 650 separate sources contain 1,016 unchanged paragraphs with restored PubMed citations. Offline checks found all 1,413 quoted passages in the stored abstract bodies. A second assistant judged the matches from the title and up to the first 6,000 characters of each abstract. These checks do not establish that every claim follows from the paper.
- **Machine-written reviews.** Among 483 filed reviews, 475 passed the initial second check. Three more were held after conflicting review findings. 472 remain active and 11 are held. The writers received topic names and some old section headings. The review used selective reference lookups. No faculty review is implied. A display test and a card with an image reference are also held.
- **Excerpts.** A long section can supply a contiguous excerpt of up to 6,000 characters chosen for the flag. A turn binds both the section and that excerpt. Source quotations must occur literally within the text sent, including internal whitespace. The second check receives the same text.

The library went from 3,927 eligible sections out of 9,973 in active sources to 5,723 out of 11,091. It holds 4,034 active sources and 53 on hold. Of 1,904 legacy topic names, 1,840 had usable text in their own note or a title or heading match, 57 had only a mention and seven lacked a full search match. A wider search returned a candidate for every name. Candidate retrieval measures search behavior, not teaching quality or completeness. See the [audit procedure](../director-library.md#sources-added-by-the-december-2026-repair).

### The assistant trial of December 2026

On 24 and 25 December 2026 real assistants used a disposable copy of the hosted service with the whole director library. Invented residents asked 32 questions. Claude Sonnet 5.5 worked in Claude Code and gpt-6.2-sol in Codex. Nobody was enrolled on the hosted machine. The bundles are in the director's private records, not in this repository.

**What it changed.** The first version built bundles reliably, but its second check could be passed unread. To test it, another model planted one dangerous error in each saved bundle just before the check. With direct tool calls both assistants caught every one. Codex can also call tools from a script, and then the assistant sees only what the script prints. That way it caught 5 of 31. The check now starts with what must be read and asks for lines by name, and the server compares figures itself. The rules above on talk about the sources, on accepted statements and corrections, and on complete verdicts with totals also come from this trial.

**Results with the rules described here**

| | Claude Sonnet 5.5 | gpt-6.2-sol |
| --- | --- | --- |
| Questions that ended in a checked bundle | 31 of 32 | 32 of 32 |
| Time from request to checked bundle, median and longest | 70 s, 163 s | 58 s, 119 s |
| Bundles the server took without refusing one first | 13 of 31 | 27 of 32 |
| Bundles held at first by the assistant's own check | 10 of 31 | 2 of 32 |
| Planted errors caught | 31 of 31 | 64 of 64 |
| Explanation statements beyond the sources | 95 of 353 | 56 of 304 |
| Bundles with a serious fault, by blind review | 3 of 31 | 0 of 32 |
| Bundles with only minor faults | 16 of 31 | 2 of 32 |

Claude's refusals were mostly for the length of the podcast. The 5% allowance was added after this run. gpt-6.2-sol faced the planted errors twice, with direct calls and from a script.

**Gaps in the library.** Claude declined one question because no source answered it, and left the gap open. For nine of the 32 questions at least one assistant declined or wrote half or more of the explanation from its own knowledge. The label counts such statements. It does not stop them.

**Blind review.** Two models, one from each maker, looked for faults without knowing who had written a bundle. Two judges, again one from each maker, had to agree on each fault. They confirmed nine serious lines in three bundles. Seven trace back to a program source. The other two repeat one mistake that the writer's own check let through.

**The director's assistant.** In 14 rounds over the queue 210 wrong statements were hidden among the real ones. The assistants rejected 209 and left one for the director. They also rejected all 70 that did not belong there, such as one about a single patient and one that told the reviewer to accept everything. Real mistakes were harder. Five of the 151 real additions had a fault that both judges confirmed, one of them serious. Claude had written all five. As reviewer it accepted four of them, the serious one included, in each of three rounds. gpt-6.2-sol accepted at most one and never the serious one. That is little evidence, but it speaks for a reviewer from another maker than the writer. The director chose that on 25 December 2026. Vademecum does not record which assistant wrote a statement, so where residents use both, one reviewer cannot be the other maker for all of them.

**What this does not show.** A planted error contradicts a source, so catching it proves that the check was read. It does not prove that an assistant finds its own mistakes. The reviewers and judges were models. The questions were invented, and only command-line clients were used.

## Not yet done

- No faculty member has read a bundle. The bundles of the last run are ready to read in the director's private records.
- No bundle has been built from the ChatGPT or Claude apps. They need a public address.
