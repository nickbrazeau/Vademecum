"""A director takes a text out of the library for good. No word of it stays, and it does not come back unnoticed."""

import json
import sqlite3
import time
from contextlib import closing
from datetime import UTC, date, datetime

import pytest
from hosted import (
    DRAFT,
    auth,
    make_flag,
    publish,
    read,
    ready_bundle,
    stage,
    start,
    visibility,
)
from hosted import (
    pilot as pilot_fixture,  # noqa: F401 - registers the shared pilot fixture
)
from test_deletion_leaves_nothing import everything, tables
from vademecum import recovery
from vademecum.config import Settings
from vademecum.db import COMMON_DATABASE_FILENAME, apply_migrations, common_migrations_dir, connect, prepare_common_database
from vademecum.db.migrate import discover
from vademecum.ingest import study_notes as legacy_notes
from vademecum.storage import library_imports, proposals, removal, study_notes
from vademecum.storage.sources import ConflictError

SITE = "north_internal"
# One made-up word for each place the library keeps words about a source in.
WORDS = ("quillmark", "zorvexa", "brantwick", "ploverdene", "marshwort", "tindercress", "vellumgate", "osierbeck", "sedgemoor", "hawkmoor")


@pytest.fixture
def common(pilot):
    with closing(connect(pilot.app.state.common_database_path)) as db:
        yield db


def ask(pilot, path, payload=None, actor="faculty", method="POST"):
    return pilot.request(method, "/api/director/" + path, headers=auth(actor), json=payload)


def opened(pilot, doc):
    return ask(pilot, "sources/" + doc["id"], method="GET").json()


def remove(pilot, doc, actor="faculty", **changes):
    return ask(pilot, "sources/" + doc["id"], {"revision": doc["revision"], **changes}, actor, "DELETE")


def refusal(reply):
    return reply.status_code, reply.json()["error"]["code"]


def read_by(pilot, doc, reader, verdict, note=""):
    return ask(pilot, f"sources/{doc['id']}/readings", {"reader": reader, "verdict": verdict, "note": note})


def page(body, locator="Page 1"):
    return [{"locator": locator, "body": body}]


def dispute(db, doc, body, index=0, kind="correction"):
    proposals.record(db, SITE, [{"kind": kind, "document_id": doc["id"], "chunk_index": index, "body": body}])


def waiting(pilot):
    return {item["body"]: item["id"] for item in ask(pilot, "proposals", method="GET").json()["waiting"]}


def choose(pilot, note):
    """A director puts a note on hold as a source of its own."""
    return opened(pilot, {"id": ask(pilot, "proposals/" + waiting(pilot)[note], {"action": "stage"}).json()["document_id"]})


def test_after_a_removal_no_word_of_the_text_is_left_in_any_table_or_in_the_file(pilot, common, tmp_path):
    for n in range(40):  # Enough other texts that the search index is made of several parts.
        publish(pilot, title=f"Fernhollow chapter {n}", chunks=page(f"Fernhollow {n} on allocation and masking."))
    named = {"title": "Quillmark", "attribution": "Brantwick ward"}
    first = publish(pilot, **named, chunks=page("Ploverdene hides the treatment.", "Zorvexa corner"))
    read_by(pilot, first, "Dr. Tindercress", "small_fault", "Vellumgate is misspelled")
    for note in ("Osierbeck holds now.", "Sedgemoor holds now."):
        dispute(common, first, note)
    correction = choose(pilot, "Sedgemoor holds now.")
    dispute(common, correction, "Hawkmoor holds now.")  # Beside the correction, and so on down.
    choose(pilot, "Hawkmoor holds now.")
    second = stage(pilot, **named, replaces_id=first["id"], chunks=page("Marshwort hides the treatment."))
    visibility(pilot, opened(pilot, first), "held")
    library = tmp_path / "pilot"
    assert not [word for word in WORDS if word not in everything(library)]

    assert remove(pilot, second).status_code == 200
    left = everything(library)
    assert not [word for word in WORDS if word in left] and "fernhollow" in left
    today = date.today().isoformat()
    kept = [tuple(row) for row in common.execute("SELECT document_id, site_id, length(text_hash), removed_on FROM removed_sources")]
    assert sorted(kept) == sorted((doc["id"], SITE, 64, today) for doc in (first, second))
    assert not [name for name, text in tables(library / COMMON_DATABASE_FILENAME).items()
                if name != "removed_sources" and any(doc["id"] in text for doc in (first, second, correction))]
    assert common.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not common.execute("PRAGMA foreign_key_check").fetchall()
    found = common.execute("SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'fernhollow AND masking'").fetchone()[0]
    assert found == 40  # The index still finds every other text.


