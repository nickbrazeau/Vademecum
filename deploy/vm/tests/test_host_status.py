"""What needs the operator is said, once for each fault, with the command that helps. The watch says it when it changes."""

import json
import plistlib
import signal
import subprocess

import pytest

from deploy.vm import library as transfer
from deploy.vm.tests.stand_in import founded, nothing_real, stamp, vm  # noqa: F401
from scripts import host

PUBLIC = "https://study.example.ts.net"


def sealed(**shift) -> None:
    host.BACKUPS.mkdir(parents=True, exist_ok=True)
    (host.BACKUPS / f"vademecum-{stamp(**shift)}.tar.gz.sealed").write_bytes(b"sealed")


@pytest.fixture
def healthy(vm):
    """A hosted copy that needs nobody: public, with last night's copy in the machine and this week's on the Mac."""
    vm.settings.write_text(vm.settings.read_text().replace(host.LOCAL, PUBLIC))
    vm.copy(hours=-9)
    sealed(days=-3)
    return vm


def older(vm, folder, pattern: str, **shift) -> None:
    file, = folder.glob(pattern)
    file.rename(folder / f"vademecum-{stamp(**shift)}.tar.gz{file.suffix if file.suffix == '.sealed' else ''}")


def look(capsys) -> list[str]:
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith("LOOK")]


# --- status -----------------------------------------------------------------------------------


def test_a_healthy_copy_needs_nobody(healthy, capsys):
    assert host.main(["status"]) == 0
    said = capsys.readouterr().out
    assert "LOOK" not in said and "Library              0 sources" in said and f"{PUBLIC}  answers from outside" in said
    assert "Watch                off" in said


FAULTS = {
    "stopped": (lambda vm: setattr(vm, "state", "Stopped"), "The hosted machine is not running", "start"),
    "stuck": (lambda vm: setattr(vm, "stuck", True), "The hosted machine is on but does not answer", "stop"),
    "console closed": (lambda vm: vm.fails.add("sudo true"), "The hosted machine is on but does not answer", "stop"),
    "not installed": (lambda vm: vm.says.update({"current/RELEASE": ""}), "Vademecum is not installed", "create"),
    "no records": (lambda vm: vm.active.remove("vademecum-api"), "Records and library: not running", "start"),
    "no desk": (lambda vm: vm.active.remove("vademecum-gateway"), "Desk and assistant: not running", "start"),
    "no answer": (lambda vm: vm.fails.add("curl --silent"), "The public address does not answer", "tunnel"),
    "no nightly copy": (lambda vm: older(vm, vm.copies, "*.tar.gz", hours=-49), "no copy from the last two days", "backup"),
    "no copy in the machine": (lambda vm: [file.unlink() for file in vm.copies.iterdir()], "no copy from the last two days", "backup"),
    "no weekly copy": (lambda vm: older(vm, host.BACKUPS, "*.sealed", days=-9), "This Mac has no copy from the last eight days", "backup"),
    "no copy here": (lambda vm: [file.unlink() for file in host.BACKUPS.iterdir()], "This Mac has no copy from the last eight days", "backup"),
    "full machine": (lambda vm: vm.says.update({"df -B1": f"Avail\n{2 * 1024**3 - 1}"}), "The machine's own disk is nearly full", "stop"),
    "library left": (lambda vm: (vm.data / transfer.BEFORE.name).touch(), "left the previous library behind", None),
    "old release": (lambda vm: vm.says.update({"current/RELEASE": f"{stamp(days=-61)}-abc1234"}), "more than 60 days old", "lock"),
    "cut-off restore": (lambda vm: (vm.data / ".restored").touch(), "A restore is not finished", "start"),
    "blocked traffic": (lambda vm: vm.says.update({"journalctl -k": "4"}), "tried to reach the internet 4 times", "offline"),
}


