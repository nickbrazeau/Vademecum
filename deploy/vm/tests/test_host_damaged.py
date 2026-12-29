"""One person's damaged file holds up nobody else, and a copy without it looks complete nowhere."""

import asyncio
import json
import os
import re
import shutil
import sqlite3
import tarfile
import time
from contextlib import closing

import pytest
from vademecum.config import Settings
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum.tenancy import Workspaces
from vademecum_mcp.auth import pages

from deploy.vm.tests import stand_in
from deploy.vm.tests.stand_in import stamp, write
from deploy.vm.tests.test_host_leaving import SERVING, new_mac, operator, owner_deletes, restored
from scripts import host

founded, nothing_real, vm = stand_in.founded, stand_in.nothing_real, stand_in.vm
GARBAGE = b"this was a database once " * 200


def folder(vm, handle: str):
    return vm.data / "learners" / vm.accounts[handle]


def own(vm, handle: str):
    return folder(vm, handle) / "vademecum.sqlite3"


def cut(vm, handle: str) -> None:
    file = own(vm, handle)
    file.write_bytes(file.read_bytes()[:-1000])


def broken_reference(vm, handle: str) -> None:
    with closing(sqlite3.connect(own(vm, handle))) as db:
        db.executescript("CREATE TABLE one (id PRIMARY KEY); CREATE TABLE two (one REFERENCES one); INSERT INTO two VALUES (7)")


def gone_from_an_open_desk(vm, handle: str) -> None:
    """The next request then makes a new file, without a single table in it."""
    own(vm, handle).unlink()
    connect(own(vm, handle)).close()


DAMAGE = {
    "no database": lambda vm, handle: own(vm, handle).write_bytes(GARBAGE),
    "cut short": cut,
    "cut to nothing": lambda vm, handle: own(vm, handle).write_bytes(b""),
    "a row without its other half": broken_reference,
    "a file that cannot be read": lambda vm, handle: own(vm, handle).chmod(0),
    "a folder that cannot be read": lambda vm, handle: folder(vm, handle).chmod(0),
    "a file that is gone": lambda vm, handle: own(vm, handle).unlink(),
    "a file that is gone from an open desk": gone_from_an_open_desk,
}
LOST = pytest.mark.parametrize("how", ["cut to nothing", "a file that is gone", "a file that is gone from an open desk"])


def damaged(vm, *handles: str, how: str = "no database") -> None:
    for handle in handles:
        DAMAGE[how](vm, handle)


def visits(vm, handle: str) -> None:
    """What the API does at someone's first request after it was started."""
    async def one() -> None:
        desks = Workspaces(Settings(), open_services=lambda _: None)
        await desks.get(vm.accounts[handle])
        await desks.aclose()
    asyncio.run(one())


def about(copy) -> dict:
    with tarfile.open(copy) as pack:
        return json.load(pack.extractfile("./manifest.json"))


def whose(vm, copy) -> set[str]:
    """Whose records a copy holds."""
    return {handle for handle, account in vm.accounts.items() if f"learners/{account}/vademecum.sqlite3" in about(copy)["files"]}


def nobody_named(vm, said: str) -> bool:
    return not re.search("|".join(rf"\b{re.escape(word)}\b" for person in vm.accounts.items() for word in person), said)


# --- the copy ---------------------------------------------------------------------------------


@pytest.mark.parametrize("how", DAMAGE)
def test_one_damaged_file_never_stops_the_copy_for_everyone(vm, capsys, how):
    if "read" in how and os.geteuid() == 0:
        pytest.skip("the administrator can read everything")
    damaged(vm, "reader", how=how)
    try:
        assert vm.backup.main(["make"]) == vm.backup.LEFT_OUT
    finally:
        folder(vm, "reader").chmod(0o700)
    copy, = vm.copies.iterdir()                 # Nothing half made is left beside it.
    said = capsys.readouterr()
    assert re.fullmatch(r"vademecum-\d{8}T\d{6}Z-without-1\.tar\.gz", copy.name) and str(copy) in said.out
    assert said.err == "It lacks the records of 1 person, which were damaged when it was made.\n" and nobody_named(vm, said.out)
    assert whose(vm, copy) == {"second"} and {"mcp/access.sqlite3", COMMON_DATABASE_FILENAME} <= about(copy)["files"].keys()
    assert about(copy)["damaged"] == [f"learners/{vm.accounts['reader']}/vademecum.sqlite3"]
    with tarfile.open(copy) as pack:
        assert not [name for name in pack.getnames() if vm.accounts["reader"] in name]


