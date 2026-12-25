"""Choose the program sections one resident gap is built from (ADR 0045).

Only the common connection sees program material. No resident key, text or
search result is written there. What leaves is the section text and its title,
for the resident's own open flag, so their assistant can build from it. No
prepared answer is stored or returned here.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from collections.abc import Callable

from ..db import transaction
from ..ingest.collection import text_only
from . import coverage
from .common import content_hash
from .flags import Flag
from .map import SPECIALTY_ALIASES
from .sources import ConflictError
from .terminology import Field, Group, Question, broader

EXCERPT_CHARACTERS = 6000
SECTIONS = 5
WIDER = 2
RARE = 40
Allowed = Callable[[str], bool]  # which documents a search may use
# "Nephrology" says where to file a gap, not what it is about.
_SPECIALTIES = frozenset(SPECIALTY_ALIASES) | {
    name for slug in SPECIALTY_ALIASES.values() for name in (slug.replace("-", " "), slug.replace("-", " and "))
}

_ANCHOR = """
    SELECT c.id, c.chunk_index, c.locator, c.body, c.content_hash AS passage_hash,
           d.id AS doc, d.site_id, d.title, d.version, d.revision, d.content_hash AS source_hash,
           d.license, d.attribution, d.source_kind
    FROM context_passages c JOIN knowledge_documents d ON d.id=c.document_id
    WHERE d.site_id=? AND d.id=? AND c.chunk_index=?
