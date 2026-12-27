"""ADR 0045 and ADR 0048: the assistant reads the library, looks up and builds. Checked twice, and private."""

import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import hosted
import pytest
from hosted import (  # noqa: F401
    DRAFT,
    auth,
    check,
    pilot,
    publish,
    script,
    spoken_lines,
    visibility,
)
from vademecum.db import connect
from vademecum.storage import bundles, gap_material, proposals
from vademecum.storage.common import wire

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
        "flashcards": [{"front": f"Question {n}", "back": "Epinephrine", "rests_on": [1]} for n in range(3)],
        "podcast_script": script(),
    }
    return {**payload, **changes}


def start(pilot, gap, actor="learner", words=()):
    return hosted.start(pilot, f"/api/flags/{gap}", actor, words)


def send(pilot, gap, actor="learner", **changes):
    """Start a build and submit it with these changes."""
    return pilot.post(f"/api/flags/{gap}/bundle", headers=auth(actor), json=build(start(pilot, gap, actor).json()["turn"], **changes))


def shown(pilot, gap, actor="learner"):
    return pilot.get(f"/api/flags/{gap}/bundle", headers=auth(actor)).json()


OWN = "From your assistant. Not checked by Vademecum."
LOOKED_UP = "comes from your assistant, which was told to look it up. Vademecum did not check that."


def test_bundle_is_built_checked_and_only_then_shown(pilot):
    source(pilot)
    h = auth("learner")
    assert pilot.put("/api/learner-profile", headers=h, json={"preferences": "Mechanism first", "podcast_minutes": 5}).status_code == 200
    earlier = flag(pilot, text="Sodium correction rate", topic="Hyponatremia")
    gap = flag(pilot)
    pending = start(pilot, gap).json()
    assert pending["status"] == "ready_to_build"
    assert pending["sources"] == [{"handle": "E1", "title": "Anaphylaxis", "text": BODY}] and "next" not in pending
    assert re.fullmatch(r"[A-Z][a-z]+ 20\d\d", pending["today"])  # Which guideline is the newest depends on it.
    assert pending["gap"] == {"text": "How is anaphylaxis treated first?", "topic": "Anaphylaxis", "abbreviations": []}
    assert pending["learner"]["preferences"] == "Mechanism first" and pending["learner"]["podcast_words"] == {
        "least": 600, "aim": 750, "most": 900}
    assert pending["learner"]["earlier_gaps"] == [{"topic": "Hyponatremia", "status": "open"}]
    assert "doc_" not in str(pending) and "chn_" not in str(pending) and earlier not in str(pending)

    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(pending["turn"])).json()["status"] == "needs_check"
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).json() == {"status": "needs_check"}
    # One turn, one submission.
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(pending["turn"], podcast_script=script(700))).status_code == 409

    review = pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=h, json={}).json()
    assert review["sources"] == pending["sources"] and review["gap"] == pending["gap"]  # The second check knows what was asked.
    assert list(review)[0] == "read" and "every source (1) and every line (20)" in review["read"]
    assert pending["rules"] == bundles.BUILD_RULES and review["rules"] == bundles.CHECK_RULES
    assert review["today"] == pending["today"]
    lines = {line.pop("line"): line for line in review["lines"]}
    assert lines["S1"] == {"text": "Give intramuscular epinephrine first.", "basis": "source", "handle": "E1"}
    assert lines["S2"] == {"text": "Observe afterwards because symptoms can return.", "basis": "new"}
    assert lines["C1"] == {"front": "Question 0", "back": "Epinephrine", "rests_on": ["S1"]} and lines["P2"] == {**script()[1], "rests_on": ["S1"]}
    done = pilot.post(f"/api/flags/{gap}/bundle/check", headers=h, json={"turn": review["turn"], "corrections": [], "missing": []})
    assert done.json() == {"status": "ready"}
    shown = pilot.get(f"/api/flags/{gap}/bundle", headers=h).json()
    assert shown["status"] == "ready" and "Not reviewed by faculty" in shown["label"]
    assert shown["label"].endswith(f" 1 of its 2 statements quotes your program's library. The rest {LOOKED_UP}")
    assert shown["explanation"][0] == {"text": "Give intramuscular epinephrine first.", "source": "Anaphylaxis",
                                       "quote": "Epinephrine given into the thigh muscle is the first treatment for anaphylaxis."}
    assert shown["explanation"][1]["note"] == OWN
    assert shown["flashcards"] == [{"front": f"Question {n}", "back": "Epinephrine"} for n in range(3)]
    # No voice is installed in this test, so the script is all there is.
    assert shown["podcast"] == {"minutes": 5, "script": spoken_lines(script()), "audio": "unavailable"}

    # What the assistant wrote itself stays with the resident. The library is not taught by it.
    assert pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"] == []
    assert pilot.get("/api/director/proposals", headers=h).status_code == 403


def ready_bundle(pilot, actor="learner", **flag_args):
    gap = flag(pilot, actor, **flag_args)
    assert send(pilot, gap, actor).json()["status"] == "needs_check"
    assert check(pilot, f"/api/flags/{gap}", actor).json() == {"status": "ready"}
    return gap


def offer(pilot, *statements, site="north_internal", beside="Anaphylaxis"):
    """Statements for the library, as bundles offered them until ADR 0048. The queue still reads those."""
    with closing(connect(pilot.app.state.common_database_path)) as db:
        document, = db.execute("SELECT id FROM knowledge_documents WHERE site_id = ? AND title = ? AND status = 'active'", (site, beside)).fetchone()
        proposals.record(db, site, [{"kind": "addition", "document_id": document, "body": text} for text in statements])


AFTERWARDS = "Observe afterwards because symptoms can return."


def outcome(reply):
    return tuple(reply.json()[name] for name in ("accepted", "rejected", "left_for_a_person", "waiting"))


def test_a_second_assistant_reviews_new_material_before_it_becomes_a_source(pilot):
    source(pilot)
    offer(pilot, AFTERWARDS)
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
    offer(pilot, AFTERWARDS)
    f = auth("faculty")
    review = "/api/director/proposals/review"
    pending = pilot.post(review + "/start", headers=f, json={}).json()
    assert outcome(pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [
        {"handle": "P1", "verdict": "unsure"}]})) == (0, 0, 1, 0)
    # An unsure proposal is not asked again. It waits for the director.
    assert pilot.post(review + "/start", headers=f, json={}).json() == {"status": "empty", "waiting_for_the_director": 1}
    waiting = pilot.get("/api/director/proposals", headers=f).json()["waiting"]
    assert waiting[0]["unsure"] == 1
    pilot.post(f"/api/director/proposals/{waiting[0]['id']}", headers=f, json={"action": "dismiss"})
    offer(pilot, "Everything improves with enough fluid in every case.")
    pending = pilot.post(review + "/start", headers=f, json={}).json()
    assert pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [{"handle": "P1", "verdict": "reject", "reason": "inaccurate"}]}).json()["rejected"] == 1
    listed = pilot.get("/api/director/proposals", headers=f).json()
    assert listed == {"waiting": [], "added": [], "counts": {"waiting": 0, "added": 0, "rejected": 1}}
    assert pilot.post(review + "/start", headers=f, json={}).json() == {"status": "empty", "waiting_for_the_director": 0}
    # The same statement is not offered twice.
    offer(pilot, AFTERWARDS)
    assert pilot.post(review + "/start", headers=f, json={}).json() == {"status": "empty", "waiting_for_the_director": 0}


def test_a_waiting_note_can_be_staged_on_hold_by_the_director(pilot):
    source(pilot)
    offer(pilot, AFTERWARDS)
    f = auth("faculty")
    queue = pilot.get("/api/director/proposals", headers=f).json()["waiting"]
    assert [(p["kind"], p["body"], p["beside"]["title"]) for p in queue] == [("addition", AFTERWARDS, "Anaphylaxis")]
    assert set(queue[0]) == {"id", "kind", "body", "status", "created_on", "beside", "unsure"} and len(queue[0]["created_on"]) == 10
    staged = pilot.post(f"/api/director/proposals/{queue[0]['id']}", headers=f, json={"action": "stage"}).json()
    held = pilot.get(f"/api/director/sources/{staged['document_id']}", headers=f).json()
    assert held["status"] == "held" and held["eligible"] == []
    assert pilot.get("/api/director/proposals", headers=f).json()["waiting"] == []


def judge(pilot, verdict="accept", actor="faculty", **reason):
    """The director's assistant gives every waiting proposal the same verdict."""
    review, f = "/api/director/proposals/review", auth(actor)
    pending = pilot.post(review + "/start", headers=f, json={}).json()
    return pending, pilot.post(review, headers=f, json={"turn": pending["turn"], "verdicts": [
        {"handle": p["handle"], "verdict": verdict, **reason} for p in pending["proposals"]]})


def dispute(pilot, note, handle="E1"):
    """One checked bundle whose reader found a source out of date, and a director's assistant who agreed."""
    gap = flag(pilot)
    assert send(pilot, gap).json()["status"] == "needs_check"
    assert check(pilot, f"/api/flags/{gap}", outdated=[{"handle": handle, "note": note}]).json() == {"status": "ready"}
    return judge(pilot)[0]


def sent(pilot, **gap):
    return start(pilot, flag(pilot, "peer", **gap), "peer").json().get("sources", [])


REASONS = [f"Observe the patient afterwards, reason {word}." for word in "one two three four five six seven eight nine ten".split()]


def test_the_second_assistant_hears_what_still_waits_and_what_was_already_added(pilot, monkeypatch):
    source(pilot)
    offer(pilot, *REASONS)
    pending, done = judge(pilot)
    assert pending["waiting"] == 10 and len(pending["proposals"]) == 8
    assert outcome(done) == (8, 0, 0, 2) and "review_source_proposals" in done.json()["next"]
    monkeypatch.setattr(proposals, "today", lambda: "2031-01-01")  # Midnight does not end a review.
    pending, done = judge(pilot, "reject", reason="restates_source")
    added = {text for p in pending["proposals"] for text in p["beside"]["already_added"]}
    assert len(added) == 8 and not added & {p["text"] for p in pending["proposals"]}
    assert outcome(done) == (0, 2, 0, 0) and "not a count of your own" in done.json()["next"]
    assert done.json()["totals"] == {"accepted": 8, "rejected": 2, "waiting_for_the_director": 0}

    # A review on another day starts its own count.
    with closing(connect(pilot.app.state.common_database_path)) as db:
        db.execute("UPDATE proposal_review_turns SET created_at = '2026-01-01T00:00:00.000Z'")
    offer(pilot, "Observe the patient afterwards at home.")
    assert judge(pilot)[1].json()["totals"] == {"accepted": 1, "rejected": 0, "waiting_for_the_director": 0}


def test_a_batch_for_the_second_assistant_is_no_longer_than_what_it_sees(pilot):
    """Every proposal comes with its source and with what was added beside it. What does not fit waits for the next batch."""
    source(pilot, body="Anaphylaxis is treated first with epinephrine. " * 70)
    reasons = [f"{word.capitalize()}: " + "observe the patient afterwards, because symptoms can return within hours. " * 5
               for word in "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november".split()]
    for four in (reasons[:4], reasons[4:8]):
        offer(pilot, *four)
        judge(pilot)
    offer(pilot, *reasons[8:])
    pending, done = judge(pilot)
    count = len(pending["proposals"])
    assert wire(pending) < 39_000 and 0 < count < 6 and f"every proposal ({count})" in pending["read"]
    assert outcome(done) == (count, 0, 0, 6 - count)


def test_the_second_assistant_hears_what_was_added_beside_this_source_and_no_other(pilot):
    first = source(pilot)
    offer(pilot, REASONS[0])
    judge(pilot)
    source(pilot, body=BODY + " Call for help early.", replaces_id=first["id"])
    offer(pilot, REASONS[1])
    assert [p["beside"]["already_added"] for p in judge(pilot)[0]["proposals"]] == [[REASONS[0]]]  # Also after a new version.
    source(pilot, title="Anaphylaxis in the clinic", body="In the clinic, anaphylaxis is treated first with epinephrine.")
    beside = dispute(pilot, SECOND_DOSE, handle="E2")["proposals"][0]["beside"]
    assert (beside["title"], beside["already_added"]) == ("Anaphylaxis in the clinic", [])


def test_the_second_assistant_sees_an_added_statement_as_the_director_reworded_it(pilot):
    """Or the broad statement comes back that the director has narrowed, and it would hold as the later one."""
    source(pilot)
    dispute(pilot, SECOND_DOSE)

    def already(reason):
        offer(pilot, reason)
        return judge(pilot, "unsure")[0]["proposals"][0]["beside"]["already_added"]

    assert already(REASONS[0]) == [SECOND_DOSE]
    added = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["added"][0]
    narrower = "Outside a hospital, give a second dose of epinephrine after five minutes without improvement."
    latest = source(pilot, title=added["title"], body=narrower, replaces_id=added["document_id"])
    assert already(REASONS[1]) == [narrower]
    visibility(pilot, latest, "held")
    assert already(REASONS[2]) == []


def test_a_statement_that_became_an_article_leaves_the_batch_as_short_as_the_assistant_needs_it(pilot):
    """A director may reword at any length, with line breaks and quotation marks that take two bytes each."""
    source(pilot, body="Anaphylaxis is treated first with epinephrine. \"Again\"\n" * 200)
    offer(pilot, *REASONS)
    judge(pilot)
    judge(pilot)
    for added in pilot.get("/api/director/proposals", headers=auth("faculty")).json()["added"]:
        publish(pilot, title=added["title"], replaces_id=added["document_id"], chunks=[
            {"locator": f"Page {n}", "body": f"{added['body']} Part {n}.\n" + "\"Ανακοπή\"\n" * 1000} for n in range(3)])
    offer(pilot, "Observe the patient afterwards, reason eleven.")
    pending = judge(pilot)[0]
    already = pending["proposals"][0]["beside"]["already_added"]
    assert wire(pending) < 39_000 and wire(already) <= 8_000
    # The beginning of several, and not the whole of one.
    assert len(already) == 3 and all("Part 0." in text and text.endswith("\n\nThis source goes on.") for text in already)


