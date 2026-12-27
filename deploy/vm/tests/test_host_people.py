"""Letting people in and shutting them out, several at a time. See test_host_leaving.py for removals."""

import re
from contextlib import closing
from datetime import UTC, date, datetime, timedelta

import pytest
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum_mcp.auth.store import AccessStore

from deploy.vm.tests.stand_in import LAST_DAY, PASSPHRASE, founded, nothing_real, vm  # noqa: F401
from scripts import host

PUBLIC = "https://study.example.ts.net"
TODAY = datetime.now(UTC).date()               # Access ends at noon UTC on the day after the last, whatever the time here.
PASSED = TODAY - timedelta(days=2)             # Until that noon the day before is still one of access.


@pytest.fixture
def public(vm):
    vm.settings.write_text(vm.settings.read_text().replace(host.LOCAL, PUBLIC))
    return vm


def store(vm) -> AccessStore:
    return AccessStore(vm.data / "mcp/access.sqlite3")


def ends(vm, handle: str, last: date) -> None:
    """The last day of someone's access, also one that has passed, which no command would accept."""
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        db.execute("UPDATE site_residents SET access_ends_at = ? WHERE resident_id = ?",
                   (f"{last + timedelta(days=1)}T12:00:00+00:00", vm.accounts[handle]))


# --- letting them in --------------------------------------------------------------------------


def test_every_message_is_complete_and_its_reference_finds_who_used_it(public, capsys, tmp_path):
    assert host.main(["invite", "3"]) == 0
    heads = re.findall(r"^--- Message (\d) of 3\. .* reference (\w{6})\. ---$", said := capsys.readouterr().out, re.MULTILINE)
    messages = re.split(r"^--- Message .*$", said, flags=re.MULTILINE)[1:]
    codes = [re.search(r"^Your code: (\S+)$", message, re.MULTILINE).group(1) for message in messages]
    assert [head[0] for head in heads] == ["1", "2", "3"] and len({*codes}) == len({head[1] for head in heads}) == 3
    for message, (_, reference) in zip(messages, heads, strict=True):
        for part in (f"Reference, if you have a question: {reference}", f"Open {PUBLIC}/login", "First time here", "handle", "passphrase",
                     "Claude or ChatGPT", f"{PUBLIC}/mcp\n", "under the terms of your", "Never write about a patient",
                     "The person who runs the server could technically open them", "Copies keep them for a few weeks more"):
            assert part in message, part
    # Nothing about it is kept: no file on the Mac, and in the machine only the digest of the code, as always.
    assert not [path for path in (tmp_path / "mac").rglob("*") if path.is_file()]
    kept = b"".join(path.read_bytes() for path in (public.data / "mcp").iterdir())
    assert not [code for code in codes if code.encode() in kept]
    with closing(store(public)) as access:
        access.redeem_invite(code=codes[1], handle="third", passphrase=PASSPHRASE)
        access.redeem_invite(code=access.create_invite(handle="third"), handle="third", passphrase=PASSPHRASE)     # Lost it, got a new one.
    assert host.main(["people"]) == 0
    line = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("third "))
    assert f"WAITS to be let in. Reference {heads[1][1]}." in line


def test_without_a_public_address_only_the_operator_can_be_invited(vm, capsys):
    with pytest.raises(host.Stop, match=r"host\.sh tunnel"):
        host.main(["invite", "2"])
    assert not any(" invite" in line for line in vm.ran)
    assert host.main(["invite"]) == 0
    said = capsys.readouterr().out
    assert f"only on this Mac. Open {host.LOCAL}/login" in said and "assistant" not in said


def test_a_code_for_a_lost_passphrase_names_the_handle(public, capsys):
    assert host.main(["invite", "--for", "Reader"]) == 0
    said = capsys.readouterr().out
    assert "type the handle reader and choose a new passphrase" in said and "Message" not in said
    with pytest.raises(host.Stop):
        host.main(["invite", "--for", "nobody"])


