"""Knowledge Gap Flags: one required field, captured in one action."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from pydantic import Field
from pydantic.json_schema import SkipJsonSchema

from ..api_client import ApiClient, ApiError
from ._shared import READ, WRITE, call, newest, once
from .bundles import CONTINUE, NOTICE, SearchWords, resume

FlagStatus = Literal["open", "addressed"]


async def _begin(api: ApiClient, flag: dict, words: list[str] | None) -> str:
    """The save committed first. Never turn a refused or lost handoff into a failed save."""
    request = flag.get("bundle_request")
    if not request:
        return once(flag)
    ticket = request["ticket"]
    saved = {"id": flag["id"], "saved": True, "ticket": ticket}
    try:
        if words is None:  # An older assistant still has the text-only schema.
            return once({**saved, **await resume(api, ticket)})
        data = await api.post(f"/api/flags/{flag['id']}/bundle/start", {"words": words, "ticket": ticket})
    except ApiError:
        return once({**saved, "next": "Saved. Call resume_gap_bundle with this ticket to continue. Do not flag it again."})
    return once({**saved, "notice": NOTICE, **({} if "next" in data else {"next": CONTINUE}), "data": data})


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
    @mcp.tool(title="See my gaps", annotations=READ, structured_output=False)
    async def list_flags(
        status: Annotated[FlagStatus | None, Field(description="open or addressed; omit for both.")] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 50,
    ) -> str:
        """Your own knowledge gap flags, newest first."""
        return newest(await call(api.get("/api/flags", params={"status": status})), limit)

    if not pilot:
        _personal(mcp, api)
        return

    @mcp.tool(title="Save a gap and start its study bundle", annotations=WRITE, structured_output=False)
    async def flag_knowledge_gap(
        text: Annotated[str, Field(min_length=1, max_length=4000)],
        topic: Annotated[str | None, Field(min_length=1, max_length=120)] = None,
        words: SearchWords | SkipJsonSchema[None] = None,
    ) -> str:
        """Save only a gap the resident explicitly wants flagged, in their own words: one question
        or topic. A score or a whole subject is not one. Ask what in it they find hard and wait for
        the answer. Never infer a gap from practice. No patient identifiers or patient-specific
        requests. Supply your search words yourself. This also performs step 1 of the bundle.
        Read the entire result, look up guidance and submit and check the bundle in this conversation.
        Never stop after saving. If a check is already due, continue with check_gap_bundle.
        """
        flag = await call(api.post("/api/flags", {"text": text, "topic": topic}))
        return await _begin(api, flag, words)

    @mcp.tool(title="Edit or reopen a gap", annotations=WRITE, structured_output=False)
    async def update_flag(
        flag_id: Annotated[str, Field(pattern=r"^kgf_[A-Za-z0-9_-]{1,60}$")],
        text: Annotated[str | None, Field(min_length=1, max_length=4000)] = None,
        topic: Annotated[str | None, Field(min_length=1, max_length=120)] = None,
        status: Literal["open"] | None = None,
        words: SearchWords | SkipJsonSchema[None] = None,
    ) -> str:
        """Edit or reopen a question when requested. Supply search words for the resulting question.
        If it needs a bundle, this returns step 1. Finish writing and checking it now. To clear it use clear_gap."""
        data = {"text": text, "topic": topic, "status": status}
        flag = await call(api.patch(f"/api/flags/{flag_id}", {k: v for k, v in data.items() if v is not None}))
        return await _begin(api, flag, words)
