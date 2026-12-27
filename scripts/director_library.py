"""The director's private, persistent preparation copy. Only explicit imports open files."""

from __future__ import annotations

import argparse
import fcntl
import logging
import os
import secrets
import shutil
import sqlite3
import sys
import threading
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from vademecum.config import check_pilot_directory
from vademecum.db import (
    COMMON_DATABASE_FILENAME,
    MigrationError,
    applied_versions,
    common_migrations_dir,
    connect,
    prepare_common_database,
    transaction,
)
from vademecum.db.migrate import discover
from vademecum.ingest import study_notes as notes
from vademecum.ingest.collection import Entry, Unavailable, entries, text_only
from vademecum.ingest.detect import safe_display_name
from vademecum.storage import knowledge, library_imports, membership, study_notes
from vademecum.storage.common import content_hash
from vademecum.storage.sources import ConflictError

BASE = Path.home() / "Library" / "Application Support" / "Vademecum Director"
SITE = "local-director"
LABEL = "Residency library · Local"
RESERVE = 2 * 1024**3
SKIPPED = "Skipped-files.txt"


def keep(root: Path) -> Path | None:
    """If this version is about to change the library, a copy of it first, in a folder that can take its place."""
    with closing(connect(root / COMMON_DATABASE_FILENAME)) as db:
        if not applied_versions(db).items() < {step.version: step.checksum for step in discover(common_migrations_dir())}.items():
            return None
        part = root.with_name(".Library.part")               # A copy that was cut off never gets a name to rely on.
        shutil.rmtree(part, ignore_errors=True)
        part.mkdir(mode=0o700)
        for marker in (".local-director", ".hosted-pilot"):
            (part / marker).touch(mode=0o600)
        with closing(sqlite3.connect(part / COMMON_DATABASE_FILENAME)) as copy:
            db.backup(copy)
    return part.rename(root.with_name(f"Library {datetime.now():%Y-%m-%d %H.%M.%S}"))


def prepare(base: Path) -> Path:
    """Never adopt a hosted deployment, personal workspace or checkout as a local library."""
    root = base / "Library"
    for folder in (base, base / "Inbox", root):
        if folder.is_symlink():
            raise ValueError("Choose a dedicated local directory.")
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        if folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
            raise ValueError("The director folder must be accessible only to its owner.")
    marker = root / ".local-director"
    if not marker.exists():
        if any(root.iterdir()):
            raise ValueError("A different workspace already exists here. No changes made.")
        marker.touch(mode=0o600, exist_ok=False)
    check_pilot_directory(root, True)
    db_path = root / COMMON_DATABASE_FILENAME
    kept = keep(root) if db_path.exists() else None
    try:
        prepare_common_database(db_path)
    except MigrationError:
        raise ValueError("This library was last opened with another version of Vademecum, most likely a newer one. "
                         "Use the folder with that version. No changes made.") from None
    if kept:
        print("The library now fits this version. An older Vademecum folder cannot open it any more.\n"
              f"A copy from before is in {kept}. To go back to it, see docs/director-library.md, Copy the library.")
    with closing(connect(db_path)) as db:
        sites = db.execute("SELECT id, status FROM sites").fetchall()
        if not sites:
            membership.create_site(db, SITE, LABEL)
        elif len(sites) != 1 or tuple(sites[0]) != (SITE, "active"):
            raise ValueError("The local site is inactive or does not match.")
    return root


def summary(db: sqlite3.Connection) -> dict[str, int]:
    row = db.execute(
        "SELECT count(*) AS documents, coalesce(sum(status='held'),0) AS held,"
        " coalesce(sum(status='active'),0) AS active FROM knowledge_documents WHERE site_id = ?", (SITE,),
    ).fetchone()
    totals = db.execute(
        "SELECT count(*) AS originals, coalesce(sum(byte_count),0) AS original_bytes"
        " FROM library_imports WHERE site_id = ? AND part = 1", (SITE,),
    ).fetchone()
    passages = db.execute(
        "SELECT count(*) FROM knowledge_chunks c JOIN knowledge_documents d ON d.id = c.document_id"
        " WHERE site_id = ?", (SITE,),
    ).fetchone()[0]
    figures = db.execute("SELECT count(*) FROM study_figures WHERE site_id = ?", (SITE,)).fetchone()[0]
    eligible = db.execute(
        "SELECT count(DISTINCT c.document_id) AS eligible_sources, count(*) AS eligible_passages"
        " FROM context_passages c JOIN knowledge_documents d ON d.id=c.document_id WHERE d.site_id=?", (SITE,),
    ).fetchone()
    return {**dict(row), **dict(totals), "passages": passages, "unique_figures": figures, **dict(eligible)}


