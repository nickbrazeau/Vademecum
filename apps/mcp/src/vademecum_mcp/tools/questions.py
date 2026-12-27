"""Practice questions on a finished bundle (ADR 0052). An assistant gets these tools only where the program has turned them on."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from pydantic import Field

from ..api_client import ApiClient
from ._shared import READ, WRITE, call, once
from .bundles import NOTICE, FlagId, Turn, _Strict

Name = Annotated[str, Field(pattern=r"^Q[1-3]$", description="The name the question was given with, such as Q1.")]
Short = Annotated[str, Field(min_length=1, max_length=160)]


class Choice(_Strict):
    text: Annotated[Short, Field(description="The choice alone, without a letter.")]
    why: Annotated[str, Field(min_length=1, max_length=300, description="Why it is best, or why it is wrong, for this patient.")]


class Question(_Strict):
    stem: Annotated[str, Field(min_length=1, max_length=900, description="A short case of an invented adult.")]
    lead_in: Annotated[Short, Field(description="One question that can be answered before the choices are read.")]
    answer: Annotated[Choice, Field(description="The single best choice.")]
    others: Annotated[list[Choice], Field(min_length=4, max_length=4, description="Four wrong choices of the same kind and length.")]
    rests_on: Annotated[list[Annotated[int, Field(ge=1, le=16)]], Field(min_length=1, max_length=4, description=(
        "The statements that decide the question, such as [1, 3]."))]


class Solved(_Strict):
    question: Name
    letter: Literal["A", "B", "C", "D", "E"]


def register(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(title="Go on with practice questions", annotations=READ, structured_output=False)
    async def write_gap_questions(flag_id: FlagId) -> str:
        """Only when the resident wants practice questions on a gap whose study bundle is ready. Returns what
        comes next: the rules and statements to write from, then the questions to solve again without their
        answers, then the answers to read once more. Everything returned enters this conversation. Read all
        of it: if you work from a script, print the whole result uncut and end the script there. Call this
        again after each submission, and whenever a reply was lost, until the status is ready.
        """
        result = await call(api.post(f"/api/flags/{flag_id}/bundle/questions/start", {}))
        return once({"notice": NOTICE, "data": result})

    @mcp.tool(title="Save practice questions", annotations=WRITE)
    async def submit_gap_questions(
        flag_id: FlagId, turn: Turn, questions: Annotated[list[Question], Field(min_length=1, max_length=3)],
    ) -> dict[str, Any]:
        """Only after reading what write_gap_questions returned. Submit two questions, at most three. Vademecum
        puts the choices in order and gives them letters. Do not show or ask the questions here: the
        resident answers them on the desk in a browser.
        """
        return await call(api.post(f"/api/flags/{flag_id}/bundle/questions", {
            "turn": turn, "questions": [q.model_dump() for q in questions],
        }))

    @mcp.tool(title="Save the check of practice questions", annotations=WRITE)
    async def submit_gap_questions_check(
        flag_id: FlagId, turn: Turn,
        answers: Annotated[list[Solved], Field(max_length=3, description=(
            "The letter of the single best choice for each question that came without its answer. Empty when the answers came along."))],
        withdraw: Annotated[list[Name], Field(max_length=3, description=(
            "Each question that is wrong, unclear or can be answered in more than one way. Empty if none."))],
    ) -> dict[str, Any]:
        """Only after reading the whole result of write_gap_questions and looking each point up again. A
        question that you answer differently or withdraw is left out. Go on without waiting to be asked
        until the status is ready.
        """
        return await call(api.post(f"/api/flags/{flag_id}/bundle/questions/check", {
            "turn": turn, "answers": [a.model_dump() for a in answers], "withdraw": withdraw,
        }))
