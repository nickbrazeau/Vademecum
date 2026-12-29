"""The hosting kit (ADR 0047). No virtual machine starts here. These hold the settings that keep it
closed, and exercise the parts that handle records: the library's copy, the backups and their seal."""

import ast
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import time
import tomllib
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from vademecum import pilot
from vademecum.config import Settings
from vademecum.db import (
    COMMON_DATABASE_FILENAME,
    apply_migrations,
    common_migrations_dir,
    connect,
)
from vademecum.db.migrate import discover
from vademecum.storage import membership
from vademecum_mcp.auth import pages
from vademecum_mcp.auth.store import AccessStore
from vademecum_mcp.config import McpSettings

from deploy.vm import library as transfer
from deploy.vm.tests.stand_in import KIT, PASSPHRASE, backup_program, free_ports, kit, nothing_real, values  # noqa: F401
from scripts import director_library, host

SERVICES = ("vademecum-api", "vademecum-gateway", "vademecum-backup")


# --- what keeps it closed -------------------------------------------------------------------


def test_the_machine_sees_nothing_of_the_mac_and_opens_no_port_on_it():
    text = kit("machine.yaml")
    for setting in ("mounts: []", "propagateProxyEnv: false", "  loadDotSSHPubKeys: false", "  forwardAgent: false", "  hostLoopback: false"):
        assert f"\n{setting}" in text, setting
    assert "\nbase: template:_images/debian-13 " in text          # The full template would share the home folder.
    rules = text.partition("portForwards:\n")[2].partition("containerd:")[0]
    assert rules == "- guestIP: 0.0.0.0\n  guestIPMustBeZero: false\n  proto: any\n  ignore: true\n"


def test_the_firewall_keeps_strangers_out_and_vademecum_in():
    chains = {name: [line.partition(" comment ")[0].strip() for line in body.splitlines() if line.strip() and "#" not in line]
              for name, body in re.findall(r"  chain (\w+) \{\n(.*?)\n  \}", kit("firewall.nft"), re.DOTALL)}
    assert set(chains) == {"in", "through", "out"}
    assert all("policy drop;" in rules[0] for rules in chains.values()) and len(chains["through"]) == 1
    for rule in chains["in"][1:]:
        assert rule in ('iifname "lo" accept', "ct state established,related accept") or re.match(
            r'iifname "(eth0" ip saddr 192\.168\.5\.2|tailscale0") ', rule), rule
    out = chains["out"]
    assert out[2] == 'meta skuid "vademecum" meta l4proto { tcp, udp } th dport 53 reject'     # Before even this machine's own.
    counted = re.search(r"journalctl -k .* -g '([^']+)'", (host.ROOT / "scripts/host.py").read_text())[1]
    refusals = [n for n, rule in enumerate(out) if '"vademecum"' in rule and rule.endswith("reject")]
    assert len(refusals) == 2
    for n in refusals:                             # Each leaves a line in the log, and status counts those.
        assert out[n - 1] == out[n].removesuffix("reject") + f'limit rate 6/minute log prefix "{counted}: "'
    to_a_network = [n for n, rule in enumerate(out) if rule.endswith("accept") and "established" not in rule and '"lo"' not in rule]
    assert out.index('meta skuid "vademecum" reject') < min(to_a_network)
    assert out.index("ip daddr @private4 reject") < out.index("tcp dport { 80, 443 } accept")
    assert out[-1] == "reject"


def test_every_service_is_confined_and_the_gateway_never_sees_a_record():
    confined, installs = kit("confined.conf"), kit("provision.sh")
    for setting in ("NoNewPrivileges=yes", "CapabilityBoundingSet=", "ProtectSystem=strict", "ProtectHome=yes", "IPAddressDeny=any",
                    "IPAddressAllow=localhost", "ProtectProc=invisible", "SystemCallFilter=~@privileged"):
        assert f"\n{setting}\n" in confined, setting
    assert 'put 0644 confined.conf "/etc/systemd/system/$unit.d/confined.conf"' in installs
    for name in SERVICES:
        text = kit(f"{name}.service")
        assert "\nUser=vademecum\n" in text and "\nMemoryDenyWriteExecute=yes\n" in text and f"{name}.service" in installs
    gateway = kit("vademecum-gateway.service")
    assert "\nTemporaryFileSystem=/var/lib/vademecum:ro\n" in gateway and "ReadWritePaths" not in gateway
    assert re.findall(r"^Bind\w*Paths=(.*)$", gateway, re.MULTILINE) == ["/var/lib/vademecum/mcp", "/var/lib/vademecum/.hosted-pilot"]
    assert f"\nInaccessiblePaths={host.COPIES}\n" in gateway and host.COPIES in installs
    assert "InaccessiblePaths=/var/lib/vademecum /var/backups/vademecum" in kit("tunnel.sh")
    assert "flock --shared --wait 180 /var/lib/vademecum " in kit("vademecum-backup.service")


