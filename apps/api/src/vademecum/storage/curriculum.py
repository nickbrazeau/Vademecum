"""Site program material. Every operation receives a server-resolved site."""

from __future__ import annotations

import sqlite3
from collections import defaultdict

from ..db import transaction
from . import coverage, knowledge, study_notes, terminology
from .common import NotFoundError, new_id, utc_now
from .sources import ConflictError

_DOCUMENTS = """
SELECT d.id, d.title, d.source_kind, d.license, d.attribution, d.status, d.study_area,
       d.version, d.revision, d.updated_at, d.rights_confirmed_at,
       (SELECT count(*) FROM knowledge_chunks c WHERE c.document_id = d.id) AS passage_count,
       (SELECT count(*) FROM context_passages c WHERE c.document_id = d.id) AS eligible_count,
       (SELECT max(v.version) FROM knowledge_documents v
        WHERE v.site_id = d.site_id AND v.title = d.title COLLATE NOCASE) AS latest_version
FROM program_documents d WHERE d.site_id = ?
"""
_SET_STATUS = (
    "UPDATE knowledge_documents SET status = ?, updated_at = ?, revision = revision + 1"
    " WHERE id = ? AND site_id = ?"
)


def documents(db: sqlite3.Connection, site: str) -> list[dict]:
    # A version and the one it replaces change in the same moment.
    order = " ORDER BY d.updated_at DESC, d.title COLLATE NOCASE, d.version DESC"
    return [dict(r) for r in db.execute(_DOCUMENTS + order, (site,))]


def held_passages(db: sqlite3.Connection, site: str, text: str) -> dict:
    """Bounded editorial lookup of held text, under any name for the same subject."""
    if not 1 <= len(coverage.terms(text)) <= coverage.MAX_TERMS:
        raise ConflictError("invalid_search", "Use one to twelve searchable words.")
    question = coverage.read(text)
    # A draft about the subject comes first. Do this before the limit so
    # incidental mentions cannot push a dedicated draft off the list.
    db.create_function("is_subject", 1, lambda title: any(
        line in question.wordings for line in terminology.titles(title)), deterministic=True)
    matches = db.execute(
        "SELECT d.id, d.title, d.version, c.locator, c.chunk_index,"
        " snippet(knowledge_fts, 4, '', '', '…', 28) AS excerpt"
        " FROM knowledge_fts JOIN knowledge_chunks c ON c.id = knowledge_fts.chunk_id"
        " JOIN program_documents d ON d.id = c.document_id"
        " WHERE knowledge_fts MATCH ? AND knowledge_fts.site_id = ? AND d.site_id = ?"
        " AND d.status = 'held' AND knowledge_fts.body = c.body"
        " ORDER BY is_subject(d.title) DESC,"
        " d.title COLLATE NOCASE, d.version DESC, c.chunk_index, c.id LIMIT 16",
        ("body : (" + coverage.every_word(question) + ")", site, site),
    ).fetchall()
    return {"items": [dict(r) for r in matches[:15]], "more": len(matches) > 15}


def document(db: sqlite3.Connection, site: str, document_id: str) -> dict:
    row = db.execute(_DOCUMENTS + " AND d.id = ?", (site, document_id)).fetchone()
    if row is None:
        raise NotFoundError("source", document_id)
    chunks = db.execute(
        "SELECT locator, body FROM knowledge_chunks WHERE document_id = ? ORDER BY chunk_index",
        (document_id,),
    )
    detail = {**dict(row), "chunks": [dict(c) for c in chunks]}
    detail["eligible"] = [r[0] for r in db.execute(
        "SELECT chunk_index FROM context_passages WHERE document_id=? ORDER BY chunk_index", (document_id,),
    )]
    if row["study_area"]:
        detail.update(study_notes.references(db, site, document_id))
    return detail


