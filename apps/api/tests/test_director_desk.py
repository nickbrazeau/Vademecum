"""What a director does with the program library on the desk, and what stays closed to everyone else."""

import json
import logging
import unicodedata
from contextlib import closing

import pytest
from hosted import (  # noqa: F401
    DRAFT,
    answer,
    auth,
    check,
    make_flag,
    pilot,
    publish,
    read,
    ready_bundle,
    stage,
    start,
    submit,
    visibility,
)
from test_deletion_leaves_nothing import everything, tables
from vademecum.db import connect
from vademecum.storage import coverage, curriculum, knowledge, proposals, readings
from vademecum.storage.common import RESULT_BYTES, NotFoundError, wire
from vademecum.storage.sources import ConflictError


@pytest.fixture()
def common(pilot):
    with closing(connect(pilot.app.state.common_database_path)) as db:
        yield db


def ask(pilot, path, payload, actor="faculty", method="POST"):
    return pilot.request(method, "/api/director/" + path, headers=auth(actor), json=payload)


def library(pilot, actor="faculty"):
    """Every source of a site by title, as its director sees it."""
    return {doc["title"]: doc for doc in pilot.get("/api/director/sources", headers=auth(actor)).json()}


def spelled_apart(title):
    """The same title with each accent as a character of its own, as a Mac has it in file names."""
    return unicodedata.normalize("NFD", title)


# --- a list of titles to hold ---------------------------------------------------


def hold(pilot, titles, actor="faculty", **confirmed):
    return ask(pilot, "sources/hold", {"titles": titles, **confirmed}, actor)


def test_a_list_of_titles_is_counted_first_and_held_only_on_a_yes(pilot):
    for title in ("Trial Design", "Masking", "Follow-up"):
        publish(pilot, title=title)
    stage(pilot, title="Randomization")
    second = stage(pilot, title="Masking", replaces_id=library(pilot)["Masking"]["id"], attribution="Teaching team, edition 2")
    before = library(pilot)
    titles = ["  trial DESIGN ", "Masking", "masking", "Randomization", "Withdrawn chapter", "Follow"]
    counted = {"held": 2, "already_held": 1, "not_found": ["Withdrawn chapter", "Follow"]}
    assert hold(pilot, titles).json() == counted
    assert library(pilot) == before  # Counting changes nothing.
    assert hold(pilot, titles, confirmed=True).json() == counted
    after = pilot.get("/api/director/sources", headers=auth("faculty")).json()
    assert {(doc["title"], doc["version"]): (doc["status"], doc["revision"]) for doc in after} == {
        ("Trial Design", 1): ("held", 3), ("Masking", 1): ("held", 3), ("Masking", 2): ("held", 1),
        ("Randomization", 1): ("held", 1), ("Follow-up", 1): ("active", 2),
    }
    assert hold(pilot, titles, confirmed=True).json() == {**counted, "held": 0, "already_held": 3}
    # A held source goes back into use one at a time, after someone looked at it.
    assert visibility(pilot, second, "active")["status"] == "active"


def test_a_list_finds_a_title_that_looks_the_same(pilot):
    for title in ("Ménière disease", spelled_apart("Sjögren syndrome"), "Heart failure"):
        publish(pilot, title=title)
    titles = [spelled_apart("MÉNIÈRE disease"), "Sjögren syndrome", "Heart\u00a0 failure", spelled_apart("Ménière")]
    assert hold(pilot, titles).json() == {"held": 3, "already_held": 0, "not_found": titles[3:]}


def test_a_list_withdraws_the_bundles_built_on_it_like_a_single_hold(pilot):
    publish(pilot, title="Trial design")
    flag = make_flag(pilot, "allocation concealment", topic=None)
    ready_bundle(pilot, flag)
    hold(pilot, ["Trial design"])
    assert read(pilot, flag)["status"] == "ready"
    hold(pilot, ["Trial design"], confirmed=True)
    assert read(pilot, flag) == {"status": "outdated"}


def test_a_list_is_held_only_by_a_director_in_the_browser_and_only_at_that_site(pilot, monkeypatch):
    publish(pilot, title="Trial design")
    assert hold(pilot, ["Trial design"], actor="other", confirmed=True).json() == {
        "held": 0, "already_held": 0, "not_found": ["Trial design"]}
    assert hold(pilot, ["Trial design"], actor="learner", confirmed=True).status_code == 403
    with monkeypatch.context() as assistant:
        assistant.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
        assert hold(pilot, ["Trial design"], confirmed=True).status_code == 403
    for payload in ({"titles": []}, {"titles": ["x" * 201]}, {"titles": ["x"] * 5001}, {"titles": ["x"], "status": "active"},
                    {"titles": ["x"], "confirmed": "yes"}):
        reply = ask(pilot, "sources/hold", payload)
        assert reply.status_code == 422 and "xxx" not in reply.text
    assert library(pilot)["Trial design"]["status"] == "active"


def fill(db, count, site="north_internal"):
    """Many active sources at once, straight into the database."""
    db.execute("BEGIN")
    db.executemany(
        "INSERT INTO knowledge_documents (id, site_id, title, source_kind, license, content_hash, created_at, updated_at,"
        " attribution, rights_confirmed_at) VALUES (?, ?, ?, 'note', 'public_domain', ?, '2026', '2026', 'Fictional', '2026')",
        [(f"doc_{n}", site, f"Chapter {n}", f"hash {n}") for n in range(count)])
    db.executemany(
        "INSERT INTO knowledge_chunks (id, document_id, chunk_index, locator, body, content_hash, created_at)"
        " VALUES (?, ?, 0, 'Page 1', 'Text', 'h', '2026')", [(f"chn_{n}", f"doc_{n}") for n in range(count)])
    db.execute("COMMIT")


def test_a_long_list_reads_the_library_once(pilot, common):
    fill(common, 4000)
    titles = [f"CHAPTER {n}" for n in range(2000)] + ["Withdrawn chapter"]
    statements = []
    common.set_trace_callback(statements.append)
    assert curriculum.hold_titles(common, "north_internal", titles, confirmed=True)["held"] == 2000
    common.set_trace_callback(None)
    assert sum(statement.lstrip().startswith("SELECT") for statement in statements) == 1
    # Each source is then held by its own id, which is a lookup and no scan.
    assert "USING INDEX" in str([tuple(row) for row in common.execute(f"EXPLAIN QUERY PLAN {curriculum._SET_STATUS}", ("held", "", "", ""))])
    assert common.execute("SELECT count(*) FROM knowledge_documents WHERE status = 'held'").fetchone()[0] == 2000


# --- how this program does something ----------------------------------------------


def test_local_practice_is_a_teaching_note_whose_title_says_so_once(pilot):
    first = stage(pilot, title="Trial design", source_kind="local")
    assert (first["title"], first["source_kind"], first["version"]) == ("Trial design · Local practice", "note", 1)
    second = stage(pilot, title="Trial design", source_kind="local", replaces_id=first["id"], attribution="Teaching team, edition 2")
    third = stage(pilot, title=second["title"], source_kind="local", replaces_id=second["id"], attribution="Teaching team, edition 3")
    assert [(doc["title"], doc["version"]) for doc in (second, third)] == [(first["title"], 2), (first["title"], 3)]
    # The general article of that name is a source of its own, and cannot become the local one.
    general = stage(pilot, title="Trial design")
    assert general["version"] == 1
    moved = ask(pilot, "sources", {**DRAFT, "title": "Trial design", "source_kind": "local", "replaces_id": general["id"]})
    assert moved.json()["error"]["code"] == "version_changed"
    assert stage(pilot, title="x" * 183, source_kind="local")["title"] == "x" * 183 + " · Local practice"
    assert ask(pilot, "sources", {**DRAFT, "title": "y" * 184, "source_kind": "local"}).status_code == 422


