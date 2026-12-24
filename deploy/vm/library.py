"""Replace the common library before enrollment (ADR 0047).

The Mac uploads a candidate first. A single transient service in the VM owns
stop, recheck, swap, health check and rollback, even if the Mac disconnects.
Only service control needs root. All file work runs as the application user.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

LIBRARY = Path("/var/lib/vademecum/vademecum-common.sqlite3")
BEFORE = Path(f"{LIBRARY}.before")
UNITS = ("vademecum-api", "vademecum-gateway")
INCOMPLETE, OCCUPIED, ENROLLED, PENDING, REVERTED, UNHEALTHY, BUSY = range(40, 47)


def receive(candidate: Path, expected: str) -> int:
    """An interrupted upload must never truncate a library or another upload."""
    fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    complete = False
    try:
        with os.fdopen(fd, "wb") as out:
            while part := sys.stdin.buffer.read(1024 * 1024):
                out.write(part)
            out.flush()
            os.fsync(out.fileno())
        complete = intact(candidate, expected)
        return 0 if complete else INCOMPLETE
    finally:
        if not complete:
            candidate.unlink(missing_ok=True)


def intact(candidate: Path, expected: str) -> bool:
    if candidate.is_symlink() or not candidate.is_file():
        return False
    with candidate.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def swap(candidate: Path, expected: str, replace: bool) -> int:
    """Called with the services down and the operator lock held. No stale WAL may cross the rename."""
    if BEFORE.exists() or BEFORE.is_symlink():
        return PENDING
    if not intact(candidate, expected):
        return INCOMPLETE
    with closing(sqlite3.connect(f"{LIBRARY.as_uri()}?mode=rw", uri=True)) as db:
        if db.execute("SELECT 1 FROM site_residents LIMIT 1").fetchone():
            return ENROLLED
        if not replace and db.execute("SELECT 1 FROM sites LIMIT 1").fetchone():
            return OCCUPIED
        # SQLite incorporates committed sidecar pages or refuses if a reader still holds them.
        if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
            return BUSY
    if any(Path(f"{LIBRARY}{suffix}").exists() for suffix in ("-wal", "-shm", "-journal")):
        return BUSY
    BEFORE.hardlink_to(LIBRARY)  # Never overwrite a recovery copy.
    candidate.replace(LIBRARY)
    return 0


def put_back() -> None:
    if BEFORE.samefile(LIBRARY):
        # Failed between making the link and renaming the candidate.
        return
    for suffix in ("-wal", "-shm", "-journal"):
        Path(f"{LIBRARY}{suffix}").unlink(missing_ok=True)
    BEFORE.replace(LIBRARY)


def file_step(action: str, *args: str) -> int:
    return subprocess.run(
        [sys.executable, "-I", __file__, action, *args], user="vademecum", group="vademecum", extra_groups=[], check=False,
    ).returncode


def services(action: str) -> bool:
    units = UNITS if action == "start" else reversed(UNITS)
    if subprocess.run(["systemctl", action, *units], check=False).returncode:
        return False
    if action == "stop":
        return True
    return subprocess.run([
        "curl", "-fsS", "--retry", "60", "--retry-delay", "1", "--retry-connrefused", "--max-time", "5",
        "--retry-max-time", "65", "-o", "/dev/null", "http://127.0.0.1:8766/health",
    ], check=False).returncode == 0


def install(token: str, expected: str, mode: str) -> int:
    if BEFORE.exists() or BEFORE.is_symlink():
        return PENDING
    result = BUSY
    try:
        if services("stop"):
            result = file_step("swap", token, expected, mode)
    finally:
        # Even a failed stop can have stopped one of the two services.
        healthy = services("start")
    if not healthy:
        if not BEFORE.exists() or not services("stop") or file_step("put-back") or not services("start"):
            return UNHEALTHY
        result = REVERTED
    if BEFORE.exists() and file_step("finish"):
        return PENDING
    return result


def main(args: list[str]) -> int:
    if args == ["put-back"]:
        put_back()
        return 0
    if args == ["finish"]:
        BEFORE.unlink()
        return 0
    action, token, expected, mode = args
    if not re.fullmatch("[0-9a-f]{32}", token) or not re.fullmatch("[0-9a-f]{64}", expected) or mode not in {"once", "replace"}:
        return INCOMPLETE
    candidate = Path(f"{LIBRARY}.{token}.arriving")
    if action == "receive":
        return receive(candidate, expected)
    if action == "install":
        try:
            # Enrollment and backup take a shared lock on this directory.
            # Release the candidate even if another worker already has the lock.
            fd = os.open(LIBRARY.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return BUSY
                return install(token, expected, mode)
            finally:
                os.close(fd)
        finally:
            file_step("discard", token, expected, mode)
    if action == "discard":
        candidate.unlink(missing_ok=True)
        return 0
    if action == "swap":
        return swap(candidate, expected, mode == "replace")
    return INCOMPLETE


if __name__ == "__main__":
    os.umask(0o077)
    raise SystemExit(main(sys.argv[1:]))
