"""ADR 0045: a bundle is built by the assistant from sources, checked twice, and private."""

import re
from contextlib import closing

import pytest
from hosted import DRAFT, auth, check, pilot, publish, script, visibility  # noqa: F401
from vademecum.db import connect
from vademecum.storage import bundles, proposals

BODY = (
    "Epinephrine given into the thigh muscle is the first treatment for anaphylaxis. "
    "Antihistamines relieve itching but do not reverse airway swelling or shock."
)


def source(pilot, title="Anaphylaxis", body=BODY, **changes):
    return publish(pilot, title=title, chunks=[{"locator": "Management", "body": body}], **changes)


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
    assert pending["learner"]["preferences"] == "Mechanism first" and pending["learner"]["podcast_words"] == {
        "least": 600, "aim": 750, "most": 900}
    assert pending["learner"]["earlier_gaps"] == [{"topic": "Hyponatremia", "status": "open"}]
    assert "doc_" not in str(pending) and "chn_" not in str(pending) and earlier not in str(pending)

    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(pending["turn"])).json()["status"] == "needs_check"
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "needs_check"}
    # One turn, one submission.
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(pending["turn"])).status_code == 409

    review = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    assert review["sources"] == pending["sources"] and review["gap"] == pending["gap"]  # The second check knows what was asked.
    assert list(review)[0] == "read" and "every source (1) and every line (20)" in review["read"]
    assert pending["rules"] == bundles.BUILD_RULES and review["rules"] == bundles.CHECK_RULES
    lines = {line.pop("line"): line for line in review["lines"]}
    assert lines["S2"] == {"text": "Observe afterwards because symptoms can return.", "basis": "new", "handle": None}
    assert lines["C1"] == {"front": "Question 0", "back": "Epinephrine"} and lines["P2"] == script()[1]
    done = pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json={"turn": review["turn"], "faults": [], "beyond": []})
    assert done.json() == {"status": "ready"}
    shown = pilot.get(f"/api/flags/{gap}/bundle", headers=h).json()
    assert shown["status"] == "ready" and "Not reviewed by faculty" in shown["label"]
    assert shown["label"].endswith(" 1 of its 2 statements goes beyond the program sources.")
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
    assert check(pilot, f"/api/flags/{gap}", actor).json() == {"status": "ready"}
    return gap


def outcome(reply):
    return tuple(reply.json()[name] for name in ("accepted", "rejected", "left_for_a_person", "waiting"))


def test_a_second_assistant_reviews_new_material_before_it_becomes_a_source(pilot):
    source(pilot)
    ready_bundle(pilot)
    f = auth("faculty")
    for actor in ("learner", "other"):
        assert pilot.post("/api/director/proposals/review/start", headers=auth(actor), json={}).json().get("status") != "ready_to_review"
    pending = pilot.post("/api/director/proposals/review/start", headers=f, json={}).json()
    assert (pending["status"], pending["waiting"]) == ("ready_to_review", 1) and list(pending)[0] == "read"
    assert pending["rules"] == proposals.REVIEW_RULES
    assert pending["proposals"] == [{
        "handle": "P1", "kind": "addition", "text": "Observe afterwards because symptoms can return.",
        "beside": {"title": "Anaphylaxis", "text": BODY, "already_added": []}}]
    assert "prop_" not in str(pending) and "doc_" not in str(pending) and "How is anaphylaxis" not in str(pending)
    review = "/api/director/proposals/review"
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "accept", "reason": "vague"}]}).status_code == 422
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P2", "verdict": "unsure"}]}).status_code == 409
    done = pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "accept"}]})
    assert outcome(done) == (1, 0, 0, 0)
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
    assert outcome(pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [
        {"handle": "P1", "verdict": "unsure"}]})) == (0, 0, 1, 0)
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
    check(pilot, f"/api/flags/{gap}", "peer")
    pending = pilot.post(review + "/start", headers=f, json={}).json()
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "reject", "reason": "inaccurate"}]}).json()["rejected"] == 1
    listed = pilot.get("/api/director/proposals", headers=f).json()
    assert listed == {"waiting": [], "added": [], "counts": {"waiting": 0, "added": 0, "rejected": 1}}
    assert pilot.post(review + "/start", headers=f, json={}).json() == {"status": "empty"}
    # The same statement from a later bundle is not offered twice.
    ready_bundle(pilot, "peer")
    assert pilot.post(review + "/start", headers=f, json={}).json() == {"status": "empty"}


