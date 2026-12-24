"""ADR 0045: a bundle is built by the assistant from sources, checked twice, and private."""

from contextlib import closing

import pytest
from hosted import auth, pilot, publish, script, visibility  # noqa: F401
from vademecum.db import connect

BODY = (
    "Epinephrine given into the thigh muscle is the first treatment for anaphylaxis. "
    "Antihistamines relieve itching but do not reverse airway swelling or shock."
)


def source(pilot, title="Anaphylaxis", body=BODY):
    return publish(pilot, title=title, chunks=[{"locator": "Management", "body": body}])


def flag(pilot, actor="learner", text="How is anaphylaxis treated first?", topic="Anaphylaxis"):
    return pilot.post("/api/flags", headers=auth(actor), json={"text": text, "topic": topic}).json()["id"]


def build(turn, **changes):
    payload = {
        "turn": turn,
        "explanation": [
            {"text": "Give intramuscular epinephrine first.", "basis": "source", "handle": "E1",
             "quote": "Epinephrine given into the thigh muscle is the first treatment for anaphylaxis."},
            {"text": "Observe afterwards because symptoms can return.", "basis": "new"},
        ],
        "flashcards": [{"front": f"Question {n}", "back": "Epinephrine"} for n in range(3)],
        "podcast_script": script(),
    }
    return {**payload, **changes}


def start(pilot, gap, actor="learner"):
    return pilot.post(f"/api/flags/{gap}/bundle/start", headers=auth(actor), json={})


def test_bundle_is_built_checked_and_only_then_shown(pilot):
    source(pilot)
    h = auth("learner")
    assert pilot.put("/api/learner-profile", headers=h, json={"preferences": "Mechanism first", "podcast_minutes": 5}).status_code == 200
    earlier = flag(pilot, text="Sodium correction rate", topic="Hyponatremia")
    gap = flag(pilot)
    pending = start(pilot, gap).json()
    assert pending["status"] == "ready_to_build"
    assert pending["sources"] == [{"handle": "E1", "title": "Anaphylaxis", "text": BODY}]
    assert pending["gap"] == {"text": "How is anaphylaxis treated first?", "topic": "Anaphylaxis", "abbreviations": []}
    assert pending["learner"]["preferences"] == "Mechanism first" and pending["learner"]["podcast_words"] == [450, 950]
    assert pending["learner"]["earlier_gaps"] == [{"topic": "Hyponatremia", "status": "open"}]
    assert "doc_" not in str(pending) and "chn_" not in str(pending) and earlier not in str(pending)

    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(pending["turn"])).json() == {"status": "needs_check"}
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "needs_check"}
    # One turn, one submission.
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(pending["turn"])).status_code == 409

    check = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    assert check["bundle"]["explanation"][1]["basis"] == "new" and check["sources"][0]["text"] == BODY
    assert check["gap"] == pending["gap"]  # The second check knows what was asked.
    assert check["bundle"]["podcast_script"][1] == {"number": 2, **script()[1]}
    done = pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json={"turn": check["turn"], "overall": "sound"})
    assert done.json() == {"status": "ready"}
    shown = pilot.get(f"/api/flags/{gap}/bundle", headers=h).json()
    assert shown["status"] == "ready" and "Not reviewed by faculty" in shown["label"]
    assert shown["explanation"][0]["source"] == "Anaphylaxis"
    assert shown["explanation"][1]["note"] == "Goes beyond the program sources."
    assert len(shown["flashcards"]) == 3
    # No voice is installed in this test, so the script is all there is.
    assert shown["podcast"] == {"minutes": 5, "script": script(), "audio": "unavailable"}

    # What went beyond the sources is offered to the director with nothing about the resident.
    queue = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]
    assert [(p["kind"], p["body"], p["beside"]) for p in queue] == [
        ("addition", "Observe afterwards because symptoms can return.", "Anaphylaxis")]
    assert set(queue[0]) == {"id", "kind", "body", "status", "created_on", "beside", "unsure"} and len(queue[0]["created_on"]) == 10
    assert pilot.get("/api/director/proposals", headers=h).status_code == 403
    staged = pilot.post(f"/api/director/proposals/{queue[0]['id']}", headers=auth("faculty"), json={"action": "stage"}).json()
    held = pilot.get(f"/api/director/sources/{staged['document_id']}", headers=auth("faculty")).json()
    assert held["status"] == "held" and held["eligible"] == []
    assert pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"] == []


