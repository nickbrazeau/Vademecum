"""The web app inside the conversation (ADR 0014).

Two tools. ``open_vademecum`` is for the model: it returns almost nothing and
is drawn by the app resource, so the host shows the dashboard in the chat.
``app_request`` is for the app: the frame it runs in has no network, so each
request the React code would have made to the API becomes one call to this
tool, which forwards it to the API on loopback -- but only for the routes
listed here. The list is the boundary: nothing that removes, retires, exports,
backs up, uploads a file, or signs in to ChatGPT is on it. Those are done in
the browser dashboard, through the source folder, or by the assistant's own
tools, each with its own confirmation. The tool is marked as callable from the
app, not by the model; a host that honours that never offers it to the model,
and a host that does not gets a tool that reaches nothing the model's own
tools do not already reach.
"""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from ..api_client import ApiClient, ApiError
from ..widgets import APP_URI, tool_meta
from ._shared import READ

Method = Literal["GET", "POST", "PATCH", "PUT"]

ID = r"[A-Za-z0-9_-]{1,64}"
QUERY = r"(\?[A-Za-z0-9_=&%.+-]{0,200})?"

# (method, path pattern) the app may reach. Mirrors apps/web/src/lib/api.ts,
# minus what the docstring above keeps out.
ALLOWED: tuple[tuple[str, str], ...] = (
    ("GET", r"/api/health"),
    ("GET", r"/api/today"),
    ("GET", r"/api/improvement-map"),
    ("PUT", r"/api/improvement-map/topics/specialty"),
    ("PUT", r"/api/improvement-map/positions"),
    ("GET", r"/api/piles"),
    ("POST", r"/api/piles"),
    ("PATCH", rf"/api/piles/{ID}"),
    ("GET", rf"/api/piles/{ID}/items"),
    ("POST", rf"/api/piles/{ID}/items"),
    ("GET", rf"/api/piles/{ID}/sources"),
    ("GET", rf"/api/sources/{ID}"),
    ("PATCH", rf"/api/sources/{ID}"),
    ("GET", rf"/api/sources/{ID}/images"),
    ("POST", r"/api/sources/scan"),
    ("GET", rf"/api/piles/{ID}/build/preview"),
    ("POST", rf"/api/piles/{ID}/build"),
    ("GET", rf"/api/piles/{ID}/build/status"),
    ("POST", rf"/api/piles/{ID}/build/cancel"),
    ("POST", rf"/api/piles/{ID}/recheck"),
    ("GET", rf"/api/points{QUERY}"),
    ("GET", rf"/api/points/{ID}/schematics"),
    ("GET", r"/api/tutor"),
    ("GET", r"/api/tutor/next"),
    ("POST", r"/api/tutor/advance"),
    ("POST", r"/api/tutor/grade"),
    ("POST", r"/api/tutor/reveal"),
    ("POST", r"/api/tutor/self-assess"),
    ("GET", rf"/api/tutor/history{QUERY}"),
    ("GET", r"/api/literature/topics"),
    ("POST", r"/api/literature/topics"),
    ("PATCH", rf"/api/literature/topics/{ID}"),
    ("GET", r"/api/literature/suggestions"),
    ("POST", r"/api/literature/check"),
    ("GET", rf"/api/literature/updates{QUERY}"),
    ("PATCH", rf"/api/literature/updates/{ID}"),
    ("GET", r"/api/literature/settings"),
    ("PUT", r"/api/literature/settings"),
    ("GET", rf"/api/flags{QUERY}"),
    ("POST", r"/api/flags"),
    ("PATCH", rf"/api/flags/{ID}"),
    ("GET", r"/api/model/status"),
    # The Case Series hub (ADR 0022).
    ("GET", rf"/api/cases{QUERY}"),
    ("GET", r"/api/cases/settings"),
    ("PUT", r"/api/cases/settings"),
    ("POST", r"/api/cases/refresh"),
    # The encyclopedia and the board bank (ADR 0023).
    ("GET", rf"/api/encyclopedia{QUERY}"),
    ("GET", rf"/api/encyclopedia/page{QUERY}"),
    ("GET", rf"/api/encyclopedia/{ID}"),
    ("POST", r"/api/encyclopedia/compile"),
    ("GET", r"/api/encyclopedia/dissection"),
    ("POST", r"/api/encyclopedia/dissection"),
    ("POST", r"/api/encyclopedia/dissection/stop"),
    ("GET", r"/api/tutor/board"),
    ("GET", rf"/api/tutor/board/next{QUERY}"),
    ("POST", r"/api/tutor/board/answer"),
    ("POST", r"/api/tutor/board/advance"),
    ("GET", rf"/api/tutor/board/history{QUERY}"),
    # Flashcards and preferences (ADR 0024).
    ("GET", r"/api/flashcards"),
    ("GET", rf"/api/flashcards/next{QUERY}"),
    ("POST", r"/api/flashcards/review"),
    ("GET", r"/api/preferences"),
    ("PUT", r"/api/preferences"),
    # The feedback of 4 October (ADR 0026).
    ("GET", r"/api/tutor/scorecard"),
    ("GET", r"/api/activity"),
    ("POST", r"/api/activity/page"),
    ("GET", r"/api/improvement-map/strengths"),
    # The learner model (ADR 0031).
    ("GET", r"/api/learner"),
    # Notes (ADR 0032): read, write and move one's own notes; deleting stays in the web app.
    ("GET", r"/api/notes"),
    ("GET", rf"/api/notes/search{QUERY}"),
    ("GET", rf"/api/notes/{ID}"),
    ("POST", r"/api/notes"),
    ("PATCH", rf"/api/notes/{ID}"),
    ("POST", rf"/api/cases/{ID}/acknowledge"),
    # The Socratic tutor and the podcast (ADR 0025).
    ("GET", r"/api/socratic"),
    ("POST", r"/api/socratic"),
    ("GET", rf"/api/socratic/{ID}"),
    ("POST", rf"/api/socratic/{ID}/answer"),
    ("POST", rf"/api/socratic/{ID}/abandon"),
    # Topics ready in advance, and ending a session with its grade (feedback of 13 October).
    ("GET", r"/api/socratic/openings"),
    ("POST", r"/api/socratic/openings"),
    ("POST", rf"/api/socratic/{ID}/end"),
    ("GET", r"/api/podcasts"),
    ("GET", r"/api/podcasts/voices"),
    ("POST", r"/api/podcasts"),
    ("GET", rf"/api/podcasts/{ID}"),
    ("POST", rf"/api/podcasts/{ID}/script"),
    ("POST", rf"/api/podcasts/{ID}/render"),
)
_COMPILED = [(method, re.compile(pattern + r"\Z")) for method, pattern in ALLOWED]

