"""Gap bundles for the hosted resident, and the director's proposal queue (ADR 0045, ADR 0048).

The assistant is the model. It names the words to look for. These routes hand it
sources and the resident's own profile, then check what it returns. Source text
leaves only in a build or check request for the resident's own open flag. A
director sees notes about sources, never who asked what.
"""

from __future__ import annotations

import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import Field, StringConstraints, model_validator

from ..config import Settings
from ..db import transaction
from ..model.narrator import Narrator, recording
from ..storage import bundle_requests, bundles, flags, gap_material, proposals, questions, readings, reviews
from ..tenancy import Workspace as Folder
from .deps import (
    get_common_connection,
    get_connection,
    get_settings_dep,
    get_site_id,
    get_workspace,
    require_assistant,
    require_desk,
    require_director,
    require_resident,
    require_reviewing_director,
)
from .schemas import Strict

resident = APIRouter(dependencies=[Depends(require_resident)])
director = APIRouter(prefix="/director", dependencies=[Depends(require_director), Depends(require_desk)])
# The one director surface an assistant may use: reviewing machine-written proposals.
reviewer = APIRouter(prefix="/director", dependencies=[Depends(require_reviewing_director)])
Workspace = Annotated[sqlite3.Connection, Depends(get_connection)]
Program = Annotated[sqlite3.Connection, Depends(get_common_connection)]
Site = Annotated[str, Depends(get_site_id)]
Own = Annotated[Folder, Depends(get_workspace)]


def get_narrator(request: Request) -> Narrator:
    return request.app.state.narrator


Voice = Annotated[Narrator, Depends(get_narrator)]
Config = Annotated[Settings, Depends(get_settings_dep)]

Turn = Annotated[str, StringConstraints(pattern=r"^turn_[0-9a-f]{32}$")]
Handle = Annotated[str, StringConstraints(pattern=r"^E[1-9]\d?$")]
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=700)]
Front = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Said = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
Quote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
LineName = Annotated[str, StringConstraints(pattern=r"^[SCP][1-9]\d{0,2}$")]
Word = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Ticket = Annotated[str, StringConstraints(pattern=r"^ask_[0-9a-f]{32}$")]
MAX_STATEMENTS = 16
MAX_LINES = 240
RestsOn = Annotated[list[Annotated[int, Field(ge=1, le=MAX_STATEMENTS)]], Field(max_length=MAX_STATEMENTS)]


class Profile(Strict):
    """What is left out stays as it is. `replaces` are the notes a page showed when others were written there."""

    preferences: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1200)] | None = None
    podcast_minutes: Annotated[int, Field(ge=2, le=20)] | None = None
    replaces: Annotated[str, StringConstraints(max_length=1200)] | None = None


class Words(Strict):
    """What to look for in the library. The search runs here and the words are not kept."""

    words: Annotated[list[Word], Field(min_length=5, max_length=20)]
    ticket: Ticket | None = None


class Offer(Strict):
    ticket: Ticket | None = None


class Resume(Strict):
    ticket: Ticket


class Statement(Strict):
    text: Line
    basis: Literal["source", "new"]
    handle: Handle | None = None
    quote: Quote | None = None


class Card(Strict):
    front: Front
    back: Line
    rests_on: Annotated[RestsOn, Field(min_length=1)]


class Spoken(Strict):
    """One turn of the podcast. A teaches and B asks."""

    speaker: Literal["A", "B"]
    text: Said
    rests_on: RestsOn = Field(default_factory=list)


class Pronunciation(Strict):
    """The word is only looked up. Its spelling goes to a speech engine, which reads some symbols as commands."""

    word: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    sounds_like: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z][A-Za-z' -]{0,99}$")]


class Outdated(Strict):
    """A library text that current guidance has overtaken, and what holds now."""

    handle: Handle
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


class Build(Strict):
    turn: Turn
    explanation: Annotated[list[Statement], Field(min_length=2, max_length=MAX_STATEMENTS)]
    flashcards: Annotated[list[Card], Field(min_length=3, max_length=12)]
    podcast_script: Annotated[list[Spoken], Field(min_length=2, max_length=MAX_LINES)]
    pronunciations: list[Pronunciation] = Field(default_factory=list, max_length=60)
    outdated: list[Outdated] = Field(default_factory=list, max_length=20)


class Correction(Strict):
    """A line the second check found wrong, and what takes its place: a card's front or back, any other line's text.

    A card or podcast line that now repeats other statements names those, too.
    """

    line: LineName
    why: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]
    text: Said | None = None
    front: Front | None = None
    back: Line | None = None
    handle: Handle | None = None
    quote: Quote | None = None
    rests_on: Annotated[RestsOn, Field(min_length=1)] | None = None

    @model_validator(mode="after")
    def a_statement_keeps_its_form(self) -> Correction:
        if self.line[0] == "S" and len(self.text or "") > 700:
            raise ValueError("A statement has at most 700 characters.")
        if self.line[0] == "S" and self.rests_on:
            raise ValueError("Only a card or podcast line rests on statements.")
        return self


