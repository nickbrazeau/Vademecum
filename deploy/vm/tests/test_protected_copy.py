"""Disposable, local-only recovery checks for the two release architectures."""

import hashlib
import io
import os
import sys
from base64 import b64encode
from pathlib import Path
from types import SimpleNamespace

import pytest

from deploy.managed import manage, protected_copy
from deploy.vm import backup
from scripts import backup_format, host

NAME = "vademecum-20261229T120000Z.tar.gz"


@pytest.fixture
def location(tmp_path, monkeypatch):
    output = tmp_path.resolve() / "deliveries"
    output.mkdir(mode=0o700)
    monkeypatch.setattr(manage, "owned", lambda path: not path.is_symlink())
    protected_copy.checked_location(output)
    return output


def test_only_provisioned_private_keys_outside_the_records_and_delivery_folder_are_accepted(location, monkeypatch):
    file = location.parent / "secret"
    key = os.urandom(32)
    file.write_bytes(b64encode(key) + b"\n")
    file.chmod(0o600)
    assert protected_copy.key_from(file, location) == key
    file.chmod(0o640)
    with pytest.raises(manage.Blocked):
        protected_copy.key_from(file, location)
    file.chmod(0o600)
    for bad in (b"plain text", b64encode(b"short"), b64encode(key) + b"!"):
        file.write_bytes(bad)
        with pytest.raises(manage.Blocked, match="32-byte"):
            protected_copy.key_from(file, location)
    file.write_bytes(b64encode(key))
    link = location.parent / "link"
    link.symlink_to(file)
    with pytest.raises(manage.Blocked):
        protected_copy.key_from(link, location)
    with pytest.raises(manage.Blocked):
        protected_copy.key_from(file.rename(location / "key"), location)
    location.chmod(0o755)
    with pytest.raises(manage.Blocked):
        protected_copy.checked_location(location)
    location.chmod(0o700)
    monkeypatch.setattr(manage, "DATA", location.parent)
    with pytest.raises(manage.Blocked):
        protected_copy.checked_location(location)


def test_a_parent_controlled_by_another_account_disqualifies_a_delivery_path(location, monkeypatch):
    monkeypatch.setattr(manage, "owned", lambda item: item != location.parent)
    with pytest.raises(manage.Blocked):
        protected_copy.checked_location(location)


def test_existing_deliveries_cannot_be_silently_replaced_or_rekeyed(location):
    key = os.urandom(32)
    data = b"synthetic backup contents"
    protected_copy.write_checked(location, key, NAME, io.BytesIO(data))
    copy, = location.iterdir()
    assert copy.name == NAME + ".sealed" and not copy.stat().st_mode & 0o077
    sealed = copy.read_bytes()
    assert data not in sealed and host.unseal(key, NAME, sealed) == data
    protected_copy.check_existing_key(location, key)
    with pytest.raises(FileExistsError):
        protected_copy.write_checked(location, key, NAME, io.BytesIO(b"other data"))
    assert list(location.iterdir()) == [copy] and copy.read_bytes() == sealed
    with pytest.raises(ValueError):
        protected_copy.check_existing_key(location, os.urandom(32))
    with pytest.raises(ValueError):
        backup_format.check_stream(key, NAME.replace("12", "11"), io.BytesIO(sealed))
    copy.write_bytes(sealed[:-1])
    with pytest.raises(ValueError):
        protected_copy.check_existing_key(location, key)


def test_a_failed_readback_does_not_publish_or_leave_a_partial_copy(location, monkeypatch):
    monkeypatch.setattr(protected_copy, "check_stream", lambda *args: b"different")
    with pytest.raises(manage.Blocked, match="readback"):
        protected_copy.write_checked(location, os.urandom(32), NAME, io.BytesIO(b"sample"))
    assert not list(location.iterdir())


