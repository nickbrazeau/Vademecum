"""Site-scoped common knowledge repository.

The repository is intentionally separate from a resident workspace. It is
indexed once per site. A director stages located passages for review. Publication
atomically replaces the previous version. Resident data never belongs here.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from ..db import transaction
from ..ingest.collection import resident_text
from .common import content_hash, new_id, utc_now
from .sources import ConflictError

ALLOWED_LICENSES = frozenset({"public_domain", "open_license", "institution_owned"})
ALLOWED_SOURCE_KINDS = frozenset({"guideline", "lecture", "review", "note", "other"})
# How this program does something, which may differ from national guidance on purpose. The title says so,
# because the title is all an assistant gets beside the text. Like every " · " label it is no search word.
LOCAL_PRACTICE = " · Local practice"
MAX_TITLE = 200
MAX_ENTRY = 3000
# The location of an entry's only passage. A search skips this word, so it never finds an entry by it.
ENTRY = "Overview"
# Half of a symbol, which nothing can save, and the sign for one that a program could not read. It may have been the unit of a dose.
BROKEN_CHARACTER = re.compile("[\ud800-\udfff\ufffd]")
# After a sentence or a line of a list. The other line breaks of a page stand inside a sentence.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n\s*(?=[-*\u2022#\n])")


def is_local(title: str) -> bool:
    return title.casefold().endswith(LOCAL_PRACTICE.casefold())


def local_title(title: str) -> str:
    """The title with the label, once."""
    return title if is_local(title) else title + LOCAL_PRACTICE


def kept_title(source_kind: str, title: str) -> str:
    """The title a source of this kind is stored under."""
    return local_title(title) if source_kind == "local" else title


def as_seen(title: str) -> str:
    """One form for titles that look the same. A Mac spells the accents in file names another way than most documents do."""
    return " ".join(unicodedata.normalize("NFC", title).split()).casefold()


def fingerprint(bodies: list[str]) -> str:
    """The same for the same words, whatever their title, credit or division into passages."""
    return content_hash(as_seen(" ".join(bodies)))


def removed_on(db: sqlite3.Connection, site_id: str, bodies: list[str]) -> str | None:
    """The day a director removed exactly these words for good. The last one, because they can be added again."""
    return db.execute(
        "SELECT max(removed_on) FROM removed_sources WHERE site_id = ? AND text_hash = ?", (site_id, fingerprint(bodies)),
    ).fetchone()[0]


def passages_of(db: sqlite3.Connection, document_id: str) -> list[str]:
    return [body for body, in db.execute("SELECT body FROM knowledge_chunks WHERE document_id = ? ORDER BY chunk_index", (document_id,))]


def with_words(db: sqlite3.Connection, site_id: str, passages: list[str]) -> list[dict]:
    """The sources that have a sentence of these passages in any version. Each by its latest version.

    One under five words stands in many texts, so a passage of only such ones counts as a whole. One that more than 20
    sources share is a notice, such as one about copyright. It would hide the copies.
    """
    found = {}
    for passage in passages:
        for words in [part for part in _SENTENCE_END.split(passage) if len(part.split()) >= 5] or [passage]:
            there = {row["document_id"]: dict(row) for row in db.execute(
                "SELECT (SELECT v.id FROM knowledge_documents v WHERE v.site_id = d.site_id AND v.title = d.title COLLATE NOCASE"
                " ORDER BY v.version DESC LIMIT 1) AS document_id, d.title FROM knowledge_fts f JOIN knowledge_chunks c ON c.id = f.chunk_id"
                " JOIN knowledge_documents d ON d.id = c.document_id WHERE knowledge_fts MATCH ? AND d.site_id = ?",
                ('body : "' + words.replace('"', " ").replace("\0", " ") + '"', site_id))}
            found |= there if len(there) <= 20 else {}
    return sorted(found.values(), key=lambda source: as_seen(source["title"]))


@dataclass(frozen=True)
class KnowledgeHit:
    id: str
    title: str
    locator: str
    snippet: str
    document_id: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def ensure_site_and_resident(
    connection: sqlite3.Connection,
    *,
    site_id: str,
    site_name: str,
    resident_id: str,
) -> None:
    """Create the site membership used by the authenticated request.

    The resident id is internal authentication context and is never returned by
    the API. A later SSO/invitation integration will own these records instead.
    """
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "INSERT INTO sites (id, name, created_at, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name = excluded.name, updated_at = excluded.updated_at",
            (site_id, site_name, now, now),
        )
        tx.execute(
            "INSERT INTO site_residents (resident_id, site_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(resident_id) DO NOTHING",
            (resident_id, site_id, now, now),
        )


def _carry_credits(
    db: sqlite3.Connection, previous_id: str, document_id: str, chunks: list[tuple[str, str]],
) -> None:
    """Keep historical credits only for unchanged, unambiguous sections, even when reordered.

    The old title-line list covers the old note only. For an unchanged
    section its original list is still the credit for each paragraph.
    """
    original = db.execute(
        "SELECT chunk_index, body FROM knowledge_chunks WHERE document_id=?", (previous_id,),
    ).fetchall()
    by_body: dict[str, int | None] = {}
    for index, body in original:
        by_body[body] = None if body in by_body else index
    whole = db.execute(
        "SELECT n.credit, EXISTS (SELECT 1 FROM media_credits m WHERE m.document_id=n.document_id)"
        " FROM note_reference_lists n JOIN knowledge_documents d ON d.id=n.document_id"
        " WHERE n.document_id=? AND d.version=1 AND d.source_kind='note'", (previous_id,),
    ).fetchone()
    if whole and whole[1]:
        # The list was excluded as a whole. It cannot become ordinary paragraph
        # citations by a revision. The original still holds the complete record.
        return
    for index, (_, body) in enumerate(chunks):
        old = by_body.get(body)
        if old is None:
            continue
        if whole:
            db.executemany(
                "INSERT INTO study_credits(document_id, chunk_index, paragraph, credit) VALUES (?,?,?,?)",
                [(document_id, index, p, whole[0]) for p in range(1, body.count("\n\n") + 2)],
            )
        else:
            db.execute(
                "INSERT INTO study_credits(document_id, chunk_index, paragraph, credit)"
                " SELECT ?, ?, paragraph, credit FROM study_credits WHERE document_id=? AND chunk_index=?",
                (document_id, index, previous_id, old),
            )


def _sent_again(tx: sqlite3.Connection, site_id: str, title: str, digest: str) -> str | None:
    """The held source that the very same request saved, if nobody has touched it since. The answer to that one was lost."""
    saved = tx.execute(
        "SELECT id FROM (SELECT id, content_hash, status, revision FROM knowledge_documents WHERE site_id = ? AND title = ? COLLATE NOCASE"
        " ORDER BY version DESC LIMIT 1) WHERE content_hash = ? AND status = 'held' AND revision = 1", (site_id, title, digest),
    ).fetchone()
    return saved and saved["id"]


def add_document(
    connection: sqlite3.Connection,
    *,
    site_id: str,
    title: str,
    source_kind: str,
    license: str,
    chunks: list[tuple[str, str]],
    attribution: str = "",
    replaces_id: str | None = None,
    staged: bool = False,
    again: bool = False,
) -> str:
    """Add a licensed document and its chunks, indexing each chunk once. A "local" one is a note with the label in its title.

    Words that were removed for good only come back `again` from a director who was told so.
    """
    title, source_kind = kept_title(source_kind, title), "note" if source_kind == "local" else source_kind
    if license not in ALLOWED_LICENSES:
        raise ValueError("the common repository accepts only approved material licenses")
    if source_kind not in ALLOWED_SOURCE_KINDS:
        raise ValueError("the common repository source kind is not supported")
    if not chunks or any(not locator.strip() or not body.strip() for locator, body in chunks):
        raise ValueError("a knowledge document needs non-empty located chunks")
    document_id = new_id("doc")
    now = utc_now()
    if staged and not attribution.strip():
        raise ValueError("Provide attribution for the source.")
    digest = content_hash(title, source_kind, license, attribution, *(part for chunk in chunks for part in chunk))
    words = [body for _, body in chunks]
    with transaction(connection, immediate=True) as tx:
        previous = tx.execute(
            "SELECT id, version, content_hash, study_area FROM knowledge_documents"
            " WHERE site_id = ? AND title = ? COLLATE NOCASE ORDER BY version DESC LIMIT 1",
            (site_id, title),
        ).fetchone()
        if (previous["id"] if previous else None) != replaces_id:
            if saved := _sent_again(tx, site_id, title, digest):
                return saved
            if not replaces_id:
                raise ConflictError("title_taken", "This title is in the library already. Open that source and choose “New version” there, "
                                                   "or use another title here.")
            raise ConflictError("version_changed", "Open the latest version before adding a revision.")
        # The version it replaces may have the same words. Then none come back.
        there = previous and fingerprint(passages_of(tx, previous["id"])) == fingerprint(words)
        if not again and not there and (removed := removed_on(tx, site_id, words)):
            day = date.fromisoformat(removed)
            raise ConflictError("removed_source", f"This text was removed for good on {day:%B} {day.day}, {day.year}. "
                                                  "Read it once more before you add it again.")
        if previous and previous["content_hash"] == digest:
            raise ConflictError("duplicate_source", "That version is already in the library.")
        version = previous["version"] + 1 if previous else 1
        if previous and not staged:
            raise ValueError("Revisions require director review.")
        tx.execute(
            "INSERT INTO knowledge_documents "
            "(id, site_id, title, source_kind, license, content_hash, created_at, updated_at,"
            " version, status, attribution, rights_confirmed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (document_id, site_id, title, source_kind, license, digest, now, now,
             version, "held" if staged else "active", attribution, now if staged else None),
        )
        if previous and previous["study_area"]:
            tx.execute(
                "UPDATE knowledge_documents SET study_area = ?, rights_confirmed_at = NULL WHERE id = ?",
                (previous["study_area"], document_id),
            )
        for index, (locator, body) in enumerate(chunks):
            chunk_id = new_id("chn")
            tx.execute(
                "INSERT INTO knowledge_chunks "
                "(id, document_id, chunk_index, locator, body, content_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (chunk_id, document_id, index, locator, body, content_hash(locator, body), now),
            )
            tx.execute(
                "INSERT INTO knowledge_fts (chunk_id, site_id, title, locator, body) "
                "VALUES (?, ?, ?, ?, ?)",
                (chunk_id, site_id, title, locator, body),
            )
        if previous and previous["study_area"]:
            _carry_credits(tx, previous["id"], document_id, chunks)
    return document_id


def rename(tx: sqlite3.Connection, document_id: str, title: str) -> None:
    """Another title for one version. That is a change, so bundles built on it are withdrawn. What was read in it still counts."""
    text = tx.execute("SELECT * FROM knowledge_documents WHERE id = ?", (document_id,)).fetchone()
    parts = tx.execute("SELECT locator, body FROM knowledge_chunks WHERE document_id = ? ORDER BY chunk_index", (document_id,))
    digest = content_hash(title, text["source_kind"], text["license"], text["attribution"], *(part for chunk in parts for part in chunk))
    tx.execute("UPDATE knowledge_documents SET title = ?, content_hash = ?, updated_at = ?, revision = revision + 1 WHERE id = ?",
               (title, digest, utc_now(), document_id))
    tx.execute("UPDATE source_readings SET text_hash = ? WHERE site_id = ? AND text_hash = ?", (digest, text["site_id"], text["content_hash"]))
    tx.execute("UPDATE knowledge_fts SET title = ? WHERE chunk_id IN (SELECT id FROM knowledge_chunks WHERE document_id = ?)",
               (title, document_id))


def _rows(numbers: list[int]) -> str:
    more = f" and {len(numbers) - 10} more" if len(numbers) > 10 else ""
    return f"Row{'s' if len(numbers) > 1 else ''} {', '.join(map(str, numbers[:10]))}{more}"


def add_entries(
    connection: sqlite3.Connection, *, site_id: str, entries: list[tuple[str, str]], source_kind: str, license: str, attribution: str,
) -> list[str]:
    """Each title and text as a held source of its own, all or none.

    A refusal names rows by number and never repeats their text. A title that is in the library already is
    refused as well, because a list must not quietly turn into new versions. Only the very same list is not.
    """
    names = [as_seen(kept_title(source_kind, title)) for title, _ in entries]
    listed, limit = Counter(names), MAX_TITLE - len(kept_title(source_kind, ""))
    refused: dict[str, list[int]] = defaultdict(list)
    saved = []
    with transaction(connection, immediate=True) as tx:
        known = {as_seen(row["title"]) for row in tx.execute("SELECT title FROM knowledge_documents WHERE site_id = ?", (site_id,))}
        for number, (name, (title, text)) in enumerate(zip(names, entries), 1):
            if not title or not text:
                refused["add a topic and a text"].append(number)
            elif BROKEN_CHARACTER.search(title + text):
                refused["remove the broken character"].append(number)
            elif len(title.splitlines()) > 1:
                refused["put the topic on one line"].append(number)
            elif len(kept_title(source_kind, title)) > MAX_TITLE or len(text) > MAX_ENTRY:
                refused[f"shorten the topic to {limit} characters or the text to {MAX_ENTRY:,}"].append(number)
            elif not resident_text(title, text):
                refused["remove the link, slide or picture"].append(number)
            elif removed_on(tx, site_id, [text]):
                refused["this text was removed for good. Add it under One source if it should come back"].append(number)
            elif listed[name] > 1:
                refused["list each topic once"].append(number)
            elif name in known:
                refused["this topic is in the library already"].append(number)
                there, kind = kept_title(source_kind, title), "note" if source_kind == "local" else source_kind
                saved.append(_sent_again(tx, site_id, there, content_hash(there, kind, license, attribution, ENTRY, text)))
        if len(saved) == len(entries) and all(saved):
            return saved
        if refused:
            raise ConflictError("rows_refused", " ".join(
                ["Nothing was saved.", *(f"{_rows(numbers)}: {what}." for what, numbers in refused.items())]))
        return [
            add_document(
                tx, site_id=site_id, title=title, source_kind=source_kind, license=license, attribution=attribution,
                chunks=[(ENTRY, text)], staged=True,
            ) for title, text in entries
        ]


def search(
    connection: sqlite3.Connection,
    *,
    site_id: str,
    query: str,
    limit: int = 10,
) -> list[KnowledgeHit]:
    """Deterministic site-filtered FTS search; no resident data is included."""
    rows = connection.execute(
        "SELECT f.chunk_id, f.locator, f.title, f.body, c.document_id "
        "FROM knowledge_fts AS f JOIN knowledge_chunks AS c ON c.id = f.chunk_id "
        "JOIN program_documents AS d ON d.id = c.document_id AND d.site_id=f.site_id "
        "WHERE f.site_id = ? AND d.status = 'active' AND knowledge_fts MATCH ? "
        "ORDER BY bm25(knowledge_fts), f.chunk_id LIMIT ?",
        (site_id, query, limit),
    ).fetchall()
    return [
        KnowledgeHit(
            id=row["chunk_id"],
            title=row["title"],
            locator=row["locator"],
            snippet=row["body"][:400],
            document_id=row["document_id"],
        )
        for row in rows
    ]