class Check(Strict):
    """Only what the reader objects to. Everything it leaves out, it lets through."""

    turn: Turn
    corrections: Annotated[list[Correction], Field(max_length=80)]
    missing: Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]], Field(max_length=8)]
    beyond: list[LineName] = Field(default_factory=list, max_length=MAX_STATEMENTS + 12 + MAX_LINES)
    outdated: list[Outdated] = Field(default_factory=list, max_length=20)
    pronunciations: list[Pronunciation] = Field(default_factory=list, max_length=60)


class Decision(Strict):
    action: Literal["stage", "dismiss"]


class Verdict(Strict):
    handle: Annotated[str, StringConstraints(pattern=r"^P[1-8]$")]
    verdict: Literal["accept", "reject", "unsure"]
    reason: Literal["", "inaccurate", "outdated", "unsafe", "vague", "not_general", "restates_source"] = ""

    @model_validator(mode="after")
    def rejection_has_a_reason(self) -> Verdict:
        if (self.verdict == "reject") != bool(self.reason):
            raise ValueError("Give a reason for a rejection and only for a rejection.")
        return self


class Review(Strict):
    turn: Turn
    verdicts: Annotated[list[Verdict], Field(max_length=8)]


class Empty(Strict):
    """Only the flag in the route selects material."""


class Rest(Strict):
    """A check too long for one result goes on at the place that the last result named."""

    after: Annotated[str, StringConstraints(pattern=r"^[SCP][1-9]\d{0,2}-[0-9a-f]{8}$")] | None = None


def shown(connection: sqlite3.Connection, common: sqlite3.Connection, site: str, flag: flags.Flag) -> dict:
    """A ready bundle is shown only while every section it used is still active and unchanged.

    A director's hold or a new version is the only correction a person makes, so it
    reaches bundles that were already built.
    """
    references = bundles.ready_references(connection, flag)
    current = references is None or gap_material.sources_by_reference(common, site, references) is not None
    return bundles.read(connection, flag, current=current)


@resident.get("/learner-profile")
def read_profile(connection: Workspace) -> dict:
    return bundles.profile(connection)


@resident.put("/learner-profile")
def save_profile(payload: Profile, connection: Workspace) -> dict:
    return bundles.save_profile(connection, **payload.model_dump())


@resident.get("/flags/{flag_id}/bundle")
def read_bundle(
    flag_id: str, connection: Workspace, common: Program, site: Site, own: Own, voice: Voice, settings: Config,
) -> dict:
    """The bundle of a cleared gap can be read again on the same terms. Its recording went with the clearing."""
    flag = flags.get_flag(connection, flag_id)
    found = shown(connection, common, site, flag)
    if found["status"] == "ready":
        found["podcast"]["audio"] = voice.state(own.data_dir, bundles.ready_id(connection, flag)) if flag.status == "open" else "unavailable"
        quoted = {line["source"] for line in found["explanation"] if line["source"]}
        found["read_by_faculty"] = readings.read_by_faculty(common, site, quoted)
        if settings.questions_enabled:
            found["questions"] = questions.count(connection, flag)
    return found


@resident.get("/flags/{flag_id}/bundle/podcast", dependencies=[Depends(require_desk)])
def hear_podcast(flag_id: str, connection: Workspace, common: Program, site: Site, own: Own) -> FileResponse:
    """The recording, on the same terms as the bundle: ready, open, and built on sources still in use."""
    flag = bundles.require_flag(connection, flag_id)
    ready = shown(connection, common, site, flag)["status"] == "ready"
    file = recording(own.data_dir, bundles.ready_id(connection, flag)) if ready else None
    if file is None or not file.is_file():
        raise HTTPException(404, "There is no recording for this gap yet.")
    return FileResponse(file, media_type="audio/mpeg")


@resident.post("/pilot/bundle-requests/offer", dependencies=[Depends(require_assistant)])
def offer_request(payload: Offer, connection: Workspace) -> dict:
    """The desk in a conversation can ask its host once. A browser cannot consume a handoff."""
    return {"ticket": bundle_requests.offer(connection, payload.ticket)}


def _check_waiting(connection: sqlite3.Connection, common: sqlite3.Connection, site: str, flag: flags.Flag) -> bool:
    return (bundles.read(connection, flag, current=False)["status"] == "needs_check"
            and gap_material.sources_by_reference(common, site, bundles.bundle_references(connection, flag)) is not None)


