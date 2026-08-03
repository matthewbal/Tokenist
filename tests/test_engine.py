from packages.core.engine import BaseEngine
from packages.core.events import read_events
from packages.core.store import connect, initialize_schema
from spec.operations import OperationCall, OperationResult


def test_engine_rolls_back_failure_and_logs_stable_result():
    db = connect()
    initialize_schema(db, "CREATE TABLE values_(value INTEGER);")

    def broken(connection, arguments):
        connection.execute("INSERT INTO values_ VALUES (1)")
        connection.execute("INSERT INTO missing VALUES (1)")
        return OperationResult.success(mutated=True)

    result = BaseEngine({"break_it": broken}, "2024-01-01T00:00:00Z").apply_op(
        db, OperationCall(operation="break_it")
    )
    assert result.error.code == "store_transaction_failed"
    assert db.execute("SELECT count(*) FROM values_").fetchone()[0] == 0
    assert read_events(db)[0].result == result
