"""How this program does something comes first. Without such a text nothing about the selection changes."""

import re
from contextlib import closing

import pytest
from vademecum.db import connect, prepare_common_database
from vademecum.storage import (
    coverage,
    curriculum,
    gap_material,
    knowledge,
    membership,
    proposals,
    readings,
)
from vademecum.storage.common import wire
from vademecum.storage.flags import Flag
from vademecum.storage.sources import ConflictError

SITE = "north_internal"
ROOM = 31_000  # About what a build has for texts.


@pytest.fixture()
def library(tmp_path):
    prepare_common_database(tmp_path / "common.sqlite3")
    with closing(connect(tmp_path / "common.sqlite3")) as db:
        membership.create_site(db, SITE, "North")
        yield db


def add(db, title, *bodies, replaces=None, status="active"):
    """A source with one section per text."""
    document = knowledge.add_document(
        db, site_id=SITE, title=title, source_kind="note", license="institution_owned", attribution="Teaching team",
        chunks=[(f"Section {n}", body) for n, body in enumerate(bodies, 1)], staged=True, replaces_id=replaces)
    if status == "active":
        curriculum.change_status(db, SITE, document, status="active", revision=1)
    return document


def local(db, title, *bodies, **how):
    return add(db, knowledge.local_title(title), *bodies, **how)


def accept(db, kind, document, body):
    """A statement that the second assistant accepted beside a source. It is a source now."""
    proposals.record(db, SITE, [{"kind": kind, "document_id": document, "body": body}])
    turn = proposals.start_review(db, SITE)
    assert proposals.submit_review(db, SITE, turn["turn"], [{"handle": "P1", "verdict": "accept", "reason": ""}])["accepted"] == 1
    added, = (row["document_id"] for row in proposals.listing(db, SITE)["added"]
              if (row["beside"]["document_id"], row["body"]) == (document, body))
    return added


def choose(db, document, body):
    """A correction that the director chose and put to use."""
    proposals.record(db, SITE, [{"kind": "correction", "document_id": document, "body": body}])
    waiting, = proposals.listing(db, SITE)["waiting"]
    added = proposals.decide(db, SITE, waiting["id"], "stage")["document_id"]
    curriculum.change_status(db, SITE, added, status="active", revision=1)
    return added


def sent(db, *topics, places=20, room=ROOM):
    """What a build would receive, in order: each title with the number of its section."""
    return [re.sub(r" [0-9a-f]{6} (?:Correction|Addition)$", "", f"{row['title']} {row['locator']}".replace(" Section", ""))
            for row in gap_material._chosen(db, SITE, [*topics], places, room)]


def test_repeated_hits_check_each_document_once_and_every_new_request_checks_it_again(library):
    document = add(library, "Workshop", "Record a prediction before feedback.", "Compare the prediction after feedback.")
    flag = Flag("example", "How do I use feedback?", None, None, "open", "", "", None)
    words = ["prediction", "feedback", "prediction before feedback", "record", "compare"]
    reads = 0

    def count(query):
        nonlocal reads
        if "SELECT locator,body FROM knowledge_chunks" in query:
            reads += 1

    library.set_trace_callback(count)
    try:
        sources = gap_material.sources_for_words(library, SITE, flag, words, ROOM)
        assert len(sources) == 2 and reads == 1
        assert gap_material.sources_for_words(library, SITE, flag, words, ROOM) == sources and reads == 2
        assert gap_material.sources_by_reference(library, SITE, sources) == sources and reads == 3
    finally:
        library.set_trace_callback(None)
    curriculum.change_status(library, SITE, document, status="held", revision=2)
    assert gap_material.sources_by_reference(library, SITE, sources) is None
    assert gap_material.sources_for_words(library, SITE, flag, words, ROOM) == []


def test_a_change_to_an_unselected_section_invalidates_the_entire_document(library):
    document = add(library, "Seminar", "Write a prediction.", "Compare two observations.")
    flag = Flag("example", "What comes before a prediction?", None, None, "open", "", "", None)
    sources = gap_material.sources_for_words(library, SITE, flag, ["prediction"], ROOM)
    assert len(sources) == 1
    library.execute("UPDATE knowledge_chunks SET body = 'Changed.' WHERE document_id = ? AND body = 'Compare two observations.'",
                    (document,))
    assert gap_material.sources_by_reference(library, SITE, sources) is None
    assert gap_material.sources_for_words(library, SITE, flag, ["prediction"], ROOM) == []


