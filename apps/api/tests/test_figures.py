"""Figures compared as values: a line in words against a source in digits."""

import time

import pytest

from vademecum.model.figures import known, stray


@pytest.mark.parametrize(("source", "line"), [
    ("48 hours", "forty-eight hours"),
    ("10 mg daily, or 5 mg twice daily", "10 mg once a day"),
    ("5 mg at bedtime; 25 mg BID", "5 mg once a day at bedtime, 25 mg twice a day"),
    ("every 8 to 12 hours", "twice or, if needed, more often in a day, every 8 hours"),
    ("every 24 to 48 hours; 5 mg BID", "every 24 hours or every forty-eight hours"),
    ("three times daily; stop above twice normal", "stop once it is more than twice normal"),
    ("once or twice daily", "once daily, at most twice"),
    ("BID; a 7-day course", "for seven days"),
    ("check hourly; 5 mg BID", "check it every hour, or q1h"),
    ("5 mg with meals and at bedtime", "5 mg four times a day: with each of three meals and at bedtime"),
    ("25 mg in the morning and 25 mg at bedtime", "25 mg twice a day"),
    ("50 mg qhs; 25 mg BID", "50 mg once daily at bedtime"),
    ("40 mg qAM, then 20 mg BID", "40 mg once daily in the morning"),
    ("one tablet at night; check glucose BID", "one tablet once a day at night"),
    ("two doses 12 hours apart", "twice a day"),
    ("at 6-hour intervals", "every six hours"),
    ("at most 2 doses in 24 hours", "no more than two doses a day"),
    ("high twice within 24 hours", "high twice in twenty-four hours"),
    ("2 or more times a day", "at least twice a day"),
    ("5×/d", "five times a day"),
    ("after a unit; as a bolus; within an hour", "after one unit; one bolus; within one hour"),
    ("one and a half points", "1.5 points"),
    ("a two-and-a-half-fold risk", "2.5 times the risk"),
    ("1.5 points", "one and a half points"),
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
    ("10 mg every 12 hours", "2 mg every 12 hours"),        # twice a day is no amount
    ("6 mg every 6 hours", "4 mg every 6 hours"),
    ("5 mg BID, checked every 48 hours", "5 mg BID, checked every 72 hours"),
    ("15 mg once weekly", "15 mg once daily"),
    ("three times a week", "three times a day"),
    ("10 mg every other day", "10 mg once a day"),
    ("10 mg a dose, three times a day", "1 mg a dose"),       # "a dose" and "a day" are no one
    ("two boluses of 500 mL", "one bolus of 500 mL"),
    ("ten vials", "three vials"),
    ("6 Gy in one fraction", "8 Gy in one fraction"),
])
def test_a_different_figure_is_stray(source: str, line: str) -> None:
    assert stray(line, known(source))


A_DAY = {
    1: ["once daily", "once-daily", "once a day", "one time a day", "every 24 hours", "q24h", "QD"],
    2: ["twice daily", "twice-daily", "twice per day", "two times each day", "2x/day", "BID", "b.i.d.", "every twelve hours", "q 12 h",
        "in two equally divided doses", "in 2 doses a day"],
    3: ["three times daily", "3-times-daily", "3 x daily", "thrice daily", "TID", "every 8 hours", "8-hourly", "in three daily doses"],
    4: ["four times a day", "4 times/day", "q.i.d.", "every 6 hours", "q6h"],
}


@pytest.mark.parametrize("times", A_DAY)
def test_how_often_a_day_is_one_figure_however_it_is_written(times: int) -> None:
    dose = "Give 500 mg {} for 7 days.".format
    for said in A_DAY[times]:
        given = known(dose(said))
        assert [other for other in A_DAY[times] if stray(dose(other), given)] == []
        assert [other for n, ways in A_DAY.items() if n != times for other in ways if not stray(dose(other), given)] == []
        for rare in ("once", "weekly", "every 48 hours", "every other week"):   # A source that gives no number of times a day.
            assert stray(dose(said), known(dose(rare)))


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
