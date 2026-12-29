"""Sealed copies: two places, one key that is never made twice, and a proof that they open."""

import io
import os
import tarfile
import time
from base64 import b64decode, b64encode
from pathlib import Path

import pytest

from deploy.vm.tests import stand_in
from deploy.vm.tests.stand_in import stamp, write
from deploy.vm.tests.test_host_leaving import new_mac
from scripts import host

founded, nothing_real, vm = stand_in.founded, stand_in.nothing_real, stand_in.vm
ITEM = (host.KEY, host.MACHINE)


def sealed(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.sealed"))


@pytest.fixture
def disk(tmp_path):
    folder = tmp_path / "Volumes/Safe/Vademecum"
    folder.mkdir(parents=True)
    return folder


def next_day(vm, days: int = 1) -> None:
    """Later copies are named after their time, and two in a second would have the same name."""
    vm.backup.now = lambda: stamp(days=days)


# --- the key ----------------------------------------------------------------------------------


def test_the_first_copy_makes_the_key_and_every_later_one_uses_it(vm, nothing_real, capsys):
    assert host.main(["backup"]) == 0
    key, said = nothing_real[ITEM], capsys.readouterr().out
    assert len(b64decode(key)) == 32 and key not in said and "save it in your password manager now" in said
    copy, = sealed(host.BACKUPS)
    assert copy.stat().st_mode & 0o077 == 0 and host.BACKUPS.stat().st_mode & 0o077 == 0
    name = copy.name.removesuffix(".sealed")
    assert host.unseal(b64decode(key), name, copy.read_bytes()) == (vm.copies / name).read_bytes()
    next_day(vm)
    assert host.main(["backup"]) == 0
    assert nothing_real == {ITEM: key} and len(sealed(host.BACKUPS)) == 2 and "new key" not in capsys.readouterr().out


@pytest.mark.parametrize("left", ["copies here", "copies on the disk"])
def test_a_new_key_is_never_made_while_older_copies_need_the_first(vm, nothing_real, disk, left):
    assert host.main(["backup", "--also", str(disk)] if left == "copies on the disk" else ["backup"]) == 0
    if left == "copies on the disk":
        sealed(host.BACKUPS)[0].unlink()
    key = nothing_real.pop(ITEM)
    before = {path: path.read_bytes() for path in (*sealed(host.BACKUPS), *sealed(disk), *vm.copies.iterdir())}
    next_day(vm)
    for command in (["backup"], ["backup", "--also", str(disk)], ["backup", "--only-here"]):
        with pytest.raises(host.Stop, match=r"a new one could not open them.*\n.*host\.sh key") as reason:
            host.main(command)
        assert key not in str(reason.value) and str(host.BACKUPS) in str(reason.value)
    assert not nothing_real and {path: path.read_bytes() for path in (*sealed(host.BACKUPS), *sealed(disk), *vm.copies.iterdir())} == before
    host.BACKUPS.rename(host.BACKUPS.with_name("put away"))          # As the text says, for a key that is lost for good.
    assert host.main(["backup"]) == 0 and nothing_real[ITEM] != key


def typing(monkeypatch, key: str, terminal: bool = True) -> None:
    monkeypatch.setattr(host.sys, "stdin", type("", (), {"isatty": lambda self: terminal})())
    monkeypatch.setattr(host.getpass, "getpass", lambda _: key)


def test_the_key_from_another_mac_is_typed_unseen_and_never_shown(vm, nothing_real, monkeypatch, capsys):
    key = b64encode(os.urandom(32)).decode()
    typing(monkeypatch, key, terminal=False)
    with pytest.raises(host.Stop, match="terminal window"):
        host.main(["key"])
    for wrong in ("", "correct horse battery staple", b64encode(os.urandom(16)).decode(), key[:-2], key + "="):
        typing(monkeypatch, wrong)
        with pytest.raises(host.Stop, match="A key has 44 characters") as reason:
            host.main(["key"])
        assert not wrong or wrong not in str(reason.value)
    assert not nothing_real
    typing(monkeypatch, f" {key}\n")
    assert host.main(["key"]) == 0
    assert nothing_real == {ITEM: key} and key not in capsys.readouterr().out
    assert host.main(["key"]) == 0                            # The same one again does no harm.
    typing(monkeypatch, b64encode(os.urandom(32)).decode())
    with pytest.raises(host.Stop, match="already has another key"):
        host.main(["key"])
    assert nothing_real == {ITEM: key}


def test_a_key_that_does_not_open_the_copies_here_is_refused(vm, nothing_real, monkeypatch):
    assert host.main(["backup"]) == 0
    key = nothing_real.pop(ITEM)
    typing(monkeypatch, b64encode(os.urandom(32)).decode())
    with pytest.raises(host.Stop, match="does not open the copies in .* Nothing was stored"):
        host.main(["key"])
    assert not nothing_real
    typing(monkeypatch, key)
    assert host.main(["key"]) == 0 and nothing_real == {ITEM: key}


def test_a_keychain_that_keeps_nothing_is_told(vm, monkeypatch):
    from vademecum import keychain

    def locked(*_):
        raise keychain.KeychainUnavailable("locked")

    monkeypatch.setattr(keychain, "put", locked)
    with pytest.raises(host.Stop, match="Unlock it and try again"):
        host.main(["backup"])
    assert not sealed(host.BACKUPS)


# --- a second place ---------------------------------------------------------------------------


def test_a_second_folder_gets_every_copy_until_that_is_stopped(vm, disk, capsys):
    assert host.main(["backup", "--also", str(disk)]) == 0
    next_day(vm)
    assert host.main(["backup"]) == 0
    assert [file.name for file in sealed(disk)] == [file.name for file in sealed(host.BACKUPS)] and len(sealed(disk)) == 2
    assert all(one.read_bytes() == other.read_bytes() for one, other in zip(sealed(disk), sealed(host.BACKUPS), strict=True))
    capsys.readouterr()
    host.main(["status"])
    assert f"in {disk}  {sealed(disk)[-1].name}" in capsys.readouterr().out
    next_day(vm, 2)
    assert host.main(["backup", "--only-here"]) == 0
    assert f"The copies in {disk} stay there until you delete them" in capsys.readouterr().out
    next_day(vm, 3)
    assert host.main(["backup"]) == 0
    assert len(sealed(host.BACKUPS)) == 4 and len(sealed(disk)) == 2
    assert not [path for folder in (disk, host.BACKUPS) for path in folder.glob("*.part")]


def test_a_disk_that_is_not_there_never_spoils_the_first_copy(vm, disk, tmp_path, capsys):
    away = tmp_path / "Volumes/Away"
    assert host.main(["backup", "--also", str(away)]) == 1
    assert "Is the disk plugged in?" in capsys.readouterr().out and len(sealed(host.BACKUPS)) == 1
    assert host.second() is None and not away.exists()        # It never worked, so it is not remembered.
    next_day(vm)
    assert host.main(["backup", "--also", str(disk)]) == 0
    disk.rename(tmp_path / "unplugged")
    next_day(vm, 2)
    capsys.readouterr()
    assert host.main(["backup"]) == 1
    assert f"No second copy went to {disk}" in capsys.readouterr().out and len(sealed(host.BACKUPS)) == 3
    (tmp_path / "unplugged").rename(disk)
    next_day(vm, 3)
    assert host.main(["backup"]) == 0 and sealed(disk)[-1].name == sealed(host.BACKUPS)[-1].name
    away.mkdir(parents=True)
    next_day(vm, 4)
    assert host.main(["backup", "--also", str(away)]) == 0    # Another disk takes its place.
    assert [file.name for file in sealed(away)] == [sealed(host.BACKUPS)[-1].name] and len(sealed(disk)) == 2


def test_a_second_copy_counts_only_after_it_was_read_back(vm, disk, monkeypatch, capsys):
    read = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda path: read(path)[:-1] if path.parent == disk else read(path))
    assert host.main(["backup", "--also", str(disk)]) == 1
    assert "No second copy" in capsys.readouterr().out and not list(disk.iterdir()) and len(sealed(host.BACKUPS)) == 1
    monkeypatch.setattr(Path, "read_bytes", lambda path: read(path)[:-1] if path.suffix == ".part" else read(path))
    first = sealed(host.BACKUPS)
    next_day(vm)
    with pytest.raises(host.Stop):
        host.main(["backup"])                                 # The same holds for the first.
    assert sealed(host.BACKUPS) == first


