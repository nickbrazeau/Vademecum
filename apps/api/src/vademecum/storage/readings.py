"""Which sources faculty read, and what they found.

A reading belongs to one exact text by its hash, so a new version starts unread.
The latest reading of a text counts, in every sample as well, so a wrong one is
corrected by another. A random sample says something about the whole library once
every text in it was read. Samples stay on record, so nobody can draw again until
the result looks good. The reader's name is a colleague's personal data: only
directors of the same site ever see it, and they can take it off again.
"""

from __future__ import annotations

import math
import sqlite3
from collections import Counter

from ..db import transaction
from . import curriculum, knowledge
from .common import NotFoundError, new_id, utc_now
from .sources import ConflictError

# How this program does something, and what faculty read and found sound.
_SETTLED = f"""
SELECT d.id, d.status FROM knowledge_documents d WHERE d.site_id = ? AND (d.title LIKE '%{knowledge.LOCAL_PRACTICE}' OR EXISTS (
    SELECT 1 FROM latest_readings r WHERE r.site_id = d.site_id AND r.text_hash = d.content_hash AND r.verdict = 'sound'))
"""
# The sources each waiting note is about: every version under the title of the text it disputes. If that text was itself
# added beside another, the note is about that one as well, however far back. A new version keeps its title, so the title
# leads there. CROSS JOIN keeps this order. The other way round SQLite reads the whole library for each note.
_ABOUT = """
WITH RECURSIVE told (note, id, title) AS (
    SELECT p.id, d.id, d.title FROM source_proposals p JOIN knowledge_documents d ON d.id = p.document_id
    WHERE p.site_id = :site AND p.status = 'proposed' AND p.kind = 'correction' AND p.reason = ''
    UNION
    SELECT told.note, d.id, d.title FROM told
    CROSS JOIN knowledge_documents added ON added.site_id = :site AND added.title = told.title COLLATE NOCASE
    JOIN source_proposals p ON p.added_document_id = added.id JOIN knowledge_documents d ON d.id = p.document_id)
SELECT told.note, d.id FROM told CROSS JOIN knowledge_documents d
    ON d.site_id = :site AND d.title = told.title COLLATE NOCASE AND (d.id = told.id OR d.status <> 'superseded')
"""


def draw(db: sqlite3.Connection, site: str, asked: int) -> None:
    """Pick texts at random among all that can be sent today. Each waits for a reader, also one that was read before."""
    with transaction(db, immediate=True) as tx:
        texts = tx.execute(
            "SELECT id, content_hash, count(*) OVER () AS in_use FROM knowledge_documents"
            " WHERE site_id = ? AND id IN (SELECT document_id FROM context_passages) ORDER BY random() LIMIT ?", (site, asked),
        ).fetchall()
        if not texts:
            raise ConflictError("nothing_in_use", "No source is in use yet, so there is nothing to draw from.")
        sample = new_id("draw")
        tx.execute(
            "INSERT INTO reading_draws (id, site_id, asked, in_use, drawn_at) VALUES (?, ?, ?, ?, ?)",
            (sample, site, asked, texts[0]["in_use"], utc_now()),
        )
        tx.executemany(
            "INSERT INTO source_readings (id, site_id, document_id, text_hash, draw_id) VALUES (?, ?, ?, ?, ?)",
            [(new_id("read"), site, text["id"], text["content_hash"], sample) for text in texts],
        )


def record(db: sqlite3.Connection, site: str, document_id: str, *, reader: str, verdict: str, note: str) -> None:
    """What a person found in this text. It answers every sample that waits for the text. A serious fault takes the text out of use."""
    with transaction(db, immediate=True) as tx:
        source = curriculum.document(tx, site, document_id)  # Only a source of this site can be read.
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
            # The version that was read may have been replaced since by one with the same words, perhaps with another credit.
            words = knowledge.fingerprint(knowledge.passages_of(tx, document_id))
            for used in tx.execute(
                "SELECT id, revision FROM knowledge_documents WHERE site_id = ? AND title = ? COLLATE NOCASE AND status = 'active'",
                (site, source["title"]),
            ).fetchall():
                if knowledge.fingerprint(knowledge.passages_of(tx, used["id"])) == words:
                    curriculum.change_status(tx, site, used["id"], status="held", revision=used["revision"])
        leave_to_the_director(tx, site)


