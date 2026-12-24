"""One medical term, many names: short forms, full names, plurals and spellings.

A resident who types "DKA" and a source that says "diabetic ketoacidosis" mean
the same thing, so both wordings must reach the same teaching text. This module
only widens a search. It never rewrites a source, a flag or an answer, and a
link between two names is not a clinical statement.

The names are in terminology.tsv, one term per line, so a person can read and
correct them without reading code.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from functools import lru_cache
from importlib import resources

STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "about", "be", "by", "can", "could", "did",
    "do", "does", "for", "from", "had", "has", "have", "how", "i", "if", "in", "is",
    "it", "its", "me", "my", "of", "on", "or", "our", "should", "that", "the", "their",
    "then", "there", "these", "this", "to", "was", "we", "were", "what", "when", "where", "which",
    "who", "why", "will", "with", "would", "you", "your", "unsure", "review", "explain", "learn", "compare",
    "between", "need",
    "am", "been", "but", "so", "than", "they", "them", "he", "she", "his", "her", "him", "us",
    "vs", "versus", "tell", "help", "understand", "difference", "differences", "confused",
    "know", "never", "remember", "patient", "patients", "people", "someone",
    "work", "works", "mean", "means", "matter", "matters", "happen", "happens", "actually", "really", "exactly",
    "get", "gets", "getting", "use", "used", "using", "keep", "forget", "struggle", "struggling", "unclear", "think",
    "again", "approach", "distinguish", "differentiate", "different",
    "all", "any", "each", "every", "some", "after", "before", "during", "while", "also", "just", "even", "ever", "always",
    "often", "usually", "more", "most", "many", "much", "other", "another", "both", "either", "because", "whether", "into",
    "make", "makes", "made", "give", "given", "want", "please", "here", "now", "way", "ways", "thing", "things",
    "read", "question", "questions", "topic", "topics", "basics", "overview", "everything", "anything", "something",
})
MAX_WORDINGS = 200
_BEYOND_ASCII = re.compile(r"[^\x00-\x7f]")
_JOINING = frozenset({"with", "without", "of", "in", "due", "from", "after", "type"})

# American, then British. A form that is not a real word simply finds nothing.
_SPELLING = tuple((re.compile(us), gb, re.compile(back), again) for us, gb, back, again in (
    (r"(?<!c)hem(?=[ao])", "haem", "haem", "hem"), (r"(?<!a)emi(?=[ac])", "aemi", "aemi", "emi"),
    (r"(?<!o)edem", "oedem", "oedem", "edem"), (r"(?<!o)esoph", "oesoph", "oesoph", "esoph"),
    ("rrhe", "rrhoe", "rrhoe", "rrhe"), ("pnea$", "pnoea", "pnoea$", "pnea"), ("tumor", "tumour", "tumour", "tumor"),
    ("pediatr", "paediatr", "paediatr", "pediatr"), ("orthoped", "orthopaed", "orthopaed", "orthoped"),
    ("^fet(?=al|us)", "foet", "^foet", "fet"), ("celiac", "coeliac", "coeliac", "celiac"),
    ("^cec(?=al|um)", "caec", "^caec", "cec"), ("^fec(?=al|es)", "faec", "^faec", "fec"),
    ("^estr(?=o|a)", "oestr", "^oestr", "estr"), ("anesth", "anaesth", "anaesth", "anesth"),
    ("gynec", "gynaec", "gynaec", "gynec"), ("ization", "isation", "isation", "ization"),
    ("center", "centre", "centre", "center"), ("fiber", "fibre", "fibre", "fiber"),
    ("behavior", "behaviour", "behaviour", "behavior"), ("goiter", "goitre", "goitre", "goiter"),
    ("leukocyt", "leucocyt", "leucocyt", "leukocyt"),
))
_GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "kappa": "κ", "lambda": "λ"}
_LATIN = {letter: name for name, letter in _GREEK.items()}


def _plain(text: str) -> str:
    if text.isascii():
        return text
    return _BEYOND_ASCII.sub(lambda c: "" if unicodedata.combining(c[0]) else c[0], unicodedata.normalize("NFD", text))


def written(text: str) -> list[str]:
    """The words as typed, without accents."""
    return re.findall(r"[^\W_]+", _plain(text))


def words(text: str) -> list[str]:
    """The same words the full-text index stores."""
    return [word.casefold() for word in written(text)]


def subject(text: str) -> str:
    """The words that carry meaning, for comparing a whole title with a whole question."""
    return f" {' '.join(word for word in words(text) if word not in STOP)} "


def titles(title: str) -> list[str]:
    """What an article title names, with and without a bracketed short form. A “ · ” suffix is only a label."""
    name = title.split(" · ", 1)[0]
    return [subject(name), subject(re.sub(r"\([^()]*\)", " ", name))]


def _plural(word: str) -> str:
    if word.endswith(("coccus", "bacillus", "embolus", "thrombus")):
        return word[:-2] + "i"
    if word.endswith("is"):
        return word[:-2] + "es"
    if word.endswith("y") and word[-2:-1] not in "aeiou":
        return word[:-1] + "ies"
    return word + ("es" if word.endswith(("s", "x", "ch", "sh")) else "s")


def _singular(word: str) -> tuple[str, ...]:
    if len(word) < 4 or not word.endswith("s") or word.endswith(("ss", "us", "is")):
        return ()
    if word.endswith("ies"):
        return (word[:-3] + "y",)
    if word.endswith("es"):
        return (word[:-1], word[:-2], word[:-2] + "is")
    return (word[:-1],)


def _spellings(word: str) -> tuple[str, ...]:
    british = american = word
    for us, gb, back, again in _SPELLING:
        british, american = us.sub(gb, british), back.sub(again, american)
    return tuple({british, american, _GREEK.get(word, word), _LATIN.get(word, word)} - {word})


def _other_forms(word: str) -> tuple[str, ...]:
    """Singular, plural and the other spelling of an ordinary word."""
    if len(word) < 4 or not word.isalpha():
        return _spellings(word)
    forms = {word, _plural(word), *_singular(word)}
    return tuple(sorted({other for form in forms for other in (form, *_spellings(form))} - {word}))


def _lines(name: str) -> list[tuple[str, ...]]:
    """Every way one full name is written: hyphens joined or not, possessive or not, plural, spelling."""
    joined = re.sub(r"\b(non|pre|post|anti|multi|co|re|intra|inter|micro|auto|over|sub)-(?=[a-zA-Z])", r"\1", name)
    found: dict[tuple[str, ...], None] = {}
    for text in (name, joined):
        for form in (text, re.sub(r"(?<=\w)['’]s?(?=\s)", "", text), re.sub("['’]", "", text)):
            base = tuple(words(form))
            for line in (base, base[:-1] + (_plural(base[-1]),)):
                found[line] = None
                for other in zip(*[(_british(w), _GREEK.get(w, w), _LATIN.get(w, w)) for w in line], strict=True):
                    found[other] = None
    return list(found)


def _british(word: str) -> str:
    for us, gb, _, _ in _SPELLING:
        word = us.sub(gb, word)
    return word


@dataclass(frozen=True)
class Term:
    """One meaning. `lines` and `exact` are the names that prove a source is about it."""

    full: str
    lines: tuple[str, ...]
    exact: tuple[str, ...]
    apart: tuple[tuple[str, ...], ...]  # the words of each full name, wherever they stand
    subject: bool                       # false for everyday shorthand such as "workup"

    def named_in(self, *fields: Field) -> bool:
        return any(says(f.line, line) for f in fields for line in self.lines) or any(
            name in f.written for f in fields for name in self.exact)


@dataclass(frozen=True)
class _Name:
    """One way to type a term. A `strict` short form is also an ordinary word, or another
    short form in different capitals (EGFR, eGFR). It stands for itself only as written."""

    text: str
    content: tuple[str, ...]
    term: Term
    short: str  # The short form itself, without a plural ending. Empty for a full name.
    strict: bool
    cased: bool


class Field:
    """A piece of a source: its words as written, and as the index stores them."""

    __slots__ = ("line", "written")

    def __init__(self, text: str) -> None:
        self.written = f" {' '.join(written(text))} "
        self.line = self.written.casefold()


def says(line: str, name: str) -> bool:
    """Whether a line contains a name. "Non-small cell lung cancer" does not name small cell lung cancer."""
    at = line.find(name)
    while at >= 0:
        if not line.endswith(" non", 0, at):
            return True
        at = line.find(name, at + 1)
    return False


def _content(tokens: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    return tuple(t for t in tokens if t not in STOP) or tuple(tokens)


def _kept(typed: list[str], stops: frozenset[str]) -> list[tuple[str, str]]:
    """The words that count, as typed and in lower case. "US" in capitals counts; "us" does not."""
    return [(word, word.casefold()) for word in typed if word.casefold() not in STOP or word in stops]


def table() -> list[tuple[list[tuple[str, str]], list[str]]]:
    """The file, parsed: short forms with their marks, then full names."""
    rows = []
    for line in resources.files(__package__).joinpath("terminology.tsv").read_text("utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            short, full = line.split("\t")
            forms = [(form.rstrip("!?*"), form[len(form.rstrip("!?*")):]) for form in short.split("~")]
            rows.append((forms, full.split("~")))
    return rows


@lru_cache(maxsize=1)
def _names() -> dict[str, tuple[_Name, ...]]:
    """Every name, keyed by its first meaningful word, longest first."""
    rows = table()
    meanings = Counter(form for forms, _ in rows for form in {text for text, _ in forms})
    cases = defaultdict(set)
    for forms, _ in rows:
        for text, _ in forms:
            cases[tuple(words(text))].add(text)
    index: dict[str, list[_Name]] = defaultdict(list)
    for forms, full in rows:
        lines = [line for name in full for line in _lines(name)]
        exact = []
        for text, mark in forms:
            if "?" in mark or meanings[text] > 1:
                continue  # It may mean something else in a source.
            both = (text, text + "s")
            if "!" in mark or len(cases[tuple(words(text))]) > 1:
                exact += [f" {' '.join(written(form))} " for form in both]
            else:
                lines += [tuple(words(form)) for form in both]
        apart = dict.fromkeys(_content(words(name)) for name in full)
        term = Term(full[0], tuple(dict.fromkeys(f" {' '.join(line)} " for line in lines)), tuple(exact),
                    tuple(name for name in apart if len(name) > 1), not any("*" in mark for _, mark in forms))
        for text, mark in forms:
            strict, conflict = "!" in mark, len(cases[tuple(words(text))]) > 1
            for form in (text, text + "s"):
                # "ASC-US" is typed both ways, and "us" alone is a filler word.
                for content in {_content(words(form)), tuple(word for _, word in _kept(written(form), _written_stops()))}:
                    if content:
                        index[content[0]].append(
                            _Name(" ".join(written(form)), content, term, text, strict, strict or conflict))
        # "US Preventive Services Task Force" is typed with its capitals, and "US" alone is an ultrasound.
        typed = [tuple(word for _, word in _kept(written(name), _written_stops())) for name in full]
        for content in dict.fromkeys([*(_content(line) for name in full for line in _lines(name)), *typed]):
            if content:
                index[content[0]].append(_Name(" ".join(content), content, term, "", False, False))
    return {first: tuple(sorted(names, key=lambda n: -len(n.content))) for first, names in index.items()}


@lru_cache(maxsize=1)
def _full_names() -> frozenset[str]:
    return frozenset(" ".join(line) for forms, full in table() if not any("*" in mark for _, mark in forms)
                     for name in full for line in _lines(name))


@lru_cache(maxsize=1)
def _written_stops() -> frozenset[str]:
    """Short forms such as AS that are ordinary filler words in lower case."""
    return frozenset(text for forms, _ in table() for text, mark in forms if "!" in mark and text.casefold() in STOP)


@dataclass(frozen=True)
class Need:
    """One typed word and every way a source may say it."""

    word: str
    literal: bool
    lines: tuple[str, ...] = ()
    exact: tuple[str, ...] = ()
    apart: tuple[tuple[str, ...], ...] = ()

    def met(self, *fields: Field) -> bool:
        return (
            (self.literal and any(f" {self.word} " in f.line for f in fields))
            or any(name in f.written for f in fields for name in self.exact)
            or any(says(f.line, line) for f in fields for line in self.lines)
            or any(all(any(f" {word} " in f.line for f in fields) for word in name) for name in self.apart)
        )

    def query(self) -> str:
        """The same choice for the full-text index. Words only, so nothing typed can become an operator."""
        found = dict.fromkeys([self.word] if self.literal else [])
        found.update(dict.fromkeys(line.strip() for line in self.lines))
        found.update(dict.fromkeys(name.strip().casefold() for name in self.exact if name.strip().casefold() not in STOP))
        either = [f'"{name}"' for name in found]
        either += ["(" + " AND ".join(f'"{word}"' for word in name) + ")" for name in self.apart]
        return "(" + " OR ".join(either) + ")"

    def also(self, other: Need) -> Need:
        both = lambda name: tuple(dict.fromkeys(getattr(self, name) + getattr(other, name)))  # noqa: E731
        return Need(self.word, self.literal or other.literal, both("lines"), both("exact"), both("apart"))


@dataclass(frozen=True)
class Group:
    """Typed words that make one name count once, so "DKA" and its full name weigh the same."""

    words: frozenset[str]
    lines: tuple[str, ...] = ()
    exact: tuple[str, ...] = ()
    text: str = ""
    known: bool = False  # A medical name from the list, not an ordinary word.

    def said(self, *fields: Field) -> bool:
        """The name itself is there, not only its words in different places."""
        return any(says(f.line, line) for f in fields for line in self.lines) or any(
            name in f.written for f in fields for name in self.exact)

    def met(self, found: set[str], *fields: Field) -> bool:
        """All of its words are there, and not only as the opposite ("non-small cell lung cancer")."""
        opposite = any(f" non{line}" in f.line for f in fields for line in self.lines)
        return self.words <= found and (not opposite or self.said(*fields))


def broader(group: Group) -> list[str]:
    """What a name is a kind of or belongs to, closest first: "heart failure" for HFrEF.

    The wider name ends the longer one, stands before a word such as "with", or
    opens it with two words or more ("pulmonary embolism severity index"). The
    "norepinephrine" inside "serotonin-norepinephrine reuptake inhibitor" is another subject.
    """
    found: dict[str, int] = {}
    for line in group.lines if group.known else ():
        parts = line.split()
        ends = [len(parts), *(n for n, word in enumerate(parts) if n and word in _JOINING)]
        spans = [(at, end) for end in ends for at in range(end) if parts[at - 1:at] != ["non"]]
        for at, end in [*spans, *((0, end) for end in range(2, len(parts)))]:
            name = " ".join(parts[at:end])
            if name in _full_names() and f" {name} " not in group.lines:
                found[name] = end - at
    return sorted(found, key=lambda name: -found[name])


@dataclass(frozen=True)
class Meaning:
    """A typed short form and what it may stand for."""

    short: str
    terms: tuple[Term, ...]


@dataclass(frozen=True)
class Question:
    needs: tuple[Need, ...]
    groups: tuple[Group, ...]
    wordings: tuple[str, ...]  # The whole question, said every way.
    meanings: tuple[Meaning, ...]
    typed: int

    @property
    def words(self) -> list[str]:
        return [need.word for need in self.needs]

    def reading(self, *fields: Field) -> tuple[int, ...]:
        """Which meaning of each ambiguous short form these fields are about. Unknown comes last."""
        return tuple(
            next((n for n, term in enumerate(m.terms) if term.named_in(*fields)), len(m.terms))
            for m in self.meanings if len(m.terms) > 1
        )


def _longest(kept: list[tuple[str, str]], at: int) -> list[_Name]:
    """The longest name that starts here. An exact match of capitals beats a loose one."""
    size, found = 0, []
    for name in _names().get(kept[at][1], ()):
        length = len(name.content)
        if length < size:
            break
        if tuple(word for _, word in kept[at:at + length]) == name.content:
            size = length
            found.append(name)
    typed = " ".join(word for word, _ in kept[at:at + size])
    exact = [name for name in found if name.short and _as_written(name, typed)]
    return exact or found


def _as_written(name: _Name, typed: str) -> bool:
    return _content(name.text.split()) == tuple(typed.split())


@lru_cache(maxsize=512)
def read(text: str, limit: int = 12) -> Question:
    """Read a typed question: its search words, the names in it, and what they may mean."""
    typed = written(text)
    shouting = len(typed) > 4 and text.upper() == text
    kept = _kept(typed, frozenset() if shouting else _written_stops())
    needs: dict[str, Need] = {}
    groups: list[Group] = []
    pieces: list[tuple[str, ...]] = []
    meanings: dict[str, Meaning] = {}
    at = 0
    while at < len(kept):
        names = _longest(kept, at)
        span = kept[at:at + (len(names[0].content) if names else 1)]
        at += len(span)
        shown = " ".join(word for word, _ in span)
        exact = bool(names) and bool(names[0].short) and _as_written(names[0], shown)
        # A short form that is also a word ("HIT") stands for itself only in capitals.
        strict = exact and all(name.cased for name in names)
        terms = tuple(dict.fromkeys(name.term for name in names))
        lines = tuple(dict.fromkeys(line for term in terms for line in term.lines))
        capitals = tuple(dict.fromkeys(name for term in terms for name in term.exact))
        apart = tuple(dict.fromkeys(name for term in terms for name in term.apart))
        if terms:
            pieces.append(tuple(dict.fromkeys(
                [shown.casefold(), *(" ".join(_content(tuple(line.split()))) for line in lines)])))
            subject = any(term.subject for term in terms)
            if subject and names[0].short and (exact or not all(name.strict for name in names)):
                meanings.setdefault(shown, Meaning(shown, terms))
            groups.append(Group(frozenset(word for _, word in span), lines, capitals, shown, subject))
        else:
            lines = tuple(f" {form} " for form in _other_forms(span[0][1]))
            pieces.append((span[0][1],))
            groups.append(Group(frozenset({span[0][1]}), (f" {span[0][1]} ", *lines), text=shown))
        # "G-CSF" is one name. A stray G and CSF are not.
        whole = bool(names) and bool(names[0].short) and len(span) > 1
        if strict:
            capitals = tuple(dict.fromkeys((f" {shown} ", *capitals)))
        elif whole:
            lines = tuple(dict.fromkeys((f" {shown.casefold()} ", *lines)))
        for _, word in span:
            need = Need(word, not strict and not whole, lines, capitals, apart)
            needs[word] = needs[word].also(need) if word in needs else need
    chosen = tuple(needs.values())[:limit]
    inside = {need.word for need in chosen}
    lines = [""]
    for choices in pieces:
        lines = [f"{line} {choice}" for line in lines
                 for choice in (choices if len(lines) * len(choices) <= MAX_WORDINGS else choices[:1])]
    return Question(
        chosen, tuple(dict.fromkeys(replace(g, words=g.words & inside) for g in groups if g.words & inside)),
        tuple(f"{line} " for line in lines) if kept else (), tuple(meanings.values()), len(needs),
    )


def same(text: str) -> str:
    """One key for one topic, so "DKA" and "Diabetic ketoacidosis" are filed together.

    Everything that is not a known name stays, symbols included: "<30" and ">30"
    are different topics. A short form with several meanings stays as typed.
    """
    text = " ".join(unicodedata.normalize("NFC", text).split())
    kept = [(m.start(), m.end(), _plain(m.group())) for m in re.finditer(r"[^\W_]+", text)]
    kept = [k for k in kept if k[2].casefold() not in STOP or k[2] in _written_stops()]
    typed = [(word, word.casefold()) for _, _, word in kept]
    out, at, copied = [], 0, 0
    while at < len(kept):
        names = _longest(typed, at)
        span = len(names[0].content) if names else 1
        shown = " ".join(word for word, _ in typed[at:at + span])
        terms = {name.term.full for name in names if not name.strict or name.text == shown}
        if len(terms) == 1:
            out += [text[copied:kept[at][0]], terms.pop()]
            copied = kept[at + span - 1][1]
        at += span
    return "".join([*out, text[copied:]]).casefold()


def glossary(texts: list[str]) -> list[dict[str, str]]:
    """The short forms a finished text uses, each with its full name, for the reader.

    One with several meanings is listed only if the text itself spells one of
    them out. Otherwise it is left off rather than guessed.
    """
    whole = Field(" . ".join(texts))
    found: dict[str, str] = {}
    for text in texts:
        kept, at = _kept(written(text), _written_stops()), 0
        while at < len(kept):
            names = _longest(kept, at)
            span = len(names[0].content) if names else 1
            shown = " ".join(word for word, _ in kept[at:at + span])
            at += span
            if not names or not names[0].short or not _as_written(names[0], shown):
                continue
            terms = {name.term.full: name.term for name in names if name.term.subject}
            if len(terms) > 1:
                terms = {full: term for full, term in terms.items() if term.named_in(whole)}
            if len(terms) == 1:
                found.setdefault(names[0].short, next(iter(terms)))
    return [{"short": short, "full": full} for short, full in found.items()]
