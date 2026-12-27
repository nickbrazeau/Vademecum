"""Director-only access to attributed, versioned program content."""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, UploadFile
from pydantic import (
    AfterValidator,
    Field,
    StrictBool,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from ..db import transaction
from ..ingest import safe_display_name
from ..ingest.collection import Unavailable, extract_text, resident_text, text_only
from ..storage import (
    coverage,
    curriculum,
    gap_material,
    knowledge,
    library_imports,
    readings,
    removal,
)
from ..storage.library_imports import MAX_CHARACTERS, MAX_CHUNKS
from ..storage.sources import ConflictError
from .deps import get_common_connection, get_site_id, require_desk, require_director
from .schemas import ItemTitle, RecordId, Source, Strict, Title

router = APIRouter(prefix="/director", dependencies=[Depends(require_director), Depends(require_desk)])
Database = Annotated[sqlite3.Connection, Depends(get_common_connection)]
Site = Annotated[str, Depends(get_site_id)]
MAX_FILE_BYTES = 10 * 1024 * 1024


def one_line(value: str) -> str:
    if len(value.splitlines()) > 1:
        raise ValueError("Remove the line break.")
    return value


def has_media(place: str) -> str:
    return f"{place} has a slide or a picture, or names one, such as “Slide 4”, “PowerPoint” or “figure.png”. Use text without them."


def check_text(place: str, label: str, body: str = "") -> None:
    if not text_only(label, body):
        raise ValueError(has_media(place))


class Passage(Strict):
    locator: Title
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12_000)]


class Provenance(Strict):
    """What a text is, whose it is, and that the program may use it."""

    source_kind: Literal["guideline", "review", "note", "other", "local"]
    license: Literal["public_domain", "open_license", "institution_owned"]
    attribution: Annotated[Source, Field(min_length=1)]
    rights_confirmed: StrictBool

    @model_validator(mode="after")
    def permitted(self) -> Provenance:
        if not self.rights_confirmed:
            raise ValueError("Confirm program rights before saving material.")
        check_text("The attribution", self.attribution)
        return self


class SourceDraft(Provenance):
    title: Title
    replaces_id: RecordId | None = None
    chunks: list[Passage] = Field(min_length=1, max_length=MAX_CHUNKS)
    again: StrictBool = False  # The director was told that this text was removed for good.

    @model_validator(mode="after")
    def validate_source(self) -> SourceDraft:
        check_text("The title", self.title)
        for number, passage in enumerate(self.chunks, 1):
            check_text(f"Passage {number}", passage.locator, passage.body)
        if sum(len(c.body) for c in self.chunks) > MAX_CHARACTERS:
            raise ValueError("Split the source into smaller documents.")
        if len(knowledge.kept_title(self.source_kind, self.title)) > knowledge.MAX_TITLE:
            raise ValueError("Shorten the title.")
        return self


class Entry(Strict):
    """A row as it was pasted. What is wrong with it is answered by its number, so nothing is refused here."""

    title: str
    text: str


class Entries(Provenance):
    rows: list[Entry] = Field(min_length=1, max_length=200)


class Visibility(Strict):
    status: Literal["active", "held"]
    revision: int = Field(ge=1, strict=True)
    review_confirmed: StrictBool = False


class Removal(Strict):
    revision: int = Field(ge=1, strict=True)


class HoldList(Strict):
    """Titles to take out of use together. Until it is confirmed the list is only counted."""

    titles: list[Title] = Field(min_length=1, max_length=5000)
    confirmed: StrictBool = False


class Draw(Strict):
    texts: Literal[20, 50, 100]


class Reader(Strict):
    """The name of a colleague, which stays with the directors of this site. It is never part of an address."""

    reader: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), AfterValidator(one_line)]


