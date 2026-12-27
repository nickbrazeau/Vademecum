"""Synthetic local imports. These tests never resolve the operator's actual files."""

import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from vademecum.db import COMMON_DATABASE_FILENAME, applied_versions, apply_migrations, common, common_migrations_dir, connect
from vademecum.db.migrate import discover
from vademecum.ingest.collection import Entry, Unavailable, entries
from vademecum.ingest.study_notes import parse
from vademecum.storage import coverage, curriculum, library_imports, membership, readings
from vademecum.storage.sources import ConflictError

from scripts import director_library as library
from scripts import host


@pytest.fixture
def local(tmp_path, monkeypatch):
    base = tmp_path / "private"
    monkeypatch.setattr(library, "BASE", base)
    root = library.prepare(base)
    with closing(connect(root / COMMON_DATABASE_FILENAME)) as db:
        yield base / "Inbox", root, db


def stage(folder: Path, *opts):
    return library.run(["--stage", "--rights", "public_domain", "--attribution", "Fictional source",
                        "--confirm-rights", *opts, str(folder)])


def example(figure: str) -> bytes:
    return ("---\nvademecum: ency_" + "a" * 32 + "\ntopic: internal alias\n---\n"
            "# Research design\nCompare two approaches.\n\n## Allocation\nMasking example.\n"
            f"![old name](../_figures/{figure})\n*From Original manual, page 4*\n").encode()


def test_inventory_authorization_input_guards_and_resume(local, monkeypatch, capsys):
    inbox, root, db = local
    sample = inbox / "A secret name.md"
    sample.write_text("Flag a fictional research question about allocation.")
    (inbox / ".hidden.txt").write_text("hidden")
    (inbox / "bad.pdf").write_text("Not a PDF")
    (inbox / "empty.txt").touch()
    (inbox / "pointer.md").symlink_to(sample)
    (inbox / "another dir").mkdir()
    (inbox / "another dir" / "duplicate.md").write_bytes(sample.read_bytes())
    (inbox / "another dir" / "other.bin").write_bytes(b"sample")
    with monkeypatch.context() as patch:
        patch.setattr(Entry, "read", lambda *a, **kw: pytest.fail("Opened a file before approval"))
        assert library.inventory(inbox)["candidates"] == 3
        with pytest.raises(ValueError):
            library.run(["--stage", "--rights", "public_domain", "--attribution", "Example", str(inbox)])
    assert stage(inbox) == 1
    assert library.summary(db)["held"] == 1
    assert not coverage.match(db, library.SITE, "allocation")["passages"]
    assert stage(inbox) == 1
    assert library.summary(db)["originals"] == 1
    assert library.run(["--verify"]) == 0
    assert "secret name" not in capsys.readouterr().out
    assert sample.read_text().startswith("Flag a fictional")
    assert not (root / sample.name).exists()


@pytest.mark.parametrize(("option", "code"), [((), "empty"), (("--study-notes",), "not_markdown")], ids=["documents", "study notes"])
def test_the_name_of_a_skipped_file_is_in_a_list_and_not_in_the_terminal(local, capsys, option, code):
    inbox, root, _ = local
    names = root.parent / "Skipped-files.txt"
    (inbox / "Design").mkdir()
    (inbox / "Design" / "Fine.md").write_bytes(example("img_" + "f"*32 + ".jpg") if option else b"A fictional paragraph.")
    skipped = inbox / "Design" / "The editor's empty chapter.txt"
    skipped.touch()
    for _ in range(2):                                       # Each import begins a list of its own.
        assert stage(inbox, *option) == 1
        said = capsys.readouterr().out
        assert f"Item 2 skipped ({code})." in said and skipped.name not in said and said.endswith(f" {names}\n")
        assert names.read_text() == f"Item 2 ({code}): {skipped}\n"
    skipped.unlink()
    assert stage(inbox, *option) == 0 and not names.exists() and names.name not in capsys.readouterr().out
    assert f"Vademecum Director/{names.name}`" in (host.ROOT / "docs/director-library.md").read_text()