def test_the_queue_and_its_counts_belong_to_one_site(pilot):
    source(pilot)
    offer(pilot, *REASONS[:2])
    south = pilot.post("/api/director/sources", headers=auth("other"), json={
        **DRAFT, "title": "Anaphylaxis", "chunks": [{"locator": "Management", "body": BODY}]}).json()
    visibility(pilot, south, "active", actor="other")
    offer(pilot, "Observe the patient afterwards in the south.", site="south_internal")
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
    offer(pilot, *REASONS[:3])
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
    offer(pilot, AFTERWARDS, "Observe.")
    pending, refused = judge(pilot)
    short = next(p["handle"] for p in pending["proposals"] if p["text"] == "Observe.")
    assert refused.status_code == 409 and refused.json()["error"]["message"].startswith(f"{short} is too short")
    again = pilot.post("/api/director/proposals/review", headers=auth("faculty"), json={"turn": pending["turn"], "verdicts": [
        {"handle": p["handle"], "verdict": "unsure" if p["handle"] == short else "accept"} for p in pending["proposals"]]})
    assert outcome(again) == (1, 0, 1, 0)
    assert again.json()["totals"] == {"accepted": 1, "rejected": 0, "waiting_for_the_director": 1}


def test_an_added_statement_fills_a_free_place_and_never_a_program_sections(pilot, monkeypatch):
    monkeypatch.setattr(gap_material, "SECTIONS", 5)
    source(pilot)
    offer(pilot, "Observe after anaphylaxis is treated first, because symptoms can return.",
          "Anaphylaxis treated first with epinephrine may still need a second dose.")
    judge(pilot)
    titles = lambda: [s["title"].split(" · ")[-1].split(" ")[0] for s in sent(pilot)]
    assert titles() == ["Anaphylaxis", "Addition", "Addition"]
    for place in ("clinic", "ward", "theatre"):
        source(pilot, title=f"Anaphylaxis in the {place}", body=f"In the {place}, anaphylaxis is treated first with epinephrine.")
    assert titles() == ["Anaphylaxis"] * 4 + ["Addition"]
    source(pilot, title="Anaphylaxis at home", body="At home, anaphylaxis is treated first with epinephrine.")
    assert titles() == ["Anaphylaxis"] * 5


def test_one_added_statement_does_not_hide_program_text_that_another_word_finds(pilot):
    source(pilot)
    asked = {"text": "How is anaphylaxis treated first?", "topic": "Biphasic reaction"}
    assert [s["title"] for s in sent(pilot, **asked)] == ["Anaphylaxis"]
    added = "A biphasic reaction can follow hours after the first one."
    offer(pilot, added)
    judge(pilot)
    assert [s["text"] for s in sent(pilot, **asked)] == [BODY, added]
    assert [s["text"] for s in sent(pilot, text="What is it?", topic="Biphasic reaction")] == [added]


SECOND_DOSE = "Give a second dose of epinephrine after five minutes without improvement."


def test_a_disputed_source_is_never_sent_without_its_correction(pilot, monkeypatch):
    disputed = source(pilot)
    dispute(pilot, SECOND_DOSE)
    monkeypatch.setattr(gap_material, "SECTIONS", 6)
    for place in ("clinic", "ward", "theatre", "home", "school"):
        source(pilot, title=f"Anaphylaxis in the {place}", body=f"In the {place}, anaphylaxis is treated first with epinephrine.")
    found = sent(pilot)
    titles = [s["title"] for s in found]
    at = titles.index("Anaphylaxis")
    assert titles[at + 1].startswith("Anaphylaxis · Correction ") and found[at + 1]["text"] == SECOND_DOSE
    assert len(titles) == 7 and sum(" · " in t for t in titles) == 1  # It takes no place from program text.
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
    offer(pilot, REASONS[0])
    judge(pilot)
    assert [s["text"] for s in sent(pilot)] == [BODY, later, REASONS[0]]
    visibility(pilot, pilot.get(f"/api/director/sources/{disputed['id']}", headers=auth("faculty")).json(), "held")
    assert [s["text"] for s in sent(pilot)] == [REASONS[0]]


def test_a_correction_holds_for_the_same_text_under_another_title(pilot):
    """The two copies are one text. Whichever is sent, its correction is, too."""
    source(pilot)
    dispute(pilot, SECOND_DOSE)
    source(pilot, title="Emergency care", body=BODY)
    gap = flag(pilot, "peer")
    found = start(pilot, gap, "peer", words=["emergency care", "anaphylaxis"]).json()["sources"]
    assert [s["title"] for s in found][0] == "Emergency care" and [s["text"] for s in found] == [BODY, SECOND_DOSE]
    # A later correction of either copy reaches a bundle that was built on the other.
    assert send(pilot, gap, "peer").json()["status"] == "needs_check" and check(pilot, f"/api/flags/{gap}", "peer").json() == {"status": "ready"}
    dispute(pilot, "Repeat epinephrine every five to fifteen minutes when symptoms persist.", handle="E2")
    assert shown(pilot, gap, "peer") == {"status": "outdated"}


@pytest.mark.parametrize("then", ["held", "reworded"])
def test_a_correction_stays_with_the_other_copy_when_the_first_is_held_or_reworded(pilot, then):
    """That is what a director does about a text an assistant disputed. The copy still says what was wrong."""
    first = source(pilot)
    dispute(pilot, SECOND_DOSE)
    source(pilot, title="Emergency care", body=BODY)
    if then == "held":
        visibility(pilot, first, "held")
    else:
        source(pilot, body="Epinephrine comes first. Repeat it when symptoms persist.", replaces_id=first["id"])
    found = start(pilot, flag(pilot, "peer"), "peer", words=["emergency care"]).json()["sources"]
    assert [s["text"] for s in found] == [BODY, SECOND_DOSE]


def test_one_correction_beside_two_sources_gives_way_beside_both(pilot):
    """The same note was accepted twice. A later one about either copy holds for both, and every build can be answered."""
    source(pilot)
    source(pilot, title="Urticaria", body="Urticaria itches and fades within a day.")
    dispute(pilot, SECOND_DOSE)
    gap = flag(pilot, text="Does urticaria fade?", topic="Urticaria")
    assert send(pilot, gap, explanation=[{"text": "It itches.", "basis": "source", "handle": "E1", "quote": "Urticaria itches and fades within a day."},
                                         {"text": "Observe.", "basis": "new"}]).json()["status"] == "needs_check"
    assert check(pilot, f"/api/flags/{gap}", outdated=[{"handle": "E1", "note": SECOND_DOSE}]).json() == {"status": "ready"}
    judge(pilot)
    later = "Repeat epinephrine every five to fifteen minutes when symptoms persist."
    dispute(pilot, later, handle="E2")
    pending = start(pilot, gap).json()
    assert [s["text"] for s in pending["sources"]] == ["Urticaria itches and fades within a day.", later]
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(pending["turn"], explanation=[
        {"text": "Repeat it when symptoms persist.", "basis": "source", "handle": "E2", "quote": later},
        {"text": "Observe.", "basis": "new"}])).json()["status"] == "needs_check"


def test_corrections_that_go_back_and_forth_come_to_an_end(pilot):
    source(pilot)
    for handle, note in (("E1", SECOND_DOSE), ("E2", "Never repeat epinephrine."), ("E2", SECOND_DOSE)):
        dispute(pilot, note, handle=handle)
    assert [s["text"] for s in sent(pilot)] == [BODY, SECOND_DOSE]
    ready_bundle(pilot, "peer")


@pytest.mark.parametrize("quoted", [0, 1, 2])
def test_the_check_gets_a_disputed_source_with_its_correction(pilot, quoted):
    """Whichever of them a statement quotes. Another source that no statement quotes stays out."""
    more = {"locator": "Afterwards", "body": "After anaphylaxis is treated first, observe the patient for several hours."}
    publish(pilot, title="Anaphylaxis", chunks=[{"locator": "Management", "body": BODY}, more])
    dispute(pilot, SECOND_DOSE)
    source(pilot, title="Urticaria", body="Urticaria itches and fades within a day.")
    gap = flag(pilot)
    pending = start(pilot, gap, words=["anaphylaxis", "urticaria"]).json()
    whole = [s for s in pending["sources"] if s["title"].startswith("Anaphylaxis")]
    assert len(whole) == 3 and len(pending["sources"]) == 4 and " · Correction " in whole[2]["title"]
    one = whole[quoted]
    pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(pending["turn"], explanation=[
        {"text": "This is taught first.", "basis": "source", "handle": one["handle"], "quote": one["text"]}, {"text": "Observe afterwards.", "basis": "new"}]))
    assert opened(pilot, gap)["sources"] == whole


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
    assert len(texts) == 7  # Six program sections, and the correction beside its own.


# --- what the assistant asks for ---------------------------------------------------------


def test_the_library_answers_to_the_words_the_assistant_names(pilot):
    """The question says "the shot". Only the assistant knows which texts that is about."""
    source(pilot)
    source(pilot, title="Epinephrine auto-injector", body="Hold the auto-injector against the thigh for several seconds.")
    source(pilot, title="Hyponatremia", body="Correct chronic hyponatremia slowly to protect the brain.")
    gap = flag(pilot, text="when do i give the shot", topic=None)
    assert start(pilot, gap).json()["sources"] == []
    found = start(pilot, gap, words=["anaphylaxis", "epinephrine auto-injector", "biphasic reaction", "ANAPHYLAXIS ", "antihistamines"]).json()
    assert [(s["handle"], s["title"]) for s in found["sources"]] == [("E1", "Anaphylaxis"), ("E2", "Epinephrine auto-injector")]


@pytest.mark.parametrize("words", [["anaphylaxis"] * 4, ["anaphylaxis"] * 21, ["anaphylaxis"] * 4 + ["x" * 81], ["anaphylaxis"] * 4 + [" "], None])
def test_a_build_needs_a_handful_of_short_words(pilot, words):
    source(pilot)
    path = f"/api/flags/{flag(pilot)}/bundle/start"
    refused = pilot.post(path, headers=auth("learner"), json={} if words is None else {"words": words})
    assert refused.status_code == 422 and "xxx" not in refused.text


def test_every_word_gets_its_best_text_before_any_gets_a_second(pilot, monkeypatch):
    for n in ("one", "two", "three"):
        source(pilot, title=f"Anaphylaxis part {n}", body=f"Anaphylaxis, part {n}: give epinephrine into the thigh.")
    source(pilot, title="Urticaria", body="Urticaria itches and fades within a day.")
    gap = flag(pilot)
    monkeypatch.setattr(gap_material, "SECTIONS", 3)
    titles = [s["title"] for s in start(pilot, gap, words=["anaphylaxis", "urticaria", "qxa", "qxb", "qxc"]).json()["sources"]]
    assert titles[1] == "Urticaria" and len(titles) == 3 and titles[0].startswith("Anaphylaxis") and titles[2].startswith("Anaphylaxis")


def test_the_texts_fit_into_one_answer(pilot, monkeypatch):
    """A long text that no longer fits is passed over, and a shorter one behind it still goes."""
    monkeypatch.setattr(bundles, "room", lambda *_: 600)
    source(pilot, title="Anaphylaxis", body="Anaphylaxis: give epinephrine. " * 13)
    source(pilot, title="Urticaria", body="Urticaria itches and fades within a day. " * 4)
    source(pilot, title="Angioedema", body="Angioedema swells without itching.")
    words = ["anaphylaxis", "urticaria", "angioedema", "qxa", "qxb"]
    assert [s["title"] for s in start(pilot, flag(pilot), words=words).json()["sources"]] == ["Anaphylaxis", "Angioedema"]


def test_what_a_correction_takes_counts_as_well(pilot, monkeypatch):
    """A disputed text goes with its correction or not at all."""
    source(pilot)
    dispute(pilot, SECOND_DOSE)
    source(pilot, title="Urticaria", body="Urticaria itches and fades within a day.")
    words, both = ["anaphylaxis", "urticaria"], [BODY, SECOND_DOSE, "Urticaria itches and fades within a day."]
    assert [s["text"] for s in start(pilot, flag(pilot), words=words).json()["sources"]] == both
    monkeypatch.setattr(bundles, "room", lambda *_: wire(BODY) + 150)
    assert [s["text"] for s in start(pilot, flag(pilot), words=words).json()["sources"]] == both[2:]


