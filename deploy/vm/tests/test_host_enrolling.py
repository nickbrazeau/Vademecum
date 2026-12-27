"""What an enrollment settles for good is asked before it: the end of the way back to an empty library, and the role."""

import hashlib
import re
import shutil
from contextlib import closing

import pytest
from vademecum.db import COMMON_DATABASE_FILENAME, connect
from vademecum.storage import knowledge
from vademecum_mcp.auth.store import AccessStore

from deploy.vm import library as transfer
from deploy.vm.tests.stand_in import LAST_DAY, PASSPHRASE, founded, nothing_real, vm, write  # noqa: F401
from scripts import director_library, host

THROUGH = ["--through", str(LAST_DAY)]


@pytest.fixture
def new(vm):
    """The machine before anyone is let in. Everybody has registered, and the library is there."""
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        db.execute("DELETE FROM site_residents")
    shutil.rmtree(vm.data / "learners")
    return vm


def registers(vm, handle: str, code: str) -> None:
    with closing(AccessStore(vm.data / "mcp/access.sqlite3")) as store:
        vm.accounts[handle] = store.redeem_invite(code=code, handle=handle, passphrase=PASSPHRASE)


# --- the first one ----------------------------------------------------------------------------


def test_the_very_first_enrollment_is_asked_once_and_says_what_it_ends(new, capsys):
    for answers in ([], ["no"], [""]):
        new.typing = answers
        with pytest.raises(host.Stop, match="Nobody was enrolled"):
            host.main(["enroll", "director", "chief"])
        said = capsys.readouterr().out
        assert "also your own, ends the chance to send a newer library" in said and "directors" not in said
        assert new.standing() == {}
    new.typing = ["yes"]
    assert host.main(["enroll", "director", "chief"]) == 0 and new.standing() == {"chief": "active"}
    capsys.readouterr()
    assert host.main(["enroll", "resident", "reader", "second", *THROUGH]) == 0       # Nobody is asked anything any more.
    assert "library" not in capsys.readouterr().out and len(new.standing()) == 3


def test_an_ended_enrollment_has_ended_the_chance_too_and_a_script_is_not_asked(new):
    assert host.main(["enroll", "resident", "reader", *THROUGH, "--yes"]) == 0
    assert host.main(["graduate", "reader"]) == 0
    assert host.main(["enroll", "resident", "second", *THROUGH]) == 0
    assert new.standing() == {"reader": "graduated", "second": "active"}


def test_the_guide_has_the_section_that_the_question_names():
    named = re.search(r"docs/hosting\.md, (.+)\.$", host.FIRST).group(1)
    guide = (host.ROOT / "docs/hosting.md").read_text()
    assert f"\n## {named}\n" in guide and guide.index(f"## {named}") < guide.index("## Give it a public address")


def test_the_commands_before_the_first_enrollment_begin_with_a_copy_and_do_not_open_the_library_on_the_mac():
    """docs/hosting.md. Opened there with a new version, the library could no longer be opened from an older folder."""
    section = (host.ROOT / "docs/hosting.md").read_text().partition("\n## Before the first enrollment\n")[2]
    steps = section.partition("```sh\n")[2].partition("\n```")[0].splitlines()
    assert steps[:3] == [f"./scripts/host.sh {step}" for step in ("backup", "deploy", "library --replace")]
    assert all(step.startswith("./scripts/host.sh ") for step in steps)


def test_the_copy_from_before_the_first_enrollment_takes_a_trial_evening_back(new, monkeypatch, tmp_path):
    """docs/hosting.md says so: an empty list of people, a library that can be replaced again, and nothing else from that evening."""
    monkeypatch.setattr(director_library, "BASE", tmp_path / "no-library")     # The one on this computer is never opened.
    monkeypatch.setattr(transfer, "LIBRARY", new.data / COMMON_DATABASE_FILENAME)
    monkeypatch.setattr(transfer, "BEFORE", new.data / f"{COMMON_DATABASE_FILENAME}.before")
    newer = tmp_path / "newer"
    shutil.copy(transfer.LIBRARY, newer)
    sent = (newer, hashlib.sha256(newer.read_bytes()).hexdigest(), True)
    name, before = new.copy(hours=-1), new.handles()

    new.typing = ["yes"]
    assert host.main(["enroll", "director", "chief"]) == 0
    with closing(AccessStore(new.data / "mcp/access.sqlite3")) as store:
        code = store.create_invite()
    registers(new, "tester", code)
    assert host.main(["enroll", "resident", "tester", "reader", "second", "newcomer", *THROUGH]) == 0
    for handle in ("tester", "reader"):
        write(new.data, new.accounts[handle], "one evening")
    with closing(connect(new.data / COMMON_DATABASE_FILENAME)) as db:
        knowledge.add_document(db, site_id=host.SITE, title="Added that evening", source_kind="guideline", license="public_domain",
                               attribution="Fictional source", chunks=[("section 1", "A text.")])
    new.typing = ["reader"]
    assert host.main(["suspend", "second"]) == host.main(["graduate", "newcomer"]) == host.main(["remove", "reader"]) == 0
    with pytest.raises(host.Stop, match="Someone is enrolled in the hosted copy"):
        host.main(["library", "--replace"])
    assert transfer.swap(*sent) == transfer.ENROLLED

    new.typing = ["restore"]
    assert host.main(["restore", name]) == 0
    assert new.standing() == {} and not (new.data / "learners").exists()
    assert new.handles() == before - {"reader"}              # Whoever was removed since stays out.
    with closing(connect(new.data / COMMON_DATABASE_FILENAME)) as db:
        assert not db.execute("SELECT 1 FROM knowledge_documents").fetchall()
    assert transfer.swap(*sent) == 0