def written_by_an_earlier_release(pilot, folder):
    """The same library in a file as it was before 0011, without secure_delete."""
    folder.mkdir(exist_ok=True)
    before = folder.parent / "before"
    before.mkdir()
    for migration in discover(common_migrations_dir())[:10]:
        (before / migration.path.name).write_bytes(migration.path.read_bytes())
    with closing(connect(folder / COMMON_DATABASE_FILENAME)) as old:
        old.execute("PRAGMA secure_delete = OFF")
        apply_migrations(old, before)
        old.execute("ATTACH ? AS now", (str(pilot.app.state.common_database_path),))
        for table in ("sites", "knowledge_documents", "knowledge_chunks", "knowledge_fts"):
            old.execute(f"INSERT INTO {table} SELECT * FROM now.{table}")
    return folder / COMMON_DATABASE_FILENAME


@pytest.mark.parametrize("cut_off", [False, True], ids=["first start", "first start was cut off"])
def test_a_removal_is_as_complete_in_a_library_from_before_0011(pilot, tmp_path, cut_off):
    """The first start writes the file anew, so that it holds only what its rows hold."""
    first = stage(pilot, title="Quillmark", attribution="Brantwick ward", chunks=page("Ploverdene hides the treatment."))
    for n in range(40):
        stage(pilot, title=f"Fernhollow chapter {n}", chunks=page(f"Fernhollow {n} on allocation and masking."))
    library = written_by_an_earlier_release(pilot, tmp_path / "earlier")
    assert library.read_bytes().count(b"Ploverdene") > 2  # Once each in the passage and in the index. No row leads to the others.
    if cut_off:
        with closing(connect(library)) as db:
            apply_migrations(db, common_migrations_dir())
    prepare_common_database(library)
    with closing(connect(library)) as db:
        assert removal.remove(db, SITE, first["id"], first["revision"]) == []
    left = everything(library.parent)
    assert not [word for word in ("quillmark", "brantwick", "ploverdene") if word in left] and "fernhollow" in left
    with closing(sqlite3.connect(library)) as busy:  # Once is enough. Later a command opens it while the desk writes.
        busy.execute("BEGIN IMMEDIATE")
        assert prepare_common_database(library) == []


def test_only_a_source_that_is_wholly_out_of_use_can_go(pilot, common):
    first = publish(pilot, title="Trial design")
    assert refusal(remove(pilot, first)) == (409, "in_use")
    dispute(common, first, "Masking is now called blinding.")
    correction = visibility(pilot, choose(pilot, "Masking is now called blinding."), "active")
    second = stage(pilot, title="Trial design", replaces_id=first["id"], attribution="Edition 2")
    named = remove(pilot, second).json()["error"]
    assert named["code"] == "in_use" and named["message"] == (
        f"Put on hold first: Trial design, version 1; {correction['title']}, version 1. "
        "All versions go together, with what was added beside them.")
    held = visibility(pilot, opened(pilot, first), "held")
    assert refusal(remove(pilot, second)) == (409, "in_use")  # The correction is still in use.
    visibility(pilot, correction, "held")
    assert refusal(remove(pilot, held)) == (409, "version_changed")  # The page of an earlier version does not show the later one.
    assert refusal(remove(pilot, second, revision=second["revision"] + 1)) == (409, "version_changed")
    assert remove(pilot, second, revision="1").status_code == 422 and remove(pilot, second, confirmed=True).status_code == 422

    assert tables(pilot.app.state.common_database_path)["removed_sources"] == ""
    assert remove(pilot, second).status_code == 200


