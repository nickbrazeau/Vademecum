"""One address at a time: the public one, or this Mac alone. Taking the first away never locks the director out."""

import json

import pytest

from deploy.vm.tests.stand_in import founded, nothing_real, vm  # noqa: F401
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
                                 for part in ("funnel --https=443 off", "sed -i", "systemctl restart vademecum-gateway"))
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


def test_nothing_goes_public_before_there_is_a_director(joined):
    assert host.main(["suspend", "chief"]) == 0
    with pytest.raises(host.Stop, match="Make your own director account first"):
        host.main(["tunnel"])
    assert host.public_address() == host.LOCAL and not any("tailscale" in line for line in joined.ran)
