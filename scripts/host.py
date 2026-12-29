"""Vademecum's hosted copy, in a virtual machine on this Mac (ADR 0047, docs/hosting.md).

  ./scripts/host.sh check                      is this Mac ready to host
  ./scripts/host.sh create                     make the machine, lock it down, install Vademecum
  ./scripts/host.sh library                    give it a copy of the director library, once
  ./scripts/host.sh library --replace          a newer copy, only while nobody is enrolled
  ./scripts/host.sh open                       use it from this Mac only, while it has no public address
  ./scripts/host.sh tunnel                     give it its public address, through Tailscale
  ./scripts/host.sh offline                    take the public address away at once
  ./scripts/host.sh setting                    contact, terms and switches, and how to change them
  ./scripts/host.sh invite 5                   five messages to send, each with a code for one new person
  ./scripts/host.sh invite --for HANDLE        a code for someone who lost their passphrase
  ./scripts/host.sh people                     who waits to be let in, who is in, and until when
  ./scripts/host.sh enroll director HANDLE     let a registered person in
  ./scripts/host.sh enroll resident HANDLE... --through 2027-06-30
  ./scripts/host.sh suspend HANDLE...          shut people out at once
  ./scripts/host.sh graduate HANDLE...         end their access and keep their records
  ./scripts/host.sh resume HANDLE...           undo either of these two
  ./scripts/host.sh remove HANDLE              delete one person and all their records for good
  ./scripts/host.sh status                     what is running, and what needs you
  ./scripts/host.sh watch --on                 have this Mac look every 15 minutes and tell you (--off ends it)
  ./scripts/host.sh backup                     bring an encrypted copy of the records to this Mac
  ./scripts/host.sh backup --also FOLDER       and to another disk, from now on (--only-here ends it)
  ./scripts/host.sh backup --test              prove that the newest copies can be opened
  ./scripts/host.sh key                        store the key to copies that came from another Mac
  ./scripts/host.sh restore FILE               put a copy in place of the records
  ./scripts/host.sh deploy                     install the version in this checkout (--anyway with changes in it)
  ./scripts/host.sh lock                       record the package versions the tests run with
  ./scripts/host.sh start | stop
"""

from __future__ import annotations

import argparse
import fcntl
import getpass
import hashlib
import io
import json
import math
import os
import plistlib
import re
import secrets
import shlex
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time
import zlib
from base64 import b64decode, b64encode
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, nullcontext
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from urllib.parse import urlsplit

from deploy.vm import backup as copier
from deploy.vm import library as transfer

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "deploy/vm"
MACHINE = "vademecum"
LIMA = Path(os.environ.get("LIMA_HOME", Path.home() / ".lima")) / MACHINE
SETTINGS = "/etc/vademecum/vademecum.env"
PUBLISHED = "/etc/vademecum/public-address"       # The last one, also while it is off.
CURRENT = "/opt/vademecum/current"
COPIES = "/var/backups/vademecum"
BACKUPS = Path.home() / "Library/Application Support/Vademecum Director/Backups/Hosted"
KEEP_DAYS, KEEP_AT_LEAST = 14, 3
HELD = 7 * KEEP_AT_LEAST + 1  # With one copy a week, a deleted record is in none of them after this many days.
LOCAL = "http://127.0.0.1:8766"
TAG = "tag:web"
NAME = "study"  # Public. It appears in the address and in the public list of certificates.
SITE, LABEL = "local-director", "Residency library"
SEAL = b"VDMH1"
NEEDED, LOW = 8 * 1024**3, 5 * 1024**3  # Free disk on this Mac: to make the machine, and to keep it safely.
DATA = "/var/lib/vademecum"
BUILT = "apps/mcp/src/vademecum_mcp/widgets/app.html"  # The build writes this file anew every time.


class Stop(Exception):
    """Something the person has to know or do. Shown as one plain sentence."""


def say(text: str = "") -> None:
    print(text, flush=True)


# --- the machine -------------------------------------------------------------------------


def run(*command: str, quiet: bool = False, check: bool = True, **options) -> subprocess.CompletedProcess:
    if quiet:
        options.setdefault("stdout", subprocess.PIPE)
        options.setdefault("stderr", subprocess.PIPE)
    if "input" not in options:                    # Nothing here is typed into. What someone types is for this command.
        options.setdefault("stdin", subprocess.DEVNULL)
    done = subprocess.run(command, check=False, **options)
    if check and done.returncode:
        detail = (done.stderr or b"").decode(errors="replace").strip().splitlines()[-3:] if quiet else []
        raise Stop("\n".join([f"This step did not finish: {Path(command[0]).name} {command[1] if len(command) > 1 else ''}", *detail]))
    return done


def inside(*command: str, **options) -> subprocess.CompletedProcess:
    """One command as root inside the machine."""
    return run("limactl", "shell", "--workdir", "/", MACHINE, "sudo", *command, **options)


def told(*command: str, **options) -> str:
    return inside(*command, quiet=True, **options).stdout.decode().strip()


def as_vademecum(*command: str, **options) -> subprocess.CompletedProcess:
    """One command inside the machine as Vademecum's own account, which cannot reach a network."""
    return inside(
        "systemd-run", "--quiet", "--pipe", "--wait", "--collect", "--uid=vademecum", "-p", f"EnvironmentFile={SETTINGS}",
        "-p", "UMask=0077", "-p", "PrivateTmp=yes", "-p", "NoNewPrivileges=yes", "-p", "IPAddressDeny=any",
        "-p", "IPAddressAllow=localhost", "-p", "InaccessiblePaths=-/run/dbus -/run/systemd/resolve", *command, **options)


def own(*command: str, fine: int = 0) -> str:
    """A command of Vademecum's own. When it refuses, it says why, and that is the whole message."""
    done = as_vademecum(*command, quiet=True, check=False)
    if done.returncode not in (0, fine):
        reason = (done.stderr or done.stdout).decode(errors="replace").strip()
        if "invalid choice" in reason:
            reason = "The release in the machine is older than this command. Run ./scripts/host.sh deploy first."
        raise Stop(reason or "That did not work. If a copy or another change is at work in the machine, try again in a few minutes.")
    return done.stdout.decode()


def app(module: str, *arguments: str, lock: str = "--shared") -> str:
    command = (f"{CURRENT}/venv/bin/python", "-m", module, *arguments)
    # An operator enrollment can run even while the API is down. Serialize it with a library change.
    if module == "vademecum.pilot":
        return own("flock", lock, "--wait", "120", DATA, *command)
    return own(*command)


def copies(*arguments: str, fine: int = 0) -> str:
    step = ("/usr/bin/python3", "-I", "/opt/vademecum/bin/backup.py", *arguments)
    if arguments[0] not in ("test", "missing"):   # What moves records waits for a nightly copy or an enrollment to end.
        step = ("flock", "--exclusive", "--wait", "180", DATA, *step)
    return own(*step, fine=fine).rstrip()


def services(action: str) -> None:
    """Stop or start the desk. A start waits until it answers."""
    names = ("vademecum-gateway", "vademecum-api") if action == "stop" else ("vademecum-api", "vademecum-gateway")
    inside("systemctl", action, *names, quiet=True)
    if action == "start" and not answers():
        raise Stop("The desk did not start. Look with: limactl shell vademecum sudo journalctl -u vademecum-api -u vademecum-gateway -n 40")


def active(unit: str = "vademecum-gateway") -> bool:
    return told("systemctl", "is-active", unit, check=False) == "active"


def healthy(reply: subprocess.CompletedProcess) -> bool:
    """Require the gateway's whole health answer. Redirects and unrelated web pages can also satisfy curl --fail."""
    return reply.returncode == 0 and reply.stdout == b'{"status":"ok"}200'


def answers(*, starting: bool = True) -> bool:
    """Allow a minute for startup. A routine check needs one bounded request inside the machine."""
    retries = ("--retry", "60", "--retry-max-time", "60", "--retry-delay", "1", "--retry-connrefused") if starting else ()
    try:
        return healthy(inside("curl", "-fsS", "--noproxy", "*", "--connect-timeout", "2", "--max-time", "7",
                              "--max-filesize", "512", "--write-out", "%{http_code}", *retries, f"{LOCAL}/health",
                              quiet=True, check=False, timeout=75 if starting else 12))
    except subprocess.TimeoutExpired:
        return False


ASK = ("import json,sqlite3,sys; db=sqlite3.connect('file:/var/lib/vademecum/'+sys.argv[1]+'?mode=ro',uri=True); "
       "print(json.dumps(db.execute(sys.argv[2]).fetchall()))")


def asked(database: str, question: str) -> list[list]:
    """One question to a database in the machine, opened for reading."""
    return json.loads(as_vademecum("/usr/bin/python3", "-I", "-c", ASK, database, question, quiet=True).stdout)


def state() -> str:
    """Running, Stopped, or empty when there is no machine."""
    if not shutil.which("limactl"):
        return ""
    found = run("limactl", "list", "--format", "{{.Name}} {{.Status}}", quiet=True, check=False).stdout.decode()
    return dict(line.split(" ", 1) for line in found.splitlines() if " " in line).get(MACHINE, "")


def answering() -> bool:
    """Whether the machine does what it is told. One that is stuck still counts as running."""
    try:
        return state() == "Running" and inside("true", quiet=True, check=False, timeout=60).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def need_running() -> None:
    now = state()
    if not now:
        raise Stop("There is no hosted machine yet. Run ./scripts/host.sh create")
    if now != "Running":
        raise Stop("The hosted machine is stopped. Run ./scripts/host.sh start")


def public_address() -> str:
    found = re.search(r"^VADEMECUM_MCP_PUBLIC_URL=(\S+)", told("cat", SETTINGS), re.MULTILINE)
    return found.group(1) if found else LOCAL


# --- making it ---------------------------------------------------------------------------


