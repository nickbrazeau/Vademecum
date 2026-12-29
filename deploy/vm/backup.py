"""Copies of the hosted records (ADR 0047). Runs inside the virtual machine, as Vademecum's own account.

    backup.py make           copy every database while the desk stays open, check each copy, pack them
    backup.py missing        count expected workspace files that are absent or empty, without opening any
    backup.py test-pipe FILE test a decrypted stream in temporary storage without adding it to the retained copies
    backup.py test-isolated FILE PYTHON  run a managed release test in its private temporary directory
    backup.py test [FILE]    unpack the newest copy somewhere else, check it, start the API and the gateway on it and
                             open every resident's database. FILE PYTHON does so with a release that is not in use yet
    backup.py restore FILE   put a copy in place of the records and end every session (services stopped)
    backup.py finish         complete a restore that was cut off, and say what it did
    backup.py settled        the operator has seen to what a restore could not know, so the desk may start

Podcast recordings are left out. They are read again from their scripts.

One resident's damaged database does not stop the copy for everyone else. It is left out, and the
copy says so in its list and in its name, so that it looks complete nowhere. ``make`` then ends with
LEFT_OUT. The last copy that still holds a sound version of it stays until that is settled. Where
nothing is left of it, a note takes its place, or its owner would begin an empty desk that looks sound.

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
import zlib
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile
from typing import IO

DATA = Path(os.environ.get("VADEMECUM_DATA_DIR", "/var/lib/vademecum"))
COPIES = Path(os.environ.get("VADEMECUM_BACKUP_DIR", "/var/backups/vademecum"))
PYTHON = "/opt/vademecum/current/venv/bin/python"
MARKER = ".hosted-pilot"
SHARED = ("mcp/access.sqlite3", "vademecum-common.sqlite3")      # The sign-ins and the library. Nobody can use the rest without them.
STARTED = {"mcp/access.sqlite3": "mcp/.access-established", "vademecum-common.sqlite3": ".common-established"}
DELETED = "deleted"                              # A mark for every deletion. Never in a copy, carried over by a restore.
ESTABLISHED = "established"                      # tenancy.py marks each workspace here. Rebuilt on a restored machine.
RESTORING, RESTORED = ".restoring", ".restored"
SWAP = ".swap"                                   # Beside the copies: the records on their way in, and out.
KEEP_DAYS, KEEP_AT_LEAST = 14, 3
LEFT_OUT = 50                                    # How ``make`` ends when the copy lacks someone's records.
UNOPENED = 51                                    # How ``test`` ends when the release cannot open someone's.
SPARE = 256 * 1024**2                            # Stays free on the disk, which the live records are on as well.
TEST_PORT, TEST_GATE = "18765", "18766"           # For the API and the gateway on an unpacked copy.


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


def nothing_in(path: Path) -> bool:
    """Whether its owner would find an empty desk here: no file, or one without a single table."""
    try:
        path.stat()
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True)) as db:
            return db.execute("SELECT 1 FROM sqlite_master").fetchone() is None
    except FileNotFoundError:
        return True
    except (OSError, sqlite3.Error):            # There is something, or nobody can tell.
        return False


def leave_note(path: Path) -> None:
    """It is no database, so the desk does not open and every copy counts it as damaged."""
    part = path.with_suffix(".part")
    part.write_text("The records that belong here were lost or damaged. An older copy may hold them.\n")
    os.replace(part, path)


def now() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def expected() -> Iterator[Path]:
    """Markers survive a lost resident folder. They are absent for a first visit or after a deliberate deletion."""
    folder = DATA / ESTABLISHED
    if folder.is_dir():
        for mark in folder.iterdir():
            if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", mark.name):
                yield DATA / "learners" / mark.name / "vademecum.sqlite3"


def missing() -> int:
    """A cheap warning between backups. The next backup checks integrity and keeps the last good copy."""
    count = 0
    for path in expected():
        try:
            if path.is_file() and path.stat().st_size >= 100:  # Even the SQLite header needs 100 bytes.
                continue
        except OSError:
            pass
        if (DATA / ESTABLISHED / path.parent.name).exists():
            count += 1
    return count


def databases() -> list[Path]:
    """Every database among the records, also one that should be there and cannot be seen: one for each resident's folder,
    and the shared two. Those are missed once there is such a folder or a copy with them, and not at a first start."""
    everyone = DATA / "learners"
    own = [folder / "vademecum.sqlite3" for folder in (everyone.iterdir() if everyone.exists() else ()) if folder.is_dir()]
    own.extend(expected())
    shared = [DATA / name for name in SHARED if own or (DATA / STARTED[name]).exists() or held_before(name)]
    return sorted({*DATA.rglob("*.sqlite3"), *own, *shared})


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
    if any(COPIES.glob(f"vademecum-{stamp}*.tar.gz")):
        # A manual proof may follow a backup immediately. Wait for a distinct
        # timestamp before taking the snapshot, without ever inventing a date.
        time.sleep(1)
        stamp = now()
        if any(COPIES.glob(f"vademecum-{stamp}*.tar.gz")):
            raise SystemExit("A backup already exists for this second. Retry after the clock advances.")
    with TemporaryDirectory(dir=COPIES, prefix=".making-") as temporary:
        work, files, damaged = Path(temporary) / "records", {}, []
        work.mkdir()                            # A first release that never started has made no database yet.
        for number, source in enumerate(databases()):
            name, one = source.relative_to(DATA), Path(temporary) / str(number)
            if name.parts[0] == DELETED:
                continue                        # A workspace on its way out.
            if copied(source, one):
                (work / name).parent.mkdir(parents=True, exist_ok=True)
                files[str(name)] = digest(one.rename(work / name))
            elif name.parts[0] != "learners":
                raise SystemExit(f"{name.name} is gone, damaged or cannot be read. Nothing was copied.")
            elif source.parent.exists() or (DATA / ESTABLISHED / source.parent.name).exists():
                damaged.append(str(name))
                if source.parent.exists() and nothing_in(source) and held_before(str(name)):
                    with suppress(OSError):     # They may be deleting it just now.
                        leave_note(source)
        (work / MARKER).touch()
        (work / "manifest.json").write_text(json.dumps({"made": stamp, "files": files, "damaged": damaged}))
        part = Path(temporary) / "packed"
        with tarfile.open(part, "w:gz", compresslevel=6) as pack:
            pack.add(work, arcname=".")
        # A full disk can surface a delayed write error here. Keep every older
        # copy until both the archive and its directory entry have been synced.
        with part.open("rb") as completed:
            os.fsync(completed.fileno())
        final = COPIES / f"vademecum-{stamp}{f'-without-{len(damaged)}' if damaged else ''}.tar.gz"
        try:
            os.link(part, final)  # Duplicate timestamps must never overwrite a previously retained copy.
        except FileExistsError:
            raise SystemExit("A backup already exists for this second. Retry after the clock advances.") from None
        directory = os.open(COPIES, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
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


def plain(copy: Path) -> IO[bytes]:
    return copy.open("rb")


def listed(copy: Path, opened: Callable[[Path], IO[bytes]] = plain) -> dict:
    """The list in a copy, or an empty one when it cannot be read."""
    try:
        with opened(copy) as packed, tarfile.open(fileobj=packed) as pack:
            return json.load(pack.extractfile("./manifest.json"))
    except (OSError, EOFError, ValueError, KeyError, tarfile.TarError, zlib.error):
        return {}


def deleted_since(name: str, made: str) -> bool:
    """Whether the owner of this database deleted everything after a copy was made. The marks are those of tenancy.py."""
    mark = DATA / DELETED / Path(name).parent.name
    return mark.is_file() and mark.read_text() >= made


def held_before(name: str) -> bool:
    """Whether an older copy holds this database, and its owner has not deleted everything since."""
    for copy in reversed(copies()):
        about = listed(copy)
        if name in about.get("files", ()):
            return not deleted_since(name, about["made"])
    return False


def last_sound(kept: list[Path], opened: Callable[[Path], IO[bytes]] = plain) -> set[Path]:
    """The copies that stay whatever their age: for each database that the newest one lacks, the last that still holds it."""
    if not kept or not without(kept[-1].name):
        return set()
    lists = {copy: listed(copy, opened) for copy in kept}
    holding = [[copy for copy in kept if lost in lists[copy].get("files", ())] for lost in lists[kept[-1]].get("damaged", ())]
    return {found[-1] for found in holding if found}


def prune() -> None:
    limit, keep = time.time() - KEEP_DAYS * 86400, last_sound(copies())
    for old in copies()[:-KEEP_AT_LEAST]:
        if old.stat().st_mtime < limit and old not in keep:
            old.unlink()
    for old in (*COPIES.glob("replaced-*"), *COPIES.glob(".*-*"), *COPIES.glob(SWAP)):  # The last two after a power cut.
        if old.stat().st_mtime < limit:
            for place, folders, _ in os.walk(old):  # One that cannot be read could not be removed either.
                for folder in folders:
                    os.chmod(Path(place, folder), 0o700)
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


def pass_on(said: bytes) -> None:
    """What a program of Vademecum's said last before it failed, such as the name of a missing package. Not for one that
    has a resident's database open."""
    for line in said.decode(errors="replace").splitlines()[-20:]:
        print(line, file=sys.stderr)


