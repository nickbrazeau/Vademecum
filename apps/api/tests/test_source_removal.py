"""A director takes a text out of the library for good. No word of it stays, and it does not come back unnoticed."""

import json
from contextlib import closing
from datetime import UTC, datetime

import pytest
from hosted import (
    DRAFT,
    auth,
    make_flag,
    publish,
    read,
    ready_bundle,
    stage,
    visibility,
)
from hosted import (
    pilot as pilot_fixture,  # noqa: F401 - registers the shared pilot fixture
)
from test_deletion_leaves_nothing import everything, tables
from vademecum import recovery
from vademecum.config import Settings
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum.storage import library_imports, proposals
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


def dispute(db, doc, body):
    proposals.record(db, SITE, [{"kind": "correction", "document_id": doc["id"], "chunk_index": 0, "body": body}])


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

    assert remove(pilot, second).status_code == 204
    left = everything(library)
    assert not [word for word in WORDS if word in left] and "fernhollow" in left
    today = datetime.now(UTC).date().isoformat()
    kept = [tuple(row) for row in common.execute("SELECT document_id, site_id, length(text_hash), removed_on FROM removed_sources")]
    assert sorted(kept) == sorted((doc["id"], SITE, 64, today) for doc in (first, second))
    assert not [name for name, text in tables(library / COMMON_DATABASE_FILENAME).items()
                if name != "removed_sources" and any(doc["id"] in text for doc in (first, second, correction))]
    assert common.execute("PRAGMA integrity_check").fetchone()[0] == "ok" and not common.execute("PRAGMA foreign_key_check").fetchall()
    found = common.execute("SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'fernhollow AND masking'").fetchone()[0]
    assert found == 40  # The index still finds every other text.


def test_only_a_source_that_is_wholly_out_of_use_and_came_from_no_file_can_go(pilot, common):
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

    library_imports.stage(common, site=SITE, digest="d" * 64, size=9, title="Handout", kind="note", license="institution_owned",
                          attribution="Teaching team", rights_confirmed=True, chunks=[("Page 1", "From a file.")])
    imported = next(doc for doc in ask(pilot, "sources", method="GET").json() if doc["title"] == "Handout")
    before = tables(pilot.app.state.common_database_path)
    assert refusal(remove(pilot, imported)) == (409, "imported_source")
    # Nor a version that was typed over it later.
    typed = stage(pilot, title="Handout", replaces_id=imported["id"], chunks=page("Typed on the desk."))
    assert "The person who runs the server can remove both." in remove(pilot, typed).json()["error"]["message"]
    assert tables(pilot.app.state.common_database_path)["removed_sources"] == before["removed_sources"] == ""
    assert opened(pilot, imported)["chunks"] == [{"locator": "Page 1", "body": "From a file."}]
    assert remove(pilot, second).status_code == 204


def test_a_source_is_removed_only_by_a_director_of_its_site_in_the_browser(pilot, monkeypatch):
    doc = stage(pilot)
    before = tables(pilot.app.state.common_database_path)
    assert remove(pilot, doc, "learner").status_code == 403 and remove(pilot, doc, "unassigned").status_code == 403
    assert remove(pilot, doc, "other").status_code == 404
    with monkeypatch.context() as assistant:
        assistant.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
        assert refusal(remove(pilot, doc)) == (403, "browser_only")
    assert tables(pilot.app.state.common_database_path) == before
    assert remove(pilot, doc).status_code == 204 and remove(pilot, doc).status_code == 404


def test_the_same_words_are_not_added_again_without_a_clear_message(pilot, common):
    text = "Call Ward 4 before you change the dose. It answers at night as well."
    assert remove(pilot, stage(pilot, title="Night calls", chunks=page(text))).status_code == 204
    today = datetime.now(UTC)
    # Another title, another credit, other spaces and capitals and two passages in place of one make no difference.
    parts = page("call ward 4  before you change the dose.") + page("It answers at night as well.", "Page 2")
    again = {**DRAFT, "title": "Ward 4", "attribution": "Chief residents", "chunks": parts}
    refused = ask(pilot, "sources", again)
    assert refusal(refused) == (409, "removed_source")
    assert refused.json()["error"]["message"] == (
        f"This text was removed for good on {today:%B} {today.day}, {today.year}. It can only be added again in other words.")
    rows = [{"title": "Bias", "text": "Any slant."}, {"title": "Nights", "text": text}]
    batch = {**{key: DRAFT[key] for key in ("source_kind", "license", "attribution", "rights_confirmed")}, "rows": rows}
    assert ask(pilot, "sources/batch", batch).json()["error"]["message"] == "Nothing was saved. Row 2: this text was removed for good."
    with pytest.raises(ConflictError, match="removed for good"):  # Nor from a folder.
        library_imports.stage(common, site=SITE, digest="d" * 64, size=9, title="Calls", kind="note", license="institution_owned",
                              attribution="Teaching team", rights_confirmed=True, chunks=[("Page 1", text)])
    assert ask(pilot, "sources", method="GET").json() == []
    # Corrected words are another text, also under the old title. Another program decides for itself.
    assert stage(pilot, title="Night calls", chunks=page("Call Ward 5 before you change the dose."))["version"] == 1
    assert ask(pilot, "sources", again, "other").status_code == 201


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
    assert remove(pilot, opened(pilot, {"id": staged})).status_code == 204
    assert waiting(pilot).keys() == {other}  # The source it was about stays, and so does what else was noted.
    dispute(common, docs[0], note)
    ready_bundle(pilot, make_flag(pilot), outdated=[{"handle": "E1", "note": note}])
    assert waiting(pilot).keys() == {other} and len(ask(pilot, "sources", method="GET").json()) == 2
    batch = ask(pilot, "proposals/review/start", {}).json()
    done = ask(pilot, "proposals/review", {"turn": batch["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]}).json()
    assert (done["accepted"], done["waiting"]) == (1, 0)


def test_bundles_that_used_it_stay_withdrawn(pilot):
    doc = publish(pilot, title="Trial design")
    flag = make_flag(pilot)
    ready_bundle(pilot, flag)
    assert remove(pilot, visibility(pilot, doc, "held")).status_code == 204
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
    assert remove(pilot, opened(pilot, {"id": drawn["unread"][0]["document_id"]})).status_code == 204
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
    """In the copy it was still in use, and residents would get it again."""
    doc = publish(pilot, title="Quillmark", chunks=page("Ploverdene hides the treatment."))
    dispute(common, doc, "Sedgemoor holds now.")
    publish(pilot, title="Fernhollow")
    save(common, copy)
    assert remove(pilot, visibility(pilot, doc, "held")).status_code == 204

    records = tmp_path / "pilot"
    assert repeated(records, capsys) == {"deletions": 1, "endings": 0, "holds": 0, "known": True, "shut_out": []}
    left = everything(copy)
    assert not [word for word in ("quillmark", "ploverdene", "sedgemoor") if word in left] and "fernhollow" in left
    same = [tables(folder / COMMON_DATABASE_FILENAME)["removed_sources"] for folder in (records, copy)]
    assert same[0] == same[1] != ""
    assert repeated(records, capsys)["deletions"] == 0  # Once more finds nothing left to do.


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
