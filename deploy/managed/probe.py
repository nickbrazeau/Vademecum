"""Exercise the staged Linux release as the service account, in its own network and temporary directory."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def check() -> None:
    from vademecum.model import speech

    sys.path.insert(0, str(ROOT))
    from deploy.vm import backup

    with tempfile.TemporaryDirectory() as temporary:
        scratch = Path(temporary)
        settings = {
            "VADEMECUM_DATA_DIR": str(scratch), "VADEMECUM_MODEL_PROVIDER": "host", "VADEMECUM_TENANCY": "multi",
            "VADEMECUM_PILOT_ENABLED": "true", "VADEMECUM_MCP_DESK_DIST": str(ROOT / "desk"),
            "VADEMECUM_MCP_PUBLIC_URL": "http://127.0.0.1:18766", "VADEMECUM_VOICES_DIR": str(ROOT / "voices"),
            "VADEMECUM_SOURCES_FOLDER_ENABLED": "false", "VADEMECUM_LITERATURE_ENABLED": "false", "VADEMECUM_CASES_ENABLED": "false",
        }
        os.environ.update(settings)
        if not (ROOT / "desk/index.html").is_file():
            raise RuntimeError("The desk is missing.")
        backup.serves(scratch, sys.executable)
        if not (scratch / ".hosted-pilot").is_file():
            raise RuntimeError("The hosted profile did not initialize.")
        print("Both services answered on disposable storage.", flush=True)
        voices = ROOT / "voices"
        if not speech.ready(voices):
            raise RuntimeError("Speech files are missing.")
        episode = {"lines": [{"speaker": "A", "text": "First voice."}, {"speaker": "B", "text": "Second voice."}],
                   "pronunciations": []}
        speech.read_aloud(voices, episode, scratch / "voices.mp3")
        if (scratch / "voices.mp3").stat().st_size < 1000:
            raise RuntimeError("Speech output is incomplete.")
        print("Both voices produced audio offline.", flush=True)


if __name__ == "__main__":
    if os.getuid() == 0 or [line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines() if ":" in line] != ["lo"]:
        raise SystemExit("The rehearsal needs the unprivileged service account and a private loopback network.")
    if sys.argv[1:] == ["--rehearse"]:
        sys.path.insert(0, str(ROOT))
        from scripts.pilot_rehearsal import rehearse

        rehearse()
    else:
        check()
