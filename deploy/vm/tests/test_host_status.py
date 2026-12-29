"""What needs the operator is said, once for each fault, with the command that helps. The watch says it when it changes."""

import itertools
import json
import os
import plistlib
import re
import signal
import subprocess
from base64 import b64encode
from contextlib import closing
from datetime import datetime, timedelta

import pytest
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum.storage import knowledge, proposals

from deploy.vm import library as transfer
from deploy.vm.tests import stand_in
from deploy.vm.tests.stand_in import stamp
from scripts import host

founded, nothing_real, vm = stand_in.founded, stand_in.nothing_real, stand_in.vm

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
    "stalled desk": (lambda vm: vm.fails.add("curl -fsS"), "private desk failed", "status"),
    "wrong answer": (lambda vm: vm.says.update({"curl -fsS": "<h1>wrong page</h1>200"}), "private desk failed", "status"),
    "public redirect": (lambda vm: vm.says.update({"curl --silent": '{"status":"ok"}302'}), "The public address does not answer", "tunnel"),
    "no answer": (lambda vm: vm.fails.add("curl --silent"), "The public address does not answer", "tunnel"),
    "no nightly copy": (lambda vm: older(vm, vm.copies, "*.tar.gz", hours=-49), "no copy from the last two days", "backup"),
    "no copy in the machine": (lambda vm: [file.unlink() for file in vm.copies.iterdir()], "no copy from the last two days", "backup"),
    "no weekly copy": (lambda vm: older(vm, host.BACKUPS, "*.sealed", days=-9), "This Mac has no copy from the last eight days", "backup"),
    "no copy here": (lambda vm: [file.unlink() for file in host.BACKUPS.iterdir()], "This Mac has no copy from the last eight days", "backup"),
    "full machine": (lambda vm: vm.says.update({"df -B1": f"Avail\n{2 * 1024**3 - 1}"}), "The machine's own disk is nearly full", "stop"),
    "library left": (lambda vm: (vm.data / transfer.BEFORE.name).touch(), "left the previous library behind", None),
    "other programs": (lambda vm: vm.says.update({"cat /opt/vademecum/bin/backup.py": "an older one"}),
                       "of another version than this folder", "deploy"),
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


def test_the_guide_has_the_steps_that_an_old_release_asks_for(healthy, capsys):
    FAULTS["old release"][0](healthy)
    assert host.main(["status"]) == 1
    line, = look(capsys)
    named = re.search(r"docs/hosting\.md under (.+)\.$", line).group(1)
    assert f"\n### {named}\n" in (host.ROOT / "docs/hosting.md").read_text()


def test_notes_on_library_texts_are_counted_while_they_wait_and_are_no_fault(healthy, capsys):
    def status() -> str:
        assert host.main(["status"]) == 0
        return capsys.readouterr().out

    assert "New material" not in status()
    with closing(connect(healthy.data / COMMON_DATABASE_FILENAME)) as db:
        source = knowledge.add_document(db, site_id=host.SITE, title="Fictional topic", source_kind="guideline", license="public_domain",
                                        attribution="Fictional source", chunks=[("section 1", "A text.")])
        for number, expected in enumerate(("1 note on library texts waits for you", "2 notes on library texts wait for you"), 1):
            proposals.record(db, host.SITE, [{"kind": "correction", "body": f"Out of date for reason {number}.", "document_id": source}])
            assert expected in (said := status()) and "Out of date" not in said and "LOOK" not in said
        for item in proposals.listing(db, host.SITE)["waiting"]:
            proposals.decide(db, host.SITE, item["id"], "dismiss")
    assert "New material" not in status()


def test_a_full_mac_is_a_fault_of_the_hosted_copy_too(healthy, capsys, monkeypatch):
    monkeypatch.setattr(host.shutil, "disk_usage", lambda _: type("", (), {"free": host.LOW - 1}))
    assert host.main(["status"]) == 1
    line, = look(capsys)
    assert "This Mac's disk is nearly full" in line


@pytest.mark.parametrize(("before", "after", "problem"), [
    ("Result=success", "Result=exit-code", "last backup job failed"),
    ("ActiveState=active", "ActiveState=inactive", "Nightly timer"),
    ("UnitFileState=enabled", "UnitFileState=disabled", "Nightly timer"),
    ("Id=nftables.service", "Id=other.service", "VM firewall"),
])
def test_a_recent_copy_does_not_hide_a_new_failure(healthy, capsys, before, after, problem):
    key = "show --property=Id"
    healthy.says[key] = healthy.says[key].replace(before, after, 1)
    assert host.main(["status"]) == 1
    line, = look(capsys)
    assert problem in line


def test_a_private_copy_gets_a_bounded_probe_and_never_checks_the_public_internet(healthy, capsys, monkeypatch):
    healthy.settings.write_text(healthy.settings.read_text().replace(PUBLIC, host.LOCAL))
    healthy.says["curl -fsS"] = "unrelated private message"
    assert host.main(["status"]) == 1
    said = capsys.readouterr().out
    assert "private desk failed" in said and "unrelated" not in said
    call, = [step for step in healthy.ran if "curl " in step]
    assert "--max-time 7" in call and "--retry" not in call and f"{host.LOCAL}/health" in call
    monkeypatch.setattr(host, "inside", lambda *a, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(a, kw["timeout"])))
    assert not host.answers() and not host.answers(starting=False)


