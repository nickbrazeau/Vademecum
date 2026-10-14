"""Medical pronunciations for the podcast's Kokoro voices (feedback of 10 October).

Kokoro reads a line through espeak, which guesses at words it does not know: Sjögren
began with the letter S, Chvostek with "C H", syncope lost a syllable, CABG was not
"cabbage". Each entry here gives the word's sounds in the notation espeak itself
produces, and they are spliced into the line before the voice speaks it. Everything
else in the line is left to espeak as before.

The owner adds words of their own in the data folder's ``voices/lexicon.tsv``: one per
line, the word, a tab, then either a sound-alike spelling ("fyoo roh seh mide"), which
espeak turns into sounds, or the sounds themselves between slashes ("/fjʊˈɹoʊsəmaɪd/").
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

FILE = "lexicon.tsv"
# Spellings the podcast's scripts supplied (feedback of 13 October); the owner's and the
# built-in words win over them.
LEARNED_FILE = "lexicon-learned.tsv"
MAX_LEARNED = 3000
_VOWELS = set("aeiouyæɑɐɒɔəɛɜɪʊʌʏøœɚɝɘɵɤɨʉ")
_STRESS = str.maketrans("", "", "ˈˌ")

# Word (any case) -> sounds, in espeak's own symbols with ˈ for the stressed syllable.
BUILT_IN: dict[str, str] = {
    # Eponyms
    "Sjögren": "ʃˈoʊɡɹən",
    "Sjogren": "ʃˈoʊɡɹən",
    "Chvostek": "vˈɑːstɛk",
    "Trousseau": "tɹuːsˈoʊ",
    "Kussmaul": "kˈʊsmaʊl",
    "Virchow": "fˈɪɹkoʊ",
    "Behçet": "bɛtʃˈɛt",
    "Behcet": "bɛtʃˈɛt",
    "Guillain-Barré": "ɡiːjˈæn bɑːɹˈeɪ",
    "Guillain-Barre": "ɡiːjˈæn bɑːɹˈeɪ",
    "Budd-Chiari": "bˈʌd kiˈɑːɹi",
    "Takotsubo": "tˌɑːkoʊtsˈuːboʊ",
    "Wernicke": "vˈɛɹnɪkə",
    "Brugada": "bɹuːɡˈɑːdə",
    "Raynaud": "ɹeɪnˈoʊ",
    "Duchenne": "duːʃˈɛn",
    "Cheyne-Stokes": "tʃˈeɪn stˈoʊks",
    "Mallory-Weiss": "mˈæləɹi vˈaɪs",
    # Organisms
    "Coxsackie": "kɑːksˈɑːki",
    "jirovecii": "jiːɹoʊvˈɛtsiaɪ",
    "Clostridioides": "klɑːstɹˌɪdiˈɔɪdiːz",
    "difficile": "dɪfɪsˈiːl",
    "Strongyloides": "stɹˌɑːndʒəlˈɔɪdiːz",
    "Coccidioides": "kɑːksˌɪdiˈɔɪdiːz",
    "Haemophilus": "hiːmˈɑːfɪləs",
    "Pseudomonas": "suːdˈoʊmənəs",
    "Neisseria": "naɪsˈɪɹiə",
    "Klebsiella": "klɛbziˈɛlə",
    # Drugs
    "furosemide": "fjʊɹˈoʊsəmaɪd",
    "ceftriaxone": "sˌɛftɹaɪˈæksoʊn",
    "fomepizole": "foʊmˈɛpɪzoʊl",
    "baloxavir": "bəlˈɑːksəvɪɹ",
    "praziquantel": "pɹˌæzɪkwˈɑːntɛl",
    "leucovorin": "lˌuːkoʊvˈɔːɹɪn",
    "oseltamivir": "ˌɑːsəltˈæmɪvɪɹ",
    "meropenem": "mˌɛɹoʊpˈɛnəm",
    "sacubitril": "səkjˈuːbɪtɹɪl",
    "empagliflozin": "ˌɛmpəɡlɪflˈoʊzɪn",
    "dapagliflozin": "dˌæpəɡlɪflˈoʊzɪn",
    "apixaban": "əpˈɪksəbæn",
    "rivaroxaban": "ɹˌɪvəɹˈɑːksəbæn",
    "amiodarone": "ˌæmiˈoʊdəɹoʊn",
    # Signs and terms espeak gets wrong
    "syncope": "sˈɪŋkəpi",
    "ascites": "əsˈaɪtiːz",
    "pruritus": "pɹʊɹˈaɪtəs",
    "dyspnea": "dɪspnˈiːə",
    "pheochromocytoma": "fˌiːoʊkɹˌoʊmoʊsaɪtˈoʊmə",
    # Abbreviations said as words on the wards
    "MRSA": "mˈɜːsə",
    "HFrEF": "hˈɛfɹɛf",
    "HFpEF": "hˈɛfpɛf",
    "CABG": "kˈæbɪdʒ",
    "DOAC": "dˈiːoʊk",
}


def _parse_owner(path: Path) -> dict[str, str]:
    """The owner's own words: tab-separated, a spelling or /sounds/ after the word."""
    found: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        if "\t" not in line or line.lstrip().startswith("#"):
            continue
        word, said = (part.strip() for part in line.split("\t", 1))
        if word and said:
            found[word] = said
    return found


def owner_entries(voices_dir: Path | None) -> dict[str, str]:
    return {} if voices_dir is None else _parse_owner(voices_dir / FILE)