def ready_bundle(pilot, actor="learner", **flag_args):
    h = auth(actor)
    gap = flag(pilot, actor, **flag_args)
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(start(pilot, gap, actor).json()["turn"]))
    check = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    assert pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json={"turn": check["turn"], "overall": "sound"}).json() == {"status": "ready"}
    return gap


def test_a_second_assistant_reviews_new_material_before_it_becomes_a_source(pilot):
    source(pilot)
    ready_bundle(pilot)
    f = auth("faculty")
    for actor in ("learner", "other"):
        assert pilot.post("/api/director/proposals/review/start", headers=auth(actor), json={}).json().get("status") != "ready_to_review"
    pending = pilot.post("/api/director/proposals/review/start", headers=f, json={}).json()
    assert pending["status"] == "ready_to_review"
    assert pending["proposals"] == [{
        "handle": "P1", "kind": "addition", "text": "Observe afterwards because symptoms can return.",
        "beside": {"title": "Anaphylaxis", "text": BODY}}]
    assert "prop_" not in str(pending) and "doc_" not in str(pending) and "How is anaphylaxis" not in str(pending)
    review = "/api/director/proposals/review"
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "accept", "reason": "vague"}]}).status_code == 422
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P2", "verdict": "unsure"}]}).status_code == 409
    done = pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]})
    assert done.json() == {"accepted": 1, "rejected": 0, "left_for_a_person": 0}
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": []}).status_code == 409
    listed = pilot.get("/api/director/proposals", headers=f).json()
    assert listed["waiting"] == [] and listed["added"][0]["source_status"] == "active"
    added = pilot.get(f"/api/director/sources/{listed['added'][0]['document_id']}", headers=f).json()
    assert added["title"].startswith("Anaphylaxis · Addition ") and "Not reviewed by faculty" in added["attribution"]
    assert added["eligible"] == [0]

    # The new text now reaches another resident's build, and a director can still hold it.
    again = start(pilot, flag(pilot, "peer", text="Observe after anaphylaxis symptoms return", topic="Anaphylaxis symptoms return"), "peer").json()
    assert any(s["title"].startswith("Anaphylaxis · Addition") for s in again["sources"])
    visibility(pilot, added, "held")
    again = start(pilot, flag(pilot, "peer", text="Why observe after anaphylaxis?", topic="Anaphylaxis"), "peer").json()
    assert [s["title"] for s in again["sources"]] == ["Anaphylaxis"]


def test_rejected_and_unsure_proposals_never_become_sources(pilot):
    source(pilot)
    ready_bundle(pilot)
    f = auth("faculty")
    review = "/api/director/proposals/review"
    pending = pilot.post(review + "/start", headers=f, json={}).json()
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "unsure"}]}).json() == {
        "accepted": 0, "rejected": 0, "left_for_a_person": 1}
    # An unsure proposal is not asked again. It waits for the director.
    assert pilot.post(review + "/start", headers=f, json={}).json() == {"status": "empty"}
    waiting = pilot.get("/api/director/proposals", headers=f).json()["waiting"]
    assert waiting[0]["unsure"] == 1
    pilot.post(f"/api/director/proposals/{waiting[0]['id']}", headers=f, json={"action": "dismiss"})
    source(pilot, title="Sepsis", body="Give antimicrobials promptly in septic shock and reassess perfusion often.")
    h = auth("peer")
    gap = flag(pilot, "peer", text="When are antimicrobials given in septic shock?", topic="Septic shock")
    turn = start(pilot, gap, "peer").json()["turn"]
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(turn, explanation=[
        {"text": "Start antimicrobials early.", "basis": "source", "handle": "E1", "quote": "Give antimicrobials promptly in septic shock"},
        {"text": "Everything improves with enough fluid in every case.", "basis": "new"}]))
    check = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json={"turn": check["turn"], "overall": "sound"})
    pending = pilot.post(review + "/start", headers=f, json={}).json()
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "reject", "reason": "inaccurate"}]}).json()["rejected"] == 1
    listed = pilot.get("/api/director/proposals", headers=f).json()
    assert listed == {"waiting": [], "added": [], "rejected": 1}
    assert pilot.post(review + "/start", headers=f, json={}).json() == {"status": "empty"}
    # The same statement from a later bundle is not offered twice.
    ready_bundle(pilot, "peer")
    assert pilot.post(review + "/start", headers=f, json={}).json() == {"status": "empty"}