@pytest.mark.parametrize("fault", FAULTS)
def test_every_fault_gets_one_line_with_the_command_that_helps(healthy, capsys, fault):
    spoil, what, command = FAULTS[fault]
    spoil(healthy)
    assert host.main(["status"]) == 1
    line, = look(capsys)
    assert what in line and (f"./scripts/host.sh {command}" if command else "journalctl -u 'vademecum-library-*'") in line


def test_a_full_mac_is_a_fault_of_the_hosted_copy_too(healthy, capsys, monkeypatch):
    monkeypatch.setattr(host.shutil, "disk_usage", lambda _: type("", (), {"free": host.LOW - 1}))
    assert host.main(["status"]) == 1
    line, = look(capsys)
    assert "This Mac's disk is nearly full" in line


def test_the_address_is_asked_twice_before_anything_is_said(healthy, capsys, monkeypatch):
    healthy.fails.add("curl --silent")
    assert host.main(["status"]) == 1
    asked = [line for line in healthy.ran if line.startswith(("curl --silent", "sleep"))]
    assert len(asked) == 3 and asked[1].startswith("sleep")
    lost = iter([False, True])
    monkeypatch.setattr(host, "reachable", lambda _: next(lost))
    capsys.readouterr()
    assert host.main(["status"]) == 0 and not look(capsys)


def test_a_library_change_that_is_at_work_is_no_fault(healthy, capsys):
    healthy.says["list-units"] = "vademecum-library-1f.service loaded activating start"
    healthy.active.clear()
    (healthy.data / transfer.BEFORE.name).touch()
    assert host.main(["status"]) == 0
    assert "change in progress. Let it finish" in capsys.readouterr().out


def test_without_a_machine_or_an_address_nothing_is_wrong(vm, capsys):
    vm.state = ""
    assert host.main(["status"]) == 0 and "not made yet" in capsys.readouterr().out
    vm.state = "Running"
    vm.copy()
    sealed()
    vm.fails.add("curl --silent")
    assert host.main(["status"]) == 0 and "none. Only this Mac can reach it" in capsys.readouterr().out


# --- the watch --------------------------------------------------------------------------------


def notices(vm) -> list[str]:
    """What appeared on the Mac since this was last asked."""
    shown = [line.partition("end run ")[2] for line in vm.ran if line.startswith("osascript")]
    vm.ran.clear()
    return shown


def test_only_the_watch_command_installs_it_and_off_takes_it_away(healthy, capsys):
    assert host.main(["watch", "--on"]) == 0
    agent = plistlib.loads(host.AGENT.read_bytes())
    assert agent["StartInterval"] == 900 and agent["Label"] == host.AGENT.stem and agent["ProgramArguments"][4] == str(host.ROOT)
    assert [line.split()[1] for line in healthy.ran if line.startswith("launchctl")] == ["bootout", "bootstrap"]
    assert notices(healthy) == ["The watch is on. Warnings about the hosted copy appear like this."]
    assert "A notice should have appeared" in capsys.readouterr().out
    assert host.main(["status"]) == 0 and "Watch                on, last ran never" in capsys.readouterr().out
    healthy.ran.clear()
    assert host.main(["watch", "--off"]) == 0
    assert not host.AGENT.exists() and [line.split()[1] for line in healthy.ran if line.startswith("launchctl")] == ["bootout"]
    assert host.main(["watch", "--off"]) == 0                # Off already.


def test_a_watch_that_macos_does_not_accept_is_told(healthy):
    healthy.fails.add("launchctl bootstrap")
    with pytest.raises(host.Stop, match="macOS did not accept the watch"):
        host.main(["watch", "--on"])


