"""What ended after a copy was made ends in the copy too, before it takes the place of the records (ADR 0047).

    python -m vademecum.recovery RECORDS MADE

``VADEMECUM_DATA_DIR`` is the unpacked copy. RECORDS is the folder it will replace, which is only
read, and MADE the time in the copy's own list. Prints how much was taken over, the handles of those
who were let in after the copy and shut out again, and whether the records know everything that could
have ended since. No resident database is opened.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .config import get_settings
from .db import COMMON_DATABASE_FILENAME, connect, prepare_common_database, transaction
from .storage import removal
from .storage.common import utc_now
from .tenancy import ESTABLISHED, LEARNERS_DIRNAME, SharedStoreResolver, deleted_since, deletions_known

STRICTER = ("active", "suspended", "graduated")
SIGN_INS = Path("mcp/access.sqlite3")
# A code for a new passphrase names the account. One for a new person does not, and lets nobody in without the operator.
UNUSED = "learner_id IS NOT NULL AND used_by IS NULL"
ENDED_SIGN_INS = (
    # Of two passphrases the one that was chosen last. Each was chosen with a code. The records can be older than
    # the copy, when the copy before this one was the wrong one.
    "UPDATE learners SET passphrase = now.passphrase FROM live.learners now WHERE now.id = learners.id"
    " AND (SELECT max(used_at) FROM invites WHERE used_by = now.id) <= (SELECT max(used_at) FROM live.invites WHERE used_by = now.id)",
    "UPDATE learners SET disabled = 1 WHERE id IN (SELECT id FROM live.learners WHERE disabled)",
    "DELETE FROM passkeys WHERE learner_id IN (SELECT id FROM live.learners)"
    " AND credential_id NOT IN (SELECT credential_id FROM live.passkeys)",
    f"DELETE FROM invites WHERE {UNUSED}"  # noqa: S608 - fixed words
    " AND code_hash NOT IN (SELECT code_hash FROM live.invites WHERE used_by IS NULL)",
    "INSERT OR IGNORE INTO invites (code_hash, created_at, expires_at, used_by, used_at, learner_id)"
    " SELECT code_hash, created_at, expires_at, used_by, used_at, learner_id FROM live.invites WHERE used_by IN (SELECT id FROM learners)",
)


def read_only(database: Path) -> str:
    return f"{database.resolve().as_uri()}?mode=ro"


def repeat_deletions(copy: Path, records: Path, made: str) -> int:
    """Someone who deleted everything and started again before the copy was made keeps the new records."""
    gone = deleted_since(records, made)
    for account, person in gone.items():
        shutil.rmtree(copy / LEARNERS_DIRNAME / account, ignore_errors=True)
        (copy / ESTABLISHED / account).unlink(missing_ok=True)
        if person:
            with closing(connect(copy / COMMON_DATABASE_FILENAME)) as common:
                common.execute("UPDATE site_residents SET status = 'graduated' WHERE resident_id = ?", (account,))
            SharedStoreResolver(copy / SIGN_INS).forget(account)
    return len(gone)


def repeat_removals(copy: Path, records: Path) -> int:
    """Library texts and names of readers that a director removed for good. Records that do not open, or are from before that, have none."""
    try:
        with closing(sqlite3.connect(read_only(records / COMMON_DATABASE_FILENAME), uri=True)) as db:
            removed = db.execute("SELECT document_id, site_id, text_hash, removed_on FROM removed_sources").fetchall()
            nameless = db.execute("SELECT id FROM source_readings WHERE verdict IS NOT NULL AND reader = ''").fetchall()
    except sqlite3.Error:
        return 0
    if not removed and not nameless:
        return 0
    prepare_common_database(copy / COMMON_DATABASE_FILENAME)  # An older copy has no place for what stays of them.
    with closing(connect(copy / COMMON_DATABASE_FILENAME)) as common:
        names = {name for one in nameless
                 for name, in common.execute("SELECT reader FROM source_readings WHERE id = ? AND reader <> ''", one)}
        common.executemany("UPDATE source_readings SET reader = '' WHERE id = ?", nameless)
        return removal.repeat(common, removed) + len(names)


def repeat_sign_ins(copy: Path, records: Path) -> tuple[dict[str, str], bool]:
    """A replaced passphrase stays replaced, and a used code, a removed passkey and a closed account stay so.

    Returns the handles in the copy by account, and whether the records know all of them.
    """
    if not (copy / SIGN_INS).is_file():
        return {}, True
    with closing(sqlite3.connect(copy / SIGN_INS, uri=True)) as store:
        people = dict(store.execute("SELECT id, handle FROM learners"))
        try:
            store.execute("ATTACH ? AS live", (read_only(records / SIGN_INS),))
            with store:
                for step in ENDED_SIGN_INS:
                    store.execute(step)
            return people, people.keys() <= {row[0] for row in store.execute("SELECT id FROM live.learners")}
        except sqlite3.Error:
            with store:                         # Any of them may have been used since.
                store.execute(f"DELETE FROM invites WHERE {UNUSED}")  # noqa: S608 - fixed words
            return people, False


def repeat_endings(copy: Path, records: Path) -> tuple[int, int, list[str], bool]:
    """Suspensions, graduations and earlier last days, and sources that are no longer in use.

    Whoever was let in again since then waits for the operator, and a source for a director. Returns how
    many of both, the accounts that were let in and shut out since, and whether the records know everyone
    and everything that is in use in the copy.
    """
    try:
        with closing(sqlite3.connect(read_only(records / COMMON_DATABASE_FILENAME), uri=True)) as db:
            now = {account: rest for account, *rest in db.execute("SELECT resident_id, status, access_ends_at FROM site_residents")}
            closed = [row[0] for row in db.execute("SELECT id FROM sites WHERE status = 'suspended'")]
            sources = dict(db.execute("SELECT id, status FROM knowledge_documents"))
    except sqlite3.Error:
        now, closed, sources = {}, [], {}
    changed = 0
    with closing(connect(copy / COMMON_DATABASE_FILENAME)) as common, transaction(common):
        known = {row[0] for row in common.execute("SELECT id FROM knowledge_documents WHERE status = 'active'")} <= sources.keys()
        held = common.executemany(
            "UPDATE knowledge_documents SET status = 'held', updated_at = ?, revision = revision + 1 WHERE id = ? AND status = 'active'",
            [(utc_now(), document) for document, status in sources.items() if status != "active"]).rowcount
        for site in closed:
            changed += common.execute("UPDATE sites SET status = 'suspended' WHERE id = ? AND status = 'active'", (site,)).rowcount
        enrolled = common.execute("SELECT resident_id, status, access_ends_at FROM site_residents").fetchall()
        for account, status, ends in enrolled:
            if account not in now:
                known = known and status != "active"
                continue
            newer = (max(status, now[account][0], key=STRICTER.index), min(filter(None, (ends, now[account][1])), default=None))
            if newer != (status, ends):
                common.execute("UPDATE site_residents SET status = ?, access_ends_at = ? WHERE resident_id = ?", (*newer, account))
                changed += 1
    ended = {account for account, (status, _) in now.items() if status != "active"}
    return changed, held, sorted(ended - {account for account, *_ in enrolled}), known


def main(records: str, made: str) -> None:
    copy, live = get_settings().resolve_data_dir(), Path(records)
    deletions = repeat_deletions(copy, live, made) + repeat_removals(copy, live)  # Before the rest, which asks what the records know.
    people, sign_ins_known = repeat_sign_ins(copy, live)
    endings, holds, shut_out, known = repeat_endings(copy, live)
    known = known and sign_ins_known and (not people or deletions_known(live, made))
    print(json.dumps({"deletions": deletions, "endings": endings, "holds": holds, "known": known,
                      "shut_out": sorted(people[account] for account in shut_out if account in people)}))


if __name__ == "__main__":
    main(*sys.argv[1:])
