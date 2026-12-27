# Prepare the director library locally

Use this workflow to stage a collection that survives restarts. Run commands at the Vademecum project root. The [disposable pilot](local-evaluation.md) is separate. It has its own director, resident and sample material.

## Open the library

```sh
./scripts/dev.sh --library
```

Use the printed URL, handle `director` and temporary passphrase in a browser. The desk binds to this Mac. Each start replaces the local sign-in. **Ctrl-C keeps the library**. This preparation copy has no enrolled residents and makes no changes to a hosted program.

In **Sources**, filter by specialty, title or status. The summary separates active sources and sources with eligible text. **With eligible text** filters out active records without a usable section. **Refresh library** picks up new imports, and what a colleague drew or read. Source status is internal to the program. Residents have no library sign-in or source search.

## Add texts by hand

Choose **Sources → Add source**. Make one entry per topic. A document with many topics is rarely found by a search. Everything you save stays on hold until you activate it.

- **One source** takes a title and its passages. Paste the text or import a document. If a part has a slide or a picture, or names one, nothing is saved and the desk says which part it is. A passage may mention a slide deck. If the title is in the library already, nothing is saved either and the desk leads you to that source.
- **Several short entries** takes up to 200 rows pasted from a spreadsheet, with the topic in the first column and the text in the second. Each row becomes an entry of its own. A row with a link, slide, picture or broken character, a topic listed twice or one that is in the library already is refused by its number, and then nothing is saved. To find a row, select the number of rows below the field. After saving, read all entries on one page, mark any that should stay on hold and choose **I read these entries. Activate them**. Entries that could not be activated are named. You cannot open that page again once you leave it. Later you can only activate them one at a time.

If the connection breaks while you save, choose **Save for review** again. The desk then opens what was saved. Nothing is added twice.

## Write down local practice

No assistant can look up how your hospital does something, such as whom to call or which protocol applies. Such a text is the most useful one you can add. Choose **Local practice** as its source type.

- The title gets the ending "· Local practice", which the lists show as a tag. A search ignores it, so the text can have the same topic as a general article.
- When it fits a flag, it comes before other sections, in up to a quarter of the places.
- A note from an assistant that it is out of date never goes to the second assistant. It waits for you. So does a note about the same words in another source, or about a correction you chose for the text.
- A new version stays local practice. An ordinary source cannot become local practice that way. Add the text as a new entry. A correction you chose for the ordinary source also reaches the new entry where the words are the same. One that only the second assistant accepted does not.

## Match a program topic

Only an eligible section of an active source reaches a resident's assistant ([ADR 0045](adr/0045-gap-bundles-built-from-sources.md)). It names 5 to 20 search words for the flag, reads up to 20 sections, looks up current guidance and builds a new bundle ([ADR 0048](adr/0048-library-first-then-look-up.md)). No pre-written note is sent.

1. Open **Sources → Test a gap topic**. Use a short program topic, such as a learning objective. Never enter an actual resident question or patient information. This looks up one topic the way a bundle build looks up each of its words, without opening a resident workspace.
2. Up to five sections can appear. A build with several words can receive up to 20. The assistant receives a title and a fenced excerpt per section. A long section may yield only part of its text, up to 6,000 characters. Select one to inspect its original text, edition, location, citations and rights. If an expected section is missing, check for a missing paragraph credit or an excluded source. **Curriculum coverage** has a broader search for faculty objectives and examples.
3. **Put on hold** removes the whole source from matching. Bundles already built on it stop being shown and the resident's assistant builds again. They do not come back when you activate the source again. Activating a new version does the same for the older version.

