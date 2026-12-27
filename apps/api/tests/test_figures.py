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
    ("a TSH of 5 mU/L", "a TSH of 5 mIU/L"),
    ("1.5 1000 mg", "1000 mg"),                             # two cells of a table, not 1.5 thousand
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
    ("1.5 g daily", "1500 mg daily"),                       # the same amount, but not the source's own figure
    ("500 mg", "0.5 mg"),
    ("0.5 mg", "500 mg"),
    ("50 mcg", "50,000 mcg"),
    ("2 L", "two thousand milliliters"),
    ("2 million units", "3 million units"),
    ("5 units", "5 million units"),
])
def test_a_different_figure_is_stray(source: str, line: str) -> None:
    assert stray(line, known(source))


@pytest.mark.parametrize("ways", [
    ["5 mg", "5mg", "5-mg", "five milligrams", "5 milligram", "a five-milligram tablet"],
    ["50 mcg", "50 ug", "50 µg", "50 μg", "fifty micrograms", "50-microgram"],
    ["2 g", "2 gm", "2 grams", "two grams"],
    ["0.5 mL", ".5 ml", "0.5 cc", "0.5 milliliters", "point five millilitres"],
    ["1.5 L/day", "1.5 L a day", "1.5 liters daily", "1.5 litres per day", "one and a half liters each day", "1.5 L"],
    ["30 seconds", "30 sec", "30-second", "thirty seconds"],
    ["10 min", "10 mins", "10-minute", "ten minutes"],
    ["48 h", "48h", "48 hr", "48 hrs", "48-hour", "forty-eight hours"],
    ["7 days", "7-day", "seven days", "7 d", "7d"],
    ["6 wk", "6 weeks", "6-week", "six weeks"],
    ["3 mo", "3 months", "3-month", "three months"],
    ["5 yr", "5 years", "5-year", "five years", "5 y"],
    ["8 to 12 hours", "8-12 h", "8–12 hr", "eight to twelve hours", "8 or 12 hours", "8 hours to 12 hours"],
    ["10 mg/kg/day", "10 mg/kg/d", "10 mg / kg / day", "10 mg/kg daily", "10 mg/kg per day", "ten milligrams per kilogram a day", "10 mg/kg"],
    ["0.05 mcg/kg/min", "0.05 µg/kg/minute", "0.05 micrograms per kilogram per minute", "0.05 mcg/kg each minute"],
    ["15 mg weekly", "15 mg once weekly", "15 mg/wk", "15 mg a week", "15 mg once a week", "15 mg every week", "fifteen milligrams per week"],
    ["7 g/dL", "7 grams per deciliter", "seven g per dl"],
    ["15 mg/L", "15 mcg/mL", "fifteen micrograms per milliliter"],    # One amount in two units.
    ["30 mg/g", "30 mcg/mg"],
    ["140 mEq/L", "140 mmol/L", "140 milliequivalents per liter"],    # These units are not compared.
    ["40 mg IV over 10 min every 12 hours for 5 days", "40 mg over ten minutes, twice a day for five days"],
    ["18 to 24 million units a day", "18–24 million units daily", "18-24 MU/day", "eighteen to twenty-four million units a day"],
    ["2.4 million units", "2,400,000 units", "2.4 MU", "two point four million units"],
    ["20 thousand cells", "20,000 cells", "twenty thousand cells"],
    ["1.5 million", "one and a half million", "1,500,000"],
])
def test_a_unit_is_one_however_it_is_spelled(ways: list[str]) -> None:
    for source in ways:
        assert [line for line in ways if stray(line, known(source))] == []


@pytest.mark.parametrize(("source", "line"), [
    ("5 mg", "5 g"),
    ("5 mg", "five micrograms"),
    ("500 mcg", "500 mg"),
    ("fifty micrograms", "50 mg"),
    ("20 ng/mL", "20 mcg/mL"),
    ("5 mL", "5 L"),
    ("7 g/dL", "7 mg/dL"),
    ("15 mg/L", "15 mg/mL"),
    ("8 hours", "8 days"),
    ("30 seconds", "30 minutes"),
    ("6 weeks", "6 months"),
    ("4.5 h", "4.5 days"),
    ("90 days", "ninety minutes"),
    ("12 months", "12 years"),
    ("10 mg/kg/day", "10 mcg/kg/day"),
    ("10 mg/kg/day", "10 mg/kg/h"),
    ("5 mcg/kg/min", "5 micrograms per kilogram per hour"),
    ("25 mL/h", "25 mL/min"),
    ("15 mg weekly", "15 mg daily"),
    ("15 mg once weekly", "fifteen milligrams a day"),
])
def test_a_figure_with_another_unit_of_its_kind_is_stray(source: str, line: str) -> None:
    assert stray(line, known(source))
    assert stray(source, known(line))
    assert not stray(line, known(source, line))


@pytest.mark.parametrize(("source", "line"), [
    ("5 mg twice daily for 5 days", "5 g twice daily for 5 days"),       # The five days do not excuse five grams.
    ("40 mg over 40 minutes", "40 mg over 40 hours"),
    ("every 8 hours", "for 8 days"),
    ("q8h", "for 8 days"),
    ("8 to 12 hours", "8 days"),                                         # The first of a range has the unit of the second.
    ("7.5-15 mg", "7.5 g"),
    ("250 mg/5 mL", "250 mg in 5 L"),
])
def test_a_slip_is_found_among_other_figures(source: str, line: str) -> None:
    assert stray(line, known(source))


@pytest.mark.parametrize(("source", "line"), [
    ("| Dose (mg) |\n| 5 |", "5 mg"),
    ("a score of 5, then 5 mg", "5 g"),
    ("5, 10 or 20 mg", "5 mg"),
    ("5 tablets", "5 mg"),
    ("5 mEq/L", "5 mg/L"),
    ("14 d", "14 days"),
    ("3D imaging within 3 hours", "3 days"),
    ("in her 60s, for 60 minutes", "for 60 seconds"),
    ("aged 65 or older", "65 years"),
    ("within the first hour, then for 1 day", "within one hour"),
    ("within an hour, then for 1 day", "within 1 hour"),
    ("24 hours, then 1 week", "1 day, then 1 week"),                     # The same amount, and the source has a "1".
    ("5 mg over 1 hour, then 5 mg/h", "5 mg a day"),                     # Once it gives no time, so it may be a day's total.
    ("5 mg once daily", "5 mg a day"),
    ("20 mg/kg in 24 hours", "20 mg/kg/day"),
])
def test_a_figure_passes_where_its_unit_is_in_doubt(source: str, line: str) -> None:
    assert not stray(line, known(source))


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
