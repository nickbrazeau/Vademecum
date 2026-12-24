"""Director-only access to attributed, versioned program content."""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, UploadFile
from pydantic import (
    Field,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)

from ..db import transaction
from ..ingest import safe_display_name
from ..ingest.collection import Unavailable, extract_text, resident_text, text_only
from ..storage import coverage, curriculum, gap_material, knowledge, library_imports
from ..storage.library_imports import MAX_CHARACTERS, MAX_CHUNKS
from ..storage.sources import ConflictError
from .deps import get_common_connection, get_site_id, require_desk, require_director
from .schemas import ItemTitle, RecordId, Source, Strict, Title

router = APIRouter(prefix="/director", dependencies=[Depends(require_director), Depends(require_desk)])
Database = Annotated[sqlite3.Connection, Depends(get_common_connection)]
Site = Annotated[str, Depends(get_site_id)]
MAX_FILE_BYTES = 10 * 1024 * 1024


class Passage(Strict):
    locator: Title
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12_000)]


class SourceDraft(Strict):
    title: Title
    source_kind: Literal["guideline", "review", "note", "other"]
    license: Literal["public_domain", "open_license", "institution_owned"]
    attribution: Annotated[Source, Field(min_length=1)]
    rights_confirmed: StrictBool
    replaces_id: RecordId | None = None
    chunks: list[Passage] = Field(min_length=1, max_length=MAX_CHUNKS)

    @model_validator(mode="after")
    def validate_source(self) -> SourceDraft:
        if not self.rights_confirmed:
            raise ValueError("Confirm program rights before saving material.")
        if not text_only(self.title, self.attribution) or any(not text_only(c.locator, c.body) for c in self.chunks):
            raise ValueError("Choose a text source without slides or images.")
        if sum(len(c.body) for c in self.chunks) > MAX_CHARACTERS:
            raise ValueError("Split the source into smaller documents.")
        return self


class Visibility(Strict):
    status: Literal["active", "held"]
    revision: int = Field(ge=1, strict=True)
    review_confirmed: StrictBool = False


class Objective(Strict):
    title: ItemTitle
    terms: Title

    @field_validator("title", "terms")
    @classmethod
    def permitted_text(cls, value: str) -> str:
        if not resident_text(value):
            raise ValueError("Use a plain topic without links, slides or figures.")
        return value

    @field_validator("terms")
    @classmethod
    def searchable(cls, value: str) -> str:
        if not 1 <= len(coverage.terms(value)) <= coverage.MAX_TERMS:
            raise ValueError("Use one to twelve searchable terms.")
        return value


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
    except Unavailable:
        raise ConflictError("unsupported", "Choose complete text from a PDF, Word, Markdown or text file. No decks or images.") from None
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
    return curriculum.document(db, site, document_id)


@router.post("/sources", status_code=201)
def stage_source(payload: SourceDraft, db: Database, site: Site) -> dict:
    document_id = knowledge.add_document(
        db, site_id=site, title=payload.title, source_kind=payload.source_kind,
        license=payload.license, attribution=payload.attribution, replaces_id=payload.replaces_id,
        chunks=[(c.locator, c.body) for c in payload.chunks], staged=True,
    )
    return curriculum.document(db, site, document_id)


@router.patch("/sources/{document_id}")
def change_visibility(document_id: str, payload: Visibility, db: Database, site: Site) -> dict:
    return curriculum.change_status(db, site, document_id, **payload.model_dump())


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
    rows = []
    with transaction(db):
        for example in payload.examples:
            result = coverage.match(db, site, example.question)
            expected = example.expected
            rank = None
            if expected is not None:
                rank = next((
                    index for index, passage in enumerate(result["passages"], start=1)
                    if (passage["title"], passage["version"], passage["locator"])
                    == (expected.title, expected.version, expected.locator)
                ), None)
            rows.append({
                "rank": rank, "status": result["status"], "truncated": result["truncated"],
                "passed": rank is not None if expected is not None else not result["passages"],
            })
    return {"results": rows}
