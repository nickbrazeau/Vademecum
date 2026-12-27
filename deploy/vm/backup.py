"""Copies of the hosted records (ADR 0047). Runs inside the virtual machine, as Vademecum's own account.

    backup.py make           copy every database while the desk stays open, check each copy, pack them
    backup.py test [FILE]    unpack the newest copy somewhere else, check it, start the API on it and open every
                             resident's database. FILE PYTHON does so with a release that is not in use yet
    backup.py restore FILE   put a copy in place of the records and end every session (services stopped)
    backup.py finish         complete a restore that was cut off, and say what it did
    backup.py settled        the operator has seen to what a restore could not know, so the desk may start

Podcast recordings are left out. They are read again from their scripts.

One resident's damaged database does not stop the copy for everyone else. It is left out, and the
copy says so in its list and in its name, so that it looks complete nowhere. ``make`` then ends with
LEFT_OUT. The last copy that still holds a sound version of it stays until that is settled.

A restore moves the records aside and the copy in, item by item. The folder itself has to stay:
what hides it from the tunnel hangs on it. While that goes on, .restoring lies in the folder.
Then .restored does, until nothing is left that only the operator can know. The desk does not
start while either is there.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import time
import urllib.request
import zlib
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO

DATA = Path(os.environ.get("VADEMECUM_DATA_DIR", "/var/lib/vademecum"))
COPIES = Path(os.environ.get("VADEMECUM_BACKUP_DIR", "/var/backups/vademecum"))
PYTHON = "/opt/vademecum/current/venv/bin/python"
MARKER = ".hosted-pilot"
DELETED = "deleted"                              # A mark for every deletion. Never in a copy, carried over by a restore.
RESTORING, RESTORED = ".restoring", ".restored"
SWAP = ".swap"                                   # Beside the copies: the records on their way in, and out.
KEEP_DAYS, KEEP_AT_LEAST = 14, 3
LEFT_OUT = 50                                    # How ``make`` ends when the copy lacks someone's records.
UNOPENED = 51                                    # How ``test`` ends when the release cannot open someone's.
SPARE = 256 * 1024**2                            # Stays free on the disk, which the live records are on as well.
TEST_PORT = "18765"


def digest(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def sound(path: Path) -> bool:
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True)) as db:
            return (db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                    and not db.execute("PRAGMA foreign_key_check").fetchall()
                    and db.execute("SELECT 1 FROM sqlite_master").fetchone() is not None)      # A file cut to nothing passes the rest.
    except sqlite3.Error:
        return False


def now() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def databases() -> list[Path]:
    """Every database among the records, and one for each resident's folder even when none can be seen in it."""
    everyone = DATA / "learners"
    own = [folder / "vademecum.sqlite3" for folder in (everyone.iterdir() if everyone.exists() else ()) if folder.is_dir()]
    return sorted({*DATA.rglob("*.sqlite3"), *own})


def copied(source: Path, target: Path) -> bool:
    """A checked copy of one database that may be in use. False when the original is damaged or cannot be read."""
    try:
        with closing(sqlite3.connect(f"{source.as_uri()}?mode=rw", uri=True)) as live, closing(sqlite3.connect(target)) as copy:
            live.backup(copy)
            copy.execute("PRAGMA journal_mode=DELETE")
        if sound(target):
            return True
    except sqlite3.Error:
        pass
    if sound(source):                           # Then it was the writing that failed, and nobody's records are damaged.
        raise SystemExit("A copy could not be written. The machine's disk may be full.")
    return False


def make() -> Path:
    if (DATA / RESTORING).exists():
        raise SystemExit("A restore was cut off, so the records are not whole. Nothing was copied.")
    stamp = now()
    with TemporaryDirectory(dir=COPIES, prefix=".making-") as temporary:
        work, files, damaged = Path(temporary) / "records", {}, []
        for number, source in enumerate(databases()):
            name, one = source.relative_to(DATA), Path(temporary) / str(number)
            if name.parts[0] == DELETED:
                continue                        # A workspace on its way out.
            if copied(source, one):
                (work / name).parent.mkdir(parents=True, exist_ok=True)
                files[str(name)] = digest(one.rename(work / name))
            elif name.parts[0] != "learners":
                raise SystemExit(f"{name.name} is damaged or cannot be read. Nothing was copied.")
            elif source.parent.exists():        # Otherwise a resident deleted their workspace a moment ago.
                damaged.append(str(name))
        (work / MARKER).touch()
        (work / "manifest.json").write_text(json.dumps({"made": stamp, "files": files, "damaged": damaged}))
        part = Path(temporary) / "packed"
        with tarfile.open(part, "w:gz", compresslevel=6) as pack:
            pack.add(work, arcname=".")
        final = COPIES / f"vademecum-{stamp}{f'-without-{len(damaged)}' if damaged else ''}.tar.gz"
        os.replace(part, final)
    prune()
    return final