def judge(pilot, verdict="accept", actor="faculty", **reason):
    """The director's assistant gives every waiting proposal the same verdict."""
    review, f = "/api/director/proposals/review", auth(actor)
    pending = pilot.post(review + "/start", headers=f, json={}).json()
    return pending, pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [
        {"handle": p["handle"], "verdict": verdict, **reason} for p in pending["proposals"]]})


def beyond(pilot, *statements, actor="learner"):
    """One checked bundle that taught these statements beyond the sources."""
    gap = flag(pilot, actor)
    turn = start(pilot, gap, actor).json()["turn"]
    first = build(turn)["explanation"][0]
    made = pilot.post(f"/api/flags/{gap}/bundle", headers=auth(actor), json=build(turn, explanation=[
        first, *({"text": text, "basis": "new"} for text in statements)]))
    assert made.status_code == 200, made.text
    assert check(pilot, f"/api/flags/{gap}", actor).json() == {"status": "ready"}


def dispute(pilot, note, handle="E1"):
    """One checked bundle whose reader found a source out of date, and a director's assistant who agreed."""
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn, explanation=build(turn)["explanation"][:1] * 2))
    assert check(pilot, f"/api/flags/{gap}", outdated=[{"handle": handle, "note": note}]).json() == {"status": "ready"}
    return judge(pilot)[0]


def sent(pilot, **gap):
    return start(pilot, flag(pilot, "peer", **gap), "peer").json().get("sources", [])


REASONS = [f"Observe the patient afterwards, reason {word}." for word in "one two three four five six seven eight nine ten".split()]


def test_the_second_assistant_hears_what_still_waits_and_what_was_already_added(pilot, monkeypatch):
    source(pilot)
    beyond(pilot, *REASONS)
    pending, done = judge(pilot)
    assert pending["waiting"] == 10 and len(pending["proposals"]) == 8
    assert outcome(done) == (8, 0, 0, 2) and "review_source_proposals" in done.json()["next"]
    monkeypatch.setattr(proposals, "_today", lambda: "2031-01-01")  # Midnight does not end a review.
    pending, done = judge(pilot, "reject", reason="restates_source")
    added = {text for p in pending["proposals"] for text in p["beside"]["already_added"]}
    assert len(added) == 8 and not added & {p["text"] for p in pending["proposals"]}
    assert outcome(done) == (0, 2, 0, 0) and "not a count of your own" in done.json()["next"]
    assert done.json()["totals"] == {"accepted": 8, "rejected": 2, "waiting_for_the_director": 0}

    # A review on another day starts its own count.
    with closing(connect(pilot.app.state.common_database_path)) as db:
        db.execute("UPDATE proposal_review_turns SET created_at = '2026-01-01T00:00:00.000Z'")
    beyond(pilot, "Observe the patient afterwards at home.")
    assert judge(pilot)[1].json()["totals"] == {"accepted": 1, "rejected": 0, "waiting_for_the_director": 0}


def test_the_second_assistant_hears_what_was_added_beside_this_source_and_no_other(pilot):
    first = source(pilot)
    beyond(pilot, REASONS[0])
    judge(pilot)
    source(pilot, body=BODY + " Call for help early.", replaces_id=first["id"])
    beyond(pilot, REASONS[1])
    assert [p["beside"]["already_added"] for p in judge(pilot)[0]["proposals"]] == [[REASONS[0]]]  # Also after a new version.
    source(pilot, title="Anaphylaxis in the clinic", body="In the clinic, anaphylaxis is treated first with epinephrine.")
    beside = dispute(pilot, SECOND_DOSE, handle="E2")["proposals"][0]["beside"]
    assert (beside["title"], beside["already_added"]) == ("Anaphylaxis in the clinic", [])


def test_the_queue_and_its_counts_belong_to_one_site(pilot):
    source(pilot)
    beyond(pilot, *REASONS[:2])
    south = pilot.post("/api/director/sources", headers=auth("other"), json={
        **DRAFT, "title": "Anaphylaxis", "chunks": [{"locator": "Management", "body": BODY}]}).json()
    visibility(pilot, south, "active", actor="other")
    beyond(pilot, "Observe the patient afterwards in the south.", actor="guest")
    counts = lambda actor: pilot.get("/api/director/proposals", headers=auth(actor)).json()["counts"]
    assert (counts("faculty")["waiting"], counts("other")["waiting"]) == (2, 1)
    pending, done = judge(pilot, actor="other")
    assert pending["waiting"] == 1 and [p["text"] for p in pending["proposals"]] == ["Observe the patient afterwards in the south."]
    assert done.json()["waiting"] == 0 and done.json()["totals"] == {"accepted": 1, "rejected": 0, "waiting_for_the_director": 0}
    pending, done = judge(pilot, "unsure")
    assert pending["waiting"] == 2 and not any(p["beside"]["already_added"] for p in pending["proposals"])
    assert done.json()["totals"] == {"accepted": 0, "rejected": 0, "waiting_for_the_director": 2}
    assert counts("other") == {"waiting": 0, "added": 1, "rejected": 0}


