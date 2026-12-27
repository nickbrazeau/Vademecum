"""Knowledge Gap Flags: one required field, captured in one action."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from pydantic import Field

from ..api_client import ApiClient
from ._shared import READ, WRITE, call, listing

FlagStatus = Literal["open", "addressed"]


def _personal(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(annotations=WRITE)
    async def flag_knowledge_gap(
        text: Annotated[
            str,
            Field(
                min_length=1,
                max_length=4000,
                description="What the owner noticed they were unsure about, in their words.",
            ),
        ],
        topic: Annotated[
            str | None,
            Field(
                max_length=120,
                description=(
                    "A short topic to file it under: two to five words, a condition, a drug, a test or a "
                    "decision. Always give one -- infer it from what the owner said -- unless they said "
                    "not to; an unfiled flag is a dot on the map with no name."
                ),
            ),
        ] = None,
        pile_id: Annotated[str | None, Field(max_length=64)] = None,
    ) -> dict[str, Any]:
        """Record a moment of self-identified uncertainty as a Knowledge Gap
        Flag. Only the text is required; do not ask the owner to categorise,
        rate or schedule anything. Never include patient names, dates of birth,
        record numbers or other identifiers -- restate the gap in general terms
        if the owner's wording contains one."""
        return await call(
            api.post("/api/flags", {"text": text, "topic": topic, "pile_id": pile_id})
        )

    @mcp.tool(annotations=WRITE)
    async def update_flag(
        flag_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")],
        status: Annotated[
            FlagStatus | None,
            Field(description="'addressed' when the owner has closed the gap; 'open' to reopen it."),
        ] = None,
        topic: Annotated[str | None, Field(max_length=120)] = None,
        text: Annotated[str | None, Field(min_length=1, max_length=4000)] = None,
        pile_id: Annotated[str | None, Field(max_length=64)] = None,
    ) -> dict[str, Any]:
        """Edit a flag's text or topic, or mark it addressed or open. Flags are
        never deleted from here."""
        payload: dict[str, Any] = {}
        for key, value in (("status", status), ("topic", topic), ("text", text), ("pile_id", pile_id)):
            if value is not None:
                payload[key] = value
        if not payload:
            return await call(api.get(f"/api/flags/{flag_id}"))
        return await call(api.patch(f"/api/flags/{flag_id}", payload))


def register(mcp: MCPServer, api: ApiClient, *, pilot: bool = False) -> None:
    @mcp.tool(title="See my gaps", annotations=READ)
    async def list_flags(
        status: Annotated[FlagStatus | None, Field(description="open or addressed; omit for both.")] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 50,
    ) -> dict[str, Any]:
        """Your own knowledge gap flags, newest first."""
        flags = await call(api.get("/api/flags", params={"status": status, "limit": limit}))
        return listing(flags)

    if not pilot:
        _personal(mcp, api)
        return

    @mcp.tool(title="Save a gap", annotations=WRITE)
    async def flag_knowledge_gap(
        text: Annotated[str, Field(min_length=1, max_length=4000)],
        topic: Annotated[str | None, Field(min_length=1, max_length=120)] = None,
    ) -> dict[str, Any]:
        """Save only a gap the resident explicitly wants flagged, in their own words: one question
        or topic. A score or a whole subject is not one. Ask what in it they find hard and wait for
        the answer. Never infer a gap from practice. No patient identifiers or patient-specific
        requests. After saving, build its study bundle with build_gap_bundle.
        """
        return await call(api.post("/api/flags", {"text": text, "topic": topic}))

    @mcp.tool(title="Edit or reopen a gap", annotations=WRITE)
    async def update_flag(
        flag_id: Annotated[str, Field(pattern=r"^kgf_[A-Za-z0-9_-]{1,60}$")],
        text: Annotated[str | None, Field(min_length=1, max_length=4000)] = None,
        topic: Annotated[str | None, Field(min_length=1, max_length=120)] = None,
        status: Literal["open"] | None = None,
    ) -> dict[str, Any]:
        """Edit or reopen a question when requested. To clear it use clear_gap."""
        data = {"text": text, "topic": topic, "status": status}
        return await call(api.patch(f"/api/flags/{flag_id}", {k: v for k, v in data.items() if v is not None}))
