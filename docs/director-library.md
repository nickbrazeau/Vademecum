# Prepare the director library locally

Use this workflow to stage a collection that survives restarts. Run commands at the Vademecum project root. The [disposable pilot](local-evaluation.md) is separate. It has its own director, resident and sample material.

## Open the library

```sh
./scripts/dev.sh --library
```

Use the printed URL, handle `director` and temporary passphrase in a browser. The desk binds to this Mac. Each start replaces the local sign-in. **Ctrl-C keeps the library**. This preparation copy has no enrolled residents and makes no changes to a hosted program.

In **Sources**, filter by specialty, title or status. The summary separates active sources and sources with eligible text. **With eligible text** filters out active records without a usable section. **Refresh library** picks up new imports. Source status is internal to the program. Residents have no library sign-in or source search.

## Match a program topic

Only an eligible section of an active source reaches a resident's assistant ([ADR 0045](adr/0045-gap-bundles-built-from-sources.md)). It names 5 to 20 search words for the flag, reads up to 20 sections, looks up current guidance and builds a new bundle ([ADR 0048](adr/0048-library-first-then-look-up.md), on this branch). No pre-written note is sent.

1. Open **Sources → Test a gap topic**. Use a short program topic, such as a learning objective. Never enter an actual resident question or patient information. This looks up one topic the way a bundle build looks up each of its words, without opening a resident workspace.
2. Up to five sections can appear. A build with several words can receive up to 20. The assistant receives a title and a fenced excerpt per section. A long section may yield only part of its text, up to 6,000 characters. Select one to inspect its original text, edition, location, citations and rights. If an expected section is missing, check for a missing paragraph credit or an excluded source. **Curriculum coverage** has a broader search for faculty objectives and examples.
3. **Put on hold** removes the whole source from matching. Bundles already built on it stop being shown and the resident's assistant builds again. Activating a new version does the same for the older version.

Abbreviations are linked to their full names in both directions, with plurals and British spellings, so "HFrEF" and "heart failure with reduced ejection fraction" find the same sections. An abbreviation with several meanings is tried with each. To add or correct one, edit the [terminology list](../apps/api/src/vademecum/storage/terminology.tsv). The list only widens a search. It never changes any text.

Capitalization and common question introductions are normalized. A section qualifies when it carries every search word of a short topic or most of a longer one. Statements accepted from earlier bundles only fill places left over, and an accepted correction always comes with the source it disputes. No generation runs on the server. The resident's assistant is the only model.

## Review new material

When a resident's assistant finds that a source is out of date, a note with the current fact arrives on **New material** once the bundle has passed its second check, or was sent back because a part was missing. It shows a date and the source it disputes. It carries no resident, question or time of day. What a bundle teaches beyond the sources stays with the resident and is not offered to the library. Statements from earlier versions that still wait are listed here too.