def test_every_proposal_of_a_batch_gets_a_verdict(pilot):
    source(pilot)
    beyond(pilot, *REASONS[:3])
    review, f = "/api/director/proposals/review", auth("faculty")
    turn = pilot.post(review + "/start", headers=f, json={}).json()["turn"]
    for handles, missing in ((["P2"], "P1, P3"), (["P1", "P2", "P3", "P4"], "none"), (["P1", "P1", "P2"], "P3"), ([], "P1, P2, P3")):
        refused = pilot.post(review, headers=f, json={"turn": turn, "verdicts": [{"handle": h, "verdict": "accept"} for h in handles]})
        assert refused.status_code == 409 and f"Missing: {missing}." in refused.json()["error"]["message"], refused.text
    assert outcome(pilot.post(review, headers=f, json={"turn": turn, "verdicts": [
        {"handle": "P3", "verdict": "accept"}, {"handle": "P1", "verdict": "unsure"},
        {"handle": "P2", "verdict": "reject", "reason": "vague"}]})) == (1, 1, 1, 0)


def test_a_statement_too_short_to_teach_is_named_and_the_batch_can_be_sent_again(pilot):
    source(pilot)
    beyond(pilot, "Observe afterwards because symptoms can return.", "Observe.")
    pending, refused = judge(pilot)
    short = next(p["handle"] for p in pending["proposals"] if p["text"] == "Observe.")
    assert refused.status_code == 409 and refused.json()["error"]["message"].startswith(f"{short} is too short")
    again = pilot.post("/api/director/proposals/review", headers=auth("faculty"), json={"turn": pending["turn"], "verdicts": [
        {"handle": p["handle"], "verdict": "unsure" if p["handle"] == short else "accept"} for p in pending["proposals"]]})
    assert outcome(again) == (1, 0, 1, 0)
    assert again.json()["totals"] == {"accepted": 1, "rejected": 0, "waiting_for_the_director": 1}


def test_an_added_statement_fills_a_free_place_and_never_a_program_sections(pilot):
    source(pilot)
    beyond(pilot, "Observe after anaphylaxis is treated first, because symptoms can return.",
           "Anaphylaxis treated first with epinephrine may still need a second dose.")
    judge(pilot)
    titles = lambda: [s["title"].split(" · ")[-1].split(" ")[0] for s in sent(pilot)]
    assert titles() == ["Anaphylaxis", "Addition", "Addition"]
    for place in ("clinic", "ward", "theatre"):
        source(pilot, title=f"Anaphylaxis in the {place}", body=f"In the {place}, anaphylaxis is treated first with epinephrine.")
    assert titles() == ["Anaphylaxis"] * 4 + ["Addition"]
    source(pilot, title="Anaphylaxis at home", body="At home, anaphylaxis is treated first with epinephrine.")
    assert titles() == ["Anaphylaxis"] * 5


def test_one_added_statement_does_not_hide_program_text_that_only_the_question_finds(pilot):
    source(pilot)
    asked = {"text": "How is anaphylaxis treated first?", "topic": "Biphasic reaction"}
    assert [s["title"] for s in sent(pilot, **asked)] == ["Anaphylaxis"]
    added = "A biphasic reaction can follow hours after the first one."
    beyond(pilot, added)
    judge(pilot)
    assert [s["text"] for s in sent(pilot, **asked)] == [BODY, added]
    assert [s["text"] for s in sent(pilot, text="What is it?", topic="Biphasic reaction")] == [added]


SECOND_DOSE = "Give a second dose of epinephrine after five minutes without improvement."


