"""Figures compared as values: a line in words against a source in digits."""

import time

import pytest

from vademecum.model.figures import known, stray


@pytest.mark.parametrize(("source", "line"), [
    ("48 hours", "forty-eight hours"),
    ("a 72-hour fast", "fast for seventy-two hours"),
    ("1.5 g daily", "1500 mg daily"),
    ("1500 mg", "fifteen hundred milligrams"),
    ("140/90", "one forty over ninety"),
    ("125 mg", "one twenty-five milligrams"),
    ("0.5 mg", "point five milligrams"),
    ("0.25 to 0.5 mg", "between point two five and point five milligrams"),
    ("pH 7.35", "seven point three five"),
    ("99th percentile", "the ninety-ninth percentile"),
    ("a 30-second sit-to-stand", "the thirty-second test"),
    ("150 × 10⁹/L", "a hundred and fifty"),
    ("150,000 per microliter", "one hundred and fifty thousand"),
    ("100 to 200 mg", "between one hundred and two hundred milligrams"),
    ("2024", "twenty twenty-four"),
    ("PaCO2 45 mmHg", "forty-five"),
    ("B12 1000 mcg", "1000 mcg"),
    ("| 30 | 2 g |\n| 1 | 500 mg |", "500 mg on the first day, then 2 g for 30 days"),
    ("Factor XII", "factor twelve"),
    ("falls by about half", "a fall of 50 percent"),
    ("COVID-19", "COVID nineteen"),
])
def test_one_figure_in_two_forms(source: str, line: str) -> None:
    assert not stray(line, known(source))


@pytest.mark.parametrize(("source", "line"), [
    ("below 7 g/dL", "transfuse once it falls below 9"),
    ("below seven", "under nine grams per deciliter"),
    ("the 99th percentile", "above the 95th percentile"),
    ("1 to 4 mg", "give 3 to 4 mg"),
    ("7 to 10 days", "treat for three to ten days"),
    ("an INR of 2 to 3", "aim for an INR of 4"),
    ("0.3 to 0.5 mg", "give 5 mg"),
    ("0.5 mg", "0.05 mg"),
    ("8 mmol/L in 24 hours", "no more than 12 mmol/L in 24 hours"),
    ("every 8 hours", "q12h"),
    ("a score of 8 or more", "a score of nine or higher"),
    ("three of the five criteria", "four or more criteria"),
    ("a TSH below 2.5 mIU/L", "a TSH below four milli-international units per liter"),
    ("25 ng/mL", "5 ng/mL"),
])
def test_a_different_figure_is_stray(source: str, line: str) -> None:
    assert stray(line, known(source))


@pytest.mark.parametrize("line", [
    "Two questions, 3 steps and one rule.",
    "Point one: epinephrine comes first. Point two: antihistamines only help the itch.",
    "Three points to remember, then. One second.",
    "Three gram-negative rods and one of the two others.",
    "CD4, COVID-19, SGLT2, P2Y12, HLA-B27 and hemoglobin A1c.",
    "A 12-lead ECG, 17-hydroxyprogesterone and 5-HT3.",
    "Type 2 diabetes, stage 3a, the first and second line, more than one cause, one or more drugs.",
])
def test_names_and_small_counts_are_not_figures(line: str) -> None:
    assert not stray(line, frozenset())


def test_five_long_sources_and_a_long_podcast_take_no_time() -> None:
    text = "Give 0.3 to 0.5 mg every 5 to 15 minutes, up to 3 doses. " * 100
    began = time.perf_counter()
    given = known(*[text] * 5)
    assert not any(stray("Give point three to point five milligrams, up to three doses.", given) for _ in range(150))
    assert time.perf_counter() - began < 1
