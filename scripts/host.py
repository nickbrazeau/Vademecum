"""Vademecum's hosted copy, in a virtual machine on this Mac (ADR 0047, docs/hosting.md).

  ./scripts/host.sh check                      is this Mac ready to host
  ./scripts/host.sh create                     make the machine, lock it down, install Vademecum
  ./scripts/host.sh library                    give it a copy of the director library, once
  ./scripts/host.sh library --replace          a newer copy, only while nobody is enrolled
  ./scripts/host.sh open                       use it from this Mac only, before it has a public address
  ./scripts/host.sh tunnel                     give it its public address, through Tailscale
  ./scripts/host.sh offline                    take the public address away at once
  ./scripts/host.sh invite                     a one-time code for one new person
  ./scripts/host.sh invite --for HANDLE        one for someone who lost their passphrase
  ./scripts/host.sh enroll director HANDLE     let a registered person in
  ./scripts/host.sh enroll resident HANDLE --through 2027-06-30
  ./scripts/host.sh suspend HANDLE             shut one person out at once (resume HANDLE undoes it)
  ./scripts/host.sh people                     who has registered, as what, and until when
  ./scripts/host.sh status                     what is running, who can reach it, the newest backup
  ./scripts/host.sh backup                     bring an encrypted copy of the records to this Mac
  ./scripts/host.sh backup --test              prove that the newest copy can be restored
  ./scripts/host.sh restore FILE               put a copy in place of the records
  ./scripts/host.sh deploy                     install the version in this checkout
  ./scripts/host.sh lock                       record the package versions the tests run with
  ./scripts/host.sh start | stop
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time
from base64 import b64decode, b64encode
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from deploy.vm import library as transfer

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "deploy/vm"
MACHINE = "vademecum"
LIMA = Path(os.environ.get("LIMA_HOME", Path.home() / ".lima")) / MACHINE
SETTINGS = "/etc/vademecum/vademecum.env"
CURRENT = "/opt/vademecum/current"
COPIES = "/var/backups/vademecum"
BACKUPS = Path.home() / "Library/Application Support/Vademecum Director/Backups/Hosted"
KEEP_DAYS, KEEP_AT_LEAST = 14, 3
LOCAL = "http://127.0.0.1:8766"
TAG = "tag:web"
NAME = "study"  # Public. It appears in the address and in the public list of certificates.
SITE, LABEL = "local-director", "Residency library"
SEAL = b"VDMH1"
NEEDED, LOW = 8 * 1024**3, 5 * 1024**3  # Free disk on this Mac: to make the machine, and to keep it safely.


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


def own(*command: str) -> str:
    """A command of Vademecum's own. When it refuses, it says why, and that is the whole message."""
    done = as_vademecum(*command, quiet=True, check=False)
    if done.returncode:
        raise Stop(done.stderr.decode(errors="replace").strip() or "That did not work.")
    return done.stdout.decode()


def app(module: str, *arguments: str) -> str:
    command = (f"{CURRENT}/venv/bin/python", "-m", module, *arguments)
    # An operator enrollment can run even while the API is down. Serialize it with a library change.
    if module == "vademecum.pilot":
        return own("flock", "--shared", "--wait", "120", str(transfer.LIBRARY.parent), *command)
    return own(*command)


def copies(*arguments: str) -> str:
    return own("/usr/bin/python3", "-I", "/opt/vademecum/bin/backup.py", *arguments).rstrip()


def services(action: str) -> None:
    """Stop or start the desk. A start waits until it answers."""
    names = ("vademecum-gateway", "vademecum-api") if action == "stop" else ("vademecum-api", "vademecum-gateway")
    inside("systemctl", action, *names, quiet=True)
    if action == "start" and not answers():
        raise Stop("The desk did not start. Look with: limactl shell vademecum sudo journalctl -u vademecum-api -u vademecum-gateway -n 40")


