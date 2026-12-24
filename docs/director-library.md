# Prepare the director library locally

Use this workflow to stage a collection that survives restarts. Run commands at the Vademecum project root. The [disposable pilot](local-evaluation.md) is separate. It has its own director, resident and sample material.

## Open the library

```sh
./scripts/dev.sh --library
```

Use the printed URL, handle `director` and temporary passphrase in a browser. The desk binds to this Mac. Each start replaces the local sign-in. **Ctrl-C keeps the library**. This preparation copy has no enrolled residents and makes no changes to a hosted program.

In **Sources**, filter by specialty, title or status. The summary separates active sources and sources with eligible text. **With eligible text** filters out active records without a usable section. **Refresh library** picks up new imports. Source status is internal to the program. Residents have no library sign-in or source search.

## Match a program topic

Since [ADR 0045](adr/0045-gap-bundles-built-from-sources.md), activation is the only gate between a source and a resident's assistant. Sections of an active source can be sent to build a study bundle for a matching flag. No study note is written or approved.

1. Open **Sources → Test a gap topic**. Use a short program topic, such as a learning objective. Never enter an actual resident question or patient information. This runs the same lookup as a bundle build without opening a resident workspace.
2. Up to five sections can appear. These are what a resident's assistant would receive, as title and text only. Select one to inspect its original text, edition, location, citations and rights. If an expected section is missing, check for a missing paragraph credit or an excluded source. **Curriculum coverage** has a broader search for faculty objectives and examples.
3. **Put on hold** removes the whole source from matching. Bundles already built on it stop being shown and the resident's assistant builds again. Activating a new version does the same for the older version.

Abbreviations are linked to their full names in both directions, with plurals and British spellings, so "HFrEF" and "heart failure with reduced ejection fraction" find the same sections. An abbreviation with several meanings is tried with each. To add or correct one, edit the [terminology list](../apps/api/src/vademecum/storage/terminology.tsv). The list only widens a search. It never changes any text.

Capitalization and common question introductions are normalized. A section qualifies when it carries every search word of a short topic or most of a longer one. No generation runs on the server. The resident's assistant is the only model.

## Review new material

A bundle may teach something the sources do not say. After the bundle passes its second check, each such statement arrives on **New material** with a date and the source it sits beside. It carries no resident, question or time of day. The same applies when the check reports that a source looks out of date.

- Ask your own assistant, signed in on your director account, to review new material. It acts as a second reviewer. What it accepts becomes an active source at once, titled with "· Addition" or "· Correction" and attributed as machine written and not reviewed by faculty. What it rejects is closed with a reason. Anything it is unsure of stays for you.
- Or decide in the browser. **Stage on hold** creates a held source for your usual review. **Dismiss** closes the proposal.
- **Added by the second assistant** lists what entered the library without a person. Start your periodic source audit there. Open an item to read it or put it on hold.

A correction is added beside the source it disputes. The original stays active until you hold or replace it. The local preparation copy has no residents and no assistant, so this page stays empty there.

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

Historical summaries and citations are unverified. The rights label reflects the supplied declaration. Review the original, check for patient details and confirm permission before **Activate source**. A legacy section needs a usable text credit for every paragraph when the source contains paragraph citations. Uncredited summaries and mixed slide or image citations remain outside the matching index. Keep unresolved material on hold. Revisions require new review.

## Verify and protect the local copy

```sh
./scripts/dev.sh --library --status
./scripts/dev.sh --library --verify
```

Status counts internal source states and indexed text eligibility. Verification checks database integrity, foreign keys, source and passage hashes, the search index, exclusions and the absence of presentation and image records. It cannot certify clinical quality or detect all sensitive information. Run `./scripts/dev.sh --library --audit` to refresh the [curriculum report](curriculum-coverage.md).

The owner-only data directory is `~/Library/Application Support/Vademecum Director/Library`. Preserve authorized originals separately. Before a backup, stop imports and the desk. Make a consistent SQLite backup of `vademecum-common.sqlite3` with both `.local-director` and `.hosted-pilot` markers. For a fresh director login pair an empty local access store with a copy that has no enrollment rows. Never copy credentials or raw media to another deployment. Restore into a separate owner-only folder, reapply exclusions and test integrity before switching. Use a sanitized snapshot only. See the [rollout gates](hosted-pilot.md#proposed-rollout-gates).

To give the [hosted machine](hosting.md) its library, run `./scripts/host.sh library` once. It makes that sanitized snapshot for you. This library is read and not changed, and its sign-ins stay here. The two libraries are separate from then on, so add later sources on the hosted desk.
