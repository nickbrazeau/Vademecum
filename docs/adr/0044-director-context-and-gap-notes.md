# 0044. The director library supplies context for separate study notes

Accepted 22 December 2026. [ADR 0045](0045-gap-bundles-built-from-sources.md) replaced the study notes a day later; the rules for what enters the library and who can see it still apply. This changes source access and reading in ADRs 0041–0043. Enrollment, isolation, opt-in weekly topics and consent rules still apply.

## Decision

A program owns a **director-only text library**. Residents can open a teaching note through their own saved, open gap. They cannot sign in to the local preparation library, search the hosted collection, choose a source identifier or receive an article, locator, attribution or image. The assistant has the same restriction. Enrollment in the hosted resident workspace confers no source access.

## Two indexes

1. The site full-text index contains titles, locations and text. The director can inspect held material separately. Only current, active, rights-confirmed and attributed text in the same active site can supply context. An exclusion fingerprint, slide, image or mixed media credit disqualifies a match. When a legacy source has paragraph credits, each paragraph in a candidate section needs its own usable credit. Ordinary directly attributed sources use the document's permission and attribution. The system checks identity and integrity. Faculty still have to check the original, clinical accuracy, currency and reuse rights.
2. A director authors and explicitly approves a short, independent note for a topic, tied to a particular section, its credits, source version, revision and hashes. The index permits multiple topics per section and a single current note per normalized topic per site. The key preserves order, numbers, comparison signs, negatives and qualifiers. It ignores capitalization, repeated spaces, some introductory phrases and terminal sentence punctuation. It expands only listed equivalents such as DKA and diabetic ketoacidosis. A different question can remain unanswered.

On an explicit study request, the server resolves the current resident's open flag. Without an approved note it may assemble up to five complete candidate sections in memory for future authoring. These never enter a learner response, a conversation, a director queue or a log. Only a current, intact approval for the same key returns teaching text and a review token. Otherwise the response is unavailable, even on an exact article match. Today checks availability without searching for candidates. A director can test a program-supplied topic independently, review a candidate and draft a note. The director never sees who has a gap, its text or how often a topic was requested.

The browser and assistant can record a review using the flag-bound token. The service checks both the open flag and the source again. The personal receipt uses the note identifier and source revision in the existing reference columns. Reading has no grade. Only a resident clears a flag. Holding or superseding the source withdraws its notes. Reactivation requires fresh approval. A previous transcript or downloaded copy cannot be recalled.

## Intake and recovery

Both staging paths reject presentation formats and standalone images. Presentation metadata, slide layouts and recognizable media markup are additional rejection checks. They cannot identify every disguised presentation or patient detail. The operator must inspect inputs. A legacy import discards figure references without opening image files. The local director launcher refuses old stores containing media. A file fingerprint block prevents an unchanged withdrawn import from returning under a different name. Preserve originals unless the owner authorizes a specific deletion. Never restore withdrawn content.

## Evaluation

Run the local inventory against the public blueprint map only. Domain counts measure candidate text, independently of student records and note availability. Use faculty examples for retrieval testing without saving the questions or results. A matched section has no automatic teaching or evidence status. No generation job, external model request or new practice permission follows from an open flag. Future assistant exchanges must preserve these access limits and the existing consent, verification and evidence rules.
