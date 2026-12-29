"""Offline release operations for a dedicated, institution-managed Linux VM (ADR 0054).

Check the archive digest against the handoff before unpacking it as root. Run with /usr/bin/python3 -I.
Nothing here changes the institution's users, firewall, SSH, package sources, tunnel or update policy.
"""

from __future__ import annotations

import argparse
import fcntl
import grp
import hashlib
import json
import os
import platform
import pwd
import re
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager, nullcontext
from datetime import UTC, datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import BinaryIO

SOURCE = Path(__file__).resolve().parent
HOME = Path("/opt/vademecum")
CURRENT = HOME / "current"
RELEASES = HOME / "releases"
DATA = Path("/var/lib/vademecum")
COPIES = Path("/var/backups/vademecum")
SETTINGS = Path("/etc/vademecum/vademecum.env")
SYSTEM = Path("/etc/systemd/system")
PROC = Path("/proc")
OPERATOR = "vademecum"
PYTHON = "/usr/bin/python3"
BACKUP = "vademecum-backup.service"
TIMER = "vademecum-backup.timer"
NETWORK = "vademecum-network.service"
API = "vademecum-api.service"
GATEWAY = "vademecum-gateway.service"
ENTRY = "vademecum-entry.service"
SOCKET = "vademecum-entry.socket"
SERVICES = (API, GATEWAY, SOCKET, ENTRY)
UNITS = (NETWORK, *SERVICES, BACKUP, TIMER)
GIB = 1024**3
SAFE_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
            "PIP_CONFIG_FILE": "/dev/null", "PIP_NO_INDEX": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
TIME = r"\d{8}T\d{6}Z"
RELEASE = re.compile(TIME + r"-[a-f0-9]{12}")
COPY = re.compile(r"vademecum-" + TIME + r"(?:-without-\d+)?\.tar\.gz")


class Blocked(Exception):
    """A fixed operator message. Never include the output of a process handling records."""


def run(*args: str | Path, timeout: float = 180, check: bool = True, show: bool = False,
        packed: BinaryIO | None = None) -> subprocess.CompletedProcess:
    try:
        # Give the checker only a read handle, never the writer used to spool the anonymous archive.
        source = nullcontext(subprocess.DEVNULL) if packed is None else (PROC / "self/fd" / str(packed.fileno())).open("rb")
        with source as stdin:
            result = subprocess.run(args, env=SAFE_ENV, stdin=stdin, stdout=None if show else subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=timeout, text=True, check=False)
    except (OSError, subprocess.TimeoutExpired):
        raise Blocked(f"{Path(args[0]).name} could not run or exceeded its time limit.") from None
    if check and result.returncode:
        raise Blocked(f"{Path(args[0]).name} failed. See the local service status on the VM.")
    return result


def file_digest(file: Path) -> str:
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def owned(path: Path) -> bool:
    return not path.is_symlink() and path.stat().st_uid == 0 and not path.stat().st_mode & 0o022


def installed_digest(folder: Path) -> str:
    """Check the actual runtime and generated units too, before any writer stops."""
    links = {"venv/lib64": "lib", "venv/bin/python": "python3", "venv/bin/python3": PYTHON,
             "venv/bin/python3.13": "python3"}
    result = hashlib.sha256()
    if not owned(folder):
        raise Blocked("The staged directory must be controlled by root.")
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if path.is_symlink():
            if path.lstat().st_uid != 0 or os.readlink(path) != links.get(name):
                raise Blocked("An unexpected link was found in the installed release.")
            content = links[name]
        elif not owned(path) or not (path.is_file() or path.is_dir()):
            raise Blocked("Every installed file must be controlled by root.")
        elif name == ".staged":
            continue
        else:
            content = file_digest(path) if path.is_file() else "directory"
        result.update(json.dumps([name, path.lstat().st_mode, content]).encode() + b"\n")
    return result.hexdigest()


