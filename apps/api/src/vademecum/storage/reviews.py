"""Private receipts for gaps a resident cleared after reading a checked bundle. They fill ArXive."""

from __future__ import annotations

import sqlite3
from datetime import date

from ..db import transaction
from . import flags
from .common import content_hash, new_id, utc_now
from .sources import ConflictError
from .terminology import same


def reviewed_since(db: sqlite3.Connection, start: date) -> bool:
    """A yes/no eligibility check inside the requesting resident's workspace."""
    return db.execute(
        "SELECT 1 FROM learning_events WHERE event_type = 'review' AND outcome = 'completed'"
        " AND review_key IS NOT NULL AND created_at >= ? LIMIT 1", (start.isoformat(),),
    ).fetchone() is not None


def _receipt(flag: flags.Flag, material: str, revision: int) -> str:
    return content_hash(flag.id, flag.text, flag.topic or "", material, str(revision))


def clear(db: sqlite3.Connection, flag: flags.Flag, bundle: str) -> dict:
    """Clear an open gap and keep one receipt per question and bundle. Retries never inflate counts."""
    key = _receipt(flag, bundle, 1)
    with transaction(db, immediate=True) as tx:
        if flags.get_flag(tx, flag.id) != flag:
            raise ConflictError("flag_changed", "This gap changed. Open it again before clearing it.")
        tx.execute(
            "INSERT INTO learning_events"
            " (id, flag_id, event_type, outcome, created_at, source_chunk_id, source_revision, review_key)"
            " VALUES (?, ?, 'review', 'completed', ?, ?, 1, ?)"
            " ON CONFLICT(review_key) WHERE review_key IS NOT NULL DO NOTHING",
            (new_id("evt"), flag.id, utc_now(), bundle, key),
        )
        row = tx.execute("SELECT id, created_at FROM learning_events WHERE review_key = ?", (key,)).fetchone()
        flags.update_flag(tx, flag.id, status="addressed")
        return {"id": row["id"], "reviewed_at": row["created_at"], "cleared": True}


def archive(db: sqlite3.Connection) -> list[dict]:
    """Group by topic, falling back to the resident's words for an unfiled flag.

    "DKA" and "Diabetic ketoacidosis" are one topic. An open gap under either
    name keeps both out.
    """
    by_id = {flag.id: flag for flag in flags.list_flags(db)}
    labels = {f.id: f.topic or f.text for f in by_id.values()}
    keys = {flag_id: same(label) for flag_id, label in labels.items()}
    open_topics = {keys[f.id] for f in by_id.values() if f.status == "open"}
    entries: dict[str, dict] = {}
    for row in db.execute(
        "SELECT flag_id, created_at, source_chunk_id, source_revision, review_key"
        " FROM learning_events WHERE event_type = 'review' AND review_key IS NOT NULL"
        " ORDER BY created_at DESC, id"
    ):
        flag = by_id.get(row["flag_id"])
        if not flag or flag.status != "addressed" or keys[flag.id] in open_topics:
            continue
        # Editing the question cannot convert an old review into a review of a different topic.
        if row["review_key"] != _receipt(flag, row["source_chunk_id"], row["source_revision"]):
            continue
        entry = entries.setdefault(keys[flag.id], {
            "id": flag.id, "topic": labels[flag.id], "title": labels[flag.id], "specialty_id": None,
            "reviewed_at": row["created_at"], "review_count": 0,
        })
        entry["review_count"] += 1
    return list(entries.values())
