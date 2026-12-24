"""How each word of a line sounds, in the symbols the Kokoro voices were trained on (ADR 0046).

Kokoro is usually given its sounds by espeak, which guesses at a word it does not
know. It guesses badly at medicine: "edema", "venous", "debridement", "psoriasis"
and most drug names came out wrong. So each word is looked up, best source first:

1. this program's own list: the owner's words, then medical_words.tsv;
2. initials, said letter by letter ("DKA");
3. the dictionary the voices were trained with (Misaki, Apache 2.0), including
   endings, prefixes and compounds it does not list;
4. a sound-alike spelling that came with this one script;
5. espeak.

American English only. A British voice is still read by espeak (kokoro.py).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

DICTIONARY = ("us_silver.json", "us_gold.json")  # the second wins: people corrected it
_VOWEL = "AIOWYQaeiouæɑɐɒɔəɛɜɪʊʌᵊᵻ"
_STARTS_WITH_VOWEL = re.compile(f"[ˈˌ]?[{_VOWEL}]")

# --- symbols ---------------------------------------------------------------------

_TIED = (
    ("ʔˌn\u0329", "tᵊn"), ("ʔn\u0329", "tᵊn"), ("ʔn", "tᵊn"), ("a^ɪ", "I"), ("a^ʊ", "W"), ("d^ʒ", "ʤ"), ("e^ɪ", "A"),
    ("t^ʃ", "ʧ"), ("ɔ^ɪ", "Y"), ("ə^l", "ᵊl"), ("o^ʊ", "O"), ("ʲ", ""), ("e", "A"), ("ɚ", "əɹ"), ("ɝ", "ɜɹ"), ("r", "ɹ"),
    ("x", "k"), ("ç", "k"), ("ɐ", "ə"), ("ɬ", "l"), ("\u0303", ""), ("ɜːɹ", "ɜɹ"), ("ɜː", "ɜɹ"), ("ɪə", "iə"), ("ː", ""),
    ("g", "ɡ"), ("^", ""), ("o", "ɔ"), ("ɹɹ", "ɹ"),
)
_PAIRS = re.compile("aɪ|aʊ|dʒ|eɪ|tʃ|ɔɪ|oʊ")


def plain(text: str) -> str:
    """Without accents: "Sjögren" and "Sjogren" are one word."""
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def from_ipa(sounds: str) -> str:
    """espeak's phonetic alphabet, or a person's, in the voices' own symbols."""
    sounds = _PAIRS.sub(lambda m: f"{m[0][0]}^{m[0][1]}", sounds.replace("\u0361", "^"))
    for theirs, ours in _TIED:
        sounds = sounds.replace(theirs, ours)
    sounds = re.sub("(\\S)\u0329", r"ᵊ\1", sounds)
    return re.sub(f"([ˈˌ])([^{_VOWEL}ˈˌ ]+)(?=[{_VOWEL}])", r"\2\1", sounds)  # the mark sits on the vowel


def _finish(sounds: str) -> str:
    """The first Kokoro voices were trained with T for the soft t in "water"."""
    return sounds.replace("ɾ", "T").replace("ʔ", "t")


# --- sound-alike spellings ----------------------------------------------------------

_CONSONANTS = {
    "dge": "ʤ", "tch": "ʧ", "ch": "ʧ", "sh": "ʃ", "zh": "ʒ", "th": "θ", "dh": "ð", "ph": "f", "kh": "k", "gh": "ɡ", "wh": "w",
    "qu": "kw", "nk": "ŋk", "ng": "ŋ", "ck": "k", "kn": "n", "x": "ks", "j": "ʤ", "g": "ɡ", "c": "k", "q": "k", "r": "ɹ",
    "y": "j", **{letter: letter for letter in "bdfhklmnpstvwz"},
}
# Four vowels change with their stress, so they wait as capitals: E "eh", N "oh", R "er", U "uh".
_VOWELS = {
    "eye": "I", "igh": "I", "aye": "I", "ire": "Iəɹ", "ore": "ɔɹ", "are": "ɛɹ", "ure": "jʊɹ", "air": "ɛɹ", "ehr": "ɛɹ",
    "eer": "ɪɹ", "ear": "ɪɹ", "ihr": "ɪɹ", "oor": "ʊɹ", "ahr": "ɑɹ", "ohr": "ɔɹ", "ar": "ɑɹ", "or": "ɔɹ",
    "er": "R", "ir": "R", "ur": "R", "ay": "A", "ai": "A", "ei": "A", "ey": "A", "ee": "i", "ea": "i", "eh": "E", "ih": "ɪ",
    "oh": "N", "oe": "N", "oa": "N", "oo": "u", "ew": "u", "uu": "ʊ", "uh": "U", "ah": "ɑ", "aw": "ɔ", "au": "ɔ", "ow": "W",
    "ou": "W", "oy": "Y", "oi": "Y", "ie": "I", "ye": "I",
}
_SHORT = {"a": "æ", "e": "ɛ", "i": "ɪ", "o": "ɑ", "u": "U", "y": "ɪ"}       # "nab", "sin"
_LONG = {"a": "A", "e": "i", "i": "I", "o": "N", "u": "u", "y": "I"}        # "zole", "mide"
_OPEN = {"a": "U", "e": "i", "i": "ɪ", "o": "N", "u": "u", "y": "I"}        # "ko", "my"
_CLASS = _VOWEL + "ENRU"


