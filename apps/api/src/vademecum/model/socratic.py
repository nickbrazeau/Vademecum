"""The Socratic tutor (ADR 0025): a dialogue about one page, assessed at the end.

Two ways to run it, one record. In a chat host the assistant is the tutor:
``material()`` hands it the page, the rules and the dialogue so far, it
converses with the learner in voice or text, and records each exchange and
the final assessment through the API. On the Mac's own model connection the
server runs each turn itself: the page and the transcript go to the model,
and the next question comes back. Either way the gaps named at the end become
flags on the page's topic, so the map and the flashcards take them up.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ..appserver.errors import BridgeError
from ..db import connect
from ..storage import encyclopedia as pages
from ..storage import flags as flag_store
from ..storage import socratic as store
from .runner import runner_for
from . import prompts, schemas
from .encyclopedia import _page_text, _points_text

logger = logging.getLogger("vademecum.socratic")

NO_PAGE = "There is no encyclopedia page to work from yet. Compile the encyclopedia first."
HOST_MODE = (
    "In this Vademecum the Socratic tutor runs in the conversation: open Vademecum in ChatGPT "
    "or Claude, in voice or text, and ask for a Socratic session. The assistant asks, you answer, "
    "and the session is recorded here."
)
GAP_PREFIX = "From a Socratic session: "


def page_material(connection, entry: pages.Entry) -> str:
    handles = {f"p{index + 1}": point_id for index, point_id in enumerate(entry.point_ids)}
    cited = pages.cited_points(connection, list(entry.point_ids))
    return f"{_page_text(entry, handles)}\n\nTHE POINTS THE PAGE RESTS ON:\n{_points_text(cited, handles)}"


MAX_CONTEXT_RECORDS = 5
MAX_RELATED_PAGES = 3
MAX_CASE_POINTS = 6


def further_context(connection, entry: pages.Entry) -> str:
    """Grounding beyond the page, already on this Mac: the abstracts reviewed for the page,
    related pages in the same specialty, and teaching points from the case series. Nothing new
    is fetched for a session."""
    parts: list[str] = []
    records = [r for r in pages.records_for_entry(connection, entry.id, with_abstracts=True) if not r["retracted"] and not r["is_notice"]]
    for record in records[:MAX_CONTEXT_RECORDS]:
        year = (record["published_on"] or "")[:4]
        parts.append(f"LITERATURE: {record['title']} ({record['journal']}, {year})\n{record.get('abstract') or '(no public abstract)'}")
    if entry.specialty_id:
        related = [e for e in pages.list_entries(connection) if e.id != entry.id and e.status == "current" and e.specialty_id == entry.specialty_id]
        for other in related[:MAX_RELATED_PAGES]:
            parts.append(f"RELATED PAGE: {other.title}\n{other.summary}")
        rows = connection.execute(
            "SELECT title, points FROM case_entries WHERE specialty_id = ? AND status = 'synthesised' ORDER BY published_on DESC LIMIT 12",
            (entry.specialty_id,),
        ).fetchall()
        shown = 0
        for row in rows:
            for point in pages._json_list(row["points"]):
                if isinstance(point, dict) and point.get("point") and shown < MAX_CASE_POINTS:
                    parts.append(f"CASE SERIES ({row['title'][:60]}): {point['point']}")
                    shown += 1
    return "\n\n".join(parts)


def choose_page(connection, entry_id: str | None) -> pages.Entry | None:
    """The page asked for, else the first page in the learner's priorities (gaps first,
    feedback of 13 October), else the page of the day."""
    if entry_id:
        return pages.get_entry(connection, entry_id)
    from ..storage.learner import priorities

    for item in priorities(connection, limit=12):
        if item["entry_id"]:
            return pages.get_entry(connection, item["entry_id"])
    return pages.page_of_the_day(connection)


def start(
    connection, *, entry_id: str | None, mode: str, flag_id: str | None = None, opening_id: str | None = None
) -> dict[str, Any]:
    """A case drawn from a page, as before; or, with ``flag_id``, a knowledge gap the learner
    flagged (feedback of 12 October): its words go to the tutor, and the page on its topic,
    if there is one, grounds it. With ``opening_id``, a topic prepared in advance (feedback
    of 13 October): the session opens on its first line at once, with no model turn."""
    if opening_id:
        opening = store.get_opening(connection, opening_id)
        try:
            entry = pages.get_entry(connection, opening.entry_id) if opening.entry_id else None
        except Exception:  # noqa: BLE001 - a page removed since: the opening still stands
            entry = None
        session = store.create_session(
            connection,
            entry_id=entry.id if entry else None,
            topic=opening.topic,
            title=opening.title,
            mode=mode,
            focus_flag_id=opening.focus_flag_id,
            focus=opening.focus,
            kind=opening.kind,
            opening_id=opening.id,
        )
        probe = "differential" if opening.kind == "case" else "knowledge"
        session = store.append(connection, session.id, role="tutor", text=opening.opening, probe=probe)
        return {"session": session.as_dict(), "note": ""}
    if flag_id:
        flag = flag_store.get_flag(connection, flag_id)
        named = (flag.topic or "").strip() or flag.text.strip()
        entry = None
        if entry_id:
            entry = pages.get_entry(connection, entry_id)
        else:
            found = pages.pages_matching(pages.current_page_index(connection), named, limit=1)
            entry = pages.get_entry(connection, found[0]["id"]) if found else None
        session = store.create_session(
            connection,
            entry_id=entry.id if entry else None,
            topic=(flag.topic or (entry.topic if entry else named))[:120],
            title=("Gap: " + (flag.topic or flag.text))[:120],
            mode=mode,
            focus_flag_id=flag.id,
            focus=flag.text,
        )
        return {"session": session.as_dict(), "note": ""}
    if not entry_id:
        # Nothing named: the top of the learner's priorities, a flagged gap first (feedback of 13 October).
        from ..storage.learner import priorities

        top = priorities(connection, limit=1)
        if top and top[0]["flag_id"]:
            return start(connection, entry_id=top[0]["entry_id"], mode=mode, flag_id=top[0]["flag_id"])
    entry = choose_page(connection, entry_id)
    if entry is None:
        return {"session": None, "note": NO_PAGE}
    session = store.create_session(connection, entry_id=entry.id, topic=entry.topic, title=entry.title, mode=mode)
    return {"session": session.as_dict(), "note": ""}


def material(connection, session: store.Session) -> dict[str, Any]:
    """What a chat host's assistant needs to be the tutor: the page, the rules, the dialogue."""
    entry = pages.get_entry(connection, session.entry_id) if session.entry_id else None
    return {
        "session_id": session.id,
        "rules": prompts.SOCRATIC_DEVELOPER,
        # A flagged gap the session is about, in the learner's own words; empty for a case.
        "focus": session.focus,
        # A case, or a guideline review (feedback of 13 October), and how to run the latter.
        "kind": session.kind,
        "guideline_rules": prompts.SOCRATIC_GUIDELINE if session.kind == "guideline" else "",
        "page": page_material(connection, entry) if entry else "",
        "context": further_context(connection, entry) if entry else "",
        "transcript": [dict(turn) for turn in session.transcript],
        "exchanges": session.exchanges,
        "max_exchanges": store.MAX_EXCHANGES,
        "output_schema": schemas.SOCRATIC_ASSESSMENT_SCHEMA,
        "how": (
            "The page is the grounding; the context, your own knowledge and, where you have it, web search "
            "are for assessing answers and probing beyond the page -- say which is which, and cite what you "
            "searched. Ask one open question at a time, in the owner's voice or text channel; after each "
            "answer call socratic_turn with your question and their answer. When the learner says they are done, "
            "wants to stop or changes the subject, or the exchanges run out, call socratic_finish with the graded "
            "assessment before anything else: an ended session is graded, never left open."
        ),
    }


