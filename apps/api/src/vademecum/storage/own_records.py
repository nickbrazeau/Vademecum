"""A resident's own records, the way a person would want to keep them. Hosted profile only.

The personal product exports its database as it stands (`maintenance`). This download leaves out empty tables and the
server's own numbers, opens up what is stored as JSON, and says of every study bundle what the desk would say. What stays
out on purpose is named in the download itself.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import replace

from ..db import transaction
from ..model.figures import known, stray
from . import bundles, flags
from .common import utc_now
from .questions import LETTERS, NOTE

WHAT = (
    "Your own records from Vademecum: what you wrote, and the study bundles your assistant built for you. "
    "For education only. Guidance changes, so check what holds now before you rely on any of it."
)
NOT_IN_IT = (
    "Your sign-in name, your access dates, when you joined, signed in or chose a new passphrase, which assistants you "
    "connected and when they were used.",
    "Your conversations with your assistants.",
    "The recordings of your podcasts. Their scripts are here.",
    "Your program's library and the goals it set.",
    "The server's log and its backup copies.",
)
HOW = (
    "Each table holds one kind of record. A table with nothing in it is not listed. 'flag_id' is the 'id' of the question "
    "that a row belongs to. 'rests_on' gives the numbers of the statements that a line repeats. 'found_out_of_date' is what your "
    "assistant wrote instead of a library text that it found out of date. Dates are in universal time (UTC)."
)
# Everything else in the database is in the download, so a new table or column never goes missing without a word.
LEFT_OUT = {
    "gap_bundle_requests": "Delivery of requests for unfinished study bundles. The questions themselves are in your flags.",
    "gap_bundle_turns": "When your assistant last began to build or to check a bundle, and which library texts it was given.",
    "schema_migrations": "How this database is laid out.",
    "specialties": "Vademecum's list of specialties. It is the same for everyone.",
    "sync_log": "Not used here.",
    "sync_state": "Not used here.",
    "knowledge_gap_flags.pile_id": "Not used here.",
    "gap_bundles.flag_hash": "A fingerprint of the question.",
    "gap_bundles.handles": "The library's own numbers. The titles of the texts are under 'sources'.",
    "exam_reports.sha256": "A fingerprint of the line.",
    "exam_reports.stored_name": "Not used here.",
    "learning_events.source_chunk_id": "The server's own number of what you had read.",
    "learning_events.source_revision": "The version of what you had read.",
    "learning_events.review_key": "A fingerprint of the question and what you had read.",
}
FIRST = (  # The other tables follow by name.
    "knowledge_gap_flags", "gap_bundles", "gap_questions", "resident_plan_items", "board_scores", "exam_reports", "exam_areas",
    "learner_profile", "learning_events",
)
JSON_COLUMNS = {  # Stored as text.
    "gap_bundles": ("handles", "explanation", "flashcards", "podcast_script", "pronunciations"),
    "gap_questions": ("choices", "rests_on"),
    "literature_records": ("publication_types", "correction_notes"),
    "app_state": ("value",),
}
ABOUT = {
    "ready": bundles.LABEL,
    "needs_check": "The desk does not show this bundle because its second check is not finished.",
    "held": "The desk does not show this bundle because the second check found it incomplete.",
    "outdated": "The desk no longer shows this bundle because your program changed, corrected or withdrew a text behind it.",
    "reworded": "The desk no longer shows this bundle because you changed the question or its topic afterwards.",
}
ABOUT_QUESTION = {
    "ready": NOTE,
    "unfinished": "The desk does not show this question because its check is not finished.",
    "dropped": "The desk does not show this question because it did not pass its check. It may be wrong.",
    "hidden": "The desk no longer shows this question because it no longer shows the study bundle.",
    "off": "The desk does not show this question because your program has turned practice questions off.",
}
InUse = Callable[[list[dict]], bool]  # Whether every library text behind a bundle is still active and unchanged.


def collect(db: sqlite3.Connection, in_use: InUse, practice_on: bool = False) -> dict:
    """Everything of this resident's from one moment. It goes into the answer and nowhere else."""
    with transaction(db):
        questions = {flag.id: flag for flag in flags.list_flags(db)}
        names = [name for (name,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name") if name not in LEFT_OUT]
        tables = {}
        for name in sorted(names, key=lambda name: FIRST.index(name) if name in FIRST else len(FIRST)):
            rows = [_opened(name, dict(row)) for row in db.execute(f"SELECT * FROM {name}")]  # The name is the database's own.
            if name == "gap_bundles":
                rows = [_bundle(row, questions[row["flag_id"]], in_use) for row in rows]
            if name == "gap_questions":
                shown = {bundle["id"] for bundle in tables.get("gap_bundles", ()) if bundle["status"] == "ready"}
                rows = [_practice(row, row["bundle_id"] in shown, practice_on) for row in rows]
            if rows:
                tables[name] = [{column: value for column, value in row.items() if f"{name}.{column}" not in LEFT_OUT} for row in rows]
    return {
        "vademecum_export": {
            "what_this_is": WHAT, "made_at": utc_now(), "not_in_it": list(NOT_IN_IT), "how_to_read_it": HOW, "left_out": LEFT_OUT,
        },
        "tables": tables,
    }


def _opened(table: str, row: dict) -> dict:
    """The row with its stored JSON as lists and records. A setting can be a plain word, and stays one."""
    for column in JSON_COLUMNS.get(table, ()):
        try:
            row[column] = json.loads(row[column])
        except ValueError:
            pass
    return row


def _state(row: dict, question: flags.Flag, in_use: InUse) -> str:
    """What the desk says of a bundle while its question is open. Clearing the question does not change it here."""
    if row["flag_hash"] != bundles.flag_hash(replace(question, status="open")):
        return "reworded"
    if row["status"] == "ready":
        return "ready" if in_use(row["handles"]) else "outdated"
    return "held" if row["status"] == "held" else "needs_check"


def _bundle(row: dict, question: flags.Flag, in_use: InUse) -> dict:
    """A bundle in full, whatever its state, with a note on every line that is the assistant's own."""
    quoting = {n: s for n, s in enumerate(row["explanation"], 1) if s["basis"] == "source"}
    figures = known(*(words for s in quoting.values() for words in (s["text"], s["quote"])))

    def own(line: dict) -> bool:
        """The check marks cards and podcast lines when a bundle passes.

        Until then a line counts as the library's only if every statement it repeats quotes the library and they give
        all its figures.
        """
        if "basis" in line:
            return line["basis"] == "new"
        if row["status"] == "ready" or line.get("beyond"):
            return "beyond" in line
        said = " ".join(line[side] for side in ("text", "front", "back") if side in line)
        rests = {*line.get("rests_on", ())}
        return not rests or not quoting.keys() >= rests or stray(said, figures)

    def noted(line: dict) -> dict:
        kept = {name: value for name, value in line.items() if name not in ("basis", "handle", "changed", "beyond")}
        return kept | ({"note": bundles.OWN} if own(line) else {})

    state = _state(row, question, in_use)
    top = {"id": row["id"], "flag_id": row["flag_id"], "status": state, "about": ABOUT[state]}
    sources: dict[str, list[str]] = {}
    for text in row["handles"]:
        sources.setdefault(text["title"], []).extend(text.get("outdated", ()))
    return top | {name: value for name, value in row.items() if name not in top} | {
        part: [noted(line) for line in row[part]] for part in ("explanation", "flashcards", "podcast_script")
    } | {"sources": [{"title": title, "found_out_of_date": notes} for title, notes in sources.items()]}


def _practice(row: dict, bundle_shown: bool, practice_on: bool) -> dict:
    """A practice question with its answer and every reason, also one that did not pass."""
    state = "unfinished" if row["state"] in ("written", "solved") else row["state"]
    if state == "ready":
        state = "off" if not practice_on else "ready" if bundle_shown else "hidden"
    choices = [{"letter": letter, **choice} for letter, choice in zip(LETTERS, row["choices"])]
    return row | {"state": state, "about": ABOUT_QUESTION[state], "choices": choices}
