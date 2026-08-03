import sqlite3
from collections.abc import Callable, Mapping
from typing import Protocol

from spec.operations import OperationCall, OperationError, OperationResult

from .events import EventRecord, append_event
from .validation import check_arguments

Handler = Callable[[sqlite3.Connection, dict], OperationResult]
Checker = Callable[[sqlite3.Connection], bool]


class Engine(Protocol):
    def apply_op(self, connection: sqlite3.Connection, call: OperationCall) -> OperationResult: ...


class BaseEngine:
    """Small deterministic dispatcher shared by all suite engines."""

    def __init__(
        self,
        handlers: Mapping[str, Handler],
        frozen_timestamp: str,
        checker: Checker | None = None,
        input_schemas: Mapping[str, dict] | None = None,
    ):
        self._handlers = dict(handlers)
        self._timestamp = frozen_timestamp
        self._checker = checker
        self._input_schemas = dict(input_schemas or {})

    def _rejection(self, call: OperationCall) -> OperationResult | None:
        """Reject a call the declared schema does not admit, naming the offending field.

        Handlers may not assume an operand is present and well typed unless the schema said
        so, and this is where that assumption is earned. It is deliberately the same check on
        both transports, so a malformed call reads the same way through either.
        """
        detail = check_arguments(self._input_schemas.get(call.operation, {}), call.arguments)
        if detail is None:
            return None
        field = detail.split(" ")[0].split("[")[0]
        return OperationResult.failure(OperationError(
            code="invalid_argument", message=detail, field=field,
            precondition="Every operand must be declared by the operation and carry its declared type."))

    def apply_op(self, connection: sqlite3.Connection, call: OperationCall) -> OperationResult:
        try:
            connection.execute("BEGIN IMMEDIATE")
            handler = self._handlers.get(call.operation)
            if handler is None:
                result = OperationResult.failure(OperationError(
                    code="unknown_operation", message=f"unknown operation: {call.operation}"
                ))
            elif (rejection := self._rejection(call)) is not None:
                result = rejection
            else:
                connection.execute("SAVEPOINT operation_handler")
                try:
                    result = handler(connection, call.arguments)
                except Exception:
                    connection.execute("ROLLBACK TO operation_handler")
                    connection.execute("RELEASE operation_handler")
                    raise
                if not result.ok and not result.mutated:
                    connection.execute("ROLLBACK TO operation_handler")
                connection.execute("RELEASE operation_handler")
            sequence = connection.execute("SELECT count(*) + 1 FROM tokenist_events").fetchone()[0]
            checker_passed = self._checker(connection) if self._checker and result.mutated else None
            append_event(connection, EventRecord(
                sequence=sequence, timestamp=self._timestamp, call=call, result=result,
                checker_passed=checker_passed,
            ))
            connection.commit()
            return result
        except sqlite3.Error as exc:
            connection.rollback()
            # SQLite failures are stable surface errors.  Their event is a new
            # transaction because the failed transaction cannot be committed.
            result = OperationResult.failure(OperationError(
                code="store_transaction_failed", message="database transaction failed",
                details={"sqlite_error": exc.sqlite_errorname or type(exc).__name__},
            ))
            connection.execute("BEGIN IMMEDIATE")
            try:
                sequence = connection.execute("SELECT count(*) + 1 FROM tokenist_events").fetchone()[0]
                append_event(connection, EventRecord(sequence=sequence, timestamp=self._timestamp,
                    call=call, result=result))
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            return result
        except Exception:
            # Programming and checker errors must remain visible to callers.
            connection.rollback()
            raise
