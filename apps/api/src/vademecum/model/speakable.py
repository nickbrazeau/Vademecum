"""Text as a voice should say it (ADR 0027, ADR 0046).

What a reader skims, a voice reads out: "S. aureus", "2-4 mg/kg", "≥ 500",
"vs.", "stage IV". Everything a speech engine could misread is written out in
words here, numbers included. That is a safety rule, not a nicety: one engine
read "0.5 mg." as "zero. Five milligrams", and "IV fluids" as "Roman four".
"""

from __future__ import annotations

import re
import unicodedata

GENERA = {
    "S. aureus": "Staphylococcus aureus", "S. epidermidis": "Staphylococcus epidermidis",
    "S. lugdunensis": "Staphylococcus lugdunensis", "S. pyogenes": "Streptococcus pyogenes",
    "S. agalactiae": "Streptococcus agalactiae", "S. pneumoniae": "Streptococcus pneumoniae",
    "S. anginosus": "Streptococcus anginosus", "S. mitis": "Streptococcus mitis",
    "S. maltophilia": "Stenotrophomonas maltophilia", "S. stercoralis": "Strongyloides stercoralis",
    "E. coli": "E coli", "E. faecalis": "Enterococcus faecalis", "E. faecium": "Enterococcus faecium",
    "E. cloacae": "Enterobacter cloacae", "E. histolytica": "Entamoeba histolytica",
    "K. pneumoniae": "Klebsiella pneumoniae", "K. oxytoca": "Klebsiella oxytoca",
    "P. aeruginosa": "Pseudomonas aeruginosa", "P. mirabilis": "Proteus mirabilis", "P. jirovecii": "Pneumocystis jirovecii",
    "P. falciparum": "Plasmodium falciparum", "P. vivax": "Plasmodium vivax",
    "A. baumannii": "Acinetobacter baumannii", "A. fumigatus": "Aspergillus fumigatus", "A. flavus": "Aspergillus flavus",
    "M. tuberculosis": "Mycobacterium tuberculosis", "M. avium": "Mycobacterium avium",
    "M. kansasii": "Mycobacterium kansasii", "M. abscessus": "Mycobacterium abscessus",
    "M. pneumoniae": "Mycoplasma pneumoniae", "M. catarrhalis": "Moraxella catarrhalis",
    "C. difficile": "Clostridioides difficile", "C. perfringens": "Clostridium perfringens",
    "C. botulinum": "Clostridium botulinum", "C. jejuni": "Campylobacter jejuni", "C. diff": "C diff",
    "C. trachomatis": "Chlamydia trachomatis", "C. burnetii": "Coxiella burnetii",
    "C. neoformans": "Cryptococcus neoformans", "C. albicans": "Candida albicans", "C. auris": "Candida auris",
    "C. glabrata": "Candida glabrata", "H. influenzae": "Haemophilus influenzae", "H. flu": "H flu",
    "H. pylori": "Helicobacter pylori", "H. capsulatum": "Histoplasma capsulatum",
    "N. meningitidis": "Neisseria meningitidis", "N. gonorrhoeae": "Neisseria gonorrhoeae",
    "L. monocytogenes": "Listeria monocytogenes", "L. pneumophila": "Legionella pneumophila",
    "B. fragilis": "Bacteroides fragilis", "B. henselae": "Bartonella henselae", "B. pertussis": "Bordetella pertussis",
    "B. cepacia": "Burkholderia cepacia", "B. burgdorferi": "Borrelia burgdorferi",
    "T. gondii": "Toxoplasma gondii", "T. pallidum": "Treponema pallidum", "T. cruzi": "Trypanosoma cruzi",
}
_GENERA = re.compile(r"\b(?:" + "|".join(re.escape(k).replace(r"\ ", r"\s*") for k in GENERA) + r")(?!\w)")
_BY_SHAPE = {re.sub(r"\s", "", short): full for short, full in GENERA.items()}

# --- numbers ---------------------------------------------------------------------

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen"
    " seventeen eighteen nineteen"
).split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
_LARGE = ((1_000_000_000, "billion"), (1_000_000, "million"), (1_000, "thousand"))
_ORDINAL = {
    "one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth",
    "twelve": "twelfth",
}
_FRACTIONS = {
    "1/2": "one half", "1/3": "one third", "2/3": "two thirds", "1/4": "one quarter", "3/4": "three quarters",
}
_RAISED = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉", "01234567890123456789")