def end_sessions(place: Path, python: str | None = None) -> None:
    if not (place / "mcp/access.sqlite3").exists():
        return
    done = subprocess.run([python or PYTHON, "-m", "vademecum_mcp", "revoke-all"], check=False, capture_output=True,
                          env={**os.environ, "VADEMECUM_DATA_DIR": str(place)})
    if done.returncode:
        pass_on(done.stderr)
        raise SystemExit("This release cannot open the sign-ins in this copy.")


def test(copy: Path, python: str | None = None, *, isolated: bool = False) -> int:
    """Everything a restore or a release would meet, on a copy of the copy that is removed again."""
    began, python = time.monotonic(), python or PYTHON
    with TemporaryDirectory(dir=None if isolated else COPIES, prefix=".testing-") as temporary:
        place = Path(temporary)
        about = unpack(copy, place)
        end_sessions(place, python)
        serves(place, python)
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


def serves(place: Path, python: str) -> None:
    """Both services start on these records, on ports of their own. Without the gateway nobody gets in either. It asks the
    API itself whether that is the hosted one."""
    settings = {"VADEMECUM_DATA_DIR": str(place), "VADEMECUM_PORT": TEST_PORT, "VADEMECUM_MCP_PORT": TEST_GATE}
    with (running("API", TEST_PORT, settings, python, "-m", "vademecum"),
          running("gateway", TEST_GATE, settings, python, "-m", "vademecum_mcp", "serve", "--http")):
        pass


