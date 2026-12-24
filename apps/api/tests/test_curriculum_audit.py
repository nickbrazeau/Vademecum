"""The inventory uses only attributed site text and never persists source material."""

import csv
import hashlib
import json
from contextlib import closing

import pytest
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum.storage import curriculum, knowledge, membership

from scripts import curriculum_audit as audit
from scripts import director_library as library


def section(title, body, *, words=35):
    return audit.Section("synthetic", 0, " " + audit.normalize(title) + " ",
                         " " + audit.normalize(body) + " ", words)


def test_heading_strength_qualifiers_aliases_and_task_boundaries():
    items = audit.Inventory([
        section("Unrelated", "Asthma and asthma are mentioned in this text."),
        section("Asthma", "An exacerbation. Testing and diagnosis apply."),
        section("Asthma", "An exacerbation", words=29),
        section("Airways", "An exacerbation unrelated to the other passages."),
        section("Atrial fibrillation", "Treatment in older adults."),
        section("Pré-test", "Test"),
    ])
    assert items.classify("asthma") == ({1}, {0, 2})
    assert items.classify("asthma+exacerbation") == ({1}, {2})
    assert items.classify("asthma+OLDER") == (set(), set())
    assert items.classify("afib~atrial fibrillation+OLDER") == ({4}, set())
    assert items.classify("asthma", min_words=36) == (set(), {0, 1, 2})
    assert items.classify("pre test")[0] == {5}
    assert items.classify("testi") == (set(), set())
    assert items.cues["management"] == {4}
    assert items.cues["diagnosis"] == {1}
    assert items.cues["testing"] == {1, 5}


def test_worklist_selects_only_map_terms_in_one_focused_section():
    index = audit.Inventory([
        section("Asthma", "Mention of COPD in older adults."),
        section("COPD", "An exacerbation is discussed."),
        section("Unrelated", "COPD in older adults."),
    ])
    expr = "COPD~asthma+OLDER"
    assert index.lookup_terms(expr, set()) == ""
    focused, _ = index.classify(expr)
    assert index.lookup_terms(expr, focused) == "asthma older adults"
    expr = "COPD~asthma+older adults~exacerbation"
    focused, _ = index.classify(expr)
    assert index.lookup_terms(expr, focused) == "COPD exacerbation"


def test_blueprint_is_complete_and_rejects_broken_local_edits(tmp_path):
    entries = audit.topics()
    weights = {r["domain"]: int(r["weight_pct"]) for r in entries}
    assert len(weights) == 19 and sum(weights.values()) == 100
    assert weights["Cardiovascular disease"] == 14 and weights["Cross-cutting themes"] == 0
    assert len({(r["domain"], r["focus"]) for r in entries if int(r["weight_pct"])}) == 231
    assert {int(r["page"]) for r in entries} == set(range(2, 29))
    results = audit.Inventory([]).assess()
    assert sum(bool(r["weight_pct"]) for r in results) == 655
    assert sum(not r["weight_pct"] for r in results) == 39
    example = tmp_path / "invalid.tsv"
    text = audit.MAP.read_text()
    for bad in (text.replace("\t14\t", "\t13\t"), text.replace("anaphylaxis~", "~"), text + text.splitlines()[1]):
        example.write_text(bad)
        with pytest.raises(ValueError):
            audit.topics(example)


@pytest.fixture
def local(tmp_path, monkeypatch):
    base = tmp_path / "director"
    monkeypatch.setattr(library, "BASE", base)
    root = library.prepare(base)
    with closing(connect(root / COMMON_DATABASE_FILENAME)) as db:
        yield db, base


def add(db, title, site=library.SITE, *, activate=True):
    doc = knowledge.add_document(
        db, site_id=site, title=title, source_kind="review", license="institution_owned",
        chunks=[("One", "Classroom testing and risk. " * 10), ("Two", "Course exercise. " * 25)],
        attribution="Example program", staged=True,
    )
    if activate:
        curriculum.change_status(db, site, doc, status="active", revision=1)
    return doc


