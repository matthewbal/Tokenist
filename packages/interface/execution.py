"""Shared deterministic execution boundary for both transports."""

import sqlite3
from dataclasses import dataclass
from typing import Any

from spec.factors import InterfaceModel
from spec.operations import OperationCall, OperationResult

from .rendering import render


def record_exposure(connection: sqlite3.Connection, counts: dict[str, int]) -> None:
    """Accumulate one response's manipulation-check counters in the run's own database.

    Kept next to the event log rather than reported by the agent, per invariant 4: what the
    interface put in front of the model is a server-side fact.
    """
    for metric, value in sorted(counts.items()):
        if value:
            connection.execute(
                "INSERT INTO tokenist_exposure(metric,value) VALUES(?,?) "
                "ON CONFLICT(metric) DO UPDATE SET value=value+excluded.value", (metric, value))


@dataclass(frozen=True)
class Execution:
    calls: tuple[OperationCall, ...]
    results: tuple[OperationResult, ...]
    rendered: tuple[str, ...]


class Executor:
    """Invoke one declared operation, base or composite, against the engine.

    Composites are engine operations rather than replayed op sequences, so this no longer
    expands anything: it is one call, one event, one rendered response, whichever kind of tool
    the agent reached for.

    Argument validation lives at the engine boundary rather than here, so a malformed call
    is one rendered `invalid_argument` result with an event behind it, identically through
    both transports, instead of a transport-shaped exception that no event log records.
    """

    def __init__(self, model: InterfaceModel, engine: Any):
        self.model = model
        self.engine = engine
        self._operations = {operation.name: operation
                            for operation in (*model.operations, *model.composites)}
        self._composites = {composite.name for composite in model.composites}
        # 1.5f: F2's dose is reported per role, because avoiding a page walk and deciding where
        # stock goes are different treatments and only one of five surveyed servers returns totals.
        self._roles = {composite.name: composite.composite_role for composite in model.composites}

    def invoke(self, connection: sqlite3.Connection, name: str, arguments: dict[str, Any] | None = None) -> Execution:
        if name not in self._operations:
            raise ValueError(f"unknown operation: {name}")
        first_event = connection.execute("SELECT count(*) + 1 FROM tokenist_events").fetchone()[0]
        # An omitted operand and an explicit null are the same fact to every engine, and a
        # transport that fills unset arguments with null must not read as a different call.
        supplied = {key: value for key, value in (arguments or {}).items() if value is not None}
        call = OperationCall(operation=name, arguments=supplied)
        result = self.engine.apply_op(connection, call)
        # The call's own arguments go to the renderer so an error can name the offending value,
        # which is what the untuned practice the off pole is calibrated against ships (1.5b).
        text, exposure = render(result, self._operations[name], self.model, supplied)
        record_exposure(connection, exposure)
        role = self._roles.get(name, "")
        record_exposure(connection, {"invocations": 1,
                                     "f2_composite_invocations": int(name in self._composites),
                                     **({f"f2_{role}_invocations": 1} if role else {})})
        invocation_sequence = connection.execute("SELECT count(*) + 1 FROM tokenist_invocations").fetchone()[0]
        connection.execute(
            "INSERT INTO tokenist_invocations VALUES (?,?,?,?)",
            (invocation_sequence, name, first_event, first_event),
        )
        return Execution((call,), (result,), (text,))
