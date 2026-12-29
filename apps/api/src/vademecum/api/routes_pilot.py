"""Small hosted surface. Legacy banks, source uploads, sync and bridges stay off."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi import Query as Param
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import StrictBool, StringConstraints, field_validator

from .. import review_topics
from ..config import Settings
from ..db import transaction
from ..storage import (
    bundle_requests,
    flags,
    gap_material,
    learning_plan,
    own_records,
    proposals,
    reports,
    reviews,
)
from ..storage.membership import Membership
from ..storage.sources import ConflictError
from ..tenancy import Workspace as Folder
from . import (
    records_page,
    routes_bundles,
    routes_cases,
    routes_director,
    routes_flags,
    routes_health,
    routes_learning,
    routes_literature,
    routes_overview,
    routes_questions,
    routes_workspace,
)
from .deps import (
    get_common_connection,
    get_connection,
    get_own_access,
    get_settings_dep,
    get_site_id,
    get_workspace,
    require_desk,
    require_own_records,
    require_resident,
    whom_to_ask,
)
from .schemas import Flag, Strict, Title

access = APIRouter()
resident = APIRouter(dependencies=[Depends(require_resident)])
Workspace = Annotated[sqlite3.Connection, Depends(get_connection)]
Program = Annotated[sqlite3.Connection, Depends(get_common_connection)]
Site = Annotated[str, Depends(get_site_id)]


@access.get("/pilot/access")
def access_profile(
    member: Annotated[Membership, Depends(get_own_access)], settings: Annotated[Settings, Depends(get_settings_dep)], common: Program,
) -> dict:
    """Who this person is here, which optional parts of the desk work on this server, and whom to ask.

    A director also learns how many notes about sources wait, and nothing else about them.
    """
    return {
        "role": member.role, "program": member.site_name, "last_day": member.last_day,
        "ended": member.standing == "ended",
        "literature": settings.literature_enabled, "review_topics": settings.review_topics_enabled,
        **whom_to_ask(settings),
        **({"waiting": proposals.waiting(common, member.site_id)} if member.role == "director" else {}),
    }


@access.get("/workspace/export", dependencies=[Depends(require_own_records)])
def export_workspace(
    connection: Workspace, common: Program, site: Site, settings: Annotated[Settings, Depends(get_settings_dep)],
    format: Literal["json", "page"] = "json",
) -> Response:
    """A direct download for the resident, for a program to read or as a page. No export file is left on the server."""
    with transaction(common):
        records = own_records.collect(connection, gap_material.in_use(common, site), practice_on=settings.questions_enabled)
    name = "vademecum.json" if format == "json" else "vademecum.html"
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    return JSONResponse(records, headers=headers) if format == "json" else HTMLResponse(records_page.page(records), headers=headers)


class ReportArea(Strict):
    report: Title
    topic: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    standing: Literal["below", "at", "above"]
    line: Title


@resident.post("/pilot/report-areas", status_code=201, dependencies=[Depends(require_desk)])
def add_area(payload: ReportArea, connection: Workspace) -> dict:
    """A resident-selected excerpt only. No file, automatic inference or new flag."""
    if payload.topic.casefold() not in payload.line.casefold():
        raise ConflictError("missing_topic", "Use the area name as written in the report line.")
    return reports.record_excerpt(connection, **payload.model_dump()).as_dict()


@resident.delete("/pilot/report-areas/{report_id}", status_code=204, dependencies=[Depends(require_desk)])
def remove_area(report_id: str, connection: Workspace) -> None:
    reports.get_report(connection, report_id)
    reports.delete_report(connection, report_id)


@resident.delete("/learning-plan/items/{item_id}", status_code=204, dependencies=[Depends(require_desk)])
def remove_goal(item_id: str, connection: Workspace) -> None:
    if item_id.startswith("obj_"):
        raise ConflictError("program_item", "Only the program can remove a required objective.")
    learning_plan.delete_item(connection, item_id)


@resident.delete("/board-scores/{score_id}", status_code=204, dependencies=[Depends(require_desk)])
def remove_score(score_id: str, connection: Workspace) -> None:
    learning_plan.delete_board_score(connection, score_id)


class GapAvailability(Strict):
    flag: Flag
    bundle: Literal["none", "needs_check", "held", "outdated", "ready"]


class GapPage(Strict):
    items: list[GapAvailability]
    more: StrictBool


class TopicChoice(Strict):
    topic: Title

    @field_validator("topic")
    @classmethod
    def listed_topic(cls, value: str) -> str:
        if value not in review_topics.TOPICS:
            raise ValueError("Choose one listed topic.")
        return value


def require_review_topics(request: Request) -> None:
    if not request.app.state.settings.review_topics_enabled:
        raise HTTPException(404, "Your program does not use the weekly topics.")


@resident.get("/pilot/review-topics", dependencies=[Depends(require_desk), Depends(require_review_topics)])
def topic_board(
    request: Request, connection: Workspace, site: Site,
) -> dict:
    day = review_topics.now().date()
    topics, shared = request.app.state.review_topics.read(site, request.state.account, day)
    can_share = not shared and reviews.reviewed_since(connection, review_topics.week_start(day))
    return {
        "topics": topics, "shared": shared,
        "choices": list(review_topics.TOPICS) if can_share else [],
        "demo": getattr(request.app.state, "synthetic_demo", False),
    }


@resident.post("/pilot/review-topics", dependencies=[Depends(require_desk), Depends(require_review_topics)], status_code=204)
def share_topic(
    payload: TopicChoice, request: Request, connection: Workspace,
    site: Site,
) -> None:
    day = review_topics.now().date()
    if not reviews.reviewed_since(connection, review_topics.week_start(day)):
        raise ConflictError("review_required", "Clear a gap after reading its study bundle this week before sharing a topic.")
    # Repeat submissions are a no-op, including a retry from a second tab.
    request.app.state.review_topics.contribute(site, request.state.account, payload.topic, day)


@resident.get("/pilot/gaps", response_model=GapPage, response_model_exclude_unset=True)
def open_gaps(
    connection: Workspace, common: Program, site: Site,
    page: int = Param(default=0, ge=0, le=100_000),
) -> dict:
    """Open gaps with the state of each one's own bundle, never library hits."""
    size = 20
    questions = flags.list_flags(connection, status="open", limit=size + 1, offset=page * size)
    with transaction(common):
        items = [
            {"flag": bundle_requests.with_request(connection, flag), "bundle": routes_bundles.shown(connection, common, site, flag)["status"]}
            for flag in questions[:size]
        ]
    return {"items": items, "more": len(questions) > size}


