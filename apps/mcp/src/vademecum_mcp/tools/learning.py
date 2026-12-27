"""Assistant-facing tools for the gap-centered cloud pilot."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from pydantic import Field

from ..api_client import ApiClient
from ._shared import READ, WRITE, call, listing


def register(mcp: MCPServer, api: ApiClient, *, pilot: bool = False) -> None:
    @mcp.tool(title="See my learning plan", annotations=READ)
    async def get_learning_plan() -> dict[str, Any]:
        """Read the resident's own learning plan, including program-required items."""
        return await call(api.get("/api/learning-plan"))

    @mcp.tool(title="Add a goal to my plan", annotations=WRITE)
    async def add_learning_plan_item(
        title: Annotated[str, Field(min_length=1, max_length=300)],
        description: Annotated[str, Field(max_length=2000)] = "",
        due_on: Annotated[str | None, Field(max_length=40)] = None,
    ) -> dict[str, Any]:
        """Add a resident-owned objective to the learning plan."""
        return await call(api.post(
            "/api/learning-plan/items",
            {"title": title, "description": description, "due_on": due_on},
        ))

    @mcp.tool(title="Change a goal in my plan", annotations=WRITE)
    async def update_learning_plan_item(
        item_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
        title: Annotated[str | None, Field(min_length=1, max_length=300)] = None,
        description: Annotated[str | None, Field(max_length=2000)] = None,
        status: Annotated[Literal["active", "completed", "paused"] | None, Field()] = None,
        due_on: Annotated[str | None, Field(max_length=40)] = None,
    ) -> dict[str, Any]:
        """Update a resident-owned objective. Program-required items are read-only here."""
        payload = {
            key: value for key, value in {
                "title": title, "description": description, "status": status, "due_on": due_on,
            }.items() if value is not None
        }
        if not payload:
            return await call(api.get("/api/learning-plan"))
        return await call(api.patch(f"/api/learning-plan/items/{item_id}", payload))

    _history(mcp, api)
    if pilot:
        return

    @mcp.tool(annotations=WRITE)
    async def flag_gap_practice(
        flag_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
        mode: Annotated[Literal["board_question", "flashcard", "podcast"], Field()],
    ) -> dict[str, Any]:
        """Start ephemeral practice for an explicit open gap flag.

        The generated question, card or script is not stored as a reusable bank
        item. The returned session is only the durable container for its outcome.
        """
        return await call(api.post("/api/gap-sessions", {"flag_id": flag_id, "mode": mode}))

    @mcp.tool(annotations=WRITE)
    async def record_learning_outcome(
        session_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
        outcome: Annotated[
            Literal["completed", "correct", "partially_correct", "incorrect", "unable_to_grade", "self_assessed"],
            Field(),
        ],
        score: Annotated[float | None, Field(ge=0, le=100)] = None,
    ) -> dict[str, Any]:
        """Persist an outcome for an ephemeral gap-practice session."""
        return await call(api.post(
            f"/api/gap-sessions/{session_id}/outcome",
            {"outcome": outcome, "score": score},
        ))

    @mcp.tool(annotations=READ)
    async def search_common_knowledge(
        query: Annotated[str, Field(min_length=1, max_length=200)],
        limit: Annotated[int, Field(ge=1, le=50)] = 10,
    ) -> dict[str, Any]:
        """Search the site's common licensed knowledge repository."""
        hits = await call(api.get("/api/knowledge/search", params={"q": query, "limit": limit}))
        return listing(hits)


def _history(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(title="See my learning history", annotations=READ)
    async def list_learning_events(
        flag_id: Annotated[str | None, Field(max_length=64)] = None,
    ) -> dict[str, Any]:
        """Read durable learning outcomes, optionally for one gap flag."""
        events = await call(api.get("/api/learning-events", params={"flag_id": flag_id}))
        return listing(events)

    @mcp.tool(title="See my board scores", annotations=READ)
    async def list_board_scores() -> dict[str, Any]:
        """Read recorded board-exam outcomes."""
        scores = await call(api.get("/api/board-scores"))
        return listing(scores)

    @mcp.tool(title="Save a board score", annotations=WRITE)
    async def record_board_score(
        exam_name: Annotated[str, Field(min_length=1, max_length=200)],
        score_value: Annotated[float | None, Field(ge=0, le=1000)] = None,
        score_label: Annotated[str, Field(max_length=100)] = "",
        taken_on: Annotated[str | None, Field(max_length=40)] = None,
    ) -> dict[str, Any]:
        """Record a board score without storing generated practice material."""
        return await call(api.post(
            "/api/board-scores",
            {
                "exam_name": exam_name,
                "score_value": score_value,
                "score_label": score_label,
                "taken_on": taken_on,
            },
        ))