"""


def _anchor(db: sqlite3.Connection, site: str, document_id: str, index: int) -> dict | None:
    """One section, only if it is active, licensed, plain text and exactly what was imported."""
    row = db.execute(_ANCHOR, (site, document_id, index)).fetchone()
    if row is None or row["passage_hash"] != content_hash(row["locator"], row["body"]):
        return None
    parts = db.execute(
        "SELECT locator,body FROM knowledge_chunks WHERE document_id=? ORDER BY chunk_index", (document_id,)
    )
    digest = content_hash(row["title"], row["source_kind"], row["license"], row["attribution"],
                          *(part for pair in parts for part in pair))
    if row["source_hash"] != digest or not text_only(row["locator"], row["body"]):
        return None
    if len(row["body"]) > EXCERPT_CHARACTERS and any(
        len(word) > EXCERPT_CHARACTERS for word in re.split("[ \n]", row["body"])
    ):
        return None
    return dict(row)


def _hits(db: sqlite3.Connection, site: str, question: Question, allowed: Allowed, **how) -> list[coverage.Hit]:
    return [hit for hit in coverage.candidates(db, site, question, **how) if allowed(hit.row["document_id"])]


def _articles(db: sqlite3.Connection, site: str, group: Group, whole: Question, allowed: Allowed) -> list[coverage.Hit]:
    """Sections of the articles about one thing the resident mentioned, best for the whole question first.

    A medical name may stand anywhere in a title or heading. An ordinary word
    must be the entire title: "Ascites", never the "fast" in "Acid-fast staining".
    """
    question = coverage.read(group.text)
    hits = [hit for hit in _hits(
        db, site, question, allowed, needed=len(question.groups), asked=whole,
        within="title locator" if group.known else "title",
    ) if (hit.headed if group.known else hit.titled)]
    return coverage.best(coverage.meant(hits), SECTIONS * 2, by="asked") if hits else []


def _search(db: sqlite3.Connection, site: str, about: str, asked: str, allowed: Allowed) -> list[dict]:
    """Up to five eligible sections for one question, or for one topic and a question about it.

    A section must carry every part of a short topic, or most of a longer one.
    With a question as well, places alternate between the sections most about
    the topic, the sections that best answer the question, and the articles
    named for something in it. Otherwise "DKA: when do I add dextrose?" would
    return the same sections as "DKA" alone.

    Places left over go to any article named for something mentioned, so a
    comparison ("TTP vs HUS") brings both sides even if no section covers both.
    A name with no article of its own ("HFrEF") starts from the wider one
    ("Heart failure"), not from sections that only mention it in passing.
    """
    question = coverage.read(about)
    if not question.needs:
        return []
    rest = coverage.read(asked) if asked else None
    whole = coverage.read(f"{about} {asked}")
    parts = len(question.groups)
    named = {group: _articles(db, site, group, whole, allowed) for group in whole.groups} if parts > 1 or rest else {}
    relevant = coverage.best([hit for hits in named.values() for hit in hits if hit.asked_count > 1], SECTIONS * 2, by="asked")
    found: dict[str, dict] = {}

    def take(*turns: list[coverage.Hit]) -> None:
        for n in range(max(map(len, turns), default=0)):
            for turn in turns:
                if n < len(turn) and turn[n].row["id"] not in found and len(found) < SECTIONS:
                    row = _anchor(db, site, turn[n].row["document_id"], turn[n].row["chunk_index"])
                    if row and row["id"] == turn[n].row["id"]:
                        found[row["id"]] = row

    def search(needed: int, among: set[str] | None = None) -> None:
        hits = [hit for hit in _hits(db, site, question, allowed, needed=needed, asked=rest)
                if among is None or hit.row["id"] in among]
        hits = coverage.meant(hits)
        least = min((hit.asked_count for hit in hits), default=0)
        answering = [hit for hit in hits if hit.asked_count > least]
        take(coverage.best(hits, SECTIONS * 2), coverage.best(answering, SECTIONS * 2, by="asked"), relevant)

    for group in whole.groups:
        if group.known and not _articles(db, site, group, whole, allowed):
            wider = ([hit for hit in _articles(db, site, coverage.read(name).groups[0], whole, allowed) if hit.titled]
                     for name in broader(group))
            take(next(filter(None, wider), [])[:WIDER])
    search(parts if parts <= 3 else -(-parts * 3 // 5))
    for known in (True, False):
        take(*(hits for group, hits in named.items() if group.known is known))
    if not found and not rest and parts > 1:
        subject = _rarest(db, site, question, allowed)
        if parts >= 3:
            search(-(-parts // 2), {hit.row["id"] for hit in subject} or None)
        take(coverage.best(coverage.meant(subject), SECTIONS * 2))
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


def _added(db: sqlite3.Connection, site: str) -> tuple[dict[str, str], Callable[[str], list[str]]]:
    """The statements accepted from earlier bundles with their kind, and which corrections hold for a source now.

    A director may have reworded a statement or its source, so each title leads to the version in use.
    A correction that was itself corrected gives way to the later one.
    """
    in_use = "JOIN knowledge_documents {0} ON {0}.site_id = {1}.site_id AND {0}.title = {1}.title COLLATE NOCASE AND {0}.status = 'active'"
    rows = db.execute(
        "SELECT p.kind, statement.id, source.id AS beside FROM source_proposals p"
        f" JOIN knowledge_documents a ON a.id = p.added_document_id {in_use.format('statement', 'a')}"
        f" LEFT JOIN knowledge_documents b ON b.id = p.document_id LEFT {in_use.format('source', 'b')}"
        " WHERE p.site_id = ? ORDER BY p.decided_on, p.id", (site,),
    ).fetchall()
    corrections = defaultdict(list)
    for row in rows:
        if row["kind"] == "correction" and row["beside"] != row["id"]:
            corrections[row["beside"]].append(row["id"])

    def holding(document: str) -> list[str]:
        return [last for one in corrections.get(document, ()) for last in holding(one) or [one]]

    return {row["id"]: row["kind"] for row in rows}, holding


def _chosen(db: sqlite3.Connection, site: str, *questions: tuple[str, str]) -> list[dict]:
    """Up to five sections: program text first, for the first question that finds any.

    A statement accepted from an earlier bundle is one line with the topic in its
    title. By rank alone a few of them would push out whole sections, and every
    bundle adds more, so they only fill places left over. A correction is sent
    only beside the source it disputes, always, and takes no place.
    """
    statements, corrections = _added(db, site)
    chosen: list[dict] = []

    def take(room: int, allowed: Allowed) -> int:
        found = next(filter(None, (_search(db, site, about, asked, allowed) for about, asked in questions)), [])[:room]
        for section in found:
            for row in (section, *(_anchor(db, site, document, 0) for document in corrections(section["doc"]))):
                if row and row["body"] not in {s["body"] for s in chosen}:
                    chosen.append(row)
        return room - len(found)

    room = take(SECTIONS, lambda document: document not in statements)
    if room and "addition" in statements.values():
        take(room, lambda document: statements.get(document) == "addition")
    return chosen


def preview(db: sqlite3.Connection, site: str, topic: str) -> dict:
    """The sections a bundle build would receive for this topic. Nothing comes from resident accounts."""
    if not 1 <= len(coverage.terms(topic)) <= coverage.MAX_TERMS:
        raise ConflictError("invalid_topic", "Use a specific topic of up to twelve words.")
    with coverage.AT_ONCE, transaction(db):
        return {
            "sources": [
                {"document_id": a["doc"], "title": a["title"], "version": a["version"],
                 "chunk_index": a["chunk_index"], "locator": a["locator"]}
                for a in _chosen(db, site, (topic, ""))
            ],
        }


def _excerpt(body: str, flag: Flag) -> str:
    """Choose a verbatim part of a long section, preferring whole paragraphs about the question."""
    if len(body) <= EXCERPT_CHARACTERS:
        return body
    question = coverage.read(f"{flag.text} {flag.topic or ''}")
    parts = []
    rest = body
    while len(rest) > EXCERPT_CHARACTERS:
        # Imported sections are bounded at 12,000 characters. An unusually
        # long paragraph can still be cut at a line, sentence or word.
        for boundary in ("\n\n", "\n", ". ", " "):
            cut = rest.rfind(boundary, 0, EXCERPT_CHARACTERS + 1)
            if cut > 0:
                cut += int(boundary == ". ")
                break
        else:
            # Never invent the end of a word or send a fragment of a long token.
            return ""
        parts.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    parts.append(rest)

    def score(part: str) -> int:
        field = Field(part)
        return sum(need.met(field) for need in question.needs)

    return max(parts, key=score)


def _source(row: dict, flag: Flag) -> dict:
    text = _excerpt(row["body"], flag)
    digest = row["passage_hash"]
    if text != row["body"]:
        digest = content_hash(digest, text)  # The second check must see exactly the same excerpt.
    return {
        "document_id": row["doc"], "chunk_index": row["chunk_index"], "title": row["title"],
        "passage_hash": digest, "revision": row["revision"], "text": text,
    }


def sources_for_flag(db: sqlite3.Connection, site: str, flag: Flag) -> list[dict]:
    """Sections for an open flag. A topic no source covers falls back to the question alone."""
    if flag.status != "open":
        return []
    topic = flag.topic or ""
    if " ".join(topic.casefold().split()) in _SPECIALTIES:
        topic = ""
    questions = [(topic, flag.text)] if topic else []
    with coverage.AT_ONCE, transaction(db):
        return [_source(row, flag) for row in _chosen(db, site, *questions, (flag.text, ""))]


def sources_by_reference(
    db: sqlite3.Connection, site: str, references: list[dict], flag: Flag,
) -> list[dict] | None:
    """The same sections again, or None if any was held, replaced or changed."""
    out = []
    with transaction(db):
        for ref in references:
            row = _anchor(db, site, ref["document_id"], ref["chunk_index"])
            if row is None or row["revision"] != ref["revision"]:
                return None
            source = _source(row, flag)
            if source["passage_hash"] != ref["passage_hash"]:
                return None
            out.append(source)
    return out


def abbreviations(flag: Flag) -> list[dict]:
    """The short forms in a flag and what each may stand for, for the assistant to write out or ask about."""
    found = {m.short: m for text in (flag.topic, flag.text) if text for m in coverage.read(text).meanings}
    return [{"short": m.short, "meanings": [term.full for term in m.terms]} for m in found.values()]
