"""deploy/vm/release.sh itself, with a folder in place of the machine. What only a machine has stands first on PATH as a small
script. The copies and the check of everyone's records are the real program, and so is what brings a database up to date."""

import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest
from vademecum.db import COMMON_DATABASE_FILENAME

from deploy.vm.tests.stand_in import KIT, founded, free_ports, nothing_real, stamp, values, vm  # noqa: F401
from deploy.vm.tests.test_host_damaged import GARBAGE, nobody_named
from deploy.vm.tests.test_host_deploy import checkout  # noqa: F401
from scripts import host

STAND_INS = {
    "sleep": "",
    "seq": "echo 1 2",                            # Two tries are enough here.
    "journalctl": 'echo "The journal: $*"; cat "$M/journal"',
    # The desk answers unless the release that was put in place last is one that does not start.
    "curl": """case " $* " in *" --max-time 7 "*" --write-out "%*) ;; *) exit 92 ;; esac
case " $(cat "$M/broken") " in *" $(cat "$M/running") "*) exit 7 ;; esac
if [ -e "$M/response-$(cat "$M/running")" ]; then cat "$M/response-$(cat "$M/running")"
else printf '%s' '{"status":"ok"}200'; fi""",
    "systemctl": """
echo "$*" >> "$M/asked"
case "$*" in
  "start vademecum-backup")
    [ ! -e "$M/stuck" ] || exit 1
    set -a; . "$M/etc/vademecum/vademecum.env"; set +a
    "$REAL_PYTHON" -I "$M/opt/vademecum/bin/backup.py" make > "$M/journal" 2>&1
    ended=$?; [ ! -e "$M/late fault" ] || ended=1
    echo $ended > "$M/ended"; [ $ended = 0 ] ;;
  "show --property=ExecMainStatus --value vademecum-backup") cat "$M/ended" ;;
  "restart vademecum-api vademecum-gateway") basename "$(readlink "$M/opt/vademecum/current")" > "$M/running" ;;
  *) echo "the stand-in does not know: systemctl $*" >&2; exit 99 ;;
esac""",
    # Refuses whatever is less confined than it has to be, and puts the live records out of reach for as long as it runs.
    "systemd-run": """
missing="--uid=vademecum IPAddressDeny=any IPAddressAllow=localhost UMask=0077 PrivateTmp=yes NoNewPrivileges=yes "
hidden=
while [ "$1" != "${1#-}" ]; do
  [ "$1" != -p ] || shift
  case "$1" in
    EnvironmentFile=*) set -a; . "${1#*=}"; set +a ;;
    "InaccessiblePaths=-/run/dbus -/run/systemd/resolve $M/var/lib/vademecum") hidden=yes ;;
    *) before="${missing%%"$1 "*}"; [ "$before" = "$missing" ] || missing="$before${missing#*"$1 "}" ;;
  esac
  shift
done
[ -z "$missing" ] && [ "$hidden" ] && [ "$1" = /usr/bin/python3 ] || { echo "not confined: $missing$1" >&2; exit 98; }
shift
echo checked >> "$M/asked"
mv "$M/var/lib/vademecum" "$M/hidden"
CONFINED=yes "$REAL_PYTHON" "$@"; ended=$?
mv "$M/hidden" "$M/var/lib/vademecum"
exit $ended""",
    # Makes the environment of a release. Its Python installs nothing and runs nothing of Vademecum's for root.
    "python3": """
[ "$1 $2" = "-m venv" ] || exit 99
mkdir -p "$3/bin"
cp "$M/release-python" "$3/bin/python\"""",
}
# It writes down what it was asked to install, and leaves a file that everyone could change.
RELEASE_PYTHON = """#!/bin/sh
case "$*" in "-m pip "* | "-m compileall "*)
  echo "$*" >> "$VADEMECUM_MACHINE/steps"
  mkdir -p "${0%/bin/python}/lib" && echo > "${0%/bin/python}/lib/package.py" && chmod 666 "${0%/bin/python}/lib/package.py"
  exit ;;
esac
[ "$CONFINED" ] || { echo "Vademecum's own program ran as root" >&2; exit 97; }
case "$*" in
  "-m vademecum_mcp revoke-all") ;;
  "-m vademecum") exec "$REAL_PYTHON" -c "$DESK" ;;
  "-m vademecum_mcp serve --http") VADEMECUM_PORT="$VADEMECUM_MCP_PORT" exec "$REAL_PYTHON" -c "$DESK" ;;
  "-c "*) exec "$REAL_PYTHON" "$@" ;;
  *) exit 99 ;;
esac
"""
# The API and the gateway as far as their health answer goes. That the real ones start on a copy is tested in test_host.py.
DESK = """
import http.server, os
class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
        self.wfile.write(b'{"status":"ok","pilot_enabled":true,"tenancy":"multi","model_mode":"host"}'
                         if self.path == "/api/health" else b'{"status":"ok"}')
    def log_message(self, *_): pass
http.server.HTTPServer(("127.0.0.1", int(os.environ["VADEMECUM_PORT"])), Health).serve_forever()
"""
# What the real one leaves behind, as far as a release needs it.
PROVISION = """
sed "s/18765/$FREE_PORT/; s/18766/$FREE_GATE/" backup.py > "$M/opt/vademecum/bin/backup.py"
echo "The machine is locked down and up to date."
"""
VOICES = """
echo "voices with $VADEMECUM_PYTHON" >> "$M/steps"
echo > "$VADEMECUM_VOICES_DIR/voice" && chmod 600 "$VADEMECUM_VOICES_DIR/voice"
"""