# The hosted app has its own positive list. No legacy page, source management,
# export, deletion, enrollment, sync or upload operation can cross this boundary.
# hostedDesk.test.tsx reads it and fails if the desk in a chat asks for more, or for less.
PILOT_ALLOWED = (
    ("GET", r"/api/(?:health|pilot/access|learning-plan|flags|arxive|learning-events|board-scores)"),
    ("GET", r"/api/pilot/gaps\?page=[0-9]{1,6}"),
    ("POST", r"/api/pilot/bundle-requests/offer"),
    ("GET", r"/api/improvement-map(?:/strengths)?"),
    ("POST", r"/api/(?:flags|learning-plan/items|board-scores)"),
    ("PATCH", rf"/api/(?:flags|learning-plan/items)/{ID}"),
    ("POST", rf"/api/flags/{ID}/clear"),
    ("GET", rf"/api/flags/{ID}(?:/bundle)?"),
    ("GET", r"/api/learner-profile"),
    ("PUT", r"/api/learner-profile"),
    ("GET", r"/api/literature/(?:topics|settings|updates\?limit=5)"),
    ("POST", r"/api/literature/(?:topics|check)"),
    ("PATCH", rf"/api/literature/(?:topics|updates)/{ID}"),
    ("PUT", r"/api/literature/settings"),
)

NOT_ALLOWED = (
    "That is not something the dashboard does from inside a conversation. Removing, "
    "retiring, exporting, backing up, adding files and signing in are done in the browser "
    "dashboard, through the source folder, or by asking the assistant."
)