- Ask your own assistant, signed in on your director account, to review new material. It acts as a second reviewer. What it accepts becomes an active source at once, titled with "· Addition" or "· Correction" and attributed as machine written and not reviewed by faculty. What it rejects is closed with a reason. Anything it is unsure of stays for you.
- Or decide in the browser. **Stage on hold** creates a held source for your usual review. **Dismiss** closes the proposal.
- Let an assistant from another maker do the review. If most residents use Claude, review with ChatGPT, and the other way round. In the [December 2026 trial](adr/0045-gap-bundles-built-from-sources.md#the-assistant-trial-of-december-2026) Claude accepted a wrong statement that Claude had written, every time it was asked.
- **Added by the second assistant** lists what entered the library without a person. Start your periodic source audit there. Open an item to read it or put it on hold.

A correction is added beside the source it disputes. The original stays active until you hold or replace it, and from then on it is never sent to a build without its correction. A new version of the source keeps the correction. If the new version settles the point, put the correction on hold. The local preparation copy has no residents and no assistant, so this page stays empty there.

For a full-text check before activation, expand **Search held passages** and choose **Find passages**. This director-only search checks all held documents independently of the title and specialty filters. It shows up to 15 matches where all search words occur together in a single passage. An exact subject title comes first, including titles with an added section or specialty after a middle dot. Choose a result to jump to the section. Search terms are not saved.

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
- A skipped item is reported by inventory number and reason. Unsupported, unreadable, incomplete, oversized and image-only documents need an approved readable alternative. Partial extraction never silently publishes. Exit code 1 means some items were skipped. A stopped batch preserves completed files.
- No automatic model submission, source-folder watcher, original-file upload or resident gap creation occurs. Private flags and exam results have no place in the site index.

## Import a legacy study-note export

For an export containing one Markdown folder per specialty and an optional `_figures` directory, use the dedicated reader. Supply the exact export directory. The generic document importer refuses Vademecum page headers.

```sh
./scripts/dev.sh --library --stage --study-notes "$HOME/Documents/Vademecum/misc_records/encyclopedia" \
  --rights public_domain --attribution "Replace with the collection name and rights basis" \
  --confirm-rights
```

The importer preserves headings and sections. It appends the specialty to distinguish identical titles. It removes private page identifiers and discards figure references without opening the linked files. **Original citations** contains historical text metadata on the director desk. An article reference to a slide or image never authorizes use of its content.

Before **Activate source**, review the article, check for patient details and confirm permission for assistant use. The rights label records what the director declared. A historical citation alone establishes neither permission nor accuracy.

- An old card can have one reference list for the entire note. Its first paragraph must be the title alone, matching the stored title exactly or ending immediately before a ` · ` category. The list must be the only credit in the original note. A reference to a slide, picture, deck, lecture or other excluded material keeps that list out. Inspect generic lists carefully.
- For other legacy text, each paragraph of a section needs a text citation. An uncredited summary or a section with mixed media credits stays out. A recognized PDF page can carry a paragraph citation. A stand-alone image cannot.
- A revision needs a fresh review. Credits follow only unchanged sections with an unambiguous original, even if reordered. Edited legacy sections stay out. Preserve the old note and its citations. When you have a new independently sourced text, stage it separately with rights and attribution and check **With eligible text** after activation.

## Sources added by the December 2026 repair

For machine-written imports, keep the originals and a second assistant's independent review of each version in the private director folder. Label machine-written text and restored citations in the attribution and state that faculty have not reviewed them. Leave rejected, disputed or unchecked material on hold. This step is the director's responsibility. Folder import cannot determine who wrote the text or certify its review.

Filter **Sources** by title and include both groups below in periodic audits. They are separate from the **Added by the second assistant** list for bundle proposals.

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

Status counts internal source states and indexed text eligibility. Verification checks database integrity, foreign keys, source and passage hashes, the search index, exclusions and the absence of presentation and image records. It cannot certify clinical quality or detect all sensitive information. Run `./scripts/dev.sh --library --audit` to refresh the [curriculum report](curriculum-coverage.md).

The owner-only data directory is `~/Library/Application Support/Vademecum Director/Library`. Preserve authorized originals separately. Before a backup, stop imports and the desk. Make a consistent SQLite backup of `vademecum-common.sqlite3` with both `.local-director` and `.hosted-pilot` markers. For a fresh director login pair an empty local access store with a copy that has no enrollment rows. Never copy credentials or raw media to another deployment. Restore into a separate owner-only folder, reapply exclusions and test integrity before switching. Use a sanitized snapshot only. See the [rollout gates](hosted-pilot.md#proposed-rollout-gates).

## Copy to the hosted machine

`./scripts/host.sh library` gives the [hosted machine](hosting.md) a checked snapshot without local sign-ins. The libraries do not sync. Apply later changes and holds on the hosted director desk.

Before the first enrollment only, `./scripts/host.sh library --replace` can refresh the snapshot. Even an ended enrollment blocks this. Back up first and deploy the matching release. The worker in the VM checks the upload and enrollment again with services stopped. It attempts to put the old library back if the new desk fails its health check. Follow the [interruption procedure](hosting.md#refresh-the-library-before-enrollment) if the command is interrupted.