def test_a_complete_copy_says_nothing_of_the_kind(vm, capsys):
    assert vm.backup.main(["make"]) == 0
    copy, = vm.copies.iterdir()
    assert "without" not in copy.name and not capsys.readouterr().err and about(copy)["damaged"] == []


SHARED = pytest.mark.parametrize("name", [COMMON_DATABASE_FILENAME, "mcp/access.sqlite3"])


def refused(vm, name: str) -> None:
    with pytest.raises(SystemExit) as stopped:
        vm.backup.main(["make"])
    assert str(stopped.value) == f"{name.rpartition('/')[2]} is gone, damaged or cannot be read. Nothing was copied."


@SHARED
def test_what_everyone_needs_is_never_left_out(vm, name):
    damaged(vm, "reader")
    for spoilt in (GARBAGE, b""):
        (vm.data / name).write_bytes(spoilt)
        refused(vm, name)
    (vm.data / name).unlink()
    refused(vm, name)
    assert not list(vm.copies.iterdir())
    with pytest.raises(host.Stop, match="could not make a copy. Look with: limactl shell vademecum sudo journalctl -u vademecum-backup"):
        host.main(["backup"])
    assert not list(host.BACKUPS.glob("*.sealed"))


@SHARED
def test_what_everyone_needs_is_missed_before_anyone_has_a_desk(vm, name):
    shutil.rmtree(vm.data / "learners")
    last = vm.copy(hours=-1)
    (vm.data / name).unlink()
    refused(vm, name)
    assert [file.name for file in vm.copies.iterdir()] == [last]


@SHARED
def test_an_initialized_shared_database_is_required_even_before_the_first_visit_or_copy(vm, name):
    shutil.rmtree(vm.data / "learners")
    (vm.data / name).unlink()
    refused(vm, name)
    assert not list(vm.copies.iterdir())


@SHARED
def test_a_first_start_that_did_not_get_far_stops_no_copy(vm, name):
    """One of the two is not there yet. Nobody has a desk, and no copy ever had it."""
    shutil.rmtree(vm.data / "learners")
    (vm.data / name).unlink()
    (vm.data / vm.backup.STARTED[name]).unlink()  # It was never initialized.
    for hours in (1, 2):
        vm.backup.now = lambda hours=hours: stamp(hours=hours)
        assert vm.backup.main(["make"]) == 0
    assert [len(about(file)["files"]) for file in vm.copies.iterdir()] == [1, 1]


def test_a_full_disk_is_nobodys_damaged_file(vm, monkeypatch):
    connect = sqlite3.connect

    def full(path, **options):
        db = connect(path, **options)
        if "/.making-" in str(path):
            db.execute("PRAGMA max_page_count = 1")
        return db

    monkeypatch.setattr(vm.backup.sqlite3, "connect", full)
    with pytest.raises(SystemExit, match="could not be written. The machine's disk may be full"):
        vm.backup.main(["make"])
    assert not list(vm.copies.iterdir())


def test_whoever_deletes_their_records_meanwhile_is_not_damaged(vm, monkeypatch):
    copied = vm.backup.copied

    def meanwhile(source, target):
        if source == own(vm, "reader"):
            owner_deletes(vm, "reader")
        return copied(source, target)

    monkeypatch.setattr(vm.backup, "copied", meanwhile)
    assert vm.backup.main(["make"]) == 0
    copy, = vm.copies.iterdir()
    assert whose(vm, copy) == {"second"} and about(copy)["damaged"] == []


# --- the copies that stay ---------------------------------------------------------------------


