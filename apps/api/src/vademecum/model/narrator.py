"""Reads a gap bundle's podcast aloud on this server (ADR 0046).

One episode at a time for the whole server. Each is made by a process of its
own, so speech never holds up a request and the voice model leaves memory when
the episode is done. The script reaches that process on its standard input.
Nothing of it is logged, and nothing is sent anywhere.

The recording sits in the resident's own folder. It can always be made again
from the script, so no record of it is kept: the file is there, being made, or
not available. After a failure it is tried again, ten minutes later at the
earliest. It goes when the gap is cleared, reworded or deleted, and when a newer
bundle has passed its second check.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Literal

from ..config import DATABASE_FILENAME
from ..db import connect_reader
from ..storage import bundles
from . import speech

logger = logging.getLogger("vademecum.narrator")

FOLDER = "podcasts"
TIMEOUT_SECONDS = 3600
TRY_AGAIN_SECONDS = 600
State = Literal["ready", "preparing", "unavailable"]


def recording(workspace: Path, bundle: str) -> Path:
    return workspace / FOLDER / f"{bundle}.mp3"


class Narrator:
    def __init__(self, voices: Path, *, command: list[str] | None = None) -> None:
        self._voices = voices
        self._command = command or [sys.executable, "-m", "vademecum.model.narrate", str(voices)]
        self._ready = command is not None
        self._waiting: dict[str, Path] = {}  # bundle -> workspace, oldest first
        self._failed: dict[str, float] = {}  # bundle -> when it may be tried again
        self._changed = threading.Condition()
        self._thread: threading.Thread | None = None
        self._child: subprocess.Popen[bytes] | None = None
        self._making = ""
        self._closed = False

    def state(self, workspace: Path, bundle: str) -> State:
        """Where one recording stands. Asking for one that is missing puts it in the queue."""
        if recording(workspace, bundle).is_file():
            return "ready"
        if not (self._ready or speech.ready(self._voices)):
            return "unavailable"
        with self._changed:
            if recording(workspace, bundle).is_file():
                return "ready"  # Finished since the look above. It must not be read a second time.
            if self._closed or time.monotonic() < self._failed.get(bundle, 0):
                return "unavailable"
            self._waiting.setdefault(bundle, workspace)
            if self._thread is None:
                self._thread = threading.Thread(target=self._work, name="narrator", daemon=True)
                self._thread.start()
            self._changed.notify_all()
        return "preparing"

    def tidy(self, workspace: Path) -> None:
        """Remove every recording that no longer belongs to a ready bundle of an open gap."""
        with closing(connect_reader(workspace / DATABASE_FILENAME, existing=True)) as db:
            keep = bundles.spoken(db)
        with self._changed:
            for bundle in [b for b, place in self._waiting.items() if place == workspace and b not in keep]:
                self._drop(bundle)
            for file in (workspace / FOLDER).glob("*"):
                if file.stem not in keep:
                    file.unlink(missing_ok=True)

    def forget(self, workspace: Path) -> None:
        """The workspace is about to be deleted: stop reading anything of it."""
        with self._changed:
            for bundle in [b for b, place in self._waiting.items() if place == workspace]:
                self._drop(bundle)

    def close(self) -> None:
        with self._changed:
            self._closed = True
            for bundle in list(self._waiting):
                self._drop(bundle)
            self._changed.notify_all()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _drop(self, bundle: str) -> None:
        del self._waiting[bundle]
        if bundle == self._making and self._child is not None:
            self._child.kill()

    def _work(self) -> None:
        while True:
            with self._changed:
                self._changed.wait_for(lambda: self._waiting or self._closed)
                if self._closed:
                    return
                bundle, workspace = next(iter(self._waiting.items()))
                self._making = bundle
            outcome = "failed"
            try:
                outcome = self._make(workspace, bundle)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                outcome = type(exc).__name__
            except Exception as exc:  # noqa: BLE001 - one bad episode must not end the queue
                outcome = type(exc).__name__
            with self._changed:
                self._child, self._making = None, ""
                if self._waiting.pop(bundle, None) and outcome != "made":
                    self._failed[bundle] = time.monotonic() + TRY_AGAIN_SECONDS
            logger.info("podcast_read outcome=%s", outcome)

    def _make(self, workspace: Path, bundle: str) -> str:
        with closing(connect_reader(workspace / DATABASE_FILENAME, existing=True)) as db:
            episode = bundles.episode(db, bundle)
        if episode is None:
            return "gone"
        final = recording(workspace, bundle)
        # Never `parents=True`: a deleted workspace must stay deleted.
        final.parent.mkdir(mode=0o700, exist_ok=True)
        part = final.with_suffix(".part")
        with self._changed:
            if bundle not in self._waiting:
                return "gone"
            self._child = subprocess.Popen(
                [*self._command, str(part)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )
        try:
            said, _ = self._child.communicate(json.dumps(episode).encode(), timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            self._child.kill()
            self._child.communicate()
            said = b"Timeout"
        with self._changed:
            if self._child.returncode != 0 or bundle not in self._waiting:
                part.unlink(missing_ok=True)
                # The reader names only the kind of error, never the script.
                return said.decode("ascii", "replace").strip()[:60] or "stopped"
            os.replace(part, final)
        return "made"
