"""The figures in a clinical text, as values, so that a line can be held against its source.

"48 hours", "forty-eight hours" and "48-hour" are one figure. Units are not read: 1.5 g agrees
with 1500 mg, and so would 1500 g. That is left to the reader. A digit in a name (CD4, COVID-19,
12-lead) is not a figure, and nor is a small count with nothing to measure it by ("two questions").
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
_UNIT = re.compile(
    r"[ -]?(?:[%°]|(?:percent|per cent|percentile|mcg|[mkunpfμ]?g|(?:micro|milli|kilo|nano|pico)?grams?|[mduμ]?l|"
    r"(?:milli|deci|micro)?lit(?:er|re)s?|mm|cm|m|(?:milli|centi)?met(?:er|re)s?|inch(?:es)?|mmhg|cmh2o|kpa|[mnpuμ]?mol|"
    r"(?:milli|micro|nano|pico)?moles?|meq|milliequivalents?|mosm|(?:milli)?osmoles?|[muμ]?i?u|"
    r"(?:milli|micro)?(?:international )?units?|hz|hertz|joules?|"
    r"hours?|hourly|hrs?|h|days?|d|weeks?|weekly|wks?|months?|mo|years?|yrs?|y|minutes?|mins?|seconds?|secs?|s|"
    r"times|fold|degrees?|beats?|breaths?|bpm|cells?|copies|watts?|kcal|(?:kilo)?calories|drinks?|doses?|"
    r"tablets?|puffs?|standard deviations?)\b(?!-[a-z]))"
)
_ABOUT = r"(?:about |around |roughly |approximately |just |or equal to )?$"
_MEASURED = re.compile(
    r"(?:\b(?:below|under|above|over|than|at least|at most|up to|exceed(?:s|ing)?|within|equals?|equal to|score|inr|ph|"
    r"target|threshold|cut-?off|ratio|goal|level|ha?emoglobin|lactate|potassium|albumin)(?: (?:of|is|at|falls to|reaches))? "
    r"|[<>≤≥=] ?)" + _ABOUT)
_STRICTLY = re.compile(r"(?:\b(?:below|under|above|less than|greater than|equals?|equal to) |[<>≤≥=] ?)" + _ABOUT)
_RANGE_BEFORE = re.compile(r"\d ?(?:to|-|through) ?$|between \d+(?:\.\d+)? and $")
_RANGE_AFTER = re.compile(r" ?(?:to|-|through) ?\d")
_OR_MORE = re.compile(r" or (?:more|less|fewer|higher|lower|above|below|greater|older|younger|longer)\b")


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
    out = re.sub(r"\b10 ?(?:\^ ?-?\d+|[⁰¹²³⁴-⁹⁻]+)", " ", text)                  # 150 × 10⁹/L is 150
    out = unicodedata.normalize("NFKC", re.sub("[⁰¹²³⁴-⁹₀-₉⁻]", "", out)).replace("µ", "μ").lower()
    out = re.sub("[‐‑‒–—−]", "-", out)
    out = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", out)
    out = re.sub(r"\bten to the (?:minus )?\w+", " ", out)
    out = _AND.sub(r"\1 ", re.sub(r"\ba (?=hundred|thousand|million)", "one ", out))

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

    out = _SPOKEN.sub(said, out)
    # "ninety-fifth" is 95. A small ordinal is a place in a list, a fraction or a unit of time.
    return _ORDINAL.sub(lambda m: f"{int(m[1] or 0) + _ORDINALS[m[2]]}th" if m[1] or _ORDINALS[m[2]] > 10 else m[0], out)


def known(*texts: str) -> frozenset[float]:
    """Every number the texts give in any form, those in names included."""
    found: set[float] = set()
    for text in texts:
        plain = _digits(text)
        found |= {float(n) for n in _NUMBER.findall(plain)}
        found |= {float(int(a) * 100 + int(b)) for a, b in re.findall(r"(\d+)~(\d+)", plain)}
        found |= {float(_ROMAN[r]) for r in re.findall(r"\b[IVX]+\b", text) if r in _ROMAN}
        found |= {float(n) for word in re.findall("[a-z]+", plain) for n in _PARTS.get(word, ())}
    return frozenset(found)


def _claimed(text: str) -> Iterator[tuple[float, ...]]:
    """Each figure a text states. A pair is one number said short, or two numbers."""
    plain = _digits(text)
    for match in _NUMBER.finditer(plain):
        before, after, value = plain[:match.start()], plain[match.end():], float(match[0])
        if before.endswith("~"):
            continue
        if pair := re.match(r"~(\d+)", after):
            yield value, float(pair[1])
            continue
        unit = _UNIT.match(after)
        if re.search(r"[a-z]-?$", before) and not re.search(r"(?:^|[^a-z])[qx]-?$", before):
            continue                                                             # CD4, COVID-19, but q12h
        if not unit and re.match(r"-?[a-z]|[ -]lead\b", after) and not re.match(r"(?:st|nd|rd|th|s)\b", after):
            continue                                                             # 12-lead, 17-hydroxy
        if value == 1 and re.match(r"[ -]second\b", after):
            continue                                                             # "One second."
        small = value <= 10 and "." not in match[0]
        measured = (_STRICTLY if value < 2 else _MEASURED).search(before)
        if not small or unit or measured or value > 1 and _OR_MORE.match(after) or _RANGE_AFTER.match(after) or _RANGE_BEFORE.search(before):
            yield (value,)


def stray(text: str, given: frozenset[float]) -> bool:
    """Does the text state a figure that is not among those given?"""
    def has(value: float) -> bool:
        return any(round(value * scale, 6) in given for scale in (1, 1000, 0.001))

    return any(
        not all(map(has, values)) and not (len(values) == 2 and has(values[0] * 100 + values[1])) for values in _claimed(text)
    )