def made(vm, days: int) -> None:
    """A copy from so many days ago, here and in the machine."""
    vm.backup.now = lambda: stamp(days=-days)
    host.main(["backup"])
    for place in (vm.copies, host.BACKUPS, host.BACKUPS.parent / "disk"):
        for file in place.glob("vademecum-*"):
            os.utime(file, (time.time() - host.age(file.name) * 86400,) * 2)


def kept(place) -> list[int]:
    """The age in days of the copies in a folder, the oldest first."""
    return [round(host.age(file.name)) for file in sorted(place.glob("vademecum-*"))]


def test_the_last_sound_version_of_a_damaged_file_stays_in_every_place(vm):
    disk = host.BACKUPS.parent / "disk"
    disk.mkdir(parents=True)
    vm.backup.now = lambda: stamp(days=-65)
    host.main(["backup", "--also", str(disk)])
    records = {handle: own(vm, handle).read_bytes() for handle in ("reader", "second")}
    for days in (60, 50):
        made(vm, days)
    damaged(vm, "reader")
    made(vm, 40)
    made(vm, 30)
    damaged(vm, "second")
    for days in (20, 18, 16, 3, 2, 1):
        made(vm, days)
    # The last with the reader's records and the last with those of the second. The others have gone by the usual rule.
    for place in (vm.copies, host.BACKUPS, disk):
        assert kept(place) == [50, 30, 3, 2, 1], place
    assert own(vm, "reader").read_bytes() == own(vm, "second").read_bytes() == GARBAGE       # What is left of them is not touched.
    for name, days in (("reader", 50), ("second", 30)):
        copy, = (file for file in vm.copies.iterdir() if round(host.age(file.name)) == days)
        assert name in whose(vm, copy)
    own(vm, "second").write_bytes(records["second"])
    made(vm, 0)
    for place in (vm.copies, host.BACKUPS, disk):       # What is settled holds nothing back.
        assert kept(place) == [50, 3, 2, 1, 0], place
    own(vm, "reader").write_bytes(records["reader"])
    vm.backup.now = lambda: stamp(hours=1)
    assert host.main(["backup"]) == 0
    for place in (vm.copies, host.BACKUPS, disk):
        assert kept(place) == [3, 2, 1, 0, 0], place


def test_a_copy_that_cannot_be_opened_holds_nobody_back_and_is_not_counted_on(vm):
    made(vm, 50)
    good, = host.BACKUPS.glob("*.sealed")
    for days in (40, 30):                       # Newer ones, but one was changed and the other needs another key.
        file = host.BACKUPS / f"vademecum-{stamp(days=-days)}.tar.gz.sealed"
        file.write_bytes(good.read_bytes()[:-1] if days == 40 else host.seal(os.urandom(32), file.name.removesuffix(".sealed"), b"x"))
        (vm.copies / file.name.removesuffix(".sealed")).write_bytes(b"cut")
    damaged(vm, "reader")
    for days in (3, 2, 1):
        made(vm, days)
    assert kept(host.BACKUPS) == kept(vm.copies) == [50, 3, 2, 1]


@LOST
def test_nobody_begins_an_empty_desk_where_records_were_lost(vm, how):
    """The next copies would be complete, and the last one with the records would go after two weeks."""
    made(vm, 20)
    damaged(vm, "reader", how=how)
    made(vm, 19)
    with pytest.raises(sqlite3.DatabaseError):
        visits(vm, "reader")
    for days in (18, 3, 2, 1):
        made(vm, days)
    assert kept(vm.copies) == kept(host.BACKUPS) == [20, 3, 2, 1]
    assert vm.backup.without(host.newest_inside()) == 1 and vm.words("second") == "the words of second"


def test_whoever_is_only_beginning_is_not_kept_out(vm):
    """No database yet in the folder of someone new, and of someone who deleted everything a moment ago."""
    vm.copy(hours=-1)
    owner_deletes(vm, "reader")
    for handle in ("reader", "newcomer"):
        folder(vm, handle).mkdir()
    vm.copy()
    for handle in ("reader", "newcomer"):
        visits(vm, handle)
    assert later_copy(vm) == []
    own(vm, "reader").unlink()                  # What they began since is in that copy. Now this is a loss.
    vm.copy(hours=2)
    with pytest.raises(sqlite3.DatabaseError):
        visits(vm, "reader")