def inventory(folder: Path) -> dict[str, int]:
    stats = Counter(files=0, bytes=0, candidates=0)
    for item in entries(folder):
        stats["files"] += 1
        stats["bytes"] += item.metadata.st_size
        stats[item.reason or "candidates"] += 1
    return dict(stats)


def verify(db: sqlite3.Connection, root: Path) -> int:
    """Check text integrity and ensure that no legacy media remain."""
    issues = Counter()
    with transaction(db):
        if db.execute("PRAGMA integrity_check").fetchall()[0][0] != "ok":
            issues["damaged_database"] += 1
        issues["broken_references"] = len(db.execute("PRAGMA foreign_key_check").fetchall())
        issues["media"] = db.execute(
            "SELECT count(*) FROM knowledge_documents WHERE id NOT IN (SELECT id FROM program_documents)"
        ).fetchone()[0] + db.execute("SELECT count(*) FROM study_figures").fetchone()[0]
        issues["media_files"] = int((root / "study-figures").exists())
        issues["excluded"] = db.execute(
            "SELECT count(*) FROM library_imports JOIN library_exclusions USING(site_id,file_hash)"
        ).fetchone()[0]
        issues["index_mismatches"] = db.execute(
            "SELECT count(*) FROM knowledge_fts f LEFT JOIN knowledge_chunks c ON c.id = f.chunk_id"
            " LEFT JOIN knowledge_documents d ON d.id = c.document_id WHERE c.id IS NULL"
            " OR f.site_id != d.site_id OR f.title != d.title OR f.locator != c.locator OR f.body != c.body"
        ).fetchone()[0]
        for row in db.execute(
            "SELECT c.id, c.locator, c.body, c.content_hash, i.n FROM knowledge_chunks c"
            " LEFT JOIN (SELECT chunk_id, count(*) n FROM knowledge_fts GROUP BY chunk_id) i ON i.chunk_id = c.id"
        ):
            if row["n"] != 1 or content_hash(row["locator"], row["body"]) != row["content_hash"]:
                issues["passage_mismatches"] += 1
            if not text_only(row["locator"], row["body"]):
                issues["media"] += 1
        for doc in db.execute("SELECT id,title,source_kind,license,attribution,content_hash FROM knowledge_documents"):
            parts = db.execute(
                "SELECT locator,body FROM knowledge_chunks WHERE document_id=? ORDER BY chunk_index", (doc["id"],),
            )
            if content_hash(*doc[1:5], *(part for pair in parts for part in pair)) != doc["content_hash"]:
                issues["source_mismatches"] += 1
        show(summary(db))
    if sum(issues.values()):
        show(dict(issues))
        return 1
    print("Database, source and passage hashes, text index and media exclusions checked.")
    return 0


def stage_one(db: sqlite3.Connection, item: Entry, args: argparse.Namespace) -> tuple[int, int]:
    if not args.confirm_rights:
        raise ValueError("Confirm sharing rights before reading documents.")
    digest, data = item.read()
    if library_imports.imported(db, SITE, digest):
        return 0, 0
    chunks = item.passages(data)
    kind = args.kind or "other"
    count = library_imports.stage(
        db, site=SITE, digest=digest, size=len(data), title=item.title, kind=kind,
        license=args.rights, attribution=args.attribution.strip(), rights_confirmed=args.confirm_rights,
        chunks=chunks,
    )
    return count, len(chunks) if count else 0


