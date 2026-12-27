"""Copies of the hosted records (ADR 0047). Runs inside the virtual machine, as Vademecum's own account.

    backup.py make           copy every database while the desk stays open, check each copy, pack them
    backup.py test [FILE]    unpack the newest copy somewhere else, check it, and start the API on it
    backup.py restore FILE   put a copy in place of the records and end every session (services stopped)
    backup.py finish         complete a restore that was cut off, and say what it did
    backup.py settled        the operator has seen to what a restore could not know, so the desk may start

Podcast recordings are left out. They are read again from their scripts.

A restore moves the records aside and the copy in, item by item. The folder itself has to stay:
what hides it from the tunnel hangs on it. While that goes on, .restoring lies in the folder.
Then .restored does, until nothing is left that only the operator can know. The desk does not
start while either is there.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
import urllib.request
import zlib
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

DATA = Path(os.environ.get("VADEMECUM_DATA_DIR", "/var/lib/vademecum"))
COPIES = Path(os.environ.get("VADEMECUM_BACKUP_DIR", "/var/backups/vademecum"))
PYTHON = "/opt/vademecum/current/venv/bin/python"
MARKER = ".hosted-pilot"
DELETED = "deleted"                              # A mark for every deletion. Never in a copy, carried over by a restore.
RESTORING, RESTORED = ".restoring", ".restored"
SWAP = ".swap"                                   # Beside the copies: the records on their way in, and out.
KEEP_DAYS, KEEP_AT_LEAST = 14, 3
TEST_PORT = "18765"


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def sound(path: Path) -> bool:
    with closing(sqlite3.connect(path)) as db:
        return (db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                and not db.execute("PRAGMA foreign_key_check").fetchall())


def now() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def make() -> Path:
    if (DATA / RESTORING).exists():
        raise SystemExit("A restore was cut off, so the records are not whole. Nothing was copied.")
    stamp = now()
    with TemporaryDirectory(dir=COPIES, prefix=".making-") as temporary:
        work = Path(temporary) / "records"
        files = {}
        for source in sorted(DATA.rglob("*.sqlite3")):
            name = source.relative_to(DATA)
            if name.parts[0] == DELETED:
                continue                        # A workspace on its way out.
            target = work / name
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with closing(sqlite3.connect(f"{source.as_uri()}?mode=rw", uri=True)) as live, closing(sqlite3.connect(target)) as copy:
                    live.backup(copy)
                    copy.execute("PRAGMA journal_mode=DELETE")
            except sqlite3.OperationalError:
                if source.exists():
                    raise
                target.unlink(missing_ok=True)  # A resident deleted their workspace a moment ago.
                continue
            if not sound(target):
                raise SystemExit(f"A copy did not pass its check: {name.name}")
            files[str(name)] = digest(target)
        (work / MARKER).touch()
        (work / "manifest.json").write_text(json.dumps({"made": stamp, "files": files}))
        part = Path(temporary) / "packed"
        with tarfile.open(part, "w:gz", compresslevel=6) as pack:
            pack.add(work, arcname=".")
        final = COPIES / f"vademecum-{stamp}.tar.gz"
        os.replace(part, final)
    prune()
    return final


def copies() -> list[Path]:
    return sorted(COPIES.glob("vademecum-*.tar.gz"))


def prune() -> None:
    limit = time.time() - KEEP_DAYS * 86400
    for old in copies()[:-KEEP_AT_LEAST]:
        if old.stat().st_mtime < limit:
            old.unlink()
    for old in (*COPIES.glob("replaced-*"), *COPIES.glob(".*-*"), *COPIES.glob(SWAP)):  # The last two after a power cut.
        if old.stat().st_mtime < limit:
            shutil.rmtree(old)


def unpack(copy: Path, place: Path) -> dict:
    """Unpack and compare every file with the list made at the time, which is returned."""
    if not copy.is_file():
        raise SystemExit("There is no copy with that name.")
    try:
        with tarfile.open(copy) as pack:
            pack.extractall(place, filter="data")
        manifest = json.loads((place / "manifest.json").read_text())
    except (OSError, EOFError, ValueError, tarfile.TarError, zlib.error):
        raise SystemExit("This copy is incomplete or changed.") from None
    (place / "manifest.json").unlink()
    found = {str(path.relative_to(place)) for path in place.rglob("*.sqlite3")}
    if found != set(manifest["files"]) or any(digest(place / name) != known for name, known in manifest["files"].items()):
        raise SystemExit("This copy is incomplete or changed.")
    if not all(sound(place / name) for name in found):
        raise SystemExit("A database in this copy is damaged.")
    return manifest


def end_sessions(place: Path) -> None:
    if (place / "mcp/access.sqlite3").exists():
        subprocess.run([PYTHON, "-m", "vademecum_mcp", "revoke-all"], check=True, stdout=subprocess.DEVNULL,
                       env={**os.environ, "VADEMECUM_DATA_DIR": str(place)})


def test(copy: Path) -> None:
    began = time.monotonic()
    with TemporaryDirectory(dir=COPIES, prefix=".testing-") as temporary:
        place = Path(temporary)
        files = unpack(copy, place)["files"]
        end_sessions(place)
        server = subprocess.Popen(
            [PYTHON, "-m", "vademecum"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={**os.environ, "VADEMECUM_DATA_DIR": str(place), "VADEMECUM_PORT": TEST_PORT},
        )
        try:
            healthy = answers(f"http://127.0.0.1:{TEST_PORT}/api/health", server)
        finally:
            server.terminate()
            server.wait(20)
    if not healthy:
        raise SystemExit("The records unpacked, but the API did not start on them.")
    people = sum(name.startswith("learners/") for name in files)
    print(f"{copy.name}: {len(files)} databases, {people} of them residents' own. All unpacked, passed their "
          f"checks and opened in {time.monotonic() - began:.0f} seconds. The live records were not touched.")


def answers(address: str, server: subprocess.Popen) -> bool:
    for _ in range(60):
        time.sleep(0.5)
        if server.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(address, timeout=5) as reply:  # noqa: S310 - this machine only
                return json.load(reply)["pilot_enabled"] is True
        except OSError:
            continue
    return False


def ended_since(place: Path, made: str) -> dict:
    """Repeat in an unpacked copy what ended after it was made. A release that cannot do it leaves it to the operator."""
    done = subprocess.run([PYTHON, "-m", "vademecum.recovery", str(DATA), made], check=False, capture_output=True,
                          env={**os.environ, "VADEMECUM_DATA_DIR": str(place)})
    return json.loads(done.stdout) if done.returncode == 0 else {"deletions": 0, "endings": 0, "holds": 0, "known": False}


def restore(copy: Path) -> None:
    """The records in place are moved aside, never overwritten. Who left or was shut out since the copy stays out."""
    finish()
    settled = not (DATA / RESTORED).exists()    # What an earlier restore could not know is still not known.
    shutil.rmtree(COPIES / SWAP, ignore_errors=True)
    with TemporaryDirectory(dir=COPIES, prefix=".preparing-") as temporary:
        swap = Path(temporary) / SWAP
        new = swap / "new"
        new.mkdir(parents=True)
        made = unpack(copy, new)["made"]
        end_sessions(new)
        about = ended_since(new, made)
        if (DATA / DELETED).exists():
            shutil.copytree(DATA / DELETED, new / DELETED, ignore=shutil.ignore_patterns("*.*"))
        (new / "mcp").mkdir(exist_ok=True)
        (swap / "old").mkdir()
        os.rename(swap, COPIES / SWAP)
    aside = f"replaced-{now()}"
    while (COPIES / aside).exists():            # From a restore in the same second. The move there has to succeed.
        aside += "-again"
    about |= {"copy": copy.name, "aside": aside, "known": about["known"] and settled}
    part = DATA / f"{RESTORING}.part"
    part.write_text(json.dumps(about))
    os.sync()                                   # All of it is on the disk before anything moves.
    os.replace(part, DATA / RESTORING)          # Until here nothing has changed. From here on it is completed.
    finish()


def finish() -> None:
    """Each move is one step. Cut off between any two, the next run goes on from there."""
    flag, swap = DATA / RESTORING, COPIES / SWAP
    if flag.exists():
        if (swap / "old").exists():
            for item in sorted(DATA.iterdir()):
                if item != flag and not (swap / "old" / item.name).exists():
                    os.rename(item, swap / "old" / item.name)
            os.rename(swap / "old", COPIES / json.loads(flag.read_text())["aside"])
        for item in sorted(swap.glob("new/*")):
            os.rename(item, DATA / item.name)
        shutil.rmtree(swap, ignore_errors=True)
        os.replace(flag, DATA / RESTORED)
    if (DATA / RESTORED).exists():
        about = json.loads((DATA / RESTORED).read_text())
        # Flushed, so that it fails here when nobody is left to read it. Then the file stays, and it is said again.
        print(f"Restored {about['copy']}. What was there before is in {COPIES / about['aside']} for {KEEP_DAYS} days.\n"
              f"Repeated from there: deletions ({about['deletions']}), suspensions, graduations or earlier last days "
              f"({about['endings']}), and sources put on hold ({about['holds']}).", flush=True)
        if about["known"]:
            (DATA / RESTORED).unlink()


def main(arguments: list[str]) -> int:
    os.umask(0o077)
    match arguments:
        case ["make"]:
            print(make())
        case ["test"] if copies():
            test(copies()[-1])
        case ["test", name]:
            test(COPIES / Path(name).name)
        case ["restore", name]:
            restore(COPIES / Path(name).name)
        case ["finish"]:
            finish()
        case ["settled"]:
            (DATA / RESTORED).unlink(missing_ok=True)
        case _:
            print(__doc__ if copies() else "There is no copy yet.", file=sys.stderr)
            return 64
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
