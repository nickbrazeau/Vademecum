"""Stand-ins for the hosting tests. The director's machine, copies, Keychain and launch agents are on the
computer that runs them, so whatever a test forgets to replace fails here and does not reach those."""

import importlib.util
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import traceback
import warnings
from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from vademecum import keychain, pilot, recovery
from vademecum.config import Settings
from vademecum.db import COMMON_DATABASE_FILENAME, connect, prepare_common_database
from vademecum.storage import membership
from vademecum_mcp import main as gateway
from vademecum_mcp.auth.store import AccessStore

from scripts import host

KIT = Path(__file__).resolve().parents[1]
PASSPHRASE = "correct horse battery staple"
LAST_DAY = date.today() + timedelta(days=200)


def kit(name: str) -> str:
    return (KIT / name).read_text()


def values() -> dict[str, str]:
    return dict(line.split("=", 1) for line in kit("vademecum.env").splitlines() if line and not line.startswith("#"))


def stamp(**shift) -> str:
    """The time in the names of copies and releases, now or shifted."""
    return f"{datetime.now(UTC) + timedelta(**shift):%Y%m%dT%H%M%SZ}"


def free_ports() -> list[str]:
    """Two that nothing on this computer listens on, for the API and the gateway on an unpacked copy."""
    with closing(socket.socket()) as one, closing(socket.socket()) as other:
        for each in (one, other):
            each.bind(("127.0.0.1", 0))
        return [str(each.getsockname()[1]) for each in (one, other)]


def backup_program():
    """The machine's own deploy/vm/backup.py, which is no part of a package."""
    spec = importlib.util.spec_from_file_location("hosted_backup", KIT / "backup.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def processes(run) -> SimpleNamespace:
    """The subprocess module as scripts/host.py uses it, with another ``run``."""
    return SimpleNamespace(run=run, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired)


@pytest.fixture(autouse=True)
def nothing_real(tmp_path, monkeypatch):
    def refuse(command, **_):
        pytest.fail(f"no test may run {' '.join(command)}")

    mac, kept = tmp_path / "mac", {}
    monkeypatch.setenv("VADEMECUM_SETTINGS_FILE", str(mac / "no-settings.env"))
    monkeypatch.setattr(host, "BACKUPS", mac / "Hosted")
    monkeypatch.setattr(host, "AGENT", mac / "LaunchAgents" / host.AGENT.name)
    monkeypatch.setattr(host, "LIMA", mac / "lima" / host.MACHINE)
    monkeypatch.setattr(host, "subprocess", processes(refuse))
    monkeypatch.setattr(keychain, "get", lambda service, account: kept.get((service, account)))
    monkeypatch.setattr(keychain, "put", lambda service, account, secret: kept.update({(service, account): secret}))
    return kept


# --- a small hosted copy ----------------------------------------------------------------------


@pytest.fixture(scope="session")
def founded(tmp_path_factory):
    """A director, two residents with records of their own, and someone who waits to be let in."""
    data, accounts = tmp_path_factory.mktemp("founded") / "records", {}
    (data / "deleted").mkdir(parents=True)
    (data / "deleted/.since").write_text("20260101T000000Z begun\n")         # Long before any copy that a test makes.
    (data / ".hosted-pilot").touch()
    prepare_common_database(data / COMMON_DATABASE_FILENAME)
    with closing(AccessStore(data / "mcp/access.sqlite3")) as store, closing(connect(data / COMMON_DATABASE_FILENAME)) as common:
        membership.create_site(common, host.SITE, host.LABEL)
        for handle, role in (("chief", "director"), ("reader", "resident"), ("second", "resident"), ("newcomer", None)):
            account = accounts[handle] = store.redeem_invite(code=store.create_invite(), handle=handle, passphrase=PASSPHRASE)
            if role:
                membership.enroll(common, account=account, site_id=host.SITE, role=role, through=LAST_DAY if role == "resident" else None)
            if role == "resident":
                write(data, account, f"the words of {handle}")
                (data / "learners" / account / "podcasts").mkdir()
                (data / "learners" / account / "podcasts/bundle.mp3").write_bytes(b"recording")
    return data, accounts


def write(data: Path, account: str, words: str) -> None:
    """Something only this resident would have written. No operator's program may look inside, so it is no real desk database."""
    folder = data / "learners" / account
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "vademecum.sqlite3")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS written (words TEXT)")
        db.execute("DELETE FROM written")
        db.execute("INSERT INTO written VALUES (?)", (words,))