def show(stats: dict[str, int]) -> None:
    print("  ".join(f"{name}={value:,}" for name, value in stats.items()), flush=True)


def check_space(root: Path) -> None:
    if shutil.disk_usage(root).free < RESERVE:
        raise ValueError("Less than 2 GiB free. Stopped before the next file. Rerun to resume.")


def skip(root: Path, stats: Counter, item: Entry, code: str) -> None:
    """The terminal shows the number of a skipped file. A list in the director folder has its name as well."""
    print(f"Item {stats['files']} skipped ({code}).", flush=True)
    with (root.parent / SKIPPED).open("a", encoding="utf-8", errors="replace") as names:
        names.write(f"Item {stats['files']} ({code}): {item.path.absolute()}\n")
    stats["skipped"] += 1
    stats[code] += 1


def finish(root: Path, stats: Counter) -> int:
    show(stats)
    if stats["skipped"]:
        print(f"The names of the skipped files are in {root.parent / SKIPPED}")
    return 1 if stats["skipped"] else 0


def stage_notes(db: sqlite3.Connection, root: Path, folder: Path, args: argparse.Namespace) -> int:
    """Map the old export by its declared references. Never search a resident workspace."""
    stats = Counter(files=0, staged=0, passages=0, credits=0, duplicates=0, skipped=0)
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Choose the original study note export directory.")
    areas = [d for d in sorted(folder.iterdir()) if not d.is_symlink() and d.is_dir()
             and not d.name.startswith(".") and d.name != "_figures"]
    if not areas:
        raise ValueError("Choose the encyclopedia folder containing specialty folders.")

    for area in areas:
        for item in entries(area):
            check_space(root)
            stats["files"] += 1
            if item.extension != ".md":
                skip(root, stats, item, "not_markdown")
                continue
            try:
                digest, raw = item.read()
                if library_imports.imported(db, SITE, digest):
                    stats["duplicates"] += 1
                    continue
                note = notes.parse(raw, safe_display_name(area.name))
                created = study_notes.stage(
                    db, SITE, note, digest=digest, size=len(raw), license=args.rights,
                    attribution=args.attribution.strip(), rights_confirmed=args.confirm_rights,
                )
            except Unavailable as exc:
                skip(root, stats, item, exc.args[0])
            except ConflictError as exc:
                skip(root, stats, item, exc.kind)
            except OSError:
                skip(root, stats, item, "read_error")
            else:
                stats["staged" if created else "duplicates"] += 1
                stats["passages"] += len(note.chunks)
                stats["credits"] += len(note.credits)
    return finish(root, stats)


def stage_folder(root: Path, folder: Path, args: argparse.Namespace) -> int:
    if not (args.confirm_rights and args.rights in knowledge.ALLOWED_LICENSES and
            args.attribution and 0 < len(args.attribution.strip()) <= 500):
        raise ValueError("Provide --rights, --attribution (1 to 500 characters) and --confirm-rights.")
    stats = Counter(files=0, staged=0, documents=0, passages=0, duplicates=0, skipped=0)
    (root.parent / SKIPPED).unlink(missing_ok=True)
    with closing(connect(root / COMMON_DATABASE_FILENAME)) as db:
        if args.study_notes:
            return stage_notes(db, root, folder, args)
        for item in entries(folder):
            check_space(root)
            stats["files"] += 1
            try:
                documents, passages = stage_one(db, item, args)
            except (Unavailable, OSError, ConflictError) as exc:
                code = exc.args[0] if isinstance(exc, Unavailable) else (
                    exc.kind if isinstance(exc, ConflictError) else "read_error"
                )
                skip(root, stats, item, code)
            else:
                stats["staged" if documents else "duplicates"] += 1
                stats["documents"] += documents
                stats["passages"] += passages
            if stats["files"] % 25 == 0:
                show(stats)
    return finish(root, stats)