def fingerprints(folder) -> dict[str, str]:
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.rglob("*") if path.is_file()}


class Place:
    """A folder with everything release.sh finds in the machine."""

    def __init__(self, folder, records):
        self.folder, self.accounts, self.kit = folder, {}, folder.parent / "release"
        self.root, self.copies, self.records = (folder / part for part in ("opt/vademecum", "var/backups/vademecum", "var/lib/vademecum"))
        for part in (self.root / "bin", self.root / "releases", self.root / "voices", self.copies, folder / "etc/vademecum", folder / "path"):
            part.mkdir(parents=True)
        shutil.copytree(records, self.records)
        settings = values() | {"VADEMECUM_DATA_DIR": self.records, "VADEMECUM_BACKUP_DIR": self.copies}
        (folder / "etc/vademecum/vademecum.env").write_text("".join(f"{name}={value}\n" for name, value in settings.items()))
        for name, text in STAND_INS.items():
            (folder / "path" / name).write_text(f'#!/bin/sh\nM="$VADEMECUM_MACHINE"\n{text}\n')
            (folder / "path" / name).chmod(0o700)
        (folder / "release-python").write_text(RELEASE_PYTHON)
        (folder / "release-python").chmod(0o700)
        for name in ("asked", "steps", "broken", "journal", "running", "ended"):
            (folder / name).touch()
        port, gate = free_ports()
        self.environment = {
            "PATH": f"{folder / 'path'}:/usr/bin:/bin:/usr/sbin:/sbin", "VADEMECUM_MACHINE": str(folder), "FREE_PORT": port, "FREE_GATE": gate,
            "REAL_PYTHON": sys.executable, "DESK": DESK, "PYTHONPATH": os.pathsep.join(sys.path), "PYTHONDONTWRITEBYTECODE": "1"}

    def install(self, name: str) -> tuple[int, str]:
        """Run the real file as host.py sends it. Returns how it ended and what the operator read."""
        shutil.rmtree(self.kit, ignore_errors=True)
        (self.kit / "desk").mkdir(parents=True)
        for file in ("release.sh", "backup.py", "requirements.txt"):
            shutil.copy(KIT / file, self.kit)
        for file, text in (("provision.sh", PROVISION), ("voices.sh", VOICES), ("RELEASE", f"{name}\n"), ("one.whl", "")):
            (self.kit / file).write_text(f'M="$VADEMECUM_MACHINE"\n{text}' if file.endswith(".sh") else text)
        (self.kit / "desk/index.html").touch(mode=0o600)
        for file in ("asked", "steps"):
            (self.folder / file).write_text("")
        done = subprocess.run(["bash", str(self.kit / "release.sh")], env=self.environment, check=False, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return done.returncode, done.stdout

    def current(self) -> str:
        return os.path.basename(os.readlink(self.root / "current"))

    def running(self) -> str:
        """The release that was put in place when the services last started."""
        return (self.folder / "running").read_text().strip()

    def releases(self) -> set[str]:
        return {path.name for path in (self.root / "releases").iterdir()}

    def asked(self) -> list[str]:
        return (self.folder / "asked").read_text().splitlines()

    def python(self, old: str, new: str) -> None:
        """Another release, as far as its Python goes."""
        assert old in RELEASE_PYTHON
        (self.folder / "release-python").write_text(RELEASE_PYTHON.replace(old, new, 1))

    def broken(self, *names: str) -> None:
        (self.folder / "broken").write_text(" ".join(names))

    def own(self, handle: str):
        return self.records / "learners" / self.accounts[handle] / "vademecum.sqlite3"


FIRST, SECOND, THIRD = (f"{stamp(days=-days)}-{commit}" for days, commit in ((3, "aaaaaaa"), (2, "bbbbbbb"), (1, "ccccccc")))
BACKUP, RESTART, CHECK = "start vademecum-backup", "restart vademecum-api vademecum-gateway", "checked"


@pytest.fixture
def place(founded, tmp_path):
    data, accounts = founded
    machine = Place(tmp_path / "machine", data)
    machine.accounts = accounts
    return machine


@pytest.fixture
def used(place):
    """A machine that already runs a release."""
    assert place.install(FIRST)[0] == 0
    return place


def nothing_left(place) -> bool:
    """No part of a release or of an unpacked copy, and the live records out of nobody's way."""
    return not [path for path in place.copies.iterdir() if path.name.startswith(".")] and place.records.exists()


def test_the_first_release_has_nothing_to_copy_or_to_open(place):
    code, said = place.install(FIRST)
    assert (code, place.current(), place.running(), place.releases()) == (0, FIRST, FIRST, {FIRST})
    assert place.asked() == [RESTART] and not list(place.copies.iterdir()) and said.endswith(f"Running {FIRST}.\n")
    assert (place.root / "releases" / FIRST / "desk").is_dir() and (place.root / "releases" / FIRST / "RELEASE").read_text() == f"{FIRST}\n"


def test_a_first_release_that_does_not_start_says_so(place):
    place.broken(FIRST)
    code, said = place.install(FIRST)
    assert code == 1 and "Running" not in said and "running again" not in said


def test_reinstalling_the_live_release_does_not_erase_it(used):
    live = used.root / "current" / "do-not-remove"
    live.touch()
    code, said = used.install(FIRST)
    assert code == 1 and "already in use" in said and live.exists()
    assert used.asked() == [] and used.current() == FIRST


@pytest.mark.parametrize("answer", ['{"status":"ok"}302', "login page200", '{"status":"unavailable"}200'])
def test_bad_health_answers_trigger_rollback_without_printing_the_reply(used, answer):
    (used.folder / f"response-{SECOND}").write_text(answer)
    code, said = used.install(SECOND)
    assert code == 1 and answer not in said and "running again" in said
    assert used.current() == used.running() == FIRST


def emptied(place) -> None:
    """The records as they are before the first start of the API."""
    for path in place.records.iterdir():
        if path.is_dir():
            shutil.rmtree(path)
        elif path.name != ".hosted-pilot":
            path.unlink()


def test_a_repaired_release_follows_a_first_one_that_never_made_a_database(place):
    emptied(place)
    place.broken(FIRST)
    assert place.install(FIRST)[0] == 1
    code, said = place.install(SECOND)
    assert (code, place.current(), place.running()) == (0, SECOND, SECOND), said
    assert "0 databases, 0 of them residents' own. All were unpacked" in said


def test_a_new_release_opens_everyones_records_in_a_copy_and_takes_over(used):
    live = fingerprints(used.records)
    code, said = used.install(SECOND)
    assert (code, used.current(), used.running()) == (0, SECOND, SECOND), said
    assert used.asked() == [BACKUP, CHECK, RESTART]
    copy, = used.copies.iterdir()
    assert f"{copy.name}: 4 databases, 2 of them residents' own. All were unpacked, checked, brought up to date and opened" in said
    assert fingerprints(used.records) == live                     # They are brought up to date later, by their owners' first request.
    assert used.install(THIRD)[0] == 0 and used.releases() == {SECOND, THIRD} and nothing_left(used)


def test_only_the_recorded_packages_are_installed_and_only_the_administrator_can_change_them(used):
    new = used.root / "releases" / SECOND
    (new / "venv").mkdir(parents=True)
    (new / "venv/left.py").touch()                                # An installation of the same release was cut off by a power cut.
    assert used.install(SECOND)[0] == 0 and not (new / "venv/left.py").exists()
    assert (used.folder / "steps").read_text().splitlines() == [
        "-m pip --quiet --disable-pip-version-check install --require-hashes --only-binary :all: -r requirements.txt",
        "-m pip --quiet --disable-pip-version-check install --no-deps --no-index ./one.whl",
        f"-m compileall -q {new}/venv/lib", f"voices with {new}/venv/bin/python"]
    for path in (new, *new.rglob("*"), *(used.root / "voices").iterdir()):
        needed = 0o055 if path.is_dir() else 0o044
        assert path.stat().st_mode & 0o022 == 0 and path.stat().st_mode & needed == needed, path
    assert (new / "desk/index.html").exists() and (used.root / "voices/voice").exists()


@pytest.mark.parametrize("package", ["requirements.txt", ".whl"])
def test_a_package_that_does_not_install_changes_nothing(used, package):
    used.python('"-m pip "*', f'"-m pip "*{package}) echo "a digest does not match" >&2; exit 1 ;; "-m pip "*')
    code, said = used.install(SECOND)
    assert (code, used.current(), used.running(), used.releases()) == (1, FIRST, FIRST, {FIRST})
    assert said.endswith("a digest does not match\n") and not used.asked() and not list(used.copies.iterdir())


def test_the_one_before_runs_again_when_the_new_one_does_not_start(used):
    used.broken(SECOND)
    code, said = used.install(SECOND)
    assert (code, used.current(), used.running(), used.releases()) == (1, FIRST, FIRST, {FIRST})
    assert used.asked() == [BACKUP, CHECK, RESTART, RESTART] and f"The new release did not start. {FIRST} is running again." in said
    assert "The journal: -u vademecum-api -u vademecum-gateway -n 20 " in said.partition("The new release did not start")[0]


def test_the_copy_to_restore_is_named_when_neither_starts(used):
    used.broken(FIRST, SECOND)
    code, said = used.install(SECOND)
    copy, = used.copies.iterdir()
    assert (code, used.current(), used.releases()) == (1, FIRST, {FIRST})
    assert f"Neither release starts. Restore the copy made just now: ./scripts/host.sh restore {copy.name}\n" in said


def test_a_release_goes_on_without_damaged_records_and_says_so(used):
    used.own("reader").write_bytes(GARBAGE)
    code, said = used.install(SECOND)
    copy, = used.copies.iterdir()
    assert (code, used.current(), used.running()) == (0, SECOND, SECOND) and copy.name.endswith("-without-1.tar.gz")
    assert "The copy made just now is not complete. The installation goes on. ./scripts/host.sh status says what to do about it." in said
    assert "3 databases, 1 of them residents' own. All were" in said and "It lacks the records of 1 person" in said
    assert used.accounts["reader"] not in said


def changed_history(file) -> None:
    """A database that says it was made by other steps than the ones every release has."""
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT, checksum TEXT, applied_at TEXT)")
        db.execute("INSERT INTO schema_migrations VALUES (1, '0001_first', 'another', '2026-01-01')")


