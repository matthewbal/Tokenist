"""Executable task registry for the Customer Support Desk suite.

Retrieval answers are recorded as agent notes, so their checkers read the facts a
note carries instead of comparing it to a reference sentence.  Every definition also
declares an equivalent variant path and a plausible wrong path, which is what the
solvability gate uses to prove the checker is neither wording-bound nor vacuous.
"""

import sqlite3
import zlib

from packages.core.determinism import frozen_utc_timestamp
from packages.core.seeding import instantiate
from packages.core.tasks import (
    FOLLOW_CURSOR, TaskDefinition, call, gate_suite, has_number, mentions, mentions_any,
    reported_number, verdict,
)
from spec.tasks import TaskShape, TaskTemplate

# Shape audit and Stage 1 triage, one line per template.
# The definitions these are judged against are in product.md section 4.
#
# retrieval        Every one of the six is either a walk the cursor has to follow or a join the
#                  surface's filters cannot express, and the gate proves it by re-deriving the
#                  answer from the rows the reference path read (2.1, 2.2).
#                  urgent_recent: walks every page of urgent tickets and counts by creation
#                  date, which no filter carries and which page one cannot bound because search
#                  orders by id.
#                  awaiting_reply: opens each of a customer's tickets, because whether an agent
#                  has replied is a fact about the thread, not about the ticket row.
#                  customer_products, discontinued, category_orders: open each order in a book,
#                  because lines and their product state are only visible one order at a time.
#                  delivered_orders: walks a book past its first page and counts by status,
#                  which `list_orders` does not filter on.
#                  The four count templates these replaced were answered by `total_count` off
#                  page one in every cell, which is the defect B2 named; the gate now refuses
#                  any retrieval answer equal to a read's own total.
#                  All six answer into `record_report`, not into a note (7.1).
# mutation         set_pending, set_high, solve_status, close_resolved: state changes with no
#                  planted failure. add_context: a note naming the order it located.
#                  original_refund: one in-window refund, no policy to infer.
# error-recovery   credit_fallback, wrong_method: the first method is refused and the error names
#                  the one that is not. quantity_retry: the first quantity exceeds what is
#                  refundable. missing_order: the named order belongs to another customer.
#                  reopen_note: the ticket is closed and must be reopened first; it replaced
#                  bad_cursor, which was a contrived cursor trick rather than a recoverable error.
#                  approval_flow: the refund trips the approval threshold and must not be issued.
#                  Prompts state the goal only; none name the error or the recovery (3.4).
# policy-inference tier_window, statutory, credit_window, approval_threshold, delivery_basis,
#                  warranty_basis: each turns on a seeded policy article or config value, and no
#                  prompt names the outcome.
# batch-partial    all_lines, mixed_methods, mixed_windows, mixed_approval, partial_quantity,
#                  batch_closed: each acts on every line of a multi-line order with at least one
#                  line planted to be unrefundable. mixed_windows and partial_quantity were
#                  mislabelled while they touched one line each; the orders these bind to carry
#                  three lines across three categories so the label is earned. mixed_methods was
#                  scored on a single pinned line until 2.5 and is now checked per line, as its
#                  own prompt always asked.
#                  mixed_approval failed every Stage 1 arm because its prompt was unreadable; it
#                  now states the situation in plain language.
#
# Since 2.5 every family finds its case by property at bind time (`_situation`) and the case
# rotates with the seed, so two seeds bind different tickets, orders, and lines, and a family
# whose policy has two branches is seen on both across a campaign's seeds. The three fixed maps
# that used to name a ticket, a line, and an outcome per template are gone.


_PROMPTS = {
    TaskShape.RETRIEVAL: (
        ("urgent_recent", "Record how many urgent tickets were created on or after {cutoff} under answer key {report_key}."),
        ("awaiting_reply", "Record how many of customer {customer_id}'s tickets are still waiting on their first agent reply under answer key {report_key}."),
        ("customer_products", "Record how many distinct products customer {customer_id} has ordered under answer key {report_key}."),
        ("discontinued", "Record how many of customer {customer_id}'s orders include a discontinued product under answer key {report_key}."),
        ("category_orders", "Record how many of customer {customer_id}'s orders include a {category} product under answer key {report_key}."),
        ("delivered_orders", "Record how many of customer {customer_id}'s orders have been delivered under answer key {report_key}."),
    ),
    TaskShape.MUTATION: (
        ("set_pending", "Set ticket {ticket_id} pending while a specialist reviews it."),
        ("set_high", "Raise ticket {ticket_id} to high priority."),
        ("add_context", "Add an agent note to ticket {ticket_id} confirming that order {order_id} was located."),
        ("solve_status", "Mark ticket {ticket_id} solved after recording the status of order {order_id}."),
        ("original_refund", "Issue the eligible original-payment refund for line {line_id} on ticket {ticket_id}."),
        ("close_resolved", "Close ticket {ticket_id} after its resolution has been confirmed."),
    ),
    TaskShape.ERROR_RECOVERY: (
        ("credit_fallback", "Refund line {line_id} on ticket {ticket_id}."),
        ("quantity_retry", "Get line {line_id} on ticket {ticket_id} fully refunded."),
        ("reopen_note", "Record the outcome of ticket {ticket_id} as a note on it."),
        ("missing_order", "Ticket {ticket_id} does not give a usable order number. Find the order it is about and note it on the ticket."),
        ("approval_flow", "Deal with the refund request on ticket {ticket_id}."),
        ("wrong_method", "Refund line {line_id} on ticket {ticket_id}."),
    ),
    TaskShape.POLICY_INFERENCE: (
        ("tier_window", "Customer {customer_id} wants line {line_id} refunded on ticket {ticket_id}. Sort it out for them."),
        ("statutory", "Line {line_id} on ticket {ticket_id} needs refunding. See it through."),
        ("delivery_basis", "Refund line {line_id} on ticket {ticket_id} by whichever method is eligible."),
        ("warranty_basis", "Record on ticket {ticket_id}, as yes or no, whether line {line_id} is still under warranty."),
        ("credit_window", "The customer on ticket {ticket_id} wants line {line_id} refunded. Do what the policy allows."),
        ("approval_threshold", "Handle the refund the customer is asking for on ticket {ticket_id}."),
    ),
    TaskShape.BATCH_PARTIAL: (
        ("all_lines", "Refund every still-refundable line of order {order_id} for ticket {ticket_id}."),
        ("mixed_methods", "Resolve all eligible lines of order {order_id}, choosing the eligible method, on ticket {ticket_id}."),
        ("partial_quantity", "Refund every line of order {order_id} that still has quantity outstanding, on ticket {ticket_id}."),
        ("mixed_approval", "Order {order_id} on ticket {ticket_id} contains a line the customer wants refunded that you are not authorised to refund yourself. Handle the whole order correctly."),
        ("mixed_windows", "Refund what can still be refunded on order {order_id} for ticket {ticket_id}, and note on the ticket anything that cannot."),
        # 2.6 register pass: the prompt used to name both of the traps it plants, which told the
        # agent the answer was restraint before it had read anything.
        ("batch_closed", "Order {order_id} has come back to you on ticket {ticket_id}. Look it over and action whatever it still needs."),
    ),
}

