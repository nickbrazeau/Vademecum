"""Socratic sessions (ADR 0025): a dialogue about one page, and what it found.

A session holds the page it is about, the transcript as it grows (the tutor's
question, the learner's answer, in turn), and at the end an assessment: how
the learner reasoned through the differential, the treatment options and the
underlying knowledge, with the gaps named. The gaps become flags on the page's
topic, so the Improvement Map and the flashcards take them up. The learner's
answers are stored for the session's own record and are never logged.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import asdict, dataclass
from typing import Any

from ..db import transaction
from .common import NotFoundError, new_id, utc_now

MAX_EXCHANGES = 12
MAX_ANSWER_CHARS = 8000
MAX_QUESTION_CHARS = 1200
PROBES = ("differential", "treatment", "knowledge", "wrap_up")
KINDS = ("case", "guideline")


@dataclass(frozen=True)
class Session:
    id: str
    entry_id: str | None
    topic: str
    title: str
    mode: str
    status: str
    transcript: tuple[dict[str, str], ...]
    assessment: dict[str, Any]
    exchanges: int
    created_at: str
    updated_at: str
    finished_at: str | None
    # A gap the learner flagged, when the session is about one rather than a case (feedback of 12 October).
    focus_flag_id: str | None = None
    focus: str = ""
    # A case, or a guideline review; and the opening it began from, if any (feedback of 13 October).
    kind: str = "case"
    opening_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["transcript"] = [dict(turn) for turn in self.transcript]
        data["assessment"] = dict(self.assessment)
        # Brought in from ChatGPT, Claude or a paste (ADR 0026), and whether it has been assessed.
        data["origin"] = str(self.assessment.get("origin") or "")
        data["assessed"] = self.status == "done" and bool(self.assessment.get("summary") or self.assessment.get("differential"))
        return data


def _loads(value: str | None, fallback: Any) -> Any:
    try:
        data = json.loads(value or "")
    except ValueError:
        return fallback
    return data if isinstance(data, type(fallback)) else fallback


def _session(row: sqlite3.Row) -> Session:
    transcript = tuple(
        {"role": str(turn.get("role") or ""), "text": str(turn.get("text") or ""), "probe": str(turn.get("probe") or "")}
        for turn in _loads(row["transcript"], [])
        if isinstance(turn, dict)
    )
    return Session(
        id=row["id"],
        entry_id=row["entry_id"],
        topic=row["topic"],
        title=row["title"],
        mode=row["mode"],
        status=row["status"],
        transcript=transcript,
        assessment=_loads(row["assessment"], {}),
        exchanges=int(row["exchanges"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        finished_at=row["finished_at"],
        focus_flag_id=row["focus_flag_id"] if "focus_flag_id" in row.keys() else None,
        focus=(row["focus"] or "") if "focus" in row.keys() else "",
        kind=(row["kind"] or "case") if "kind" in row.keys() else "case",
        opening_id=row["opening_id"] if "opening_id" in row.keys() else None,
    )


def create_session(
    connection: sqlite3.Connection,
    *,
    entry_id: str | None,
    topic: str,
    title: str,
    mode: str,
    focus_flag_id: str | None = None,
    focus: str = "",
    kind: str = "case",
    opening_id: str | None = None,
) -> Session:
    session_id = new_id("soc")
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "INSERT INTO socratic_sessions (id, entry_id, topic, title, mode, status, transcript, assessment, exchanges,"
            " created_at, updated_at, finished_at, focus_flag_id, focus, kind, opening_id)"
            " VALUES (?, ?, ?, ?, ?, 'open', '[]', '{}', 0, ?, ?, NULL, ?, ?, ?, ?)",
            (session_id, entry_id, topic[:120], title[:120], mode, now, now, focus_flag_id, focus[:1000], kind if kind in KINDS else "case", opening_id),
        )
    return get_session(connection, session_id)


def get_session(connection: sqlite3.Connection, session_id: str) -> Session:
    row = connection.execute("SELECT * FROM socratic_sessions WHERE id = ?", (session_id,)).fetchone()
    if row is None:
        raise NotFoundError("Socratic session", session_id)
    return _session(row)


def list_sessions(connection: sqlite3.Connection, *, limit: int = 20) -> list[Session]:
    rows = connection.execute("SELECT * FROM socratic_sessions ORDER BY updated_at DESC, id LIMIT ?", (max(1, int(limit)),)).fetchall()
    return [_session(row) for row in rows]


def open_session(connection: sqlite3.Connection) -> Session | None:
    row = connection.execute("SELECT * FROM socratic_sessions WHERE status = 'open' ORDER BY updated_at DESC LIMIT 1").fetchone()
    return None if row is None else _session(row)


def append(connection: sqlite3.Connection, session_id: str, *, role: str, text: str, probe: str = "") -> Session:
    """One line of the dialogue: the tutor's question or the learner's answer."""
    session = get_session(connection, session_id)
    if session.status != "open":
        raise ValueError("closed")
    limit = MAX_QUESTION_CHARS if role == "tutor" else MAX_ANSWER_CHARS
    turn = {"role": "tutor" if role == "tutor" else "learner", "text": " ".join(str(text).split())[:limit], "probe": probe if probe in PROBES else ""}
    transcript = [*(dict(t) for t in session.transcript), turn]
    exchanges = sum(1 for t in transcript if t["role"] == "learner")
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE socratic_sessions SET transcript = ?, exchanges = ?, updated_at = ? WHERE id = ?",
            (json.dumps(transcript), exchanges, utc_now(), session_id),
        )
    return get_session(connection, session_id)


# The rubric (feedback of 12 October): each area scored against the same anchors, on the
# learner's own words, with what full credit needed. The total is added up here, never taken
# from the model.
DOMAINS = ("differential", "knowledge", "treatment")
SCORE_MAX = 4
ANCHORS = {
    0: "incorrect, or the answer given does not address it",
    1: "major errors or omissions",
    2: "partly right: the core, with important gaps",
    3: "mostly complete and accurate, minor gaps",
    4: "complete and accurate",
}


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def check_rubric(items: Any, transcript: tuple[dict[str, str], ...] | list[dict[str, str]]) -> dict[str, Any]:
    """Each area once. A score stands only on the learner's own words: the evidence must be
    found in what they said, else the area is not graded. An area with no evidence -- never
    asked, or not answered -- is not graded either, and is not counted against them."""
    said = " ".join(_plain(turn.get("text", "")) for turn in transcript if turn.get("role") == "learner")
    rows: dict[str, dict[str, Any]] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or item.get("domain") not in DOMAINS or item["domain"] in rows:
            continue
        evidence = " ".join(str(item.get("evidence") or "").split())[:300]
        # A quote may be shortened with an ellipsis: each part must be the learner's own words.
        parts = [_plain(part) for part in re.split(r"\.\.\.|…", evidence)]
        parts = [part for part in parts if part]
        found = bool(parts) and all(part in said for part in parts)
        try:
            score = int(item.get("score"))
        except (TypeError, ValueError):
            score = -1
        graded = found and 0 <= score <= SCORE_MAX
        rows[item["domain"]] = {
            "domain": item["domain"],
            "score": score if graded else None,
            "evidence": evidence if found else "",
            "full_credit": " ".join(str(item.get("full_credit") or "").split())[:300],
            "reason": " ".join(str(item.get("reason") or "").split())[:300]
            if graded
            else ("Not graded: " + ("the words quoted are not the learner's." if evidence and not found else "not asked, or not answered.")),
        }
    ordered = [rows.get(domain) or {"domain": domain, "score": None, "evidence": "", "full_credit": "", "reason": "Not graded: not asked, or not answered."} for domain in DOMAINS]
    graded = [row for row in ordered if row["score"] is not None]
    return {
        "rubric": ordered,
        "points": sum(row["score"] for row in graded),
        "out_of": SCORE_MAX * len(graded),
        "scale": ANCHORS,
    }


def check_assessment(payload: dict[str, Any], transcript: tuple[dict[str, str], ...] | list[dict[str, str]] = ()) -> dict[str, Any]:
    """The assessment the server keeps: bounded prose, named gaps, and the rubric checked
    against the transcript (feedback of 12 October)."""
    def text(key: str, limit: int) -> str:
        return " ".join(str(payload.get(key) or "").split())[:limit]

    gaps = [" ".join(str(gap).split())[:120] for gap in (payload.get("knowledge_gaps") or []) if isinstance(gap, str) and str(gap).strip()][:5]
    return {
        "differential": text("differential", 400),
        "treatment": text("treatment", 400),
        "knowledge_strengths": text("knowledge_strengths", 400),
        "knowledge_gaps": gaps,
        "summary": text("summary", 600),
        **check_rubric(payload.get("rubric"), transcript),
    }


def finish(connection: sqlite3.Connection, session_id: str, assessment: dict[str, Any]) -> Session:
    session = get_session(connection, session_id)
    if session.status != "open":
        raise ValueError("closed")
    checked = check_assessment(assessment, session.transcript)
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE socratic_sessions SET status = 'done', assessment = ?, updated_at = ?, finished_at = ? WHERE id = ?",
            (json.dumps(checked), now, now, session_id),
        )
    return get_session(connection, session_id)


MAX_IMPORTED_TURNS = 2 * MAX_EXCHANGES + 40


def import_session(
    connection: sqlite3.Connection,
    *,
    title: str,
    topic: str,
    entry_id: str | None,
    origin: str,
    transcript: list[dict[str, str]],
    assessment: dict[str, Any] | None,
) -> Session:
    """A session held elsewhere -- ChatGPT or Claude in voice, say -- brought in
    whole: its dialogue, and its assessment when there is one (ADR 0026)."""
    turns = []
    for turn in transcript[:MAX_IMPORTED_TURNS]:
        role = "tutor" if turn.get("role") == "tutor" else "learner"
        text = " ".join(str(turn.get("text") or "").split())[: MAX_QUESTION_CHARS if role == "tutor" else MAX_ANSWER_CHARS]
        if text:
            turns.append({"role": role, "text": text, "probe": ""})
    if not any(t["role"] == "learner" for t in turns):
        raise ValueError("empty")
    # The table allows only its first statuses and modes: an imported session is
    # 'done' in mode 'host' (an assistant elsewhere was the tutor), its origin is
    # kept with the assessment, and an empty assessment means not yet assessed.
    checked = {**(check_assessment(assessment, turns) if assessment else {}), "origin": origin}
    session_id = new_id("soc")
    now = utc_now()
    status = "done"
    with transaction(connection) as tx:
        tx.execute(
            "INSERT INTO socratic_sessions (id, entry_id, topic, title, mode, status, transcript, assessment, exchanges, created_at, updated_at, finished_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                session_id, entry_id, topic[:120], title[:120], "host", status, json.dumps(turns), json.dumps(checked),
                sum(1 for t in turns if t["role"] == "learner"), now, now, now,
            ),
        )
    return get_session(connection, session_id)


def set_assessment(connection: sqlite3.Connection, session_id: str, *, assessment: dict[str, Any], title: str = "", topic: str = "", entry_id: str | None = None) -> Session:
    """An imported session, assessed afterwards."""
    session = get_session(connection, session_id)
    checked = {**check_assessment(assessment, session.transcript), "origin": session.assessment.get("origin", "")}
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE socratic_sessions SET status = 'done', assessment = ?, title = ?, topic = ?, entry_id = ?, updated_at = ? WHERE id = ?",
            (json.dumps(checked), (title or session.title)[:120], (topic or session.topic)[:120], entry_id or session.entry_id, utc_now(), session_id),
        )
    return get_session(connection, session_id)


def end_unassessed(connection: sqlite3.Connection, session_id: str) -> Session:
    """Ended with answers given but not yet graded (feedback of 13 October): kept as done,
    so the Mac's Assess grades it, rather than dropped as abandoned."""
    session = get_session(connection, session_id)
    if session.status != "open":
        return session
    now = utc_now()
    kept = {"origin": session.assessment.get("origin", "")} if session.assessment.get("origin") else {}
    with transaction(connection) as tx:
        tx.execute(
            "UPDATE socratic_sessions SET status = 'done', assessment = ?, updated_at = ?, finished_at = ? WHERE id = ? AND status = 'open'",
            (json.dumps(kept), now, now, session_id),
        )
    return get_session(connection, session_id)