def test_records_that_the_new_release_cannot_open_stop_it_before_the_switch(used):
    changed_history(used.own("reader"))
    live = fingerprints(used.records)
    code, said = used.install(SECOND)
    assert (code, used.current(), used.running(), used.releases()) == (1, FIRST, FIRST, {FIRST})
    assert used.asked() == [BACKUP, CHECK] and nothing_left(used)  # Nothing was stopped or started.
    assert "2 of them residents' own. 1 of them cannot be opened with this release (MigrationError)." in said
    assert f"not put in use, because the check on that copy failed. {FIRST} stays as it was.\n" in said
    assert fingerprints(used.records) == live and nobody_named(used, said)


@pytest.mark.parametrize(("service", "name"), [("-m vademecum", "API"), ("-m vademecum_mcp serve --http", "gateway")])
def test_a_release_that_cannot_start_says_why_and_blames_no_records(used, service, name):
    """What a package that is missing from the list looks like, in either service."""
    used.python(f'"{service}")', f"""'{service}') echo "No module named 'something'" >&2; exit 1 ;; "nothing else")""")
    code, said = used.install(SECOND)
    assert (code, used.current(), used.releases(), used.asked()) == (1, FIRST, {FIRST}, [BACKUP, CHECK])
    assert said.endswith(f"No module named 'something'\nThe records unpacked, but the {name} did not start on them.\n"
                         f"The new release was not put in use, because the check on that copy failed. {FIRST} stays as it was.\n")