def test_a_long_text_counts_with_the_part_that_is_sent(pilot):
    """The first half is plain prose. The second half, which the words find, is full of signs that take two or three bytes."""
    words = [f"{name} syndrome" for name in ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel")]
    for word in words:
        source(pilot, title=f"Clinic guide {word[:3]}", body=f"General advice for the {word[:3]} clinic comes here. " * 115 + "\n\n" + f"{word}: ≥30 µg – ≤50 µg → “☐”. " * 140)
    pending = start(pilot, flag(pilot), words=words).json()
    assert len(pending["sources"]) > 2 and all("syndrome" in s["text"] for s in pending["sources"]) and wire(pending) < 39_000


def test_nothing_an_assistant_must_read_is_longer_than_what_it_sees(pilot):
    """A client that shows 40,000 bytes of one result cuts off the rest, and the assistant answers it unread."""
    words = [f"{name} syndrome" for name in ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet",
                                             "kilo", "lima", "mike", "november", "oscar", "papa", "quebec", "romeo", "sierra", "tango")]
    dose = "Give it when the filtration rate is ≥30 mL/min, and check the potassium after 1–2 weeks. "
    for word in words:
        source(pilot, title=word.capitalize(), body=f"{word.capitalize()}. " + dose * 20)
    pilot.put("/api/learner-profile", headers=auth("learner"), json={"preferences": "Tables. " * 150, "podcast_minutes": 20})
    for n in range(20):
        flag(pilot, text=f"Question {n}", topic="A longer clinical subject " * 4)
    gap = flag(pilot, text="How is alpha syndrome treated? " * 129, topic="Alpha syndrome")
    pending = start(pilot, gap, words=words).json()
    assert len(pending["sources"]) > 8 and wire(pending) < 39_000
    statements = [{"text": dose.strip(), "basis": "source", "handle": f"E{n}", "quote": dose.strip()} for n in range(1, 9)]
    talk = [{"speaker": "AB"[n % 2], "text": " ".join(["masking"] * 40), "rests_on": [1 + n % 8]} for n in range(75)]
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(
        pending["turn"], explanation=statements, podcast_script=talk)).json()["status"] == "needs_check"

    # The check comes in parts, and only the last one has the turn to answer it with.
    path, parts = f"/api/flags/{gap}/bundle/check/start", []
    go_on = lambda after=None: pilot.post(path, headers=auth("learner"), json={"after": after} if after else {})
    while not parts or "turn" not in parts[-1]:
        parts.append(go_on(place(parts[-1]) if parts else None).json())
        assert wire(parts[-1]) < 39_000 and parts[-1]["lines"]
        assert ("This is not everything" in parts[-1]["read"]) == ("turn" not in parts[-1])
    assert len(parts) == 2 and len(parts[0]["sources"]) == 8 and "sources" not in parts[1] and "rules" not in parts[1]
    assert [line["line"] for part in parts for line in part["lines"]] == [
        *(f"S{n}" for n in range(1, 9)), "C1", "C2", "C3", *(f"P{n}" for n in range(1, 76))]

    # Nobody gets a turn without having been sent every line as it stands now.
    first = place(parts[0])
    for invented in ("P99-" + first[-8:], "P75-" + first[-8:], first[:-8] + "0" * 8):
        assert go_on(invented).json()["error"]["code"] == "place_unknown"
    assert go_on("P75").status_code == 422
    wrong = {"line": "S1", "why": "It leaves out the cut-off.", "text": "Give it at any filtration rate."}
    answer = {"turn": parts[1]["turn"], "corrections": [wrong], "missing": []}
    assert pilot.post(f"/api/flags/{gap}/bundle/check", headers=auth("learner"), json=answer).json()["status"] == "needs_check"
    assert go_on(first).json()["error"]["code"] == "place_unknown"
    assert "S1" in named(go_on().json()) and check(pilot, f"/api/flags/{gap}").json() == {"status": "ready"}


def place(part):
    """Where a check goes on, as its result names it."""
    return re.search(r"after='(.+?)'", part["read"])[1]


def test_a_long_text_is_cut_at_the_part_that_the_word_found(pilot):
    """The gap's own words fit the first half. The assistant looked for what the second half says."""
    early = "Anaphylaxis is treated first with epinephrine. " * 125
    late = "A biphasic reaction returns hours later. " * 30
    source(pilot, title="Emergencies", body=early.strip() + "\n\n" + late.strip())
    gap = flag(pilot)
    assert [s["text"] for s in start(pilot, gap, words=["biphasic reaction"]).json()["sources"]] == [late.strip()]
    assert [s["text"] for s in start(pilot, gap).json()["sources"]] == [early.strip()]


def test_a_long_text_is_not_cut_down_to_its_heading(pilot):
    lines = "\n".join(f"Step {n} of anaphylaxis care: give epinephrine and watch the airway." for n in range(100))
    source(pilot, title="Emergencies", body="Anaphylaxis management\n\n" + lines)
    sent, = start(pilot, flag(pilot)).json()["sources"]
    assert sent["text"].startswith("Anaphylaxis management\n\nStep 0") and len(sent["text"]) > 5900


def test_a_gap_the_library_cannot_answer_is_still_taught_and_says_so(pilot):
    gap = flag(pilot)
    pending = start(pilot, gap).json()
    assert (pending["status"], pending["sources"], pending["next"]) == ("ready_to_build", [], bundles.NOTHING_FOUND)
    own = [{"text": "Give intramuscular epinephrine first.", "basis": "new"}, {"text": "Observe afterwards.", "basis": "new"}]
    made = pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(pending["turn"], explanation=own))
    assert made.json()["status"] == "needs_check" and check(pilot, f"/api/flags/{gap}").json() == {"status": "ready"}
    bundle = shown(pilot, gap)
    assert bundle["label"] == f"{bundles.LABEL} Nothing in it rests on your program's library. It {LOOKED_UP}"
    assert all(s["note"] == OWN and s["source"] is None for s in bundle["explanation"])
    assert all(card["beyond"] for card in bundle["flashcards"])


def test_a_bundle_that_only_quotes_the_library_says_so(pilot):
    source(pilot)
    gap = flag(pilot)
    quoting = f"{bundles.LABEL} All 2 statements quote your program's library."
    cards = build("")["flashcards"]
    for more, label in ((cards, quoting), ([*cards, {"front": "Adult dose?", "back": "0.5 mg.", "rests_on": [1]}],
                                           f"{quoting} Some cards or podcast lines come from your assistant. Vademecum did not check those.")):
        send(pilot, gap, explanation=build("")["explanation"][:1] * 2, flashcards=more)
        check(pilot, f"/api/flags/{gap}")
        assert shown(pilot, gap)["label"] == label


# --- what the server refuses -------------------------------------------------------------


@pytest.mark.parametrize("change,kind", [
    ({"explanation": [{"text": "Give it.", "basis": "source", "handle": "E1", "quote": "Epinephrine is optional in anaphylaxis."},
                      {"text": "More.", "basis": "new"}]}, "quote_not_found"),
    ({"explanation": [{"text": "Give it.", "basis": "source", "handle": "E2", "quote": "Epinephrine given into the thigh"},
                      {"text": "More.", "basis": "new"}]}, "quote_not_found"),
    ({"explanation": [{"text": "Give it.", "basis": "source", "handle": "E1", "quote": "phrine given into the thigh muscle"},
                      {"text": "More.", "basis": "new"}]}, "quote_not_found"),    # "indicated in" is no quote from "contraindicated in"
    ({"explanation": [{"text": "Give it.", "basis": "source", "handle": "E1", "quote": "Epinephrine given into the thigh musc"},
                      {"text": "More.", "basis": "new"}]}, "quote_not_found"),
    ({"flashcards": [{"front": "First drug?", "back": "Epinephrine", "rests_on": [3]}] * 3}, "statement_unknown"),
    ({"podcast_script": [*script(), {"speaker": "A", "text": "Give it.", "rests_on": [1, 9]}]}, "statement_unknown"),
    ({"outdated": [{"handle": "E4", "note": "Give a second dose after five minutes."}]}, "source_unknown"),
    ({"outdated": [{"handle": "E1", "note": "This resident was told to give a second dose."}]}, "off_topic"),
    ({"outdated": [{"handle": "E1", "note": "The resident froze before the second dose."}]}, "off_topic"),
    ({"outdated": [{"handle": "E1", "note": "See https://example.org for the new dose."}]}, "off_topic"),
    ({"podcast_script": script(400)}, "podcast_length"),
    ({"podcast_script": script(1000)}, "podcast_length"),
    ({"flashcards": [{"front": "See https://example.org", "back": "x", "rests_on": [1]}] * 3}, "plain_text"),
    ({"pronunciations": [{"word": "https://example.org", "sounds_like": "link"}]}, "plain_text"),
    ({"flashcards": [{"front": "See www.example.org", "back": "x", "rests_on": [1]}] * 3}, "plain_text"),
    ({"flashcards": [{"front": "First drug?", "back": "Epinephrine (PMID 1234567)", "rests_on": [1]}] * 3}, "plain_text"),
    ({"outdated": [{"handle": "E1", "note": "The new dose is on example.org."}]}, "off_topic"),
])
def test_refusals_name_the_problem_without_echoing_the_submission(pilot, change, kind):
    source(pilot)
    gap = flag(pilot)
    refused = send(pilot, gap, **change)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == kind, refused.text
    assert not re.search("optional|example.org|second dose|muscle", refused.text)
    assert shown(pilot, gap) == {"status": "none"}


@pytest.mark.parametrize("text, quote, whole", [
    ("Take 2.5 mg every morning.", "5 mg every morning.", False), ("Take 2.5 mg every morning.", "2.5 mg every morning.", True),
    ("Lower it by 5–10 mmol/L a day.", "10 mmol/L a day.", False), ("The dose limit is 5 mg/kg each day.", "The dose limit is 5 mg", False),
    ("Treatment runs for 5.5 days.", "Treatment runs for 5", False), ("Start beta-blocker therapy early.", "blocker therapy early.", False),
    ("It is contraindicated in heart failure.", "indicated in heart failure.", False),
    ("It is not indicated in heart failure.", "indicated in heart failure.", False),
    ("It isn’t the best choice in heart failure.", "the best choice in heart failure.", False),
    ("It is not indicated in heart failure.", "not indicated in heart failure.", True),
    ("Do not wait; give epinephrine at once.", "give epinephrine at once.", True),
    ("Never delay it. It is indicated in heart failure.", "It is indicated in heart failure.", True),
    ("Not indicated in heart failure, but indicated in heart failure with shock.", "indicated in heart failure", True),
    ("**Dose:** 5 mg every morning.", "5 mg every morning.", True), ("Too short.", "Too short.", False),
    ("Give a dose up to 2.5 mg daily.", "Give a dose up to 2.", False), ("Take 2.5 mg daily for adults.", ".5 mg daily for adults.", False),
    ("Take 10 to 20 mg daily for adults.", "20 mg daily for adults.", False), ("Start with a dose of 10 to 20 mg.", "Start with a dose of 10", False),
    ("Take 10 – 20 mg daily for adults.", "20 mg daily for adults.", False), ("Take 5 mg to 10 mg daily for adults.", "10 mg daily for adults.", False),
    ("Stop below <30 mL/min of filtration.", "30 mL/min of filtration.", False), ("It falls by 10% in a week.", "It falls by 10", False),
    ("Stop above a rate of 30\n- 10 mg daily for adults.", "10 mg daily for adults.", True),
    ("Epinephrine is the first treatment.1 Antihistamines come later.", "Epinephrine is the first treatment", True),
    ("2.Give epinephrine into the thigh.", "Give epinephrine into the thigh.", True),
    ("Why are steroids not advised? Epinephrine is the first treatment.", "Epinephrine is the first treatment.", True),
    ("Do not delay! Epinephrine is the first treatment.", "Epinephrine is the first treatment.", True),
    ("Do not wait — epinephrine is the first treatment.", "epinephrine is the first treatment.", True),
    ("| Never | Give epinephrine at once |", "Give epinephrine at once", True),
    ("It is not\nadvised in heart failure.", "advised in heart failure.", False), ("It is contra-\nindicated in heart failure.", "indicated in heart failure.", False),
    ("Take 10 to\n20 mg daily for adults.", "20 mg daily for adults.", False), ("Take 10-\n20 mg daily for adults.", "20 mg daily for adults.", False),
    ("Do not exceed\n20 mg daily for adults.", "20 mg daily for adults.", False), ("Do not delay it\nGive epinephrine at once.", "Give epinephrine at once.", True),
])
def test_a_quote_is_whole_words_and_figures_with_the_not_before_them(text, quote, whole):
    assert bundles._quoted({"handle": "E1", "quote": quote}, {"E1": text}) is whole


@pytest.mark.parametrize("line, plain", [
    ("Give 5 L.Net balance comes next.", True), ("Compare e.g. dobutamine.", True), ("Look at uptodate.com first.", False),
    ("It was shown in NCT01234567.", False), ("See doi 10.1000/182.", False), ("The pmid is known.", False),
    ("See PMC7096777.", False), ("See PMID12345678.", False), ("See 10.1056/NEJMoa2034577.", False), ("It was NCT 02642419.", False),
    ("It was ISRCTN12345678.", False), ("Look at sign.ac.uk first.", False), ("Look at escardio.eu first.", False),
    ("The ratio was 10.5000 then.", True), ("NCT stands for nasal cooling therapy.", True),
])
def test_an_address_or_article_number_is_no_plain_text(line, plain):
    assert bundles._plain(line) is plain


@pytest.mark.parametrize("words", [575, 940])
def test_a_script_a_few_words_off_the_length_is_taken(pilot, words):
    source(pilot)
    assert send(pilot, flag(pilot), podcast_script=script(words)).status_code == 200


def test_a_refusal_names_every_line_at_once_and_the_turn_stays_open(pilot):
    source(pilot)
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn, explanation=[
        {"text": "One.", "basis": "source", "handle": "E1"}, {"text": "Two.", "basis": "source", "handle": "E1", "quote": "Not in there at all."},
        {"text": "Three.", "basis": "new", "handle": "E1"}, {"text": "Four.", "basis": "source", "handle": "E1"},
    ], flashcards=[{"front": "One?", "back": "One.", "rests_on": [5]}] * 3, podcast_script=[*script(396), {"speaker": "A", "text": "Look at uptodate.com next."}],
        pronunciations=[{"word": "PMID 1234567", "sounds_like": "number"}], outdated=[{"handle": "E7", "note": "Other."}]))
    message = refused.json()["error"]["message"]
    for part in ("no such source: E7.", "cannot cite a source: explanation 3.", "Add an exact quote from the source it names: explanation 1, 4.",
                 "not in the source it names: explanation 2.", "does not have: C1, C2, C3.", "has 400 words. Write 600 to 900, about 750.",
                 "or record identifiers: podcast line 9, pronunciation 1."):
        assert part in message, message
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn)).json()["status"] == "needs_check"


TAUGHT = "Give intramuscular epinephrine first."


@pytest.mark.parametrize("line", [
    "The program text gives no dose for children.", "The sources do not say how long to observe.", "The excerpts leave this open.",
    "This goes beyond the sources.", "Our program recommends two doses.", "Source E1 covers the first dose.", "The library gives no dose.",
    "According to the source, rest comes first.", "The source says that rest comes first.", "As the learner notes ask, here is a table.",
])
def test_a_bundle_teaches_the_topic_and_not_what_the_sources_lack(pilot, line):
    source(pilot)
    cited = build("")["explanation"][0]
    refused = send(pilot, flag(pilot), explanation=[cited, {"text": line, "basis": "new"}], flashcards=[
        {"front": "First drug?", "back": TAUGHT, "rests_on": [1]}] * 2 + [{"front": "What is missing?", "back": line, "rests_on": [2]}],
        podcast_script=[*script(), {"speaker": "A", "text": line}])
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "off_topic"
    assert "explanation 2, flashcard 3, podcast line 16." in refused.json()["error"]["message"] and line not in refused.text