_TUTOR_TAGS = ("chatgpt", "assistant", "tutor", "claude", "ai", "gpt")
_LEARNER_TAGS = ("you", "me", "user", "learner", "student", "resident", "i")


def parse_transcript(text: str) -> list[dict[str, str]]:
    """A pasted conversation, as turns. Lines that open with a speaker
    ("ChatGPT:", "You said:", "Claude:", "Me:") mark the turns; without any,
    paragraphs alternate, the tutor first."""
    import re

    marker = re.compile(r"^\s*(?:\*\*)?([A-Za-z ]{1,20}?)(?: said)?(?:\*\*)?\s*:\s*(.*)$")
    turns: list[dict[str, str]] = []
    tagged = False
    for line in text.splitlines():
        match = marker.match(line)
        who = match.group(1).strip().lower() if match else ""
        role = "tutor" if who in _TUTOR_TAGS else "learner" if who in _LEARNER_TAGS else ""
        if role:
            tagged = True
            turns.append({"role": role, "text": match.group(2).strip()})
        elif turns and tagged:
            turns[-1]["text"] = f"{turns[-1]['text']} {line.strip()}".strip()
    if tagged:
        return [t for t in turns if t["text"]]
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    return [{"role": "tutor" if index % 2 == 0 else "learner", "text": p} for index, p in enumerate(paragraphs)]


