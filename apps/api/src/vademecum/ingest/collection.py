"""Walk a director-selected folder in place. No database, logging or network."""

from __future__ import annotations

import hashlib
import io
import os
import re
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from . import UnsupportedUpload, detect, extract, safe_display_name
from .detect import EXTENSIONS, KIND_IMAGE, KIND_PDF, KIND_PPTX
from .limits import MAX_DOCUMENT_CHARS, MAX_UPLOAD_BYTES

SUPPORTED = frozenset(ext for ext, kind in EXTENSIONS.items() if kind not in {KIND_IMAGE, KIND_PPTX})


class Unavailable(Exception):
    """A fixed reason code, and with "excluded_media" the page or section. Never the name of the file."""


@dataclass(frozen=True)
class Entry:
    # The directory descriptor belongs to fwalk. Consume the entry before
    # advancing to the next directory. The input name never becomes an output path.
    directory: int
    name: str
    metadata: os.stat_result
    path: Path  # Only for the director's private list of skipped files.

    @property
    def extension(self) -> str:
        return Path(self.name).suffix.lower()

    @property
    def title(self) -> str:
        return safe_display_name(Path(self.name).stem)

    @property
    def reason(self) -> str | None:
        if not stat.S_ISREG(self.metadata.st_mode):
            return "not_regular"
        if self.extension not in SUPPORTED:
            return "unsupported"
        if not self.metadata.st_size:
            return "empty"
        if self.metadata.st_size > MAX_UPLOAD_BYTES:
            return "too_large"
        # Bound decoded plain text before the extractor allocates paragraphs.
        if EXTENSIONS[self.extension] in {"text", "markdown"} and self.metadata.st_size > 4 * MAX_DOCUMENT_CHARS:
            return "too_large"
        if getattr(self.metadata, "st_flags", 0) & getattr(stat, "SF_DATALESS", 0x40000000):
            return "not_downloaded"
        return None

    def read(self) -> tuple[str, bytes]:
        if self.reason:
            raise Unavailable(self.reason)
        fd = os.open(self.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.directory)
        with os.fdopen(fd, "rb") as stream:
            def stable() -> bool:
                now = os.fstat(stream.fileno())
                return (
                    stat.S_ISREG(now.st_mode) and os.path.samestat(now, self.metadata)
                    and now.st_size == self.metadata.st_size and now.st_mtime_ns == self.metadata.st_mtime_ns
                    and now.st_ctime_ns == self.metadata.st_ctime_ns
                )
            if not stable():
                raise Unavailable("changed")
            raw = stream.read(self.metadata.st_size + 1)
            if not stable() or len(raw) != self.metadata.st_size:
                raise Unavailable("changed")
        return hashlib.sha256(raw).hexdigest(), raw

    def passages(self, payload: bytes) -> list[tuple[str, str]]:
        return extract_text(self.name, payload)


def extract_text(name: str, payload: bytes) -> list[tuple[str, str]]:
    """One text-only policy for the director upload and folder import."""
    if Path(name).suffix.lower() not in SUPPORTED:
        raise Unavailable("unsupported")
    if b"vademecum: ency_" in payload[:512]:
        raise Unavailable("use_study_notes_import")
    try:
        kind = detect(name, payload).kind
    except UnsupportedUpload:
        raise Unavailable("format_mismatch") from None
    if kind in {KIND_IMAGE, KIND_PPTX}:
        raise Unavailable("unsupported")
    if kind == KIND_PDF:
        _check_pdf(payload)
    result = extract(kind, payload)
    if not result.readable or not result.segments:
        raise Unavailable("unreadable")
    if not result.coverage.complete:
        raise Unavailable("incomplete")
    passages = [(p.locator, p.text) for p in result.segments]
    if excluded := next((location for location, body in passages if not text_only(location, body)), None):
        raise Unavailable("excluded_media", excluded)
    return passages


_MEDIA = re.compile(
    r"!\[|<(?:img|picture|svg|iframe|object|embed)\b|data:image/|\b(?:power\s?point|google slides)\b"
    r"|\.(?:ppt[xm]?|pps[xm]|pot[xm]|odp|png|jpe?g|webp|heic|tiff?)\b"
    # Without the space after a period these can be words, as in "therapy.Key points" or "labs.BMP daily".
    r"|(?-i:\.(?:key|pps|pot|svg|gif|bmp)\b|[A-Z0-9_]\.(?:KEY|PPS|POT|SVG|GIF|BMP)\b)"
    r"|docs\.google\.com/presentation|(?:^|\s)_figures/",
    re.IGNORECASE,
)
_SLIDE = re.compile(r"^\s*(?:#{1,6}\s*)?(?:slides?\s*(?:#?\s*\d+|deck)|speaker notes\b|image\s*\(OCR\))", re.IGNORECASE | re.MULTILINE)
_DECK = re.compile(r"\bslide deck\b", re.IGNORECASE)


def text_only(label: str, body: str = "") -> bool:
    """A title, credit or location that says "slide deck" tells what the text was made from. A passage may speak of one."""
    return not (_DECK.search(label) or any(rule.search(text) for rule in (_SLIDE, _MEDIA) for text in (label, body)))


def resident_text(*fields: str) -> bool:
    """Program objectives and explanations must stand on their own."""
    return all(
        text_only(text)
        and not re.search(r"https?://|file://|/api/|/Users/|\b(?:doc|chn|src)_[0-9a-f]+", text, re.IGNORECASE)
        for text in fields
    )


def _check_pdf(payload: bytes) -> None:
    """Catch common PDF exports of presentations before text extraction."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(payload))
        metadata = reader.metadata or {}
        producer = " ".join(str(metadata.get(k, "")) for k in ("/Producer", "/Creator"))
        if (not text_only(str(metadata.get("/Title", ""))) or
                re.search(r"powerpoint|keynote|presentation|google slides|impress\b|\.pptx?\b", producer, re.IGNORECASE)):
            raise Unavailable("presentation_pdf")
        # All-landscape, slide-proportioned PDFs need a separate text source.
        def slide(page) -> bool:
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            if page.rotation % 180:
                width, height = height, width
            return height > 0 and 1.30 <= width / height <= 1.85

        if len(reader.pages) and all(slide(page) for page in reader.pages):
            raise Unavailable("presentation_pdf")
    except Unavailable:
        raise
    except Exception:  # noqa: BLE001 - malformed PDFs can raise arbitrary parser errors.
        raise Unavailable("unreadable") from None


def entries(folder: Path) -> Iterator[Entry]:
    """Stable order and no symlink traversal. Unreadable folders fail visibly."""
    def fail(error: OSError) -> None:
        raise error

    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Choose an existing folder, not a shortcut.")
    for place, dirs, files, directory in os.fwalk(folder, onerror=fail, follow_symlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__MACOSX")
        for name in sorted(files):
            if name.startswith((".", "~$")):
                continue
            yield Entry(directory, name, os.stat(name, dir_fd=directory, follow_symlinks=False), Path(place, name))
