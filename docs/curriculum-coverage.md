# Review the program collection against the ABIM blueprint

Use this inventory to decide which **text sources to inspect or acquire**. Source presence, permission, clinical currency and readiness for residents are separate questions. This is a planning tool for directors. It does not test a learner, read flags or store faculty questions or answers.

## Refresh the local reports

Run both commands from the project root. The first checks the local director database and applies pending migrations. The second opens only the owner-only director common store in read-only mode. It needs the single active local site and both library markers. It never opens a resident workspace.

```sh
./scripts/dev.sh --library --verify
./scripts/dev.sh --library --audit
```

In Finder, use Shift-Command-G to open `~/Library/Application Support/Vademecum Director`. The audit replaces two owner-only files there. Copy them under a dated name first to keep a previous comparison.

- **Curriculum-coverage.html** works offline. Select a domain bar or filter the worklist by concept, alternate name, domain, source depth or missing task cue. Open **Search terms** to inspect what counted.
- **Curriculum-coverage.csv** contains the same checks, counts and task cues. It contains no source IDs, source text or resident data.

### Compare with a director draft review

If a matching review is available, **Open draft review** opens the separate, dated snapshot. **Review coverage** on a worklist row opens that exact check, including after filtering or sorting. The snapshot can contain private drafts and faculty references. Keep it in the owner-only director folder. Re-running the audit refreshes the active inventory and leaves the snapshot untouched.

The audit looks for `Curriculum development/Review.html` next to the report and an owner-only `Review-index.json` in that same subfolder. The index contains an ISO `date`, the `map_sha256` of the topic TSV and the `review_sha256` of the review page. A matching page supports fragments such as `#check-1` using the original one-based order of the individual checks. If the topic map or review changes, the audit omits the links until a matching snapshot is prepared. Only the snapshot date enters the audit. Review links do not change search eligibility or grant resident access.

The counts include only eligible active text. A projection that includes draft material does not establish clinical quality. Inspect accuracy, currency, attribution and permission before activation. Once a source is active, its sections can be used to build a study bundle for a matching open flag.

### Look up active text

For each focused check, copy the **Look up** words (`lookup_terms` in the CSV) into **Sources → Test a gap topic**. These words come from the public topic map. The primary phrase occurs in a heading and any qualifiers occur in the same eligible section. The first example name in the map may be different. The director search ranks exact titles, exact section headings and phrases in longer headings ahead of incidental mentions. It ignores appended specialty labels. Use **Curriculum coverage → Test search** for partial matches. The [director guide](director-library.md) explains what activation allows. Neither the topic inventory nor a search hit activates content.

## Reading the January 2026 map

The [ABIM Internal Medicine certification blueprint](https://www.abim.org/media/wvwoy3wi/internal-medicine-cert.pdf) lists 18 primary domains on page 1, overlapping themes and clinical tasks on page 2 and detailed content on pages 3–28. The [local topic map](curriculum-topics.tsv) groups content into 231 local families with 655 example checks. Another 39 checks span 11 overlapping themes, including equity. These are locally authored examples. They are neither official item counts nor an exhaustive list of diagnoses.

Each row gives a domain, whole-domain weight, blueprint page, family and search expressions. Semicolons separate local checks. A tilde groups alternate names or related examples for one check. A plus sign requires another group in the same section. The first name is shorthand for that group. `OLDER` expands to the age-related phrases listed in the [audit script](../scripts/curriculum_audit.py). Spelling, abbreviations and qualifiers can change results. Verify surprising matches and misses against the search terms and original text.

The audit checks the same active, site-scoped sections eligible for matching under [ADR 0044](adr/0044-director-context-and-gap-notes.md). It recomputes the source and section hashes, removes the appended specialty from title matching and compares whole normalized words and phrases. A title and a section heading cannot be joined to invent a phrase. A repeated concept in the body alone never counts as focused.

| Label | Requirement | Director action |
| --- | --- | --- |
| Focused | The primary phrase appears in a title or heading with the required qualifiers in the same section and at least 30 words of body text | Inspect depth, currency, alternative interpretations, permissions and direct support. Check single-source results first. |
| Mention only | The full phrase conditions are present, but only in body text or a shorter section | Check whether the discussion is substantive. Obtain dedicated material if needed. |
| No match | No eligible section meets all the phrase conditions | Check terminology and missing attribution before requesting material. |

Document counts are distinct within each check. The same material may match multiple topics and domains. A document counted as focused is excluded from that check's other-mention count. The 30-word threshold is a local screen. A broad title can overstate depth, while specific language or an unusual abbreviation can hide a useful section. The optional **No cautions** column counts only document IDs recorded as published with an empty minor-notes list in the historical machine review. Absent review entries cannot improve that count. This comparison grants no clinical or rights approval.

**Weighted gaps** sort by the approximate domain weight multiplied by the fraction of local checks lacking a focused match. Within a domain all checks have equal influence. Do not interpret this as exam coverage or sum page weights across repeated rows. Hypertension spans cardiology and nephrology with one shared weight. Overlapping themes have weight zero in this table. The task columns are lexical clues in focused sections for diagnosis, test use, management, risk and mechanisms. They cannot assess reasoning or visual interpretation.

## Update for the next cohort

ABIM [announced](https://blog.abim.org/internal-medicine-board-meeting-summary-fall-2026/) that the August 2027 certification exam will use an updated blueprint expected in January 2027. Download the current **certification** blueprint from the [official index](https://www.abim.org/about/abim-exams/blueprints/). Reconcile domains, topic families, task definitions, page numbers and the repeated domain weights. Review the treatment of prevention and contemporary topics. Update the map, report template, dates, source links and inventory regression tests together. Then rerun the inventory and review changed priorities with faculty. Keep faculty reference checks transient and resident records out of all coverage work.