def test_a_source_is_removed_only_by_a_director_of_its_site_in_the_browser(pilot, monkeypatch):
    doc = stage(pilot)
    before = tables(pilot.app.state.common_database_path)
    assert remove(pilot, doc, "learner").status_code == 403 and remove(pilot, doc, "unassigned").status_code == 403
    assert remove(pilot, doc, "other").status_code == 404
    with monkeypatch.context() as assistant:
        assistant.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
        assert refusal(remove(pilot, doc)) == (403, "browser_only")
    assert tables(pilot.app.state.common_database_path) == before
    assert remove(pilot, doc).status_code == 200 and remove(pilot, doc).status_code == 404


def from_folder(db, *parts, digest="d" * 64):
    """An import cuts a long file into parts of no more than this many passages."""
    chunks = [(f"Page {n}", part) for part in parts for n in range(library_imports.MAX_CHUNKS if len(parts) > 1 else 1)]
    return library_imports.stage(db, site=SITE, digest=digest, size=9, title="Handout", kind="note", license="institution_owned",
                                 attribution="Teaching team", rights_confirmed=True, chunks=chunks)


def named(pilot, title):
    return next(doc for doc in ask(pilot, "sources", method="GET").json() if doc["title"] == title)


def test_a_text_from_a_file_goes_like_any_other_and_a_repeat_import_does_not_bring_it_back(pilot, common, tmp_path):
    card = (b"---\nvademecum: ency_%s\ntopic: Quillmark\n---\n# Quillmark\n\n" % (b"a" * 32) +
            b"Ploverdene hides the treatment.\n\n*From Zorvexa 2019*\n")

    def note():
        return study_notes.stage(common, SITE, legacy_notes.parse(card, "Marshwort"), digest="c" * 64, size=len(card),
                                 license="institution_owned", attribution="Brantwick ward", rights_confirmed=True)

    assert note() and from_folder(common, "Vellumgate comes first.", "Osierbeck comes last.") == 2
    original = named(pilot, "Quillmark \u00b7 Marshwort")
    corrected = stage(pilot, title=original["title"], replaces_id=original["id"], chunks=page("Tindercress hides it."))
    words = [word for word in WORDS if word not in ("sedgemoor", "hawkmoor")]
    assert not [word for word in words if word not in everything(tmp_path / "pilot")]

    assert remove(pilot, corrected).status_code == 200
    first, last = (named(pilot, f"Handout \u00b7 Part {n} of 2") for n in (1, 2))
    assert remove(pilot, first).status_code == 200
    assert from_folder(common, "Vellumgate comes first.", "Osierbeck comes last.") == 0  # The rest of this file is still here.
    assert remove(pilot, last).status_code == 200
    left = everything(tmp_path / "pilot")
    assert not [word for word in words if word in left] and "d" * 64 not in left and "c" * 64 not in left
    for again in (note, lambda: from_folder(common, "Vellumgate comes first.", "Osierbeck comes last.", digest="e" * 64)):
        with pytest.raises(ConflictError, match="removed for good"):
            again()
    assert ask(pilot, "sources", method="GET").json() == []


