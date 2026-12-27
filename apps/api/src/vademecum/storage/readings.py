"""Which sources faculty read, and what they found.

A reading belongs to one exact text by its hash, so a new version starts unread. A
random sample says something about the whole library once every text in it was
read. Samples stay on record, so nobody can draw again until the result looks
good. The reader's name is a colleague's personal data: only directors of the
same site ever see it.
"""

from __future__ import annotations

import math
import sqlite3
from collections import Counter

from ..db import transaction
from . import curriculum, knowledge
from .common import new_id, utc_now
from .sources import ConflictError


def draw(db: sqlite3.Connection, site: str, asked: int) -> None:
    """Pick texts at random among all that can be sent today. Each waits for a reader, also one that was read before."""
    with transaction(db, immediate=True) as tx:
        texts = tx.execute(
            "SELECT id, content_hash FROM knowledge_documents WHERE site_id = ? AND id IN (SELECT document_id FROM context_passages)"
            " ORDER BY random() LIMIT ?", (site, asked),
        ).fetchall()
        if not texts:
            raise ConflictError("nothing_in_use", "No source is in use yet, so there is nothing to draw from.")
        sample = new_id("draw")
        tx.execute("INSERT INTO reading_draws (id, site_id, asked, drawn_at) VALUES (?, ?, ?, ?)", (sample, site, asked, utc_now()))
        tx.executemany(
            "INSERT INTO source_readings (id, site_id, document_id, text_hash, draw_id) VALUES (?, ?, ?, ?, ?)",
            [(new_id("read"), site, text["id"], text["content_hash"], sample) for text in texts],
        )


def record(db: sqlite3.Connection, site: str, document_id: str, *, reader: str, verdict: str, note: str) -> None:
    """What a person found in this text. It answers every sample that waits for the text. A serious fault takes the text out of use."""
    with transaction(db, immediate=True) as tx:
        curriculum.document(tx, site, document_id)  # Only a source of this site can be read.
        text, = tx.execute("SELECT content_hash FROM knowledge_documents WHERE id = ?", (document_id,)).fetchone()
        found = (verdict, reader, note, utc_now(), site, text)
        waited = tx.execute(
            "UPDATE source_readings SET verdict = ?, reader = ?, note = ?, read_at = ?"
            " WHERE site_id = ? AND text_hash = ? AND verdict IS NULL", found,
        ).rowcount
        if not waited:
            tx.execute(
                "INSERT INTO source_readings (verdict, reader, note, read_at, site_id, text_hash, id, document_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*found, new_id("read"), document_id),
            )
        if verdict == "serious_fault":
            # By its text, because the version that was read may have been replaced since by one with the same words.
            for source in tx.execute(
                "SELECT id, revision FROM knowledge_documents WHERE site_id = ? AND content_hash = ? AND status = 'active'", (site, text),
            ).fetchall():
                curriculum.change_status(tx, site, source["id"], status="held", revision=source["revision"])
        leave_to_the_director(tx, site)


def latest(db: sqlite3.Connection, site: str, document_id: str) -> dict | None:
    """What was found last in exactly this text."""
    row = db.execute(
        "SELECT r.verdict, r.reader, r.note, r.read_at FROM knowledge_documents d"
        " JOIN source_readings r ON r.site_id = d.site_id AND r.text_hash = d.content_hash"
        " WHERE d.site_id = ? AND d.id = ? AND r.verdict IS NOT NULL ORDER BY r.read_at DESC, r.rowid DESC LIMIT 1",
        (site, document_id),
    ).fetchone()
    return dict(row) if row else None


def leave_to_the_director(tx: sqlite3.Connection, site: str) -> None:
    """No machine overrules how this program does something, or a text that faculty read and found sound.

    A note about one of those never goes to the second assistant. An accepted correction would hold for every version
    under the title, so what was found in a newer one than the note disputes counts as well.
    """
    for row in tx.execute(
        "SELECT p.id, d.id AS document_id, d.title FROM source_proposals p JOIN knowledge_documents told ON told.id = p.document_id"
        " JOIN knowledge_documents d ON d.site_id = told.site_id AND d.title = told.title COLLATE NOCASE"
        "  AND (d.id = told.id OR d.status <> 'superseded')"
        " WHERE p.site_id = ? AND p.status = 'proposed' AND p.kind = 'correction' AND p.reason = ''", (site,),
    ).fetchall():
        found = latest(tx, site, row["document_id"])
        if knowledge.is_local(row["title"]) or found and found["verdict"] == "sound":
            tx.execute("UPDATE source_proposals SET reason = 'unsure' WHERE id = ?", (row["id"],))


def _at_most(faults: int, texts: int) -> int:
    """How many in 100 texts of the library may have such a fault, if this many did in a random sample.

    The exact binomial bound, one-sided 95 percent, rounded up to a whole number: with that share, at most one
    sample in twenty would show so few faults. Counted in whole numbers, so nothing is lost to rounding.
    """
    def so_few(percent: int) -> int:
        """How often, in 100 ** texts samples."""
        return sum(math.comb(texts, n) * percent**n * (100 - percent) ** (texts - n) for n in range(faults + 1))

    return next((percent for percent in range(1, 100) if 20 * so_few(percent) <= 100**texts), 100)


def summary(db: sqlite3.Connection, site: str) -> list[dict]:
    """Every sample, the latest first. What it says about the library is worked out only when all its texts were read.

    With fewer texts in use than were asked for, all of them were drawn and nothing is left to estimate.
    """
    samples = []
    for sample in db.execute(
        "SELECT id, asked, drawn_at FROM reading_draws WHERE site_id = ? ORDER BY drawn_at DESC, rowid DESC", (site,),
    ).fetchall():
        texts = db.execute(
            "SELECT r.document_id, r.verdict, d.title FROM source_readings r JOIN knowledge_documents d ON d.id = r.document_id"
            " WHERE r.draw_id = ? ORDER BY d.title COLLATE NOCASE, d.id", (sample["id"],),
        ).fetchall()
        found = Counter(text["verdict"] for text in texts)
        samples.append({
            "drawn_at": sample["drawn_at"], "asked": sample["asked"], "texts": len(texts),
            "sound": found["sound"], "small_fault": found["small_fault"], "serious_fault": found["serious_fault"],
            "unread": [{"document_id": text["document_id"], "title": text["title"]} for text in texts if not text["verdict"]],
            "at_most": None if found[None] or len(texts) < sample["asked"] else _at_most(found["serious_fault"], len(texts)),
        })
    return samples