def test_the_desk_stays_off_until_a_restore_is_settled():
    module = backup_program()
    for name in (module.RESTORING, module.RESTORED):
        assert f"\nAssertPathExists=!{host.DATA}/{name}\n" in kit("vademecum-api.service")
    assert "\nRequires=vademecum-api.service\n" in kit("vademecum-gateway.service")      # Without it the gateway does not start either.


def test_the_settings_are_the_pilots_and_hold_no_secret(tmp_path, monkeypatch):
    assert not [name for name in values() if re.search("KEY|TOKEN|SECRET|PASS", name)]
    for name, value in values().items():
        monkeypatch.setenv(name, value)
    settings = Settings(data_dir=tmp_path / "records")
    assert settings.pilot_enabled and settings.tenancy == "multi" and settings.model_provider == "host"
    assert not (settings.literature_enabled or settings.cases_enabled or settings.sources_folder_enabled)
    settings.prepare()


def test_the_contact_and_the_terms_wait_in_the_settings_file_and_both_services_read_them(monkeypatch):
    waiting = dict(re.findall(r"^#(VADEMECUM_\w+)=(.+)$", kit("vademecum.env"), re.MULTILINE))
    assert list(waiting) == ["VADEMECUM_SUPPORT_CONTACT", "VADEMECUM_TERMS_URL"] and not waiting.keys() & values().keys()
    for service in (Settings(), McpSettings()):
        assert (service.support_contact, service.terms_url) == ("", "")
    for name, value in waiting.items():
        monkeypatch.setenv(name, value)
    for service in (Settings(), McpSettings()):
        assert [service.support_contact, service.terms_url] == list(waiting.values())


def test_every_package_is_pinned_to_a_digest_and_is_one_the_code_accepts():
    pinned = {}
    for line in kit("requirements.txt").splitlines():
        if not line.startswith("#"):
            name, version = re.fullmatch(r"([a-z0-9._-]+)==(\S+) --hash=sha256:[0-9a-f]{64}", line).groups()
            pinned[canonicalize_name(name)] = version
    for part in ("api", "mcp"):
        project = tomllib.loads((host.ROOT / "apps" / part / "pyproject.toml").read_text())["project"]
        for text in project["dependencies"] + project.get("optional-dependencies", {}).get("voices", []):
            wanted = Requirement(text)
            if wanted.marker and not wanted.marker.evaluate({"sys_platform": "linux", "platform_system": "Linux"}):
                continue
            if not wanted.name.startswith("vademecum"):
                assert wanted.specifier.contains(pinned[canonicalize_name(wanted.name)]), f"{text}: run ./scripts/host.sh lock"


def test_the_scripts_parse_and_the_backup_needs_nothing_installed():
    for script in (*KIT.glob("*.sh"), host.ROOT / "scripts/host.sh"):
        subprocess.run(["bash", "-n", str(script)], check=True)
    tree = ast.walk(ast.parse(kit("backup.py")))
    used = {name.partition(".")[0] for node in tree if isinstance(node, (ast.Import, ast.ImportFrom))
            for name in ([node.module] if isinstance(node, ast.ImportFrom) else [alias.name for alias in node.names])}
    assert used <= sys.stdlib_module_names