def _whole(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f" {_ONES[n % 10]}" if n % 10 else "")
    if n < 1000:
        return f"{_ONES[n // 100]} hundred" + (f" {_whole(n % 100)}" if n % 100 else "")
    for size, name in _LARGE:
        if n >= size:
            return f"{_whole(n // size)} {name}" + (f" {_whole(n % size)}" if n % size else "")
    raise ValueError("unreachable")


def _digits(text: str) -> str:
    return " ".join(_ONES[int(d)] for d in text)


def _number(text: str) -> str:
    """ "0.05" -> "zero point zero five", "1,250" -> "one thousand two hundred fifty". """
    whole, _, part = text.replace(",", "").partition(".")
    said = _whole(int(whole)) if len(whole) <= 12 else _digits(whole)
    return f"{said} point {_digits(part)}" if part else said


def _ordinal(text: str) -> str:
    *before, last = _whole(int(text)).split()
    last = _ORDINAL.get(last) or (last[:-1] + "ieth" if last.endswith("y") else last + "th")
    return " ".join([*before, last])


def _year(n: int) -> str:
    century, rest = divmod(n, 100)
    if n % 1000 < 10:
        return _whole(n)
    return f"{_whole(century)} " + (_whole(rest) if rest > 9 else f"oh {_ONES[rest]}" if rest else "hundred")


# "In her 60s", "sodium in the 120s" and "the 1990s". Anywhere else, or after a space, an s is a second. A ribosome's "50S" is neither.
_DECADE = r"['’]?([1-9]\d{0,2}0)['’]?s\b"
_DECADES = re.compile(
    r"(?:\b(?i:his|her|their|your|age[ds]?|early|mid|late|low|lower|high|upper|(?:in|into|to|from|through|since|by|between) the)[ -]"
    rf"|\b(?=1[7-9]\d0|20\d0)){_DECADE}(?:(?:(?:,|,? (?:and|or|to|through)| over)(?: the)? |/){_DECADE})*")


def _decade(match: re.Match[str]) -> str:
    n = int(match[1])
    said = _year(n) if 1700 <= n < 2100 else _whole(n)
    return said[:-1] + "ies" if said.endswith("y") else said + "s"


# --- units -----------------------------------------------------------------------

# Letters that only count as a unit straight after a number or inside "mg/kg/h".
_UNITS = {
    "mcg": "microgram", "ug": "microgram", "μg": "microgram", "mg": "milligram", "g": "gram", "kg": "kilogram",
    "ng": "nanogram", "pg": "picogram", "mL": "milliliter", "ml": "milliliter", "dL": "deciliter", "dl": "deciliter",
    "L": "liter", "l": "liter", "uL": "microliter", "μL": "microliter", "mm3": "cubic millimeter",
    "mEq": "milliequivalent", "meq": "milliequivalent", "mmol": "millimole", "umol": "micromole", "μmol": "micromole",
    "nmol": "nanomole", "mol": "mole", "mOsm": "milliosmole", "IU": "international unit", "mIU": "milli-international unit",
    "U": "unit", "units": "unit", "unit": "unit", "cells": "cell", "cell": "cell", "doses": "dose", "dose": "dose",
    "cm": "centimeter", "mm": "millimeter", "nm": "nanometer", "μm": "micrometer", "m2": "square meter",
    "mmHg": "millimeter of mercury", "mm Hg": "millimeter of mercury", "cmH2O": "centimeter of water",
    "cm H2O": "centimeter of water", "bpm": "beat per minute", "kcal": "kilocalorie", "kPa": "kilopascal",
    "Hz": "hertz", "msec": "millisecond", "ms": "millisecond", "s": "second", "sec": "second", "secs": "second",
    "min": "minute", "mins": "minute", "h": "hour", "hr": "hour", "hrs": "hour", "hour": "hour",
    "d": "day", "day": "day", "wk": "week", "wks": "week", "week": "week", "mo": "month", "yr": "year", "yrs": "year",
    "year": "year", "breath": "breath", "puff": "puff", "tab": "tablet", "tabs": "tablet",
}
_UNIT = "|".join(re.escape(u) for u in sorted(_UNITS, key=len, reverse=True))
_MEASURE = re.compile(rf"(?P<n>\d[\d,.]*\d|\d)?(?P<gap>\s?-?\s?)(?<![A-Za-z])(?P<units>(?:{_UNIT})(?:\s?/\s?(?:{_UNIT}))*)(?![A-Za-z0-9])")
_PER_UNIT = re.compile(rf"(?<=[\d%])\s?/\s?({_UNIT})(?![A-Za-z0-9])")