def answers() -> bool:
    """Whether the desk answers inside the machine, given a minute to start."""
    return inside("curl", "-fsS", "--retry", "60", "--retry-delay", "1", "--retry-connrefused", "-o", "/dev/null",
                  f"{LOCAL}/health", quiet=True, check=False).returncode == 0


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
    vault = "FileVault is On" in output("fdesetup", "status")
    firewall = "enabled" in output("/usr/libexec/ApplicationFirewall/socketfilterfw", "--getglobalstate")
    plugged = output("pmset", "-g", "custom").partition("AC Power:")[2]
    awake = re.search(r"^\s*sleep\s+0\b", plugged, re.MULTILINE) is not None
    version = re.search(r"\d+\.\d+", output("limactl", "--version") if shutil.which("limactl") else "")
    lima = version is not None and tuple(map(int, version.group().split("."))) >= (2, 3)
    return [
        (os.uname().machine == "arm64", "This Mac has an Apple chip, which the machine needs."),
        (free >= NEEDED or bool(state()), f"{free / 1024**3:.0f} GB of disk is free. The machine needs about 4 GB and may grow to 20 GB."),
        (vault, "FileVault encrypts the disk, so a stolen Mac gives nothing away." if vault
         else "FileVault is off. Turn it on in System Settings > Privacy & Security before hosting anyone's records."),
        (firewall, "The Mac's own firewall is on." if firewall
         else "The Mac's own firewall is off. Turn it on in System Settings > Network > Firewall. Hosting does not need it open."),
        (awake, "Plugged in, this Mac does not go to sleep by itself. Closing the lid still puts it to sleep." if awake
         else "This Mac sleeps even when plugged in, and the desk sleeps with it. Change that in System Settings > Battery > Options."),
        (lima, "Lima, which runs the machine, is installed." if lima else "Lima 2.3 or newer is missing. Install it with: brew install lima"),
        (shutil.which("npm") is not None, "Node is installed, which builds the desk."),
    ]


def check() -> None:
    for fine, text in facts():
        say(("  ok    " if fine else "  look  ") + text)


def create() -> None:
    missing = [text for n, (fine, text) in enumerate(facts()) if not fine and n in (0, 1, 2, 5, 6)]
    if missing:
        raise Stop("\n".join(missing))
    if not state():
        say("Making the virtual machine. The first time downloads Debian, about 400 MB.")
        run("limactl", "create", "--tty=false", f"--name={MACHINE}", str(KIT / "machine.yaml"), quiet=True)
        run("limactl", "prune", quiet=True, check=False)       # The downloaded image, 1.5 GB, is not needed again.
    # A Time Machine disk may not be encrypted. The sealed copies from `backup` are what it should keep.
    run("tmutil", "addexclusion", str(LIMA), quiet=True, check=False)
    start()
    run("limactl", "autostart", "enable", MACHINE, quiet=True)
    deploy()
    say("\nThe machine is ready and starts again when you sign in to this Mac. Nobody else can reach it yet.")
    say("Next: ./scripts/host.sh library")


def start() -> None:
    if not state():
        raise Stop("There is no hosted machine yet. Run ./scripts/host.sh create")
    if state() != "Running":
        run("limactl", "start", "--tty=false", MACHINE, quiet=True)
    say("The hosted machine is running.")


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


