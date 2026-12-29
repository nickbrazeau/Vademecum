"""Who a request is for, and where that learner's workspace lives (ADR 0010).

Two tenancy modes, chosen at startup and never mixed:

* ``single`` -- the owner's Mac. One workspace at the data-directory root, no
  identity, no token: every request is the owner's, as it has always been.
* ``multi`` -- the hosted product. Every request carries an opaque token in
  ``X-Vademecum-Token``; a resolver turns it into a learner id or into a 401.
  Each learner has a directory of their own under ``learners/`` holding their
  own SQLite database, originals, exports and backups.

Isolation is by construction, not by predicate. A connection opened for a
request can only ever reach one learner's file, so there is no query in the
storage layer that could forget a ``WHERE learner_id = ?``. The storage layer
does not know tenancy exists.

The token is not an OAuth credential to this API: it is the one the MCP server
issued to the learner's assistant, and the API recognises it by reading the
same access store the MCP server writes. That is an internal contract
between two processes on one machine, pinned by a test in the MCP suite.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Protocol

from .config import DATA_SUBDIRECTORIES, DATABASE_FILENAME, MODEL_WORKSPACE_DIRNAME, SOURCE_FILES_DIRNAME, Settings
from .db import apply_migrations, connect, transaction
from .storage import encyclopedia as encyclopedia_store
from .storage import bundle_requests, jobs
from .storage import literature as literature_store

logger = logging.getLogger("vademecum.tenancy")

OWNER_ID = "owner"
TOKEN_HEADER = "X-Vademecum-Token"
LEARNERS_DIRNAME = "learners"
ESTABLISHED = "established"  # Empty files outside the workspaces. An absent folder must not look like a first visit.

# A learner id reaches the filesystem as a directory name, so it is a closed
# character set and a bounded length, checked before any path is built.
LEARNER_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

# What was deleted, kept outside every database, so that a restored copy cannot bring it back
# (ADR 0047). Copies take only databases, so a mark never travels with one. Marks are not
# cleared: a copy on another disk can be older than any limit chosen here. SINCE holds when
# this folder began. A deletion from before that, on another machine, has no mark in it.
DELETED_DIRNAME = "deleted"
SINCE = ".since"


def _mark(root: Path, name: str, what: str) -> None:
    """The time and one word in a file. It is there whole or not at all, and on the disk when this returns."""
    folder = root / DELETED_DIRNAME
    folder.mkdir(exist_ok=True, mode=0o700)
    part = folder / f"{name}.part"
    with part.open("w", encoding="utf-8") as file:
        file.write(f"{datetime.now(UTC):%Y%m%dT%H%M%SZ} {what}\n")
        file.flush()
        os.fsync(file.fileno())
    os.replace(part, folder / name)


def mark_deleted(root: Path, learner_id: str, *, person: bool) -> None:
    """A file named after the account id: when, and whether the person went or only the records. No name, no handle."""
    _mark(root, learner_id, "person" if person else "records")


def deleted_since(root: Path, made: str) -> dict[str, bool]:
    """Accounts deleted since a copy was made, and whether the person went too."""
    found = {}
    for mark in (root / DELETED_DIRNAME).glob("*"):
        if LEARNER_ID.fullmatch(mark.name):
            when, _, what = mark.read_text(encoding="utf-8").strip().partition(" ")
            if when >= made:
                found[mark.name] = what == "person"
    return found


def deletions_known(root: Path, made: str) -> bool:
    """Whether every deletion since a copy was made has its mark here."""
    try:
        return (root / DELETED_DIRNAME / SINCE).read_text(encoding="utf-8").partition(" ")[0] <= made
    except OSError:
        return False


class Unauthenticated(Exception):
    """No usable token on a request in multi mode."""


class TokenResolver(Protocol):
    def is_desk_token(self, token: str) -> bool:
        """Whether the token was issued for the browser desk."""

    def resolve(self, token: str) -> str | None:
        """The learner id a live access token belongs to, or None."""

    def revoke_all_for(self, learner_id: str) -> int:
        """Revoke every token of one learner; returns how many."""


class StaticResolver:
    """Tokens known in advance. What the tests use."""

    def __init__(self, tokens: dict[str, str]) -> None:
        self._tokens = dict(tokens)
        self.revoked: list[str] = []

    def resolve(self, token: str) -> str | None:
        return self._tokens.get(token)

    def is_desk_token(self, token: str) -> bool:
        return token in self._tokens

    def revoke_all_for(self, learner_id: str) -> int:
        gone = [token for token, learner in self._tokens.items() if learner == learner_id]
        for token in gone:
            del self._tokens[token]
        self.revoked.append(learner_id)
        return len(gone)


class SharedStoreResolver:
    """Reads the MCP server's access store: ``<data dir>/mcp/access.sqlite3``.

    A token is found only by its SHA-256 digest, and only a live access
    token with a learner attached counts. The schema is the MCP server's; the
    MCP suite has a test that issues a real token and resolves it through here.
    The operator's commands also look up a handle, and delete a removed person.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    def _open(self) -> sqlite3.Connection:
        connection = sqlite3.connect(f"{self._path.absolute().as_uri()}?mode=rw", uri=True)
        connection.execute("PRAGMA secure_delete=ON")
        connection.row_factory = sqlite3.Row
        return connection

    def account_for_enrollment(self, handle: str, *, disabled: bool = False) -> str | None:
        """Operator-only lookup of a previously verified invitation account. ``disabled`` finds a closed one too."""
        if not self._path.is_file():
            return None
        connection = self._open()
        try:
            row = connection.execute(
                "SELECT id FROM learners WHERE handle = ? AND (disabled = 0 OR ?)", (handle.strip().lower(), disabled)
            ).fetchone()
            return row["id"] if row and LEARNER_ID.fullmatch(row["id"]) else None
        finally:
            connection.close()

    def is_desk_token(self, token: str) -> bool:
        """Director actions stay behind the gateway's browser sign-in."""
        if not token or not self._path.is_file():
            return False
        connection = self._open()
        try:
            return connection.execute(
                "SELECT 1 FROM tokens WHERE token_hash = ? AND client_id = 'desk' AND kind = 'access'"
                " AND revoked = 0 AND expires_at > ?",
                (hashlib.sha256(token.encode("utf-8")).hexdigest(), int(time.time())),
            ).fetchone() is not None
        finally:
            connection.close()

    def resolve(self, token: str) -> str | None:
        if not token or not self._path.exists():
            return None
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        connection = self._open()
        try:
            row = connection.execute(
                "SELECT learner_id FROM tokens WHERE token_hash = ? AND kind = 'access'"
                " AND revoked = 0 AND expires_at > ? AND learner_id IS NOT NULL",
                (digest, int(time.time())),
            ).fetchone()
        except sqlite3.Error:
            return None
        finally:
            connection.close()
        learner = None if row is None else row["learner_id"]
        return learner if learner and LEARNER_ID.match(learner) else None

    def revoke_all_for(self, learner_id: str) -> int:
        if not self._path.exists():
            return 0
        connection = self._open()
        try:
            cursor = connection.execute(
                "UPDATE tokens SET revoked = 1 WHERE learner_id = ? AND revoked = 0", (learner_id,)
            )
            # An assistant that was approved a moment ago must not still collect its tokens.
            connection.execute("DELETE FROM authorization_codes WHERE learner_id = ?", (learner_id,))
            connection.commit()
            return cursor.rowcount
        except sqlite3.Error:
            return 0
        finally:
            connection.close()

    def forget(self, learner_id: str) -> None:
        """Delete one person's sign-in and all that hangs on it. The handle goes last, because a removal is repeated by it."""
        if not self._path.is_file():
            return
        with closing(self._open()) as connection:
            connection.execute("PRAGMA secure_delete = ON")  # Overwritten in the file, not only unlinked.
            with connection:
                # Wrong tries are counted for 15 minutes under digests, so nothing here tells whose they are. All of them go.
                connection.execute("DELETE FROM consent_attempts")
                # Every table that names the account, also one that the MCP server adds later.
                naming = connection.execute(
                    "SELECT t.name, c.name FROM sqlite_master t, pragma_table_info(t.name) c"
                    " WHERE t.type = 'table' AND c.name IN ('learner_id', 'used_by')"
                ).fetchall()
                for table, column in naming:
                    connection.execute(f"DELETE FROM {table} WHERE {column} = ?", (learner_id,))  # noqa: S608 - names from the schema
            connection.execute("VACUUM")  # What was deleted before, such as an expired session, can still be in the file.
            with connection:
                connection.execute("DELETE FROM learners WHERE id = ?", (learner_id,))
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # Now, and not whenever the journal is next written back.