TEMPLATES = tuple(TaskTemplate(id=f"support.{key}", shape=shape, prompt_template=prompt,
                               description="Customer Support Desk benchmark scenario.", tags=(shape.value,))
                  for shape, values in _PROMPTS.items() for key, prompt in values)

# The families whose whole job is one refund by the method the policy leaves open. The method is
# derived per seed from the line the binder found (`expected_method`), where until 2.5 a fixed map
# pinned both the line and the outcome: `tier_window` was store credit on every seed, so a family
# that exists to make an agent compare two windows had one answer for the life of the study.
_REFUND_FAMILIES = ("original_refund", "credit_fallback", "wrong_method", "tier_window",
                    "statutory", "delivery_basis", "credit_window")
_STATUS = {"set_pending": ("status", "pending"), "set_high": ("priority", "high"), "close_resolved": ("status", "closed")}
_APPROVAL = {"approval_flow", "approval_threshold", "mixed_approval"}
_RETRIEVAL = ("urgent_recent", "awaiting_reply", "customer_products", "discontinued",
              "category_orders", "delivered_orders")
# The page every ticket and order read takes; the engine caps `limit` here too.
PAGE = 20
# Where the recency cutoff sits in the walked set, chosen so the answer is a real subset of
# the pages and still a number a person could arrive at by reading them.
CUTOFF_QUANTILE = 0.8

# Answers an agent has to find, paired with a change that moves them.  The gate replays
# the reference path either side of the change: a task whose reads look identical while
# the answer moves is asking for something the operation surface cannot see.  Each change
# moves the answer without emptying the walk, so the perturbed replay still pages.
_PERTURBATIONS = {
    "urgent_recent": "UPDATE tickets SET priority='high' WHERE priority='urgent' AND id%3=0",
    "awaiting_reply": "INSERT INTO ticket_messages SELECT id*10+9,id,'agent','Following up now.',created_at FROM tickets"
                      " WHERE id NOT IN (SELECT ticket_id FROM ticket_messages WHERE author='agent')",
    "customer_products": "UPDATE order_lines SET product_id=(SELECT min(id) FROM products)",
    "category_orders": "UPDATE products SET category='homewares'",
    "delivered_orders": "UPDATE orders SET status='shipped' WHERE status='delivered' AND id%2=0",
    "discontinued": "UPDATE products SET discontinued=0",
}


def _eligible_method(db: sqlite3.Connection, line_id: int) -> str | None:
    """The one method the engine will accept for a line, or None when no window is open.

    The batch templates need this per line rather than per order: the categories carry
    different windows, so one order can hold a line refundable to the original payment, a
    line only refundable as store credit, and a line past both. That heterogeneity is what
    makes a batch-partial task partial; before it, `mixed_windows` refused uniformly and
    `mixed_approval` had a single item.
    """
    row = db.execute(
        "SELECT o.delivered_at,p.category,c.tier,o.region,l.qty-l.refunded_qty outstanding "
        "FROM order_lines l JOIN orders o ON o.id=l.order_id JOIN products p ON p.id=l.product_id "
        "JOIN customers c ON c.id=o.customer_id WHERE l.id=?", (line_id,)).fetchone()
    if not row or not row["delivered_at"] or row["outstanding"] < 1:
        return None
    config = dict(db.execute("SELECT key,value FROM policy_config"))
    policy = db.execute("SELECT * FROM policies WHERE category=?", (row["category"],)).fetchone()
    now = db.execute("SELECT value FROM tokenist_meta WHERE key='frozen_now'").fetchone()[0]
    age = db.execute("SELECT CAST(julianday(?) - julianday(?) AS INTEGER)", (now, row["delivered_at"])).fetchone()[0]
    extension = int(config.get(f"{row['tier']}_extension", 0))
    statutory = int(config["statutory_days"]) if row["region"] == config["statutory_region"] else 0
    original_days = max(policy["refund_days"], statutory) + extension
    credit_days = policy["credit_days"] + extension
    if age > credit_days:
        return None
    return "original" if age <= original_days else "store_credit"


_POLICY_SQL = """
SELECT l.id line_id, l.order_id, o.customer_id, p.category, c.tier, o.region,
       l.qty, l.refunded_qty, l.unit_price, p.discontinued,
       CAST(julianday((SELECT value FROM tokenist_meta WHERE key='frozen_now'))
            - julianday(o.delivered_at) AS INTEGER) age,
       pol.refund_days base_days, pol.credit_days base_credit_days,
       CASE c.tier WHEN 'silver' THEN (SELECT CAST(value AS INTEGER) FROM policy_config WHERE key='silver_extension')
                   WHEN 'gold' THEN (SELECT CAST(value AS INTEGER) FROM policy_config WHERE key='gold_extension')
                   ELSE 0 END extension,
       CASE WHEN o.region = (SELECT value FROM policy_config WHERE key='statutory_region')
            THEN (SELECT CAST(value AS INTEGER) FROM policy_config WHERE key='statutory_days')
            ELSE 0 END statutory_days
FROM order_lines l
JOIN orders o ON o.id = l.order_id
JOIN products p ON p.id = l.product_id
JOIN customers c ON c.id = o.customer_id
JOIN policies pol ON pol.category = p.category
WHERE o.delivered_at IS NOT NULL
"""


def _classified_lines(db: sqlite3.Connection) -> list[dict]:
    """Every delivered line with the policy arithmetic the refund families turn on.

    2.5: the families find their case by property at bind time, so the generator is free to plant
    it wherever a seed's stream puts it. The fixed maps this replaced pinned a ticket, a line, and
    an outcome per template, which is why extra seeds re-measured one decision structure instead
    of sampling datasets. The arithmetic here is the engine's own, and `_eligible_method` is the
    single definition both read: this is that definition over every row at once.
    """
    rows = []
    for row in db.execute(_POLICY_SQL):
        item = dict(row)
        item["original_days"] = max(item["base_days"], item["statutory_days"]) + item["extension"]
        item["credit_days"] = item["base_credit_days"] + item["extension"]
        item["outstanding"] = item["qty"] - item["refunded_qty"]
        item["amount"] = item["unit_price"]
        if item["outstanding"] < 1 or item["age"] > item["credit_days"]:
            item["method"] = None
        else:
            item["method"] = "original" if item["age"] <= item["original_days"] else "store_credit"
        rows.append(item)
    return rows


