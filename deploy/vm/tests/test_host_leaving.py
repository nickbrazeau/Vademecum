"""Who left stays out, also after a restore, and a stop in the middle never leaves half of anything.

Vademecum's own programs run here for real, on a small hosted copy (stand_in.py). Where something is
cut off, it is a process that dies, before every single change it makes to a file or a database."""

import asyncio
import hashlib
import itertools
import os
import re
import shutil
import sqlite3
import tarfile
from contextlib import closing
from datetime import date, timedelta

import pytest
from mcp.server.auth.provider import AuthorizationParams
from mcp.shared.auth import OAuthClientInformationFull
from vademecum import pilot
from vademecum.config import ConfigError, Settings
from vademecum.db import COMMON_DATABASE_FILENAME, connect, prepare_common_database
from vademecum.storage import curriculum, knowledge
from vademecum.tenancy import Workspaces, deleted_since
from vademecum_mcp.auth.store import AccessStore, subject_of

from deploy.vm.tests.stand_in import LAST_DAY, PASSPHRASE, dies, founded, nothing_real, vm, write  # noqa: F401
from scripts import host

SERVING = {"vademecum-api", "vademecum-gateway"}
OLDEST = "20000101T000000Z"
NEW = "a wholly different passphrase"


def operator(*words: str) -> int:
    return pilot.run(["--site", host.SITE, *words])


def owner_deletes(vm, handle: str) -> None:
    """What the desk does when residents delete their own records."""
    asyncio.run(Workspaces(Settings(), open_services=lambda _: None).delete(vm.accounts[handle]))


def access(vm):
    """The sign-ins, as the gateway has them open."""
    return closing(AccessStore(vm.data / "mcp/access.sqlite3"))


def add(db, title: str, staged: bool = False, replaces: str | None = None) -> str:
    return knowledge.add_document(
        db, site_id=host.SITE, title=title, source_kind="guideline", license="public_domain", attribution="Fictional source",
        chunks=[("section 1", f"A text in place of {replaces}.")], staged=staged, replaces_id=replaces)