def _syllable(text: str) -> str | None:
    """One syllable of a sound-alike spelling, unstressed. None if it holds something this cannot read."""
    out, at = "", 0
    while at < len(text):
        rest = text[at:]
        vowel = next((v for v in _VOWELS if rest.startswith(v) and (v != "ye" or (at and rest == v))), None)
        if vowel:
            out, at = out + _VOWELS[vowel], at + len(vowel)
            continue
        if rest[0] in _SHORT and not (rest[0] == "y" and len(rest) > 1 and rest[1] in "aeiou"):
            after = re.match(r"[a-z](?:tch|ch|sh|th|ph|[^aeiouy])(e?)", rest)
            if after and after[1] and after.end() == len(rest):
                out += _LONG[rest[0]]                                        # a silent e: "mide", "vice"
                text = text[:-2] + {"c": "s", "g": "j"}.get(text[-2], text[-2])
            else:
                closed = after and not re.match(r"[a-z][^aeiouy][aeiouy]", rest)
                out += (_SHORT if closed else _OPEN)[rest[0]]
            at += 1
            continue
        letters = "s" if re.match("c[eiy]", rest) else next((c for c in _CONSONANTS if rest.startswith(c)), None)
        if letters is None:
            return None
        at += len(letters)
        while text[at:at + 1] == letters[-1] and len(letters) == 1:            # "siss"
            at += 1
        out += _CONSONANTS[letters]
    return out


def _stressed(syllable: str, mark: str) -> str:
    return re.sub(f"[{_CLASS}]", lambda m: mark + {"E": "ɛ", "N": "O", "R": "ɜɹ", "U": "ʌ"}.get(m[0], m[0]), syllable, count=1)


# How a sound changes in fluent American speech, on syllables parted by dots.
_FLUENT = [(re.compile(pattern.replace(r"[^\WV]", f"[^{_CLASS}ˈˌ.]").replace("V", f"[{_CLASS}]")), new) for pattern, new in (  # V is any vowel
    (r"(?<=\.)([^.ˈˌ]*)ɛ(?=[mn](\.|$))", r"\1ə"),    # "PEN em"
    (r"(?<=\.)([^.ˈˌ]*)ɪ(?=\.)", r"\1ə"),            # "FLOX ih sin"
    (r"(?<![ˈˌ])E(?=\.)", "ə"),                       # "meh TOH"
    (r"(?<=\.)([^.ˈˌ]*)ju(?=\.)", r"\1jə"),          # "LIZ yoo mab"
    (r"([ˈˌ]Vn)\.(?=[kɡ])", r"\1ŋ."),                # "van koh"
    (r"nŋ", "ŋ"),
    (r"(?<=\.)([^.ˈˌ]*)ɛd$", r"\1ᵻd"),                # "say ted"
    (r"\.", ""),
    (r"(?<!V)Ul$", "ᵊl"),                              # "NAY zul"
    (r"([^\WV])\1", r"\1"),
    (r"E", "ɛ"), (r"N", "O"), (r"R", "əɹ"), (r"U", "ə"),
    (r"(?<=[ˈˌ]V)t[əɪ]n$", "tᵊn"),                     # "STAT in"
    (r"(?<=V)t(?!ᵊ)(?=V)", "ɾ"), (r"(?<=ɹ)t(?=V)", "ɾ"),  # "SY tiss"
)]


