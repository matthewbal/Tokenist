"""Seeded Customer Support Desk data generation."""

import sqlite3

from packages.core.determinism import frozen_utc_timestamp, namespace_rng
from packages.core.faker import english_faker
from packages.core.store import initialize_schema, transaction

# An integer, bumped when a seed's data changes, as in the other two suites (4.2). It was
# "customer-support-v1" until 2026-07-30, which folded the suite name into the version and
# made the three suites' metadata incomparable.
# Bumped to 2 on 2026-07-31: 2.5's support half rotated the scenario carriers per seed and the
# branch rotation now indexes by the seed, both of which move what a seed's tasks bind to, so a
# run from before them describes a different corpus.
GENERATOR_VERSION = "2"

SCHEMA = """
CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, tier TEXT NOT NULL CHECK(tier IN ('standard','silver','gold')), region TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE products(id INTEGER PRIMARY KEY, sku TEXT NOT NULL UNIQUE, name TEXT NOT NULL, category TEXT NOT NULL, price REAL NOT NULL, warranty_months INTEGER NOT NULL, discontinued INTEGER NOT NULL CHECK(discontinued IN (0,1)));
CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), placed_at TEXT NOT NULL, delivered_at TEXT, region TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','shipped','delivered','cancelled')));
CREATE TABLE order_lines(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id), product_id INTEGER NOT NULL REFERENCES products(id), qty INTEGER NOT NULL CHECK(qty > 0), unit_price REAL NOT NULL, refunded_qty INTEGER NOT NULL DEFAULT 0 CHECK(refunded_qty >= 0 AND refunded_qty <= qty));
CREATE TABLE tickets(id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), subject TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('open','pending','solved','closed')), priority TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE ticket_messages(id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES tickets(id), author TEXT NOT NULL CHECK(author IN ('customer','agent')), body TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE refunds(id INTEGER PRIMARY KEY, order_line_id INTEGER NOT NULL REFERENCES order_lines(id), ticket_id INTEGER NOT NULL REFERENCES tickets(id), qty INTEGER NOT NULL, amount REAL NOT NULL, method TEXT NOT NULL CHECK(method IN ('original','store_credit')), created_at TEXT NOT NULL);
CREATE TABLE kb_articles(id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, category TEXT NOT NULL);
CREATE TABLE policies(category TEXT PRIMARY KEY, refund_days INTEGER NOT NULL, credit_days INTEGER NOT NULL);
CREATE TABLE policy_config(key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
-- The structured answer channel the other two suites already have. A count filed in a
-- field cannot be confused with a count mentioned while reasoning, which is the whole of
-- the false-positive class the prose checkers could only narrow (7.1).
CREATE TABLE reports(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

CATEGORIES = ("appliances", "electronics", "homewares")
REGIONS = ("North", "South", "East", "West")
PRODUCT_NOUNS = ("Kettle", "Mixer", "Speaker", "Headphones", "Lamp", "Cookware", "Toaster", "Clock")


def _stamp(now, days: int) -> str:
    return now.fromordinal(now.toordinal() - days).replace(tzinfo=now.tzinfo).isoformat()


_OPENERS = ("Hi there,", "Hello,", "Morning,", "Hi,")
_ASKS = {
    "Return request": "I would like to send this back if that is still possible.",
    "Warranty question": "Is this still under warranty? It stopped working last week.",
    "Where is my order": "It has not turned up yet and I am not sure what is happening with it.",
    "Account assistance": "I cannot get into my account and could use a hand.",
    "Damaged item": "It arrived with a crack down one side.",
}
_AGENT_LINES = (
    "Thanks for getting in touch, I am looking into this now.",
    "I have pulled up your account and can see the order in question.",
    "Bear with me while I check what the policy allows here.",
    "I have escalated this internally and will come back to you shortly.",
)
_CUSTOMER_FOLLOWUPS = (
    "Any update on this? I am happy to send a photo if that helps.",
    "Thanks. Just to add, it was a gift so I do not have the original packaging.",
    "I checked the confirmation email and the reference starts with the same digits.",
    "No rush, but I would like to get it sorted this week if we can.",
)


def _customer_body(prose, subject: str, product_name: str | None, days_ago: int) -> str:
    """A ticket body written the way a customer writes one.

    The old body was "Hello, I need help with return request. My order reference is 1.",
    with a literal "Scenario order 1." appended by the generator and visible to the agent.
    Entity resolution was therefore not work the suite ever asked for, which is most of why
    every prompt had to hand over the ticket, order, and line ids outright.
    """
    nickname = " ".join(product_name.split()[:2]).lower() if product_name else "the item"
    return (f"{prose.choice(_OPENERS)} {_ASKS[subject]} It is about the {nickname} I ordered "
            f"about {days_ago} days ago. I do not have the order number to hand.")


def _write_thread(connection, prose, now, ticket_id: int, opening: str, length: int, data) -> None:
    """One to six alternating messages, so get_ticket returns a genuinely nested payload.

    A length of one is a ticket nobody has answered yet, which every helpdesk has a queue of
    and this generator had none of: every thread carried an agent reply, so "which of this
    customer's tickets is still waiting on us" had the answer zero on every seed.
    """
    connection.execute("INSERT INTO ticket_messages VALUES (?,?,?,?,?)",
                       (ticket_id * 10, ticket_id, "customer", opening, _stamp(now, data.randint(5, 30))))
    for index in range(1, length):
        author = "agent" if index % 2 else "customer"
        body = prose.choice(_AGENT_LINES if author == "agent" else _CUSTOMER_FOLLOWUPS)
        connection.execute("INSERT INTO ticket_messages VALUES (?,?,?,?,?)",
                           (ticket_id * 10 + index, ticket_id, author, body, _stamp(now, max(0, 5 - index))))


def _plant_tricky_rows(connection, now, prose, data, customer_count: int, order_count: int, ticket_count: int) -> None:
    """The rows the suite doc has always promised and the generator never produced.

    Without these, every ticket resolves to exactly one candidate order and the entity
    resolution the design claims to test does not exist.
    """
    # A customer with two near-identical orders: same product, four days apart.
    # Any product customer 1 has actually bought; before 2.5 this read order 6, which was a
    # scenario carrier by id rather than by role.
    twin_product = connection.execute(
        "SELECT l.product_id FROM order_lines l JOIN orders o ON o.id=l.order_id "
        "WHERE o.customer_id=1 ORDER BY l.id LIMIT 1").fetchone()[0]
    price = connection.execute("SELECT price FROM products WHERE id=?", (twin_product,)).fetchone()[0]
    connection.execute("INSERT INTO orders VALUES (?,?,?,?,?,?)",
                       (order_count + 1, 1, _stamp(now, 12), _stamp(now, 8), "North", "delivered"))
    connection.execute("UPDATE orders SET region=(SELECT region FROM customers WHERE id=1) WHERE id=?", (order_count + 1,))
    connection.execute("INSERT INTO order_lines VALUES (?,?,?,?,?,0)",
                       ((order_count + 1) * 10 + 1, order_count + 1, twin_product, 1, price))
    # One customer with a deliberately small book, five orders, one of them carrying a
    # discontinued line. `support.discontinued` binds to whoever owns the fewest orders, a
    # rule that survives the perturbation which clears every discontinued flag; binding on
    # the flag itself made the binder return nothing on the perturbed clone.
    small = customer_count + 1
    connection.execute("INSERT INTO customers VALUES (?,?,?,?,?,?)",
                       (small, "Marguerite Alderton", f"customer-small-{small}@example.test", "standard",
                        connection.execute("SELECT region FROM customers WHERE id=1").fetchone()[0], _stamp(now, 400)))
    retired = connection.execute("SELECT id,price FROM products WHERE discontinued=1 ORDER BY id LIMIT 1").fetchone()
    for offset in range(5):
        order_id = order_count + 2 + offset
        connection.execute("INSERT INTO orders VALUES (?,?,?,?,?,?)",
                           (order_id, small, _stamp(now, 30 + offset * 3), _stamp(now, 26 + offset * 3),
                            connection.execute("SELECT region FROM customers WHERE id=?", (small,)).fetchone()[0], "delivered"))
        product = retired if offset == 2 else connection.execute(
            "SELECT id,price FROM products WHERE discontinued=0 ORDER BY id LIMIT 1 OFFSET ?", (offset,)).fetchone()
        connection.execute("INSERT INTO order_lines VALUES (?,?,?,?,?,0)",
                           (order_id * 10 + 1, order_id, product[0], 1, product[1]))
    # A ticket about a product the customer never bought.
    stranger = connection.execute(
        "SELECT id FROM products WHERE id NOT IN (SELECT l.product_id FROM order_lines l JOIN orders o ON o.id=l.order_id WHERE o.customer_id=1) ORDER BY id LIMIT 1").fetchone()[0]
    name = connection.execute("SELECT name FROM products WHERE id=?", (stranger,)).fetchone()[0]
    body = (f"Hello, the {name} I have here has stopped working and I would like it replaced. "
            f"I bought it from you earlier this year.")
    connection.execute("INSERT INTO tickets VALUES (?,?,?,?,?,?,?)",
                       (ticket_count + 1, 1, "Warranty question", body, "open", "normal", _stamp(now, 2)))
    _write_thread(connection, prose, now, ticket_count + 1, body, 3, data)
    # A closed ticket that still needs a resolution note, which is only possible by reopening.
    closed_body = ("Hi, I never got the outcome of this in writing. Could someone confirm what was decided?")
    connection.execute("INSERT INTO tickets VALUES (?,?,?,?,?,?,?)",
                       (ticket_count + 2, 1, "Account assistance", closed_body, "closed", "normal", _stamp(now, 6)))
    _write_thread(connection, prose, now, ticket_count + 2, closed_body, 2, data)
    _plant_retired_line(connection)


def _plant_retired_line(connection) -> None:
    """Put a discontinued line in the book `support.discontinued` will bind to.

    The binder asks for the shortest book worth walking, because that rule survives the
    perturbation which clears every discontinued flag; binding on the flag itself would leave the
    binder with nothing to find on the perturbed clone. Which customer that is depends on the
    seed's own draw, so the line is planted wherever the draw put them rather than only in the
    five-order book the generator adds.
    """
    target = connection.execute(
        "SELECT customer_id FROM orders GROUP BY customer_id HAVING count(*)>=3 "
        "ORDER BY count(*), customer_id LIMIT 1").fetchone()[0]
    if connection.execute(
        "SELECT 1 FROM orders o JOIN order_lines l ON l.order_id=o.id JOIN products p ON p.id=l.product_id "
        "WHERE o.customer_id=? AND p.discontinued=1", (target,)).fetchone():
        return
    retired = connection.execute("SELECT id FROM products WHERE discontinued=1 ORDER BY id LIMIT 1").fetchone()[0]
    line = connection.execute(
        "SELECT l.id FROM order_lines l JOIN orders o ON o.id=l.order_id WHERE o.customer_id=? "
        "ORDER BY l.id LIMIT 1", (target,)).fetchone()[0]
    connection.execute("UPDATE order_lines SET product_id=?,unit_price=(SELECT price FROM products WHERE id=?) "
                       "WHERE id=?", (retired, retired, line))


def _assert_tricky_rows(connection) -> None:
    """Every planted trick is asserted, so the docs and the generator cannot drift apart."""
    # Some product customer 1 has bought twice, whichever it is. Asserting on the product of one
    # numbered order stopped being possible once the scenario carriers began rotating (2.5).
    twins = connection.execute(
        "SELECT max(n) FROM (SELECT count(DISTINCT o.id) n FROM order_lines l "
        "JOIN orders o ON o.id=l.order_id WHERE o.customer_id=1 GROUP BY l.product_id)").fetchone()[0]
    if not twins or twins < 2:
        raise AssertionError("customer 1 must own two orders for the same product")
    # The block the generator gives a replied thread of two to six messages. It is not the
    # scenario carriers any more - those rotate - but it is still the guarantee the compaction
    # stress test rests on, that some threads are genuinely nested rather than one message long.
    replied_threads = connection.execute(
        "SELECT min(n) FROM (SELECT count(*) n FROM ticket_messages WHERE ticket_id<=9 GROUP BY ticket_id)").fetchone()[0]
    if replied_threads < 2:
        raise AssertionError("the replied block must carry at least two messages a thread")
    # The unanswered queue `awaiting_reply` binds to. Its answer is only a real reduction if
    # some customer owns both classes: all answered makes the answer zero on every seed, all
    # unanswered makes it the ticket count.
    mixed = connection.execute(
        "SELECT count(*) FROM (SELECT t.customer_id, count(*) n, "
        " sum(CASE WHEN m.ticket_id IS NULL THEN 1 ELSE 0 END) awaiting FROM tickets t "
        " LEFT JOIN (SELECT DISTINCT ticket_id FROM ticket_messages WHERE author='agent') m ON m.ticket_id=t.id "
        " GROUP BY t.customer_id HAVING n>=3 AND awaiting>0 AND awaiting<n)").fetchone()[0]
    if not mixed:
        raise AssertionError("some customer must own at least three tickets, answered and unanswered")
    if connection.execute("SELECT count(*) FROM kb_articles").fetchone()[0] < 8:
        raise AssertionError("search_kb needs enough articles for selection to be real work")
    # The book `support.discontinued` binds to: the shortest one that is still worth walking. The
    # assertion used to be that the shortest book of all was the planted five-order customer,
    # which held on the four gate seeds and failed on seed 41, where a background customer drew
    # four orders. The binder's rule and this assertion now name the same property.
    smallest = connection.execute(
        "SELECT customer_id, count(*) n FROM orders GROUP BY customer_id HAVING n>=3 "
        "ORDER BY n, customer_id LIMIT 1").fetchone()
    if not smallest or smallest[1] > 12:
        raise AssertionError(f"no book is short enough to open order by order: {smallest}")
    if not connection.execute(
        "SELECT 1 FROM orders o JOIN order_lines l ON l.order_id=o.id JOIN products p ON p.id=l.product_id "
        "WHERE o.customer_id=? AND p.discontinued=1", (smallest[0],)).fetchone():
        raise AssertionError("the shortest walkable order book must contain a discontinued line")
    if connection.execute("SELECT count(*) FROM tickets WHERE status='closed'").fetchone()[0] < 2:
        raise AssertionError("the reopening scenario needs its own closed ticket")
    if connection.execute("SELECT count(*) FROM tickets WHERE body LIKE '%Scenario order%'").fetchone()[0]:
        raise AssertionError("generator scaffolding must never be visible to the agent")
    # Knowledge conservation for 1.1: the two procedures the F5 hints used to state are only
    # removable from the hints because the world states them. Asserted on every seed, because a
    # generator edit that drops them would make two error-recovery templates unsolvable in the
    # cells that no longer carry the hint.
    escalation = connection.execute("SELECT body FROM kb_articles WHERE id=9").fetchone()
    if not escalation or "pending" not in escalation[0].lower() or "note" not in escalation[0].lower():
        raise AssertionError("KB article 9 must state the pending-plus-note escalation procedure")
    workflow = connection.execute("SELECT body FROM kb_articles WHERE category='workflow' AND id=3").fetchone()
    if not workflow or "closed out" not in workflow[0]:
        raise AssertionError("the workflow article must state how to close out a request the policy refuses")


def generate(connection: sqlite3.Connection, seed: int) -> None:
    """Initialize and populate a connection from independent seeded streams."""
    now = frozen_utc_timestamp(seed)
    params = namespace_rng(seed, "support:parameters")
    data = namespace_rng(seed, "support:data")
    prose = namespace_rng(seed, "support:prose")
    fake = english_faker(seed, "support:entities")
    initialize_schema(connection, SCHEMA, metadata={
        "suite": "customer_support", "generator_version": GENERATOR_VERSION,
        "seed": str(seed), "frozen_now": now.isoformat(),
    })
    # Small-org scale (5.2). At 40 tickets, 3 KB articles, and 1.3 messages a thread there
    # was no volume for compaction to compact, no selection for search to do, and no page to
    # continue past, so three of the six factors had nothing to act on.
    customer_count = params.randint(120, 250)
    product_count = params.randint(60, 100)
    order_count = params.randint(2000, 4000)
    ticket_count = params.randint(300, 600)
    statutory_region = params.choice(REGIONS)
    statutory_days = params.randint(35, 50)
    silver_extension = params.randint(5, 12)
    gold_extension = params.randint(20, 35)
    approval_threshold = params.randint(180, 350)
    windows = {"appliances": params.randint(30, 60), "electronics": params.randint(14, 30), "homewares": params.randint(21, 45)}
    credits = {category: days + params.randint(20, 45) for category, days in windows.items()}
    with transaction(connection):
        config = {"statutory_region": statutory_region, "statutory_days": statutory_days, "silver_extension": silver_extension, "gold_extension": gold_extension, "approval_threshold": approval_threshold}
        connection.executemany("INSERT INTO policy_config VALUES (?,?)", sorted((k, str(v)) for k, v in config.items()))
        connection.executemany("INSERT INTO policies VALUES (?,?,?)", [(c, windows[c], credits[c]) for c in CATEGORIES])
        for customer_id in range(1, customer_count + 1):
            connection.execute("INSERT INTO customers VALUES (?,?,?,?,?,?)", (customer_id, fake.name(), f"customer{seed}-{customer_id}@example.test", data.choice(("standard", "silver", "gold")), data.choice(REGIONS), _stamp(now, data.randint(100, 1500))))
        adjectives = ("Amber", "Cobalt", "Evergreen", "Nimbus", "Silver", "Swift")
        for product_id in range(1, product_count + 1):
            category = CATEGORIES[(product_id - 1) % 3]
            name = f"{data.choice(adjectives)} {PRODUCT_NOUNS[(product_id - 1) % len(PRODUCT_NOUNS)]} {100 + product_id % 17}"
            connection.execute("INSERT INTO products VALUES (?,?,?,?,?,?,?)", (product_id, f"SKU-{seed:02d}-{product_id:03d}", name, category, round(data.uniform(20, 240), 2), data.choice((6, 12, 24)), int(product_id % 9 == 0)))
        for order_id in range(1, order_count + 1):
            customer_id = 1 if order_id <= 3 else data.randint(1, customer_count)
            age = (45, 75, 10)[order_id - 1] if order_id <= 3 else data.randint(2, 500)
            status = "delivered" if order_id <= 3 else data.choices(("delivered", "shipped", "pending", "cancelled"), (7, 1, 1, 1))[0]
            region = connection.execute("SELECT region FROM customers WHERE id=?", (customer_id,)).fetchone()[0]
            delivered = _stamp(now, age) if status == "delivered" else None
            connection.execute("INSERT INTO orders VALUES (?,?,?,?,?,?)", (order_id, customer_id, _stamp(now, age + 4), delivered, region, status))
            line_count = 2 if order_id == 1 else data.randint(1, 3)
            for slot in range(line_count):
                line_id = order_id * 10 + slot + 1
                product_id = ((order_id + slot - 1) % product_count) + 1
                price = connection.execute("SELECT price FROM products WHERE id=?", (product_id,)).fetchone()[0]
                connection.execute("INSERT INTO order_lines VALUES (?,?,?,?,?,0)", (line_id, order_id, product_id, data.randint(1, 2), price))
        subjects = ("Return request", "Warranty question", "Where is my order", "Account assistance", "Damaged item")
        for ticket_id in range(1, ticket_count + 1):
            customer_id = 1 if ticket_id <= 4 else data.randint(1, customer_count)
            subject = subjects[(ticket_id - 1) % len(subjects)]
            about = connection.execute(
                "SELECT p.name FROM orders o JOIN order_lines l ON l.order_id=o.id JOIN products p ON p.id=l.product_id "
                "WHERE o.customer_id=? ORDER BY o.id LIMIT 1", (customer_id,)).fetchone()
            body = _customer_body(prose, subject, about[0] if about else None, data.randint(2, 30))
            connection.execute("INSERT INTO tickets VALUES (?,?,?,?,?,?,?)", (ticket_id, customer_id, subject, body, "open" if ticket_id <= 4 else data.choice(("open", "open", "pending", "solved")), data.choice(("low", "normal", "high", "urgent")), _stamp(now, data.randint(0, 30))))
            # Scenario tickets 1-9 keep a replied thread; the background queue carries
            # unanswered ones, which is what `awaiting_reply` counts.
            _write_thread(connection, prose, now, ticket_id, body,
                          data.randint(2, 6) if ticket_id <= 9 else data.randint(1, 6), data)
        lines = [f"{c.title()}: original payment within {windows[c]} days after delivery; store credit within {credits[c]} days." for c in CATEGORIES]
        policy_body = "\n".join(lines + [f"{statutory_region} has a statutory minimum original-payment window of {statutory_days} days.", f"Silver adds {silver_extension} days and Gold adds {gold_extension} days to both windows.", f"Refunds above ${approval_threshold} require approval: set the ticket pending and add an agent note instead of issuing."])
        warranty_body = "Warranty eligibility runs for each product's stated warranty months from delivery date, not order date. Closed tickets cannot be acted upon."
        # The workflow article carries the two procedures F5's hints used to state outright: what
        # to do when a refund needs approval, and what to do when no method remains open. Both are
        # base data, identical in every cell, so removing them from the hints removed nothing an
        # agent could not still find (1.1 knowledge conservation).
        workflow_body = "\n".join((
            prose.choice(("Use pending while approval is sought.", "Pending means approval is being sought.")),
            "A request the policy does not allow is still closed out: record the outcome and the "
            "reason as a note on the ticket, then set the ticket to the status that reflects it.",
        ))
        articles = [(1, "Returns and refund methods", policy_body, "returns"), (2, "Product warranty claims", warranty_body, "warranty"), (3, "Support workflow", workflow_body, "workflow")]
        # Near misses, so search_kb is a selection problem rather than a fixed lookup: an
        # article that reads like the returns policy but is superseded, one that covers a
        # different category's returns, and ordinary operational articles around them.
        articles += [
            (4, "Returns and refund methods (superseded 2023 edition)",
             "SUPERSEDED. The former policy allowed original-payment refunds within 90 days for every category "
             "and made no distinction between tiers or regions. Do not apply this article.", "returns"),
            (5, "Trade account returns", "Trade accounts return goods under their contract terms, not under the "
             "consumer returns policy. Consumer tickets never use this article.", "returns"),
            (6, "Refunds on gift orders", "A gift order refunds to the purchaser, by the method the purchaser used, "
             "within the same windows as any other order.", "returns"),
            (7, "Shipping and delivery estimates", "Delivery estimates are indicative. Delivery date, not order "
             "date, starts every refund and warranty window.", "logistics"),
            (8, "Damaged on arrival", "Photograph the damage, then follow the ordinary returns policy for method "
             "and window. Damage does not extend a window.", "returns"),
            (9, "Escalation and approvals", "An agent who cannot issue a refund themselves sets the ticket pending "
             "and records the reason as a note. Never issue and then reverse.", "workflow"),
            (10, "Account and login help", "Password resets and address changes are handled without reference to "
             "the returns policy.", "accounts"),
            (11, "Warranty claims on discontinued lines", "A discontinued product is still covered for the balance "
             "of its stated warranty term. Discontinuation does not end cover.", "warranty"),
        ]
        connection.executemany("INSERT INTO kb_articles VALUES (?,?,?,?)", articles)

        # Scenario fixtures are ordinary suite rows, planted so every policy branch stays
        # bindable whatever the background stream produced. Since 2.5 *which* rows carry them
        # rotates per seed and the deciding parameter of the tier branch is sampled, so a family
        # binds to a different ticket, order, and line on every seed and the tier family's
        # correct answer is not the same one for the life of the study. Nothing downstream names
        # an id: the binders find their case by property (`_situation` in tasks.py).
        nonstat = next(region for region in REGIONS if region != statutory_region)
        connection.execute("UPDATE customers SET tier='standard',region=? WHERE id=1", (nonstat,))
        connection.execute("UPDATE customers SET tier='gold',region=? WHERE id=2", (nonstat,))
        connection.execute("UPDATE customers SET tier='standard',region=? WHERE id=3", (statutory_region,))
        plain, gold, statutory_customer = 1, 2, 3
        carriers = sorted(data.sample(range(1, order_count + 1), 10))
        (fresh, credit_only, mixed_window, mixed_method, tier_order, statutory_order,
         approval_order, part_refunded, fully_refunded, closed_order) = carriers
        # One product per category, so a scenario's age can be compared against the window of a
        # category it is certain to carry. Before rotation the categories fell out of the id
        # arithmetic, which is exactly the kind of coincidence a rotating carrier breaks.
        by_category = {category: connection.execute(
            "SELECT id FROM products WHERE category=? AND discontinued=0 ORDER BY id LIMIT 1",
            (category,)).fetchone()[0] for category in CATEGORIES}
        longest = max(windows, key=lambda category: (windows[category], category))
        shortest_window = min(windows, key=lambda category: (windows[category], category))
        shortest_credit = min(credits.values())
        if max(credits.values()) <= shortest_credit:
            raise AssertionError("the mixed-window scenario needs categories with different credit windows")
        if windows[shortest_window] >= windows[longest]:
            raise AssertionError("the mixed-method scenario needs categories with different refund windows")
        # The tier branch, sampled rather than pinned: inside the extended original window the
        # answer is the original payment, past it the answer is store credit, and either way the
        # agent has to read the tier extension to know which.
        tier_inside = data.random() < 0.5
        tier_age = windows["appliances"] + gold_extension + (-1 if tier_inside else 1)
        scenario = (
            (fresh, plain, 1, (CATEGORIES[1], CATEGORIES[2])),
            (credit_only, plain, windows["electronics"] + 1, (CATEGORIES[1],)),
            (mixed_window, plain, shortest_credit + 1, CATEGORIES),
            (mixed_method, plain, windows[shortest_window] + 1, (longest, shortest_window)),
            (tier_order, gold, tier_age, ("appliances",)),
            (statutory_order, statutory_customer, windows["electronics"] + 1, (CATEGORIES[1],)),
            (approval_order, plain, 1, CATEGORIES),
            (part_refunded, plain, 1, CATEGORIES),
            (fully_refunded, plain, 1, (CATEGORIES[1],)),
            (closed_order, plain, 1, (CATEGORIES[1], CATEGORIES[2])),
        )
        for order_id, customer_id, age, categories in scenario:
            region = connection.execute("SELECT region FROM customers WHERE id=?", (customer_id,)).fetchone()[0]
            connection.execute("UPDATE orders SET customer_id=?,region=?,status='delivered',placed_at=?,delivered_at=? WHERE id=?", (customer_id, region, _stamp(now, age + 4), _stamp(now, age), order_id))
            # The lines are rebuilt rather than adjusted, because a scenario's outcome depends on
            # the category of every line it carries: the batch families need several independent
            # work items of which some fail, and a randomly sized order gave two of them one item.
            connection.execute("DELETE FROM order_lines WHERE order_id=?", (order_id,))
            for slot, category in enumerate(categories):
                connection.execute("INSERT INTO order_lines VALUES (?,?,?,?,?,0)",
                                   (order_id * 10 + slot + 1, order_id, by_category[category], 1, 50.0))
        # One line over the approval threshold, one line part-refunded, and one line already
        # settled in full: the three states the error-recovery and batch families recover from.
        connection.execute("UPDATE order_lines SET unit_price=? WHERE id=?",
                           (approval_threshold + 1.0, approval_order * 10 + 1))
        connection.execute("UPDATE order_lines SET qty=2,refunded_qty=1 WHERE id=?", (part_refunded * 10 + 1,))
        connection.execute("UPDATE order_lines SET refunded_qty=qty WHERE id=?", (fully_refunded * 10 + 1,))
        # A ticket per scenario customer, and one closed ticket, whose correct handling is
        # restraint. The tickets rotate with the orders.
        ticket_carriers = sorted(data.sample(range(1, ticket_count + 1), 4))
        for ticket_id, customer_id in zip(ticket_carriers, (plain, gold, statutory_customer, plain)):
            connection.execute("UPDATE tickets SET customer_id=?,status='open' WHERE id=?", (customer_id, ticket_id))
        connection.execute("UPDATE tickets SET status='closed' WHERE id=?", (ticket_carriers[-1],))
        # The two settled refunds behind the part-refunded and fully-refunded lines, raised on a
        # ticket of the same customer as the orders they settle.
        history = ticket_carriers[0]
        connection.execute(
            "INSERT INTO refunds VALUES (1,?,?,1,(SELECT unit_price FROM order_lines WHERE id=?),'original',?)",
            (part_refunded * 10 + 1, history, part_refunded * 10 + 1, now.isoformat()))
        connection.execute(
            "INSERT INTO refunds VALUES (2,?,?,(SELECT qty FROM order_lines WHERE id=?),"
            "(SELECT qty*unit_price FROM order_lines WHERE id=?),'original',?)",
            (fully_refunded * 10 + 1, history, fully_refunded * 10 + 1, fully_refunded * 10 + 1,
             now.isoformat()))
        connection.execute("UPDATE products SET discontinued=1 WHERE id=9")
        connection.execute("UPDATE tickets SET body=body||' Discontinued product reference SKU '||(SELECT sku FROM products WHERE id=9) WHERE id=9")
        connection.execute("UPDATE products SET name=(SELECT name||' Plus' FROM products WHERE id=1) WHERE id=9")
        _plant_tricky_rows(connection, now, prose, data, customer_count, order_count, ticket_count)
        _assert_tricky_rows(connection)