def other_versions(db: sqlite3.Connection, site: str, source: dict) -> list[dict]:
    """What else under this title is in use or on hold, the latest first, and whether it has the very same words."""
    words = knowledge.fingerprint([chunk["body"] for chunk in source["chunks"]])
    return [{
        "document_id": other["id"], "version": other["version"], "status": other["status"],
        "same_words": knowledge.fingerprint(knowledge.passages_of(db, other["id"])) == words,
    } for other in db.execute(
        "SELECT id, version, status FROM program_documents WHERE site_id = ? AND title = ? COLLATE NOCASE AND id <> ?"
        " AND status <> 'superseded' ORDER BY version DESC", (site, source["title"], source["id"]),
    ).fetchall()]


def change_status(
    db: sqlite3.Connection, site: str, document_id: str, *, status: str, revision: int,
    review_confirmed: bool = False,
) -> dict:
    """A stale tab must never undo a hold or republish a superseded source."""
    with transaction(db, immediate=True) as tx:
        current = document(tx, site, document_id)
        if current["revision"] != revision or current["status"] == "superseded" or current["status"] == status:
            raise ConflictError("version_changed", "The source changed. Refresh the library and check it again.")
        now = utc_now()
        if status == "active":
            if current["study_area"] and not review_confirmed:
                raise ConflictError("review_required", "Check the article, citations and sharing rights before publication.")
            if current["latest_version"] != current["version"] or (
                    not current["study_area"] and not current["rights_confirmed_at"]):
                raise ConflictError("source_held", "Only the latest rights-confirmed version can be published.")
            if current["study_area"]:
                tx.execute("UPDATE knowledge_documents SET rights_confirmed_at = ? WHERE id = ?", (now, document_id))
            tx.execute(
                "UPDATE knowledge_documents SET status = 'superseded', updated_at = ?, revision = revision + 1"
                " WHERE site_id = ? AND title = ? COLLATE NOCASE AND version < ? AND status != 'superseded'",
                (now, site, current["title"], current["version"]),
            )
        tx.execute(_SET_STATUS, (status, now, document_id, site))
        return document(tx, site, document_id)


def hold_titles(db: sqlite3.Connection, site: str, titles: list[str], *, confirmed: bool) -> dict:
    """Hold every active source on a list of titles together, or only count them.

    The library is read once for the whole list, so a long one stays quick.
    """
    listed = {knowledge.as_seen(title): title.strip() for title in titles}
    found: dict[str, set[str]] = defaultdict(set)
    active = []
    with transaction(db, immediate=confirmed) as tx:
        for row in tx.execute(
            "SELECT id, title, status FROM program_documents WHERE site_id = ? AND status <> 'superseded'", (site,),
        ):
            name = knowledge.as_seen(row["title"])
            if name in listed:
                found[name].add(row["status"])
                if row["status"] == "active":
                    active.append(row["id"])
        if confirmed:
            now = utc_now()
            tx.executemany(_SET_STATUS, [("held", now, document_id, site) for document_id in active])
    return {
        "held": len(active), "already_held": sum("active" not in states for states in found.values()),
        "not_found": [title for name, title in listed.items() if name not in found],
    }


def objectives(db: sqlite3.Connection, site: str) -> list[dict]:
    return [dict(r) for r in db.execute(
        "SELECT id, title, terms, created_at, updated_at FROM program_objectives"
        " WHERE site_id = ? AND status = 'active' ORDER BY title COLLATE NOCASE, id", (site,),
    )]


def add_objective(db: sqlite3.Connection, site: str, *, title: str, terms: str) -> dict:
    now = utc_now()
    objective = {"id": new_id("obj"), "title": title, "terms": terms, "created_at": now, "updated_at": now}
    try:
        with transaction(db) as tx:
            tx.execute(
                "INSERT INTO program_objectives (id, site_id, title, terms, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, 'active', ?, ?)", (objective["id"], site, title, terms, now, now),
            )
    except sqlite3.IntegrityError:
        raise ConflictError("duplicate_objective", "That objective already exists.") from None
    return objective


def retire_objective(db: sqlite3.Connection, site: str, objective_id: str) -> None:
    with transaction(db) as tx:
        changed = tx.execute(
            "UPDATE program_objectives SET status = 'retired', updated_at = ?"
            " WHERE site_id = ? AND id = ? AND status = 'active'", (utc_now(), site, objective_id),
        )
        if not changed.rowcount:
            raise NotFoundError("objective", objective_id)