# For the app only. Both spellings, as the cards use (widgets.tool_meta).
APP_ONLY = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)


def allowed(method: str, path: str, *, pilot: bool = False) -> bool:
    if pilot:
        return any(method == m and re.fullmatch(pattern, path) for m, pattern in PILOT_ALLOWED)
    return any(method == m and pattern.match(path) for m, pattern in _COMPILED)


def _open_personal(mcp: MCPServer) -> None:
    @mcp.tool(
        annotations=READ,
        meta=tool_meta(APP_URI, invoking="Opening Vademecum…", invoked="Vademecum"),
    )
    async def open_vademecum(
        view: Annotated[
            Literal["today", "tutor", "sources", "map", "encyclopedia", "flashcards", "podcasts", "construction", "experimental"],
            Field(description="Which page to open on: today (the cover sheet, with new cases), tutor (board questions and flashcards), sources, map, encyclopedia, flashcards (inside the tutor), podcasts, construction (what is being built and held), or experimental (the Socratic tutor)."),
        ] = "today",
    ) -> dict[str, Any]:
        """Show the Vademecum dashboard inside this conversation, drawn by the
        host: Today, the source library, the Tutor, the Improvement Map as a
        graph, and the Case Series hub (NEJM Case Records and Clinical
        Problem-Solving, the Clinical Problem Solvers and The Curbsiders, with
        links to the originals and teaching points). Call this first whenever
        the owner opens Vademecum, starts a session, or asks to see Vademecum,
        the dashboard, the web app, their sources, the Tutor, the map or the
        case series; pick the view that matches. If the host
        cannot draw it, open_dashboard opens the same thing in their browser.
        Everything the dashboard shows comes from Source."""
        return {
            "app": "vademecum",
            "view": view,
            "note": "The dashboard is drawn by the host. If nothing appears, offer open_dashboard.",
        }


def register(mcp: MCPServer, api: ApiClient, *, pilot: bool = False, address: str = "") -> None:
    if pilot:
        @mcp.tool(title="Open my study desk here", annotations=READ,
                  meta=tool_meta(APP_URI, invoking="Opening Vademecum…", invoked="Vademecum"))
        async def open_vademecum(
            view: Literal["today", "tutor", "map", "arxive", "settings"] = "today",
        ) -> dict[str, Any]:
            """Open the resident desk here. Tool results become part of this conversation.
            If a browser save has a bundle ticket, call resume_gap_bundle with it and finish the requested bundle now.
            """
            page = {"app": "vademecum", "view": view, "in_browser": address}
            try:
                handoff = await api.post("/api/pilot/bundle-requests/offer", {})
            except ApiError:
                # A director, or someone still waiting for enrollment, can always open the landing page.
                return page
            if handoff["ticket"]:
                page.update(ticket=handoff["ticket"], next="Call resume_gap_bundle with this ticket now.")
            return page
    else:
        _open_personal(mcp)

    @mcp.tool(
        title="Requests of the desk in this conversation",
        annotations=APP_ONLY,
        meta={"ui": {"visibility": ["app"]}, "openai/widgetAccessible": True},
    )
    async def app_request(
        method: Method,
        path: Annotated[str, Field(description="An /api path the dashboard reads or writes.", max_length=300)],
        body: Annotated[dict[str, Any] | None, Field(description="The JSON body, for a write.")] = None,
    ) -> dict[str, Any]:
        """For the Vademecum dashboard drawn in this conversation, not for you:
        the app's own requests to Vademecum, limited to the routes
        the dashboard uses. Use the named tools instead."""
        if not allowed(method, path, pilot=pilot):
            message = "That action is unavailable in the resident conversation." if pilot else NOT_ALLOWED
            return {"ok": False, "status": 403, "error": {"code": "not_allowed", "message": message}}
        try:
            if method == "GET":
                result = await api.get(path)
            elif method == "POST":
                result = await api.post(path, body)
            elif method == "PATCH":
                result = await api.patch(path, body or {})
            else:
                result = await api.put(path, body or {})
        except ApiError as exc:
            return {"ok": False, "status": exc.status, "error": {"code": exc.code, "message": exc.message}}
        return {"ok": True, "status": 200, "body": result}
