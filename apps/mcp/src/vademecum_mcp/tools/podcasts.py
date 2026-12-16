"""Podcast generation and listening from a chat host."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server import MCPServer
from pydantic import Field

from ..api_client import ApiClient
from ._shared import READ, TRANSMITS, call, listing

EpisodeId = Annotated[str, Field(max_length=64, description="The episode's id from podcast_list.")]


def register(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(annotations=READ)
    async def podcast_list() -> dict[str, Any]:
        """The podcast episodes: title, status (draft, scripted, rendered), the pages
        each was written from, length in words, and whether audio exists on Source."""
        data = await call(api.get("/api/podcasts"))
        return listing(data.get("episodes", []), note=data.get("note", ""), disclosure=data.get("disclosure", ""))

    @mcp.tool(annotations=READ)
    async def podcast_read(episode_id: EpisodeId) -> dict[str, Any]:
        """One episode's script, line by line with its speaker, and the take-homes.
        Read it aloud to the owner if they ask; it is theirs."""
        return await call(api.get(f"/api/podcasts/{episode_id}"))

    @mcp.tool(annotations=TRANSMITS)
    async def podcast_create(
        entry_ids: Annotated[list[str], Field(max_length=6, description="Encyclopedia page ids to write from; empty with pick=today or pick=improvement (flagged topics).")] = [],
        pick: Annotated[str, Field(max_length=12, description="chosen, today, improvement (flagged topics), or request.")] = "chosen",
        title: Annotated[str, Field(max_length=120)] = "",
        request: Annotated[str, Field(max_length=300, description="With pick=request: what the episode should be about, in the owner's words.")] = "",
    ) -> dict[str, Any]:
        """Write a podcast episode on Source's own model connection. With
        pick=request and the owner's words in `request`, it is grounded in the
        matching encyclopedia pages (or beyond them when none matches) and voiced
        straight away; podcast_list shows its progress. At most ten episodes wait
        to be heard at once. Show the owner the disclosure from podcast_list and
        wait for a yes before calling this."""
        body: dict[str, Any] = {"entry_ids": entry_ids, "pick": pick, "title": title}
        if request:
            body["request"] = request
        return await call(api.post("/api/podcasts", body))
