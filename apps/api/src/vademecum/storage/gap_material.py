"""Find the program sections one resident gap is built from (ADR 0045, ADR 0048).

The resident's assistant names the words to look for. Only the common connection
sees program material. No resident key, text, search word or result is written
there. What leaves is the section text and its title, for the resident's own open
flag, so their assistant can build from it. No prepared answer is stored or
returned here.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from functools import lru_cache

from ..db import transaction
from ..ingest.collection import text_only
from . import coverage, readings
from .common import RESULT_BYTES, content_hash, wire
from .flags import Flag
from .sources import ConflictError
from .terminology import Field, Group, Question, broader

EXCERPT_CHARACTERS = 6000
PREVIEW = 5     # sections the director sees for one topic
SECTIONS = 20   # sections for all of an assistant's words together
WIDER = 2
RARE = 40
Allowed = Callable[[str], bool]  # which documents a search may use
Anchor = Callable[[str, int], dict | None]

_ANCHOR = """
    SELECT c.id, c.chunk_index, c.locator, c.body, c.content_hash AS passage_hash,
           d.id AS doc, d.site_id, d.title, d.version, d.revision, d.content_hash AS source_hash,
           d.license, d.attribution, d.source_kind
    FROM context_passages c JOIN knowledge_documents d ON d.id=c.document_id
    WHERE d.site_id=? AND d.id=? AND c.chunk_index=?