def facts() -> list[tuple[bool, str]]:
    """What matters about this Mac, each with whether it is as it should be."""
    def output(*command: str) -> str:
        try:
            return run(*command, quiet=True, check=False).stdout.decode(errors="replace")
        except OSError:
            return ""

    free = shutil.disk_usage(Path.home()).free
    existing = bool(state())
    space = (f"Keep at least {LOW // 1024**3} GB free while hosting." if existing
             else f"Making the machine takes {NEEDED // 1024**3} GB, and it may grow to 20 GB.")
    vault = "FileVault is On" in output("fdesetup", "status")
    firewall = "enabled" in output("/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate")
    plugged = output("pmset", "-g", "custom").partition("AC Power:")[2]
    awake = re.search(r"^\s*sleep\s+0\b", plugged, re.MULTILINE) is not None
    version = re.search(r"\d+\.\d+", output("limactl", "--version") if shutil.which("limactl") else "")
    lima = version is not None and tuple(map(int, version.group().split("."))) >= (2, 3)
    apple, node = os.uname().machine == "arm64", shutil.which("npm") is not None
    return [
        (apple, "This Mac has an Apple chip, which the machine needs." if apple
         else "This Mac has an Intel chip. The machine needs a Mac with an Apple chip."),
        (free >= (LOW if existing else NEEDED), f"{free // 1024**3} GB of disk is free. {space}"),
        (vault, "FileVault encrypts the disk, so a stolen Mac gives nothing away." if vault
         else "FileVault is off. Turn it on in System Settings > Privacy & Security before hosting anyone's records."),
        (firewall, "The Mac's own firewall is on." if firewall
         else "The Mac's own firewall is off. Turn it on in System Settings > Network > Firewall. Hosting does not need it open."),
        (awake, "Plugged in, this Mac does not go to sleep by itself. Closing the lid still puts it to sleep." if awake
         else "This Mac sleeps even when plugged in, and the desk sleeps with it. Change that in System Settings > Battery > Options."),
        (lima, "Lima, which runs the machine, is installed." if lima else "Lima 2.3 or newer is missing. Install it with: brew install lima"),
        (node, "Node is installed, which builds the desk." if node else "Node is missing. It builds the desk. Install it with: brew install node"),
    ]


def check() -> None:
    for fine, text in facts():
        say(("  ok    " if fine else "  look  ") + text)


def create(revision: str) -> None:
    missing = [text for n, (fine, text) in enumerate(facts()) if not fine and n in (0, 1, 2, 5, 6)]
    if missing:
        raise Stop("\n".join(missing))
    if not state():
        say("Making the virtual machine. The first time downloads Debian, about 400 MB.")
        run("limactl", "create", "--tty=false", f"--name={MACHINE}", str(KIT / "machine.yaml"), quiet=True)
        run("limactl", "prune", quiet=True, check=False)       # The downloaded image, 1.5 GB, is not needed again.
    # A Time Machine disk may not be encrypted. The sealed copies from `backup` are what it should keep.
    run("tmutil", "addexclusion", str(LIMA), quiet=True, check=False)
    boot()
    run("limactl", "autostart", "enable", MACHINE, quiet=True)
    deploy(revision)
    say("\nThe machine is ready and starts again when you sign in to this Mac. Nobody else can reach it yet.")
    say("Next: ./scripts/host.sh library")


def boot() -> None:
    if not state():
        raise Stop("There is no hosted machine yet. Run ./scripts/host.sh create")
    if state() != "Running":
        run("limactl", "start", "--tty=false", MACHINE, quiet=True)
    say("The hosted machine is running.")


def start() -> None:
    boot()
    if not at_rest():
        raise Stop("A restore or another change may still be at work in the machine, so the desk was not started.\n"
                   "Run ./scripts/host.sh start again in a few minutes.")
    if unfinished():
        say(copies("finish"))
        reopen()
    else:
        services("start")
        say("The desk is on.")


def stop() -> None:
    need_running()
    run("limactl", "stop", MACHINE, quiet=True)
    say("The hosted machine is stopped. Nobody can reach it until you start it.")


def wheels(folder: Path) -> None:
    """Built from a clean copy, so nothing left over in the checkout gets in."""
    with TemporaryDirectory() as temporary:
        for name in ("api", "mcp"):
            source = Path(temporary) / name
            shutil.copytree(ROOT / "apps" / name / "src", source / "src", ignore=shutil.ignore_patterns("*.egg-info", "__pycache__"))
            shutil.copy(ROOT / "apps" / name / "pyproject.toml", source)
            run(sys.executable, "-m", "pip", "wheel", "--quiet", "--disable-pip-version-check", "--no-deps",
                "--wheel-dir", str(folder), str(source), quiet=True)


def send(folder: Path, place: str) -> None:
    """A folder into the machine, through its console. Nothing is ever shared."""
    packed = io.BytesIO()

    def plain(item: tarfile.TarInfo) -> tarfile.TarInfo:
        item.uid = item.gid = 0
        item.uname = item.gname = "root"
        return item

    with tarfile.open(fileobj=packed, mode="w:gz", compresslevel=6) as pack:
        pack.add(folder, arcname=".", filter=plain)
    inside("rm", "-rf", place, quiet=True)
    inside("install", "-d", "-m", "0700", place, quiet=True)
    inside("tar", "-xz", "-C", place, input=packed.getvalue(), quiet=True)


def version(anyway: bool) -> str:
    """The commit a release is named after. Said and checked before anything is built, so that the name is true."""
    def git(*words: str, **options) -> str:
        return run("git", *words, cwd=ROOT, quiet=True, **options).stdout.decode().rstrip()

    commit, branch = git("rev-parse", "--short", "HEAD", check=False) or "unknown", git("branch", "--show-current", check=False) or "none"
    changed = ["   No commit was found here."]
    if commit != "unknown":
        changed = git("status", "--porcelain", "--", ".", f":(exclude){BUILT}").splitlines()
    say(f"Installing the branch {branch} at commit {commit}{', with changes that are in no commit' if changed else ''}.")
    if changed and not anyway:
        raise Stop("\n".join(["This folder differs from that commit, so the release would have a wrong name. Nothing was built.",
                              *changed[:10], "Commit the changes first, or add --anyway to install the folder as it is."]))
    return f"{commit}-changed" if changed else commit


OLDER = ("The machine runs a newer version than this folder has, and an older one cannot open its records. Nothing changed there.\n"
         "Use the folder with the newer version, or bring this one up to date first.")


def not_older() -> None:
    """An installation begins with the machine's own programs and services. From an older folder it would replace those,
    and then its release could not start. So this is asked before anything is built."""
    from vademecum.db import COMMON_DATABASE_FILENAME, common_migrations_dir
    from vademecum.db.migrate import discover

    try:
        applied = asked(COMMON_DATABASE_FILENAME, "SELECT version, checksum FROM schema_migrations")
    except Stop:
        return                                    # There are no records yet.
    if {tuple(step) for step in applied} - {(step.version, step.checksum) for step in discover(common_migrations_dir())}:
        raise Stop(OLDER)


def named(lock: Path) -> dict[str, str | None]:
    """The packages in a lock file of npm with their versions, without those that only other computers may need."""
    packages = json.loads(lock.read_text())["packages"] if lock.exists() else {}
    return {place: one.get("version") for place, one in packages.items() if place and not one.get("optional")}


def deploy(revision: str) -> None:
    need_running()
    if unfinished():
        raise Stop("A restore is not finished. Run ./scripts/host.sh start first.")
    not_older()
    say("Building the desk and the server from this checkout.")
    web = ROOT / "apps/web"
    if named(web / "package-lock.json") != named(web / "node_modules/.package-lock.json"):
        run("npm", "ci", "--no-audit", "--no-fund", cwd=web, quiet=True)      # A new folder has none, an older one may have others.
    run("npm", "run", "build", cwd=web, quiet=True)
    with TemporaryDirectory() as temporary:
        release = Path(temporary) / "release"
        shutil.copytree(KIT, release, ignore=shutil.ignore_patterns("tests", "__pycache__", "machine.yaml"))
        shutil.copytree(ROOT / "apps/web/dist", release / "desk")
        shutil.copy(ROOT / "scripts/voices.sh", release)
        wheels(release)
        (release / "RELEASE").write_text(f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{revision}\n")
        send(release, "/root/release")
    say("Installing it in the machine. The first time also downloads the podcast voices, about 360 MB.")
    installed = inside("bash", "/root/release/release.sh", check=False).returncode == 0
    inside("rm", "-rf", "/root/release", quiet=True)
    if not installed:
        raise Stop("The installation did not finish. The lines above say why, and ./scripts/host.sh status shows which release runs.")


def lock() -> None:
    """Ask the machine which files match this Mac's tested versions, and record their digests."""
    need_running()
    frozen = run(sys.executable, "-m", "pip", "freeze", "--exclude-editable", quiet=True).stdout.decode()
    with TemporaryDirectory() as temporary:
        folder = Path(temporary)
        wheels(folder)
        api, mcp = (next(folder.glob(f"vademecum_{name}-*.whl")).name for name in ("api", "mcp"))
        (folder / "tested.txt").write_text("\n".join(line for line in frozen.splitlines() if re.fullmatch(r"[\w.-]+==\S+", line)))
        send(folder, "/root/lock")
    told("python3", "-m", "venv", "/root/lock/venv")
    report = json.loads(told(
        "/root/lock/venv/bin/python", "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--dry-run",
        "--ignore-installed", "--only-binary", ":all:", "--report", "-", "-c", "/root/lock/tested.txt",
        f"/root/lock/{api}[voices]", f"/root/lock/{mcp}"))
    told("rm", "-rf", "/root/lock")
    lines = [
        f"{item['metadata']['name'].lower()}=={item['metadata']['version']} "
        f"--hash=sha256:{item['download_info']['archive_info']['hashes']['sha256']}"
        for item in report["install"] if item["download_info"]["url"].startswith("https://files.pythonhosted.org/")
    ]
    if len(lines) != len(report["install"]) - 2:
        raise Stop("A package would come from somewhere other than the Python Package Index. Nothing was recorded.")
    (KIT / "requirements.txt").write_text(
        "# The packages the hosted machine installs: the versions this checkout's tests run with, and the\n"
        "# digest of each file. Written by ./scripts/host.sh lock. Anything else is refused.\n"
        + "\n".join(sorted(lines)) + "\n")
    say(f"Recorded {len(lines)} packages in deploy/vm/requirements.txt.")
    say('Next: git commit -m "Update the packages" deploy/vm/requirements.txt')
    say("Then: ./scripts/host.sh deploy")


# --- the library and the people -------------------------------------------------------------


def hosted_library(original: Path, copy: Path) -> dict[str, int]:
    """A checked copy without anyone's sign-in. The original is opened for reading only."""
    from vademecum.db import MigrationError, connect, prepare_common_database

    from scripts import director_library as local

    with closing(sqlite3.connect(f"{original.as_uri()}?mode=ro", uri=True)) as live, closing(sqlite3.connect(copy)) as db:
        live.backup(db)
    try:
        prepare_common_database(copy)
    except MigrationError:
        raise Stop("This checkout and the library on this Mac do not match. Nothing was sent.") from None
    with closing(connect(copy)) as db:
        if [tuple(row) for row in db.execute("SELECT id, status FROM sites")] != [(SITE, "active")]:
            raise Stop("That is not the director library.")
        for table in ("site_residents", "proposal_review_turns"):
            db.execute(f"DELETE FROM {table}")  # noqa: S608 - two fixed names
        db.execute("UPDATE sites SET name = ? WHERE id = ?", (LABEL, SITE))
        db.commit()
        if local.verify(db, copy.parent):
            raise Stop("The library did not pass its checks. Run ./scripts/dev.sh --library --verify")
        totals = local.summary(db)
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("VACUUM")
    return totals


# Every change to the hosted library needs an enrolled account, and an enrollment is never removed, only ended.
BUILT_ON = "SELECT count(*) FROM site_residents"
LIBRARY_TOTALS = (
    "SELECT count(*), coalesce(sum(status='active'),0), coalesce(sum(status='held'),0),"
    " (SELECT count(*) FROM context_passages) FROM knowledge_documents"
)
WAITING = "SELECT count(*) FROM source_proposals WHERE status = 'proposed'"
ENROLLED = ("Someone is enrolled in the hosted copy. A newer copy would undo what they have done.\n"
            "Add sources in its browser desk instead.")
RELEASED = ("import json; from vademecum.db import common_migrations_dir; from vademecum.db.migrate import discover; "
            "print(json.dumps({str(step.version): step.checksum for step in discover(common_migrations_dir())}))")


def opens_there(copy: Path) -> None:
    """Refuse a copy that the release in the machine could not open. The desk would not start on it."""
    released = json.loads(own(f"{CURRENT}/venv/bin/python", "-I", "-c", RELEASED))
    with closing(sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)) as db:
        here = {str(version): checksum for version, checksum in db.execute("SELECT version, checksum FROM schema_migrations")}
    if released != here:
        raise Stop(OLDER if here.items() < released.items() else
                   "The hosted release and this library do not have matching database migrations.\n"
                   "Run ./scripts/host.sh deploy first, then this again. Nothing changed in the machine.")