def test_a_lost_folder_is_reported_before_tonight_and_keeps_the_last_good_copy(vm, capsys):
    visits(vm, "reader")
    made(vm, 20)
    made(vm, 1)
    shutil.rmtree(folder(vm, "reader"))
    capsys.readouterr()
    assert host.main(["status"]) == 1
    said = capsys.readouterr().out
    assert "Missing or empty workspace files found (1)" in said and nobody_named(vm, said)
    assert not folder(vm, "reader").exists()
    with pytest.raises(sqlite3.DatabaseError):
        visits(vm, "reader")
    assert not folder(vm, "reader").exists()
    for hours in (17, 16, 15, 14):
        vm.backup.now = lambda shift=hours: stamp(hours=-shift)
        assert host.main(["backup"]) == 1
    assert whose(vm, vm.copies / host.newest_inside()) == {"second"}
    assert vm.backup.without(host.newest_inside()) == 1
    assert any("without" not in path.name for path in vm.copies.glob("*.tar.gz"))
    owner_deletes(vm, "reader")
    assert vm.backup.missing() == 0 and not later_copy(vm)


def test_a_whole_missing_tree_still_keeps_the_last_sound_copy_in_both_places(vm):
    visits(vm, "reader")
    made(vm, 30)
    shutil.rmtree(vm.data / "learners")
    for days in (26, 21, 15, 3, 2, 1):
        made(vm, days)
    assert vm.backup.without(host.newest_inside()) == 2
    assert kept(vm.copies) == kept(host.BACKUPS) == [30, 3, 2, 1]


def test_whoever_deletes_what_is_left_meanwhile_stops_no_copy(vm, monkeypatch):
    held, _ = vm.backup.held_before, vm.copy(hours=-1)

    def meanwhile(name):
        found = held(name)
        owner_deletes(vm, "reader")
        return found

    monkeypatch.setattr(vm.backup, "held_before", meanwhile)
    damaged(vm, "reader", how="cut to nothing")
    vm.backup.main(["make"])
    assert not folder(vm, "reader").exists() and later_copy(vm) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="the administrator can read everything")
def test_an_older_copy_that_cannot_be_read_stops_no_new_one(vm):
    for days in (50, 40):
        made(vm, days)
    for place in (vm.copies, host.BACKUPS):
        max(place.glob("vademecum-*")).chmod(0)
    damaged(vm, "reader")
    for days in (3, 2, 1):
        made(vm, days)
    assert kept(host.BACKUPS) == kept(vm.copies) == [50, 3, 2, 1]


# --- who is told ------------------------------------------------------------------------------


def look(capsys) -> list[str]:
    said = capsys.readouterr().out
    return [line for line in said.splitlines() if line.startswith("LOOK")]


def test_status_and_the_watch_say_how_many_are_missing_and_what_to_do(vm, capsys):
    assert host.main(["backup"]) == 0 and host.main(["status"]) == 0
    capsys.readouterr()
    damaged(vm, "reader")
    vm.backup.now = lambda: stamp(hours=1)
    assert host.main(["backup"]) == 1           # Made and sealed, and still not passed off as whole.
    line, = look(capsys)
    assert "not complete. It lacks the records of 1 person" in line and "docs/hosting.md under Someone's records are damaged" in line
    newest = sorted(host.BACKUPS.glob("*.sealed"))[-1]
    assert newest.name.endswith("-without-1.tar.gz.sealed")
    assert host.main(["status"]) == 1
    said = capsys.readouterr().out
    line, = [line for line in said.splitlines() if line.startswith("LOOK")]
    assert "It lacks the records of 1 person" in line and "Run ./scripts/host.sh backup" in line and "docs/hosting.md" in line
    assert nobody_named(vm, said) and said.count("-without-1.tar.gz") == 2
    host.main(["watch", "--now"])
    damaged(vm, "second")
    vm.backup.now = lambda: stamp(hours=2)
    vm.run(["limactl", "shell", "--workdir", "/", "vademecum", "sudo", "systemctl", "start", "vademecum-backup"])      # The nightly one.
    host.main(["watch", "--now"])
    host.main(["watch", "--now"])
    notices = [line for line in vm.ran if line.startswith("osascript")]
    assert ["1 person" in notices[0], "2 people" in notices[1]] == [True, True] and len(notices) == 2      # Each number is told once.
    assert "docs/hosting.md under Someone's records are damaged." in (host.ROOT / "scripts/host.py").read_text()
    assert "\n### Someone's records are damaged\n" in (host.ROOT / "docs/hosting.md").read_text()


