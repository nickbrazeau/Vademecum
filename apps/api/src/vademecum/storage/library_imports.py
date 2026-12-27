"""Site-local provenance for approved folder imports. All parts commit together."""

from __future__ import annotations

import sqlite3

from ..db import transaction
from ..ingest.collection import Unavailable, text_only
from . import knowledge
from .sources import ConflictError

# Apply the same review limits as the director's editor to every part.
MAX_CHUNKS = 256
MAX_CHARACTERS = 500_000


def imported(db: sqlite3.Connection, site: str, digest: str) -> bool:
    """An exact rerun must never bring an excluded original back into the queue."""
    return db.execute(
        "SELECT 1 FROM library_imports WHERE site_id = ? AND file_hash = ?"
        " UNION ALL SELECT 1 FROM library_exclusions WHERE site_id = ? AND file_hash = ? LIMIT 1",
        (site, digest, site, digest),
    ).fetchone() is not None


def split(chunks: list[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    """Keep each locator intact. Never truncate a passage to fit a part."""
    parts: list[list[tuple[str, str]]] = [[]]
    used = 0
    for locator, text in chunks:
        if not 0 < len(locator.strip()) <= 200 or not 0 < len(text.strip()) <= 12_000:
            raise ValueError("Check the passage length and locator.")
        if len(parts[-1]) == MAX_CHUNKS or used + len(text) > MAX_CHARACTERS:
            parts.append([])
            used = 0
        parts[-1].append((locator, text))
        used += len(text)
    return parts


def stage(
    db: sqlite3.Connection, *, site: str, digest: str, size: int, title: str, kind: str,
    license: str, attribution: str, rights_confirmed: bool, chunks: list[tuple[str, str]],
) -> int:
    if not rights_confirmed or not attribution.strip() or not chunks:
        raise ValueError("Confirm the rights, attribution and passages first.")
    if kind == "lecture" or not text_only(title) or not text_only(attribution) or any(not text_only(*c) for c in chunks):
        raise Unavailable("excluded_media")
    parts = split(chunks)
    with transaction(db, immediate=True) as tx:
        if imported(tx, site, digest):
            return 0
        if not tx.execute("SELECT 1 FROM sites WHERE id = ? AND status = 'active'", (site,)).fetchone():
            raise ValueError("The program is inactive.")
        for index, group in enumerate(parts, start=1):
            suffix = f" · Part {index} of {len(parts)}" if len(parts) > 1 else ""
            label = title[:200-len(suffix)] + suffix
            if tx.execute(
                "SELECT 1 FROM knowledge_documents WHERE site_id = ? AND title = ? COLLATE NOCASE",
                (site, label),
            ).fetchone():
                raise ConflictError("title_conflict", "Check the existing title before adding a new version.")
            saved = knowledge.add_document(
                tx, site_id=site, title=label, source_kind=kind, license=license, attribution=attribution,
                chunks=group, staged=True,
            )
            tx.execute(
                "INSERT INTO library_imports (site_id, file_hash, byte_count, part, document_id)"
                " VALUES (?, ?, ?, ?, ?)", (site, digest, size, index, saved),
            )
    return len(parts)