@pytest.mark.parametrize("change,kind", [
    ({"explanation": [{"text": "Give it.", "basis": "source", "handle": "E1", "quote": "Epinephrine is optional in anaphylaxis."},
                      {"text": "More.", "basis": "new"}]}, "quote_not_found"),
    ({"explanation": [{"text": "One.", "basis": "new"}, {"text": "Two.", "basis": "new"}]}, "no_source_used"),
    ({"explanation": [{"text": "Give it.", "basis": "source", "handle": "E2", "quote": "Epinephrine given into the thigh"},
                      {"text": "More.", "basis": "new"}]}, "quote_not_found"),
    ({"podcast_script": script(400)}, "podcast_length"),
    ({"podcast_script": script(1000)}, "podcast_length"),
    ({"flashcards": [{"front": "See https://example.org", "back": "x"}] * 3}, "plain_text"),
])
def test_refusals_name_the_problem_without_echoing_the_submission(pilot, change, kind):
    source(pilot)
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn, **change))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == kind
    assert "optional" not in refused.text and "example.org" not in refused.text
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=auth("learner")).json() == {"status": "none"}


@pytest.mark.parametrize("extra", [
    {"verified": True}, {"support": "evidence_supported"},
    {"podcast_script": " ".join(["epinephrine"] * 500)},                      # one long paragraph, no hosts
    {"podcast_script": [{"speaker": "Host", "text": "Hello."}] * 2},
    {"podcast_script": [{"speaker": "A", "text": "Hello.", "voice": "loud"}] * 2},
    {"pronunciations": [{"word": "MRSA", "sounds_like": "[[rate 900]] mursa"}]},  # a command to a speech engine
    {"pronunciations": [{"word": "<break/>", "sounds_like": "break"}]},
    {"pronunciations": [{"word": "dose 40", "sounds_like": "dose\u2028forty"}]},
])
def test_unknown_fields_certainty_claims_and_speech_commands_are_rejected(pilot, extra):
    source(pilot)
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn, **extra))
    assert refused.status_code == 422 and "epinephrine" not in refused.text and "900" not in refused.text


def test_short_forms_are_explained_to_the_assistant_and_to_the_resident(pilot):
    source(pilot, title="Diabetic ketoacidosis", body=(
        "Add dextrose to the fluids once glucose reaches the target range, and keep the insulin running. "
        "In diabetic ketoacidosis the ketosis takes longer to clear than the glucose."))
    h = auth("learner")
    gap = flag(pilot, text="When do I add dextrose in DKA?", topic="DKA")
    pending = start(pilot, gap).json()
    assert [s["title"] for s in pending["sources"]] == ["Diabetic ketoacidosis"]
    assert pending["gap"]["abbreviations"] == [{"short": "DKA", "meanings": ["diabetic ketoacidosis"]}]
    lines = [{"speaker": "A", "text": "The CT was normal, and the ICU called."}, *script(480)]
    payload = build(pending["turn"], podcast_script=lines, explanation=[
        {"text": "In diabetic ketoacidosis (DKA), add dextrose once glucose reaches the target range.",
         "basis": "source", "handle": "E1", "quote": "Add dextrose to the fluids once glucose reaches the target range"},
        {"text": "DKA can occur with a near-normal glucose.", "basis": "new"},
    ])
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=payload).json() == {"status": "needs_check"}
    check = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json={"turn": check["turn"], "overall": "sound"})
    shown = pilot.get(f"/api/flags/{gap}/bundle", headers=h).json()
    assert {"short": "DKA", "full": "diabetic ketoacidosis"} in shown["abbreviations"]
    assert {item["short"] for item in shown["abbreviations"]} == {"DKA", "CT", "ICU"}