def set_gap_status(connection: sqlite3.Connection, session_id: str, statuses: dict[str, str]) -> Session:
    """Beside each gap the grade named: "new", or "still_open" when it was already flagged."""
    session = get_session(connection, session_id)
    assessment = {**session.assessment, "gap_status": {gap: status for gap, status in statuses.items() if status in ("new", "still_open")}}
    with transaction(connection) as tx:
        tx.execute("UPDATE socratic_sessions SET assessment = ? WHERE id = ?", (json.dumps(assessment), session_id))
    return get_session(connection, session_id)


def abandon(connection: sqlite3.Connection, session_id: str) -> Session:
    now = utc_now()
    with transaction(connection) as tx:
        tx.execute("UPDATE socratic_sessions SET status = 'abandoned', updated_at = ?, finished_at = ? WHERE id = ? AND status = 'open'", (now, now, session_id))
    return get_session(connection, session_id)


# --- topics ready in advance (feedback of 13 October) ----------------------------------

MAX_OPENING_CHARS = 1500
KEEP_OPENINGS_DAYS = 30


@dataclass(frozen=True)
class Opening:
    id: str
    kind: str
    entry_id: str | None
    focus_flag_id: str | None
    focus: str
    topic: str
    title: str
    opening: str
    reason: str
    created_at: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _opening(row: sqlite3.Row) -> Opening:
    return Opening(**{name: row[name] for name in Opening.__dataclass_fields__})


