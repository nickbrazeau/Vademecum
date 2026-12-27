"""ADR 0052: practice questions on a finished bundle. Every case and every teaching line here is invented for the tests."""

import itertools
import json
import re
from contextlib import closing
from datetime import date

import pytest
from conftest import LOCAL_ORIGIN, refusing_factory
from fastapi.testclient import TestClient
from hosted import (  # noqa: F401 - pilot and asking are fixtures
    answer,
    asking,
    auth,
    check,
    enroll_everyone,
    hosted_app,
    make_flag,
    pilot,
    publish,
    read,
    ready_bundle,
    start,
    submit,
    visibility,
)
from test_deletion_leaves_nothing import everything
from test_own_records import download, page
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.db import connect
from vademecum.storage import bundles, questions, reviews
from vademecum.storage.common import RESULT_BYTES, wire

L = auth("learner")
BODY = (
    "Intramuscular epinephrine 0.5 mg into the outer thigh is the first treatment of anaphylaxis in adults. "
    "Repeat it after 5 to 15 minutes if symptoms persist. Antihistamines relieve itching but do not treat shock or airway swelling."
)


def quoted(text, quote):
    return {"text": text, "basis": "source", "handle": "E1", "quote": quote}


STATEMENTS = [
    quoted("Give 0.5 mg of intramuscular epinephrine into the outer thigh first for anaphylaxis in an adult.",
           "Intramuscular epinephrine 0.5 mg into the outer thigh is the first treatment of anaphylaxis in adults."),
    quoted("Repeat intramuscular epinephrine after 5 to 15 minutes if symptoms persist.",
           "Repeat it after 5 to 15 minutes if symptoms persist."),
    quoted("Antihistamines relieve itching but do not treat shock or airway swelling.",
           "Antihistamines relieve itching but do not treat shock or airway swelling."),
    {"text": "After more than one dose, watch the patient for at least 6 hours because symptoms can return.", "basis": "new"},
]


def choice(text, why="It does not treat the shock."):
    return {"text": text, "why": why}


FIRST = {
    "stem": "A 34-year-old woman is brought to the emergency department 10 minutes after a bee sting. She has generalized hives, "
            "wheezing and lightheadedness. Her blood pressure is 82/46 mm Hg, her pulse is 124/min and her oxygen saturation is 93%.",
    "lead_in": "Which of the following is the most appropriate initial treatment?",
    "answer": choice("Intramuscular epinephrine", "She has anaphylaxis with shock, and epinephrine into the thigh comes first."),
    "others": [
        choice("Intravenous diphenhydramine", "An antihistamine relieves itching and does not treat shock."),
        choice("Intravenous methylprednisolone", "It acts too slowly to treat shock."),
        choice("Inhaled albuterol", "It may ease the wheezing and leaves the shock untreated."),
        choice("Intravenous famotidine", "An antihistamine does not treat shock."),
    ],
    "rests_on": [1, 3],
}
REPEAT = {
    "stem": "A 52-year-old man with anaphylaxis after a dose of an antibiotic received 0.5 mg of intramuscular epinephrine 10 minutes "
            "ago. He is still wheezing, and his blood pressure is 84/50 mm Hg. Oxygen and 1 L of saline are running.",
    "lead_in": "Which of the following is the best next step?",
    "answer": choice("Repeat intramuscular epinephrine",
                     "Symptoms persist after 10 minutes, and a second dose is given after 5 to 15 minutes."),
    "others": [
        choice("Give intravenous diphenhydramine", "An antihistamine does not treat shock."),
        choice("Wait 20 minutes for the first dose to act", "A second dose is due after 5 to 15 minutes, and 20 minutes is too long."),
        choice("Give intravenous hydrocortisone", "It does not act in time."),
        choice("Start a norepinephrine infusion", "A second intramuscular dose comes first."),
    ],
    "rests_on": [1, 2, 3],
}
DOSE = {
    "stem": "A 70-kg adult has anaphylaxis with stridor in a clinic.",
    "lead_in": "Which dose of intramuscular epinephrine should be given first?",
    "answer": choice("0.5 mg", "The first adult dose is 0.5 mg into the thigh."),
    "others": [choice("0.05 mg", "This is far below the adult dose."), choice("0.1 mg", "This is too little for an adult."),
               choice("1 mg", "This is more than an adult is given into the muscle."), choice("5 mg", "This is a dangerous overdose.")],
    "rests_on": [1],
}
KEY = {"Q1": "B", "Q2": "C"}  # Of FIRST and REPEAT, once the choices stand in the order of the alphabet.


def finished(asking, actor="learner", text="What comes first in anaphylaxis, and when is it repeated?", **changes):
    """A gap whose bundle has passed its check."""
    path = make_flag(asking, text, "Anaphylaxis", actor)
    built = answer(start(asking, path, actor).json(), **{"explanation": STATEMENTS, **changes})
    assert submit(asking, path, built, actor).status_code == 200
    assert check(asking, path, actor).json()["status"] == "ready"
    return path


def source(asking, **changes):
    return publish(asking, title="Anaphylaxis", chunks=[{"locator": "Management", "body": BODY}], **changes)


def step(asking, path, actor="learner"):
    """What comes next: what an assistant gets each time it asks to go on."""
    return asking.post(path + "/bundle/questions/start", headers=auth(actor), json={})


def write(asking, path, *sent, turn=None, actor="learner"):
    turn = turn or step(asking, path, actor).json()["turn"]
    return asking.post(path + "/bundle/questions", headers=auth(actor), json={"turn": turn, "questions": list(sent or (FIRST, REPEAT))})


def report(asking, path, letters=(), withdraw=(), turn=None, actor="learner"):
    turn = turn or step(asking, path, actor).json()["turn"]
    answers = [{"question": name, "letter": letter} for name, letter in dict(letters).items()]
    return asking.post(path + "/bundle/questions/check", headers=auth(actor),
                       json={"turn": turn, "answers": answers, "withdraw": list(withdraw)})


