"""One address at a time: the public one, or this Mac alone. Taking the first away never locks the director out."""

import json
import subprocess

import pytest

from deploy.vm.tests.stand_in import founded, kit, nothing_real, vm  # noqa: F401
from scripts import host

HOST = "study.example.ts.net"
JOINED = json.dumps({"BackendState": "Running", "Self": {"DNSName": f"{HOST}.", "CapMap": {"funnel": None, "https": None}}})
DOOR = "-L 127.0.0.1:8766:127.0.0.1:8766 lima-vademecum"


@pytest.fixture
def joined(vm):
    """The machine is in Tailscale already, and the door to this Mac closes as soon as it is open."""
    vm.says |= {"sudo bash -s": "", "tailscale status": JOINED, "ssh -F": ""}
    return vm


def opens(vm) -> bool:
    with pytest.raises(host.Stop) as reason:
        host.main(["open"])
    return "The door closed" in str(reason.value) and vm.ran[-1].endswith(DOOR)


def test_offline_lets_the_director_in_and_tunnel_brings_everyone_back(joined, capsys):
    assert opens(joined)
    for _ in range(2):
        assert host.main(["tunnel"]) == 0 and host.public_address() == f"https://{HOST}"
        assert not opens(joined)                              # Signing in works at one address only.
        capsys.readouterr()
        joined.ran.clear()
        assert host.main(["offline"]) == 0
        said = capsys.readouterr().out
        assert "The public address is off" in said and "./scripts/host.sh open" in said
        assert host.public_address() == host.LOCAL and opens(joined)
        off, changed, started = (next(n for n, line in enumerate(joined.ran) if part in line)
                                 for part in ("funnel --https=443 off", "sed -i", "restart vademecum-gateway"))
        assert off < changed < started
    joined.ran.clear()
    assert host.main(["offline"]) == 0                        # Off already. Nobody at work on this Mac is interrupted.
    assert not any("restart" in line for line in joined.ran)


def test_an_address_that_stays_on_is_told_and_keeps_its_settings(joined):
    assert host.main(["tunnel"]) == 0
    joined.says = {"funnel status": f"https://{HOST} (Funnel on)\n|-- / proxy http://127.0.0.1:8766"} | joined.says
    with pytest.raises(host.Stop, match=r"still on. Stop the machine instead: ./scripts/host\.sh stop"):
        host.main(["offline"])
    assert host.public_address() == f"https://{HOST}"


def listed(name: str, joined_as: str | None) -> str:
    """What Tailscale says of a machine that it lists under ``name``, after it joined under another."""
    said = json.loads(JOINED)
    said["Self"] |= {"DNSName": f"{name}.example.ts.net.", "HostName": joined_as}
    return json.dumps(said)


@pytest.mark.parametrize(("words", "name", "joined_as", "wanted"), [
    ([], "study-1", "study", "study"), ([], "study-12", None, "study"),
    (["--name", "desk"], "desk-1", "desk", "desk"), ([], "desk-1", "desk", "desk"),
])
def test_a_second_machine_does_not_take_a_new_address_silently(joined, words, name, joined_as, wanted):
    joined.says["tailscale status"] = listed(name, joined_as)
    before = joined.settings.read_text()
    with pytest.raises(host.Stop) as reason:
        host.main(["tunnel", *words])
    assert f"Tailscale still lists an older machine named {wanted}." in (said := str(reason.value))
    assert "Remove it at https://login.tailscale.com/admin/machines" in said and said.startswith("Nothing was published.")
    assert joined.settings.read_text() == before
    assert not [line for line in joined.ran if any(part in line for part in (" funnel ", "sed -i", "restart"))]
    joined.says["tailscale status"] = listed(wanted, joined_as)              # The older one is gone, and this one has its name.
    assert host.main(["tunnel", *words]) == 0 and host.public_address() == f"https://{wanted}.example.ts.net"


def test_a_name_that_was_changed_by_hand_is_taken_only_when_asked_for(joined):
    joined.says["tailscale status"] = listed("lessons", "study")
    with pytest.raises(host.Stop) as reason:
        host.main(["tunnel"])
    said = str(reason.value)
    assert "calls this machine lessons and not study" in said and "older machine" not in said and host.public_address() == host.LOCAL
    assert host.main(said.rpartition("./scripts/host.sh ")[2].split()) == 0  # It works as printed.
    assert host.public_address() == "https://lessons.example.ts.net"
    with pytest.raises(host.Stop, match="calls this machine lessons and not other"):
        host.main(["tunnel", "--name", "other"])
    assert host.public_address() == "https://lessons.example.ts.net"


def test_an_address_that_was_accepted_once_needs_no_second_yes(joined):
    """Status sends to tunnel when it does not answer, and offline does to turn it on again."""
    joined.says["tailscale status"] = listed("study-1", "study")
    for words in (["tunnel", "--name", "study-1"], ["tunnel"], ["offline"], ["tunnel"]):
        assert host.main(words) == 0
    assert host.public_address() == "https://study-1.example.ts.net"
    with pytest.raises(host.Stop, match="calls this machine study-1 and not study, so it would get another address"):
        host.main(["tunnel", "--name", "study"])
    joined.says["tailscale status"] = listed("study-2", "study")             # Another number is another address.
    with pytest.raises(host.Stop, match="calls this machine study-2 and not study, so it would get another address"):
        host.main(["tunnel"])
    assert host.public_address() == "https://study-1.example.ts.net"