def library(replace: bool = False) -> None:
    """Once. A newer copy may take its place only while nothing has been built on the first."""
    from vademecum.db import COMMON_DATABASE_FILENAME as FILENAME

    from scripts import director_library as local

    need_running()
    if asked(FILENAME, "SELECT 1 FROM sites LIMIT 1"):
        if not replace:
            raise Stop("The hosted copy already has a library, and residents' work builds on it. Add sources in its browser desk instead.\n"
                       "While nobody is enrolled yet, ./scripts/host.sh library --replace brings a newer copy from this Mac.")
        if asked(FILENAME, BUILT_ON)[0][0]:
            raise Stop(ENROLLED)
    original = local.BASE / "Library" / FILENAME
    root = original.parent
    if (root.is_symlink() or local.BASE.is_symlink()
            or any(p.is_symlink() or not p.is_file() for p in (original, root / ".hosted-pilot", root / ".local-director"))):
        raise Stop("The dedicated director library on this Mac is missing or incomplete. See docs/director-library.md")
    with TemporaryDirectory() as temporary:
        copy = Path(temporary) / FILENAME
        totals = hosted_library(original, copy)
        opens_there(copy)
        data = copy.read_bytes()
    args = (secrets.token_hex(16), hashlib.sha256(data).hexdigest(), "replace" if replace else "once")
    step = ("/usr/bin/python3", "-I", "/opt/vademecum/bin/library.py")
    received = as_vademecum(*step, "receive", *args, input=data, quiet=True, check=False)
    if received.returncode:
        raise Stop("The copy did not arrive whole. The current library is unchanged. Check the release and disk space.")

    say("Checking the copy and restarting the desk inside the machine. This can take a minute.")
    # No console pipe or terminal. Once started, this service owns the restart even if we lose the console.
    try:
        result = inside(
            "systemd-run", "--quiet", "--wait", "--collect", f"--unit=vademecum-library-{args[0]}",
            "-p", "IPAddressDeny=any", "-p", "IPAddressAllow=localhost", "-p", "UMask=0077",
            *step, "install", *args, quiet=True, check=False,
        )
    except KeyboardInterrupt:
        raise Stop("The machine may still be restarting the desk. Check ./scripts/host.sh status before retrying.") from None
    if result.returncode:
        journal = ("Check the machine with limactl shell vademecum sudo journalctl "
                   f"-u vademecum-library-{args[0]} -u vademecum-api -u vademecum-gateway -n 40")
        raise Stop({
            transfer.ENROLLED: ENROLLED,
            transfer.OCCUPIED: "The machine already has a library. Nothing was replaced.",
            transfer.BUSY: "The machine could not take the library offline. Check ./scripts/host.sh status before retrying.",
            transfer.INCOMPLETE: "The copy did not arrive whole. The current library is unchanged.",
            transfer.PENDING: f"A previous library is still at {transfer.BEFORE}. Keep it until you check the desk. {journal}",
            transfer.REVERTED: f"The desk did not start with the newer library, so the one before it is back in place. {journal}",
            transfer.UNHEALTHY: f"The desk did not start. Keep any recovery copy at {transfer.BEFORE}. {journal}",
        }.get(result.returncode, f"The library change could not be confirmed. Check ./scripts/host.sh status. {journal}"))
    actual = asked(FILENAME, LIBRARY_TOTALS)
    if actual != [[totals[key] for key in ("documents", "active", "held", "eligible_passages")]]:
        raise Stop("The desk restarted but the hosted counts differ from the snapshot. Check the library before using it.")
    say(f"The hosted library has {library_summary(actual[0])}.")
    say("The library on this Mac was only read. From now on the hosted copy is the one residents' bundles come from.")
    say("Next: ./scripts/host.sh backup, while nobody is enrolled. Then ./scripts/host.sh open, and invite for your own director account.")


def library_summary(counts: list[int]) -> str:
    documents, active, held, eligible = counts
    noun = "source" if documents == 1 else "sources"
    return f"{documents:,} {noun}, {active:,} active, {held:,} on hold, {eligible:,} eligible sections"


def reference(code: str) -> str:
    """Tells a message and the person who used it apart from the others. Taken from the digest the machine keeps."""
    return hashlib.sha256(code.encode()).hexdigest()[:6].upper()


INVITATION = """\
You are invited to Vademecum. You flag what you want to understand better, and your own AI assistant builds
you a short lesson on it, starting from your program's library.

Your code: {code}
It works once, within seven days. Keep it to yourself.
Reference, if you have a question: {reference}

To start:
1. Open {address}/login and go to First time here.
2. Type the code. Choose a handle, which is your name for signing in, and a passphrase of at least 12 characters.
3. Wait until you are let in. The desk stays closed until then.
4. In Claude or ChatGPT, add a custom connector with the address {address}/mcp
   Sign in there with the same handle and passphrase.

Before you start, know this:
- What your assistant reads in Vademecum becomes part of your conversation with it, under the terms of your
  own Claude or ChatGPT account.
- Vademecum is for general learning questions. Never write about a patient.
- No page shows your records to your program. The person who runs the server could technically open them.
- You can delete your records at any time. Copies keep them for a few weeks more.
"""


def invite(number: int, handle: str | None) -> None:
    need_running()
    address = public_address()
    if address == LOCAL and number > 1:
        raise Stop("Only this Mac can reach the desk, so nobody could use these. First run ./scripts/host.sh tunnel")
    for count in range(1, number + 1):
        found = re.search(r"shown once\): (\S+)", app("vademecum_mcp", "invite", *(["--for", handle] if handle else [])))
        if not found:
            raise Stop("No code was made.")
        code = found.group(1)
        if handle:
            say(f"Invite code: {code}")
            say(f"One use, within seven days. Send it privately. They open {address}/login and go to First time here.")
            say(f"They type the handle {handle} and choose a new passphrase. That ends every session they had.")
        elif address == LOCAL:
            say(f"Invite code: {code}    Reference: {reference(code)}")
            say(f"One use, within seven days, and only on this Mac. Open {LOCAL}/login and go to First time here.")
        else:
            say(f"--- Message {count} of {number}. Send it privately to one person, and note who got reference {reference(code)}. ---\n")
            say(INVITATION.format(code=code, reference=reference(code), address=address))
    if not handle:
        say("Whoever has registered is listed first by ./scripts/host.sh people, with the reference. Let them in with enroll.")


class Person(NamedTuple):
    handle: str
    registered: str
    seen: str
    reference: str | None
    role: str = ""
    status: str = ""
    last: str | None = None

    def over(self) -> bool:
        """Whether the last day has passed. Access goes on until noon UTC on the day after it."""
        return self.last is not None and self.last < f"{datetime.now(UTC) - timedelta(hours=12):%Y-%m-%d}"


def everyone() -> list[Person]:
    """Who has registered, with the enrollment of those who have one."""
    from vademecum.db import COMMON_DATABASE_FILENAME as FILENAME

    enrolled = {account: rest for account, *rest in asked(
        FILENAME, "SELECT resident_id, role, status, date(access_ends_at, '-1 day') FROM site_residents")}
    return [Person(*rest, *enrolled.get(account, ())) for account, *rest in asked(
        "mcp/access.sqlite3",
        "SELECT l.id, l.handle, date(l.created_at, 'localtime'), date(l.last_sign_in, 'localtime'),"
        " (SELECT upper(substr(i.code_hash, 1, 6)) FROM invites i WHERE i.used_by = l.id AND i.learner_id IS NULL)"
        " FROM learners l ORDER BY l.handle")]


def people() -> None:
    need_running()
    known, soon = everyone(), f"{datetime.now(UTC) + timedelta(days=30):%Y-%m-%d}"
    if not known:
        say("Nobody has registered yet. ./scripts/host.sh invite makes a code.")
        return
    waiting = [person for person in known if not person.role]
    for person in waiting:
        say(f"{person.handle:<24} WAITS to be let in. Reference {person.reference or 'unknown'}. Registered {person.registered}")
    ending = []
    for person in known:
        if person.role:
            now = "ended" if person.over() and person.status == "active" else person.status
            through = f", through {person.last}" if person.last else ""
            say(f"{person.handle:<24} {person.role:<9} {now}{through}. Last signed in {person.seen}")
            if now == "active" and person.last and person.last <= soon:
                ending.append(f"{person.handle} ({person.last})")
    say(f"\n{len(waiting)} waiting to be let in{'. Run ./scripts/host.sh enroll resident HANDLE --through 2027-06-30' if waiting else ''}")
    say(f"Access ends within 30 days: {', '.join(ending) or 'nobody'}")