def passed(asking, path, actor="learner"):
    """Both questions, written, solved and read again."""
    assert write(asking, path, actor=actor).json()["status"] == report(asking, path, KEY, actor=actor).json()["status"] == "needs_check"
    assert report(asking, path, actor=actor).json() == {"status": "ready", "questions": 2, "next": questions.WAITING}


def desk(asking, path, actor="learner"):
    return asking.get(path + "/bundle/questions", headers=auth(actor))


def choose(asking, path, question, letter, actor="learner"):
    return asking.post(f"{path}/bundle/questions/{question}", headers=auth(actor), json={"letter": letter})


def refused(reply, code, *names):
    """A refusal with this code that names these questions and no other."""
    error = reply.json()["error"]
    assert (reply.status_code, error["code"]) == (409, code), reply.text
    assert {*re.findall(r"\bQ\d\b", error["message"])} == {*names}, error
    return error["message"]


def mine(asking, actor="learner"):
    return closing(connect(asking.app.state.settings.data_dir / f"learners/private_{actor}/vademecum.sqlite3"))


# --- the exchange --------------------------------------------------------------------------


def test_questions_are_written_then_solved_then_read_again_before_the_desk_shows_them(asking):
    source(asking)
    path = finished(asking)
    bundle = read(asking, path)
    assert bundle["questions"] == 0

    first = step(asking, path).json()
    assert list(first) == ["status", "read", "turn", "expires_at", "today", "rules", "statements"]
    assert first["status"] == "write" and first["rules"] == questions.WRITE_RULES and "every statement (4)" in first["read"]
    assert first["statements"] == [{"line": f"S{n}", "basis": s["basis"], "text": s["text"]} for n, s in enumerate(STATEMENTS, 1)]
    assert write(asking, path, FIRST, REPEAT, turn=first["turn"]).json() == {"status": "needs_check", "next": questions.GO_ON}

    solve = step(asking, path).json()
    assert list(solve) == ["status", "read", "turn", "expires_at", "today", "rules", "questions"]
    assert solve["status"] == "solve" and solve["rules"] == questions.SOLVE_RULES and "every question (2)" in solve["read"]
    assert solve["questions"][0] == {
        "question": "Q1", "stem": FIRST["stem"], "lead_in": FIRST["lead_in"], "choices": [
            {"letter": "A", "text": "Inhaled albuterol"}, {"letter": "B", "text": "Intramuscular epinephrine"},
            {"letter": "C", "text": "Intravenous diphenhydramine"}, {"letter": "D", "text": "Intravenous famotidine"},
            {"letter": "E", "text": "Intravenous methylprednisolone"}]}
    assert solve["questions"][1].keys() == {"question", "stem", "lead_in", "choices"}
    assert not [one["why"] for q in (FIRST, REPEAT) for one in (q["answer"], *q["others"]) if one["why"] in json.dumps(solve)]
    assert desk(asking, path).json()["questions"] == []  # Nothing is shown yet.
    assert report(asking, path, KEY, turn=solve["turn"]).json() == {"status": "needs_check", "next": questions.GO_ON}

    opened = step(asking, path).json()
    assert opened["status"] == "read" and opened["rules"] == questions.OPENED_RULES
    assert [q["answer"] for q in opened["questions"]] == ["B", "C"]
    assert opened["questions"][0]["choices"][1] == {"letter": "B", **FIRST["answer"]}
    assert [[s["line"] for s in q["statements"]] for q in opened["questions"]] == [["S1", "S3"], ["S1", "S2", "S3"]]
    assert opened["questions"][0]["statements"][0] == first["statements"][0] and desk(asking, path).json()["questions"] == []

    done = {"status": "ready", "questions": 2, "next": questions.WAITING}
    assert report(asking, path, turn=opened["turn"]).json() == step(asking, path).json() == done
    assert read(asking, path) == bundle | {"questions": 2}  # The bundle itself is what it was.
    shown = desk(asking, path).json()
    assert shown["note"] == "Invented patients. Written by your assistant, not reviewed by faculty."
    assert [q["stem"] for q in shown["questions"]] == [FIRST["stem"], REPEAT["stem"]]
    assert all(q.keys() == {"id", "stem", "lead_in", "choices"} and q["choices"][0].keys() == {"letter", "text"} for q in shown["questions"])
    with mine(asking) as db:  # A turn stands for its bundle alone and repeats none of its sources.
        assert {row[0] for row in db.execute("SELECT handles FROM gap_bundle_turns WHERE kind = 'questions'")} == {"[]"}


def test_a_ready_bundle_offers_questions_only_when_it_can_have_some(asking):
    source(asking)
    own = [{"text": "Epinephrine comes first.", "basis": "new"}, {"text": "It is given into the thigh.", "basis": "new"}]
    for statements, offered in ((STATEMENTS, {"next": questions.OFFER}), (own, {})):
        path = make_flag(asking, "What comes first in anaphylaxis?", "Anaphylaxis")
        submit(asking, path, answer(start(asking, path).json(), explanation=statements))
        assert check(asking, path, corrections=[{"line": "S2", "why": "Vague.", "text": "Repeat it if symptoms persist."}]).json() == {
            "status": "needs_check", "next": bundles.CHANGED}
        assert check(asking, path).json() == {"status": "ready", **offered}
    refused(step(asking, path), "no_quoted_statement")
    assert read(asking, path)["questions"] == 0


def test_what_a_hospital_does_its_own_way_is_never_asked(asking):
    ours = "On our wards the emergency team is called for every anaphylaxis."
    publish(asking, title="Anaphylaxis", source_kind="local", chunks=[{"locator": "Ward", "body": ours}])
    local = quoted("Local practice is to call the emergency team.", ours)
    path = finished(asking, explanation=[local, STATEMENTS[3]])
    # Its only quote is from the local text. That is a text of the program's library, so the refusal has to say what it lacks.
    assert "quotes the program's library and is not about local practice" in refused(step(asking, path), "no_quoted_statement")
    source(asking)
    path = make_flag(asking, "What comes first in anaphylaxis?", "Anaphylaxis")
    pending = start(asking, path).json()
    handles = {s["title"].endswith("Local practice"): s["handle"] for s in pending["sources"]}
    submit(asking, path, answer(pending, explanation=[
        STATEMENTS[0] | {"handle": handles[False]}, local | {"handle": handles[True]}, STATEMENTS[2] | {"handle": handles[False]}]))
    assert check(asking, path).json()["next"] == questions.OFFER
    first = step(asking, path).json()
    assert [s["line"] for s in first["statements"]] == ["S1", "S3"]
    refused(write(asking, path, FIRST, REPEAT, turn=first["turn"]), "statement_unknown", "Q2")
    assert write(asking, path, FIRST, turn=first["turn"]).json()["status"] == "needs_check"