def manifest(folder: Path) -> dict:
    """The outer archive hash must come through a trusted channel. This checks the unpacked tree for errors."""
    try:
        meta = json.loads((folder / "manifest.json").read_text())
        if (meta["format"] != 1 or meta["architecture"] not in ("x86_64", "aarch64")
                or not re.fullmatch(r"[a-f0-9]{40}", meta["revision"]) or not RELEASE.fullmatch(meta["release"])
                or not meta["release"].endswith("-" + meta["revision"][:12])):
            raise ValueError
        files = {}
        for path in folder.rglob("*"):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError
            if path.is_file() and path != folder / "manifest.json":
                files[str(path.relative_to(folder))] = file_digest(path)
        if files != meta["files"] or not {"manage.py", "probe.py", "protected_copy.py", "scripts/backup_format.py",
                                         "OPERATIONS.md", "hosted-pilot.md", "requirements.txt", "desk/index.html",
                                         "vademecum.env", "deploy/vm/backup.py", "deploy/vm/library.py"} <= files.keys():
            raise ValueError
    except (KeyError, ValueError, TypeError, OSError):
        raise Blocked("The release is incomplete or changed. Verify the handoff and unpack again.") from None
    return meta


def account() -> pwd.struct_passwd:
    try:
        user = pwd.getpwnam(OPERATOR)
        group = grp.getgrgid(user.pw_gid)
    except KeyError:
        raise Blocked("IT must create the dedicated vademecum service account and group first.") from None
    if (user.pw_uid == 0 or user.pw_gid == 0 or Path(user.pw_shell).name not in {"false", "nologin"}
            or group.gr_name != OPERATOR or set(group.gr_mem) - {OPERATOR}
            or set(os.getgrouplist(OPERATOR, user.pw_gid)) != {user.pw_gid}):
        raise Blocked("The service needs an unprivileged, non-login account with its own group.")
    return user


def capacity(path: Path) -> int:
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def active_release() -> Path | None:
    if not CURRENT.is_symlink():
        if CURRENT.exists():
            raise Blocked("The existing installation is not managed by this installer.")
        return None
    current = CURRENT.resolve(strict=True)
    if current.parent != RELEASES or not RELEASE.fullmatch(current.name) or not (current / ".staged").is_file():
        raise Blocked("The existing installation is not a managed Linux release.")
    return current


def paths() -> None:
    """No adoption of the Mac installation, another product's storage, or administrator-owned unit overrides."""
    for path in (HOME, RELEASES, DATA, COPIES, DATA / "mcp", SETTINGS.parent, SETTINGS, SYSTEM):
        if path.is_symlink() or path.resolve() != path:
            raise Blocked("The managed paths must be real directories and files, without links.")
    tag = HOME / ".managed-linux"
    if HOME.exists() and any(HOME.iterdir()) and not (tag.is_file() and owned(tag)):
        raise Blocked("This VM already has another installation. Stage on a separate VM.")
    if any(path.exists() and not owned(path) for path in (HOME, RELEASES)):
        raise Blocked("Release directories must be controlled by root.")
    for unit in UNITS:
        path = SYSTEM / unit
        if path.is_symlink():
            if Path(os.readlink(path)) != CURRENT / "units" / unit:
                raise Blocked("An existing service belongs to another installation.")
        elif path.exists():
            raise Blocked("An existing service would be overwritten.")
        for base in (SYSTEM, Path("/run/systemd/system"), Path("/usr/lib/systemd/system")):
            if (base / f"{unit}.d").exists():
                raise Blocked("An existing service override needs IT review before activation.")
    if (DATA / ".restoring").exists() or (DATA / ".restored").exists():
        raise Blocked("A restore is unfinished. Keep the desk stopped.")
    current = active_release()
    if current is None:
        if any(path.exists() and any(path.iterdir()) for path in (DATA, COPIES)):
            raise Blocked("The first installation needs empty records and backup directories.")
    else:
        user = account()
        for path in (DATA, DATA / "mcp", COPIES):
            if not path.is_dir() or path.stat().st_uid != user.pw_uid or path.stat().st_mode & 0o077:
                raise Blocked("Check the service account and storage permissions.")
        marker = DATA / ".hosted-pilot"
        if marker.is_symlink() or not marker.is_file() or not SETTINGS.is_file():
            raise Blocked("The existing installation is missing its settings or pilot marker.")
    if SETTINGS.exists() and (not owned(SETTINGS) or not owned(SETTINGS.parent)):
        raise Blocked("The service settings must be controlled by root.")