def test_the_check_on_linux_is_started_by_hand_and_names_what_exists():
    """It runs rarely, so a renamed test file or an action of another version has to show here."""
    text, usual = ((host.ROOT / ".github/workflows" / name).read_text() for name in ("linux.yml", "ci.yml"))
    assert "\non:\n  workflow_dispatch:\n\npermissions:\n  contents: read\n" in text
    actions = set(re.findall(r"uses: (\S+)", text))
    assert actions and actions <= set(re.findall(r"uses: (\S+)", usual))
    assert 'pip install --require-hashes --only-binary :all: -r "$RUNNER_TEMP/requirements.txt"' in text
    assert "lock_text(requirements(Path.cwd(), platform.machine()))" in text
    assert set(re.findall(r"^ +arch: (\w+)$", text, re.MULTILINE)) == {"x86_64", "aarch64"}
    named = re.findall(r"^ +((?:apps|deploy)/\S*tests\S*)$", text, re.MULTILINE)
    assert len(named) == 4
    subprocess.run(["bash", "-c", f"ls -d {' '.join(named)}"], cwd=host.ROOT, check=True, stdout=subprocess.DEVNULL)


@pytest.mark.parametrize("words", [
    ["tunnel", "--name", "Desk"], ["tunnel", "--name", "a b"], ["tunnel", "--name", "x;reboot"],
    ["enroll", "resident", "reader", "--through", "tomorrow"], ["enroll", "owner", "reader"], ["enroll", "resident"], ["nonsense"],
    ["invite", "0"], ["invite", "201"], ["invite", "reader"], ["invite", "2", "--for", "reader"], ["suspend"], ["graduate"],
    ["remove"], ["remove", "reader", "second"], ["watch"], ["watch", "--on", "--off"],
    ["backup", "--test", "--only-here"], ["backup", "--also"], ["backup", "--also", "../copies"],
    ["setting", "VADEMECUM_DATA_DIR", "/"], ["setting", "address"], ["setting", "contact", "ask", "me"],
])
def test_a_wrong_word_stops_before_the_machine_is_asked(words, monkeypatch, capsys):
    monkeypatch.setattr(host, "run", lambda *_, **__: pytest.fail("nothing may run"))
    with pytest.raises(SystemExit):
        host.main(words)
    assert "error" in capsys.readouterr().err


# --- the library's copy -----------------------------------------------------------------------


def test_the_library_is_copied_without_sign_ins_and_the_original_is_only_read(tmp_path, monkeypatch):
    monkeypatch.setattr(director_library, "BASE", tmp_path / "private")
    root = director_library.prepare(tmp_path / "private")
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    (drafts / "seminar.txt").write_text("Commit to a prediction before looking at the result.")
    assert director_library.run(["--stage", "--rights", "public_domain", "--attribution", "Fictional source",
                                 "--confirm-rights", str(drafts)]) == 0
    original = tmp_path / "left" / COMMON_DATABASE_FILENAME
    original.parent.mkdir()
    with closing(connect(root / COMMON_DATABASE_FILENAME)) as db:
        db.execute("INSERT INTO site_residents (resident_id, site_id, role, created_at, updated_at)"
                   " VALUES ('lrn_local', ?, 'director', '2026-01-01', '2026-01-01')", (host.SITE,))
        db.commit()
        # As the Mac would leave it after losing power: the last change is only in the journal beside it.
        for file in (COMMON_DATABASE_FILENAME, f"{COMMON_DATABASE_FILENAME}-wal"):
            shutil.copy(root / file, original.parent)
    before = {file: file.read_bytes() for file in original.parent.iterdir()}

    copy = tmp_path / "copy" / COMMON_DATABASE_FILENAME
    copy.parent.mkdir()
    totals = host.hosted_library(original, copy)
    assert totals["documents"] == 1 and totals["held"] == 1
    assert {file: file.read_bytes() for file in before} == before
    with closing(connect(copy)) as db:
        assert [tuple(row) for row in db.execute("SELECT id, name FROM sites")] == [(host.SITE, host.LABEL)]
        assert not db.execute("SELECT 1 FROM site_residents").fetchall()
        assert db.execute("SELECT count(*) FROM knowledge_chunks").fetchone()[0] == 1
    with closing(connect(tmp_path / "other.sqlite3")) as empty:
        empty.commit()
    with pytest.raises(host.Stop, match="not the director library"):
        host.hosted_library(tmp_path / "other.sqlite3", tmp_path / "second.sqlite3")


