"""One episode, read aloud: ``python -m vademecum.model.narrate VOICES TARGET < episode.json``.

Started by the narrator, one at a time. It prints nothing about the script. On
a failure it prints the kind of error only.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main(arguments: list[str]) -> int:
    voices, target = (Path(value) for value in arguments)
    # Speech can wait. A resident's request cannot.
    os.nice(10)
    try:
        from . import speech

        speech.read_aloud(voices, json.load(sys.stdin), target)
    except Exception as exc:  # noqa: BLE001 - a traceback could quote the script
        print(type(exc).__name__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
