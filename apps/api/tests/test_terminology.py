"""Short forms and full names are one term: in a search, in a resident's own records and on the page (ADR 0045)."""

import sqlite3
import tomllib
from contextlib import closing
from fnmatch import fnmatch
from itertools import combinations
from pathlib import Path

import pytest
from hosted import answer, auth, check, make_flag, pilot, publish, read as shown, start, submit
from vademecum.db import connect
from vademecum.storage import coverage
from vademecum.storage.terminology import Field, STOP, broader, glossary, read, same, table, words

PACKAGE = Path(__file__).parents[1]


def finds(typed, section):
    """Whether a section that says only this answers everything that was typed."""
    question = read(typed)
    found = {need.word for need in question.needs if need.met(Field(section))}
    return bool(question.groups) and all(group.met(found, Field(section)) for group in question.groups)


# --- the list ------------------------------------------------------------------------


def test_the_list_is_well_formed():
    rows, seen = table(), set()
    assert len(rows) > 1000
    for forms, full in rows:
        assert forms and full and all(text and set(mark) <= set("!?*") for text, mark in forms), forms
        assert all(name == " ".join(name.split()) and set(words(name)) - STOP for name in full), full
        assert len({name.casefold() for name in full}) == len(full), full
        for text, _ in forms:
            assert (text, full[0].casefold()) not in seen, f"{text} is listed twice for {full[0]}"
            seen.add((text, full[0].casefold()))


def test_every_short_form_finds_its_full_name_and_the_other_way_round():
    rows = table()
    meanings = [text for forms, _ in rows for text in {text for text, _ in forms}]
    for forms, full in rows:
        for text, mark in forms:
            for name in full:
                assert finds(text, f"About {name}."), (text, name)
                if "?" not in mark and meanings.count(text) == 1:
                    assert finds(name, f"About {text}."), (name, text)


def test_every_name_is_a_query_the_index_accepts():
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE VIRTUAL TABLE sections USING fts5(title, locator, body)")
        for forms, full in table():
            for typed in [*(text for text, _ in forms), *full]:
                question = read(typed)
                for query in (coverage.every_word(question), coverage.any_word(question)):
                    db.execute("SELECT count(*) FROM sections WHERE sections MATCH ?", (query,)).fetchone()
        for typed in ('"', "NEAR(a b)", "title:x OR body:*", "a AND NOT b", "(((", "- - -", "β-hCG"):
            question = read(typed)
            if question.needs:
                db.execute("SELECT count(*) FROM sections WHERE sections MATCH ?", (coverage.every_word(question),)).fetchone()