def match_page(connection, topic: str) -> pages.Entry | None:
    """The encyclopedia page a session was about, when its topic names one."""
    wanted = " ".join(topic.lower().split())
    if not wanted:
        return None
    best = None
    for row in connection.execute("SELECT id, topic, title FROM encyclopedia_entries").fetchall():
        names = {" ".join(str(row["topic"]).lower().split()), " ".join(str(row["title"]).lower().split())}
        if wanted in names:
            return pages.get_entry(connection, row["id"])
        if best is None and any(name and (name in wanted or wanted in name) for name in names):
            best = row["id"]
    return pages.get_entry(connection, best) if best else None


async def review(database_path: Path, session_id: str, turn_factory: Any) -> dict[str, Any]:
    """On the Mac's own connection: name and assess a session held elsewhere."""
    connection = connect(database_path)
    try:
        session = store.get_session(connection, session_id)
        transcript = [(turn["role"], turn["text"]) for turn in session.transcript]
    finally:
        connection.close()
    try:
        runner = runner_for(turn_factory, "socratic", session_id)
        reply = await runner.run(
            instructions=prompts.BASE_INSTRUCTIONS,
            developer_instructions=prompts.SOCRATIC_REVIEW_DEVELOPER,
            prompt=prompts.socratic_review_prompt(transcript),
            output_schema=schemas.SOCRATIC_REVIEW_SCHEMA,
        )
    except BridgeError as exc:
        logger.info("socratic_review_failed category=%s", exc.category)
        connection = connect(database_path)
        try:
            return {"session": store.get_session(connection, session_id).as_dict(), "gaps_filed": 0, "note": f"The model connection failed ({exc.category}). The session is kept; assess it again later."}
        finally:
            connection.close()
    payload = reply.payload
    connection = connect(database_path)
    try:
        topic = str(payload.get("topic") or "")
        current = store.get_session(connection, session_id)
        # A session begun from a page or a gap keeps it; only one brought in is named here.
        entry = pages.get_entry(connection, current.entry_id) if current.entry_id else match_page(connection, topic)
        if current.entry_id or current.focus:
            topic = current.topic or topic
        session = store.set_assessment(
            connection, session_id, assessment=payload.get("assessment") or {},
            title=current.title if current.entry_id or current.focus else str(payload.get("title") or ""),
            topic=entry.topic if entry else topic, entry_id=entry.id if entry else None,
        )
        record, count = filed_gaps(connection, session)
        return {"session": record, "gaps_filed": count, "note": ""}
    finally:
        connection.close()


def filed_gaps(connection, session: store.Session) -> tuple[dict[str, Any], int]:
    """File the session's gaps, and the session as it now reads, each gap marked."""
    count = file_gaps(connection, session)
    return store.get_session(connection, session.id).as_dict(), count


def file_gaps(connection, session: store.Session) -> int:
    """Each named gap becomes a flag on the page it names, else the session's topic, once
    (feedback of 13 October). A gap already open is not filed again: it is marked as seen
    again, which brings it to the front of what the tutor and the podcast take up next, and
    the grade says "still open" beside it. Returns how many were new."""
    existing = {" ".join(flag.text.casefold().split()): flag for flag in flag_store.list_flags(connection, status="open")}
    statuses: dict[str, str] = {}
    filed = 0
    for gap in session.assessment.get("knowledge_gaps") or []:
        text = f"{GAP_PREFIX}{gap}"
        known = existing.get(" ".join(text.casefold().split()))
        if known is not None:
            flag_store.update_flag(connection, known.id)
            statuses[gap] = "still_open"
            continue
        page = match_page(connection, gap)
        flag_store.create_flag(connection, text=text, topic=(page.topic if page else session.topic) or None)
        statuses[gap] = "new"
        filed += 1
    if statuses:
        store.set_gap_status(connection, session.id, statuses)
    return filed


