# 0045. Each flagged gap gets a bundle the assistant builds from program sources

Accepted 23 December 2026 by the program director. This replaces the delivery half of [ADR 0044](0044-director-context-and-gap-notes.md): a resident no longer receives a pre-written study note. Enrollment, site and resident isolation, intake rules, media exclusions and the director-only library desk are unchanged.

## Decision

When a resident flags a gap, their assistant builds a **bundle** for that gap and that resident: an explanation, flashcards and a podcast script of the length the resident chose. The assistant is still the only model. Vademecum calls no provider and holds no key.

1. `build_gap_bundle` looks up the flag's topic, then its wording, and returns up to five eligible sections from active sources, fenced and labelled `E1` to `E5` with their titles, together with the gap and the resident's learning notes. No attribution, location or identifier is returned.
2. `submit_gap_bundle` accepts the bundle against a strict schema. A statement marked `source` must name a handle and quote the excerpt exactly. A statement marked `new` goes beyond the sources and may cite nothing. At least one statement must use a source. Links, media and record identifiers are refused. The podcast script must fit the resident's chosen length. A refusal names the field and echoes nothing.
3. `check_gap_bundle` and `submit_gap_bundle_check` are a second, separate turn. The assistant reads the saved bundle against the same excerpts and reports contradictions, unsafe teaching or a source that looks out of date. Any contradiction or an `unsound` verdict holds the bundle. The check can only lower standing.
4. `get_gap_bundle` returns a bundle only once it is ready, with the label *"Built by your assistant from program sources and machine checked. Not reviewed by faculty."* Statements beyond the sources are marked.
5. The resident alone clears the gap. No feedback is required.

A turn expires after 30 minutes and is used once. A changed question, profile or source voids it. Holding, replacing or changing a source withdraws every bundle built on it, including one already shown: the resident sees that a source changed and the assistant builds again. A director's hold is the only correction a person makes, so it has to reach what was already built.

## The resident's memory

`learner_profile` holds stated preferences and podcast length. Each build also receives the topics and status of the resident's other flags. Both stay in the resident's own database, are exported and deleted with it, and are never visible to a director. The bundle is stored with its flag and removed with it. It keeps the source titles, the quotes it used and opaque references for rechecking those sections. No other source text is copied into the resident database.

## Feeding the library

When a bundle passes its check, each `new` statement and each out-of-date report is recorded as a **proposal** in the site database. A proposal carries its text, the source it sits beside and the date. It carries no resident, flag, question or time of day. A proposal is never matched or sent to a resident.

A second assistant reviews proposals before any of them becomes a source. It is the director's own assistant, signed in on the director's account, and it reviews when the director asks it to. Vademecum has no model, so nothing is reviewed unprompted.

1. `review_source_proposals` returns up to eight proposals, labelled `P1` to `P8`, each with the source passage it sits beside.
2. `submit_source_proposal_review` takes one verdict for each: `accept`, `reject` with a reason, or `unsure`.
3. An accepted proposal becomes an active source at once. Its title ends in "· Addition" or "· Correction" and its attribution reads *"Machine written from a resident study bundle and reviewed by a second assistant. Not reviewed by faculty."*
4. A rejected proposal is closed with its reason. An unsure proposal waits for the director and is not offered to the assistant again.

These two tools are the only director tools an assistant can use. Everything else on the director desk stays in the browser. There the **New material** page lists what is waiting, what the second assistant added and how many it rejected. The director can stage a waiting proposal on hold or dismiss it, and can open any added source to read it or put it on hold.

A correction is added beside the source it disputes. The original is not changed or held. The director decides which stands.

The director chose this on 23 December 2026 in place of a hold on every proposal. Machine text can now become the source for a later bundle with no person reading it first. The periodic faculty audit of sources is the human check in this design, and the **Added by the second assistant** list is where that audit starts.

## What this overrides

- Source text now enters the resident's assistant conversation, under that edition's terms. This needs rights for assistant use on every active source. The director confirmed this for all active sources on 23 December 2026.
- No person reads a bundle before the resident does. The server checks quotes and structure, not clinical correctness. The second check is made by the same assistant in a separate turn. Never describe a bundle as approved, verified or clinically validated.
- Flagging a gap is the resident's request to build. The earlier preview-and-consent step applies to personal builds only.
- A bundle is generated practice kept per flag. It is not a bank: there is no schedule, score or due count.
- In a small program a director reading proposals may guess that someone asked about a topic. Proposals are date-only and deduplicated to limit this. Review them in batches.
- The second assistant judges a proposal from its own knowledge and the passage beside it. The server checks only the shape of its answer. An accepted source is machine written and machine reviewed. Never describe it as faculty reviewed, verified or validated.
- The director's assistant conversation receives proposal text and the passages beside it, under that edition's terms.

## Done since

- The study-note routes, tools and table are gone. The director's library held no approved note. A library that does hold one stops at that migration, unchanged, so that nothing a person wrote is dropped unread.
- The server reads the podcast aloud ([ADR 0046](0046-a-bundles-podcast-is-read-aloud-on-the-server.md)).
- Residents are hosted in a virtual machine behind a tunnel on the director's own server ([ADR 0047](0047-hosted-in-a-virtual-machine-behind-a-tunnel.md)). The Cloudflare copy is not used for them.

## Not yet done

No bundle has yet been built by a real assistant against the full library.