class Machine:
    """Run the real transfer code on disposable files. No test may contact Lima or start a service."""

    def __init__(self, folder: Path, monkeypatch):
        self.folder = folder
        self.sent = []
        self.truncate = False
        self.during_stop = None
        self.released = None
        self.restarts = []
        monkeypatch.setattr(transfer, "LIBRARY", folder / COMMON_DATABASE_FILENAME)
        monkeypatch.setattr(transfer, "BEFORE", folder / (COMMON_DATABASE_FILENAME + ".before"))
        monkeypatch.setattr(transfer, "services", self.services)
        monkeypatch.setattr(transfer, "file_step", lambda *args: transfer.main(list(args)))
        monkeypatch.setattr(host, "run", lambda *_, **__: pytest.fail("nothing may contact the VM"))
        monkeypatch.setattr(host, "need_running", lambda: None)
        for name in ("asked", "own", "inside", "as_vademecum"):
            monkeypatch.setattr(host, name, getattr(self, name))

    def services(self, action):
        self.sent.append(action)
        if action == "stop" and self.during_stop:
            callback, self.during_stop = self.during_stop, None
            return callback()
        if action == "start" and self.restarts:
            return self.restarts.pop(0)()
        return True

    def asked(self, database, question):
        with closing(sqlite3.connect(f"{(self.folder / database).as_uri()}?mode=ro", uri=True)) as db:
            return [list(row) for row in db.execute(question)]

    def own(self, *command):
        assert command[:3] == (f"{host.CURRENT}/venv/bin/python", "-I", "-c")
        # Without -I, so that it is the program under test, also where another checkout is the installed one.
        result = subprocess.check_output([sys.executable, *command[2:]], text=True)
        return result if self.released is None else json.dumps(self.released)

    def as_vademecum(self, *command, input, **options):
        assert command[:4] == ("/usr/bin/python3", "-I", "/opt/vademecum/bin/library.py", "receive")
        self.sent.append("receive")
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(input[:-1] if self.truncate else input)))
            result = transfer.main(list(command[3:]))
        return subprocess.CompletedProcess(command, result)

    def inside(self, *command, **options):
        assert command[:4] == ("systemd-run", "--quiet", "--wait", "--collect")
        assert f"--unit=vademecum-library-{command[-3]}" in command
        assert "IPAddressDeny=any" in command and "--pipe" not in command and "--pty" not in command
        assert command[-7:-3] == ("/usr/bin/python3", "-I", "/opt/vademecum/bin/library.py", "install")
        return subprocess.CompletedProcess(command, transfer.main(list(command[-4:])))


@pytest.fixture
def machine(tmp_path, monkeypatch):
    monkeypatch.setattr(director_library, "BASE", tmp_path / "private")
    root = director_library.prepare(tmp_path / "private")
    records = tmp_path / "machine"
    records.mkdir()
    original = root / COMMON_DATABASE_FILENAME
    host.hosted_library(original, records / COMMON_DATABASE_FILENAME)
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    (drafts / "seminar.txt").write_text("Commit to a prediction before looking at the result.")
    assert director_library.run(["--stage", "--rights", "public_domain", "--attribution", "Fictional source",
                                 "--confirm-rights", str(drafts)]) == 0
    vm = Machine(records, monkeypatch)
    vm.original = original
    vm.first = transfer.LIBRARY.read_bytes()
    mac = original.read_bytes()
    yield vm
    assert original.read_bytes() == mac


