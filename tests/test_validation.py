"""The engine boundary must reject what the declaration does not admit.

`batch_update_stock` read its per-item delta as `item.get("delta", 0)`, so an item naming
`qty` instead applied nothing and still reported OK. Four Stage 1 templates were unwinnable
because of it, and the failure was invisible: the agent's answer faithfully repeated what the
interface told it, and the state checker charged the agent. These tests fix the class, not the
instance, so every mutating operation on every suite is proved to refuse a field it never
declared rather than quietly discarding it.
"""

import sqlite3

import pytest

from packages.core.determinism import frozen_utc_timestamp
from packages.core.store import connect
from packages.core.validation import check_arguments
from packages.harness.registry import SUITES
from spec.operations import OperationCall


def _mutating(surface):
    return [operation for operation in surface.operations if operation.mutating]


def _suite_state(connection):
    """Everything the suite owns, excluding the harness's own append-only logs.

    A rejected call still records its event, which is the point: the refusal is observable.
    What must not move is the world the checkers read.
    """
    names = [row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'tokenist_%' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    return {name: connection.execute(f'SELECT * FROM "{name}"').fetchall() for name in names}


def _plausible(schema):
    """The smallest argument set the schema calls required, typed as declared."""
    properties = schema.get("properties", {})
    filler = {"string": "x", "integer": 1, "number": 1.0, "boolean": True, "array": [], "object": {}}
    supplied = {}
    for name in schema.get("required", ()):
        declaration = properties.get(name, {})
        if declaration.get("enum"):
            supplied[name] = declaration["enum"][0]
            continue
        names = declaration.get("type", "string")
        names = names if isinstance(names, list) else [names]
        kind = next((item for item in names if item != "null"), "string")
        if kind == "array" and isinstance(declaration.get("items"), dict):
            supplied[name] = [_plausible(declaration["items"])]
        else:
            supplied[name] = filler[kind]
    return supplied


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_every_mutating_operation_refuses_an_operand_it_never_declared(suite_name):
    suite = SUITES[suite_name]
    engine = suite.engine(frozen_utc_timestamp(0).isoformat())
    for operation in _mutating(suite.surface):
        db = connect(":memory:")
        try:
            suite.generate(db, 0)
            before = _suite_state(db)
            arguments = _plausible(operation.input_schema) | {"totally_made_up": "value"}
            result = engine.apply_op(db, OperationCall(operation=operation.name, arguments=arguments))
            assert not result.ok, f"{operation.name} accepted an undeclared operand"
            assert result.error.code == "invalid_argument", f"{operation.name}: {result.error.code}"
            assert "totally_made_up" in result.error.message
            assert _suite_state(db) == before, f"{operation.name} mutated on a rejected call"
        finally:
            db.close()


def test_a_batch_item_naming_the_wrong_field_fails_instead_of_applying_nothing():
    """The exact silently-ignored-operand trace, replayed: `qty` where the declaration says `delta`."""
    suite = SUITES["inventory_ops"]
    engine = suite.engine(frozen_utc_timestamp(0).isoformat())
    db = connect(":memory:")
    try:
        suite.generate(db, 0)
        warehouse, product = db.execute("SELECT warehouse_id,product_id FROM stock ORDER BY warehouse_id,product_id LIMIT 1").fetchone()
        before = _suite_state(db)
        result = engine.apply_op(db, OperationCall(operation="batch_update_stock", arguments={
            "items": [{"warehouse_id": warehouse, "product_id": product, "qty": 5}]}))
        assert not result.ok and result.error.code == "invalid_argument"
        assert "delta" in result.error.message and "qty" in result.error.message
        assert _suite_state(db) == before
    finally:
        db.close()


def test_the_validator_names_the_field_at_fault_at_every_depth():
    schema = {"type": "object", "additionalProperties": False, "required": ["items"],
              "properties": {"items": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False, "required": ["a"],
                  "properties": {"a": {"type": "integer"}, "b": {"enum": ["x"]}}}}}}
    assert check_arguments(schema, {"items": [{"a": 1}]}) is None
    assert "items" in check_arguments(schema, {})
    assert "items[0].a" in check_arguments(schema, {"items": [{"b": "x"}]})
    assert "items[0].a" in check_arguments(schema, {"items": [{"a": "one"}]})
    assert "items[0].b" in check_arguments(schema, {"items": [{"a": 1, "b": "z"}]})
    assert "nope" in check_arguments(schema, {"items": [], "nope": 1})


def test_the_rejection_reads_the_same_through_both_transports(tmp_path, monkeypatch):
    """A rejected call must be one operation result, not a transport-shaped exception."""
    import asyncio

    from typer.testing import CliRunner

    from packages.interface.cli import create_app
    from packages.interface.construction import build_interface
    from packages.interface.mcp import create_server
    from packages.suites.inventory_ops import SURFACE, InventoryOpsEngine, generate
    from spec.factors import FactorVector

    databases = {}
    for name in ("cli", "mcp"):
        path = tmp_path / f"{name}.sqlite"
        connection = sqlite3.connect(path, isolation_level=None)
        connection.row_factory = sqlite3.Row
        generate(connection, 9)
        connection.close()
        databases[name] = path
    model = build_interface(SURFACE, FactorVector())
    engine = InventoryOpsEngine(frozen_utc_timestamp(9).isoformat())
    payload = '[{"warehouse_id": "wh_01", "product_id": "prod_001", "qty": 5}]'
    monkeypatch.setenv("TOKENIST_DB", str(databases["cli"]))
    result = CliRunner().invoke(create_app(model, engine), ["batch_update_stock", "--items", payload])
    assert result.exit_code == 0 and "invalid_argument" in result.stdout
    monkeypatch.setenv("TOKENIST_DB", str(databases["mcp"]))
    server = create_server(model, engine)
    rendered = asyncio.run(server._tool_manager.call_tool("batch_update_stock", {"items": [
        {"warehouse_id": "wh_01", "product_id": "prod_001", "qty": 5}]}))
    assert "invalid_argument" in str(rendered)
    a, b = (sqlite3.connect(databases[name]) for name in ("cli", "mcp"))
    a.row_factory = b.row_factory = sqlite3.Row
    assert list(a.execute("select record from tokenist_events order by sequence")) == \
           list(b.execute("select record from tokenist_events order by sequence"))