def mixed(db):
    """Articles, labels, short forms, a copy under a second title, a correction, an addition and a long text."""
    failure = add(db, "Heart failure · Cardiology", "Heart failure with fluid overload is treated with a loop diuretic.",
                  "Daily weights guide the diuretic dose in heart failure.")
    add(db, "Loop diuretic", "A loop diuretic given into the vein works within minutes.")
    anaphylaxis = add(db, "Anaphylaxis", "Epinephrine into the thigh muscle treats anaphylaxis first.",
                      "Observe the patient after anaphylaxis because symptoms can return.")
    add(db, "Emergency care", "Epinephrine into the thigh muscle treats anaphylaxis first.", "Call for help early in any emergency.")
    add(db, "Thrombotic thrombocytopenic purpura (TTP)", "Plasma exchange treats thrombotic thrombocytopenic purpura.")
    add(db, "Hemolytic uremic syndrome", "Hemolytic uremic syndrome often follows bloody diarrhea in children.")
    add(db, "Hyponatremia · Nephrology", "Correct chronic hyponatremia slowly to protect the brain.",
        "Hyponatremia with seizures needs hypertonic saline.", "Check the urine sodium in hyponatremia.")
    add(db, "Iron studies", "A ferritin above 10,000 suggests hemophagocytic lymphohistiocytosis.")
    add(db, "Dialysis access", "A fistula is the preferred access for dialysis.")
    add(db, "Vancomycin", "Vancomycin dosing in dialysis follows the level before each session.",
        "Vancomycin given too fast causes flushing. " * 150)
    accept(db, "correction", anaphylaxis, "Repeat epinephrine after five minutes without improvement in anaphylaxis.")
    accept(db, "addition", failure, "An SGLT2 inhibitor lowers admissions for heart failure in most patients.")


# What the selection sent for this library before it knew local practice.
BEFORE = [
    (("anaphylaxis", "epinephrine", "HFrEF", "hyponatremia correction", "TTP vs HUS"), {}, [
        "Anaphylaxis 1", "Anaphylaxis 2", "Anaphylaxis · Correction", "Heart failure · Cardiology 1", "Heart failure · Cardiology 2",
        "Hyponatremia · Nephrology 1", "Hyponatremia · Nephrology 2", "Hyponatremia · Nephrology 3",
        "Thrombotic thrombocytopenic purpura (TTP) 1", "Hemolytic uremic syndrome 1", "Heart failure · Addition"]),
    (("heart failure", "loop diuretic", "SGLT2 inhibitor"), {}, [
        "Heart failure · Cardiology 1", "Heart failure · Cardiology 2", "Loop diuretic 1", "Heart failure · Addition"]),
    (("vancomycin dosing in dialysis",), {}, ["Vancomycin 1", "Vancomycin 2"]),
    (("high ferritin",), {}, ["Iron studies 1"]),
    (("hyponatremia", "anaphylaxis", "vancomycin", "dialysis"), {"places": 4}, [
        "Hyponatremia · Nephrology 1", "Anaphylaxis 1", "Anaphylaxis · Correction", "Vancomycin 2", "Dialysis access 1"]),
    (("vancomycin", "hyponatremia", "emergency care"), {"room": 700}, [
        "Hyponatremia · Nephrology 1", "Hyponatremia · Nephrology 2", "Emergency care 2", "Emergency care 1",
        "Anaphylaxis · Correction", "Vancomycin 1"]),
    (("local practice",), {}, []),
]


def test_the_curriculum_page_finds_a_text_by_its_title_without_the_label(library):
    """In a short entry the topic often stands in the title alone. A build finds it there, so the page must not call it missing."""
    local(library, "Chest tube insertion", "Call the attending before you start.")
    found = coverage.match(library, SITE, "chest tube insertion supervision")
    assert (found["status"], [passage["matched"] for passage in found["passages"]]) == ("partial", [["chest", "tube", "insertion"]])
    assert sent(library, "chest tube insertion supervision") == ["Chest tube insertion · Local practice 1"]
    assert coverage.match(library, SITE, "practice supervision")["status"] == "none"


def test_without_a_local_text_the_selection_is_what_it_was(library):
    mixed(library)
    now = lambda: [(topics, how, sent(library, *topics, **how)) for topics, how, _ in BEFORE]
    assert now() == BEFORE
    # A local text about something else changes nothing, even if it shares a word that is rare among local texts.
    local(library, "High-flow oxygen", "Start high flow oxygen at 30 liters and call respiratory care early.")
    local(library, "Anaphylaxis", "Call extension 5500 for anaphylaxis.", status="held")
    assert now() == BEFORE