@contextmanager
def desk(root: Path):
    """Refuse an old media snapshot. Rotate the local-only sign-in on every start."""
    from vademecum_mcp.auth.store import AccessStore
    from vademecum_mcp.config import McpSettings

    from scripts.pilot_demo import Account, local_servers

    with (root / ".desk.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("The local director desk is already running.") from None
        account = Account("director", secrets.token_urlsafe(18))
        access = McpSettings(data_dir=root, tenancy="multi", pilot_enabled=True).access_db_path
        with closing(AccessStore(access)) as store, closing(connect(root / COMMON_DATABASE_FILENAME)) as db:
            if verify(db, root):
                raise ValueError("The library did not pass its checks. Use a text-only recovery copy that does.")
            accounts = store.list_learners()
            if not accounts:
                actor = store.redeem_invite(
                    code=store.create_invite(), handle=account.handle, passphrase=account.passphrase,
                )
                membership.enroll(db, account=actor, site_id=SITE, role="director", through=None)
            else:
                actor = accounts[0]
                member = membership.active(db, actor.id)
                if (len(accounts) != 1 or actor.handle != account.handle or actor.disabled
                        or not member or member.site_id != SITE or member.role != "director"):
                    raise ValueError("The local director enrollment needs review.")
                store.reset_passphrase(account.handle, account.passphrase)
        with local_servers(root) as local:
            yield local, account


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--inventory", action="store_true", help="Count candidates without opening any file contents")
    mode.add_argument("--stage", action="store_true", help="Read one approved folder and save held sources")
    mode.add_argument("--status", action="store_true", help="Print library totals")
    mode.add_argument("--verify", action="store_true", help="Check the index, text anchors and media exclusions")
    mode.add_argument("--audit", action="store_true", help="Refresh the local ABIM topic report and CSV")
    parser.add_argument("folder", type=Path, nargs="?", help="Input directory, defaulting to the director Inbox")
    parser.add_argument("--rights", choices=sorted(knowledge.ALLOWED_LICENSES))
    parser.add_argument("--attribution", help="Owner, edition and license or permission for this group")
    parser.add_argument("--kind", choices=sorted(knowledge.ALLOWED_SOURCE_KINDS - {"lecture"}))
    parser.add_argument("--confirm-rights", action="store_true", help="Confirm permission for teaching and assistant use. No patient material, slides or images.")
    parser.add_argument("--study-notes", action="store_true", help="Read a Vademecum Markdown encyclopedia export")
    args = parser.parse_args(argv)
    if args.folder and not (args.inventory or args.stage):
        parser.error("Choose --inventory or --stage for a folder.")
    if not args.stage and (args.confirm_rights or args.rights or args.kind or args.attribution or args.study_notes):
        parser.error("Import options require --stage.")
    folder = (args.folder or BASE / "Inbox").expanduser()
    if args.audit:
        from scripts.curriculum_audit import report
        report(BASE, SITE)
        return 0
    if args.inventory and args.folder:
        show(inventory(folder))
        return 0
    root = prepare(BASE)
    if args.inventory:
        show(inventory(folder))
    elif args.stage:
        if folder.resolve() == root.resolve() or folder.resolve() in root.resolve().parents or root.resolve() in folder.resolve().parents:
            raise ValueError("Keep input files separate from the library database.")
        return stage_folder(root, folder, args)
    elif args.status or args.verify:
        with closing(connect(root / COMMON_DATABASE_FILENAME)) as db:
            if args.verify:
                return verify(db, root)
            show(summary(db))
    else:
        if not sys.stdout.isatty():
            parser.error("Run the local desk in an interactive terminal.")
        with desk(root) as (local, user):
            print(f"Open {local.url} to review the local residency library.")
            print(f"Handle {user.handle}    Passphrase {user.passphrase}")
            print("Local director only. Ctrl-C closes the desk and keeps the library.", flush=True)
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                pass
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    logging.getLogger("pypdf").setLevel(logging.CRITICAL + 1)
    try:
        raise SystemExit(run())
    except KeyboardInterrupt:
        print("Stopped. Committed files will be skipped on the next run.", file=sys.stderr)
        raise SystemExit(130)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
    except (OSError, sqlite3.Error):
        print("Check folder access, free space and library availability. Rerun to resume.", file=sys.stderr)
        raise SystemExit(2)
