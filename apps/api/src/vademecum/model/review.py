"""The weekly review of the encyclopedia (feedback of 14 October; ADR 0039): one checked
model turn per shelf.

At least once a week the pages are looked over again, shelf by shelf, from what a contents
page shows -- title, summary, section headings, how many points, when the literature was
last searched, whether the owner edited it -- never a paragraph. The model names pages that
belong on one page and pages worth writing again, with a short note. The review writes
nothing itself: a merge is the fold of ADR 0035, a rewrite is the ordinary compile with the
note beside the points, and nothing is deleted. A pass is recorded page by page, so it
spreads over several refreshes and resumes after a restart.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..appserver.errors import BridgeError
from ..db import connect, transaction
from ..storage import encyclopedia as store
from ..storage.common import utc_now
from . import prompts, schemas
from .runner import runner_for
from .subjects import _apply_group, _current_pages

logger = logging.getLogger("vademecum.review")

REVIEW_EVERY = timedelta(days=7)
REVIEW_CHUNK = 40  # pages in one review turn
TURNS_PER_REFRESH = 6  # a pass spreads over refreshes; the builder's idle time finishes it
REWRITES_PER_PASS = 40  # so one review never queues the whole encyclopedia for compiling


def _parse(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def due(connection, now: datetime | None = None) -> bool:
    """A pass is under way, or the last one started a week ago or more: weekly from start to
    start, so a pass that takes days to finish does not stretch the week."""
    state = store.review_state(connection)
    if state.get("started_at") and not state.get("completed_at"):
        return True
    started = _parse(str(state.get("started_at") or ""))
    return started is None or started <= (now or datetime.now(timezone.utc)) - REVIEW_EVERY


def _shelf_view(connection) -> list[dict[str, Any]]:
    """Every current page, with what its contents line shows."""
    pages = {page["id"]: page for page in _current_pages(connection)}
    rows = connection.execute(
        "SELECT id, summary, sections, literature_checked_at FROM encyclopedia_entries WHERE status = 'current'"
    ).fetchall()
    for row in rows:
        page = pages.get(row["id"])
        if page is None:
            continue
        try:
            sections = json.loads(row["sections"] or "[]")
        except ValueError:
            sections = []
        page["summary"] = row["summary"] or ""
        page["headings"] = [str(s.get("heading") or "") for s in sections if isinstance(s, dict) and s.get("heading")]
        page["searched"] = str(row["literature_checked_at"] or "")[:10]
    return sorted(pages.values(), key=lambda page: (page["specialty_id"] or "~", page["title"].casefold()))


def check_review(
    payload: dict[str, Any], handles: dict[str, str], by_id: dict[str, dict[str, Any]]
) -> tuple[list[tuple[str, list[str]]], list[tuple[str, str, str]]]:
    """Merges whose pages all map, two or more, none in two groups; rewrites of a mapped page
    the owner did not edit and no merge takes, with a known kind and a note."""
    taken: set[str] = set()
    merges: list[tuple[str, list[str]]] = []
    for group in (payload.get("merges") or [])[: schemas.MAX_REVIEW_MERGES]:
        if not isinstance(group, dict):
            continue
        ids = [handles[str(h)] for h in (group.get("pages") or []) if str(h) in handles]
        ids = [entry_id for entry_id in dict.fromkeys(ids) if entry_id not in taken]
        title = " ".join(str(group.get("title") or "").split())[:120]
        if len(ids) < 2 or not title:
            continue
        taken.update(ids)
        merges.append((title, ids))
    rewrites: list[tuple[str, str, str]] = []
    for item in (payload.get("rewrites") or [])[: schemas.MAX_REVIEW_REWRITES]:
        if not isinstance(item, dict):
            continue
        entry_id = handles.get(str(item.get("page") or ""))
        kind = str(item.get("kind") or "")
        note = " ".join(str(item.get("note") or "").split())[:240]
        if entry_id is None or entry_id in taken or kind not in schemas.REVIEW_KINDS or not note:
            continue
        if by_id[entry_id]["edited"]:
            continue  # the owner's own words are not rewritten under them
        taken.add(entry_id)
        rewrites.append((entry_id, kind, note))
    return merges, rewrites


async def run_pass(
    database_path: Path,
    turn_factory: Any,
    *,
    limit_turns: int = TURNS_PER_REFRESH,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Review the next shelves of pages not yet looked at in this pass."""
    connection = connect(database_path)
    try:
        if not due(connection, now):
            return {"skipped": True}
        state = store.review_state(connection)
        if not state.get("started_at") or state.get("completed_at"):
            # Recorded at once, so Today says a review is under way even if its first turn fails.
            state = {"started_at": utc_now(), "completed_at": None, "reviewed": [], "merged": 0, "rewrites": 0}
            with transaction(connection) as tx:
                store.write_review_state(tx, state)
    finally:
        connection.close()
    reviewed: set[str] = set(state.get("reviewed") or [])
    turns = merged = rewrites = failed = 0
    while turns < limit_turns:
        connection = connect(database_path)
        try:
            waiting = [page for page in _shelf_view(connection) if page["id"] not in reviewed]
            if not waiting:
                state["completed_at"] = utc_now()
                with transaction(connection) as tx:
                    store.write_review_state(tx, {**state, "reviewed": sorted(reviewed)})
                break
        finally:
            connection.close()
        shelf = waiting[0]["specialty_id"]
        chunk = [page for page in waiting if page["specialty_id"] == shelf][:REVIEW_CHUNK]
        handles = {f"g{index + 1}": page["id"] for index, page in enumerate(chunk)}
        by_id = {page["id"]: page for page in chunk}
        turns += 1
        try:
            runner = runner_for(turn_factory, "review", shelf or "none")
            reply = await runner.run(
                instructions=prompts.BASE_INSTRUCTIONS,
                developer_instructions=prompts.REVIEW_DEVELOPER,
                prompt=prompts.review_prompt(
                    [
                        (h, page["title"], page["summary"], page["headings"], len(page["points"]), page["searched"], page["edited"])
                        for h, page in zip(handles, chunk, strict=True)
                    ]
                ),
                output_schema=schemas.REVIEW_SCHEMA,
            )
        except BridgeError as exc:
            logger.info("encyclopedia_review_failed category=%s", exc.category)
            failed += 1
            break  # the shelf is asked again at the next refresh
        groups, asks = check_review(reply.payload, handles, by_id)
        connection = connect(database_path)
        try:
            for title, ids in groups:
                merged += _apply_group(connection, None, [by_id[entry_id] for entry_id in ids], title)
            room = max(REWRITES_PER_PASS - int(state.get("rewrites") or 0) - rewrites, 0)
            with transaction(connection) as tx:
                for entry_id, kind, note in asks[:room]:
                    store.request_rewrite(tx, by_id[entry_id]["topic"], kind, note)
                    rewrites += 1
                reviewed.update(by_id)
                state["merged"] = int(state.get("merged") or 0) + merged
                state["rewrites"] = int(state.get("rewrites") or 0) + rewrites
                store.write_review_state(tx, {**state, "reviewed": sorted(reviewed)})
            merged = rewrites = 0
        finally:
            connection.close()
    connection = connect(database_path)
    try:
        report = {**store.review_summary(connection), "turns": turns, "failed": failed}
    finally:
        connection.close()
    logger.info(
        "encyclopedia_review turns=%d merged=%d rewrites=%d failed=%d complete=%s",
        turns,
        report["merged"],
        report["rewrites"],
        failed,
        bool(report["completed_at"]),
    )
    return report