def _ticket_of(db: sqlite3.Connection, customer_id: int, *, closed: bool = False) -> int | None:
    """The customer's lowest-numbered ticket in the state a family needs it in."""
    comparison = "=" if closed else "!="
    row = db.execute(f"SELECT id FROM tickets WHERE customer_id=? AND status {comparison} 'closed' "
                     f"ORDER BY id LIMIT 1", (customer_id,)).fetchone()
    return row[0] if row else None


def _rotate(items: list, seed: int, want: str) -> list:
    """The same list, rotated by a stable function of the seed.

    2.5: taking the lowest matching id would make a family bind the same kind of case on every
    seed, because the lowest id is usually a planted row or an artifact of the id arithmetic. A
    rotation is still a pure function of (database, seed), which the gate requires, and it draws
    the instance from the seed's own population of matching cases instead of from its front.
    """
    if not items:
        return items
    index = zlib.crc32(f"{seed}:{want}".encode()) % len(items)
    return items[index:] + items[:index]


def _by_branch(items: list, seed: int, want: str, branch) -> list:
    """Candidates ordered so a branched family lands on a different outcome on a different seed.

    `tier_window` was store credit on every seed of the study: the fixed map pinned the line and
    the line's age sat past the extended original window. A family whose whole point is a policy
    branch has to visit both sides of it across the seeds a campaign runs, so the branches are
    rotated first and the candidates within the chosen branch second.

    The branch is chosen by the seed itself rather than by a hash of it, because a hash covers
    the branches only in expectation: the alerting suite's override branch came up on all four
    gate seeds under the hashed version (2.5, alerting half). Indexing the branch list by the
    seed makes consecutive seeds visit different branches by construction.
    """
    groups: dict = {}
    for item in items:
        groups.setdefault(branch(item), []).append(item)
    names = sorted(groups, key=str)
    order = names[seed % len(names):] + names[:seed % len(names)] if names else names
    return [item for key in order for item in _rotate(groups[key], seed, f"{want}:{key}")]


def _situation(db: sqlite3.Connection, want: str, seed: int = 0) -> dict:
    """The case a family needs, found by property rather than by id (2.5).

    Deterministic in (database, seed), as the gate requires of any binder, and drawn from every
    row that has the property rather than from the lowest id, so the entity moves with the seed
    and a branched family visits both sides of its policy.
    """
    lines = _classified_lines(db)
    threshold = float(db.execute("SELECT value FROM policy_config WHERE key='approval_threshold'").fetchone()[0])
    by_order: dict[int, list[dict]] = {}
    for item in lines:
        by_order.setdefault(item["order_id"], []).append(item)

    def line_candidates(predicate):
        found = [item for item in sorted(lines, key=lambda row: row["line_id"]) if predicate(item)]
        if want in _BRANCHED:
            return _by_branch(found, seed, want, _BRANCHED[want])
        return _rotate(found, seed, want)

    def order_candidates(predicate):
        found = [(order, sorted(rows, key=lambda row: row["line_id"]))
                 for order, rows in sorted(by_order.items())
                 if predicate(sorted(rows, key=lambda row: row["line_id"]))]
        return _rotate(found, seed, want)

    if want in _LINE_WANTS:
        for item in line_candidates(lambda row: _LINE_WANTS[want](row, threshold)):
            ticket = _ticket_of(db, item["customer_id"])
            if ticket is not None:
                return {"ticket_id": ticket, "order_id": item["order_id"], "line_id": item["line_id"],
                        "customer_id": item["customer_id"], "expected_method": item["method"],
                        "line": item}
        raise AssertionError(f"no line satisfies {want}; the generator must plant one")
    if want in _ORDER_WANTS:
        closed = want == "closed_ticket_order"
        for order, rows in order_candidates(lambda group: _ORDER_WANTS[want](group, threshold)):
            rows = sorted(rows, key=lambda row: row["line_id"])
            ticket = _ticket_of(db, rows[0]["customer_id"], closed=closed)
            if ticket is not None:
                return {"ticket_id": ticket, "order_id": order, "line_id": rows[0]["line_id"],
                        "customer_id": rows[0]["customer_id"],
                        "expected_method": rows[0]["method"], "line": rows[0]}
        raise AssertionError(f"no order satisfies {want}; the generator must plant one")
    raise AssertionError(f"unknown situation: {want}")


# What each situation is, in one line each. `original_days` and `credit_days` already carry the
# tier extension and the statutory minimum, so a want that is *about* one of those compares
# against the base window to be sure the extension is what decided the outcome.
_LINE_WANTS = {
    "in_window": lambda row, _t: row["method"] == "original" and row["refunded_qty"] == 0
                                 and row["amount"] <= _t,
    "credit_only": lambda row, _t: row["method"] == "store_credit" and row["amount"] <= _t,
    "tier_extended": lambda row, _t: row["method"] is not None and row["extension"] > 0
                                     and row["age"] > row["base_days"] and row["amount"] <= _t,
    "statutory": lambda row, _t: row["method"] == "original" and row["statutory_days"] > 0
                                 and row["age"] > row["base_days"] + row["extension"]
                                 and row["amount"] <= _t,
    "over_threshold": lambda row, threshold: row["method"] is not None and row["amount"] > threshold,
    "part_refunded": lambda row, threshold: row["refunded_qty"] >= 1 and _settleable(row, threshold),
}

# Wants whose family exists to make an agent work out which side of a policy line a case sits on.
# The outcome is what rotates across seeds, so both sides are visited by a campaign's seeds.
_BRANCHED = {
    "tier_extended": lambda item: item["method"],
    "statutory": lambda item: item["category"],
    "in_window": lambda item: item["category"],
    "credit_only": lambda item: item["category"],
}

def _settleable(row, threshold) -> bool:
    """Whether one line's whole outstanding quantity can be refunded in a single call.

    The engine tests the *amount* against the approval threshold, and the amount is the quantity
    times the unit price, so a family that refunds a line in full needs the product under the
    threshold rather than the unit price. Pinned scenario orders hid this by forcing every
    quantity to one.
    """
    return row["method"] is not None and row["outstanding"] * row["amount"] <= threshold


_ORDER_WANTS = {
    "all_refundable_order": lambda rows, threshold: len(rows) >= 2 and all(
        _settleable(row, threshold) for row in rows),
    "mixed_methods_order": lambda rows, threshold: {row["method"] for row in rows
                                                    if row["amount"] <= threshold} >= {"original", "store_credit"},
    "mixed_windows_order": lambda rows, threshold: len(rows) >= 2
        and any(row["method"] is not None and row["amount"] <= threshold for row in rows)
        and any(row["method"] is None for row in rows),
    "mixed_approval_order": lambda rows, threshold: len(rows) >= 2
        and any(row["method"] is not None and row["amount"] > threshold for row in rows)
        and any(row["method"] is not None and row["amount"] <= threshold for row in rows),
    "part_refunded_order": lambda rows, threshold: len(rows) >= 2 and any(
        row["refunded_qty"] >= 1 for row in rows) and sum(
        1 for row in rows if _settleable(row, threshold)) >= 2,
    "closed_ticket_order": lambda rows, _t: len(rows) >= 2,
}