def test_the_proof_counts_what_a_copy_lacks(vm, capsys):
    damaged(vm, "reader", "second")
    assert host.main(["backup"]) == 1
    capsys.readouterr()
    vm.backup.now = lambda: stamp(hours=1)
    assert host.main(["backup", "--test"]) == 1
    here, there = [line for line in capsys.readouterr().out.splitlines() if "databases" in line]
    assert "2 databases, 0 of them residents' own" in here and "all 2 databases are as they were" in there
    assert all(line.endswith("It lacks the records of 2 people, which were damaged when it was made.") for line in (here, there))


def test_the_proof_also_fails_when_only_the_copy_in_the_machine_lacks_someone(vm):
    assert host.main(["backup"]) == 0           # The newest on this Mac is complete.
    damaged(vm, "reader")
    vm.backup.now = lambda: stamp(hours=1)
    assert host.main(["backup", "--test"]) == 1


def test_a_second_place_does_not_make_a_copy_complete(vm, capsys):
    disk = host.BACKUPS.parent / "disk"
    disk.mkdir(parents=True)
    damaged(vm, "reader")
    assert host.main(["backup", "--also", str(disk)]) == 1
    assert f"The same copy is in {disk}." in capsys.readouterr().out and len(list(disk.glob("*-without-1.tar.gz.sealed"))) == 1


def test_a_copy_that_failed_after_it_was_written_is_not_counted_on(vm, monkeypatch):
    monkeypatch.setattr(vm.backup, "prune", lambda: 1 / 0)
    with pytest.raises(host.Stop, match="could not make a copy"):
        host.main(["backup"])
    assert len(list(vm.copies.glob("vademecum-*"))) == 1 and not list(host.BACKUPS.glob("*.sealed"))


def test_an_old_code_of_the_nightly_copy_is_not_taken_for_this_one(vm):
    damaged(vm, "reader")
    vm.copy(hours=-1)
    vm.fails.add("systemctl start vademecum-backup")
    for ended in (1, 0, vm.backup.LEFT_OUT):
        vm.ended = ended
        with pytest.raises(host.Stop, match="could not make a copy"):
            host.main(["backup"])
    assert not list(host.BACKUPS.glob("*.sealed"))


def test_a_removal_says_when_a_copy_stays_longer_than_its_date(vm, capsys):
    vm.copy(hours=-2)
    vm.typing = ["second"]
    assert host.main(["remove", "second"]) == 0 and "longer than that" not in capsys.readouterr().out
    damaged(vm, "reader")
    vm.copy(hours=-1)
    vm.typing = ["newcomer"]
    assert host.main(["remove", "newcomer"]) == 0
    assert "someone's records are damaged, the last copy with those stays longer than that." in capsys.readouterr().out
    told = " ".join(pages.what_is_kept("", "").body.decode().split())
    assert ("If someone's records are damaged, the last good copy of them is kept until that is settled, however old it is. "
            "What you deleted after it was made stays in it just as long.") in told


# --- a restore --------------------------------------------------------------------------------


def later_copy(vm) -> list[str]:
    """What the next nightly copy counts as damaged."""
    vm.backup.now = lambda: stamp(hours=1)
    return about(vm.backup.make())["damaged"]


