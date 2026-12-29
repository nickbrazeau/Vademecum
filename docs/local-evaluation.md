# Vademecum local evaluation checklist

[Open the director library guide](director-library.md) · [Review the bundle rules](adr/0045-gap-bundles-built-from-sources.md)

**Goal** — Can a resident return to a question, read the study bundle built for it and decide when to clear the gap? Can a director see what the library holds on a topic and which source an assistant found out of date?

**Date** __________  **Browser / device** __________  **Build or branch** __________

Use a fresh demo with fictional material only. Keep credentials, patient information and real learner records out of the demo and your notes. Save a working copy outside the repository. Check a box only when you observe the expected result. Log failures or skipped steps by number below.

## 1. Open both desks

From the checkout this guide is in, run this in an interactive terminal and keep it open.

```sh
./scripts/dev.sh --pilot
```

- [ ] **01 · Both** — Open the printed URL in two separate browser profiles. Use the temporary passphrases for `resident` and `north-director`. Both show **North Teaching Program** with the correct role.
- [ ] **02 · Resident** — The tabs are **Today**, **Tutor**, **Improvement Map**, **ArXive**, **Settings**, in that order. No source administration or personal encyclopedia appears.
- [ ] **03 · Director** — Only **Sources**, **Curriculum coverage** and **New material** appear in the navigation. There is no resident plan, score history or **Flag a gap** control.
- [ ] **04 · Resident** — On **Today**, confirm **Prepare for journal club**, three entries under **Program objectives** and the three open questions below. The practice session builds one sample bundle through the same requests an assistant makes. No assistant is connected, so the other two flags stay without one.

| Open question | Expected at sign-in |
| --- | --- |
| Recall before feedback | Study bundle ready |
| Prediction journal | Study bundle requested |
| Comparison group | Study bundle requested |

## 2. Fill a gap in the shared library

Copy all four rows of the [reference sheet](pilot-reference-questions.tsv) without a header. On a Mac, run this in a second terminal from the same checkout.

```sh
pbcopy < docs/pilot-reference-questions.tsv
```

- [ ] **05 · Director** — Open **Curriculum coverage → Test reference questions**. Paste the rows and select **Run reference check**. Expect **3 of 4**. Only **Comparison group** misses its expected source. **Unlisted word** correctly returns nothing.
- [ ] **06 · Director** — Under **Describe a comparison group**, select **Add missing material**. Enter the fictional handout below. **Save for review** stays disabled until you confirm sharing permission for the demo material.

| Field | Enter exactly |
| --- | --- |
| Title | Methods handout |
| Source type / Rights | Teaching note / Institution-owned |
| Attribution and permission | Original program handout |
| Location | Section 4 |
| Passage text | Write down the comparison group before discussing the exercise. |

- [ ] **07 · Both** — Save for review. As the resident, open **Comparison group** and choose **Check for a study bundle**. It still reads **Study bundle requested**.
- [ ] **08 · Director** — Check the source and choose **Activate source**. Rerun the reference check and expect **4 of 4**. In **Sources → Test a gap topic**, check `Comparison group`. The new section is listed among those that come first for this phrase. There is no study-note form.
- [ ] **09 · Resident** — Open **Recall before feedback**. The page shows the label **Built by your assistant and machine checked. Not reviewed by faculty. 1 of its 2 statements quotes your program's library. The rest comes from your assistant, which was told to look it up. Vademecum did not check that.** One statement opens to **From North teaching seminar** with its quote. One is tagged **From your assistant**. Flashcards and the podcast open on request. Without the voices installed the podcast is its script, and the page says so. No attribution, location or identifier appears.
- [ ] **10 · Resident** — Choose **Clear this gap**. No grade or feedback is asked for. **ArXive** lists **Learning methods** with **1 review**.
- [ ] **11 · Resident** — Choose **Reopen question**. The bundle opens again. Confirm **Recall before feedback** is back on **Today** and **Learning methods** is absent from **ArXive**.
- [ ] **11a · Director** — Open **New material**. One note is waiting: `Compare your answer with two examples, not with one.` It shows a date and the source it disputes. No resident, question or topic appears. Choose **Stage on hold**, then find the new held source under **Sources**.