def latest(db: sqlite3.Connection, site: str, document_id: str) -> dict | None:
    """What was found last in exactly this text."""
    row = db.execute(
        "SELECT r.verdict, r.reader, r.note, r.read_at FROM knowledge_documents d"
        " JOIN latest_readings r ON r.site_id = d.site_id AND r.text_hash = d.content_hash WHERE d.site_id = ? AND d.id = ?",
        (site, document_id),
    ).fetchone()
    return dict(row) if row else None


def readers(db: sqlite3.Connection, site: str) -> list[str]:
    """Every name the site keeps, also from a reading that was corrected since and stands on no page."""
    return [name for name, in db.execute(
        "SELECT DISTINCT reader COLLATE NOCASE AS name FROM source_readings WHERE site_id = ? AND reader <> '' ORDER BY name", (site,))]


def forget_reader(db: sqlite3.Connection, site: str, name: str) -> None:
    """For a name that was typed wrong, or that someone does not want kept. What was found, the note and the day stay and count."""
    gone = db.execute("UPDATE source_readings SET reader = '' WHERE site_id = ? AND reader = ? COLLATE NOCASE", (site, name)).rowcount
    if not gone:
        raise NotFoundError("reader", "")  # Without the name, because an error can end up in a log.
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # Now, and not whenever the journal is next written back.


def read_by_faculty(db: sqlite3.Connection, site: str, titles: set[str]) -> int:
    """How many of these texts faculty read as they stand now. It does not count one in which they last found a serious fault."""
    return db.execute(
        "SELECT count(*) FROM knowledge_documents d JOIN latest_readings r ON r.site_id = d.site_id AND r.text_hash = d.content_hash"
        f" WHERE d.site_id = ? AND d.title IN ({', '.join('?' * len(titles))}) AND d.status = 'active' AND r.verdict <> 'serious_fault'",
        (site, *titles),
    ).fetchone()[0]


def settled(db: sqlite3.Connection, site: str, document_id: str) -> bool:
    """No machine overrules how this program does something, or a text that faculty read and found sound."""
    return db.execute(_SETTLED + " AND d.id = ?", (site, document_id)).fetchone() is not None


def leave_to_the_director(tx: sqlite3.Connection, site: str) -> None:
    """A note never goes to the second assistant if its correction could change a text that no machine overrules.

    A correction holds for every version under a title, and for the same words wherever else they stand.
    """
    about = tx.execute(_ABOUT, {"site": site}).fetchall()
    if not about:
        return

    def words(document: str) -> set[str]:
        return {body for body, in tx.execute("SELECT body FROM knowledge_chunks WHERE document_id = ?", (document,))}

    texts = dict(tx.execute(_SETTLED, (site,)).fetchall())
    kept = {body for document, status in texts.items() if status != "superseded" for body in words(document)}
    for note in {note for note, document in about if document in texts or words(document) & kept}:
        tx.execute("UPDATE source_proposals SET reason = 'unsure' WHERE id = ?", (note,))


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

    If it took every text in use, nothing is left to estimate. A text that was removed for good took its reading along,
    so nothing can be worked out any more. Otherwise removing the faults would make the library look sound.
    """
    samples = []
    for sample in db.execute(
        "SELECT id, asked, in_use, drawn_at FROM reading_draws WHERE site_id = ? ORDER BY drawn_at DESC, rowid DESC", (site,),
    ).fetchall():
        texts = db.execute(
            "SELECT r.document_id, last.verdict, d.title FROM source_readings r JOIN knowledge_documents d ON d.id = r.document_id"
            " LEFT JOIN latest_readings last ON r.verdict IS NOT NULL AND last.site_id = r.site_id AND last.text_hash = r.text_hash"
            " WHERE r.draw_id = ? ORDER BY d.title COLLATE NOCASE, d.id", (sample["id"],),
        ).fetchall()
        found, drawn = Counter(text["verdict"] for text in texts), min(sample["asked"], sample["in_use"])
        samples.append({
            "drawn_at": sample["drawn_at"], "asked": sample["asked"], "texts": drawn, "removed": drawn - len(texts),
            "sound": found["sound"], "small_fault": found["small_fault"], "serious_fault": found["serious_fault"],
            "unread": [{"document_id": text["document_id"], "title": text["title"]} for text in texts if not text["verdict"]],
            "at_most": None if found[None] or len(texts) < drawn or drawn == sample["in_use"] else _at_most(found["serious_fault"], drawn),
        })
    return samples