def test_local_practice_comes_first_in_at_most_a_quarter_of_the_places(library):
    """The whole article fits the topic better. By rank alone it would fill every place."""
    add(library, "Anaphylaxis", *(f"Anaphylaxis, point {n} of the national guideline." for n in range(40)))
    for n in range(8):
        local(library, f"Anaphylaxis kit {n}", f"The anaphylaxis kit {n} hangs beside the door of ward {n}.")
    survey = "A survey of local practice in anaphylaxis"  # The words alone are not the label.
    add(library, survey, "Hospitals across the country were asked how they treat anaphylaxis.")
    found = sent(library, "anaphylaxis")
    kits = [f"Anaphylaxis kit {n} · Local practice 1" for n in range(8)]
    assert found == kits[:5] + [f"Anaphylaxis {n}" for n in range(1, 16)]
    # Beyond that share a local text competes like any other. No place stays empty for it or because of it.
    curriculum.hold_titles(library, SITE, ["Anaphylaxis"], confirmed=True)
    add(library, "Swelling", *(f"Swelling, cause {n}: anaphylaxis." for n in range(20)))
    found = sent(library, "anaphylaxis")
    assert len(found) == 20 and found[:5] == kits[:5] and {*kits[5:], survey + " 1"} <= {*found[5:]}


def test_every_topic_gets_its_best_local_text_before_any_gets_a_second(library):
    for n in (1, 2, 3):
        local(library, f"Anaphylaxis kit {n}", f"Anaphylaxis kit {n} hangs beside the door.")
        local(library, f"Hyponatremia call {n}", f"For hyponatremia call number {n}.")
    add(library, "Anaphylaxis", "Epinephrine treats anaphylaxis first.")
    assert [title.split(" · ")[0] for title in sent(library, "anaphylaxis", "hyponatremia")] == [
        "Anaphylaxis kit 1", "Hyponatremia call 1", "Anaphylaxis kit 2", "Hyponatremia call 2", "Anaphylaxis kit 3",
        "Anaphylaxis 1", "Hyponatremia call 3"]


def test_long_local_texts_leave_three_quarters_of_the_result_to_others(library):
    """Five of them would otherwise fill the result, and no general text would reach the assistant."""
    for n in range(5):
        local(library, f"Anaphylaxis protocol {n}", f"Anaphylaxis protocol {n}, step after step. " * 145)
    add(library, "Anaphylaxis", *(f"Anaphylaxis, point {n} of the national guideline. " * 40 for n in range(20)))
    found = sent(library, "anaphylaxis")
    assert found == ["Anaphylaxis protocol 0 · Local practice 1", *(f"Anaphylaxis {n}" for n in range(1, 13))]
    assert sum(wire(row["body"]) for row in gap_material._chosen(library, SITE, ["anaphylaxis"], 20, ROOM)) < ROOM


KIT = "The anaphylaxis kit holds two pens of epinephrine."
NATIONAL = "National guidance recommends one pen of epinephrine in an anaphylaxis kit."


def bodies(db, topic):
    return [row["body"] for row in gap_material._chosen(db, SITE, [topic], 20, ROOM)]


def test_a_correction_the_director_chose_follows_a_local_text_and_takes_no_place(library):
    choose(library, local(library, "Anaphylaxis kit", KIT), "The anaphylaxis kit holds four pens of epinephrine since the last review.")
    for n in range(20):
        add(library, f"Anaphylaxis part {n:02}", f"Anaphylaxis, part {n} of the national guideline.")
    found = sent(library, "anaphylaxis")
    # A correction carries the subject alone. It does not say how this program does something.
    assert found[:3] == ["Anaphylaxis kit · Local practice 1", "Anaphylaxis kit · Correction", "Anaphylaxis part 00 1"]
    assert len(found) == 21


def as_local(db):
    local(db, "Anaphylaxis kit", KIT)


def as_found_sound(db):
    readings.record(db, SITE, add(db, "Anaphylaxis kit", KIT), reader="Dr. Quill", verdict="sound", note="")


