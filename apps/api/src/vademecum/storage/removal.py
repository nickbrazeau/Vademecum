"""Take a text out of the library for good, for example when its owner withdraws permission.

Every version goes, with what was read in it and what was noted or added beside it. An id, the day and a hash of the
words stay. They keep the same text from being added again unnoticed, and take it out of a copy that is restored later.
A text that was imported from a file stays, because its original does.
"""

from __future__ import annotations

import sqlite3

from ..db import transaction
from . import curriculum, knowledge
from .common import utc_now
from .sources import ConflictError

# Every version of a source, and what was added beside any of them, however far down. CROSS JOIN keeps this order.
_BELONGING = """
WITH RECURSIVE belonging (id, title) AS (
    SELECT id, title FROM knowledge_documents WHERE site_id = :site AND id = :document
    UNION
    SELECT d.id, d.title FROM belonging CROSS JOIN knowledge_documents d
        ON d.site_id = :site AND d.title = belonging.title COLLATE NOCASE
    UNION
    SELECT d.id, d.title FROM belonging CROSS JOIN source_proposals p ON p.document_id = belonging.id
    JOIN knowledge_documents d ON d.id = p.added_document_id)
SELECT d.id, d.title, d.version, d.status, EXISTS (SELECT 1 FROM library_imports i WHERE i.document_id = d.id) AS imported
FROM belonging JOIN knowledge_documents d ON d.id = belonging.id ORDER BY d.title, d.version
"""


def remove(db: sqlite3.Connection, site: str, document_id: str, revision: int) -> None:
    """Only for a source that is wholly out of use, so that nothing disappears from under a resident unannounced."""
    with transaction(db, immediate=True) as tx:
        source = curriculum.document(tx, site, document_id)
        if source["revision"] != revision or source["version"] != source["latest_version"]:
            raise ConflictError("version_changed", "The source changed. Refresh the library and check it again.")
        found = tx.execute(_BELONGING, {"site": site, "document": document_id}).fetchall()
        if any(one["imported"] for one in found):
            raise ConflictError("imported_source", "This source was imported from a file, and the original is kept on purpose. "
                                                   "Leave it on hold. The person who runs the server can remove both.")
        if used := [f"{one['title']}, version {one['version']}" for one in found if one["status"] == "active"]:
            raise ConflictError("in_use", f"Put on hold first: {'; '.join(used)}. "
                                          "All versions go together, with what was added beside them.")
        for version in tx.execute(
            "SELECT id FROM knowledge_documents WHERE site_id = ? AND title = ? COLLATE NOCASE", (site, source["title"]),
        ).fetchall():
            bodies = tx.execute("SELECT body FROM knowledge_chunks WHERE document_id = ? ORDER BY chunk_index", (version["id"],))
            tx.execute(
                "INSERT INTO removed_sources (document_id, site_id, text_hash, removed_on) VALUES (?, ?, ?, ?)",
                (version["id"], site, knowledge.fingerprint([body for body, in bodies]), utc_now()[:10]),
            )
        _take(tx, site, found)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # Now, and not whenever the journal is next written back.


def repeat(db: sqlite3.Connection, removed: list[tuple[str, str, str, str]]) -> int:
    """Take the same sources out of a copy from before their removal, also if they are in use there. How many it had."""
    had = 0
    with transaction(db, immediate=True) as tx:
        for document, site, words, day in removed:
            tx.execute("INSERT OR REPLACE INTO removed_sources (document_id, site_id, text_hash, removed_on)"
                       " SELECT ?, id, ?, ? FROM sites WHERE id = ?", (document, words, day, site))
            if found := tx.execute(_BELONGING, {"site": site, "document": document}).fetchall():
                _take(tx, site, found)
                had += 1
    return had


def _take(tx: sqlite3.Connection, site: str, documents: list[sqlite3.Row]) -> None:
    ids = [(document["id"],) for document in documents]
    for statement in (
        "DELETE FROM knowledge_fts WHERE chunk_id IN (SELECT id FROM knowledge_chunks WHERE document_id = ?)",
        "DELETE FROM source_readings WHERE document_id = ?",
        "DELETE FROM source_proposals WHERE document_id = ?",
        "DELETE FROM source_proposals WHERE added_document_id = ?",
        "DELETE FROM knowledge_documents WHERE id = ?",
    ):
        tx.executemany(statement, ids)
    # The same words may wait beside another source. They could not be added, and would only hold up the review.
    notes = tx.execute("SELECT id, body FROM source_proposals WHERE site_id = ? AND added_document_id IS NULL", (site,)).fetchall()
    tx.executemany("DELETE FROM source_proposals WHERE id = ?",
                   [(note["id"],) for note in notes if knowledge.removed_on(tx, site, [note["body"]])])
    tx.execute("INSERT INTO knowledge_fts (knowledge_fts) VALUES ('optimize')")  # Until it is rebuilt, the index keeps deleted words.
