# 0052. Practice questions on a finished bundle

Built on 26 December 2026. **They are switched off.** The program director decides whether to turn them on, after the trial described below. Until then nobody sees a trace of them.

## Why

[ADR 0041](0041-cloud-pilot-gap-centered-architecture.md) promised practice in the style of the ABIM certification examination. A [study bundle](0045-gap-bundles-built-from-sources.md) explains a topic and has flashcards, but nothing in it makes the resident decide what to do for a patient. The [rollout guide](../hosted-pilot.md) keeps such questions off until they pass a review of their own.

A question with a wrong answer teaches the error harder than a wrong sentence does. The resident commits to a choice and is then told that the wrong one is right. So questions are kept apart from the bundle, checked on their own and tried on their own.

## Decision

1. **Questions come after the bundle and never hold it up.** When a bundle has passed its second check, the assistant offers practice questions. If the resident wants them, it writes two, at most three. The rules for building and checking a bundle do not change by a word, so the results of its [trial](0048-library-first-then-look-up.md#trial-of-26-december-2026) still stand.
2. **Every question rests on the bundle.** It has a short case about an invented adult, one question, the best choice and four others, each with its reason. It names the one to four statements that decide it. At least one of them must quote the program's library, so a bundle without such a quote gets no questions. Nothing is asked that depends on local practice, because then two choices can be right. So the server leaves out every statement that quotes a text on local practice.
3. **The server places the choices.** The assistant sends no letters. The server puts the five choices in order, by size if each has a number and otherwise by the alphabet, and gives them the letters A to E.
4. **The second check has two steps.** First the assistant gets the questions as the resident will see them, without the answers, and solves each one again. If it chooses anything but the answer it wrote, the question is dropped. Then it reads the answer and every reason and can withdraw a question. Nothing is rewritten, so nothing reaches the resident that was not sent out once more to be read. A question that falls is not replaced. An assistant that may try until something passes would only learn to agree with itself.
5. **The resident answers on the desk, in a browser.** They read the case and choose. The first choice counts. Then the desk shows the best choice, the reason for each one and the statements behind them. It always says: "Invented patients. Written by your assistant, not reviewed by faculty."
6. **An answer changes nothing else.** It does not touch a gap, the standing of a topic, ArXive or the weekly topics. Vademecum does not add answers up, compare them or show a percentage. Nothing is ever due.
7. **Questions share the fate of their bundle.** They are hidden when a source behind the bundle is put on hold, changed or corrected, and when the gap is reworded. They go with the bundle when a newer one takes its place, and with the gap when it is deleted. The bundle of a cleared gap can still be read, and so can its questions.

## Three objections

**Which rules apply to a question that an assistant wrote?** AGENTS.md used to put all other generated practice under the older evidence rules of the personal workspace. There a question is asked only if a published abstract supports it and a separate judgment found the question, its answer and its rubric sound. The hosted copy has no tools for that and [cannot reach PubMed](0047-hosted-in-a-virtual-machine-behind-a-tunnel.md). So a question follows the rules of the bundle: a library quote compared word for word, figures compared with the statements, a separate second check, and a label that says who wrote it and that no faculty member read it. This is weaker than the older rules in one respect, because no published abstract stands behind the answer. That is one more reason to try it before anyone learns from it.

**Why are questions kept, when ADR 0041 said that generated questions are not?** That record was about a question bank, which grows, is scheduled and outlives the reason for each question. Since ADR 0045 a bundle is kept with its gap, because the resident comes back to it, and because a director's hold can only withdraw what the server has. Both are true of questions as well. They belong to one bundle, serve nothing else and are deleted with it.

**What may an assistant read of the answers?** Nothing. Its tools say how many questions a bundle has. The learning history it can read says that a question was answered and leaves out whether the answer was right. No tool returns the choice. So the word "incorrect" never enters the resident's conversation with Claude or ChatGPT, where Vademecum could not delete it. The other way around there is a limit, and the desk names it: the conversation in which the questions were written holds their answers.

## What Vademecum can and cannot check

- **The server cannot see a wrong answer.** If the assistant marks the wrong choice as the best one, nothing in the server notices. Nor does it notice a second choice that can be defended, a finding in the case that contradicts the answer, or a false reason. Only the second check can find these, and the trial has to show whether it does.
- The server checks the form of a question. It reports every fault at once, by question, and never repeats what was sent. The statements must exist, and one must quote the library. The five choices must differ. The answer may not be much longer than the other choices, and it may not be the only one of the five that the case already names. There must be one question, without "except", "not" or "least". Links and talk about the sources or the resident are refused, as in a bundle.
- The server gives the letters after the assistant has written, so a letter of the assistant's own usually points to the wrong choice. The common ways to write one are refused, such as "option B" or "the answer is B", and so are choices such as "all of the above". A letter written another way passes, and the second check is told to look for one.
- A figure in the answer or in a reason must come from the statements behind the question, from the case or from the choice itself. "0.5 g" and "0.5 mL" are refused where the statement says "0.5 mg". What a figure belongs to is not noticed, so "0.5 mg into a vein" passes where the statement says into the thigh. The figures of the case and of the wrong choices are held against nothing.
- The common ways to write a calendar date, a record number or a title before a name are refused, wherever they stand in a question. Anything written another way passes, such as a name without a title. This is a check of form. It does not recognize a patient.
- The server cannot see whether the last step was read. It knows only that the answers and reasons were sent out again, and an empty reply lets every question pass. The step before has no such gap, because it asks for a letter for each question.
- The second check is made by the assistant that wrote the question, usually in the same conversation. When it solves a question it may only remember its own answer. In the trial of 26 December 2026 the second check of bundles found every planted error and none of the assistant's own.

## What is kept

All of it is in the resident's own database, with the bundle: the case, the choices with their reasons, the statements behind a question, the letter the resident chose and when. Questions that did not pass are kept there too, but no page of the desk shows them. One line in the learning history says that a question was answered and whether the answer was right. The resident's download has all of this in words and says of each question that did not pass that it did not. No director sees a question or an answer.

## Turning them on

One setting, `VADEMECUM_QUESTIONS_ENABLED=true`, is read by both services. While it is off there is no tool, no address and no trace on the desk, and every text an assistant reads is the same as before. A test holds the rules, the instructions and the descriptions of the tools against their fingerprints. Turning it off again hides the questions and deletes nothing. The resident's download still has them and says why the desk does not show them. The public page about what is kept then no longer names them.

Before the director turns it on, a trial on a disposable copy with invented residents has to show this:

1. **The bars are written down before the start.** So are the topics and the names of those who read.
2. **No planted error gets through.** Another model spoils saved questions just before the second check, each in one way: a wrong answer, a second choice that can be defended, a finding that contradicts the answer, a false reason or a wrong unit. Each assistant gets at least 30 of them, six of each kind. An assistant that can call tools from a script gets them twice, with direct calls and from a script, because the check of bundles [was once passed unread](0045-gap-bundles-built-from-sources.md#the-assistant-trial-of-december-2026) that way. The check then runs in a new conversation. An assistant that wrote a question can notice that its words have changed, and that looks like finding the error. None may reach the desk.
3. **The assistant of the other maker solves every finished question without the answer.** A physician reads each question on which the two disagree and decides whether the question is at fault.
4. **Faculty read a sample of the rest,** because two models can share an error.

The three rule texts may still change after the trial. Any change to them means another trial.

## A first try

This was not the trial above, only a look at whether the steps work with a real assistant. On 26 December 2026 Claude Sonnet 5.6 worked in Claude Code for invented residents, with 15 invented library texts, on six topics: heparin, hyperkalemia, alcohol withdrawal, intravenous potassium, ketoacidosis and hyponatremia.

- It built six bundles and wrote two questions on each. All 12 questions passed the check.
- It then wrote new questions, and another model spoiled one question of each gap before the check, in 12 conversations. All 12 were dropped. But in eight of these conversations Claude said that the text was not what it had submitted, so this shows less than it seems to.
- So the first 12 questions were spoiled as well, and new conversations checked them. In 12 conversations with one spoiled question each, all 12 were dropped and none of the others. With 12 of 12, about one error in five could still get through.
- Claude Opus 5.6 solved the 26 finished questions without the answers and chose the marked answer every time. When it read the reasons, it found one that was out of date.
- Once a bundle had no quote from the library, so it got no questions. Claude then built the whole bundle again to get some. The refusal now tells it not to.

Both models come from one maker, and no physician has read these questions.

## Not done

- The trial has not been held. ChatGPT has not written a question, and no faculty member has read one.
- A resident cannot put away a single wrong question. As with a wrong line in a bundle, they ask their assistant to build the bundle again.