@resident.get("/arxive")
def archive(connection: Workspace, common: Program, site: Site) -> dict:
    with transaction(connection), transaction(common):
        return {"entries": reviews.archive(connection, gap_material.in_use(common, site))}


async def tidy_recordings(request: Request, own: Annotated[Folder, Depends(get_workspace)]) -> AsyncIterator[None]:
    """After any change to a gap, drop audio whose bundle was cleared, reworded, deleted or replaced by a newer one."""
    yield
    if request.method != "GET" and request.url.path.startswith("/api/flags/"):
        await asyncio.to_thread(request.app.state.narrator.tidy, own.data_dir)


def install(app: FastAPI, *, questions: bool) -> None:
    app.state.review_topics = review_topics.ReviewTopics()
    app.include_router(routes_health.router, prefix="/api")
    app.include_router(access, prefix="/api")
    app.include_router(routes_director.router, prefix="/api")
    app.include_router(resident, prefix="/api")
    app.include_router(routes_bundles.resident, prefix="/api", dependencies=[Depends(tidy_recordings)])
    app.include_router(routes_bundles.reviewer, prefix="/api")
    app.include_router(routes_bundles.director, prefix="/api")
    if questions:
        app.include_router(routes_questions.resident, prefix="/api")
    # Residents can still delete their records after their access has ended.
    for method, checks in (("GET", (require_resident, require_desk)), ("DELETE", (require_own_records,))):
        part = APIRouter()
        part.routes.extend(route for route in routes_workspace.router.routes if method in route.methods)
        app.include_router(part, prefix="/api", dependencies=[Depends(check) for check in checks])
    # The personal product keeps its library search, its practice sessions and a plan with a title of its own.
    personal = {"/knowledge/search", "/gap-sessions", "/gap-sessions/{session_id}", "/gap-sessions/{session_id}/outcome"}
    learning = APIRouter()
    learning.routes.extend(
        r for r in routes_learning.router.routes
        if r.path not in personal and not (r.path == "/learning-plan" and "PATCH" in r.methods))
    app.include_router(learning, prefix="/api", dependencies=[Depends(require_resident)])

    # Share handlers while excluding personal-workspace operations on the same routers.
    selected = APIRouter()
    for source, paths in (
        (routes_flags.router, {"/flags", "/flags/{flag_id}"}),
        (routes_cases.router, {"/cases/settings"}),
        (routes_literature.router, {
            "/literature/topics", "/literature/topics/{topic_id}", "/literature/settings",
            "/literature/updates", "/literature/updates/{update_id}", "/literature/check",
        }),
        (routes_overview.router, {"/improvement-map", "/improvement-map/strengths"}),
    ):
        selected.routes.extend(route for route in source.routes if route.path in paths)
    app.include_router(selected, prefix="/api", dependencies=[Depends(require_resident), Depends(tidy_recordings)])
