"""Private receipts for gaps a resident cleared after reading a checked bundle. They fill ArXive."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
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


def refile(db: sqlite3.Connection, before: flags.Flag, after: flags.Flag) -> None:
    """A first topic only files the question, so what was read for it still counts, under that topic."""
    if before.topic or not after.topic or after.text != before.text:
        return
    for row in db.execute(
        "SELECT id, source_chunk_id, source_revision, review_key FROM learning_events"
        " WHERE flag_id = ? AND review_key IS NOT NULL", (after.id,),
    ).fetchall():
        read = row["source_chunk_id"], row["source_revision"]
        if row["review_key"] == _receipt(before, *read):
            db.execute("UPDATE learning_events SET review_key = ? WHERE id = ?", (_receipt(after, *read), row["id"]))


def clear(db: sqlite3.Connection, flag: flags.Flag, bundle: str) -> dict:
    """Clear a gap and keep one receipt per question and bundle. Retries never inflate counts."""
    key = _receipt(flag, bundle, 1)
    with transaction(db, immediate=True) as tx:
        now = flags.get_flag(tx, flag.id)
        if now.status == "open":
            if now != flag:
                raise ConflictError("flag_changed", "This gap changed. Open it again before clearing it.")
            tx.execute(
                "INSERT INTO learning_events"
                " (id, flag_id, event_type, outcome, created_at, source_chunk_id, source_revision, review_key)"
                " VALUES (?, ?, 'review', 'completed', ?, ?, 1, ?)"
                " ON CONFLICT(review_key) WHERE review_key IS NOT NULL DO NOTHING",
                (new_id("evt"), flag.id, utc_now(), bundle, key),
            )
            flags.update_flag(tx, flag.id, status="addressed")
        row = tx.execute("SELECT id, created_at FROM learning_events WHERE review_key = ?", (key,)).fetchone()
        return {"id": row["id"] if row else None, "reviewed_at": row["created_at"] if row else None, "cleared": True}


def archive(db: sqlite3.Connection, in_use: Callable[[list[dict]], bool]) -> list[dict]:
    """Group by topic, falling back to the resident's words for an unfiled flag.

    "DKA" and "Diabetic ketoacidosis" are one topic. `changed` says that a
    source of what was read for it no longer holds. The entry then names that
    question, for the resident to reopen, and comes first. An open gap under
    either name keeps out only a topic whose sources all hold. A bundle that a
    newer one replaced is gone and does not count.
    """
    by_id = {flag.id: flag for flag in flags.list_flags(db)}
    labels = {f.id: f.topic or f.text for f in by_id.values()}
    keys = {flag_id: same(label) for flag_id, label in labels.items()}
    open_topics = {keys[f.id] for f in by_id.values() if f.status == "open"}
    entries: dict[str, dict] = {}
    for row in db.execute(
        "SELECT e.flag_id, e.created_at, e.source_chunk_id, e.source_revision, e.review_key, b.handles"
        " FROM learning_events e LEFT JOIN gap_bundles b ON b.id = e.source_chunk_id"
        " WHERE e.event_type = 'review' AND e.review_key IS NOT NULL"
        " ORDER BY e.created_at DESC, e.id"
    ):
        flag = by_id.get(row["flag_id"])
        if not flag or flag.status != "addressed":
            continue
        # Editing the question cannot convert an old review into a review of a different topic.
        if row["review_key"] != _receipt(flag, row["source_chunk_id"], row["source_revision"]):
            continue
        entry = entries.setdefault(keys[flag.id], {
            "id": flag.id, "topic": labels[flag.id], "title": labels[flag.id], "specialty_id": None,
            "reviewed_at": row["created_at"], "review_count": 0, "changed": False,
        })
        entry["review_count"] += 1
        if row["handles"] and not entry["changed"] and not in_use(json.loads(row["handles"])):
            entry |= {"id": flag.id, "changed": True}
    listed = [entry for topic, entry in entries.items() if entry["changed"] or topic not in open_topics]
    return sorted(listed, key=lambda entry: not entry["changed"])
