"""F2 parity: a composite states no fact and reaches no state base operations cannot.

The old composites were op-sequence recipes, so the parity claim was trivial and so was the
treatment. These do real work between their steps, which makes the claim worth proving: for
every composite, a base-op sequence is replayed on a clone of the same database and the facts
and the final state are compared. The rule enforced is "no new reachable state and no new
facts", not "no computation", which is the over-strict reading that produced the macros.
"""

import sqlite3

import pytest

from packages.analysis.design_matrix import ALL_OFF, ALL_ON
from packages.core.store import connect
from packages.harness.registry import SUITES, engine_for
from packages.interface.construction import build_interface, capability_operations
from packages.interface.declaration import tool_names
from spec.operations import OperationCall

SEEDS = (0, 7)


def _clone(connection):
    clone = sqlite3.connect(":memory:", isolation_level=None)
    clone.row_factory = sqlite3.Row
    connection.backup(clone)
    return clone


def _domain_state(connection):
    """Every suite table, without the harness's own log.

    The event log necessarily differs: one composite call and the base sequence it matches are
    not the same calls, which is the whole point. What must not differ is the state they leave.
    """
    tables = [row[0] for row in connection.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' "
        "AND name NOT LIKE 'tokenist_%' ORDER BY name")]
    return {name: [tuple(row) for row in connection.execute(f'SELECT * FROM "{name}"')] for name in tables}


@pytest.fixture(params=SEEDS)
def seed(request):
    return request.param


def _suite(name, seed):
    suite = SUITES[name]
    db = connect(":memory:")
    suite.generate(db, seed)
    return suite, db, engine_for(suite, seed).apply_op


def _call(apply_op, db, name, **arguments):
    # Unset operands are omitted, as both transports omit them: an explicit null is a type
    # violation at the engine boundary, not an absent argument.
    return apply_op(db, OperationCall(operation=name, arguments={key: value for key, value in arguments.items() if value is not None}))


def test_composites_are_exposed_only_by_aggregation_and_add_no_capability():
    for name, suite in SUITES.items():
        off, on = build_interface(suite.surface, ALL_OFF), build_interface(suite.surface, ALL_ON)
        assert suite.surface.composites, f"{name} declares no composite, so F2 has no on condition"
        assert capability_operations(off) == capability_operations(on)
        exposed = set(tool_names(on)) - set(tool_names(off))
        assert exposed == {composite.name for composite in suite.surface.composites}


def test_support_eligibility_reports_the_policy_inputs_and_not_its_verdict(seed):
    """1.3: the composite states what a refund attempt would be judged against, not the judgement.

    Every number it reports is one the base surface already gives up, and the comparison between
    the delivery age and the two windows - which is the whole of what six task families ask an
    agent to make - stays with the caller.
    """
    suite, db, apply_op = _suite("customer_support", seed)
    pairs = db.execute("SELECT t.id ticket_id,l.id line_id FROM tickets t JOIN orders o ON o.customer_id=t.customer_id "
                       "JOIN order_lines l ON l.order_id=o.id WHERE t.status!='closed' ORDER BY t.id,l.id LIMIT 12").fetchall()
    assert pairs
    for row in pairs:
        eligibility = _call(apply_op, db, "check_refund_eligibility",
                            ticket_id=row["ticket_id"], order_line_id=row["line_id"]).data
        assert "eligible_method" not in eligibility and "approval_required_above_qty" not in eligibility
        assert set(eligibility) >= {"days_since_delivery", "original_window_days",
                                    "store_credit_window_days", "refundable_qty",
                                    "unrefunded_amount", "approval_threshold", "blocking_code"}
        age = eligibility["days_since_delivery"]
        if age is None:
            # An undelivered line has no window to compare against; the engine blocks it and the
            # composite mirrors that rather than inventing an age. Once the scenario carriers
            # began rotating (2.5) these pairs turn up here, so the case is asserted, not skipped.
            assert eligibility["blocking_code"]
            assert not db.execute("SELECT o.delivered_at IS NOT NULL FROM orders o JOIN order_lines l "
                                  "ON l.order_id=o.id WHERE l.id=?", (row["line_id"],)).fetchone()[0]
            continue
        for method in ("original", "store_credit"):
            clone = _clone(db)
            attempt = _call(apply_op, clone, "issue_refund", ticket_id=row["ticket_id"],
                            order_line_id=row["line_id"], qty=1, method=method)
            clone.close()
            # The reported windows have to be the ones the engine actually enforces, or the
            # composite would state a different policy from the one that judges the call.
            if attempt.error and attempt.error.code == "method_not_allowed":
                within = age <= eligibility["original_window_days"]
                assert within == (method == "store_credit")
            elif attempt.ok or attempt.error.code == "approval_required":
                assert (age <= eligibility["original_window_days"]) == (method == "original")
        if eligibility["blocking_code"] == "refund_window_exceeded":
            assert age > eligibility["store_credit_window_days"]


