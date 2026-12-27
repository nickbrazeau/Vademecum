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
    ("Factor VIII 50 units/kg", "factor eight fifty units per kilogram"),
    ("class II to IV; type II cells", "class two to four; type two cells"),
    ("CA-125", "CA one twenty-five"),
    ("day-7 mortality in the over-65s", "death within seven days at 65 years or older"),
    ("half a liter, a gram and a unit", "0.5 L, 1 g and one unit"),
    ("single-unit transfusions", "one unit"),
    ("each liter removed", "one liter removed"),
    ("U-500 insulin; KCl20 mEq", "500 units per milliliter; 20 mEq"),
    ("500 mg every 8\nhours", "500 mg three times a day"),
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
    ["65 mmHg", "65 mm Hg", "65 mm hg"],
    ["2 cm", "2 centimeters", "two centimetres"],
    ["10 units/h", "10 U/h", "10 IU/h", "10 units an hour", "10 international units per hour", "10 units of insulin an hour"],
    ["15 mg/kg", "15 mg per kilogram", "15 mg of vancomycin per kilogram", "15 mg for every kilogram", "fifteen milligrams per kilo"],
    ["375 mg/m²", "375 mg/m2", "375 mg per square meter"],
    ["15 mg PO weekly", "15 mg p.o. once weekly", "15 mg by mouth once a week", "15 mg of methotrexate a week", "15 mg weekly"],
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
    ("naloxone 0.04 to 0.4 mg IV", "naloxone 4 mg IV"),
    ("0.4 to 8 mg IV", "4 to 8 mg IV"),
    ("insulin 0.1 units/kg/hour IV", "insulin 4 units/kg/hour"),
    ("potassium 10 mEq/h IV", "potassium 4 mEq/h"),
    ("1 mg; order a chest X-ray", "10 mg"),
    ("1 g at a CD4 count below 200", "4 g"),
    ("vitamin B12 1000 mcg", "12 mcg of vitamin B12"),
    ("0.2 mg twice daily", "2 mg twice daily"),
    ("0.1 mg/kg over an hour", "1 mg/kg over an hour"),
    ("0.1 mL in a single dose", "1 mL in a single dose"),
    ("5 mcg/kg; the half-life is long", "50 mcg/kg"),
])
def test_what_only_a_word_or_a_name_gives_is_no_dose(source: str, line: str) -> None:
    assert stray(line, known(source))


@pytest.mark.parametrize(("source", "lines"), [
    ("1000 mcg daily for 7 days, then weekly for 4 weeks, then monthly for life", ["1000 mcg weekly for 4 weeks", "1000 mcg monthly"]),
    ("1000 mcg daily for a week, weekly for a month, and monthly thereafter", ["1000 mcg once a week", "1000 mcg every month"]),
    ("300 mg weekly for five doses, followed by a monthly dose", ["300 mg monthly"]),
    ("1 g daily for 3 days. Thereafter, once a week.", ["1 g weekly"]),
    ("150 to 300 mg weekly, then every month", ["150 to 300 mg monthly", "150 mg monthly"]),
    ("1000 mcg daily x 7 d, weekly × 4 wk → monthly", ["1000 mcg weekly", "1000 mcg monthly"]),
])
def test_an_amount_keeps_its_figure_when_the_rhythm_slows(source: str, lines: list[str]) -> None:
    assert [line for line in lines if stray(line, known(source))] == []


@pytest.mark.parametrize(("source", "line"), [
    ("15 mg weekly, then folic acid daily", "15 mg daily"),
    ("15 mg weekly, never daily", "15 mg daily"),
    ("15 mg weekly, then daily", "15 mg daily"),                         # Methotrexate every day can kill, so no rhythm speeds up.
    ("5 mg daily. Check the level, then weekly.", "5 mg weekly"),
    ("5 mg daily and monthly blood counts", "5 mg monthly"),
])
def test_a_rhythm_of_something_else_is_not_the_amounts(source: str, line: str) -> None:
    assert stray(line, known(source))


