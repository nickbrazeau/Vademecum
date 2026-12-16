"""The lite product surface and generation boundary."""

from __future__ import annotations

import asyncio
from copy import deepcopy

import pytest

from vademecum.appserver.turns import validate_against
from vademecum.model import encyclopedia, schemas
from test_end_to_end import SYNTHESIS


@pytest.mark.parametrize("path", [
    "/tutor", "/tutor/next", "/tutor/board/next", "/flashcards", "/socratic",
    "/improvement-map", "/learner", "/activity", "/cases", "/sync/relay/wait",
])
def test_retired_study_routes_are_unavailable(client, path):
    assert client.get("/api" + path).status_code == 404


def test_navigation_and_today_offer_lite_workflows(client):
    preferences = client.get("/api/preferences").json()
    assert preferences["order"] == ["today", "encyclopedia", "podcasts", "notes", "foundation", "settings"]
    assert "daily_goal" not in preferences
    today = client.get("/api/today").json()
    assert {"page", "encyclopedia", "literature", "sources"} <= today.keys()
    assert not ({"tutor", "recall", "dashboard"} & today.keys())
    assert not any(key.startswith("questions_") for key in today["encyclopedia"])


def test_synthesis_rejects_question_generation():
    assert not validate_against(SYNTHESIS, schemas.SYNTHESIS_SCHEMA)
    points_only = deepcopy(SYNTHESIS)
    for point in points_only["points"]:
        point["questions"] = []
    assert validate_against(points_only, schemas.SYNTHESIS_SCHEMA)


def test_refresh_compiles_pages_without_question_or_card_turns(database_path, connection, monkeypatch):
    from vademecum.model import review, subjects

    async def no_op(*args, **kwargs):
        return None

    async def reviewed(*args, **kwargs):
        return {"skipped": True}

    async def compiled(*args, **kwargs):
        return {"compiled": 1, "failed": 0, "remaining": 0}

    async def refuse(*args, **kwargs):
        raise AssertionError("lite must never generate questions or flashcards")

    monkeypatch.setattr(subjects, "consolidate", no_op)
    monkeypatch.setattr(review, "run_pass", reviewed)
    monkeypatch.setattr(encyclopedia, "compile_pending", compiled)
    monkeypatch.setattr(encyclopedia, "generate_pending", refuse)
    monkeypatch.setattr(encyclopedia, "generate_cards_pending", refuse)
    result = asyncio.run(encyclopedia.refresh(database_path, lambda: None))
    assert result["pages"]["compiled"] == 1
    assert "questions" not in result and "cards" not in result
