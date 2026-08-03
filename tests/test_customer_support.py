import sqlite3

import pytest

from packages.core.determinism import frozen_utc_timestamp
from packages.core.store import canonical_dump
from packages.suites.customer_support import CustomerSupportEngine, TASK_DEFINITIONS, generate, generate_tasks
from spec.operations import OperationCall
from spec.tasks import TaskInstance, TaskShape


def database(seed=1):
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.row_factory = sqlite3.Row
    generate(connection, seed)
    return connection


def test_same_seed_dump_ranges_and_recoverable_policy_prose():
    left, right = database(11), database(11)
    assert canonical_dump(left) == canonical_dump(right)
    assert 120 <= left.execute("SELECT count(*) FROM customers").fetchone()[0] <= 250
    assert 60 <= left.execute("SELECT count(*) FROM products").fetchone()[0] <= 100
    assert 2000 <= left.execute("SELECT count(*) FROM orders").fetchone()[0] <= 4001
    assert 300 <= left.execute("SELECT count(*) FROM tickets").fetchone()[0] <= 602
    # What the suite doc promised and the generator never produced: real threads, a knowledge base
    # worth searching, no debug scaffolding in anything the agent reads.
    assert left.execute("SELECT count(*) FROM kb_articles").fetchone()[0] >= 8
    assert left.execute("SELECT avg(n) FROM (SELECT count(*) n FROM ticket_messages GROUP BY ticket_id)").fetchone()[0] >= 2
    assert not left.execute("SELECT count(*) FROM tickets WHERE body LIKE '%Scenario%'").fetchone()[0]
    assert left.execute("SELECT count(DISTINCT author) FROM ticket_messages").fetchone()[0] == 2
    body = left.execute("SELECT body FROM kb_articles WHERE id=1").fetchone()[0]
    config = dict(left.execute("SELECT key,value FROM policy_config"))
    assert config["statutory_region"] in body
    assert f"${config['approval_threshold']}" in body
    for category, refund_days, credit_days in left.execute("SELECT * FROM policies"):
        assert f"{category.title()}: original payment within {refund_days} days" in body
        assert f"store credit within {credit_days} days" in body


@pytest.mark.parametrize("seed", (1, 5, 10, 15, 20))
def test_all_templates_bind_and_reference_paths_are_solvable(seed):
    connection = database(seed)
    before = canonical_dump(connection)
    records = generate_tasks(connection, seed)
    assert len(TASK_DEFINITIONS) == len(records) == 30
    assert all(isinstance(record, TaskInstance) for record in records)
    assert {record.shape for record in records} == set(TaskShape)
    assert canonical_dump(connection) == before


@pytest.mark.parametrize("seed", (1, 3, 7, 20))
def test_every_policy_situation_a_family_needs_is_planted(seed):
    """The generator plants each situation by property, and the binder finds it by property.

    This test used to assert the layout of orders 1 to 8, which is exactly the coupling
    bind-by-property removed: the scenario carriers now rotate per seed, so what has to hold is that every
    situation exists, not that it exists at a particular id.
    """
    from packages.suites.customer_support.tasks import _LINE_WANTS, _ORDER_WANTS, _situation

    connection = database(seed)
    for want in (*_LINE_WANTS, *_ORDER_WANTS):
        found = _situation(connection, want, seed)
        assert found["ticket_id"] and found["order_id"] and found["line_id"], want
    # The three states the error-recovery and batch families recover from are planted, wherever
    # the seed put them: a line over the approval threshold, a part-refunded line, and a settled one.
    threshold = float(connection.execute(
        "SELECT value FROM policy_config WHERE key='approval_threshold'").fetchone()[0])
    assert connection.execute("SELECT count(*) FROM order_lines WHERE unit_price>?", (threshold,)).fetchone()[0]
    assert connection.execute("SELECT count(*) FROM order_lines WHERE refunded_qty>0 AND refunded_qty<qty").fetchone()[0]
    assert connection.execute("SELECT count(*) FROM order_lines WHERE refunded_qty=qty AND qty>0").fetchone()[0]
    # And a mixed order really is mixed rather than uniformly expired, which is what makes
    # `mixed_windows` a partial batch instead of a single note.
    from packages.suites.customer_support.tasks import _refundable

    plan = _refundable(connection, _situation(connection, "mixed_windows_order", seed)["order_id"])
    assert any(plan.values()) and not all(plan.values())


def test_a_family_binds_different_entities_and_both_policy_branches_across_seeds():
    """The cross-seed assertion: extra seeds have to buy new instances, not re-run one.

    A family that binds the same ticket, order, and line on every seed makes a multi-seed
    campaign a repeat measurement of one decision structure, which is why the effective sample
    size was the template count. And a family whose policy has two branches has to be seen on
    both, or the branch is decoration: `tier_window` was store credit on every seed of Stage 1.
    """
    from packages.suites.customer_support.tasks import TASK_REGISTRY

    seeds = (0, 1, 7, 20)
    bound = {}
    for seed in seeds:
        connection = database(seed)
        for identity, definition in TASK_REGISTRY.items():
            bindings = definition.bind(connection, seed)
            bound.setdefault(identity, []).append(bindings)
    policy_families = [identity for identity, definition in TASK_REGISTRY.items()
                       if definition.template.shape in (TaskShape.POLICY_INFERENCE, TaskShape.ERROR_RECOVERY)]
    assert policy_families
    for identity in policy_families:
        entities = {(item["ticket_id"], item["order_id"], item["line_id"]) for item in bound[identity]}
        assert len(entities) >= 2, f"{identity} binds the same entities on every seed"
    # The branch itself: the tier family visits both sides of the extension across the gate seeds.
    methods = {item["expected_method"] for item in bound["support.tier_window"]}
    assert methods == {"original", "store_credit"}, methods


def test_ticket_customer_must_own_line_and_failure_rolls_back():
    connection = database(2)
    engine = CustomerSupportEngine(frozen_utc_timestamp(2).isoformat())
    result = engine.apply_op(connection, OperationCall(operation="issue_refund", arguments={"ticket_id": 1, "order_line_id": 41, "qty": 1, "method": "original"}))
    assert not result.ok and result.error.code == "order_customer_mismatch"
    assert connection.execute("SELECT count(*) FROM refunds WHERE order_line_id=41").fetchone()[0] == 0
    assert connection.execute("SELECT refunded_qty FROM order_lines WHERE id=41").fetchone()[0] == 0


def test_pagination_is_complete_and_thread_is_nested():
    connection = database(4)
    engine = CustomerSupportEngine(frozen_utc_timestamp(4).isoformat())
    cursor = None
    ids = []
    while True:
        result = engine.apply_op(connection, OperationCall(operation="search_tickets", arguments={"status": "open", "limit": 7, "cursor": cursor}))
        assert result.ok
        ids.extend(item["id"] for item in result.data["items"])
        cursor = result.data["next_cursor"]
        if cursor is None:
            break
    assert ids == [r[0] for r in connection.execute("SELECT id FROM tickets WHERE status='open' ORDER BY id")]
    ticket = engine.apply_op(connection, OperationCall(operation="get_ticket", arguments={"ticket_id": 3}))
    assert ticket.ok and len(ticket.data["messages"]) >= 2
    assert {message["author"] for message in ticket.data["messages"]} == {"customer", "agent"}
