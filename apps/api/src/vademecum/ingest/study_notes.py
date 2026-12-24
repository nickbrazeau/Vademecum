"""Read the specific Markdown format written by storage.page_files.

Never follow a link in a document. Discard legacy figure lines without opening an image.
Keep the paragraph references for directors to review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .collection import Unavailable

FIGURE = re.compile(r"img_[0-9a-f]{32}\.(?:png|jpg)")
_LINK = re.compile(r"!\[.*\]\(\.\./_figures/(" + FIGURE.pattern + r")\)")
_PRIVATE = re.compile(r"(?:\b(?:ency|img|flag|src|seg|learner)_[0-9a-f]{12,}|\.\./|file://|/Users/|/home/|_figures/)")


@dataclass(frozen=True)
class Note:
    title: str
    area: str
    chunks: list[tuple[str, str]]
    credits: list[tuple[int, int, str]]


def parse(raw: bytes, area: str) -> Note:
    if len(raw) > 2_000_000:
        raise Unavailable("too_large")
    try:
        lines = raw.decode("utf-8-sig").splitlines()
    except UnicodeError:
        raise Unavailable("unreadable") from None
    if (len(lines) < 6 or lines[0] != "---" or not re.fullmatch(r"vademecum: ency_[a-f0-9]{32}", lines[1])
            or not lines[2].startswith("topic: ") or lines[3] != "---" or not lines[4].startswith("# ")):
        raise Unavailable("unknown_note_format")
    title = lines[4][2:].strip()
    if not title or not area or len(title) + len(area) > 197 or _PRIVATE.search(title + area):
        raise Unavailable("check_title")
    chunks: list[tuple[str, str]] = []
    credits: list[tuple[int, int, str]] = []
    paragraphs: list[str] = []
    heading = "Overview"

    def finish() -> None:
        if not paragraphs or not heading or len(heading) > 200:
            raise Unavailable("check_section")
        # Keep the legacy text and hashes stable on reimport.
        text = "\n\n".join(paragraphs)
        if not chunks:
            text = title + "\n" + text
        if len(text) > 12_000:
            raise Unavailable("long_section")
        chunks.append((heading, text))
        paragraphs.clear()

    for line in lines[5:]:
        line = line.strip()
        if not line:
            continue
        if line.startswith("!["):
            match = _LINK.fullmatch(line)
            if not match or not paragraphs:
                raise Unavailable("invalid_reference")
            continue
        elif _PRIVATE.search(line) or "\x00" in line:
            raise Unavailable("check_metadata")
        elif line.startswith("## "):
            finish()
            heading = line[3:].strip()
        elif line.startswith("*From "):
            credit = line[6:-1].strip()
            if (not line.endswith("*") or not paragraphs or not credit or len(credit) > 2000
                    or "/" in credit or "\\" in credit
                    or (credits and credits[-1][:2] == (len(chunks), len(paragraphs)))):
                raise Unavailable("check_credit")
            credits.append((len(chunks), len(paragraphs), credit))
        else:
            paragraphs.append(line)
    finish()
    return Note(title, area, chunks, credits)