def program(work, *words) -> tuple[int, str, str]:
    """One of Vademecum's programs in this process, with its exit code and what it would have printed."""
    out, error, umask = io.StringIO(), io.StringIO(), os.umask(0o022)
    with redirect_stdout(out), redirect_stderr(error):
        try:
            code = work(*words) or 0
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else 1
            print("" if isinstance(stop.code, int) else stop.code, file=error)
        except Exception:
            code = 1
            traceback.print_exc(file=error)
    os.umask(umask)
    return code, out.getvalue(), error.getvalue()


class Vm:
    """The machine and the Mac as scripts/host.py sees them. Vademecum's own programs run for real on a small
    hosted copy in a temporary folder, and the services keep the rules of their unit files. Everything else
    answers with what ``says`` holds for a part of its command line, or fails when ``fails`` holds it."""

    def __init__(self, data: Path, accounts: dict[str, str], folder: Path, monkeypatch):
        self.data, self.accounts, self.copies, self.settings = data, accounts, folder / "copies", folder / "vademecum.env"
        self.copies.mkdir()
        self.settings.write_text(kit("vademecum.env"))
        self.state, self.active = "Running", {"vademecum-api", "vademecum-gateway"}
        self.stuck = False                          # On, and whoever asks it anything waits forever.
        self.locked = False                         # Something else holds the records, and flock waits in vain. It says nothing then.
        self.ran: list[str] = []
        self.sent: list[bytes] = []                 # What ``says`` answered for and what went in with it.
        self.typing: list[str] = []                 # What the operator answers, in order.
        self.fails: set[str] = set()
        self.ended = 0                              # How the last copy ended.
        self.unopened: dict[str, str] = {}          # Whose database the release in the machine cannot open, and why.
        self.says = {
            "limactl list": "", "current/RELEASE": f"{stamp(days=-1)}-abc1234", "list-units": "",
            "/run/reboot-required": "", "journalctl -k": "0", "df -B1": f"Avail\n{15 * 1024**3}", "tailscale funnel": "",
            "dig ": "203.0.113.7", "curl --silent": '{"status":"ok"}200', "launchctl": "", "osascript": "", "tmutil": "", "autostart": "",
            "show --property=Id": ("Id=vademecum-backup.timer\nActiveState=active\nUnitFileState=enabled\n\n"
                                   "Id=vademecum-backup.service\nResult=success\n\n"
                                   "Id=nftables.service\nActiveState=active\nUnitFileState=enabled"),
        }
        self.backup = backup_program()
        for name, value in (*values().items(), ("VADEMECUM_DATA_DIR", str(data))):
            monkeypatch.setenv(name, value)
        for module in (pilot, recovery):
            monkeypatch.setattr(module, "get_settings", lambda: Settings())
        monkeypatch.setattr(gateway, "configure_logging", lambda: None)
        for name, value in (
            ("DATA", data), ("COPIES", self.copies), ("subprocess", SimpleNamespace(run=self.app, DEVNULL=subprocess.DEVNULL)),
            ("serves", lambda *_: True), ("os", _os(sync=lambda: None)),
        ):
            monkeypatch.setattr(self.backup, name, value)
        monkeypatch.setattr(host, "subprocess", processes(self.run))
        monkeypatch.setattr(host, "time", SimpleNamespace(time=time.time, sleep=lambda seconds: self.ran.append(f"sleep {seconds}")))
        monkeypatch.setattr(host, "socket", SimpleNamespace(socket=lambda: SimpleNamespace(connect_ex=lambda _: 61, close=lambda: None)))
        monkeypatch.setattr(host.shutil, "which", lambda name: f"/stand-in/{name}")
        monkeypatch.setattr(host.shutil, "disk_usage", lambda _: SimpleNamespace(free=100 * 1024**3))
        monkeypatch.setattr("builtins.input", self.typed)

    def typed(self, _question: str) -> str:
        if not self.typing:
            raise EOFError
        return self.typing.pop(0)

    def run(self, command, *, check=False, input=None, cwd=None, timeout=None, **_):
        line = " ".join(command)
        self.ran.append(line)
        if self.stuck and line.startswith("limactl shell"):
            if not timeout:
                pytest.fail(f"this would wait forever: {line}")
            raise subprocess.TimeoutExpired(command, timeout)
        if any(part in line for part in self.fails):
            code, out, error = 1, "", "it did not work"
        elif (said := next((text for part, text in self.says.items() if part in line), None)) is not None:
            code, out, error = 0, said or (f"vademecum {self.state}" if "limactl list" in line else ""), ""
            self.sent += [input] if input else []
        else:
            code, out, error = self.limactl(list(command), input) if command[0] == "limactl" else self.git(command, cwd)
        return subprocess.CompletedProcess(command, code, out if isinstance(out, bytes) else out.encode(), error.encode())

    def limactl(self, words: list[str], sent: bytes | None):
        match words:
            case ["limactl", "shell", "--workdir", "/", "vademecum", "sudo", *rest]:
                assert self.state == "Running"
                return self.inside(rest, sent)
            case ["limactl", "start", *_]:
                self.state, self.active = "Running", {"vademecum-api", "vademecum-gateway"} if self.may_start() else set()
            case ["limactl", "stop", *_]:
                self.state = "Stopped"
            case _:
                pytest.fail(f"the stand-in does not know {' '.join(words)}")
        return 0, "", ""

    def git(self, command, folder: Path | None):
        """The only program of the Mac that runs for real, and only in a test's own folder."""
        assert command[0] == "git" and folder and folder.is_relative_to(self.data.parent), command
        done = subprocess.run(command, cwd=folder, capture_output=True, text=True, check=False)
        return done.returncode, done.stdout, done.stderr

    def inside(self, words: list[str], sent: bytes | None):
        if words[0] == "systemd-run":
            words = words[words.index("InaccessiblePaths=-/run/dbus -/run/systemd/resolve") + 1:]
        if words[0] == "flock":
            assert words[1] in ("--shared", "--exclusive") and words[4] == host.DATA
            if self.locked:
                return 1, "", ""
            words = words[5:]
        match words:
            case [_, "-m", "vademecum.pilot", *rest]:
                return program(pilot.run, rest)
            case [_, "-m", "vademecum_mcp", "invite", *rest]:
                return program(gateway.run, ["invite", *rest])
            case ["/usr/bin/python3", "-I", "/opt/vademecum/bin/backup.py", *rest]:
                assert rest[0] in ("test", "missing") or not self.active, "records are moved only while the desk is off"
                return program(self.backup.main, rest)
            case ["/usr/bin/python3", "-I", "-c", code, *rest]:
                with pytest.MonkeyPatch.context() as patch:
                    patch.setattr(sys, "argv", ["-c", *rest])
                    return program(exec, code.replace(host.DATA, str(self.data)), {})
            case ["systemctl", "start", "vademecum-backup"]:       # It only says that a program failed, not how.
                self.ended, _, said = program(self.backup.main, ["make"])
                return min(self.ended, 1), "", said
            case ["systemctl", "show", "--property=ExecMainStatus", "--value", "vademecum-backup"]:
                return 0, f"{self.ended}\n", ""
            case ["systemctl", action, *units]:
                return self.systemctl(action, set(units))
            case ["curl", "-fsS", *_]:
                return 0 if len(self.active) == 2 else 7, '{"status":"ok"}200', ""
            case ["sed", "-i", step, _]:
                _, old, new, _ = step.split("|")
                self.settings.write_text(re.sub(old, new, self.settings.read_text(), flags=re.MULTILINE))
                return 0, "", ""
            case ["cat" | "grep" | "tee" | "test" | "true", *_] | ["bash", "-c", *_]:
                for there, here in ((host.DATA, self.data), (host.COPIES, self.copies), (host.SETTINGS, self.settings),
                                    (host.PUBLISHED, self.settings.with_name("public-address")), ("/opt/vademecum/bin", KIT)):
                    words = [word.replace(there, str(here)) for word in words]
                done = subprocess.run(words, input=sent, capture_output=True, check=False)
                return done.returncode, done.stdout, done.stderr.decode()
        pytest.fail(f"the stand-in does not know {' '.join(words)}")

    def may_start(self) -> bool:
        """What the two assertions in vademecum-api.service say. The gateway requires the API."""
        return not (self.data / ".restoring").exists() and not (self.data / ".restored").exists()

    def systemctl(self, action: str, units: set[str]):
        if action == "is-active":
            return (0, "active\n", "") if units <= self.active else (3, "inactive\n", "")
        if action == "try-restart":                 # What is off stays off.
            action = "restart" if units <= self.active else "nothing"
        if action in ("stop", "restart"):
            self.active -= units
        if action in ("start", "restart"):
            if not self.may_start():
                return 1, "", "Assertion failed on job for vademecum-api.service."
            self.active |= units
        return 0, "", ""

    def app(self, command, *, env, check=False, **_):
        """Vademecum's programs as backup.py starts them, on the unpacked copy that ``env`` names."""
        with pytest.MonkeyPatch.context() as patch:
            patch.setenv("VADEMECUM_DATA_DIR", env["VADEMECUM_DATA_DIR"])
            if any(part in command for part in self.fails):
                code, out, error = 1, "", ""
            elif command[1] == "-c":
                code, out, error = 0, json.dumps(self.unopened), ""
            elif command[2] == "vademecum.recovery":
                code, out, error = program(recovery.main, *command[3:])
            else:
                code, out, error = program(gateway.run, command[3:])
        assert not (check and code)
        return SimpleNamespace(returncode=code, stdout=out, stderr=error.encode())

    # What a test asks about the records.

    def words(self, handle: str) -> str | None:
        """What this resident wrote, or nothing when they have no records here."""
        database = self.data / "learners" / self.accounts[handle] / "vademecum.sqlite3"
        if not database.exists():
            return None
        with closing(sqlite3.connect(database)) as db:
            return db.execute("SELECT words FROM written").fetchone()[0]

    def standing(self) -> dict[str, str]:
        """The status of everyone who has an enrollment, by handle."""
        names = {account: handle for handle, account in self.accounts.items()}
        with closing(connect(self.data / COMMON_DATABASE_FILENAME)) as db:
            return {names[row[0]]: row[1] for row in db.execute("SELECT resident_id, status FROM site_residents")}

    def handles(self) -> set[str]:
        with closing(AccessStore(self.data / "mcp/access.sqlite3")) as store:
            return {person.handle for person in store.list_learners()}

    def copy(self, **shift) -> str:
        """A copy as the nightly one is made. ``hours=-1`` says that this was an hour ago."""
        made = stamp(**shift)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(self.backup, "now", lambda: made)
            return self.backup.make().name


