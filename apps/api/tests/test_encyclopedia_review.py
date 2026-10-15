"""The weekly review of the encyclopedia (feedback of 14 October; ADR 0039): pages are looked
over from their contents view, merged where they belong on one page, and sent to be written
again with a note; the compile does the writing, and a pass resumes where it stopped."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from vademecum.appserver.errors import BridgeError
from vademecum.appserver.turns import TurnResult
from vademecum.db import transaction
from vademecum.model import encyclopedia as compiler
from vademecum.model import review
from vademecum.model import schemas
from vademecum.storage import encyclopedia as pages
from vademecum.storage import page_files

from test_subjects import _antifungals, _page, _pile, _point


class ReviewTurns:
    """Answers review turns from a list (an exception is raised), and page turns with one page."""

    def __init__(self, reviews: list, page: dict | None = None) -> None:
        self.reviews = list(reviews)
        self.page = page
        self.prompts: list[tuple[object, str]] = []

    def __call__(self):
        outer = self

        class Runner:
            async def run(self, *, instructions, developer_instructions, prompt, output_schema, max_output_chars=200_000):
                outer.prompts.append((output_schema, prompt))
                if output_schema is schemas.REVIEW_SCHEMA:
                    answer = outer.reviews.pop(0)
                    if isinstance(answer, Exception):
                        raise answer
                    return TurnResult(payload=answer, raw_chars=10, turn_id="t", duration_ms=1.0)
                assert output_schema is schemas.ENTRY_SCHEMA and outer.page is not None
                return TurnResult(payload=outer.page, raw_chars=10, turn_id="t", duration_ms=1.0)

        return Runner()


def _handle(prompt: str, title: str) -> str:
    line = next(line for line in prompt.splitlines() if f"] {title} (" in line)
    return line.split("]")[0].strip("[ ")


def test_a_review_merges_and_sends_pages_to_be_written_again(connection: sqlite3.Connection, database_path: Path) -> None:
    one, two, spectrum = _antifungals(connection)
    assert pages.topics_to_compile(connection) == []
    turns = ReviewTurns(
        [
            {
                "merges": [{"title": "Antifungal agents", "pages": ["g1", "g2"]}],
                "rewrites": [
                    {"page": "g3", "kind": "reorganise", "note": "Put the spectrum by organism before the exceptions."},
                    {"page": "g1", "kind": "update", "note": "A page in a merge is not also rewritten."},
                    {"page": "g99", "kind": "update", "note": "No such page."},
                ],
            }
        ]
    )
    report = asyncio.run(review.run_pass(database_path, turns))
    prompt = turns.prompts[0][1]
    assert "Antifungal spectrum" in prompt and "claim lp_" not in prompt, "the contents view, never a point or a paragraph"
    assert report["merged"] == 1 and report["rewrites"] == 1 and report["completed_at"], "one shelf, and the pass is done"
    assert set(pages.review_requests(connection)) == {"Antifungal spectrum"}
    assert pages.review_requests(connection)["Antifungal spectrum"]["kind"] == "reorganise"
    assert "Antifungal spectrum" in pages.topics_to_compile(connection), "a rewrite request makes the page due"
    assert connection.execute("SELECT COUNT(*) FROM encyclopedia_entries").fetchone()[0] == 2, "two pages became one"

    assert review.due(connection) is False
    assert asyncio.run(review.run_pass(database_path, turns)) == {"skipped": True}, "once a week"
    assert review.due(connection, datetime.now(timezone.utc) + timedelta(days=8)) is True
    with transaction(connection) as tx:
        started = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
        pages.write_review_state(tx, {**pages.review_state(connection), "started_at": started})
    assert review.due(connection) is True, "weekly from start to start, however long the last pass took"


def test_the_note_reaches_the_compile_and_is_cleared_only_once_the_page_is_written(connection: sqlite3.Connection, database_path: Path) -> None:
    _pile(connection)
    _point(connection, "lp_9", "Sepsis")
    connection.commit()
    sepsis = _page(connection, "Sepsis", ["lp_9"])
    with transaction(connection) as tx:
        pages.request_rewrite(tx, "Sepsis", "consolidate", "Fold the two lactate sections into one.")
    assert pages.topics_to_compile(connection) == ["Sepsis"]

    def broken():
        class Runner:
            async def run(self, **_kwargs):
                raise BridgeError("down")

        return Runner()

    result = asyncio.run(compiler.compile_topic(database_path, "Sepsis", broken))
    assert result["status"] == "failed" and "Sepsis" in pages.review_requests(connection), "a failed rewrite is asked again"

    page = {
        "title": "Sepsis",
        "summary": "",
        "specialty": "",
        "sections": [{"heading": "Lactate", "paragraphs": [{"text": "One section.", "points": ["p1"], "records": []}]}],
    }
    turns = ReviewTurns([], page=page)
    result = asyncio.run(compiler.compile_topic(database_path, "Sepsis", turns))
    assert result["status"] == "compiled"
    prompt = turns.prompts[0][1]
    assert "THE WEEKLY REVIEW ASKED" in prompt and "Fold the two lactate sections into one." in prompt
    assert pages.review_requests(connection) == {} and pages.topics_to_compile(connection) == []
    assert pages.get_entry(connection, sepsis.id).version == 2


def test_an_edited_page_is_never_sent_to_be_rewritten(connection: sqlite3.Connection, database_path: Path) -> None:
    one, _two, _spectrum = _antifungals(connection)
    page_files.set_edit(connection, one.id, "# Mine")
    turns = ReviewTurns([{"merges": [], "rewrites": [{"page": "g1", "kind": "reorganise", "note": "Tidy it."}]}])
    asyncio.run(review.run_pass(database_path, turns))
    assert "edited by the learner" in turns.prompts[0][1]
    assert pages.review_requests(connection) == {}


def test_a_pass_resumes_with_the_shelves_not_yet_looked_over(connection: sqlite3.Connection, database_path: Path) -> None:
    _antifungals(connection)
    _point(connection, "lp_9", "Sepsis")
    connection.commit()
    sepsis = _page(connection, "Sepsis", ["lp_9"])
    connection.execute("UPDATE encyclopedia_entries SET specialty_id = 'critical-care' WHERE id = ?", (sepsis.id,))
    connection.commit()
    nothing = {"merges": [], "rewrites": []}
    turns = ReviewTurns([nothing, BridgeError("down"), nothing])

    down = ReviewTurns([BridgeError("down")])
    asyncio.run(review.run_pass(database_path, down))
    assert pages.review_summary(connection)["started_at"], "under way from the first try, even when it fails"
    first = asyncio.run(review.run_pass(database_path, turns, limit_turns=1))
    assert first["reviewed"] == 1 and not first["completed_at"] and review.due(connection), "one shelf, then the next refresh"
    second = asyncio.run(review.run_pass(database_path, turns))
    assert second["failed"] == 1 and not second["completed_at"]
    third = asyncio.run(review.run_pass(database_path, turns))
    assert third["completed_at"] and third["reviewed"] == 4
    asked = [prompt for schema, prompt in turns.prompts if schema is schemas.REVIEW_SCHEMA]
    assert "Sepsis" in asked[0] and "Antifungal" not in asked[0], "critical care first, its own shelf"
    assert "Antifungal" in asked[1] and asked[1] == asked[2], "the shelf that failed is the one asked again"
