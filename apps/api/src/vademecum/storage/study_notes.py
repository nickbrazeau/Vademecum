"""Director-only, text-only references for imported study notes."""

from __future__ import annotations

import sqlite3

from ..db import transaction
from ..ingest.collection import Unavailable
from ..ingest.study_notes import Note
from . import library_imports


def stage(
    db: sqlite3.Connection, site: str, note: Note, *, digest: str, size: int, license: str,
    attribution: str, rights_confirmed: bool,
) -> bool:
    """Never implicitly publish a note or mark its historical citations as verified."""
    if len(library_imports.split(note.chunks)) != 1:
        raise Unavailable("long_note")
    with transaction(db, immediate=True) as tx:
        count = library_imports.stage(
            tx, site=site, digest=digest, size=size, title=f"{note.title} · {note.area}", kind="note",
            license=license, attribution=attribution, rights_confirmed=rights_confirmed, chunks=note.chunks,
        )
        if not count:
            return False
        doc = tx.execute(
            "SELECT document_id FROM library_imports WHERE site_id = ? AND file_hash = ? AND part = 1",
            (site, digest),
        ).fetchone()[0]
        tx.execute(
            "UPDATE knowledge_documents SET study_area = ?, rights_confirmed_at = NULL WHERE id = ?",
            (note.area, doc),
        )
        tx.executemany(
            "INSERT INTO study_credits(document_id, chunk_index, paragraph, credit) VALUES (?,?,?,?)",
            [(doc, *credit) for credit in note.credits],
        )
    return True


def references(db: sqlite3.Connection, site: str, doc: str) -> dict:
    credits = [dict(r) for r in db.execute(
        "SELECT c.chunk_index, c.paragraph, c.credit FROM study_credits c"
        " JOIN knowledge_documents d ON d.id = c.document_id WHERE d.id = ? AND d.site_id = ?"
        " ORDER BY c.chunk_index, c.paragraph", (doc, site),
    )]
    whole = db.execute(
        "SELECT 1 FROM note_reference_lists n JOIN knowledge_documents d ON d.id=n.document_id"
        " WHERE n.document_id=? AND d.site_id=? AND d.version=1 AND d.source_kind='note'"
        " AND d.study_area IS NOT NULL", (doc, site),
    ).fetchone()
    return {"credits": credits, "note_reference_list": bool(whole)}