def test_inventory_rechecks_hashes_distinguishes_areas_and_counts_documents_once(local):
    db, _ = local
    a = add(db, "Asthma · Dermatology")
    add(db, "Archived asthma", activate=False)
    membership.create_site(db, "elsewhere", "Another site")
    add(db, "Hidden asthma", site="elsewhere")
    index = audit.Inventory(audit.sections(db, library.SITE))
    assert {s.document for s in index.passages} == {a}
    assert index.classify("dermatology") == (set(), set())
    assert index.classify("asthma one") == (set(), set())
    assert len(index.classify("asthma")[0]) == 2
    row = next(r for r in index.assess(omit={a}) if r["topic"] == "asthma")
    assert row["focused_texts"] == 1 and not row["focused_without_review_cautions"]
    assert set(row["task_cues"]) == {"risk", "testing"}
    db.execute("UPDATE knowledge_chunks SET body='Tampered' WHERE document_id=?", (a,))
    with pytest.raises(ValueError, match="source changed"):
        audit.sections(db, library.SITE)


def test_private_report_contains_aggregates_only_and_respects_local_history(local):
    db, base = local
    doc = add(db, "Unique private title with asthma")
    (base / "Clinical-review.json").write_text(json.dumps([
        {"document_id": doc, "decision": "published", "minor_notes": ["private note"]},
    ]))
    before = db.total_changes
    assert library.run(["--audit"]) == 0
    assert db.total_changes == before
    for suffix in ("csv", "html"):
        path = base / ("Curriculum-coverage." + suffix)
        assert path.stat().st_mode & 0o077 == 0
        content = path.read_text()
        for marker in ("Unique private title", "Classroom testing and risk", "private note", doc, "__AUDIT_DATA__"):
            assert marker not in content
    with (base / "Curriculum-coverage.csv").open() as stream:
        row = next(r for r in csv.DictReader(stream) if r["topic"] == "asthma")
    assert row["focused_texts"] == "1" and row["focused_without_review_cautions"] == "0"
    assert row["lookup_terms"] == "asthma"
    (base / "Clinical-review.json").unlink()
    assert audit._snapshot(base, library.SITE)["without_cautions"] is None
    with pytest.raises(ValueError, match="site"):
        audit._snapshot(base, "different")
    with pytest.raises(ValueError, match="owner-only"):
        audit._snapshot(base / "Inbox", library.SITE)


def test_optional_review_links_are_local_and_bound_to_the_topic_map(local):
    db, base = local
    directory = base / "Curriculum development"
    directory.mkdir(mode=0o700)
    page, receipt = directory / "Review.html", directory / "Review-index.json"
    assert audit._review_date(base) is None
    audit._write_private(page, "Synthetic private faculty text")
    data = {
        "date": "2026-12-22",
        "map_sha256": hashlib.sha256(audit.MAP.read_bytes()).hexdigest(),
        "review_sha256": hashlib.sha256(page.read_bytes()).hexdigest(),
    }
    audit._write_private(receipt, json.dumps(data))
    before = db.total_changes
    audit.report(base, library.SITE)
    output = (base / "Curriculum-coverage.html").read_text()
    assert '"review_date":"2026-12-22"' in output
    assert "Synthetic private faculty text" not in output and str(base) not in output
    assert db.total_changes == before
    page.chmod(0o644)
    assert audit._review_date(base) is None
    audit._write_private(page, "Changed text")
    assert audit._review_date(base) is None
    audit._write_private(page, "Synthetic private faculty text")
    audit._write_private(receipt, json.dumps({**data, "map_sha256": "different"}))
    assert audit._review_date(base) is None
    audit._write_private(receipt, "{")
    assert audit._review_date(base) is None
    receipt.unlink()
    other = base / "other.json"
    audit._write_private(other, json.dumps(data))
    receipt.symlink_to(other)
    assert audit._review_date(base) is None