Abbreviations are linked to their full names in both directions, with plurals and British spellings, so "HFrEF" and "heart failure with reduced ejection fraction" find the same sections. An abbreviation with several meanings is tried with each. To add or correct one, edit the [terminology list](../apps/api/src/vademecum/storage/terminology.tsv). The desk on your Mac uses the change from its next start. Residents get it with the next release, so [commit it](hosting.md#keep-it-healthy) and run `./scripts/host.sh deploy`. The list only widens a search. It never changes any text.

Capitalization and common question introductions are normalized. A section qualifies when it carries every search word of a short topic or most of a longer one. Local practice comes first. Statements accepted from earlier bundles only fill places left over, and an accepted correction always comes with the source it disputes. No generation runs on the server. The resident's assistant is the only model.

## Add program objectives

**Curriculum coverage → Add several objectives** takes up to 300 spreadsheet rows, with the objective in the first column and up to 12 search words in the second. Every row gets its own answer. An objective that is already there keeps its search words. Each resident sees every objective in their plan.

## Review new material

When a resident's assistant finds that a source is out of date, a note with the current fact arrives on **New material** once the bundle has passed its second check, or was sent back because a part was missing. The navigation says how many wait. When that number changes, the open list follows, unless your pointer is on one of its buttons. A note shows a date and the source it disputes. Select the title to open that source at the section in question. The note carries no resident, question or time of day. What a bundle teaches beyond the sources stays with the resident and is not offered to the library. Statements from earlier versions that still wait are listed here too.

- Ask your own assistant, signed in on your director account, to review new material. It acts as a second reviewer. What it accepts becomes an active source at once, titled with "· Addition" or "· Correction" and attributed as machine written and not reviewed by faculty. What it rejects is closed with a reason.
- Decide yourself on what is marked **Left for you**. The second assistant was unsure of it, or never saw it because it is about local practice or a text that faculty read and found sound. That includes the same words in another source, and a correction you chose for such a text. No machine overrules any of these. A note about a source that is no longer in use is left for you as well, because the assistant would have nothing to compare it with.
- You can decide on any other note in the browser as well. **Stage on hold** creates a held source for your usual review. **Dismiss** closes the proposal.
- Let an assistant from another maker do the review. If most residents use Claude, review with ChatGPT, and the other way round. In the [December 2026 trial](adr/0045-gap-bundles-built-from-sources.md#the-assistant-trial-of-december-2026) Claude accepted a wrong statement that Claude had written, every time it was asked.
- **Added to the library** lists what the second assistant accepted without a person and what a director staged, each with its status. Start your periodic source audit there. Open an item to read it, activate it or put it on hold.

A correction is added beside the source it disputes. The original stays active until you hold or replace it, and from then on it is never sent to a build without its correction. A new version of the source keeps the correction. The page of the source lists it under **Always sent with this text**, also before you activate a new version. If the new version settles the point, open the correction there and put it on hold. A hold takes it from every text it is sent with. The desk names them. Activating a correction withdraws the bundles built on the words it corrects, unless they already have it. Another text with the same outdated words still needs the correction. The local preparation copy has no residents and no assistant, so this page stays empty there.

For a full-text check before activation, expand **Search held passages** and choose **Find passages**. This director-only search checks all held documents independently of the title and specialty filters. It shows up to 15 matches where all search words occur together in a single passage. An exact subject title comes first, including titles with an added section or specialty after a middle dot. Choose a result to jump to the section. Search terms are not saved.

## Read a random sample

Nobody can read the whole library. A random sample shows how sound it is.

1. In **Sources → Random sample**, draw 20, 50 or 100 sources. They come by chance from everything that can be sent today, machine-written texts included.
2. Open each source on the list and read it. Under **After reading**, enter who read it, what they found and a short note. A serious fault puts an active source on hold at once. If a newer version with the same words has taken its place, that one goes on hold. To correct a reading, save another one on the same page. The latest counts, in every sample that has the text. A source that went on hold by mistake stays there until you activate it again, and the bundles built on it stay withdrawn. Only the latest version can be activated. The page of an older one names the version that is in use or on hold and leads there.
3. When all were read, one sentence tells you what the sample means for the library, such as "At most about 3 in 100 texts in use then are likely to have a serious fault." This is the exact upper 95 percent confidence limit, one-sided. Without a serious fault it is 14 in 100 after 20 sources, 6 after 50 and 3 after 100. In a small library where every source was drawn, the counts say it all.

Every sample stays on the list, whatever it showed. You can also read a source outside a sample. Its page then names the reader, the date and the result. A new version starts again as **Not read by faculty**. A note that disputes a text found sound waits for you, as with local practice. Only directors of your program see the names of readers. **Remove this name**, on the page of the source or under **Random sample → Names of readers**, takes a name off every reading that has it, while what was found, the notes and the dates stay. A resident's study bundle says only how many of the library texts it quotes faculty have read.

## Take a list out of use

1. Open **Sources → Hold a list** and paste one full title per line, up to 5,000. A local practice title ends in "· Local practice". Capital letters, extra spaces and the way an accent is stored make no difference.
2. Choose **Check the list**. It counts the active sources that would go on hold and the titles already on hold. It names each title it does not know. Nothing has changed yet.
3. Confirm. The sources go on hold together and every bundle that used one is withdrawn. A list cannot be activated. Open a source to use it again. The bundles do not come back.

## Remove a text for good

A source on hold keeps its words in the library. Remove a text that the program may no longer keep, for example because its owner withdraws permission.

1. Open the source and put it on hold. Its earlier versions and every correction or addition that goes with it have to be on hold, too. The desk names those that are not.
2. All versions go together. If you want to keep one of them, copy its text first and add it again afterwards.
3. Choose **Remove for good**, read what it does and confirm.

Every version goes, with its readings, the notes about it and what was added beside it. A correction stays if another source has the words it corrects. It then belongs to that source and carries its title. This cannot be undone. Only a random number, the date and a fingerprint of the words stay. The desk uses the fingerprint to tell you if you add the same words later, under any title, and adds them only on a second press. That is also the way back for a version you copied. A folder import and a note from an assistant with the same words are refused.

- Vademecum never keeps the file a source came from, so that file stays in your folder. Delete it there as well if nobody may keep it. A long file became several sources, named Part 1 of 3 and so on. Remove each of them.
- The same words under another title are a source of their own. After the removal the desk names every other source that has a sentence of the text, also in an earlier version. Open each one, and remove it as well if the program may not keep it either. The desk does not find a sentence of fewer than five words, one that says the same in other words, or one that more than 20 sources share, such as a copyright notice. If the connection breaks at that moment, it cannot name any. To find the same passage in other words, search for a telling word of it under **Test a gap topic** and **Search held passages**. The library on your Mac and the hosted one do not sync, so remove the text in both.
- Bundles built on it stay withdrawn. What they quoted stays in the resident's own records, which you cannot open, until a new bundle takes their place or the resident deletes the question.
- Backup copies keep the text until they expire. If one has to be put back on the same computer, the text is removed from it again. After a move to a new computer, or if the library itself was lost, remove it again. The same holds for a reader's name. A [copy of the library on your Mac](#copy-the-library) keeps the text until you delete that copy.
- A random sample that had the text counts it as removed and says nothing about the library any more.

## Bring in a folder

Use **Shift-Command-G** in Finder to open `~/Library/Application Support/Vademecum Director/Inbox`. You can also read an existing folder in place. Avoid a second multi-gigabyte copy. A folder drop alone does not authorize an import. Only stage non-patient educational text that your program can share with residents and use in their assistant conversations. Keep personal workspaces, patient material, test reports and private learner records out.

Inspect the inventory first. This counts candidates by extension and size without opening file contents. Omit the path for the Inbox.

```sh
./scripts/dev.sh --library --inventory "$HOME/Documents/Vademecum/piles"
```

Group material by permission and attribution. For one **confirmed public-domain** folder, use the following command with an accurate source credit. For a different permission use `--rights institution_owned` or `--rights open_license` and specify the institution, permission or license terms in the attribution. Leave out anything with uncertain rights. Titles come from filenames, so check them for private information.

```sh
./scripts/dev.sh --library --stage "$HOME/Documents/Vademecum/piles" \
  --rights public_domain --attribution "Replace with the source, edition and rights basis" \
  --confirm-rights
```

The optional `--kind` is one of `guideline`, `review`, `note` or `other`. It defaults to `other`. Omit the input path for the director Inbox.

- Reads text layers from PDF and DOCX, plus UTF-8 text and Markdown. The program excludes presentations, standalone images, figure previews and image OCR. It rejects recognized slide exports, including presentation metadata and typical all-slide PDF layouts. Inspect inputs manually for disguised presentations and patient content. Hidden files, temporary Office files and linked folders are skipped. The browser accepts 10 MiB per document. The folder importer accepts 250 MiB per document with extraction limits of 2,000 units, 8 million characters and 32 million bytes for plain text.
- Keeps the original files untouched. Each successfully read file is staged on hold. Large documents split into numbered parts of at most 256 passages and 500,000 characters. Each part retains page or section locators. The parts commit together.
- Checks available space before each item and stops below 2 GiB free. Rerun the same command to resume. Exact byte matches are skipped even after a rename. A changed file with an existing title needs an explicit **New version** or a distinct title.
- A skipped file is reported by its number and the reason. Its name is only in the list `~/Library/Application Support/Vademecum Director/Skipped-files.txt`. The next import replaces that list. Unsupported, unreadable, incomplete, oversized and image-only documents need an approved readable alternative. Partial extraction never silently publishes. Exit code 1 means some items were skipped. A stopped batch preserves completed files.
- No automatic model submission, source-folder watcher, original-file upload or resident gap creation occurs. Private flags and exam results have no place in the site index.

## Import a legacy study-note export

For an export containing one Markdown folder per specialty and an optional `_figures` directory, use the dedicated reader. Supply the exact export directory. The generic document importer refuses Vademecum page headers.

```sh
./scripts/dev.sh --library --stage --study-notes "$HOME/Documents/Vademecum/misc_records/encyclopedia" \
  --rights public_domain --attribution "Replace with the collection name and rights basis" \
  --confirm-rights
```

The importer preserves headings and sections. It appends the specialty to distinguish identical titles. It leaves out the page ids of the personal workspace and discards figure references without opening the linked files. **Original citations** contains historical text metadata on the director desk. An article reference to a slide or image never authorizes use of its content.

Before **Activate source**, review the article, check for patient details and confirm permission for assistant use. The rights label records what the director declared. A historical citation alone establishes neither permission nor accuracy.

- An old card can have one reference list for the entire note. Its first paragraph must be the title alone, matching the stored title exactly or ending immediately before a ` · ` category. The list must be the only credit in the original note. A reference to a slide, picture, deck, lecture or other excluded material keeps that list out. Inspect generic lists carefully.
- For other legacy text, each paragraph of a section needs a text citation. An uncredited summary or a section with mixed media credits stays out. A recognized PDF page can carry a paragraph citation. A stand-alone image cannot.
- A revision needs a fresh review. Credits follow only unchanged sections with an unambiguous original, even if reordered. Edited legacy sections stay out. Preserve the old note and its citations. When you have a new independently sourced text, stage it separately with rights and attribution and check **With eligible text** after activation.

## Sources added by the December 2026 repair

For machine-written imports, keep the originals and a second assistant's independent review of each version in the private director folder. Label machine-written text and restored citations in the attribution and state that faculty have not reviewed them. Leave rejected, disputed or unchecked material on hold. This step is the director's responsibility. Folder import cannot determine who wrote the text or certify its review.

Filter **Sources** by title and include both groups below in periodic audits. They are separate from the **Added to the library** list for bundle proposals.

| Search for | What to inspect |
| --- | --- |
| **In the literature** | Original paragraphs filed separately with machine-restored PubMed citations. Compare the claim with the quoted abstract passages, check their context and open the paper if needed. The offline review used titles and up to 6,000 characters per abstract. |
| **Core review** | Machine-written teaching text. The second check used selective reference lookups. Recheck the whole current version before releasing anything held. |

Include the **earlier curriculum drafts** in that audit as well. Their corrected attribution now identifies the second assistant check and absence of faculty review. See `Curriculum development/Activation-review-20261223.md` in the director folder for the earlier decisions.

See [ADR 0045](adr/0045-gap-bundles-built-from-sources.md#the-source-repair-of-december-2026) for the totals. In `~/Library/Application Support/Vademecum Director/Source repair December 2026`, start with `Read-me.md`, `Replacement texts/Review-status.csv` and `Literature citations/Evidence.json`. The original review folders reflect the first decisions. Three more reviews were held after that pass, bringing the total to 11 held core reviews. For current status consult the serving desk. Use **Put on hold** there to withdraw a source and its dependent bundles.

## Verify and protect the local copy

```sh
./scripts/dev.sh --library --status
./scripts/dev.sh --library --verify
```

Status counts internal source states and indexed text eligibility. Verification checks database integrity, foreign keys, source and passage hashes, the search index, exclusions and the absence of presentation and image records. These checks do not evaluate the teaching content. Review every text and its permissions before you choose **Activate source**. Run `./scripts/dev.sh --library --audit` to refresh the [curriculum report](curriculum-coverage.md).

### Copy the library

The library is the owner-only folder `~/Library/Application Support/Vademecum Director/Library`. Keep the authorized originals somewhere else as well. To copy it:

1. Let every import finish and close the desk with Ctrl-C.
2. In Finder, open `~/Library/Application Support/Vademecum Director` with **Shift-Command-G**. Select the folder `Library` and choose **File → Duplicate**.

**A new version of Vademecum may change the library when it first opens it.** An older Vademecum folder cannot open the library after that. So Vademecum first puts a copy beside it, in a folder named `Library` with the date and time, and says so.

To go back to a copy, close the desk, give the folder `Library` another name and the copy the name `Library`. Then run `./scripts/dev.sh --library --verify`. If the copy is from before a new version, run this in the older Vademecum folder, because the newer one would change it again. Nothing you did after the copy is in it. Put the same sources on hold and remove the same texts once more.

A copy keeps the texts that you remove later. Delete the copies that you no longer need. Never move one to another computer that serves residents. `./scripts/host.sh library` [sends one](#copy-to-the-hosted-machine) that is checked and holds no sign-in.

## Copy to the hosted machine

`./scripts/host.sh library` gives the [hosted machine](hosting.md) a checked snapshot without local sign-ins. The libraries do not sync. Apply later changes and holds on the hosted director desk. Samples and readings go along with the snapshot.

Before the first enrollment only, `./scripts/host.sh library --replace` can refresh the snapshot. Even an ended enrollment blocks this. Back up first and deploy the matching release. The worker in the VM checks the upload and enrollment again with services stopped. It attempts to put the old library back if the new desk fails its health check. Follow the [interruption procedure](hosting.md#before-the-first-enrollment) if the command is interrupted.