def test_a_notice_appears_when_the_warnings_change_and_not_each_time(healthy):
    assert host.main(["watch", "--now"]) == 0
    assert not notices(healthy) and host.last_round()["look"] == []
    healthy.fails.add("curl --silent")
    host.main(["watch", "--now"])
    assert "sleep 60" in healthy.ran                          # It may only be a restart, so it looks again first.
    assert notices(healthy) == ["The public address does not answer. If this Mac is online, run ./scripts/host.sh tunnel"]
    host.main(["watch", "--now"])
    assert not notices(healthy)
    healthy.says["current/RELEASE"] = f"{stamp(days=-61)}-abc1234"         # What is new comes first, whatever was there before.
    host.main(["watch", "--now"])
    notice, = notices(healthy)
    assert notice.startswith("This release is more than 60 days old") and notice.endswith("And 1 more: ./scripts/host.sh status")
    healthy.fails.clear()
    host.main(["watch", "--now"])
    assert notices(healthy) == ["Part of what was wrong with the hosted copy is over, 1 left. Run ./scripts/host.sh status"]
    healthy.says["current/RELEASE"] = f"{stamp()}-abc1234"
    host.main(["watch", "--now"])
    assert notices(healthy) == ["Everything about the hosted copy is as it should be again."]
    assert host.last_round()["look"] == [] and host.last_round()["at"]


def test_a_fault_that_is_gone_a_minute_later_is_not_told(healthy, monkeypatch):
    looks = iter([{"vademecum-api": "Records and library: not running."}, {}])
    monkeypatch.setattr(host, "survey", lambda _: next(looks))
    host.main(["watch", "--now"])
    assert not notices(healthy) and host.last_round()["look"] == []


def test_the_watch_makes_the_weekly_copy_but_never_the_first(healthy, nothing_real):
    for file in host.BACKUPS.glob("*.sealed"):
        file.unlink()
    host.main(["watch", "--now"])
    assert not nothing_real and not list(host.BACKUPS.glob("*.sealed"))      # It would make the key, and nobody would read that.
    assert "This Mac has no copy" in notices(healthy)[0]
    assert host.main(["backup"]) == 0
    first, = host.BACKUPS.glob("*.sealed")
    host.main(["watch", "--now"])
    assert list(host.BACKUPS.glob("*.sealed")) == [first]     # This week's is there.
    assert notices(healthy) == ["Everything about the hosted copy is as it should be again."]
    first.rename(host.BACKUPS / f"vademecum-{stamp(days=-8)}.tar.gz.sealed")
    host.main(["watch", "--now"])
    assert len(list(host.BACKUPS.glob("*.sealed"))) == 2 and not notices(healthy)


def test_a_weekly_copy_that_fails_is_told(healthy, nothing_real):
    older(healthy, host.BACKUPS, "*.sealed", days=-8)
    host.main(["watch", "--now"])                             # There is no key in this Keychain.
    notice, = notices(healthy)
    assert notice.startswith("The weekly copy did not work: The key to the copies made so far is not in this Mac's Keychain")
    assert not nothing_real                                   # And none was made.


def test_a_machine_that_is_stopped_or_stuck_gets_no_weekly_copy_and_one_notice(healthy):
    older(healthy, host.BACKUPS, "*.sealed", days=-8)
    healthy.state = "Stopped"
    host.main(["watch", "--now"])
    assert notices(healthy) == ["The hosted machine is not running, so nobody can use the desk. Run ./scripts/host.sh start"]
    healthy.state, healthy.stuck = "Running", True
    host.main(["watch", "--now"])
    assert notices(healthy) == ["The hosted machine is on but does not answer. Run ./scripts/host.sh stop, then ./scripts/host.sh start"]


def test_the_watch_holds_off_while_another_command_or_a_library_change_is_at_work(healthy, monkeypatch):
    monkeypatch.setattr(host, "survey", lambda _: pytest.fail("it must not look now"))
    with host.alone():
        assert host.main(["watch", "--now"]) == 0
    healthy.says["list-units"] = "vademecum-library-1f.service loaded activating start"
    assert host.main(["watch", "--now"]) == 0
    assert not notices(healthy) and host.last_round() == {"at": "", "look": []}


@pytest.mark.parametrize("command", ["restore FILE", "library", "deploy", "create", "backup", "remove reader", "tunnel", "start"])
def test_whatever_moves_records_or_the_release_keeps_the_watch_away(healthy, monkeypatch, command):
    def busy(_):
        with host.alone(wait=False) as free:
            assert not free
        return 0

    monkeypatch.setattr(host, "act", busy)
    assert host.main(command.split()) == 0