def test_a_disputed_source_is_never_sent_without_its_correction(pilot):
    disputed = source(pilot)
    dispute(pilot, SECOND_DOSE)
    for place in ("clinic", "ward", "theatre", "home", "school"):
        source(pilot, title=f"Anaphylaxis in the {place}", body=f"In the {place}, anaphylaxis is treated first with epinephrine.")
    found = sent(pilot)
    titles = [s["title"] for s in found]
    at = titles.index("Anaphylaxis")
    assert titles[at + 1].startswith("Anaphylaxis · Correction ") and found[at + 1]["text"] == SECOND_DOSE
    assert len(titles) == 6 and sum(" · " in t for t in titles) == 1  # It pushes no program text out.
    # A new version of the source keeps it.
    disputed = source(pilot, body=BODY + " Call for help early.", replaces_id=disputed["id"])
    titles = [s["title"] for s in sent(pilot)]
    assert titles[titles.index("Anaphylaxis") + 1].startswith("Anaphylaxis · Correction ")
    visibility(pilot, disputed, "held")
    assert len(sent(pilot)) == 5 and not any(" · " in s["title"] for s in sent(pilot))


def test_a_correction_never_travels_alone_and_the_latest_one_holds(pilot):
    disputed = source(pilot)
    dispute(pilot, SECOND_DOSE)
    assert [s["text"] for s in sent(pilot)] == [BODY, SECOND_DOSE]
    later = "Repeat epinephrine every five to fifteen minutes when symptoms persist."
    dispute(pilot, later, handle="E2")
    assert [s["text"] for s in sent(pilot)] == [BODY, later]
    visibility(pilot, disputed, "held")
    assert sent(pilot) == []
    # Not even when an added statement leaves room for a search among the added texts.
    visibility(pilot, pilot.get(f"/api/director/sources/{disputed['id']}", headers=auth("faculty")).json(), "active")
    beyond(pilot, REASONS[0])
    judge(pilot)
    assert [s["text"] for s in sent(pilot)] == [BODY, later, REASONS[0]]
    visibility(pilot, pilot.get(f"/api/director/sources/{disputed['id']}", headers=auth("faculty")).json(), "held")
    assert [s["text"] for s in sent(pilot)] == [REASONS[0]]


def test_a_correction_the_director_reworded_still_follows_its_source(pilot):
    source(pilot)
    dispute(pilot, SECOND_DOSE)
    added = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["added"][0]
    reworded = "Repeat the dose of epinephrine after five minutes if nothing improves."
    source(pilot, title=added["title"], body=reworded, replaces_id=added["document_id"])
    for place in ("clinic", "ward", "theatre", "home", "school"):
        source(pilot, title=f"Anaphylaxis in the {place}", body=f"In the {place}, anaphylaxis is treated first with epinephrine.")
    texts = [s["text"] for s in sent(pilot)]
    assert texts[texts.index(BODY) + 1] == reworded and SECOND_DOSE not in texts
    assert len(texts) == 6  # Five program sections. The correction takes no place, also after the rewording.


@pytest.mark.parametrize("change,kind", [
    ({"explanation": [{"text": "Give it.", "basis": "source", "handle": "E1", "quote": "Epinephrine is optional in anaphylaxis."},
                      {"text": "More.", "basis": "new"}]}, "quote_not_found"),
    ({"explanation": [{"text": "One.", "basis": "new"}, {"text": "Two.", "basis": "new"}]}, "no_source_used"),
    ({"explanation": [{"text": "Give it.", "basis": "source", "handle": "E2", "quote": "Epinephrine given into the thigh"},
                      {"text": "More.", "basis": "new"}]}, "quote_not_found"),
    ({"podcast_script": script(400)}, "podcast_length"),
    ({"podcast_script": script(1000)}, "podcast_length"),
    ({"flashcards": [{"front": "See https://example.org", "back": "x"}] * 3}, "plain_text"),
    ({"pronunciations": [{"word": "https://example.org", "sounds_like": "link"}]}, "plain_text"),
])
def test_refusals_name_the_problem_without_echoing_the_submission(pilot, change, kind):
    source(pilot)
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn, **change))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == kind
    assert "optional" not in refused.text and "example.org" not in refused.text
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=auth("learner")).json() == {"status": "none"}


@pytest.mark.parametrize("words", [575, 940])
def test_a_script_a_few_words_off_the_length_is_taken(pilot, words):
    source(pilot)
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn, podcast_script=script(words))).status_code == 200


def test_a_refusal_names_every_line_at_once(pilot):
    source(pilot)
    gap = flag(pilot)
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(start(pilot, gap).json()["turn"], explanation=[
        {"text": "One.", "basis": "source", "handle": "E1"}, {"text": "Two.", "basis": "source", "handle": "E1", "quote": "Not in there at all."},
        {"text": "Three.", "basis": "new", "handle": "E1"}, {"text": "Four.", "basis": "source", "handle": "E1"},
    ], podcast_script=script(400)))
    message = refused.json()["error"]["message"]
    for part in ("cannot cite one: explanation 3.", "Add an exact quote from the source it names: explanation 1, 4.",
                 "not in the source it names: explanation 2.", "has 400 words. Write 600 to 900, about 750."):
        assert part in message