def test_the_decrypted_copy_goes_only_to_a_private_pipe_without_records_or_retained_copies(monkeypatch):
    calls = []
    monkeypatch.setattr(manage, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    packed = io.BytesIO(b"test contents")
    packed.seek(0, os.SEEK_END)
    protected_copy.test_packed(Path("/fictional"), NAME, packed)
    (args, kwargs), = calls
    assert "test-pipe" in args and NAME in args and kwargs["packed"].read() == b"test contents"
    assert "Environment=TMPDIR=/var/tmp" in args
    assert "PrivateTmp=yes" in args and "PrivateNetwork=yes" in args
    hidden, = [str(arg) for arg in args if str(arg).startswith("InaccessiblePaths=")]
    assert all(str(path) in hidden for path in (manage.DATA, manage.COPIES))
    assert "test contents" not in str(args)
    for bad in ("../" + NAME, NAME.replace(".tar", "-without-1.tar")):
        with pytest.raises(manage.Blocked):
            protected_copy.test_packed(Path("/fictional"), bad, packed)
    assert len(calls) == 1


class Bounded(io.BytesIO):
    """Fail if either direction switches back to reading the entire delivery."""

    def read(self, size=-1):
        assert 0 < size <= backup_format.BLOCK
        return super().read(size)


@pytest.mark.parametrize("size", [0, 1, backup_format.BLOCK, 3 * backup_format.BLOCK + 3])
def test_streaming_and_original_copies_are_interchangeable_in_both_directions(size, tmp_path):
    data, key = os.urandom(size), os.urandom(32)
    expected = hashlib.sha256(data).digest()
    sealed = Bounded()
    assert backup_format.seal_stream(key, NAME, Bounded(data), sealed) == expected
    assert host.unseal(key, NAME, sealed.getvalue()) == data
    assert backup_format.check_stream(key, NAME, sealed) == expected
    previous = Bounded(host.seal(key, NAME, data))
    with backup_format.verified_archive(key, NAME, previous, directory=tmp_path) as scratch:
        assert scratch.read() == data
    assert scratch.closed and not list(tmp_path.iterdir())


@pytest.mark.parametrize("change", ["short", "corrupt", "extra", "wrong-key", "renamed", "symlink"])
def test_retrieval_never_starts_a_consumer_or_leaves_plaintext_on_failure(location, monkeypatch, change):
    calls = []
    monkeypatch.setattr(manage, "private", lambda *args, **kwargs: calls.append(args))
    copies = location.parent / "copies"
    copies.mkdir(mode=0o700)
    monkeypatch.setattr(manage, "COPIES", copies)
    key = os.urandom(32)
    sealed = host.seal(key, NAME, os.urandom(backup_format.BLOCK + 7))
    file = location / (NAME + ".sealed")
    if change == "short":
        sealed = sealed[:10]
    elif change == "corrupt":
        sealed = sealed[:-1] + bytes([sealed[-1] ^ 1])
    elif change == "extra":
        sealed += b"x"
    elif change == "wrong-key":
        key = os.urandom(32)
    elif change == "renamed":
        file = location / file.name.replace("12", "11")
    file.write_bytes(sealed)
    if change == "symlink":
        file.symlink_to(file.rename(location / "backup"))
    with pytest.raises((ValueError, OSError)):
        protected_copy.verify(Path("/fictional"), file, key)
    assert not calls and not list(copies.iterdir())


def test_export_and_retrieval_use_only_the_same_checked_contents(location, monkeypatch):
    copies = location.parent / "copies"
    copies.mkdir(mode=0o700)
    original = copies / NAME
    data, key = os.urandom(2 * backup_format.BLOCK + 1), os.urandom(32)
    original.write_bytes(data)
    monkeypatch.setattr(manage, "COPIES", copies)
    monkeypatch.setattr(manage, "snapshot", lambda: NAME)
    checked = []

    def examine(*args, packed, **kwargs):
        assert packed.read() == data
        assert not os.fstat(packed.fileno()).st_mode & 0o077
        checked.append(packed)
        original.write_bytes(b"replaced by a different copy")

    monkeypatch.setattr(manage, "private", examine)
    protected_copy.export(Path("/fictional"), location, key)
    file, = location.iterdir()
    protected_copy.verify(Path("/fictional"), file, key)
    assert file.name == NAME + ".sealed" and host.unseal(key, NAME, file.read_bytes()) == data
    assert len(checked) == 2 and all(item.closed for item in checked)
    assert list(copies.iterdir()) == [original]


def test_unreadable_or_oversize_source_cannot_publish_an_export(location, monkeypatch):
    monkeypatch.setattr(manage, "COPIES", location.parent)
    monkeypatch.setattr(manage, "snapshot", lambda: NAME)
    monkeypatch.setattr(protected_copy, "MAX_ARCHIVE", 4)
    key = os.urandom(32)
    with pytest.raises(OSError):
        protected_copy.export(Path("/fictional"), location, key)
    (location.parent / NAME).write_bytes(b"larger")
    with pytest.raises(manage.Blocked, match="size limit"):
        protected_copy.export(Path("/fictional"), location, key)
    assert not list(location.iterdir())


def test_checker_gets_a_read_only_descriptor_starting_at_the_first_byte(tmp_path, monkeypatch):
    proc = tmp_path / "proc"
    (proc / "self/fd").mkdir(parents=True)
    monkeypatch.setattr(manage, "PROC", proc)
    with (tmp_path / "spool").open("w+b") as spool:
        spool.write(b"test\0archive")
        spool.flush()
        (proc / "self/fd" / str(spool.fileno())).symlink_to(tmp_path / "spool")

        def check(*args, stdin, **kwargs):
            assert stdin.read() == b"test\0archive"
            assert not stdin.writable()
            return SimpleNamespace(returncode=0)

        monkeypatch.setattr(manage.subprocess, "run", check)
        manage.run("systemd-run", packed=spool)
        assert spool.tell() == len(b"test\0archive")


def test_sealed_file_limit_is_checked_in_both_directions_before_delivery(monkeypatch, tmp_path):
    key, output = os.urandom(32), io.BytesIO()
    prior = host.seal(key, NAME, b"12345")
    monkeypatch.setattr(backup_format, "MAX_ARCHIVE", 4)
    with pytest.raises(ValueError):
        backup_format.seal_stream(key, NAME, io.BytesIO(b"12345"), output)
    assert not output.getvalue()
    with pytest.raises(ValueError), backup_format.verified_archive(key, NAME, io.BytesIO(prior), directory=tmp_path):
        pytest.fail("An oversized delivery reached the reader.")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fail", [False, True])
def test_test_pipe_removes_the_temporary_archive_even_on_failure(monkeypatch, tmp_path, fail):
    files = []

    def check(file, *, isolated):
        assert isolated and file.name == NAME and file.read_bytes() == b"test contents"
        assert not file.is_relative_to(backup.COPIES)
        files.append(file)
        if fail:
            raise SystemExit("incomplete")
        return 0

    monkeypatch.setattr(backup, "COPIES", tmp_path.resolve())
    monkeypatch.setattr(backup, "test", check)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"test contents")))
    permissions = os.umask(0o077)
    try:
        assert backup.main(["test-pipe", "../" + NAME]) == 64
        if fail:
            with pytest.raises(SystemExit, match="incomplete"):
                backup.main(["test-pipe", NAME])
        else:
            assert backup.main(["test-pipe", NAME]) == 0
    finally:
        os.umask(permissions)
    assert len(files) == 1 and not files[0].parent.exists() and not list(tmp_path.iterdir())
