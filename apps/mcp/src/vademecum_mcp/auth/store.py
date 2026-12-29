"""Where connections and accounts are recorded: a small SQLite file of its own.

Separate from the study database on purpose. Tokens and client records are
not study data; they belong in no export and no backup bundle, and revoking
every connection must not touch a single learning record.

What is stored, and what is not:

* Registered clients, as the SDK handed them over. A client secret, when one
  was minted, is kept as issued: the SDK compares it on every token request,
  so it cannot be a hash. The file is created ``0600``.
* Authorization codes and tokens are stored as SHA-256 digests. The plaintext
  is handed to the client once and never seen here again. A token issued in
  multi tenancy carries the learner it belongs to; the API resolves a token
  to a learner by reading this same table (ADR 0010).
* Passphrases as scrypt records (``passphrase.py``): the owner's in single
  tenancy, one per learner in multi.
* Invites, as digests, single use, with an expiry. An invite is how a learner
  comes to exist; there is no open registration.
* Failed sign-in attempts, per subject, so a guessing loop meets a lockout.
  What was typed as a handle is kept as a digest: it can be a passphrase.
  Attempts are also counted by network address, in memory only: where someone
  signs in from is never written down.

Everything here is synchronous SQLite behind one lock. Each call is a handful
of indexed rows; a thread pool would be more machinery than the work.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from mcp.server.auth.provider import AuthorizationCode, AuthorizationParams
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from . import passphrase as pp

# Longer than wrong passphrases can lock someone out, so that the same page works after the wait.
PENDING_TTL_SECONDS = 1800
CODE_TTL_SECONDS = 300
INVITE_TTL_SECONDS = 7 * 86400

# A passkey challenge lives this long and is used once (ADR 0036).
PASSKEY_CHALLENGE_SECONDS = 300

# Five wrong passphrases in fifteen minutes lock a subject out for the rest
# of that window. The subject is the owner in single tenancy and a handle in
# multi, so one learner's mistakes lock nobody else out.
LOCKOUT_ATTEMPTS = 5
LOCKOUT_WINDOW_SECONDS = 900

# A handle is no secret, and whoever knows one must not be able to keep its owner out by guessing.
# So the five count only for the network they came from, and this many lock the handle everywhere.
HANDLE_ATTEMPTS = 50

# One address may be a whole hospital, so it gets far more wrong attempts than one person does.
ADDRESS_ATTEMPTS = 40
MAX_ADDRESSES = 10_000

# The answer to a renewal can be lost on the way. The assistant then asks again with the same
# token, and that must not look like a theft. Later than this, it does.
RENEW_AGAIN_SECONDS = 60

# An assistant registers itself before anyone signs in, so anybody can register one. Of those
# nobody has signed in through, only the newest are kept and the ones with a sign-in page open, so
# a flood cannot fill the disk. It can hold up new connections while it lasts. Used ones all stay.
MAX_UNUSED_CLIENTS = 200
MAX_PENDING = 1000
OWNER_SUBJECT = "owner"

# A handle is typed by a person and shown back to them; it is never a path.
HANDLE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
HANDLE_RULE = "3 to 32 characters: small letters, digits, dots, dashes or underscores, starting with a letter or digit."

SCHEMA = """
CREATE TABLE IF NOT EXISTS app_state (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id  TEXT PRIMARY KEY,
    info       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    used       INTEGER NOT NULL DEFAULT 1,
    learner_id TEXT
);
CREATE TABLE IF NOT EXISTS pending_authorizations (
    id         TEXT PRIMARY KEY,
    client_id  TEXT NOT NULL,
    params     TEXT NOT NULL,
    expires_at REAL NOT NULL,
    consumed   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS authorization_codes (
    code_hash  TEXT PRIMARY KEY,
    client_id  TEXT NOT NULL,
    params     TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used       INTEGER NOT NULL DEFAULT 0,
    learner_id TEXT
);
CREATE TABLE IF NOT EXISTS tokens (
    token_hash TEXT PRIMARY KEY,
    kind       TEXT NOT NULL CHECK (kind IN ('access', 'refresh')),
    client_id  TEXT NOT NULL,
    family_id  TEXT NOT NULL,
    scopes     TEXT NOT NULL,
    resource   TEXT,
    expires_at INTEGER NOT NULL,
    revoked    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    learner_id TEXT,
    renewed_at REAL
);
CREATE INDEX IF NOT EXISTS idx_tokens_family ON tokens (family_id);
CREATE INDEX IF NOT EXISTS idx_tokens_learner ON tokens (learner_id);
CREATE TABLE IF NOT EXISTS consent_attempts (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        REAL NOT NULL,
    succeeded INTEGER NOT NULL,
    subject   TEXT NOT NULL DEFAULT 'owner'
);
CREATE TABLE IF NOT EXISTS learners (
    id           TEXT PRIMARY KEY,
    handle       TEXT NOT NULL UNIQUE,
    passphrase   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    last_sign_in TEXT,
    disabled     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS passkeys (
    credential_id TEXT PRIMARY KEY,
    public_key    BLOB NOT NULL,
    sign_count    INTEGER NOT NULL DEFAULT 0,
    transports    TEXT NOT NULL DEFAULT '[]',
    label         TEXT NOT NULL DEFAULT '',
    learner_id    TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    last_used_at  TEXT
);
CREATE TABLE IF NOT EXISTS passkey_challenges (
    id         TEXT PRIMARY KEY,
    challenge  BLOB NOT NULL,
    purpose    TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used       INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS invites (
    code_hash  TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at REAL NOT NULL,
    used_by    TEXT,
    used_at    TEXT,
    learner_id TEXT
);
"""

# Columns added after the first release. ``CREATE TABLE IF NOT EXISTS`` does
# not add a column to a table that already exists, so these are checked.
ADDED_COLUMNS = (
    ("tokens", "learner_id", "TEXT"),
    ("authorization_codes", "learner_id", "TEXT"),
    ("consent_attempts", "subject", "TEXT NOT NULL DEFAULT 'owner'"),
    ("oauth_clients", "used", "INTEGER NOT NULL DEFAULT 1"),
    ("invites", "learner_id", "TEXT"),  # Whose passphrase the code replaces. Empty for someone new.
    ("tokens", "renewed_at", "REAL"),   # When a refresh token was exchanged for its successor.
    ("oauth_clients", "learner_id", "TEXT"),  # The only person who approved it. Its name can name them, so it goes with them.
)


@dataclass(frozen=True)
class TokenRecord:
    kind: str
    client_id: str
    family_id: str
    scopes: list[str]
    resource: str | None
    expires_at: int
    revoked: bool
    learner_id: str | None


@dataclass(frozen=True)
class IssuedTokens:
    access_token: str
    refresh_token: str
    family_id: str
    expires_in: int


@dataclass(frozen=True)
class Pending:
    client_id: str
    params: AuthorizationParams


@dataclass(frozen=True)
class Connection:
    """One assistant that may use one person's workspace."""

    id: str
    name: str
    site: str
    last_used: str


@dataclass(frozen=True)
class LearnerRecord:
    id: str
    handle: str
    created_at: str
    last_sign_in: str | None
    disabled: bool


INVALID_INVITE = "That invite code is not valid, has been used, or has expired."
WRONG_HANDLE = "That code goes with the handle you already have. Type that handle."


class InviteError(ValueError):
    """An invite or a registration that cannot be honoured; ``message`` is shown."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def plain_name(name: str | None) -> str:
    """The name an app gave itself, as one short line. Anybody can register one, and a terminal would obey odd characters."""
    printable = "".join(letter if letter.isprintable() else " " for letter in name or "")
    return " ".join(printable.split())[:80] or "An assistant"


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def subject_of(handle: str) -> str:
    """Whom an attempt counts for. A passphrase typed in the wrong field must not be readable in the file or in a copy of it."""
    return "typed:" + pp.digest(handle)


def network_of(address: str) -> str:
    """One household or hospital: an IPv4 address, or the /48 that is the most one IPv6 line gets."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address[:64]
    ip = getattr(ip, "ipv4_mapped", None) or ip         # The same address in its longer spelling.
    return str(ip) if ip.version == 4 else str(ipaddress.ip_network((ip, 48), strict=False))


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AccessStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        existed = path.exists()
        hosted = (path.name == "access.sqlite3" and path.parent.name == "mcp"
                  and (path.parent.parent / ".hosted-pilot").is_file())
        mark = path.parent / ".access-established"
        required = hosted and mark.exists()
        self._lock = threading.RLock()  # Reentrant, because `then` opens a session while its check still holds the lock.
        self._failures: dict[str, list[float]] = {}
        self._conn = sqlite3.connect(f"{path.absolute().as_uri()}?mode=rw" if required else str(path),
                                     uri=required, check_same_thread=False)
        if required:
            try:
                self._conn.execute("SELECT 1 FROM app_state LIMIT 1").fetchone()
            except sqlite3.Error:
                self._conn.close()
                raise
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA secure_delete = ON")  # A deleted row can still say whose it was.
        self._conn.executescript(SCHEMA)
        for table, column, declaration in ADDED_COLUMNS:
            present = {row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")}
            if column not in present:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        self._conn.commit()
        cleared, = self._conn.execute("PRAGMA user_version").fetchone()
        if not cleared or self._conn.execute("SELECT 1 FROM consent_attempts WHERE subject LIKE 'handle:%'").fetchone():
            # Count attempts by the digest of the typed handle. Discard older entries when opening the file.
            self._conn.execute("DELETE FROM consent_attempts WHERE subject LIKE 'handle:%'")
            self._conn.commit()
            self._conn.execute("VACUUM")
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self._conn.execute("PRAGMA user_version = 1")
        if not existed:
            path.chmod(0o600)
        self.path = path
        self._opened = path.stat()
        if hosted and not mark.exists():
            mark.touch(mode=0o600)

    def available(self) -> bool:
        """A connection to an unlinked file can still answer queries. Check its identity as well."""
        try:
            current = self.path.stat()
            if (current.st_size < 100 or current.st_dev != self._opened.st_dev
                    or current.st_ino != self._opened.st_ino):
                return False
            with self._lock:
                self._conn.execute("SELECT 1 FROM app_state LIMIT 1").fetchone()
            return True
        except (OSError, sqlite3.Error):
            return False

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # --- the owner's passphrase (single tenancy) -------------------------

    def set_passphrase(self, passphrase: str) -> None:
        record = pp.hash_passphrase(passphrase)
        with self._lock:
            self._conn.execute(
                "INSERT INTO app_state (key, value) VALUES ('passphrase', ?)"
                " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (record,),
            )
            self._conn.commit()

    def has_passphrase(self) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM app_state WHERE key = 'passphrase'"
            ).fetchone()
        return row is not None

    def verify_passphrase(self, passphrase: str) -> bool:
        """Check the owner's passphrase and record the attempt either way."""
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM app_state WHERE key = 'passphrase'"
            ).fetchone()
        ok = row is not None and pp.verify_passphrase(passphrase, row["value"])
        self._record_attempt(OWNER_SUBJECT, ok)
        return ok

    # --- lockout, per subject ------------------------------------------------

    def lockout_remaining(self, subject: str = OWNER_SUBJECT, *, attempts: int = LOCKOUT_ATTEMPTS) -> int:
        """Seconds until the consent page accepts another attempt, or 0."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT at FROM consent_attempts WHERE succeeded = 0 AND subject = ? AND at > ?"
                " ORDER BY at DESC LIMIT ?",
                (subject, time.time() - LOCKOUT_WINDOW_SECONDS, attempts),
            ).fetchall()
        if len(rows) < attempts:
            return 0
        oldest = rows[-1]["at"]
        return max(0, int(oldest + LOCKOUT_WINDOW_SECONDS - time.time()))

    def _record_attempt(self, subject: str, ok: bool) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO consent_attempts (at, succeeded, subject) VALUES (?, ?, ?)",
                (time.time(), 1 if ok else 0, subject),
            )
            self._conn.execute(
                "DELETE FROM consent_attempts WHERE at < ?",
                (time.time() - LOCKOUT_WINDOW_SECONDS,),
            )
            self._conn.commit()

    def record_failure(self, subject: str = OWNER_SUBJECT) -> None:
        """A failed sign-in by another means (a passkey): it counts towards the same lockout."""
        self._record_attempt(subject, False)

    def address_lockout(self, address: str, handle: str = "") -> int:
        """Seconds until anyone at this address may try to sign in again, or to sign in as this person. Or 0."""
        now, network, wait = time.time(), network_of(address), 0
        with self._lock:
            for key, attempts in ((network, ADDRESS_ATTEMPTS), (f"{network} {handle}", LOCKOUT_ATTEMPTS)):
                recent = [at for at in self._failures.get(key, ()) if at > now - LOCKOUT_WINDOW_SECONDS][-attempts:]
                if len(recent) == attempts:
                    wait = max(wait, 1, int(recent[0] + LOCKOUT_WINDOW_SECONDS - now))
        return wait

    def record_address_failure(self, address: str, handle: str = "") -> None:
        network = network_of(address)
        with self._lock:
            for key in {network, f"{network} {handle}" if handle else network}:
                attempts = [*self._failures.pop(key, ()), time.time()]
                self._failures[key] = attempts[-ADDRESS_ATTEMPTS:]      # Popped first, so the latest comes last.
            while len(self._failures) > MAX_ADDRESSES:
                del self._failures[next(iter(self._failures))]

    def _forgive(self, handle: str) -> None:
        """Someone chose a new passphrase. What was typed wrong before says nothing any more. Holds the lock."""
        self._conn.execute("DELETE FROM consent_attempts WHERE subject = ?", (subject_of(handle),))
        for key in [key for key in self._failures if key.endswith(f" {handle}")]:
            del self._failures[key]

    # --- passkeys (ADR 0036) ---------------------------------------------------

    def new_challenge(self, purpose: str) -> tuple[str, bytes]:
        """A random challenge for one ceremony: five minutes, used once."""
        challenge_id = secrets.token_urlsafe(18)
        challenge = secrets.token_bytes(32)
        with self._lock:
            self._conn.execute("DELETE FROM passkey_challenges WHERE expires_at < ?", (time.time(),))
            self._conn.execute(
                "INSERT INTO passkey_challenges (id, challenge, purpose, expires_at) VALUES (?, ?, ?, ?)",
                (challenge_id, challenge, purpose, time.time() + PASSKEY_CHALLENGE_SECONDS),
            )
            self._conn.commit()
        return challenge_id, challenge

    def take_challenge(self, challenge_id: str, purpose: str) -> bytes | None:
        """The challenge, once: unused, unexpired and for this purpose, or nothing."""
        with self._lock:
            row = self._conn.execute(
                "SELECT challenge FROM passkey_challenges WHERE id = ? AND purpose = ? AND used = 0 AND expires_at >= ?",
                (challenge_id, purpose, time.time()),
            ).fetchone()
            self._conn.execute("UPDATE passkey_challenges SET used = 1 WHERE id = ?", (challenge_id,))
            self._conn.commit()
        return None if row is None else bytes(row["challenge"])

    def add_passkey(self, *, credential_id: str, public_key: bytes, sign_count: int, transports: list[str], label: str, learner_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO passkeys (credential_id, public_key, sign_count, transports, label, learner_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (credential_id, public_key, sign_count, json.dumps(transports), label[:80], learner_id, _now_iso()),
            )
            self._conn.commit()

    def passkey(self, credential_id: str) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute("SELECT * FROM passkeys WHERE credential_id = ?", (credential_id,)).fetchone()

    def passkeys(self, learner_id: str = OWNER_SUBJECT) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM passkeys WHERE learner_id = ? ORDER BY created_at", (learner_id,)
            ).fetchall()

    def used_passkey(self, credential_id: str, sign_count: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE passkeys SET sign_count = ?, last_used_at = ? WHERE credential_id = ?",
                (sign_count, _now_iso(), credential_id),
            )
            self._conn.commit()

    def remove_passkey(self, credential_id: str, learner_id: str = OWNER_SUBJECT) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "DELETE FROM passkeys WHERE credential_id = ? AND learner_id = ?", (credential_id, learner_id)
            )
            self._conn.commit()
        return cursor.rowcount > 0

    def revoke_desk_sessions(self, client_id: str, learner_id: str) -> int:
        """Sign one person out everywhere: their web app sessions end; their assistants stay connected."""
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE tokens SET revoked = 1 WHERE client_id = ? AND learner_id = ? AND revoked = 0", (client_id, learner_id))
            self._conn.commit()
        return int(cursor.rowcount)

    # --- learners (multi tenancy) --------------------------------------------

    def create_invite(self, *, ttl_seconds: int = INVITE_TTL_SECONDS, handle: str | None = None) -> str:
        """A one-time code, shown once. Only its digest is kept.

        With a handle, it is for someone who lost their passphrase. They choose
        the new one themselves, so that nobody else ever knows it.
        """
        code = "-".join(secrets.token_hex(2) for _ in range(4))
        with self._lock:
            owner = None
            if handle is not None:
                owner = self._conn.execute(
                    "SELECT id FROM learners WHERE handle = ? AND disabled = 0", (handle.strip().lower(),)
                ).fetchone()
                if owner is None:
                    raise InviteError("Nobody who may sign in has that handle.")
                self._conn.execute("DELETE FROM invites WHERE learner_id = ? AND used_by IS NULL", (owner["id"],))
            self._conn.execute(
                "INSERT INTO invites (code_hash, created_at, expires_at, learner_id) VALUES (?, ?, ?, ?)",
                (_hash(code), _now_iso(), time.time() + ttl_seconds, owner["id"] if owner else None),
            )
            self._conn.execute(
                "DELETE FROM invites WHERE used_by IS NULL AND expires_at < ?", (time.time(),)
            )
            self._conn.commit()
        return code

    def redeem_invite(self, *, code: str, handle: str, passphrase: str) -> str:
        """Turn a live invite into a learner, or a new passphrase for the one it names. Returns the learner id."""
        handle = handle.strip().lower()
        if not HANDLE.match(handle):
            raise InviteError(f"Choose a handle of {HANDLE_RULE}")
        invitation = _hash(code.strip().lower())
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM invites WHERE code_hash = ? AND used_by IS NULL AND expires_at >= ?",
                (invitation, time.time()),
            ).fetchone()
        if row is None:
            raise InviteError(INVALID_INVITE)    # Before the slow hash: a stranger must not be able to order one.
        try:
            record = pp.hash_passphrase(passphrase)
        except pp.WeakPassphrase as exc:
            raise InviteError(str(exc)) from None
        learner_id = "lrn_" + secrets.token_hex(8)
        # Two gateway connections must never both accept the same invitation.
        # Acquire the write lock before inspecting it, and roll back on any failure.
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT used_by, expires_at, learner_id FROM invites WHERE code_hash = ?", (invitation,),
            ).fetchone()
            if row is None or row["used_by"] is not None or row["expires_at"] < time.time():
                raise InviteError(INVALID_INVITE)
            known = self._conn.execute(
                "SELECT id, disabled FROM learners WHERE handle = ?", (handle,)
            ).fetchone()
            # Registering is a sign-in: the learner proved the invite and chose
            # the passphrase they will sign in with from now on.
            if row["learner_id"] is not None:
                if known is None or known["id"] != row["learner_id"] or known["disabled"]:
                    raise InviteError(WRONG_HANDLE)
                learner_id = str(known["id"])
                self._conn.execute(
                    "UPDATE learners SET passphrase = ?, last_sign_in = ? WHERE id = ?", (record, _now_iso(), learner_id)
                )
                self._sign_out(learner_id)
                self._forgive(handle)
            elif known is not None:
                raise InviteError("That handle is already taken. Choose another.")
            else:
                self._conn.execute(
                    "INSERT INTO learners (id, handle, passphrase, created_at, last_sign_in)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (learner_id, handle, record, _now_iso(), _now_iso()),
                )
            self._conn.execute(
                "UPDATE invites SET used_by = ?, used_at = ? WHERE code_hash = ?",
                (learner_id, _now_iso(), invitation),
            )
        return learner_id

    def authenticate(
        self, *, handle: str, passphrase: str, subject: str = "", then: Callable[[str], str] = str,
    ) -> str | None:
        """The learner id for a handle and passphrase, or None. Records the attempt. Whoever has its `subject` saves a slow digest.

        With `then`, what that opens for the id. It is one step with the last look at the passphrase, so
        that a new passphrase also ends a session that was just being opened with the old one.
        """
        handle = handle.strip().lower()
        if not HANDLE.match(handle):
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT id, passphrase, disabled FROM learners WHERE handle = ?", (handle,)
            ).fetchone()
        matches = pp.verify_passphrase(passphrase, row["passphrase"] if row is not None else pp.NOBODY)
        ok = row is not None and not row["disabled"] and matches
        self._record_attempt(subject or subject_of(handle), ok)
        if not ok:
            return None
        with self._lock, self._conn:
            # The check was slow. The passphrase may be another one by now, or the person shut out.
            still = self._conn.execute(
                "UPDATE learners SET last_sign_in = ? WHERE id = ? AND passphrase = ? AND disabled = 0",
                (_now_iso(), row["id"], row["passphrase"]),
            ).rowcount
            return then(str(row["id"])) if still else None

    def list_learners(self) -> list[LearnerRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, handle, created_at, last_sign_in, disabled FROM learners ORDER BY created_at"
            ).fetchall()
        return [
            LearnerRecord(row["id"], row["handle"], row["created_at"], row["last_sign_in"], bool(row["disabled"]))
            for row in rows
        ]

    def reset_passphrase(self, handle: str, passphrase: str) -> int:
        """Replace a learner's passphrase and revoke every token they hold.

        An operator's act, from the Mac, for a learner who has lost theirs.
        Their workspace is untouched; every assistant and desk session has to
        sign in again with the new passphrase.
        """
        handle = handle.strip().lower()
        try:
            record = pp.hash_passphrase(passphrase)
        except pp.WeakPassphrase as exc:
            raise InviteError(str(exc)) from None
        with self._lock:
            row = self._conn.execute("SELECT id FROM learners WHERE handle = ?", (handle,)).fetchone()
            if row is None:
                raise InviteError("No learner has that handle.")
            self._conn.execute(
                "UPDATE learners SET passphrase = ?, disabled = 0 WHERE id = ?", (record, row["id"])
            )
            ended = self._sign_out(row["id"])
            self._forgive(handle)
            self._conn.commit()
            return ended

    def disable_learner(self, handle: str) -> int:
        """Stop a learner signing in and revoke every token they hold.

        Their workspace is not touched: deletion is the learner's act, from
        the API, with the confirmation phrase.
        """
        handle = handle.strip().lower()
        with self._lock:
            row = self._conn.execute("SELECT id FROM learners WHERE handle = ?", (handle,)).fetchone()
            if row is None:
                raise InviteError("No learner has that handle.")
            self._conn.execute("UPDATE learners SET disabled = 1 WHERE id = ?", (row["id"],))
            ended = self._sign_out(row["id"])
            self._conn.commit()
            return ended

    def _sign_out(self, learner_id: str) -> int:
        """End every connection of one person, and any approval that was not collected yet. Holds the lock."""
        self._conn.execute("DELETE FROM authorization_codes WHERE learner_id = ?", (learner_id,))
        return self._conn.execute("UPDATE tokens SET revoked = 1 WHERE learner_id = ? AND revoked = 0", (learner_id,)).rowcount

    # --- clients --------------------------------------------------------

    def save_client(self, info: OAuthClientInformationFull) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO oauth_clients (client_id, info, created_at, used)"
                " VALUES (?, ?, ?, 0)",
                (info.client_id, info.model_dump_json(exclude_none=True), _now_iso()),
            )
            self._conn.execute(
                "DELETE FROM oauth_clients WHERE used = 0 AND rowid NOT IN"
                " (SELECT rowid FROM oauth_clients WHERE used = 0 ORDER BY rowid DESC LIMIT ?)"
                " AND client_id NOT IN (SELECT client_id FROM pending_authorizations)",
                (MAX_UNUSED_CLIENTS,),
            )
            self._conn.commit()

    def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT info FROM oauth_clients WHERE client_id = ?", (client_id,)
            ).fetchone()
        if row is None:
            return None
        return OAuthClientInformationFull.model_validate_json(row["info"])

    def client_names(self) -> list[str]:
        with self._lock:
            rows = self._conn.execute("SELECT info FROM oauth_clients ORDER BY created_at").fetchall()
        return [plain_name(json.loads(row["info"]).get("client_name")) for row in rows]

    # --- pending consent ------------------------------------------------

    def create_pending(self, client_id: str, params: AuthorizationParams) -> str:
        pending_id = secrets.token_urlsafe(32)
        with self._lock:
            self._conn.execute(
                "INSERT INTO pending_authorizations (id, client_id, params, expires_at)"
                " VALUES (?, ?, ?, ?)",
                (pending_id, client_id, params.model_dump_json(), time.time() + PENDING_TTL_SECONDS),
            )
            self._conn.execute(
                "DELETE FROM pending_authorizations WHERE expires_at < ? OR rowid NOT IN"
                " (SELECT rowid FROM pending_authorizations ORDER BY rowid DESC LIMIT ?)",
                (time.time(), MAX_PENDING),
            )
            self._conn.commit()
        return pending_id

    def get_pending(self, pending_id: str) -> Pending | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT client_id, params FROM pending_authorizations"
                " WHERE id = ? AND consumed = 0 AND expires_at > ?",
                (pending_id, time.time()),
            ).fetchone()
        if row is None:
            return None
        return Pending(row["client_id"], AuthorizationParams.model_validate_json(row["params"]))

    def consume_pending(self, pending_id: str) -> Pending | None:
        """Take the pending request out of play, returning it once."""
        with self._lock:
            row = self._conn.execute(
                "SELECT client_id, params FROM pending_authorizations"
                " WHERE id = ? AND consumed = 0 AND expires_at > ?",
                (pending_id, time.time()),
            ).fetchone()
            if row is None:
                return None
            self._conn.execute(
                "UPDATE pending_authorizations SET consumed = 1 WHERE id = ?", (pending_id,)
            )
            self._conn.commit()
        return Pending(row["client_id"], AuthorizationParams.model_validate_json(row["params"]))

    # --- authorization codes --------------------------------------------

    def create_code(
        self, client_id: str, params: AuthorizationParams, *, learner_id: str | None = None
    ) -> str:
        code = secrets.token_urlsafe(32)
        with self._lock:
            self._conn.execute(
                "INSERT INTO authorization_codes (code_hash, client_id, params, expires_at, learner_id)"
                " VALUES (?, ?, ?, ?, ?)",
                (_hash(code), client_id, params.model_dump_json(), time.time() + CODE_TTL_SECONDS, learner_id),
            )
            # Once a second person approves it, it is nobody's, so that removing one of them does not disconnect the other.
            self._conn.execute(
                "UPDATE oauth_clients SET used = 1, learner_id = CASE WHEN used = 0 OR learner_id = ? THEN ? END"
                " WHERE client_id = ?",
                (learner_id, learner_id, client_id),
            )
            self._conn.execute(
                "DELETE FROM authorization_codes WHERE expires_at < ?", (time.time() - 3600,)
            )
            self._conn.commit()
        return code

    def load_code(self, code: str) -> AuthorizationCode | None:
        """The code's record, used or not: the exchange decides what to do."""
        with self._lock:
            row = self._conn.execute(
                "SELECT client_id, params, expires_at, used, learner_id FROM authorization_codes"
                " WHERE code_hash = ?",
                (_hash(code),),
            ).fetchone()
        if row is None:
            return None
        params = AuthorizationParams.model_validate_json(row["params"])
        return AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=float(row["expires_at"]) if not row["used"] else 0.0,
            client_id=row["client_id"],
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=row["learner_id"],
        )

    def mark_code_used(self, code: str, then: Callable[[], OAuthToken]) -> OAuthToken | None:
        """What `then` issues for it, in the same step. None for a replay, or when a sign-out took the code away."""
        with self._lock, self._conn:
            first = self._conn.execute(
                "UPDATE authorization_codes SET used = 1 WHERE code_hash = ? AND used = 0",
                (_hash(code),),
            ).rowcount
            return then() if first else None

    # --- tokens ---------------------------------------------------------

    def issue_tokens(
        self,
        *,
        client_id: str,
        scopes: list[str],
        resource: str | None,
        access_ttl: int,
        refresh_ttl: int,
        family_id: str | None = None,
        learner_id: str | None = None,
        with_refresh: bool = True,
    ) -> IssuedTokens:
        access = secrets.token_urlsafe(32)
        refresh = secrets.token_urlsafe(32)
        family = family_id or secrets.token_urlsafe(16)
        now = int(time.time())
        rows = [
            (_hash(access), "access", client_id, family, " ".join(scopes), resource, now + access_ttl, _now_iso(), learner_id),
        ]
        if with_refresh:
            rows.append(
                (_hash(refresh), "refresh", client_id, family, " ".join(scopes), resource, now + refresh_ttl, _now_iso(), learner_id)
            )
        else:
            refresh = ""
        with self._lock:
            self._conn.executemany(
                "INSERT INTO tokens (token_hash, kind, client_id, family_id, scopes, resource,"
                " expires_at, created_at, learner_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            self._conn.execute("DELETE FROM tokens WHERE expires_at < ?", (now - 86400,))
            self._conn.commit()
        return IssuedTokens(access, refresh, family, access_ttl)

    def load_token(
        self, token: str, kind: str, *, include_revoked: bool = False, include_expired: bool = False,
    ) -> TokenRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT kind, client_id, family_id, scopes, resource, expires_at, revoked, learner_id"
                " FROM tokens WHERE token_hash = ? AND kind = ?",
                (_hash(token), kind),
            ).fetchone()
        if row is None:
            return None
        if row["revoked"] and not include_revoked:
            return None
        if row["expires_at"] < int(time.time()) and not include_expired:
            return None
        return TokenRecord(
            kind=row["kind"],
            client_id=row["client_id"],
            family_id=row["family_id"],
            scopes=row["scopes"].split(),
            resource=row["resource"],
            expires_at=int(row["expires_at"]),
            revoked=bool(row["revoked"]),
            learner_id=row["learner_id"],
        )

    def revoke_token(self, token: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE tokens SET revoked = 1 WHERE token_hash = ?", (_hash(token),)
            )
            self._conn.commit()

    def renew(self, token: str, then: Callable[[], OAuthToken]) -> OAuthToken | None:
        """Take a refresh token out of play for its successor, which `then` issues. None when it was used before: a sign of theft.

        A second request with the same token is honoured for a minute, and only while the
        connection is alive. One that was ended stays ended, also one that ends at this moment.
        """
        digest, now = _hash(token), time.time()
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT family_id, revoked, renewed_at FROM tokens WHERE token_hash = ? AND kind = 'refresh'", (digest,)
            ).fetchone()
            if row is None:
                return None
            if not row["revoked"]:
                self._conn.execute("UPDATE tokens SET revoked = 1, renewed_at = ? WHERE token_hash = ?", (now, digest))
                return then()
            alive = self._conn.execute(
                "SELECT 1 FROM tokens WHERE family_id = ? AND kind = 'refresh' AND revoked = 0", (row["family_id"],)
            ).fetchone()
            if alive and row["renewed_at"] is not None and now - row["renewed_at"] < RENEW_AGAIN_SECONDS:
                return then()
            self._conn.execute("UPDATE tokens SET revoked = 1 WHERE family_id = ?", (row["family_id"],))
            return None

    def revoke_family(self, family_id: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE tokens SET revoked = 1 WHERE family_id = ?", (family_id,))
            self._conn.commit()

    def connections(self, learner_id: str) -> list[Connection]:
        """The assistants one person has let in, the last one used first. The desk is not one."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT t.family_id, max(t.created_at) AS last_used, c.info FROM tokens t"
                " JOIN oauth_clients c ON c.client_id = t.client_id WHERE t.learner_id = ? GROUP BY t.family_id"
                " HAVING sum(t.kind = 'refresh' AND t.revoked = 0 AND t.expires_at > ?) > 0"
                " ORDER BY last_used DESC, t.family_id",
                (learner_id, int(time.time())),
            ).fetchall()
        found = []
        for row in rows:
            info = json.loads(row["info"])
            # Every site it may be sent back to, not only the first one it chose to mention.
            sites = dict.fromkeys(urlsplit(str(address)).hostname or "" for address in info.get("redirect_uris") or [])
            found.append(Connection(row["family_id"], plain_name(info.get("client_name")), ", ".join(sites), row["last_used"]))
        return found

    def end_connection(self, learner_id: str, connection_id: str) -> bool:
        """Sign one of this person's own assistants out. Anything else is left as it is."""
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE tokens SET revoked = 1 WHERE learner_id = ? AND family_id = ? AND revoked = 0"
                " AND client_id IN (SELECT client_id FROM oauth_clients)", (learner_id, connection_id))
            self._conn.commit()
            return cursor.rowcount > 0

    def revoke_all(self, *, forget: bool = True) -> dict[str, int]:
        """Every token gone. Passphrases and learners stay.

        Forgetting the registrations as well makes everyone take the connection out of their
        assistant and add it again, because it goes on using the registration it has.
        """
        with self._lock:
            tokens = self._conn.execute("UPDATE tokens SET revoked = 1 WHERE revoked = 0").rowcount
            clients = self._conn.execute("DELETE FROM oauth_clients").rowcount if forget else 0
            self._conn.execute("DELETE FROM pending_authorizations")
            self._conn.execute("DELETE FROM authorization_codes")
            self._conn.commit()
        return {"tokens_revoked": int(tokens), "clients_removed": int(clients)}

    def summary(self) -> dict[str, object]:
        now = int(time.time())
        with self._lock:
            active = self._conn.execute(
                "SELECT COUNT(DISTINCT family_id) FROM tokens WHERE kind = 'refresh' AND revoked = 0 AND expires_at > ?",
                (now,),
            ).fetchone()[0]
            learners = self._conn.execute("SELECT COUNT(*) FROM learners WHERE disabled = 0").fetchone()[0]
            invites = self._conn.execute(
                "SELECT COUNT(*) FROM invites WHERE used_by IS NULL AND expires_at > ?", (time.time(),)
            ).fetchone()[0]
        return {
            "passphrase_set": self.has_passphrase(),
            "clients": self.client_names(),
            "active_connections": int(active),
            "learners": int(learners),
            "open_invites": int(invites),
        }