def respelled(said: str) -> str | None:
    """A sound-alike spelling in the voices' symbols: "mehr oh PEN em".

    Each syllable is read by fixed rules, so a person can predict what a spelling
    will say. The last syllable in capitals carries the stress, and any earlier one
    in capitals a lighter stress. What is left open is filled in the way the voices'
    own dictionary does it.
    """
    parts = re.findall("[A-Za-z]+", plain(said))
    read = [_syllable(part.lower()) for part in parts]
    if not parts or None in read:
        return None
    loud = [n for n, part in enumerate(parts) if part.isupper() and (len(part) > 1 or len(parts) == 1)]
    main = loud[-1] if loud else max(0, len(parts) - 3) if len(parts) > 2 else 0
    light, n = set(loud[:-1]), 0
    while n < main - 1 and len(loud) < 2:                       # every other syllable before the main one
        weak = re.search("[NU]$" if n else "U$", read[n])
        if not weak:
            light.add(n)
        n += 1 if weak else 2
    for n in range(len(parts) - 1, main, -1):                   # "-mide", "-zole", "-mab" keep some weight
        full = f"[AINiuWY][^{_CLASS}]+$|I$" if n == main + 1 else f"[AIuWY]|[Niæɑɔ][^{_CLASS}]+$"
        if n + 1 not in light and re.search(full, read[n]) and not (n == main + 1 and n + 1 < len(parts)):
            light.add(n)
        elif n + 1 < len(parts) and not re.match(f"[{_CLASS}]", read[n + 1]):
            read[n] = re.sub("N$", "U", read[n])                # "SY kloh veer"
    word = ".".join(_stressed(s, "ˈ" if n == main else "ˌ") if n == main or n in light else s for n, s in enumerate(read))
    for pattern, new in _FLUENT:
        word = pattern.sub(new, word)
    return word


def sounds_of(said: str, espeak: Callable[[str], str]) -> str:
    """A list entry in symbols: a sound-alike spelling, or phonetic letters between slashes."""
    if len(said) > 2 and said.startswith("/") and said.endswith("/"):
        return from_ipa(said[1:-1])
    return respelled(said) or from_ipa(espeak(said.lower())).replace(" ", "")


# --- endings, prefixes, initials ------------------------------------------------------


def _with_s(sounds: str) -> str:
    if sounds[-1] in "szʃʒʧʤ":
        return sounds + "ᵻz"
    return sounds + ("s" if sounds[-1] in "ptkfθ" else "z")


def _with_ed(sounds: str) -> str:
    if sounds[-1] in "td":
        return _soft(sounds) + "ᵻd"
    return sounds + ("t" if sounds[-1] in "pkfθʃsʧ" else "d")


def _soft(sounds: str) -> str:
    """The t in "treated" and "treating" softens between vowels."""
    return sounds[:-1] + "ɾ" if re.search(f"[{_VOWEL}ɹ]t$", sounds) else sounds


def _endings(word: str) -> list[tuple[str, Callable[[str], str]]]:
    """The simpler words this one may be built from, and what its ending adds."""
    found: list[tuple[str, Callable[[str], str]]] = []
    if word.endswith("'s"):
        found.append((word[:-2], _with_s))
    elif word.endswith("s'"):
        found.append((word[:-1], str))
    elif word.endswith("s") and not word.endswith("ss"):
        found += [(word[:-1], _with_s)]
        found += [(word[:-3] + "y", _with_s)] if word.endswith("ies") else [(word[:-2], _with_s)] if word.endswith("es") else []
    elif word.endswith("ed"):
        found += [(word[:-3] + "y", _with_ed)] if word.endswith("ied") else [(word[:-1], _with_ed), (word[:-2], _with_ed)]
        found += [(word[:-3], _with_ed)] if word[-4:-3] == word[-3:-2] else []
    elif word.endswith("ing"):
        add = lambda sounds: _soft(sounds) + "ɪŋ"  # noqa: E731
        found += [(word[:-3], add), (word[:-3] + "e", add)]
        found += [(word[:-4], add)] if word[-5:-4] == word[-4:-3] else []
    elif word.endswith("ically"):
        found.append((word[:-4], lambda sounds: sounds + "li"))
    elif word.endswith("ly"):
        found.append((word[:-2], lambda sounds: sounds + "li"))
    return [(base, add) for base, add in found if len(base) > 1]


