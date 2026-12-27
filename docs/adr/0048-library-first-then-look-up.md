# 0048. Read the library first, then look things up

Built on 26 December 2026 at the program director's request, beside the running version. It is **not in use**. A trial of the same day is described below. If the director adopts this version, it replaces three parts of [ADR 0045](0045-gap-bundles-built-from-sources.md): the limit of five sections, the rule that a bundle goes beyond the sources only sparingly, and the second check. Everything else in ADR 0045 stays: the assistant is the only model, nothing pre-written reaches a resident, attribution, locations and identifiers are never sent, and a hold withdraws every bundle built on a source.

## Why

The director's idea is that the library is an index a language model can take in quickly. The assistant should read a lot of it first, take that as its ground, and then look for what is missing and whether it is still correct.

Under ADR 0045 the server chose five sections from the words of the flag, and the assistant was told to stay close to them. In tests on 24 and 25 December 2026 residents' own words often found too little, and bundles written from five sections were weaker than what the same assistant wrote alone. Library first and then a look-up did better than the assistant alone.

## Decision

1. **The assistant names the words.** `build_gap_bundle` takes 5 to 20 short search words. The server looks up each one with the search it already has and takes the best texts in turn, up to 20 sections and no more than one result can hold, about 31,000 characters. Of a section longer than 6,000 characters it sends the part about the words that found it. Searching again closes nothing. The answer that comes first counts, and whatever else was handed out for that step is closed with it. An accepted correction still travels with the source it disputes and is never sent alone. If the library holds the same text under a second title, the correction goes with that one, too, even when the first copy is on hold. If nothing is found, the assistant still builds, and every line is marked as its own.
2. **Read, look up, write.** The assistant reads every text. Then it looks up the main recommendation and every dose, interval, duration and cut-off on the web, with general medical words only. Where the library is silent or older than current guidance in the United States, current guidance counts.
3. **Each line says where it comes from.** A statement either quotes a library text, and the server checks that quote, or it carries the mark *"From your assistant. Not checked by Vademecum."* It is told to name no guideline, study or website as its origin, because the server cannot check that. Where a library text says one part of a statement, that part becomes a statement of its own. Flashcards and podcast lines name the statements they repeat. A spoken line that names none carries the mark, too, unless it is one question and nothing more.
4. **The second check looks things up again and corrects in place.** It gets every line and the library texts that the statements quote, a disputed one together with its correction. It searches again and rewrites each line that is wrong, out of date, unsafe or without a condition it needs. The server applies the correction and asks for another look at the changed lines and at what rests on them. When a statement changed, other lines may still repeat the old one. So spoken lines that name no statement are read again, and so are cards and spoken lines with a figure that no statement gives now. The bundle is ready when a check changes nothing. An older one that passed stays until then. If a part of the question is unanswered, the whole bundle goes back. A new conversation reads the library again before it completes one.
5. **Reports go to the director, statements do not.** Statements beyond the library are no longer offered to it. Every note that a library text is out of date still reaches the director's list, once the bundle has passed its check or was sent back. It enters the library only if the director's own assistant accepts it. That withdraws the bundles built on the disputed source, except a bundle that brought the note itself, in the same words. It already says what holds now.
6. **No result is longer than an assistant sees.** Codex shows a script about 40,000 bytes of one result and cuts off the rest. With two copies in a result the assistant had seen only part of the texts. So a result holds one compact copy and stays below that. The check of a bundle with a long podcast comes in parts. The server names the place where the next part begins, that place is void once a line has changed, and only the last part lets the assistant answer. A finished bundle that is too long comes without the podcast's script. If that is not enough, the cards are left out, too, then the quotes and the explanation. The desk shows them all. A long list comes with the newest first and says how many older ones there are.

## What Vademecum can and cannot check now