def deploy() -> None:
    need_running()
    say("Building the desk and the server from this checkout.")
    run("npm", "run", "build", cwd=ROOT / "apps/web", quiet=True)
    revision = run("git", "rev-parse", "--short", "HEAD", cwd=ROOT, quiet=True, check=False).stdout.decode().strip()
    with TemporaryDirectory() as temporary:
        release = Path(temporary) / "release"
        shutil.copytree(KIT, release, ignore=shutil.ignore_patterns("tests", "__pycache__", "machine.yaml"))
        shutil.copytree(ROOT / "apps/web/dist", release / "desk")
        shutil.copy(ROOT / "scripts/voices.sh", release)
        wheels(release)
        (release / "RELEASE").write_text(f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{revision or 'unknown'}\n")
        send(release, "/root/release")
    say("Installing it in the machine. The first time also downloads the podcast voices, about 360 MB.")
    inside("bash", "/root/release/release.sh")
    inside("rm", "-rf", "/root/release", quiet=True)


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
ENROLLED = ("Someone is enrolled in the hosted copy. A newer copy would undo what they have done.\n"
            "Add sources in its browser desk instead.")
RELEASED = ("import json; from vademecum.db import common_migrations_dir; from vademecum.db.migrate import discover; "
            "print(json.dumps({str(step.version): step.checksum for step in discover(common_migrations_dir())}))")


def opens_there(copy: Path) -> None:
    """Refuse a copy that the release in the machine could not open. The desk would not start on it."""
    released = json.loads(own(f"{CURRENT}/venv/bin/python", "-I", "-c", RELEASED))
    with closing(sqlite3.connect(f"{copy.as_uri()}?mode=ro", uri=True)) as db:
        applied = db.execute("SELECT version, checksum FROM schema_migrations").fetchall()
    if released != {str(version): checksum for version, checksum in applied}:
        raise Stop("The hosted release and this library do not have matching database migrations.\n"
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
    say("Next: ./scripts/host.sh open, then ./scripts/host.sh invite for your own director account.")


def library_summary(counts: list[int]) -> str:
    documents, active, held, eligible = counts
    noun = "source" if documents == 1 else "sources"
    return f"{documents:,} {noun}, {active:,} active, {held:,} on hold, {eligible:,} eligible sections"


def invite(handle: str | None) -> None:
    need_running()
    code = re.search(r"shown once\): (\S+)", app("vademecum_mcp", "invite", *(["--for", handle] if handle else [])))
    if not code:
        raise Stop("No code was made.")
    say(f"Invite code: {code.group(1)}")
    say(f"One use, within seven days. Send it privately. They open {public_address()}/login and go to First time here.")
    if handle:
        say(f"They type the handle {handle} and choose a new passphrase. That ends every session they had.")
    else:
        say("They choose a handle and a passphrase. Then let them in with ./scripts/host.sh enroll")


def enroll(role: str, handle: str, through: str | None) -> None:
    need_running()
    if role == "resident" and not through:
        raise Stop("Give a resident's last day, for example --through 2027-06-30")
    app("vademecum.pilot", "--site", SITE, "enroll", "--role", role, "--handle", handle,
        *(["--through", through] if through else []))
    say(f"{handle} is in as a {role}{f', through {through}' if through else ''}. They can use the desk now.")


def member(handle: str, status: str) -> None:
    need_running()
    app("vademecum.pilot", "--site", SITE, "member-status", "--handle", handle, status)
    say(f"{handle} may sign in again." if status == "active"
        else f"{handle} is shut out, and every session of theirs has ended. Their records are untouched.")


def people() -> None:
    from vademecum.db import COMMON_DATABASE_FILENAME as FILENAME

    need_running()
    access = {account: rest for account, *rest in asked(
        FILENAME, "SELECT resident_id, role, status, date(access_ends_at, '-1 day') FROM site_residents")}
    known = asked("mcp/access.sqlite3", "SELECT id, handle, date(last_sign_in, 'localtime') FROM learners ORDER BY handle")
    if not known:
        say("Nobody has registered yet. ./scripts/host.sh invite makes a code.")
    today = datetime.now(UTC).astimezone().date().isoformat()
    for account, handle, seen in known:
        role, now, last = access.get(account, ("", "registered, not let in yet", None))
        if last and last < today:
            now = "ended"
        say(f"{handle:<24} {role:<9} {now}{f', through {last}' if last else ''}. Last signed in {seen}")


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


def tunnel(name: str) -> None:
    need_running()
    if not asked("vademecum-common.sqlite3", "SELECT 1 FROM site_residents WHERE role = 'director' AND status = 'active'"):
        raise Stop("Make your own director account first, while only this Mac can reach the desk: ./scripts/host.sh open")
    inside("bash", "-s", input=(KIT / "tunnel.sh").read_bytes(), quiet=True)
    if tailscale().get("BackendState") != "Running":
        say(POLICY)
        say("Then open the link below, sign in to Tailscale and approve the machine. This waits for you.")
        joined = inside("tailscale", "up", f"--advertise-tags={TAG}", f"--hostname={name}", "--ssh=false", "--accept-routes=false",
                        "--accept-dns=false", "--netfilter-mode=off", check=False)
        if joined.returncode:
            raise Stop("Tailscale did not let the machine in. Check step 1, then run ./scripts/host.sh tunnel again.")
    me = tailscale().get("Self") or {}
    host = (me.get("DNSName") or "").rstrip(".")
    if not host or not {"funnel", "https"} <= set(me.get("CapMap") or {}):
        raise Stop(f"{POLICY}\nTailscale does not allow the public address yet. Then run ./scripts/host.sh tunnel again.")
    address = f"https://{host}"
    publish_as(address)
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
    inside("systemctl", "restart", "vademecum-gateway", quiet=True)
    if not answers():
        raise Stop("The desk did not start with its new address.")


def reachable(host: str) -> bool:
    """Through the public internet, like a resident. This Mac's own Tailscale would take a short cut."""
    looked_up = run("dig", "+short", "+time=3", "+tries=1", "@1.1.1.1", host, "A", quiet=True, check=False).stdout.decode()
    address = next((line for line in looked_up.split() if re.fullmatch(r"[\d.]+", line)), "")
    return bool(address) and run(
        "curl", "--silent", "--fail", "--noproxy", "*", "--max-time", "20", "--output", "/dev/null",
        "--resolve", f"{host}:443:{address}", f"https://{host}/health", quiet=True, check=False).returncode == 0


def offline() -> None:
    need_running()
    inside("tailscale", "funnel", "--https=443", "off", quiet=True, check=False)
    if "proxy" in told("tailscale", "funnel", "status", check=False):
        raise Stop("The public address is still on. Stop the machine instead: ./scripts/host.sh stop")
    say("The public address is off. Records and accounts are untouched. ./scripts/host.sh tunnel turns it on again.")


def status() -> None:
    now = state()
    say(f"Machine            {now or 'not made yet'}")
    if now != "Running":
        return
    for unit, name in (("vademecum-api", "Records and library"), ("vademecum-gateway", "Desk and assistant")):
        say(f"{name:<18} {'running' if told('systemctl', 'is-active', unit, check=False) == 'active' else 'NOT RUNNING'}")
    if told("systemctl", "list-units", "vademecum-library-*.service", "--no-legend", "--state=activating,active"):
        say("Library            change in progress. Let it finish before another operation.")
    elif inside("test", "-e", str(transfer.BEFORE), quiet=True, check=False).returncode == 0:
        say(f"Library            keep the previous copy at {transfer.BEFORE} until you check the desk.")
    else:
        try:
            say(f"Library            {library_summary(asked(transfer.LIBRARY.name, LIBRARY_TOTALS)[0])}")
        except Stop:
            say("Library            counts unavailable. Check the release and services.")
    address = public_address()
    if address == LOCAL:
        say("Public address     none. Only this Mac can reach it")
    else:
        on = reachable(urlsplit(address).hostname or "")
        say(f"Public address     {address}  {'answers from outside' if on else 'DOES NOT ANSWER from outside'}")
    say(f"Release            {told('cat', f'{CURRENT}/RELEASE')}")
    here = shutil.disk_usage(Path.home()).free
    say(f"Free disk          {told('df', '-h', '--output=avail', '/').split()[-1]} in the machine, {here / 1024**3:.0f}G on this Mac")
    if here < LOW:
        say("LOOK               This Mac's disk is nearly full. The machine fails when it is. Make room.")
    newest = told("bash", "-c", f"ls -1 {COPIES} | grep ^vademecum- | tail -1")
    say(f"Newest copy        in the machine {newest or 'none'}")
    sealed = sorted(BACKUPS.glob("*.sealed"))
    say(f"                   on this Mac    {sealed[-1].name if sealed else 'none. Run ./scripts/host.sh backup'}")
    if told("bash", "-c", "test -e /run/reboot-required && echo yes || true"):
        say("Updates            a restart is due and happens at 04:30")
    tried = told("bash", "-c", "journalctl -k --since -7days -g 'vademecum blocked going out' --no-pager -q | wc -l")
    if tried != "0":
        say(f"LOOK               Vademecum tried to reach the internet {tried} times this week and was stopped. It never should.")


# --- copies ---------------------------------------------------------------------------------


def seal_key(make: bool) -> bytes:
    from vademecum import keychain

    service = "Vademecum hosted backup key"
    kept = keychain.get(service, MACHINE)
    if kept is None:
        if not make:
            raise Stop("The key to these copies is not in this Mac's Keychain.")
        kept = b64encode(secrets.token_bytes(32)).decode()
        keychain.put(service, MACHINE, kept)
    return b64decode(kept)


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
    except InvalidTag:
        raise Stop("That copy was changed, renamed, or sealed with another key.") from None


def backup(test: bool) -> None:
    need_running()
    inside("systemctl", "start", "vademecum-backup", quiet=True)
    if test:
        say(copies("test"))
        return
    name = told("bash", "-c", f"ls -1 {COPIES} | grep ^vademecum- | tail -1")
    data = inside("cat", f"{COPIES}/{name}", quiet=True).stdout
    BACKUPS.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = BACKUPS / f"{name}.sealed"
    part = target.with_suffix(".part")
    part.touch(mode=0o600)
    part.write_bytes(seal(seal_key(make=True), name, data))
    os.replace(part, target)
    prune(BACKUPS)
    say(f"An encrypted copy is in {target} ({target.stat().st_size / 1e6:.1f} MB). Its key is in this Mac's Keychain.")


def prune(folder: Path) -> None:
    limit = time.time() - KEEP_DAYS * 86400
    for old in sorted(folder.glob("*.sealed"))[:-KEEP_AT_LEAST]:
        if old.stat().st_mtime < limit:
            old.unlink()


def restore(name: str) -> None:
    need_running()
    source = Path(name)
    if source.suffix == ".sealed":
        source = source if source.is_file() else BACKUPS / source.name
        if not source.is_file():
            raise Stop("There is no such copy on this Mac.")
        name = source.name.removesuffix(".sealed")
        data = unseal(seal_key(make=False), name, source.read_bytes())
        as_vademecum("bash", "-c", f"cat > '{COPIES}/{Path(name).name}'", input=data, quiet=True)
    if not re.fullmatch(r"vademecum-\w+\.tar\.gz", name):
        raise Stop("Choose a file from ./scripts/host.sh status, or a .sealed file on this Mac.")
    say(copies("test", name))                     # Proven to open before anything is stopped or replaced.
    say("\nRestoring it replaces every account, record and library change made since.")
    try:
        sure = input("Type restore to go on: ").strip() == "restore"
    except EOFError:
        sure = False
    if not sure:
        raise Stop("Nothing changed.")
    services("stop")
    try:
        say(copies("restore", name))
    finally:
        services("start")
    say("Everyone has to sign in again. Repeat any deletion or suspension made since that copy.")


# --- the command line -------------------------------------------------------------------------


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="./scripts/host.sh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     usage=argparse.SUPPRESS, add_help=True)
    commands = parser.add_subparsers(dest="command", prog="./scripts/host.sh", metavar="command", help=argparse.SUPPRESS)
    for name in ("check", "create", "open", "offline", "people", "status", "deploy", "lock", "start", "stop"):
        commands.add_parser(name)
    commands.add_parser("library").add_argument("--replace", action="store_true")
    commands.add_parser("tunnel").add_argument("--name", default=NAME, type=host_name)
    commands.add_parser("invite").add_argument("--for", dest="handle", metavar="HANDLE")
    joining = commands.add_parser("enroll")
    joining.add_argument("role", choices=("director", "resident"))
    joining.add_argument("handle")
    joining.add_argument("--through", type=last_day)
    for name in ("suspend", "resume"):
        commands.add_parser(name).add_argument("handle")
    commands.add_parser("backup").add_argument("--test", action="store_true")
    commands.add_parser("restore").add_argument("file")
    chosen = parser.parse_args(arguments)
    match chosen.command:
        case None:
            parser.print_help()
        case "open":
            open_here()
        case "library":
            library(chosen.replace)
        case "tunnel":
            tunnel(chosen.name)
        case "invite":
            invite(chosen.handle)
        case "enroll":
            enroll(chosen.role, chosen.handle, chosen.through)
        case "suspend":
            member(chosen.handle, "suspended")
        case "resume":
            member(chosen.handle, "active")
        case "backup":
            backup(chosen.test)
        case "restore":
            restore(chosen.file)
        case name:
            {"check": check, "create": create, "offline": offline, "people": people,
             "status": status, "deploy": deploy, "lock": lock, "start": start, "stop": stop}[name]()
    return 0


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
