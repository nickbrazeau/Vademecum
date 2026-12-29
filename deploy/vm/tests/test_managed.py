"""The managed installer is offline, site-neutral and separate from the director's Mac operator."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tarfile
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from deploy.managed import manage
from scripts import host, managed

KIT = host.ROOT / "deploy/managed"


def test_both_architectures_pin_exactly_the_versions_that_were_tested():
    arm, intel = (managed.requirements(host.ROOT, arch) for arch in ("aarch64", "x86_64"))
    assert {name: pin[0] for name, pin in arm.items()} == {name: pin[0] for name, pin in intel.items()}
    assert arm != intel and len(arm) > 40
    assert arm["fastapi"] == intel["fastapi"]
    assert arm["onnxruntime"][1] != intel["onnxruntime"][1]


@pytest.mark.parametrize("arch", managed.ARCHES)
def test_the_manual_debian_check_and_offline_installer_share_one_lock(tmp_path, arch):
    expected = managed.requirements(host.ROOT, arch)
    lock = tmp_path / "requirements.txt"
    lock.write_text(managed.lock_text(expected))
    assert managed.pins(lock) == expected


def test_a_different_version_in_an_architecture_lock_stops_the_build(tmp_path):
    for name in ("deploy/vm/requirements.txt", "deploy/managed/x86_64.txt"):
        (tmp_path / name).parent.mkdir(parents=True)
        (tmp_path / name).write_text((host.ROOT / name).read_text())
    file = tmp_path / "deploy/managed/x86_64.txt"
    file.write_text(file.read_text().replace("==", "==0.", 1))
    with pytest.raises(host.Stop, match="must match"):
        managed.requirements(tmp_path, "x86_64")


@pytest.mark.parametrize("arch", managed.ARCHES)
def test_an_extra_or_incomplete_cache_never_becomes_a_release(tmp_path, arch):
    cache = tmp_path / f"wheels-{arch}"
    cache.mkdir()
    (cache / "another-1-py3-none-any.whl").write_bytes(b"x")
    with pytest.raises(host.Stop, match="package lock"):
        managed.runtime(host.ROOT, tmp_path, arch, tmp_path)


def test_neither_site_files_nor_extra_voice_files_belong_in_an_archive(tmp_path):
    supplied, dest = tmp_path / "local", tmp_path / "dist"
    supplied.mkdir()
    for name in ("kokoro-v1.0.onnx", "directory.sqlite3", "custom.tsv"):
        (supplied / name).write_bytes(b"incorrect")
    with pytest.raises(host.Stop, match="voice file"):
        managed.voices(host.ROOT, dest, supplied)
    assert [item.name for item in dest.iterdir()] == ["kokoro-v1.0.onnx"]
    with pytest.raises(host.Stop, match="outside"):
        managed.build(host.ROOT / "output", managed.ARCHES, None, None)


@pytest.fixture
def bundle(tmp_path):
    content = tmp_path / "release"
    content.mkdir()
    for name in ("manage.py", "probe.py", "protected_copy.py", "scripts/backup_format.py", "OPERATIONS.md", "hosted-pilot.md",
                 "requirements.txt", "desk/index.html", "vademecum.env",
                 "deploy/vm/backup.py", "deploy/vm/library.py"):
        (content / name).parent.mkdir(parents=True, exist_ok=True)
        (content / name).write_text("test")
    archive = managed.pack(content, tmp_path, "a" * 40, "x86_64", "20261229T000001Z")
    assert archive.with_name(archive.name + ".sha256").read_text().split()[0] == manage.file_digest(archive)
    with tarfile.open(archive) as packed:
        assert all(item.uid == 0 and not item.mode & 0o022 for item in packed)
        packed.extractall(tmp_path / "new", filter="data")
    return next((tmp_path / "new").iterdir())


@pytest.mark.parametrize("damage", ["added", "missing", "changed", "link", "bad name", "manifest"])
def test_the_unpack_check_rejects_a_changed_release_or_unexpected_file(bundle, damage):
    assert manage.manifest(bundle)["architecture"] == "x86_64"
    page = bundle / "desk/index.html"
    if damage == "added":
        (bundle / "extra.sqlite3").touch()
    elif damage == "missing":
        page.unlink()
    elif damage == "changed":
        page.write_text("changed")
    elif damage == "link":
        page.unlink()
        page.symlink_to(bundle / "manage.py")
    elif damage == "bad name":
        manifest = bundle / "manifest.json"
        manifest.write_text(manifest.read_text().replace("20261229T000001Z", "../20261229T000001Z"))
    else:
        (bundle / "manifest.json").write_text("[]")
    with pytest.raises(manage.Blocked, match="incomplete or changed"):
        manage.manifest(bundle)


def test_the_managed_units_keep_confinement_and_never_bind_a_network_interface(tmp_path):
    units = tmp_path / "units"
    units.mkdir()
    for name in (*managed.COMMON, "confined.conf"):
        shutil.copy(host.KIT / name, units)
    for name in managed.MANAGED:
        shutil.copy(KIT / name, units)
    manage.prepare_units(tmp_path)
    assert set(manage.UNITS) == {file.name for file in units.glob("vademecum-*")}
    for name in (manage.API, manage.GATEWAY, manage.ENTRY, manage.BACKUP):
        unit = (units / name).read_text()
        assert (host.KIT / "confined.conf").read_text() in unit and "PrivateNetwork=yes" in unit
        if name != manage.BACKUP:
            assert "JoinsNamespaceOf=vademecum-network.service" in unit
        else:
            assert "/opt/vademecum/current/deploy/vm/backup.py make" in unit
    assert [line for line in (units / manage.SOCKET).read_text().splitlines() if line.startswith("Listen")] == [
        "ListenStream=127.0.0.1:8766"]
    assert "InaccessiblePaths=/var/lib/vademecum /var/backups/vademecum" in (units / manage.ENTRY).read_text()
    assert "InaccessiblePaths=/var/backups/vademecum" in (units / manage.API).read_text()
    assert "TemporaryFileSystem=/var/lib/vademecum:ro" in (units / manage.GATEWAY).read_text()


@pytest.mark.parametrize("extra", [
    "VADEMECUM_HOST=0.0.0.0", "VADEMECUM_MCP_LISTEN_ALL=true", "VADEMECUM_DATA_DIR=/tmp/test",
    "VADEMECUM_MODEL_PROVIDER=codex", "VADEMECUM_PILOT_ENABLED=false", "ANOTHER_SETTING=value", "VADEMECUM_PORT=8080",
])
def test_site_settings_cannot_change_the_storage_or_network_profile(tmp_path, extra):
    base = host.KIT / "vademecum.env"
    changes = tmp_path / "settings"
    changes.write_text(base.read_text() + "\n" + extra + "\n")
    with pytest.raises(manage.Blocked):
        manage.configuration(base, changes)
    changes.write_text(base.read_text().replace(host.LOCAL, "https://learning.example.org") + "\nVADEMECUM_SUPPORT_CONTACT=Office\n")
    manage.configuration(base, changes)


def test_runtime_install_never_contacts_a_repository_or_uses_a_source_package(tmp_path, monkeypatch):
    commands = []
    monkeypatch.setattr(manage, "run", lambda *args, **options: commands.append(args))
    (tmp_path / "venv/lib/python3.13/site-packages/espeakng_loader/espeak-ng-data").mkdir(parents=True)
    (tmp_path / "voices").mkdir()
    manage.install_runtime(tmp_path)
    assert all("--no-index" in command for command in commands if "install" in command)
    assert "--require-hashes" in commands[1] and "--only-binary=:all:" in commands[1]
    assert commands[-1][-1] == "check" and manage.SAFE_ENV["PIP_NO_INDEX"] == "1"


def test_check_and_rehearsal_have_no_route_to_live_records_or_any_network(monkeypatch):
    calls = []
    monkeypatch.setattr(manage, "run", lambda *a, **kwargs: calls.append(a))
    manage.private("/bin/true")
    manage.private("/bin/true", backup=True)
    for index, call in enumerate(calls):
        assert "PrivateNetwork=yes" in call and "IPAddressDeny=any" in call and "NoNewPrivileges=yes" in call
        hidden, = [word for word in call if str(word).startswith("InaccessiblePaths=")]
        assert str(manage.DATA) in hidden
        assert (str(manage.COPIES) in hidden) == (index == 0)


@pytest.mark.parametrize("failure", [
    "none", "root", "extra group", "wrong account", "privileges", "capability", "unknown", "network", "other interface",
    "gateway data", "entry data", "api copies", "gateway copies", "anchor copies", "entry copies",
])
def test_isolation_checks_live_processes_and_their_file_views(tmp_path, monkeypatch, failure):
    proc, data, copies = (tmp_path / name for name in ("proc", "records", "copies"))
    (data / "mcp").mkdir(parents=True)
    copies.mkdir()
    (proc / "self/ns").mkdir(parents=True)
    (proc / "self/ns/net").touch()
    private = proc / "private"
    private.touch()
    for key, path in (("PROC", proc), ("DATA", data), ("COPIES", copies)):
        monkeypatch.setattr(manage, key, path)
    monkeypatch.setattr(manage, "account", lambda: SimpleNamespace(pw_uid=42, pw_gid=43))
    units = {"api": manage.API, "gateway": manage.GATEWAY, "anchor": manage.NETWORK, "entry": manage.ENTRY}
    monkeypatch.setattr(manage, "service_pid", lambda name: list(units.values()).index(name) + 10)
    for role, unit in units.items():
        process = proc / str(manage.service_pid(unit))
        (process / "ns").mkdir(parents=True)
        (process / "ns/net").hardlink_to(proc / "self/ns/net" if failure == "network" else private)
        (process / "net").mkdir()
        (process / "net/dev").write_text("lo: 0\n" + ("eth0: 0\n" if failure == "other interface" else ""))
        status = "Uid: 42 42 42 42\nGid: 43 43 43 43\nGroups: 43\nNoNewPrivs: 1\nCapEff: 0000\n"
        if role == "entry" and failure == "root":
            status = status.replace("Uid: 42", "Uid: 0")
        if role == "api":
            status = {
                "extra group": status.replace("Groups: 43", "Groups: 43 48"),
                "wrong account": status.replace("42", "55"),
                "privileges": status.replace("Privs: 1", "Privs: 0"),
                "capability": status.replace("0000", "0001"),
                "unknown": "",
            }.get(failure, status)
        (process / "status").write_text(status)
        root = process / "root" / tmp_path.relative_to("/")
        root.mkdir(parents=True)
        if failure == f"{role} copies":
            (root / "copies").symlink_to(copies)
        else:
            (root / "copies").mkdir()
        if role == "api" or failure == f"{role} data":
            (root / "records").symlink_to(data)
        else:
            (root / "records").mkdir()
            if role == "gateway":
                (root / "records/mcp").symlink_to(data / "mcp")
    assert manage.isolated() is (failure == "none")


@pytest.mark.parametrize("failure", ["stop", "snapshot", "test", "switch", "start", "none"])
def test_upgrades_check_a_quiescent_copy_and_roll_back_without_restoring(monkeypatch, tmp_path, failure):
    old, new = tmp_path / "old", tmp_path / "new"
    selected, calls = [old], []

    def step(name, result=None):
        calls.append(name)
        if name == failure and calls.count(name) == 1:
            raise manage.Blocked("test")
        return result

    def switch(folder):
        selected[0] = folder
        step("switch")

    monkeypatch.setattr(manage, "active_release", lambda: selected[0])
    monkeypatch.setattr(manage, "healthy", lambda: True)
    monkeypatch.setattr(manage, "isolated", lambda: True)
    monkeypatch.setattr(manage, "staged", lambda folder: step("staged"))
    monkeypatch.setattr(manage, "stop", lambda: step("stop"))
    monkeypatch.setattr(manage, "start", lambda: step("start"))
    monkeypatch.setattr(manage, "snapshot", lambda: step("snapshot", "now"))
    monkeypatch.setattr(manage, "test_copy", lambda folder, name: step("test"))
    monkeypatch.setattr(manage, "switch", switch)
    if failure == "none":
        manage.activate(new)
        assert selected[0] == new and calls == ["staged", "stop", "snapshot", "test", "switch", "start"]
    else:
        with pytest.raises(manage.Blocked, match="previous release is serving again"):
            manage.activate(new)
        assert selected[0] == old and calls[-1] == "start"
        if failure in ("snapshot", "test"):
            assert "switch" not in calls


def test_an_existing_installation_on_the_mac_cannot_be_adopted(monkeypatch, tmp_path):
    for name in ("RELEASES", "DATA", "COPIES", "SETTINGS", "SYSTEM"):
        monkeypatch.setattr(manage, name, tmp_path.resolve() / name.lower())
    monkeypatch.setattr(manage, "HOME", tmp_path.resolve())
    (tmp_path / "bin").mkdir()
    with pytest.raises(manage.Blocked, match="another installation"):
        manage.paths()


def test_selected_but_stopped_release_can_be_retried_without_reinitializing(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(manage, "active_release", lambda: tmp_path)
    monkeypatch.setattr(manage, "staged", lambda folder: calls.append("checked"))
    monkeypatch.setattr(manage, "healthy", lambda: False)
    monkeypatch.setattr(manage, "switch", lambda folder: calls.append("linked"))
    monkeypatch.setattr(manage, "start", lambda: calls.append("started"))
    monkeypatch.setattr(manage, "initialize", lambda: pytest.fail("cannot initialize twice"))
    manage.activate(tmp_path)
    assert calls == ["checked", "linked", "started"]


def test_a_snapshot_started_before_the_switch_is_never_the_final_copy(monkeypatch):
    def busy(*args, **kwargs):
        assert args[1] == "show"
        return SimpleNamespace(stdout="activating")

    monkeypatch.setattr(manage, "run", busy)
    with pytest.raises(manage.Blocked, match="already in progress"):
        manage.snapshot()


def test_a_shared_or_privileged_service_group_cannot_be_used(monkeypatch):
    user = SimpleNamespace(pw_uid=42, pw_gid=42, pw_shell="/sbin/nologin")
    group = SimpleNamespace(gr_name=manage.OPERATOR, gr_mem=[])
    monkeypatch.setattr(manage.pwd, "getpwnam", lambda _: user)
    monkeypatch.setattr(manage.grp, "getgrgid", lambda _: group)
    monkeypatch.setattr(os, "getgrouplist", lambda *args: [42])
    assert manage.account() is user
    group.gr_mem.append("other-user")
    with pytest.raises(manage.Blocked):
        manage.account()
    group.gr_mem.clear()
    group.gr_name = "other"
    with pytest.raises(manage.Blocked):
        manage.account()


def test_machine_readable_status_contains_no_process_output(monkeypatch, capsys):
    monkeypatch.setattr(manage, "active_release", lambda: None)
    monkeypatch.setattr(manage, "capacity", lambda _: 4 * manage.GIB)
    monkeypatch.setattr(manage, "run", lambda *a, **kw: SimpleNamespace(returncode=1, stdout="a private value"))
    assert manage.status(True) == 1
    line = capsys.readouterr().out
    assert "private value" not in line and not json.loads(line)["ok"]


def test_minimal_linux_without_a_working_service_bus_explains_the_prerequisite(monkeypatch):
    def unavailable(*args, **kwargs):
        raise manage.Blocked("private diagnostic")

    monkeypatch.setattr(manage, "private", unavailable)
    with pytest.raises(manage.Blocked, match="D-Bus") as reason:
        manage.check_sandbox()
    assert "private diagnostic" not in str(reason.value)


def test_timeout_never_echoes_a_service_message(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("private command", 1, stderr="private output")
    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(manage.Blocked) as reason:
        manage.run("systemctl", "status")
    assert "private" not in str(reason.value)


@pytest.mark.parametrize("change", ["unit", "program", "permissions", "extra", "symlink", "missing"])
def test_checked_release_must_still_match_at_activation(tmp_path, monkeypatch, change):
    monkeypatch.setattr(manage, "owned", lambda item: not item.is_symlink() and not item.stat().st_mode & 0o022)
    root = tmp_path / "candidate"
    root.mkdir(mode=0o755)
    for name in ("manifest.json", "units/example.service", "venv/program"):
        (root / name).parent.mkdir(exist_ok=True)
        (root / name).write_text(name)
    seal = root / ".staged"
    seal.write_text(manage.file_digest(root / "manifest.json") + " " + manage.installed_digest(root))
    manage.staged(root, source=root)
    if change == "unit":
        (root / "units/example.service").write_text("other")
    elif change == "program":
        (root / "venv/program").write_text("other")
    elif change == "permissions":
        (root / "venv").chmod(0o777)
    elif change == "extra":
        (root / "extra").touch()
    elif change == "symlink":
        (root / "link").symlink_to(root / "venv")
    else:
        (root / "units/example.service").unlink()
    with pytest.raises(manage.Blocked):
        manage.staged(root, source=root)


def named_copy(folder, days=0, suffix=""):
    made = datetime.now(UTC) + timedelta(days=days)
    copy = folder / f"vademecum-{made:%Y%m%dT%H%M%SZ}{suffix}.tar.gz"
    copy.write_bytes(b"synthetic")
    return copy


def test_status_does_not_mistake_a_retouched_empty_future_or_linked_file_for_a_fresh_copy(tmp_path):
    assert manage.copy_age(None) is None
    assert manage.copy_age(named_copy(tmp_path, -3)) >= 72 * 3600
    assert manage.copy_age(named_copy(tmp_path, 1)) is None
    copy = named_copy(tmp_path)
    assert 0 <= manage.copy_age(copy) < 10
    os.utime(copy, (0, 0))
    assert manage.copy_age(copy) > 48 * 3600
    copy.write_bytes(b"")
    assert manage.copy_age(copy) is None
    copy.unlink()
    copy.symlink_to(named_copy(tmp_path, -1))
    assert manage.copy_age(copy) is None


@pytest.mark.parametrize("failure", ["boot", "timer", "disabled", "unrelated", "elapsed", "unknown", "partial",
                                     "storage", "health", "none"])
def test_status_requires_boot_and_schedule_even_after_a_manual_backup(monkeypatch, tmp_path, failure):
    timer = "it-managed.timer"
    monkeypatch.setattr(manage, "COPIES", tmp_path)
    monkeypatch.setattr(manage, "active_release", lambda: tmp_path)
    monkeypatch.setattr(manage, "paths", lambda: None)
    monkeypatch.setattr(manage, "configuration", lambda *args: None)
    monkeypatch.setattr(manage, "healthy", lambda: failure != "health")
    monkeypatch.setattr(manage, "isolated", lambda: True)
    monkeypatch.setattr(manage, "capacity", lambda path: 4 * manage.GIB)
    named_copy(tmp_path, suffix="-without-1" if failure == "partial" else "")

    def system(*args, **kwargs):
        if args[0] == "systemd-run":
            text = "1" if failure == "storage" else "0"
        elif args[1] == "is-enabled":
            bad = (args[2] == timer and failure == "disabled") or (args[2] == manage.API and failure == "boot")
            text = "linked" if bad else "enabled"
        elif args[1] == "is-active":
            text = "inactive" if args[2] == timer and failure == "timer" else "active"
        elif args[1] == "show" and args[-1] == timer:
            assert "--property=Unit,SubState" in args
            job = "apt-daily.service" if failure == "unrelated" else manage.BACKUP
            state = "elapsed" if failure == "elapsed" else "waiting"
            return SimpleNamespace(returncode=int(failure == "unknown"), stdout=f"SubState={state}\nUnit={job}\n")
        else:
            text = "success"
        return SimpleNamespace(returncode=0, stdout=text)

    monkeypatch.setattr(manage, "run", system)
    report = manage.readiness(timer)
    assert report["ok"] is (failure == "none")
    if failure in {"timer", "disabled", "unrelated", "elapsed", "unknown"}:
        assert report["checks"]["recent_complete_copy"] and not report["checks"]["backup_schedule"]
    with pytest.raises(manage.Blocked):
        manage.readiness("--anything.timer")


def test_schedule_can_be_running_the_backup_during_the_status_check(monkeypatch):
    response = SimpleNamespace(returncode=0, stdout=f"Unit={manage.BACKUP}\nSubState=running\n")
    monkeypatch.setattr(manage, "run", lambda *args, **kwargs: response)
    assert manage.schedules_backup(manage.TIMER)