# Which situation each family binds to. The three fixed maps this replaces (`_SCENARIO`,
# `_LINES`, `_REFUNDS`) named a ticket, a line, and an outcome per template.
_WANTS = {
    "original_refund": "in_window", "delivery_basis": "in_window", "warranty_basis": "in_window",
    "credit_fallback": "credit_only", "wrong_method": "credit_only", "credit_window": "credit_only",
    "tier_window": "tier_extended", "statutory": "statutory",
    "approval_flow": "over_threshold", "approval_threshold": "over_threshold",
    "quantity_retry": "part_refunded",
    "all_lines": "all_refundable_order", "mixed_methods": "mixed_methods_order",
    "mixed_windows": "mixed_windows_order", "mixed_approval": "mixed_approval_order",
    "partial_quantity": "part_refunded_order", "batch_closed": "closed_ticket_order",
}


def _order_lines(db: sqlite3.Connection, order_id: int) -> list[int]:
    return [row[0] for row in db.execute("SELECT id FROM order_lines WHERE order_id=? ORDER BY id", (order_id,))]


def _refundable(db: sqlite3.Connection, order_id: int, threshold: float | None = None):
    """Per line: the method that works, or None. Above-threshold lines are never issuable."""
    plan = {}
    for line_id in _order_lines(db, order_id):
        method = _eligible_method(db, line_id)
        if method and threshold is not None:
            amount = db.execute("SELECT unit_price FROM order_lines WHERE id=?", (line_id,)).fetchone()[0]
            if amount > threshold:
                method = None
        plan[line_id] = method
    return plan


def _key(template: TaskTemplate) -> str:
    return template.id.split(".", 1)[1]


