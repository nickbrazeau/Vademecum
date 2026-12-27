"""Take a text out of the library for good, for example when its owner withdraws permission.

Every version goes, with what was read in it and what was noted or added beside it. A correction stays if another source
has the words it corrects, or residents would get them uncorrected. An id, the day and a hash of the words stay. They keep
the same text from being added again unnoticed, also by a repeat import, and take it out of a copy that is restored later. A
file it came from was never kept here.
"""

from __future__ import annotations

import sqlite3

from ..db import transaction
from . import curriculum, knowledge, readings
from .common import today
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
"""
_ALL = _BELONGING + """
SELECT d.id, d.title, d.version, d.status FROM belonging JOIN knowledge_documents d ON d.id = belonging.id ORDER BY d.title, d.version
"""
# The corrections among them whose disputed words stand in another source as well, one that is in use or can be activated.
# A note from before 0011 does not say which section it disputes, so any counts. The oldest come first: a note about a
# correction is always younger than that correction's own. Without the plus SQLite would sort every text of the library.
_NEEDED = _BELONGING + """
SELECT p.id, p.status, p.added_document_id, d.id AS other, d.title, there.chunk_index
FROM belonging CROSS JOIN source_proposals p ON p.document_id = belonging.id
    AND p.kind = 'correction' AND p.status IN ('proposed', 'staged', 'accepted')
CROSS JOIN knowledge_chunks disputed ON disputed.document_id = p.document_id
    AND disputed.chunk_index = ifnull(p.chunk_index, disputed.chunk_index)
CROSS JOIN knowledge_chunks there ON +there.body = disputed.body
CROSS JOIN knowledge_documents d ON d.id = there.document_id AND d.site_id = :site AND d.id NOT IN (SELECT id FROM belonging)
WHERE d.status = 'active' OR d.status = 'held' AND d.version = (
    SELECT max(v.version) FROM knowledge_documents v WHERE v.site_id = :site AND v.title = d.title COLLATE NOCASE)
ORDER BY p.rowid, d.status, d.title, there.chunk_index
"""


def remove(db: sqlite3.Connection, site: str, document_id: str, revision: int) -> list[dict]:
    """Only for a source that is wholly out of use, so that nothing disappears from under a resident unannounced.

    Returns the other sources that have some of its words. They stay, and only this tells the director.
    """
    gone = []
    with transaction(db, immediate=True) as tx:
        source = curriculum.document(tx, site, document_id)
        if source["revision"] != revision or source["version"] != source["latest_version"]:
            raise ConflictError("version_changed", "The source changed. Refresh the library and check it again.")
        found = _leaving(tx, site, document_id)
        if used := [f"{one['title']}, version {one['version']}" for one in found if one["status"] == "active"]:
            raise ConflictError("in_use", f"Put on hold first: {'; '.join(used)}. "
                                          "All versions go together, with what was added beside them.")
        for version in tx.execute(
            "SELECT id FROM knowledge_documents WHERE site_id = ? AND title = ? COLLATE NOCASE", (site, source["title"]),
        ).fetchall():
            words = knowledge.passages_of(tx, version["id"])
            gone += words
            tx.execute(
                "INSERT INTO removed_sources (document_id, site_id, text_hash, removed_on) VALUES (?, ?, ?, ?)",
                (version["id"], site, knowledge.fingerprint(words), today()),
            )
        _take(tx, site, found)
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # Now, and not whenever the journal is next written back.
    return knowledge.with_words(db, site, gone)


def repeat(db: sqlite3.Connection, removed: list[tuple[str, str, str, str]]) -> int:
    """Take the same sources out of a copy from before their removal, also if they are in use there. How many it had."""
    had = 0
    with transaction(db, immediate=True) as tx:
        for document, site, words, day in removed:
            tx.execute("INSERT OR REPLACE INTO removed_sources (document_id, site_id, text_hash, removed_on)"
                       " SELECT ?, id, ?, ? FROM sites WHERE id = ?", (document, words, day, site))
            if found := _leaving(tx, site, document):
                _take(tx, site, found)
                had += 1
    return had


def _leaving(tx: sqlite3.Connection, site: str, document_id: str) -> list[sqlite3.Row]:
    """All that goes with a source, once each correction that another source needs belongs to that one.

    Not to a text that no machine overrules, if a machine accepted the correction. It is not sent there today.
    """
    source = {"site": site, "document": document_id}
    while needed := next((note for note in tx.execute(_NEEDED, source).fetchall()
                          if note["status"] != "accepted" or not readings.settled(tx, site, note["other"])), None):
        tx.execute("UPDATE source_proposals SET document_id = ?, chunk_index = ? WHERE id = ?",
                   (needed["other"], needed["chunk_index"], needed["id"]))
        for one in tx.execute(_ALL, {"site": site, "document": needed["added_document_id"]}).fetchall():
            # Its title began with that of the source which goes.
            knowledge.rename(tx, one["id"], " · ".join([needed["title"].split(" · ")[0], one["title"].split(" · ")[-1]]))
    return tx.execute(_ALL, source).fetchall()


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