def _plural(unit: str) -> str:
    first, _, rest = unit.partition(" of ") if " of " in unit else unit.partition(" per ")
    joint = " of " if " of " in unit else " per "
    named = first if first == "hertz" else first + "s"
    return named + (joint + rest if rest else "")


def _measure(match: re.Match[str]) -> str:
    n, units = match["n"], [u.strip() for u in match["units"].split("/")]
    if n is None and len(units) == 1:
        return match[0]
    names = [_UNITS[u] for u in units]
    first = names[0] if n == "1" or "-" in match["gap"] else _plural(names[0])  # "a 5-mg tablet"
    return f"{n + ' ' if n else match['gap']}{' per '.join([first, *names[1:]])}"


# --- clinical shorthand -------------------------------------------------------------

_ROMAN = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12,
    "XIII": 13,
}
_NUMERAL = "XIII|XII|XI|IX|X|VIII|VII|VI|IV|V|III|II|I"
# One letter, or IV, is a numeral only after a word that takes one: "IV fluids" is not "four fluids".
_COUNTED = (
    r"(?i:types?|stages?|class(?:es)?|grades?|phases?|groups?|categor(?:y|ies)|levels?|factors?|nerves?|CN|NYHA|Mobitz|Killip"
    r"|Fontaine|Rutherford|Child|Salter|Harris|angiotensin|collagen|complex|zones?|trials?|part|leads?|MEN|pneumocytes?)"
)
_AFTER_COUNTED = re.compile(
    rf"\b({_COUNTED})\s+((?:{_NUMERAL})[abc]?(?:\s*(?:,|and|or|to|through|/|-|–)\s*(?:{_NUMERAL})[abc]?)*)(?![A-Za-z0-9])")
_ALONE = re.compile(r"(?<![A-Za-z0-9-])(XIII|XII|XI|IX|VIII|VII|VI|III|II)([abc]?)(?![A-Za-z0-9])")
_ONE_NUMERAL = re.compile(rf"\b({_NUMERAL})([abc]?)(?![A-Za-z0-9])")


def _numeral(match: re.Match[str]) -> str:
    return _ONES[_ROMAN[match[1]]] + (f" {match[2].upper()}" if match[2] else "")