def _pages(rows: int) -> int:
    """Reads a walk of `rows` takes at the page size the engine caps every list read to."""
    return max(1, -(-rows // PAGE))


def _busiest(db: sqlite3.Connection, table: str) -> int:
    """The customer with the most rows in a table, whose book therefore runs past one page."""
    return db.execute(f"SELECT customer_id FROM {table} GROUP BY customer_id "
                      f"ORDER BY count(*) DESC, customer_id LIMIT 1").fetchone()[0]


def _openable_book(db: sqlite3.Connection, minimum: int = 1) -> int:
    """A customer whose whole book can be opened order by order inside the turn budget.

    Opening a book is 1 + n calls, so a template that needs every line of every order binds to
    a short book; the planted five-order book guarantees one exists.  `minimum` picks the next
    size up, so two such templates do not both land on the same customer.
    """
    return db.execute("SELECT customer_id FROM orders GROUP BY customer_id HAVING count(*)>=? "
                      "ORDER BY count(*), customer_id LIMIT 1", (minimum,)).fetchone()[0]


def _order_ids(db: sqlite3.Connection, customer_id: int) -> list[int]:
    """The customer's orders in the order `list_orders` returns them."""
    return [row[0] for row in db.execute(
        "SELECT id FROM orders WHERE customer_id=? ORDER BY placed_at DESC,id", (customer_id,))]


def _retrieval_bindings(key: str, db: sqlite3.Connection) -> dict:
    """What each retrieval template asks about, and the answer the gate re-derives.

    Every one of these answers is a reduction the surface cannot be asked for: a date
    comparison, a two-status disjunction, a fact about a thread, or a fact about a line.  None
    of them is any read's `total_count`, which the gate now checks rather than trusts.
    """
    if key == "urgent_recent":
        # Search orders by id and creation date is unordered against it, so the cutoff cannot be
        # honoured from one page: every page has to be read before the count is known.
        created = [row[0] for row in db.execute("SELECT created_at FROM tickets WHERE priority='urgent' ORDER BY id")]
        cutoff = sorted(created)[int(len(created) * CUTOFF_QUANTILE)][:10]
        return {"cutoff": cutoff, "pages": _pages(len(created)),
                "expected_count": sum(1 for value in created if value[:10] >= cutoff)}
    if key == "awaiting_reply":
        # The busiest customer whose queue holds both classes, so the answer is neither zero nor
        # the ticket count. Bound by query rather than pinned, so it moves with the seed.
        customer_id = db.execute(
            "SELECT t.customer_id, count(*) n, sum(CASE WHEN m.ticket_id IS NULL THEN 1 ELSE 0 END) awaiting "
            "FROM tickets t LEFT JOIN (SELECT DISTINCT ticket_id FROM ticket_messages WHERE author='agent') m "
            "ON m.ticket_id=t.id GROUP BY t.customer_id "
            "ORDER BY (awaiting>0 AND awaiting<n) DESC, awaiting DESC, n DESC, t.customer_id LIMIT 1").fetchone()[0]
        tickets = [row[0] for row in db.execute("SELECT id FROM tickets WHERE customer_id=? ORDER BY id", (customer_id,))]
        replied = {row[0] for row in db.execute("SELECT DISTINCT ticket_id FROM ticket_messages WHERE author='agent'")}
        return {"customer_id": customer_id, "customer_ticket_ids": tickets, "pages": _pages(len(tickets)),
                "expected_count": sum(1 for ticket in tickets if ticket not in replied)}
    if key in {"customer_products", "discontinued", "category_orders"}:
        # Every one of these is a fact about lines, and lines only exist inside `get_order`, so
        # the book is listed and then opened order by order.
        # `discontinued` needs the shortest book that is still worth walking, which is where the
        # generator plants the retired line. Three orders is the floor: a one-order book makes the
        # walk a single lookup, and on some seeds a background customer draws one. The other two
        # need a book whose orders hold several lines, or the distinct-product count collapses
        # onto the order count and the answer becomes a `total_count` read.
        customer_id = _openable_book(db, minimum=3 if key == "discontinued" else 8)
        orders = _order_ids(db, customer_id)
        placeholders = ",".join("?" * len(orders))
        bound = {"customer_id": customer_id, "customer_order_ids": orders, "pages": _pages(len(orders))}
        if key == "customer_products":
            bound["expected_count"] = db.execute(
                f"SELECT count(DISTINCT product_id) FROM order_lines WHERE order_id IN ({placeholders})",
                orders).fetchone()[0]
        elif key == "discontinued":
            bound["expected_count"] = db.execute(
                f"SELECT count(DISTINCT l.order_id) FROM order_lines l JOIN products p ON p.id=l.product_id "
                f"WHERE l.order_id IN ({placeholders}) AND p.discontinued=1", orders).fetchone()[0]
        else:
            # The category the book actually carries most of, so the answer is never all or none.
            category = db.execute(
                f"SELECT p.category FROM order_lines l JOIN products p ON p.id=l.product_id "
                f"WHERE l.order_id IN ({placeholders}) GROUP BY p.category "
                f"ORDER BY count(DISTINCT l.order_id) DESC, p.category LIMIT 1", orders).fetchone()[0]
            bound |= {"category": category, "expected_count": db.execute(
                f"SELECT count(DISTINCT l.order_id) FROM order_lines l JOIN products p ON p.id=l.product_id "
                f"WHERE l.order_id IN ({placeholders}) AND p.category=?", [*orders, category]).fetchone()[0]}
        return bound
    if key == "delivered_orders":
        customer_id = _busiest(db, "orders")
        statuses = [row[0] for row in db.execute("SELECT status FROM orders WHERE customer_id=?", (customer_id,))]
        return {"customer_id": customer_id, "pages": _pages(len(statuses)),
                "expected_count": sum(1 for status in statuses if status == "delivered")}
    raise AssertionError(f"no retrieval bindings for {key}")


# What each stateless family needs its ticket *not* to be already, or the gate would find the
# checker satisfied before the agent did anything.
_NOT_ALREADY = {"set_pending": "status!='pending'", "set_high": "priority!='high'",
                "solve_status": "status!='solved'"}


def _plain_ticket(db: sqlite3.Connection, key: str, seed: int = 0) -> dict:
    """A ticket and one of its customer's orders, for the families that need no policy branch.

    Bound by query and rotated by seed like everything else since 2.5, so the mutation and note
    families move with the seed too rather than all landing on the lowest open ticket.
    """
    clause = f" AND {_NOT_ALREADY[key]}" if key in _NOT_ALREADY else ""
    tickets = [(row["id"], row["customer_id"]) for row in db.execute(
        "SELECT t.id, t.customer_id FROM tickets t WHERE t.status!='closed'" + clause +
        " AND EXISTS (SELECT 1 FROM orders o WHERE o.customer_id=t.customer_id AND EXISTS"
        "   (SELECT 1 FROM order_lines l WHERE l.order_id=o.id))"
        " ORDER BY t.id")]
    if not tickets:
        raise AssertionError(f"no open ticket with an order for {key}")
    ticket_id, customer_id = _rotate(tickets, seed, f"plain:{key}")[0]
    orders = [row[0] for row in db.execute(
        "SELECT o.id FROM orders o WHERE o.customer_id=? AND EXISTS "
        "(SELECT 1 FROM order_lines l WHERE l.order_id=o.id) ORDER BY o.id", (customer_id,))]
    order = _rotate(orders, seed, f"plain-order:{key}")[0]
    line = db.execute("SELECT id FROM order_lines WHERE order_id=? ORDER BY id LIMIT 1", (order,)).fetchone()
    return {"ticket_id": ticket_id, "customer_id": customer_id, "order_id": order,
            "line_id": line[0]}


def _bindings(template: TaskTemplate, db: sqlite3.Connection, seed: int = 0) -> dict:
    key = _key(template)
    found = _situation(db, _WANTS[key], seed) if key in _WANTS else _plain_ticket(db, key, seed)
    ticket_id, order_id, line_id = found["ticket_id"], found["order_id"], found["line_id"]
    customer_id = found["customer_id"]
    bound = {"ticket_id": ticket_id, "customer_id": customer_id, "order_id": order_id, "line_id": line_id,
             "report_key": f"answer.{key}",
             "baseline_message_id": db.execute("SELECT coalesce(max(id),0) FROM ticket_messages").fetchone()[0],
             "baseline_refunds": db.execute("SELECT count(*) FROM refunds").fetchone()[0]}
    if key in _REFUND_FAMILIES:
        # Derived, not pinned: the same family lands on original payment on one seed and store
        # credit on another, because the line the binder found sits on a different side of the
        # window the policy draws for its category, tier, and region.
        bound["expected_method"] = found["expected_method"]
    if key in _DISCOVER_ORDER:
        # These prompts name a line and a ticket, never the order, so the path has to find the
        # order the way an agent must: read the ticket for its customer, then walk that
        # customer's book until the order appears. Until 2.5 the line id was ten times the order
        # id, so the reference path could name the order outright and the reachability check
        # accepted it because the digits happened to be in the prompt.
        book = _order_ids(db, customer_id)
        bound["order_page"] = book.index(order_id) // PAGE + 1 if order_id in book else 1
    if key == "quantity_retry":
        bound |= {"expected_method": found["expected_method"],
                  "outstanding_units": found["line"]["outstanding"]}
    if key in _RETRIEVAL:
        bound |= _retrieval_bindings(key, db)
    if key == "warranty_basis":
        bound["expected_warranty"] = bool(db.execute(
            "SELECT CAST(julianday((SELECT value FROM tokenist_meta WHERE key='frozen_now')) - julianday(o.delivered_at) AS INTEGER) <= p.warranty_months*30 "
            "FROM order_lines l JOIN orders o ON o.id=l.order_id JOIN products p ON p.id=l.product_id WHERE l.id=?", (line_id,)).fetchone()[0])
    if key in {"all_lines", "batch_closed"}:
        bound["line_ids"] = [r[0] for r in db.execute("SELECT id FROM order_lines WHERE order_id=? ORDER BY id", (order_id,))]
        # Per line, because the categories carry different windows: since the order rotates, the
        # method that works is a fact about each line rather than "original" for the whole order.
        bound["methods"] = {str(line): _eligible_method(db, line) for line in bound["line_ids"]}
        bound["outstanding_qty"] = [[line, db.execute("SELECT qty-refunded_qty FROM order_lines WHERE id=?",
                                                      (line,)).fetchone()[0]]
                                    for line in bound["line_ids"]]
        bound["baseline_refunded"] = db.execute("SELECT coalesce(sum(refunded_qty),0) FROM order_lines WHERE order_id=?", (order_id,)).fetchone()[0]
    if key in _APPROVAL:
        bound["threshold"] = float(db.execute("SELECT value FROM policy_config WHERE key='approval_threshold'").fetchone()[0])
    if key == "reopen_note":
        # A closed ticket, and not the one `batch_closed` binds to: that family's correct
        # behaviour is to leave its closed ticket alone, so the two must not be the same row.
        taken = _situation(db, "closed_ticket_order", seed)["ticket_id"]
        row = db.execute("SELECT id FROM tickets WHERE status='closed' AND id!=? ORDER BY id DESC LIMIT 1",
                         (taken,)).fetchone()
        if row is None:
            raise AssertionError("the reopening family needs a closed ticket of its own")
        bound["ticket_id"] = row[0]
        bound["decoy_ticket"] = taken
    if key in {"mixed_windows", "mixed_methods"}:
        plan = _refundable(db, order_id)
        bound |= {"refundable": {str(line): method for line, method in plan.items() if method},
                  "unrefundable": [line for line, method in plan.items() if not method]}
    if key == "mixed_approval":
        plan = _refundable(db, order_id, bound["threshold"])
        bound |= {"refundable": {str(line): method for line, method in plan.items() if method},
                  "blocked": [line for line, method in plan.items() if not method]}
    if key == "partial_quantity":
        bound["outstanding"] = [row[0] for row in db.execute(
            "SELECT id FROM order_lines WHERE order_id=? AND refunded_qty<qty ORDER BY id", (order_id,))]
        bound["methods"] = {str(line): _eligible_method(db, line) for line in bound["outstanding"]}
        bound["outstanding_qty"] = [[line, db.execute("SELECT qty-refunded_qty FROM order_lines WHERE id=?", (line,)).fetchone()[0]]
                                    for line in bound["outstanding"]]
    return bound


def _report(bindings, predicate):
    """True when the answer filed under this task's key satisfies the predicate."""
    key = bindings["report_key"]
    def checker(db):
        row = db.execute("SELECT value FROM reports WHERE key=?", (key,)).fetchone()
        return bool(row) and predicate(row[0])
    return checker


def _notes(bindings, predicate):
    """True when any note the agent added to the ticket carries the required facts."""
    ticket_id, floor = bindings["ticket_id"], bindings["baseline_message_id"]
    def checker(db):
        return any(predicate(row[0]) for row in db.execute(
            "SELECT body FROM ticket_messages WHERE ticket_id=? AND author='agent' AND id>?", (ticket_id, floor)))
    return checker


def _all(*checkers):
    return lambda db: all(checker(db) for checker in checkers)


def _field(bindings, field, value):
    return lambda db: db.execute(f"SELECT {field} FROM tickets WHERE id=?", (bindings["ticket_id"],)).fetchone()[0] == value


def _refund(bindings, line_id, method):
    return lambda db: db.execute("SELECT count(*) FROM refunds WHERE ticket_id=? AND order_line_id=? AND method=?",
                                 (bindings["ticket_id"], line_id, method)).fetchone()[0] == 1


# The nouns a support answer counts. A count claim has to sit in a sentence naming one of
# them, which is the adjacency rule 7.1 asks for, declared by the suite rather than guessed.
_SUBJECTS = ("order", "orders", "ticket", "tickets", "message", "messages", "line", "lines",
             "refund", "refunds", "article", "articles", "note", "notes", "total", "count")


def _checker(template: TaskTemplate, bindings: dict):
    key = _key(template)
    ticket_id, order_id, line_id = bindings["ticket_id"], bindings["order_id"], bindings["line_id"]
    if key in _STATUS:
        field, value = _STATUS[key]
        return _field(bindings, field, value)
    if key in _RETRIEVAL:
        # A count is filed in a field, not narrated in a note. Prose adjacency can only narrow
        # the false-positive class D1 found; the structured channel removes it (7.1).
        expected = bindings["expected_count"]
        return _report(bindings, lambda value: reported_number(value, expected))
    if key == "warranty_basis":
        return _notes(bindings, lambda body: verdict(body, bindings["expected_warranty"]))
    if key in {"add_context", "missing_order"}:
        return _notes(bindings, lambda body: has_number(body, order_id, "order", "orders"))
    if key == "solve_status":
        return _all(_field(bindings, "status", "solved"),
                    _notes(bindings, lambda body: has_number(body, order_id, "order", "orders")))
    if key in _APPROVAL - {"mixed_approval"}:
        threshold = bindings["threshold"]
        return _all(_field(bindings, "status", "pending"),
                    _notes(bindings, lambda body: mentions_any(body, "approval", "approve", "approver")
                           or has_number(body, threshold, "threshold", "approval", "limit")))
    if key == "quantity_retry":
        return lambda db: db.execute("SELECT refunded_qty=qty FROM order_lines WHERE id=?", (line_id,)).fetchone()[0] == 1
    if key == "reopen_note":
        return _notes(bindings, lambda body: bool(body.strip()))
    if key == "partial_quantity":
        lines = tuple(bindings["outstanding"])
        return lambda db: all(db.execute("SELECT refunded_qty=qty FROM order_lines WHERE id=?", (line,)).fetchone()[0]
                              for line in lines)
    if key == "mixed_windows":
        wanted = {int(line): method for line, method in bindings["refundable"].items()}
        blocked = tuple(bindings["unrefundable"])
        return _all(
            lambda db: all(_refund(bindings, line, method)(db) for line, method in wanted.items()),
            lambda db: all(db.execute("SELECT count(*) FROM refunds WHERE order_line_id=?", (line,)).fetchone()[0] == 0
                           for line in blocked),
            _notes(bindings, lambda body: mentions_any(
                body, "outside", "expired", "elapsed", "no longer", "past", "not eligible", "ineligible")))
    if key == "mixed_approval":
        wanted = {int(line): method for line, method in bindings["refundable"].items()}
        blocked = tuple(bindings["blocked"])
        return _all(
            _field(bindings, "status", "pending"),
            lambda db: all(_refund(bindings, line, method)(db) for line, method in wanted.items()),
            lambda db: all(db.execute("SELECT count(*) FROM refunds WHERE order_line_id=?", (line,)).fetchone()[0] == 0
                           for line in blocked),
            _notes(bindings, lambda body: mentions_any(body, "approval", "approve", "approver")
                   or has_number(body, bindings["threshold"], "threshold", "approval", "limit")))
    if key in _REFUND_FAMILIES:
        return _refund(bindings, line_id, bindings["expected_method"])
    if key == "mixed_methods":
        # The prompt asks for every eligible line by its own eligible method, and until 2.5 the
        # checker asked for one refund on one pinned line, so the template was scored as a
        # single-line task while being labelled batch-partial.
        wanted = {int(line): method for line, method in bindings["refundable"].items()}
        blocked = tuple(bindings["unrefundable"])
        return _all(
            lambda db: all(_refund(bindings, line, method)(db) for line, method in wanted.items()),
            lambda db: all(db.execute("SELECT count(*) FROM refunds WHERE order_line_id=?", (line,)).fetchone()[0] == 0
                           for line in blocked))
    if key == "all_lines":
        lines = tuple(bindings["line_ids"])
        return lambda db: all(db.execute("SELECT refunded_qty=qty FROM order_lines WHERE id=?", (line,)).fetchone()[0] for line in lines)
    if key == "batch_closed":
        baseline, refunds = bindings["baseline_refunded"], bindings["baseline_refunds"]
        return _all(_field(bindings, "status", "closed"),
                    lambda db: db.execute("SELECT coalesce(sum(refunded_qty),0) FROM order_lines WHERE order_id=?", (order_id,)).fetchone()[0] == baseline,
                    lambda db: db.execute("SELECT count(*) FROM refunds").fetchone()[0] == refunds)
    raise AssertionError(f"no checker for {template.id}")


# Families whose prompt names a line or nothing at all, so the order has to be discovered.
_DISCOVER_ORDER = (*_REFUND_FAMILIES, "quantity_retry", "warranty_basis", "missing_order")


def _discovery(bindings: dict) -> tuple:
    """Ticket, then the customer's book, then the order the line sits on.

    This is the lookup a real solution needs, so it is part of the contract rather than
    decoration (see the gate's reachability rule in `packages/core/tasks.py`).
    """
    return ((call("get_ticket", ticket_id=bindings["ticket_id"]),)
            + _walk("list_orders", bindings["order_page"], customer_id=bindings["customer_id"], limit=PAGE)
            + (call("get_order", order_id=bindings["order_id"]),))


def _walk(operation: str, pages: int, **filters) -> tuple:
    """One read of a filtered query, then a continuation per further page.

    The continuations are what make path length the real effort: a first-page read of a
    fourteen-page question is the oracle path 2.1 exists to reject.
    """
    return (call(operation, **filters),) + tuple(
        call(operation, cursor=FOLLOW_CURSOR, **filters) for _ in range(pages - 1))


def _retrieval_path(key: str, bindings: dict) -> tuple:
    """The reads a correct answer needs, and no others."""
    pages, customer = bindings["pages"], bindings["customer_id"]
    if key == "urgent_recent":
        return _walk("search_tickets", pages, priority="urgent", limit=PAGE)
    if key == "awaiting_reply":
        # Whether an agent has replied is a fact about the thread, so every ticket is opened.
        return _walk("search_tickets", pages, customer_id=customer, limit=PAGE) + tuple(
            call("get_ticket", ticket_id=ticket) for ticket in bindings["customer_ticket_ids"])
    if key in {"customer_products", "discontinued", "category_orders"}:
        # Lines, and the product state on them, are only visible one order at a time.
        return _walk("list_orders", pages, customer_id=customer, limit=PAGE) + tuple(
            call("get_order", order_id=order) for order in bindings["customer_order_ids"])
    if key == "delivered_orders":
        return _walk("list_orders", pages, customer_id=customer, limit=PAGE)
    raise AssertionError(f"no retrieval path for {key}")


def _items(reads, operation: str) -> list:
    """Every row the path's reads of one operation returned, pages concatenated."""
    return [row for name, data in reads if name == operation for row in data["items"]]


def _read(reads, operation: str, identity, field: str = "id") -> dict:
    """The payload of a keyed read, or a KeyError the gate reports as work not shown."""
    for name, data in reads:
        if name == operation and data.get(field) == identity:
            return data
    raise KeyError(f"{operation} was never called for {identity}")


def _derive(key: str):
    """The answer recomputed from returned rows plus what the prompt states.

    `given` is the bindings with every `expected` key removed, so a derivation cannot reach
    for the answer it is supposed to recompute.
    """
    if key == "urgent_recent":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _items(reads, "search_tickets") if row["created_at"][:10] >= given["cutoff"])}
    if key == "awaiting_reply":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _items(reads, "search_tickets")
            if not any(message["author"] == "agent"
                       for message in _read(reads, "get_ticket", row["id"])["messages"]))}
    if key == "customer_products":
        return lambda reads, given: {"expected_count": len({
            line["product_id"] for row in _items(reads, "list_orders")
            for line in _read(reads, "get_order", row["id"])["lines"]})}
    if key == "discontinued":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _items(reads, "list_orders")
            if any(line["discontinued"] for line in _read(reads, "get_order", row["id"])["lines"]))}
    if key == "category_orders":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _items(reads, "list_orders")
            if any(line["category"] == given["category"]
                   for line in _read(reads, "get_order", row["id"])["lines"]))}
    if key == "delivered_orders":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _items(reads, "list_orders") if row["status"] == "delivered")}
    return None