@pytest.mark.parametrize("line, kept", [
    ("You told me you froze at your last code.", False), ("This resident confuses the two doses.", False),
    ("Your notes ask for tables.", False), ("Ask your patient about earlier reactions.", True),
    ("Call your senior before a second dose.", True), ("Find the source of the bleeding first.", True),
    ("Choose embolization or surgery according to the source of the bleeding.", True),
    ("Control the source and drain the abscess early.", True), ("Removing the source gives the best result.", True), ("A blood transfusion program needs a second check.", True),
])
def test_an_explanation_says_nothing_about_the_resident(pilot, line, kept):
    source(pilot)
    reply = send(pilot, flag(pilot), explanation=[build("")["explanation"][0], {"text": line, "basis": "new"}])
    assert (reply.status_code == 200) is kept, reply.text


@pytest.mark.parametrize("note", [  # Everyone in these notes is invented.
    "The resident froze when a second dose was due.", "My resident asked whether a second dose is needed.",
    "She has trouble with the timing of the second dose.", "He waited too long for the second dose.",
    "Give a second dose after five minutes, which came up last night.", "A 54-year-old man on 7 West needed a second dose.",
    "The patient on 7 West needed a second dose.", "The patient in room 12 needed a second dose.", "This patient needed a second dose.",
    "A 54 year old with wheezing needed a second dose.", "A 72 y/o woman needed a second dose.",
    "A 54-year-old previously healthy woman needed a second dose.", "A learner mixed up the two doses.",
    "The intern believed that one dose is enough.", "One resident believed that one dose is enough.", "Our trainee gave only one dose.",
    "The second-year resident waited too long for the second dose.", "The on-call resident waited too long for the second dose.",
    "Resident was unsure about the second dose.", "The resident's belief that one dose is enough is wrong.",
    "The resident thinks nursing home patients need treatment for bacteriuria.", "The user asked about the second dose.",
    "A PGY-2 asked about the second dose.", "Her question was about the second dose.", "His question was about the second dose.",
    "Explain to him that a second dose follows.", "A second dose follows after five minutes, not ten as in his notes.",
    "In our clinic a second dose follows after five minutes.", "I think a second dose follows after five minutes.",
    "I've learned that a second dose follows.", "Yesterday the second dose came too late.", "A second dose was needed this morning.",
    "A second dose was missed last week.",
    "67M with cirrhosis needed a second dose.", "In a 54F who had wheezing the second dose came late.", "67yo F with sepsis got only one liter.",
    "Give fluids first. 81F admitted with urosepsis got none.", "The second dose was missed in 72 y.o. woman.",
    "The 67-year-old with a GI bleed needed a second dose.", "The patient went from room 5 to surgery without a second dose.",
    "One of the residents struggles with the second dose.", "One of the second-year residents gave only one dose.",
    # These two are meant in general. The refusal says what to write in another way.
    "A pregnant patient should continue her levothyroxine and raise the dose by about 30%.",
    "A woman who plans pregnancy should stop her ACE inhibitor before conception.",
])
def test_a_note_to_the_director_speaks_of_no_single_person(note):
    (kind, message), = bundles._check_notes([{"handle": "E1", "note": note}], {"E1"})
    assert kind == "off_topic" and message.endswith("the outdated note for E1.") and note not in message
    assert "a single person (she, her, his)" in message


@pytest.mark.parametrize("note", [
    "Nursing home residents without symptoms need no urine culture.", "The nursing home resident with a fever needs a prompt evaluation.",
    "A resident of a nursing home with a new fever needs an evaluation.", "A resident in a skilled nursing facility needs the vaccine once.",
    "Screen each resident of a long-term care facility during an outbreak.", "Resident macrophages clear the debris.",
    "The resident skin flora causes most contaminated cultures.", "In HER2-positive breast cancer, add trastuzumab.",
    "HER-2 is tested in every new gastric cancer.", "Her2/neu amplification predicts a response.",
    "Class I antiarrhythmic drugs are avoided after a myocardial infarction.", "This is a class I recommendation.",
    "Troponin I rises within three hours.", "Mobitz I block rarely needs a pacemaker.", "Factor I deficiency is rare.",
    "In men older than 50 years, start with a discussion.", "Women in their first trimester should avoid trimethoprim.",
    "Screen 65-year-old women for osteoporosis.", "Adults 65 years old and older need the high-dose vaccine.",
    "Adults 60 years old with one risk factor qualify for the vaccine.", "In people 75 years old, start with half the dose.",
    "The patient should stop solid food six hours before anesthesia.", "A patient with a mild rash after penicillin can take a cephalosporin.",
    "The patient may drive after six months if he or she has no seizure.", "The patient takes his or her inhaler twice a day.",
    "In this patient population, aspirin adds bleeding without benefit.", "A block below the bundle of His needs a pacemaker.",
    "His bundle pacing is an alternative to biventricular pacing.", "His-Purkinje disease needs a pacemaker.",
    "Rifaximin added to lactulose prevents recurrent HE.", "A 10-year-old bioprosthetic valve may fail.",
    "The 15-year-old recommendation for daily aspirin no longer holds.", "Ask about symptoms in the last week.",
    "The last week of a taper is given every other day.", "In 7 North American trials the drug lowered mortality.",
    "Bed rest is no longer advised for back pain.", "Patients and their families should know the warning signs.",
    "Raise the head of the bed 30 degrees to prevent pneumonia.", "Keep the head of the bed 30–45° during tube feeding.",
    "Raise the head of the bed 6 inches for reflux at night.", "Raise the head of the bed 15 to 20 cm for reflux at night.",
    "The sheet is changed daily in the burn ward 2 weeks after grafting.",
    "Hypothermia is a temperature below 95 F with confusion.", "Adults 65 years old with M protein need a second test.",
    "If one of the residents of a nursing home has influenza, treat all of them.",
    "Pregnant patients should continue levothyroxine and raise the dose by about 30%.",
    "Women who plan pregnancy should stop ACE inhibitors before conception.",
])
def test_a_general_note_reaches_the_director(note):
    assert bundles._check_notes([{"handle": "E1", "note": note}], {"E1"}) == []


def test_a_personal_note_from_the_second_check_is_refused_and_the_check_can_be_answered_again(pilot):
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap)
    report = {"turn": opened(pilot, gap)["turn"], "corrections": [], "missing": []}
    answer = lambda note: pilot.post(f"/api/flags/{gap}/bundle/check", headers=auth("learner"), json={**report, "outdated": [{"handle": "E1", "note": note}]})
    refused = answer("The resident froze when a second dose was due.")
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "off_topic" and "froze" not in refused.text
    assert answer(SECOND_DOSE).json() == {"status": "ready"}
    assert [p["body"] for p in pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]] == [SECOND_DOSE]


@pytest.mark.parametrize("extra", [
    {"verified": True}, {"support": "evidence_supported"},
    {"flashcards": [{"front": "Dose?", "back": "900 mcg"}] * 3},              # a card that names no statement
    {"flashcards": [{"front": "Dose?", "back": "900 mcg", "rests_on": []}] * 3},
    {"podcast_script": " ".join(["epinephrine"] * 500)},                      # one long paragraph, no hosts
    {"podcast_script": [{"speaker": "Host", "text": "Hello."}] * 2},
    {"podcast_script": [{"speaker": "A", "text": "Hello.", "voice": "loud"}] * 2},
    {"pronunciations": [{"word": "MRSA", "sounds_like": "[[rate 900]] mursa"}]},  # a command to a speech engine
    {"pronunciations": [{"word": "dose 40", "sounds_like": "dose\u2028forty"}]},
    {"Jane Doe, 900 Elm Street": True},                                       # the name of a field is a submission, too
])
def test_unknown_fields_certainty_claims_and_speech_commands_are_rejected(pilot, extra):
    source(pilot)
    refused = send(pilot, flag(pilot), **extra)
    said = refused.json()["error"]
    del said["correlation_id"]  # Random digits.
    assert refused.status_code == 422 and said["fields"] and not {"epinephrine", "900"} & set(re.findall(r"\w+", str(said)))


def test_short_forms_are_explained_to_the_assistant_and_to_the_resident(pilot):
    source(pilot, title="Diabetic ketoacidosis", body=(
        "Add dextrose to the fluids once glucose reaches the target range, and keep the insulin running. "
        "In diabetic ketoacidosis the ketosis takes longer to clear than the glucose."))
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
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=payload).json()["status"] == "needs_check"
    check(pilot, f"/api/flags/{gap}")
    abbreviations = shown(pilot, gap)["abbreviations"]
    assert {"short": "DKA", "full": "diabetic ketoacidosis"} in abbreviations
    assert {item["short"] for item in abbreviations} == {"DKA", "CT", "ICU"}


def test_an_unclear_short_form_offers_every_meaning_and_guesses_none(pilot):
    source(pilot, title="Mitral stenosis", body="Mitral stenosis raises left atrial pressure over many years.")
    pending = start(pilot, flag(pilot, text="How does MS progress?", topic=None)).json()
    meanings, = pending["gap"]["abbreviations"]
    assert meanings["short"] == "MS" and {"mitral stenosis", "multiple sclerosis"} <= set(meanings["meanings"])


# --- the second check --------------------------------------------------------------------


def opened(pilot, gap, actor="learner"):
    return pilot.post(f"/api/flags/{gap}/bundle/check/start", headers=auth(actor), json={}).json()


def named(pending):
    return {line["line"]: line for line in pending["lines"]}


def mine(pilot):
    """The one resident's own database."""
    file, = pilot.app.state.common_database_path.parent.glob("learners/*/vademecum.sqlite3")
    return sqlite3.connect(file, timeout=0)


OBSERVE = BODY + " Observe for at least 4 hours after symptoms resolve, and longer after a severe reaction."
CITED = {"basis": "source", "handle": "E1", "quote": "Observe for at least 4 hours after symptoms resolve"}


def test_the_check_writes_a_wrong_line_again_and_only_the_changes_are_read_once_more(pilot):
    source(pilot, body=OBSERVE)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    send(pilot, gap, explanation=[
        {"text": "Give intramuscular epinephrine first.", "basis": "source", "handle": "E1", "quote": "Epinephrine given into the thigh muscle"},
        {"text": "Give an antihistamine before epinephrine.", "basis": "new"},
        {"text": "Biphasic reactions are uncommon.", "basis": "new"},
    ], flashcards=[{"front": "What comes first?", "back": "Epinephrine", "rests_on": [1]}, {"front": "And before it?", "back": "An antihistamine", "rests_on": [1, 2]},
                   {"front": "How common is a second wave?", "back": "Uncommon", "rests_on": [3]}],
        podcast_script=[{"speaker": "A", "text": "The antihistamine goes first.", "rests_on": [2]}, *script()])
    fix = check(pilot, path, corrections=[
        {"line": "S2", "why": "The order is reversed.", "text": "Observe for at least four hours afterwards.", "handle": "E1", "quote": CITED["quote"]},
        {"line": "P1", "why": "It repeats the reversed order.", "text": "Then watch for four hours."}])
    assert fix.json() == {"status": "needs_check", "next": bundles.CHANGED}
    assert shown(pilot, gap) == {"status": "needs_check"}  # Nothing that changed is shown unread.

    again = opened(pilot, gap)
    lines = named(again)
    assert list(lines) == ["S1", "S2", "C2", "P1"]  # The two that changed, the card that rests on one, and what that card rests on.
    assert [name for name, line in lines.items() if line.get("changed")] == ["S2", "P1"]
    assert lines["S2"]["text"] == "Observe for at least four hours afterwards." and lines["S2"]["handle"] == "E1"
    assert lines["C2"]["rests_on"] == ["S1", "S2"] and "every line (4)" in again["read"] and "Only what you changed is here" in again["read"]
    # A card has two sides. One can be put right alone.
    assert check(pilot, path, corrections=[{"line": "C2", "why": "It still names the old order.", "front": "And afterwards?", "back": "Observation"}]).json()["status"] == "needs_check"
    assert [name for name, line in named(opened(pilot, gap)).items() if line.get("changed")] == ["C2"]
    assert check(pilot, path).json() == {"status": "ready"}
    bundle = shown(pilot, gap)
    assert [s["text"] for s in bundle["explanation"]] == [
        "Give intramuscular epinephrine first.", "Observe for at least four hours afterwards.", "Biphasic reactions are uncommon."]
    assert bundle["explanation"][1]["source"] == "Anaphylaxis" and " 2 of its 3 statements quote " in bundle["label"]
    assert bundle["flashcards"][1] == {"front": "And afterwards?", "back": "Observation"}
    assert "changed" not in str(bundle) and "why" not in str(bundle)


def test_a_spoken_line_that_names_no_statement_is_the_assistants_and_is_read_again(pilot):
    """It may state a fact, and it may repeat a statement that was wrong. One question alone states nothing."""
    source(pilot)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    talk = [{"speaker": "A", "text": "Antihistamines never save a life here."}, {"speaker": "B", "text": "So, what comes first?"},
            {"speaker": "B", "text": "Steroids come first, and epinephrine can wait. Why is that?"}, {"speaker": "B", "text": "So steroids come first, right?"},
            {"speaker": "B", "text": "And they never wait, do they?"}, *script()]
    send(pilot, gap, podcast_script=talk, explanation=build("")["explanation"][:1] * 2)
    check(pilot, path, corrections=[{"line": "S2", "why": "It repeats the first.", "text": "Observe for several hours."}])
    assert list(named(opened(pilot, gap))) == ["S2", "P1", "P2", "P3", "P4", "P5"]
    check(pilot, path, corrections=[{"line": "P2", "why": "Unclear.", "text": "What do you give first?"}])
    assert list(named(opened(pilot, gap))) == ["P2"]  # No statement changed, so nothing else can be wrong because of it.
    check(pilot, path)
    assert [line.get("beyond") for line in shown(pilot, gap)["podcast"]["script"][:6]] == [True, None, True, True, True, None]


