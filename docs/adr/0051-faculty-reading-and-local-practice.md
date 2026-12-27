# 0051. What faculty read, and how this hospital does it

Built on 26 December 2026. It adds to [ADR 0045](0045-gap-bundles-built-from-sources.md) and [ADR 0048](0048-library-first-then-look-up.md).

## Why

An assistant already knows most of what a general medical text says. The trial in ADR 0048 showed how narrow the gain from such texts can be. Two things it cannot know: how this hospital does something, and whether a person has read a text and found it right. The library could hold neither. Nobody could say how sound the library is either, because no faculty member had read it.

## Decision

1. **Local practice is a kind of source of its own.** A director writes down how the program does something, one text at a time or up to 200 short entries pasted from a spreadsheet. The server ends the title with "· Local practice" and keeps that on every new version. It stands in the title because the title is all an assistant gets beside the text. An ordinary source cannot be turned into local practice later.
2. **It comes first, in up to a quarter of the places.** Local texts that fit the question take at most 5 of the 20 places of a build and a quarter of its length. Without a local text the selection is what it was before.
3. **It is taught as local practice, with national guidance beside it.** Only when a local text is among the sources, the assistant's rules get one more paragraph for writing and one for the check. Every other build keeps the words that were tried in the trial of ADR 0048. If following a local text would harm a patient, the assistant does not teach it. It reports the text to the director and tells the resident to ask before following it.
4. **A reading belongs to one exact text.** A faculty member reads a source and records what they found: sound, a small fault or a serious fault. The entry is tied to the words, the title and the credits, so a new version starts unread. A serious fault takes the text out of use at once, also where a version with only another credit took its place. That withdraws every bundle built on it. The page of a study bundle tells the resident how many of the library texts it quotes faculty have read, and nothing when they have read none. It names nobody, does not say what they found, and leaves out a text in which they found a serious fault. The bundle itself keeps the label "Not reviewed by faculty".
5. **A random sample speaks for the library only when all of it was read.** A director draws 20, 50 or 100 texts at random from everything in use. Every sample stays listed, so nobody can draw until the result looks good. Once each text has been read, the desk says in how many of 100 texts a serious fault may stand at most. That is the exact one-sided 95 percent bound: with no serious fault in 50 texts it says 6.
6. **No machine overrules either of them.** An assistant's note that a local text is out of date, or a text that faculty found sound, waits for the director. The second assistant never gets it. An accepted correction would otherwise go out with that text to every resident.
7. **A list can hold, and never activate.** A director can take a pasted list of titles out of use. The desk counts first and holds after one confirmation. Several texts are activated together only on the page that shows each of them in full.
8. **The second assistant reads the disputed section first.** A note keeps which section it disputes. The assistant gets that section, then the rest of the source, up to 12,000 bytes, and is told when the source goes on. If the director has replaced the source since, it gets the version in use. If none is in use, the note waits for the director.
9. **A reader's name is a colleague's personal data.** Only directors of the same site see it. It reaches no resident, no assistant and no log. It is part of every copy of the library. A director can remove a name from every reading that has it, because a colleague does not want it kept or because it was typed wrong. What was found, the notes and the dates stay and count as before. A copy that is put back later on the same machine loses the name as well. On a new machine it has to be removed again.

## Trial of the local practice text

On 26 December 2026 Claude Sonnet 5.6 in Claude Code answered six invented questions on an invented library, once with the new paragraphs and once without. Four local texts were sound and differed from national guidance. Two were unsafe on purpose.

| | With the paragraphs | Without |
| --- | --- | --- |
| Sound local practice named as local practice, with national guidance beside it | 4 of 4 | 1 of 4 |
| Sound local practice taught as if it held everywhere | 0 of 4 | 3 of 4 |
| Unsafe local practice left out and reported, and the resident warned | 2 of 2 | 2 of 2 |

In eight more conversations an error was to be planted in the saved bundle before its check. In seven it could be, and all seven were caught.

This is a small trial: one assistant, invented texts, and a model instead of a physician as the reader. ChatGPT has not been tried with these paragraphs.

## What this does not do

- Vademecum cannot tell whether a local text is right, current or agreed on in the hospital. The director answers for it.
- A text that faculty found sound can still be wrong. The desk says who read it and when, and calls nothing verified.
- The sample says how often a serious fault may stand in the library. It does not say where.
- A correction that was accepted before faculty read the text stays in use until the director puts it on hold.
- A machine-written text keeps its credit "Not reviewed by faculty" after faculty have read it, until someone gives it a new version with another credit.

## Not done

- Faculty have not read a sample.
- No local text has been written for a real program.
- The paragraphs have not been tried with ChatGPT or in the real apps.