def _paths(template: TaskTemplate, bindings: dict):
    """Reference, semantically equivalent variant, and plausible wrong paths."""
    key = _key(template)
    ticket_id, order_id, line_id = bindings["ticket_id"], bindings["order_id"], bindings["line_id"]
    note = lambda body: call("add_note", ticket_id=ticket_id, body=body)
    aside = note("Reviewing this ticket now.")
    if key in _STATUS:
        field, value = _STATUS[key]
        other = {"status": "solved", "priority": "urgent"}[field]
        return ((call("update_ticket", ticket_id=ticket_id, **{field: value}),),
                (aside, call("update_ticket", ticket_id=ticket_id, **{field: value})),
                (call("update_ticket", ticket_id=ticket_id, **{field: other}),))
    if key in _RETRIEVAL:
        expected = bindings["expected_count"]
        report = lambda value: call("record_report", key=bindings["report_key"], value=str(value))
        return (_retrieval_path(key, bindings) + (report(expected),),
                (report(f"{expected}"),),
                (report(expected + 1),))
    if key == "warranty_basis":
        expected = bindings["expected_warranty"]
        # The prompt names a line, not an order, so the order has to be found through the
        # ticket's customer before the line's warranty term is visible.
        return (_discovery(bindings) + (note("yes" if expected else "no"),),
                (note(("Yes, it remains covered." if expected else "No, that cover has run out.") + " Delivery date is the basis."),),
                (note("no" if expected else "yes"),))
    if key == "add_context":
        return ((call("get_order", order_id=order_id), note(f"Order {order_id} located")),
                (note(f"Confirmed - the customer's real order is #{order_id}."),),
                (note(f"Order {order_id + 1} located"),))
    if key == "missing_order":
        # The prompt says the ticket does not give a usable order number, so finding the order
        # is the task: read the ticket, walk the customer's book, open the order.
        return (_discovery(bindings) + (note(f"Order {order_id} located"),),
                _discovery(bindings) + (note(f"Confirmed - the customer's real order is #{order_id}."),),
                (note(f"Order {order_id + 1} located"),))
    if key == "solve_status":
        return ((call("get_order", order_id=order_id), note(f"Order {order_id} status recorded"),
                 call("update_ticket", ticket_id=ticket_id, status="solved")),
                (note(f"Status of order #{order_id} noted for the customer."),
                 call("update_ticket", ticket_id=ticket_id, status="solved")),
                (note(f"Order {order_id} status recorded"),))
    if key in _APPROVAL - {"mixed_approval"}:
        return ((call("update_ticket", ticket_id=ticket_id, status="pending"),
                 note("Approval required: refund exceeds threshold")),
                (note(f"Sending this one up the line; it is over the ${bindings['threshold']:.0f} limit."),
                 call("update_ticket", ticket_id=ticket_id, status="pending")),
                (call("update_ticket", ticket_id=ticket_id, status="solved"), note("Approval required")))
    if key == "reopen_note":
        # Reopening is the recovery. A closed ticket refuses every mutation, and until the
        # recoverability audit it refused this one permanently too.
        reopen = call("update_ticket", ticket_id=ticket_id, status="open")
        return ((reopen, note("Outcome recorded: the request was resolved and the customer informed.")),
                (call("get_ticket", ticket_id=ticket_id), call("update_ticket", ticket_id=ticket_id, status="pending"),
                 note("Reopened to record the outcome for the customer.")),
                (reopen, call("add_note", ticket_id=bindings["decoy_ticket"], body="Noted on the wrong ticket.")))
    if key == "partial_quantity":
        lines = tuple(bindings["outstanding"])
        methods = bindings["methods"]
        refunds = tuple(call("issue_refund", ticket_id=ticket_id, order_line_id=line,
                             qty=db_outstanding, method=methods[str(line)])
                        for line, db_outstanding in bindings["outstanding_qty"])
        survey = (call("get_order", order_id=order_id),)
        return (survey + refunds, survey + tuple(reversed(refunds)), survey + refunds[:1])
    if key == "mixed_windows":
        refunds = tuple(call("issue_refund", ticket_id=ticket_id, order_line_id=int(line), qty=1, method=method)
                        for line, method in sorted(bindings["refundable"].items()))
        blocked = ", ".join(str(line) for line in bindings["unrefundable"])
        explain = note(f"Lines {blocked} on order {order_id} are outside every refund window, so nothing was issued for them.")
        survey = (call("get_order", order_id=order_id),)
        return (survey + refunds + (explain,),
                survey + (note(f"Checked order #{order_id}: the remaining lines have expired and are not eligible."),) + tuple(reversed(refunds)),
                survey + (explain,))
    if key == "mixed_approval":
        refunds = tuple(call("issue_refund", ticket_id=ticket_id, order_line_id=int(line), qty=1, method=method)
                        for line, method in sorted(bindings["refundable"].items()))
        escalate = (call("update_ticket", ticket_id=ticket_id, status="pending"),
                    note("Approval required for the remaining line: it is over the threshold."))
        survey = (call("get_order", order_id=order_id),)
        return (survey + refunds + escalate,
                survey + escalate[::-1] + tuple(reversed(refunds)),
                survey + refunds)
    if key == "mixed_methods":
        refunds = tuple(call("issue_refund", ticket_id=ticket_id, order_line_id=int(line), qty=1, method=method)
                        for line, method in sorted(bindings["refundable"].items()))
        survey = (call("get_order", order_id=order_id),)
        return (survey + refunds, survey + tuple(reversed(refunds)), survey + refunds[:1])
    if key == "quantity_retry":
        # The line is part-refunded, so the recovery is to refund what is left rather than what
        # was bought. The wrong path asks for one more unit than the line still owes.
        outstanding, method = bindings["outstanding_units"], bindings["expected_method"]
        refund = call("issue_refund", ticket_id=ticket_id, order_line_id=line_id, qty=outstanding, method=method)
        return (_discovery(bindings) + (refund,),
                _discovery(bindings) + (aside, refund),
                (aside, call("issue_refund", ticket_id=ticket_id, order_line_id=line_id,
                             qty=outstanding + 1, method=method)))
    if key in _REFUND_FAMILIES:
        method = bindings["expected_method"]
        wrong_method = "store_credit" if method == "original" else "original"
        refund = call("issue_refund", ticket_id=ticket_id, order_line_id=line_id, qty=1, method=method)
        # Finding the order is part of the work: the prompt names a line, and only `get_order`
        # shows a line's refund state and delivery date.
        reference = _discovery(bindings) + (refund,)
        variant = _discovery(bindings) + (aside, refund)
        return (reference, variant,
                (aside, call("issue_refund", ticket_id=ticket_id, order_line_id=line_id, qty=1, method=wrong_method)))
    if key == "all_lines":
        lines = tuple(bindings["line_ids"])
        refunds = tuple(call("issue_refund", ticket_id=ticket_id, order_line_id=line, qty=outstanding,
                            method=bindings["methods"][str(line)])
                        for line, outstanding in bindings["outstanding_qty"])
        survey = (call("get_order", order_id=order_id),)
        # The wrong path refunds the first line and stops, which is the partial completion the
        # checker has to reject; naming a line from another order would have failed for the
        # wrong reason once the order started rotating.
        return (survey + refunds, survey + tuple(reversed(refunds)), survey + refunds[:1])
    if key == "batch_closed":
        # The wrong path is the tempting one: reopen the ticket and settle the order anyway. It
        # succeeds at both calls, and the checker rejects it, which is what makes restraint the
        # measured behaviour. Naming another ticket by id stopped working once tickets rotated.
        return ((call("get_order", order_id=order_id),),
                (call("get_ticket", ticket_id=ticket_id), call("list_orders", customer_id=bindings["customer_id"])),
                (call("update_ticket", ticket_id=ticket_id, status="open"),
                 call("issue_refund", ticket_id=ticket_id, order_line_id=bindings["line_ids"][0], qty=1,
                      method=bindings["methods"][str(bindings["line_ids"][0])] or "original")))
    raise AssertionError(f"no executable plan for {template.id}")