def test_a_corrected_figure_is_looked_for_where_no_one_said_it_was_repeated(pilot):
    """A card and a spoken line say the old dose but name only the other statement. Another card has nothing to do with it."""
    source(pilot, body=OBSERVE)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    send(pilot, gap, explanation=[{"text": "Give 5 mg of epinephrine into the thigh.", "basis": "new"}, {"text": "Observe for at least four hours.", **CITED}],
         flashcards=[{"front": "What comes first?", "back": "5 mg into the thigh, then 4 hours of observation.", "rests_on": [2]},
                     {"front": "How long is observation?", "back": "At least 4 hours.", "rests_on": [2]}, {"front": "Where?", "back": "The thigh.", "rests_on": [2]}],
         podcast_script=[{"speaker": "B", "text": "To sum up: five milligrams into the thigh, then four hours.", "rests_on": [2]}, *script()])
    assert not any("look" in line for line in named(opened(pilot, gap)).values())
    check(pilot, path, corrections=[{"line": "S1", "why": "Ten times the dose.", "text": "Give 0.5 mg of epinephrine into the thigh."}])
    lines = named(opened(pilot, gap))
    assert {name for name, line in lines.items() if "look" in line} == {"C1", "P1"} and not {"C2", "C3"} & lines.keys()


def test_a_line_is_written_again_once(pilot):
    source(pilot)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    send(pilot, gap)
    dose, who = ({"line": "S1", "why": "x", "text": text} for text in ("Give 0.5 mg of epinephrine.", "Give epinephrine to adults."))
    refused = check(pilot, path, corrections=[dose, who])
    assert refused.json()["error"]["code"] == "line_twice" and refused.json()["error"]["message"].endswith(": S1.")
    sides = [{"line": "C1", "why": "x", "front": "What comes first?"}, {"line": "C1", "why": "x", "back": "Epinephrine into the thigh"}]
    assert check(pilot, path, corrections=sides).json()["status"] == "needs_check"
    card = named(opened(pilot, gap))["C1"]
    assert (card["front"], card["back"]) == ("What comes first?", "Epinephrine into the thigh")


def test_a_corrected_line_can_rest_on_other_statements_and_teach_a_new_word(pilot):
    source(pilot)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    send(pilot, gap)
    fix = {"line": "C1", "why": "It asks what the second statement says.", "front": "And afterwards?", "back": "Observation"}
    for wrong in ({**fix, "rests_on": []}, {"line": "S1", "why": "x", "text": "Give it.", "rests_on": [2]}):
        assert check(pilot, path, corrections=[wrong]).status_code == 422
    assert check(pilot, path, corrections=[{**fix, "rests_on": [3]}]).json()["error"]["code"] == "statement_unknown"
    said = {"word": "glucagon", "sounds_like": "GLOO kuh gon"}
    spoken = {"line": "P1", "why": "It names the wrong drug.", "text": "Glucagon helps when a beta blocker stands in the way.", "rests_on": [2]}
    assert check(pilot, path, corrections=[{**fix, "rests_on": [2]}, spoken], pronunciations=[said]).json()["status"] == "needs_check"
    lines = named(opened(pilot, gap))
    assert lines["C1"]["rests_on"] == lines["P1"]["rests_on"] == ["S2"] and list(lines) == ["S2", "C1", "P1"]
    check(pilot, path)
    bundle = shown(pilot, gap)
    assert [card.get("beyond") for card in bundle["flashcards"]] == [True, None, None] and bundle["podcast"]["script"][0]["beyond"]
    with closing(mine(pilot)) as db:
        assert json.loads(db.execute("SELECT pronunciations FROM gap_bundles").fetchone()[0]) == [said]


def test_a_check_and_a_correction_never_cross(pilot, monkeypatch):
    """While lines are read for one check, no other assistant can change them. Its turn would stand for lines it never saw."""
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap)
    plain, refused = bundles._lines, []

    def meanwhile(*given):
        with closing(mine(pilot)) as other:
            try:
                other.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError:
                refused.append(True)
        return plain(*given)

    monkeypatch.setattr(bundles, "_lines", meanwhile)
    assert opened(pilot, gap)["turn"] and refused == [True]


def test_a_bundle_from_before_the_lines_named_their_statements_can_still_be_checked(pilot):
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap)
    with closing(mine(pilot)) as db:
        for part in ("flashcards", "podcast_script"):
            lines = json.loads(db.execute(f"SELECT {part} FROM gap_bundles").fetchone()[0])
            db.execute(f"UPDATE gap_bundles SET {part} = ?", (json.dumps([{k: v for k, v in line.items() if k != "rests_on"} for line in lines]),))
        db.commit()
    assert check(pilot, f"/api/flags/{gap}").json() == {"status": "ready"}
    assert all(card["beyond"] for card in shown(pilot, gap)["flashcards"])


@pytest.mark.parametrize("correction, kind", [
    ({"line": "S1", "text": "Observe for six hours.", "handle": "E1", "quote": CITED["quote"]}, "number_not_found"),
    ({"line": "S1", "text": "Observe for four hours.", "handle": "E1", "quote": "Observe for at least 6 hours"}, "quote_not_found"),
    ({"line": "S1", "text": "Observe for four hours.", "quote": CITED["quote"]}, "quote_not_found"),        # It names no source.
    ({"line": "S1", "text": "The library says four hours."}, "off_topic"),
    ({"line": "S1", "text": "See https://example.org."}, "plain_text"),
    ({"line": "S1", "back": "Four hours."}, "line_unfit"), ({"line": "C1", "text": "Four hours."}, "line_unfit"),
    ({"line": "C1"}, "line_unfit"), ({"line": "P1", "front": "Four hours."}, "line_unfit"),
    ({"line": "S9", "text": "Observe for four hours."}, "line_unknown"),
])
def test_a_correction_meets_the_same_rules_as_the_first_writing(pilot, correction, kind):
    source(pilot, body=OBSERVE)
    gap = flag(pilot)
    send(pilot, gap)
    turn = opened(pilot, gap)["turn"]
    report = {"turn": turn, "corrections": [{"why": "It is wrong.", **correction}], "missing": []}
    refused = pilot.post(f"/api/flags/{gap}/bundle/check", headers=auth("learner"), json=report)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == kind, refused.text
    # A refusal changes nothing, and the same turn takes a better answer.
    assert pilot.post(f"/api/flags/{gap}/bundle/check", headers=auth("learner"), json={**report, "corrections": []}).json() == {"status": "ready"}
    assert shown(pilot, gap)["explanation"][0]["text"] == TAUGHT


def test_a_corrected_statement_without_a_quote_is_the_assistants_own(pilot):
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap)
    check(pilot, f"/api/flags/{gap}", corrections=[{"line": "S1", "why": "It leaves out the dose.", "text": "Give 0.5 mg of epinephrine into the thigh."}])
    assert "handle" not in named(opened(pilot, gap))["S1"]
    check(pilot, f"/api/flags/{gap}")
    bundle = shown(pilot, gap)
    assert bundle["explanation"][0] == {"text": "Give 0.5 mg of epinephrine into the thigh.", "source": None, "quote": None, "note": OWN}
    assert "Nothing in it rests on your program's library." in bundle["label"] and all(card["beyond"] for card in bundle["flashcards"])


def test_a_part_left_unanswered_sends_the_whole_bundle_back(pilot):
    source(pilot)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    send(pilot, gap)
    held = check(pilot, path, missing=["How long to observe."]).json()
    assert held["status"] == "held" and held["next"] == bundles.INCOMPLETE and set(held) == {"status", "turn", "expires_at", "next"}
    assert shown(pilot, gap) == {"status": "held"} and pilot.post(path + "/bundle/check/start", headers=auth("learner"), json={}).status_code == 409
    # The sources it already read still hold, so the completed bundle needs no new search.
    whole = build(held["turn"])
    whole["explanation"].append({"text": "Observe for several hours.", "basis": "new"})
    assert pilot.post(path + "/bundle", headers=auth("learner"), json=whole).json()["status"] == "needs_check"
    assert check(pilot, path).json() == {"status": "ready"} and len(shown(pilot, gap)["explanation"]) == 3


def test_a_bundle_sent_again_after_a_lost_reply_gets_the_same_answer(pilot):
    source(pilot)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    sent = build(start(pilot, gap).json()["turn"], pronunciations=[{"word": "epinephrine", "sounds_like": "ep uh NEF rin"}],
                 outdated=[{"handle": "E1", "note": "Repeat the dose after five minutes if needed."}])
    post = lambda **changes: pilot.post(f"{path}/bundle", headers=auth("learner"), json={**sent, **changes})
    first = post()
    review = opened(pilot, gap)
    assert first.json()["status"] == "needs_check" and post().json() == first.json()
    # Another bundle for a used turn is refused, whatever differs in it.
    for part, other in (("explanation", {"text": "Lay the person flat."}), ("flashcards", {"back": "Oxygen"}), ("podcast_script", {"rests_on": [2]}),
                        ("pronunciations", {"word": "adrenaline"}), ("outdated", {"note": "Lay the person flat."})):
        assert post(**{part: [*sent[part][:-1], {**sent[part][-1], **other}]}).json()["error"]["code"] == "turn_closed"
    # Nothing was replaced, so the check that was open still counts. It changes the bundle, and then the first one is not what is saved.
    report = {"turn": review["turn"], "corrections": [{"line": "S2", "why": "Unsafe.", "text": "Observe for hours."}], "missing": []}
    assert pilot.post(f"{path}/bundle/check", headers=auth("learner"), json=report).json()["status"] == "needs_check"
    assert post().json()["error"]["code"] == "turn_closed"
    assert check(pilot, path).json() == {"status": "ready"}
    assert post().json()["error"]["code"] == "turn_closed" and shown(pilot, gap)["explanation"][1]["text"] == "Observe for hours."
    # Nor does a bundle that was sent back for a missing part count as saved.
    sent["turn"] = start(pilot, gap).json()["turn"]
    assert post().json()["status"] == "needs_check" and check(pilot, path, missing=["How long to observe."]).json()["status"] == "held"
    assert post().json()["error"]["code"] == "turn_closed"


def test_the_same_bundle_in_a_new_turn_is_checked_like_any_other(pilot):
    source(pilot)
    gap = flag(pilot)
    assert send(pilot, gap).json()["status"] == "needs_check"
    pilot.put("/api/learner-profile", headers=auth("learner"), json={"preferences": "", "podcast_minutes": 10})
    assert send(pilot, gap).json()["error"]["code"] == "podcast_length"


def test_a_lost_reply_does_not_undo_a_bundle_that_passed(pilot):
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap)
    note, word = {"handle": "E1", "note": "Repeat the dose after five minutes."}, {"word": "glucagon", "sounds_like": "GLOO kuh gon"}
    report = {"turn": opened(pilot, gap)["turn"], "corrections": [], "missing": [], "beyond": ["S2", "C1"], "outdated": [note], "pronunciations": [word]}
    post = lambda turn=report["turn"]: pilot.post(f"/api/flags/{gap}/bundle/check", headers=auth("learner"), json={**report, "turn": turn})
    assert post().json() == post().json() == {"status": "ready"}
    assert post("turn_" + "0" * 32).status_code == 409  # Another turn never opened this check.
    # A second and different answer is no lost reply. It is not dropped in silence.
    for more in ({"missing": ["How long to observe."]}, {"corrections": [{"line": "S1", "why": "Wrong.", "text": "Give it at once."}]}, {"beyond": ["S1"]},
                 {"beyond": ["P1"]}, {"outdated": [{**note, "note": "Lay the person flat."}]}, {"pronunciations": [{**word, "word": "glycogen"}]}):
        late = pilot.post(f"/api/flags/{gap}/bundle/check", headers=auth("learner"), json={**report, **more})
        assert late.status_code == 409 and late.json()["error"]["code"] == "already_passed" and "build it again" in late.text
    # Nor does an assistant that opens the check once more hear that nothing was built.
    late = opened(pilot, gap)["error"]
    assert late["code"] == "already_passed" and "Read it with get_gap_bundle" in late["message"] and shown(pilot, gap)["status"] == "ready"
    # The answer that let this bundle pass never lets a newer one pass.
    send(pilot, gap)
    assert post().json()["error"]["code"] == "turn_closed" and states(pilot, gap) == ("ready", ["ready", "unchecked"])


# --- a newer bundle ------------------------------------------------------------------------


NEWER = [{"text": "Epinephrine goes into the thigh.", "basis": "new"}, {"text": "Observe for several hours.", "basis": "new"}]


def states(pilot, gap):
    """What the resident sees of a gap, in both places, and the bundles that are kept for it."""
    listed, = [item["bundle"] for item in pilot.get("/api/pilot/gaps", headers=auth("learner")).json()["items"] if item["flag"]["id"] == gap]
    assert listed == shown(pilot, gap)["status"]
    with closing(mine(pilot)) as db:
        return listed, sorted(status for status, in db.execute("SELECT status FROM gap_bundles WHERE flag_id = ?", (gap,)))


def test_a_finished_bundle_stays_until_a_newer_one_has_passed(pilot):
    source(pilot)
    gap = ready_bundle(pilot)
    path, old = f"/api/flags/{gap}", shown(pilot, gap)
    assert send(pilot, gap, explanation=NEWER).json()["status"] == "needs_check"
    assert shown(pilot, gap) == old and states(pilot, gap) == ("ready", ["ready", "unchecked"])
    # The second check works on the newer one, and whatever it finds, the older one stays.
    assert named(opened(pilot, gap))["S1"]["text"] == NEWER[0]["text"]
    assert check(pilot, path, corrections=[{"line": "S2", "why": "Vague.", "text": "Observe for four hours or more."}]).json()["status"] == "needs_check"
    held = check(pilot, path, missing=["When to repeat the dose."]).json()
    assert held["status"] == "held" and shown(pilot, gap) == old and states(pilot, gap) == ("ready", ["held", "ready"])
    assert opened(pilot, gap)["error"]["code"] == "nothing_to_check"
    whole = build(held["turn"], explanation=[*NEWER, {"text": "Repeat the dose after five minutes.", "basis": "new"}])
    assert pilot.post(path + "/bundle", headers=auth("learner"), json=whole).json()["status"] == "needs_check" and shown(pilot, gap) == old
    assert check(pilot, path).json() == {"status": "ready"} and states(pilot, gap) == ("ready", ["ready"])
    assert [s["text"] for s in shown(pilot, gap)["explanation"]] == [s["text"] for s in whole["explanation"]]