class Reading(Reader):
    """What a person found in a source."""

    verdict: Literal["sound", "small_fault", "serious_fault"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class Objective(Strict):
    title: Annotated[ItemTitle, AfterValidator(one_line)]
    terms: Title

    @field_validator("title", "terms")
    @classmethod
    def permitted_text(cls, value: str) -> str:
        if knowledge.BROKEN_CHARACTER.search(value):
            raise ValueError("Remove the broken character.")
        if not resident_text(value):
            raise ValueError("Use a plain topic without links, slides or figures.")
        return value

    @field_validator("terms")
    @classmethod
    def searchable(cls, value: str) -> str:
        if not 1 <= len(coverage.terms(value)) <= coverage.MAX_TERMS:
            raise ValueError("Use one to twelve searchable terms.")
        return value


class ObjectiveRow(Strict):
    """A row as it was pasted. Each is checked as an objective by itself, so one fault never stops the others."""

    title: str
    terms: str


class ObjectiveList(Strict):
    rows: list[ObjectiveRow] = Field(min_length=1, max_length=300)


class Search(Strict):
    terms: Title


class Reference(Strict):
    title: Title
    version: int = Field(ge=1, strict=True)
    locator: Title


class Example(Strict):
    question: Title
    expected: Reference | None

    @field_validator("question")
    @classmethod
    def searchable(cls, value: str) -> str:
        if not coverage.terms(value):
            raise ValueError("Include at least one searchable term.")
        return value


class ReferenceSet(Strict):
    examples: list[Example] = Field(min_length=1, max_length=50)


@router.post("/extract")
def preview_file(file: UploadFile, db: Database, site: Site) -> dict:
    """Read only text layers. No original, extracted text or filename is saved here."""
    data = file.file.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ConflictError("too_large", "Choose a document of 10 MB or less.")
    if b"vademecum: ency_" in data[:512]:
        raise ConflictError("study_note", "Use the study note folder import to preserve citations and remove private IDs.")
    if library_imports.imported(db, site, hashlib.sha256(data).hexdigest()):
        raise ConflictError("known_source", "This original is already indexed or excluded.")
    try:
        chunks = extract_text(safe_display_name(file.filename), data)
    except Unavailable as cause:
        message = "Choose complete text from a PDF, Word, Markdown or text file. No decks or images."
        if cause.args[0] == "excluded_media":
            message = has_media(f"{cause.args[1].capitalize()} of this file")
        raise ConflictError("unsupported", message) from None
    if len(chunks) > MAX_CHUNKS or sum(len(body) for _, body in chunks) > MAX_CHARACTERS:
        raise ConflictError("too_large", "Split this document into smaller sections first.")
    return {"chunks": [{"locator": locator, "body": body} for locator, body in chunks]}


@router.get("/sources")
def sources(db: Database, site: Site) -> list[dict]:
    return curriculum.documents(db, site)


@router.post("/held-search")
def held_search(payload: Search, db: Database, site: Site) -> dict:
    return curriculum.held_passages(db, site, payload.terms)


@router.post("/study-context")
def study_context(payload: Search, db: Database, site: Site) -> dict:
    return gap_material.preview(db, site, payload.terms)


@router.get("/sources/{document_id}")
def source(document_id: str, db: Database, site: Site) -> dict:
    detail = curriculum.document(db, site, document_id)
    return {**detail, "reading": readings.latest(db, site, document_id), "corrections": gap_material.corrections(db, site, detail),
            "versions": curriculum.other_versions(db, site, detail)}


@router.post("/sources", status_code=201)
def stage_source(payload: SourceDraft, db: Database, site: Site) -> dict:
    document_id = knowledge.add_document(
        db, site_id=site, title=payload.title, source_kind=payload.source_kind,
        license=payload.license, attribution=payload.attribution, replaces_id=payload.replaces_id,
        chunks=[(c.locator, c.body) for c in payload.chunks], staged=True, again=payload.again,
    )
    return curriculum.document(db, site, document_id)


@router.post("/sources/batch", status_code=201)
def stage_entries(payload: Entries, db: Database, site: Site) -> list[dict]:
    entries = [(row.title.strip(), row.text.strip()) for row in payload.rows]
    ids = knowledge.add_entries(db, site_id=site, entries=entries, **payload.model_dump(exclude={"rows", "rights_confirmed"}))
    return [curriculum.document(db, site, document_id) for document_id in ids]


@router.patch("/sources/{document_id}")
def change_visibility(document_id: str, payload: Visibility, db: Database, site: Site) -> dict:
    return curriculum.change_status(db, site, document_id, **payload.model_dump())


@router.delete("/sources/{document_id}")
def remove_source(document_id: str, payload: Removal, db: Database, site: Site) -> dict:
    return {"still_under": removal.remove(db, site, document_id, payload.revision)}


@router.post("/sources/hold")
def hold_sources(payload: HoldList, db: Database, site: Site) -> dict:
    return curriculum.hold_titles(db, site, payload.titles, confirmed=payload.confirmed)


@router.post("/sources/{document_id}/readings", status_code=201)
def record_reading(document_id: str, payload: Reading, db: Database, site: Site) -> dict:
    readings.record(db, site, document_id, **payload.model_dump())
    return source(document_id, db, site)


@router.get("/readings")
def samples(db: Database, site: Site) -> list[dict]:
    return readings.summary(db, site)


@router.post("/readings/draw", status_code=201)
def draw_sample(payload: Draw, db: Database, site: Site) -> list[dict]:
    readings.draw(db, site, payload.texts)
    return readings.summary(db, site)


@router.get("/readers")
def readers(db: Database, site: Site) -> list[str]:
    return readings.readers(db, site)


@router.delete("/readers", status_code=204)
def forget_reader(payload: Reader, db: Database, site: Site) -> None:
    readings.forget_reader(db, site, payload.reader)


@router.get("/objectives")
def objectives(db: Database, site: Site) -> list[dict]:
    """One snapshot of the syllabus against the library, independent of any resident."""
    with transaction(db):
        goals = curriculum.objectives(db, site)
        for goal in goals:
            result = coverage.match(db, site, goal["terms"], limit=1)
            best = result["passages"][0]["matched"] if result["passages"] else []
            goal["status"] = result["status"]
            goal["missing"] = [word for word in result["terms"] if word not in best]
        return goals


@router.post("/objectives", status_code=201)
def add_objective(payload: Objective, db: Database, site: Site) -> dict:
    return curriculum.add_objective(db, site, title=payload.title, terms=payload.terms)


def _add_row(row: ObjectiveRow, db: sqlite3.Connection, site: str) -> dict:
    """What became of one row. A refusal gives the rule and never the row's own words."""
    try:
        add_objective(Objective(**row.model_dump()), db, site)
    except ValidationError as error:
        fault = error.errors(include_input=False, include_url=False)[0]
        return {"status": "refused", "reason": {
            "string_too_short": "Add an objective and its search terms.",
            "string_too_long": "Shorten the objective to 300 characters and its search terms to 200.",
            "string_unicode": "Remove the broken character.",
        }.get(fault["type"]) or str(fault["ctx"]["error"])}
    except ConflictError:
        return {"status": "already_there"}
    return {"status": "added"}


@router.post("/objectives/batch")
def add_objectives(payload: ObjectiveList, db: Database, site: Site) -> list[dict]:
    with transaction(db, immediate=True):
        return [{"row": number, **_add_row(row, db, site)} for number, row in enumerate(payload.rows, 1)]


@router.delete("/objectives/{objective_id}", status_code=204)
def retire_objective(objective_id: str, db: Database, site: Site) -> None:
    curriculum.retire_objective(db, site, objective_id)


@router.post("/coverage")
def check_coverage(payload: Search, db: Database, site: Site) -> dict:
    return coverage.match(db, site, payload.terms)


@router.post("/reference-check")
def check_examples(payload: ReferenceSet, db: Database, site: Site) -> dict:
    """Compare faculty examples with a single snapshot of this site's published library.

    An explicit null expects no matches, including partial matches. Return only
    positions and results in input order. Never persist the questions or scores.
    """
    def place(title: str, version: int, locator: str) -> tuple[str, int, str]:
        return knowledge.as_seen(title), version, knowledge.as_seen(locator)

    rows = []
    with transaction(db):
        for example in payload.examples:
            result = coverage.match(db, site, example.question)
            expected = example.expected
            rank = None
            if expected is not None:
                rank = next((
                    index for index, passage in enumerate(result["passages"], start=1)
                    if place(passage["title"], passage["version"], passage["locator"])
                    == place(expected.title, expected.version, expected.locator)
                ), None)
            rows.append({
                "rank": rank, "status": result["status"], "truncated": result["truncated"],
                "passed": rank is not None if expected is not None else not result["passages"],
            })
    return {"results": rows}
