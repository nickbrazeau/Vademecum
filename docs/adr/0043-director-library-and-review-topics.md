# ADR 0043 — Local curriculum preparation and optional weekly topics

## Scope

Prepare a program collection without enrolling residents or converting someone's personal database. Give a resident a playful way to choose a private question after viewing a weekly group summary. The two workflows have separate data boundaries.

## Local director preparation

The local launcher uses an owner-only directory and a dedicated site, separate from the disposable demo, single-user installation and hosted deployment. A file lock permits one local director desk. Existing invitations and token checks still apply. Only a single active local director can reopen the desk. Its temporary passphrase rotates on each launch. No session is created for a resident.

The operator explicitly selects a folder and confirms rights and attribution. No HTTP endpoint accepts a local filesystem path. The importer reads one document at a time and stages the parts in one transaction. A per-site file digest handles retries. Title conflicts require editorial review. The [operator guide](../director-library.md) describes size limits and recovery.

An exported study note becomes an attributed source with an editorial specialty label. The page ids of the personal workspace and embedded image links never enter the search index. Director-only citations are linked by section and paragraph. The first version also kept figure references and images. Since [ADR 0044](0044-director-context-and-gap-notes.md) the library accepts only text. Permission to use an article does not automatically cover slides or images. An import discards figure references and opens no image. Historical sources are not evidence judgments. Each imported note and revision requires explicit article and rights review at publication. No publication copies material to a deployed program.

A hold keeps the words. When the program may no longer keep a text, for example because its owner withdraws permission, a director can remove it for good, wherever it came from, once all its versions and everything added beside it are on hold. A correction whose disputed words also stand in another source stays and moves to that one, or residents would get them uncorrected. The words of the removed source are gone from every table, the search index and the database file. Where another source has a sentence of them, the desk names it. Its id, the date and a hash of the words without the title stay, so the same text is not added again unnoticed and a copy that is restored on the same machine loses it as well. A new machine knows nothing of the removal, so there it has to be repeated. A director who adds it by hand is told the day and has to confirm. A folder import and an assistant's note with the same words are refused. The file a source came from was never stored, only its size and a hash. Both go with the source.

## Optional topics on Today

Only the authenticated resident browser can request the panel. Opening it contributes nothing. A resident with a completed passage review this UTC week can explicitly pick one topic from a fixed list. The eligibility query tests existence inside that resident's database. No topic is inferred from a private flag or its source. No personal text, passage key, score or report enters the summary.

A single API process keeps a per-site, per-week set of salted participation digests separate from topic totals. There is no stored mapping between them. Repeated contributions are ignored under one lock. This is an in-memory pilot. A restart discards the totals, deduplication state and displayed results. An aggregate contribution cannot be retrieved as a personal record or withdrawn. No learner data is added to the common database.

At the first request following a weekly boundary the server discards the previous week's participation set and counters, retaining only the qualifying labels. Release begins Tuesday at 00:00 UTC, a day after the Monday-to-Sunday collection window ends. The list expires one week later. At least 12 residents must contribute and at least five must choose a topic and five choose something else. The response lists labels in fixed order, omits counts and provides no filters, history or live results. Only the requesting resident's own eligibility or participation is shown. Directors and conversation tools have no route to this feature.

The thresholds are pilot design choices. Small-group suppression alone cannot rule out inference from outside information. Before live use, assess disclosure risks, membership turnover, participation, retention, consent and access with the program. [NIST SP 800-188](https://csrc.nist.gov/pubs/sp/800/188/final) describes the need to assess de-identification and publication risk. A multi-worker deployment requires a separate design review. Never merge independent worker totals or expose raw counters.

The optional draw runs in the browser. It only starts a draft when requested. The resident still chooses whether to save a flag. The disposable demo has a clearly labelled fictional example to exercise the interface without simulating real participation.
