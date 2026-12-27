"""A copy counts as proven only once every resident's database in it was opened, with the release that will have to open it."""

import shutil
import sqlite3
import sys
import tarfile
from contextlib import closing
from types import SimpleNamespace

import pytest
from vademecum.db import apply_migrations, connect, migrations_dir
from vademecum.db.migrate import discover

from deploy.vm.tests.stand_in import founded, nothing_real, vm  # noqa: F401
from deploy.vm.tests.test_host import backup  # noqa: F401
from deploy.vm.tests.test_host_leaving import restored
from scripts import host

STEPS = [step.version for step in discover(migrations_dir())]


@pytest.fixture
def drill(backup, tmp_path, monkeypatch):  # noqa: F811
    """The machine's copies, with someone whose records an older release made. That both services start is tested in test_host.py."""
    monkeypatch.setattr(backup, "serves", lambda *_: True)
    older = tmp_path / "older"
    older.mkdir()
    for step in discover(migrations_dir())[:-2]:
        shutil.copy(step.path, older)
    file = backup.DATA / "learners/lrn_older/vademecum.sqlite3"
    file.parent.mkdir()
    with closing(connect(file)) as db:
        apply_migrations(db, older)
    return backup


def done(file) -> list[int]:
    with closing(sqlite3.connect(file)) as db:
        return [version for version, in db.execute("SELECT version FROM schema_migrations ORDER BY version")]


def changed_history(backup) -> None:
    with closing(sqlite3.connect(backup.DATA / "learners/lrn_older/vademecum.sqlite3")) as db, db:
        db.execute("UPDATE schema_migrations SET checksum = 'another' WHERE version = 1")


def release(tmp_path, text: str) -> str:
    """Another release, as far as its Python goes."""
    file = tmp_path / "python"
    file.write_text(f"#!/bin/sh\n{text}\n")
    file.chmod(0o700)
    return str(file)


def test_every_database_is_brought_up_to_date_in_the_copy_and_never_in_place(drill, tmp_path, capsys):
    live = drill.DATA / "learners/lrn_older/vademecum.sqlite3"
    copy, before = drill.make(), live.read_bytes()
    assert drill.main(["test"]) == 0
    said = capsys.readouterr().out
    assert "4 databases, 2 of them residents' own. All were unpacked, checked, brought up to date and opened in" in said
    assert live.read_bytes() == before and done(live) == STEPS[:-2] and drill.copies() == [copy] == list(drill.COPIES.iterdir())
    place = tmp_path / "place"
    place.mkdir()
    drill.unpack(copy, place)
    assert drill.unopened(place, sys.executable) == []
    assert done(place / "learners/lrn_older/vademecum.sqlite3") == done(place / "learners" / drill.learner / "vademecum.sqlite3") == STEPS


def test_what_this_release_cannot_open_is_counted_and_nobody_is_named(drill, capsys):
    changed_history(drill)
    drill.make()
    assert drill.main(["test"]) == drill.UNOPENED
    said, error = capsys.readouterr()
    assert "2 of them residents' own. 1 of them cannot be opened with this release (MigrationError). The live records" in said and not error
    assert "lrn_" not in said and "All were" not in said and len(list(drill.COPIES.iterdir())) == 1


def test_a_release_that_spoils_a_database_is_caught(drill, tmp_path, capsys):
    copy = drill.make()
    spoils = release(tmp_path, """[ "$1" = -c ] || exit 0
for file in "$VADEMECUM_DATA_DIR"/learners/lrn_*/vademecum.sqlite3; do echo spoilt > "$file"; done; echo '{"lrn_older": "ValueError"}'""")
    assert drill.main(["test", copy.name, spoils]) == drill.UNOPENED
    assert "2 of them cannot be opened with this release (ValueError, damaged by it)." in capsys.readouterr().out


@pytest.mark.parametrize(("program", "reason"), [
    ("exit 1", "cannot open the sign-ins in this copy"),
    ('[ "$1" != -c ] || { echo "the words of a resident" >&2; exit 1; }', "could not go through the residents' databases"),
])
def test_a_release_that_does_not_get_that_far_says_where_it_stopped(drill, tmp_path, capsys, program, reason):
    copy = drill.make()
    with pytest.raises(SystemExit, match=reason) as stopped:
        drill.main(["test", copy.name, release(tmp_path, program)])
    assert list(drill.COPIES.iterdir()) == [copy]
    assert "words" not in capsys.readouterr().err + str(stopped.value)       # Their databases were open by then.


@pytest.mark.parametrize(("program", "reason"), [
    ("-m vademecum_mcp revoke-all", "cannot open the sign-ins in this copy"),
    ("-m vademecum", "the API did not start on them"),
    ("-m vademecum_mcp serve --http", "the gateway did not start on them"),
])
def test_what_a_program_that_does_not_start_said_last_is_passed_on(backup, tmp_path, capsys, program, reason):  # noqa: F811
    """Such as the name of a missing package. No resident's database is open at any of these points."""
    copy = backup.make()
    fails = release(tmp_path, f"""[ "$*" = "{program}" ] || exec '{sys.executable}' "$@"
for number in $(seq 30); do printf 'line %s \\377\\n' $number >&2; done
echo "No module named 'something'" >&2; exit 1""")
    with pytest.raises(SystemExit, match=reason):
        backup.main(["test", copy.name, fails])
    assert capsys.readouterr().err.splitlines() == [*(f"line {number} \ufffd" for number in range(12, 31)), "No module named 'something'"]


@pytest.mark.parametrize("word", ["test", "restore"])
def test_a_copy_is_not_unpacked_onto_a_disk_without_room_for_it(drill, monkeypatch, word):
    copy = drill.make()
    with tarfile.open(copy) as pack:
        needed = 2 * sum(item.size for item in pack) + drill.SPARE
    live = {path: path.read_bytes() for path in drill.DATA.rglob("*") if path.is_file()}
    monkeypatch.setattr(drill.shutil, "disk_usage", lambda _: SimpleNamespace(free=needed - 1))
    with pytest.raises(SystemExit, match="too little room to unpack this copy. docs/hosting.md says how to make it larger"):
        drill.main([word, copy.name])
    assert list(drill.COPIES.iterdir()) == [copy] and {path: path.read_bytes() for path in drill.DATA.rglob("*") if path.is_file()} == live
    monkeypatch.setattr(drill.shutil, "disk_usage", lambda _: SimpleNamespace(free=needed))
    assert drill.main([word, copy.name]) == 0


# --- from the Mac -----------------------------------------------------------------------------


def test_the_proof_fails_when_someones_database_does_not_open(vm, capsys):
    assert host.main(["backup"]) == 0
    vm.unopened = {vm.accounts["reader"]: "MigrationError"}
    with pytest.raises(host.Stop, match=r"2 of them residents' own\. 1 of them cannot be opened with this release \(MigrationError\)"):
        host.main(["backup", "--test"])


def test_a_restore_says_so_and_leaves_the_choice(vm, capsys):
    name = vm.copy(hours=-1)
    vm.unopened = {vm.accounts["reader"]: "MigrationError"}
    vm.typing = ["no"]
    with pytest.raises(host.Stop, match="Nothing changed"):
        host.main(["restore", name])
    assert "1 of them cannot be opened with this release (MigrationError)" in capsys.readouterr().out.partition("Restoring it replaces")[0]
    assert restored(vm, name) == 0 and vm.words("second") == "the words of second"