def test_a_question_that_is_answered_otherwise_or_withdrawn_is_left_out(asking):
    source(asking)
    path = finished(asking)
    write(asking, path, FIRST, REPEAT, DOSE)
    # Q1 is solved with another letter. Q3 stands: 0.05, 0.1, 0.5, 1 and 5 mg are in the order of their size.
    assert report(asking, path, {"Q1": "C", "Q2": "C", "Q3": "C"}).json()["status"] == "needs_check"
    opened = step(asking, path).json()
    assert [q["question"] for q in opened["questions"]] == ["Q2", "Q3"]
    assert [one["text"] for one in opened["questions"][1]["choices"]] == ["0.05 mg", "0.1 mg", "0.5 mg", "1 mg", "5 mg"]
    refused(report(asking, path, withdraw=["Q1"]), "question_unknown", "Q1")  # It is gone and does not come back.
    assert report(asking, path, withdraw=["Q2"]).json() == {"status": "ready", "questions": 1, "next": questions.WAITING}
    assert [q["stem"] for q in desk(asking, path).json()["questions"]] == [DOSE["stem"]] and read(asking, path)["questions"] == 1
    # What falls is not replaced.
    assert step(asking, path).json()["status"] == "ready"

    other = finished(asking)
    write(asking, other)
    assert report(asking, other, {"Q1": "B"}, withdraw=["Q2"]).json()["status"] == "needs_check"
    # Another letter after reading the answer is an objection, too.
    none = {"status": "ready", "questions": 0, "next": questions.NONE_LEFT}
    assert report(asking, other, {"Q1": "D"}).json() == step(asking, other).json() == none
    assert desk(asking, other).json()["questions"] == [] and read(asking, other)["status"] == "ready"


def test_every_question_is_solved_by_its_name_before_the_step_closes(asking):
    source(asking)
    path = finished(asking)
    refused(report(asking, path, KEY), "nothing_to_check")
    write(asking, path)
    turn = step(asking, path).json()["turn"]
    refused(report(asking, path, {"Q1": "B"}, turn=turn), "answer_missing", "Q2")
    refused(report(asking, path, turn=turn), "answer_missing", "Q1", "Q2")
    refused(report(asking, path, KEY | {"Q3": "A"}, turn=turn), "question_unknown", "Q3")
    refused(report(asking, path, KEY, withdraw=["Q3"], turn=turn), "question_unknown", "Q3")
    twice = [{"question": name, "letter": letter} for name, letter in (("Q1", "A"), ("Q1", "B"), ("Q2", "C"))]
    refused(asking.post(path + "/bundle/questions/check", headers=L, json={"turn": turn, "answers": twice, "withdraw": []}),
            "answered_twice", "Q1")
    # The turn is still open, and a question that is both solved and withdrawn is withdrawn.
    assert report(asking, path, KEY, withdraw=["Q2"], turn=turn).json()["status"] == "needs_check"
    assert [q["question"] for q in step(asking, path).json()["questions"]] == ["Q1"]


def test_a_lost_reply_does_no_harm(asking, monkeypatch):
    source(asking)
    path = finished(asking)
    first, again = (step(asking, path).json() for _ in range(2))
    assert first["turn"] != again["turn"] and first["status"] == again["status"] == "write"
    assert write(asking, path, turn=first["turn"]).status_code == 200
    # Sent once more, it is refused in either turn, and the next step is there for whoever asks.
    for turn in (first["turn"], again["turn"]):
        refused(write(asking, path, turn=turn), "turn_closed")
    solve, other = (step(asking, path).json() for _ in range(2))
    assert solve["status"] == other["status"] == "solve"
    refused(write(asking, path, turn=solve["turn"]), "already_written")  # A turn opens its own step only.
    assert report(asking, path, KEY, turn=solve["turn"]).status_code == 200
    for turn in (solve["turn"], other["turn"]):  # Otherwise an answer sent twice would count as the second reading.
        refused(report(asking, path, KEY, turn=turn), "turn_closed")
    opened = step(asking, path).json()
    assert opened["status"] == "read"
    with monkeypatch.context() as patch:
        patch.setattr(bundles, "TURN_MINUTES", -1)
        refused(report(asking, path), "turn_closed")
    refused(report(asking, path, turn="turn_" + "0" * 32), "turn_closed")
    assert report(asking, path, turn=opened["turn"]).json()["questions"] == 2


# --- what the server refuses ---------------------------------------------------------------


def changed(question=FIRST, **fields):
    return {**question, **fields}


def other(text, why="It does not treat the shock.", question=FIRST):
    """The question with another first wrong choice."""
    return {**question, "others": [choice(text, why), *question["others"][1:]]}


