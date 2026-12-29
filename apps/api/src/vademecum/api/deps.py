"""Request-scoped access to the database and to startup state.

A ``sqlite3.Connection`` is not thread-safe in any useful sense: it carries the
current transaction. FastAPI runs synchronous endpoints on a thread pool, so a
single shared connection would let one request's ``BEGIN`` sit inside another
request's work. Each request therefore opens its own connection and closes it
when the response is done, which is what SQLite is cheap enough to allow.
"""

from __future__ import annotations

import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi import Depends, HTTPException, Request

from ..appserver import ModelBridge
from ..config import Settings, web_address
from ..db import connect, connect_reader
from ..storage import membership
from ..storage.sources import ConflictError
from ..tenancy import (
    OWNER_ID,
    TOKEN_HEADER,
    Unauthenticated,
    Workspace,
    WorkspaceUnavailable,
)
from .errors import Refused


def resolve_learner(request: Request) -> str:
    """Whose request this is (ADR 0010).

    Single tenancy: the owner, always. Multi tenancy: the learner the token
    resolves to, or a refusal. The token is read from one header and handed
    to the resolver as-is; it is never logged and never echoed.
    """
    if request.app.state.settings.tenancy == "single":
        return OWNER_ID
    token = (request.headers.get(TOKEN_HEADER) or "").strip()
    learner = request.app.state.token_resolver.resolve(token) if token else None
    if learner is None:
        raise Unauthenticated()
    return learner


def _from_desk(request: Request) -> bool:
    """Whether the browser sent this. An assistant has a token of its own."""
    token = (request.headers.get(TOKEN_HEADER) or "").strip()
    return request.app.state.token_resolver.is_desk_token(token)


def _program_unavailable() -> HTTPException:
    return HTTPException(503, "Program access is temporarily unavailable. Contact your program.",
                         headers={"Cache-Control": "no-store"})


@contextmanager
def common_reader(request: Request) -> Iterator[sqlite3.Connection]:
    """Once the service has started a request must never create a missing site database."""
    try:
        with closing(connect_reader(request.app.state.common_database_path, existing=True)) as common:
            yield common
    except (OSError, sqlite3.Error):
        raise _program_unavailable() from None


def _member(request: Request, *, reviewing: bool = False, leaving: bool = False) -> membership.Membership:
    """The browser cannot choose a program or role. Cache only on this request.

    A director's assistant is refused everywhere except the proposal review
    routes, which pass `reviewing` (ADR 0045). A resident whose access has ended
    gets no further than the routes that pass `leaving`, and only in the browser.
    """
    if not request.app.state.settings.pilot_enabled:
        raise HTTPException(404, "Pilot access is unavailable.")
    cached = getattr(request.state, "membership", None)
    if cached is not None:
        return cached
    account = resolve_learner(request)
    with common_reader(request) as common:
        member = membership.find(common, account)
    if member is None:
        opens = " This page opens by itself." if _from_desk(request) else ""
        raise Refused(
            "not_enrolled",
            "You are signed in, but your program has not let you in yet. Tell them the handle you chose." + opens,
        )
    if member.standing == "paused":
        raise Refused("access_paused", "Your access is paused. Your records are kept. Ask your program about it.")
    if member.standing == "ended" and not (leaving and member.role == "resident" and _from_desk(request)):
        own = " You can still download or delete your records." if member.role == "resident" else ""
        raise Refused("access_ended", "Your access has ended." + own)
    if member.role == "director" and not reviewing and not _from_desk(request):
        raise Refused("browser_only", "Open the browser desk to manage your program.")
    request.state.membership = member
    request.state.account = account
    return member


def get_membership(request: Request) -> membership.Membership:
    return _member(request)


def whom_to_ask(settings: Settings) -> dict:
    """The contact and the terms, as far as the program has set them. The sign-in page shows them to anyone."""
    return {"contact": settings.support_contact.strip() or None, "terms": web_address(settings.terms_url)}


def get_own_access(request: Request) -> membership.Membership:
    """For the first screen, which also tells a resident that their access has ended.

    Whoever waits or is paused is told to ask, and learns whom from the same reply.
    """
    try:
        return _member(request, leaving=True)
    except Refused as refusal:
        refusal.about = whom_to_ask(request.app.state.settings)
        raise


def require_own_records(request: Request) -> None:
    """A resident's export and deletion, in the browser. They outlast the resident's access."""
    _member(request, leaving=True)  # Remembered on the request, so that the workspace opens as well.
    require_resident(request)
    require_desk(request)


def require_resident(request: Request) -> None:
    if get_membership(request).role != "resident":
        raise HTTPException(403, "This action requires resident access.")


