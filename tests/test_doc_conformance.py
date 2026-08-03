"""Every concrete claim in a suite doc, asserted against the data a seed actually produces.

The first work order asked for this checklist and only the support suite got one, as generator
assertions rather than as a check against the document (4.2). The failure it exists to catch is
the one it caught on arrival: `docs/suites/customer-support.md` still promised 40 to 80 customers
and 150 to 300 orders, which were the counts before the corpus was scaled, so the design under
test was not the design described.

A claim here is quoted from the doc it is checked against, and a number that moves has to move in
both places. Claims the generator already asserts on every seed (the planted scenarios, the
inventory texture, the policy recoverability) are not duplicated: generating the seed runs them.
"""

import pytest

from packages.core.store import connect
from packages.harness.registry import SUITES

# The gate seeds, because a doc claim that holds on one seed's draw is not a claim about the suite.
SEEDS = (0, 1, 7, 20)


def _counts(suite_id, seed, tables):
    db = connect(":memory:")
    SUITES[suite_id].generate(db, seed)
    return db, {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables}


@pytest.mark.parametrize("seed", SEEDS)
def test_support_doc_counts_and_thread_shape(seed):
    """`docs/suites/customer-support.md` section 7, and the nested-thread claim in section 2."""
    db, counts = _counts("customer_support", seed,
                         ("customers", "products", "orders", "tickets", "kb_articles"))
    assert 120 <= counts["customers"] <= 250
    assert 60 <= counts["products"] <= 100
    assert 2000 <= counts["orders"] <= 4000
    assert 300 <= counts["tickets"] <= 600
    assert counts["kb_articles"] == 11
    # "Ticket threads: 2 to 6 messages with customer and agent turns", which is what makes
    # `get_ticket` the nested payload the compaction stress test claims to be.
    lengths = [row[0] for row in db.execute(
        "SELECT count(*) FROM ticket_messages GROUP BY ticket_id")]
    assert lengths and max(lengths) <= 6
    assert any(length >= 2 for length in lengths)
    assert {row[0] for row in db.execute("SELECT DISTINCT author FROM ticket_messages")} == {"customer", "agent"}
    # "ticket bodies reference real seeded entities loosely": no scaffolding, ever.
    assert not db.execute("SELECT count(*) FROM tickets WHERE body LIKE '%Scenario%'").fetchone()[0]


@pytest.mark.parametrize("seed", SEEDS)
def test_alerting_doc_counts_and_decorrelated_stream(seed):
    """`docs/suites/incident-alerting.md` section 7."""
    db, counts = _counts("incident_alerting", seed, ("services", "teams", "operators", "alerts"))
    assert 25 <= counts["services"] <= 40
    assert 6 <= counts["teams"] <= 9
    assert 30 <= counts["operators"] <= 70
    assert 180 <= counts["alerts"] <= 340
    # "severity, status, and raise time independently of the alert id": while they were functions
    # of it, `list_alerts` ordered by id and page one was exactly the newest alerts, so a question
    # about raise time needed no walk. Ordering by id must not order the raise times.
    raised = [row[0] for row in db.execute("SELECT fired_at FROM alerts ORDER BY id")]
    assert raised != sorted(raised) and raised != sorted(raised, reverse=True)
    # And the sev1 population must not sit on every nth service.
    sev1_services = [row[0] for row in db.execute(
        "SELECT service_id FROM alerts WHERE severity='sev1' ORDER BY id")]
    assert len(set(sev1_services)) > 2


@pytest.mark.parametrize("seed", SEEDS)
def test_inventory_doc_counts_texture_and_capacity(seed):
    """`docs/suites/inventory-ops.md` section 7, which is the most numeric of the three."""
    db, counts = _counts("inventory_ops", seed, ("products", "warehouses", "orders"))
    assert 100 <= counts["products"] <= 150
    assert 12 <= counts["warehouses"] <= 16
    assert 2000 <= counts["orders"] <= 3000
    # "Stock covers 60 to 85 percent of the warehouse-by-product matrix rather than all of it."
    stock = db.execute("SELECT count(*) FROM stock").fetchone()[0]
    coverage = stock / (counts["products"] * counts["warehouses"])
    assert 0.60 <= coverage <= 0.85, coverage
    # "exactly two in-transit rows, and a third would move a figure three templates are measured
    # against."
    assert db.execute("SELECT count(*) FROM transfers WHERE status='in_transit'").fetchone()[0] == 2
    # "About 15 percent of products have no supplier."
    unsourced = db.execute("SELECT count(*) FROM products p WHERE NOT EXISTS "
                           "(SELECT 1 FROM supplier_products s WHERE s.product_id=p.id)").fetchone()[0]
    assert 0.05 <= unsourced / counts["products"] <= 0.25
    # "every site is set to 55 to 75 percent full, the spare site to 40 percent, and the tight
    # site to 91 percent with a further 12 percent in transit to it."
    committed = [row[0] for row in db.execute("""
        SELECT round(100.0 * (
          coalesce((SELECT sum(s.qty_on_hand*p.unit_volume) FROM stock s JOIN products p ON p.id=s.product_id
                    WHERE s.warehouse_id=w.id),0)
          + coalesce((SELECT sum(t.qty*p.unit_volume) FROM transfers t JOIN products p ON p.id=t.product_id
                      WHERE t.to_warehouse=w.id AND t.status='in_transit'),0)) / w.capacity_units)
        FROM warehouses w ORDER BY w.id""")]
    assert max(committed) > 100, committed
    assert min(committed) <= 45, committed
    # "One order is planted already allocated."
    assert db.execute("SELECT count(*) FROM allocations").fetchone()[0] >= 1
