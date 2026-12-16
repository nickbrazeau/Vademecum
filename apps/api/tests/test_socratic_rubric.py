"""Socratic grading made transparent, and sessions about a flagged gap (feedback of 12 October).

Each area is scored 0-4 against the same anchors, on the learner's own words: a quote that is
not in their answers does not count, an area never asked or answered is not graded, and the
total is added up here, never taken from the model."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from conftest import LOCAL_ORIGIN, refusing_factory
from test_socratic_podcasts import _page
from vademecum.app import create_app
from vademecum.config import Settings
from vademecum.model.prompts import socratic_prompt
from vademecum.storage import socratic as sessions

TRANSCRIPT = [
    {"role": "tutor", "text": "What is on your differential?"},
    {"role": "learner", "text": "She doesn't have a coagulation deficiency. She had early pregnancy loss, so you think about APLS."},
    {"role": "tutor", "text": "Initial anticoagulant?"},
    {"role": "learner", "text": "Warfarin. Cause that's what the guidelines say"},
]


def test_scores_stand_only_on_the_learners_own_words() -> None:
    checked = sessions.check_rubric(
        [
            {"domain": "differential", "score": 2, "evidence": "she had early pregnancy loss ... think about APLS", "full_credit": "Name LA testing and persistence.", "reason": "Recognised APS; overcalled."},
            {"domain": "treatment", "score": 4, "evidence": "Start rivaroxaban at once", "full_credit": "x", "reason": "y"},
            {"domain": "knowledge", "score": -1, "evidence": "", "full_credit": "Mechanism of the mixing study.", "reason": ""},
            {"domain": "knowledge", "score": 4, "evidence": "Warfarin", "full_credit": "", "reason": "a second knowledge row is ignored"},
        ],
        TRANSCRIPT,
    )
    by = {row["domain"]: row for row in checked["rubric"]}
    assert by["differential"]["score"] == 2 and "APLS" in by["differential"]["evidence"], "an ellipsis joins two of their own phrases"
    assert by["treatment"]["score"] is None and "not the learner's" in by["treatment"]["reason"], "words they never said grade nothing"
    assert by["knowledge"]["score"] is None and "not asked" in by["knowledge"]["reason"]
    assert by["knowledge"]["full_credit"] == "Mechanism of the mixing study.", "what full credit needed is still shown"
    assert (checked["points"], checked["out_of"]) == (2, 4), "only graded areas count, added up here"
    assert [row["domain"] for row in checked["rubric"]] == ["differential", "knowledge", "treatment"]
    assert checked["scale"][4] == "complete and accurate"


def test_no_rubric_means_nothing_graded_not_zero() -> None:
    checked = sessions.check_assessment({"summary": "Old style."}, TRANSCRIPT)
    assert checked["out_of"] == 0 and all(row["score"] is None for row in checked["rubric"])


def _app(tmp_path: Path):
    settings = Settings(data_dir=tmp_path / "data", host="127.0.0.1", port=8765, sources_folder_enabled=False, model_provider="host")
    return create_app(settings, transport_factory=refusing_factory())






def test_the_tutor_is_told_the_gap_in_the_learners_words() -> None:
    prompt = socratic_prompt("", [], 0, focus="Not sure when lactate clearance changes management")
    assert "THE GAP THE LEARNER FLAGGED" in prompt and "open on the gap" in prompt and "(no page on this yet)" in prompt
