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
_HALF_CHARACTER = re.compile("[\ud800-\udfff]")  # Left when a symbol is cut in two. No text with one can be saved.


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
    """The day a director removed exactly these words for good."""
    row = db.execute(
        "SELECT removed_on FROM removed_sources WHERE site_id = ? AND text_hash = ?", (site_id, fingerprint(bodies)),
    ).fetchone()
    return row[0] if row else None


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
) -> str:
    """Add a licensed document and its chunks, indexing each chunk once. A "local" one is a note with the label in its title."""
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
    with transaction(connection, immediate=True) as tx:
        if removed := removed_on(tx, site_id, [body for _, body in chunks]):
            day = date.fromisoformat(removed)
            raise ConflictError("removed_source", f"This text was removed for good on {day:%B} {day.day}, {day.year}. "
                                                  "It can only be added again in other words.")
        previous = tx.execute(
            "SELECT id, version, content_hash, study_area FROM knowledge_documents"
            " WHERE site_id = ? AND title = ? COLLATE NOCASE ORDER BY version DESC LIMIT 1",
            (site_id, title),
        ).fetchone()
        if (previous["id"] if previous else None) != replaces_id:
            raise ConflictError("version_changed", "Open the latest version before adding a revision.")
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


def _rows(numbers: list[int]) -> str:
    more = f" and {len(numbers) - 10} more" if len(numbers) > 10 else ""
    return f"Row{'s' if len(numbers) > 1 else ''} {', '.join(map(str, numbers[:10]))}{more}"


def add_entries(
    connection: sqlite3.Connection, *, site_id: str, entries: list[tuple[str, str]], source_kind: str, license: str, attribution: str,
) -> list[str]:
    """Each title and text as a held source of its own, all or none.

    A refusal names rows by number and never repeats their text. A title that is in the library already is
    refused as well, because a list must not quietly turn into new versions.
    """
    names = [as_seen(kept_title(source_kind, title)) for title, _ in entries]
    listed, limit = Counter(names), MAX_TITLE - len(kept_title(source_kind, ""))
    refused: dict[str, list[int]] = defaultdict(list)
    with transaction(connection, immediate=True) as tx:
        known = {as_seen(row["title"]) for row in tx.execute("SELECT title FROM knowledge_documents WHERE site_id = ?", (site_id,))}
        for number, (name, (title, text)) in enumerate(zip(names, entries), 1):
            if not title or not text:
                refused["add a topic and a text"].append(number)
            elif _HALF_CHARACTER.search(title + text):
                refused["remove the broken character"].append(number)
            elif len(title.splitlines()) > 1:
                refused["put the topic on one line"].append(number)
            elif len(kept_title(source_kind, title)) > MAX_TITLE or len(text) > MAX_ENTRY:
                refused[f"shorten the topic to {limit} characters or the text to {MAX_ENTRY:,}"].append(number)
            elif not resident_text(title, text):
                refused["remove the link, slide or picture"].append(number)
            elif removed_on(tx, site_id, [text]):
                refused["this text was removed for good"].append(number)
            elif listed[name] > 1:
                refused["list each topic once"].append(number)
            elif name in known:
                refused["this topic is in the library already"].append(number)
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