def save_owner_entries(voices_dir: Path, entries: dict[str, str]) -> None:
    voices_dir.mkdir(parents=True, exist_ok=True)
    lines = ["# Your own pronunciations: the word, a tab, then a spelling or /sounds/."]
    lines += [f"{word}\t{said}" for word, said in sorted(entries.items(), key=lambda item: item[0].casefold())]
    (voices_dir / FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


def learned_entries(voices_dir: Path | None) -> dict[str, str]:
    return {} if voices_dir is None else _parse_owner(voices_dir / LEARNED_FILE)


def learn(voices_dir: Path, supplied: list[dict[str, str]]) -> int:
    """Keep a script's sound-alike spellings for every later episode. A word the owner or the
    built-in list already says is left alone. Returns how many were new."""
    known = {word.casefold() for word in (*BUILT_IN, *owner_entries(voices_dir))}
    learned = learned_entries(voices_dir)
    added = 0
    for item in supplied:
        word = " ".join(str(item.get("word") or "").split())[:60]
        said = " ".join(str(item.get("sounds_like") or "").replace("-", " ").split())[:120]
        if not word or not said or "\t" in word or word.casefold() in known or not re.search(r"[A-Za-z]", said):
            continue
        if word not in learned:
            added += 1
        learned[word] = said
    if added or supplied:
        kept = dict(list(learned.items())[-MAX_LEARNED:])
        voices_dir.mkdir(parents=True, exist_ok=True)
        lines = ["# Spellings the podcast's scripts supplied. Your own list wins over these."]
        lines += [f"{word}\t{said}" for word, said in sorted(kept.items(), key=lambda item: item[0].casefold())]
        (voices_dir / LEARNED_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return added


def respelled(tokenizer: Any, said: str, lang: str) -> str:
    """A sound-alike spelling as sounds. Each syllable is said on its own, lowercased so
    espeak does not read capitals as letters, and run together; the syllable in capitals
    carries the one stress ("dap uh glih FLOH zin"). Without capitals, espeak's own stress
    for the run-together spelling stands."""
    syllables = said.replace("-", " ").split()
    stressed = [syllable for syllable in syllables if len(syllable) > 1 and syllable.isupper()]
    if not stressed:
        return tokenizer.phonemize(said.lower(), lang).replace(" ", "")
    pieces = []
    for syllable in syllables:
        sounds = tokenizer.phonemize(syllable.lower(), lang).replace(" ", "").translate(_STRESS)
        if syllable in stressed:
            at = next((index for index, char in enumerate(sounds) if char in _VOWELS), 0)
            sounds = sounds[:at] + "ˈ" + sounds[at:]
        pieces.append(sounds)
    return "".join(pieces)


def _pattern(words: list[str]) -> re.Pattern[str] | None:
    if not words:
        return None
    ordered = sorted(words, key=len, reverse=True)
    return re.compile(r"(?<![\w-])(" + "|".join(re.escape(word) for word in ordered) + r")(?![\w-])", re.IGNORECASE)


def spliced(
    tokenizer: Any, text: str, lang: str, owner: dict[str, str] | None = None, learned: dict[str, str] | None = None
) -> str | None:
    """The line as sounds, with every lexicon word's own sounds in place; None when the
    line holds no lexicon word, so it is spoken exactly as before. The owner's words win,
    then the built-in ones, then those learned from scripts."""
    entries = {key.casefold(): value for key, value in (learned or {}).items()}
    entries.update({key.casefold(): value for key, value in BUILT_IN.items()})
    owned = {key.casefold(): value for key, value in (owner or {}).items()}
    entries.update(owned)
    spelled = {key.casefold() for key in (learned or {})} - {key.casefold() for key in BUILT_IN}
    spelled |= set(owned)
    pattern = _pattern(list(BUILT_IN) + list(owner or {}) + list(learned or {}))
    if pattern is None or not pattern.search(text):
        return None
    pieces: list[str] = []
    last = 0
    for match in pattern.finditer(text):
        before = text[last:match.start()]
        if before.strip():
            pieces.append(tokenizer.phonemize(before, lang))
        said = entries.get(match.group(1).casefold(), "")
        if said.startswith("/") and said.endswith("/") and len(said) > 2:
            sounds = said[1:-1]
        elif match.group(1).casefold() in spelled:
            # A sound-alike spelling: espeak reads it, syllable by syllable.
            sounds = respelled(tokenizer, said, lang)
        else:
            sounds = said
        pieces.append(tokenizer.known(sounds) if hasattr(tokenizer, "known") else sounds)
        last = match.end()
    after = text[last:]
    if after.strip():
        pieces.append(tokenizer.phonemize(after, lang))
    return re.sub(r"\s+([,.;:!?])", r"\1", " ".join(piece for piece in pieces if piece))


def _hear_in_process(voices_dir: str, text: str, voice: str, target: str) -> None:
    from . import kokoro

    kokoro.synth(Path(voices_dir), text, voice, Path(target))


async def hear(voices_dir: Path, word: str, voice: str, target: Path) -> None:
    """A short sample of a word as the podcast will say it, made in a process of its own
    so the model's weight never sits in the server."""
    import asyncio
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    loop = asyncio.get_running_loop()
    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        await loop.run_in_executor(pool, _hear_in_process, str(voices_dir), f"{word}. {word}.", voice, str(target))
