import pytest

from packages.analysis.design_matrix import ALL_OFF
from packages.core.pagination import CursorCodec, InvalidCursor, paginate
from packages.core.store import connect
from packages.harness.registry import SUITES, engine_for
from packages.interface.construction import build_interface
from packages.interface.rendering import extract_facts, render
from spec.operations import OperationCall


def test_cursor_round_trip_and_pages():
    codec = CursorCodec(b"seed-derived-key", context="orders")
    first = paginate(list(range(5)), 2, codec, query={"status": "open"})
    second = paginate(list(range(5)), 2, codec, cursor=first.next_cursor, query={"status": "open"})
    third = paginate(list(range(5)), 2, codec, cursor=second.next_cursor, query={"status": "open"})
    assert (first.items, second.items, third.items) == ([0, 1], [2, 3], [4])
    assert third.next_cursor is None


def test_cursor_is_opaque_tamper_evident_and_query_bound():
    codec = CursorCodec(b"key", context="tickets")
    cursor = codec.encode(4, {"status": "open"})
    assert "4" not in cursor
    with pytest.raises(InvalidCursor):
        codec.decode(cursor, {"status": "closed"})
    with pytest.raises(InvalidCursor):
        codec.decode(cursor[:-1] + ("A" if cursor[-1] != "A" else "B"), {"status": "open"})


def test_every_list_operation_returns_a_total_in_the_untreated_cell():
    """1.5f: whether the off pole returns totals is recorded per suite, because it is a divergence.

    Only one of five surveyed MCP servers returns a total with a page. Ours all do, justified by
    the products the suites imitate and by GitHub, and that is a declared divergence rather than
    the sample median (1.5h, and the "Divergences from surveyed practice" section in each suite
    doc). It matters to F2 and F3: a total the caller already has is a total an aggregator does
    not have to walk pages for, so a composite's measured saving is smaller here than it would be
    against the median server.
    """
    # What a paginated operation that reads a parent record needs before it will page at all.
    parents = {("customer_support", "list_orders"): ("customer_id", "SELECT id FROM customers LIMIT 1"),
               ("customer_support", "search_kb"): ("query", None),
               ("incident_alerting", "get_schedule"): ("team_id", "SELECT id FROM teams LIMIT 1")}
    recorded = {}
    for name, suite in sorted(SUITES.items()):
        db = connect(":memory:")
        suite.generate(db, 0)
        apply_op = engine_for(suite, 0).apply_op
        model = build_interface(suite.surface, ALL_OFF)
        # Every paginated operation, which is every operation that takes a cursor. Support pages
        # on `limit` and the other two on `page_size`, so the cursor is what identifies them.
        listing = [item for item in suite.surface.operations
                   if "cursor" in (item.input_schema.get("properties") or {})]
        assert listing, name
        for operation in listing:
            size = "limit" if "limit" in operation.input_schema["properties"] else "page_size"
            arguments = {size: 2}
            parent = parents.get((name, operation.name))
            if parent:
                operand, query = parent
                arguments[operand] = db.execute(query).fetchone()[0] if query else "refund"
            result = apply_op(db, OperationCall(operation=operation.name, arguments=arguments))
            assert result.ok, (name, operation.name, result.error)
            assert isinstance(result.data.get("total_count"), int), (name, operation.name)
            # And the untreated rendering keeps it, so this is a fact about the cell rather than
            # about the engine: a total dropped by the off pole would make F1 a capability change.
            facts = extract_facts(render(result, operation, model)[0])
            assert "total_count" in str(facts), (name, operation.name)
        recorded[name] = sorted(item.name for item in listing)
    assert recorded == {
        "customer_support": ["list_orders", "search_kb", "search_tickets"],
        "incident_alerting": ["get_schedule", "list_alerts", "list_incidents"],
        "inventory_ops": ["get_stock", "list_orders", "list_suppliers", "list_transfers"],
    }