TAUGHT = "Give intramuscular epinephrine first."


@pytest.mark.parametrize("line", [
    "The program text gives no dose for children.", "The sources do not say how long to observe.", "The excerpts leave this open.",
    "This goes beyond the sources.", "Our program recommends two doses.", "Source E1 covers the first dose.",
])
def test_a_bundle_teaches_the_topic_and_not_what_the_sources_lack(pilot, line):
    """Such a line teaches nothing, and as a proposal it would reach the library."""
    source(pilot)
    gap = flag(pilot)
    send = lambda **change: pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(start(pilot, gap).json()["turn"], **change))
    cited = build("")["explanation"][0]
    refused = send(explanation=[cited, {"text": line, "basis": "new"}], flashcards=[{"front": "First drug?", "back": TAUGHT}] * 2 + [
        {"front": "What is missing?", "back": line}], podcast_script=[*script(), {"speaker": "A", "text": line}])
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "off_topic"
    assert "explanation 2, flashcard 3, podcast line 16." in refused.json()["error"]["message"] and line not in refused.text


@pytest.mark.parametrize("line, kept", [
    ("You told me you froze at your last code.", False), ("This resident confuses the two doses.", False),
    ("Your notes ask for tables.", False), ("Ask your patient about earlier reactions.", True),
    ("Call your senior before a second dose.", True), ("Find the source of the bleeding first.", True),
    ("Control the source and drain the abscess early.", True), ("A blood transfusion program needs a second check.", True),
])
def test_an_explanation_says_nothing_about_the_resident(pilot, line, kept):
    source(pilot)
    gap = flag(pilot)
    reply = pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(start(pilot, gap).json()["turn"], explanation=[
        build("")["explanation"][0], {"text": line, "basis": "new"}]))
    assert (reply.status_code == 200) is kept, reply.text


@pytest.mark.parametrize("extra", [
    {"verified": True}, {"support": "evidence_supported"},
    {"podcast_script": " ".join(["epinephrine"] * 500)},                      # one long paragraph, no hosts
    {"podcast_script": [{"speaker": "Host", "text": "Hello."}] * 2},
    {"podcast_script": [{"speaker": "A", "text": "Hello.", "voice": "loud"}] * 2},
    {"pronunciations": [{"word": "MRSA", "sounds_like": "[[rate 900]] mursa"}]},  # a command to a speech engine
    {"pronunciations": [{"word": "dose 40", "sounds_like": "dose\u2028forty"}]},
    {"Jane Doe, 900 Elm Street": True},                                       # the name of a field is a submission, too
])
def test_unknown_fields_certainty_claims_and_speech_commands_are_rejected(pilot, extra):
    source(pilot)
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn, **extra))
    said = refused.json()["error"]
    del said["correlation_id"]  # Random digits.
    assert refused.status_code == 422 and said["fields"] and not {"epinephrine", "900"} & set(re.findall(r"\w+", str(said)))


def test_short_forms_are_explained_to_the_assistant_and_to_the_resident(pilot):
    source(pilot, title="Diabetic ketoacidosis", body=(
        "Add dextrose to the fluids once glucose reaches the target range, and keep the insulin running. "
        "In diabetic ketoacidosis the ketosis takes longer to clear than the glucose."))
    h = auth("learner")
    gap = flag(pilot, text="When do I add dextrose in DKA?", topic="DKA")
    pending = start(pilot, gap).json()
    assert [s["title"] for s in pending["sources"]] == ["Diabetic ketoacidosis"]
    assert pending["gap"]["abbreviations"] == [{"short": "DKA", "meanings": ["diabetic ketoacidosis"]}]
    lines = [{"speaker": "A", "text": "The CT was normal, and the ICU called."}, *script(700)]
    payload = build(pending["turn"], podcast_script=lines, explanation=[
        {"text": "In diabetic ketoacidosis (DKA), add dextrose once glucose reaches the target range.",
         "basis": "source", "handle": "E1", "quote": "Add dextrose to the fluids once glucose reaches the target range"},
        {"text": "DKA can occur with a near-normal glucose.", "basis": "new"},
    ])
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=payload).json()["status"] == "needs_check"
    check(pilot, f"/api/flags/{gap}")
    shown = pilot.get(f"/api/flags/{gap}/bundle", headers=h).json()
    assert {"short": "DKA", "full": "diabetic ketoacidosis"} in shown["abbreviations"]
    assert {item["short"] for item in shown["abbreviations"]} == {"DKA", "CT", "ICU"}