def test_the_same_words_are_not_added_again_without_a_clear_message(pilot, common):
    text = "Call Ward 4 before you change the dose. It answers at night as well."
    assert remove(pilot, stage(pilot, title="Night calls", chunks=page(text))).status_code == 200
    today = date.today()
    # Another title, another credit, other spaces and capitals and two passages in place of one make no difference.
    parts = page("call ward 4  before you change the dose.") + page("It answers at night as well.", "Page 2")
    again = {**DRAFT, "title": "Ward 4", "attribution": "Chief residents", "chunks": parts}
    refused = ask(pilot, "sources", again)
    assert refusal(refused) == (409, "removed_source")
    assert refused.json()["error"]["message"] == (
        f"This text was removed for good on {today:%B} {today.day}, {today.year}. Read it once more before you add it again.")
    rows = [{"title": "Bias", "text": "Any slant."}, {"title": "Nights", "text": text}]
    batch = {**{key: DRAFT[key] for key in ("source_kind", "license", "attribution", "rights_confirmed")}, "rows": rows}
    assert ask(pilot, "sources/batch", batch).json()["error"]["message"] == (
        "Nothing was saved. Row 2: this text was removed for good. Add it under One source if it should come back.")
    with pytest.raises(ConflictError, match="removed for good"):
        from_folder(common, text)
    assert ask(pilot, "sources", method="GET").json() == []
    # Corrected words are another text, also under the old title. Another program decides for itself.
    assert stage(pilot, title="Night calls", chunks=page("Call Ward 5 before you change the dose."))["version"] == 1
    assert ask(pilot, "sources", again, "other").status_code == 201


def test_a_director_who_was_told_so_adds_the_same_words_again_and_nobody_else_does(pilot, common):
    """All versions of a text go together, so a director may add the words of the last one once more."""
    first = stage(pilot, title="Methods", chunks=page("Allocation comes first. Masking hides the treatment."))
    latest = {**DRAFT, "title": "Methods", "chunks": page("Masking hides the treatment.")}
    assert remove(pilot, stage(pilot, **latest, replaces_id=first["id"])).status_code == 200
    common.execute("UPDATE removed_sources SET removed_on = '2026-01-02'")
    assert " on January 2, 2026. " in ask(pilot, "sources", latest).json()["error"]["message"]
    assert ask(pilot, "sources", {**latest, "again": "yes"}).status_code == 422
    back = ask(pilot, "sources", {**latest, "again": True}).json()
    assert (back["version"], back["status"]) == (1, "held")
    assert received(pilot) == [] and visibility(pilot, back, "active") and received(pilot) == [("Methods", "Masking hides the treatment.")]
    with pytest.raises(ConflictError, match="removed for good"):
        from_folder(common, "Masking hides the treatment.")
    dispute(common, back, "Masking hides the treatment.")
    assert waiting(pilot) == {}
    # It can be removed once more. Then the later day is the one that counts.
    assert remove(pilot, visibility(pilot, opened(pilot, back), "held")).status_code == 200
    today = date.today()
    assert f" on {today:%B} {today.day}, {today.year}. " in ask(pilot, "sources", latest).json()["error"]["message"]


def test_a_stored_day_is_the_day_where_the_program_is(pilot, common, monkeypatch):
    """In an American evening the day in UTC is tomorrow, and the desk would show that."""
    monkeypatch.setenv("TZ", "East-14" if datetime.now(UTC).hour >= 12 else "West+12")
    time.tzset()
    try:
        here = date.today()
        assert here != datetime.now(UTC).date()
        doc = publish(pilot, title="Trial design", chunks=page("Masking hides the treatment."))
        dispute(common, doc, "Masking is now called blinding.")
        assert [note["created_on"] for note in ask(pilot, "proposals", method="GET").json()["waiting"]] == [here.isoformat()]
        assert remove(pilot, visibility(pilot, doc, "held")).status_code == 200
        again = ask(pilot, "sources", {**DRAFT, "chunks": page("Masking hides the treatment.")}).json()["error"]["message"]
        assert f" on {here:%B} {here.day}, {here.year}. " in again
    finally:
        monkeypatch.undo()
        time.tzset()