_PREFIXES = {
    "angio": "ˌænʤiO", "anti": "ˌænti", "arthro": "ˌɑɹθɹO", "auto": "ˌɔɾO", "bi": "bˌI", "bio": "bˌIO", "broncho": "bɹˌɑŋkO",
    "cardio": "kˌɑɹdiO", "cerebro": "səɹˌibɹO", "chemo": "kˌimO", "chole": "kˌOlə", "co": "kˌO", "contra": "kˌɑntɹə", "costo": "kˌɑstO",
    "cyto": "sˌIɾO", "de": "dˌi", "dermato": "dˌɜɹməɾO", "dys": "dɪs", "echo": "ˌɛkO", "electro": "əlˌɛktɹO", "endo": "ˌɛndO",
    "epi": "ˌɛpi", "extra": "ˌɛkstɹə", "fibro": "fˌIbɹO", "gastro": "ɡˌæstɹO", "glomerulo": "ɡləmˌɛɹjəlO", "haemo": "hˌimO",
    "hemato": "hˌimæɾO", "hemo": "hˌimO", "hepato": "hˌɛpəɾO", "hyper": "hˌIpəɹ", "hypo": "hˌIpO", "immuno": "ˌɪmjənO",
    "inter": "ˌɪntəɹ", "intra": "ˌɪntɹə", "leuko": "lˌukO", "lympho": "lˌɪmfO", "macro": "mˌækɹO", "mal": "mˌæl", "mega": "mˌɛɡə",
    "meta": "mˌɛɾə", "micro": "mˌIkɹO", "mid": "mˌɪd", "mono": "mˌɑnO", "multi": "mˌʌlti", "myco": "mˌIkO", "myelo": "mˌIəlO",
    "myo": "mˌIO", "nephro": "nˌɛfɹO", "neuro": "nˌʊɹO", "non": "nˌɑn", "oligo": "ˌɑləɡO", "osteo": "ˌɑstiO", "over": "ˌOvəɹ",
    "para": "pˌæɹə", "patho": "pˌæθO", "peri": "pˌɛɹi", "pneumo": "nˌumO", "poly": "pˌɑli", "post": "pˌOst", "pre": "pɹˌi", "pro": "pɹˌO",
    "pseudo": "sˌudO", "psycho": "sˌIkO", "radio": "ɹˌAdiO", "re": "ɹˌi", "retro": "ɹˌɛtɹO", "semi": "sˌɛmi", "sub": "sˌʌb",
    "super": "sˌupəɹ", "supra": "sˌupɹə", "tele": "tˌɛlə", "thermo": "θˌɜɹmO", "thrombo": "θɹˌɑmbO", "tracheo": "tɹˌAkiO",
    "trans": "tɹˌænz", "tri": "tɹˌI", "ultra": "ˌʌltɹə", "un": "ˌʌn", "under": "ˌʌndəɹ", "uni": "jˌunə", "vaso": "vˌAzO",
    "ventriculo": "vɛntɹˌɪkjəlO",
}
_LONGEST_PREFIX = max(map(len, _PREFIXES))

_LETTERS = dict(zip(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "ˈA bˈi sˈi dˈi ˈi ˈɛf ʤˈi ˈAʧ ˈI ʤˈA kˈA ˈɛl ˈɛm ˈɛn ˈO pˈi kjˈu ˈɑɹ ˈɛs tˈi jˈu vˈi dˈʌbᵊlju ˈɛks wˈI zˈi".split(),
    strict=True,
))
_PLURAL_INITIALS = re.compile(r"([A-Z]{2,})'?s")
_NAME = re.compile(r"(?:Mc|Mac|De|Di|Du|La|Le|Van|Von|O')[A-Z][a-z]+")
# Short words in capitals are initials, except these. A longer one is a word if the dictionary has it.
_SHOUTED = frozenset(
    "a and any are but by can do for had has her him his how if is its key may new no nor not now of off on one or our out"
    " own see so the too two up use was way why yes you".split()
)


def _initials(token: str) -> bool:
    """ "DKA", "eGFR", "PaCO", "HbA" and "QTc", but not "McArdle"."""
    capitals = sum(letter.isupper() for letter in token)
    if capitals == 1:
        return len(token) == 2 and token[0].islower()              # "pH"
    return capitals > 1 and len(token) - capitals <= capitals and not _NAME.fullmatch(token)


