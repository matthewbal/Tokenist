import contextlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from spec.operations import OperationError

CORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS tokenist_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS tokenist_events (
    sequence INTEGER PRIMARY KEY,
    record TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokenist_invocations (
    sequence INTEGER PRIMARY KEY,
    operation TEXT NOT NULL,
    first_event_sequence INTEGER NOT NULL,
    last_event_sequence INTEGER NOT NULL
);
-- Manipulation checks. Without these a null cannot be told apart from a zero dose: Stage 1
-- could not state how many bytes F1 removed, whether a hint ever rendered, or whether any
-- agent called a composite. A factor whose exposure is near zero is untested, not null.
CREATE TABLE IF NOT EXISTS tokenist_exposure (
    metric TEXT PRIMARY KEY,
    value INTEGER NOT NULL
) WITHOUT ROWID;
"""


class StoreFailure(RuntimeError):
    def __init__(self, error: OperationError):
        super().__init__(error.message)
        self.error = error


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    connection = sqlite3.connect(path, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    return connection


def initialize_schema(
    connection: sqlite3.Connection,
    suite_schema: str = "",
    *,
    metadata: dict[str, str] | None = None,
) -> None:
    with transaction(connection):
        statement = ""
        for line in (CORE_SCHEMA + suite_schema).splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                connection.execute(statement)
                statement = ""
        if statement.strip():
            raise ValueError("schema contains an incomplete SQL statement")
        for key, value in sorted((metadata or {}).items()):
            connection.execute(
                "INSERT INTO tokenist_meta(key, value) VALUES (?, ?)", (key, value)
            )


@contextlib.contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Commit atomically and expose a stable structured error on SQLite failure."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except Exception:
        connection.rollback()
        raise
    else:
        connection.commit()


def run_transaction(connection: sqlite3.Connection, action: Any) -> Any:
    try:
        with transaction(connection):
            return action(connection)
    except sqlite3.Error as exc:
        raise StoreFailure(OperationError(
            code="store_transaction_failed",
            message="database transaction failed",
            details={"sqlite_error": exc.sqlite_errorname or type(exc).__name__},
        )) from exc


def _json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"$bytes": value.hex()}
    return value


def canonical_dump(connection: sqlite3.Connection) -> bytes:
    """Return canonical logical database content, independent of SQLite pages.

    `tokenist_exposure` is excluded on purpose. It counts how the interface presented a
    result, which varies by cell by design, so folding it into the snapshot would make two
    runs that reached identical state look like they did not.
    """
    objects = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' AND name <> 'tokenist_exposure' ORDER BY type, name"
    ).fetchall()
    document: dict[str, Any] = {"schema": [dict(row) for row in objects], "tables": {}}
    table_names = [row["name"] for row in objects if row["type"] == "table"]
    for name in table_names:
        quoted = name.replace('"', '""')
        columns = connection.execute(f'PRAGMA table_info("{quoted}")').fetchall()
        names = [column["name"] for column in columns]
        order = ", ".join(f'"{column.replace(chr(34), chr(34) * 2)}"' for column in names)
        rows = connection.execute(f'SELECT * FROM "{quoted}" ORDER BY {order}').fetchall()
        document["tables"][name] = [
            [_json_value(row[column]) for column in names] for row in rows
        ]
    return (json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def metadata(connection: sqlite3.Connection) -> dict[str, str]:
    return dict(connection.execute("SELECT key, value FROM tokenist_meta ORDER BY key"))