def each(handles: list[str], step: Callable[[str], None]) -> int:
    """One after the other. A handle that does not work is named, and the others go through."""
    failed = 0
    for handle in handles:
        try:
            step(handle)
        except Stop as reason:
            print(f"{handle}: {reason}", file=sys.stderr)
            failed = 1
    return failed


FIRST = ("Nobody is enrolled yet. The first enrollment, also your own, ends the chance to send a newer library from this Mac.\n"
         "Finish the library first, send it, and run ./scripts/host.sh backup. See docs/hosting.md, Before the first enrollment.")


def enroll(role: str, handles: list[str], through: str | None, yes: bool = False) -> int:
    from vademecum.db import COMMON_DATABASE_FILENAME as FILENAME

    need_running()
    if role == "resident" and not through:
        raise Stop("Give a resident's last day, for example --through 2027-06-30")
    known, doubts = {person.handle: person for person in everyone()}, []
    if not asked(FILENAME, BUILT_ON)[0][0]:
        doubts.append(FIRST)
    directors = [handle for handle, person in known.items() if person.role == "director" and person.status != "graduated"]
    new = [handle for handle in dict.fromkeys(handles) if handle in known and not known[handle].role]  # The others are renewed or refused.
    if role == "director" and new and len(directors + new) > 1:
        doubts.append(f"This makes {len(directors + new)} directors: {', '.join(directors + new)}. A director can change the library for "
                      "everyone, and a role stays for good.")
    if doubts and not yes:
        say("\n".join(doubts))
        if not typed("yes"):
            raise Stop("Nobody was enrolled.")

    def let_in(handle: str) -> None:
        try:
            app("vademecum.pilot", "--site", SITE, "enroll", "--role", role, "--handle", handle,
                *(["--through", through] if through else []))
        except Stop:
            person = known.get(handle)
            if person and person.role == role and person.status != "active":
                raise Stop(f"This person {'was shut out' if person.status == 'suspended' else 'has graduated'}. "
                           f"Run ./scripts/host.sh resume {handle} first, then this again.") from None
            if not person or person.role in ("", role):
                raise
            raise Stop(f"This is a {person.role} already, and a role stays for good. To change it, run ./scripts/host.sh remove "
                       f"{handle} (deletes their records) or ./scripts/host.sh suspend {handle} (they choose a new handle), and send a "
                       "new code with ./scripts/host.sh invite.") from None
        say(f"{handle} is in as a {role}{f', through {through}' if through else ''}. They can use the desk now.")

    return each(handles, let_in)


def member(handles: list[str], status: str) -> int:
    need_running()

    def change(handle: str) -> None:
        app("vademecum.pilot", "--site", SITE, "member-status", "--handle", handle, status)
        if status == "suspended":
            say(f"{handle} is shut out, and every session of theirs has ended. Their records are untouched.")
        elif status == "graduated":
            say(f"{handle} has graduated. Their access and every session have ended. Their records stay until you remove them.")
        else:
            person = next(person for person in everyone() if person.handle == handle)
            if person.over():
                say(f"{handle} is not shut out any more, but their last day was {person.last}, so their access is still over.")
                say(f"Renew it with ./scripts/host.sh enroll {person.role} {handle} --through 2027-06-30")
            else:
                say(f"{handle} may sign in again.")

    return each(handles, change)


def remove(handle: str) -> None:
    need_running()
    if handle not in (person.handle for person in everyone()):
        raise Stop("Nobody has registered with that handle. Nothing changed. ./scripts/host.sh people lists everyone.")
    say(f"This deletes all records of {handle}, their sign-in and every session, for good. Nobody can undo it.")
    say("They can save their own records first, in the desk. The desk is off for a few seconds meanwhile.")
    if not typed(handle):
        raise Stop("Nothing changed.")
    serving = active()
    try:
        services("stop")
        # No copy may begin meanwhile. It would be newer than the mark of this removal and still hold the sign-in.
        app("vademecum.pilot", "--site", SITE, "remove", "--handle", handle, lock="--exclusive")
    except (Stop, KeyboardInterrupt) as reason:
        raise Stop(f"{str(reason) or 'The removal may not be finished.'}\n"
                   "Run the same command again. It goes on where this one stopped.") from None
    finally:
        if serving:
            services("start")
    today = date.today()
    say(f"{handle} is removed. Copies on this Mac may hold their records until {today + timedelta(days=HELD)}, if it makes one every week.")
    say(f"A second disk keeps them until a backup reaches it after {today + timedelta(days=KEEP_DAYS + 1)}, and Time Machine keeps")
    say("encrypted ones for longer.")
    if copier.without(newest_inside()):
        say("While ./scripts/host.sh status says that someone's records are damaged, the last copy with those stays longer than that.")


def typed(word: str) -> bool:
    try:
        return input(f"Type {word} to go on: ").strip() == word
    except EOFError:
        return False


# --- reaching it ----------------------------------------------------------------------------


def open_here() -> None:
    need_running()
    if public_address() != LOCAL:
        raise Stop(f"The hosted copy has a public address. Open {public_address()}")
    with closing(socket.socket()) as probe:
        if probe.connect_ex(("127.0.0.1", 8766)) == 0:
            raise Stop("Something else on this Mac uses port 8766. Close it and try again.")
    say(f"Open {LOCAL} in a browser on this Mac. Nobody else can. Ctrl-C closes this door again.")
    try:
        run("ssh", "-F", str(LIMA / "ssh.config"), "-S", "none", "-N", "-o", "ExitOnForwardFailure=yes", "-o", "LogLevel=ERROR",
            "-L", "127.0.0.1:8766:127.0.0.1:8766", f"lima-{MACHINE}", check=False)
    except KeyboardInterrupt:
        say("\nClosed.")
    else:
        raise Stop("The door closed, because the machine stopped or restarted. Run ./scripts/host.sh open again.")


POLICY = f"""
Tailscale has to allow this machine first. Do these three once, in its admin pages:

 1. https://login.tailscale.com/admin/acls/file
    Add these two entries inside the outermost braces. If a name is already there, add to it.

      "tagOwners": {{"{TAG}": ["autogroup:admin"]}},
      "nodeAttrs": [{{"target": ["{TAG}"], "attr": ["funnel"]}}],

 2. On the same page, in the rule that lets everything talk to everything, change  "src": ["*"]
    to  "src": ["autogroup:member"]. Your own devices keep working. This machine gets no way to them.

 3. https://login.tailscale.com/admin/dns
    Turn on MagicDNS and HTTPS Certificates.
"""


def tailscale() -> dict:
    return json.loads(told("tailscale", "status", "--json", "--peers=false", check=False) or "{}")


def same_name(given: str, wanted: str) -> None:
    """Tailscale gives a second machine of one name a number, and so an address that no link and no assistant knows."""
    if given == wanted:
        return
    older = ""
    if re.fullmatch(rf"{re.escape(wanted)}-\d+", given):
        older = (f"Tailscale still lists an older machine named {wanted}. Remove it at https://login.tailscale.com/admin/machines,\n"
                 f"give this one the name {wanted} there, and run ./scripts/host.sh tunnel again.\n")
    raise Stop(f"Nothing was published. Tailscale calls this machine {given} and not {wanted}, so it would get another address.\n"
               f"{older}To use the name {given} all the same, run ./scripts/host.sh tunnel --name {given}")


def tunnel(name: str | None) -> None:
    need_running()
    if unfinished():
        raise Stop("A restore is not finished. Run ./scripts/host.sh start first.")
    if not asked("vademecum-common.sqlite3", "SELECT 1 FROM site_residents WHERE role = 'director' AND status = 'active'"):
        raise Stop("Make your own director account first, while only this Mac can reach the desk: ./scripts/host.sh open")
    inside("bash", "-s", input=(KIT / "tunnel.sh").read_bytes(), quiet=True)
    if tailscale().get("BackendState") != "Running":
        say(POLICY)
        say("Then open the link below, sign in to Tailscale and approve the machine. This waits for you.")
        joined = inside("tailscale", "up", f"--advertise-tags={TAG}", f"--hostname={name or NAME}", "--ssh=false", "--accept-routes=false",
                        "--accept-dns=false", "--netfilter-mode=off", check=False)
        if joined.returncode:
            raise Stop("Tailscale did not let the machine in. Check step 1, then run ./scripts/host.sh tunnel again.")
    me = tailscale().get("Self") or {}
    host = (me.get("DNSName") or "").rstrip(".")
    if not host or not {"funnel", "https"} <= set(me.get("CapMap") or {}):
        raise Stop(f"{POLICY}\nTailscale does not allow the public address yet. Then run ./scripts/host.sh tunnel again.")
    address = f"https://{host}"
    if name or address != told("cat", PUBLISHED, check=False):                # The one it had last was accepted then.
        same_name(host.partition(".")[0], name or me.get("HostName") or NAME)     # The second is what it was called when it joined.
    publish_as(address)
    inside("tee", PUBLISHED, input=address.encode(), quiet=True)
    inside("tailscale", "funnel", "--bg", "--yes", "8766", quiet=True)
    say("The public address is on. The first visit fetches its certificate, which can take a minute.")
    for _ in range(12):
        if reachable(host):
            say(f"Checked from outside your network: {address} answers.")
            say(f"Desk: {address}    For Claude or ChatGPT: {address}/mcp")
            return
        time.sleep(10)
    raise Stop(f"{address} does not answer yet. New names can take ten minutes. Then run ./scripts/host.sh status")


def publish_as(address: str) -> None:
    """The one address the desk answers to, signs people in at and tells assistants about."""
    inside("sed", "-i", f"s|^VADEMECUM_MCP_PUBLIC_URL=.*|VADEMECUM_MCP_PUBLIC_URL={address}|", SETTINGS, quiet=True)
    inside("systemctl", "try-restart", "vademecum-gateway", quiet=True)      # A desk that is off stays off. A restore may be at work.
    if active() and not answers():
        raise Stop("The desk did not start with its new address.")


def reachable(host: str) -> bool:
    """Through the public internet, like a resident. This Mac's own Tailscale would take a short cut."""
    looked_up = run("dig", "+short", "+time=3", "+tries=1", "@1.1.1.1", host, "A", quiet=True, check=False).stdout.decode()
    address = next((line for line in looked_up.split() if re.fullmatch(r"[\d.]+", line)), "")
    return bool(address) and healthy(run(
        "curl", "--silent", "--fail", "--noproxy", "*", "--max-time", "20", "--max-filesize", "512", "--write-out", "%{http_code}",
        "--resolve", f"{host}:443:{address}", f"https://{host}/health", quiet=True, check=False))


