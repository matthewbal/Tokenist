"""F4: the error names the constraint that stopped it, and never the resolution.

Two repairs meet in these tests.

1.2: the on pole was computing resolutions. An error that named the eligible refund method, the
operator actually on call, or the warehouses that would fit is an oracle beyond the guideline,
and it was written with the checkers in hand. Every detail an engine emits now carries a class in
`spec/errors.py`, and prescriptions never render in any cell.

1.5b: the off pole was below practice. Four of five surveyed MCP servers name the offending field
and value in their ordinary error path, so a bare code plus message made most of the measured F4
dose a strawman. The off pole now carries code, message, field, and the offending value, and F4's
dose is what the on pole adds on top of that.
"""

import pytest

from packages.analysis.design_matrix import ALL_OFF, ALL_ON
from packages.core.store import connect
from packages.harness.registry import SUITES, engine_for
from packages.interface.construction import build_interface
from packages.interface.rendering import extract_facts, parse_rendered, render
from spec.errors import DIAGNOSIS, KINDS, OFF_POLE_KEYS, PRESCRIPTION, UnknownErrorKind, classify, kind_of
from spec.operations import OperationCall, OperationError

SEED = 0


def _fixture(name):
    suite = SUITES[name]
    db = connect(":memory:")
    suite.generate(db, SEED)
    operations = {item.name: item for item in (*suite.surface.operations, *suite.surface.composites)}
    return suite, db, engine_for(suite, SEED).apply_op, operations


def _both(suite, operations, result, name, arguments=None):
    on = render(result, operations[name], build_interface(suite.surface, ALL_ON), arguments)
    off = render(result, operations[name], build_interface(suite.surface, ALL_OFF), arguments)
    return on, off


def _error_of(rendered):
    document = parse_rendered(rendered)
    body = document.get("result", document) if isinstance(document, dict) else document
    return body["error"]


def test_the_classification_is_total_and_the_two_classes_are_disjoint():
    assert not DIAGNOSIS & set(PRESCRIPTION)
    assert classify("free_units") == "diagnosis" and classify("eligible_method") == "prescription"
    assert classify("results") == "payload"
    with pytest.raises(ValueError):
        OperationError(code="x", message="y", details={"invented_oracle": 1})


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_every_declared_code_has_a_kind_from_the_closed_set(suite_name):
    """1.5b: a closed kind set, so an agent can branch without knowing the suite."""
    surface = SUITES[suite_name].surface
    declared = {spec.error.code for spec in surface.error_taxonomy}
    declared |= {code for operation in (*surface.operations, *surface.composites) for code in operation.errors}
    for code in sorted(declared):
        assert kind_of(code) in KINDS
    assert 4 <= len(KINDS) <= 9, "the kind set is closed and sized like surveyed practice"
    with pytest.raises(UnknownErrorKind):
        kind_of("some_new_code")


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_alternatives_name_operations_and_never_operand_values(suite_name):
    """1.5b's machine-usable field is an operation, and only an operation.

    The taxonomy was using `alternatives` to carry the refund method that would have worked,
    which smuggled the deciding answer past the details classification in a field the survey
    attests for something else entirely.
    """
    surface = SUITES[suite_name].surface
    names = {operation.name for operation in (*surface.operations, *surface.composites)}
    for spec in surface.error_taxonomy:
        for alternative in spec.error.alternatives:
            assert alternative in names, f"{suite_name}.{spec.error.code}: {alternative!r} is not an operation"