def test_a_removal_names_every_other_source_with_the_same_words(pilot):
    """They stay in the library, and the director would think that they are gone."""
    first = stage(pilot, title="Trial design", chunks=page("Allocation always comes before masking. It starts early."))
    second = stage(pilot, title="Trial design", replaces_id=first["id"], chunks=page("Masking hides the treatment."))
    copy = publish(pilot, title="Trial design 2", chunks=page("Masking hides the treatment."))
    replaced = publish(pilot, title="Methods", chunks=page("As a rule  allocation always comes before masking.")
                       + page("It starts early. So it should.", "Page 2"))
    methods = stage(pilot, title="Methods", replaces_id=replaced["id"], chunks=page("This page is being rewritten."))
    other = publish(pilot, title="Journal club", chunks=page("Masking hides it."))
    ask(pilot, "sources", {**DRAFT, "chunks": page("Masking hides the treatment.")}, "other")
    assert remove(pilot, second).json() == {"still_under": [
        {"document_id": methods["id"], "title": "Methods"}, {"document_id": copy["id"], "title": "Trial design 2"}]}
    # The copy can still be edited. Nothing comes back that is not there.
    credited = stage(pilot, title="Trial design 2", replaces_id=copy["id"], attribution="Edition 2", chunks=copy["chunks"])
    assert credited["version"] == 2
    back = {**DRAFT, "title": "Journal club", "replaces_id": other["id"], "chunks": copy["chunks"]}
    assert refusal(ask(pilot, "sources", back)) == (409, "removed_source")
    held = visibility(pilot, opened(pilot, copy), "held")
    assert refusal(remove(pilot, held)) == (409, "version_changed")
    assert remove(pilot, credited).json() == {"still_under": []}


def test_a_removal_names_every_other_source_with_one_of_its_sentences(pilot):
    """A sentence of the text can stand among other words elsewhere."""
    dose = "Approx. 40 mg of velotrane once a day, and\nit is taken with food"
    notice = "Copied with permission of the Fernhollow Press."  # Says nothing, and would hide the copies.
    doc = stage(pilot, title="Methods", chunks=page(f"Start it slowly. {dose}. See below. {notice}"))
    notes = publish(pilot, title="Velotrane notes", chunks=page(f"Look at the skin.\n- {dose.replace(chr(10), ' ')}\n- Stop it then."))
    for n in range(21):
        publish(pilot, title=f"Chapter {n}", chunks=page(f"Start it slowly. See below. {notice} Part {n}."))
    assert remove(pilot, doc).json() == {"still_under": [{"document_id": notes["id"], "title": "Velotrane notes"}]}