@pytest.mark.parametrize(("source", "line"), [
    ("5 mg twice daily for 5 days", "5 g twice daily for 5 days"),       # The five days do not excuse five grams.
    ("CD4 count, then 4 mg", "4 g"),                                     # And a name does not either.
    ("125 mcg", "one twenty-five milligrams"),
    ("a gram", "1 mg"),
    ("a post-24 h sample", "a sample after 24 days"),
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


@pytest.mark.parametrize(("source", "line"), [
    ("Hydromorphone 0.4 mg IV every 4 hours", "4 mg every 4 hours"),
    ("Insulin 0.4 units/kg every 4 hours", "4 units/kg every 4 hours"),
    ("Lorazepam 0.2 mg over 2 minutes", "2 mg over 2 minutes"),
    ("Apixaban 10 mg twice daily", "for 10 weeks"),
    ("5 mEq/L", "5 mg/L"),
    ("5.5 cm in men", "5.5 mm in men"),
    ("10 mEq/h", "10 mEq per minute"),
    ("15 or more hours a day", "15 minutes a day"),
    ("8 g for each liter removed", "8 mg of albumin per liter"),
])
def test_a_figure_with_a_unit_of_another_kind_is_stray(source: str, line: str) -> None:
    assert stray(line, known(source))
    assert not stray(line, known(source, line))


@pytest.mark.parametrize(("source", "line"), [
    ("Methotrexate 15 mg PO weekly", "Methotrexate 15 mg PO daily"),                 # Every day it can kill.
    ("Methotrexate 15 mg once weekly", "Take methotrexate 15 mg by mouth daily"),
    ("Methotrexate 15 mg by mouth once weekly with folic acid 1 mg daily", "Methotrexate is 15 mg by mouth every day"),
    ("Methotrexate 7.5 to 25 mg SC weekly", "Give 25 mg of methotrexate every day"),
    ("Zoledronic acid 5 mg IV once a year", "Give 5 mg of zoledronic acid each month"),
    ("Benzathine penicillin 2.4 million units IM weekly", "2.4 million units intramuscularly daily"),
    ("Limit sodium to 2 g/day", "no more than 2 g of sodium a week"),
])
def test_an_amount_keeps_its_rhythm_past_the_way_and_the_drug(source: str, line: str) -> None:
    assert stray(line, known(source))


@pytest.mark.parametrize(("source", "line"), [
    ("Dalbavancin 1000 mg IV, then 500 mg IV a week later", "500 mg one week later, 1000 mg each week"),
    ("Methotrexate 15 mg PO. Weekly blood counts", "15 mg a day"),
    ("40 mg of prednisone and a daily walk", "40 mg a week"),
])
def test_a_rhythm_is_only_read_where_it_belongs_to_the_amount(source: str, line: str) -> None:
    assert not stray(line, known(source))


@pytest.mark.parametrize(("source", "line"), [
    ("Vancomycin 15 mg/kg every 12 hours", "Give 15 mg of vancomycin every 12 hours"),
    ("Heparin 80 units/kg, then 18 units/kg/h", "a bolus of 80 units"),
    ("Heparin 80 units/kg, then 18 units/kg/h", "18 units an hour"),
    ("Saline 30 mL/kg within 3 hours", "30 mL within three hours"),
    ("Potassium 0.5 mEq/kg over an hour", "0.5 mEq over an hour"),
    ("Rituximab 375 mg/m² weekly", "375 mg weekly"),
    ("Enoxaparin 40 mg daily", "40 mg/kg daily"),                                    # And none is added.
])
def test_a_dose_by_weight_keeps_its_weight(source: str, line: str) -> None:
    assert stray(line, known(source))


@pytest.mark.parametrize(("source", "line"), [
    ("Vancomycin 15 mg/kg every 12 hours", "dosed by body weight, at 15 mg twice a day"),
    ("Heparin 80 units/kg", "The bolus is weight-based: eighty units for each kilogram"),
    ("Weight-based heparin: a bolus of 80 units", "80 units/kg"),
    ("Enoxaparin 1 mg/kg every 12 hours, or 40 mg daily to prevent a clot", "40 mg a day prevents a clot"),
    ("Epinephrine 0.01 mg/kg, maximum 0.5 mg", "never more than 0.5 mg"),
    ("Prednisone 1 mg/kg/day, maximum 60 mg/day", "1 mg/kg daily, no more than 60 mg a day"),
    ("An albumin-creatinine ratio above 30 mg/g", "more than 30 mg of albumin per gram of creatinine"),
    ("100 units/mL", "each milliliter holds 100 units"),
    ("a GFR of 60 mL/min/1.73 m²", "60 milliliters a minute"),
])
def test_a_dose_by_weight_may_be_told_in_other_words(source: str, line: str) -> None:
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