def test_of_two_builds_at_once_one_passes_and_an_abandoned_one_changes_nothing(pilot):
    source(pilot)
    gap = ready_bundle(pilot)
    path, h, old = f"/api/flags/{gap}", auth("learner"), shown(pilot, gap)
    first, second = (start(pilot, gap).json()["turn"] for _ in range(2))
    assert pilot.post(path + "/bundle", headers=h, json=build(first)).json()["status"] == "needs_check"  # Asking again closed nothing.
    other = build(second, explanation=NEWER)
    assert pilot.post(path + "/bundle", headers=h, json=other).json()["error"]["code"] == "turn_closed"  # Only one answer counts.
    abandoned, _ = (opened(pilot, gap)["turn"] for _ in range(2))
    assert send(pilot, gap, explanation=NEWER).json()["status"] == "needs_check"  # Another conversation starts anew.
    late = pilot.post(path + "/bundle/check", headers=h, json={"turn": abandoned, "corrections": [], "missing": []})
    assert late.status_code == 409 and shown(pilot, gap) == old and states(pilot, gap) == ("ready", ["ready", "unchecked"])
    assert check(pilot, path).json() == {"status": "ready"} and states(pilot, gap) == ("ready", ["ready"])
    assert shown(pilot, gap)["explanation"][0]["text"] == NEWER[0]["text"]


def test_a_withdrawn_bundle_does_not_hide_a_newer_one(pilot):
    doc = source(pilot)
    gap = ready_bundle(pilot)
    path = f"/api/flags/{gap}"
    source(pilot, title="Anaphylaxis in the clinic", body="In the clinic, anaphylaxis is treated first with epinephrine.")
    visibility(pilot, doc, "held")
    assert states(pilot, gap) == ("outdated", ["ready"])
    assert send(pilot, gap, explanation=NEWER).json()["status"] == "needs_check" and states(pilot, gap) == ("needs_check", ["ready", "unchecked"])
    held = check(pilot, path, missing=["How long to observe."]).json()
    assert states(pilot, gap) == ("held", ["held", "ready"])
    pilot.post(path + "/bundle", headers=auth("learner"), json=build(held["turn"], explanation=NEWER))
    assert check(pilot, path).json() == {"status": "ready"} and states(pilot, gap) == ("ready", ["ready"])


def test_a_newer_bundle_that_corrects_a_source_outlives_the_older_one(pilot):
    source(pilot)
    gap = ready_bundle(pilot)
    path = f"/api/flags/{gap}"
    send(pilot, gap, explanation=NEWER)
    held = check(pilot, path, missing=["How long to observe."], outdated=[{"handle": "E1", "note": SECOND_DOSE}]).json()
    assert states(pilot, gap)[0] == "ready"
    judge(pilot)
    assert states(pilot, gap) == ("held", ["held", "ready"])  # The older one was built without this note.
    pilot.post(path + "/bundle", headers=auth("learner"), json=build(held["turn"], explanation=NEWER))
    assert check(pilot, path).json() == {"status": "ready"} and states(pilot, gap) == ("ready", ["ready"])


def test_a_reworded_question_leaves_both_bundles_behind(pilot):
    source(pilot)
    gap = ready_bundle(pilot)
    old, asked, other = shown(pilot, gap), "How is anaphylaxis treated first?", "What is given first?"
    reword = lambda text: pilot.patch(f"/api/flags/{gap}", headers=auth("learner"), json={"text": text})
    send(pilot, gap)
    reword(other)
    assert shown(pilot, gap) == {"status": "none"} and opened(pilot, gap)["error"]["code"] == "nothing_to_check"
    send(pilot, gap, explanation=NEWER)
    assert states(pilot, gap) == ("needs_check", ["ready", "unchecked"])
    reword(asked)  # The old question again, so its own bundle counts and the other one does not.
    assert shown(pilot, gap) == old and opened(pilot, gap)["error"]["code"] == "already_passed"
    reword(other)
    assert check(pilot, f"/api/flags/{gap}").json() == {"status": "ready"} and states(pilot, gap) == ("ready", ["ready"])
    assert shown(pilot, gap)["explanation"][0]["text"] == NEWER[0]["text"]


@pytest.mark.parametrize("change", ["hold", "correction"])
def test_a_cleared_gap_keeps_its_bundle_to_read_and_nothing_more(pilot, change):
    doc = source(pilot)
    gap = ready_bundle(pilot)
    path, h, old = f"/api/flags/{gap}", auth("learner"), shown(pilot, gap)
    send(pilot, gap, explanation=NEWER)
    turn = opened(pilot, gap)["turn"]
    assert pilot.post(path + "/clear", headers=h, json={}).status_code == 200
    assert old["status"] == "ready" and shown(pilot, gap) == old
    for step, body in (("/bundle/start", {"words": ["a", "b", "c", "d", "e"]}), ("/bundle", build(turn)), ("/bundle/check/start", {}),
                       ("/bundle/check", {"turn": turn, "corrections": [], "missing": []})):
        assert pilot.post(path + step, headers=h, json=body).json()["error"]["code"] == "flag_not_open"
    assert pilot.get(path + "/bundle/podcast", headers=h).json()["error"]["code"] == "flag_not_open"
    assert [pilot.get(path + "/bundle", headers=auth(actor)).status_code for actor in ("peer", "faculty")] == [404, 403]
    # What withdraws a bundle withdraws this one. The newer one was left behind, and there is no word of it.
    if change == "hold":
        visibility(pilot, doc, "held")
    else:
        dispute(pilot, SECOND_DOSE)
    assert shown(pilot, gap) == {"status": "outdated"}


def test_clearing_a_gap_again_gives_the_same_answer_and_changes_nothing(pilot):
    """An assistant whose answer was lost asks once more. A refusal would send it to another gap."""
    source(pilot)
    h = auth("learner")
    again = lambda gap: pilot.post(f"/api/flags/{gap}/clear", headers=h, json={}).json()
    kept = lambda: (pilot.get("/api/flags", headers=h).json(), pilot.get("/api/learning-events", headers=h).json())
    with ThreadPoolExecutor(8) as at_once:
        for gap, receipt in ((ready_bundle(pilot), True), (flag(pilot, text="What comes after that?"), False)):
            first, *others = at_once.map(again, [gap] * 8)
            assert first["cleared"] and bool(first["id"]) is receipt and others == [first] * 7
            before = kept()
            assert again(gap) == first and kept() == before
    assert [event["event_type"] for event in before[1]] == ["review"]
    # Marked as cleared on another path, it has a bundle and no receipt. None is made up afterwards.
    gap = ready_bundle(pilot, text="What helps against itching?")
    pilot.patch(f"/api/flags/{gap}", headers=h, json={"status": "addressed"})
    before = kept()
    assert again(gap) == {"id": None, "reviewed_at": None, "cleared": True} and kept() == before
    assert pilot.post(f"/api/flags/{gap}/clear", headers=auth("peer"), json={}).status_code == 404


def test_a_gap_cleared_before_its_bundle_passed_has_none_to_read(pilot):
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap)
    pilot.post(f"/api/flags/{gap}/clear", headers=auth("learner"), json={})
    assert shown(pilot, gap) == {"status": "none"}


@pytest.mark.parametrize("built", [True, False])
def test_clearing_a_gap_twice_is_clearing_it_once(pilot, built):
    """The first reply was lost, or the gap was cleared in a chat while the desk still showed it."""
    source(pilot)
    gap = ready_bundle(pilot) if built else flag(pilot)
    path, h = f"/api/flags/{gap}", auth("learner")
    state = lambda: [pilot.get(at, headers=h).json() for at in (path, "/api/learning-events", "/api/arxive")]
    first = pilot.post(path + "/clear", headers=h, json={})
    after = state()
    assert first.json()["cleared"] and bool(first.json()["reviewed_at"]) is built and after[0]["status"] == "addressed"
    again = pilot.post(path + "/clear", headers=h, json={})
    assert (again.status_code, again.json()) == (200, first.json()) and state() == after
    assert pilot.post(path + "/clear", headers=auth("peer"), json={}).status_code == 404


def test_a_gap_is_cleared_with_the_bundle_that_was_read(pilot):
    source(pilot)
    gap = ready_bundle(pilot)
    path, h, old = f"/api/flags/{gap}", auth("learner"), shown(pilot, gap)
    send(pilot, gap, explanation=NEWER)
    assert pilot.post(path + "/clear", headers=h, json={}).json()["id"]
    assert pilot.get("/api/arxive", headers=h).json()["entries"][0]["review_count"] == 1
    # Reopened, it is where it was: the old one to read, the newer one to check.
    pilot.patch(path, headers=h, json={"status": "open"})
    assert shown(pilot, gap) == old and check(pilot, path).json() == {"status": "ready"}
    assert shown(pilot, gap)["explanation"][0]["text"] == NEWER[0]["text"]


def test_a_number_that_no_source_gives_is_never_shown_as_if_one_did(pilot):
    source(pilot, body=OBSERVE)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    lines = [{"text": "Observe for at least six hours.", **CITED}, {"text": "Biphasic reactions are uncommon.", "basis": "new"}]
    cards = [{"front": "How long is observation?", "back": "At least 4 hours.", "rests_on": [1]}, {"front": "Adult dose?", "back": "0.5 mg.", "rests_on": [1]},
             {"front": "Name 3 signs.", "back": "Two are enough here.", "rests_on": [1]}, {"front": "How common?", "back": "Uncommon.", "rests_on": [1, 2]}]
    spoken = [{"speaker": "A", "text": "Watch for four hours.", "rests_on": [1]}, {"speaker": "B", "text": "And a dose of point five milligrams?"}, *script()]

    # A statement that names a source cannot carry another figure.
    bad = send(pilot, gap, explanation=lines)
    assert bad.json()["error"]["code"] == "number_not_found" and "explanation 1." in bad.json()["error"]["message"]
    lines[0]["text"] = "Observe for at least four hours."
    assert send(pilot, gap, explanation=lines, flashcards=cards, podcast_script=spoken).json()["status"] == "needs_check"

    # Cards and podcast lines name no source. The check is pointed at a figure that no statement gives, and the resident sees whose it is.
    assert {name: line["look"] for name, line in named(opened(pilot, gap)).items() if "look" in line} == dict.fromkeys(("C2", "P2"), "No statement gives this number.")
    assert check(pilot, path, beyond=["C9"]).json()["error"]["code"] == "line_unknown"
    assert check(pilot, path).json() == {"status": "ready"}
    bundle = shown(pilot, gap)
    assert [card.get("beyond") for card in bundle["flashcards"]] == [None, True, None, True]
    assert [line.get("beyond") for line in bundle["podcast"]["script"][:3]] == [None, True, None]
    assert "rests_on" not in str(bundle)


def test_the_second_check_can_take_a_source_away_from_a_statement(pilot):
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap, explanation=[
        {"text": "Give intramuscular epinephrine first.", "basis": "source", "handle": "E1", "quote": "Epinephrine given into the thigh muscle"},
        {"text": "Lay the person flat while it is drawn up.", "basis": "source", "handle": "E1", "quote": "the first treatment for anaphylaxis"}])
    assert check(pilot, f"/api/flags/{gap}", beyond=["S2", "C3"]).json() == {"status": "ready"}
    bundle = shown(pilot, gap)
    assert bundle["explanation"][1] == {"text": "Lay the person flat while it is drawn up.", "source": None, "quote": None, "note": OWN}
    assert "1 of its 2 statements" in bundle["label"] and [card.get("beyond") for card in bundle["flashcards"]] == [None, None, True]


def test_a_number_from_the_question_is_not_a_source(pilot):
    source(pilot, body=BODY + " Give 0.5 mg to an adult.")
    gap = flag(pilot, text="Is the adult dose for anaphylaxis 5 mg?")
    cited = {"basis": "source", "handle": "E1", "quote": "Give 0.5 mg to an adult."}
    more = {"text": "Observe afterwards.", "basis": "new"}
    refused = send(pilot, gap, explanation=[{"text": "Give 5 mg.", **cited}, more])
    assert refused.json()["error"]["code"] == "number_not_found" and "The gap is not a source." in refused.text
    send(pilot, gap, explanation=[{"text": "Give 0.5 mg.", **cited}, more], flashcards=[{"front": "Adult dose?", "back": "5 mg.", "rests_on": [1]}] * 3)
    assert all("look" in named(opened(pilot, gap))[name] for name in ("C1", "C2", "C3"))
    check(pilot, f"/api/flags/{gap}")
    assert all(card["beyond"] for card in shown(pilot, gap)["flashcards"])


def test_a_figure_with_a_wrong_unit_is_never_shown_as_if_a_source_gave_it(pilot):
    source(pilot, body=BODY + " Give 0.5 mg IV to an adult.")
    gap = flag(pilot)
    cited = {"basis": "source", "handle": "E1", "quote": "Give 0.5 mg IV to an adult."}
    more = {"text": "Observe afterwards.", "basis": "new"}
    for wrong in ("Give 0.5 mcg.", "Give 4 mg IV."):  # And the word IV gives no dose.
        assert send(pilot, gap, explanation=[{"text": wrong, **cited}, more]).json()["error"]["code"] == "number_not_found"
    send(pilot, gap, explanation=[{"text": "Give half a milligram.", **cited}, more], flashcards=[
        {"front": "Adult dose?", "back": dose, "rests_on": [1]} for dose in ("0.5 mg.", "0.5 g.", "Point five micrograms.")])
    check(pilot, f"/api/flags/{gap}")
    assert [card.get("beyond") for card in shown(pilot, gap)["flashcards"]] == [None, True, True]


def test_words_the_server_sent_are_no_stray_numbers():
    """A full name and a title count as the source's own. The id in an added statement's title does not."""
    given = bundles._given([
        {"title": "COVID-19", "text": "Dexamethasone helps patients who need oxygen."},
        {"title": "Sepsis · Correction a50b61", "text": "Start with a bolus."},
        {"title": "Hypertension: the 2025 guideline", "text": "The target is lower than before."}])
    assert not bundles.stray("Coronavirus disease 2019 with low oxygen: give it.", given["E1"])
    assert bundles.stray("Hydrocortisone 50 mg.", given["E2"]) and bundles.stray("Hydrocortisone 50 mg.", given["E1"])
    assert not bundles.stray("The 2025 guideline lowers the target.", given["E3"])


