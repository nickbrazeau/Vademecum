"""Program access lives in the common database. No resident workspace is opened here."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from ..db import transaction
from .common import utc_now


@dataclass(frozen=True)
class Membership:
    site_id: str
    site_name: str
    role: str
    access_ends_at: str | None
    standing: str  # active, paused or ended

    @property
    def last_day(self) -> str | None:
        """The day given at enrollment. The time kept here is noon on the day after it."""
        return (datetime.fromisoformat(self.access_ends_at) - timedelta(days=1)).date().isoformat() if self.access_ends_at else None


def find(connection: sqlite3.Connection, account: str) -> Membership | None:
    """The account's enrollment, or None before there is one. A pause of the person or the site counts first."""
    row = connection.execute(
        "SELECT m.site_id, s.name, m.role, m.access_ends_at, m.status, s.status AS site_status,"
        " julianday(m.access_ends_at) > julianday('now') AS lasts"
        " FROM site_residents m JOIN sites s ON m.site_id = s.id"
        " WHERE m.resident_id = ? AND m.role IN ('resident', 'director')",
        (account,),
    ).fetchone()
    if row is None:
        return None
    standing = "active"
    if "suspended" in (row["status"], row["site_status"]):
        standing = "paused"
    elif row["status"] == "graduated" or row["lasts"] == 0:
        standing = "ended"
    elif row["lasts"] is None and (row["role"] == "resident" or row["access_ends_at"] is not None):
        standing = "paused"  # Without a readable last day nobody can say whether access still lasts.
    return Membership(row["site_id"], row["name"], row["role"], row["access_ends_at"], standing)


def active(connection: sqlite3.Connection, account: str) -> Membership | None:
    """Resolve on every request, including when a workspace is already warm."""
    member = find(connection, account)
    return member if member is not None and member.standing == "active" else None


def create_site(connection: sqlite3.Connection, site_id: str, name: str) -> None:
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "INSERT INTO sites (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (site_id, name, now, now),
        )


def enroll(
    connection: sqlite3.Connection, *, account: str, site_id: str, role: str, through: date | None
) -> None:
    """A grant is bound to one site and role for the life of the account."""
    if role not in {"director", "resident"} or (role == "resident" and through is None):
        raise ValueError("Choose a role and supply the last day of resident access.")
    now = utc_now()
    end = None
    if through is not None:
        # Midnight in UTC is early evening in America. At noon the last day is over everywhere there.
        end = datetime.combine(through + timedelta(days=1), time(12), tzinfo=timezone.utc).isoformat()
        if end <= now:
            raise ValueError("The access period has already ended.")
    with transaction(connection) as tx:
        changed = tx.execute(
            "INSERT INTO site_residents (resident_id, site_id, role, access_ends_at, created_at, updated_at)"
            " SELECT ?, id, ?, ?, ?, ? FROM sites WHERE id = ? AND status = 'active'"
            " ON CONFLICT(resident_id) DO UPDATE SET access_ends_at = excluded.access_ends_at,"
            " updated_at = excluded.updated_at"
            " WHERE site_residents.site_id = excluded.site_id AND site_residents.role = excluded.role"
            " AND site_residents.status = 'active'",
            (account, role, end, now, now, site_id),
        ).rowcount
        if not changed:
            raise ValueError("Check the active site, account status and original role. Transfers are disabled.")


def set_status(connection: sqlite3.Connection, *, site_id: str, status: str, account: str | None = None) -> None:
    """Pause a site or change one account's access without modifying learning records."""
    if status not in {"active", "suspended", "graduated"} or (account is None and status == "graduated"):
        raise ValueError("Invalid access status.")
    with transaction(connection) as tx:
        if account is None:
            changed = tx.execute("UPDATE sites SET status = ?, updated_at = ? WHERE id = ?", (status, utc_now(), site_id))
        else:
            changed = tx.execute(
                "UPDATE site_residents SET status = ?, updated_at = ? WHERE site_id = ? AND resident_id = ?",
                (status, utc_now(), site_id, account),
            )
        if not changed.rowcount:
            raise ValueError("No matching site or enrollment.")