FAULTY = {
    "a statement that does not exist": (changed(rests_on=[1, 9]), "statement_unknown"),
    "no statement with a quote": (changed(rests_on=[4]), "no_quoted_statement"),
    "a wrong dose": (changed(DOSE, answer=choice("0.3 mg", "It is the first dose.")), "number_not_found"),
    "a wrong unit": (changed(DOSE, answer=choice("0.5 g", "It is the first dose.")), "number_not_found"),
    "a unit of another kind": (changed(DOSE, answer=choice("0.5 mL", "It is the first dose.")), "number_not_found"),
    "a number of its own in a reason": (other("Intravenous diphenhydramine", "It takes 45 minutes to act."), "number_not_found"),
    "two choices the same": (other("Intramuscular  epinephrine."), "choices_repeat"),
    "all of the above": (other("All of the above"), "choice_unfit"),
    "none of these": (other("None of these"), "choice_unfit"),
    "two choices in one": (other("Both A and C"), "choice_unfit"),
    "three choices in one": (other("a, b and d"), "choice_unfit"),
    "a choice with a letter": (other("B. Intravenous diphenhydramine"), "choice_unfit"),
    "a choice with another letter": (other("(c) intravenous diphenhydramine"), "choice_unfit"),
    "a reason that names a letter": (other("Intravenous diphenhydramine", "Unlike choice B, it does not treat shock."), "letter_named"),
    "an answer that stands out": (changed(answer=choice(
        "Intramuscular epinephrine into the outer thigh, and once more if the symptoms persist")), "answer_stands_out"),
    "a negative question": (changed(lead_in="Which of the following is not appropriate?"), "lead_in"),
    "the least likely": (changed(lead_in="Which of the following is the least appropriate treatment?"), "lead_in"),
    "what cannot be done": (changed(lead_in="Which of the following cannot be given first?"), "lead_in"),
    "no question": (changed(lead_in="Choose the best treatment."), "lead_in"),
    "two questions": (changed(lead_in="What does she have? What is the treatment?"), "lead_in"),
    "the answer in the case": (changed(stem=FIRST["stem"] + " Intramuscular epinephrine is at hand."), "answer_in_case"),
    "the answer in the question": (changed(lead_in="When is intramuscular epinephrine the best treatment?"), "answer_in_case"),
    "a title and a name": (changed(stem="Mrs. Example, a 34-year-old woman, has hives and shock."), "person"),
    "a date": (changed(stem="An invented woman seen on March 3, 2026 has hives and shock."), "person"),
    "a date in figures": (changed(stem="An invented woman seen on 3/4/2026 has hives and shock."), "person"),
    "a record number": (changed(stem="An invented woman (MRN 0000000) has hives and shock."), "person"),
    "talk about the source": (changed(answer=choice("Intramuscular epinephrine", "According to the source, it comes first.")), "off_topic"),
    "talk to the resident": (changed(answer=choice("Intramuscular epinephrine", "As you asked, this comes first.")), "off_topic"),
    "a web address": (changed(answer=choice("Intramuscular epinephrine", "See www.example.org for the guideline.")), "plain_text"),
    "a question that repeats": (REPEAT, "question_repeats"),
}


@pytest.mark.parametrize("name", FAULTY)
def test_a_fault_of_form_is_refused_by_question_and_never_repeated(asking, name):
    source(asking)
    path = finished(asking)
    question, code = FAULTY[name]
    message = refused(write(asking, path, REPEAT, question), code, "Q2")
    assert message == f"{questions.FORM[code]}: Q2."  # One fault, one sentence, and nothing of what was sent.
    assert step(asking, path).json()["status"] == "write"


def test_all_faults_are_named_at_once_and_the_turn_stays_open(asking):
    source(asking)
    path = finished(asking)
    turn = step(asking, path).json()["turn"]
    sent = changed(other("All of the above"), lead_in="Choose one."), changed(REPEAT, lead_in="Choose one.", rests_on=[9])
    message = refused(write(asking, path, *sent, turn=turn), "statement_unknown", "Q1", "Q2")
    assert message == " ".join(f"{questions.FORM[code]}: {names}." for code, names in (
        ("statement_unknown", "Q2"), ("choice_unfit", "Q1"), ("lead_in", "Q1, Q2")))
    assert write(asking, path, FIRST, REPEAT, turn=turn).json()["status"] == "needs_check"


def faults(question):
    """What is wrong with the form of one question, by code. No server is needed for this."""
    return {*questions._faults(question | {"rests_on": {*question["rests_on"]}}, dict(enumerate(STATEMENTS, 1)))}


def everywhere(words):
    """The question with these words in its case, in what it asks, in a choice, and in the reason for the best and for another choice."""
    return (changed(stem=f"{FIRST['stem']} {words}."), changed(lead_in=f"{words}: which treatment comes first?"), other(words),
            changed(answer=choice(FIRST["answer"]["text"], words)), other("Intravenous diphenhydramine", words))


@pytest.mark.parametrize(("words", "code"), [
    *((f"An invented woman {words}", "person") for words in (
        "named Example", "whom Ms. Example knows", "whom Prof. Example treats", "with a date of birth", "seen on March 3",
        "seen on the 3rd of March", "seen on Jan. 5", "seen on 5 Sept 2026", "seen on 3/4/26", "seen on 3/4/2026", "seen on 25.12.2026",
        "seen on 13-4-2026", "seen on 2026-03-04", "seen on 2026/3/4", "with MRN 77", "with chart number 77", "with record no. 77",
        "with medical record #77", "with patient ID: 77", "with hospital number 77")),
    ("See www.example.org", "plain_text"), ("The source says so", "off_topic"),
])
def test_names_dates_links_and_talk_about_sources_are_refused_wherever_they_stand(words, code):
    assert [code in faults(question) for question in everywhere(words)] == [True] * 5


@pytest.mark.parametrize("words", [
    "The correct answer is B", "The best answer is (A), because it acts at once", "Answer: B", "The answer, B, is faster",
    'Option "B" is better', "Choices A and C do not help", "It is weaker than option b", "(B) acts faster", "A alone is best",
    "Unlike B, it does not treat shock", "It relieves itching. C is slower", "A and C are antihistamines", "Compared with D, it is slower",
    "It is slower than D", "See E",
])
def test_no_line_names_a_choice_by_a_letter_that_only_the_server_gives(words):
    case, asked, text, *reasons = map(faults, everywhere(words))
    assert "choice_unfit" in text and all("letter_named" in found for found in (case, asked, *reasons))


@pytest.mark.parametrize("text", [
    "a. inhaled albuterol", "[A] Inhaled albuterol", "A - inhaled albuterol", "1. Inhaled albuterol", "(1) Inhaled albuterol", "Choice A",
    "Options A and B", "Two of the above", "One of these", "None of the choices", "All of the options", "All listed",
])
def test_a_choice_has_no_letter_or_number_of_its_own_and_stands_for_no_other(text):
    assert faults(other(text)) == {"choice_unfit"}