def test_file_changed_and_low_space_are_safe_to_retry(local, monkeypatch):
    inbox, _, db = local
    path = inbox / "Example.txt"
    path.write_text("A complete, original, synthetic paragraph.")
    scan = entries(inbox)
    entry = next(scan)
    path.write_text("Different content written later.")
    with pytest.raises(Unavailable, match="changed"):
        entry.read()
    scan.close()
    monkeypatch.setattr(library, "RESERVE", 10**30)
    with pytest.raises(ValueError, match="Stopped"):
        stage(inbox)
    assert library.summary(db)["documents"] == 0


@pytest.fixture
def older(tmp_path, monkeypatch):
    """A library as the version before this one left it, and the migrations of that version."""
    base, steps = tmp_path / "private", tmp_path / "older"
    monkeypatch.setattr(library, "BASE", base)
    for folder in (steps, base, base / "Library"):
        folder.mkdir(mode=0o700)
    for step in discover(common_migrations_dir())[:-1]:
        shutil.copy(step.path, steps)
    for marker in (".local-director", ".hosted-pilot"):
        (base / "Library" / marker).touch()
    with closing(connect(base / "Library" / COMMON_DATABASE_FILENAME)) as db:
        apply_migrations(db, steps)
        membership.create_site(db, library.SITE, library.LABEL)
    return base, steps


def test_before_a_new_version_changes_the_library_a_copy_is_kept_that_can_take_its_place(older, monkeypatch, capsys):
    base, steps = older
    with closing(connect(base / "Library" / COMMON_DATABASE_FILENAME)) as db:
        before = sorted(db.iterdump())
    assert library.run(["--status"]) == 0
    kept, = base.glob("Library ?*")
    said = capsys.readouterr().out
    assert "An older Vademecum folder cannot open it any more." in said and str(kept) in said
    named = re.search(r"docs/director-library\.md, (.+)\.$", said, re.MULTILINE).group(1)
    assert f"\n### {named}\n" in (host.ROOT / "docs/director-library.md").read_text()
    assert library.run(["--status"]) == 0 and "older" not in capsys.readouterr().out and [*base.glob("Library ?*")] == [kept]

    (base / "Library").rename(base / "Newer")                # As the guide says, and then with the older folder.
    kept.rename(base / "Library")
    for module in (common, library):
        monkeypatch.setattr(module, "common_migrations_dir", lambda: steps)
    assert library.run(["--verify"]) == 0 and "fits this version" not in capsys.readouterr().out
    with closing(connect(base / "Library" / COMMON_DATABASE_FILENAME)) as db:
        assert sorted(db.iterdump()) == before                # Written anew, in another order.


def test_without_room_for_that_copy_the_library_stays_as_it_is(older, monkeypatch):
    base, _ = older
    before = (base / "Library" / COMMON_DATABASE_FILENAME).read_bytes()

    def full(_):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(library, "sqlite3", SimpleNamespace(connect=full))
    with pytest.raises(sqlite3.OperationalError):
        library.run(["--status"])
    assert (base / "Library" / COMMON_DATABASE_FILENAME).read_bytes() == before and not [*base.glob("Library ?*")]


def test_an_older_library_is_sent_to_the_hosted_machine_in_the_new_form_and_stays_as_it_is(older, tmp_path):
    """docs/hosting.md says so. An older folder can go on with it."""
    original = older[0] / "Library" / COMMON_DATABASE_FILENAME
    before = original.read_bytes()
    host.hosted_library(original, tmp_path / COMMON_DATABASE_FILENAME)
    with closing(connect(tmp_path / COMMON_DATABASE_FILENAME)) as sent:
        assert len(applied_versions(sent)) == len(discover(common_migrations_dir()))
    assert original.read_bytes() == before


def test_a_library_that_a_newer_version_opened_is_left_alone(local):
    _, root, db = local
    db.execute("INSERT INTO schema_migrations SELECT max(version) + 1, 'later', 'digest', '2027-01-01' FROM schema_migrations")
    before = list(db.iterdump())
    with pytest.raises(ValueError, match="Use the folder with that version. No changes made"):
        library.run(["--verify"])
    assert list(db.iterdump()) == before