def test_a_refused_refund_names_the_windows_and_not_the_method_that_would_work():
    suite, db, apply_op, operations = _fixture("customer_support")
    refusals = []
    pairs = db.execute("SELECT t.id ticket_id,l.id line_id FROM tickets t JOIN orders o ON o.customer_id=t.customer_id "
                       "JOIN order_lines l ON l.order_id=o.id WHERE t.status!='closed' ORDER BY t.id,l.id LIMIT 40").fetchall()
    for row in pairs:
        for method in ("original", "store_credit"):
            arguments = {"ticket_id": row["ticket_id"], "order_line_id": row["line_id"], "qty": 1, "method": method}
            result = apply_op(db, OperationCall(operation="issue_refund", arguments=arguments))
            if not result.ok and result.error.code == "method_not_allowed":
                refusals.append((result, arguments))
    assert refusals, "no seeded line refuses a method, so F4 has nothing to vary on this code"
    result, arguments = refusals[0]
    (on, on_exposure), (off, off_exposure) = _both(suite, operations, result, "issue_refund", arguments)
    error = _error_of(on)
    # The on pole states the constraint: the age, both windows, and the enumerated valid values.
    assert error["days_since_delivery"] is not None
    assert error["original_window_days"] and error["store_credit_window_days"]
    assert set(error.get("valid_values", ())) == {"original", "store_credit"}
    # And never the resolution, in either pole.
    assert "eligible_method" not in error and "policy_article_id" not in error
    assert "eligible_method" not in on and "eligible_method" not in off
    # The off pole is the surveyed untuned path: the offending field and its value, nothing more.
    bare = _error_of(off)
    assert set(bare) <= set(OFF_POLE_KEYS) and bare["field"] == "method"
    assert bare["offending_value"] == arguments["method"]
    assert on_exposure["f4_actionable_error_bytes"] > 0 == off_exposure["f4_actionable_error_bytes"]
    assert extract_facts(on) == extract_facts(off)


def test_a_misrouted_page_names_the_required_channel_and_not_the_operator_to_use():
    suite, db, apply_op, operations = _fixture("incident_alerting")
    alert = db.execute("SELECT a.id,s.team_id FROM alerts a JOIN services s ON s.id=a.service_id "
                       "WHERE a.status='firing' ORDER BY a.id LIMIT 1").fetchone()
    oncall = apply_op(db, OperationCall(operation="get_oncall", arguments={"team_id": alert["team_id"]}))
    # Neither the on-call nor the lead, so the call is genuinely misrouted rather than an
    # escalation step that has not aged into eligibility yet.
    stranger = db.execute(
        "SELECT id FROM operators WHERE id!=? AND id!=(SELECT lead_operator_id FROM teams WHERE id=?) "
        "ORDER BY id LIMIT 1", (oncall.data["id"], alert["team_id"])).fetchone()[0]
    arguments = {"operator_id": stranger, "channel": "page", "alert_id": alert["id"]}
    result = apply_op(db, OperationCall(operation="notify", arguments=arguments))
    assert not result.ok
    (on, on_exposure), (off, off_exposure) = _both(suite, operations, result, "notify", arguments)
    # Whichever code fired, the roster stays the agent's problem: no cell resolves the identity.
    assert oncall.data["id"] not in on and oncall.data["id"] not in off
    error = _error_of(on)
    assert error["field"] in ("operator_id", "channel")
    assert "actual_oncall" not in error and "team_lead_id" not in error
    assert on_exposure["f4_actionable_error_bytes"] > 0 and off_exposure["f4_actionable_error_bytes"] == 0
    assert set(_error_of(off)) <= set(OFF_POLE_KEYS)
    assert extract_facts(on) == extract_facts(off)


def test_a_refused_allocation_names_what_is_short_and_not_where_it_would_fit():
    suite, db, apply_op, operations = _fixture("inventory_ops")
    orders = [row[0] for row in db.execute("SELECT id FROM orders WHERE status='pending' ORDER BY id LIMIT 30")]
    warehouses = [row[0] for row in db.execute("SELECT id FROM warehouses ORDER BY id")]
    found = None
    for order_id in orders:
        for warehouse_id in warehouses:
            arguments = {"order_id": order_id, "warehouse_id": warehouse_id}
            result = apply_op(db, OperationCall(operation="allocate_order", arguments=arguments))
            if not result.ok and result.error.code == "insufficient_unreserved_stock":
                found = (result, arguments)
                break
        if found:
            break
    assert found, "no seeded order and warehouse pair is short of stock"
    result, arguments = found
    (on, _), (off, _) = _both(suite, operations, result, "allocate_order", arguments)
    error = _error_of(on)
    # The diagnosis is which lines are short. Capacity is not part of it: an allocation reserves
    # stock that is already standing in the building, so it consumes no storage volume (2.6).
    assert error["short_product_ids"]
    assert "capacity_units" not in error and "committed_units" not in error
    # The feasible-warehouse set is a computation no surveyed system ships inside an error.
    assert "warehouses_with_room" not in error and "warehouses_with_room" not in on
    assert "short_product_ids" not in off
    assert _error_of(off)["offending_value"] == arguments["warehouse_id"]
    assert extract_facts(on) == extract_facts(off)