def copies() -> list[Path]:
    return sorted(COPIES.glob("vademecum-*.tar.gz"))


def without(name: str) -> int:
    """How many people's records a copy lacks, from its name."""
    found = re.search(r"-without-(\d+)\.", name)
    return int(found[1]) if found else 0


def lacking(number: int) -> str:
    """What is said of a copy that is not complete, wherever it is mentioned. Nothing about any other."""
    who = "1 person" if number == 1 else f"{number} people"
    return f" It lacks the records of {who}, which were damaged when it was made." if number else ""


def listed(packed: IO[bytes]) -> dict:
    """The list in a copy, or an empty one when it cannot be read."""
    try:
        with packed, tarfile.open(fileobj=packed) as pack:
            return json.load(pack.extractfile("./manifest.json"))
    except (OSError, EOFError, ValueError, KeyError, tarfile.TarError, zlib.error):
        return {}


def last_sound(kept: list[Path], opened: Callable[[Path], IO[bytes]]) -> set[Path]:
    """The copies that stay whatever their age: for each database that the newest one lacks, the last that still holds it."""
    if not kept or not without(kept[-1].name):
        return set()
    lists = {copy: listed(opened(copy)) for copy in kept}
    holding = [[copy for copy in kept if lost in lists[copy].get("files", ())] for lost in lists[kept[-1]].get("damaged", ())]
    return {found[-1] for found in holding if found}


def prune() -> None:
    limit, keep = time.time() - KEEP_DAYS * 86400, last_sound(copies(), lambda copy: copy.open("rb"))
    for old in copies()[:-KEEP_AT_LEAST]:
        if old.stat().st_mtime < limit and old not in keep:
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
            # Twice its size, because a release that brings a database up to date can write its largest table anew.
            if shutil.disk_usage(place).free < 2 * sum(item.size for item in pack) + SPARE:
                raise SystemExit("The machine's disk has too little room to unpack this copy. docs/hosting.md says how to make it larger.")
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


def end_sessions(place: Path, python: str | None = None) -> None:
    if (place / "mcp/access.sqlite3").exists() and subprocess.run(
            [python or PYTHON, "-m", "vademecum_mcp", "revoke-all"], check=False, capture_output=True,
            env={**os.environ, "VADEMECUM_DATA_DIR": str(place)}).returncode:
        raise SystemExit("This release cannot open the sign-ins in this copy.")


def test(copy: Path, python: str | None = None) -> int:
    """Everything a restore or a release would meet, on a copy of the copy that is removed again."""
    began, python = time.monotonic(), python or PYTHON
    with TemporaryDirectory(dir=COPIES, prefix=".testing-") as temporary:
        place = Path(temporary)
        about = unpack(copy, place)
        end_sessions(place, python)
        if not serves(place, python):
            raise SystemExit("The records unpacked, but the API did not start on them.")
        faults = unopened(place, python)
    people = sum(name.startswith("learners/") for name in about["files"])
    if faults:
        done = f"{len(faults)} of them cannot be opened with this release ({', '.join(sorted(set(faults)))})."
    else:
        done = f"All were unpacked, checked, brought up to date and opened in {time.monotonic() - began:.0f} seconds."
    print(f"{copy.name}: {len(about['files'])} databases, {people} of them residents' own. {done} The live records were not touched."
          f"{lacking(len(about.get('damaged', ())))}")
    return UNOPENED if faults else 0


# A resident's database is brought up to date at their first request, and the API starts without opening one. So a release
# that cannot do it would not show. Of an error only its kind is passed on, and nothing that stands in a record.
OPENING = """
import json
from vademecum.config import get_settings
from vademecum.tenancy import prepare_workspace_database
settings, faults = get_settings(), {}
for path in settings.resolve_data_dir().glob("learners/*/vademecum.sqlite3"):
    try:
        prepare_workspace_database(path, settings)
    except Exception as fault:
        faults[path.parent.name] = type(fault).__name__
print(json.dumps(faults))
"""