def test_atomic_multi_part_import_and_name_conflict(local):
    _, _, db = local
    options = {"site": library.SITE, "size": 9000, "title": "Workshop", "kind": "note",
               "attribution": "Test", "license": "public_domain", "rights_confirmed": True}
    chunks = [(f"Section {i}", f"Material {i}") for i in range(1, 260)]
    assert library_imports.stage(db, digest="a"*64, chunks=chunks, **options) == 2
    assert library_imports.stage(db, digest="a"*64, chunks=chunks, **options) == 0
    assert sorted(doc["passage_count"] for doc in curriculum.documents(db, library.SITE)) == [3, 256]
    with pytest.raises(ConflictError):
        library_imports.stage(db, digest="b"*64, chunks=chunks, **options)
    assert not library_imports.imported(db, library.SITE, "b"*64)
    # A collision in part two must roll back the successful first insert.
    library_imports.stage(db, digest="c"*64, chunks=chunks[:1],
                          **{**options, "title": "Seminar · Part 2 of 2"})
    with pytest.raises(ConflictError):
        library_imports.stage(db, digest="d"*64, chunks=chunks, **{**options, "title": "Seminar"})
    assert not library_imports.imported(db, library.SITE, "d"*64)
    assert library.summary(db)["documents"] == 3


def test_legacy_notes_preserve_provenance_and_keep_figures_out_of_search(local):
    inbox, root, db = local
    pictures = inbox / "_figures"
    pictures.mkdir()
    image = "img_" + "1"*32 + ".png"
    (pictures / image).write_bytes(b"not an image and must never be read")
    (pictures / ("img_" + "2"*32 + ".png")).write_bytes((pictures / image).read_bytes())
    area = inbox / "Learning methods"
    area.mkdir()
    (area / "Example.md").write_bytes(example(image))
    assert stage(inbox) == 1  # Ordinary text import must never save legacy front matter.
    assert library.summary(db)["documents"] == 0
    assert stage(inbox, "--study-notes") == stage(inbox, "--study-notes") == 0
    assert library.summary(db)["unique_figures"] == 0
    assert not (root / "study-figures").exists()
    doc, = curriculum.documents(db, library.SITE)
    assert not doc["rights_confirmed_at"]
    detail = curriculum.document(db, library.SITE, doc["id"])
    assert detail["credits"] == [{"chunk_index": 1, "paragraph": 1, "credit": "Original manual, page 4"}]
    assert "figures" not in detail and image not in str(detail)
    assert coverage.match(db, library.SITE, "masking")["status"] == "none"
    with pytest.raises(ConflictError):
        curriculum.change_status(db, library.SITE, doc["id"], status="active", revision=1)
    curriculum.change_status(db, library.SITE, doc["id"], status="active", revision=1, review_confirmed=True)
    found = coverage.match(db, library.SITE, "masking")["passages"][0]
    assert found["body"] == "Masking example." and found["locator"] == "Allocation"
    for term in ("ency_", "internal alias", "old name", "Original manual", "img_"):
        assert term not in str(found)
    assert library.verify(db, root) == 0


def test_slide_decks_and_excluded_originals_cannot_return(local, monkeypatch):
    import hashlib

    inbox, _, db = local
    (inbox / "Workshop.PPTX").write_bytes(b"never open")
    (inbox / "Photo.png").write_bytes(b"never open")
    paper = b"An archived document renamed after its retirement."
    (inbox / "Renamed.txt").write_bytes(paper)
    db.execute("INSERT INTO library_exclusions VALUES(?,?,?)",
               (library.SITE, hashlib.sha256(paper).hexdigest(), "2026-12-22"))
    assert not library_imports.imported(db, "second", hashlib.sha256(paper).hexdigest())
    monkeypatch.setattr(Entry, "passages", lambda *args: pytest.fail("Opened excluded content for extraction"))
    assert stage(inbox) == 1
    assert not curriculum.documents(db, library.SITE)