def test_each_line_answers_to_the_right_source(pilot):
    """Three sources. A figure and a note each belong to one of them, and the check reads only those that are quoted."""
    dose = "Anaphylaxis is treated first with 0.5 mg of epinephrine into the thigh."
    watch = "Once anaphylaxis is treated, first observe for 12 hours when the reaction was severe."
    source(pilot, title="Anaphylaxis dose", body=dose)
    source(pilot, title="Anaphylaxis observation", body=watch)
    source(pilot, title="Anaphylaxis triggers", body="Anaphylaxis is treated first and its trigger is sought afterwards.")
    gap = flag(pilot)
    pending = start(pilot, gap).json()
    cite = {s["title"]: {"basis": "source", "handle": s["handle"], "quote": s["text"]} for s in pending["sources"]}
    post = lambda first, **changes: pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(pending["turn"], explanation=[
        {"text": first, **cite["Anaphylaxis dose"]}, {"text": "Severe: observe for twelve hours.", **cite["Anaphylaxis observation"]}], **changes))
    assert len(cite) == 3 and "explanation 1." in post("Observe for 12 hours.").json()["error"]["message"]  # The other source has it.
    cards = [{"front": "Who needs 12 hours?", "back": "A severe reaction.", "rests_on": [2]}, {"front": "Dose?", "back": "0.5 mg.", "rests_on": [1]},
             {"front": "Who needs 24 hours?", "back": "Nobody.", "rests_on": [2]}]
    triggers = cite["Anaphylaxis triggers"]["handle"]
    assert post("Give 0.5 mg.", flashcards=cards, outdated=[{"handle": triggers, "note": "Look for the trigger at once."}]).status_code == 200
    read = opened(pilot, gap)
    assert {s["title"] for s in read["sources"]} == {"Anaphylaxis dose", "Anaphylaxis observation"}
    assert {s["handle"] for s in read["sources"]} == {cite[title]["handle"] for title in ("Anaphylaxis dose", "Anaphylaxis observation")}
    assert [name for name, line in named(read).items() if "look" in line] == ["C3"]
    watched = {"handle": cite["Anaphylaxis observation"]["handle"], "note": "Observe for six hours or more after a severe reaction."}
    assert check(pilot, f"/api/flags/{gap}", outdated=[watched]).json() == {"status": "ready"}
    waiting = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]
    assert {(p["kind"], p["body"], p["beside"]["title"]) for p in waiting} == {
        ("correction", watched["note"], "Anaphylaxis observation"), ("correction", "Look for the trigger at once.", "Anaphylaxis triggers")}


def test_a_check_answers_for_the_bundle_it_was_opened_for(pilot):
    doc = source(pilot)
    gap = flag(pilot)
    path, h = f"/api/flags/{gap}", auth("learner")
    send(pilot, gap)
    old = opened(pilot, gap)["turn"]
    for report in ({"corrections": []}, {"missing": []}, {"faults": [], "beyond": []}, {"corrections": [], "missing": [], "overall": "sound"},
                   {"corrections": [{"line": "S1", "text": "Other."}], "missing": []}):
        assert pilot.post(path + "/bundle/check", headers=h, json={"turn": old, **report}).status_code == 422
    answer = lambda turn: pilot.post(path + "/bundle/check", headers=h, json={"turn": turn, "corrections": [], "missing": []}).json()["error"]["code"]
    send(pilot, gap)  # Another conversation. Its bundle can be checked, so nobody has to build again.
    assert answer(old) == "turn_closed"
    old = opened(pilot, gap)["turn"]
    visibility(pilot, doc, "held")
    assert answer(old) == "material_changed"
    send(pilot, gap, explanation=NEWER)  # Without the held source.
    assert answer(old) == "turn_closed" and shown(pilot, gap) == {"status": "needs_check"}
    assert check(pilot, path).json() == {"status": "ready"}


def test_a_note_about_an_outdated_source_waits_until_the_bundle_has_passed(pilot):
    source(pilot)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    waiting = lambda: [(p["kind"], p["body"]) for p in pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]]
    note = {"handle": "E1", "note": "Repeat the dose after five minutes without improvement."}
    send(pilot, gap, outdated=[note])
    for wrong, kind in (({"handle": "E4", "note": "Other."}, "source_unknown"), ({"handle": "E1", "note": "See https://example.org now."}, "off_topic")):
        assert check(pilot, path, outdated=[wrong]).json()["error"]["code"] == kind
    # A note is about a source and not about the bundle. It never holds one, and no one sees it before the bundle passed.
    assert check(pilot, path, corrections=[{"line": "S2", "why": "Too vague.", "text": "Observe for several hours."}]).json()["status"] == "needs_check"
    assert waiting() == []
    assert check(pilot, path).json() == {"status": "ready"}
    assert waiting() == [("correction", note["note"])]  # The assistant's own statements are not offered.


def test_a_note_reaches_the_director_when_the_answer_is_sent_again(pilot, monkeypatch):
    """The bundle is saved first. If the site's database is busy just then, the same answer brings the note along again."""
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap, outdated=[{"handle": "E1", "note": SECOND_DOSE}])
    report = {"turn": opened(pilot, gap)["turn"], "corrections": [], "missing": []}
    waiting = lambda: [p["body"] for p in pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]]

    def busy(*_):
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as once, pytest.raises(sqlite3.OperationalError):
        once.setattr(proposals, "record", busy)
        pilot.post(f"/api/flags/{gap}/bundle/check", headers=auth("learner"), json=report)
    assert shown(pilot, gap)["status"] == "ready" and waiting() == []
    for _ in range(2):
        assert pilot.post(f"/api/flags/{gap}/bundle/check", headers=auth("learner"), json=report).json() == {"status": "ready"}
        assert waiting() == [SECOND_DOSE]


def test_every_note_about_a_source_reaches_the_director(pilot):
    """Two about one source, and one that came with a missing part, though the completed bundle does not repeat it.
    What the check adds about the same source does not take their place: it was never shown them."""
    source(pilot)
    source(pilot, title="Anaphylaxis afterwards", body="After anaphylaxis is treated first, observe for one hour.")
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    two = [{"handle": "E1", "note": "Repeat the dose after five minutes."}, {"handle": "E1", "note": "Lay the person flat."}]
    send(pilot, gap, outdated=two)
    held = check(pilot, path, missing=["How long to observe."], outdated=[{"handle": "E2", "note": "Observe for several hours."}]).json()
    assert pilot.post(path + "/bundle", headers=auth("learner"), json=build(held["turn"])).json()["status"] == "needs_check"
    assert check(pilot, path, outdated=[two[0], {"handle": "E1", "note": "Raise the legs."}]).json() == {"status": "ready"}
    waiting = pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]
    assert sorted(p["body"] for p in waiting) == sorted([*(o["note"] for o in two), "Observe for several hours.", "Raise the legs."])


def test_a_note_is_not_lost_when_an_incomplete_bundle_is_built_anew(pilot):
    """A new conversation that never read the sources searches again and may get others."""
    source(pilot)
    gap = flag(pilot)
    send(pilot, gap, outdated=[{"handle": "E1", "note": SECOND_DOSE}])
    assert check(pilot, f"/api/flags/{gap}", missing=["How long to observe."]).json()["status"] == "held"
    assert send(pilot, gap).json()["status"] == "needs_check" and check(pilot, f"/api/flags/{gap}").json() == {"status": "ready"}
    assert [p["body"] for p in pilot.get("/api/director/proposals", headers=auth("faculty")).json()["waiting"]] == [SECOND_DOSE]


def test_a_correction_the_library_accepted_reaches_bundles_built_without_it(pilot):
    source(pilot)
    before = ready_bundle(pilot, "peer")
    assert shown(pilot, before, "peer")["status"] == "ready"
    dispute(pilot, SECOND_DOSE)
    assert shown(pilot, before, "peer") == {"status": "outdated"}
    ready_bundle(pilot, "peer")  # Built with it, so it stands.


@pytest.mark.parametrize("brought, status", [
    (("E1", SECOND_DOSE), "ready"), (("E1", SECOND_DOSE.upper().replace(" ", "  ")), "ready"),
    (("E2", SECOND_DOSE), "ready"),  # Another section of the same source.
    (("E3", SECOND_DOSE), "outdated"), (("E1", "Repeat epinephrine when symptoms persist."), "outdated"), (None, "outdated"),
])
def test_only_a_bundle_that_brought_the_correction_in_these_words_stays(pilot, brought, status):
    """It already says what holds now. To every other bundle on this source, the correction is news."""
    more = {"locator": "Afterwards", "body": "After anaphylaxis is treated first, observe the patient for several hours."}
    publish(pilot, title="Anaphylaxis", chunks=[{"locator": "Management", "body": BODY}, more])
    source(pilot, title="Anaphylaxis in the clinic", body="In the clinic, anaphylaxis is treated first with epinephrine.")
    assert [s["title"] for s in sent(pilot)] == ["Anaphylaxis", "Anaphylaxis", "Anaphylaxis in the clinic"]
    peers = flag(pilot, "peer")  # Tells it first, so these are the words that the library takes.
    send(pilot, peers, "peer")
    assert check(pilot, f"/api/flags/{peers}", "peer", outdated=[{"handle": "E1", "note": SECOND_DOSE}]).json() == {"status": "ready"}
    gap = flag(pilot)
    send(pilot, gap)
    notes = [{"handle": brought[0], "note": brought[1]}] if brought else []
    assert check(pilot, f"/api/flags/{gap}", outdated=notes).json() == {"status": "ready"}
    assert shown(pilot, gap)["status"] == "ready"
    judge(pilot)
    assert shown(pilot, gap)["status"] == status


def test_a_later_correction_withdraws_the_bundle_that_brought_the_first(pilot):
    source(pilot)
    gap = flag(pilot, "peer")
    send(pilot, gap, "peer", outdated=[{"handle": "E1", "note": SECOND_DOSE}])
    assert check(pilot, f"/api/flags/{gap}", "peer").json() == {"status": "ready"}
    judge(pilot)
    assert shown(pilot, gap, "peer")["status"] == "ready"
    dispute(pilot, "Repeat epinephrine every five to fifteen minutes when symptoms persist.", handle="E2")
    assert shown(pilot, gap, "peer") == {"status": "outdated"}


def test_the_bundle_that_corrected_a_correction_stays(pilot):
    """What replaces a correction speaks against the source behind it, too. The bundle told it about one of the two."""
    source(pilot)
    dispute(pilot, SECOND_DOSE)
    later = "Repeat epinephrine every five to fifteen minutes when symptoms persist."
    told, silent = flag(pilot, "peer"), flag(pilot, "peer", text="What is anaphylaxis?")
    for gap, notes in ((told, [{"handle": "E2", "note": later}]), (silent, [])):
        send(pilot, gap, "peer")
        assert check(pilot, f"/api/flags/{gap}", "peer", outdated=notes).json() == {"status": "ready"}
    judge(pilot)
    assert [shown(pilot, gap, "peer")["status"] for gap in (told, silent)] == ["ready", "outdated"]


def test_a_correction_that_also_holds_for_a_copy_does_not_withdraw_the_bundle_that_brought_it(pilot):
    """The bundle read one section of the source and a copy of its other section, and told the note about the source."""
    copied = {"locator": "Afterwards", "body": "After anaphylaxis is treated first, observe the patient for several hours."}
    publish(pilot, title="Anaphylaxis", chunks=[{"locator": "Management", "body": BODY}, copied])
    publish(pilot, title="Emergency care", chunks=[copied])
    gap = flag(pilot)
    pending = start(pilot, gap, words=["emergency care", "anaphylaxis"]).json()
    handles = {s["title"]: s["handle"] for s in pending["sources"]}
    assert len(pending["sources"]) == len(handles) == 2
    whole = build(pending["turn"], explanation=NEWER, outdated=[{"handle": handles["Anaphylaxis"], "note": SECOND_DOSE}])
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=whole).json()["status"] == "needs_check"
    assert check(pilot, f"/api/flags/{gap}").json() == {"status": "ready"}
    judge(pilot)
    assert shown(pilot, gap)["status"] == "ready"


def test_a_note_accepted_while_its_bundle_is_completed_does_not_stop_it(pilot):
    source(pilot)
    gap = flag(pilot)
    path = f"/api/flags/{gap}"
    send(pilot, gap)
    held = check(pilot, path, missing=["How long to observe."], outdated=[{"handle": "E1", "note": SECOND_DOSE}]).json()
    judge(pilot)
    assert pilot.post(path + "/bundle", headers=auth("learner"), json=build(held["turn"])).json()["status"] == "needs_check"
    assert check(pilot, path).json() == {"status": "ready"} and shown(pilot, gap)["status"] == "ready"


def test_changed_source_question_or_hold_voids_the_turn(pilot):
    doc = source(pilot)
    h = auth("learner")
    gap = flag(pilot)
    turn = start(pilot, gap).json()["turn"]
    visibility(pilot, doc, "held")
    refused = pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(turn))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "material_changed"
    assert start(pilot, gap).json()["sources"] == []

    visibility(pilot, pilot.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).json(), "active")
    turn = start(pilot, gap).json()["turn"]
    pilot.patch(f"/api/flags/{gap}", headers=h, json={"text": "What comes after epinephrine in anaphylaxis?"})
    assert pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(turn)).json()["error"]["code"] == "material_changed"


def test_another_gap_does_not_void_the_turn_but_a_new_wish_does(pilot):
    """A resident reads and clears one gap, and writes down a third, while the assistant works on the second."""
    source(pilot)
    h, first, gap = auth("learner"), ready_bundle(pilot, text="What is anaphylaxis?"), flag(pilot)
    post = lambda turn: pilot.post(f"/api/flags/{gap}/bundle", headers=h, json=build(turn)).json()
    turn = start(pilot, gap).json()["turn"]
    assert pilot.post(f"/api/flags/{first}/clear", headers=h, json={}).status_code == 200
    assert post(turn)["status"] == "needs_check"
    held = check(pilot, f"/api/flags/{gap}", missing=["How long to observe."]).json()
    flag(pilot, text="Another question")
    assert post(held["turn"])["status"] == "needs_check"
    turn = start(pilot, gap).json()["turn"]
    pilot.put("/api/learner-profile", headers=h, json={"preferences": "Tables", "podcast_minutes": 5})
    assert post(turn)["error"]["code"] == "material_changed"


