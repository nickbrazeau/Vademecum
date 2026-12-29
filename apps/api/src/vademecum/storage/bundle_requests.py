"""The handoff from one explicit flag to that resident's assistant.

The ticket is a random reference to one version of the question, never a
credential. Only the resident's own connection can resolve it. A delivery
attempt or an expired build turn does not finish the request.
"""

from __future__ import annotations

import sqlite3

from ..db import transaction
from . import flags
from .common import new_id, utc_now
from .sources import ConflictError


def recover(db: sqlite3.Connection) -> None:
    """Make earlier, unfinished questions resumable. Never auto-send one to a new chat."""
    db.execute(
        "INSERT INTO gap_bundle_requests (flag_id, ticket, origin, requested_at)"
        " SELECT f.id, 'ask_' || lower(hex(randomblob(16))), 'earlier', f.updated_at"
        " FROM knowledge_gap_flags f WHERE f.status = 'open'"
        " AND NOT EXISTS (SELECT 1 FROM gap_bundles b WHERE b.flag_id = f.id AND b.status = 'ready')"
        " ON CONFLICT(flag_id) DO NOTHING"
    )


def request(db: sqlite3.Connection, flag: flags.Flag, *, in_chat: bool) -> None:
    """Called in the same transaction as the save. A retry leaves the ticket and progress alone."""
    db.execute(
        "INSERT INTO gap_bundle_requests (flag_id, ticket, origin, requested_at) VALUES (?, ?, ?, ?)"
        " ON CONFLICT(flag_id) DO NOTHING",
        (flag.id, new_id("ask"), "chat" if in_chat else "browser", utc_now()),
    )


def _shown(flag: flags.Flag, row: sqlite3.Row | None) -> dict:
    data = flag.as_dict()
    if flag.status == "open" and row:
        data["bundle_request"] = {
            "ticket": row["ticket"], "started": row["started_at"] is not None,
            "pickup": row["origin"] == "browser" and not row["offered_at"] and not row["started_at"],
        }
    return data


def with_request(db: sqlite3.Connection, flag: flags.Flag) -> dict:
    return _shown(flag, db.execute("SELECT * FROM gap_bundle_requests WHERE flag_id = ?", (flag.id,)).fetchone())


def listed(db: sqlite3.Connection, found: list[flags.Flag]) -> list[dict]:
    requests = {row["flag_id"]: row for row in db.execute("SELECT * FROM gap_bundle_requests")}
    return [_shown(flag, requests.get(flag.id)) for flag in found]


def offer(db: sqlite3.Connection, ticket: str | None) -> str | None:
    """Only one frame may prompt automatically. Without a ticket, take only new browser saves."""
    with transaction(db, immediate=True):
        row = db.execute(
            "SELECT ticket FROM gap_bundle_requests WHERE offered_at IS NULL AND started_at IS NULL"
            " AND ((? IS NULL AND origin = 'browser') OR ticket = ?) ORDER BY requested_at, ticket LIMIT 1",
            (ticket, ticket),
        ).fetchone()
        if row is None:
            return None
        db.execute("UPDATE gap_bundle_requests SET offered_at = ? WHERE ticket = ?", (utc_now(), row["ticket"]))
        return row["ticket"]


def resolve(db: sqlite3.Connection, ticket: str) -> flags.Flag:
    row = db.execute("SELECT flag_id FROM gap_bundle_requests WHERE ticket = ?", (ticket,)).fetchone()
    if row:
        flag = flags.get_flag(db, row["flag_id"])
        if flag.status == "open":
            return flag
    raise ConflictError("request_closed", "This study request is no longer open here. Check the gap before continuing.")


def started(db: sqlite3.Connection, flag: flags.Flag) -> None:
    db.execute("UPDATE gap_bundle_requests SET started_at = ? WHERE flag_id = ?", (utc_now(), flag.id))


def finished(db: sqlite3.Connection, flag: flags.Flag) -> None:
    db.execute("DELETE FROM gap_bundle_requests WHERE flag_id = ?", (flag.id,))
