"""Internal site index. A lexical match is a candidate, never a clinical finding."""

from __future__ import annotations

import heapq
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

from . import terminology
from .common import content_hash
from .knowledge import LOCAL_PRACTICE, is_local

MAX_TERMS = 12
# A lookup is all computing, so a dozen at once only get in each other's way. Two at a time
# answered twelve residents in one second at worst, against more than three without this.
AT_ONCE = threading.Semaphore(2)


def read(text: str) -> terminology.Question:
    return terminology.read(text, MAX_TERMS)


def terms(text: str) -> list[str]:
    """The search words in a question, without filler. Never shortened, so callers can refuse a long one."""
    return terminology.read(text, len(text) + 1).words


def every_word(question: terminology.Question) -> str:
    """A full-text expression: each typed word, or another name for it."""
    return " AND ".join(need.query() for need in question.needs)


def any_word(question: terminology.Question) -> str:
    return " OR ".join(need.query() for need in question.needs)


def _enough(db: sqlite3.Connection, question: terminology.Question, needed: int) -> str:
    """An expression that every section with `needed` parts matches, and as few others as possible.

    A section with three of four parts has at least one of any two of them, so it is
    enough to look for the two rarest. Otherwise "treatment" would read half the library.
    """
    parts = [" AND ".join(need.query() for need in question.needs if need.word in group.words) for group in question.groups]
    count = "SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH ?"
    parts.sort(key=lambda part: db.execute(count, (part,)).fetchone()[0])
    return " OR ".join(f"({part})" for part in parts[:len(parts) - needed + 1])


# Bind literal tokens only. Recheck the site and source records on every hit.
# Cross-site document frequency must never influence the ranking.
_PUBLISHED = """
    SELECT c.id, c.document_id, c.chunk_index, c.locator, c.body, c.content_hash, d.title, d.version, d.revision,
           d.attribution, d.license, d.source_kind, d.updated_at AS published_at
    FROM knowledge_fts f JOIN context_passages c ON c.id=f.chunk_id
    JOIN knowledge_documents d ON d.id=c.document_id
    WHERE knowledge_fts MATCH ? AND f.site_id=? AND d.site_id=f.site_id
      AND f.title=d.title AND f.locator=c.locator AND f.body=c.body
"""


@dataclass(frozen=True)
class Hit:
    row: sqlite3.Row
    matched: list[str]          # typed words this section answers
    about: tuple                # best first: the section's own subject
    asked: tuple                # best first: the rest of the question
    asked_count: int
    reading: tuple[int, ...]    # which meaning of an ambiguous short form it uses
    titled: bool                # the article is about exactly this
    headed: bool                # the article or this heading names it


def _is_named(lines: list[str], wordings: tuple[str, ...]) -> bool:
    return any(terminology.says(line, wording) for line in lines for wording in wordings)