def test_the_assistant_and_the_resident_see_that_a_text_is_local(pilot):
    """The title is all that goes with a text, so it says so. Whose text it is stays in the library."""
    publish(pilot, title="Trial design")
    publish(pilot, title="Trial design", source_kind="local", attribution="Ward 4 team",
            chunks=[{"locator": "Entry", "body": "Our trial design seminar meets on Mondays."}])
    flag = make_flag(pilot, "trial design", topic=None)
    pending = ready_bundle(pilot, flag)
    assert [source["title"] for source in pending["sources"]] == ["Trial design · Local practice", "Trial design"]
    assert "Ward 4 team" not in str(pending)
    assert read(pilot, flag)["explanation"][0]["source"] == "Trial design · Local practice"


# --- the place a note disputes ----------------------------------------------------


NOTE = "Masking of the assessors is now called blinding."


def sections(*bodies):
    return [{"locator": f"Page {n}", "body": body} for n, body in enumerate(bodies, 1)]


def dispute(db, doc, index, body=NOTE):
    proposals.record(db, "north_internal", [{"kind": "correction", "document_id": doc["id"], "chunk_index": index, "body": body}])


def material(pilot, actor="faculty"):
    return ask(pilot, "proposals", None, actor, "GET").json()


def beside(db):
    """What the second assistant reads with the first waiting note, and the whole result."""
    batch = proposals.start_review(db, "north_internal")
    return batch["proposals"][0]["beside"], batch