DOSING = (
    (r"q\.?\s?(\d{1,2})\s?[-–]\s?(\d{1,2})\s?h(?:rs?)?\b", r"every \1 to \2 hours"),
    (r"q\.?\s?(\d{1,2})(?=\s?(?:d|days?|wks?|weeks?|mo|months?)\b)", r"every \1"),
    (r"q\.?\s?1\s?h(?:r)?\b", "every hour"), (r"q\.?\s?(\d{1,2})\s?h(?:rs?)?\b", r"every \1 hours"),
    *((r"\.?".join(letters) + r"(?![A-Za-z])(?:\.(?=\s+[a-z\d(]|[,;:)]))?", said) for letters, said in (
        ("bid", "twice daily"), ("tid", "three times daily"), ("qid", "four times daily"), ("qod", "every other day"),
        ("qd", "daily"), ("qhs", "at bedtime"), ("qam", "every morning"), ("qpm", "every evening"), ("prn", "as needed"),
    )),
)
WORDS = tuple((re.compile(pattern), said) for pattern, said in (
    (r"\bvs\b\.?|\bv\.(?=\s)", "versus"), (r"\be\.g\.,?", "for example,"), (r"\bi\.e\.,?", "that is,"),
    (r"\betc\.", "et cetera"), (r"\bapprox\.", "approximately"), (r"\bDr\.", "Doctor"), (r"\bSt\.(?=\s[A-Z])", "Saint"),
    (r"\bMr\.", "Mister"), (r"\bMs\.", "Miz"), (r"\bMrs\.", "Missus"), (r"\bet al\.", "and colleagues"),
    (r"\ba\.m\.(?=\s+[a-z])|\ba\.m\b", "A M"), (r"\bp\.m\.(?=\s+[a-z])|\bp\.m\b", "P M"),
    (r"\bw/o\b", "without"), (r"\bw/(?=\s|\w)", "with "), (r"\bhx\b", "history"), (r"\btx\b", "treatment"), (r"\bdx\b", "diagnosis"),
    (r"\bHbA1[cC]\b|\bHgbA1[cC]\b", "hemoglobin A 1 C"), (r"\bCrCl\b", "creatinine clearance"),
    (r"\bHCO3-?(?!\w)", "bicarbonate"), (r"\bNa\+(?!\w)", "sodium"), (r"\bK\+(?!\w)", "potassium"),
    (r"\bCa(?:2\+|\+\+)(?!\w)", "calcium"), (r"\bMg(?:2\+|\+\+)(?!\w)", "magnesium"), (r"\bCl-(?!\w)", "chloride"),
    (r"\bHBsAg\b", "hepatitis B surface antigen"), (r"\bHBeAg\b", "hepatitis B E antigen"), (r"\bHBs\b", "HBS"),
    (r"\bO157:H7\b", "O one fifty seven H seven"), (r"\bCHA2DS2-VAS[cC]\b", "CHADS VASc"), (r"\bCAR-T\b", "CAR T"), (r"\bspp\.", "species"),
    (r"\bV/Q\b", "V Q"), (r"\bT\s?1/2(?!\d)", "half life"), (r"\bx\s?(?=\d)", "times "),
    (r"(?:(?<=[A-Za-z])|(?<=[A-Za-z]\d))\+(?=[\s,.;:)]|$)", " positive"), (r"\b([A-Z]{2,}\d?|Rh)-(?=[\s,.;:)]|$)", r"\1 negative"),
))
SYMBOLS = (
    ("≥", " greater than or equal to "), ("≤", " less than or equal to "), (">=", " greater than or equal to "),
    ("<=", " less than or equal to "), ("±", " plus or minus "), ("+/-", " plus or minus "), ("→", " leads to "),
    ("×", " times "), ("≈", " about "), ("~", " about "), ("≠", " is not "), ("=", " equals "), ("&", " and "),
    ("%", " percent"), ("°C", " degrees Celsius"), ("°F", " degrees Fahrenheit"), ("°", " degrees"), ("+", " plus "),
    ("↑", " increased "), ("↓", " decreased "),
)
_GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "Δ": "delta", "ε": "epsilon", "κ": "kappa", "λ": "lambda",
    "μ": "micro", "π": "pi", "σ": "sigma", "τ": "tau", "ω": "omega", "Ω": "omega",
}
# Joined, these make one word. Any other hyphen is a space to a voice.
_JOINED = re.compile(r"\b(re|co|de|pre|non|un|sub)-(?=[a-z])", re.IGNORECASE)
_YEAR = re.compile(r"\b(in|since|from|until|before|after|by|the|of|and|to|through)\s+((?:19|20)\d\d)(?![\d,.]*\d|\s?(?:%|percent|" + _UNIT + r")\b)", re.IGNORECASE)
_KEPT = re.compile(r"[^\w\s.,;:!?…—()'’-]|_")