def test_support_ticket_context_is_the_navigation_calls_it_replaces(seed):
    """The navigation bundle adds no fact: every field is one of four base reads' own output."""
    suite, db, apply_op = _suite("customer_support", seed)
    tickets = [row[0] for row in db.execute("SELECT id FROM tickets ORDER BY id LIMIT 8")]
    for ticket_id in tickets:
        bundle = _call(apply_op, db, "get_ticket_context", ticket_id=ticket_id).data
        assert bundle["ticket"] == _call(apply_op, db, "get_ticket", ticket_id=ticket_id).data
        assert bundle["customer"] == _call(apply_op, db, "get_customer",
                                          customer_id=bundle["ticket"]["customer_id"]).data
        listed = _call(apply_op, db, "list_orders", customer_id=bundle["ticket"]["customer_id"], limit=20).data
        assert bundle["order_count"] == listed["total_count"]
        for order in bundle["recent_orders"]:
            assert order == _call(apply_op, db, "get_order", order_id=order["id"]).data
        # The on-call equivalent of an oracle would be a resolved policy outcome; there is none.
        assert not {"eligible_method", "permitted_methods"} & set(bundle)


def test_alerting_alert_context_assembles_without_resolving_the_roster(seed):
    """The bundle is navigation only: it names the policy's targets and resolves none of them."""
    suite, db, apply_op = _suite("incident_alerting", seed)
    alerts = db.execute("SELECT a.id,a.service_id,a.severity,s.team_id FROM alerts a "
                        "JOIN services s ON s.id=a.service_id ORDER BY a.id LIMIT 10").fetchall()
    assert alerts
    for row in alerts:
        bundle = _call(apply_op, db, "get_alert_context", alert_id=row["id"]).data
        assert bundle["service"] == _call(apply_op, db, "get_service", service_id=row["service_id"]).data
        assert bundle["team"] == _call(apply_op, db, "get_team", team_id=row["team_id"]).data
        assert bundle["escalation_policy"] == _call(apply_op, db, "get_escalation_policy",
                                                   team_id=row["team_id"], severity=row["severity"]).data
        # The resolved on-call is the decision `page_oncall` owns and this bundle must not carry
        # it. The team's lead is a stored column `get_team` already returns, and it coincides with
        # the on-call on some seeds, so the check is on the fields present rather than on the ids.
        assert not {"oncall", "on_call", "current_oncall"} & set(bundle)
        assert set(bundle) == {"alert", "service", "dependency_service", "team",
                               "escalation_policy", "incident_id"}