def add_opening(
    connection: sqlite3.Connection, *, kind: str, entry_id: str | None, focus_flag_id: str | None, focus: str, topic: str, title: str, opening: str, reason: str
) -> Opening:
    opening_id = new_id("sop")
    with transaction(connection) as tx:
        tx.execute(
            "INSERT INTO socratic_openings (id, kind, entry_id, focus_flag_id, focus, topic, title, opening, reason, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                opening_id, kind if kind in KINDS else "case", entry_id, focus_flag_id, focus[:1000], topic[:120], title[:120],
                " ".join(opening.split())[:MAX_OPENING_CHARS], reason[:200], utc_now(),
            ),
        )
    return get_opening(connection, opening_id)


def get_opening(connection: sqlite3.Connection, opening_id: str) -> Opening:
    row = connection.execute("SELECT * FROM socratic_openings WHERE id = ?", (opening_id,)).fetchone()
    if row is None:
        raise NotFoundError("Socratic topic", opening_id)
    return _opening(row)


def ready_openings(connection: sqlite3.Connection) -> list[Opening]:
    """The topics not yet begun, in the order they were ranked when written."""
    rows = connection.execute(
        "SELECT o.* FROM socratic_openings o WHERE NOT EXISTS (SELECT 1 FROM socratic_sessions s WHERE s.opening_id = o.id)"
        " ORDER BY o.created_at, o.rowid"
    ).fetchall()
    return [_opening(row) for row in rows]


def prune_openings(connection: sqlite3.Connection) -> int:
    """On the Mac: drop topics already begun, and those left unchosen for a month."""
    from datetime import datetime, timedelta, timezone

    since = (datetime.now(timezone.utc) - timedelta(days=KEEP_OPENINGS_DAYS)).isoformat()
    with transaction(connection) as tx:
        gone = tx.execute(
            "DELETE FROM socratic_openings WHERE created_at < ?"
            " OR EXISTS (SELECT 1 FROM socratic_sessions s WHERE s.opening_id = socratic_openings.id)",
            (since,),
        ).rowcount
    return gone
