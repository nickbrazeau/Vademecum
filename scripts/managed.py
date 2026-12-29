"""Build offline releases for an institution-managed VM, from one clean commit (ADR 0054).

Only the build computer needs a package index, Node, Git or access to the stock voices.
The Linux handoff contains no site data, machine settings, credentials or deployment connection.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import host

ARCHES = ("x86_64", "aarch64")
SOURCE = (
    "apps/api/pyproject.toml", "apps/api/src", "apps/mcp/pyproject.toml", "apps/mcp/src", "apps/web",
    "scripts/voices.sh", "scripts/pilot_demo.py", "scripts/pilot_rehearsal.py", "scripts/backup_format.py",
    "deploy/managed", "deploy/vm", "docs/managed-linux.md", "docs/hosted-pilot.md",
)
COMMON = ("vademecum-api.service", "vademecum-gateway.service", "vademecum-backup.service", "vademecum-backup.timer")
MANAGED = ("vademecum-network.service", "vademecum-entry.service", "vademecum-entry.socket", "private.conf")
PINS = re.compile(r"([a-z0-9._-]+)==([^\s]+) --hash=sha256:([0-9a-f]{64})")


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pins(file: Path) -> dict[str, tuple[str, str]]:
    found = {}
    for line in file.read_text().splitlines():
        if line.startswith("#") or not line:
            continue
        match = PINS.fullmatch(line)
        if not match or match[1] in found:
            raise host.Stop("Each package needs one exact version and one file digest.")
        found[match[1]] = (match[2], match[3])
    return found


def requirements(root: Path, arch: str) -> dict[str, tuple[str, str]]:
    base = pins(root / "deploy/vm/requirements.txt")
    if arch not in ARCHES or not base:
        raise host.Stop("Missing target or empty package lock.")
    if arch == "x86_64":
        other = pins(root / "deploy/managed/x86_64.txt")
        if any(name not in base or base[name][0] != version for name, (version, _) in other.items()):
            raise host.Stop("The Linux x86-64 wheel versions must match the tested versions in deploy/vm/requirements.txt.")
        base.update(other)
    return base


def lock_text(expected: dict[str, tuple[str, str]]) -> str:
    """Identical input to pip in the offline handoff and the manual Debian checks."""
    return "".join(f"{name}=={version} --hash=sha256:{sha}\n" for name, (version, sha) in sorted(expected.items()))


def runtime(root: Path, dest: Path, arch: str, cache: Path | None) -> None:
    """Every file must match a pinned digest, even when taking wheels from a local build cache."""
    expected = requirements(root, arch)
    lock, target = dest / "requirements.txt", dest / "wheels"
    lock.write_text(lock_text(expected))
    target.mkdir()
    if cache is None:
        tags = [f"manylinux_2_{n}_{arch}" for n in range(41, 16, -1)] + [f"manylinux2014_{arch}"]
        host.run(sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "download",
                 "--require-hashes", "--only-binary=:all:", "--no-deps", "--python-version", "3.13", "--implementation", "cp",
                 "--abi", "cp313", *(option for tag in tags for option in ("--platform", tag)), "-r", str(lock),
                 "--dest", str(target), quiet=True)
    else:
        for file in (cache / f"wheels-{arch}").glob("*.whl"):
            if not file.is_symlink() and file.is_file() and re.fullmatch(r"[\w.-]+\.whl", file.name):
                shutil.copyfile(file, target / file.name)
    files = list(target.iterdir())
    if len(files) != len(expected) or {digest(file) for file in files} != {sha for _, sha in expected.values()}:
        raise host.Stop(f"The {arch} wheels do not match the package lock. No release was made.")


def voices(root: Path, dest: Path, supplied: Path | None) -> None:
    """Allow only the four public files and hashes already used by the local voice installer."""
    text = (root / "scripts/voices.sh").read_text()
    origins = dict(re.findall(r'^(KOKORO|MISAKI)="(https://[^"]+)"$', text, re.MULTILINE))
    files = re.findall(r'^  "\$(KOKORO|MISAKI)/([\w.-]+) ([0-9a-f]{64})"$', text, re.MULTILINE)
    if len(files) != 4 or {name for _, name, _ in files} != {"kokoro-v1.0.onnx", "voices-v1.0.bin", "us_gold.json", "us_silver.json"}:
        raise host.Stop("Check the files named by the voice installer before building.")
    dest.mkdir()
    for source, name, sha in files:
        target = dest / name
        if supplied:
            shutil.copyfile(supplied / name, target)
        else:
            host.run("curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https", "--max-time", "900",
                     "--retry", "2", "-o", str(target), f"{origins[source]}/{name}", quiet=True)
        if digest(target) != sha:
            raise host.Stop("A voice file does not match the published digest. No release was made.")


def snapshot(root: Path, revision: str) -> None:
    """Only tracked sources from the named commit can become part of the application."""
    with (root.parent / "source.tar").open("w+b") as stream:
        host.run("git", "archive", revision, "--", *SOURCE, cwd=host.ROOT, stdout=stream)
        stream.seek(0)
        with tarfile.open(fileobj=stream) as archive:
            if any(not (item.isfile() or item.isdir()) for item in archive):
                raise host.Stop("The release source includes a link or special file.")
            archive.extractall(root, filter="data")


def application(root: Path, dest: Path, supplied: Path | None) -> None:
    web = root / "apps/web"
    host.run("npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund", cwd=web, quiet=True)
    host.run("npm", "run", "build", cwd=web, quiet=True)
    shutil.copytree(web / "dist", dest / "desk")
    wheels = dest / "application"
    wheels.mkdir()
    for project in ("api", "mcp"):
        host.run(sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check", "wheel", "--no-deps",
                 "--wheel-dir", str(wheels), str(root / "apps" / project), quiet=True)
    if sorted(p.name.partition("-")[0] for p in wheels.glob("*-py3-none-any.whl")) != ["vademecum_api", "vademecum_mcp"]:
        raise host.Stop("Both application wheels must be present and portable.")
    vm, managed = root / "deploy/vm", root / "deploy/managed"
    units = dest / "units"
    units.mkdir()
    for name in COMMON:
        shutil.copyfile(vm / name, units / name)
    for name in MANAGED:
        shutil.copyfile(managed / name, units / name)
    shutil.copyfile(vm / "confined.conf", units / "confined.conf")
    for name in ("manage.py", "probe.py", "protected_copy.py"):
        shutil.copyfile(managed / name, dest / name)
    shutil.copyfile(root / "docs/managed-linux.md", dest / "OPERATIONS.md")
    shutil.copyfile(root / "docs/hosted-pilot.md", dest / "hosted-pilot.md")
    for name in ("deploy/vm/backup.py", "deploy/vm/library.py", "scripts/pilot_demo.py", "scripts/pilot_rehearsal.py",
                 "scripts/backup_format.py"):
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, dest / name)
    env = (vm / "vademecum.env").read_text().replace("/opt/vademecum/voices", "/opt/vademecum/current/voices")
    env = env.replace("#VADEMECUM_SUPPORT_CONTACT=help@example.org", 'VADEMECUM_SUPPORT_CONTACT="Ask Nick."')
    (dest / "vademecum.env").write_text(env)
    voices(root, dest / "voices", supplied)


def contents(root: Path) -> dict[str, str]:
    return {str(path.relative_to(root)): digest(path) for path in sorted(root.rglob("*")) if path.is_file()}


def pack(tree: Path, out: Path, revision: str, arch: str, built: str) -> Path:
    name = f"vademecum-{built}-{revision[:12]}-linux-{arch}"
    archive = out / f"{name}.tar.gz"
    if archive.exists():
        raise host.Stop("That release file already exists. Choose another output directory.")
    manifest = {"format": 1, "revision": revision, "architecture": arch, "release": f"{built}-{revision[:12]}",
                "files": contents(tree)}
    (tree / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    with TemporaryDirectory(dir=out) as work:
        partial = Path(work) / archive.name
        with tarfile.open(partial, "w:gz", compresslevel=3, format=tarfile.PAX_FORMAT, dereference=True) as tar:
            for item in sorted(tree.rglob("*")):
                if item.is_symlink() or not (item.is_dir() or item.is_file()):
                    raise host.Stop("Only ordinary files may be shipped.")
                info = tar.gettarinfo(str(item), arcname=f"{name}/{item.relative_to(tree)}")
                info.uid = info.gid = 0
                info.uname = info.gname = "root"
                info.mode = 0o755 if item.is_dir() else 0o644
                if item.is_dir():
                    tar.addfile(info)
                else:
                    with item.open("rb") as stream:
                        tar.addfile(info, stream)
        sha = digest(partial)
        os.replace(partial, archive)
        archive.with_name(archive.name + ".sha256").write_text(f"{sha}  {archive.name}\n")
    return archive


def build(out: Path, targets: tuple[str, ...], supplied: Path | None, cache: Path | None) -> None:
    if out.resolve().is_relative_to(host.ROOT) or not out.is_absolute():
        raise host.Stop("Use an absolute output directory outside the checkout.")
    revision = host.run("git", "rev-parse", "HEAD", quiet=True, cwd=host.ROOT).stdout.decode().strip()
    host.version(False)
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    built = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    with TemporaryDirectory() as scratch:
        root, shared = Path(scratch) / "source", Path(scratch) / "common"
        snapshot(root, revision)
        shared.mkdir()
        application(root, shared, supplied)
        for arch in targets:
            with TemporaryDirectory(dir=scratch) as staging:
                tree = Path(staging)
                shutil.copytree(shared, tree, dirs_exist_ok=True, copy_function=os.link)
                runtime(root, tree, arch, cache)
                host.say(str(pack(tree, out, revision, arch, built)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="absolute directory outside the checkout")
    parser.add_argument("--arch", choices=(*ARCHES, "both"), default="both")
    parser.add_argument("--voices", type=Path, help="folder with the four stock voice files, checked against scripts/voices.sh")
    parser.add_argument("--cache", type=Path, help="local wheel sets under wheels-x86_64 and wheels-aarch64")
    args = parser.parse_args()
    try:
        build(args.out, ARCHES if args.arch == "both" else (args.arch,), args.voices, args.cache)
    except (host.Stop, OSError) as reason:
        print(reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
