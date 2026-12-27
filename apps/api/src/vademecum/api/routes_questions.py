"""Practice questions on a finished bundle (ADR 0052). Installed only when the program has turned them on.

The resident's assistant writes and checks them. The resident answers them in the browser, and only there: no route
that an assistant may use says what was chosen or whether it was right.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import Field, StringConstraints

from ..storage import bundles, flags, questions
from ..storage.sources import ConflictError
from .deps import require_desk, require_resident
from .routes_bundles import MAX_STATEMENTS, Empty, Program, Site, Turn, Workspace, shown
from .schemas import Strict

resident = APIRouter(prefix="/flags/{flag_id}/bundle/questions", dependencies=[Depends(require_resident)])

Name = Annotated[str, StringConstraints(pattern=r"^Q[1-3]$")]
Letter = Literal["A", "B", "C", "D", "E"]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class Choice(Strict):
    text: Short
    why: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class Question(Strict):
    """The best choice and four others. There is no field for a letter: the server puts them in order."""

    stem: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=900)]
    lead_in: Short
    answer: Choice
    others: Annotated[list[Choice], Field(min_length=4, max_length=4)]
    rests_on: Annotated[list[Annotated[int, Field(ge=1, le=MAX_STATEMENTS)]], Field(min_length=1, max_length=4)]


class Written(Strict):
    turn: Turn
    questions: Annotated[list[Question], Field(min_length=1, max_length=3)]


class Solved(Strict):
    question: Name
    letter: Letter


class Checked(Strict):
    turn: Turn
    answers: Annotated[list[Solved], Field(max_length=3)]
    withdraw: Annotated[list[Name], Field(max_length=3)]


class Chosen(Strict):
    letter: Letter


# Only an assistant can build a bundle, so the desk sends the resident to theirs.
FOR_ASSISTANT = "A source changed after the bundle was built. Build it again."
FOR_RESIDENT = (
    "Your program changed, corrected or withdrew a source, so these questions are no longer shown. "
    "Ask your assistant to build the bundle again."
)


def _bundle(connection: Workspace, common: Program, site: Site, flag: flags.Flag, changed: str = FOR_ASSISTANT) -> dict:
    """The bundle as the desk shows it. When it is not shown, neither are its questions."""
    bundle = shown(connection, common, site, flag)
    if bundle["status"] == "outdated":
        raise ConflictError("material_changed", changed)
    if bundle["status"] != "ready":
        raise ConflictError("bundle_not_ready", "Practice questions need a study bundle that has passed its check.")
    return bundle


@resident.post("/start")
def start(flag_id: str, payload: Empty, connection: Workspace, common: Program, site: Site) -> dict:
    flag = bundles.require_flag(connection, flag_id)
    _bundle(connection, common, site, flag)
    return questions.start(connection, flag)


@resident.post("")
def submit(flag_id: str, payload: Written, connection: Workspace, common: Program, site: Site) -> dict:
    flag = bundles.require_flag(connection, flag_id)
    _bundle(connection, common, site, flag)
    return questions.submit(connection, flag, payload.turn, [q.model_dump() for q in payload.questions])


@resident.post("/check")
def check(flag_id: str, payload: Checked, connection: Workspace, common: Program, site: Site) -> dict:
    flag = bundles.require_flag(connection, flag_id)
    _bundle(connection, common, site, flag)
    return questions.check(connection, flag, payload.turn, [a.model_dump() for a in payload.answers], payload.withdraw)


@resident.get("", dependencies=[Depends(require_desk)])
def read_questions(flag_id: str, connection: Workspace, common: Program, site: Site) -> dict:
    """The questions of a cleared gap can be read and answered on the same terms as its bundle."""
    flag = flags.get_flag(connection, flag_id)
    bundle = _bundle(connection, common, site, flag, FOR_RESIDENT)
    return {"note": questions.NOTE, "questions": questions.listing(connection, flag, bundle["explanation"])}


@resident.post("/{question_id}", dependencies=[Depends(require_desk)])
def answer_question(
    flag_id: str, question_id: str, payload: Chosen, connection: Workspace, common: Program, site: Site,
) -> dict:
    flag = flags.get_flag(connection, flag_id)
    bundle = _bundle(connection, common, site, flag, FOR_RESIDENT)
    return questions.answer(connection, flag, question_id, payload.letter, bundle["explanation"])