def require_director(request: Request) -> None:
    if get_membership(request).role != "director":
        raise HTTPException(403, "This action requires director access.")


def require_reviewing_director(request: Request) -> None:
    """Only for the second review of machine-written proposals. Browser or assistant."""
    if _member(request, reviewing=True).role != "director":
        raise HTTPException(403, "This action requires director access.")


def from_assistant(request: Request) -> bool:
    """Whether a hosted person's assistant asks. Whatever it reads stays in a conversation that Vademecum cannot delete."""
    return request.app.state.settings.pilot_enabled and not _from_desk(request)


def require_desk(request: Request) -> None:
    """Sensitive record management stays in the authenticated browser."""
    if from_assistant(request):
        raise HTTPException(403, "Open your browser desk to manage personal records.")


def require_assistant(request: Request) -> None:
    """Only a connected assistant can take a request for a study bundle."""
    if not from_assistant(request):
        raise HTTPException(403, "Open Vademecum in your assistant to receive study requests.")


async def get_workspace(request: Request) -> Workspace:
    """The learner's workspace, resolved once per request and cached on it."""
    cached = getattr(request.state, "workspace", None)
    if cached is not None:
        return cached
    if request.app.state.settings.pilot_enabled:
        require_resident(request)
        account = request.state.account
    else:
        account = resolve_learner(request)
    # Asked once more before a folder is made, because everything may have been deleted since this request came in.
    workspace = await request.app.state.workspaces.get(account, lambda: resolve_learner(request))
    request.state.workspace = workspace
    return workspace


def _current(request: Request) -> Workspace:
    """The workspace an earlier dependency resolved. For plain-call helpers."""
    workspace = getattr(request.state, "workspace", None)
    if workspace is None:
        raise RuntimeError("workspace not resolved: declare get_connection or get_workspace first")
    return workspace


async def get_connection(
    request: Request,
    workspace: Workspace = Depends(get_workspace),
) -> AsyncIterator[sqlite3.Connection]:
    """One connection per request, to this learner's database only."""
    if request.app.state.settings.pilot_enabled:
        try:
            connection = connect(workspace.database_path, existing=True)
        except (OSError, sqlite3.Error):
            raise WorkspaceUnavailable() from None
    else:
        connection = connect(workspace.database_path)
    try:
        yield connection
    finally:
        connection.close()


async def get_common_connection(request: Request) -> AsyncIterator[sqlite3.Connection]:
    """One request-scoped connection to the shared site knowledge database."""
    try:
        connection = connect(request.app.state.common_database_path, existing=True)
    except (OSError, sqlite3.Error):
        raise _program_unavailable() from None
    try:
        yield connection
    finally:
        connection.close()


def get_site_id(request: Request) -> str:
    if request.app.state.settings.pilot_enabled:
        return get_membership(request).site_id
    return request.app.state.settings.site_id


def get_database_path(workspace: Workspace = Depends(get_workspace)) -> Path:
    return workspace.database_path


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


def get_data_dir(workspace: Workspace = Depends(get_workspace)) -> Path:
    return workspace.data_dir


def get_source_dir(workspace: Workspace = Depends(get_workspace)) -> Path:
    return workspace.source_dir


def get_build_service(workspace: Workspace = Depends(get_workspace)):
    return workspace.build_service


def get_watcher(request: Request):
    """This learner's literature watcher, or None when the watch is off."""
    return _current(request).watcher


def get_turn_factory(request: Request):
    """A factory for one schema-constrained model turn.

    A factory rather than a runner: each turn gets a fresh, ephemeral thread, so
    nothing carries over between a grading turn and anything else.
    """
    return request.app.state.turn_factory


def get_model_mode(request: Request) -> str:
    """``codex``, ``claude`` or ``host`` (ADR 0009, 0019): who does the model work."""
    return request.app.state.model_mode


def get_host_turns(request: Request):
    """This learner's pending-turn registry in host mode, or None in Codex mode."""
    return _current(request).host_turns


def get_model_bridge(request: Request) -> ModelBridge:
    """The one App Server bridge for this application.

    Created at startup, started at first use. A single instance on purpose:
    the whole point of the bridge is that there is one managed process, and a
    per-request bridge would be a per-request ``codex app-server``. It is the
    owner's, so in multi tenancy no learner may reach it.
    """
    if request.app.state.settings.tenancy != "single":
        raise ConflictError(
            "not_in_this_mode",
            "This Vademecum has no model connection of its own; grading and builds "
            "happen in your ChatGPT.",
        )
    return request.app.state.model_bridge