def test_library_once_and_replace(machine, capsys):
    with pytest.raises(host.Stop, match="already has a library"):
        host.main(["library"])
    assert not machine.sent
    # Simulate the machine's first start, before it has a program.
    with closing(sqlite3.connect(transfer.LIBRARY)) as db:
        db.execute("DELETE FROM sites")
        db.commit()
    assert host.main(["library"]) == 0
    assert machine.sent == ["receive", "stop", "start"]
    assert "1 source," in capsys.readouterr().out
    assert sorted(machine.folder.iterdir()) == [transfer.LIBRARY]
    assert transfer.LIBRARY.stat().st_mode & 0o777 == 0o600
    with closing(connect(transfer.LIBRARY)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert db.execute("SELECT count(*) FROM site_residents").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM knowledge_documents").fetchone()[0] == 1
    assert host.main(["library", "--replace"]) == 0


def test_reported_totals_are_read_back_from_the_hosted_database(machine, monkeypatch):
    def stale(database, query):
        return [[0, 0, 0, 0]] if query == host.LIBRARY_TOTALS else machine.asked(database, query)

    monkeypatch.setattr(host, "asked", stale)
    with pytest.raises(host.Stop, match="hosted counts differ"):
        host.main(["library", "--replace"])
    assert machine.sent == ["receive", "stop", "start"]
    assert machine.asked(COMMON_DATABASE_FILENAME, host.LIBRARY_TOTALS) == [[1, 0, 1, 0]]


@pytest.mark.parametrize(("role", "status"), [("director", "active"), ("director", "suspended"), ("resident", "graduated")])
def test_even_an_ended_enrollment_refuses_replacement_before_upload_and_after_stop(machine, role, status):
    def enroll():
        with closing(connect(transfer.LIBRARY)) as db:
            membership.enroll(db, account="lrn_one", site_id=host.SITE, role=role, through=date(2099, 1, 1))
            membership.set_status(db, site_id=host.SITE, account="lrn_one", status=status)
        return True

    machine.during_stop = enroll
    for _ in range(2):
        with pytest.raises(host.Stop, match="Someone is enrolled"):
            host.main(["library", "--replace"])
        assert machine.asked(COMMON_DATABASE_FILENAME, host.BUILT_ON) == [[1]]
        assert machine.sent == ["receive", "stop", "start"]
        assert not transfer.BEFORE.exists()


def test_library_requires_the_same_migrations_on_both_sides(machine, tmp_path):
    versions = {str(s.version): s.checksum for s in discover(common_migrations_dir())}
    newest = max(versions, key=int)
    for machine.released in ({**versions, newest: "wrong"}, {k: v for k, v in versions.items() if k != newest}):
        with pytest.raises(host.Stop, match="host.sh deploy first"):
            host.main(["library", "--replace"])
    machine.released = {**versions, str(int(newest) + 1): "later"}  # An older folder. To deploy from it would switch the desk off.
    with pytest.raises(host.Stop, match="Use the folder with the newer version"):
        host.main(["library", "--replace"])
    local = tmp_path / "damaged"
    shutil.copy(machine.original, local)
    with closing(sqlite3.connect(local)) as db:
        db.execute("UPDATE schema_migrations SET checksum='changed' WHERE version=1")
        db.commit()
    with pytest.raises(host.Stop, match="Nothing was sent"):
        host.hosted_library(local, tmp_path / "copy")
    assert not machine.sent and transfer.LIBRARY.read_bytes() == machine.first


@pytest.mark.parametrize("marker", [".local-director", ".hosted-pilot"])
def test_only_a_dedicated_local_library_can_be_sent(machine, marker):
    (machine.original.parent / marker).unlink()
    with pytest.raises(host.Stop, match="dedicated director library"):
        host.main(["library", "--replace"])
    assert not machine.sent


def test_a_backup_or_enrollment_prevents_the_swap_and_discards_the_upload(machine):
    fd = os.open(machine.folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
        with pytest.raises(host.Stop, match="offline"):
            host.main(["library", "--replace"])
    finally:
        os.close(fd)
    assert machine.sent == ["receive"]
    assert list(machine.folder.iterdir()) == [transfer.LIBRARY]
    assert transfer.LIBRARY.read_bytes() == machine.first


def test_a_write_failure_leaves_no_partial_file_and_does_not_touch_other_uploads(machine, monkeypatch):
    def disk_full(_fd):
        raise OSError("No space left")

    with monkeypatch.context() as patch:
        patch.setattr(transfer.os, "fsync", disk_full)
        with pytest.raises(OSError, match="No space left"):
            host.main(["library", "--replace"])
    assert list(machine.folder.iterdir()) == [transfer.LIBRARY]
    with pytest.raises(FileExistsError):
        transfer.receive(transfer.LIBRARY, "0" * 64)
    assert transfer.LIBRARY.read_bytes() == machine.first


def test_partial_copy_cannot_stop_the_desk_or_replace_the_recovery_copy(machine):
    machine.truncate = True
    with pytest.raises(host.Stop, match="did not arrive whole"):
        host.main(["library", "--replace"])
    assert machine.sent == ["receive"]
    machine.truncate = False
    transfer.BEFORE.write_bytes(b"previous recovery")
    with pytest.raises(host.Stop, match="previous library"):
        host.main(["library", "--replace"])
    assert transfer.BEFORE.read_bytes() == b"previous recovery"
    assert transfer.LIBRARY.read_bytes() == machine.first and "stop" not in machine.sent
    assert len(list(machine.folder.iterdir())) == 2


def test_swap_rechecks_the_bytes_and_the_first_install_gate_with_the_services_down(machine):
    def spoil():
        next(machine.folder.glob("*.arriving")).write_bytes(b"cut short")
        return True

    machine.during_stop = spoil
    with pytest.raises(host.Stop, match="did not arrive whole"):
        host.main(["library", "--replace"])
    assert machine.sent == ["receive", "stop", "start"]
    other = machine.folder / "other"
    other.write_bytes(b"another copy")
    assert transfer.swap(other, hashlib.sha256(other.read_bytes()).hexdigest(), False) == transfer.OCCUPIED
    assert transfer.LIBRARY.read_bytes() == machine.first


def test_failed_stop_still_restarts_the_desk(machine):
    machine.during_stop = lambda: False
    with pytest.raises(host.Stop, match="offline"):
        host.main(["library", "--replace"])
    assert machine.sent == ["receive", "stop", "start"]
    assert transfer.LIBRARY.read_bytes() == machine.first
    assert sorted(machine.folder.iterdir()) == [transfer.LIBRARY]


def test_unhealthy_library_is_rolled_back_only_after_stopping_again(machine):
    def fail():
        assert transfer.BEFORE.read_bytes() == machine.first
        assert transfer.LIBRARY.read_bytes() != machine.first
        for suffix in ("-wal", "-shm", "-journal"):
            Path(f"{transfer.LIBRARY}{suffix}").write_bytes(b"from the newer library")
        return False

    machine.restarts = [fail]
    with pytest.raises(host.Stop, match="one before it is back"):
        host.main(["library", "--replace"])
    assert machine.sent == ["receive", "stop", "start", "stop", "start"]
    assert transfer.LIBRARY.read_bytes() == machine.first
    assert sorted(machine.folder.iterdir()) == [transfer.LIBRARY]


def test_a_failed_rollback_keeps_the_previous_library_and_refuses_to_clobber_it(machine):
    def fail():
        machine.during_stop = lambda: False
        return False

    machine.restarts = [fail]
    with pytest.raises(host.Stop, match="recovery copy"):
        host.main(["library", "--replace"])
    with pytest.raises(host.Stop, match="previous library"):
        host.main(["library", "--replace"])
    assert transfer.BEFORE.read_bytes() == machine.first


def test_crash_journal_is_applied_before_preserving_the_old_library(machine, tmp_path):
    # Simulate a crash with committed changes still outside the main file.
    live = tmp_path / "live"
    shutil.copy(transfer.LIBRARY, live)
    with closing(connect(live)) as db:
        db.execute("UPDATE sites SET name='Last committed name'")
        for suffix in ("", "-wal"):
            shutil.copy(Path(f"{live}{suffix}"), Path(f"{transfer.LIBRARY}{suffix}"))
    machine.restarts = [lambda: False]
    with pytest.raises(host.Stop, match="one before it is back"):
        host.main(["library", "--replace"])
    assert machine.asked(COMMON_DATABASE_FILENAME, "SELECT name FROM sites") == [["Last committed name"]]


# --- copies of the records --------------------------------------------------------------------


def test_a_sealed_copy_opens_only_unchanged_with_its_own_name_and_key():
    key, name, records = os.urandom(32), "vademecum-20261223T010000Z.tar.gz", b"a resident's own words"
    sealed = host.seal(key, name, records)
    assert records not in sealed and host.unseal(key, name, sealed) == records
    changed = sealed[:-1] + bytes([sealed[-1] ^ 1])
    for wrong in ((os.urandom(32), name, sealed), (key, "vademecum-20250101T010000Z.tar.gz", sealed), (key, name, changed), (key, name, records)):
        with pytest.raises(host.Stop, match="changed, renamed"):
            host.unseal(*wrong)


@pytest.fixture
def backup(tmp_path, monkeypatch):
    """The machine's backup script, pointed at a small set of hosted records."""
    module = backup_program()
    data = tmp_path / "records"
    for name, value in values().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("VADEMECUM_DATA_DIR", str(data))
    settings = Settings()
    monkeypatch.setattr(pilot, "get_settings", lambda: settings)
    assert pilot.run(["--site", "east", "create-site", "--name", "East"]) == 0
    pilot.Workspaces(settings, open_services=lambda _: None)      # As at the first start of the API, long before any copy.
    with closing(AccessStore(data / "mcp" / "access.sqlite3")) as store:
        module.learner = store.redeem_invite(code=store.create_invite(), handle="reader", passphrase=PASSPHRASE)
        module.token = store.issue_tokens(client_id="assistant", scopes=["vademecum"], resource="https://desk.example/mcp", access_ttl=600,
                                          refresh_ttl=600, learner_id=module.learner).access_token
    own = data / "learners" / module.learner
    (own / "podcasts").mkdir(parents=True)
    (own / "podcasts" / "bundle.mp3").write_bytes(b"recording")
    with closing(connect(own / "vademecum.sqlite3")) as db:
        apply_migrations(db)
    (tmp_path / "copies").mkdir()
    port, gate = free_ports()
    for name, value in (("DATA", data), ("COPIES", tmp_path / "copies"), ("PYTHON", sys.executable), ("TEST_PORT", port), ("TEST_GATE", gate)):
        monkeypatch.setattr(module, name, value)
    return module


def test_a_copy_opens_somewhere_else_and_replaces_nothing_it_does_not_keep(backup, capsys):
    assert backup.main(["test"]) == 64                            # There is no copy yet, and it says so.
    assert backup.main(["make"]) == 0
    copy = backup.copies()[-1]
    assert copy.stat().st_mode & 0o077 == 0
    with tarfile.open(copy) as pack:
        names = {name.removeprefix("./") for name in pack.getnames()}
    own = f"learners/{backup.learner}/vademecum.sqlite3"
    assert {own, "mcp/access.sqlite3", COMMON_DATABASE_FILENAME, ".hosted-pilot", "manifest.json"} <= names
    assert not [name for name in names if "podcasts" in name]

    assert backup.main(["test"]) == 0
    assert "3 databases, 1 of them residents' own" in capsys.readouterr().out

    with closing(connect(backup.DATA / own)) as db:
        db.execute("INSERT INTO learner_profile (id, preferences, podcast_minutes, updated_at) VALUES (1, 'after the copy', 5, '2026-01-01')")
        db.commit()
    assert backup.main(["restore", copy.name]) == 0
    with closing(connect(backup.DATA / own)) as db:
        assert not db.execute("SELECT 1 FROM learner_profile").fetchall()
    aside = next(backup.COPIES.glob("replaced-*"))                # What was there is moved aside, not lost.
    with closing(connect(aside / own)) as db:
        assert db.execute("SELECT preferences FROM learner_profile").fetchone()[0] == "after the copy"
    assert (backup.DATA / ".hosted-pilot").exists() and not list(backup.COPIES.glob(".*"))
    with closing(AccessStore(backup.DATA / "mcp" / "access.sqlite3")) as store:
        assert store.load_token(backup.token, "access") is None and [who.handle for who in store.list_learners()] == ["reader"]

    # The person leaves for good. The same copy brings back the site and nobody.
    assert pilot.run(["--site", "east", "remove", "--handle", "reader"]) == 0
    assert backup.main(["restore", copy.name]) == 0
    assert "deletions (1)" in capsys.readouterr().out
    assert not (backup.DATA / own).exists() and not (backup.DATA / ".restored").exists()
    with closing(AccessStore(backup.DATA / "mcp" / "access.sqlite3")) as store:
        assert not store.list_learners()


@pytest.mark.parametrize("error", ["archive", "directory", None])
def test_backups_reach_storage_before_retention_runs(backup, monkeypatch, error):
    previous = backup.COPIES / "vademecum-20250101T000000Z.tar.gz"
    previous.write_bytes(b"earlier copy")
    events = []
    sync = os.fsync

    def checked(fd):
        item = "directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "archive"
        events.append(item)
        if item == error:
            raise OSError("write failed")
        sync(fd)

    monkeypatch.setattr(backup.os, "fsync", checked)
    monkeypatch.setattr(backup, "prune", lambda: events.append("retention"))
    if error:
        with pytest.raises(OSError, match="write failed"):
            backup.make()
        assert events == (["archive"] if error == "archive" else ["archive", "directory"])
        if error == "archive":
            assert backup.copies() == [previous]
    else:
        assert backup.make().is_file()
        assert events == ["archive", "directory", "retention"]
    assert previous.read_bytes() == b"earlier copy"


def test_a_repeated_timestamp_preserves_the_first_backup(backup, monkeypatch):
    monkeypatch.setattr(backup.time, "sleep", lambda _: None)
    monkeypatch.setattr(backup, "now", lambda: "20261030T102030Z")
    first = backup.make()
    identity = first.stat().st_ino
    with pytest.raises(SystemExit, match="already exists"):
        backup.make()
    assert first.stat().st_ino == identity and backup.copies() == [first]


def test_an_immediate_second_backup_waits_for_a_new_timestamp(backup, monkeypatch):
    stamps = iter(["20261030T102030Z", "20261030T102030Z", "20261030T102031Z"])
    monkeypatch.setattr(backup, "now", lambda: next(stamps))
    waits = []
    monkeypatch.setattr(backup.time, "sleep", waits.append)
    first, second = backup.make(), backup.make()
    assert waits == [1] and first != second and backup.copies() == [first, second]


def test_a_changed_or_incomplete_copy_is_refused_and_the_records_stay(backup, tmp_path):
    copy = backup.make()
    for change in ("changed", "missing"):
        place = tmp_path / change
        with tarfile.open(copy) as pack:
            pack.extractall(place, filter="data")
        if change == "changed":
            with closing(connect(place / COMMON_DATABASE_FILENAME)) as db:
                db.execute("UPDATE sites SET name = 'Elsewhere'")
                db.commit()
        else:
            (place / "mcp/access.sqlite3").unlink()
        with tarfile.open(backup.COPIES / f"vademecum-{change}.tar.gz", "w:gz") as pack:
            pack.add(place, arcname=".")
        with pytest.raises(SystemExit, match="incomplete or changed"):
            backup.restore(backup.COPIES / f"vademecum-{change}.tar.gz")
    cut = backup.COPIES / "vademecum-cut.tar.gz"
    cut.write_bytes(copy.read_bytes()[:-2000])
    with pytest.raises(SystemExit, match="incomplete or changed"):
        backup.restore(cut)
    with pytest.raises(SystemExit, match="no copy with that name"):
        backup.main(["restore", "../../etc/passwd"])
    assert (backup.DATA / COMMON_DATABASE_FILENAME).exists() and not list(backup.COPIES.glob("replaced-*"))


@pytest.mark.parametrize(("days", "stays"), ((15, False), (13, True)))
def test_what_a_power_cut_left_beside_the_copies_goes_after_two_weeks(backup, days, stays):
    """Each of these can be an unpacked copy of everyone's records."""
    left = [backup.COPIES / name for name in (".making-a", ".testing-b", ".preparing-c", ".swap", "replaced-20261201T031500Z")]
    for folder in left:
        (folder / "learners").mkdir(parents=True)
        os.utime(folder, (time.time() - days * 86400,) * 2)
    assert backup.make().is_file()                         # As every night.
    assert [folder.exists() for folder in left] == [stays] * len(left)


def test_old_copies_go_but_never_the_last_three(backup, tmp_path):
    ages = (40, 30, 20, 16, 15)
    for folder, name in ((backup.COPIES, "vademecum-{}.tar.gz"), (tmp_path / "mac", "vademecum-{}.tar.gz.sealed")):
        folder.mkdir(exist_ok=True)
        for number, days in enumerate(ages):
            file = folder / name.format(number)
            file.touch()
            os.utime(file, (time.time() - days * 86400,) * 2)
    backup.prune()
    host.prune(tmp_path / "mac", os.urandom(32))
    for folder in (backup.COPIES, tmp_path / "mac"):
        assert [file.name.split("-")[1][0] for file in sorted(folder.iterdir())] == ["2", "3", "4"]


def test_what_residents_are_told_about_copies_and_the_log_is_what_happens(backup):
    told = " ".join(pages.what_is_kept("", "").body.decode().split())
    assert "copied every night" in told and "OnCalendar=*-*-* 03:30" in kit("vademecum-backup.timer")
    assert "On the server these are removed after about two weeks." in told and backup.KEEP_DAYS == 14
    assert "encrypted copies outside it, on another computer or a separate disk." in told
    assert "at least two weeks, and until newer ones are there. A backup of that computer can hold them longer." in told
    assert (host.KEEP_DAYS, host.KEEP_AT_LEAST) == (14, 3)
    # An assistant's sign-in is stored with its time until it would have ended.
    assert "For about a month the server also keeps" in told and "MaxRetentionSec=30day" in kit("provision.sh")
    assert McpSettings().mcp_refresh_token_ttl == 30 * 86400 and "VADEMECUM_MCP_REFRESH_TOKEN_TTL" not in values()