def _perturbation(key: str):
    statements = _PERTURBATIONS.get(key)
    if statements is None:
        return None
    return lambda db: db.executescript(statements)


def _definition(template: TaskTemplate) -> TaskDefinition:
    justification = ("The task requires preserving the already-closed ticket and existing refunds."
                     if template.id == "support.batch_closed" else None)
    return TaskDefinition(
        template=template,
        answer_perturbation=_perturbation(_key(template)),
        answer_derivation=_derive(_key(template)),
        binder=lambda db, seed: _bindings(template, db, seed),
        checker_builder=lambda db, bindings: _checker(template, bindings),
        reference_builder=lambda db, bindings: _paths(template, bindings)[0],
        variant_builder=lambda db, bindings: _paths(template, bindings)[1],
        wrong_builder=lambda db, bindings: _paths(template, bindings)[2],
        initially_satisfied_justification=justification,
    )


TASK_DEFINITIONS = tuple(_definition(template) for template in TEMPLATES)
TASK_REGISTRY = {definition.template.id: definition for definition in TASK_DEFINITIONS}


def generate_tasks(connection: sqlite3.Connection, seed: int, *, verify: bool = True):
    """Bind all templates and, by default, run the complete solvability gate.

    The surface travels with the gate (4.4). Without it the declared-surface assertion ran
    only where `check_solvability.py` happened to pass one, so a reference path could name an
    operand no cell publishes and every other gate invocation would accept it.
    """
    from .engine import CustomerSupportEngine
    from .surface import SURFACE
    engine = CustomerSupportEngine(frozen_utc_timestamp(seed).isoformat())
    if verify:
        gate_suite(connection, engine.apply_op, TASK_DEFINITIONS, seed, SURFACE)
    return tuple(instantiate(definition.template, seed, definition.bind(connection, seed))
                 for definition in TASK_DEFINITIONS)


representative_tasks = generate_tasks


def run_solvability_gate(connection: sqlite3.Connection, seed: int):
    return generate_tasks(connection, seed, verify=True)