def offline() -> None:
    need_running()
    known = answering()
    if known:
        inside("tailscale", "funnel", "--https=443", "off", quiet=True, check=False)
        answer = inside("tailscale", "funnel", "status", quiet=True, check=False)
        if b"proxy" in answer.stdout:
            raise Stop("The public address is still on. Stop the machine instead: ./scripts/host.sh stop")
        # Tailscale comes with the first public address. A machine that never had one cannot answer and need not.
        known = not answer.returncode or f"PUBLIC_URL={LOCAL}" in told("cat", SETTINGS, check=False)
    if not known:
        raise Stop("The machine does not say whether the public address is off. Stop it instead: ./scripts/host.sh stop")
    say("The public address is off. Records and accounts are untouched. ./scripts/host.sh tunnel turns it on again.")
    if public_address() != LOCAL:
        publish_as(LOCAL)
    say("You can still use the desk from this Mac: ./scripts/host.sh open" if active()
        else "The desk is off too. ./scripts/host.sh start turns it on for this Mac.")


def reached(host: str) -> bool:
    """Asked twice. One lost answer is no outage."""
    if not reachable(host):
        time.sleep(5)
        return reachable(host)
    return True


def age(name: str) -> float:
    """Days since the time in the name of a copy or a release. Without one it is too old for anything."""
    stamp = re.search(r"\d{8}T\d{6}Z", name)
    try:
        return (datetime.now(UTC) - datetime.strptime(stamp.group(), "%Y%m%dT%H%M%S%z")) / timedelta(days=1) if stamp else math.inf
    except ValueError:
        return math.inf


def row(name: str, text: str) -> None:
    say(f"{name:<20} {text}")


def safeguards(row: Callable[[str, str], None], look: dict[str, str], *, incomplete: bool) -> None:
    """The last good copy can be recent even after the timer stops or the next run fails."""
    states = told("systemctl", "show", "--property=Id,ActiveState,UnitFileState,Result", "vademecum-backup.timer",
                  "vademecum-backup.service", "nftables.service", check=False)
    units = {}
    for group in states.split("\n\n"):
        fields = dict(line.split("=", 1) for line in group.splitlines() if "=" in line)
        units[fields.get("Id")] = fields
    for unit, label in (("vademecum-backup.timer", "Nightly timer"), ("nftables.service", "VM firewall")):
        details = units.get(unit, {})
        ready = details.get("ActiveState") == "active" and details.get("UnitFileState") == "enabled"
        row(label, "active and enabled" if ready else "inactive, disabled or unknown")
        if not ready:
            look[unit] = (f"{label} could not be confirmed active and enabled. Check it with "
                          f"limactl shell vademecum sudo systemctl status {unit}. Run ./scripts/host.sh deploy to install it again.")
    result = units.get("vademecum-backup.service", {}).get("Result")
    if result != "success" and not (result == "exit-code" and incomplete):
        look["last backup"] = ("The last backup job failed or its result is unknown. Check disk space and run "
                               "./scripts/host.sh backup before relying on the next nightly copy.")


def survey(row: Callable[[str, str], None]) -> dict[str, str]:
    """Look at everything. Returns what needs the operator, each under a name that stays the same, with the command that helps."""
    look = {}
    now = state()
    row("Machine", now or "not made yet")
    if now != "Running":
        return {"machine": "The hosted machine is not running, so nobody can use the desk. Run ./scripts/host.sh start"} if now else {}
    if not answering():
        return {"stuck": "The hosted machine is on but does not answer. Run ./scripts/host.sh stop, then ./scripts/host.sh start"}
    release = told("cat", f"{CURRENT}/RELEASE", check=False)
    row("Release", release or "none")
    if not release:
        return {"release": "Vademecum is not installed in the machine yet. Run ./scripts/host.sh create"}
    if age(release) > 60:
        look["release"] = ("This release is more than 60 days old, and its packages do not update by themselves. "
                           "What to do before ./scripts/host.sh lock and deploy is in docs/hosting.md under Update the packages.")
    beside = [KIT / name for name in ("backup.py", "library.py")]   # What the commands here talk to. A release puts them there.
    if told("cat", *(f"/opt/vademecum/bin/{file.name}" for file in beside), check=False) != "".join(map(Path.read_text, beside)).strip():
        look["version"] = ("The machine's own programs are of another version than this folder, so commands from here may not fit them. "
                           "If this folder has the newest version, run ./scripts/host.sh deploy. If not, use the one that has it.")
    changes = changing()
    for unit, name in (("vademecum-api", "Records and library"), ("vademecum-gateway", "Desk and assistant")):
        serving = active(unit)
        row(name, "running" if serving else "NOT RUNNING")
        if not serving and not changes:             # A library change stops them for a moment.
            look[unit] = f"{name}: not running. Run ./scripts/host.sh start"
    if unfinished():
        look["restore"] = "A restore is not finished, and the desk stays off until it is. Run ./scripts/host.sh start"
    if not changes and not look.keys() & {"vademecum-api", "vademecum-gateway", "restore"}:
        if answers(starting=False):
            row("Private health", "desk and records answer")
        else:
            row("Private health", "FAILED")
            look["health"] = ("The services are running but the private desk failed its health check. "
                              "Run ./scripts/host.sh status again and check both services before inviting anyone.")
    if changes:
        row("Library", "change in progress. Let it finish before another operation.")
    elif inside("test", "-e", str(transfer.BEFORE), quiet=True, check=False).returncode == 0:
        row("Library", f"the previous copy is still at {transfer.BEFORE}")
        look["library"] = ("The last library change left the previous library behind. Keep it, and see what happened with "
                           "limactl shell vademecum sudo journalctl -u 'vademecum-library-*' -n 40")
    else:
        try:
            row("Library", library_summary(asked(transfer.LIBRARY.name, LIBRARY_TOTALS)[0]))
            if waiting := asked(transfer.LIBRARY.name, WAITING)[0][0]:
                row("New material", f"{waiting} note{'' if waiting == 1 else 's'} on library texts wait{'s' if waiting == 1 else ''} "
                                    "for you or your assistant")
        except (Stop, ValueError, IndexError):
            row("Library", "counts unavailable. Check the release and services.")
            look["counts"] = "The library counts could not be read. Check the installed version with ./scripts/host.sh status"
    address = public_address()
    if address == LOCAL:
        row("Public address", "none. Only this Mac can reach it")
    else:
        on = reached(urlsplit(address).hostname or "")
        row("Public address", f"{address}  {'answers from outside' if on else 'DOES NOT ANSWER from outside'}")
        if not on:
            look["address"] = "The public address does not answer. If this Mac is online, run ./scripts/host.sh tunnel"
    here, there = shutil.disk_usage(Path.home()).free, re.search(r"\d+", told("df", "-B1", "--output=avail", "/", check=False))
    inner = f"{int(there.group()) / 1024**3:.1f}G" if there else "unknown"
    row("Free disk", f"{inner} in the machine, {here // 1024**3}G on this Mac")
    if here < LOW:
        look["mac disk"] = "This Mac's disk is nearly full. The machine fails when it is. Make room."
    if there and int(there.group()) < 2 * 1024**3:
        look["disk"] = ("The machine's own disk is nearly full. Make it larger: ./scripts/host.sh stop, then "
                        "limactl edit --set '.disk=\"40GiB\"' vademecum, then ./scripts/host.sh start")
    nightly = newest_inside()
    row("Newest copy", f"in the machine {nightly or 'none'}")
    if age(nightly) > 2:
        look["nightly"] = "The machine has no copy from the last two days. Run ./scripts/host.sh backup"
    if short := copier.without(nightly):          # Under the number, so that the watch also tells when it grows.
        look[f"damaged {short}"] = (f"The newest copy is not complete.{copier.lacking(short)} "
                                    f"Run ./scripts/host.sh backup to see whether that is still so. {DAMAGED}")
    safeguards(row, look, incomplete=bool(short))
    if not changes and not look.keys() & {"version", "restore"}:
        try:
            missing = int(copies("missing"))
        except (ValueError, Stop):
            look["inventory"] = "The machine could not check for missing workspace files. Run ./scripts/host.sh status again."
        else:
            if missing and not short:
                look[f"missing {missing}"] = (f"Missing or empty workspace files found ({missing}). "
                                              f"Run ./scripts/host.sh backup to protect the last usable copy. {DAMAGED}")
    sealed = newest_sealed()
    row("", f"on this Mac    {sealed.name if sealed else 'none'}")
    if sealed is None or age(sealed.name) > 8:
        look["sealed"] = "This Mac has no copy from the last eight days. Run ./scripts/host.sh backup"
    try:
        if also := second():
            disk = Path(also["folder"])
            if age(also["newest"]) > 30:
                look["second"] = f"The copies in {disk} are more than 30 days old. Plug in that disk and run ./scripts/host.sh backup"
            if disk.is_dir():
                secondary_file(also)
                place = "same volume as this Mac" if on_mac(disk) else "another volume"
                row("", f"in {disk}  {also['newest']} ({place})")
            else:
                row("", f"second folder offline. Last sent {also['newest']}")
        else:
            row("Second copy", "no destination configured")
    except (OSError, Stop):
        look.setdefault("second", "The second backup location or its last file is missing or changed. "
                                  "Check the disk and run ./scripts/host.sh backup --test")
    if told("bash", "-c", "test -e /run/reboot-required && echo yes || true"):
        row("Updates", "a restart is due and happens at 04:30")
    tried = told("bash", "-c", "journalctl -k --since -7days -g 'vademecum blocked going out' --no-pager -q | wc -l")
    if tried != "0":
        look["traffic"] = (f"Vademecum tried to reach the internet {tried} times this week and was stopped. It never should. "
                           "Run ./scripts/host.sh offline and find out why.")
    return look


def changing() -> bool:
    """Whether a library change is at work in the machine. It goes on even if the window that began it is closed."""
    return bool(told("systemctl", "list-units", "vademecum-library-*.service", "--no-legend", "--state=activating,active"))


def status() -> int:
    look = survey(row) | watching(row)
    for text in look.values():
        row("LOOK", text)
    return 1 if look else 0


# --- settings -------------------------------------------------------------------------------