# --- the role ---------------------------------------------------------------------------------


def test_a_second_director_needs_a_yes_and_a_renewal_or_a_resident_none(vm, capsys):
    for answers in ([], ["no"]):
        vm.typing = answers
        with pytest.raises(host.Stop, match="Nobody was enrolled"):
            host.main(["enroll", "director", "newcomer"])
        said = capsys.readouterr().out
        assert "This makes 2 directors: chief, newcomer." in said and "a role stays for good" in said
        assert "newer library" not in said and "newcomer" not in vm.standing()
    assert host.main(["enroll", "director", "chief"]) == 0 and host.main(["enroll", "resident", "reader", *THROUGH]) == 0
    vm.typing = ["yes"]
    assert host.main(["enroll", "director", "newcomer"]) == 0 and vm.standing()["newcomer"] == "active"
    assert host.main(["enroll", "director", "chief"]) == 0                     # Still a renewal, now that there are two.


def test_only_who_would_become_a_director_is_counted_and_each_once(new, capsys):
    new.typing = ["yes"]
    assert host.main(["enroll", "director", "chief", "chief"]) == 0 and "directors" not in capsys.readouterr().out
    assert host.main(["enroll", "resident", "reader", *THROUGH]) == 0
    for handle in ("reader", "nobody"):                                       # Both are refused, so nobody is asked.
        assert host.main(["enroll", "director", handle]) == 1
    new.typing = ["no"]
    with pytest.raises(host.Stop, match="Nobody was enrolled"):
        host.main(["enroll", "director", "second", "reader", "chief", "second", "nobody"])
    assert "This makes 2 directors: chief, second." in capsys.readouterr().out and new.standing().keys() == {"chief", "reader"}


def test_two_directors_at_once_are_asked_for_even_when_the_site_has_none(new, capsys):
    new.typing = ["no"]
    with pytest.raises(host.Stop, match="Nobody was enrolled"):
        host.main(["enroll", "director", "chief", "newcomer"])
    said = capsys.readouterr().out                           # Both questions, one answer.
    assert "newer library" in said and "This makes 2 directors: chief, newcomer." in said
    assert host.main(["enroll", "director", "chief", "--yes"]) == 0 and host.main(["graduate", "chief"]) == 0
    assert host.main(["enroll", "director", "newcomer"]) == 0                  # The other one has left.


@pytest.mark.parametrize(("handle", "had", "wanted"), [("reader", "resident", "director"), ("chief", "director", "resident")])
@pytest.mark.parametrize("way", ["remove", "suspend"])
def test_the_wrong_role_is_refused_with_a_way_out_that_works(vm, capsys, handle, had, wanted, way):
    enroll = ["enroll", wanted, handle, *THROUGH, "--yes"]
    assert host.main(enroll) == 1
    said = capsys.readouterr().err
    assert said.startswith(f"{handle}: This is a {had} already, and a role stays for good.") and said.count("\n") == 1
    printed = {words.split()[0]: words.split() for words in re.findall(r"\./scripts/host\.sh (\w+(?: \w+)?)", said)}
    assert list(printed) == ["remove", "suspend", "invite"]
    vm.typing = [handle]
    assert host.main(printed[way]) == 0 and host.main(printed["invite"]) == 0
    again = handle if way == "remove" else f"{handle}-2"
    registers(vm, again, re.search(r"Invite code: (\S+)", capsys.readouterr().out).group(1))
    assert host.main(["enroll", wanted, again, *THROUGH, "--yes"]) == 0
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        found = db.execute("SELECT role, status FROM site_residents WHERE resident_id = ?", (vm.accounts[again],)).fetchone()
    assert tuple(found) == (wanted, "active")


@pytest.mark.parametrize(("command", "why"), [("suspend", "This person was shut out."), ("graduate", "This person has graduated.")])
def test_who_was_shut_out_or_has_graduated_is_refused_with_a_way_back_that_works(vm, capsys, command, why):
    enroll = ["enroll", "resident", "reader", *THROUGH]
    assert host.main([command, "reader"]) == 0 and host.main(enroll) == 1
    said = capsys.readouterr().err
    assert said.startswith(f"reader: {why}") and said.count("\n") == 1
    way = re.search(r"\./scripts/host\.sh (\w+ \w+) first, then this again", said).group(1)
    assert host.main(way.split()) == 0 and host.main(enroll) == 0 and vm.standing()["reader"] == "active"


def test_a_refusal_for_another_reason_keeps_its_own_words(vm, capsys):
    assert host.main(["enroll", "resident", "reader", "--through", "2020-01-01"]) == 1
    assert capsys.readouterr().err == "reader: The access period has already ended.\n"
