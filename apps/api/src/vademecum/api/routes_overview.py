"""The lite cover sheet and source construction progress."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Request

from ..storage import overview as store
from .deps import get_connection

router = APIRouter(tags=["overview"])


@router.get("/today")
def today(connection: sqlite3.Connection = Depends(get_connection)) -> dict:
    return store.cover_sheet(connection)


@router.get("/construction")
def construction(request: Request, connection: sqlite3.Connection = Depends(get_connection)) -> dict[str, Any]:
    """What is waiting in the source folder, what is read in, and how far each source is
    built (feedback of 6 October). Names files and piles, never a path."""
    from ..storage import construction as progress

    import json as _json

    folder = getattr(request.app.state, "sources_folder", None)
    # The folder scan's record of each file's contents, so a copy under another name is known
    # without reading it again; and what the background builder is doing (feedback of 10 October).
    cache = None
    cache_path = request.app.state.settings.resolve_data_dir() / "scan-cache.json"
    try:
        cache = _json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.is_file() else None
    except (OSError, ValueError):
        cache = None
    scheduler = getattr(request.app.state, "build_scheduler", None)
    builder = scheduler.describe(connection) if scheduler is not None else None
    data = progress.progress(connection, folder, cache=cache, builder=builder)
    data["folder"]["scanning"] = bool(getattr(request.app.state, "scanning", False))
    return data