### Optional topic exercise in the disposable demo

- [ ] **T1 · Resident** — On **Today**, open **See what other learners are reviewing**. The demo turns this panel on. A real server leaves it off until the program has approved it. No real topics should appear with one resident. Viewing shares nothing.
- [ ] **T2 · Resident** — Select **Try a fictional example → Surprise me → Draft my question**. The chosen topic starts an unsaved question. Press Escape. All three original flags remain unchanged.
- [ ] **T3 · Resident** — Clearing the gap in step 10 enables an optional contribution. **Share my topic** stays disabled until you pick a broad topic. Select **Evidence appraisal** and share it. Reload and reopen the panel. No topic appears in the live results and there is no second contribution button.
- [ ] **T4 · Both** — Check **How group privacy works**. The weekly topic list requires 12 distinct participants, five choosing the topic and five choosing something else. The previous week's results first appear on Tuesday in UTC. There are no rankings, counts by topic, names or individual questions. The director has no topic panel.

### Optional practice question in the disposable demo

Practice questions on a finished bundle are built and switched off. They stay off until they have passed the trial in [ADR 0052](adr/0052-practice-questions-on-a-finished-bundle.md#turning-them-on) and the director decides to turn them on. A demo started like this shows one invented sample question. Once it is answered, the download in step 21 holds that question and one more learning event.

```sh
VADEMECUM_QUESTIONS_ENABLED=true ./scripts/dev.sh --pilot
```

- [ ] **Q1 · Resident** — Open **Recall before feedback**. **Practice questions** stands between **Flashcards** and **Podcast** with the note **Invented patients. Written by your assistant, not reviewed by faculty.** Move through the choices with the arrow keys and select **Answer**. The page says in words whether yours was the best choice. The reason for each choice follows, and then the statement behind the question.
- [ ] **Q2 · Both** — Reload both desks. The resident's first choice is still there and cannot be changed. The number of open questions and the **Improvement Finder** are the same as before, and no score or percentage appears. The director's desk shows nothing of it.

## 3. Check learner control and privacy

- [ ] **12 · Resident** — On **Today**, add the personal goal `Outline a seminar`. Choose **Edit**, give it a note and a date and save. Both appear below the goal. Mark it complete and reload. It appears under **Completed goals**. Program objectives cannot be edited or removed and the open question count stays at three.
- [ ] **13 · Resident** — Select **Flag a gap**, enter `Private test question`, leave **Topic** blank and save. Look for **Study bundle requested** and **Copy study request** in Tutor. The copied request should contain a ticket and no question text. In **Improvement Map**, **Everything you have flagged** comes first and lists all four flags after a reload.
- [ ] **14 · Resident** — Under **Report areas → Add an area from a report**, enter `Mock exam`, `Methods below benchmark`, `Methods` and **Below the mark**. Choose **Add report area**. **Methods** appears in **Improvement Finder** without creating a fifth flag.
- [ ] **15 · Resident** — Under **Board score history → Record an exam result**, save `Sample exam` with score `88`. History updates. **Remove** asks a second time, so choose **Cancel**. Flag count and Finder standings stay the same.
- [ ] **16 · Director** — Reload both director tabs. Check that the private question, personal goal, report and score are absent. **Stop and log a blocker if any resident record appears.**
- [ ] **17 · Resident** — In **Settings**, write a line under **How you learn**, set the podcast length to 8 and choose **Save preferences**. Reload and verify that both persist. The demo looks for no papers, so **Settings** and **Today** show nothing about literature. A server that does look for papers shows it in both places. **Your assistant** shows how a resident connects one. The demo's address works only on this computer. Leave the demo disconnected for this checklist.
- [ ] **17a · Both** — Choose **Your sign-in** beside **Sign out**. The page lists no assistant. Under **Change your passphrase**, enter a wrong current one. It is refused and what you typed stays. Then change it to `a new demo passphrase`. The page says so and stays open. Sign out and sign in with the new one.
- [ ] **18 · Resident** — Open **Tutor**. **Prediction journal** has no bundle and no search box. Choose **Clear this gap**. The **Improvement Map** opens and says that the gap had no finished study bundle. Choose **Reopen**. Then open **Recall before feedback** and leave the bundle on screen.
- [ ] **19 · Both** — Choose **Sources → North teaching seminar → Put on hold** as director. In the resident window, choose **Check for a study bundle**. It must read **A source changed** and show no bundle text. **Today** tags the flag **Bundle needs rebuilding**.
- [ ] **19a · Both** — Activate **North teaching seminar** again as director. As resident, choose **Check for a study bundle** and **Clear this gap**. Put the source on hold once more. **Today** says that a source of something you read and cleared was withdrawn or changed. **ArXive** says it beside the topic. The question reopens only when you choose **Reopen question**. Do so.

## 4. Check usability and finish safely

- [ ] **20 · Both** — Narrow each window to about 390 px. Verify navigation, reading and source controls remain usable without horizontal scrolling. Use Tab and Enter to open **Flag a gap** as the resident. Escape closes it without saving.
- [ ] **21 · Resident** — In the footer, open **Export or delete my records**. Choose **Download as a page** and **Download as a data file**, and open both files locally. The page can be read and printed. Following this script exactly, expect four flags, two goals, one learning event, one exam area, one board score, one learner profile and one gap bundle. The bundle holds source titles and the quotes it used. No other director library text should be included.
- [ ] **22 · Optional, disposable demo only** — After export, open **Delete my workspace**. Confirm the delete button stays disabled until you type `delete everything`. Select **Permanently delete my records**. The sign-in page opens and says once what remains. The director still sees **Methods handout**.
- [ ] **23 · Finish** — Press **Ctrl-C** in the original terminal. Confirm **Demo closed and temporary workspaces removed.** Close both windows. Remove the two downloaded files separately, since they survive shutdown.

## 5. Check the persistent director library separately

These optional checks use your saved preparation copy. Leave all material in its current state. Never run the demo's publication or deletion exercises on this copy.

- [ ] **D1 · Director** — After closing the demo, run `./scripts/dev.sh --library --status` and `./scripts/dev.sh --library --verify`. Record the totals. The database, text hashes, text index and media exclusions should pass.
- [ ] **D2 · Director** — Run `./scripts/dev.sh --library` and sign in with the temporary `director` passphrase printed in the terminal. Compare **Sources** with the status totals. Test **Next**, a **Specialty**, **Visibility → On hold** and **Filter by title**.
- [ ] **D3 · Director** — Use **Search held passages**. Open a match and inspect **Original citations** where available. There must be no figure access. Keep the source on hold. **Back to library** preserves filters. Choose **Test a gap topic** with a program topic. The result lists the sections that come first for this phrase, at most five.
- [ ] **D4 · Director** — Stop the desk with Ctrl-C. Run `./scripts/dev.sh --library --status` again. All totals should be unchanged. Record any discrepancies without copying source text into the checklist.

## Record the outcome

**Result** — ☐ Passed locally  ☐ Needs changes  ☐ Incomplete

Pass only when all required steps worked. Record omitted optional sections as skipped. Treat exposed private records, access to unpublished material, a bundle shown before its second check or a bundle still shown after its source was held as blockers. A local pass covers these workflows only. The [rollout guide](hosted-pilot.md#proposed-rollout-gates) covers approval for live use.

| Step | Expected vs. observed | Severity | Retest result |
| --- | --- | --- | --- |
| | | | |
| | | | |

**Where did you hesitate?** ____________________________________________

**What one change would make this useful during a rotation?** ____________________________________________

### Optional technical checks

- [ ] Run `./scripts/dev.sh --rehearse` separately. Expect one line for each part of a year with 150 invented residents: residents, library, assistants, restart, copy, people who leave and restored copy. The [table in the rollout guide](hosted-pilot.md#reproducible-preflight) says what each part checks. Record the times, and the median and maximum request times of the library part. This exercises 12 people at once.
- [ ] Follow the [browser and server checks](hosted-pilot.md#reproducible-preflight) and [offline recovery drill](hosted-pilot.md#withdrawal-and-recovery) for a release candidate.