def test_a_note_leads_the_director_and_the_second_assistant_to_the_section_it_disputes(pilot):
    first, second, third = "Randomization balances the groups.", "Masking hides the treatment.", "Follow-up lasts a year."
    doc = publish(pilot, title="Trial design", chunks=sections(first, second, third))
    pending = ready_bundle(pilot, make_flag(pilot, "masking", topic=None), outdated=[{"handle": "E1", "note": NOTE}])
    assert [source["text"] for source in pending["sources"]] == [second]
    place = {"document_id": doc["id"], "title": "Trial design", "chunk_index": 1}
    assert [item["beside"] for item in material(pilot)["waiting"]] == [place]
    batch = ask(pilot, "proposals/review/start", {}).json()
    assert batch["proposals"][0]["beside"]["text"] == f"{second}\n\n{first}\n\n{third}"
    assert not any(word in str(batch) for word in (doc["id"], "chunk_index", "Page 2", "Teaching team"))
    ask(pilot, "proposals/review", {"turn": batch["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]})
    assert [item["beside"] for item in material(pilot)["added"]] == [place]


def test_a_long_source_is_cut_at_a_word_after_the_disputed_section_and_says_so(pilot, common):
    bodies = [f"Section {n} on masking. " + "One more sentence about trials. " * 150 for n in range(1, 6)]
    dispute(common, publish(pilot, title="Trial design", chunks=sections(*bodies)), 3)
    text = beside(common)[0]["text"]
    kept, sign, nothing = text.partition("\n\nThis source goes on.")
    whole = "\n\n".join(body.strip() for body in [bodies[3], *bodies[:3], bodies[4]])
    assert sign and not nothing and 11_900 < len(text) <= 12_000
    assert whole.startswith(kept) and whole[len(kept)].isspace()


def test_a_note_from_before_sections_were_kept_comes_with_its_source_in_order(pilot, common):
    doc = publish(pilot, title="Trial design", chunks=sections("Randomization first.", "Masking second."))
    dispute(common, doc, None)
    assert beside(common)[0]["text"] == "Randomization first.\n\nMasking second."
    waiting, = proposals.listing(common, "north_internal")["waiting"]
    assert waiting["beside"] == {"document_id": doc["id"], "title": "Trial design", "chunk_index": None}


def test_a_note_is_judged_beside_the_text_in_use_now_and_never_without_one(pilot, common):
    """A director rewrites a text as soon as they see it is out of date. The note about the old one still waits."""
    first = publish(pilot, title="Trial design")
    dispute(common, first, 0)
    second = publish(pilot, title="Trial design", replaces_id=first["id"], chunks=sections(NOTE))
    assert beside(common)[0] == {"title": "Trial design", "text": NOTE, "already_added": []}
    # An answer from an assistant that read what stood there before is not taken.
    accept = lambda batch: ask(
        pilot, "proposals/review", {"turn": batch["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]}).json()["error"]["message"]
    batch = beside(common)[1]
    third = publish(pilot, title="Trial design", replaces_id=second["id"], chunks=sections(NOTE, "Follow-up lasts a year."))
    assert accept(batch) == "The queue changed. Start the review again."
    read_with, batch = beside(common)
    assert read_with["text"] == f"{NOTE}\n\nFollow-up lasts a year."
    visibility(pilot, third, "held")
    assert accept(batch) == "The queue changed. Start the review again." and material(pilot)["added"] == []
    # Nothing stands beside it any more, so a person decides.
    assert ask(pilot, "proposals/review/start", {}).json() == {"status": "empty", "waiting_for_the_director": 1}
    assert [(item["body"], item["unsure"]) for item in material(pilot)["waiting"]] == [(NOTE, 1)]


def test_a_batch_with_long_sources_is_no_longer_than_what_the_assistant_sees(pilot, common):
    """A Greek letter takes two bytes, and the limit is one of bytes."""
    doc = publish(pilot, title="Trial design", chunks=sections("Η τυφλοποίηση κρύβει τη θεραπεία. " * 340))
    for n in range(3):
        dispute(common, doc, 0, f"{NOTE} Reason {n}.")
    for expected in (2, 1):  # The third note does not fit, so it waits for the next batch.
        read_with, batch = beside(common)
        assert len(batch["proposals"]) == expected and wire(batch) <= RESULT_BYTES
        assert read_with["text"].endswith(" goes on.") and "\ufffd" not in read_with["text"]
        proposals.submit_review(common, "north_internal", batch["turn"], [
            {"handle": item["handle"], "verdict": "unsure", "reason": ""} for item in batch["proposals"]])


def test_what_a_director_staged_stays_listed_and_its_credit_is_true_on_hold_and_in_use(pilot, common):
    doc = publish(pilot, title="Trial design")
    for text in (NOTE, "Masking is out of use."):
        dispute(common, doc, 0, text)
    choose = lambda action: ask(  # The latest one that waits.
        pilot, "proposals/" + material(pilot)["waiting"][0]["id"], {"action": action}).json()["document_id"]
    staged, nothing = choose("stage"), choose("dismiss")
    listed = material(pilot)
    assert nothing is None and listed["counts"] == {"waiting": 0, "added": 1, "rejected": 0}
    assert [(item["document_id"], item["status"], item["source_status"]) for item in listed["added"]] == [(staged, "staged", "held")]
    held = ask(pilot, "sources/" + staged, None, method="GET").json()
    used = visibility(pilot, held, "active")
    assert held["attribution"] == used["attribution"] == (
        "Machine written from a resident study bundle and chosen by a program director. Not reviewed by faculty.")
    assert material(pilot)["added"][0]["source_status"] == "active"
    assert material(pilot, "other") == {"waiting": [], "added": [], "counts": {"waiting": 0, "added": 0, "rejected": 0}}


# --- what faculty read --------------------------------------------------------------


READER = "Dr. Quill"


def judge(pilot, doc, verdict="sound", note="", actor="faculty", reader=READER):
    """A person read the source and says what was found."""
    return ask(pilot, f"sources/{doc['id']}/readings", {"reader": reader, "verdict": verdict, "note": note}, actor)


def reading(pilot, doc):
    return ask(pilot, "sources/" + doc["id"], None, method="GET").json()["reading"]


def draw(pilot, texts=20, actor="faculty"):
    return ask(pilot, "readings/draw", {"texts": texts}, actor)


def samples(pilot, actor="faculty"):
    return ask(pilot, "readings", None, actor, "GET").json()


def test_a_reading_belongs_to_one_exact_text_and_the_latest_one_counts(pilot):
    first = publish(pilot, title="Trial design")
    assert reading(pilot, first) is None
    told = judge(pilot, first, "small_fault", " Page 4 says days instead of weeks. ")
    assert told.status_code == 201 and told.json()["status"] == "active"
    kept = told.json()["reading"]
    assert kept.pop("read_at")[:4].isdigit()
    assert kept == {"reader": READER, "verdict": "small_fault", "note": "Page 4 says days instead of weeks."}
    # A new version is another text. It can be read before it is put to use.
    second = stage(pilot, title="Trial design", replaces_id=first["id"], attribution="Teaching team, edition 2")
    assert reading(pilot, second) is None
    assert judge(pilot, second).json()["reading"]["verdict"] == "sound"
    assert reading(pilot, first)["verdict"] == "small_fault"
    judge(pilot, first, reader="Dr. Ink")
    assert (reading(pilot, first)["verdict"], reading(pilot, first)["reader"]) == ("sound", "Dr. Ink")


def test_a_serious_fault_takes_the_source_out_of_use_in_the_same_step(pilot, common, monkeypatch):
    doc = publish(pilot, title="Trial design")
    flag = make_flag(pilot, "allocation concealment", topic=None)
    ready_bundle(pilot, flag)
    judge(pilot, doc, "small_fault")
    assert read(pilot, flag)["status"] == "ready"

    def changed(*_, **__):
        raise ConflictError("version_changed", "The source changed.")

    with monkeypatch.context() as meanwhile:
        meanwhile.setattr(curriculum, "change_status", changed)
        assert judge(pilot, doc, "serious_fault").status_code == 409
    assert reading(pilot, doc)["verdict"] == "small_fault"  # All of it or nothing.
    held = judge(pilot, doc, "serious_fault").json()
    assert (held["status"], held["revision"], held["eligible"]) == ("held", doc["revision"] + 1, [])
    assert read(pilot, flag) == {"status": "outdated"}
    assert judge(pilot, doc, "serious_fault").json()["revision"] == held["revision"]  # It is on hold already.


def test_a_sample_is_drawn_by_chance_among_texts_in_use_and_every_sample_stays_listed(pilot, common):
    stage(pilot, title="On hold")
    assert draw(pilot).json()["error"]["message"] == "No source is in use yet, so there is nothing to draw from."
    fill(common, 60)
    assert draw(pilot, 10).status_code == 422 and samples(pilot) == []
    first, = draw(pilot, 50).json()
    assert (first["asked"], first["texts"], len({text["document_id"] for text in first["unread"]})) == (50, 50, 50)
    assert all(text["title"].startswith("Chapter ") for text in first["unread"])
    second, kept = draw(pilot, 20).json()
    third, *_ = draw(pilot, 20).json()
    assert kept == first and len(samples(pilot)) == 3
    assert third["unread"] != second["unread"]  # Equal by chance less than once in 10 ** 15.
    rest = draw(pilot, 100).json()[0]
    assert (rest["asked"], rest["texts"]) == (100, 60)  # There are no more in use.


def test_a_sample_speaks_for_the_library_only_when_every_text_was_read(pilot, common):
    fill(common, 21)
    for n, text in enumerate(draw(pilot).json()[0]["unread"]):
        assert samples(pilot)[0]["at_most"] is None
        judge(pilot, {"id": text["document_id"]}, "sound" if n else "serious_fault")
    assert samples(pilot)[0]["at_most"] == 22


def test_a_wrong_reading_is_corrected_by_another_and_a_sample_counts_the_latest(pilot, common):
    fill(common, 21)
    texts = draw(pilot).json()[0]["unread"]
    for text in texts:
        judge(pilot, {"id": text["document_id"]})
    counts = lambda: [samples(pilot)[0][key] for key in ("sound", "serious_fault", "at_most")]  # noqa: E731
    assert counts() == [20, 0, 14]
    judge(pilot, {"id": texts[0]["document_id"]}, "serious_fault")
    assert counts() == [19, 1, 22]
    judge(pilot, {"id": texts[0]["document_id"]})
    assert counts() == [20, 0, 14]


def test_a_sample_of_every_text_in_use_leaves_nothing_to_estimate(pilot, common):
    """Also when there were exactly as many as asked for. What is added later is no part of it."""
    fill(common, 20)
    for text in draw(pilot).json()[0]["unread"]:
        judge(pilot, {"id": text["document_id"]})
    publish(pilot, title="Trial design")
    assert (samples(pilot)[0]["sound"], samples(pilot)[0]["at_most"]) == (20, None)


def test_one_reading_answers_every_sample_that_waits_for_the_text(pilot, common):
    fill(common, 3)
    draw(pilot)
    for text, verdict in zip(draw(pilot).json()[0]["unread"], ("sound", "serious_fault", "small_fault")):
        judge(pilot, {"id": text["document_id"]}, verdict)
    for sample in samples(pilot):
        assert (sample["sound"], sample["small_fault"], sample["serious_fault"], sample["unread"]) == (1, 1, 1, [])
        assert sample["at_most"] is None  # All three in use were read, so nothing is left to estimate.
    assert common.execute("SELECT count(*) FROM source_readings").fetchone()[0] == 6  # Nothing is kept twice.
    # A later sample asks for a reading again. What is found then counts in the earlier ones as well.
    later = draw(pilot).json()[0]
    assert later["texts"] == len(later["unread"]) == 2  # The one with the serious fault is on hold.
    judge(pilot, {"id": later["unread"][0]["document_id"]}, "serious_fault")
    now, *earlier = samples(pilot)
    assert (now["serious_fault"], len(now["unread"]), now["at_most"]) == (1, 1, None)
    assert [sample["serious_fault"] for sample in earlier] == [2, 2]


def test_a_drawn_text_can_still_be_read_after_a_new_version_took_its_place(pilot):
    first = publish(pilot, title="Trial design")
    draw(pilot)
    second = visibility(pilot, stage(pilot, title="Trial design", replaces_id=first["id"], attribution="Edition 2"), "active")
    judge(pilot, second, "serious_fault")
    assert samples(pilot)[0]["unread"] == [{"document_id": first["id"], "title": "Trial design"}]
    judge(pilot, first)
    assert (samples(pilot)[0]["sound"], samples(pilot)[0]["unread"]) == (1, [])
    assert reading(pilot, second)["verdict"] == "serious_fault"


def test_a_serious_fault_also_takes_the_same_text_out_of_use_under_a_later_version(pilot):
    first = publish(pilot, title="Trial design")
    draw(pilot)
    second = publish(pilot, title="Trial design", replaces_id=first["id"], attribution="Edition 2")
    again = publish(pilot, title="Trial design", replaces_id=second["id"])
    assert judge(pilot, first, "serious_fault").json()["status"] == "superseded"
    now = ask(pilot, "sources/" + again["id"], None, method="GET").json()
    assert (now["status"], now["reading"]["verdict"]) == ("held", "serious_fault")


def test_a_serious_fault_follows_the_words_to_a_version_with_another_credit_and_leaves_other_words_in_use(pilot):
    first = publish(pilot, title="Trial design")
    draw(pilot)
    second = publish(pilot, title="Trial design", replaces_id=first["id"], attribution="Edition 2")
    flag = make_flag(pilot, "allocation concealment", topic=None)
    ready_bundle(pilot, flag)
    judge(pilot, {"id": samples(pilot)[0]["unread"][0]["document_id"]}, "serious_fault")  # The sample leads to the first one.
    assert opened(pilot, second).json()["status"] == "held" and read(pilot, flag) == {"status": "outdated"}
    publish(pilot, title="Trial design", replaces_id=second["id"], chunks=sections(NOTE))
    judge(pilot, first, "serious_fault")
    in_use = [doc["version"] for doc in ask(pilot, "sources", None, method="GET").json() if doc["status"] == "active"]
    assert in_use == [3]


@pytest.mark.parametrize(("faults", "texts", "at_most"), [
    (0, 100, 3), (1, 100, 5), (5, 100, 11), (0, 50, 6), (1, 50, 10), (0, 20, 14), (1, 20, 22), (20, 20, 100),
])
def test_the_bound_is_the_exact_binomial_one(faults, texts, at_most):
    """One-sided, 95 percent, rounded up. These were worked out separately."""
    assert readings._at_most(faults, texts) == at_most


def test_readings_belong_to_the_directors_of_one_site_in_the_browser(pilot, monkeypatch):
    doc = publish(pilot, title="Trial design")
    draw(pilot)
    calls = [(f"sources/{doc['id']}/readings", {"reader": READER, "verdict": "sound"}, "POST"),
             ("readings/draw", {"texts": 20}, "POST"), ("readings", None, "GET")]
    for path, payload, method in calls:
        assert ask(pilot, path, payload, "learner", method).status_code == 403
        with monkeypatch.context() as assistant:
            assistant.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
            assert ask(pilot, path, payload, method=method).status_code == 403
    assert judge(pilot, doc, actor="other").status_code == 404
    assert samples(pilot, "other") == [] and draw(pilot, actor="other").status_code == 409
    assert reading(pilot, doc) is None and len(samples(pilot)) == 1
    # The other program has the very same text. The refused reading above left nothing there, and what its faculty finds stays there.
    twin = ask(pilot, "sources", {**DRAFT, "title": "Trial design"}, "other").json()
    assert ask(pilot, "sources/" + twin["id"], None, "other", "GET").json()["reading"] is None
    assert judge(pilot, twin, "serious_fault", actor="other").json()["reading"]["verdict"] == "serious_fault"
    assert reading(pilot, doc) is None and len(samples(pilot)[0]["unread"]) == 1
    judge(pilot, doc)
    judge(pilot, twin, "small_fault", actor="other")
    assert reading(pilot, doc)["verdict"] == "sound" and samples(pilot)[0]["sound"] == 1


def test_a_readers_name_reaches_no_resident_no_assistant_and_no_log(pilot, caplog):
    doc = publish(pilot, title="Trial design")
    flag = make_flag(pilot, "masking", topic=None)
    with caplog.at_level(logging.DEBUG):
        judge(pilot, doc, "small_fault", note="Quill asks for a newer edition.")
        for payload in ({"reader": "Quill\nInk", "verdict": "sound"}, {"reader": "Quill" * 21, "verdict": "sound"},
                        {"reader": " ", "verdict": "sound"}, {"reader": "Quill", "verdict": "Quill"}, {"reader": "Quill"},
                        {"reader": "Quill", "verdict": "sound", "note": "Quill" * 101}):
            refused = ask(pilot, f"sources/{doc['id']}/readings", payload)
            assert refused.status_code == 422 and "Quill" not in refused.text
        told = [ready_bundle(pilot, flag, outdated=[{"handle": "E1", "note": NOTE}]), read(pilot, flag),
                *(pilot.get(path, headers=auth("learner")).json() for path in ("/api/flags", "/api/pilot/gaps?page=0", "/api/workspace/export")),
                ask(pilot, "proposals/review/start", {}).json()]
    assert told[-1]["status"] == "ready_to_review" and "Quill" not in str(told)
    assert "http_request" in caplog.text and "Quill" not in caplog.text


def names(pilot, actor="faculty"):
    return ask(pilot, "readers", None, actor, "GET").json()


def forget(pilot, name, actor="faculty"):
    return ask(pilot, "readers", {"reader": name}, actor, "DELETE")


def test_a_name_goes_from_every_reading_and_from_the_file_and_what_was_found_stays_and_counts(pilot, common, tmp_path):
    docs = three_texts(pilot)
    assert names(pilot) == [] and draw(pilot).status_code == 201
    judge(pilot, docs[0], "small_fault", "Page 4 says days.", reader="Dr. Tindercress")
    judge(pilot, docs[1], reader="dr. tindercress")
    judge(pilot, docs[2], reader="Dr. Osierbeck")  # Corrected below, so this name stands on no page.
    for n in range(40):  # Enough that the readings fill several pages of the file.
        judge(pilot, docs[2], "small_fault", "Brantwick " * n, reader="Dr. Ploverdene" if n % 2 else "Dr. Tindercress")
    before = [reading(pilot, doc) for doc in docs]
    sample, library = samples(pilot), tmp_path / "pilot"
    assert names(pilot) == ["Dr. Osierbeck", "Dr. Ploverdene", "Dr. Tindercress"] and "tindercress" in everything(library)

    for name in ("Dr. Osierbeck", " Dr. Tindercress "):
        assert forget(pilot, name).status_code == 204
    left = everything(library)
    assert "tindercress" not in left and "osierbeck" not in left and "ploverdene" in left and "brantwick" in left
    assert [reading(pilot, doc) for doc in docs] == [{**before[0], "reader": ""}, {**before[1], "reader": ""}, before[2]]
    assert samples(pilot) == sample and (sample[0]["sound"], sample[0]["small_fault"]) == (1, 2)
    assert names(pilot) == ["Dr. Ploverdene"]
    judge(pilot, docs[0], reader="Dr. Ink")  # Such a reading is corrected like any other.
    assert reading(pilot, docs[0])["reader"] == "Dr. Ink"


def test_a_note_about_a_text_found_sound_still_waits_for_the_director_once_the_readers_name_is_gone(pilot, common):
    doc = publish(pilot, title="Trial design")
    judge(pilot, doc)
    forget(pilot, READER)
    dispute(common, doc, 0)
    assert left(pilot) == ({NOTE}, set())


def test_a_readers_name_is_removed_only_by_a_director_of_its_site_in_the_browser(pilot, monkeypatch, caplog):
    doc = publish(pilot, title="Trial design")
    judge(pilot, doc)
    twin = ask(pilot, "sources", {**DRAFT, "title": "Trial design"}, "other").json()
    before = tables(pilot.app.state.common_database_path)
    with caplog.at_level(logging.DEBUG):
        for actor in ("learner", "unassigned"):
            assert forget(pilot, READER, actor).status_code == ask(pilot, "readers", None, actor, "GET").status_code == 403
        with monkeypatch.context() as assistant:
            assistant.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
            assert forget(pilot, READER).status_code == ask(pilot, "readers", None, method="GET").status_code == 403
        assert names(pilot, "other") == [] and forget(pilot, READER, "other").status_code == 404
        for name, refusal in (("Quill", 404), (" ", 422), ("Quill\nInk", 422), ("Quill" * 21, 422)):
            refused = forget(pilot, name)
            assert refused.status_code == refusal and "Quill" not in refused.text
        assert tables(pilot.app.state.common_database_path) == before
        # The same person may read for two programs. Each of them decides for itself.
        judge(pilot, twin, actor="other")
        assert forget(pilot, READER, "other").status_code == 204
    assert names(pilot, "other") == [] and names(pilot) == [READER] and reading(pilot, doc)["reader"] == READER
    assert "http_request" in caplog.text and "Quill" not in caplog.text


def bundle_quoting(pilot, flag, *titles):
    """What a resident reads in a new bundle with a line from each of these texts and two lines that quote nothing."""
    pending = start(pilot, flag).json()
    sent = {source["title"]: source for source in pending["sources"]}
    lines = [{"text": f"A line from {title}.", "basis": "source", "handle": sent[title]["handle"], "quote": sent[title]["text"]}
             for title in titles]
    submit(pilot, flag, answer(pending, explanation=[*lines, *[{"text": "A line of its own.", "basis": "new"}] * 2]))
    assert check(pilot, flag).json() == {"status": "ready"}
    return read(pilot, flag)


def three_texts(pilot):
    return [publish(pilot, title=title, chunks=sections(f"{title} speaks of masking."))
            for title in ("Trial design", "Follow-up", "Cohorts")]


def test_a_resident_learns_how_many_of_the_quoted_texts_faculty_read_and_nothing_else_about_it(pilot):
    first, second, third = three_texts(pilot)
    flag = make_flag(pilot, "masking", topic=None)
    unread = bundle_quoting(pilot, flag, "Trial design", "Trial design", "Follow-up")
    assert unread["read_by_faculty"] == 0
    judge(pilot, third)  # It was sent, and no line quotes it.
    assert read(pilot, flag) == unread
    for verdict in ("small_fault", "sound"):  # The text is read once or twice. It is one text.
        judge(pilot, first, verdict, "Page 4 is hard to read.")
        assert read(pilot, flag) == {**unread, "read_by_faculty": 1}
    judge(pilot, second)
    assert read(pilot, flag) == {**unread, "read_by_faculty": 2}
    pilot.post(flag + "/clear", headers=auth("learner"), json={})
    assert read(pilot, flag)["read_by_faculty"] == 2
    assert bundle_quoting(pilot, make_flag(pilot, "masking", topic=None))["read_by_faculty"] == 0


def test_only_a_reading_of_the_very_text_at_this_program_is_told_and_none_that_found_a_serious_fault(pilot):
    first, second, _ = three_texts(pilot)
    twin = ask(pilot, "sources", {**DRAFT, "title": "Trial design", "chunks": sections("Trial design speaks of masking.")}, "other").json()
    judge(pilot, twin, actor="other")
    judge(pilot, second)
    flag = make_flag(pilot, "masking", topic=None)
    assert bundle_quoting(pilot, flag, "Trial design", "Follow-up")["read_by_faculty"] == 1
    # A new version is another text, and nobody has read it yet.
    later = publish(pilot, title="Follow-up", replaces_id=second["id"], chunks=sections("Follow-up speaks of masking in a year."))
    assert read(pilot, flag)["status"] == "outdated"
    assert bundle_quoting(pilot, flag, "Trial design", "Follow-up")["read_by_faculty"] == 0
    judge(pilot, later)
    assert read(pilot, flag)["read_by_faculty"] == 1
    judge(pilot, first, "serious_fault")
    visibility(pilot, opened(pilot, first).json(), "active")  # The director uses it all the same.
    assert bundle_quoting(pilot, flag, "Trial design", "Follow-up")["read_by_faculty"] == 1


# --- what no machine overrules --------------------------------------------------------


OTHER_NOTE = "Masking of the assessors is out of use."


def left(pilot):
    """The waiting notes that are the director's own, and those the second assistant is given."""
    waiting = material(pilot)["waiting"]
    batch = ask(pilot, "proposals/review/start", {}).json()
    return {item["body"] for item in waiting if item["unsure"]}, {item["text"] for item in batch.get("proposals", ())}


def test_a_note_about_local_practice_waits_for_the_director_from_the_start(pilot):
    publish(pilot, title="Trial design", source_kind="local")
    ready_bundle(pilot, make_flag(pilot, "masking", topic=None), outdated=[{"handle": "E1", "note": NOTE}])
    assert left(pilot) == ({NOTE}, set()) and material(pilot)["counts"]["waiting"] == 1
    # The general article of that name can still be corrected.
    publish(pilot, title="Trial design", chunks=sections("The general article on allocation."))
    ready_bundle(pilot, make_flag(pilot, "general article", topic=None), outdated=[{"handle": "E1", "note": OTHER_NOTE}])
    assert left(pilot) == ({NOTE}, {OTHER_NOTE}) and material(pilot)["counts"]["waiting"] == 2
    batch = ask(pilot, "proposals/review/start", {}).json()
    done = ask(pilot, "proposals/review", {"turn": batch["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]}).json()
    assert (done["waiting"], done["totals"]["waiting_for_the_director"]) == (0, 1)
    waiting, = material(pilot)["waiting"]
    assert ask(pilot, "proposals/" + waiting["id"], {"action": "stage"}).json()["status"] == "staged"


def test_a_director_and_no_resident_learns_how_many_notes_wait_and_nothing_else_about_them(pilot, common):
    def profile(actor):
        return pilot.get("/api/pilot/access", headers=auth(actor)).json()

    assert profile("faculty")["waiting"] == 0
    doc = publish(pilot, title="Trial design")
    dispute(common, publish(pilot, title="Night calls", source_kind="local", chunks=sections("Call Ward 4.")), 0)
    dispute(common, doc, 0)
    dispute(common, doc, 0, OTHER_NOTE)
    assert left(pilot) == ({NOTE}, {NOTE, OTHER_NOTE})  # One is left for the director. The others are not judged yet.
    faculty = profile("faculty")
    assert faculty["waiting"] == 3 and profile("other")["waiting"] == 0
    assert faculty.keys() - profile("learner").keys() == {"waiting"}
    first, second, _ = material(pilot)["waiting"]
    for item, action in ((first, "stage"), (second, "dismiss")):
        ask(pilot, "proposals/" + item["id"], {"action": action})
    assert profile("faculty")["waiting"] == material(pilot)["counts"]["waiting"] == 1  # The desk loads the list again if they differ.


def test_a_note_about_a_text_found_sound_waits_for_the_director_whether_it_came_before_or_after(pilot, common):
    doc = publish(pilot, title="Trial design")
    dispute(common, doc, 0)
    judge(pilot, doc, "small_fault")
    assert left(pilot) == (set(), {NOTE})  # This may be the very fault.
    open_turn = ask(pilot, "proposals/review/start", {}).json()["turn"]
    judge(pilot, doc)
    late = ask(pilot, "proposals/review", {"turn": open_turn, "verdicts": [{"handle": "P1", "verdict": "accept"}]})
    assert late.json()["error"]["code"] == "material_changed" and material(pilot)["added"] == []
    dispute(common, doc, 0, OTHER_NOTE)
    assert left(pilot) == ({NOTE, OTHER_NOTE}, set())
    # A statement from an earlier version of this program disputes nothing.
    proposals.record(common, "north_internal", [{"kind": "addition", "document_id": doc["id"], "body": "Masking has several levels."}])
    assert left(pilot) == ({NOTE, OTHER_NOTE}, {"Masking has several levels."})


def test_a_new_version_starts_unread_and_once_found_sound_no_note_about_an_earlier_one_overrules_it(pilot, common):
    first = publish(pilot, title="Trial design")
    judge(pilot, first)
    second = stage(pilot, title="Trial design", replaces_id=first["id"], attribution="Edition 2")
    visibility(pilot, second, "active")
    dispute(common, second, 0)
    assert left(pilot) == (set(), {NOTE})
    third = stage(pilot, title="Trial design", replaces_id=second["id"], chunks=sections("Compare masking with blinding."))
    judge(pilot, third)  # Read on hold, and put to use afterwards.
    visibility(pilot, third, "active")
    assert left(pilot) == ({NOTE}, set())


def test_a_note_waits_for_the_director_also_when_its_text_was_replaced_and_found_sound_after_that(pilot, common):
    first = publish(pilot, title="Trial design")
    dispute(common, first, 0)
    publish(pilot, title="Trial design", replaces_id=first["id"], chunks=sections("Compare masking with blinding."))
    assert left(pilot) == (set(), {NOTE})
    judge(pilot, first)
    assert left(pilot) == ({NOTE}, set())


def test_going_back_to_a_text_that_was_found_sound_protects_it_again(pilot, common):
    first = publish(pilot, title="Trial design")
    judge(pilot, first)
    second = publish(pilot, title="Trial design", replaces_id=first["id"], attribution="Edition 2")
    dispute(common, second, 0)
    open_turn = ask(pilot, "proposals/review/start", {}).json()["turn"]
    publish(pilot, title="Trial design", replaces_id=second["id"])
    late = ask(pilot, "proposals/review", {"turn": open_turn, "verdicts": [{"handle": "P1", "verdict": "accept"}]})
    assert late.json()["error"]["code"] == "material_changed" and material(pilot)["added"] == []
    assert ask(pilot, "proposals/review/start", {}).json() == {"status": "empty", "waiting_for_the_director": 1}


KIT = "The ward kit holds two pens of epinephrine."
ONE_PEN = "National guidance recommends one pen in each kit."


def settle(pilot, kind):
    """A text that no machine overrules: local practice, or a note that faculty found sound."""
    doc = publish(pilot, title="Ward kit", source_kind=kind, chunks=sections("The ward kit hangs beside the door.", KIT))
    if kind == "note":
        judge(pilot, doc)
    return doc


@pytest.mark.parametrize("kind", ["local", "note"])
def test_a_note_about_the_same_words_in_another_source_waits_for_the_director(pilot, common, kind):
    """An ordinary text becomes local practice by entering it again. A correction to the first copy would follow it there."""
    general = publish(pilot, title="Kits", chunks=sections(KIT, "Each kit is checked every month."))
    dispute(common, general, 0, ONE_PEN)
    dispute(common, publish(pilot, title="Kits elsewhere", chunks=sections("Elsewhere a kit holds one pen.")), 0, OTHER_NOTE)
    assert left(pilot) == (set(), {ONE_PEN, OTHER_NOTE})
    first = settle(pilot, kind)
    ask(pilot, "proposals/review/start", {})
    assert left(pilot) == ({ONE_PEN}, {OTHER_NOTE})
    # Once the settled text says something else, its old words are ordinary again.
    publish(pilot, title=first["title"], source_kind=kind, replaces_id=first["id"], chunks=sections("The ward kit holds four pens."))
    dispute(common, general, 0, NOTE)
    assert left(pilot) == ({ONE_PEN}, {OTHER_NOTE, NOTE})


def choose(pilot, note):
    """The director puts a note to use."""
    waiting, = (item for item in material(pilot)["waiting"] if item["body"] == note)
    added = ask(pilot, "proposals/" + waiting["id"], {"action": "stage"}).json()["document_id"]
    return visibility(pilot, ask(pilot, "sources/" + added, None, method="GET").json(), "active")


@pytest.mark.parametrize("kind", ["local", "note"])
def test_no_machine_overrules_the_correction_that_the_director_chose_for_a_settled_text(pilot, common, kind):
    """Its title does not say what it was added beside."""
    june, august = "The ward kit holds four pens since June.", "The ward kit holds six pens since August."
    dispute(common, settle(pilot, kind), 1, june)
    chosen = choose(pilot, june)
    assert chosen["title"].startswith("Ward kit · Correction ")
    dispute(common, chosen, 0, ONE_PEN)
    assert left(pilot) == ({ONE_PEN}, set())
    # Nor what the director makes of it later: other words under the same title, or a correction to the correction.
    reworded = publish(pilot, title=chosen["title"], replaces_id=chosen["id"], chunks=sections("The ward kit holds five pens."))
    dispute(common, reworded, 0, august)
    dispute(common, choose(pilot, august), 0, NOTE)
    assert left(pilot) == ({ONE_PEN, NOTE}, set())


def test_what_the_director_chose_for_an_ordinary_text_can_still_be_corrected(pilot, common):
    dispute(common, publish(pilot, title="Trial design"), 0)
    dispute(common, choose(pilot, NOTE), 0, OTHER_NOTE)
    assert left(pilot) == (set(), {OTHER_NOTE})


def test_a_text_at_another_program_settles_nothing_here(pilot, common):
    doc = publish(pilot, title="Trial design")
    twin = ask(pilot, "sources", {**DRAFT, "title": "Trial design"}, "other").json()
    judge(pilot, twin, actor="other")
    ask(pilot, "sources", {**DRAFT, "title": "Ward trials", "source_kind": "local"}, "other")
    dispute(common, doc, 0)
    assert left(pilot) == (set(), {NOTE})


# --- what goes with a text --------------------------------------------------------------


HIDES = "Masking hides the treatment."


def opened(pilot, doc, actor="faculty"):
    return ask(pilot, "sources/" + doc["id"], None, actor, "GET")


def goes_along(pilot, doc, actor="faculty"):
    """The corrections that the page of a source names."""
    return [item["body"] for item in opened(pilot, doc, actor).json()["corrections"]["items"]]


def received(pilot, word="masking"):
    """What a resident's assistant gets for a word."""
    return [source["text"] for source in start(pilot, make_flag(pilot, word, topic=None)).json()["sources"]]


def test_the_page_of_a_source_lists_each_correction_that_is_sent_with_it(pilot, common):
    doc = publish(pilot, title="Trial design", chunks=sections(HIDES))
    dispute(common, doc, 0)
    assert opened(pilot, doc).json()["corrections"] == {"instead": False, "items": [], "sent_with": []}  # A note that waits is not sent.
    chosen = choose(pilot, NOTE)
    listed = {"document_id": chosen["id"], "title": chosen["title"], "body": NOTE, "also": [],
              "decided_on": material(pilot)["added"][0]["decided_on"]}
    assert opened(pilot, doc).json()["corrections"] == {"instead": False, "items": [listed], "sent_with": []}
    assert received(pilot) == [HIDES, NOTE]
    visibility(pilot, chosen, "held")
    assert goes_along(pilot, doc) == [] and received(pilot) == [HIDES]


def test_a_new_version_says_before_it_is_used_what_will_still_be_sent_with_it(pilot, common):
    first = publish(pilot, title="Trial design", chunks=sections(HIDES))
    dispute(common, first, 0)
    choose(pilot, NOTE)
    second = stage(pilot, title="Trial design", replaces_id=first["id"], chunks=sections("Masking is also called blinding."))
    assert goes_along(pilot, first) == goes_along(pilot, second) == [NOTE]
    third = stage(pilot, title="Trial design", replaces_id=second["id"], chunks=sections("Masking comes in several forms."))
    assert goes_along(pilot, third) == [NOTE] and goes_along(pilot, second) == []  # An earlier draft cannot be activated.
    visibility(pilot, third, "active")
    assert received(pilot) == ["Masking comes in several forms.", NOTE]
    assert goes_along(pilot, third) == [NOTE] and goes_along(pilot, first) == []


def test_a_correction_names_every_source_it_is_sent_with_because_a_hold_takes_it_from_all(pilot, common):
    """A new version may settle the point in one source. Another with the same outdated words still needs the correction."""
    def named(doc, actor="faculty"):
        page = opened(pilot, doc, actor).json()["corrections"]
        return [item["also"] for item in page["items"]], page["sent_with"]

    first = publish(pilot, title="Trial design", chunks=sections(HIDES))
    dispute(common, first, 0)
    chosen = choose(pilot, NOTE)
    assert named(first) == ([[]], []) and named(chosen) == ([], ["Trial design"])
    club = publish(pilot, title="Journal club", chunks=sections("Read the methods first.", HIDES))
    draft = stage(pilot, title="Follow-up", chunks=sections(HIDES))  # On hold it is not sent.
    second = stage(pilot, title="Trial design", replaces_id=first["id"], chunks=sections("Masking is also called blinding."))
    assert named(first) == named(second) == ([["Journal club"]], []) and named(club) == ([["Trial design"]], [])
    assert named(draft) == ([["Journal club", "Trial design"]], [])
    assert named(chosen) == ([], ["Journal club", "Trial design"])
    visibility(pilot, chosen, "held")  # Its page still names them, before it is used again.
    assert named(chosen) == ([], ["Journal club", "Trial design"]) and named(club) == ([], [])
    visibility(pilot, opened(pilot, chosen).json(), "active")
    dispute(common, chosen, 0, OTHER_NOTE)
    later = choose(pilot, OTHER_NOTE)  # It takes the place of the first one, which goes to nobody any more.
    assert named(chosen) == ([["Journal club", "Trial design"]], []) and named(later) == ([], ["Journal club", "Trial design"])
    twin = ask(pilot, "sources", {**DRAFT, "title": "Trial design", "chunks": sections(HIDES)}, "other").json()
    assert named(twin, "other") == ([], [])


def test_a_source_on_hold_lists_no_corrections_of_another_one(pilot, common):
    docs = []
    for title, note in (("Trial design", NOTE), ("Follow-up", OTHER_NOTE)):
        docs.append(publish(pilot, title=title, chunks=sections(f"All about {title}.")))
        dispute(common, docs[-1], 0, note)
        choose(pilot, note)
    for doc in docs:
        visibility(pilot, doc, "held")
    assert [goes_along(pilot, doc) for doc in docs] == [[NOTE], [OTHER_NOTE]]


def test_a_correction_that_was_corrected_itself_gives_way_on_every_page(pilot, common):
    doc = publish(pilot, title="Trial design", chunks=sections(HIDES))
    dispute(common, doc, 0)
    first = choose(pilot, NOTE)
    dispute(common, first, 0, OTHER_NOTE)
    second = choose(pilot, OTHER_NOTE)
    assert received(pilot) == [HIDES, OTHER_NOTE] and goes_along(pilot, doc) == goes_along(pilot, first) == [OTHER_NOTE]
    assert [opened(pilot, one).json()["corrections"]["instead"] for one in (doc, first)] == [False, True]
    dispute(common, second, 0, NOTE)  # Back to the first words. No text is listed as sent instead of itself.
    third = choose(pilot, NOTE)
    assert [item["document_id"] for item in opened(pilot, doc).json()["corrections"]["items"]] == [third["id"]]
    assert goes_along(pilot, first) == [NOTE] and goes_along(pilot, third) == []


def test_the_page_follows_the_same_words_to_another_title_as_a_build_does(pilot, common):
    dispute(common, publish(pilot, title="Kits", chunks=sections(KIT)), 0, ONE_PEN)
    turn = ask(pilot, "proposals/review/start", {}).json()["turn"]
    ask(pilot, "proposals/review", {"turn": turn, "verdicts": [{"handle": "P1", "verdict": "accept"}]})
    copy = publish(pilot, title="Kits elsewhere", chunks=sections("Each kit is checked every month.", KIT))
    assert goes_along(pilot, copy) == [ONE_PEN]
    assert goes_along(pilot, settle(pilot, "local")) == []  # No machine overrules it.
    twin = ask(pilot, "sources", {**DRAFT, "title": "Kits", "chunks": sections(KIT)}, "other").json()
    assert goes_along(pilot, twin, "other") == []
    assert opened(pilot, copy, "other").status_code == 404 and opened(pilot, copy, "learner").status_code == 403


def test_the_page_of_a_version_names_the_others_that_are_in_use_or_on_hold(pilot):
    others = lambda doc: [  # noqa: E731
        (one["version"], one["status"], one["same_words"], one["document_id"]) for one in opened(pilot, doc).json()["versions"]]
    first = publish(pilot, title="Trial design")
    publish(pilot, title="Trial design extended")
    assert others(first) == []
    credit = stage(pilot, title="trial design", replaces_id=first["id"], attribution="Teaching team, edition 2")
    assert others(first) == [(2, "held", True, credit["id"])] and others(credit) == [(1, "active", True, first["id"])]
    # An older version cannot come back into use, so its page has to lead to the one that can.
    held = visibility(pilot, first, "held")
    assert visibility(pilot, held, "active", expected=409)["error"]["code"] == "source_held"
    visibility(pilot, credit, "active")
    text = stage(pilot, title="Trial design", replaces_id=credit["id"], chunks=sections(NOTE))
    assert others(first) == [(3, "held", False, text["id"]), (2, "active", True, credit["id"])]
    visibility(pilot, text, "active")
    assert others(first) == others(credit) == [(3, "active", False, text["id"])] and others(text) == []


# --- the same text sent again, because the answer to the first time was lost ---------------


def test_a_text_that_is_sent_again_opens_what_it_saved_and_another_one_hears_that_the_title_is_taken(pilot):
    def refused(**changes):
        reply = ask(pilot, "sources", {**DRAFT, "title": "Trial design", **changes})
        return reply.status_code, reply.json()["error"]["code"], reply.json()["error"]["message"]

    first = stage(pilot, title="Trial design")
    assert stage(pilot, title="Trial design") == first
    taken = (409, "title_taken", "This title is in the library already. Open that source and choose “New version” there, or use another title here.")
    assert refused(title="trial DESIGN", attribution="Edition 2") == taken
    changed = {"replaces_id": first["id"], "attribution": "Edition 2"}
    second = stage(pilot, title="Trial design", **changed)
    assert second["version"] == 2 and stage(pilot, title="Trial design", **changed) == second
    assert refused(**{**changed, "attribution": "Edition 3"})[1] == "version_changed"
    assert refused(replaces_id=second["id"], attribution="Edition 2")[1] == "duplicate_source"  # Nothing was changed in it.
    # Once someone has used it, it is no longer the answer to a press on a page that did not see that.
    visibility(pilot, visibility(pilot, second, "active"), "held")
    assert refused(**changed)[1] == "version_changed" and refused(attribution="Edition 2") == taken
    assert [doc["version"] for doc in ask(pilot, "sources", None, method="GET").json()] == [2, 1]


# --- several short entries at once ----------------------------------------------------


def batch(pilot, *rows, actor="faculty", **changes):
    return ask(pilot, "sources/batch", {
        "source_kind": "note", "license": "institution_owned", "attribution": "Chief residents, 2026", "rights_confirmed": True,
        "rows": [{"title": title, "text": text} for title, text in rows], **changes}, actor)


def test_each_pasted_row_becomes_a_held_source_of_its_own(pilot):
    reply = batch(pilot, (" Masking ", "Hide the treatment.\n\nAlso from the assessor. "), ("Randomization", "It balances the groups."))
    assert reply.status_code == 201
    first, second = reply.json()
    assert (first["title"], first["status"], first["version"], first["source_kind"], first["attribution"]) == (
        "Masking", "held", 1, "note", "Chief residents, 2026")
    assert first["chunks"] == [{"locator": "Overview", "body": "Hide the treatment.\n\nAlso from the assessor."}]
    assert (second["title"], second["passage_count"], len(library(pilot))) == ("Randomization", 1, 2)
    flag = make_flag(pilot, "masking", topic=None)
    assert start(pilot, flag).json()["sources"] == []  # On hold nothing is sent.
    assert visibility(pilot, first, "active")["eligible"] == [0]
    assert [source["title"] for source in start(pilot, flag).json()["sources"]] == ["Masking"]
    assert coverage.terms(knowledge.ENTRY) == []  # Nobody finds an entry by its location.


def test_one_wrong_row_saves_nothing_and_is_named_by_its_number_alone(pilot):
    stage(pilot, title="Trial design")
    refused = batch(
        pilot, ("Masking", "Hide the treatment."), ("Zebra", " "), ("", "Zebra"), ("Zebra " * 40, "Text"), ("Zebra spots", "Zebra " * 501),
        ("Zebra site", "See https://example.org"), ("Slide 4: zebra", "Text"), ("Zebra\nstripes", "Text"),
        ("Zebra", "One"), ("ZEBRA", "Two"), ("trial DESIGN", "Zebra"))
    assert refused.status_code == 409 and "zebra" not in refused.text.casefold()
    assert refused.json()["error"]["message"] == (
        "Nothing was saved. Rows 2, 3: add a topic and a text. Rows 4, 5: shorten the topic to 200 characters or the text to 3,000. "
        "Rows 6, 7: remove the link, slide or picture. Row 8: put the topic on one line. Rows 9, 10: list each topic once. "
        "Row 11: this topic is in the library already.")
    assert set(library(pilot)) == {"Trial design"} and library(pilot)["Trial design"]["version"] == 1
    many = batch(pilot, *[("Zebra", "Text")] * 12).json()["error"]["message"]
    assert "Rows 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and 2 more: list each topic once." in many


def test_a_list_that_is_sent_again_opens_the_entries_it_saved(pilot):
    rows = [("Masking", "Hide the treatment."), ("Randomization", "It balances the groups.")]
    first = batch(pilot, *rows, source_kind="local")
    again = batch(pilot, *rows, source_kind="local")
    assert again.status_code == 201 and again.json() == first.json() and len(library(pilot)) == 2
    there = "Nothing was saved. Rows 1, 2: this topic is in the library already."
    assert batch(pilot, rows[0], ("Randomization", "Other words."), source_kind="local").json()["error"]["message"] == there
    assert "Row 1: this topic" in batch(pilot, rows[0], ("Bias", "Any slant."), source_kind="local").text
    assert "Rows 1, 2: list each topic once." in batch(pilot, rows[0], rows[0], source_kind="local").text
    visibility(pilot, first.json()[0], "active")
    assert batch(pilot, *rows, source_kind="local").json()["error"]["message"] == there
    assert len(library(pilot)) == 2


def test_a_topic_that_looks_the_same_as_one_in_the_library_or_on_the_list_is_no_new_one(pilot):
    stage(pilot, title="Ménière disease")
    refused = batch(pilot, (spelled_apart("ménière disease"), "Text"), ("Heart failure", "Text"), ("Heart\u00a0failure", "Text"))
    assert refused.json()["error"]["message"] == (
        "Nothing was saved. Row 1: this topic is in the library already. Rows 2, 3: list each topic once.")


@pytest.mark.parametrize("cut", ["Masking \ud83d", "Masking 5 \ufffdg"])
def test_a_broken_character_is_refused_by_its_row_in_both_lists(pilot, cut):
    """A symbol that was cut in two while copying cannot be saved. Of one that a program could not read, only this sign is left."""
    send = lambda path, payload: pilot.post(  # noqa: E731
        "/api/director/" + path, headers={**auth("faculty"), "Content-Type": "application/json"}, content=json.dumps(payload))
    refused = send("sources/batch", {
        "source_kind": "note", "license": "institution_owned", "attribution": "Chief residents, 2026", "rights_confirmed": True,
        "rows": [{"title": "Masking", "text": "Text"}, {"title": cut, "text": "Text"}, {"title": "Bias", "text": cut}]})
    assert refused.json()["error"]["message"] == "Nothing was saved. Rows 2, 3: remove the broken character."
    answers = send("objectives/batch", {"rows": [
        {"title": cut, "terms": "masking"}, {"title": "Explain masking", "terms": cut}, {"title": "Weigh chance", "terms": "chance"}]})
    assert answers.json() == [
        *({"row": row, "status": "refused", "reason": "Remove the broken character."} for row in (1, 2)), {"row": 3, "status": "added"}]
    assert library(pilot) == {} and goals(pilot) == [("Weigh chance", "chance")]


def test_entries_are_saved_together_or_not_at_all(pilot, monkeypatch):
    add, saved = knowledge.add_document, []

    def second_fails(*args, **kwargs):
        if saved:
            raise ConflictError("full", "No room.")
        saved.append(add(*args, **kwargs))
        return saved[0]

    monkeypatch.setattr(knowledge, "add_document", second_fails)
    assert batch(pilot, ("Masking", "One."), ("Randomization", "Two.")).status_code == 409
    assert saved and library(pilot) == {}


def test_entries_on_local_practice_are_marked_and_stand_beside_the_general_article(pilot):
    publish(pilot, title="Masking")
    assert batch(pilot, ("Masking", "One."), ("Masking · Local practice", "Two."), source_kind="local").status_code == 409
    first, second = batch(pilot, ("Masking", "Call 5500."), ("Follow-up · Local practice", "Call 5600."), source_kind="local").json()
    assert [(doc["title"], doc["source_kind"]) for doc in (first, second)] == [
        ("Masking · Local practice", "note"), ("Follow-up · Local practice", "note")]
    assert "Row 1: this topic is in the library already." in batch(pilot, ("masking", "Again."), source_kind="local").text
    assert batch(pilot, ("x" * 183, "Text"), source_kind="local").status_code == 201
    assert "to 183 characters" in batch(pilot, ("y" * 184, "Text"), source_kind="local").text


@pytest.mark.parametrize("changes", [
    {"rights_confirmed": False}, {"attribution": " "}, {"attribution": "From talk.pptx"}, {"license": "unknown"}, {"source_kind": "lecture"},
    {"rows": []}, {"rows": [{"title": "Masking", "text": "Text"}] * 201}, {"rows": [{"title": "Masking"}]}, {"status": "active"},
])
def test_entries_need_what_every_source_needs(pilot, changes):
    assert batch(pilot, ("Masking", "Hide the treatment."), **changes).status_code == 422
    assert library(pilot) == {}


def test_entries_are_added_only_by_a_director_in_the_browser_and_stay_at_that_site(pilot, monkeypatch):
    row = ("Masking", "Hide the treatment.")
    assert batch(pilot, row, actor="learner").status_code == 403
    with monkeypatch.context() as assistant:
        assistant.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
        assert batch(pilot, row).status_code == 403
    assert batch(pilot, row, actor="other").status_code == 201 and library(pilot) == {}
    assert batch(pilot, row).status_code == 201 and len(library(pilot, "other")) == 1


# --- objectives in bulk --------------------------------------------------------------


def add_goals(pilot, *rows, actor="faculty"):
    return ask(pilot, "objectives/batch", {"rows": [{"title": title, "terms": terms} for title, terms in rows]}, actor)


def goals(pilot, actor="faculty"):
    listed = pilot.get("/api/director/objectives", headers=auth(actor)).json()
    return [(goal["title"], goal["terms"]) for goal in listed]


def test_every_pasted_objective_gets_its_own_answer_by_number(pilot):
    ask(pilot, "objectives", {"title": "Trial design", "terms": "allocation"})
    reply = add_goals(
        pilot, (" Explain masking ", "masking blinding"), ("TRIAL design", "zebra"), ("explain MASKING", "zebra"), ("", "zebra"),
        ("Zebra", " "), ("Zebra " * 51, "zebra"), ("Zebra", "zebra " * 34), ("Zebra\nstripes", "zebra"), ("See https://zebra.example", "zebra"),
        ("Zebra", "zebra.png"), ("Zebra", "the of and"), ("Zebra", " ".join(f"zebra{n}" for n in range(13))), ("Randomization", "chance"))
    assert reply.status_code == 200 and "zebra" not in reply.text.casefold()
    answers = reply.json()
    assert [answer["row"] for answer in answers] == list(range(1, 14))
    assert [answer["row"] for answer in answers if answer["status"] == "added"] == [1, 13]
    assert [answer["row"] for answer in answers if answer["status"] == "already_there"] == [2, 3]
    assert [answer["reason"] for answer in answers if answer["status"] == "refused"] == [
        *["Add an objective and its search terms."] * 2, *["Shorten the objective to 300 characters and its search terms to 200."] * 2,
        "Remove the line break.", *["Use a plain topic without links, slides or figures."] * 2, *["Use one to twelve searchable terms."] * 2]
    # What was there keeps its terms.
    assert goals(pilot) == [("Explain masking", "masking blinding"), ("Randomization", "chance"), ("Trial design", "allocation")]
    plan = pilot.get("/api/learning-plan", headers=auth("learner")).json()["items"]
    assert {item["title"] for item in plan} == {"Explain masking", "Randomization", "Trial design"}


def test_an_objective_is_one_line_in_the_single_form_as_well(pilot):
    refused = ask(pilot, "objectives", {"title": "Explain masking\nand chance", "terms": "masking"})
    assert refused.status_code == 422 and "masking" not in refused.text and goals(pilot) == []


def test_a_retired_objective_can_be_pasted_again(pilot):
    assert add_goals(pilot, ("Trial design", "allocation")).json() == [{"row": 1, "status": "added"}]
    goal = pilot.get("/api/director/objectives", headers=auth("faculty")).json()[0]
    pilot.delete(f"/api/director/objectives/{goal['id']}", headers=auth("faculty"))
    assert add_goals(pilot, ("Trial design", "masking")).json() == [{"row": 1, "status": "added"}]
    assert goals(pilot) == [("Trial design", "masking")]


def test_objectives_are_added_in_one_step(pilot, monkeypatch):
    add, saved = curriculum.add_objective, []

    def second_fails(*args, **kwargs):
        if saved:
            raise NotFoundError("site", "gone")
        saved.append(add(*args, **kwargs))
        return saved[0]

    monkeypatch.setattr(curriculum, "add_objective", second_fails)
    assert add_goals(pilot, ("Masking", "masking"), ("Randomization", "chance")).status_code == 404
    assert saved and goals(pilot) == []


def test_objectives_are_added_only_by_a_director_in_the_browser_and_stay_at_that_site(pilot, monkeypatch):
    row = ("Masking", "masking")
    assert add_goals(pilot, row, actor="learner").status_code == 403
    with monkeypatch.context() as assistant:
        assistant.setattr(pilot.app.state.token_resolver, "is_desk_token", lambda _: False)
        assert add_goals(pilot, row).status_code == 403
    assert add_goals(pilot).status_code == 422 and add_goals(pilot, *[row] * 301).status_code == 422
    assert add_goals(pilot, row, actor="other").json() == [{"row": 1, "status": "added"}] and goals(pilot) == []
    assert add_goals(pilot, row).json() == [{"row": 1, "status": "added"}] and goals(pilot, "other") == [row]