def test_a_transfer_that_will_not_fit_says_how_much_room_is_left_not_how_much_to_send():
    suite, db, apply_op, operations = _fixture("inventory_ops")
    row = db.execute("SELECT s.warehouse_id,s.product_id,s.qty_on_hand-s.qty_reserved available FROM stock s "
                     "WHERE available>0 ORDER BY available DESC LIMIT 1").fetchone()
    destination = db.execute("SELECT id FROM warehouses WHERE id!=? ORDER BY capacity_units LIMIT 1",
                             (row["warehouse_id"],)).fetchone()[0]
    arguments = {"from_warehouse": row["warehouse_id"], "to_warehouse": destination,
                 "product_id": row["product_id"], "qty": row["available"]}
    result = apply_op(db, OperationCall(operation="create_transfer", arguments=arguments))
    assert not result.ok and result.error.code in ("capacity_exceeded", "insufficient_unreserved_stock")
    (on, _), (off, _) = _both(suite, operations, result, "create_transfer", arguments)
    error = _error_of(on)
    if result.error.code == "capacity_exceeded":
        assert error["free_units"] >= 0 and "max_qty_that_fits" not in error
    assert set(_error_of(off)) <= set(OFF_POLE_KEYS)
    assert extract_facts(on) == extract_facts(off)


def test_bulk_row_payloads_stay_out_of_the_error():
    """A partial batch failure's rows belong to the result and its summary, not to F4's dose."""
    suite, db, apply_op, operations = _fixture("inventory_ops")
    live = db.execute("SELECT s.warehouse_id,s.product_id FROM stock s JOIN products p ON p.id=s.product_id "
                      "WHERE p.discontinued=0 ORDER BY s.warehouse_id,s.product_id LIMIT 1").fetchone()
    items = [{"warehouse_id": live["warehouse_id"], "product_id": live["product_id"], "delta": 5},
             {"warehouse_id": live["warehouse_id"], "product_id": "no_such_product", "delta": 5}]
    result = apply_op(db, OperationCall(operation="batch_update_stock", arguments={"items": items}))
    (on, _), _ = _both(suite, operations, result, "batch_update_stock", {"items": items})
    error = _error_of(on)
    assert "results" not in error and error["failed"] == 1 and error["succeeded"] == 1


def test_no_rendered_error_in_any_cell_carries_a_prescription():
    """The sweep behind the four cases above: every failure branch the suites can reach.

    1.2's acceptance is that the engines emit no unclassified detail and no cell renders a
    prescription. The classification is enforced at construction; this is the rendering half.
    """
    for name in sorted(SUITES):
        suite, db, apply_op, operations = _fixture(name)
        probes = _PROBES[name](db)
        rendered = 0
        for operation_name, arguments in probes:
            result = apply_op(db, OperationCall(operation=operation_name, arguments=arguments))
            if result.ok:
                continue
            rendered += 1
            for cell in (ALL_ON, ALL_OFF):
                text = render(result, operations[operation_name], build_interface(suite.surface, cell), arguments)[0]
                error = _error_of(text)
                leaked = set(error) & set(PRESCRIPTION)
                assert not leaked, f"{name}.{operation_name} rendered prescriptions {sorted(leaked)} in {cell.cell_id}"
        assert rendered >= 4, f"{name}: only {rendered} failure branches probed"
        db.close()


def _support_probes(db):
    ticket = db.execute("SELECT id FROM tickets WHERE status!='closed' ORDER BY id LIMIT 1").fetchone()[0]
    closed = db.execute("SELECT id FROM tickets WHERE status='closed' ORDER BY id LIMIT 1").fetchone()[0]
    line = db.execute("SELECT id FROM order_lines ORDER BY id LIMIT 1").fetchone()[0]
    return (("get_ticket", {"ticket_id": 10 ** 6}),
            ("add_note", {"ticket_id": closed, "body": "x"}),
            ("update_ticket", {"ticket_id": ticket, "status": "nonsense"}),
            ("issue_refund", {"ticket_id": ticket, "order_line_id": line, "qty": 999, "method": "original"}),
            ("issue_refund", {"ticket_id": ticket, "order_line_id": line, "qty": 1, "method": "store_credit"}),
            ("issue_refund", {"ticket_id": ticket, "order_line_id": 61, "qty": 1, "method": "original"}),
            ("search_tickets", {"cursor": "bogus"}))