@pytest.mark.parametrize("words", [
    "Vitamin D is normal", "Unlike hepatitis B, hepatitis C is found", "B and T cells are normal", "B lines are absent on ultrasound",
    "He has A fib", "It is a type A dissection", "Influenza (A or B) is unlikely", "The drug of choice for C. difficile was given",
    "The first choice is E. coli coverage", "The only option is C-section", "The other option is a second dose",
    "It is worse than E. coli", "His blood gas is 7.32/45/90", "He takes 5/20/12.5 mg once a day", "He takes MS Contin",
    "Since March she has a cough", "The patient no longer smokes", "The patient ID band was checked", "On hospital day 3 she is well",
    "Her chart lists 3 drugs",
])
def test_words_that_only_look_like_a_letter_a_name_or_a_date_are_left_alone(words):
    assert faults(changed(stem=f"{FIRST['stem']} {words}.")) == set()


@pytest.mark.parametrize("question", [
    changed(stem="His arterial blood gas on 2 L of oxygen is 7.32/60/55, and his hemoglobin A1c is 7.1%."),
    changed(stem="He takes 5/325 mg of oxycodone with acetaminophen and MS Contin. In December he had E. coli in his urine."),
    changed(lead_in="Which of the following best explains the false-positive result after 0.5 mg of epinephrine for E. coli?"),
    other("C. difficile toxin assay"), other("B-type natriuretic peptide"), other("Both B and T cells"), other("A1c"),
    other("Discuss all options with her"),
    # The case names every choice, as in a list of the patient's drugs. That gives nothing away.
    changed(stem="She takes aspirin, lisinopril, metformin, atorvastatin and amlodipine.", answer=choice("Lisinopril"),
            others=[choice("Aspirin"), choice("Metformin"), choice("Atorvastatin"), choice("Amlodipine")]),
    changed(DOSE, stem="Her potassium is 7.", answer=choice("<7"), others=[choice(text) for text in (">7", "7", "<6", ">6")]),
    changed(stem="A woman has kidney stones and a high calcium.", lead_in="Which pattern is most likely?",
            answer=choice("↑ PTH, ↓ phosphate"), others=[
                choice(f"{one} PTH, {two} phosphate") for one, two in ("↓↑", "↓↓", "↑↑", ("normal", "normal"))]),
    # Short choices may differ more in length.
    changed(answer=choice("Epinephrine injection"), others=[choice(text) for text in ("Albuterol", "Famotidine", "Prednisone", "Saline")]),
    changed(rests_on=[1, 1, 3]),
])
def test_a_sound_question_is_left_alone(asking, question):
    source(asking)
    assert write(asking, finished(asking), question).json() == {"status": "needs_check", "next": questions.GO_ON}


def test_the_server_cannot_see_a_wrong_answer(asking):
    """What ADR 0052 says plainly. Only the second check and the trial stand between these and the resident."""
    source(asking)
    for planted in (
        changed(answer=FIRST["others"][0], others=[FIRST["answer"], *FIRST["others"][1:]]),  # A wrong answer.
        other("Epinephrine into the outer thigh", "It is the same."),  # A second choice that can be defended.
        changed(REPEAT, stem="A 52-year-old man had anaphylaxis and got epinephrine 10 minutes ago. All his symptoms are gone."),
        other("Intravenous diphenhydramine", "It lowers the blood pressure further in every patient."),  # A false reason.
        changed(DOSE, answer=choice("0.5 mg into a vein", "The first adult dose is 0.5 mg into a vein.")),  # A right figure, a wrong route.
    ):
        assert write(asking, finished(asking), planted).json()["status"] == "needs_check"


@pytest.mark.parametrize("change", [
    {"answer": {**FIRST["answer"], "letter": "B"}}, {"letter": "B"}, {"verified": True}, {"certainty": "high"},
    {"stem": ""}, {"stem": "m" * 901}, {"lead_in": "m" * 160 + "?"}, {"answer": choice("m" * 161)},
    {"answer": choice("Epinephrine", "m" * 301)}, {"others": FIRST["others"][:3]}, {"others": [*FIRST["others"], choice("Oral cetirizine")]},
    {"rests_on": []}, {"rests_on": [1, 2, 3, 4, 5]}, {"rests_on": [0]}, {"rests_on": [17]},
])
def test_a_question_has_only_these_fields_and_lengths(asking, change):
    source(asking)
    path = finished(asking)
    reply = write(asking, path, changed(**change))
    assert reply.status_code == 422 and "epinephrine" not in reply.text.lower()
    assert step(asking, path).json()["status"] == "write"


def test_a_check_has_only_these_fields(asking):
    source(asking)
    path = finished(asking)
    for count in (0, 4):
        body = {"turn": step(asking, path).json()["turn"], "questions": [FIRST] * count}
        assert asking.post(path + "/bundle/questions", headers=L, json=body).status_code == 422
    write(asking, path)
    solved = [{"question": name, "letter": letter} for name, letter in KEY.items()]
    good = {"turn": step(asking, path).json()["turn"], "answers": solved, "withdraw": []}
    for bad in ({"answers": [{"question": "Q1", "letter": "F"}]}, {"answers": [{"question": "Q4", "letter": "A"}]}, {"withdraw": ["S1"]},
                {"approved": True}, {"answers": [{"question": "Q1", "letter": "B", "sure": True}]}):
        assert asking.post(path + "/bundle/questions/check", headers=L, json=good | bad).status_code == 422, bad
    for missing in ("answers", "withdraw"):  # Nothing is taken for granted that was not said.
        rest = {name: value for name, value in good.items() if name != missing}
        assert asking.post(path + "/bundle/questions/check", headers=L, json=rest).status_code == 422
    assert asking.post(path + "/bundle/questions/check", headers=L, json=good).json()["status"] == "needs_check"


