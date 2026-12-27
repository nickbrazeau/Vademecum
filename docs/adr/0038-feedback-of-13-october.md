# ADR 0038 — The owner's feedback of 13 October: lectures, topics ready, gaps first

- Status: accepted
- Hosted service: replaced by [ADR 0041](0041-cloud-pilot-gap-centered-architecture.md) on 21 December 2026. This record holds for the personal Mac workspace only.
- Date: 2026-10-13
- Amends ADR 0025 (the Socratic tutor and podcasts), 0027 (pronunciation) and 0037 (the rubric).

## Context

On the owner's data:

- Podcast scripts discussed the page itself: "The page does not specify…", "Does the page also
  tell us…".
- Kokoro voiced every episode, so the pronunciation list was in use; it was missing words.
- Of six Socratic sessions on Source, one was graded. The others ended, or were replaced by a
  new start, after no answer or one, and an ended session was never graded.
- A session began with a wait for the first question, longest on the phone through the relay.

## Decisions

**Podcasts are lectures on a topic.**
- The pages are the hosts' source notes, not the subject. The episode teaches the topic; it never
  reviews, summarises or critiques a page, and never says what a page lacks.
- The server drops any line that talks about "the page", "the encyclopedia", "our notes" or
  "the material".

**Pronunciation the model supplies.**
- The script names each hard medical word in it with a sound-alike spelling.
- The spellings are kept in `voices/lexicon-learned.tsv`, so the list grows with every episode.
  The owner's own entries win over them, and the built-in ones win too.
- Pronunciations shows the learned words beside the owner's.

**Gaps first.**
- One ranking serves the Socratic tutor and the podcast: the learner model's need (ADR 0031),
  with open flags first, then areas below the mark.
- "From my improvement areas" and a Socratic session with no page named take from it.

**Socratic topics, ready in advance.**
- A session is a **case** or a **guideline review**.
- Source writes several openings at once, in one model turn: the presentation, or the
  guideline question, and the first question, from the top of the ranking. It writes them when
  the owner chooses **Prepare topics**, with the disclosure in view. From then on it writes more
  after each finished session when fewer than four are left, until the owner chooses **Stop**.
- The owner picks one from a list, on the Mac, the phone or in ChatGPT
  (`socratic_start(opening_id=…)`). The first question is already written, so the session
  starts without waiting for a model or for the Mac.
- `socratic_openings` (migration 0023) is the Mac's; a session records the opening it began
  from, and an opening used once leaves the list.
- No timer is added: openings are written on the owner's **Prepare topics**, or after a session
  they finished, under the consent that button gave.

**Graded at the end, and the gaps carried forward.**
- Ending a session with at least one answer asks the tutor to grade it. Only a session with no
  answer is simply dropped.
- A session replaced by a new start is kept as ended and is graded too, on Source.
- A session ended but not yet graded says nothing to the learner model until it is graded.
- Each gap is filed against the page it names, not only the session's topic.
- A gap already open is not filed twice: the grade says **still open** beside it, and **new**
  beside the rest.
- These flags rank the next topics and episodes, on the Mac and the phone alike.

## Follow-up, 15 October

- **Socratic tutor:** pasting in a conversation from ChatGPT or Claude is gone from the page;
  `socratic_save` remains for the assistants.
  - The topic list is full width and larger.
  - The link to the Improvement Map is gone.
  - On the phone the tutor is ChatGPT or Claude, with no typed tutor; on the Mac the typed
    tutor stays.
- **Podcasts asked for on the phone:** no podcast was being made, because the cloud copy has no
  model and refused the request.
  - It now keeps the request as a draft.
  - Source, on its next sync, writes it within about a minute and voices it, under the same
    disclosure.

## Follow-up, 16 October

- **Experimental** is a tab of its own, and holds the Socratic tutor. Links to it from the
  Improvement Map and from a suggested step land there.
- The **Tutor** opens on two choices: Board questions and Flashcards.
  - Flashcards are no longer a tab.
  - A saved tab choice naming them means the Tutor.
  - `/flashcards` opens the Tutor on its flashcards.
