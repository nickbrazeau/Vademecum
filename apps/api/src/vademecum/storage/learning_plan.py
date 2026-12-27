"""Resident-owned plans, explicit-gap sessions and durable learning events."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ..db import transaction
from .common import NotFoundError, new_id, utc_now


@dataclass(frozen=True)
class Plan:
    id: str
    title: str
    status: str
    created_at: str
    updated_at: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PlanItem:
    id: str
    plan_id: str
    origin: str
    title: str
    description: str
    status: str
    due_on: str | None
    created_at: str
    updated_at: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class GapSession:
    id: str
    flag_id: str
    mode: str
    status: str
    created_at: str
    expires_at: str
    completed_at: str | None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class BoardScore:
    id: str
    exam_name: str
    score_value: float | None
    score_label: str
    taken_on: str | None
    created_at: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _plan(row: sqlite3.Row) -> Plan:
    return Plan(**{key: row[key] for key in ("id", "title", "status", "created_at", "updated_at")})


def _item(row: sqlite3.Row) -> PlanItem:
    return PlanItem(**{key: row[key] for key in (
        "id", "plan_id", "origin", "title", "description", "status", "due_on", "created_at", "updated_at"
    )})


def _session(row: sqlite3.Row) -> GapSession:
    return GapSession(**{key: row[key] for key in (
        "id", "flag_id", "mode", "status", "created_at", "expires_at", "completed_at"
    )})


def get_or_create_plan(connection: sqlite3.Connection) -> Plan:
    row = connection.execute(
        "SELECT * FROM resident_learning_plans ORDER BY created_at LIMIT 1"
    ).fetchone()
    if row is not None:
        return _plan(row)
    now = utc_now()
    plan_id = new_id("plan")
    with transaction(connection, immediate=True) as tx:
        # Today and Tutor may request the initial plan concurrently.
        existing = tx.execute("SELECT * FROM resident_learning_plans ORDER BY created_at LIMIT 1").fetchone()
        if existing is not None:
            return _plan(existing)
        tx.execute(
            "INSERT INTO resident_learning_plans (id, title, status, created_at, updated_at) "
            "VALUES (?, 'My learning plan', 'active', ?, ?)",
            (plan_id, now, now),
        )
    return _plan(connection.execute("SELECT * FROM resident_learning_plans WHERE id = ?", (plan_id,)).fetchone())


def update_plan(connection: sqlite3.Connection, *, title: str | None, status: str | None) -> Plan:
    current = get_or_create_plan(connection)
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE resident_learning_plans SET title = ?, status = ?, updated_at = ? WHERE id = ?",
            (current.title if title is None else title, current.status if status is None else status, utc_now(), current.id),
        )
    return _plan(connection.execute("SELECT * FROM resident_learning_plans WHERE id = ?", (current.id,)).fetchone())


def list_items(connection: sqlite3.Connection, plan_id: str) -> list[PlanItem]:
    return [_item(row) for row in connection.execute(
        "SELECT * FROM resident_plan_items WHERE plan_id = ? ORDER BY created_at", (plan_id,)
    ).fetchall()]


def create_item(connection: sqlite3.Connection, *, plan_id: str, title: str, description: str, due_on: str | None) -> PlanItem:
    get_plan = connection.execute("SELECT 1 FROM resident_learning_plans WHERE id = ?", (plan_id,)).fetchone()
    if get_plan is None:
        raise NotFoundError("learning plan", plan_id)
    now = utc_now()
    item_id = new_id("pli")
    with transaction(connection) as tx:
        tx.execute(
            "INSERT INTO resident_plan_items "
            "(id, plan_id, origin, title, description, due_on, created_at, updated_at) "
            "VALUES (?, ?, 'resident', ?, ?, ?, ?, ?)",
            (item_id, plan_id, title, description, due_on, now, now),
        )
    return _item(connection.execute("SELECT * FROM resident_plan_items WHERE id = ?", (item_id,)).fetchone())


def update_item(connection: sqlite3.Connection, item_id: str, *, title: str | None, description: str | None, status: str | None, due_on: str | None) -> PlanItem:
    """Change what was given. None leaves a field as it is, and an empty date takes the date away."""
    current = connection.execute("SELECT * FROM resident_plan_items WHERE id = ?", (item_id,)).fetchone()
    if current is None:
        raise NotFoundError("learning plan item", item_id)
    if current["origin"] != "resident":
        raise PermissionError("program-required plan items are not resident-editable")
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE resident_plan_items SET title = ?, description = ?, status = ?, due_on = ?, updated_at = ? WHERE id = ?",
            (current["title"] if title is None else title, current["description"] if description is None else description,
             current["status"] if status is None else status, current["due_on"] if due_on is None else due_on or None, utc_now(), item_id),
        )
    return _item(connection.execute("SELECT * FROM resident_plan_items WHERE id = ?", (item_id,)).fetchone())


def delete_item(connection: sqlite3.Connection, item_id: str) -> None:
    """Only a goal of the resident's own. What the program requires stays."""
    with transaction(connection) as tx:
        cursor = tx.execute("DELETE FROM resident_plan_items WHERE id = ? AND origin = 'resident'", (item_id,))
    if cursor.rowcount == 0:
        raise NotFoundError("learning plan item", item_id)