def test_a_note_with_removed_words_neither_waits_nor_holds_up_the_review(pilot, common):
    """The same correction may stand beside several sources. Once it was removed, no assistant can bring it back."""
    note, other = "Masking is now called blinding.", "Allocation is now called assignment."
    docs = [publish(pilot, title=title) for title in ("Trial design", "Journal club")]
    for doc in docs:
        dispute(common, doc, note)
    dispute(common, docs[1], other)
    beside_first = next(item for item in ask(pilot, "proposals", method="GET").json()["waiting"]
                        if item["body"] == note and item["beside"]["title"] == "Trial design")
    staged = ask(pilot, "proposals/" + beside_first["id"], {"action": "stage"}).json()["document_id"]
    assert remove(pilot, opened(pilot, {"id": staged})).status_code == 200
    assert waiting(pilot).keys() == {other}  # The source it was about stays, and so does what else was noted.
    dispute(common, docs[0], note)
    ready_bundle(pilot, make_flag(pilot), outdated=[{"handle": "E1", "note": note}])
    assert waiting(pilot).keys() == {other} and len(ask(pilot, "sources", method="GET").json()) == 2
    batch = ask(pilot, "proposals/review/start", {}).json()
    done = ask(pilot, "proposals/review", {"turn": batch["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]}).json()
    assert (done["accepted"], done["waiting"]) == (1, 0)


# Two sources can have the same outdated words, and one note corrects both.
HIDES, NOW = "Masking hides the treatment.", "Masking is now called blinding."


def received(pilot, word="masking"):
    """What a resident's assistant gets for a word."""
    return [(source["title"], source["text"]) for source in start(pilot, make_flag(pilot, word, topic=None)).json()["sources"]]


def in_library(pilot):
    return [(doc["title"], doc["version"], doc["status"]) for doc in sorted(
        ask(pilot, "sources", method="GET").json(), key=lambda doc: (doc["title"], doc["version"]))]


def accept_all(pilot):
    batch = ask(pilot, "proposals/review/start", {}).json()
    verdicts = [{"handle": proposal["handle"], "verdict": "accept"} for proposal in batch["proposals"]]
    return ask(pilot, "proposals/review", {"turn": batch["turn"], "verdicts": verdicts}).json()


def test_a_correction_that_another_source_needs_stays_and_belongs_to_that_one(pilot, common):
    first = publish(pilot, title="Quillmark", chunks=page(HIDES) + page("Zorvexa decides who gets what.", "Page 2"))
    dispute(common, first, NOW)
    needed = visibility(pilot, choose(pilot, NOW), "active")
    read_by(pilot, needed, "Dr. Brantwick", "sound")
    dispute(common, needed, "Blinding has several levels.")
    dispute(common, first, "Say blinding.")
    dispute(common, first, "Osierbeck decides now.", 1)  # About words that only this source has.
    dispute(common, first, "Ploverdene is new.", kind="addition")
    dispute(common, first, "Tindercress hides it.")
    ask(pilot, "proposals/" + waiting(pilot)["Tindercress hides it."], {"action": "dismiss"})
    stage(pilot, title="Abstracts", chunks=page(HIDES))  # On hold. The one in use comes first.
    second = publish(pilot, title="Journal club", chunks=page("Read the methods first.") + page(HIDES, "Page 2"))
    held = visibility(pilot, first, "held")
    assert received(pilot) == [("Journal club", HIDES), (needed["title"], NOW)]
    flag = make_flag(pilot)
    ready_bundle(pilot, flag)

    assert remove(pilot, held).status_code == 200  # Nobody is asked to put the correction on hold.
    renamed = "Journal club · " + needed["title"].split(" · ")[1]
    assert received(pilot) == [("Journal club", HIDES), (renamed, NOW)]
    assert [item["title"] for item in opened(pilot, second)["corrections"]["items"]] == [renamed]
    kept = ask(pilot, "proposals", method="GET").json()
    assert kept["added"][0]["beside"] == {"document_id": second["id"], "title": "Journal club", "chunk_index": 1}
    assert {note["body"]: note["beside"]["title"] for note in kept["waiting"]} == {
        "Blinding has several levels.": renamed, "Say blinding.": "Journal club"}
    assert opened(pilot, needed)["reading"]["verdict"] == "sound"
    assert read(pilot, flag) == {"status": "outdated"}  # It names the correction by the old title.
    library = pilot.app.state.common_database_path
    left = " ".join(tables(library).values()) + b" ".join(
        file.read_bytes() for file in library.parent.glob(library.name + "*")).decode("latin-1").lower()
    assert not [word for word in ("quillmark", "zorvexa", "osierbeck", "ploverdene", "tindercress") if word in left]
    assert "brantwick" in left


def test_a_correction_goes_along_where_no_other_source_would_miss_it(pilot, common):
    first = publish(pilot, title="Trial design", chunks=page(HIDES) + page("Allocation comes first.", "Page 2"))
    dispute(common, first, NOW)
    correction = choose(pilot, NOW)
    dispute(common, correction, HIDES)  # Back to the first words, in a text that goes as well.
    choose(pilot, HIDES)
    publish(pilot, title="Journal club", chunks=page("Allocation comes first."))  # The correction says nothing about these.
    replaced = publish(pilot, title="Follow-up", chunks=page(HIDES))
    publish(pilot, title="Follow-up", replaces_id=replaced["id"], chunks=page("Masking comes in several forms."))
    elsewhere = ask(pilot, "sources", {**DRAFT, "title": "Trial design", "chunks": page(HIDES)}, "other").json()
    visibility(pilot, elsewhere, "active", actor="other")
    assert remove(pilot, visibility(pilot, first, "held")).status_code == 200
    assert in_library(pilot) == [("Follow-up", 1, "superseded"), ("Follow-up", 2, "active"), ("Journal club", 1, "active")]
    assert received(pilot) == [("Follow-up", "Masking comes in several forms.")]


def test_what_a_machine_accepted_moves_to_no_text_that_no_machine_overrules(pilot, common):
    first = publish(pilot, title="Trial design", chunks=page(HIDES))
    dispute(common, first, NOW)
    assert accept_all(pilot)["accepted"] == 1
    publish(pilot, title="Clinic habits", source_kind="local", chunks=page(HIDES))
    held = visibility(pilot, first, "held")
    assert " · Correction " in remove(pilot, held).json()["error"]["message"]  # It is sent with no other text, so it would go.
    publish(pilot, title="Journal club", chunks=page(HIDES))
    assert remove(pilot, held).status_code == 200
    assert [title.rpartition(" ")[0] for title, *_ in in_library(pilot)] == [
        "Clinic habits · Local", "Journal", "Journal club · Correction"]


def test_a_correction_also_waits_for_a_source_that_is_on_hold(pilot, common):
    """Either can be activated later. A note from before 0011 does not say which section it is about, so any counts."""
    first = stage(pilot, title="Trial design", chunks=page("Allocation comes first.") + page(HIDES, "Page 2"))
    stage(pilot, title="Journal club", chunks=page(HIDES))
    dispute(common, first, NOW)
    common.execute("UPDATE source_proposals SET chunk_index = NULL")
    correction = choose(pilot, NOW)
    dispute(common, correction, "Blinding has several levels.")  # Stays with the correction, though another text has its words.
    stage(pilot, title="Glossary", chunks=page(NOW))
    assert remove(pilot, first).status_code == 200
    renamed = "Journal club · " + correction["title"].split(" · ")[1]
    assert in_library(pilot) == [("Glossary", 1, "held"), ("Journal club", 1, "held"), (renamed, 1, "held")]
    assert [note["beside"]["title"] for note in ask(pilot, "proposals", method="GET").json()["waiting"]] == [renamed]


def test_bundles_that_used_it_stay_withdrawn(pilot):
    doc = publish(pilot, title="Trial design")
    flag = make_flag(pilot)
    ready_bundle(pilot, flag)
    assert remove(pilot, visibility(pilot, doc, "held")).status_code == 200
    assert read(pilot, flag) == {"status": "outdated"}
    # Not even a corrected text under the old title brings it back.
    publish(pilot, title="Trial design", chunks=page("Compare allocation concealment with blinding."))
    assert read(pilot, flag) == {"status": "outdated"}


def test_a_sample_that_lost_a_text_says_so_and_no_longer_speaks_for_the_library(pilot, common):
    """Otherwise a director could remove the faults and draw a sound library."""
    for n in range(21):
        publish(pilot, title=f"Chapter {n}", chunks=page(f"Chapter {n} on masking."))
    drawn, = ask(pilot, "readings/draw", {"texts": 20}).json()
    assert (drawn["texts"], drawn["removed"]) == (20, 0)
    for n, text in enumerate(drawn["unread"]):
        read_by(pilot, {"id": text["document_id"]}, "Dr. Quill", "sound" if n else "serious_fault")

    def said():
        sample, = ask(pilot, "readings", method="GET").json()
        return [sample[key] for key in ("texts", "removed", "sound", "serious_fault", "at_most")]

    assert said() == [20, 0, 19, 1, 22]
    assert remove(pilot, opened(pilot, {"id": drawn["unread"][0]["document_id"]})).status_code == 200
    assert said() == [20, 1, 19, 0, None]


@pytest.fixture
def copy(tmp_path, monkeypatch):
    """The folder of a copy that is about to take the place of the records."""
    folder = tmp_path / "copy"
    folder.mkdir()
    monkeypatch.setattr(recovery, "get_settings", lambda: Settings(data_dir=folder))
    return folder


def save(common, copy):
    with closing(connect(copy / COMMON_DATABASE_FILENAME)) as target:
        common.backup(target)


def repeated(records, capsys):
    """What was removed since the copy was made is removed from the copy too. How much that was."""
    recovery.main(str(records), "20260101T000000Z")
    return json.loads(capsys.readouterr().out)


def test_a_copy_from_before_the_removal_is_put_back_without_the_text(pilot, common, tmp_path, copy, capsys):
    """In the copy it was still in use, and residents would get it again. A correction that another source needs stays there, too."""
    doc = publish(pilot, title="Quillmark", chunks=page("Ploverdene hides the treatment.") + page(HIDES, "Page 2"))
    dispute(common, doc, "Sedgemoor holds now.")
    dispute(common, doc, NOW, 1)
    choose(pilot, NOW)
    publish(pilot, title="Fernhollow", chunks=page(HIDES))
    save(common, copy)
    assert remove(pilot, visibility(pilot, doc, "held")).status_code == 200

    records = tmp_path / "pilot"
    assert repeated(records, capsys) == {"deletions": 1, "endings": 0, "holds": 0, "known": True, "shut_out": []}
    left = everything(copy)
    assert not [word for word in ("quillmark", "ploverdene", "sedgemoor") if word in left] and "fernhollow · correction" in left
    same = [tables(folder / COMMON_DATABASE_FILENAME)["removed_sources"] for folder in (records, copy)]
    assert same[0] == same[1] != ""
    assert repeated(records, capsys)["deletions"] == 0  # Once more finds nothing left to do.


def test_a_copy_from_before_anything_could_be_removed_is_put_back_without_the_text(pilot, common, tmp_path, copy, capsys):
    """Such a copy has no place yet for what stays of a removed text."""
    doc = publish(pilot, title="Quillmark", chunks=page("Ploverdene hides the treatment."))
    for n in range(20):
        publish(pilot, title=f"Fernhollow {n}")
    library = written_by_an_earlier_release(pilot, copy)
    assert "ploverdene" in everything(copy) and "removed_sources" not in tables(library)
    assert remove(pilot, visibility(pilot, doc, "held")).status_code == 200

    records = tmp_path / "pilot"
    assert repeated(records, capsys) == {"deletions": 1, "endings": 0, "holds": 0, "known": True, "shut_out": []}
    left = everything(copy)
    assert "quillmark" not in left and "ploverdene" not in left and "fernhollow" in left
    assert repeated(records, capsys)["deletions"] == 0


def test_a_copy_from_before_a_readers_name_was_removed_is_put_back_without_the_name(pilot, common, tmp_path, copy, capsys):
    doc = publish(pilot)
    for reader in ("Dr. Tindercress", "Dr. Brantwick", "Dr. Tindercress"):
        read_by(pilot, doc, reader, "small_fault", "Vellumgate is misspelled")
    save(common, copy)
    assert ask(pilot, "readers", {"reader": "Dr. Tindercress"}, method="DELETE").status_code == 204
    read_by(pilot, doc, "Dr. Osierbeck", "sound")

    records = tmp_path / "pilot"
    assert "tindercress" in everything(copy) and repeated(records, capsys)["deletions"] == 1
    left = everything(copy)
    assert "tindercress" not in left and "dr. brantwick" in left and "vellumgate" in left
    assert repeated(records, capsys)["deletions"] == 0