# --- workspaces ---------------------------------------------------------------


@dataclass
class Workspace:
    """Everything a request needs that belongs to one learner."""

    learner_id: str
    data_dir: Path
    database_path: Path
    source_dir: Path
    model_workspace: Path
    build_service: Any
    host_turns: Any | None
    watcher: Any | None
    # The pipeline's turn factory: the host registry, or the owner's Codex.
    turn_factory: Any = None
    closed: bool = field(default=False)

    async def aclose(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.build_service is not None:
            await self.build_service.aclose()
        if self.watcher is not None:
            await self.watcher.aclose()


def stop_change_log(connection: sqlite3.Connection) -> None:
    """The hosted profile syncs with nothing, and the log would keep when each deleted question was asked and removed."""
    with transaction(connection):
        for (name,) in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND sql LIKE '%sync_log%'"
        ).fetchall():
            connection.execute(f'DROP TRIGGER "{name}"')
        connection.execute("DELETE FROM sync_log")


class WorkspaceUnavailable(sqlite3.DatabaseError):
    """A hosted workspace that should be here cannot be opened. Never include its name or path."""


def prepare_workspace_database(database_path: Path, settings: Settings, *, existing: bool = False) -> None:
    """Bring one workspace's schema up to date and close out interrupted work."""
    connection = connect(database_path, existing=existing)
    try:
        applied = apply_migrations(connection)
        if settings.pilot_enabled:
            stop_change_log(connection)
            bundle_requests.recover(connection)
        interrupted = jobs.sweep_interrupted(connection)
        tidied = 0 if settings.pilot_enabled else encyclopedia_store.drop_stored_disclaimers(connection)
        literature_store.seed_settings(connection, interval_hours=settings.literature_interval_hours)
    finally:
        connection.close()
    if applied:
        logger.info("migrations_applied count=%d", len(applied))
    if interrupted:
        logger.info("interrupted_runs_closed count=%d", interrupted)
    if tidied:
        logger.info("stored_disclaimers_dropped count=%d", tidied)