def test_an_unclear_short_form_offers_every_meaning_and_guesses_none(pilot):
    source(pilot, title="Mitral stenosis", body="Mitral stenosis raises left atrial pressure over many years.")
    pending = start(pilot, flag(pilot, text="How does MS progress?", topic=None)).json()
    meanings, = pending["gap"]["abbreviations"]
    assert meanings["short"] == "MS" and {"mitral stenosis", "multiple sclerosis"} <= set(meanings["meanings"])


@pytest.mark.parametrize("line", ["S1", "C2", "P4"])
def test_second_check_can_hold_but_never_promote(pilot, line):
    source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(start(pilot, gap).json()["turn"]))
    held = check(pilot, f"/api/flags/{gap}", faults=[{"line": line, "note": "The wrong drug comes first."}], beyond=[line]).json()
    assert held["status"] == "held" and held["lines"] == [line] and "correct it now" in held["next"]
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "held"}
    assert pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"] == []
    assert pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).status_code == 409


def test_a_number_that_no_source_gives_is_never_shown_as_if_one_did(pilot):
    source(pilot, body=BODY + " Observe for at least 4 hours after symptoms resolve, and longer after a severe reaction.")
    gap = flag(pilot)
    path, h = f"/api/flags/{gap}", auth("learner")
    cited = {"basis": "source", "handle": "E1", "quote": "Observe for at least 4 hours after symptoms resolve"}
    lines = [{"text": "Observe for at least six hours.", **cited}, {"text": "Biphasic reactions are uncommon.", "basis": "new"}]
    cards = [{"front": "How long is observation?", "back": "At least 4 hours."}, {"front": "Adult dose?", "back": "0.5 mg."},
             {"front": "Name 3 signs.", "back": "Two are enough here."}]
    spoken = [{"speaker": "A", "text": "Watch for four hours."}, {"speaker": "B", "text": "And a dose of point five milligrams?"}, *script()]

    # A statement that names a source cannot carry another figure.
    bad = pilot.post(path + "/bundle", headers=h, json=build(start(pilot, gap).json()["turn"], explanation=lines))
    assert bad.json()["error"]["code"] == "number_not_found" and "explanation 1." in bad.json()["error"]["message"]
    lines[0]["text"] = "Observe for at least four hours."
    made = pilot.post(path + "/bundle", headers=h, json=build(
        start(pilot, gap).json()["turn"], explanation=lines, flashcards=cards, podcast_script=spoken))
    assert made.json()["status"] == "needs_check"

    # Cards and podcast lines name no source, so the second check has to account for theirs.
    refused = check(pilot, path)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "number_not_found"
    assert "in no source: C2, P2. Compare each with the sources again." in refused.json()["error"]["message"]
    assert check(pilot, path, beyond=["C2", "P2", "C9"]).json()["error"]["code"] == "line_unknown"
    assert check(pilot, path, beyond=["C2", "P2"]).json() == {"status": "ready"}
    shown = pilot.get(path + "/bundle", headers=h).json()
    assert [card.get("beyond") for card in shown["flashcards"]] == [None, True, None]
    assert [line.get("beyond") for line in shown["podcast"]["script"][:3]] == [None, True, None]
    assert shown["label"].endswith(" 1 of its 2 statements and 2 of its flashcards and podcast lines go beyond the program sources.")


def test_the_second_check_can_take_a_source_away_from_a_statement(pilot):
    source(pilot)
    gap = flag(pilot)
    path, h = f"/api/flags/{gap}", auth("learner")
    pilot.post(path + "/bundle", headers=h, json=build(start(pilot, gap).json()["turn"], explanation=[
        {"text": "Give intramuscular epinephrine first.", "basis": "source", "handle": "E1", "quote": "Epinephrine given into the thigh muscle"},
        {"text": "Lay the person flat while it is drawn up.", "basis": "source", "handle": "E1", "quote": "the first treatment for anaphylaxis"}]))
    assert check(pilot, path, beyond=["S2"]).json() == {"status": "ready"}
    shown = pilot.get(path + "/bundle", headers=h).json()
    assert shown["explanation"][1] == {"text": "Lay the person flat while it is drawn up.", "source": None, "quote": None,
                                       "note": "Goes beyond the program sources."}
    assert "1 of its 2 statements" in shown["label"]
    waiting = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]
    assert [p["body"] for p in waiting] == ["Lay the person flat while it is drawn up."]


