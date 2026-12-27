"""The site-scoped database shared by resident workspaces."""

from __future__ import annotations

from pathlib import Path

from .connection import connect
from .migrate import apply_migrations

COMMON_DATABASE_FILENAME = "vademecum-common.sqlite3"


def common_migrations_dir() -> Path:
    return Path(__file__).parent / "common_migrations"


def prepare_common_database(database_path: Path) -> list[str]:
    connection = connect(database_path)
    try:
        applied = apply_migrations(connection, common_migrations_dir())
        if not connection.execute("PRAGMA user_version").fetchone()[0]:
            # A file from before 0011 is written anew once, so that it holds only what its rows hold and a removal is complete.
            # The mark comes last, so a start that was cut off does it again.
            connection.execute("VACUUM")
            connection.execute("PRAGMA user_version = 1")
        return applied
    finally:
        connection.close()
