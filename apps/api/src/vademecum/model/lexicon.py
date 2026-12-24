"""The podcast voices' own words: the built-in medical list and the owner's (ADR 0046).

``medical_words.tsv`` beside this file is the built-in list: one word per line, a tab,
then a sound-alike spelling ("mehr oh PEN em") or phonetic letters between slashes. The
owner adds words of their own in the voices folder's ``lexicon.tsv``, in the same form,
and theirs win. ``sounds.py`` turns either form into what the voices say.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .sounds import plain, sounds_of

FILE = "lexicon.tsv"
# Spellings the podcast's scripts supplied (feedback of 13 October); the owner's and the
# built-in words win over them.
LEARNED_FILE = "lexicon-learned.tsv"
MAX_LEARNED = 3000


def _entries(path: Path) -> dict[str, str]:
    """Tab-separated: the word, then a spelling or /sounds/."""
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


# Word (any case) -> how it is said.
BUILT_IN: dict[str, str] = _entries(Path(__file__).with_name("medical_words.tsv"))


def owner_entries(voices_dir: Path | None) -> dict[str, str]:
    return {} if voices_dir is None else _entries(voices_dir / FILE)


def save_owner_entries(voices_dir: Path, entries: dict[str, str]) -> None:
    voices_dir.mkdir(parents=True, exist_ok=True)
    lines = ["# Your own pronunciations: the word, a tab, then a spelling or /sounds/."]
    lines += [f"{word}\t{said}" for word, said in sorted(entries.items(), key=lambda item: item[0].casefold())]
    (voices_dir / FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


def learned_entries(voices_dir: Path | None) -> dict[str, str]:
    return {} if voices_dir is None else _entries(voices_dir / LEARNED_FILE)


def learn(voices_dir: Path, supplied: list[dict[str, str]]) -> int:
    """Keep a script's sound-alike spellings for every later episode. A word the owner or the
    built-in list already says is left alone. Returns how many were new."""
    known = {plain(word).casefold() for word in (*BUILT_IN, *owner_entries(voices_dir))}
    learned = learned_entries(voices_dir)
    added = 0
    for item in supplied:
        word = " ".join(str(item.get("word") or "").split())[:60]
        said = " ".join(str(item.get("sounds_like") or "").replace("-", " ").split())[:120]
        if not word or not said or plain(word).casefold() in known or not re.search(r"[A-Za-z]", said):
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


def spliced(
    tokenizer: Any, text: str, lang: str, owner: dict[str, str] | None = None, learned: dict[str, str] | None = None
) -> str:
    """The line as espeak reads it, with every listed word's own sounds in place. For British
    voices, and for a voices folder without the dictionary. The owner's words win, then the
    built-in ones, then those learned from scripts."""
    entries: dict[str, str] = {}
    for group in (learned, BUILT_IN, owner):
        entries.update({plain(word).casefold(): said for word, said in (group or {}).items()})
    text = plain(text)
    ordered = sorted(entries, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w-])(" + "|".join(re.escape(word) for word in ordered) + r")(?![\w-])", re.IGNORECASE)
    pieces: list[str] = []
    last = 0
    for match in pattern.finditer(text):
        if text[last:match.start()].strip():
            pieces.append(tokenizer.phonemize(text[last:match.start()], lang))
        pieces.append(sounds_of(entries[match[1].casefold()], lambda said: tokenizer.phonemize(said, lang)))
        last = match.end()
    if text[last:].strip():
        pieces.append(tokenizer.phonemize(text[last:], lang))
    return re.sub(r"\s+([,.;:!?])", r"\1", " ".join(pieces))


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
