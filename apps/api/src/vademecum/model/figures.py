"""The figures in a clinical text, as values, so that a line can be held against its source.

"48 hours", "forty-eight hours" and "48-hour" are one figure, and so are "2 million" and "2,000,000". A figure
must be one that the source gives: 1500 mg is not taken for 1.5 g. One with a unit of mass, volume, time, length,
activity or substance is a slip if the source gives it only in other units: 5 g for 5 mg, 8 days for 8 hours, 4 mg for
"0.4 mg every 4 hours". So is another rhythm, 15 mg a day for 15 mg a week, and a dose by weight without the weight,
15 mg for 15 mg/kg. Other units are not compared, and nor is a figure that the source also gives without one. A digit in
a name (CD4, COVID-19, 12-lead) is not a figure, and nor is a small count with nothing to measure it by ("two questions").
What only a name or a word of the source gives is no dose: 4 mg is not taken from "0.4 mg IV".
How many times a day is compared apart from the amounts: "BID", "twice daily" and "every 12 hours" are one.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator

_ONES = {word: n for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
_TENS = {word: n * 10 for n, word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_LARGE = {"thousand": 1000, "million": 10**6, "billion": 10**9}
_ORDINALS = {word: n for n, word in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth "
    "fifteenth sixteenth seventeenth eighteenth nineteenth".split(), 1)} | {
    word[:-1] + "ieth": n for word, n in _TENS.items()}
_PARTS = {
    "half": (0.5, 50), "quarter": (0.25, 25), "third": (33,), "thirds": (66, 67), "twice": (2,), "double": (2,),
    "doubles": (2,), "doubling": (2,), "triple": (3,), "twofold": (2,), "threefold": (3,), "fourfold": (4,), "tenfold": (10,),
}
_ROMAN = {numeral: n for n, numeral in enumerate("II III IV V VI VII VIII IX X XI XII XIII".split(), 2)}

_WORD = "|".join([*_TENS, *reversed(_ONES), "hundred", *_LARGE])
_SPOKEN = re.compile(rf"\b(?:point )?(?:{_WORD})(?:[ -](?:point )?(?:{_WORD}))*\b")
_AND = re.compile(rf"\b(hundred|thousand) and (?=(?:{_WORD})\b)(?!(?:[a-z-]+ ){{1,2}}\1)")
_ORDINAL = re.compile(rf"\b(?:(\d0)[ -](?!second))?({'|'.join(sorted(_ORDINALS, key=len, reverse=True))})\b")
_NUMBER = re.compile(r"\d+(?:\.\d+)?|(?<!\d)\.\d+")
_MANY = re.compile(rf"(\d+(?:\.\d+)?)[ -]({'|'.join(_LARGE)})\b")
_UNIT = re.compile(
    r"[ -]?(?:[%°]|(?:percent|per cent|percentile|mcg|[mkunpfμ]?g|(?:micro|milli|kilo|nano|pico)?grams?|[mduμ]?l|"
    r"(?:milli|deci|micro)?lit(?:er|re)s?|mm|cm|m|(?:milli|centi)?met(?:er|re)s?|inch(?:es)?|mmhg|cmh2o|kpa|[mnpuμ]?mol|"
    r"(?:milli|micro|nano|pico)?moles?|meq|milliequivalents?|mosm|(?:milli)?osmoles?|[muμ]?i?u|"
    r"(?:milli|micro)?(?:international )?units?|hz|hertz|joules?|"
    r"hours?|hourly|hrs?|h|days?|d|weeks?|weekly|wks?|months?|mo|years?|yrs?|y|minutes?|mins?|seconds?|secs?|s|"
    r"times|fold|degrees?|beats?|breaths?|bpm|cells?|copies|watts?|kcal|(?:kilo)?calories|drinks?|doses?|"
    r"tablets?|puffs?|sprays?|vials?|amp(?:o)?ules?|bolus(?:es)?|cycles?|gy|grays?|half-li(?:fe|ves)|ounces?|oz|pounds?|lbs?|"
    r"standard deviations?)\b(?!-[a-z]))"
)
# The units that are compared: what each measures, and its size in grams, liters, seconds, meters, units or millimoles.
_SIZES = {name: (kind, size) for kind, sizes in {
    "mass": {1e-12: "pg picogram", 1e-9: "ng nanogram", 1e-6: "mcg ug μg microgram", 1e-3: "mg milligram", 1: "g gm gram",
             1000: "kg kilogram kilo"},
    "volume": {1e-6: "ul μl microliter microlitre", 1e-3: "ml cc milliliter millilitre", 0.1: "dl deciliter decilitre",
               1: "l liter litre"},
    "time": {1: "sec second", 60: "min minute", 3600: "h hr hour hourly", 86400: "d day daily", 7 * 86400: "wk week weekly",
             30 * 86400: "mo month monthly", 360 * 86400: "yr year yearly"},
    "length": {1e-3: "mm millimeter millimetre", 0.01: "cm centimeter centimetre"},
    "activity": {1e-6: "μu μiu uiu microunit", 1e-3: "mu miu milliunit", 1: "u iu unit"},
    "substance": {1e-9: "pmol picomole", 1e-6: "nmol nanomole", 1e-3: "μmol umol micromole",
                  1: "mmol millimole meq milliequivalent", 1000: "mol mole"},
    "surface": {1: "msq"},
}.items() for size, names in sizes.items() for name in names.split()}
_SIZE = rf"(?!us\b)(?:{'|'.join(sorted(_SIZES, key=len, reverse=True))})s?\b"
# "15 mg by mouth daily" and "5 mg of zoledronic acid a year" name the way or the drug before the rhythm.
_BETWEEN = (r"(?: (?:by (?:mouth|vein|injection|infusion)|po|p\.o\.|i[vm]|i\.[vm]\.|s[cq]|s\.[cq]\.|sub-?(?:q|cut)"
            r"|(?:oral|rectal|nasal|topical|sublingual|subcutaneous|intramuscular|intravenous)(?:ly)?"
            r"|tablets?|capsules?|doses?|injections?|infusions?)"
            r"| of(?: (?!(?:an?|and|or|in|with|over|for|then|to|at|on|after|before|within|until|by|from|per|each|every|once|is|are)\b)"
            r"[a-z-]+){1,3}?)")
# "mg", "mg/kg/day", "mL an hour", "mg once weekly". A "d" right after a figure may be the one in "3D".
_SIZED = re.compile(
    rf"[ -]?(?!d\b|(?:dai|week|month|year)ly\b){_SIZE}(?!-[a-z])"
    rf"(?:(?: ?/ ?|{_BETWEEN}* (?:for |once )?(?:per|an?|each|every) ){_SIZE}(?! (?:later|apart|after|before|ago)\b)"
    rf"|{_BETWEEN}* (?:once )?(?:hour|dai|week|month|year)ly\b)*")
# What tells that a dose goes by the size of the body.
_BODY = re.compile(r"kg\b|\bkilo|\bweigh|\bmsq\b|\bsurface")
_ONE_OF = re.compile(rf"\b(?:an?|per|each|every|first) (?={_SIZE})")
# The units a drug is given in. "A gram" and "half a liter" are doses, too.
_DOSE = re.compile(rf"[ -]?(?!us\b)(?:{'|'.join(name for name, (kind, _) in _SIZES.items() if kind != 'time')})s?\b(?!-[a-z])")
_A_DOSE = re.compile(rf"\bhalf(?: an?)?(?={_DOSE.pattern})|\b(?:an?|single|each)(?=[ -](?:unit|gram|lit(?:er|re)|ounce|pound)\b)")
# "1000 mcg daily for a week, then weekly for a month, and monthly thereafter" gives three rhythms for one amount.
_THEN = r"(?:then|thereafter|after that|afterwards?|followed by)"
_RHYTHM = (r"(?:(?:once )?(?:(?:hour|dai|week|month|year)ly|(?:each|every) (?:hour|day|week|month|year))"
           r"|once (?:an?|per) (?:hour|day|week|month|year))\b")
_LATER = re.compile(rf"(?:\b{_THEN},?|→) (?:an? )?{_RHYTHM}|(?:,|\band) {_RHYTHM}(?= ?(?:[x×]|for\b|{_THEN}\b))")
_SENTENCE = re.compile(rf"\. (?!{_THEN}\b)")
_UNSURE = re.compile(r"[ -]?[dmsy]\b")  # Days or "3D", meters or months, seconds or "her 60s".
_TO = re.compile(r" ?(?:to|or|through|-) ?(?:\d+(?:\.\d+)?|\.\d+)| or (?:more|less|fewer)\b")
_GOES_ON = re.compile(r"(?!(?:st|nd|rd|th|s)\b)(?:-?[a-z]|[ -]lead\b)")
_ABOUT = r"(?:about |around |roughly |approximately |just |or equal to )?$"
_MEASURED = re.compile(
    r"(?:\b(?:below|under|above|over|than|at least|at most|up to|exceed(?:s|ing)?|within|equals?|equal to|score|inr|ph|"
    r"target|threshold|cut-?off|ratio|goal|level|ha?emoglobin|lactate|potassium|albumin)(?: (?:of|is|at|falls to|reaches))? "
    r"|[<>≤≥=] ?)" + _ABOUT)
_STRICTLY = re.compile(r"(?:\b(?:below|under|above|less than|greater than|equals?|equal to) |[<>≤≥=] ?)" + _ABOUT)
_RANGE_BEFORE = re.compile(r"\d ?(?:to|-|through) ?$|between \d+(?:\.\d+)? and $")
_RANGE_AFTER = re.compile(r" ?(?:to|-|through) ?\d")
_OR_MORE = re.compile(r" or (?:more|less|fewer|higher|lower|above|below|greater|older|younger|longer)\b")


# How many times a day, however it is written. "Every 48 hours" stays a number of hours.
_IN_A_DAY = re.compile(r"\b(once|twice|thrice|times?|doses?) (?:in|within|per|over|every) (?:a )?24[ -]?h(?:ours?|rs?)?\b")
_SOME = r"[1-9](?: ?(?:to|-|or) ?[1-9])?"
_OFTEN = re.compile(
    r"\b(?:(?:(?:once|twice|[1-9](?: times?)?)-? ?(?:to|-|or) ?)?(?:once|twice|thrice|[1-9](?: or more)?[ -]?(?:times?|x|×))"
    r"(?:[ -](?:(?:a|per|each|every) )?(?:day|daily)|/ ?d(?:ay)?)"
    rf"|{_SOME} (?:(?:equal(?:ly)? )?divided doses|daily doses|doses(?: (?:daily|(?:a|per|each|every) day)|/ ?d(?:ay)?))"
    r"|(?P<short>[btq]\.?i\.?d|q\.?d)"
    r"|(?P<hours>(?:every|q) ?\d+(?: ?(?:to|-|or) ?\d+)?[ -]?h(?:ours?|rs?)?|\d+[ -]hourly))\b"
)
_TOLD = {"once": 1, "twice": 2, "thrice": 3, "qd": 1, "bid": 2, "tid": 3, "qid": 4}
# What a source may say instead. "10 mg daily" may be told as "once a day".
_MEANS = tuple((re.compile(said), f"{times} a day") for times, said in (
    (1, r"\bdaily\b|\b(?:a|per|each|every) day\b|/ ?d(?:ay)?\b|\b(?:each|every|the) (?:morning|evening|night)\b"
        r"|\bnightly\b|\bat night\b|\bbedtime\b|\bq\.?(?:h\.?s|a\.?m|p\.?m)\b"),
    (2, r"\bmorning\b[^.;]{0,40}\b(?:evening|night|bedtime)\b|\bq?\.?a\.?m\b[^;]{0,40}\bq?\.?p\.?m\b"),
    (3, r"\bmeals?\b"), (4, r"\bmeals?,? and (?:at )?bedtime\b"), (24, r"\bhourly\b|\bevery hour\b")))
_APART = re.compile(r"\b(?:(\d+)[ -]?h(?:ours?|rs?)? (?:apart|intervals?)|q ?(\d+)(?! ?[dwm]))\b")
# "As a bolus" is as one bolus. "Three times a week" and "5 mg a dose" name no single one.
_SINGLE = re.compile(
    r"\b(?:an?|single) (?:tablet|pill|capsule|puff|spray|drop|vial|ampo?ule|bolus|cycle|course|drink|half-life)\b"
    r"|\bsingle dose\b|\b(?:within|after|for|over|in|about|than|least|by|another) an? (?:minute|hour|day|week|month|year)\b"
    r"|\ban? (?:minute|hour|day|week|month|year) (?:later|apart|after|before|ago)\b")


def _spoken(words: list[str]) -> list[str]:
    """["one", "hundred", "forty"] is ["140"]. ["one", "forty"] is ["1", "40"]: two numbers, or one said short."""
    out: list[str] = []
    whole, part, last, at = 0, 0, "", 0
    while at < len(words):
        word = words[at]
        at += 1
        n = _ONES.get(word, _TENS.get(word, 0))
        if word == "point":
            digits = ""
            while at < len(words) and (words[at] in _TENS or _ONES.get(words[at], 10) < 10):
                ten = _TENS.get(words[at], 0)
                more = ten and at + 1 < len(words) and 0 < _ONES.get(words[at + 1], 0) < 10
                digits += str(ten // 10) if more else str(ten or _ONES[words[at]])
                at += 1
            out.append(f"{whole + part}.{digits or 0}")
            whole, part, last = 0, 0, ""
            continue
        ends = word in _ONES or word in _TENS
        if ends and (last == "ones" or last == "tens" and not 0 < n < 10) or word == "hundred" and (last == "hundred" or part > 99):
            out.append(str(whole + part))
            whole, part = 0, 0
        if ends:
            part, last = part + n, "tens" if word in _TENS else "ones"
        elif word == "hundred":
            part, last = (part or 1) * 100, "hundred"
        else:
            whole, part, last = whole + (part or 1) * _LARGE[word], 0, "large"
    return [*out, str(whole + part)] if last else out


def _digits(text: str) -> str:
    """The text in lower case, its number words as digits. "~" joins two that may be one: "one forty"."""
    out = re.sub(r"(?<=\d)[ -]?MU\b", " million units", text)                      # but not mU
    out = re.sub(r"\bm(?:²|2\b)|\bsquare met(?:er|re)s?\b", "msq", out)             # not "m" for meters or months
    out = re.sub(r"\b10 ?(?:\^ ?-?\d+|[⁰¹²³⁴-⁹⁻]+)", " ", out)                   # 150 × 10⁹/L is 150
    out = unicodedata.normalize("NFKC", re.sub("[⁰¹²³⁴-⁹₀-₉⁻]", "", out)).replace("µ", "μ").lower()
    out = re.sub("[‐‑‒–—−]", "-", out)
    out = re.sub(r"\b(?:(mm) (?=hg\b)|(cm) (?=h2?o\b)|international (?=units?\b))", r"\1\2", out)
    out = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", out)
    out = re.sub(r"\bten to the (?:minus )?\w+", " ", out)
    out = _AND.sub(r"\1 ", re.sub(r"\ba (?=hundred|thousand|million)", "one ", out))
    out = _MANY.sub(lambda m: f"{float(m[1]) * _LARGE[m[2]]:.0f}", out)           # "2 million" is 2,000,000

    def said(match: re.Match[str]) -> str:
        words, before, after = re.findall("[a-z]+", match[0]), out[:match.start()].rstrip(), out[match.end():]
        if words[0] == "point" and (before[-1:] in {"", *".!?:;"} or after[:1] == ":") and not _UNIT.match(after):
            words = words[1:]                                                   # "Point one: ..." only counts
        found = _spoken(words)
        line = found[0]
        for one, other in zip(found, found[1:]):
            short = one.isdigit() and other.isdigit() and 0 < int(one) < 100 and 9 < int(other) < 100
            line += ("~" if short else " ") + other
        return line

    out = re.sub(r"\b(\d+)[ -]and[ -](?:a|1)[ -]half\b", r"\1.5", _SPOKEN.sub(said, out))
    out = re.sub(r"(\d+\.\d+) (10{6}(?:000)?)\b", lambda m: f"{float(m[1]) * int(m[2]):.0f}", out)  # "two point four million"
    # "ninety-fifth" is 95. A small ordinal is a place in a list, a fraction or a unit of time.
    return _ORDINAL.sub(lambda m: f"{int(m[1] or 0) + _ORDINALS[m[2]]}th" if m[1] or _ORDINALS[m[2]] > 10 else m[0], out)


def _often(plain: str) -> tuple[set[str], str]:
    """How many times a day, and the text without the words that say so."""
    found: set[str] = set()

    def said(match: re.Match[str]) -> str:
        if match["short"]:
            times = [_TOLD[match[0].replace(".", "")]]
        else:
            times = [_TOLD.get(n) or int(n) for n in re.findall(r"\d+|once|twice|thrice", match[0])]
        if match["hours"]:
            hours, times = times, [24 // n for n in times if n and 24 % n == 0]
        found.update(f"{n} a day" for n in times)
        return match[0] if match["hours"] and len(times) < len(hours) else " "

    return found, _OFTEN.sub(said, _IN_A_DAY.sub(r"\1 a day", plain))


def _measure(plain: str, at: int, value: float) -> tuple[str, str, float | None, str] | None:
    """What a figure with this unit measures, how much, per how much time, and how much of it is above the line: "15 mg/L"
    and "15 mcg/mL" are one amount."""
    unit = _SIZED.match(plain, at)
    if unit is None:
        return None
    (kind, size), *by = [_SIZES[word] for word in (w.rstrip("s") for w in re.findall("[a-zμ]+", unit[0])) if word in _SIZES]
    each, top = None, f"{value * size:.6g} {kind}"
    for what, much in by:
        if what == "time":
            each = much
        else:
            kind, size = f"{kind} per {'body' if what == 'surface' or (what, much) == ('mass', 1000) else what}", size / much
    return kind, f"{value * size:.6g} {kind}", each, top


def _named(plain: str, match: re.Match[str]) -> bool:
    """A digit in a name: CD4, COVID-19, 12-lead or 17-hydroxy, but not q12h or U-100."""
    before = plain[max(0, match.start() - 3):match.start()]
    return bool(re.search(r"[a-z]-?$", before) and not re.search(r"(?:^|[^a-z])[qux]-?$", before)
                or _GOES_ON.match(plain, match.end()) and not _UNIT.match(plain, match.end()))


def _facts(value: float, kind: str, amount: str, each: float | None, top: str) -> Iterator[str]:
    """What a source says with one figure and its unit."""
    yield from (f"{value} in {kind}", amount, f"{amount} each {each}", f"{value} in some unit", f"{top} above the line")
    if not kind.endswith(" per body"):
        yield f"{top} for the whole body"


def _measured(plain: str) -> Iterator[str]:
    """What the figures of a source measure, and which of them stand alone. The first of a range has the unit of the second."""
    for match in _NUMBER.finditer(plain):
        value, more = float(match[0]), _TO.match(plain, match.end())
        end = (more or match).end()
        if found := _measure(plain, end, value):
            _, amount, each, top = found
            yield from _facts(value, *found)
            if _BODY.search(plain, max(0, match.start() - 80), end + 80):
                yield f"{top} by the body"
            # A later rhythm only counts if it is slower. "15 mg weekly" never becomes 15 mg a day.
            for said in _LATER.findall(_SENTENCE.split(plain[end:], 1)[0]) if each else ():
                if (slower := _SIZES[said.split()[-1]][1]) > each:
                    yield f"{amount} each {slower}"
        elif not _named(plain, match) and (_UNSURE.match(plain, end) or not _UNIT.match(plain, end)):
            yield f"{value} alone"
    for match in _ONE_OF.finditer(plain):
        if found := _measure(plain, match.end(), 1):
            yield from (*_facts(1.0, *found), f"{found[1]} each None")


def known(*texts: str) -> frozenset[float | str]:
    """Every number the texts give in any form, what they measure, and how many times a day. One that only a word or a name
    gives is kept apart: "IV", "CD4", "twice", "over an hour"."""
    found: set[float | str] = set()
    for text in texts:
        plain = _A_DOSE.sub(lambda m: "0.5" if m[0].startswith("half") else "1", _digits(" ".join(text.split())))
        often, rest = _often(plain)
        found |= often | {times for said, times in _MEANS if said.search(rest)}
        found |= {f"{24 // int(n)} a day" for pair in _APART.findall(rest) for n in pair if n and int(n) and 24 % int(n) == 0}
        words = {1} if _SINGLE.search(plain) else set()
        words |= {_ROMAN[r] for r in re.findall(r"\b[IVX]+\b", text) if r in _ROMAN}
        words |= {n for word in re.findall("[a-z]+", plain) for n in _PARTS.get(word, ())}
        for number in _NUMBER.finditer(plain):
            named = _named(plain, number) and not any(unit.match(plain, number.end()) for unit in (_SIZED, _DOSE))
            (words if named else found).add(float(number[0]))
        found |= {f"{float(n)} in a word" for n in words} | {*_measured(plain)}
        found |= {float(int(a) * 100 + int(b)) for a, b in re.findall(r"(\d+)~(\d+)", plain)}
    return frozenset(found)


def _claimed(plain: str) -> Iterator[list[list[tuple[float, int]]]]:
    """Each figure a text states and where it ends, in every way it can be read: "one forty" is 140, or 1 and 40."""
    for match in _NUMBER.finditer(plain):
        before, after, value = plain[:match.start()], plain[match.end():], float(match[0])
        if before.endswith("~"):
            continue
        if pair := re.match(r"~(\d+)", after):
            other, end = float(pair[1]), match.end() + pair.end()
            yield [[(value * 100 + other, end)], [(value, match.end()), (other, end)]]
            continue
        if _named(plain, match) or value == 1 and re.match(r"[ -]second\b", after):  # "One second."
            continue
        small = value <= 10 and "." not in match[0]
        measured = (_STRICTLY if value < 2 else _MEASURED).search(before)
        if (not small or _UNIT.match(after) or measured or value > 1 and _OR_MORE.match(after)
                or _RANGE_AFTER.match(after) or _RANGE_BEFORE.search(before)):
            yield [[(value, (_TO.match(plain, match.end()) or match).end())]]


def _wrong(plain: str, value: float, end: int, given: frozenset[float | str]) -> bool:
    """The source does not give this figure, or only a word or a name of it does and here it is a dose, or it has other
    units there. The same amount in other units is no slip."""
    if value not in given:
        return f"{value} in a word" not in given or _DOSE.match(plain, end) is not None
    found = _measure(plain, end, value)
    if found is None or f"{value} alone" in given:
        return False
    kind, amount, each, top = found
    if f"{value} in {kind}" in given:
        return amount not in given or each is not None and not {f"{amount} each {each}", f"{amount} each None"} & given
    if f"{top} above the line" not in given:  # "0.4 mg every 4 hours" gives no 4 mg.
        return f"{value} in some unit" in given and not (kind == "time" and f"{value} in a word" in given)
    if kind.endswith(" per body"):
        return f"{top} by the body" not in given
    return f"{top} for the whole body" not in given and _BODY.search(plain) is None


def stray(text: str, given: frozenset[float | str]) -> bool:
    """Does the text state a figure, or a number of times a day, that is not among those given?"""
    often, plain = _often(_digits(text))
    return bool(often - given) or any(
        all(any(_wrong(plain, value, end, given) for value, end in reading) for reading in readings) for readings in _claimed(plain))