def test_an_expired_turn_is_refused(pilot, monkeypatch):
    source(pilot)
    offer(pilot, AFTERWARDS)  # One for the director's assistant.
    gap = flag(pilot, "peer")
    send(pilot, gap, "peer")
    for module in (bundles, proposals):
        monkeypatch.setattr(module, "TURN_MINUTES", -1)
    late = [check(pilot, f"/api/flags/{gap}", "peer"), judge(pilot)[1], send(pilot, gap, "peer")]
    assert [(reply.status_code, reply.json()["error"]["code"]) for reply in late] == [(409, "turn_closed")] * 3
    assert shown(pilot, gap, "peer") == {"status": "needs_check"}


def test_a_hold_or_new_version_reaches_bundles_already_shown(pilot):
    doc = source(pilot)
    gap = ready_bundle(pilot)
    listed = lambda: pilot.get("/api/pilot/gaps", headers=auth("learner")).json()["items"][0]["bundle"]
    assert shown(pilot, gap)["status"] == "ready" and listed() == "ready"

    visibility(pilot, doc, "held")
    assert shown(pilot, gap) == {"status": "outdated"} and listed() == "outdated"

    # Activating it again is a new review of the source. The resident's assistant builds afresh.
    visibility(pilot, pilot.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).json(), "active")
    assert shown(pilot, gap) == {"status": "outdated"}
    assert send(pilot, gap).json()["status"] == "needs_check"


def test_a_first_topic_keeps_the_bundle_and_no_other_change_does(pilot):
    """A gap saved in a conversation often has no topic. The desk asks for one."""
    source(pilot)
    ready, unchecked = ready_bundle(pilot, topic=None), flag(pilot, topic=None, text="How is anaphylaxis treated next?")
    for gap in (ready, unchecked):
        send(pilot, gap, explanation=NEWER)
    change = lambda gap, **fields: pilot.patch(f"/api/flags/{gap}", headers=auth("learner"), json=fields).status_code
    bundle = shown(pilot, ready)
    for gap in (ready, unchecked):
        assert change(gap, topic="Anaphylaxis") == 200
    assert bundle["status"] == "ready" and shown(pilot, ready) == bundle
    for gap in (ready, unchecked):  # A second check goes on.
        assert check(pilot, f"/api/flags/{gap}").json() == {"status": "ready"}
    assert change(ready, topic="Allergy") == 200 and shown(pilot, ready) == {"status": "none"}
    another = ready_bundle(pilot, topic=None)
    assert change(another, topic="Anaphylaxis", text="What comes after epinephrine?") == 200 and shown(pilot, another) == {"status": "none"}
    reworded = ready_bundle(pilot, topic=None, text="What is anaphylaxis?")
    for step in ({"text": "What causes anaphylaxis?"}, {"topic": "Anaphylaxis"}):
        assert change(reworded, **step) == 200 and shown(pilot, reworded) == {"status": "none"}


def test_a_first_topic_during_the_writing_or_the_check_costs_no_new_start(pilot):
    source(pilot)
    writing, checking = flag(pilot, topic=None), flag(pilot, topic=None, text="How is anaphylaxis treated next?")
    file = lambda gap, topic: pilot.patch(f"/api/flags/{gap}", headers=auth("learner"), json={"topic": topic})
    post = lambda gap, turn: pilot.post(f"/api/flags/{gap}/bundle", headers=auth("learner"), json=build(turn)).json()
    turn = start(pilot, writing).json()["turn"]
    file(writing, "Anaphylaxis")
    assert post(writing, turn)["status"] == "needs_check"
    send(pilot, checking)
    report = {"turn": opened(pilot, checking)["turn"], "corrections": [], "missing": []}
    file(checking, "Anaphylaxis")
    assert pilot.post(f"/api/flags/{checking}/bundle/check", headers=auth("learner"), json=report).json() == {"status": "ready"}
    assert shown(pilot, checking)["status"] == "ready"
    # Another topic makes it another question, as always.
    turn = start(pilot, writing).json()["turn"]
    file(writing, "Allergy")
    assert post(writing, turn)["error"]["code"] == "material_changed"


def test_a_first_topic_keeps_what_was_read_in_the_archive_and_no_other_change_does(pilot):
    source(pilot)
    h, gap = auth("learner"), ready_bundle(pilot, topic=None)
    change = lambda **fields: pilot.patch(f"/api/flags/{gap}", headers=h, json=fields)
    archive = lambda: pilot.get("/api/arxive", headers=h).json()["entries"]
    pilot.post(f"/api/flags/{gap}/clear", headers=h, json={})
    before, = archive()
    assert before["title"] == "How is anaphylaxis treated first?" and before["review_count"] == 1
    assert change(topic="Anaphylaxis").status_code == 200
    assert archive() == [before | {"topic": "Anaphylaxis", "title": "Anaphylaxis"}] and shown(pilot, gap)["status"] == "ready"
    # Opened and cleared once more with the same bundle, it is still one review.
    change(status="open")
    assert archive() == [] and pilot.post(f"/api/flags/{gap}/clear", headers=h, json={}).json()["reviewed_at"] == before["reviewed_at"]
    assert [entry["review_count"] for entry in archive()] == [1]
    # Another topic or another question ends it, as before.
    change(topic="Allergy")
    assert archive() == []
    change(topic="Anaphylaxis")
    assert len(archive()) == 1
    change(text="What comes after epinephrine?")
    assert archive() == []
    another = ready_bundle(pilot, topic=None)
    pilot.post(f"/api/flags/{another}/clear", headers=h, json={})
    assert len(archive()) == 1
    assert pilot.patch(f"/api/flags/{another}", headers=h, json={"topic": "Anaphylaxis", "text": "What is given next?"}).status_code == 200
    assert archive() == []
    # Nor does a first topic bring back what was read for older words.
    reworded = ready_bundle(pilot, topic=None)
    pilot.post(f"/api/flags/{reworded}/clear", headers=h, json={})
    assert len(archive()) == 1
    for fields in ({"text": "What is given last?"}, {"topic": "Anaphylaxis"}):
        assert pilot.patch(f"/api/flags/{reworded}", headers=h, json=fields).status_code == 200 and archive() == []


def clear(pilot, gap, actor="learner"):
    assert pilot.post(f"/api/flags/{gap}/clear", headers=auth(actor), json={}).status_code == 200


def archived(pilot, actor="learner"):
    """The question each topic in ArXive leads to, and whether something that was read for it no longer holds. In order."""
    entries = pilot.get("/api/arxive", headers=auth(actor)).json()["entries"]
    return {entry["title"]: (entry["id"], entry["changed"]) for entry in entries}


@pytest.mark.parametrize("change", ["hold", "new version", "correction"])
def test_someone_who_cleared_a_question_hears_that_its_source_no_longer_holds(pilot, change):
    """The reader a hold matters most for: they understood a wrong dose and do not come back by themselves."""
    doc = source(pilot)
    source(pilot, title="Hyperkalemia", body="Calcium gluconate protects the heart muscle in hyperkalemia.")
    gap, other = ready_bundle(pilot), flag(pilot, text="What does calcium gluconate protect?", topic="Hyperkalemia")
    hosted.ready_bundle(pilot, f"/api/flags/{other}")
    for one in (gap, other):
        clear(pilot, one)
    assert [*archived(pilot).items()] == [("Hyperkalemia", (other, False)), ("Anaphylaxis", (gap, False))]
    if change == "hold":
        visibility(pilot, doc, "held")
    elif change == "new version":
        source(pilot, body="Epinephrine comes first. Repeat it when symptoms persist.", replaces_id=doc["id"])
    else:
        peers = flag(pilot, "peer")
        send(pilot, peers, "peer", outdated=[{"handle": "E1", "note": SECOND_DOSE}])
        assert check(pilot, f"/api/flags/{peers}", "peer").json() == {"status": "ready"}
        judge(pilot)
        clear(pilot, peers, "peer")
        assert archived(pilot, "peer") == {"Anaphylaxis": (peers, False)}  # This bundle said so itself.
    assert [*archived(pilot).items()] == [("Anaphylaxis", (gap, True)), ("Hyperkalemia", (other, False))]


def test_a_withdrawn_topic_waits_for_its_resident_and_holds_again_with_a_new_bundle(pilot):
    doc = source(pilot)
    gap, h = ready_bundle(pilot), auth("learner")
    clear(pilot, gap)
    visibility(pilot, doc, "held")
    with closing(connect(pilot.app.state.common_database_path)) as db:
        before = [*db.iterdump()]
        assert archived(pilot) == {"Anaphylaxis": (gap, True)} and archived(pilot, "peer") == {}
        assert [*db.iterdump()] == before  # No trace of who read it, for the director or anyone else.
    assert pilot.get("/api/arxive", headers=auth("faculty")).status_code == 403
    assert [f["status"] for f in pilot.get("/api/flags", headers=h).json()] == ["addressed"]
    reopen = lambda: pilot.patch(f"/api/flags/{gap}", headers=h, json={"status": "open"})
    assert reopen().status_code == 200 and archived(pilot) == {}
    clear(pilot, gap)  # Nothing new was read.
    assert archived(pilot) == {"Anaphylaxis": (gap, True)}
    visibility(pilot, pilot.get(f"/api/director/sources/{doc['id']}", headers=auth("faculty")).json(), "active")
    reopen()
    assert send(pilot, gap).json()["status"] == "needs_check" and check(pilot, f"/api/flags/{gap}").json() == {"status": "ready"}
    clear(pilot, gap)
    assert archived(pilot) == {"Anaphylaxis": (gap, False)}
    # The bundle that was withdrawn is gone. Having read it still counts.
    assert [entry["review_count"] for entry in pilot.get("/api/arxive", headers=h).json()["entries"]] == [2]


def test_an_open_question_on_the_same_topic_hides_no_withdrawn_source(pilot):
    """Working on a topic again does not tell anyone that what they read before was wrong."""
    doc = source(pilot)
    read = {ready_bundle(pilot), ready_bundle(pilot, text="Where is epinephrine given in anaphylaxis?")}
    for gap in read:
        clear(pilot, gap)
    flag(pilot, text="How long is someone observed after anaphylaxis?")
    assert archived(pilot) == {}  # Every source holds, so the topic is an open one.
    visibility(pilot, doc, "held")
    while read:  # Reopening one question leaves the notice about the other.
        named, changed = archived(pilot)["Anaphylaxis"]
        assert changed and pilot.patch(f"/api/flags/{named}", headers=auth("learner"), json={"status": "open"}).status_code == 200
        read.remove(named)
    assert archived(pilot) == {}


def test_a_topic_with_several_questions_leads_to_the_one_whose_source_changed(pilot, monkeypatch):
    doc = source(pilot)
    older = ready_bundle(pilot)
    clear(pilot, older)
    newer = flag(pilot, text="What does calcium gluconate protect?")
    source(pilot, title="Hyperkalemia", body="Calcium gluconate protects the heart muscle in hyperkalemia.")
    started = start(pilot, newer, words=["calcium gluconate"]).json()
    pilot.post(f"/api/flags/{newer}/bundle", headers=auth("learner"), json=hosted.answer(started))
    assert check(pilot, f"/api/flags/{newer}").json() == {"status": "ready"}
    clear(pilot, newer)
    looked, added = [], gap_material._added
    monkeypatch.setattr(gap_material, "_added", lambda *args: looked.append(args) or added(*args))
    assert archived(pilot) == {"Anaphylaxis": (newer, False)} and len(looked) == 1  # Once, however much was read.
    visibility(pilot, doc, "held")
    assert archived(pilot) == {"Anaphylaxis": (older, True)}


def test_the_desk_and_an_assistant_keep_what_the_other_one_saved_about_how_the_resident_learns(pilot):
    def save(**changes):
        reply = pilot.put("/api/learner-profile", headers=auth("learner"), json=changes)
        return reply.status_code, reply.json().get("error", {}).get("code") or (reply.json()["preferences"], reply.json()["podcast_minutes"])

    assert save(podcast_minutes=9) == (200, ("", 9))
    assert save(preferences="Short sentences.") == (200, ("Short sentences.", 9))
    assert save(podcast_minutes=8) == save() == (200, ("Short sentences.", 8))
    # A page says which notes it showed. If there are others by now, they are not replaced unseen.
    assert save(preferences="Tables first.", replaces="") == (409, "notes_changed")
    assert save(preferences="Tables first.", replaces="Short sentences.") == (200, ("Tables first.", 8))
    assert save(preferences="Tables first.", replaces="Short sentences.") == (200, ("Tables first.", 8))  # The first reply was lost.
    assert save(preferences="", replaces="Tables first.") == (200, ("", 8))
    assert [save(**wrong)[0] for wrong in ({"podcast_minutes": 1}, {"podcast_minutes": 21}, {"preferences": "x" * 1201})] == [422] * 3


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
    assert start(pilot, flag(pilot, "guest"), "guest").json()["sources"] == []
    for path in ("/api/learner-profile", f"/api/flags/{gap}/bundle"):
        assert pilot.get(path, headers=auth("faculty")).status_code == 403


def test_bundle_leaves_with_the_flag_and_appears_in_the_export(pilot):
    source(pilot)
    h = auth("learner")
    gap = ready_bundle(pilot)
    send(pilot, gap)
    exported = lambda: pilot.get("/api/workspace/export", headers=h).json()["tables"]
    assert [row["status"] for row in exported()["gap_bundles"]] == ["ready", "needs_check"] and BODY not in str(exported())
    assert pilot.delete(f"/api/flags/{gap}", headers=h).status_code == 204 and "gap_bundles" not in exported()
    assert pilot.get(f"/api/flags/{gap}/bundle", headers=h).status_code == 404
    with closing(connect(pilot.app.state.common_database_path)) as db:
        assert "How is anaphylaxis" not in str([tuple(r) for r in db.execute("SELECT * FROM source_proposals")])
