import sqlite3

import pytest

from packages.core.store import StoreFailure, canonical_dump, connect, initialize_schema, run_transaction, transaction

SCHEMA = "CREATE TABLE widgets(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);"


def make_db(order):
    db = connect()
    initialize_schema(db, SCHEMA, metadata={"generator_version": "test-1", "seed": "4"})
    with transaction(db):
        db.executemany("INSERT INTO widgets(id, name) VALUES (?, ?)", order)
    return db


def test_canonical_dump_ignores_insertion_order():
    left = make_db([(2, "beta"), (1, "alpha")])
    right = make_db([(1, "alpha"), (2, "beta")])
    assert canonical_dump(left) == canonical_dump(right)


def test_transaction_rolls_back_and_wraps_sqlite_error():
    db = make_db([(1, "alpha")])

    def duplicate(connection):
        connection.execute("INSERT INTO widgets(id, name) VALUES (2, 'temporary')")
        connection.execute("INSERT INTO widgets(id, name) VALUES (3, 'alpha')")

    with pytest.raises(StoreFailure) as caught:
        run_transaction(db, duplicate)
    assert caught.value.error.code == "store_transaction_failed"
    assert caught.value.error.details["sqlite_error"] == "SQLITE_CONSTRAINT_UNIQUE"
    assert db.execute("SELECT count(*) FROM widgets").fetchone()[0] == 1
