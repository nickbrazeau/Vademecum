"""What ended after a copy was made ends in the copy too, before it takes the place of the records (ADR 0047).

    python -m vademecum.recovery RECORDS MADE

``VADEMECUM_DATA_DIR`` is the unpacked copy. RECORDS is the folder it will replace, which is only
read, and MADE the time in the copy's own list. Prints how much was taken over, and whether the
records know everyone who could come in with this copy. No resident database is opened.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from .config import get_settings
from .db import COMMON_DATABASE_FILENAME, connect, transaction
from .storage.common import utc_now
from .tenancy import LEARNERS_DIRNAME, SharedStoreResolver, deleted_since

STRICTER = ("active", "suspended", "graduated")


def repeat_deletions(copy: Path, records: Path, made: str) -> int:
    """Someone who deleted everything and started again before the copy was made keeps the new records."""
    gone = deleted_since(records, made)
    for account, person in gone.items():
        shutil.rmtree(copy / LEARNERS_DIRNAME / account, ignore_errors=True)
        if person:
            with closing(connect(copy / COMMON_DATABASE_FILENAME)) as common:
                common.execute("UPDATE site_residents SET status = 'graduated' WHERE resident_id = ?", (account,))
            SharedStoreResolver(copy / "mcp" / "access.sqlite3").forget(account)
    return len(gone)


def repeat_endings(copy: Path, records: Path) -> tuple[int, int, bool]:
    """Suspensions, graduations and earlier last days, and sources that are no longer in use.

    Whoever was let in again since then waits for the operator, and a source for a director.
    """
    try:
        live = f"{(records / COMMON_DATABASE_FILENAME).resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(live, uri=True)) as db:
            now = {account: rest for account, *rest in db.execute("SELECT resident_id, status, access_ends_at FROM site_residents")}
            closed = [row[0] for row in db.execute("SELECT id FROM sites WHERE status = 'suspended'")]
            unused = [row[0] for row in db.execute("SELECT id FROM knowledge_documents WHERE status != 'active'")]
    except sqlite3.Error:
        now, closed, unused = {}, [], []
    changed, known = 0, True
    with closing(connect(copy / COMMON_DATABASE_FILENAME)) as common, transaction(common):
        held = common.executemany(
            "UPDATE knowledge_documents SET status = 'held', updated_at = ?, revision = revision + 1 WHERE id = ? AND status = 'active'",
            [(utc_now(), document) for document in unused]).rowcount
        for site in closed:
            changed += common.execute("UPDATE sites SET status = 'suspended' WHERE id = ? AND status = 'active'", (site,)).rowcount
        for account, status, ends in common.execute("SELECT resident_id, status, access_ends_at FROM site_residents").fetchall():
            if account not in now:
                known = known and status != "active"
                continue
            newer = (max(status, now[account][0], key=STRICTER.index), min(filter(None, (ends, now[account][1])), default=None))
            if newer != (status, ends):
                common.execute("UPDATE site_residents SET status = ?, access_ends_at = ? WHERE resident_id = ?", (*newer, account))
                changed += 1
    return changed, held, known


def main(records: str, made: str) -> None:
    copy = get_settings().resolve_data_dir()
    deletions = repeat_deletions(copy, Path(records), made)
    endings, holds, known = repeat_endings(copy, Path(records))
    print(json.dumps({"deletions": deletions, "endings": endings, "holds": holds, "known": known}))


if __name__ == "__main__":
    main(*sys.argv[1:])