def test_unavailable_library_counts_need_attention(healthy, capsys):
    healthy.fails.add("SELECT")
    assert host.main(["status"]) == 1
    line, = look(capsys)
    assert "library counts" in line


def test_a_machine_that_does_not_say_how_much_disk_is_free_stops_nothing(healthy, capsys):
    healthy.fails.add("df -B1")
    assert host.main(["status"]) == 0 and "Free disk            unknown in the machine, 100G on this Mac" in capsys.readouterr().out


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


FAILING = {
    "no key": "The weekly copy did not work: The key to the copies made so far is not in this Mac's Keychain",
    "full Mac": "The weekly copy did not work: The copy could not be written to this Mac: No space left on device.",
}


@pytest.mark.parametrize("fault", FAILING)
def test_a_weekly_copy_that_keeps_failing_is_told_once_and_does_not_fill_the_machine(healthy, nothing_real, monkeypatch, fault):
    key, minutes = b64encode(os.urandom(32)).decode(), itertools.count(1)
    older(healthy, host.BACKUPS, "*.sealed", days=-8)
    healthy.backup.now = lambda: stamp(minutes=next(minutes))
    before = sorted(healthy.copies.iterdir())
    with monkeypatch.context() as spoiled:
        if fault == "full Mac":
            nothing_real[(host.KEY, host.MACHINE)] = key
            spoiled.setattr(host.os, "fsync", lambda _: (_ for _ in ()).throw(OSError(28, "No space left on device")))
        for _ in range(3):                                    # It tries again every 15 minutes.
            host.main(["watch", "--now"])
        notice, = notices(healthy)
        assert notice.startswith(FAILING[fault]) and sorted(healthy.copies.iterdir()) == before
        assert len(nothing_real) == (fault == "full Mac")     # No key was made.
    nothing_real[(host.KEY, host.MACHINE)] = key
    host.main(["watch", "--now"])
    assert host.newest_sealed().name == f"{before[0].name}.sealed" and sorted(healthy.copies.iterdir()) == before
    assert notices(healthy) == ["Everything about the hosted copy is as it should be again."]


def test_the_weekly_copy_is_made_anew_when_the_machine_has_none_from_the_last_day(healthy, nothing_real):
    nothing_real[(host.KEY, host.MACHINE)] = b64encode(os.urandom(32)).decode()
    older(healthy, host.BACKUPS, "*.sealed", days=-8)
    older(healthy, healthy.copies, "*.tar.gz", hours=-30)
    host.main(["watch", "--now"])
    assert len(list(healthy.copies.iterdir())) == 2 and host.age(host.newest_sealed().name) < 1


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


@pytest.mark.parametrize("command", ["restore FILE", "library", "deploy", "create", "backup", "remove reader", "tunnel", "start",
                                     "setting topics on"])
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
    monkeypatch.setattr(host, "backup", lambda **_: signal.raise_signal(signal.SIGALRM))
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


LONG_AGO = f"{datetime.now() - timedelta(days=2):%Y-%m-%d %H:%M}"


def test_status_says_when_the_watch_has_not_looked_for_a_day(healthy, capsys):
    """Set up is not enough. macOS may never start it, or something keeps it away."""
    host.main(["watch", "--on"])
    capsys.readouterr()
    assert host.main(["status"]) == 0                         # It has only just been turned on.
    os.utime(host.AGENT, (datetime.fromisoformat(LONG_AGO).timestamp(),) * 2)
    capsys.readouterr()
    assert host.main(["status"]) == 1 and f"The watch has not looked since {LONG_AGO}" in look(capsys)[0]
    host.main(["watch", "--now"])
    assert host.main(["status"]) == 0
    host.remember("watch.json", {"at": LONG_AGO, "look": []})
    capsys.readouterr()
    assert host.main(["status"]) == 1 and f"The watch has not looked since {LONG_AGO}" in look(capsys)[0]
    host.main(["watch", "--off"])
    assert host.main(["status"]) == 0


def test_a_question_that_is_forgotten_in_another_window_is_told_once(healthy):
    """It keeps the watch away until someone answers it."""
    host.main(["watch", "--on"])
    healthy.fails.add("curl --silent")
    host.main(["watch", "--now"])
    notices(healthy)
    with host.alone():
        host.main(["watch", "--now"])
        assert not notices(healthy) and host.last_round()["look"] == ["address"]
        host.remember("watch.json", {"at": LONG_AGO, "look": ["address"]})
        for _ in range(2):
            host.main(["watch", "--now"])
        notice, = notices(healthy)
        assert notice.startswith(f"The watch has not looked since {LONG_AGO}") and "close the window" in notice
        assert host.last_round()["at"] == LONG_AGO            # It still has not.
    host.main(["watch", "--now"])                             # What was told before that is not told again.
    assert notices(healthy) == ["Part of what was wrong with the hosted copy is over, 1 left. Run ./scripts/host.sh status"]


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
