"""Generate and browse the source-backed encyclopedia."""

from __future__ import annotations

from typing import Annotated, Any

from mcp.server import MCPServer
from pydantic import Field

from ..api_client import ApiClient
from ._shared import READ, TRANSMITS, WRITE, call, listing

EntryId = Annotated[str, Field(max_length=64, description="The page's id from encyclopedia_list or encyclopedia_page.")]
def register(mcp: MCPServer, api: ApiClient) -> None:
    @mcp.tool(annotations=READ)
    async def encyclopedia_page(
        random: Annotated[bool, Field(description="True for another page chosen now; false for the page of the day.")] = False,
    ) -> dict[str, Any]:
        """The encyclopedia page of the day, or another page: one topic compiled
        from the owner's own learning points, every paragraph naming the
        points and sources it rests on. Read it with the owner, or put it to
        them as a review; it counts nothing and asks for nothing back."""
        return await call(api.get("/api/encyclopedia/page", params={"random": "true" if random else "false"}))

    @mcp.tool(annotations=READ)
    async def encyclopedia_list(
        q: Annotated[str, Field(max_length=100, description="Words to search titles and text for; empty for every page.")] = "",
    ) -> dict[str, Any]:
        """Every encyclopedia page by title, with its source points, and how many topics still wait to be compiled."""
        data = await call(api.get("/api/encyclopedia", params={"q": q} if q else None))
        return listing(data.get("entries", []), counts=data.get("counts"), note=data.get("note", ""))

    @mcp.tool(annotations=READ)
    async def encyclopedia_read(entry_id: EntryId) -> dict[str, Any]:
        """One page in full, with its citations resolved to claims and sources."""
        return await call(api.get(f"/api/encyclopedia/{entry_id}"))

    @mcp.tool(annotations=READ)
    async def dissect_status() -> dict[str, Any]:
        """Where the dissection agent stands: which pile it is working through,
        batches built, pages compiled, its phase (building,
        compiling, backing off, complete) and the last error, plus the
        disclosure that says what starting it consents to."""
        return await call(api.get("/api/encyclopedia/dissection"))

    @mcp.tool(annotations=TRANSMITS)
    async def dissect_start(
        pile_id: Annotated[str, Field(max_length=64, description="The pile to work through, from list_piles, or 'all' for every pile.")] = "all",
    ) -> dict[str, Any]:
        """Start, or resume, the agent that works through one pile, or every
        pile, until all is built and every topic has a page with its literature
        review, backing off and retrying on failure,
        resuming after a restart, and afterwards building whatever is dropped
        into a pile as soon as the folder scan sees it. A standing
        consent: show the owner dissect_status's disclosure and wait for an
        explicit yes before calling this. Stop it with dissect_stop."""
        return await call(api.post("/api/encyclopedia/dissection", {"pile_id": pile_id}))

    @mcp.tool(annotations=WRITE)
    async def dissect_stop() -> dict[str, Any]:
        """Stop the dissection agent and withdraw the standing consent."""
        return await call(api.post("/api/encyclopedia/dissection/stop", {}))