def _spelled(letters: str) -> str:
    """ "DKA" as one phrase: every letter lightly stressed, the last one fully."""
    *before, last = (_LETTERS[letter] for letter in letters.upper())
    return "".join([*(sound.replace("ˈ", "ˌ") for sound in before), last])


# --- words with two readings -----------------------------------------------------------

_BEFORE_VERB = frozenset(
    "to can cannot can't may might will would could should must don't doesn't didn't won't do does did they we you i who"
    " often usually typically commonly frequently rarely classically always never also then patients people children adults"
    " women men infants residents clinicians symptoms let's please which".split()
)
_BEFORE_NOUN = frozenset(
    "a an the this that these those its their our your his her my of in for with without from by on at after before during no any each"
    " every per more less new and or".split()
)
_NOUNS = frozenset("abuse content increases isolates estimates overdose relapse relapses transplant use uses discharge".split())
_VERBS = frozenset("affect affects permits presents progresses suspect suspects tear".split())
_ADJECTIVES = frozenset({"diffuse"})
_IMPERATIVES = frozenset("document estimate isolate present record separate suspect use".split())


def _kind(words: list[str], at: int) -> str:
    """Whether a word such as "present" is a noun or a verb here. A small guess, used only for its stress."""
    word, before = words[at], words[at - 1] if at else ""
    if before == "not" and at > 1:
        before = words[at - 2]
    if before in _BEFORE_VERB:
        return "VERB"
    if word in _ADJECTIVES:
        return "ADJ"
    if word in _VERBS and before not in _BEFORE_NOUN - {"that", "and"}:
        return "VERB"
    if not before and word in _IMPERATIVES:
        return "VERB"
    if word == "use" and before.endswith("s") and not before.endswith(("ss", "us", "is")):
        return "VERB"  # "guidelines use"
    return "NOUN" if word in _NOUNS or before in _BEFORE_NOUN else "DEFAULT"


# --- reading ---------------------------------------------------------------------------

_CLAUSES = re.compile(r"([^.,;:!?…—()]*)([.,;:!?…—()\s]*)")
_TOKEN = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*'?")
_LISTED_WORDS = 4


def _key(text: str) -> str:
    return " ".join(re.sub(r"[-\s]+", " ", plain(text).replace("’", "'")).split()).casefold()


def _mark(marks: str) -> str:
    """One mark where a line has several. A bracket is a comma to a voice."""
    marks = marks.replace("(", ",").replace(")", ",")
    return next((m for m in "?!….—;:," if m in marks), "")


@lru_cache(maxsize=2)
def _dictionary(folder: Path) -> dict[str, str | dict[str, str]]:
    words: dict[str, str | dict[str, str]] = {}
    for name in DICTIONARY:
        words |= json.loads((folder / name).read_text(encoding="utf-8"))
    return words


def installed(folder: Path) -> bool:
    return all((folder / name).is_file() for name in DICTIONARY)


