"""The gap-centered resident plan and ephemeral practice boundary."""

from __future__ import annotations

import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, Query, Request, status

from ..ingest.collection import resident_text
from ..storage import curriculum, knowledge, learning_plan
from ..storage.sources import ConflictError
from . import schemas
from .deps import from_assistant, get_common_connection, get_connection, get_site_id, get_workspace

router = APIRouter(tags=["learning"])


def program_items(
    request: Request,
    common: sqlite3.Connection = Depends(get_common_connection),
    site_id: str = Depends(get_site_id),
) -> list[dict]:
    if not request.app.state.settings.pilot_enabled:
        return []
    # Older objectives may predate the text-only boundary. Keep them available
    # for director retirement while excluding them from the resident plan.
    return [goal for goal in curriculum.objectives(common, site_id)
            if resident_text(goal["title"], goal["terms"])]


def _check_day(value: str | None, what: str) -> None:
    """One check for the date of a goal and of an exam. An empty one is no date."""
    try:
        if value and date.fromisoformat(value).isoformat() != value:
            raise ValueError
    except ValueError:
        raise ConflictError("invalid_date", f"Use the {what} date in YYYY-MM-DD format.") from None


def _plan_view(connection: sqlite3.Connection, plan: learning_plan.Plan, objectives: list[dict]) -> dict:
    items = [item.as_dict() for item in learning_plan.list_items(connection, plan.id)]
    for goal in objectives:
        items.append({
            "id": goal["id"], "plan_id": plan.id, "origin": "program", "title": goal["title"],
            "description": goal["terms"], "status": "active", "due_on": None,
            "created_at": goal["created_at"], "updated_at": goal["updated_at"],
        })
    return {**plan.as_dict(), "items": items}


@router.get("/learning-plan", response_model=schemas.LearningPlan)
def get_learning_plan(
    connection: sqlite3.Connection = Depends(get_connection), objectives: list[dict] = Depends(program_items)
) -> dict:
    return _plan_view(connection, learning_plan.get_or_create_plan(connection), objectives)


@router.patch("/learning-plan", response_model=schemas.LearningPlan)
def patch_learning_plan(
    payload: schemas.LearningPlanUpdate, connection: sqlite3.Connection = Depends(get_connection),
    objectives: list[dict] = Depends(program_items),
) -> dict:
    plan = learning_plan.update_plan(connection, title=payload.title, status=payload.status)
    return _plan_view(connection, plan, objectives)


@router.post("/learning-plan/items", response_model=schemas.PlanItem, status_code=status.HTTP_201_CREATED)
def add_learning_plan_item(payload: schemas.PlanItemCreate, connection: sqlite3.Connection = Depends(get_connection)) -> dict:
    _check_day(payload.due_on, "goal")
    plan = learning_plan.get_or_create_plan(connection)
    return learning_plan.create_item(
        connection, plan_id=plan.id, title=payload.title, description=payload.description, due_on=payload.due_on or None
    ).as_dict()


@router.patch("/learning-plan/items/{item_id}", response_model=schemas.PlanItem)
def patch_learning_plan_item(item_id: str, payload: schemas.PlanItemUpdate, connection: sqlite3.Connection = Depends(get_connection)) -> dict:
    if item_id.startswith("obj_"):
        raise ConflictError("program_item", "Only the program can change a required objective.")
    _check_day(payload.due_on, "goal")
    try:
        return learning_plan.update_item(
            connection, item_id, title=payload.title, description=payload.description,
            status=payload.status, due_on=payload.due_on,
        ).as_dict()
    except PermissionError:
        raise ConflictError("program_item", "Program-required plan items can only be changed by the program.") from None


@router.post("/gap-sessions", response_model=schemas.GapSession, status_code=status.HTTP_201_CREATED)
def start_gap_session(payload: schemas.GapSessionCreate, connection: sqlite3.Connection = Depends(get_connection)) -> dict:
    try:
        return learning_plan.start_session(connection, flag_id=payload.flag_id, mode=payload.mode).as_dict()
    except ValueError:
        raise ConflictError("flag_not_open", "Practice can only start from an open knowledge-gap flag.") from None


@router.get("/gap-sessions/{session_id}", response_model=schemas.GapSession)
def read_gap_session(session_id: str, connection: sqlite3.Connection = Depends(get_connection)) -> dict:
    return learning_plan.get_session(connection, session_id).as_dict()


@router.post("/gap-sessions/{session_id}/outcome", response_model=schemas.LearningEvent, status_code=status.HTTP_201_CREATED)
def record_gap_outcome(session_id: str, payload: schemas.LearningOutcome, connection: sqlite3.Connection = Depends(get_connection)) -> dict:
    try:
        return learning_plan.record_outcome(connection, session_id=session_id, outcome=payload.outcome, score=payload.score)
    except ValueError:
        raise ConflictError("session_not_active", "That practice session is no longer active.") from None


@router.get("/learning-events", response_model=list[schemas.LearningEvent])
def read_learning_events(
    request: Request, flag_id: str | None = Query(default=None), connection: sqlite3.Connection = Depends(get_connection),
) -> list[dict]:
    """A hosted resident's assistant reads that a practice question was answered, never whether it was right (ADR 0052)."""
    hidden = from_assistant(request)
    return [event | {"outcome": None, "score": None} if hidden and event["event_type"] == "practice" else event
            for event in learning_plan.list_events(connection, flag_id=flag_id)]


@router.get("/board-scores", response_model=list[schemas.BoardScore])
def read_board_scores(connection: sqlite3.Connection = Depends(get_connection)) -> list[dict]:
    return [score.as_dict() for score in learning_plan.list_board_scores(connection)]


@router.post("/board-scores", response_model=schemas.BoardScore, status_code=status.HTTP_201_CREATED)
def create_board_score(payload: schemas.BoardScoreCreate, connection: sqlite3.Connection = Depends(get_connection)) -> dict:
    if payload.score_value is None and not payload.score_label:
        raise ConflictError("missing_score", "Enter a score or result.")
    _check_day(payload.taken_on, "exam")
    return learning_plan.add_board_score(
        connection, exam_name=payload.exam_name, score_value=payload.score_value,
        score_label=payload.score_label, taken_on=payload.taken_on or None,
    ).as_dict()


@router.get("/knowledge/search", response_model=list[schemas.KnowledgeHit])
def search_knowledge(
    request: Request,
    query: schemas.KnowledgeQuery = Depends(),
    common: sqlite3.Connection = Depends(get_common_connection),
    site_id: str = Depends(get_site_id),
    _workspace=Depends(get_workspace),
) -> list[dict]:
    if request.app.state.settings.pilot_enabled:
        raise ConflictError("library_closed", "The program library is not searchable. Flag a gap to have a study bundle built from it.")
    try:
        hits = knowledge.search(common, site_id=site_id, query=query.q, limit=query.limit)
    except sqlite3.OperationalError:
        raise ConflictError("invalid_query", "That knowledge search could not be run.") from None
    return [hit.as_dict() for hit in hits]