def configuration(template: Path, chosen: Path) -> None:
    """The institution can set its contact, terms, approved origin and pilot switches. Keep the storage profile fixed."""
    def values(file: Path) -> dict[str, str]:
        found = {}
        for line in file.read_text().splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, equals, value = line.partition("=")
            if not equals or key in found or not re.fullmatch("[A-Z0-9_]+", key) or "\\" in line:
                raise Blocked("Invalid or duplicated setting.")
            found[key] = value
        return found

    original, actual = values(template), values(chosen)
    changeable = {"VADEMECUM_SUPPORT_CONTACT", "VADEMECUM_TERMS_URL", "VADEMECUM_MCP_PUBLIC_URL",
                  "VADEMECUM_QUESTIONS_ENABLED", "VADEMECUM_REVIEW_TOPICS_ENABLED"}
    if any(actual.get(key) != original.get(key) for key in (actual.keys() | original.keys()) - changeable):
        raise Blocked("The hosted storage, network and model profile must match the release.")
    origin = actual.get("VADEMECUM_MCP_PUBLIC_URL", "")
    if origin != "http://127.0.0.1:8766" and not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", origin):
        raise Blocked("The gateway needs its local address or an approved HTTPS origin.")


def preflight(meta: dict) -> None:
    if sys.platform != "linux" or platform.machine() != meta["architecture"]:
        raise Blocked("This package needs a Linux VM matching its processor architecture.")
    if sys.version_info[:2] != (3, 13) or Path(sys.executable).resolve() != Path(PYTHON).resolve():
        raise Blocked("Run this release with the system Python 3.13.")
    if os.geteuid() != 0 or not Path("/run/systemd/system").is_dir():
        raise Blocked("Use an IT administrator session on a systemd VM.")
    if not all(owned(path) for path in (SOURCE, *SOURCE.parents, *SOURCE.rglob("*"))):
        raise Blocked("Unpack in a root-controlled location such as /root, with no group or other write access.")
    if not all(os.access(file, os.X_OK) for file in ("/usr/lib/systemd/systemd-socket-proxyd", "/usr/bin/curl",
                                                  "/usr/bin/systemd-run", "/usr/bin/flock", "/usr/bin/systemd-analyze")):
        raise Blocked("IT must provide systemd-socket-proxyd, curl, systemd-run, systemd-analyze and flock.")
    if int(run("systemctl", "--version").stdout.split()[1]) < 257:
        raise Blocked("This build uses the systemd 257 sandbox or newer.")
    run(PYTHON, "-I", "-c", "import ensurepip, sqlite3, venv; ensurepip.version()")
    account()
    paths()
    check_sandbox()
    configuration(SOURCE / "vademecum.env", SETTINGS if SETTINGS.exists() else SOURCE / "vademecum.env")
    if min(capacity(path) for path in (HOME, DATA, COPIES)) < 2 * GIB:
        raise Blocked("Less than 2 GiB free on a release, records or backup filesystem.")
    if not active_release():
        with closing(socket.socket()) as sock:
            try:
                sock.bind(("127.0.0.1", 8766))
            except OSError:
                raise Blocked("Loopback port 8766 is already occupied.") from None
    print("Archive, CPU, runtime, account, service paths, settings and disk checks passed.", flush=True)