def test_a_number_from_the_question_is_not_a_source(pilot):
    source(pilot, body=BODY + " Give 0.5 mg to an adult.")
    gap = flag(pilot, text="Is the adult dose for anaphylaxis 5 mg?")
    path, h = f"/api/flags/{gap}", auth("learner")
    cited = {"basis": "source", "handle": "E1", "quote": "Give 0.5 mg to an adult."}
    more = {"text": "Observe afterwards.", "basis": "new"}
    refused = pilot.post(path + "/bundle", headers=h, json=build(start(pilot, gap).json()["turn"], explanation=[{"text": "Give 5 mg.", **cited}, more]))
    assert refused.json()["error"]["code"] == "number_not_found" and "The gap is not a source." in refused.text
    pilot.post(path + "/bundle", headers=h, json=build(start(pilot, gap).json()["turn"], explanation=[
        {"text": "Give 0.5 mg.", **cited}, more], flashcards=[{"front": "Adult dose?", "back": "5 mg."}] * 3))
    assert "C1, C2, C3" in check(pilot, path).json()["error"]["message"]


def test_words_the_server_sent_are_no_stray_numbers():
    """A full name and a title count as the source's own. The id in an added statement's title does not."""
    given = bundles._given([
        {"title": "COVID-19", "text": "Dexamethasone helps patients who need oxygen."},
        {"title": "Sepsis · Correction a50b61", "text": "Start with a bolus."},
        {"title": "Hypertension: the 2025 guideline", "text": "The target is lower than before."}])
    assert not bundles.stray("Coronavirus disease 2019 with low oxygen: give it.", given["E1"])
    assert bundles.stray("Hydrocortisone 50 mg.", given["E2"]) and bundles.stray("Hydrocortisone 50 mg.", given["E1"])
    assert not bundles.stray("The 2025 guideline lowers the target.", given["E3"])


def test_a_bundle_with_no_source_left_after_the_check_is_not_shown(pilot):
    source(pilot)
    gap = flag(pilot)
    path, h = f"/api/flags/{gap}", auth("learner")
    pilot.post(path + "/bundle", headers=h, json=build(start(pilot, gap).json()["turn"]))
    held = check(pilot, path, beyond=["S1"]).json()
    assert held["status"] == "held" and held["lines"] == [] and "leave the flag open" in held["next"]
    assert pilot.get(path + "/bundle", headers=h).json() == {"status": "held"}
    assert pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"] == []


def test_each_line_answers_to_the_right_source(pilot):
    """Two sources. A figure, a correction and an added statement each belong to one of them."""
    dose = "Anaphylaxis is treated first with 0.5 mg of epinephrine into the thigh."
    watch = "Once anaphylaxis is treated, first observe for 12 hours when the reaction was severe."
    source(pilot, title="Anaphylaxis dose", body=dose)
    source(pilot, title="Anaphylaxis observation", body=watch)
    gap = flag(pilot)
    path, h = f"/api/flags/{gap}", auth("learner")

    def send(first, **changes):
        pending = start(pilot, gap).json()
        named = {s["title"]: {"basis": "source", "handle": s["handle"], "quote": s["text"]} for s in pending["sources"]}
        handles.update({title: cite["handle"] for title, cite in named.items()})
        return pilot.post(path + "/bundle", headers=h, json=build(pending["turn"], explanation=[
            {"text": first, **named["Anaphylaxis dose"]}, {"text": "Severe: observe for twelve hours.", **named["Anaphylaxis observation"]},
            {"text": "Lay the patient flat.", **named["Anaphylaxis observation"]}], **changes))

    handles = {}
    assert "explanation 1." in send("Observe for 12 hours.").json()["error"]["message"]  # The other source has it.
    cards = [{"front": "Who needs 12 hours?", "back": "A severe reaction."}, {"front": "Dose?", "back": "0.5 mg."},
             {"front": "Who needs 24 hours?", "back": "Nobody."}]
    assert send("Give 0.5 mg.", flashcards=cards).status_code == 200
    assert "in no source: C3." in check(pilot, path).json()["error"]["message"]
    done = check(pilot, path, beyond=["S3", "C3"], outdated=[{"handle": handles["Anaphylaxis observation"], "note": "Four hours are enough."}])
    assert done.json() == {"status": "ready"}
    waiting = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]
    assert {(p["kind"], p["body"], p["beside"]) for p in waiting} == {
        ("addition", "Lay the patient flat.", "Anaphylaxis observation"), ("correction", "Four hours are enough.", "Anaphylaxis observation")}