@pytest.mark.parametrize("texts, order", [
    (["Repeat", "wait", "Give", "Start", "Admit"], ["Admit", "Give", "Repeat", "Start", "wait"]),
    (["1,000 mg", "500 mg", "2,500 mg", "250 mg", "0.5 mg"], ["0.5 mg", "250 mg", "500 mg", "1,000 mg", "2,500 mg"]),
    ([">8%", "<6%", "6%", ".5%", "<8%"], [".5%", "6%", "<6%", "<8%", ">8%"]),  # Two of one size stand by the alphabet.
    (["10 days", "9 days", "None", "2 days", "1 day"], ["1 day", "10 days", "2 days", "9 days", "None"]),  # One without a number.
])
def test_the_place_of_the_answer_is_the_servers(texts, order):
    for sent in itertools.permutations(texts):
        best, *others = map(choice, sent)
        placed, letter = questions._ordered({"answer": best, "others": others})
        assert [one["text"] for one in placed] == order and placed["ABCDE".index(letter)] == best


# --- the resident --------------------------------------------------------------------------


def test_the_first_choice_counts_and_changes_nothing_but_the_history(asking):
    source(asking)
    path = finished(asking)
    passed(asking, path)
    bundle = read(asking, path)
    places = ("/api/flags", "/api/pilot/gaps", "/api/improvement-map", "/api/improvement-map/strengths", "/api/arxive", "/api/board-scores",
              "/api/learning-plan", path + "/bundle")
    before = [asking.get(place, headers=L).json() for place in places]
    first, second = (q["id"] for q in desk(asking, path).json()["questions"])

    told = choose(asking, path, first, "A").json()
    assert told.keys() == {"id", "stem", "lead_in", "choices", "answer", "chosen", "statements"}
    assert (told["chosen"], told["answer"]) == ("A", "B") and told["choices"][0] == {"letter": "A", **FIRST["others"][2]}
    assert told["statements"] == [bundle["explanation"][0], bundle["explanation"][2]]  # As the bundle shows them, with their source.
    assert told["statements"][0]["source"] == "Anaphylaxis"
    assert choose(asking, path, first, "B").json() == choose(asking, path, first, "A").json() == told
    assert "statements" not in desk(asking, path).json()["questions"][1]  # The other one is still open.
    assert choose(asking, path, second, "C").json()["answer"] == "C"

    history = asking.get("/api/learning-events", headers=L).json()
    assert sorted((e["event_type"], e["outcome"], e["score"], e["session_id"]) for e in history) == [
        ("practice", "correct", None, None), ("practice", "incorrect", None, None)]
    assert [asking.get(place, headers=L).json() for place in places] == before
    with mine(asking) as db:
        assert not reviews.reviewed_since(db, date(2020, 1, 1))  # Neither ArXive nor the weekly topics count it.
    assert choose(asking, path, "question_" + "0" * 32, "A").json()["error"]["code"] == "question_gone"
    assert choose(asking, path, second, "F").status_code == 422


def test_an_assistant_reads_that_a_question_was_answered_and_never_how(asking, monkeypatch):
    source(asking)
    path = finished(asking)
    passed(asking, path)
    first, second = (q["id"] for q in desk(asking, path).json()["questions"])
    choose(asking, path, first, "A")
    choose(asking, path, second, "C")
    cleared = finished(asking, text="What else helps in anaphylaxis?")
    asking.post(cleared + "/clear", headers=L, json={})

    monkeypatch.setattr(asking.app.state.token_resolver, "is_desk_token", lambda _: False)
    history = asking.get("/api/learning-events", headers=L).json()
    assert sorted((e["event_type"], e["outcome"], e["score"]) for e in history) == [
        ("practice", None, None), ("practice", None, None), ("review", "completed", None)]
    flag_id = path.rpartition("/")[2]
    assert [e["outcome"] for e in asking.get(f"/api/learning-events?flag_id={flag_id}", headers=L).json()] == [None, None]
    assert desk(asking, path).status_code == choose(asking, path, first, "B").status_code == 403
    # Nothing else that it may read says so either, and the exchange has nothing more to hand out.
    allowed = ("/api/flags", "/api/pilot/gaps", "/api/improvement-map", "/api/improvement-map/strengths", "/api/arxive", "/api/learning-plan",
               "/api/learner-profile", path, path + "/bundle", "/api/learning-events")
    replies = [asking.get(place, headers=L) for place in allowed] + [step(asking, path)]
    assert {reply.status_code for reply in replies} == {200}
    for reply in replies:
        assert not re.search(r"correct\b|\"chosen\"|\"answer\"", reply.text), reply.url
    assert replies[8].json()["questions"] == 2 and replies[-1].json()["questions"] == 2


@pytest.mark.parametrize("change", ["hold", "new version", "correction", "reworded", "rebuilt", "deleted"])
def test_questions_share_the_fate_of_their_bundle(asking, change):
    doc = source(asking)
    path = finished(asking)
    passed(asking, path)
    first = desk(asking, path).json()["questions"][0]["id"]
    other = finished(asking, text="What does anaphylaxis need next?")
    turn = step(asking, other).json()["turn"]
    if change in ("hold", "new version"):
        visibility(asking, doc, "held")
        if change == "new version":
            visibility(asking, asking.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).json(), "active")
    elif change == "correction":
        note = [{"handle": "E1", "note": "Repeat epinephrine every five minutes while symptoms persist."}]
        finished(asking, "peer", outdated=note)
        pending = asking.post("/api/director/proposals/review/start", headers=auth("faculty"), json={}).json()
        asking.post("/api/director/proposals/review", headers=auth("faculty"),
                    json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]})
    else:
        for one in (path, other):
            if change == "reworded":
                asking.patch(one, headers=L, json={"text": "What comes last in anaphylaxis?"})
            elif change == "deleted":
                asking.delete(one, headers=L)
            else:
                old = desk(asking, one).json()
                submit(asking, one, answer(start(asking, one).json(), explanation=STATEMENTS))
                assert desk(asking, one).json() == old  # They stay until the newer bundle has passed.
                check(asking, one)

    if change == "rebuilt":
        assert desk(asking, path).json()["questions"] == [] and read(asking, path)["questions"] == 0
        refused(choose(asking, path, first, "A"), "question_gone")
        refused(write(asking, other, turn=turn), "material_changed")
        assert step(asking, path).json()["status"] == "write"
    elif change == "deleted":
        assert {desk(asking, path).status_code, choose(asking, path, first, "A").status_code, step(asking, path).status_code} == {404}
    else:
        code = "bundle_not_ready" if change == "reworded" else "material_changed"
        told = [refused(reply, code) for reply in (desk(asking, path), choose(asking, path, first, "A"), step(asking, path),
                                                   write(asking, other, turn=turn), report(asking, other, turn=turn))]
        if change != "reworded":  # A resident cannot build a bundle, so the desk sends them to their assistant.
            assert ["Ask your assistant to build the bundle again." in words for words in told] == [True, True, False, False, False]
        assert "questions" not in read(asking, path)
    with mine(asking) as db:
        assert db.execute("SELECT count(*) FROM gap_questions").fetchone()[0] == (0 if change in ("rebuilt", "deleted") else 2)
        assert db.execute("SELECT count(*) FROM learning_events").fetchone()[0] == 0