def test_legacy_image_tokens_are_discarded_without_opening_or_requiring_any_files():
    note = parse(example("img_" + "f"*32 + ".jpg"), "Methods")
    assert "_figures" not in str(note)
    with pytest.raises(Unavailable):
        parse(example("../../../outside.png"), "Methods")
    with pytest.raises(Unavailable):
        parse(b"# Plain text", "Methods")


def test_imported_documents_survive_a_desk_restart_without_reusing_credentials(local):
    inbox, root, db = local
    (inbox / "Article.md").write_text("A test paragraph about comparing control groups.")
    assert stage(inbox) == 0
    old = None
    for _ in range(2):
        with library.desk(root) as (host, user):
            if old is not None:
                assert user.passphrase != old
                assert host.store.authenticate(handle=user.handle, passphrase=old) is None
            old = user.passphrase
            with host.desk(user) as client:
                assert client.get("/api/director/sources").json()[0]["status"] == "held"
                assert client.get("/api/flags").status_code == 403
                assert client.get("/api/pilot/review-topics").status_code == 403
                assert client.get("/api/learning-plan").status_code == 403
    assert library.summary(db)["documents"] == 1


def test_detects_powerpoint_exports_and_disguised_packages_before_text_extraction():
    import io
    import zipfile

    from pypdf import PdfWriter
    from vademecum.ingest.collection import _check_pdf, extract_text

    def pdf(width, height, **properties):
        stream = io.BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=width, height=height)
        writer.add_metadata({"/" + k: value for k, value in properties.items()})
        writer.write(stream)
        return stream.getvalue()

    _check_pdf(pdf(612, 792, Title="Clinical presentation and assessment"))
    for payload in (pdf(960, 540), pdf(800, 600), pdf(612, 792, Creator="Keynote"),
                    pdf(612, 792, Producer="Microsoft PowerPoint"), pdf(612, 792, Title="Deck.pptx")):
        with pytest.raises(Unavailable, match="presentation_pdf"):
            extract_text("handout.pdf", payload)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("ppt/presentation.xml", "<presentation/>")
    for name in ("handout.docx", "notes.pdf", "slides.pptx", "lecture.md"):
        with pytest.raises(Unavailable):
            extract_text(name, stream.getvalue())


def test_director_verification_rejects_metadata_drift_and_legacy_media(local):
    inbox, root, db = local
    (inbox / "Example.txt").write_text("A fictional educational handout.")
    assert stage(inbox) == 0
    assert library.verify(db, root) == 0
    db.execute("UPDATE knowledge_documents SET attribution='Changed'")
    assert library.verify(db, root) == 1
    db.execute("UPDATE knowledge_documents SET attribution='Fictional source'")
    assert library.verify(db, root) == 0
    (root / "study-figures").mkdir()
    assert library.verify(db, root) == 1
    with pytest.raises(ValueError, match="recovery copy that does"), library.desk(root):
        pytest.fail("Started a director desk with legacy media")


def test_what_faculty_read_goes_along_when_the_library_is_sent_to_the_hosted_machine(local, tmp_path):
    inbox, root, db = local
    (inbox / "Example.txt").write_text("A complete, original, synthetic paragraph.")
    assert stage(inbox) == 0
    doc, = curriculum.documents(db, library.SITE)
    curriculum.change_status(db, library.SITE, doc["id"], status="active", revision=doc["revision"])
    readings.draw(db, library.SITE, 20)
    readings.record(db, library.SITE, doc["id"], reader="Dr. Quill", verdict="sound", note="")
    copy = tmp_path / COMMON_DATABASE_FILENAME
    assert host.hosted_library(root / COMMON_DATABASE_FILENAME, copy)["active"] == 1
    with closing(connect(copy)) as hosted:
        assert readings.latest(hosted, library.SITE, doc["id"])["reader"] == "Dr. Quill"
        assert readings.summary(hosted, library.SITE) == readings.summary(db, library.SITE) != []