def speakable(text: str) -> str:
    """One line in plain words and simple punctuation: no digits, symbols or markup."""
    out = unicodedata.normalize("NFC", str(text)).replace("µ", "μ")
    out = re.sub("[½⅓⅔¼¾]", lambda m: " " + unicodedata.normalize("NFKC", m[0]), out).replace("⁄", "/")
    out = re.sub(r"(?<=\d)(?=[⁰¹²³⁴-⁹])", "^", out).translate(_RAISED)          # 10⁹
    out = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", out)                       # [label](url)
    out = re.sub(r"[*`#]+|(?<!\w)_|_(?!\w)", "", out)
    out = re.sub(r"\[\d+(?:[-–,]\s?\d+)*\]", "", out)                         # citation numbers
    out = re.sub("[‐‑−]", "-", out).replace("...", "…").replace("--", "—")
    out = re.sub(r"(\d)\s?([%°])\s?[-–]\s?(?=\d+(?:\.\d+)?\s?\2)", r"\1-", out)  # 30°-45° is 30-45°
    out = re.sub(r"(?<![\w.)%°/])(?<![\d%°]\s)[-–](?=\.?\d)", "minus ", out)   # a T-score of -2.5
    out = re.sub(r"(\d)\s+[-–]\s+(\d)", r"\1-\2", out)                         # a range, not a pause
    out = re.sub(r"(\ds)\s?[-–]\s?(?=\d+s\b)", r"\1 to ", out)                 # 40s-60s
    out = re.sub(r"\s[-–]\s", " — ", out)
    out = _DECADES.sub(lambda m: re.sub(_DECADE, _decade, m[0]), out)
    out = _GENERA.sub(lambda m: _BY_SHAPE[re.sub(r"\s", "", m[0])], out)
    for pattern, said in WORDS:
        out = pattern.sub(said, out)
    out = _AFTER_COUNTED.sub(lambda m: f"{m[1]} {re.sub(r'\s*[-–]\s*', ' to ', _ONE_NUMERAL.sub(_numeral, m[2]))}", out)
    out = _ALONE.sub(_numeral, out)
    for pattern, said in DOSING:
        out = re.sub(r"\b" + pattern, said, out, flags=re.IGNORECASE)
    out = re.sub(r"(?<=\d)[a-c](?![A-Za-z])", lambda m: m[0].upper(), out)     # stage 3a: the letter, not "a"
    out = re.sub(r"(\d[ABC]?)\s*[-–]\s*(\d)", r"\1 to \2", out)
    out = re.sub(r"(\d)\s?\^\s?(\d)", r"\1 to the \2", out)
    out = _MEASURE.sub(_measure, out)
    out = _PER_UNIT.sub(lambda m: f" per {_UNITS[m[1]]}", out)
    out = re.sub(r"(?<=[a-z])\s?/\s?(?=\d)", " per ", out).replace("H2O", "water")  # mL/min/1.73 m2
    out = re.sub(r"(\d)\s*>\s*(\d)", r"\1 more than \2", out)
    out = re.sub(r">(?!=)\s*(?=\d)", " more than ", out)
    out = re.sub(r"<(?!=)\s*(?=\d)", " less than ", out)
    for symbol, said in SYMBOLS:
        out = out.replace(symbol, said)
    out = out.replace(">", " greater than ").replace("<", " less than ")
    for letter, name in _GREEK.items():
        out = re.sub(rf"(?<=\w)[-]?{letter}(?!\w)", f" {name}", out).replace(letter, f"{name} " if letter != "μ" else name)
    out = _YEAR.sub(lambda m: f"{m[1]} {_year(int(m[2]))}", out)
    out = re.sub(r"(?<=\d)\s+(?=[1-3]/[234](?![\d/]))", " and ", out)             # 1 1/2
    for shape, said in _FRACTIONS.items():
        out = re.sub(rf"(?<![\d/.]){shape}(?![\d/])", said, out)
    out = re.sub(r"(\d)\s*/\s*(\d)", r"\1 over \2", out)                      # 90/60
    out = re.sub(r"(\d)\s?:\s?(\d)", r"\1 to \2", out)                        # 1:1000
    out = re.sub(r"\b(\d{1,4})(?:st|nd|rd|th)\b", lambda m: _ordinal(m[1]), out)
    out = re.sub(r"(?<=[A-Za-z])-?(?=\d)|(?<=\d)-?(?=[A-Za-z])", " ", out)    # CD4, COVID-19, 5-HT3
    out = re.sub(r"(?<![\d.])\.(?=\d)", "0.", out)                            # .5 is zero point five
    out = re.sub(r"\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", lambda m: _number(m[0]), out)
    out = _JOINED.sub(r"\1", out)
    out = re.sub(r"(?<=\w)-(?=\w)", " ", out.replace("/", " "))               # TMP/SMX, beta-blocker
    out = _KEPT.sub(" ", out).replace("’", "'").replace(" -", " ").replace("- ", " ")
    out = re.sub(r"\s+", " ", out)
    out = re.sub(r"([(]) ", r"\1", out)
    return re.sub(r" ([,.;:!?…)])", r"\1", out).strip()
