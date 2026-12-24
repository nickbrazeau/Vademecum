"""Read-only inventory of program text against a public, editable topic map.

The CLI reads the local director site's eligible program passages. It never
opens a resident workspace, generates test questions or persists search data.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import unicodedata
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from vademecum.db import COMMON_DATABASE_FILENAME, transaction
from vademecum.ingest.collection import text_only
from vademecum.storage.common import content_hash

MAP = Path(__file__).resolve().parents[1] / "docs" / "curriculum-topics.tsv"
OLDER = ("elderly", "geriatric", "geriatrics", "older adult", "older adults", "older patient",
         "older patients", "older people", "nursing home", "aging", "aged 65", "65 years and older")
# Presence of a cue in the same section is a way to find material to review.
# It cannot establish that a particular task is taught, or taught correctly.
TASK_CUES = {
    "diagnosis": r"diagnos\w*|differential|presentation|presents? with|clinical features|criteria",
    "testing": r"tests?|testing|laboratory|imaging|interpret\w*|biopsy|screening|workup|sensitivity|specificity",
    "management": r"management|treat\w*|therap\w*|indication\w*|contraindicat\w*|first line|prevention|therapy",
    "risk": r"risks?|prognos\w*|mortality|survival|incidence|prevalence|outcomes?|likelihood ratio",
    "mechanism": r"mechanism\w*|pathophysiol\w*|physiology|pathogenesis|etiology|caused by|results? from",
}


def normalize(value: str) -> str:
    plain = unicodedata.normalize("NFKD", value.casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", plain))


def _groups(expression: str) -> list[tuple[str, ...]]:
    return [OLDER if part == "OLDER" else tuple(part.split("~")) for part in expression.split("+")]


@dataclass(frozen=True)
class Section:
    document: str
    index: int
    heading: str
    body: str
    words: int


def sections(db: sqlite3.Connection, site: str) -> list[Section]:
    """Check immutable source and section anchors in a single site snapshot."""
    out = []
    with transaction(db):
        rows = db.execute(
            "SELECT d.id, d.title, d.source_kind, d.license, d.attribution, d.content_hash"
            " FROM program_documents d JOIN sites s ON s.id=d.site_id"
            " WHERE d.site_id=? AND s.status='active' AND d.status='active' AND d.rights_confirmed_at IS NOT NULL",
            (site,),
        )
        eligible = {r[0] for r in db.execute(
            "SELECT c.id FROM context_passages c JOIN knowledge_documents d ON d.id=c.document_id"
            " WHERE d.site_id=?", (site,),
        )}
        for doc, title, kind, license, attribution, digest in rows:
            chunks = db.execute(
                "SELECT id,chunk_index,locator,body,content_hash FROM knowledge_chunks"
                " WHERE document_id=? ORDER BY chunk_index", (doc,),
            ).fetchall()
            if content_hash(title, kind, license, attribution, *(v for c in chunks for v in c[2:4])) != digest:
                raise ValueError("A source changed. Verify library integrity before counting it.")
            for chunk, index, locator, body, anchor in chunks:
                if chunk not in eligible:
                    continue
                if content_hash(locator, body) != anchor or not text_only(locator, body):
                    raise ValueError("A section changed. Verify library integrity before counting it.")
                # Exclude imported specialty labels from topical matches.
                heading = normalize(title.split(" · ")[0]) + " | " + normalize(locator)
                text = normalize(body)
                out.append(Section(doc, index, " " + heading + " ", " " + text + " ", len(text.split())))
    return out


def topics(path: Path = MAP) -> list[dict]:
    with path.open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    weights: dict[str, int] = {}
    seen = set()
    for row in rows:
        domain, weight = row["domain"], int(row["weight_pct"])
        if not domain or weights.setdefault(domain, weight) != weight or not 0 <= weight <= 100:
            raise ValueError("Check blueprint domain weights.")
        if not row["focus"] or int(row["page"]) < 1:
            raise ValueError("Each topic needs a family and blueprint page.")
        for expression in row["concepts"].split(";"):
            check = (domain, row["focus"], expression)
            if check in seen or not all(normalize(a) for a in re.split(r"[+~]", expression)):
                raise ValueError("Check for empty or duplicate topic expressions.")
            seen.add(check)
    if sum(weights.values()) != 100:
        raise ValueError("The exam domain weights must add to 100.")
    return rows


class Inventory:
    """Match concepts across specialties, keeping compound requirements together."""

    def __init__(self, passages: list[Section]):
        self.passages = passages
        self.postings: dict[str, set[int]] = defaultdict(set)
        self.cues: dict[str, set[int]] = {}
        for name, pattern in TASK_CUES.items():
            search = re.compile(r"\b(?:" + pattern + r")\b").search
            self.cues[name] = {i for i, p in enumerate(passages) if search(p.body)}
        for i, p in enumerate(passages):
            for term in set((p.heading + p.body).split()):
                self.postings[term].add(i)

    def classify(self, expression: str, min_words: int = 30) -> tuple[set[int], set[int]]:
        """Return focused sections and other mentions; these are planning signals only."""
        groups = [tuple(" " + normalize(a) + " " for a in aliases) for aliases in _groups(expression)]
        # Seed by the rarest word of each alternative in the first group.
        candidates = set()
        for phrase in groups[0]:
            rare = min(phrase.split(), key=lambda w: len(self.postings.get(w, ())))
            candidates.update(self.postings.get(rare, ()))
        focused, mentions = set(), set()
        for i in candidates:
            p = self.passages[i]
            if not all(any(term in p.heading or term in p.body for term in group) for group in groups):
                continue
            # Repetition alone can still be incidental. Require the primary
            # topic in a heading, all qualifiers here, and a usable text layer.
            direct = any(term in p.heading for term in groups[0])
            if direct and p.words >= min_words:
                focused.add(i)
            else:
                mentions.add(i)
        return focused, mentions

    def lookup_terms(self, expression: str, focused: set[int]) -> str:
        """Choose public map terms present together. Never export a title or source phrase."""
        if not focused:
            return ""
        remaining = focused
        chosen = []
        for index, aliases in enumerate(_groups(expression)):
            for alias in aliases:
                term = " " + normalize(alias) + " "
                hits = {i for i in remaining if term in self.passages[i].heading
                        or (index and term in self.passages[i].body)}
                if hits:
                    chosen.append(alias)
                    remaining = hits
                    break
            else:
                raise ValueError("A focused check needs all its qualifiers in one section.")
        return " ".join(chosen)

    def assess(self, *, omit: set[str] | None = None, min_words: int = 30) -> list[dict]:
        """Output public topic terms and counts only. Never include source IDs or resident information."""
        rows = []
        for item in topics():
            for expression in item["concepts"].split(";"):
                focused, mentioned = self.classify(expression, min_words)
                docs = {self.passages[i].document for i in focused}
                others = {self.passages[i].document for i in mentioned} - docs
                label = " + ".join(c.split("~")[0] if c != "OLDER" else "older adults"
                                   for c in expression.split("+"))
                row = {
                    "domain": item["domain"], "weight_pct": int(item["weight_pct"]),
                    "page": int(item["page"]), "focus": item["focus"], "topic": label,
                    "terms": " AND ".join(" / ".join(aliases) for aliases in _groups(expression)),
                    "lookup_terms": self.lookup_terms(expression, focused),
                    "focused_texts": len(docs), "other_mentions": len(others),
                    "status": "focused" if docs else "mention" if others else "not found",
                    "task_cues": [name for name, matches in self.cues.items() if matches & focused],
                }
                if omit is not None:
                    row["focused_without_review_cautions"] = len(docs - omit)
                rows.append(row)
        return rows


def _snapshot(base: Path, site: str) -> dict:
    root = base / "Library"
    if (any(path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.getuid()
            or path.stat().st_mode & 0o077 for path in (base, root))
            or not (root / ".local-director").is_file() or not (root / ".hosted-pilot").is_file()):
        raise ValueError("Use the owner-only director library after running --verify.")
    filename = root / COMMON_DATABASE_FILENAME
    if not filename.is_file() or filename.is_symlink():
        raise ValueError("Check the director library database.")
    with closing(sqlite3.connect(filename.as_uri() + "?mode=ro", uri=True)) as db, transaction(db):
        if db.execute("SELECT id,status FROM sites").fetchall() != [(site, "active")]:
            raise ValueError("Check the director site and enrollment.")
        index = Inventory(sections(db, site))
        active, held = db.execute(
            "SELECT count(*) FILTER (WHERE status='active'), count(*) FILTER (WHERE status='held')"
            " FROM program_documents WHERE site_id=?", (site,),
        ).fetchone()
    ids = {p.document for p in index.passages}
    history = base / "Clinical-review.json"
    omit = None
    if history.is_file() and not history.is_symlink():
        # A new or changed version without an entry in this specific review
        # cannot be counted as reviewed without cautions.
        old = json.loads(history.read_text(encoding="utf-8"))
        omit = ids - {row["document_id"] for row in old if row.get("minor_notes") == []
                      and row.get("decision") == "published"}
    return {
        "date": datetime.now(UTC).date().isoformat(), "active": active, "held": held,
        "documents": len(ids), "passages": len(index.passages),
        "without_cautions": len(ids - omit) if omit is not None else None,
        "topics": index.assess(omit=omit),
    }


def _write_private(path: Path, text: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8") as f:
        temp = Path(f.name)
        try:
            f.write(text)
            f.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def _review_date(base: Path) -> str | None:
    """Link a separate owner-only review only while its row numbers match this map."""
    folder = base / "Curriculum development"
    page, receipt = folder / "Review.html", folder / "Review-index.json"
    try:
        for path in (folder, page, receipt):
            stat = path.lstat()
            if path.is_symlink() or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
                return None
        if not page.is_file() or not receipt.is_file() or receipt.stat().st_size > 4096:
            return None
        index = json.loads(receipt.read_text(encoding="utf-8"))
        if index["map_sha256"] != hashlib.sha256(MAP.read_bytes()).hexdigest():
            return None
        with page.open("rb") as stream:
            if index["review_sha256"] != hashlib.file_digest(stream, "sha256").hexdigest():
                return None
        return date.fromisoformat(index["date"]).isoformat()
    except (OSError, ValueError, KeyError, TypeError):
        # A missing or out-of-date supplement must never prevent the active inventory.
        return None


def report(base: Path, site: str) -> None:
    """Write only aggregate results and local planning terms. No titles, bodies or record IDs."""
    data = _snapshot(base, site)
    data["review_date"] = _review_date(base)
    topics = data["topics"]
    csv_data = io.StringIO()
    writer = csv.DictWriter(csv_data, fieldnames=list(topics[0]), lineterminator="\n")
    writer.writeheader()
    for topic in topics:
        writer.writerow({**topic, "task_cues": ", ".join(topic["task_cues"])})
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    _write_private(base / "Curriculum-coverage.csv", csv_data.getvalue())
    _write_private(base / "Curriculum-coverage.html", template.replace("__AUDIT_DATA__", payload))
    primary = [r for r in topics if r["weight_pct"]]
    print(f"Refreshed the director HTML and CSV. {data['documents']:,} eligible documents,"
          f" {data['passages']:,} sections. Of {len(primary)} local domain checks,"
          f" {sum(bool(r['focused_texts']) for r in primary)} have a focused match.")


if __name__ == "__main__":
    from scripts.director_library import BASE, SITE
    report(BASE, SITE)