def test_alerting_page_oncall_is_the_oncall_lookup_and_the_notify_it_implies(seed):
    suite, db, apply_op = _suite("incident_alerting", seed)
    alerts = db.execute("SELECT a.id,s.team_id FROM alerts a JOIN services s ON s.id=a.service_id "
                        "WHERE a.status='firing' ORDER BY a.id LIMIT 10").fetchall()
    assert alerts
    for row in alerts:
        oncall = _call(apply_op, db, "get_oncall", team_id=row["team_id"])
        if not oncall.ok:
            continue
        composite_db = _clone(db)
        composite = _call(apply_op, composite_db, "page_oncall", team_id=row["team_id"], alert_id=row["id"])
        # The channel is the composite's own decision, so parity is proven by finding the one
        # base-op call that reaches the same place rather than by assuming which it is.
        matched = False
        for channel in ("slack", "email", "sms", "page"):
            base_db = _clone(db)
            base = _call(apply_op, base_db, "notify", operator_id=oncall.data["id"],
                         channel=channel, alert_id=row["id"])
            if base.ok == composite.ok and base.data == composite.data and \
               (base.error and base.error.code) == (composite.error and composite.error.code):
                assert _domain_state(base_db) == _domain_state(composite_db)
                matched = True
            base_db.close()
            if matched:
                break
        assert matched, f"page_oncall on alert {row['id']} reached a place no notify call reaches"
        composite_db.close()


def test_alerting_alert_summary_counts_what_the_pages_contain(seed):
    suite, db, apply_op = _suite("incident_alerting", seed)
    for team in [row[0] for row in db.execute("SELECT id FROM teams ORDER BY id")]:
        summary = _call(apply_op, db, "alert_summary", team_id=team).data
        by_status, cursor = {}, None
        while True:
            page = _call(apply_op, db, "list_alerts", team_id=team, page_size=5, cursor=cursor).data
            for item in page["items"]:
                by_status[item["status"]] = by_status.get(item["status"], 0) + 1
            cursor = page["next_cursor"]
            if not cursor:
                break
        assert summary["by_status"] == by_status
        assert summary["total_count"] == sum(by_status.values())


def test_inventory_allocate_orders_lands_where_the_chosen_allocations_land(seed):
    suite, db, apply_op = _suite("inventory_ops", seed)
    order_ids = [row[0] for row in db.execute("SELECT id FROM orders WHERE status='pending' ORDER BY id LIMIT 6")]
    assert order_ids
    composite_db, base_db = _clone(db), _clone(db)
    composite = _call(apply_op, composite_db, "allocate_orders", order_ids=order_ids)
    results = (composite.data or composite.error.details)["results"]
    for item, order_id in zip(results, order_ids, strict=True):
        # No item may name the warehouses that would have fitted: that is the deciding
        # computation of the allocation families and 1.3 took it back off the composite.
        assert "suggested_warehouses" not in item
        if item["ok"]:
            base = _call(apply_op, base_db, "allocate_order", order_id=order_id,
                         warehouse_id=item["data"]["warehouse_id"])
            assert base.ok, f"{order_id} allocated by the composite but not by the base call"
    if composite.ok:
        # A composite that picks a resource states the rule it picked by, so the choice is
        # auditable; stating the rule is not stating the answer.
        assert composite.data["selection_rule"]
    assert _domain_state(composite_db) == _domain_state(base_db)
    composite_db.close(); base_db.close()


def test_inventory_stock_shortfall_is_the_stock_pages_filtered(seed):
    suite, db, apply_op = _suite("inventory_ops", seed)
    regions = [row[0] for row in db.execute("SELECT DISTINCT region FROM warehouses ORDER BY region")]
    for region in regions:
        shortfall = _call(apply_op, db, "stock_shortfall", region=region).data
        in_region = {row[0] for row in db.execute("SELECT id FROM warehouses WHERE region=?", (region,))}
        expected, cursor = [], None
        while True:
            page = _call(apply_op, db, "get_stock", page_size=200, cursor=cursor).data
            for item in page["items"]:
                available = item["qty_on_hand"] - item["qty_reserved"]
                if item["warehouse_id"] in in_region and available < item["reorder_threshold"]:
                    expected.append((item["warehouse_id"], item["product_id"], available,
                                     item["reorder_threshold"] - available))
            cursor = page["next_cursor"]
            if not cursor:
                break
        assert [(row["warehouse_id"], row["product_id"], row["available"], row["deficit"])
                for row in shortfall["items"]] == sorted(expected)
        assert shortfall["total_count"] == len(expected)