def start_session(connection: sqlite3.Connection, *, flag_id: str, mode: str, ttl_minutes: int = 30) -> GapSession:
    now = datetime.now(timezone.utc)
    created = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    expires = (now + timedelta(minutes=ttl_minutes)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    session_id = new_id("gap")
    with transaction(connection, immediate=True) as tx:
        flag = tx.execute("SELECT status FROM knowledge_gap_flags WHERE id = ?", (flag_id,)).fetchone()
        if flag is None:
            raise NotFoundError("flag", flag_id)
        if flag["status"] != "open":
            raise ValueError("gap sessions require an open flag")
        tx.execute(
            "INSERT INTO gap_sessions (id, flag_id, mode, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, flag_id, mode, created, expires),
        )
    return _session(connection.execute("SELECT * FROM gap_sessions WHERE id = ?", (session_id,)).fetchone())


def get_session(connection: sqlite3.Connection, session_id: str) -> GapSession:
    row = connection.execute("SELECT * FROM gap_sessions WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise NotFoundError("gap session", session_id)
    if row["status"] == "active" and row["expires_at"] <= utc_now():
        with transaction(connection) as tx:
            tx.execute("UPDATE gap_sessions SET status = 'expired' WHERE id = ? AND status = 'active'", (session_id,))
        row = connection.execute("SELECT * FROM gap_sessions WHERE id = ?", (session_id,)).fetchone()
    return _session(row)


def record_outcome(connection: sqlite3.Connection, *, session_id: str, outcome: str, score: float | None) -> dict[str, Any]:
    session = get_session(connection, session_id)
    if session.status != "active":
        raise ValueError("gap session is no longer active")
    now = utc_now()
    event_type = "podcast" if session.mode == "podcast" else "practice"
    event_id = new_id("evt")
    with transaction(connection) as tx:
        changed = tx.execute(
            "UPDATE gap_sessions SET status = 'completed', completed_at = ?"
            " WHERE id = ? AND status = 'active' AND expires_at > ?"
            " AND EXISTS (SELECT 1 FROM knowledge_gap_flags f WHERE f.id = gap_sessions.flag_id AND f.status = 'open')",
            (now, session_id, now),
        )
        if not changed.rowcount:
            raise ValueError("gap session is no longer active")
        tx.execute(
            "INSERT INTO learning_events (id, flag_id, session_id, event_type, outcome, score, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (event_id, session.flag_id, session_id, event_type, outcome, score, now),
        )
    return {
        "id": event_id,
        "flag_id": session.flag_id,
        "session_id": session_id,
        "event_type": event_type,
        "outcome": outcome,
        "score": score,
        "created_at": now,
    }


def list_events(connection: sqlite3.Connection, flag_id: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT id, flag_id, session_id, event_type, outcome, score, created_at FROM learning_events"
    params: tuple[Any, ...] = ()
    if flag_id is not None:
        sql += " WHERE flag_id = ?"
        params = (flag_id,)
    sql += " ORDER BY created_at DESC"
    return [dict(row) for row in connection.execute(sql, params).fetchall()]


def add_board_score(connection: sqlite3.Connection, *, exam_name: str, score_value: float | None, score_label: str, taken_on: str | None) -> BoardScore:
    score_id = new_id("score")
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "INSERT INTO board_scores (id, exam_name, score_value, score_label, taken_on, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (score_id, exam_name, score_value, score_label, taken_on, now),
        )
    row = connection.execute("SELECT * FROM board_scores WHERE id = ?", (score_id,)).fetchone()
    return BoardScore(**dict(row))


def list_board_scores(connection: sqlite3.Connection) -> list[BoardScore]:
    return [BoardScore(**dict(row)) for row in connection.execute("SELECT * FROM board_scores ORDER BY taken_on DESC, created_at DESC").fetchall()]


def delete_board_score(connection: sqlite3.Connection, score_id: str) -> None:
    with transaction(connection) as tx:
        cursor = tx.execute("DELETE FROM board_scores WHERE id = ?", (score_id,))
    if cursor.rowcount == 0:
        raise NotFoundError("exam score", score_id)