@contextmanager
def running(name: str, port: str, settings: dict[str, str], *command: str) -> Iterator[None]:
    """A service of Vademecum's for as long as it is needed. It has to answer first."""
    with TemporaryFile() as said:
        server = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=said, env={**os.environ, **settings})
        try:
            if answers(port, server):
                yield
                return
        finally:
            server.terminate()
            server.wait(20)
        said.seek(0)
        pass_on(said.read())
    raise SystemExit(f"The records unpacked, but the {name} did not start on them.")


def answers(port: str, server: subprocess.Popen) -> bool:
    """Only the expected service on loopback. No proxy, redirects or unbounded response bodies."""
    deadline = time.monotonic() + 60
    for _ in range(120):                        # A minute. A release that is not in use yet starts for the first time here.
        time.sleep(0.5)
        if server.poll() is not None or time.monotonic() >= deadline:
            return False
        try:
            with closing(HTTPConnection("127.0.0.1", int(port), timeout=7)) as connection:
                connection.request("GET", "/api/health" if port == TEST_PORT else "/health")
                with connection.getresponse() as reply:
                    if reply.status != 200:
                        return False
                    body = json.loads(reply.read(4096))
            if port == TEST_GATE:
                return body == {"status": "ok"}
            return (isinstance(body, dict) and body.get("status") == "ok" and body.get("pilot_enabled") is True
                    and body.get("tenancy") == "multi" and body.get("model_mode") == "host")
        except (OSError, HTTPException):
            continue
        except ValueError:
            return False
    return False


def ended_since(place: Path, made: str) -> dict:
    """Repeat in an unpacked copy what ended after it was made. A release that cannot do it leaves it to the operator."""
    done = subprocess.run([PYTHON, "-m", "vademecum.recovery", str(DATA), made], check=False, capture_output=True,
                          env={**os.environ, "VADEMECUM_DATA_DIR": str(place)})
    return json.loads(done.stdout) if done.returncode == 0 else {"deletions": 0, "endings": 0, "holds": 0, "shut_out": [], "known": False}


def carry_over(name: str, new: Path, made: str) -> None:
    """What the copy had to leave out stays as it is here. Where there is nothing, a note takes its place, unless its owner
    deleted everything since."""
    if deleted_since(name, made) and not (DATA / name).parent.exists():
        return
    try:
        shutil.copytree((DATA / name).parent, (new / name).parent)
    except OSError:                             # Whatever could be read of it is there now.
        (new / name).parent.mkdir(parents=True, exist_ok=True)
    if nothing_in(new / name):
        leave_note(new / name)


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
        about = ended_since(new, manifest["made"])
        for name in damaged:                    # Only now. The step before takes out whoever deleted everything since.
            carry_over(name, new, manifest["made"])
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
        case ["missing"]:
            print(missing())
        case ["make"]:
            copy = make()
            print(copy)
            if without(copy.name):
                print(lacking(without(copy.name)).strip(), file=sys.stderr)
                return LEFT_OUT
        case ["test"] if copies():
            return test(copies()[-1])
        case ["test-pipe", name] if re.fullmatch(r"vademecum-\d{8}T\d{6}Z\.tar\.gz", name):
            with TemporaryDirectory(prefix=".testing-") as temporary:
                copy = Path(temporary) / name
                with copy.open("xb") as target:
                    shutil.copyfileobj(sys.stdin.buffer, target)
                return test(copy, isolated=True)
        case ["test-isolated", name, python] if re.fullmatch(r"vademecum-\d{8}T\d{6}Z\.tar\.gz", name):
            return test(COPIES / name, python, isolated=True)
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