class Reader:
    """Says any line. `program` wins over the dictionary; `script` only fills what is still unknown."""

    def __init__(
        self, folder: Path, espeak: Callable[[str], str], *,
        program: dict[str, str] | None = None, script: dict[str, str] | None = None,
    ) -> None:
        self._espeak = espeak
        self._dictionary = _dictionary(folder)
        self._program = {_key(word): said for word, said in (program or {}).items()}
        self._script = {_key(word): said for word, said in (script or {}).items()}

    def line(self, text: str) -> str:
        """A line from `speakable`, as symbols and simple punctuation."""
        if text.isupper() and len(text.split()) > 3:
            text = text.lower()
        out, starting = [], True
        for clause, marks in _CLAUSES.findall(text.replace("’", "'")):
            tokens = _TOKEN.findall(clause)
            mark = _mark(marks)
            if tokens:
                out.append(" ".join(self._clause(tokens, starting)) + mark)
                starting = mark not in {",", ""}
            elif mark and out and out[-1][-1:] not in "?!….":
                out[-1] = out[-1].rstrip("—;:,") + mark
        return _finish(" ".join(out))

    def _clause(self, tokens: list[str], starting: bool) -> list[str]:
        lower = [token.lower() for token in tokens]
        said: list[str | None] = []
        at = 0
        while at < len(tokens):
            size = next((n for n in range(min(_LISTED_WORDS, len(tokens) - at), 0, -1)
                         if self._listed(tokens[at:at + n], alone=n == 1)), 0)
            if size:
                said.append(self._listed(tokens[at:at + size], alone=size == 1))
            else:
                said.append(self._word(tokens, lower, at, starting))
            at += max(size, 1)
        # "the" and "to" depend on what follows them.
        for n in range(len(said) - 1, -1, -1):
            if said[n] in {"<the>", "<to>"}:
                vowel = n + 1 < len(said) and bool(_STARTS_WITH_VOWEL.match(said[n + 1] or ""))
                last = n + 1 == len(said)
                said[n] = ("ði" if vowel else "ðə") if said[n] == "<the>" else "tu" if last else "tʊ" if vowel else "tə"
        return [sound for sound in said if sound]

    def _listed(self, tokens: list[str], *, alone: bool) -> str | None:
        key = _key(" ".join(tokens))
        found = self._from(self._program, key)
        if found or alone or self._from(self._script, key) is None:
            return found
        # A phrase from the script counts only if some word of it is otherwise unknown.
        if all(self._known(token.lower()) or self._from(self._program, _key(token)) for token in tokens):
            return None
        return self._from(self._script, key)

    def _from(self, entries: dict[str, str], key: str) -> str | None:
        if key in entries:
            return sounds_of(entries[key], self._espeak)
        for ending in ("'s", "es", "s"):
            if key.endswith(ending) and key[:-len(ending)] in entries:
                return _with_s(sounds_of(entries[key[:-len(ending)]], self._espeak))
        return None

    def _word(self, tokens: list[str], lower: list[str], at: int, starting: bool) -> str:
        token, word, last = tokens[at], lower[at], at + 1 == len(tokens)
        if token == "A" and (at or not starting or lower[1:2] in ([], ["fib"], ["flutter"], ["line"], ["delta"])):
            return _LETTERS["A"]
        if word in {"the", "to"} and not (token.isupper() and len(token) > 1 and at and tokens[at - 1].isupper()):
            return f"<{word}>"
        fixed = {"a": "ɐ", "an": "ɐn", "i": "ˌI"}.get(word)
        if fixed and token != "AN":
            return fixed
        many = _PLURAL_INITIALS.fullmatch(token)
        if (many or _initials(token)) and not self._is_shouted(token, word, lower[at - 1] if at else ""):
            whole = self._from(self._script, _key(token))
            return whole or (_with_s(_spelled(many[1])) if many else _spelled(token))
        found = self._known(word, _kind(lower, at), last, token) or self._from(self._script, _key(word))
        return found or from_ipa(self._espeak(word)).replace(" ", "")

    def _is_shouted(self, token: str, word: str, before: str) -> bool:
        if not token.isupper():
            return False
        if word == "or" and before == "the":
            return False  # the operating room
        return word in _SHOUTED or (len(word) > 3 and self._find(word) is not None)

    def _find(self, word: str, kind: str = "DEFAULT", last: bool = False) -> str | None:
        entry = self._dictionary.get(word) or self._dictionary.get(word.capitalize())
        if isinstance(entry, dict):
            entry = (entry.get("None") if last else None) or entry.get(kind) or entry.get("DEFAULT")
        return entry or None

    def _known(self, word: str, kind: str = "DEFAULT", last: bool = False, token: str = "", depth: int = 0) -> str | None:
        """From the dictionary, or built from words that are in it."""
        if len(token) == 1 and token.upper() in _LETTERS:
            return _LETTERS[token.upper()]
        found = self._find(word, kind, last)
        if found or depth > 2:
            return found
        for base, add in _endings(word):
            stem = self._find(base, kind) or self._from(self._program, base) or (
                self._known(base, depth=depth + 1) if len(base) > 5 else None)
            if stem:
                return add(stem)
        for size in range(min(_LONGEST_PREFIX, len(word) - 4), 1, -1):
            if word[:size] in _PREFIXES:
                rest = self._known(word[size:], depth=depth + 1) or self._from(self._program, word[size:])
                if rest:
                    return _PREFIXES[word[:size]] + rest
        for size in range(4, len(word) - 3):
            first, second = self._find(word[:size]), self._find(word[size:])
            if first and second and word[size - 1] == "o":  # "renovascular"
                return first.replace("ˌ", "").replace("ˈ", "ˌ") + second
            if first and second:                            # "breakpoint"
                return first + second.replace("ˌ", "").replace("ˈ", "ˌ")
        return None