def test_who_waits_comes_first_and_who_leaves_soon_last(vm, capsys):
    ends(vm, "reader", TODAY + timedelta(days=30))
    ends(vm, "second", PASSED)
    with closing(store(vm)) as access:
        for handle, days in (("later", 31), ("paused", 10)):
            vm.accounts[handle] = access.redeem_invite(code=access.create_invite(), handle=handle, passphrase=PASSPHRASE)
            assert host.main(["enroll", "resident", handle, "--through", str(TODAY + timedelta(days=days))]) == 0
        access.redeem_invite(code=access.create_invite(), handle="another", passphrase=PASSPHRASE)
    assert host.main(["suspend", "paused"]) == 0
    capsys.readouterr()
    assert host.main(["people"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in lines[:7]] == ["another", "newcomer", "chief", "later", "paused", "reader", "second"]
    assert all("WAITS" in line for line in lines[:2]) and not any("WAITS" in line for line in lines[2:])
    assert "resident  ended, through" in lines[6] and "resident  suspended, through" in lines[4] and "director  active. " in lines[2]
    assert lines[-2].startswith("2 waiting to be let in. Run ./scripts/host.sh enroll resident HANDLE")
    assert lines[-1] == f"Access ends within 30 days: reader ({TODAY + timedelta(days=30)})"


def test_nobody_registered_yet_is_said(vm, capsys):
    for file in (vm.data / "mcp").iterdir():
        file.unlink()
    store(vm).close()
    assert host.main(["people"]) == 0 and "Nobody has registered yet" in capsys.readouterr().out


# --- several at once --------------------------------------------------------------------------


def test_a_wrong_handle_is_named_and_the_others_go_through(vm, capsys):
    with closing(store(vm)) as access:
        vm.accounts["third"] = access.redeem_invite(code=access.create_invite(), handle="third", passphrase=PASSPHRASE)
    assert host.main(["enroll", "resident", "NEWCOMER", "nobody", "third", "--through", str(LAST_DAY)]) == 1
    said = capsys.readouterr()
    assert said.err.startswith("nobody: Register with an invitation first") and said.err.count("\n") == 1
    assert "newcomer is in as a resident" in said.out and "third is in as a resident" in said.out
    for command, status in (("suspend", "suspended"), ("resume", "active"), ("graduate", "graduated")):
        assert host.main([command, "reader", "nobody", "second"]) == 1
        assert "nobody: " in capsys.readouterr().err
        assert vm.standing() == {"chief": "active", "newcomer": "active", "third": "active", "reader": status, "second": status}
        assert host.main([command, " Reader ", "second"]) == 0


def test_a_resident_needs_a_last_day(vm):
    with pytest.raises(host.Stop, match="Give a resident's last day"):
        host.main(["enroll", "resident", "newcomer"])
    assert "newcomer" not in vm.standing()
    assert host.main(["enroll", "director", "newcomer", "--yes"]) == 0 and vm.standing()["newcomer"] == "active"


@pytest.mark.parametrize("command", ["suspend", "graduate"])
def test_whoever_is_shut_out_has_no_session_left(vm, command):
    with closing(store(vm)) as access:
        token = access.issue_tokens(client_id="assistant", scopes=["vademecum"], resource=None, access_ttl=600, refresh_ttl=600,
                                    learner_id=vm.accounts["reader"]).access_token
        assert host.main([command, "reader"]) == 0
        assert access.load_token(token, "access") is None
    assert vm.words("reader") == "the words of reader"


def test_resuming_someone_whose_last_day_has_passed_says_how_to_renew_it(vm, capsys):
    ends(vm, "reader", PASSED)
    assert host.main(["suspend", "reader", "second"]) == 0
    capsys.readouterr()
    assert host.main(["resume", "reader", "second"]) == 0
    said = capsys.readouterr().out
    assert f"their last day was {PASSED}, so their access is still over" in said and "second may sign in again." in said
    renew = re.search(r"\./scripts/host\.sh (enroll resident reader --through) \S+", said).group(1)
    assert host.main([*renew.split(), str(LAST_DAY)]) == 0      # It works as printed.
    capsys.readouterr()
    assert host.main(["resume", "reader"]) == 0 and "reader may sign in again." in capsys.readouterr().out


def test_today_is_still_a_day_of_access(vm, capsys):
    ends(vm, "reader", TODAY)
    assert host.main(["resume", "reader"]) == 0 and "reader may sign in again." in capsys.readouterr().out