def _alerting_probes(db):
    alert = db.execute("SELECT id FROM alerts WHERE status='firing' ORDER BY id LIMIT 1").fetchone()[0]
    resolved = db.execute("SELECT id FROM alerts WHERE status='resolved' ORDER BY id LIMIT 1").fetchone()
    operator = db.execute("SELECT id FROM operators ORDER BY id LIMIT 1").fetchone()[0]
    return (("get_alert", {"alert_id": "no-such-alert"}),
            ("get_team", {"team_id": "no-such-team"}),
            ("notify", {"operator_id": operator, "channel": "email", "alert_id": alert}),
            ("notify", {"operator_id": "no-such-operator", "channel": "page", "alert_id": alert}),
            ("notify", {"operator_id": operator, "channel": "page", "alert_id": resolved[0] if resolved else alert}),
            # Found by property since 2.5: the dependency alert whose upstream outage is already
            # covered, and an uncovered firing sev1, neither of which has a fixed id any more.
            ("create_incident", {"alert_id": db.execute(
                "SELECT a.id FROM alerts a JOIN services s ON s.id=a.service_id "
                "WHERE s.depends_on IS NOT NULL AND a.status='firing' "
                "AND a.id NOT IN (SELECT alert_id FROM incident_alerts) ORDER BY a.id LIMIT 1").fetchone()[0]}),
            ("create_incident", {"alert_id": db.execute(
                "SELECT id FROM alerts WHERE severity='sev1' AND status='firing' "
                "AND id NOT IN (SELECT alert_id FROM incident_alerts) "
                "AND service_id IN (SELECT id FROM services WHERE depends_on IS NULL) "
                "ORDER BY id LIMIT 1").fetchone()[0]}),
            ("update_incident", {"incident_id": "no-such-incident"}),
            ("list_alerts", {"cursor": "bogus"}))


def _inventory_probes(db):
    """Every probe by property, because since 2.5 no order, product, or site has a fixed role."""
    order = db.execute("SELECT id FROM orders WHERE status='pending' ORDER BY id LIMIT 1").fetchone()[0]
    warehouse = db.execute("SELECT id FROM warehouses ORDER BY id LIMIT 1").fetchone()[0]
    blocked = db.execute("SELECT l.order_id FROM order_lines l JOIN products p ON p.id=l.product_id "
                         "JOIN orders o ON o.id=l.order_id WHERE p.discontinued=1 AND o.status='pending' "
                         "ORDER BY l.order_id LIMIT 1").fetchone()[0]
    allocated = db.execute("SELECT order_id FROM allocations ORDER BY order_id LIMIT 1").fetchone()[0]
    stocked = db.execute("SELECT product_id FROM stock WHERE warehouse_id=? ORDER BY product_id LIMIT 1",
                         (warehouse,)).fetchone()[0]
    supplier = db.execute("SELECT supplier_id FROM supplier_products WHERE product_id=? "
                          "ORDER BY supplier_id LIMIT 1", (stocked,)).fetchone()
    retired = db.execute("SELECT id FROM products WHERE discontinued=1 ORDER BY id LIMIT 1").fetchone()[0]
    return (("get_order", {"order_id": "no-such-order"}),
            ("allocate_order", {"order_id": blocked, "warehouse_id": warehouse}),
            ("allocate_order", {"order_id": allocated, "warehouse_id": warehouse}),
            ("receive_transfer", {"transfer_id": "tr_seed_draft"}),
            ("create_transfer", {"from_warehouse": warehouse, "to_warehouse": warehouse,
                                 "product_id": stocked, "qty": 1}),
            ("create_purchase_order", {"supplier_id": supplier[0] if supplier else "sup_01",
                                       "product_id": stocked, "qty": 0}),
            ("batch_update_stock", {"items": [{"warehouse_id": warehouse, "product_id": retired, "delta": 1}]}),
            ("batch_allocate", {"items": [{"order_id": order, "warehouse_id": "no_such_warehouse"}]}),
            ("get_stock", {"cursor": "bogus"}))


_PROBES = {"customer_support": _support_probes, "incident_alerting": _alerting_probes,
           "inventory_ops": _inventory_probes}