def test_an_unclear_short_form_offers_every_meaning_and_guesses_none(pilot):
    source(pilot, title="Mitral stenosis", body="Mitral stenosis raises left atrial pressure over many years.")
    pending = start(pilot, flag(pilot, text="How does MS progress?", topic=None)).json()
    meanings, = pending["gap"]["abbreviations"]
    assert meanings["short"] == "MS" and {"mitral stenosis", "multiple sclerosis"} <= set(meanings["meanings"])


@pytest.mark.parametrize("problem", [
    {"part": "flashcard", "number": 2, "kind": "contradicts_sources"},
    {"part": "explanation", "number": 1, "kind": "unsafe"},
    {"part": "podcast", "number": 4, "kind": "wrong_subject"},  # for one, an abbreviation read in the wrong sense
])
def test_second_check_can_hold_but_never_promote(pilot, problem):
    source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(start(pilot, gap).json()["turn"]))
    check = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    verdict = {"turn": check["turn"], "overall": "sound",
               "problems": [problem]}
    assert pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json=verdict).json() == {"status": "held"}
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "held"}
    assert pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"] == []
    assert pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).status_code == 409


def test_an_outdated_source_becomes_a_correction_proposal(pilot):
    source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(start(pilot, gap).json()["turn"]))
    check = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    verdict = {"turn": check["turn"], "overall": "sound", "problems": [
        {"part": "source", "kind": "source_outdated", "handle": "E1", "note": "A newer guideline changed the dose."}]}
    assert pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json=verdict).json() == {"status": "ready"}
    kinds = sorted(p["kind"] for p in pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"])
    assert kinds == ["addition", "correction"]


def test_changed_source_question_or_hold_voids_the_turn(pilot):
    doc = source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    visibility(pilot, doc, "held")
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(turn))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "material_changed"
    assert start(pilot, gap).json() == {"status": "no_sources"}

    visibility(pilot, pilot.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).json(), "active")
    turn = start(pilot, gap).json()["turn"]
    pilot.patch(f"/api/flags/{gap}", headers=h, json={"text": "What comes after epinephrine in anaphylaxis?"})
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(turn)).json()["error"]["code"] == "material_changed"


def test_a_hold_or_new_version_reaches_bundles_already_shown(pilot):
    doc = source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(start(pilot, gap).json()["turn"]))
    check = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json={"turn": check["turn"], "overall": "sound"})
    listed = lambda: pilot.get("/api/pilot/gaps", headers=h).json()["items"][0]["bundle"]
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json()["status"] == "ready" and listed() == "ready"

    visibility(pilot, doc, "held")
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "outdated"}
    assert listed() == "outdated"

    # Activating it again is a new review of the source. The resident's assistant builds afresh.
    visibility(pilot, pilot.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).json(), "active")
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "outdated"}
    again = start(pilot, gap).json()
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(again["turn"])).json() == {"status": "needs_check"}


def test_bundles_profiles_and_turns_are_private_to_one_resident(pilot):
    source(pilot)
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    pilot.put("/api/learner-profile", headers=auth("learner"), json={"preferences": "Tables", "podcast_minutes": 3})
    for actor in ("peer", "guest"):
        h = auth(actor)
        assert pilot.get("/api/learner-profile", headers=h).json()["preferences"] == ""
        assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).status_code == 404
        assert start(pilot, gap, actor).status_code == 404
        mine = flag(pilot, actor)
        assert pilot.post(f"/api/flags/{mine}/bundle", headers=h, json=build(turn)).status_code == 409
    # Another site's resident has the same question and no access to this site's source.
    assert start(pilot, flag(pilot, "guest"), "guest").json() == {"status": "no_sources"}
    for path in ("/api/learner-profile", f"/api/flags/{gap}/bundle"):
        assert pilot.get(path, headers=auth("faculty")).status_code == 403


def test_bundle_leaves_with_the_flag_and_appears_in_the_export(pilot):
    source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(start(pilot, gap).json()["turn"]))
    exported = pilot.get("/api/workspace/export", headers=h).json()["tables"]
    assert len(exported["gap_bundles"]) == 1 and BODY not in str(exported)
    assert pilot.patch(f"/api/flags/{gap}", headers=h, json={"status": "addressed"}).status_code == 200
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).status_code == 409
    with closing(connect(pilot.app.state.common_database_path)) as db:
        assert "How is anaphylaxis" not in str([tuple(r) for r in db.execute("SELECT * FROM source_proposals")])