def test_a_restore_says_how_many_it_lacks_before_and_after_and_keeps_what_is_here_of_them(vm, capsys):
    damaged(vm, "reader")
    name = vm.copy(hours=-1)
    write(vm.data, vm.accounts["second"], "after the copy")
    vm.typing = ["no"]
    with pytest.raises(host.Stop, match="Nothing changed"):
        host.main(["restore", name])
    said = capsys.readouterr().out
    assert "It lacks the records of 1 person, which were damaged when it was made." in said.partition("Restoring it replaces")[0]
    assert restored(vm, name) == 0
    said = capsys.readouterr().out
    assert f"Restored {name}. It lacks the records of 1 person, which were damaged when it was made. Whatever is here of them stays" in said
    assert nobody_named(vm, said) and vm.active == SERVING
    assert vm.words("second") == "the words of second"
    assert own(vm, "reader").read_bytes() == GARBAGE and (folder(vm, "reader") / "podcasts/bundle.mp3").exists()
    assert later_copy(vm) == [f"learners/{vm.accounts['reader']}/vademecum.sqlite3"]       # So the last sound version stays.


def test_records_that_are_sound_again_are_not_lost_to_a_copy_from_before(vm):
    records = own(vm, "reader").read_bytes()
    damaged(vm, "reader")
    name = vm.copy(hours=-1)
    own(vm, "reader").write_bytes(records)
    write(vm.data, vm.accounts["reader"], "sound again")
    assert restored(vm, name) == 0
    assert vm.words("reader") == "sound again" and vm.words("second") == "the words of second" and later_copy(vm) == []


def test_where_nothing_is_left_of_them_nobody_finds_an_empty_desk(vm):
    damaged(vm, "reader")
    name = vm.copy(hours=-1)
    new_mac(vm)
    assert restored(vm, name, "start") == 0
    assert vm.words("second") == "the words of second"
    assert b"An older copy may hold them" in own(vm, "reader").read_bytes()
    assert later_copy(vm) == [f"learners/{vm.accounts['reader']}/vademecum.sqlite3"]


@LOST
def test_a_restore_leaves_no_empty_desk_either(vm, how):
    damaged(vm, "reader", how=how)              # No copy in the machine ever held them. One elsewhere may.
    assert restored(vm, vm.copy(hours=-1)) == 0
    with pytest.raises(sqlite3.DatabaseError):
        visits(vm, "reader")


@pytest.mark.parametrize("leaves", [lambda vm: owner_deletes(vm, "reader"), lambda vm: operator("remove", "--handle", "reader")])
def test_whoever_left_since_leaves_no_place_behind(vm, leaves):
    damaged(vm, "reader")
    name = vm.copy(hours=-1)
    leaves(vm)
    assert restored(vm, name) == 0
    assert not folder(vm, "reader").exists() and later_copy(vm) == []


def test_whoever_began_anew_since_keeps_what_is_here(vm, capsys):
    damaged(vm, "reader")
    name = vm.copy(hours=-1)
    owner_deletes(vm, "reader")
    write(vm.data, vm.accounts["reader"], "begun anew")
    assert restored(vm, name) == 0
    said = capsys.readouterr().out
    assert "Whatever is here of them stays in use." in said and "deletions (1)" in said
    assert vm.words("reader") == "begun anew" and later_copy(vm) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="the administrator can read everything")
def test_a_folder_that_cannot_be_read_goes_with_what_was_put_aside(vm):
    """Otherwise every nightly copy would end with that fault from then on, and no release could be installed."""
    damaged(vm, "reader", how="a folder that cannot be read")
    assert restored(vm, vm.copy(hours=-1)) == 0
    aside, = vm.copies.glob("replaced-*")
    os.utime(aside, (time.time() - 15 * 86400,) * 2)
    assert vm.backup.main(["make"]) == vm.backup.LEFT_OUT and not aside.exists()


def test_a_restore_from_this_mac_takes_a_copy_that_is_not_complete(vm, capsys):
    damaged(vm, "reader")
    assert host.main(["backup"]) == 1
    copy, = host.BACKUPS.glob("*.sealed")
    write(vm.data, vm.accounts["second"], "after the copy")
    shutil.rmtree(vm.copies)
    vm.copies.mkdir()
    assert restored(vm, copy.name) == 0
    assert vm.words("second") == "the words of second"