def candidates(
    db: sqlite3.Connection, site: str, question: terminology.Question, *,
    needed: int, whole: bool = True, asked: terminology.Question | None = None, within: str = "", local: bool = False,
) -> Iterator[Hit]:
    """Eligible sections that answer at least `needed` parts of a question.

    `whole` also accepts a word from the article title, and `within` names the
    only columns to look in ("title locator"). `asked` is the rest of what the
    resident wrote. It orders sections and never adds one. `local` looks only
    among texts on local practice.
    """
    if needed == len(question.groups):
        expression = every_word(question)
    else:
        expression = _enough(db, question, needed) if needed else any_word(question)
    if within or not whole:
        expression = "{" + (within or "body locator") + "} : (" + expression + ")"
    if local:
        expression = f'title : "{LOCAL_PRACTICE.strip(" ·")}" AND ({expression})'
    for row in db.execute(_PUBLISHED, (expression, site)):
        if local and not is_local(row["title"]):
            continue
        # An appended specialty label is navigation metadata. Never match
        # a query by combining it with an otherwise unrelated passage.
        name = row["title"].split(" · ", 1)[0]
        title, heading, body = (terminology.Field(text) for text in (name, row["locator"], row["body"]))
        places = (title, heading, body) if whole else (heading, body)
        found = {need.word for need in question.needs if need.met(*places)}
        parts = sum(group.met(found, *places) for group in question.groups)
        if not found or parts < needed or row["content_hash"] != content_hash(row["locator"], row["body"]):
            continue
        # A named topic in a longer heading should beat a passing body
        # mention, even when an unrelated article sorts earlier by title.
        titles = terminology.titles(row["title"])
        topics = [terminology.subject(row["locator"])]
        named = {need.word for need in question.needs if need.met(title, heading)}
        in_body = {need.word for need in question.needs if need.met(body)}
        beside = 0
        if asked is not None:
            also = {need.word for need in asked.needs if need.met(title, heading, body)}
            beside = sum(group.met(also, title, heading, body) for group in asked.groups)
        titled = any(line in question.wordings for line in titles)
        headed = _is_named(titles + topics, question.wordings)
        subject = (
            not titled,
            not any(line in question.wordings for line in topics),
            not headed,
            -sum(group.met(named, title, heading) for group in question.groups), -len(named),
        )
        # The name itself beats its words in different sentences.
        said = -sum(group.said(title, heading, body) for group in question.groups)
        rest = (
            body.line.count(" ") < 31, -sum(group.met(in_body, body) for group in question.groups),
            row["title"].casefold(), row["chunk_index"], row["id"],
        )
        yield Hit(
            row, [need.word for need in question.needs if need.word in found],
            (-parts, -len(found), *subject, said, -beside, *rest), (-parts, said, -beside, *subject, *rest), beside,
            question.reading(title, heading, body), titled, headed,
        )


def meant(hits: list[Hit]) -> list[Hit]:
    """Let the rest of the question choose a meaning: "MS relapse" is not about mitral stenosis."""
    most: dict[tuple[int, ...], int] = {}
    for hit in hits:
        most[hit.reading] = max(most.get(hit.reading, 0), hit.asked_count)
    return [hit for hit in hits if most[hit.reading] == max(most.values())]


def best(hits: list[Hit], limit: int, *, by: str = "about") -> list[Hit]:
    """Best first. An abbreviation with several meanings gives each meaning a turn."""
    order = lambda hit: getattr(hit, by)  # noqa: E731
    if len({hit.reading for hit in hits}) < 2:
        return heapq.nsmallest(limit, hits, key=order)
    levels: dict[int, dict[tuple[int, ...], list[Hit]]] = defaultdict(lambda: defaultdict(list))
    for hit in sorted(hits, key=order):
        levels[order(hit)[0]][hit.reading].append(hit)
    chosen: list[Hit] = []
    for _, readings in sorted(levels.items()):
        turns = list(readings.values())
        chosen += [turn[n] for n in range(max(map(len, turns))) for turn in turns if n < len(turn)]
        if len(chosen) >= limit:
            break
    return chosen[:limit]


def match(db: sqlite3.Connection, site: str, text: str, *, limit: int = 5) -> dict:
    """Rank title, section and body on one passage. Never combine unrelated passages."""
    question = read(text)
    result = {"terms": question.words, "truncated": question.typed > len(question.needs), "status": "none", "passages": []}
    if not question.needs:
        return result
    with AT_ONCE:
        # The broad partial search runs only on a miss.
        hits = [h for h in candidates(db, site, question, needed=len(question.groups))
                if len(h.matched) == len(question.needs)]
        complete = bool(hits) and not result["truncated"]
        if not hits and len(question.needs) > 1:
            hits = list(candidates(db, site, question, needed=0, whole=False))
    for hit in best(hits, limit):
        item = dict(hit.row)
        del item["content_hash"]
        result["passages"].append({**item, "matched": hit.matched})
    if hits:
        result["status"] = "all_terms" if complete else "partial"
    return result