def unopened(place: Path, python: str) -> list[str]:
    """Bring every resident's database in an unpacked copy up to date. What went wrong, once for each that this release cannot open."""
    done = subprocess.run([python, "-c", OPENING], check=False, capture_output=True, env={**os.environ, "VADEMECUM_DATA_DIR": str(place)})
    if done.returncode:
        raise SystemExit("The records unpacked, but this release could not go through the residents' databases.")
    faults = json.loads(done.stdout)
    spoilt = [path for path in place.glob("learners/*/vademecum.sqlite3") if path.parent.name not in faults and not sound(path)]
    return [*faults.values(), *("damaged by it" for _ in spoilt)]


def serves(place: Path, python: str) -> bool:
    """Whether the API starts on these records, on a port of its own."""
    server = subprocess.Popen(
        [python, "-m", "vademecum"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={**os.environ, "VADEMECUM_DATA_DIR": str(place), "VADEMECUM_PORT": TEST_PORT},
    )
    try:
        return answers(f"http://127.0.0.1:{TEST_PORT}/api/health", server)
    finally:
        server.terminate()
        server.wait(20)


def answers(address: str, server: subprocess.Popen) -> bool:
    for _ in range(120):                        # A minute. A release that is not in use yet starts for the first time here.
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
    return json.loads(done.stdout) if done.returncode == 0 else {"deletions": 0, "endings": 0, "holds": 0, "shut_out": [], "known": False}


def carry_over(name: str, new: Path) -> None:
    """What the copy had to leave out stays as it is here. Where there is nothing, a file that is no database takes its
    place: an empty desk would look whole, and the last copy with those records would go after two weeks."""
    try:
        shutil.copytree((DATA / name).parent, (new / name).parent)
    except OSError:                             # Whatever could be read of it is there now.
        (new / name).parent.mkdir(parents=True, exist_ok=True)
    if not (new / name).exists():
        (new / name).write_text("These records were damaged when the copy was made. An older copy may hold them.\n")


def restore(copy: Path) -> None:
    """The records in place are moved aside, never overwritten. Who left or was shut out since the copy stays out."""
    finish()
    settled = not (DATA / RESTORED).exists()    # What an earlier restore could not know is still not known.
    shutil.rmtree(COPIES / SWAP, ignore_errors=True)
    with TemporaryDirectory(dir=COPIES, prefix=".preparing-") as temporary:
        swap = Path(temporary) / SWAP
        new = swap / "new"
        new.mkdir(parents=True)
        manifest = unpack(copy, new)
        damaged = manifest.get("damaged", ())
        end_sessions(new)
        for name in damaged:
            carry_over(name, new)
        about = ended_since(new, manifest["made"])
        if (DATA / DELETED).exists():
            shutil.copytree(DATA / DELETED, new / DELETED, ignore=shutil.ignore_patterns("*.part", "*.remains"))
        (new / "mcp").mkdir(exist_ok=True)
        (swap / "old").mkdir()
        os.rename(swap, COPIES / SWAP)
    aside = f"replaced-{now()}"
    while (COPIES / aside).exists():            # From a restore in the same second. The move there has to succeed.
        aside += "-again"
    about |= {"copy": copy.name, "aside": aside, "known": about["known"] and settled, "damaged": len(damaged)}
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
        shut_out = (f"\nLet in after that copy and shut out since: {', '.join(about['shut_out'])}. They appear as waiting now.\n"
                    "Do not let them in.") if about["shut_out"] else ""
        # Flushed, so that it fails here when nobody is left to read it. Then the file stays, and it is said again.
        short = lacking(about.get("damaged", 0))
        print(f"Restored {about['copy']}.{short}{' Whatever is here of them stays in use.' if short else ''}\n"
              f"What was there before is in {COPIES / about['aside']} for {KEEP_DAYS} days.\n"
              f"Repeated from there: deletions ({about['deletions']}), suspensions, graduations or earlier last days "
              f"({about['endings']}), and sources put on hold ({about['holds']}).{shut_out}", flush=True)
        if about["known"]:
            (DATA / RESTORED).unlink()


def main(arguments: list[str]) -> int:
    os.umask(0o077)
    match arguments:
        case ["make"]:
            copy = make()
            print(copy)
            if without(copy.name):
                print(lacking(without(copy.name)).strip(), file=sys.stderr)
                return LEFT_OUT
        case ["test"] if copies():
            return test(copies()[-1])
        case ["test", name, *python] if len(python) < 2:
            return test(COPIES / Path(name).name, *python)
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
