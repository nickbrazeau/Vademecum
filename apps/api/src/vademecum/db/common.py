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
        return apply_migrations(connection, common_migrations_dir())
    finally:
        connection.close()
