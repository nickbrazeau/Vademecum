"""The site-scoped database shared by resident workspaces."""

from __future__ import annotations

from pathlib import Path

from .connection import connect
from .migrate import apply_migrations

COMMON_DATABASE_FILENAME = "vademecum-common.sqlite3"
COMMON_ESTABLISHED = ".common-established"


def common_migrations_dir() -> Path:
    return Path(__file__).parent / "common_migrations"


def prepare_common_database(database_path: Path) -> list[str]:
    root = database_path.parent
    mark = root / COMMON_ESTABLISHED
    hosted = database_path.name == COMMON_DATABASE_FILENAME and (root / ".hosted-pilot").is_file()
    required = hosted and (mark.exists() or (root / "established").is_dir())
    connection = connect(database_path, existing=required)
    try:
        if required:
            connection.execute("SELECT 1 FROM sites LIMIT 1").fetchone()
        applied = apply_migrations(connection, common_migrations_dir())
        if not connection.execute("PRAGMA user_version").fetchone()[0]:
            # A file from before 0011 is written anew once, so that it holds only what its rows hold and a removal is complete.
            # The mark comes last, so a start that was cut off does it again.
            connection.execute("VACUUM")
            connection.execute("PRAGMA user_version = 1")
        if hosted and not mark.exists():
            mark.touch(mode=0o600)
        return applied
    finally:
        connection.close()