class Choice(NamedTuple):
    variable: str
    about: str
    first: str = ""                               # Only a switch has this: what comes before anyone turns it on.


# Nothing else in the settings file can be changed from here.
CHOICES = {
    "contact": Choice("VADEMECUM_SUPPORT_CONTACT", "Whom residents can ask: an email address, a phone number or a web address. "
                      "Shown on the sign-in pages and the desk."),
    "terms": Choice("VADEMECUM_TERMS_URL", "The https address of the program's own terms. Shown in the same places."),
    "topics": Choice("VADEMECUM_REVIEW_TOPICS_ENABLED", "The weekly list of topics that residents share.",
                     "The director has to approve the list of topics before residents see it. See docs/hosted-pilot.md."),
    "questions": Choice("VADEMECUM_QUESTIONS_ENABLED", "Short practice questions on a finished bundle.",
                        "They need a trial with real assistants before residents get them. See docs/hosted-pilot.md."),
}


def choices() -> dict[str, Choice]:
    """Those that the settings file of this version names."""
    named = (KIT / "vademecum.env").read_text()
    return {name: choice for name, choice in CHOICES.items() if choice.variable in named}


def fitting(name: str, text: str) -> str:
    """What to write for this value. Whatever the services would ignore or read differently is refused."""
    from vademecum.config import web_address

    value = text.strip()
    if CHOICES[name].first:
        if value not in ("on", "off", ""):
            raise Stop("Write on or off. Nothing changed.")
        return "true" if value == "on" else ""
    if not value.isprintable() or len(value) > 300 or re.search(r"[<>\"'\\]", value):
        raise Stop("This is too long, or it has a line break, a quotation mark or another sign that does not belong there. "
                   "Nothing changed.")
    if value and (name == "terms" or "://" in value) and not web_address(value):
        raise Stop("Write only the web address, with https:// at its beginning. Nothing changed.")
    return value


def shown(name: str, value: str) -> str:
    if CHOICES[name].first:
        return "on" if value.lower() in ("true", "1", "on", "yes") else "off"
    return value or "not set"


def written(text: str, variable: str) -> str:
    """The value in the settings file as the services read it: the last of several, and without quotes around it."""
    return (re.findall(rf"^[ \t]*{variable}[ \t]*=(.*)", text, re.MULTILINE) or [""])[-1].strip().strip("\"'")


def write(variable: str, value: str) -> None:
    """This one setting and no other. When the connection is lost on the way, the file stays as it was."""
    text = re.sub(rf"^[ \t]*{variable}[ \t]*=.*\n?", "", told("cat", SETTINGS) + "\n", flags=re.MULTILINE)
    data, new = (text + (f"{variable}={value}\n" if value else "")).encode(), f"{SETTINGS}.new"
    step = f"cat > {new} && [ $(wc -c < {new}) -eq {len(data)} ] && chmod 0644 {new} && mv {new} {SETTINGS}"
    inside("bash", "-c", step, input=data, quiet=True)


def restarted() -> bool:
    """Whether the desk answers with the settings as they are now. The API and the gateway read them when they start."""
    inside("systemctl", "restart", "vademecum-api", "vademecum-gateway", quiet=True, check=False)
    return answers()


def setting(name: str | None, value: str | None) -> None:
    from vademecum_mcp.auth.pages import contact_link

    need_running()
    text = told("cat", SETTINGS)
    if name is None or value is None:
        for one, choice in choices().items():
            say(f"{one:<10} {shown(one, written(text, choice.variable))}\n{'':<10} {choice.about}")
        say('\nTo change one: ./scripts/host.sh setting contact "name@example.org". Empty quotes "" remove it. A switch takes on or off.')
        return
    choice, value = CHOICES[name], fitting(name, value)
    old = written(text, choice.variable)
    # Both stop the desk and start it again themselves. A restart meanwhile would open records that are being moved.
    if inside("flock", "--shared", "--wait", "180", DATA, "true", quiet=True, check=False).returncode or unfinished():
        raise Stop("A restore or a change of the library is not finished. Nothing changed. Run ./scripts/host.sh status")
    if value and choice.first:
        say(choice.first)
    say("Restarting the desk. It is off for a few seconds.")
    try:                                          # Also when it was set like that before. That try may have been cut off.
        write(choice.variable, value)
        started = back = restarted()
        if not started and value != old:
            write(choice.variable, old)
            back = restarted()
    except (KeyboardInterrupt, Stop) as cut:
        raise Stop(f"{cut}\nThe desk may be off. Run the same command again.".strip()) from None
    if not started and value == old:
        raise Stop("It was set like that before, and the desk does not start with it. Set another value, or run ./scripts/host.sh status")
    if not started:
        raise Stop("The desk did not start with it, so the old value is back."
                   + ("" if back else " It does not start with that one either. Run ./scripts/host.sh status"))
    say(f"Done. {name}: {shown(name, value)}")
    if name == "contact" and value and "<a " not in contact_link(value):
        say("Residents see it as plain words and not as a link, because it is no email address, phone number or https address.")


# --- the watch --------------------------------------------------------------------------------

