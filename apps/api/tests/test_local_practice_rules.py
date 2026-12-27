"""A text on local practice adds one paragraph to the rules. Without one, an assistant reads the rules it was tried with."""

import re

from hosted import (  # noqa: F401
    auth,
    check,
    make_flag,
    pilot,
    publish,
    script,
    start,
    submit,
)
from vademecum.storage import bundles
from vademecum.storage.common import wire
from vademecum.storage.knowledge import LOCAL_PRACTICE, is_local, local_title

GENERAL = "Begin heparin with 80 units per kg, then 18 units per kg per hour."
OURS = "Heparin starts without a bolus on our wards. Call pharmacy at 5500 for every heparin order."


def text(pilot, title, body, kind="note"):
    return publish(pilot, title=title, source_kind=kind, chunks=[{"locator": "Dose", "body": body}])


def gap(pilot):
    return make_flag(pilot, "How is heparin started?", "Heparin")


def quoting(pending, *handles):
    """A bundle with one statement for each of these sources and one of the assistant's own."""
    texts = {source["handle"]: source["text"] for source in pending["sources"]}
    return {
        "turn": pending["turn"],
        "explanation": [*({"text": texts[handle], "basis": "source", "handle": handle, "quote": texts[handle]} for handle in handles),
                        {"text": "Watch the platelet count while heparin runs.", "basis": "new"}],
        "flashcards": [{"front": f"Question {n}", "back": "Answer", "rests_on": [1]} for n in range(3)],
        "podcast_script": script(),
    }


def check_rules(pilot, flag):
    return pilot.post(flag + "/bundle/check/start", headers=auth("learner"), json={}).json()["rules"]


def test_the_rules_stay_as_they_were_tried_when_no_text_is_local(pilot):
    text(pilot, "Heparin", GENERAL)
    text(pilot, "Local practice of anticoagulation", "Heparin is one of several anticoagulants.")  # The label stands at the end.
    pending = start(pilot, flag := gap(pilot), words=["heparin"]).json()
    assert len(pending["sources"]) == 2 and pending["rules"] == bundles.BUILD_RULES
    assert submit(pilot, flag, quoting(pending, "E1", "E2")).json()["status"] == "needs_check"
    assert check_rules(pilot, flag) == bundles.CHECK_RULES
    # An empty library changes nothing either.
    assert start(pilot, make_flag(pilot, "What is an epileptic aura?", "Aura")).json()["rules"] == bundles.BUILD_RULES


def test_a_local_text_comes_with_the_rule_that_explains_it(pilot):
    text(pilot, "Heparin", GENERAL)
    text(pilot, "Heparin", OURS, kind="local")
    pending = start(pilot, flag := gap(pilot), words=["heparin"]).json()
    assert [source["title"] for source in pending["sources"]] == ["Heparin · Local practice", "Heparin"]
    assert pending["rules"] == bundles.BUILD_RULES + bundles.LOCAL_BUILD_RULES
    assert submit(pilot, flag, quoting(pending, "E1", "E2")).json()["status"] == "needs_check"
    assert check_rules(pilot, flag) == bundles.CHECK_RULES + bundles.LOCAL_CHECK_RULES
    assert check(pilot, flag).json() == {"status": "ready"}


def test_the_second_check_reads_the_rule_only_when_a_line_quotes_a_local_text(pilot):
    """Only quoted sources go to the second check. A rule about a text it cannot see would puzzle it."""
    text(pilot, "Heparin", GENERAL)
    text(pilot, "Heparin", OURS, kind="local")
    pending = start(pilot, flag := gap(pilot), words=["heparin"]).json()
    assert submit(pilot, flag, quoting(pending, "E2")).json()["status"] == "needs_check"
    assert check_rules(pilot, flag) == bundles.CHECK_RULES


def test_both_rules_name_the_label_a_title_really_ends_in():
    for rules in (bundles.LOCAL_BUILD_RULES, bundles.LOCAL_CHECK_RULES):
        assert re.search(r"title ends in '([^']+)'", rules)[1] == LOCAL_PRACTICE.removeprefix(" · ")
        assert rules.startswith("\n") and is_local(local_title("Heparin"))


def test_the_added_rule_fits_beside_a_full_result(pilot):
    """The room for texts is counted without it, because the texts decide whether it is sent at all."""
    words = [f"{name} syndrome" for name in ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet",
                                             "kilo", "lima", "mike", "november", "oscar", "papa", "quebec", "romeo", "sierra", "tango")]
    for n, word in enumerate(words):
        text(pilot, word.capitalize(), f"{word.capitalize()}. " + "Give it when the filtration rate is ≥30 mL/min. " * 36, kind="local" if n % 2 else "note")
    pending = start(pilot, make_flag(pilot, "How is alpha syndrome treated? " * 129, "Alpha syndrome"), words=words).json()
    assert pending["rules"].endswith(bundles.LOCAL_BUILD_RULES) and 36_000 < wire(pending) < 39_000