"""


def _anchors(db: sqlite3.Connection, site: str) -> Anchor:
    """Validate a document once per read transaction, even if many search terms hit several of its sections.

    No result survives this lookup. A later request, including a retry, reads and checks the sources anew.
    """
    digests: dict[str, str] = {}

    @lru_cache(maxsize=2 * SECTIONS)
    def anchor(document_id: str, index: int) -> dict | None:
        row = db.execute(_ANCHOR, (site, document_id, index)).fetchone()
        if row is None or row["passage_hash"] != content_hash(row["locator"], row["body"]):
            return None
        if document_id not in digests:
            parts = db.execute(
                "SELECT locator,body FROM knowledge_chunks WHERE document_id=? ORDER BY chunk_index", (document_id,)
            )
            digests[document_id] = content_hash(row["title"], row["source_kind"], row["license"], row["attribution"],
                                               *(part for pair in parts for part in pair))
        if row["source_hash"] != digests[document_id] or not text_only(row["locator"], row["body"]):
            return None
        if len(row["body"]) > EXCERPT_CHARACTERS and any(
            len(word) > EXCERPT_CHARACTERS for word in re.split("[ \n]", row["body"])
        ):
            return None
        return dict(row)

    return anchor


def _hits(db: sqlite3.Connection, site: str, question: Question, allowed: Allowed, **how) -> list[coverage.Hit]:
    return [hit for hit in coverage.candidates(db, site, question, **how) if allowed(hit.row["document_id"])]


def _in_turn(lists: Iterable[list]) -> Iterator:
    """The first of each list, then the second of each, and so on."""
    lists = list(lists)
    for n in range(max(map(len, lists), default=0)):
        yield from (one[n] for one in lists if n < len(one))


def _articles(
    db: sqlite3.Connection, site: str, group: Group, whole: Question, allowed: Allowed, places: int, local: bool,
) -> list[coverage.Hit]:
    """Sections of the articles about one thing a question mentions, best for the whole question first.

    A medical name may stand anywhere in a title or heading. An ordinary word
    must be the entire title: "Ascites", never the "fast" in "Acid-fast staining".
    """
    question = coverage.read(group.text)
    hits = [hit for hit in _hits(
        db, site, question, allowed, needed=len(question.groups), asked=whole,
        within="title locator" if group.known else "title", local=local,
    ) if (hit.headed if group.known else hit.titled)]
    return coverage.best(coverage.meant(hits), places * 2, by="asked") if hits else []


def _search(
    db: sqlite3.Connection, site: str, words: str, allowed: Allowed, places: int, *, anchor: Anchor, local: bool = False,
) -> list[dict]:
    """Eligible sections for one topic, best first.

    A section must carry every part of a short topic, or most of a longer one.
    Places alternate between the sections most about it and the articles named
    for something in it. Places left over go to any article named for something
    mentioned, so a comparison ("TTP vs HUS") brings both sides even if no
    section covers both. A name with no article of its own ("HFrEF") starts from
    the wider one ("Heart failure"), not from sections that only mention it in
    passing. `local` looks only among texts on local practice, and never by the
    rarest word alone: in a few texts every word is rare.
    """
    question = coverage.read(words)
    if not question.needs:
        return []
    parts = len(question.groups)
    articles = lambda group: _articles(db, site, group, question, allowed, places, local)  # noqa: E731
    named = {group: articles(group) for group in question.groups} if parts > 1 else {}
    relevant = coverage.best([hit for hits in named.values() for hit in hits if hit.asked_count > 1], places * 2, by="asked")
    found: dict[str, dict] = {}

    def take(*turns: list[coverage.Hit]) -> None:
        for hit in _in_turn(turns):
            if hit.row["id"] not in found and len(found) < places:
                row = anchor(hit.row["document_id"], hit.row["chunk_index"])
                if row and row["id"] == hit.row["id"]:
                    found[row["id"]] = row

    def search(needed: int, among: set[str] | None = None) -> None:
        hits = [hit for hit in _hits(db, site, question, allowed, needed=needed, local=local) if among is None or hit.row["id"] in among]
        take(coverage.best(coverage.meant(hits), places * 2), relevant)

    for group in question.groups:
        if group.known and not articles(group):
            wider = ([hit for hit in articles(coverage.read(name).groups[0]) if hit.titled] for name in broader(group))
            take(next(filter(None, wider), [])[:WIDER])
    search(parts if parts <= 3 else -(-parts * 3 // 5))
    for known in (True, False):
        take(*(hits for group, hits in named.items() if group.known is known))
    if not found and parts > 1 and not local:
        subject = _rarest(db, site, question, allowed)
        if parts >= 3:
            search(-(-parts // 2), {hit.row["id"] for hit in subject} or None)
        take(coverage.best(coverage.meant(subject), places * 2))
    return list(found.values())


def _rarest(db: sqlite3.Connection, site: str, question: Question, allowed: Allowed) -> list[coverage.Hit]:
    """Sections with the rarest word of a question that no section covers: the "ferritin" in "high ferritin".

    A word that many sections use says too little to go on. Of two equally rare, the longer says more.
    """
    each = []
    for group in question.groups:
        alone = coverage.read(group.text)
        hits = _hits(db, site, alone, allowed, needed=len(alone.groups))
        if hits:
            each.append((len(hits), -len(group.text), hits))
    fewest = min(each, key=lambda found: found[:2], default=(0, 0, []))[2]
    return fewest if len(fewest) <= RARE else []


def _added(db: sqlite3.Connection, site: str, opened: str | None = None) -> tuple[dict[str, str], Callable[[str, str], list[str]]]:
    """The statements accepted from earlier bundles with their kind, and which corrections hold for a section now.

    A correction holds under the title of the source it disputes, also once a director has reworded that source or the
    correction. It holds for the disputed words, too, wherever else they stand: under a second title, and also when the
    first copy is on hold. A correction that was itself corrected gives way to the later one. The words alone never
    lead a correction that a machine accepted to a text that no machine overrules. A version that a director has
    `opened` stands in for the one in use under its title.
    """
    in_use = ("JOIN knowledge_documents {0} ON {0}.site_id = {1}.site_id AND {0}.title = {1}.title COLLATE NOCASE AND iif({0}.title = "
              "(SELECT title FROM knowledge_documents WHERE id = :opened) COLLATE NOCASE, {0}.id = :opened, {0}.status = 'active')")
    rows = db.execute(
        "SELECT p.kind, p.status, statement.id, p.document_id AS disputed, source.id AS beside FROM source_proposals p"
        f" JOIN knowledge_documents a ON a.id = p.added_document_id {in_use.format('statement', 'a')}"
        f" LEFT JOIN knowledge_documents b ON b.id = p.document_id LEFT {in_use.format('source', 'b')}"
        " WHERE p.site_id = :site ORDER BY p.decided_on, p.id", {"site": site, "opened": opened},
    ).fetchall()

    def words(document: str | None) -> list[str]:
        return [part["body"] for part in db.execute("SELECT body FROM knowledge_chunks WHERE document_id = ?", (document,))]

    corrections = [row for row in rows if row["kind"] == "correction" and row["beside"] != row["id"]]
    kinds = {row["id"]: row["kind"] for row in rows}
    if not corrections:
        return kinds, lambda _document, _body: []
    said = {row["id"]: words(row["id"]) for row in corrections}
    by_machine = {row["id"] for row in corrections if row["status"] == "accepted"}
    titled: dict[str, list[str]] = defaultdict(list)
    worded: dict[str, list[str]] = defaultdict(list)
    for row in corrections:
        titled[row["beside"]].append(row["id"])
        for body in dict.fromkeys(words(row["disputed"]) + words(row["beside"])):
            if body not in said[row["id"]]:
                worded[body].append(row["id"])

    def against(document: str, body: str, before: tuple[str, ...] = (), settled: bool = False, guarded: bool = False) -> list[str]:
        """`settled`: the way here passed a text that no machine overrules. `guarded`: from there the words alone led on."""
        settled = settled or readings.settled(db, site, document)
        found = [(one, guarded) for one in titled.get(document, ())] + [(one, guarded or settled) for one in worded.get(body, ())]
        return [*dict.fromkeys(
            last for one, guarded in found if one not in before and not (guarded and one in by_machine)
            for last in [*(x for text in said[one] for x in against(one, text, (*before, one), settled, guarded))] or [one])]

    return kinds, against


def _chosen(db: sqlite3.Connection, site: str, topics: list[str], places: int, room: int) -> list[dict]:
    """The best section for each topic, then the second best for each, until the places or the room are used up.

    Local practice comes first, because no assistant can look it up. It takes at
    most a quarter of a build. Then all program text competes by rank. A
    statement accepted from an earlier bundle is one line with the topic in its
    title. By rank alone a few of them would push out whole sections, so they
    only fill places left over. The sections of one source stay together. What
    corrects it follows the last of them, always, and takes no place. Each
    section keeps the topic it was found by. `room` is the bytes that all of
    them together may take in the assistant's result.
    """
    statements, against = _added(db, site)
    anchor = _anchors(db, site)
    chosen: dict[str, list[dict]] = {}
    beside: dict[str, list[dict]] = defaultdict(list)
    bodies: set[str] = set()

    def size(*rows: dict) -> int:
        """Of a long section one part is sent. Which one is settled later, so the largest counts."""
        return sum(max(wire({"handle": "E20", "title": row["title"], "text": text}) for text in _parts(row["body"])) + 1 for row in rows)

    def take(allowed: Allowed, most: int, space: int, *, again: int = 0, local: bool = False) -> None:
        """Up to `most` sections in `space` bytes. A search will find `again` more that were taken before."""
        nonlocal places, room
        for section in _in_turn(
            [row | {"topic": topic} for row in _search(db, site, topic, allowed, most + again, anchor=anchor, local=local)]
            for topic in topics
        ):
            if not most:
                return
            if section["body"] in bodies:
                continue
            document = section["doc"]
            listed = {row["doc"] for row in beside[document]}
            more = [row for one in against(document, section["body"]) if one not in listed and (row := anchor(one, 0))]
            needs = size(section, *more)
            if needs <= space:
                chosen.setdefault(document, []).append(section)
                beside[document] += more
                bodies.add(section["body"])
                places, room, most, space = places - 1, room - needs, most - 1, space - needs

    program = lambda document: document not in statements  # noqa: E731
    take(program, min(places, SECTIONS // 4), min(room, RESULT_BYTES // 4), local=True)
    take(program, places, room, again=len(bodies))
    if places and "addition" in statements.values():
        take(lambda document: statements.get(document) == "addition", places, room)
    return [row for document, sections in chosen.items() for row in (*sections, *beside[document])]


def preview(db: sqlite3.Connection, site: str, topic: str) -> dict:
    """The first sections a build would receive for these words. Nothing comes from resident accounts."""
    if not 1 <= len(coverage.terms(topic)) <= coverage.MAX_TERMS:
        raise ConflictError("invalid_topic", "Use a specific topic of up to twelve words.")
    with coverage.AT_ONCE, transaction(db):
        return {
            "sources": [
                {"document_id": a["doc"], "title": a["title"], "version": a["version"],
                 "chunk_index": a["chunk_index"], "locator": a["locator"]}
                for a in _chosen(db, site, [topic], PREVIEW, RESULT_BYTES)
            ],
        }


def corrections(db: sqlite3.Connection, site: str, source: dict) -> dict:
    """What always goes with a source that a director has open, or `instead` of one that is a correction itself.

    A hold takes a correction from every source at once. So each names the others it is sent with `also`, and a
    correction that is open names all it is `sent_with`. A version that was replaced, or that has a later one, is
    never sent again. Nothing goes with it.
    """
    if source["status"] == "superseded" or source["status"] == "held" and source["version"] < source["latest_version"]:
        return {"instead": False, "items": [], "sent_with": []}
    with transaction(db):
        statements, against = _added(db, site, source["id"])
        anchor = _anchors(db, site)
        found = dict.fromkeys(one for part in source["chunks"] for one in against(source["id"], part["body"]) if one != source["id"])
        rows = [row for one in found if (row := anchor(one, 0))]
        instead = statements.get(source["id"]) == "correction"
        others: dict[str, set[str]] = defaultdict(set)
        if rows or instead:
            for part in db.execute(
                "SELECT d.id, d.title, c.body FROM context_passages c JOIN knowledge_documents d ON d.id = c.document_id"
                " WHERE d.site_id = ? AND d.title <> ? COLLATE NOCASE", (site, source["title"]),
            ):
                if statements.get(part["id"]) != "correction":  # One that was corrected itself is not sent at all.
                    for one in against(part["id"], part["body"]):
                        others[one].add(part["title"])
        return {"instead": instead, "sent_with": sorted(others[source["id"]]), "items": [{
            "document_id": row["doc"], "title": row["title"], "body": row["body"], "also": sorted(others[row["doc"]]),
            "decided_on": db.execute(  # Its first version is the one that was accepted or staged.
                "SELECT max(p.decided_on) FROM knowledge_documents a JOIN source_proposals p ON p.added_document_id = a.id"
                " WHERE a.site_id = ? AND a.title = ? COLLATE NOCASE", (site, row["title"]),
            ).fetchone()[0],
        } for row in rows]}


def _parts(body: str) -> list[str]:
    """A section, or a long one cut into verbatim parts, at paragraphs where it can."""
    if len(body) <= EXCERPT_CHARACTERS:
        return [body]
    parts, rest = [], body.lstrip()
    while len(rest) > EXCERPT_CHARACTERS:
        # Imported sections are bounded at 12,000 characters. An unusually long paragraph can still
        # be cut at a line, sentence or word. No word is longer than a part: `_anchor` refuses those.
        # A cut in the second half comes first, so that a heading is not sent without its text.
        boundary, cut = next((b, at) for least in (EXCERPT_CHARACTERS // 2, 0) for b in ("\n\n", "\n", ". ", " ")
                             if (at := rest.rfind(b, least, EXCERPT_CHARACTERS + 1)) > 0)
        cut += boundary == ". "
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return [*parts, rest]


def _excerpts(row: dict) -> list[dict]:
    """Every part of a section that may be sent. The hash names the part, so the second check sees the same one."""
    return [{
        "document_id": row["doc"], "chunk_index": row["chunk_index"], "title": row["title"], "revision": row["revision"],
        "passage_hash": row["passage_hash"] if text == row["body"] else content_hash(row["passage_hash"], text), "text": text,
    } for text in _parts(row["body"])]


def _source(row: dict, flag: Flag) -> dict:
    """Of a long section the part about the words that found it, and of two such parts the one about the question."""
    parts = _excerpts(row)
    if len(parts) == 1:
        return parts[0]
    wanted = [coverage.read(words).needs for words in (row.get("topic", ""), f"{flag.text} {flag.topic or ''}")]

    def score(part: dict) -> tuple[int, ...]:
        field = Field(part["text"])
        return tuple(sum(need.met(field) for need in needs) for needs in wanted)

    return max(parts, key=score)


def sources_for_words(db: sqlite3.Connection, site: str, flag: Flag, words: list[str], room: int) -> list[dict]:
    """Sections for an open flag, found by the words its resident's assistant named, in no more than `room` bytes."""
    if flag.status != "open":
        return []
    topics: dict[str, str] = {}
    for word in words:
        topics.setdefault(" ".join(word.casefold().split()), word)
    with coverage.AT_ONCE, transaction(db):
        return [_source(row, flag) for row in _chosen(db, site, [*topics.values()], SECTIONS, room)]