def test_questions_of_a_cleared_gap_can_still_be_read_and_answered(asking):
    source(asking)
    path = finished(asking)
    passed(asking, path)
    first, second = (q["id"] for q in desk(asking, path).json()["questions"])
    choose(asking, path, first, "B")
    assert asking.post(path + "/clear", headers=L, json={}).json()["cleared"]
    assert [q.get("chosen") for q in desk(asking, path).json()["questions"]] == ["B", None] and read(asking, path)["questions"] == 2
    assert choose(asking, path, second, "A").json()["chosen"] == "A"
    assert asking.get("/api/arxive", headers=L).json()["entries"][0]["review_count"] == 1
    assert asking.get(path, headers=L).json()["status"] == "addressed"  # Answering does not open it again.
    for reply in (step(asking, path), write(asking, path, turn="turn_" + "0" * 32), report(asking, path, turn="turn_" + "0" * 32)):
        refused(reply, "flag_not_open")  # An assistant writes for an open gap only.


def test_no_one_reaches_the_questions_of_another_resident(asking):
    source(asking)
    path, peers = finished(asking), finished(asking, "peer")
    passed(asking, path)
    first = desk(asking, path).json()["questions"][0]["id"]
    turn = step(asking, peers, "peer").json()["turn"]
    for actor in ("peer", "guest"):
        for reply in (desk(asking, path, actor), choose(asking, path, first, "A", actor), step(asking, path, actor),
                      write(asking, path, turn=turn, actor=actor), report(asking, path, turn=turn, actor=actor)):
            assert reply.status_code == 404 and "epinephrine" not in reply.text.lower()
    refused(choose(asking, peers, first, "A", "peer"), "question_gone")  # Nor through a gap of their own.
    refused(write(asking, finished(asking, text="Anaphylaxis at home?"), turn=turn), "turn_closed")
    for reply in (desk(asking, path, "faculty"), choose(asking, path, first, "A", "faculty"), step(asking, path, "faculty")):
        assert reply.status_code == 403
    assert "chosen" not in desk(asking, path).json()["questions"][0]
    assert asking.get("/api/learning-events", headers=auth("peer")).json() == []


# --- off -----------------------------------------------------------------------------------


def test_while_they_are_off_there_is_no_trace_of_them(pilot):
    source(pilot)
    path = make_flag(pilot, "What comes first in anaphylaxis?", "Anaphylaxis")
    ready_bundle(pilot, path, explanation=STATEMENTS)  # Its check answers {"status": "ready"} and not a word more.
    assert "questions" not in read(pilot, path)
    for method, address in (("POST", "/start"), ("POST", ""), ("POST", "/check"), ("GET", ""), ("POST", "/question_1")):
        assert pilot.request(method, path + "/bundle/questions" + address, headers=L, json={}).status_code == 404


def test_switched_off_again_they_are_hidden_and_kept(asking, tmp_path):
    source(asking)
    path = finished(asking)
    passed(asking, path)
    choose(asking, path, desk(asking, path).json()["questions"][0]["id"], "A")
    shown = desk(asking, path).json()
    asking.__exit__(None, None, None)
    with TestClient(hosted_app(tmp_path / "pilot"), base_url=LOCAL_ORIGIN) as off:
        assert "questions" not in read(off, path) and desk(off, path).status_code == 404
        kept = download(off)["tables"]["gap_questions"]
        assert [(row["state"], row["chosen"]) for row in kept] == [("off", "A"), ("off", None)]
        assert all("turned practice questions off" in row["about"] and row["about"] in page(off) for row in kept)
    with TestClient(hosted_app(tmp_path / "pilot", questions=True), base_url=LOCAL_ORIGIN) as on:
        assert desk(on, path).json() == shown
    asking.__enter__()


def test_the_setting_does_nothing_in_the_personal_product(tmp_path):
    addresses = []
    for on in (False, True):
        settings = Settings(data_dir=tmp_path / "data", host="127.0.0.1", port=8765, questions_enabled=on)
        with TestClient(create_app(settings, transport_factory=refusing_factory()), base_url=LOCAL_ORIGIN) as client:
            addresses.append(client.app.openapi()["paths"].keys())
            assert client.get("/api/learning-events").json() == []
    assert addresses[0] == addresses[1] and not [path for path in addresses[1] if "questions" in path and "bundle" in path]


# --- what one result holds, what is kept and what is deleted --------------------------------