def test_a_round_that_fails_or_hangs_is_told_once(healthy, monkeypatch):
    monkeypatch.setattr(host, "survey", lambda _: 1 / 0)
    for _ in range(2):
        host.main(["watch", "--now"])
    assert notices(healthy) == ["The watch could not finish its round. division by zero"]
    monkeypatch.setattr(host, "last_round", lambda: {"at": "", "look": []})
    monkeypatch.setattr(host, "survey", lambda _: signal.raise_signal(signal.SIGALRM))        # As after twenty minutes.
    host.main(["watch", "--now"])
    assert "did not answer for 20 minutes" in notices(healthy)[0]


def test_a_weekly_copy_that_hangs_ends_and_so_do_the_checks_after_it(healthy, monkeypatch):
    older(healthy, host.BACKUPS, "*.sealed", days=-8)
    monkeypatch.setattr(host, "backup", lambda: signal.raise_signal(signal.SIGALRM))
    left = []
    monkeypatch.setattr(host, "survey", lambda _: left.append(signal.getitimer(signal.ITIMER_REAL)) or {})
    host.main(["watch", "--now"])
    notice, = notices(healthy)
    assert notice.startswith("The weekly copy did not work: The hosted machine did not answer for 20 minutes")
    assert left[0][1] == 60 and signal.getitimer(signal.ITIMER_REAL) == (0, 0)      # It would ring again, and rings no more.


def test_status_says_when_the_watch_does_not_work(healthy, capsys, monkeypatch, tmp_path):
    host.main(["watch", "--on"])
    host.main(["watch", "--now"])
    capsys.readouterr()
    assert host.main(["status"]) == 0 and f"on, last ran {host.last_round()['at']}" in capsys.readouterr().out
    healthy.fails.add("launchctl print")
    assert host.main(["status"]) == 1 and "macOS does not run it. Run ./scripts/host.sh watch --on" in look(capsys)[0]
    healthy.fails.clear()
    moved = tmp_path / "the old place"
    monkeypatch.setattr(host, "ROOT", moved)
    host.main(["watch", "--on"])
    capsys.readouterr()
    assert host.main(["status"]) == 1 and f"a folder that is gone: {moved}. Run ./scripts/host.sh watch --on" in look(capsys)[0]


def test_the_watch_tells_once_that_its_folder_is_gone(healthy, tmp_path):
    folder, tools, said = tmp_path / "Vademecum of mine", tmp_path / "tools", tmp_path / "said"
    host.main(["watch", "--on"])
    step = plistlib.loads(host.AGENT.read_bytes())["ProgramArguments"]
    step[4] = str(folder)
    tools.mkdir()
    for path, text in ((tools / "osascript", 'echo "notice: $*"'), (folder / "scripts/host.sh", 'echo "round: $*"'),
                       (folder / "apps/api/.venv/bin/python", "")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{text} >> '{said}'\n")
        path.chmod(0o755)

    def launchd() -> str:
        said.write_text("")
        subprocess.run(step, env={"PATH": f"{tools}:/usr/bin:/bin"}, check=True, timeout=20)
        return said.read_text().strip()

    assert launchd() == "round: watch --now"
    folder.rename(tmp_path / "elsewhere")
    assert launchd().endswith("nobody watches the hosted copy. Run ./scripts/host.sh watch --on in its new place.")
    assert launchd() == ""
    (tmp_path / "elsewhere").rename(folder)
    assert launchd() == "round: watch --now"
    (folder / "scripts/host.sh").unlink()
    folder.rename(tmp_path / "gone again")
    assert "notice:" in launchd()


def test_a_damaged_record_of_the_last_round_is_no_obstacle(healthy):
    (host.BACKUPS / "watch.json").write_text("{")
    host.main(["watch", "--now"])
    assert json.loads((host.BACKUPS / "watch.json").read_text())["look"] == []