def sources_by_reference(
    db: sqlite3.Connection, site: str, references: list[dict], against: Callable[[str, str], list[str]] | None = None,
) -> list[dict] | None:
    """The same sections again, or None if any was held, replaced, changed or corrected since.

    A bundle that brought a correction itself already says what holds now. The library accepting it changes nothing there.
    One correction may hold for several of them: also for a copy of the disputed text, and for the source behind a disputed
    correction. It is enough that the bundle told it about one.
    """
    def even(text: str) -> str:
        return " ".join(text.split()).casefold()

    out, rows = [], []
    with transaction(db):
        anchor = _anchors(db, site)
        for ref in references:
            row = anchor(ref["document_id"], ref["chunk_index"])
            if row is None or row["revision"] != ref["revision"]:
                return None
            source = next((part for part in _excerpts(row) if part["passage_hash"] == ref["passage_hash"]), None)
            if source is None:
                return None
            out.append(source)
            rows.append(row)
        against = against or _added(db, site)[1]
        sent = {ref["document_id"] for ref in references}
        told = {(ref["document_id"], even(note)) for ref in references for note in ref.get("outdated", ())}
        disputed: dict[str, set[str]] = defaultdict(set)  # By the correction that holds for them now.
        for row in rows:
            for one in against(row["doc"], row["body"]):
                disputed[one].add(row["doc"])
        for one, documents in disputed.items():
            new = None if one in sent else anchor(one, 0)
            if new and not any((document, even(new["body"])) in told for document in documents):
                return None
    return out


def in_use(db: sqlite3.Connection, site: str) -> Callable[[list[dict]], bool]:
    """Whether the sections behind a bundle still hold, for many bundles at one moment. The corrections are read once."""
    against = _added(db, site)[1]
    return lambda references: sources_by_reference(db, site, references, against) is not None


def abbreviations(flag: Flag) -> list[dict]:
    """The short forms in a flag and what each may stand for, for the assistant to write out or ask about."""
    found = {m.short: m for text in (flag.topic, flag.text) if text for m in coverage.read(text).meanings}
    return [{"short": m.short, "meanings": [term.full for term in m.terms]} for m in found.values()]