@pytest.mark.parametrize("settle", [as_local, as_found_sound])
def test_a_correction_a_machine_accepted_does_not_follow_the_words_into_a_text_no_machine_overrules(library, settle):
    accept(library, "correction", add(library, "Epinephrine", KIT, "Check the anaphylaxis kit every month."), NATIONAL)
    settle(library)
    # It still goes with the source it was accepted beside.
    assert bodies(library, "anaphylaxis kit") == [KIT, "Check the anaphylaxis kit every month.", NATIONAL]
    curriculum.hold_titles(library, SITE, ["Epinephrine"], confirmed=True)
    alone, = gap_material._chosen(library, SITE, ["anaphylaxis kit"], 20, ROOM)
    assert alone["body"] == KIT
    bundle = gap_material._excerpts(alone)
    assert gap_material.sources_by_reference(library, SITE, bundle) == bundle  # What was built on it stays valid.


@pytest.mark.parametrize("settle", [as_local, as_found_sound])
def test_what_the_director_chose_follows_the_words_and_no_machine_takes_its_place(library, settle):
    june = "The anaphylaxis kit holds four pens of epinephrine since June."
    accept(library, "correction", choose(library, add(library, "Epinephrine", KIT), june), NATIONAL)
    assert bodies(library, "anaphylaxis kit") == [KIT, NATIONAL]
    settle(library)
    curriculum.hold_titles(library, SITE, ["Epinephrine"], confirmed=True)
    assert bodies(library, "anaphylaxis kit") == [KIT, june]


def test_a_correction_accepted_beside_a_source_stays_when_faculty_find_that_source_sound_later(library):
    """Whoever read the source may not know of it. The director can put it on hold."""
    source = add(library, "Anaphylaxis kit", KIT)
    accept(library, "correction", source, NATIONAL)
    readings.record(library, SITE, source, reader="Dr. Quill", verdict="sound", note="")
    assert bodies(library, "anaphylaxis kit") == [KIT, NATIONAL]


def test_a_correction_found_sound_gives_way_to_none_that_only_disputes_the_same_words(library):
    """The same correction was accepted beside two sources, and a machine then corrected one of the two."""
    news, later = "Epinephrine is now called adrenaline.", "The word adrenaline is out of use again."
    first, second = (accept(library, "correction", add(library, title, f"{title} needs epinephrine."), news)
                     for title in ("Croup", "Anaphylaxis"))
    accept(library, "correction", second, later)
    assert bodies(library, "croup") == ["Croup needs epinephrine.", later]
    readings.record(library, SITE, first, reader="Dr. Quill", verdict="sound", note="")
    assert bodies(library, "croup") == ["Croup needs epinephrine.", news]
    assert bodies(library, "anaphylaxis") == ["Anaphylaxis needs epinephrine.", later]


@pytest.mark.parametrize("locals_", [0, 1, 3, 8])
def test_the_topic_preview_shows_what_a_build_receives_first(library, locals_):
    add(library, "Anaphylaxis", *(f"Anaphylaxis, point {n} of the national guideline." for n in range(12)))
    for n in range(locals_):
        local(library, f"Anaphylaxis kit {n}", f"The anaphylaxis kit {n} hangs beside the door of ward {n}.")
    shown = [f"{source['title']} {source['chunk_index'] + 1}" for source in gap_material.preview(library, SITE, "anaphylaxis")["sources"]]
    assert shown == sent(library, "anaphylaxis")[:5] and sum("Local practice" in title for title in shown) == min(locals_, 5)


def test_the_label_is_no_part_of_the_subject(library):
    first = local(library, "Sepsis bundle", "Draw lactate, then call the rapid response team at 5500.")
    second = local(library, "sepsis bundle", "Draw lactate, then call the rapid response team at 5600.", replaces=first)
    assert sent(library, "sepsis bundle") == ["sepsis bundle · Local practice 1"]
    for topic in ("local practice", "sepsis local practice", "practice"):
        assert coverage.match(library, SITE, topic)["status"] != "all_terms"
    assert sent(library, "local practice") == sent(library, "local") == []
    with pytest.raises(ConflictError):  # The same title in other capitals is the same source.
        local(library, "SEPSIS BUNDLE", "Another text.")
    # The general article has its own versions. The same words are sent once, from the local text.
    add(library, "Sepsis bundle", "Draw lactate, then call the rapid response team at 5600.")
    assert sent(library, "sepsis bundle") == ["sepsis bundle · Local practice 1"]
    curriculum.change_status(library, SITE, second, status="held", revision=2)
    assert sent(library, "sepsis bundle") == ["Sepsis bundle 1"]
    assert knowledge.local_title("Sepsis · Local practice") == "Sepsis · Local practice"
    assert knowledge.is_local("Sepsis · Critical care · local practice") and not knowledge.is_local("Local practice of sepsis care")