- It checks each library quote word for word. A quote may not begin or end inside a word, a figure or a range, and may not leave out a "not" just before it. A figure in a quoted statement must be one that its source gives: "1500 mg" is refused where the source says "1.5 g". So is a figure that the source gives only with another unit of mass, volume, time, length, activity or substance: "5 g" for "5 mg", or "4 mg" for "0.4 mg every 4 hours". An amount keeps its rhythm ("15 mg by mouth daily" is refused for "15 mg weekly"), and a dose by body weight keeps the weight ("15 mg" is refused for "15 mg/kg" unless the line speaks of weight). A word or a name gives no dose: "4 mg" is refused where the source says "0.4 mg IV". Where the source gives a figure without a unit, the unit is not compared. Other units never are, and nor is a small bare count ("two questions"). How often a day is compared on its own: "BID", "twice daily" and "every 12 hours" are the same, "three times a day" and "weekly" are not. A bare "daily" passes, because it may state a day's total.
- It refuses links, web addresses, article numbers and record identifiers. It also refuses the usual phrases about the sources, in the explanation about the resident, and in a note to the director about any single person. The same thing said in other words can pass. It does not recognize the name of a guideline or a study.
- It cannot see whether the assistant looked anything up. That is why the mark says "from your assistant" and not "looked up".
- More of each bundle now rests on the assistant. In the test of 25 December one line in five rested fully on a library text and another half in part.
- The second check is still made by the assistant that wrote the bundle.

## Trial of 26 December 2026

Claude Sonnet 5.6 in Claude Code and GPT-6.2 Sol in Codex each answered 64 invented questions twice: with the library, and on a copy of Vademecum in which no text was in use. The bars were fixed before the start. One reader from each company read every pair without knowing which bundle had the library. Where the two disagreed, the question was a tie. An error counted when a judge from each company called it serious.

| | Bar | Claude | GPT |
| --- | --- | --- | --- |
| Bundle with the library preferred, ties left out | 60% | 42% (16 of 38) | 63% (29 of 46) |
| First versions with a serious error, with and without the library | at most 2 more with it | 4 and 3 | 1 and 1 |
| Finished bundles that answer the question fully | 58 of 64 | 64 | 64 |
| Finished bundles with a serious error | at most 3 of 64 | 7 | 1 |
| Planted errors that got through the second check | 0 of 32 | 0 | 0 |

By these rules the library passes with the GPT model and fails with Claude. The result needs care:

- **The pass is narrow.** If the library did nothing, at least one of two assistants would still pass about one time in five.
- **Length may explain it.** With the library the GPT model wrote longer explanations, and the longer one won 33 of 46 times. A rule to write more fully might do the same without a library. That was not tried.
- **The second check finds planted errors, not the assistant's own.** In all eight finished bundles that had a serious error, the error had stood there since the first version. A planted error may also be easier to find, because the assistant did not write that line. In at least 12 of its 48 conversations with a planted error Claude said that the line was not what it had submitted.
- **The two companies' models judge differently.** The readers agreed on 38 and on 46 of the 64 pairs. One judge called most disputed lines serious and the other only a few, so the second one decided almost alone what counted.
- **It is provisional** until two physicians have read the bundles in which an error counted.

The version that was tried is not quite the one on this branch. Four reviews of the code came after the start of the trial and named 54 points. All but two are repaired. One of these is about the form in which the trial version saved a note. No other version saves it that way. The other costs a line of room: a correction that holds for two sources in one result is sent twice.

The repaired version was then tried with both assistants on a disposable copy. None of 45 planted errors got through. In the same round seven bundles were cut down to a single statement to see whether the check notices that a part is missing. It did in six. In the seventh Claude called half an answer complete. The server accepts no bundle that short from an assistant, and in the trial every finished bundle answered its question.

The full record of the trial is kept outside the checkout.

## Not done

- The finished version has not been compared without the library.
- The real apps have not been tried. They need a public address.
- No faculty member has read a bundle.
- The label, the desk and the documents describe this version only on its own branch.