@resident.post("/pilot/bundle-requests/resume", dependencies=[Depends(require_assistant)])
def resume_request(payload: Resume, connection: Workspace, common: Program, site: Site) -> dict:
    """Select exactly the requested question. Never return a draft or other flags to choose from."""
    with transaction(connection):
        flag = bundle_requests.resolve(connection, payload.ticket)
        if _check_waiting(connection, common, site, flag):
            return {"id": flag.id, "status": "needs_check", "next": bundles.READ}
        return {"id": flag.id, "status": "choose_words", "gap": {
            "text": flag.text, "topic": flag.topic, "abbreviations": gap_material.abbreviations(flag),
        }}


@resident.post("/flags/{flag_id}/bundle/start")
def start_build(flag_id: str, payload: Words, connection: Workspace, common: Program, site: Site) -> dict:
    flag = bundles.require_flag(connection, flag_id)
    short = gap_material.abbreviations(flag)
    sources = gap_material.sources_for_words(common, site, flag, payload.words, bundles.room(connection, flag, short))
    # Search outside the write lock. A draft or a rewording can arrive while the library is being searched.
    with transaction(connection, immediate=True):
        if payload.ticket:
            if bundle_requests.resolve(connection, payload.ticket) != flag:
                raise HTTPException(409, "This study request does not match this gap.")
            if _check_waiting(connection, common, site, flag):
                return {"status": "needs_check", "next": bundles.READ}
        return bundles.start_build(connection, flag, sources, short, retryable=payload.ticket is not None)


@resident.post("/flags/{flag_id}/bundle")
def submit_build(flag_id: str, payload: Build, connection: Workspace, common: Program, site: Site) -> dict:
    flag = bundles.require_flag(connection, flag_id)
    references, _ = bundles.turn_references(connection, flag, "build", payload.turn)
    sources = gap_material.sources_by_reference(common, site, references)
    return bundles.submit_build(connection, flag, payload.model_dump(), sources)


@resident.post("/flags/{flag_id}/bundle/check/start")
def start_check(flag_id: str, payload: Rest, connection: Workspace, common: Program, site: Site) -> dict:
    flag = bundles.require_flag(connection, flag_id)
    references = bundles.bundle_references(connection, flag)
    return bundles.start_check(
        connection, flag, gap_material.sources_by_reference(common, site, references), gap_material.abbreviations(flag), payload.after)


@resident.post("/flags/{flag_id}/bundle/check")
def submit_check(
    flag_id: str, payload: Check, connection: Workspace, common: Program, site: Site, own: Own, voice: Voice, settings: Config,
) -> dict:
    flag = bundles.require_flag(connection, flag_id)
    references, _ = bundles.turn_references(connection, flag, "check", payload.turn)
    sources = gap_material.sources_by_reference(common, site, references)
    outcome, offered = bundles.submit_check(connection, flag, payload.model_dump(), sources)
    if offered:
        proposals.record(common, site, offered)
    if outcome["status"] == "ready":
        voice.state(own.data_dir, bundles.ready_id(connection, flag))  # Start reading it aloud now.
        if settings.questions_enabled and questions.possible(connection, flag):
            outcome["next"] = questions.OFFER
    return outcome


@resident.post("/flags/{flag_id}/clear")
def clear_gap(flag_id: str, payload: Empty, connection: Workspace) -> dict:
    """The resident's decision alone. A checked bundle leaves a private receipt for ArXive.

    A gap may have been cleared in a chat already, or before a reply was lost. It gets the same answer and stays as it is.
    """
    flag = flags.get_flag(connection, flag_id)
    bundle = bundles.ready_id(connection, flag)
    if bundle:
        return reviews.clear(connection, flag, bundle)
    if flag.status == "open":
        flags.update_flag(connection, flag.id, status="addressed")
    return {"id": None, "reviewed_at": None, "cleared": True}


@director.get("/proposals")
def list_proposals(db: Program, site: Site) -> dict:
    return proposals.listing(db, site)


@director.post("/proposals/{proposal_id}")
def decide_proposal(proposal_id: str, payload: Decision, db: Program, site: Site) -> dict:
    return proposals.decide(db, site, proposal_id, payload.action)


@reviewer.post("/proposals/review/start")
def start_review(payload: Empty, db: Program, site: Site) -> dict:
    return proposals.start_review(db, site)


@reviewer.post("/proposals/review")
def submit_review(payload: Review, db: Program, site: Site) -> dict:
    return proposals.submit_review(db, site, payload.turn, [v.model_dump() for v in payload.verdicts])
