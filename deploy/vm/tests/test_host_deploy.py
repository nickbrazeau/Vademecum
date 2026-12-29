"""A release is named after the commit it was built from, and only after that commit."""

import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import tarfile
from contextlib import closing
from types import SimpleNamespace

import pytest
from vademecum.db import COMMON_DATABASE_FILENAME

from deploy.vm.tests import stand_in
from deploy.vm.tests.stand_in import KIT
from scripts import host

founded, nothing_real, vm = stand_in.founded, stand_in.nothing_real, stand_in.vm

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


@pytest.mark.parametrize(("there", "steps"), [
    (None, ["npm ci --no-audit --no-fund", "npm run build"]),
    ("7.1.0", ["npm ci --no-audit --no-fund", "npm run build"]),
    ("7.2.0", ["npm run build"]),
], ids=["none, as in a new folder", "older ones", "the same"])
def test_the_desk_is_built_with_the_web_packages_that_this_version_names(vm, checkout, there, steps):
    web = checkout / "apps/web"
    named = {"": {}, "node_modules/vite": {"version": "7.2.0"}, "node_modules/for-linux": {"version": "1.0.0", "optional": True}}
    (web / "package-lock.json").write_text(json.dumps({"packages": named}))
    if there:
        (web / "node_modules").mkdir()
        (web / "node_modules/.package-lock.json").write_text(json.dumps({"packages": {"node_modules/vite": {"version": there}}}))
    vm.says["npm ci"] = ""
    assert host.main(["deploy", "--anyway"]) == 0
    assert [line for line in vm.ran if line.startswith("npm")] == steps


def test_new_versions_of_the_packages_reach_the_machine_with_the_commands_that_lock_prints(vm, checkout, monkeypatch, capsys):
    """The list that it writes belongs to a commit, and `deploy` takes only what is in one."""
    kit = checkout / "deploy/vm"
    kit.mkdir(parents=True)
    for name in ("requirements.txt", "vademecum.env"):
        shutil.copy(KIT / name, kit)
    git(checkout, "add", ".")
    git(checkout, "commit", "--quiet", "--message", "the packages")
    monkeypatch.setattr(host, "KIT", kit)
    monkeypatch.setattr(host, "wheels", lambda folder: [(folder / f"vademecum_{name}-1.whl").touch() for name in ("api", "mcp")])
    report = [{"metadata": {"name": "One", "version": "2.0"}, "download_info": {"url": url, "archive_info": {"hashes": {"sha256": "ab"}}}}
              for url in ("https://files.pythonhosted.org/one.whl", "file:///api.whl", "file:///mcp.whl")]
    vm.says |= {"pip freeze": "one==2.0", "--dry-run": json.dumps({"install": report}), "/root/lock": ""}

    assert host.main(["lock"]) == 0 and "one==2.0 --hash=sha256:ab\n" in (kit / "requirements.txt").read_text()
    commit, deploy = re.findall(r": ((?:git|\./scripts/host\.sh) .+)", capsys.readouterr().out)
    with pytest.raises(host.Stop, match="Nothing was built"):
        host.main(deploy.split()[1:])
    git(checkout, *shlex.split(commit)[1:])
    assert host.main(deploy.split()[1:]) == 0 and installed(vm).endswith(git(checkout, "rev-parse", "--short", "HEAD"))
    guide = (KIT.parents[1] / "docs/hosting.md").read_text()
    assert f"```sh\n./scripts/host.sh lock\n{commit}\n{deploy}\n```" in guide


def test_the_guide_updates_the_packages_that_the_tests_on_github_install():
    install = '-e "apps/api[dev,voices]" -e apps/mcp\n'
    assert all(install in (KIT.parents[1] / place).read_text() for place in (".github/workflows/ci.yml", "docs/hosting.md"))


@pytest.mark.parametrize(("page", "words"), [
    ("director-library.md", "terminology.tsv"), ("adr/0046-a-bundles-podcast-is-read-aloud-on-the-server.md", "medical_words.tsv")])
def test_who_changes_a_word_list_is_told_that_residents_get_it_with_a_release(page, words):
    """Both lists are part of the program. Without a release a corrected word goes on being said wrongly, and nobody knows why."""
    lines = (KIT.parents[1] / "docs" / page).read_text().splitlines()
    assert any(words in line and "`./scripts/host.sh deploy`" in line for line in lines)


def test_each_fact_about_this_mac_has_other_words_when_it_is_not_so(vm, monkeypatch):
    """Or `check` says of a new Mac, behind the word look, that Node is installed."""
    def facts(chip: str, free: int, programs: str | None, *said: str) -> list[tuple[bool, str]]:
        vm.says |= dict(zip(("fdesetup", "socketfilterfw", "pmset", "limactl --version"), said, strict=True))
        monkeypatch.setattr(host.os, "uname", lambda: SimpleNamespace(machine=chip))
        monkeypatch.setattr(host.shutil, "disk_usage", lambda _: SimpleNamespace(free=free))
        monkeypatch.setattr(host.shutil, "which", lambda _: programs)
        return host.facts()

    good = facts("arm64", host.NEEDED, "/stand-in", "FileVault is On.", "Firewall is enabled.", "AC Power:\n sleep 0", "limactl version 2.3.1")
    bad = facts("x86_64", host.NEEDED - 1, None, "FileVault is Off.", "Firewall is disabled.", "AC Power:\n sleep 1", "")
    assert [fine for fine, _ in good + bad] == [True] * 7 + [False] * 7
    assert not {text for _, text in good} & {text for _, text in bad}
    with pytest.raises(host.Stop) as reason:
        host.create("")
    assert "brew install lima" in str(reason.value) and "brew install node" in str(reason.value)
    assert "\nbrew install python@3.13 node lima\n" in (host.ROOT / "docs/hosting.md").read_text()


@pytest.mark.parametrize("state", ["Running", "Stopped"])
def test_the_check_still_requires_room_to_host_an_existing_machine(vm, monkeypatch, state):
    vm.state = state
    vm.says |= dict.fromkeys(("fdesetup", "socketfilterfw", "pmset", "limactl --version"), "")
    for free, ok in ((host.LOW - 1, False), (host.LOW, True)):
        monkeypatch.setattr(host.shutil, "disk_usage", lambda _, available=free: SimpleNamespace(free=available))
        fine, description = host.facts()[1]
        assert fine is ok and f"Keep at least {host.LOW // 1024**3} GB free" in description


def test_the_check_and_the_guide_name_the_free_disk_that_making_the_machine_takes(vm, monkeypatch):
    vm.says |= dict.fromkeys(("fdesetup", "socketfilterfw", "pmset", "limactl --version"), "")
    monkeypatch.setattr(host, "state", lambda: "")
    monkeypatch.setattr(host.shutil, "disk_usage", lambda _: SimpleNamespace(free=host.NEEDED - 1))
    needed, low = host.NEEDED // 1024**3, host.LOW // 1024**3
    assert host.facts()[1] == (False, f"{needed - 1} GB of disk is free. Making the machine takes {needed} GB, and it may grow to 20 GB.")
    assert f"- {needed} GB of free disk to make the machine, and {low} GB kept free after that." in (host.ROOT / "docs/hosting.md").read_text()