def test_a_check_reports_real_lines_of_the_bundle_it_was_opened_for(pilot):
    source(pilot)
    gap = flag(pilot)
    path, h = f"/api/flags/{gap}", auth("learner")
    make = lambda **change: pilot.post(path + "/bundle", headers=h, json=build(start(pilot, gap).json()["turn"], **change))
    make(flashcards=[{"front": "Adult dose?", "back": "5 mg."}] * 3)
    assert check(pilot, path, faults=[{"line": "S9", "note": "Wrong."}]).json()["error"]["code"] == "line_unknown"
    old = pilot.post(path + "/bundle/check/start", headers=h, json={}).json()["turn"]
    for report in ({"faults": []}, {"beyond": []}, {"faults": [], "beyond": [], "overall": "unsound"}, {"faults": [{"line": "S1"}], "beyond": []}):
        assert pilot.post(path + "/bundle/check", headers=h, json={"turn": old, **report}).status_code == 422
    # A number in a line that was reported as a fault needs no second report.
    assert check(pilot, path, faults=[{"line": name, "note": "The source says 0.5 mg."} for name in ("C1", "C2", "C3")]).json()["status"] == "held"

    make()
    old = pilot.post(path + "/bundle/check/start", headers=h, json={}).json()["turn"]
    make()
    refused = pilot.post(path + "/bundle/check", headers=h, json={"turn": old, "faults": [], "beyond": []})
    assert refused.status_code == 409 and pilot.get(path + "/bundle", headers=h).json() == {"status": "needs_check"}


def test_an_outdated_source_becomes_a_correction_proposal(pilot):
    source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(start(pilot, gap).json()["turn"]))
    # A report about a source is not a fault in the bundle, so it never holds one.
    # Neither a source that was not sent nor a note with a link reaches the director.
    report = [{"handle": "E1", "note": "A newer guideline changed the dose."}, {"handle": "E4", "note": "There is no such source."},
              {"handle": "E1", "note": "See https://example.org for the new dose."}]
    assert check(pilot, f"/api/flags/{gap}", outdated=report).json() == {"status": "ready"}
    waiting = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]
    assert {(p["kind"], p["body"]) for p in waiting} == {
        ("addition", "Observe afterwards because symptoms can return."), ("correction", "A newer guideline changed the dose.")}


def test_changed_source_question_or_hold_voids_the_turn(pilot):
    doc = source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    visibility(pilot, doc, "held")
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(turn))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "material_changed"
    nothing = start(pilot, gap).json()
    assert nothing["status"] == "no_sources" and "says nothing about the rest of the subject" in nothing["next"]

    visibility(pilot, pilot.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).json(), "active")
    turn = start(pilot, gap).json()["turn"]
    pilot.patch(f"/api/flags/{gap}", headers=h, json={"text": "What comes after epinephrine in anaphylaxis?"})
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(turn)).json()["error"]["code"] == "material_changed"


def test_an_expired_turn_is_refused(pilot, monkeypatch):
    source(pilot)
    ready_bundle(pilot)  # Leaves one proposal for the director's assistant.
    gap = flag(pilot, "peer")
    path, h = f"/api/flags/{gap}", auth("peer")
    pilot.post(path + "/bundle", headers=h, json=build(start(pilot, gap, "peer").json()["turn"]))
    for module in (bundles, proposals):
        monkeypatch.setattr(module, "TURN_MINUTES", -1)
    late = [check(pilot, path, "peer"), judge(pilot)[1],
            pilot.post(path + "/bundle", headers=h, json=build(start(pilot, gap, "peer").json()["turn"]))]
    assert [(reply.status_code, reply.json()["error"]["code"]) for reply in late] == [(409, "turn_closed")] * 3
    assert pilot.get(path + "/bundle", headers=h).json() == {"status": "needs_check"}


def test_a_hold_or_new_version_reaches_bundles_already_shown(pilot):
    doc = source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(start(pilot, gap).json()["turn"]))
    check(pilot, f"/api/flags/{gap}")
    listed = lambda: pilot.get("/api/pilot/gaps", headers=h).json()["items"][0]["bundle"]
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json()["status"] == "ready" and listed() == "ready"

    visibility(pilot, doc, "held")
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "outdated"}
    assert listed() == "outdated"

    # Activating it again is a new review of the source. The resident's assistant builds afresh.
    visibility(pilot, pilot.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).json(), "active")
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "outdated"}
    again = start(pilot, gap).json()
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(again["turn"])).json()["status"] == "needs_check"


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
    assert start(pilot, flag(pilot, "guest"), "guest").json()["status"] == "no_sources"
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