@contextmanager
def exclusive() -> Iterator[None]:
    """Serialize administrative operations without creating a lock in a records directory."""
    with os.fdopen(os.open("/run/vademecum-managed.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Blocked("Another Vademecum operation is still running.") from None
        yield


def private(*command: str | Path, rehearsal: bool = False, backup: bool = False, packed: BinaryIO | None = None) -> None:
    """Temporary service in its own loopback namespace. No caller environment or live records."""
    hidden = f"-/run/dbus -/run/systemd/resolve -/run/nscd -{DATA}"
    props = ["PrivateNetwork=yes", "PrivateTmp=yes", "PrivateDevices=yes", "ProtectHome=yes", "ProtectSystem=strict",
             "NoNewPrivileges=yes", "UMask=0077", "CapabilityBoundingSet=", "IPAddressDeny=any", "IPAddressAllow=localhost",
             "RestrictNamespaces=yes", "ProtectProc=invisible", "PrivatePIDs=yes", "MemoryDenyWriteExecute=yes"]
    if backup:
        # Keep recovery work on the VM's encrypted disk even when /tmp is a small RAM filesystem.
        props.extend((f"EnvironmentFile={SETTINGS}", "Environment=TMPDIR=/var/tmp"))
    if backup and packed is None:
        props.append(f"ReadOnlyPaths={COPIES}")
    else:
        hidden += f" -{COPIES}"
    props.extend((f"InaccessiblePaths={hidden}", "Environment=PYTHONDONTWRITEBYTECODE=1", "RuntimeMaxSec=1800s"))
    run("systemd-run", "--quiet", "--pipe", "--wait", "--collect", "--uid", OPERATOR,
        *(arg for prop in props for arg in ("-p", prop)), *command, timeout=1830, show=rehearsal, packed=packed)


def check_sandbox() -> None:
    """Minimal images can include systemd-run without a working system bus or namespace support."""
    try:
        private(PYTHON, "-I", "-c", "import os, sys; sys.exit(0 if os.getuid() != 0 and "
                "[line.split(':')[0].strip() for line in open('/proc/net/dev') if ':' in line] == ['lo'] else 1)")
    except Blocked:
        raise Blocked("The private service check failed. Check the system D-Bus, account and namespace support.") from None


def prepare_units(folder: Path) -> None:
    """Keep the shared service protections and add only the managed profile's network namespace."""
    units = folder / "units"
    confined = (units / "confined.conf").read_text()
    isolated = (units / "private.conf").read_text()
    for name in (API, GATEWAY, ENTRY, BACKUP):
        path = units / name
        base = path.read_text()
        if name == BACKUP:
            base = base.replace("/opt/vademecum/bin/backup.py", "/opt/vademecum/current/deploy/vm/backup.py")
            isolation = "[Service]\nPrivateNetwork=yes\nInaccessiblePaths=-/run/nscd\n"
        else:
            isolation = isolated
            if name == API:
                isolation += "\nInaccessiblePaths=/var/backups/vademecum\n"
        path.write_text(base + "\n" + confined + "\n" + isolation)


def install_runtime(folder: Path) -> None:
    """All runtime packages come from this handoff. No access to package indexes or the site environment."""
    venv = folder / "venv"
    run(PYTHON, "-I", "-m", "venv", venv)
    python = venv / "bin/python"
    pip = (python, "-I", "-m", "pip", "--isolated", "--disable-pip-version-check", "--no-cache-dir")
    run(*pip, "install", "--no-index", "--find-links", SOURCE / "wheels", "--only-binary=:all:", "--require-hashes",
        "-r", SOURCE / "requirements.txt", timeout=600)
    run(*pip, "install", "--no-index", "--no-deps", *sorted((SOURCE / "application").glob("*.whl")), timeout=300)
    run(*pip, "check")
    data, = venv.glob("lib/python*/site-packages/espeakng_loader/espeak-ng-data")
    shutil.copytree(data, folder / "voices/espeak-ng-data")


def staged(folder: Path, *, source: Path = SOURCE) -> None:
    mark = folder / ".staged"
    if not mark.is_file() or not owned(mark):
        raise Blocked("Stage this release and pass its isolated checks first.")
    if mark.read_text() != file_digest(source / "manifest.json") + " " + installed_digest(folder):
        raise Blocked("The staged release changed. Stage a fresh handoff before switching.")


def stage(folder: Path) -> None:
    """Leave a tested candidate beside the installed release. No live settings, records or services are touched."""
    HOME.mkdir(mode=0o755, exist_ok=True)
    (HOME / ".managed-linux").touch(mode=0o644, exist_ok=True)
    RELEASES.mkdir(mode=0o755, exist_ok=True)
    if folder.exists():
        staged(folder)
        print("This release has already been staged.")
        return
    folder.mkdir(mode=0o755)
    try:
        for name in ("desk", "deploy", "scripts", "units", "voices"):
            shutil.copytree(SOURCE / name, folder / name)
        for name in ("manage.py", "probe.py", "protected_copy.py", "OPERATIONS.md", "hosted-pilot.md",
                     "vademecum.env", "manifest.json"):
            shutil.copyfile(SOURCE / name, folder / name)
        prepare_units(folder)
        install_runtime(folder)
        private(folder / "venv/bin/python", "-I", folder / "probe.py", rehearsal=True)
        (folder / ".staged").write_text(file_digest(SOURCE / "manifest.json") + " " + installed_digest(folder))
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    print(f"Staged {folder.name}. No live switch was made.")


def initialize() -> None:
    user = account()
    for path in (DATA, DATA / "mcp", COPIES):
        path.mkdir(mode=0o700, exist_ok=True)
        path.chmod(0o700)
        os.chown(path, user.pw_uid, user.pw_gid)
    marker = DATA / ".hosted-pilot"
    marker.touch(mode=0o600, exist_ok=False)
    os.chown(marker, user.pw_uid, user.pw_gid)
    SETTINGS.parent.mkdir(mode=0o755, exist_ok=True)
    if not SETTINGS.exists():
        with SETTINGS.open("xb") as target:
            target.write((SOURCE / "vademecum.env").read_bytes())
        SETTINGS.chmod(0o600)


def snapshot() -> str:
    state = run("systemctl", "show", "--property=ActiveState", "--value", BACKUP).stdout.strip()
    if state not in ("inactive", "failed"):
        raise Blocked("A backup is already in progress. Retry after it finishes.")
    previous = {path.name for path in COPIES.glob("vademecum-*.tar.gz")}
    run("systemctl", "start", BACKUP, timeout=900)
    created = [path for path in COPIES.glob("vademecum-*.tar.gz") if path.name not in previous]
    if (len(created) != 1 or not COPY.fullmatch(created[0].name) or "-without-" in created[0].name
            or not created[0].is_file() or created[0].is_symlink()):
        raise Blocked("A new complete backup was not confirmed. Check the backup service before continuing.")
    return created[0].name


def test_copy(folder: Path, name: str) -> None:
    if not COPY.fullmatch(name) or "-without-" in name:
        raise Blocked("The release test needs a complete backup.")
    private(PYTHON, "-I", folder / "deploy/vm/backup.py", "test-isolated", name, folder / "venv/bin/python",
            backup=True, rehearsal=True)


def healthy() -> bool:
    try:
        with closing(HTTPConnection("127.0.0.1", 8766, timeout=7)) as conn:
            conn.request("GET", "/health")
            with conn.getresponse() as response:
                if response.status != 200 or response.read(512) != b'{"status":"ok"}':
                    return False
        with closing(HTTPConnection("127.0.0.1", 8766, timeout=7)) as conn:
            conn.request("GET", "/login")
            with conn.getresponse() as response:
                return (response.status == 200 and response.headers.get_content_type() == "text/html"
                        and b"Vademecum" in response.read(8192))
    except (OSError, HTTPException):
        return False


def service_pid(unit: str) -> int:
    value = run("systemctl", "show", "--property=MainPID", "--value", unit).stdout.strip()
    if not value.isdigit() or int(value) < 2:
        raise Blocked("A required service is not running.")
    return int(value)


def unprivileged(process: Path, user: pwd.struct_passwd | None) -> bool:
    """Verify the running identities and privilege restrictions, including the dynamic service accounts."""
    fields = dict(line.split(":", 1) for line in (process / "status").read_text().splitlines() if ":" in line)
    try:
        uids = [int(value) for value in fields["Uid"].split()]
        gids = [int(value) for value in fields["Gid"].split()]
        groups = {int(value) for value in fields["Groups"].split()}
        return (len(uids) == len(gids) == 4 and min(uids + gids) > 0 and groups <= set(gids)
                and (user is None or (set(uids) == {user.pw_uid} and set(gids) == {user.pw_gid}))
                and fields["NoNewPrivs"].strip() == "1" and int(fields["CapEff"], 16) == 0)
    except (KeyError, ValueError):
        return False


def isolated() -> bool:
    """Check the actual namespaces and file views, without listing any workspace."""
    try:
        processes = {unit: PROC / str(service_pid(unit)) for unit in (NETWORK, API, GATEWAY, ENTRY)}
        user = account()
        for unit, process in processes.items():
            if not unprivileged(process, user if unit in (API, GATEWAY) else None):
                return False
            if (process / "root" / COPIES.relative_to("/")).samefile(COPIES):
                return False
        spaces = {os.stat(path / "ns/net").st_ino for path in processes.values()}
        if len(spaces) != 1 or os.stat(PROC / "self/ns/net").st_ino in spaces:
            return False
        interfaces = (processes[API] / "net/dev").read_text().splitlines()
        if [line.split(":")[0].strip() for line in interfaces if ":" in line] != ["lo"]:
            return False
        gateway = processes[GATEWAY] / "root" / DATA.relative_to("/")
        return (not gateway.samefile(DATA) and (gateway / "mcp").samefile(DATA / "mcp")
                and not (gateway / "learners").exists() and not (gateway / "vademecum-common.sqlite3").exists()
                and (processes[API] / "root" / DATA.relative_to("/")).samefile(DATA)
                and all(not (processes[unit] / "root" / DATA.relative_to("/")).samefile(DATA)
                        for unit in (NETWORK, ENTRY)))
    except (OSError, Blocked):
        return False


def switch(folder: Path) -> None:
    pending = HOME / ".next"
    pending.unlink(missing_ok=True)
    pending.symlink_to(folder)
    os.replace(pending, CURRENT)
    for unit in UNITS:
        link = SYSTEM / unit
        if not link.is_symlink():
            link.symlink_to(CURRENT / "units" / unit)
    run("systemctl", "daemon-reload")
    run("systemd-analyze", "verify", *(SYSTEM / name for name in UNITS))


def stop() -> None:
    run("systemctl", "stop", SOCKET, ENTRY, GATEWAY, API, NETWORK)


def start() -> None:
    run("systemctl", "start", *SERVICES)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if healthy():
            if not isolated():
                raise Blocked("The running services did not pass isolation checks.")
            return
        time.sleep(1)
    raise Blocked("The new services did not return the expected health response.")


def activate(folder: Path) -> None:
    """Switch only after testing the final, quiescent backup. Never restore data during rollback."""
    staged(folder)
    before = active_release()
    if before == folder:
        if healthy():
            raise Blocked("This release is already selected. Use status to check it.")
        # A first activation can fail after the switch. Retry the same checked release
        # in place, without initializing the storage again or adopting another tree.
        try:
            switch(folder)
            start()
        except (Blocked, OSError, KeyboardInterrupt) as reason:
            stop()
            raise Blocked("The selected release did not start. Keep ingress closed and check the services.") from reason
        print(f"Started the selected release {folder.name} on VM loopback.")
        return
    if before:
        if not (healthy() and isolated()):
            raise Blocked("The previous release is not healthy. Investigate before a switch.")
    else:
        initialize()
    try:
        if before:
            stop()
            test_copy(folder, snapshot())
        switch(folder)
        start()
    except (Blocked, OSError, KeyboardInterrupt) as reason:
        try:
            if active_release() != before:
                stop()
                if before:
                    switch(before)
            if before:
                start()
        except (OSError, Blocked):
            run("systemctl", "stop", SOCKET, ENTRY, GATEWAY, API, check=False)
            raise Blocked("Activation and rollback failed. Keep ingress closed. The pre-switch copy remains on the VM.") from None
        previous = "The previous release is serving again." if before else "The first release remains stopped."
        raise Blocked(f"Activation failed. {previous} No records were restored.") from reason
    print(f"Serving {folder.name} on the VM loopback interface only. IT controls boot, scheduled backups and ingress.")


def copy_age(latest: Path | None) -> int | None:
    """Do not let a touched file, a link or an invalid name disguise a missing backup."""
    if not latest or latest.is_symlink() or not latest.is_file() or not latest.stat().st_size:
        return None
    try:
        stamp = latest.name.removeprefix("vademecum-").split(".", 1)[0].split("-", 1)[0]
        made = datetime.strptime(stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).timestamp()
        now, modified = time.time(), latest.stat().st_mtime
        if max(made, modified) > now:
            return None
        return int(now - min(made, modified))
    except (OverflowError, ValueError):
        return None


def enabled(unit: str) -> bool:
    state = run("systemctl", "is-enabled", unit, check=False, timeout=12)
    return state.returncode == 0 and state.stdout.strip() == "enabled"


def schedules_backup(timer: str) -> bool:
    """An enabled timer can be spent or start an entirely different service."""
    state = run("systemctl", "show", "--property=Unit,SubState", timer, check=False, timeout=12)
    fields = set(state.stdout.splitlines())
    return (state.returncode == 0 and f"Unit={BACKUP}" in fields
            and bool(fields & {"SubState=waiting", "SubState=running"}))


def readiness(timer: str = TIMER, *, verify_files: bool = False) -> dict:
    """Only operational facts. No sign-in, records, site names, settings values or addresses."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,199}\.timer", timer):
        raise Blocked("Specify a systemd backup timer name.")
    current = active_release()
    # Socket activation can start the forwarder on the first local request after boot.
    responding = bool(current and healthy())
    unit_states = {unit: run("systemctl", "is-active", unit, check=False, timeout=12).stdout.strip() == "active"
                   for unit in (NETWORK, *SERVICES, timer)}
    result = run("systemctl", "show", "--property=Result", "--value", BACKUP, check=False, timeout=12)
    files = sorted(path for path in COPIES.glob("vademecum-*.tar.gz") if COPY.fullmatch(path.name))
    latest = files[-1] if files else None
    last = copy_age(latest)
    serving = all(unit_states[unit] for unit in (NETWORK, *SERVICES))
    free = {name: capacity(path) // (1024**2) for name, path in (("releases", HOME), ("records", DATA), ("backups", COPIES))}
    checks = {
        "installation": bool(current),
        "services": serving,
        "private_health": serving and responding,
        "isolation": serving and isolated(),
        "boot_enabled": all(enabled(unit) for unit in (API, GATEWAY, SOCKET)),
        "free_space": min(free.values()) >= 2048,
        "restore_settled": all(not (DATA / flag).exists() for flag in (".restoring", ".restored")),
        "backup_job": result.returncode == 0 and result.stdout.strip() == "success",
        "backup_schedule": unit_states[timer] and enabled(timer) and schedules_backup(timer),
        "recent_complete_copy": bool(latest and last is not None and last <= 48 * 3600 and "-without-" not in latest.name),
    }
    if verify_files:
        checks["installed_files"] = False
        if current:
            try:
                staged(current, source=current)
                checks["installed_files"] = True
            except (OSError, Blocked):
                pass
    if current and serving:
        try:
            paths()
            configuration(current / "vademecum.env", SETTINGS)
            checks["profile"] = True
        except (OSError, Blocked):
            checks["profile"] = False
        missing = run("systemd-run", "--quiet", "--pipe", "--wait", "--collect", "--uid", OPERATOR, "-p", "PrivateNetwork=yes",
                      "-p", "ProtectSystem=strict", "-p", "NoNewPrivileges=yes", "-p", "ProtectHome=yes",
                      PYTHON, "-I", current / "deploy/vm/backup.py", "missing", check=False, timeout=30)
        checks["workspace_files"] = missing.returncode == 0 and missing.stdout.strip() == "0"
    return {"release": current.name if current else None, "ok": all(checks.values()), "checks": checks,
            "free_mib": free, "backup_age_seconds": int(last) if last is not None else None,
            "local_timer_active": unit_states[timer]}


def status(as_json: bool, timer: str = TIMER, *, verify_files: bool = False) -> int:
    report = readiness(timer, verify_files=verify_files)
    if as_json:
        print(json.dumps(report, sort_keys=True))
    else:
        print("Private release", report["release"] or "none")
        for name, good in report["checks"].items():
            print("  ok    " if good else "  LOOK  ", name.replace("_", " "))
        print("Free MiB", report["free_mib"])
        print("Local backup timer", "active" if report["local_timer_active"] else "inactive. Check the IT backup schedule.")
        print("Independent backup storage, monitoring delivery and signed approvals require separate confirmation.")
    return int(not report["ok"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("check", "stage", "rehearse", "activate", "backup", "test-backup"):
        commands.add_parser(name)
    report = commands.add_parser("status")
    report.add_argument("--json", action="store_true")
    report.add_argument("--backup-timer", default=TIMER, help="IT's systemd timer, if different from the supplied one")
    report.add_argument("--verify-files", action="store_true", help="also check the full installed release for changes")
    args = parser.parse_args()
    os.umask(0o022)
    try:
        if args.action in {"check", "stage", "rehearse", "activate"}:
            meta = manifest(SOURCE)
            preflight(meta)
            if args.action == "check":
                return 0
            folder = RELEASES / meta["release"]
        elif sys.platform != "linux" or os.geteuid() != 0:
            raise Blocked("Use an IT administrator session on the managed VM.")
        if args.action == "status":
            return status(args.json, args.backup_timer, verify_files=args.verify_files)
        with exclusive():
            paths()
            if args.action == "stage":
                stage(folder)
            elif args.action == "activate":
                activate(folder)
            elif args.action == "rehearse":
                staged(folder)
                private(folder / "venv/bin/python", "-I", folder / "probe.py", "--rehearse", rehearsal=True)
            else:
                current = active_release()
                if not current:
                    raise Blocked("Activate a release first.")
                if args.action == "backup":
                    print("Created", snapshot())
                elif args.action == "test-backup":
                    names = sorted(path.name for path in COPIES.glob("vademecum-*.tar.gz") if COPY.fullmatch(path.name))
                    if not names:
                        raise Blocked("There is no managed backup to test.")
                    test_copy(current, names[-1])
    except (Blocked, OSError, ValueError) as error:
        message = str(error) if isinstance(error, Blocked) else "An operating system or format check failed."
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "checks": {"operator_check": False}}))
        else:
            print(f"Stopped. {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