def test_the_lists_are_installed_with_the_package():
    patterns = tomllib.loads((PACKAGE / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["vademecum"]
    for file in (PACKAGE / "src/vademecum").rglob("*.tsv"):
        name = str(file.relative_to(PACKAGE / "src/vademecum"))
        assert any(fnmatch(name, pattern) for pattern in patterns), name


# --- what counts as the same thing ------------------------------------------------------


@pytest.mark.parametrize("typed, section", [
    ("What is DKA?", "Treat diabetic ketoacidosis with fluids."), ("diabetic ketoacidosis", "In DKA, start fluids."),
    ("PEs", "Pulmonary emboli"), ("HIT", "Heparin-induced thrombocytopenia"), ("haemolytic anaemia", "Hemolytic anemia"),
    ("Crohn disease", "Crohn's disease"), ("beta blockers in HF", "β-blocker for congestive heart failure"),
    ("G-CSF", "granulocyte colony-stimulating factor"), ("GCSF", "G-CSF"), ("ASC-US", "atypical squamous cells of undetermined significance"),
    ("SIADH", "syndrome of inappropriate antidiuretic hormone secretion"), ("oesophageal varices", "Esophageal varices"),
    ("How does an SGLT2 inhibitor work in HFrEF?", "SGLT2 inhibitors in heart failure with reduced ejection fraction"),
])
def test_wordings_that_mean_the_same(typed, section):
    assert finds(typed, section)


@pytest.mark.parametrize("typed, section", [
    # The opposite, or a neighbour.
    ("SCLC", "Non-small cell lung cancer (NSCLC)"), ("small cell lung cancer", "Non-small-cell lung cancer"),
    ("STEMI", "non-ST elevation myocardial infarction"), ("Hodgkin lymphoma", "Non-Hodgkin lymphoma"),
    ("HFpEF", "heart failure with reduced ejection fraction"),
    # A short form that is also a word or a unit counts only as written.
    ("HIT", "Try to hit the target"), ("ALL", "Check all patients"), ("MS", "a QRS of 120 ms"), ("AS", "as soon as possible"),
    ("EGFR", "an eGFR below 30"), ("eGFR", "an EGFR mutation"),
    # Its words in passing are not the name.
    ("DKA", "ketoacidosis"), ("G-CSF", "CSF from a patient in group G"),
])
def test_wordings_that_do_not(typed, section):
    assert not finds(typed, section)


def test_capitals_decide_only_where_they_must():
    assert finds("dka", "Diabetic ketoacidosis") and finds("Dka", "DKA")
    assert finds("CAUSES OF DKA IN ADULTS TODAY", "Causes of diabetic ketoacidosis in adults today")
    assert finds("US of the liver", "Ultrasound of the liver") and not read("tell us").needs
    assert finds("USPSTF", "US Preventive Services Task Force") and finds("US Preventive Services Task Force", "USPSTF")
    assert not read("all of them").needs and finds("ALL", "Acute lymphoblastic leukemia")


def test_a_short_form_with_several_meanings_keeps_them_all():
    meaning, = read("MS relapse").meanings
    assert {term.full for term in meaning.terms} >= {"multiple sclerosis", "mitral stenosis"}
    # Seeing it in a source proves nothing about which one is meant there.
    assert not finds("mitral stenosis", "MS") and finds("MS", "MS")


def test_question_words_ask_nothing_of_a_source():
    for typed in ("How does warfarin actually work?", "I keep forgetting warfarin", "What does warfarin mean?", "How is warfarin used?"):
        assert "warfarin" in read(typed).words and len(read(typed).words) <= 2, read(typed).words


def test_a_long_question_stays_small():
    typed = "CHF CAD MI STEMI NSTEMI HFrEF HFpEF ACS PE DVT AF SVT VT VF " * 4
    question = read(typed)
    assert len(question.needs) == 12 and len(question.wordings) <= 200


@pytest.mark.parametrize("typed, wider", [
    ("HFrEF", "heart failure"),
    ("NSTE-ACS", "acute coronary syndrome"),
    ("PESI", "pulmonary embolism"),
    ("MODY", "diabetes"),
])
def test_a_narrow_name_knows_the_wider_one(typed, wider):
    assert wider in broader(read(typed).groups[0])


@pytest.mark.parametrize("typed, other", [
    ("SNRI", "norepinephrine"),               # In the middle: another subject.
    ("NSCLC", "small cell lung cancer"),      # The opposite.
    ("lupus anticoagulant", "lupus"),         # One word that only opens a name.
    ("DKA", "diabetic ketoacidosis"),         # The name itself.
])
def test_a_word_inside_a_name_is_not_always_a_wider_one(typed, other):
    assert other not in broader(read(typed).groups[0])


# --- one key per topic, and the page ------------------------------------------------------


def test_one_topic_has_one_key():
    assert same("DKA") == same("Diabetic ketoacidosis") == same(" diabetic  Ketoacidoses ")
    assert same("DKA in pregnancy") == same("Diabetic ketoacidosis in pregnancy") != same("DKA")
    assert same("BMI <30") != same("BMI >30") and same("PD-L1 1%") != same("PD-L1 50%")
    assert same("MS") == "ms" != same("Multiple sclerosis")               # Several meanings: left as typed.
    assert same("Hit") != same("HIT")


def test_the_page_explains_the_short_forms_it_uses():
    def listed(*texts):
        return {item["short"]: item["full"] for item in glossary(list(texts))}

    assert listed("Treat DKA in the ICU.", "Repeat for DKA.") == {"DKA": "diabetic ketoacidosis", "ICU": "intensive care unit"}
    assert listed("PEs are common") == {"PE": "pulmonary embolism"}
    assert listed("Check all patients who hit the target after a workup.") == {}
    assert listed("MS can relapse.") == {}                                  # Not guessed.
    assert listed("Multiple sclerosis (MS) can relapse.") == {"MS": "multiple sclerosis"}


# --- through the service ----------------------------------------------------------------


def titles(pilot, text, topic=None):
    pending = start(pilot, make_flag(pilot, text=text, topic=topic)).json()
    return [source["title"] for source in pending.get("sources", [])]


def test_either_wording_brings_the_same_sources(pilot):
    publish(pilot, title="Diabetic ketoacidosis", chunks=[{"locator": "Fluids", "body": "Diabetic ketoacidosis needs isotonic fluid first."}])
    publish(pilot, title="Insulin", chunks=[{"locator": "Infusion", "body": "In DKA, start insulin once potassium is safe."}])
    publish(pilot, title="Hyperkalemia", chunks=[{"locator": "First step", "body": "Give calcium for ECG changes."}])
    found = titles(pilot, "DKA")
    assert sorted(found) == ["Diabetic ketoacidosis", "Insulin"]
    assert titles(pilot, "What is diabetic ketoacidosis?") == found
    assert "Hyperkalemia" in titles(pilot, "hyperkalaemia")


def test_the_rest_of_a_phrase_picks_the_meaning(pilot):
    publish(pilot, title="Multiple sclerosis", chunks=[{"locator": "Relapse", "body": "Treat a disabling relapse with steroids."}])
    publish(pilot, title="Mitral stenosis", chunks=[{"locator": "Murmur", "body": "Listen for a diastolic rumble at the apex."}])
    assert titles(pilot, "How is a relapse of MS treated?") == ["Multiple sclerosis"]
    assert titles(pilot, "Where is the diastolic rumble of MS heard?") == ["Mitral stenosis"]
    assert sorted(titles(pilot, "MS")) == ["Mitral stenosis", "Multiple sclerosis"]


def test_a_comparison_brings_both_sides(pilot):
    publish(pilot, title="Thrombotic thrombocytopenic purpura", chunks=[{"locator": "Cause", "body": "ADAMTS13 activity is very low."}])
    publish(pilot, title="Hemolytic uremic syndrome", chunks=[{"locator": "Cause", "body": "Often follows a toxin-producing infection."}])
    assert sorted(titles(pilot, "TTP vs HUS")) == ["Hemolytic uremic syndrome", "Thrombotic thrombocytopenic purpura"]


def test_a_narrow_topic_with_no_article_starts_from_the_wider_one(pilot):
    publish(pilot, title="Cardiac amyloidosis", chunks=[{"locator": "Course", "body": "HFrEF is a late finding."}])
    publish(pilot, title="Heart failure", chunks=[{"locator": "Therapy", "body": "Start four drug classes early and at low doses."}])
    publish(pilot, title="Heart failure clinic", chunks=[{"locator": "Visits", "body": "Weigh everyone on arrival."}])
    assert titles(pilot, "HFrEF") == ["Heart failure", "Cardiac amyloidosis"]
    publish(pilot, title="Heart failure with reduced ejection fraction", chunks=[{"locator": "Therapy", "body": "Four drug classes improve survival."}])
    assert titles(pilot, "HFrEF")[0] == "Heart failure with reduced ejection fraction"
    assert "Heart failure" not in titles(pilot, "HFrEF")


def test_a_question_no_section_covers_whole_falls_back_to_its_rarest_word(pilot):
    publish(pilot, title="Iron stores", chunks=[{"locator": "Markers", "body": "Ferritin is an acute phase reactant."}])
    publish(pilot, title="Inflammation", chunks=[{"locator": "Markers", "body": "A high count can follow steroids."}])
    assert titles(pilot, "What does a high ferritin mean?") == ["Iron stores"]
    assert titles(pilot, "What does a zebra ferret mean?") == []


def test_looking_only_for_the_rarest_parts_of_a_question_loses_no_section(pilot, monkeypatch):
    parts = ("masking", "placebo", "dropout", "cohort", "consent")
    publish(pilot, title="Trials", chunks=[
        {"locator": f"Part {n}", "body": f"Treatment, {', '.join(said)}."}
        for n, said in enumerate(said for size in range(1, 5) for said in combinations(parts, size))
    ])
    question = coverage.read("treatment " + " ".join(parts))
    with closing(connect(pilot.app.state.common_database_path)) as db:
        site = db.execute("SELECT site_id FROM knowledge_documents").fetchone()[0]

        def found(needed):
            return {hit.row["id"] for hit in coverage.candidates(db, site, question, needed=needed)}

        narrowed = {needed: found(needed) for needed in range(1, 7)}
        query = coverage._enough(db, question, 4)
        assert query.count(" OR (") == 2 and "treatment" not in query
        monkeypatch.setattr(coverage, "_enough", lambda db, question, needed: coverage.any_word(question))
        assert narrowed == {needed: found(needed) for needed in range(1, 7)}
        assert [len(narrowed[needed]) for needed in range(1, 7)] == [30, 30, 25, 15, 5, 0]


def test_a_specialty_says_where_to_file_a_gap_and_not_what_it_is_about(pilot):
    publish(pilot, title="Nephrology rotation", chunks=[{"locator": "Schedule", "body": "Nephrology rounds start with the list."}])
    publish(pilot, title="Hyponatremia", chunks=[{"locator": "Correction", "body": "Correct hyponatremia slowly."}])
    gap = make_flag(pilot, "How fast do I correct it?", "Nephrology")
    assert [s["title"] for s in start(pilot, gap, words=["low sodium", "hyponatremia"]).json()["sources"]] == ["Hyponatremia"]


def test_a_resident_keeps_one_label_for_one_topic(pilot):
    def topic_of(path, actor="learner"):
        return pilot.get(path, headers=auth(actor)).json()["topic"]

    make_flag(pilot, text="When do I add dextrose?", topic="DKA")
    assert topic_of(make_flag(pilot, text="How much potassium?", topic="Diabetic ketoacidosis")) == "DKA"
    assert topic_of(make_flag(pilot, text="A dosing question", topic="BMI >30")) == "BMI >30"
    # Another resident's wording is their own.
    assert topic_of(make_flag(pilot, topic="Diabetic ketoacidosis", actor="peer"), "peer") == "Diabetic ketoacidosis"


def test_the_bundle_tells_the_assistant_and_the_reader_what_each_short_form_means(pilot):
    publish(pilot, title="Diabetic ketoacidosis", chunks=[{"locator": "Fluids", "body": "Diabetic ketoacidosis needs isotonic fluid first."}])
    flag = make_flag(pilot, text="What comes first in DKA?", topic=None)
    pending = start(pilot, flag).json()
    assert pending["gap"]["abbreviations"] == [{"short": "DKA", "meanings": ["diabetic ketoacidosis"]}]
    assert submit(pilot, flag, answer(pending, flashcards=[{"front": f"DKA {n}", "back": "IV fluid", "rests_on": [1]} for n in range(3)])).status_code == 200
    assert check(pilot, flag).json() == {"status": "ready"}
    assert {"short": "DKA", "full": "diabetic ketoacidosis"} in shown(pilot, flag)["abbreviations"]