AGENT = Path.home() / "Library/LaunchAgents/com.vademecum.hosted-watch.plist"
NOTICE = ("osascript", "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "Vademecum"', "-e", "end run")
LOST = ("The Vademecum folder was moved or deleted, so nobody watches the hosted copy. "
        "Run ./scripts/host.sh watch --on in its new place.")
# launchd runs this and not the checkout itself, which cannot report that it is gone.
GUARD = f"""if [ -x "$1/apps/api/.venv/bin/python" ]; then rm -f "$2"; exec "$1/scripts/host.sh" watch --now; fi
[ -e "$2" ] || {{ touch "$2"; exec {shlex.join((*NOTICE, LOST))}; }}"""


def launchctl(*words: str) -> bool:
    return run("launchctl", *words, quiet=True, check=False).returncode == 0


def notify(text: str) -> None:
    run(*NOTICE, text, quiet=True, check=False)


def watch_on() -> None:
    """The only thing that installs the watch."""
    BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    with AGENT.open("wb") as file:
        plistlib.dump({
            "Label": AGENT.stem,
            "ProgramArguments": ["/bin/sh", "-c", GUARD, "watch", str(ROOT), str(BACKUPS / "watch.lost")],
            "EnvironmentVariables": {"LIMA_HOME": str(LIMA.parent)},
            "StartInterval": 900, "RunAtLoad": True, "ProcessType": "Background",
            "AbandonProcessGroup": True,           # A round can open the connection to the machine that other commands share.
        }, file)
    (BACKUPS / "watch.json").unlink(missing_ok=True)
    launchctl("bootout", f"gui/{os.getuid()}", str(AGENT))      # The one from before, if any.
    if not launchctl("bootstrap", f"gui/{os.getuid()}", str(AGENT)):
        raise Stop("macOS did not accept the watch. Look in System Settings > General > Login Items & Extensions, then try again.")
    notify("The watch is on. Warnings about the hosted copy appear like this.")
    say("The watch is on. Every 15 minutes it checks what ./scripts/host.sh status checks, and once a week it makes a copy.")
    say("A notice should have appeared just now. If not, allow notifications for Script Editor in System Settings.")


def watch_off() -> None:
    launchctl("bootout", f"gui/{os.getuid()}", str(AGENT))
    AGENT.unlink(missing_ok=True)
    say("The watch is off. Nobody checks the hosted copy or makes the weekly copy now, except you.")


def remember(name: str, what: dict) -> None:
    """A note beside the copies, written whole or not at all."""
    part = BACKUPS / f"{name}.part"
    part.write_text(json.dumps(what))
    os.replace(part, BACKUPS / name)


def last_round() -> dict:
    try:
        return json.loads((BACKUPS / "watch.json").read_text())
    except (OSError, ValueError):
        return {"at": "", "look": []}


def watch_now() -> None:
    """One round. Nobody reads what this prints, so a warning is a notice, and only when something changed."""
    signal.signal(signal.SIGALRM, out_of_time)
    signal.setitimer(signal.ITIMER_REAL, 20 * 60, 60)  # Then every minute, because what follows a copy that hangs can hang too.
    with alone(wait=False) as free:
        last = last_round()
        before, at = last["look"], f"{datetime.now():%Y-%m-%d %H:%M}"
        try:
            if free and not (answering() and changing()):
                look = round_of_checks()
            elif late := overdue():
                look, at = dict.fromkeys(before, "") | late, last["at"]         # Nothing was looked at.
            else:
                return
        except Exception as fault:  # Whatever it is, nobody else would hear of it.
            look = {"watch": f"The watch could not finish its round. {fault}"}
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        if set(look) != set(before):
            notify(news(look, before))
        remember("watch.json", {"at": at, "look": sorted(look)})


def news(look: dict[str, str], before: list[str]) -> str:
    """One notice for all that changed. What is new comes first, in full."""
    if not look:
        return "Everything about the hosted copy is as it should be again."
    new = [text for name, text in look.items() if name not in before]
    if not new:
        return f"Part of what was wrong with the hosted copy is over, {len(look)} left. Run ./scripts/host.sh status"
    return new[0] + (f" And {len(look) - 1} more: ./scripts/host.sh status" if len(look) > 1 else "")


def round_of_checks() -> dict[str, str]:
    newest, failed = newest_sealed(), {}
    if newest and age(newest.name) > 7 and answering():
        try:
            backup(fresh=False)                   # What fails is tried again every 15 minutes. New ones would fill the machine.
        except (Stop, OSError) as reason:
            failed = {"copy": f"The weekly copy did not work: {reason}"}
    look = survey(lambda *_: None)
    if set(look) - set(last_round()["look"]):     # New. It may only be a restart, so look again before saying so.
        time.sleep(60)
        look = survey(lambda *_: None)
    return failed | look


def out_of_time(*_) -> None:
    raise Stop("The hosted machine did not answer for 20 minutes. Run ./scripts/host.sh stop, then ./scripts/host.sh start")


def overdue() -> dict[str, str]:
    """A watch that is set up but has not looked for a day. It keeps away from a command that only waits for an answer, too."""
    if not AGENT.exists():
        return {}
    at = last_round()["at"] or f"{datetime.fromtimestamp(AGENT.stat().st_mtime):%Y-%m-%d %H:%M}"
    if datetime.now() - datetime.fromisoformat(at) < timedelta(days=1):
        return {}
    return {"late": f"The watch has not looked since {at}. If this Mac was off or asleep, wait a few minutes. Otherwise close the window "
                    "in which a ./scripts/host.sh command still waits for an answer."}


def watching(row: Callable[[str, str], None]) -> dict[str, str]:
    """Whether the watch is on. It may have been set up from another folder than this one."""
    if not AGENT.exists():
        row("Watch", "off. ./scripts/host.sh watch --on turns it on")
        return {}
    folder = Path(plistlib.loads(AGENT.read_bytes())["ProgramArguments"][4])
    row("Watch", f"on, last ran {last_round()['at'] or 'never'}")
    if not (folder / "scripts/host.sh").exists():
        return {"watch": f"The watch belongs to a folder that is gone: {folder}. Run ./scripts/host.sh watch --on here"}
    if not launchctl("print", f"gui/{os.getuid()}/{AGENT.stem}"):
        return {"watch": "The watch is set up, but macOS does not run it. Run ./scripts/host.sh watch --on"}
    return overdue()


@contextmanager
def alone(wait: bool = True) -> Iterator[bool]:
    """Keeps the watch away while a restore, a library change or a deploy is at work, and those away while it copies."""
    BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (BACKUPS / "busy").open("w") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not wait:
                yield False
                return
            say("Another command is at work on the hosted copy. This one waits for it. Ctrl-C gives up.")
            fcntl.flock(file, fcntl.LOCK_EX)
        yield True


# --- copies ---------------------------------------------------------------------------------


KEY = "Vademecum hosted backup key"


def seal_key(make: bool) -> bytes:
    from vademecum import keychain

    kept = keychain.get(KEY, MACHINE)
    if kept is None:
        if not make or newest_sealed() or second():
            raise Stop("The key to the copies made so far is not in this Mac's Keychain, and a new one could not open them.\n"
                       "Unlock the Keychain, or put the key back with ./scripts/host.sh key\n"
                       f"If it is lost for good, move everything out of {BACKUPS} first. Then ./scripts/host.sh backup starts anew.")
        kept = b64encode(secrets.token_bytes(32)).decode()
        store_key(kept)
        say(f'A new key is in this Mac\'s Keychain as "{KEY}". Nobody can open a copy without it. In Keychain Access, open it,\n'
            "choose Show Password, and save it in your password manager now.")
    return b64decode(kept)


def store_key(key: str) -> None:
    from vademecum import keychain

    try:
        keychain.put(KEY, MACHINE, key)
    except keychain.KeychainUnavailable:
        raise Stop("This Mac's Keychain did not keep the key. Unlock it and try again.") from None


def key() -> None:
    """The key to copies from another Mac, or one that was lost here. It is typed, never shown."""
    from vademecum import keychain

    if not sys.stdin.isatty():
        raise Stop("Type the key in a terminal window. It is not read from anywhere else.")
    given = getpass.getpass("Key to the copies (it stays invisible): ").strip()
    try:
        opened = b64decode(given, validate=True)
    except ValueError:
        opened = b""
    if len(opened) != 32:
        raise Stop(f'That is not a key. A key has 44 characters. It is the password of "{KEY}" in Keychain Access on the other Mac.')
    if newest := newest_sealed():
        try:
            unseal(opened, newest.name.removesuffix(".sealed"), newest.read_bytes())
        except Stop:
            raise Stop(f"That key does not open the copies in {BACKUPS}. Nothing was stored.") from None
    elif keychain.get(KEY, MACHINE) not in (None, given):
        raise Stop(f'This Mac already has another key. If no copy needs it, delete "{KEY}" in Keychain Access and try again.')
    store_key(given)
    say("The key is in this Mac's Keychain. Next: ./scripts/host.sh restore FILE")


def seal(key: bytes, name: str, data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(12)
    return SEAL + nonce + AESGCM(key).encrypt(nonce, data, name.encode())


def unseal(key: bytes, name: str, sealed: bytes) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    start = len(SEAL)
    try:
        if not sealed.startswith(SEAL):
            raise InvalidTag
        return AESGCM(key).decrypt(sealed[start:start + 12], sealed[start + 12:], name.encode())
    except (InvalidTag, ValueError):              # The second when only a few bytes are left of it.
        raise Stop("That copy was changed, renamed, or sealed with another key.") from None


def newest_inside() -> str:
    return told("bash", "-c", f"ls -1 {COPIES} | grep ^vademecum- | tail -1")


def newest_sealed() -> Path | None:
    return max(BACKUPS.glob("vademecum-*.sealed"), default=None)


def copy_inside() -> str:
    """Have the machine make a copy now, and return its name. One that lacks someone's damaged records counts, and says so in its name."""
    before = newest_inside()
    if inside("systemctl", "start", "vademecum-backup", quiet=True, check=False).returncode:
        ended = told("systemctl", "show", "--property=ExecMainStatus", "--value", "vademecum-backup")
        # The code is that of an earlier copy when this one did not even begin. Then there is no new one.
        if ended != str(copier.LEFT_OUT) or newest_inside() == before:
            raise Stop("The machine could not make a copy. Look with: limactl shell vademecum sudo journalctl -u vademecum-backup -n 20")
    return newest_inside()


def complete(name: str) -> bool:
    """Whether a copy holds everyone's records. One that does not is never handed over without a word."""
    short = copier.lacking(copier.without(name))
    if short:
        row("LOOK", f"That copy is not complete.{short} {DAMAGED}")
    return not short


DAMAGED = "What to do is in docs/hosting.md under Someone's records are damaged."
ALSO = "also.json"  # Beside the copies: the folder for a second one, and the last that arrived there.


def second() -> dict | None:
    try:
        note = json.loads((BACKUPS / ALSO).read_text())
        second_folder(note["folder"])
        if not re.fullmatch(r"vademecum-\d{8}T\d{6}Z(?:-without-\d+)?\.tar\.gz\.sealed", note["newest"]):
            raise ValueError
        return note
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError, KeyError, argparse.ArgumentTypeError):
        raise Stop("The second backup location cannot be read. Check the disk, then choose it again with "
                   "./scripts/host.sh backup --also FOLDER") from None


def on_mac(folder: Path) -> bool:
    return folder.stat().st_dev == BACKUPS.stat().st_dev


def secondary_file(note: dict, *, verify: bool = False) -> Path:
    """Before another write, require the last delivered file. A mount point can lead to a different disk today."""
    folder = Path(note["folder"])
    file = folder / note["newest"]
    if not folder.is_dir():
        raise Stop("The second folder is not connected. Is the disk plugged in?")
    if note.get("separate") and on_mac(folder):
        raise Stop("The second folder is now on this Mac. Check that the right disk is mounted.")
    if file.is_symlink() or not file.is_file() or ("size" in note and file.stat().st_size != note["size"]):
        raise Stop("The last second copy is missing or changed. Check the disk before choosing the folder again.")
    if verify and "digest" in note and copier.digest(file) != note["digest"]:
        raise Stop("The last second copy has changed. Check the disk before choosing the folder again.")
    return file


def backup(also: Path | None = None, only_here: bool = False, fresh: bool = True) -> int:
    need_running()
    key, name = seal_key(make=True), newest_inside()  # The key first. Without it a new copy would only take up room.
    if fresh or age(name) > 1:
        name = copy_inside()
    sealed = seal(key, name, inside("cat", f"{COPIES}/{name}", quiet=True).stdout)
    BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        put(BACKUPS, name, sealed, key)
    except OSError as fault:
        raise Stop(f"The copy could not be written to this Mac: {fault.strerror or fault}. The one in the machine is there.") from None
    say(f"An encrypted copy is in {BACKUPS / name}.sealed ({len(sealed) / 1e6:.1f} MB). Its key is in this Mac's Keychain.")
    fault = 0 if complete(name) else 1
    try:
        before = second()
    except Stop as reason:
        if not (also or only_here):
            row("LOOK", str(reason))
            return 1
        before = None
    if only_here:
        (BACKUPS / ALSO).unlink(missing_ok=True)
        kept = f" The copies in {before['folder']} stay there until you delete them." if before else ""
        say(f"From now on that is the only place.{kept}")
    elif also or before:
        return put_second(also or Path(before["folder"]), name, sealed, key, previous=None if also else before) or fault
    return fault


def put(folder: Path, name: str, sealed: bytes, key: bytes, keep: int = KEEP_AT_LEAST) -> None:
    """One copy in a folder. It counts once it was read back and opened. Old ones go after that."""
    part = folder / ".vademecum-arriving.part"
    part.unlink(missing_ok=True)
    try:
        with os.fdopen(os.open(part, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
            file.write(sealed)
            file.flush()
            os.fsync(file.fileno())
        unseal(key, name, part.read_bytes())
        os.replace(part, folder / f"{name}.sealed")
    finally:
        part.unlink(missing_ok=True)
    prune(folder, key, keep)


def put_second(folder: Path, name: str, sealed: bytes, key: bytes, *, previous: dict | None = None) -> int:
    """On a disk that can be kept elsewhere. The first copy is already safe, so a fault here is only told."""
    try:
        if not folder.is_dir():
            raise Stop("There is no such folder. Is the disk plugged in?")
        if folder.samefile(BACKUPS):              # macOS takes other capitals for the same folder.
            raise Stop("The first one is in that folder.")
        if previous:
            prior = secondary_file(previous, verify=True)
            if "digest" not in previous:          # Upgrade from an older location note.
                unseal(key, prior.name.removesuffix(".sealed"), prior.read_bytes())
        own = on_mac(folder)
        put(folder, name, sealed, key, keep=1)    # It is seldom there, and a deleted record must not stay for months.
        remember(ALSO, {"folder": str(folder), "newest": f"{name}.sealed", "separate": not own,
                        "size": len(sealed), "digest": hashlib.sha256(sealed).hexdigest()})
    except (OSError, Stop) as fault:
        row("LOOK", f"No second copy went to {folder}. {getattr(fault, 'strerror', None) or fault}")
        return 1
    say(f"The same copy is in {folder}. Every backup puts one there from now on. --only-here stops that.")
    if own:
        say("It is on this Mac's own disk and is lost with it, unless something takes it elsewhere, like iCloud Drive.")
    return 0


def test_copies() -> int:
    need_running()
    copy_inside()
    say(copies("test"))
    newest = newest_sealed()
    if newest is None:
        say("There is no copy on this Mac yet. Run ./scripts/host.sh backup")
        return 1
    key = seal_key(make=False)
    count = compared(unseal(key, newest.name.removesuffix(".sealed"), newest.read_bytes()))
    say(f"{newest.name} on this Mac: opened with its key, and all {count} databases are as they were when it was made."
        f"{copier.lacking(copier.without(newest.name))}")
    incomplete = copier.without(newest.name) or copier.without(newest_inside())
    if also := second():
        try:
            other = secondary_file(also, verify=True)
            count = compared(unseal(key, other.name.removesuffix(".sealed"), other.read_bytes()))
        except (Stop, OSError) as reason:
            row("LOOK", f"The second copy could not be checked. {getattr(reason, 'strerror', None) or reason}")
            return 1
        volume = "the same volume as this Mac" if on_mac(other.parent) else "another volume"
        short = copier.without(other.name)
        say(f"{other.name} in the second folder on {volume} opened with its key. All {count} databases match its list."
            f"{copier.lacking(short)}")
        incomplete = incomplete or short
    else:
        say("No second backup location is configured. This test covers the machine and this Mac only.")
    return int(bool(incomplete))


def compared(packed: bytes) -> int:
    """Compare a copy with its own list, in memory. Nothing readable is ever written to this Mac's disk."""
    try:
        with tarfile.open(fileobj=io.BytesIO(packed), mode="r:gz") as pack:
            files = {item.name.removeprefix("./"): pack.extractfile(item) for item in pack if item.isfile()}
            listed = json.load(files["manifest.json"])["files"]
            found = {name: hashlib.file_digest(file, "sha256").hexdigest() for name, file in files.items() if name.endswith(".sqlite3")}
    except (KeyError, TypeError, ValueError, OSError, EOFError, tarfile.TarError, zlib.error):
        listed, found = {}, None
    if found != listed or found is None:
        raise Stop("The copy is incomplete. Run ./scripts/host.sh backup and test again.")
    return len(found)


def prune(folder: Path, key: bytes, keep: int = KEEP_AT_LEAST) -> None:
    def opened(file: Path) -> io.BytesIO:
        try:
            return io.BytesIO(unseal(key, file.name.removesuffix(".sealed"), file.read_bytes()))
        except Stop:
            return io.BytesIO()                   # Changed, or from another key. Nobody can count on it.

    limit, kept = time.time() - KEEP_DAYS * 86400, sorted(folder.glob("vademecum-*.sealed"))
    needed = copier.last_sound(kept, opened)
    for old in kept[:-keep]:
        if old.stat().st_mtime < limit and old not in needed:
            old.unlink()


def restore(name: str) -> None:
    need_running()
    if inside("grep", "-q", "settled", "/opt/vademecum/bin/backup.py", quiet=True, check=False).returncode:
        raise Stop("The release in the machine is older than this command and cannot do this restore.\n"
                   "Run ./scripts/host.sh deploy first.")
    source = Path(name)
    if source.suffix == ".sealed":
        source = source if source.is_file() else BACKUPS / source.name
        if not source.is_file():
            raise Stop("There is no such copy on this Mac.")
        name = source.name.removesuffix(".sealed")
        data = unseal(seal_key(make=False), name, source.read_bytes())
        as_vademecum("bash", "-c", f"cat > '{COPIES}/{Path(name).name}'", input=data, quiet=True)
    if not re.fullmatch(r"vademecum-[\w-]+\.tar\.gz", name):
        raise Stop("Choose a file from ./scripts/host.sh status, or a .sealed file on this Mac.")
    # Proven to open before anything is stopped or replaced. If only one resident's database does not, this says so and still asks.
    say(copies("test", name, fine=copier.UNOPENED))
    say("\nRestoring it replaces every account, record and library change made since.")
    if not typed("restore"):
        raise Stop("Nothing changed.")
    try:
        services("stop")
        say(copies("restore", name))
    except KeyboardInterrupt:
        raise Stop("The machine may still be moving the records.\n"
                   "Run ./scripts/host.sh start. It finishes that and starts the desk.") from None
    except Stop as reason:
        if not at_rest() or unfinished():
            raise Stop(f"{reason}\nThe restore was cut off, or it is still at work in the machine.\n"
                       "Run ./scripts/host.sh start. It finishes that and starts the desk.") from None
        services("start")                         # Nothing was replaced, so the desk goes on as before.
        raise
    reopen()


def at_rest() -> bool:
    """Waits until nothing moves the records. A restore goes on in there when its window is closed or the connection is lost."""
    return inside("flock", "--exclusive", "--wait", "180", DATA, "true", quiet=True, check=False).returncode == 0


def unfinished() -> bool:
    """Whether a restore was cut off, or waits for the operator. See deploy/vm/backup.py."""
    return inside("bash", "-c", f"test -e {DATA}/.restoring -o -e {DATA}/.restored", quiet=True, check=False).returncode == 0


UNKNOWN = """
This machine does not know everything that happened after that copy was made. The desk is off
until you have seen to it.
 - Whoever was suspended, graduated or removed since then could come in again.
   Look with ./scripts/host.sh people, then suspend, graduate or remove them once more.
 - Whoever got a new passphrase since then may have the old one again.
   Make them a new code with ./scripts/host.sh invite --for HANDLE
 - Whoever deleted their records since then may have them back. Tell everyone, so that they can do it again.
 - Sources that were put on hold since then may be in use again. Look in the desk as soon as it is on.
 - Library texts and readers' names that were removed for good since then may be back. A director removes them again.
Press Return to do that first. Type start if there is nothing to do."""


def reopen() -> None:
    """The desk again after a restore. What only the operator can know comes first."""
    if unfinished():
        say(UNKNOWN)
        if not typed("start"):
            raise Stop("The desk stays off. When you are done, run ./scripts/host.sh start")
        copies("settled")
    services("start")
    say("The desk is on. Everyone has to sign in again.")
    say("Repeat what was added since: people let in or renewed, and sources added or activated.")


# --- the command line -------------------------------------------------------------------------


# These change the machine or its records, one at a time. The watch keeps out of their way.
ALONE = ("create", "library", "tunnel", "deploy", "start", "backup", "restore", "remove", "setting")


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="./scripts/host.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     usage=argparse.SUPPRESS, add_help=True)
    commands = parser.add_subparsers(dest="command", prog="./scripts/host.sh", metavar="command", help=argparse.SUPPRESS)
    for name in ("check", "open", "offline", "people", "status", "key", "lock", "start", "stop"):
        commands.add_parser(name)
    for name in ("create", "deploy"):
        commands.add_parser(name).add_argument("--anyway", action="store_true")
    commands.add_parser("library").add_argument("--replace", action="store_true")
    commands.add_parser("tunnel").add_argument("--name", type=host_name)
    inviting = commands.add_parser("invite").add_mutually_exclusive_group()
    inviting.add_argument("number", nargs="?", default=1, type=how_many)
    inviting.add_argument("--for", dest="handle", metavar="HANDLE", type=as_handle)
    joining = commands.add_parser("enroll")
    joining.add_argument("role", choices=("director", "resident"))
    joining.add_argument("handles", nargs="+", metavar="HANDLE", type=as_handle)
    joining.add_argument("--through", type=last_day)
    joining.add_argument("--yes", action="store_true")     # For scripts. It answers what is asked otherwise.
    for name in ("suspend", "resume", "graduate"):
        commands.add_parser(name).add_argument("handles", nargs="+", metavar="HANDLE", type=as_handle)
    commands.add_parser("remove").add_argument("handle", metavar="HANDLE", type=as_handle)
    switch = commands.add_parser("watch").add_mutually_exclusive_group(required=True)
    for name in ("--on", "--off", "--now"):
        switch.add_argument(name, action="store_true")
    copying = commands.add_parser("backup").add_mutually_exclusive_group()
    copying.add_argument("--also", metavar="FOLDER", type=second_folder)
    copying.add_argument("--only-here", action="store_true")
    copying.add_argument("--test", action="store_true")
    commands.add_parser("restore").add_argument("file")
    changing = commands.add_parser("setting")
    changing.add_argument("name", nargs="?", choices=tuple(choices()))
    changing.add_argument("value", nargs="?")
    chosen = parser.parse_args(arguments)
    if chosen.command is None:
        parser.print_help()
        return 0
    with alone() if chosen.command in ALONE else nullcontext():
        return act(chosen) or 0


def act(chosen: argparse.Namespace) -> int | None:
    """Carry out one command. Only those that can go wrong in part return anything."""
    match chosen.command:
        case "create":
            return create(version(chosen.anyway))
        case "deploy":
            return deploy(version(chosen.anyway))
        case "open":
            return open_here()
        case "library":
            return library(chosen.replace)
        case "tunnel":
            return tunnel(chosen.name)
        case "invite":
            return invite(chosen.number, chosen.handle)
        case "enroll":
            return enroll(chosen.role, chosen.handles, chosen.through, chosen.yes)
        case "suspend" | "resume" | "graduate" as name:
            return member(chosen.handles, {"suspend": "suspended", "resume": "active", "graduate": "graduated"}[name])
        case "remove":
            return remove(chosen.handle)
        case "watch":
            return watch_on() if chosen.on else watch_off() if chosen.off else watch_now()
        case "backup":
            return test_copies() if chosen.test else backup(chosen.also, chosen.only_here)
        case "restore":
            return restore(chosen.file)
        case "setting":
            return setting(chosen.name, chosen.value)
        case name:
            return {"check": check, "offline": offline, "people": people, "status": status, "key": key,
                    "lock": lock, "start": start, "stop": stop}[name]()


def as_handle(text: str) -> str:
    """The way Vademecum itself reads one."""
    return text.strip().lower()


def how_many(text: str) -> int:
    if not re.fullmatch(r"[1-9]\d?|1\d\d|200", text):
        raise argparse.ArgumentTypeError("write a number from 1 to 200")
    return int(text)


def second_folder(text: str) -> Path:
    folder = Path(text).expanduser()
    if not folder.is_absolute() or any(folder.resolve().is_relative_to(place) for place in (ROOT, BACKUPS.resolve())):
        raise argparse.ArgumentTypeError("choose a folder on another disk and write its whole path, like /Volumes/Safe/Vademecum")
    return folder


def last_day(text: str) -> str:
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError("write the day like 2027-06-30") from None


def host_name(text: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,30}", text):
        raise argparse.ArgumentTypeError("use small letters, digits and dashes, and nothing that names a person or a hospital")
    return text


if __name__ == "__main__":
    os.umask(0o077)
    os.environ["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{os.environ.get('PATH', '')}"
    try:
        raise SystemExit(main(sys.argv[1:]))
    except Stop as reason:
        print(reason, file=sys.stderr)
        raise SystemExit(1)
    except KeyboardInterrupt:
        raise SystemExit(130)