@pytest.mark.parametrize("sign", ["m", "é", "≥", "𝛼"])
def test_the_longest_questions_still_fit_into_what_an_assistant_sees(asking, sign):
    """One, two, three and four bytes for each letter, in every place that has a limit."""
    long = lambda length, first="": first + sign * (length - len(first))
    publish(asking, title="Anaphylaxis", chunks=[{"locator": "Management", "body": f"Anaphylaxis {long(500)}"}])
    path = make_flag(asking, "What comes first in anaphylaxis?", "Anaphylaxis")
    statements = [{"text": long(700, "a "), "basis": "new"}, *(quoted(long(700, f"{letter} "), long(500)) for letter in "bcdefghijklmnop")]
    assert submit(asking, path, answer(start(asking, path).json(), explanation=statements)).json()["status"] == "needs_check"
    part = {}
    while "turn" not in part:  # A bundle this long is read in parts.
        after = {"after": re.search(r"after='(.+?)'", part["read"])[1]} if part else {}
        part = asking.post(path + "/bundle/check/start", headers=L, json=after).json()
    bundle_check = {"turn": part["turn"], "corrections": [], "missing": []}
    assert asking.post(path + "/bundle/check", headers=L, json=bundle_check).json()["status"] == "ready"
    whole = [{"stem": long(900, name), "lead_in": long(159, name) + "?", "answer": choice(long(160, "a "), long(300)),
              "others": [choice(long(160, f"{one} "), long(300)) for one in "bcde"], "rests_on": [4 * n + k for k in range(1, 5)]}
             for n, name in enumerate(("x ", "y ", "z "))]

    sent = {"write": step(asking, path).json()}
    lines = [f"S{n}" for n in (*range(2, 17), 1)]  # What quotes the library comes first, should it not all fit.
    assert [s["line"] for s in sent["write"]["statements"]] == (lines if sign != "𝛼" else lines[:12])
    assert write(asking, path, *whole, turn=sent["write"]["turn"]).json()["status"] == "needs_check"
    sent["solve"] = step(asking, path).json()
    assert [q["stem"] for q in sent["solve"]["questions"]] == [q["stem"] for q in whole]
    outcome, opened = report(asking, path, {"Q1": "A", "Q2": "A", "Q3": "A"}, turn=sent["solve"]["turn"]).json(), []
    while outcome["status"] != "ready":
        part = sent[f"read {len(opened)}"] = step(asking, path).json()
        assert part["status"] == "read" and all(len(q["statements"]) == 4 and q["answer"] == "A" for q in part["questions"])
        opened.append([q["question"] for q in part["questions"]])
        unseen = [name for name in ("Q1", "Q2", "Q3") if name not in sum(opened, [])]
        if unseen:  # No one answers for a question whose answer was not sent yet.
            refused(report(asking, path, withdraw=unseen[:1], turn=part["turn"]), "question_unknown", unseen[0])
        outcome = report(asking, path, turn=part["turn"]).json()
    assert opened == {"m": [["Q1", "Q2", "Q3"]], "é": [["Q1", "Q2"], ["Q3"]]}.get(sign, [["Q1"], ["Q2"], ["Q3"]])
    assert outcome["questions"] == 3 and {name: wire(part) for name, part in sent.items() if wire(part) > RESULT_BYTES} == {}


def test_the_download_has_every_question_in_words_and_says_which_did_not_pass(asking):
    doc = source(asking)
    path, half = finished(asking), finished(asking, text="What does anaphylaxis need next?")
    write(asking, path, FIRST, REPEAT, DOSE)
    report(asking, path, {"Q1": "B", "Q2": "A", "Q3": "C"})
    assert [row["state"] for row in download(asking)["tables"]["gap_questions"]] == ["unfinished", "dropped", "unfinished"]
    report(asking, path)
    first, _ = (q["id"] for q in desk(asking, path).json()["questions"])
    choose(asking, path, first, "A")
    write(asking, half, FIRST)

    rows = download(asking)["tables"]["gap_questions"]
    bundle = next(b["id"] for b in download(asking)["tables"]["gap_bundles"] if path.endswith(b["flag_id"]))
    own = [row for row in rows if row["bundle_id"] == bundle]
    assert [(row["number"], row["state"], row["answer"], row["chosen"]) for row in own] == [
        (1, "ready", "B", "A"), (2, "dropped", "C", None), (3, "ready", "C", None)]
    assert own[0]["choices"][1] == {"letter": "B", **FIRST["answer"]} and own[0]["rests_on"] == [1, 3]
    assert own[0]["about"] == questions.NOTE and "did not pass its check. It may be wrong." in own[1]["about"]
    unfinished, = (row for row in rows if row["bundle_id"] != bundle)
    assert unfinished["state"] == "unfinished" and "its check is not finished" in unfinished["about"]
    for place, row in ((path, own[1]), (half, unfinished)):  # The download names them, and still neither can be answered.
        refused(choose(asking, place, row["id"], "A"), "question_gone")

    text = page(asking)
    for words in (FIRST["stem"], REPEAT["others"][2]["why"], "Best choice: B. You chose A on ", "Best choice: C.</p>",
                  "It rests on these statements of the explanation: 1, 2, 3.", "Practice question, incorrect", questions.NOTE,
                  own[1]["about"], unfinished["about"]):
        assert words in text, words
    visibility(asking, doc, "held")  # Then the desk shows neither the bundle nor its questions, and the download says so.
    assert [row["state"] for row in download(asking)["tables"]["gap_questions"]] == ["hidden", "dropped", "hidden", "unfinished"]
    assert "gap_questions" not in download(asking, "peer")["tables"]


def test_a_deleted_gap_takes_its_questions_and_answers_with_it(asking):
    source(asking)
    path = finished(asking)
    planted = changed(stem="Zorvexa. " + FIRST["stem"], lead_in="Which quillmark treatment comes first?")
    planted["others"] = [choice("Brantwick", "Ploverdene does not treat shock."), *FIRST["others"][1:]]
    write(asking, path, planted)
    # Brantwick now stands before the answer.
    assert report(asking, path, {"Q1": "C"}).json()["status"] == "needs_check" and report(asking, path).json()["questions"] == 1
    question = desk(asking, path).json()["questions"][0]["id"]
    choose(asking, path, question, "A")
    event, = (e["id"] for e in asking.get("/api/learning-events", headers=L).json())
    own = asking.app.state.settings.data_dir / "learners" / "private_learner"
    traces = ["zorvexa", "quillmark", "brantwick", "ploverdene", question, event]
    assert not [one for one in traces if one not in everything(own)]
    assert asking.delete(path, headers=L).status_code == 204
    assert not [one for one in traces if one in everything(asking.app.state.settings.data_dir)]