def _os(**changed):
    """The os module with something in it replaced, for one program only."""
    return SimpleNamespace(**{name: getattr(os, name) for name in dir(os) if not name.startswith("__")} | changed)


@pytest.fixture
def vm(founded, tmp_path, monkeypatch):
    data, accounts = founded
    shutil.copytree(data, tmp_path / "records")
    return Vm(tmp_path / "records", dict(accounts), tmp_path, monkeypatch)      # A test may add people of its own.


# --- an end without warning -------------------------------------------------------------------

CHANGES = ("os.rename", "os.remove", "os.rmdir", "os.mkdir")


def dies(number: int, work) -> bool:
    """Do ``work`` in a process of its own that is gone at the nth point where a file changes or a database is
    asked, with nothing cleaned up. False when it came to its end before that."""
    with warnings.catch_warnings():
        # Once a test has asked for an address, macOS keeps threads of its own. The child uses none of them.
        warnings.simplefilter("ignore", DeprecationWarning)
        child = os.fork()
    if not child:
        left, code = number, 1

        def step(*_, last=lambda: None) -> None:
            nonlocal left
            left -= 1
            if left == 0:
                last()
                os._exit(9)

        def notice(event, arguments):
            if event in CHANGES:
                step()
            elif event == "open" and arguments[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
                step()
                step(last=lambda: os.open(arguments[0], arguments[2], 0o600))     # It is there, and nothing is in it yet.

        def connected(*words, connect=sqlite3.connect, **options):
            connection = connect(*words, **options)
            connection.set_trace_callback(step)
            return connection

        try:
            sys.addaudithook(notice)
            sqlite3.connect = connected
            work()
            code = 0
        except BaseException:
            traceback.print_exc()
        finally:
            sys.stderr.flush()
            os._exit(code)
    code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    assert code in (0, 9), "it failed on its own"
    return code == 9