async def compute_turn(
    database_path: Path,
    *,
    scope_id: str,
    entry_id: str | None,
    transcript: list[tuple[str, str]],
    exchanges: int,
    turn_factory: Any,
    focus: str = "",
    finish: bool = False,
    kind: str = "case",
) -> dict[str, Any]:
    """One tutor turn on this Mac's own connection: the page and the dialogue go to the
    model, the next question (or the assessment) comes back. Used for a session held
    here and, through the relay, for one held on the phone's copy (feedback of 6 October).
    Returns the model's payload, or {"error": category}."""
    connection = connect(database_path)
    try:
        try:
            entry = pages.get_entry(connection, entry_id) if entry_id else None
        except Exception:  # noqa: BLE001 - a page not here yet: the dialogue alone still works
            entry = None
        page = page_material(connection, entry) if entry else ""
        context = further_context(connection, entry) if entry else ""
    finally:
        connection.close()
    try:
        runner = runner_for(turn_factory, "socratic", scope_id)
        reply = await runner.run(
            instructions=prompts.BASE_INSTRUCTIONS,
            developer_instructions=prompts.SOCRATIC_DEVELOPER,
            prompt=prompts.socratic_prompt(page, transcript, exchanges, context, focus=focus, finish=finish, kind=kind),
            output_schema=schemas.SOCRATIC_SCHEMA,
        )
    except BridgeError as exc:
        logger.info("socratic_turn_failed category=%s", exc.category)
        return {"error": exc.category}
    return dict(reply.payload)


def apply_turn(connection, session_id: str, payload: dict[str, Any], *, finish: bool = False) -> dict[str, Any]:
    """Record a computed turn on the session: the tutor's words, and at the end the
    assessment with its gaps filed as flags. With ``finish`` the learner ended it, and it
    closes with whatever the tutor graded."""
    from .podcasts import spoken

    session = store.get_session(connection, session_id)
    if finish and session.status == "done" and not session.as_dict()["assessed"]:
        # Ended when a new session began, and graded since.
        session = store.set_assessment(connection, session_id, assessment=payload.get("assessment") or {})
        record, count = filed_gaps(connection, session)
        return {"session": record, "note": "", "gaps_filed": count}
    if session.status != "open":
        return {"session": session.as_dict(), "note": "This session has ended.", "gaps_filed": 0}
    done = finish or bool(payload.get("done")) or session.exchanges >= store.MAX_EXCHANGES
    said = f"{spoken(payload.get('acknowledgement') or '')} {spoken(payload.get('question') or '')}".strip()
    if said:
        session = store.append(connection, session_id, role="tutor", text=said, probe=str(payload.get("probe") or ""))
    filed = 0
    if done:
        session = store.finish(connection, session_id, payload.get("assessment") or {})
        filed = file_gaps(connection, session)
        session = store.get_session(connection, session_id)
    return {"session": session.as_dict(), "note": "", "gaps_filed": filed}


async def answer(database_path: Path, session_id: str, learner_text: str, turn_factory: Any) -> dict[str, Any]:
    """On the Mac's own connection: record the answer, run one turn, record the question."""
    connection = connect(database_path)
    try:
        session = store.get_session(connection, session_id)
        if session.status != "open":
            return {"session": session.as_dict(), "note": "This session has ended."}
        if learner_text.strip():
            session = store.append(connection, session_id, role="learner", text=learner_text)
        transcript = [(turn["role"], turn["text"]) for turn in session.transcript]
        entry_id, exchanges, focus, kind = session.entry_id, session.exchanges, session.focus, session.kind
    finally:
        connection.close()
    payload = await compute_turn(
        database_path, scope_id=session_id, entry_id=entry_id, transcript=transcript, exchanges=exchanges, turn_factory=turn_factory,
        focus=focus, kind=kind,
    )
    connection = connect(database_path)
    try:
        if "error" in payload:
            return {"session": store.get_session(connection, session_id).as_dict(), "note": f"The model connection failed ({payload['error']}). Your answer is kept; try again."}
        return apply_turn(connection, session_id, payload)
    finally:
        connection.close()


async def end(database_path: Path, session_id: str, turn_factory: Any) -> dict[str, Any]:
    """The learner ends the session (feedback of 13 October). With an answer given, the
    tutor grades it now, on this Mac's own connection, from the dialogue so far; with
    none, there is nothing to grade and it is dropped."""
    connection = connect(database_path)
    try:
        session = store.get_session(connection, session_id)
        if session.status != "open":
            return {"session": session.as_dict(), "note": "This session has ended.", "gaps_filed": 0}
        if session.exchanges == 0:
            return {"session": store.abandon(connection, session_id).as_dict(), "note": "", "gaps_filed": 0}
        transcript = [(turn["role"], turn["text"]) for turn in session.transcript]
        entry_id, exchanges, focus, kind = session.entry_id, session.exchanges, session.focus, session.kind
    finally:
        connection.close()
    payload = await compute_turn(
        database_path, scope_id=session_id, entry_id=entry_id, transcript=transcript, exchanges=exchanges,
        turn_factory=turn_factory, focus=focus, finish=True, kind=kind,
    )
    connection = connect(database_path)
    try:
        if "error" in payload:
            store.end_unassessed(connection, session_id)
            return {
                "session": store.get_session(connection, session_id).as_dict(),
                "note": f"The model connection failed ({payload['error']}). The session is kept; choose Assess to grade it.",
                "gaps_filed": 0,
            }
        return apply_turn(connection, session_id, payload, finish=True)
    finally:
        connection.close()


