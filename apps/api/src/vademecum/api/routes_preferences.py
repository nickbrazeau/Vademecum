"""Lite navigation and podcast listening preferences."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends

from ..storage import preferences
from ..storage.sources import ConflictError
from .deps import get_connection
from .schemas import Strict

router = APIRouter(prefix="/preferences", tags=["preferences"])


class PreferencesIn(Strict):
    visible_tabs: list[str] | None = None
    order: list[str] | None = None
    podcast_speed: float | None = None


@router.get("")
def read_preferences(connection: sqlite3.Connection = Depends(get_connection)) -> dict[str, Any]:
    return preferences.get_preferences(connection)


@router.put("")
def write_preferences(payload: PreferencesIn, connection: sqlite3.Connection = Depends(get_connection)) -> dict[str, Any]:
    if payload.podcast_speed is not None:
        try:
            preferences.set_podcast_speed(connection, payload.podcast_speed)
        except ValueError:
            raise ConflictError("speed", "Choose 1, 1.25, 1.5, 1.75 or 2 times.") from None
    if payload.visible_tabs is None and payload.order is None:
        return preferences.get_preferences(connection)
    order = None if payload.order is None else [name[:40] for name in payload.order[:40]]
    visible = payload.visible_tabs if payload.visible_tabs is not None else preferences.get_preferences(connection)["visible_tabs"]
    return preferences.set_visible_tabs(connection, [name[:40] for name in visible[:40]], order)