def digest(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def everything(vm) -> dict[str, str]:
    """Every file of the records with its digest. Reading a database may leave empty journals beside it."""
    return {str(path.relative_to(vm.data)): digest(path)
            for path in vm.data.rglob("*") if path.is_file() and not path.name.endswith(("-wal", "-shm", ".part"))}


def nothing_left(vm, handle: str) -> bool:
    """Only an ended enrollment, and a mark with the account id, a time and one word."""
    account = vm.accounts[handle]
    named = [path for path in vm.data.rglob("*") if account in path.name]
    access = b"".join(path.read_bytes() for path in (vm.data / "mcp").iterdir())
    return (named == [vm.data / "deleted" / account] and re.fullmatch(r"\d{8}T\d{6}Z person\n", named[0].read_text()) is not None
            and account.encode() not in access and handle.encode() not in access and vm.standing().get(handle, "graduated") == "graduated")


def deleted_long_ago(vm, handle: str) -> None:
    """A sign-in that expired and was deleted in the ordinary way, which leaves its words somewhere in the file."""
    with closing(sqlite3.connect(vm.data / "mcp/access.sqlite3")) as db, db:
        db.execute("PRAGMA secure_delete = OFF")
        db.execute("INSERT INTO authorization_codes (code_hash, client_id, params, expires_at, learner_id)"
                   " VALUES ('old', 'assistant', '{}', 0, ?)", (vm.accounts[handle],))
        db.execute("DELETE FROM authorization_codes WHERE code_hash = 'old'")


def every_end(vm, folder, work):
    """The records after each point at which ``work`` can be cut off, one after the other."""
    for place in (vm.data, vm.copies):
        shutil.copytree(place, folder / place.name)
    for number in itertools.count(1):
        for place in (vm.data, vm.copies):
            shutil.rmtree(place)
            shutil.copytree(folder / place.name, place)
        if not dies(number, work):
            assert number > 5, "nothing was cut off"
            return
        yield number


def restored(vm, name: str, *answers: str) -> int:
    vm.typing = ["restore", *answers]
    return host.main(["restore", name])


# --- leaving ----------------------------------------------------------------------------------


def test_a_removal_leaves_nothing_of_one_person_and_everything_of_the_others(vm, capsys):
    reader = vm.accounts["reader"]
    with closing(AccessStore(vm.data / "mcp/access.sqlite3")) as store:
        store.issue_tokens(client_id="assistant", scopes=["vademecum"], resource=None, access_ttl=600, refresh_ttl=600, learner_id=reader)
        store.create_invite(handle="reader")
        store.record_failure(subject_of("reader"))
    with closing(sqlite3.connect(vm.data / "mcp/access.sqlite3")) as db, db:
        db.execute("INSERT INTO passkeys (credential_id, public_key, sign_count, learner_id, label, created_at)"
                   " VALUES ('key', x'01', 0, ?, 'phone', '2026-01-01')", (reader,))
        db.execute("INSERT INTO authorization_codes (code_hash, client_id, params, expires_at, learner_id)"
                   " VALUES ('code', 'assistant', '{}', 9e9, ?)", (reader,))
    deleted_long_ago(vm, "reader")
    (vm.data / "learners" / reader / "vademecum.sqlite3").write_bytes(b"nothing could open this")
    vm.typing = ["reader"]
    with closing(sqlite3.connect(vm.data / "mcp/access.sqlite3")) as another:      # Something else may have the file open.
        assert another.execute("SELECT count(*) FROM learners").fetchone()[0] == 4
        assert host.main(["remove", " READER "]) == 0
        assert nothing_left(vm, "reader")
    assert vm.handles() == {"chief", "second", "newcomer"} and vm.words("second") == "the words of second"
    assert vm.standing() == {"chief": "active", "reader": "graduated", "second": "active"}
    with closing(sqlite3.connect(vm.data / "mcp/access.sqlite3")) as db:
        for table in ("tokens", "authorization_codes", "passkeys", "consent_attempts"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
        assert db.execute("SELECT count(*) FROM invites").fetchone()[0] == 3
    stop, step, start = [line for line in vm.ran if re.search(r"systemctl st|vademecum\.pilot", line)]
    assert " stop " in stop and " start " in start and vm.active == SERVING
    assert "flock --exclusive" in step          # A copy that began meanwhile would be newer than the mark.
    said = capsys.readouterr().out
    assert f"Copies on this Mac may hold their records until {date.today() + timedelta(days=22)}" in said
    assert f"A second disk keeps them until a backup reaches it after {date.today() + timedelta(days=15)}" in said


def test_a_removal_takes_an_assistant_along_that_only_this_person_used(vm):
    """It named itself, often after its owner, and it stays when the sign-in through it is long over."""
    back = "http://localhost/callback"
    approved = AuthorizationParams(state=None, scopes=[], code_challenge="c", redirect_uri=back, redirect_uri_provided_explicitly=True)
    with access(vm) as store:
        for name, people in {"Claude on reader's laptop": ("reader", "reader"), "Shared": ("reader", "second", "reader")}.items():
            store.save_client(OAuthClientInformationFull(client_id=name, client_name=name, redirect_uris=[back]))
            for handle in people:
                store.create_code(name, approved, learner_id=vm.accounts[handle])
    vm.typing = ["reader"]
    assert host.main(["remove", "reader"]) == 0
    assert nothing_left(vm, "reader")
    with access(vm) as store:
        assert store.client_names() == ["Shared"]            # The other person's connection goes on.


@pytest.mark.parametrize("answers", [[], [""], ["second"], ["yes"]])
def test_a_removal_needs_the_handle_typed_once_more(vm, answers):
    before, vm.typing = everything(vm), answers
    with pytest.raises(host.Stop, match="Nothing changed"):
        host.main(["remove", "reader"])
    assert everything(vm) == before and not any(" stop " in line for line in vm.ran)


def test_a_handle_nobody_has_and_another_site_change_nothing(vm, capsys):
    assert operator("create-site", "--name", "x") == 2                       # This one exists.
    assert pilot.run(["--site", "elsewhere", "create-site", "--name", "Elsewhere"]) == 0
    before = everything(vm)
    with pytest.raises(host.Stop, match="Nobody has registered with that handle. Nothing changed"):
        host.main(["remove", "nobody"])
    assert not any(" stop " in line for line in vm.ran)
    assert operator("remove", "--handle", "nobody") == 2
    assert pilot.run(["--site", "elsewhere", "remove", "--handle", "reader"]) == 2
    assert "No matching site or enrollment" in capsys.readouterr().err
    assert everything(vm) == before


def test_someone_who_was_never_let_in_or_is_closed_can_be_removed(vm):
    with closing(AccessStore(vm.data / "mcp/access.sqlite3")) as store:
        store.disable_learner("newcomer")
    assert operator("enroll", "--role", "resident", "--handle", "newcomer", "--through", str(LAST_DAY)) == 2
    assert operator("remove", "--handle", "newcomer") == 0
    assert nothing_left(vm, "newcomer") and "newcomer" not in vm.standing()


def test_a_removal_that_fails_says_how_to_go_on(vm):
    vm.fails, vm.typing = {"vademecum.pilot"}, ["reader", "reader"]
    with pytest.raises(host.Stop, match="Run the same command again"):
        host.main(["remove", "reader"])
    assert vm.active == SERVING                 # The others go on working.
    vm.fails.clear()
    vm.active.clear()
    assert host.main(["remove", "reader"]) == 0
    assert nothing_left(vm, "reader") and not vm.active      # A desk that was off stays off.


def test_a_removal_is_done_only_when_nothing_is_left(vm, capsys):
    """Something in the folder cannot be deleted. Asked again, the command must not take that for done."""
    (vm.data / "learners" / vm.accounts["reader"] / "podcasts").chmod(0o500)
    vm.typing = ["reader"] * 3
    for _ in range(2):
        with pytest.raises(host.Stop, match="Run the same command again"):
            host.main(["remove", "reader"])
    assert "is removed" not in capsys.readouterr().out and "reader" in vm.handles()
    next(vm.data.glob("deleted/*.remains/podcasts")).chmod(0o700)
    assert host.main(["remove", "reader"]) == 0
    assert nothing_left(vm, "reader") and "reader is removed" in capsys.readouterr().out


@pytest.mark.parametrize("step", ["systemctl stop", "vademecum.pilot"])
def test_a_removal_left_with_ctrl_c_says_how_to_go_on(vm, monkeypatch, step):
    def left(command, run=vm.run, **options):
        done = run(command, **options)          # In the machine it is carried out all the same.
        if step in " ".join(command):
            raise KeyboardInterrupt
        return done

    monkeypatch.setattr(host.subprocess, "run", left)
    vm.typing = ["reader"]
    with pytest.raises(host.Stop, match=r"The removal may not be finished\.\nRun the same command again"):
        host.main(["remove", "reader"])
    assert vm.active == SERVING                 # The others go on working.


def test_a_release_that_is_older_than_the_command_says_so(vm):
    with pytest.raises(host.Stop, match=r"older than this command\. Run \./scripts/host\.sh deploy first"):
        host.app("vademecum.pilot", "--site", host.SITE, "a-later-command")
    name, vm.typing = vm.copy(), ["restore"]
    vm.fails.add("grep -q settled /opt/vademecum/bin/backup.py")
    with pytest.raises(host.Stop, match="cannot do this restore"):
        host.main(["restore", name])
    assert vm.typing and vm.active == SERVING


def test_a_removal_cut_off_anywhere_is_completed_by_the_next(vm, tmp_path):
    deleted_long_ago(vm, "reader")
    for _ in every_end(vm, tmp_path / "kept", lambda: operator("remove", "--handle", "reader") and pytest.fail("it was refused")):
        assert vm.words("reader") in ("the words of reader", None)           # All of it or nothing.
        if "reader" in vm.handles():
            assert operator("remove", "--handle", "reader") == 0
        assert nothing_left(vm, "reader") and vm.words("second") == "the words of second"
        assert vm.handles() == {"chief", "second", "newcomer"}


def test_a_deletion_by_its_owner_is_whole_wherever_it_is_cut_off(vm, tmp_path):
    before = everything(vm)
    for _ in every_end(vm, tmp_path / "kept", lambda: owner_deletes(vm, "reader")):
        if vm.words("reader"):
            assert before.items() <= everything(vm).items()
            owner_deletes(vm, "reader")
        assert deleted_since(vm.data, OLDEST) == {vm.accounts["reader"]: False}
        Workspaces(Settings(), open_services=lambda _: None)                  # The next start clears what was left.
        assert [path.name for path in vm.data.rglob("*") if vm.accounts["reader"] in path.name] == [vm.accounts["reader"]]
        assert vm.words("second") == "the words of second" and "reader" in vm.handles()


def test_no_copy_holds_a_mark_or_a_workspace_on_its_way_out(vm):
    owner_deletes(vm, "reader")
    second = vm.accounts["second"]
    (vm.data / "learners" / second).rename(vm.data / "deleted" / f"{second}.remains")      # As a stop in the middle leaves it.
    with tarfile.open(vm.copies / vm.copy()) as pack:
        assert {name.removeprefix("./") for name in pack.getnames()} == {
            ".", ".hosted-pilot", "manifest.json", COMMON_DATABASE_FILENAME, "mcp", "mcp/access.sqlite3"}


# --- coming back ------------------------------------------------------------------------------


def test_a_restore_brings_back_nobody_who_left_since(vm, capsys):
    name = vm.copy(hours=-1)
    write(vm.data, vm.accounts["reader"], "after the copy")
    owner_deletes(vm, "reader")
    assert operator("remove", "--handle", "second") == 0
    for _ in range(2):                          # The marks stay, so the same copy can be used again.
        assert restored(vm, name) == 0
        assert vm.words("reader") is None and "reader" in vm.handles() and vm.standing()["reader"] == "active"
        assert nothing_left(vm, "second") and vm.handles() == {"chief", "reader", "newcomer"}
        said = capsys.readouterr().out
        assert "deletions (2), suspensions, graduations or earlier last days (0), and sources put on hold (0)" in said
        assert "The desk is on" in said
        assert vm.active == SERVING


def test_whoever_deleted_everything_and_started_again_before_the_copy_keeps_the_new_records(vm):
    owner_deletes(vm, "reader")
    write(vm.data, vm.accounts["reader"], "a new start")
    name = vm.copy(hours=1)
    write(vm.data, vm.accounts["reader"], "after the copy")
    assert restored(vm, name) == 0
    assert vm.words("reader") == "a new start"


SOON, LATER = date.today() + timedelta(days=10), LAST_DAY + timedelta(days=90)


@pytest.mark.parametrize(("before", "since", "status", "last", "count"), [
    ((), ("member-status", "suspended"), "suspended", LAST_DAY, 1),
    ((), ("member-status", "graduated"), "graduated", LAST_DAY, 1),
    (("member-status", "suspended"), ("member-status", "graduated"), "graduated", LAST_DAY, 1),
    (("member-status", "suspended"), ("member-status", "active"), "suspended", LAST_DAY, 0),       # Back in only by the operator's hand.
    ((), ("enroll", "--role", "resident", "--through", str(SOON)), "active", SOON, 1),
    ((), ("enroll", "--role", "resident", "--through", str(LATER)), "active", LAST_DAY, 0),
])
def test_a_restore_keeps_the_stricter_of_both(vm, capsys, before, since, status, last, count):
    if before:
        assert operator(before[0], "--handle", "reader", *before[1:]) == 0
    name = vm.copy(hours=-1)
    assert operator(since[0], "--handle", "reader", *since[1:]) == 0
    assert restored(vm, name) == 0
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        found = db.execute("SELECT status, date(access_ends_at, '-1 day') FROM site_residents WHERE resident_id = ?", (vm.accounts["reader"],))
        assert tuple(found.fetchone()) == (status, str(last))
    assert f"earlier last days ({count})" in capsys.readouterr().out
    assert vm.standing()["second"] == "active" and vm.words("reader") == "the words of reader"


def test_a_restore_keeps_a_site_closed(vm):
    name = vm.copy(hours=-1)
    assert operator("site-status", "suspended") == 0
    assert restored(vm, name) == 0
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        assert db.execute("SELECT status FROM sites").fetchone()[0] == "suspended"


def new_mac(vm) -> None:
    """The folder as a machine has it that was only just made, after its first start."""
    shutil.rmtree(vm.data)
    (vm.data / "mcp").mkdir(parents=True)
    (vm.data / ".hosted-pilot").touch()
    prepare_common_database(vm.data / COMMON_DATABASE_FILENAME)
    AccessStore(vm.data / "mcp/access.sqlite3").close()
    Workspaces(Settings(), open_services=lambda _: None)


def library(vm) -> dict[str, tuple[str, int]]:
    """Every source by title, with its status and its revision, which goes up with every change."""
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        return {row["title"]: (row["status"], row["revision"]) for row in db.execute("SELECT * FROM knowledge_documents")}


def test_a_restore_puts_no_source_back_into_use(vm, capsys):
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        add(db, "in use")
        add(db, "held all along", staged=True)
        held, replaced, activated = add(db, "held since"), add(db, "replaced since"), add(db, "activated since", staged=True)
        name = vm.copy(hours=-1)
        for source, status in ((held, "held"), (activated, "active"), (add(db, "replaced since", True, replaced), "active")):
            curriculum.change_status(db, host.SITE, source, status=status, revision=1)
    assert restored(vm, name) == 0
    in_the_copy = {"in use": ("active", 1), "held all along": ("held", 1), "activated since": ("held", 1)}
    assert library(vm) == in_the_copy | {"held since": ("held", 2), "replaced since": ("held", 2)}
    assert "sources put on hold (2)" in capsys.readouterr().out
    new_mac(vm)                                 # It has never seen these sources, and what it does not know is told.
    with pytest.raises(host.Stop, match="The desk stays off"):
        restored(vm, name)
    assert library(vm) == in_the_copy | {"held since": ("active", 1), "replaced since": ("active", 1)}
    told = capsys.readouterr().out
    assert "Sources that were put on hold since then may be in use again" in told
    assert "Library texts and readers' names that were removed for good since then may be back" in told


def test_after_an_older_copy_the_newest_one_puts_no_held_source_back_unsaid(vm, capsys):
    """The older one makes the machine forget the source, and that it was held."""
    older = vm.copy(hours=-10)
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        source = add(db, "a dangerous dose")
        newest = vm.copy(hours=-5)
        curriculum.change_status(db, host.SITE, source, status="held", revision=1)
    assert restored(vm, older) == 0 and library(vm) == {}
    with pytest.raises(host.Stop, match="The desk stays off"):
        restored(vm, newest)
    assert "Sources that were put on hold since then may be in use again" in capsys.readouterr().out and not vm.active


def test_a_restore_brings_back_no_sign_in_that_ended_since(vm, capsys):
    """A passphrase that was replaced, the code it was replaced with, a passkey that was removed, and an account that was closed."""
    def code_for(handle: str) -> str:
        assert host.main(["invite", "--for", handle]) == 0
        return re.search(r"Invite code: (\S+)", capsys.readouterr().out).group(1)

    used, unused = code_for("reader"), code_for("second")
    with access(vm) as store:
        for key in ("the lost phone", "the laptop"):
            store.add_passkey(credential_id=key, public_key=b"key", sign_count=0, transports=[], label=key, learner_id=vm.accounts["reader"])
        name = vm.copy(hours=-1)
        store.redeem_invite(code=used, handle="reader", passphrase=NEW)
        store.remove_passkey("the lost phone", vm.accounts["reader"])
        store.disable_learner("newcomer")
    assert restored(vm, name) == 0 and vm.active == SERVING
    assert "Everyone has to sign in again." in capsys.readouterr().out
    with access(vm) as store:
        assert store.authenticate(handle="reader", passphrase=PASSPHRASE) is None
        assert store.authenticate(handle="reader", passphrase=NEW) == vm.accounts["reader"]
        assert [row["credential_id"] for row in store.passkeys(vm.accounts["reader"])] == ["the laptop"]
        with pytest.raises(ValueError, match="not valid"):
            store.redeem_invite(code=used, handle="reader", passphrase=PASSPHRASE)
        assert store.authenticate(handle="newcomer", passphrase=PASSPHRASE) is None
        assert store.authenticate(handle="second", passphrase=PASSPHRASE) == vm.accounts["second"]
        assert store.redeem_invite(code=unused, handle="second", passphrase=NEW) == vm.accounts["second"]       # Nothing ended it.


def choose(vm, handle: str, passphrase: str, day: int) -> None:
    """A new passphrase with a code from the operator, on a day of its own."""
    with access(vm) as store:
        code = store.create_invite(handle=handle)
        store.redeem_invite(code=code, handle=handle, passphrase=passphrase)
    with closing(sqlite3.connect(vm.data / "mcp/access.sqlite3")) as db, db:
        db.execute("UPDATE invites SET used_at = ? WHERE code_hash = ?",
                   (f"2030-01-0{day}T00:00:00+00:00", hashlib.sha256(code.encode()).hexdigest()))


@pytest.mark.parametrize("elsewhere", [False, True])
def test_the_passphrase_chosen_last_counts_after_a_wrong_copy_too(vm, elsewhere):
    """The older copy by mistake, then the newest. On a new Mac the newest copy knows more than the machine, on this one less."""
    older = vm.copy(hours=-10)
    choose(vm, "reader", "the second passphrase", 1)
    newest = vm.copy(hours=-5)
    if elsewhere:
        new_mac(vm)
    else:
        choose(vm, "reader", "the third passphrase", 2)
    for name in (older, newest):
        assert restored(vm, name, "start") == 0
    with access(vm) as store:
        works = [store.authenticate(handle="reader", passphrase=each) is not None
                 for each in (PASSPHRASE, "the second passphrase", "the third passphrase")]
    assert works == [False, elsewhere, not elsewhere]


def test_a_code_that_may_have_been_used_since_is_void(vm, capsys):
    host.main(["invite", "--for", "reader"])
    code = re.search(r"Invite code: (\S+)", capsys.readouterr().out).group(1)
    name = vm.copy(hours=-1)
    sign_ins_lost(vm)
    with pytest.raises(host.Stop, match="The desk stays off"):
        restored(vm, name)
    with access(vm) as store, pytest.raises(ValueError, match="not valid"):
        store.redeem_invite(code=code, handle="reader", passphrase=NEW)


@pytest.mark.parametrize(("since", "named"), [
    ([("suspend", "newcomer")], ["newcomer"]), ([("graduate", "newcomer")], ["newcomer"]), ([], []),
    ([("suspend", "newcomer"), ("remove", "newcomer")], []),                   # Nothing is left to be let in.
    ([("suspend", "reader")], []),                                             # Let in before the copy, so it is shut out in there.
])
def test_whoever_was_let_in_after_the_copy_and_shut_out_since_is_named(vm, capsys, since, named):
    """The copy has them as someone who waits. Not even an ended enrollment is added to it, because one keeps the library from being replaced."""
    name = vm.copy(hours=-1)
    assert host.main(["enroll", "resident", "newcomer", "--through", str(LAST_DAY)]) == 0
    for words in since:
        vm.typing = ["newcomer"]
        assert host.main([*words]) == 0
    capsys.readouterr()
    assert restored(vm, name) == 0
    assert re.findall(r"Let in after that copy and shut out since: (.*)\. They appear as waiting now", capsys.readouterr().out) == named
    assert "newcomer" not in vm.standing() and vm.active == SERVING


@pytest.mark.parametrize("leave", [lambda vm: owner_deletes(vm, "reader"), lambda vm: operator("remove", "--handle", "reader")])
def test_a_new_machine_knows_no_deletion_from_before_its_first_start(vm, capsys, leave):
    """The newest copy, and later an older one. Whoever left between the two is marked only on the old Mac."""
    older = vm.copy(hours=-20)
    leave(vm)
    newest = vm.copy(hours=-10)
    new_mac(vm)
    assert restored(vm, newest, "start") == 0 and vm.words("reader") is None and vm.words("second")
    capsys.readouterr()
    for _ in range(2):
        with pytest.raises(host.Stop, match="The desk stays off"):
            restored(vm, older)
        said = capsys.readouterr().out
        assert "removed since then could come in again" in said and "Whoever deleted their records" in said
    vm.typing = ["start"]
    assert host.main(["start"]) == 0
    assert restored(vm, vm.copy()) == 0         # A copy it made itself. It has marked everything since then.


def test_a_copy_from_before_anyone_registered_asks_nothing(vm):
    new_mac(vm)
    name = vm.copy(hours=-1)                    # Older than the first mark could be, but it holds nobody who could have left.
    with access(vm) as store:
        store.redeem_invite(code=store.create_invite(), handle="first", passphrase=PASSPHRASE)
    assert restored(vm, name) == 0 and vm.active == SERVING and not vm.handles()


def damaged(vm) -> None:
    (vm.data / COMMON_DATABASE_FILENAME).write_bytes(b"this was a database once " * 200)


def lost(vm) -> None:
    (vm.data / COMMON_DATABASE_FILENAME).unlink()


def sign_ins_lost(vm) -> None:
    (vm.data / "mcp/access.sqlite3").write_bytes(b"this was a database once " * 200)


def one_unknown(vm) -> None:
    with closing(connect(vm.data / COMMON_DATABASE_FILENAME)) as db:
        db.execute("DELETE FROM site_residents WHERE resident_id = ?", (vm.accounts["second"],))


def older_release(vm) -> None:
    vm.fails.add("vademecum.recovery")


@pytest.mark.parametrize("state", [new_mac, damaged, lost, sign_ins_lost, one_unknown, older_release])
def test_what_the_machine_cannot_know_keeps_the_desk_off_until_the_operator_has_seen_to_it(vm, capsys, state):
    name = vm.copy(hours=-1)
    state(vm)
    for _ in range(2):                          # Restoring once more does not make it known.
        with pytest.raises(host.Stop, match="The desk stays off"):
            restored(vm, name)
        said = capsys.readouterr().out
        assert "could come in again" in said and "Whoever deleted their records since then may have them back" in said
        assert "Whoever got a new passphrase since then may have the old one again" in said
        assert not vm.active and vm.words("reader") == "the words of reader"
    assert host.main(["status"]) == 1 and "A restore is not finished" in capsys.readouterr().out
    assert host.main(["suspend", "second"]) == 0             # What the text asks for works while the desk is off.
    assert host.main(["invite", "--for", "reader"]) == 0
    with pytest.raises(host.Stop, match="The desk stays off"):
        host.main(["start"])
    assert not vm.active
    vm.typing = ["start"]
    assert host.main(["start"]) == 0
    assert vm.active == SERVING and vm.standing()["second"] == "suspended"
    assert not list(vm.data.glob(".rest*"))
    vm.active.clear()
    assert host.main(["start"]) == 0            # Settled once is settled for good.


def test_deletions_are_repeated_even_when_nothing_else_is_known(vm, capsys):
    name = vm.copy(hours=-1)
    owner_deletes(vm, "reader")
    damaged(vm)
    with pytest.raises(host.Stop, match="The desk stays off"):
        restored(vm, name)
    assert vm.words("reader") is None and vm.words("second") and "deletions (1)" in capsys.readouterr().out


def test_an_ended_enrollment_that_is_unknown_keeps_nobody_waiting(vm):
    assert operator("member-status", "--handle", "second", "graduated") == 0
    name = vm.copy(hours=-1)
    one_unknown(vm)
    assert restored(vm, name) == 0 and vm.active == SERVING


def test_a_restore_cut_off_anywhere_leaves_the_old_records_or_is_completed(vm, tmp_path, monkeypatch):
    name = vm.copy(hours=-1)
    write(vm.data, vm.accounts["reader"], "after the copy")
    owner_deletes(vm, "second")
    # Both work on the unpacked copy only. The tests above run them.
    monkeypatch.setattr(vm.backup, "end_sessions", lambda place: None)
    monkeypatch.setattr(vm.backup, "ended_since", lambda place, made: {"deletions": 0, "endings": 0, "holds": 0, "shut_out": [], "known": True})
    before, ready = everything(vm), 0

    def whole() -> None:
        assert vm.words("reader") == "the words of reader" and vm.handles() == {"chief", "reader", "second", "newcomer"}
        assert not list(vm.data.glob(".rest*")) and (vm.data / ".hosted-pilot").exists()
        assert deleted_since(vm.data, OLDEST) == {vm.accounts["second"]: False}
        aside, = vm.copies.glob("replaced-*")                # What was there is whole, and only once.
        assert before.items() <= {str(path.relative_to(aside)): digest(path) for path in aside.rglob("*") if path.is_file()}.items()

    for _ in every_end(vm, tmp_path / "first", lambda: vm.backup.main(["restore", name])):
        if (vm.data / ".restoring").exists():
            break                                            # From here on there is no way back.
        assert everything(vm) == before
        if (vm.copies / ".swap").exists():                   # All was laid out, and nothing moved. The next one starts afresh.
            ready += 1
            assert vm.backup.main(["restore", name]) == 0
            whole()
    assert ready
    for _ in every_end(vm, tmp_path / "second", lambda: vm.backup.main(["finish"])):
        assert vm.backup.main(["finish"]) == 0
        whole()


def half_moved(vm, name: str) -> None:
    """A restore that ended while the records were on their way out. The operator is told what completes it."""
    def rename(source, target):
        if source.name == "mcp":
            raise SystemExit("cut off")
        os.rename(source, target)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(vm.backup.os, "rename", rename)
        with pytest.raises(host.Stop, match=r"cut off(?s:.*)Run \./scripts/host\.sh start\. It finishes that"):
            restored(vm, name)
    assert not vm.active


def test_nothing_opens_or_copies_records_that_are_half_moved(vm):
    half_moved(vm, vm.copy())
    found = everything(vm)
    with pytest.raises(ConfigError, match="restore of these records is not finished"):
        Settings().prepare()
    assert operator("member-status", "--handle", "reader", "suspended") == 2
    with pytest.raises(SystemExit, match="Nothing was copied"):
        vm.backup.main(["make"])
    assert everything(vm) == found              # Opened as if it were new, the folder would have been filled in.


def test_start_completes_a_restore_that_was_cut_off_and_a_deploy_waits_for_it(vm, capsys):
    name = vm.copy(hours=-1)
    write(vm.data, vm.accounts["reader"], "after the copy")
    half_moved(vm, name)
    assert host.main(["status"]) == 1 and "A restore is not finished" in capsys.readouterr().out
    with pytest.raises(host.Stop, match=r"host\.sh start first"):
        host.deploy("abc1234")
    assert host.main(["start"]) == 0
    assert vm.words("reader") == "the words of reader" and vm.active == SERVING
    assert f"Restored {name}" in capsys.readouterr().out


def test_a_restore_left_with_ctrl_c_says_what_completes_it(vm, monkeypatch):
    def left(action: str, *_, **__) -> str:
        if action == "restore":
            raise KeyboardInterrupt
        return "opened"

    monkeypatch.setattr(host, "copies", left)
    with pytest.raises(host.Stop, match=r"may still be moving the records\.\nRun \./scripts/host\.sh start"):
        restored(vm, vm.copy())
    assert not vm.active                        # In the machine it goes on.


def test_whatever_moves_the_records_has_them_to_itself(vm):
    """The nightly copy, an enrollment and a library change take the same lock."""
    name = vm.copy(hours=-1)
    new_mac(vm)
    with pytest.raises(host.Stop, match="The desk stays off"):
        restored(vm, name)
    vm.typing = ["start"]
    assert host.main(["start"]) == 0
    steps = [line for line in vm.ran if "backup.py " in line and "backup.py test" not in line]
    assert [line.partition("backup.py ")[2].split()[0] for line in steps] == ["restore", "finish", "settled"]
    assert all(f" flock --exclusive --wait 180 {host.DATA} /usr/bin/python3 " in line for line in steps)


def test_the_desk_stays_off_while_a_restore_is_still_at_work(vm, monkeypatch, capsys):
    """It goes on when its window is closed or the connection is lost. What someone writes meanwhile would be moved aside."""
    def connection_lost(_):
        vm.locked = True
        raise SystemExit("Connection to 127.0.0.1 closed.")

    name = vm.copy(hours=-1)
    with monkeypatch.context() as patch:
        patch.setattr(vm.backup, "main", lambda words: connection_lost(words) if words[0] == "restore" else 0)
        with pytest.raises(host.Stop, match=r"Connection to .* closed(?s:.*)Run \./scripts/host\.sh start"):
            restored(vm, name)
    assert not vm.active
    with pytest.raises(host.Stop, match="may still be at work in the machine, so the desk was not started"):
        host.main(["start"])
    assert not vm.active and "The desk is on" not in capsys.readouterr().out
    vm.locked = False
    vm.ran.clear()
    assert host.main(["start"]) == 0 and vm.active == SERVING
    waited, looked = (next(n for n, line in enumerate(vm.ran) if part in line) for part in (f"{host.DATA} true", "/.restoring"))
    assert waited < looked                      # What the restore left for the operator is there only when it has ended.


def test_a_restore_that_fails_says_whether_anything_was_moved(vm, monkeypatch):
    name = vm.copy(hours=-1)
    before = everything(vm)
    monkeypatch.setattr(vm.backup.os, "rename", lambda *_: (_ for _ in ()).throw(OSError("No space left")))
    with pytest.raises(host.Stop, match="No space left") as reason:
        restored(vm, name)
    assert "host.sh start" not in str(reason.value) and everything(vm) == before
    assert vm.active == SERVING                 # Nothing was moved, so the desk goes on as before.
    monkeypatch.undo()


@pytest.mark.parametrize("answers", [[], ["yes"]])
def test_a_restore_needs_the_word_typed(vm, answers):
    name, vm.typing = vm.copy(), answers
    before = everything(vm)
    with pytest.raises(host.Stop, match="Nothing changed"):
        host.main(["restore", name])
    assert everything(vm) == before and vm.active == SERVING