# --- topics ready in advance (feedback of 13 October) ----------------------------------

TOPICS_PER_ROUND = 4
READY_ENOUGH = 4  # openings still unchosen; fewer and the Mac writes more after a session


async def prepare_openings(database_path: Path, turn_factory: Any, *, topics: int = TOPICS_PER_ROUND) -> dict[str, Any]:
    """One model turn on this Mac's own connection: for the first topics in the learner's
    priorities not already waiting in the list, a case and a guideline review, each with
    its first line. The server keeps only openings for the handles it gave."""
    from ..storage.learner import priorities

    connection = connect(database_path)
    try:
        store.prune_openings(connection)
        waiting = store.ready_openings(connection)
        taken = {o.entry_id for o in waiting if o.entry_id} | {o.focus_flag_id for o in waiting if o.focus_flag_id}
        chosen = []
        for item in priorities(connection, limit=topics + len(taken) + 4):
            if item["entry_id"] in taken or item["flag_id"] in taken:
                continue
            chosen.append(item)
            if len(chosen) == topics:
                break
        handles = {}
        material = []
        for index, item in enumerate(chosen):
            handle = f"T{index + 1}"
            handles[handle] = item
            try:
                entry = pages.get_entry(connection, item["entry_id"]) if item["entry_id"] else None
            except Exception:  # noqa: BLE001 - a page removed meanwhile
                entry = None
            material.append((handle, item["title"], _page_text(entry, {}) if entry else "", item["focus"]))
    finally:
        connection.close()
    if not chosen:
        return {"openings": [], "written": 0, "note": NO_PAGE}
    try:
        runner = runner_for(turn_factory, "socratic", "openings")
        reply = await runner.run(
            instructions=prompts.BASE_INSTRUCTIONS,
            developer_instructions=prompts.SOCRATIC_OPENINGS_DEVELOPER,
            prompt=prompts.socratic_openings_prompt(material),
            output_schema=schemas.SOCRATIC_OPENINGS_SCHEMA,
        )
    except BridgeError as exc:
        logger.info("socratic_openings_failed category=%s", exc.category)
        return {"openings": [], "written": 0, "note": f"The model connection failed ({exc.category}). Try again."}
    from .podcasts import spoken

    written = 0
    seen: set[tuple[str, str]] = set()
    connection = connect(database_path)
    try:
        for item in reply.payload.get("openings") or []:
            if not isinstance(item, dict):
                continue
            handle, kind = str(item.get("handle") or "").strip(), str(item.get("kind") or "")
            opening = spoken(item.get("opening") or "")
            if handle not in handles or kind not in store.KINDS or not opening or (handle, kind) in seen:
                continue
            seen.add((handle, kind))
            topic = handles[handle]
            store.add_opening(
                connection,
                kind=kind,
                entry_id=topic["entry_id"],
                focus_flag_id=topic["flag_id"],
                focus=topic["focus"],
                topic=topic["topic"],
                title=spoken(item.get("title") or "")[:120] or topic["title"],
                opening=opening,
                reason=topic["reason"],
            )
            written += 1
        listed = [o.as_dict() for o in store.ready_openings(connection)]
    finally:
        connection.close()
    logger.info("socratic_openings_written count=%d", written)
    return {"openings": listed, "written": written, "note": ""}


async def refill_openings(database_path: Path, turn_factory: Any) -> None:
    """After a session ends on the Mac: more topics when few are left unchosen, once the
    owner has prepared topics themselves and until they stop it."""
    from ..storage.preferences import socratic_refill

    connection = connect(database_path)
    try:
        wanted = socratic_refill(connection) and len(store.ready_openings(connection)) < READY_ENOUGH
    finally:
        connection.close()
    if wanted:
        await prepare_openings(database_path, turn_factory)