def test_a_full_mac_is_told_in_plain_words(vm, monkeypatch):
    monkeypatch.setattr(host.os, "fsync", lambda _: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    with pytest.raises(host.Stop, match=r"could not be written to this Mac: No space left on device\."):
        host.main(["backup"])
    assert not sealed(host.BACKUPS)


def test_a_full_second_disk_is_told_in_plain_words(vm, disk, monkeypatch, capsys):
    faults = iter([None, OSError(28, "No space left on device")])

    def fsync(_) -> None:
        if fault := next(faults):
            raise fault

    monkeypatch.setattr(host.os, "fsync", fsync)
    assert host.main(["backup", "--also", str(disk)]) == 1
    assert f"No second copy went to {disk}. No space left on device\n" in capsys.readouterr().out
    assert len(sealed(host.BACKUPS)) == 1 and not list(disk.iterdir())


def test_old_copies_go_from_both_places_and_only_this_mac_always_keeps_three(vm, disk):
    """The disk is seldom there. With the same rule it would keep a deleted record until the third backup that reaches it."""
    assert host.main(["backup", "--also", str(disk)]) == 0
    (disk / "holiday.jpg").touch()
    os.utime(disk / "holiday.jpg", (0, 0))
    for folder in (host.BACKUPS, disk):
        for days in (40, 30, 20, 16):
            file = folder / f"vademecum-{stamp(days=-days)}.tar.gz.sealed"
            file.touch()
            os.utime(file, (time.time() - days * 86400,) * 2)
    next_day(vm)
    assert host.main(["backup"]) == 0
    assert [round(host.age(file.name)) for file in sealed(host.BACKUPS)] == [16, 0, -1]
    assert [round(host.age(file.name)) for file in sealed(disk)] == [0, -1]
    for file in sealed(disk):
        os.utime(file, (time.time() - 15 * 86400,) * 2)
    next_day(vm, 2)
    assert host.main(["backup"]) == 0
    assert [round(host.age(file.name)) for file in sealed(disk)] == [-2]      # The one that just arrived is there to stay.
    assert (disk / "holiday.jpg").exists()


def test_a_second_folder_on_this_macs_own_disk_is_said(vm, disk, monkeypatch, capsys):
    own = "It is on this Mac's own disk and is lost with it"
    assert host.main(["backup", "--also", str(disk)]) == 0 and own in capsys.readouterr().out
    stat = Path.stat

    def another_disk(path, **options):
        found = stat(path, **options)
        return os.stat_result((*found[:2], found.st_dev + 1, *found[3:10])) if path == disk else found

    monkeypatch.setattr(Path, "stat", another_disk)
    next_day(vm)
    assert host.main(["backup"]) == 0 and own not in capsys.readouterr().out and len(sealed(disk)) == 2


def test_another_name_for_the_first_folder_is_no_second_place(vm, tmp_path, capsys):
    """macOS takes other capitals for the same folder. Old copies would go from it by the rule for the second."""
    name = tmp_path / "the same"
    name.symlink_to(host.BACKUPS)
    assert host.backup(also=name) == 1
    assert f"No second copy went to {name}. The first one is in that folder" in capsys.readouterr().out
    assert host.second() is None and len(sealed(host.BACKUPS)) == 1


@pytest.mark.parametrize("place", ["here", "checkout"])
def test_a_second_folder_is_somewhere_else(vm, capsys, place):
    folder = host.BACKUPS / "again" if place == "here" else host.ROOT / "copies"
    with pytest.raises(SystemExit):
        host.main(["backup", "--also", str(folder)])
    assert "choose a folder on another disk and write its whole path" in capsys.readouterr().err and not vm.ran


def test_status_asks_for_the_second_disk_after_a_month(vm, disk, capsys):
    host.main(["backup", "--also", str(disk)])
    host.remember(host.ALSO, {"folder": str(disk), "newest": f"vademecum-{stamp(days=-31)}.tar.gz.sealed"})
    capsys.readouterr()
    assert host.main(["status"]) == 1
    line, = [line for line in capsys.readouterr().out.splitlines() if line.startswith("LOOK")]
    assert "more than 30 days old. Plug in that disk and run ./scripts/host.sh backup" in line


# --- proof ------------------------------------------------------------------------------------


def test_proof_checks_the_readable_second_copy_and_reports_a_disconnected_one(vm, disk, tmp_path, capsys):
    assert host.main(["backup", "--also", str(disk)]) == 0
    capsys.readouterr()
    assert host.main(["backup", "--test"]) == 0
    assert "second folder on the same volume as this Mac opened with its key. All 4 databases" in capsys.readouterr().out
    disk.rename(tmp_path / "unplugged")
    assert host.main(["backup", "--test"]) == 1
    assert "second folder is not connected" in capsys.readouterr().out
    assert host.main(["status"]) == 0
    assert "second folder offline" in capsys.readouterr().out


@pytest.mark.parametrize("change", ["missing", "replaced", "cut", "same size", "symlink"])
def test_a_reused_mount_point_or_bad_previous_copy_blocks_automatic_delivery(vm, disk, tmp_path, capsys, change):
    assert host.main(["backup", "--also", str(disk)]) == 0
    copy, = sealed(disk)
    if change == "replaced":
        disk.rename(tmp_path / "unplugged")
        disk.mkdir()
    elif change == "missing":
        copy.unlink()
    elif change == "symlink":
        copy.unlink()
        copy.symlink_to(sealed(host.BACKUPS)[0])
    else:
        whole = copy.read_bytes()
        copy.write_bytes(whole[:-1] if change == "cut" else whole[:-1] + bytes([whole[-1] ^ 1]))
    if change != "same size":
        assert host.main(["status"]) == 1
    capsys.readouterr()
    assert host.main(["backup", "--test"]) == 1
    assert "second copy could not be checked" in capsys.readouterr().out
    next_day(vm)
    assert host.main(["backup"]) == 1 and len(sealed(host.BACKUPS)) == 2
    assert not (disk / sealed(host.BACKUPS)[-1].name).exists()
    assert host.main(["backup", "--also", str(disk)]) == 0
    assert host.main(["backup", "--test"]) == 0


def test_a_second_disk_that_now_points_to_the_mac_receives_nothing(vm, disk, monkeypatch):
    monkeypatch.setattr(host, "on_mac", lambda _: False)
    assert host.main(["backup", "--also", str(disk)]) == 0
    monkeypatch.setattr(host, "on_mac", lambda _: True)
    next_day(vm)
    assert host.main(["backup"]) == 1
    assert len(sealed(disk)) == 1 and host.main(["backup", "--test"]) == 1


def test_an_unreadable_destination_note_does_not_spoil_the_local_copy_or_choose_a_different_folder(vm, disk):
    assert host.main(["backup", "--also", str(disk)]) == 0
    (host.BACKUPS / host.ALSO).write_text("{")
    next_day(vm)
    assert host.main(["backup"]) == 1 and len(sealed(host.BACKUPS)) == 2
    assert host.main(["status"]) == 1 and len(sealed(disk)) == 1
    assert host.main(["backup", "--also", str(disk)]) == 0
    assert host.main(["backup", "--test"]) == 0


def test_an_old_location_note_is_checked_and_upgraded_on_delivery(vm, disk):
    assert host.main(["backup", "--also", str(disk)]) == 0
    host.remember(host.ALSO, {"folder": str(disk), "newest": sealed(disk)[0].name})
    next_day(vm)
    assert host.main(["backup"]) == 0 and "digest" in host.second()
    assert host.main(["backup", "--test"]) == 0


def test_the_newest_copy_here_is_opened_and_compared_in_memory_only(vm, tmp_path, monkeypatch, capsys):
    assert host.main(["backup", "--test"]) == 1 and "no copy on this Mac yet" in capsys.readouterr().out
    assert host.main(["backup"]) == 0
    capsys.readouterr()
    monkeypatch.setattr(host, "TemporaryDirectory", lambda *_, **__: pytest.fail("a readable copy on this Mac's disk"))
    before = sorted(path for path in tmp_path.rglob("*") if path.is_relative_to(tmp_path / "mac"))
    assert host.main(["backup", "--test"]) == 0
    said, copy = capsys.readouterr().out, sealed(host.BACKUPS)[0].name
    assert "The live records were not touched" in said and f"{copy} on this Mac: opened with its key, and all 4 databases" in said
    assert sorted(path for path in tmp_path.rglob("*") if path.is_relative_to(tmp_path / "mac")) == before


def repacked(change) -> None:
    """The newest copy here, sealed again with the right key after something in it was changed."""
    copy, = sealed(host.BACKUPS)
    key, name = host.seal_key(make=False), copy.name.removesuffix(".sealed")
    with tarfile.open(fileobj=io.BytesIO(host.unseal(key, name, copy.read_bytes()))) as pack:
        files = {item.name.removeprefix("./"): pack.extractfile(item).read() for item in pack if item.isfile()}
    change(files)
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as pack:
        for file, data in files.items():
            item = tarfile.TarInfo(file)
            item.size = len(data)
            pack.addfile(item, io.BytesIO(data))
    copy.write_bytes(host.seal(key, name, packed.getvalue()))


@pytest.mark.parametrize("change", [
    lambda files: files.update({"mcp/access.sqlite3": files["mcp/access.sqlite3"][:-1] + b"x"}),
    lambda files: files.pop("mcp/access.sqlite3"),
    lambda files: files.update({"learners/lrn_x/vademecum.sqlite3": b"nobody's"}),
    lambda files: files.pop("manifest.json"),
    lambda files: files.update({"manifest.json": b"{"}),
])
def test_a_copy_that_does_not_match_its_own_list_is_told(vm, change):
    assert host.main(["backup"]) == 0
    repacked(lambda files: None)
    assert host.main(["backup", "--test"]) == 0
    repacked(change)
    with pytest.raises(host.Stop, match="incomplete. Run ./scripts/host.sh backup and test again"):
        host.main(["backup", "--test"])


def test_a_changed_copy_or_another_key_is_told(vm, nothing_real):
    assert host.main(["backup"]) == 0
    copy, = sealed(host.BACKUPS)
    whole = copy.read_bytes()
    copy.write_bytes(whole[:-1] + bytes([whole[-1] ^ 1]))
    with pytest.raises(host.Stop, match="changed, renamed, or sealed with another key"):
        host.main(["backup", "--test"])
    for size in (0, 4, 5, 9, 17, 18, len(whole) // 2):        # Cut short, down to a part of its first few bytes.
        copy.write_bytes(whole[:size])
        with pytest.raises(host.Stop, match="changed, renamed, or sealed with another key"):
            host.main(["backup", "--test"])
    copy.write_bytes(whole)
    nothing_real[ITEM] = b64encode(os.urandom(32)).decode()
    with pytest.raises(host.Stop, match="changed, renamed, or sealed with another key"):
        host.main(["backup", "--test"])


# --- another Mac ------------------------------------------------------------------------------


def test_the_records_move_to_another_mac_with_the_disk_and_the_key(vm, nothing_real, disk, monkeypatch, capsys):
    assert host.main(["backup", "--also", str(disk)]) == 0
    key, copy = nothing_real.pop(ITEM), sealed(disk)[0]
    for path in host.BACKUPS.iterdir():
        path.unlink()
    for path in vm.copies.iterdir():
        path.unlink()
    new_mac(vm)
    assert vm.words("reader") is None
    with pytest.raises(host.Stop, match=r"host\.sh key"):
        host.main(["restore", str(copy)])                     # Without the key it opens nowhere, and that is said first.
    assert not list(vm.copies.iterdir()) and not vm.typing
    typing(monkeypatch, key)
    assert host.main(["key"]) == 0
    vm.typing = ["restore", "start"]
    assert host.main(["restore", str(copy)]) == 0
    assert "could come in again" in capsys.readouterr().out
    assert vm.words("reader") == "the words of reader" and vm.handles() == {"chief", "reader", "second", "newcomer"} and len(vm.active) == 2


def test_a_copy_is_found_by_its_name_and_a_wrong_one_is_refused(vm):
    assert host.main(["backup"]) == 0
    write(vm.data, vm.accounts["reader"], "after the copy")
    copy, = sealed(host.BACKUPS)
    vm.typing = ["restore"]
    assert host.main(["restore", copy.name]) == 0 and vm.words("reader") == "the words of reader"
    with pytest.raises(host.Stop, match="no such copy on this Mac"):
        host.main(["restore", "vademecum-20200101T000000Z.tar.gz.sealed"])
    for name in ("records.zip", "../vademecum.tar.gz", "vademecum-x;reboot.tar.gz"):
        with pytest.raises(host.Stop, match="Choose a file"):
            host.main(["restore", name])