class Workspaces:
    """Opens workspaces lazily, one per learner, and closes them together.

    ``open_services`` is the app factory's recipe for the per-workspace
    services (build service, host turns, watcher), so this module stays free
    of model and literature wiring.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        open_services: Callable[["Workspace"], Any],
    ) -> None:
        self._settings = settings
        self._root = settings.resolve_data_dir()
        self._open_services = open_services
        self._open: dict[str, Workspace] = {}
        self._lock = asyncio.Lock()
        if settings.tenancy == "multi" and not (self._root / DELETED_DIRNAME / SINCE).exists():
            _mark(self._root, SINCE, "begun")
        self._clear_remains()
        if settings.pilot_enabled:
            self._established = self._root / ESTABLISHED
            self._established.mkdir(mode=0o700, exist_ok=True)
            # Upgrade and restore. Look only at file presence, never open another resident's database.
            for path in (self._root / LEARNERS_DIRNAME).glob(f"*/{DATABASE_FILENAME}"):
                if LEARNER_ID.fullmatch(path.parent.name):
                    self._remember(path.parent.name)

    def _remember(self, learner_id: str) -> None:
        mark = self._established / learner_id
        if not mark.exists():
            mark.touch(mode=0o600)

    def _clear_remains(self) -> None:
        """Finish the deletions that a stop cut off. They left ``learners/`` in one step and cannot come back."""
        for remains in (self._root / DELETED_DIRNAME).glob("*.remains"):
            account = remains.name.removesuffix(".remains")
            if self._settings.pilot_enabled and LEARNER_ID.fullmatch(account) and not self.layout(account).exists():
                (self._root / ESTABLISHED / account).unlink(missing_ok=True)
            shutil.rmtree(remains, ignore_errors=True)

    @property
    def tenancy(self) -> str:
        return self._settings.tenancy

    def layout(self, learner_id: str) -> Path:
        """Where a learner's workspace lives. Validates the id first."""
        if not LEARNER_ID.match(learner_id):
            raise ValueError("learner id has characters that may not reach the filesystem")
        if self._settings.tenancy == "single":
            return self._root
        return self._root / LEARNERS_DIRNAME / learner_id

    def known(self) -> list[str]:
        return sorted(self._open)

    def _available(self, workspace: Workspace) -> Workspace:
        if self._settings.pilot_enabled:
            try:
                if workspace.database_path.stat().st_size < 100:  # A complete SQLite header alone is 100 bytes.
                    raise WorkspaceUnavailable()
            except OSError:
                raise WorkspaceUnavailable() from None
        return workspace

    async def get(self, learner_id: str, still_signed_in: Callable[[], Any] | None = None) -> Workspace:
        """Opens it, or makes it when there is none. ``still_signed_in`` raises for a request that a deletion overtook."""
        existing = self._open.get(learner_id)
        if existing is not None and not existing.closed:
            return self._available(existing)
        async with self._lock:
            existing = self._open.get(learner_id)
            if existing is not None and not existing.closed:
                return self._available(existing)
            if still_signed_in is not None:
                still_signed_in()  # A deletion ends every session before it takes this lock.
            workspace = await self._create(learner_id)
            self._open[learner_id] = workspace
            return workspace

    async def _create(self, learner_id: str) -> Workspace:
        data_dir = self.layout(learner_id)
        existing = self._settings.pilot_enabled and (self._established / learner_id).exists()
        if not existing:
            data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not self._settings.pilot_enabled:
            for name in DATA_SUBDIRECTORIES:
                (data_dir / name).mkdir(parents=True, exist_ok=True, mode=0o700)
        database_path = data_dir / DATABASE_FILENAME
        # First access applies every migration. Keep the event loop available
        # for other residents and the site library while it runs.
        try:
            await asyncio.to_thread(prepare_workspace_database, database_path, self._settings, existing=existing)
            if self._settings.pilot_enabled:
                self._remember(learner_id)
        except (OSError, sqlite3.Error):
            if self._settings.pilot_enabled:
                raise WorkspaceUnavailable() from None
            raise
        workspace = Workspace(
            learner_id=learner_id,
            data_dir=data_dir,
            database_path=database_path,
            source_dir=data_dir / SOURCE_FILES_DIRNAME,
            model_workspace=data_dir / MODEL_WORKSPACE_DIRNAME,
            build_service=None,
            host_turns=None,
            watcher=None,
        )
        result = self._open_services(workspace)
        if asyncio.iscoroutine(result):
            await result
        logger.info("workspace_opened tenancy=%s", self._settings.tenancy)
        return workspace

    async def delete(self, learner_id: str, *, person: bool = False) -> int:
        """Close and remove one learner's workspace, unopened if it is not open. Returns files removed.

        The mark comes first, then the folder leaves in one step. A stop in between leaves either
        the whole workspace or remains that the next start clears.
        """
        if self._settings.tenancy != "multi":
            raise ValueError("a single-owner workspace is not deleted through the API")
        directory = self.layout(learner_id)
        async with self._lock:
            workspace = self._open.pop(learner_id, None)
            if workspace is not None:
                await workspace.aclose()
            count = sum(1 for path in directory.rglob("*") if path.is_file())
            remains = self._root / DELETED_DIRNAME / f"{learner_id}.remains"
            if remains.exists():
                shutil.rmtree(remains)          # From a deletion that was cut off. While this fails, it is not done.
            mark_deleted(self._root, learner_id, person=person)
            if directory.exists():
                os.rename(directory, remains)
            if self._settings.pilot_enabled:
                (self._established / learner_id).unlink(missing_ok=True)
            if remains.exists():
                shutil.rmtree(remains)
        logger.info("workspace_deleted files=%d", count)
        return count

    async def aclose(self) -> None:
        async with self._lock:
            for workspace in list(self._open.values()):
                await workspace.aclose()
            self._open.clear()
