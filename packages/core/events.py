import json
import sqlite3
from typing import Any

from pydantic import Field

from spec.common import ContractModel
from spec.operations import OperationCall, OperationResult


class EventRecord(ContractModel):
    sequence: int = Field(ge=1)
    timestamp: str
    call: OperationCall
    result: OperationResult
    checker_passed: bool | None = None


def append_event(connection: sqlite3.Connection, event: EventRecord) -> None:
    connection.execute(
        "INSERT INTO tokenist_events(sequence, record) VALUES (?, ?)",
        (event.sequence, event.model_dump_json()),
    )


def read_events(connection: sqlite3.Connection) -> list[EventRecord]:
    rows = connection.execute("SELECT record FROM tokenist_events ORDER BY sequence")
    return [EventRecord.model_validate(json.loads(row[0])) for row in rows]
