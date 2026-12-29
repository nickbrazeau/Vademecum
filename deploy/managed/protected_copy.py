"""Encrypt a complete, tested managed snapshot or exercise a sealed one. Never import or restore records."""

from __future__ import annotations

import argparse
import os
import stat
import sys
from base64 import b64decode
from pathlib import Path
from tempfile import NamedTemporaryFile

if __package__:
    from . import manage
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import manage

from scripts.backup_format import seal, unseal


def controlled(path: Path) -> bool:
    """Do not write as root through a path another account can redirect."""
    return (path.is_absolute() and path.resolve() == path and manage.owned(path)
            and all(manage.owned(parent) for parent in path.parents))


def key_from(file: Path, location: Path) -> bytes:
    """Read a provisioned key, without printing, persisting, replacing or generating it."""
    if (not file.is_file() or not controlled(file) or file.stat().st_nlink != 1
            or file.stat().st_mode & 0o077 or file.stat().st_size > 128
            or any(file.is_relative_to(place) for place in (location, manage.HOME, manage.DATA, manage.COPIES))):
        raise manage.Blocked("Use a separate root-only key file supplied by IT.")
    try:
        key = b64decode(read_regular(file).strip(), validate=True)
    except ValueError:
        key = b""
    if len(key) != 32:
        raise manage.Blocked("The key file must contain one base64-encoded 32-byte backup key.")
    return key


def checked_location(location: Path) -> None:
    if (not location.is_dir() or not controlled(location) or location.stat().st_mode & 0o077
            or any(location.is_relative_to(path) for path in (manage.HOME, manage.DATA, manage.COPIES))):
        raise manage.Blocked("Select an existing root-only directory separate from the installation and records.")


def read_regular(file: Path) -> bytes:
    with os.fdopen(os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise manage.Blocked("Select a regular backup file.")
        return stream.read()


def check_existing_key(location: Path, key: bytes) -> None:
    """A different key needs a separate destination and an explicit retention decision by IT."""
    newest = max(location.glob("vademecum-*.sealed"), default=None)
    if newest:
        unseal(key, newest.name.removesuffix(".sealed"), read_regular(newest))


def write_checked(location: Path, key: bytes, name: str, packed: bytes) -> None:
    """Read back the encrypted bytes, then publish without ever replacing an earlier delivery."""
    with NamedTemporaryFile(dir=location, prefix=".sealing-", mode="w+b") as temporary:
        temporary.write(seal(key, name, packed))
        temporary.flush()
        os.fsync(temporary.fileno())
        temporary.seek(0)
        if unseal(key, name, temporary.read()) != packed:
            raise manage.Blocked("The sealed copy did not pass readback.")
        os.link(temporary.name, location / (name + ".sealed"))
    directory = os.open(location, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def test_packed(release: Path, name: str, packed: bytes) -> None:
    if not manage.COPY.fullmatch(name) or "-without-" in name:
        raise manage.Blocked("This operation requires a complete snapshot under its original name.")
    manage.private(manage.PYTHON, "-I", release / "deploy/vm/backup.py", "test-pipe", name,
                   packed=packed, rehearsal=True, backup=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument("--export-to", type=Path, metavar="DIRECTORY")
    choices.add_argument("--test", type=Path, metavar="SEALED_FILE")
    parser.add_argument("--key-file", type=Path, required=True)
    options = parser.parse_args()
    try:
        release = manage.active_release()
        if os.geteuid() or release is None or release != Path(__file__).resolve().parent:
            raise manage.Blocked("Run the installed copy from the active release as an IT administrator.")
        location = options.export_to or options.test.parent
        checked_location(location)
        key = key_from(options.key_file, location)
        with manage.exclusive():
            manage.paths()
            if options.export_to:
                check_existing_key(location, key)
                name = manage.snapshot()
                packed = read_regular(manage.COPIES / name)
                test_packed(release, name, packed)
                write_checked(location, key, name, packed)
                print(f"Sealed and read back {name}.sealed. Retain the key separately.")
            else:
                file = options.test
                if file.suffix != ".sealed":
                    raise manage.Blocked("Choose a .sealed file.")
                name = file.name.removesuffix(".sealed")
                packed = unseal(key, name, read_regular(file))
                test_packed(release, name, packed)
                print("The sealed copy opened in isolation. No records were restored.")
    except (manage.Blocked, ValueError, OSError) as reason:
        problem = str(reason) if isinstance(reason, manage.Blocked) else "Check the key, original filename, file integrity and storage."
        print(f"Stopped. {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