@pytest.mark.parametrize("spoil", [lambda file: file.write_bytes(GARBAGE), lambda file: file.unlink()])
def test_without_a_copy_there_is_no_switch(used, spoil):
    spoil(used.records / COMMON_DATABASE_FILENAME)
    code, said = used.install(SECOND)
    assert (code, used.current(), used.releases(), used.asked()[0]) == (1, FIRST, {FIRST}, BACKUP) and RESTART not in used.asked()
    assert "The journal: -u vademecum-backup -n 8 " in said
    assert f"{COMMON_DATABASE_FILENAME} is gone, damaged or cannot be read. Nothing was copied." in said      # From the journal.
    assert "not put in use, because the records could not be copied." in said


def test_the_code_of_an_earlier_copy_is_not_taken_for_this_one(used):
    used.own("reader").write_bytes(b"")
    assert used.install(SECOND)[0] == 0 and (used.folder / "ended").read_text() == "50\n"
    (used.folder / "stuck").touch()                               # The next one does not even begin.
    code, said = used.install(THIRD)
    assert (code, used.current(), used.releases()) == (1, SECOND, {FIRST, SECOND}) and "could not be copied" in said
    assert CHECK not in used.asked() and RESTART not in used.asked()


def test_a_copy_that_failed_after_it_was_written_is_not_counted_on(used):
    (used.folder / "late fault").touch()
    code, said = used.install(SECOND)
    assert (code, used.current(), used.releases()) == (1, FIRST, {FIRST}) and "could not be copied" in said
    assert len(list(used.copies.iterdir())) == 1 and CHECK not in used.asked() and RESTART not in used.asked()


# --- from the Mac -----------------------------------------------------------------------------


def test_a_release_that_was_not_put_in_use_is_a_fault_and_nothing_of_it_stays(vm, checkout):
    vm.fails.add("release.sh")
    with pytest.raises(host.Stop, match="did not finish. The lines above say why, and ./scripts/host.sh status shows which release runs"):
        host.main(["deploy"])
    assert vm.ran[-1].endswith("rm -rf /root/release")
