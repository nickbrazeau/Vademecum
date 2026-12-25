"""Reads one bundle's podcast aloud into an MP3 (ADR 0046).

Two hosts, one voice each. Nothing is sent anywhere and nothing is learned: a
spelling that came with one resident's script is used for that script only.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from . import kokoro, sounds
from .speakable import speakable

KILOBITS = 64
LEAD_IN, BETWEEN_LINES = 0.3, 0.4


def ready(voices: Path) -> bool:
    return kokoro.ready(voices) and sounds.installed(voices) and importlib.util.find_spec("lameenc") is not None


def read_aloud(voices: Path, episode: dict[str, Any], target: Path) -> None:
    import lameenc

    # The lines are put in plain words first, so the words are too: "TMP/SMX", "5-fluorouracil".
    script = {speakable(item["word"]): item["sounds_like"] for item in episode["pronunciations"]}
    reader = kokoro.reader(voices, script=script)
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(KILOBITS)
    encoder.set_in_sample_rate(kokoro.RATE)
    encoder.set_channels(1)
    encoder.set_quality(2)
    encoder.silence()

    def quiet(seconds: float) -> bytes:
        return encoder.encode(b"\0\0" * int(kokoro.RATE * seconds))

    spoken = 0
    with target.open("wb") as out:
        out.write(quiet(LEAD_IN))
        for line in episode["lines"]:
            audio = kokoro.voiced(voices, reader.line(speakable(line["text"])), kokoro.DEFAULTS[line["speaker"]])
            if audio.size:
                out.write(encoder.encode(kokoro.pcm(audio)))
                out.write(quiet(BETWEEN_LINES))
                spoken += 1
        out.write(encoder.flush())
    if not spoken:
        raise ValueError("nothing to say")
