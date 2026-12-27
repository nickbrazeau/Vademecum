"""A release is named after the commit it was built from, and only after that commit."""

import io
import os
import re
import shutil
import sqlite3
import subprocess
import tarfile
from contextlib import closing
from types import SimpleNamespace

import pytest
from vademecum.db import COMMON_DATABASE_FILENAME

from deploy.vm.tests.stand_in import founded, nothing_real, vm  # noqa: F401
from scripts import host

FILES = {"apps/api/src/one.py": "one", "apps/api/pyproject.toml": "", "apps/mcp/src/two.py": "two", "apps/mcp/pyproject.toml": "",
         host.BUILT: "built once", "scripts/voices.sh": "", ".gitignore": "apps/web/dist\n", "apps/web/dist/index.html": "the desk"}


def git(folder, *words: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *words], cwd=folder, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def checkout(vm, tmp_path, monkeypatch):
    """A small checkout with one commit, in place of this one."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    folder = tmp_path / "checkout"
    for name, text in FILES.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)
    git(folder, "init", "--quiet", "--initial-branch", "autumn")
    git(folder, "add", ".")
    git(folder, "commit", "--quiet", "--message", "first")
    monkeypatch.setattr(host, "ROOT", folder)
    vm.says |= {"npm run build": "", "pip wheel": "", "/root/release": ""}
    return folder


def installed(vm) -> str:
    """The name of the release that reached the machine."""
    with tarfile.open(fileobj=io.BytesIO(vm.sent[-1])) as pack:
        return pack.extractfile("./RELEASE").read().decode().strip()


def built(vm) -> list[str]:
    return [line for line in vm.ran if not line.startswith(("git", "limactl list"))]


def test_the_command_runs_the_code_of_its_own_folder(tmp_path):
    """Its virtual environment may have been made for another checkout."""
    python, script = tmp_path / "apps/api/.venv/bin/python", tmp_path / "scripts/host.sh"
    for file in (python, script):
        file.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\necho "$PYTHONPATH|$PWD|$*"\n')
    python.chmod(0o700)
    shutil.copy(host.ROOT / "scripts/host.sh", script)
    said = subprocess.run([script, "status"], check=True, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}).stdout
    code, folder, words = said.strip().split("|")
    assert code == f"{folder}/apps/api/src:{folder}/apps/mcp/src" and words == "-m scripts.host status"


def test_the_branch_and_the_commit_are_said_before_anything_is_built(vm, checkout, capsys):
    commit = git(checkout, "rev-parse", "--short", "HEAD")
    (checkout / host.BUILT).write_text("built anew, as every deploy does")
    assert host.main(["deploy"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"Installing the branch autumn at commit {commit}." and lines[1].startswith("Building the desk")
    assert re.fullmatch(rf"\d{{8}}T\d{{6}}Z-{commit}", installed(vm))


@pytest.mark.parametrize("change", ["changed", "new", "deleted", "staged"])
def test_a_folder_with_other_changes_is_installed_only_when_told_and_says_so(vm, checkout, capsys, change):
    file = checkout / ("apps/api/src/new.py" if change == "new" else "apps/api/src/one.py")
    file.unlink() if change == "deleted" else file.write_text("changed")
    if change == "staged":
        git(checkout, "add", ".")
    for command in ("deploy", "create"):
        with pytest.raises(host.Stop, match="Nothing was built") as reason:
            host.main([command])
        assert "apps/api/src/" in str(reason.value) and "--anyway" in str(reason.value)
    assert not built(vm) and "with changes that are in no commit" in capsys.readouterr().out
    assert host.main(["deploy", "--anyway"]) == 0
    assert installed(vm).endswith(f"-{git(checkout, 'rev-parse', '--short', 'HEAD')}-changed")


def test_a_folder_without_a_commit_has_no_name_to_give(vm, checkout):
    shutil.rmtree(checkout / ".git")
    with pytest.raises(host.Stop, match="No commit was found here"):
        host.main(["deploy"])
    assert not built(vm)
    assert host.main(["deploy", "--anyway"]) == 0 and installed(vm).endswith("-unknown-changed")


def test_an_older_folder_is_stopped_before_it_builds_or_sends_anything(vm, checkout):
    """The installation begins with the machine's own programs. An older folder's would stay there, and its release would not start."""
    with closing(sqlite3.connect(vm.data / COMMON_DATABASE_FILENAME)) as db, db:
        db.execute("INSERT INTO schema_migrations SELECT max(version) + 1, 'later', 'digest', '2027-01-01' FROM schema_migrations")
    with pytest.raises(host.Stop, match="The machine runs a newer version than this folder has") as reason:
        host.main(["deploy"])
    assert "Use the folder with the newer version" in str(reason.value)
    assert not [line for line in vm.ran if any(part in line for part in ("npm run", "pip wheel", "/root/release"))]


def test_a_machine_without_records_gets_its_first_release(vm, checkout):
    (vm.data / COMMON_DATABASE_FILENAME).unlink()
    assert host.main(["deploy"]) == 0 and installed(vm)


def test_making_the_machine_and_installing_a_release_start_no_watch(vm, checkout, monkeypatch):
    monkeypatch.setattr(host, "facts", lambda: [(True, "")] * 7)
    for command in ("create", "deploy"):
        assert host.main([command]) == 0
    assert not host.AGENT.exists() and not any("launchctl" in line for line in vm.ran)


def test_the_check_and_the_guide_name_the_free_disk_that_making_the_machine_takes(vm, monkeypatch):
    vm.says |= dict.fromkeys(("fdesetup", "socketfilterfw", "pmset", "limactl --version"), "")
    monkeypatch.setattr(host, "state", lambda: "")
    monkeypatch.setattr(host.shutil, "disk_usage", lambda _: SimpleNamespace(free=host.NEEDED - 1))
    needed, low = host.NEEDED // 1024**3, host.LOW // 1024**3
    assert host.facts()[1] == (False, f"{needed - 1} GB of disk is free. Making the machine takes {needed} GB, and it may grow to 20 GB.")
    assert f"- {needed} GB of free disk to make the machine, and {low} GB kept free after that." in (host.ROOT / "docs/hosting.md").read_text()
