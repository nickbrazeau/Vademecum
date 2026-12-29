"""Disposable, local-only recovery checks for the two release architectures."""

import io
import os
import sys
from base64 import b64encode
from pathlib import Path
from types import SimpleNamespace

import pytest

from deploy.managed import manage, protected_copy
from deploy.vm import backup
from scripts import host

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
    protected_copy.write_checked(location, key, NAME, data)
    copy, = location.iterdir()
    assert copy.name == NAME + ".sealed" and not copy.stat().st_mode & 0o077
    sealed = copy.read_bytes()
    assert data not in sealed and host.unseal(key, NAME, sealed) == data
    protected_copy.check_existing_key(location, key)
    with pytest.raises(FileExistsError):
        protected_copy.write_checked(location, key, NAME, b"other data")
    assert list(location.iterdir()) == [copy] and copy.read_bytes() == sealed
    with pytest.raises(ValueError):
        protected_copy.check_existing_key(location, os.urandom(32))
    with pytest.raises(ValueError):
        protected_copy.unseal(key, NAME.replace("12", "11"), sealed)
    copy.write_bytes(sealed[:-1])
    with pytest.raises(ValueError):
        protected_copy.check_existing_key(location, key)


def test_a_failed_readback_does_not_publish_or_leave_a_partial_copy(location, monkeypatch):
    monkeypatch.setattr(protected_copy, "unseal", lambda *args: b"different")
    with pytest.raises(manage.Blocked, match="readback"):
        protected_copy.write_checked(location, os.urandom(32), NAME, b"sample")
    assert not list(location.iterdir())


def test_the_decrypted_copy_goes_only_to_a_private_pipe_without_records_or_retained_copies(monkeypatch):
    calls = []
    monkeypatch.setattr(manage, "run", lambda *args, **kwargs: calls.append((args, kwargs)))
    protected_copy.test_packed(Path("/fictional"), NAME, b"test contents")
    (args, kwargs), = calls
    assert "test-pipe" in args and NAME in args and kwargs["packed"] == b"test contents"
    assert "PrivateTmp=yes" in args and "PrivateNetwork=yes" in args
    hidden, = [str(arg) for arg in args if str(arg).startswith("InaccessiblePaths=")]
    assert all(str(path) in hidden for path in (manage.DATA, manage.COPIES))
    assert "test contents" not in str(args)
    for bad in ("../" + NAME, NAME.replace(".tar", "-without-1.tar")):
        with pytest.raises(manage.Blocked):
            protected_copy.test_packed(Path("/fictional"), bad, b"test contents")
    assert len(calls) == 1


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
