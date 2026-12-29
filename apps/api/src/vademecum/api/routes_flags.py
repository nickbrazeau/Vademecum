"""Knowledge Gap Flags.

Capture is one POST with one required field. Nothing here asks the owner to
categorise, rate, or schedule anything.
"""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing

from fastapi import APIRouter, Depends, Request, Query, Response, status

from ..db import connect_reader, transaction
from ..storage import bundle_requests, bundles, gap_material, reviews
from ..storage import flags as store
from ..storage.sources import ConflictError
from . import schemas
from .deps import from_assistant, get_connection, get_site_id, get_workspace

router = APIRouter(tags=["flags"])


@router.post("/flags/file", status_code=status.HTTP_202_ACCEPTED)
async def file_flags(request: Request, workspace=Depends(get_workspace)) -> dict:
    """File the unfiled open flags under topics (ADR 0021), now, in the background.

    Transmits: the flags' own text goes to the Mac's model connection, once.
    Pressing this is the explicit act; the map says so beside the button.
    """
    from ..model import flags_filing
    if request.app.state.model_mode not in ("codex", "claude"):
        raise ConflictError("needs_model", flags_filing.WAITING)
    # One filing at a time: a second press while one runs joins it rather than filing twice.
    running = getattr(request.app.state, "flag_filing_task", None)
    if running is not None and not running.done():
        return {"started": False, "running": True}
    task = asyncio.create_task(flags_filing.file_unfiled(workspace.database_path, workspace.turn_factory))
    request.app.state.flag_filing_task = task
    return {"started": True}


@router.get("/flags", response_model=list[schemas.Flag], response_model_exclude_unset=True)
def list_flags(
    request: Request,
    status_filter: schemas.FlagStatus | None = Query(default=None, alias="status"),
    limit: int | None = Query(default=None, ge=1, le=500),
    connection: sqlite3.Connection = Depends(get_connection),
) -> list[dict]:
    with transaction(connection):
        found = store.list_flags(connection, status=status_filter, limit=limit)
        if not request.app.state.settings.pilot_enabled:
            return [flag.as_dict() for flag in found]
        return bundle_requests.listed(connection, found)


def _request_bundle(connection: sqlite3.Connection, flag: store.Flag, request: Request) -> dict:
    if flag.status != "open":
        return flag.as_dict()
    references = bundles.ready_references(connection, flag)
    if references is not None:
        # A reopened bundle still counts only if its sources do. A hold can arrive while the gap is closed.
        with closing(connect_reader(request.app.state.common_database_path)) as common:
            if gap_material.sources_by_reference(common, get_site_id(request), references) is not None:
                return flag.as_dict()
    bundle_requests.request(connection, flag, in_chat=from_assistant(request))
    return bundle_requests.with_request(connection, flag)


@router.post("/flags", response_model=schemas.Flag, response_model_exclude_unset=True, status_code=status.HTTP_201_CREATED)
def create_flag(
    payload: schemas.FlagCreate,
    request: Request,
    connection: sqlite3.Connection = Depends(get_connection),
) -> dict:
    if not request.app.state.settings.pilot_enabled:
        return store.create_flag(connection, text=payload.text, topic=payload.topic, pile_id=payload.pile_id).as_dict()
    if payload.pile_id is not None:
        raise ConflictError("personal_sources_unavailable", "Flag a general learning question without a personal source.")
    # An assistant that did not get the reply sends the same gap again. It is saved once.
    with transaction(connection, immediate=True):
        topic = payload.topic and store.own_label(connection, payload.topic)
        flag = store.open_flag(connection, payload.text, topic) or store.create_flag(connection, text=payload.text, topic=topic)
        return _request_bundle(connection, flag, request)


@router.get("/flags/{flag_id}", response_model=schemas.Flag, response_model_exclude_unset=True)
def get_flag(
    flag_id: str, request: Request, connection: sqlite3.Connection = Depends(get_connection)
) -> dict:
    with transaction(connection):
        flag = store.get_flag(connection, flag_id)
        return bundle_requests.with_request(connection, flag) if request.app.state.settings.pilot_enabled else flag.as_dict()


@router.patch("/flags/{flag_id}", response_model=schemas.Flag, response_model_exclude_unset=True)
def update_flag(
    flag_id: str,
    payload: schemas.FlagUpdate,
    request: Request,
    connection: sqlite3.Connection = Depends(get_connection),
) -> dict:
    if request.app.state.settings.pilot_enabled and payload.pile_id is not None:
        raise ConflictError("personal_sources_unavailable", "Flag a general learning question without a personal source.")
    # Both at once: a recording is removed as soon as its bundle no longer fits the question.
    with transaction(connection, immediate=True):
        before = store.get_flag(connection, flag_id)
        after = store.update_flag(
            connection,
            flag_id,
            text=payload.text,
            topic=payload.topic,
            status=payload.status,
            pile_id=payload.pile_id,
        )
        bundles.refile(connection, before, after)
        reviews.refile(connection, before, after)
        if request.app.state.settings.pilot_enabled:
            return _request_bundle(connection, after, request)
    return after.as_dict()


@router.delete("/flags/{flag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_flag(
    flag_id: str, connection: sqlite3.Connection = Depends(get_connection)
) -> Response:
    store.delete_flag(connection, flag_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