def test_a_new_machine_joins_with_the_name_that_was_asked_for(joined):
    for words, name in (([], host.NAME), (["--name", "desk"], "desk")):
        joined.says |= {"tailscale status": json.dumps({"BackendState": "NeedsLogin"}), "tailscale up": ""}
        with pytest.raises(host.Stop, match="does not allow the public address yet"):
            host.main(["tunnel", *words])
        assert f" --hostname={name} " in next(line for line in reversed(joined.ran) if "tailscale up" in line)


def test_the_program_behind_the_address_reports_nothing_to_its_maker_from_its_first_start(tmp_path):
    """tunnel.sh itself, in a folder. The package starts the program at once, and each run starts it again."""
    commands, starts = tmp_path / "commands", tmp_path / "starts"
    confined = tmp_path / "etc/systemd/system/tailscaled.service.d/confined.conf"
    for folder in (commands, tmp_path / "etc/apt/sources.list.d", tmp_path / "usr/share/keyrings"):
        folder.mkdir(parents=True)
    start = f'(echo "[start]"; cat "{confined}") >> "{starts}"'
    for name, text in (("curl", ""), ("systemctl", f'[ "$*" != "restart tailscaled" ] || {start}'),
                       ("apt-get", f'[ "$1" != install ] || {{ {start}; cp "$0" "{commands}/tailscale"; }}')):
        (commands / name).write_text(f"#!/bin/sh\n{text}\n")
        (commands / name).chmod(0o700)
    script = kit("tunnel.sh").replace("/etc/", f"{tmp_path}/etc/").replace("/usr/share/", f"{tmp_path}/usr/share/")

    def run() -> list[str]:
        """What was written for the program at each of its starts."""
        starts.write_text("")
        subprocess.run(["bash", "-s"], input=script, env={"PATH": f"{commands}:/usr/bin:/bin"}, check=True, text=True)
        return starts.read_text().split("[start]\n")[1:]

    first = run()
    confined.write_text("[Service]\nPrivateTmp=yes\n")          # A file with other lines is written anew.
    again = run()
    assert (len(first), len(again)) == (2, 1)
    for written in (*first, *again):
        assert "\nEnvironment=TS_NO_LOGS_NO_SUPPORT=true\n" in written and "\nInaccessiblePaths=" in written


def test_nothing_goes_public_before_there_is_a_director(joined):
    assert host.main(["suspend", "chief"]) == 0
    with pytest.raises(host.Stop, match="Make your own director account first"):
        host.main(["tunnel"])
    assert host.public_address() == host.LOCAL and not any("tailscale" in line for line in joined.ran)


def silent(vm) -> None:
    vm.fails.add("tailscale funnel")


def closed(vm) -> None:
    vm.fails.add("limactl shell")


def lost(vm) -> None:
    """The connection, right after the first answer."""
    vm.fails |= {"tailscale funnel", "cat /etc/vademecum"}


def stuck(vm) -> None:
    vm.stuck = True


@pytest.mark.parametrize("state", [silent, closed, lost, stuck])
def test_an_address_that_cannot_be_asked_about_is_not_called_off(joined, capsys, state):
    assert host.main(["tunnel"]) == 0
    capsys.readouterr()
    state(joined)
    with pytest.raises(host.Stop, match=r"does not say whether the public address is off\. Stop it instead: \./scripts/host\.sh stop"):
        host.main(["offline"])
    assert not capsys.readouterr().out
    joined.fails.clear()
    joined.stuck = False
    assert host.public_address() == f"https://{HOST}"         # Asked again, it tries again.


def test_a_machine_that_never_had_an_address_needs_no_tailscale_to_be_offline(vm, capsys):
    silent(vm)
    assert host.main(["offline"]) == 0 and "The public address is off" in capsys.readouterr().out


@pytest.mark.parametrize("mark", [".restored", None])
def test_offline_does_not_turn_on_a_desk_that_is_off(joined, capsys, mark):
    """A restore waits for the operator, or it is just now at work and has left no mark yet."""
    assert host.main(["tunnel"]) == 0
    joined.active.clear()
    if mark:
        (joined.data / mark).touch()
    capsys.readouterr()
    assert host.main(["offline"]) == 0
    said = capsys.readouterr().out
    assert "The public address is off" in said and "The desk is off too" in said and "host.sh open" not in said
    assert host.public_address() == host.LOCAL and not joined.active


def test_an_address_waits_until_a_restore_is_finished(joined):
    (joined.data / ".restored").touch()
    with pytest.raises(host.Stop, match=r"A restore is not finished\. Run \./scripts/host\.sh start first"):
        host.main(["tunnel"])
    assert host.public_address() == host.LOCAL and not any("tailscale" in line for line in joined.ran)
