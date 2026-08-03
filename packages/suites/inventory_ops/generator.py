"""Seeded normalized data generator for the inventory operations suite."""

import sqlite3

from packages.core.determinism import frozen_utc_timestamp, namespace_rng, shifted
from packages.core.faker import english_faker, product_name
from packages.core.store import initialize_schema

SCHEMA = """
CREATE TABLE products(id TEXT PRIMARY KEY, sku TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
 category TEXT NOT NULL, unit_volume INTEGER NOT NULL CHECK(unit_volume > 0),
 discontinued INTEGER NOT NULL CHECK(discontinued IN (0,1)), replacement_product_id TEXT REFERENCES products(id),
 reorder_threshold INTEGER NOT NULL CHECK(reorder_threshold >= 0));
CREATE TABLE warehouses(id TEXT PRIMARY KEY, name TEXT NOT NULL, region TEXT NOT NULL,
 capacity_units INTEGER NOT NULL CHECK(capacity_units > 0));
CREATE TABLE stock(warehouse_id TEXT REFERENCES warehouses(id), product_id TEXT REFERENCES products(id),
 qty_on_hand INTEGER NOT NULL CHECK(qty_on_hand >= 0), qty_reserved INTEGER NOT NULL CHECK(qty_reserved >= 0 AND qty_reserved <= qty_on_hand),
 PRIMARY KEY(warehouse_id, product_id));
CREATE TABLE orders(id TEXT PRIMARY KEY, region TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','allocated','picking','shipped','cancelled')), placed_at TEXT NOT NULL);
CREATE TABLE order_lines(order_id TEXT REFERENCES orders(id) ON DELETE CASCADE, product_id TEXT REFERENCES products(id),
 qty INTEGER NOT NULL CHECK(qty > 0), PRIMARY KEY(order_id, product_id));
CREATE TABLE allocations(order_id TEXT PRIMARY KEY REFERENCES orders(id), warehouse_id TEXT NOT NULL REFERENCES warehouses(id), created_at TEXT NOT NULL);
CREATE TABLE transfers(id TEXT PRIMARY KEY, from_warehouse TEXT REFERENCES warehouses(id), to_warehouse TEXT REFERENCES warehouses(id),
 product_id TEXT REFERENCES products(id), qty INTEGER NOT NULL CHECK(qty > 0),
 status TEXT NOT NULL CHECK(status IN ('draft','in_transit','received')));
CREATE TABLE suppliers(id TEXT PRIMARY KEY, name TEXT NOT NULL, lead_time_days INTEGER NOT NULL CHECK(lead_time_days BETWEEN 1 AND 60));
CREATE TABLE supplier_products(supplier_id TEXT REFERENCES suppliers(id), product_id TEXT REFERENCES products(id), PRIMARY KEY(supplier_id, product_id));
CREATE TABLE purchase_orders(id TEXT PRIMARY KEY, supplier_id TEXT REFERENCES suppliers(id), product_id TEXT REFERENCES products(id),
 qty INTEGER NOT NULL CHECK(qty > 0), status TEXT NOT NULL CHECK(status IN ('ordered','received','cancelled')), eta TEXT NOT NULL);
CREATE TABLE reports(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class InventoryOpsGenerator:
    version = "2"

    def generate(self, connection: sqlite3.Connection, seed: int) -> None:
        generate(connection, seed)


def generate(connection: sqlite3.Connection, seed: int) -> None:
    rng = namespace_rng(seed, "inventory-ops:params")
    fake = english_faker(seed, "inventory-ops")
    now = frozen_utc_timestamp(seed)
    initialize_schema(connection, SCHEMA, metadata={
        "suite": "inventory_ops", "generator_version": "3", "seed": str(seed),
        "frozen_now": now.isoformat(),
    })
    # Enterprise-plausible small-org scale. Compaction, aggregation, and pagination all pay
    # in proportion to data volume, and at 27 products over 4 warehouses there was no volume
    # to pay on: the stock matrix barely filled one page, so no read ever had to be reduced
    # before it reached context and no factor had anything to work with.
    product_count = rng.randint(100, 150)
    warehouse_count = rng.randint(12, 16)
    order_count = rng.randint(2000, 3000)
    regions = ("north", "south", "east", "west")
    # 2.5: the six products the scenarios are built on are drawn per seed rather than being
    # `prod_001` to `prod_006`. Which two are discontinued, which one is a replacement, and which
    # one the transfer scenarios move therefore change with the seed, where before they were the
    # same three SKUs for the life of the study.
    scenario = sorted(rng.sample(range(product_count), 6))
    retired, unreplaceable, replacement, moved, sourced, decoy = scenario
    products = []
    for index in range(product_count):
        product_id = f"prod_{index + 1:03d}"
        products.append(product_id)
        connection.execute(
            "INSERT INTO products VALUES(?,?,?,?,?,?,?,?)",
            (product_id, f"SKU-{seed:02d}-{index + 1:04d}", product_name(seed, f"inventory-product:{index}"),
             ("electronics", "home", "office", "outdoors")[index % 4], rng.randint(1, 8),
             int(index in (retired, unreplaceable)), None, rng.randint(8, 30)),
        )
    connection.execute("UPDATE products SET replacement_product_id=? WHERE id=?",
                       (products[replacement], products[retired]))
    warehouses = []
    for index in range(warehouse_count):
        warehouse_id = f"wh_{index + 1:02d}"
        warehouses.append(warehouse_id)
        # Capacity is storage volume, so it can only be drawn once the site's stock exists:
        # `_plant_capacity` replaces this placeholder with a figure derived from what the
        # warehouse actually holds. A capacity drawn independently of the stock, as this used
        # to be, put every site three to six times over its own limit (2.6).
        connection.execute("INSERT INTO warehouses VALUES(?,?,?,?)", (
            warehouse_id, f"{fake.city()} Distribution", regions[index % 4], 1))
    # Which site is pushed against its limit, which has the room to take what leaves it, and
    # which holds an inbound it can put away, are also drawn per seed (2.5).
    sites = _role_sites(rng, warehouses)
    # Not every site carries every SKU. A full matrix is the cross-join tell: it makes "is this
    # product stocked here" a question with one answer everywhere, and it makes the stock matrix
    # exactly warehouses times products. Coverage is 60 to 85 percent, with two guarantees that
    # keep the planted scenarios feasible: the six scenario products are stocked everywhere, and
    # every product is stocked at one site per region so a regional allocation always exists.
    by_region: dict[str, list[str]] = {}
    for warehouse_id, region in connection.execute("SELECT id,region FROM warehouses ORDER BY id"):
        by_region.setdefault(region, []).append(warehouse_id)
    for pi, product_id in enumerate(products):
        required = {rng.choice(sites_in_region) for sites_in_region in by_region.values()}
        for warehouse_id in warehouses:
            if pi not in scenario and warehouse_id not in required and rng.random() > 0.75:
                continue
            qty = rng.randint(12, 65)
            # The planted shortage: the tight site holds one unit of the product the shortage
            # order asks four of, so the obvious in-region allocation is refused.
            if pi == moved and warehouse_id == sites["tight"]:
                qty = 1
            connection.execute("INSERT INTO stock VALUES(?,?,?,0)", (warehouse_id, product_id, qty))
    # Not every SKU has a supplier either: a catalogue that is fully sourced makes "who can
    # supply this" a question the answer to which is always yes. The scenario products keep a
    # supplier, because the replenishment scenarios bind to them.
    for index in range(4):
        supplier_id = f"sup_{index + 1:02d}"
        connection.execute("INSERT INTO suppliers VALUES(?,?,?)", (supplier_id, fake.company(), rng.randint(2, 21)))
        for pi, product_id in enumerate(products):
            if pi not in scenario and rng.random() > 0.85:
                continue
            if pi % 4 == index or pi % 7 == index:
                connection.execute("INSERT INTO supplier_products VALUES(?,?)", (supplier_id, product_id))
    _assert_sourced(connection, [products[index] for index in (replacement, moved, sourced, decoy)])
    order_rng = namespace_rng(seed, "inventory-ops:orders")
    for index in range(order_count):
        order_id = f"ord_{index + 1:04d}"
        region = regions[index % 4]
        # The first forty orders stay pending and current, because every allocation scenario
        # binds inside that block. The rest carry a status mix and a ninety-day spread of
        # placement dates: a book where every order is pending and placed at the frozen instant
        # has no history to ask questions about, and it makes status and age readable off any
        # single row.
        if index < PENDING_BLOCK:
            status, age = "pending", 0
        else:
            status = order_rng.choices(("pending", "allocated", "picking", "shipped", "cancelled"),
                                       (5, 2, 1, 3, 1))[0]
            age = order_rng.randint(0, 90)
        connection.execute("INSERT INTO orders VALUES(?,?,?,?)", (
            order_id, region, status, shifted(now, days=-age).isoformat()))
        choices = [products[(index * 3) % product_count]]
        if index % 5 == 0:
            choices.append(products[(index * 3 + 5) % product_count])
        for product_id in choices:
            connection.execute("INSERT INTO order_lines VALUES(?,?,?)", (order_id, product_id, order_rng.randint(1, 3)))
    # Which orders carry the scenarios rotates too, so a family binds a different order on every
    # seed. Three carry a planted blocker and the rest are candidates for the standing allocation.
    carriers = [f"ord_{index + 1:04d}" for index in sorted(order_rng.sample(range(PENDING_BLOCK), 8))]
    shortage_order, replace_order, drop_order = carriers[:3]
    # Plant a shortage, a replaceable and an unreplaceable discontinued line, and inbound capacity tension.
    connection.execute(
        "UPDATE order_lines SET product_id=?, qty=4 WHERE order_id=? AND product_id="
        "(SELECT product_id FROM order_lines WHERE order_id=? ORDER BY product_id LIMIT 1)",
        (products[moved], shortage_order, shortage_order))
    connection.execute("INSERT OR IGNORE INTO order_lines VALUES(?,?,1)", (replace_order, products[retired]))
    connection.execute("INSERT OR IGNORE INTO order_lines VALUES(?,?,1)", (drop_order, products[unreplaceable]))
    connection.execute("INSERT INTO transfers VALUES('tr_seed_draft',?,?,?,1,'draft')",
                       (sites["tight"], sites["spare"], products[moved]))
    _plant_transfers(connection, rng, warehouses, products, scenario)
    allocated_order = _plant_allocation(connection, carriers[3:])
    _plant_capacity(connection, rng, sites, products[moved], products[replacement], scenario)

    assert connection.execute("SELECT count(*) FROM stock WHERE qty_reserved>0").fetchone()[0] > 0
    assert connection.execute("SELECT status FROM orders WHERE id=?", (allocated_order,)).fetchone()[0] == "allocated"
    assert connection.execute("SELECT count(*) FROM order_lines l JOIN products p ON p.id=l.product_id "
                              "WHERE p.discontinued=1").fetchone()[0] >= 2
    assert connection.execute("SELECT count(*) FROM stock s JOIN products p ON p.id=s.product_id WHERE s.qty_on_hand-s.qty_reserved<p.reorder_threshold").fetchone()[0] > 0
    _assert_texture(connection)
    connection.commit()


# How many orders at the head of the book stay pending and current, which is the block the
# allocation scenarios draw their carriers from.
PENDING_BLOCK = 40


def _role_sites(rng, warehouses: list[str]) -> dict[str, str]:
    """The three sites the capacity scenarios are built on, drawn per seed.

    The tight one is pushed against its limit, the spare one has the room to take what has to
    leave it, and the ready one holds an inbound it can put away. They were `wh_01`, `wh_02`, and
    `wh_03` on every seed until 2.5, which made "which warehouse is over-committed" a fact about
    the fixture rather than about the data.
    """
    tight, spare, ready = rng.sample(warehouses, 3)
    return {"tight": tight, "spare": spare, "ready": ready}


def _assert_sourced(connection: sqlite3.Connection, products: list[str]) -> None:
    """The replenishment scenarios need their products to have a supplier on every seed."""
    for product in products:
        if not connection.execute("SELECT 1 FROM supplier_products WHERE product_id=?", (product,)).fetchone():
            raise AssertionError(f"scenario product {product} has no supplier to replenish it from")


# Where the tight site sits before anything moves, as a percentage of its own capacity: 91 on the
# floor, and a further 12 in transit to it, so it is over-committed on arrival.
TIGHT_FLOOR_PCT = 91
TIGHT_INBOUND_PCT = 12
# The single block of stock that is the lever. At 30 percent of capacity, moving it out takes the
# site from 103 percent committed to 73, which is one transfer rather than five.
BULK_PCT = 30


def _volume(connection: sqlite3.Connection, product: str) -> int:
    return connection.execute("SELECT unit_volume FROM products WHERE id=?", (product,)).fetchone()[0]


def _on_hand_units(connection: sqlite3.Connection, warehouse: str) -> int:
    return connection.execute(
        "SELECT coalesce(sum(s.qty_on_hand*p.unit_volume),0) FROM stock s JOIN products p ON p.id=s.product_id "
        "WHERE s.warehouse_id=?", (warehouse,)).fetchone()[0]


def _capacity(connection: sqlite3.Connection, warehouse: str) -> int:
    return connection.execute("SELECT capacity_units FROM warehouses WHERE id=?", (warehouse,)).fetchone()[0]


def _plant_capacity(connection: sqlite3.Connection, rng, sites: dict[str, str], inbound_product: str,
                    ready_product: str, scenario: list[int]) -> None:
    """Derive each warehouse's capacity from what it holds, then plant the two capacity scenarios.

    Capacity is physical storage volume (2.6), so it is a property of the building and has to be
    drawn against the stock actually standing in it. The previous model made capacity a budget
    consumed by reservations and inbound transfers while on-hand stock consumed nothing, which
    inverted the agent's prior in the one place two templates depend on it: moving stock out
    changed no number, and receiving a truck freed space.

    Two situations are planted on top of the ordinary sites.

    `tr_seed_capacity` is an inbound transfer to a site whose floor has filled since it was
    dispatched, so it cannot be put away: the destination is at 91 percent with 12 percent more in
    transit. Clearing it, and clearing the site's over-commitment, is the same move a coordinator
    would make, which is to send a block of stock somewhere with room first.

    `tr_seed_ready` is the control: an inbound transfer of the same kind at a site that does have
    the room, so "the transfers that are ready to receive" is a question about space rather than
    about status alone.
    """
    tight, spare, ready = sites["tight"], sites["spare"], sites["ready"]
    held = {row[0]: row[1] for row in connection.execute(
        "SELECT w.id, coalesce((SELECT sum(s.qty_on_hand*p.unit_volume) FROM stock s "
        "JOIN products p ON p.id=s.product_id WHERE s.warehouse_id=w.id),0) FROM warehouses w ORDER BY w.id")}
    for warehouse, floor in held.items():
        # A working warehouse runs neither empty nor exactly full. The spare site is deliberately
        # the emptiest, because the tight site's overflow has to have somewhere legal to go.
        utilisation = 40 if warehouse == spare else rng.randint(55, 75)
        connection.execute("UPDATE warehouses SET capacity_units=? WHERE id=?",
                           (max(1, floor * 100 // utilisation), warehouse))
    # The lever is drawn from what the tight site holds, excluding the scenario products, so that
    # moving it disturbs nothing another template is measured against.
    reserved = ",".join("?" * len(scenario))
    bulk = connection.execute(
        "SELECT s.product_id,p.unit_volume FROM stock s JOIN products p ON p.id=s.product_id "
        "WHERE s.warehouse_id=? AND s.qty_reserved=0 AND p.discontinued=0 "
        f"AND s.product_id NOT IN ({reserved}) "
        "ORDER BY p.unit_volume DESC, s.product_id LIMIT 1",
        (tight, *(f"prod_{index + 1:03d}" for index in scenario))).fetchone()
    # Solve for the block that is BULK_PCT of a capacity that is itself defined by the floor the
    # block is part of: with the floor at 91 percent, block = 0.4924 times the site's other stock.
    floor_before = held[tight]
    bulk_qty = max(1, floor_before * 4924 // 10000 // bulk[1])
    connection.execute("UPDATE stock SET qty_on_hand=qty_on_hand+? WHERE warehouse_id=? AND product_id=?",
                       (bulk_qty, tight, bulk[0]))
    floor = floor_before + bulk_qty * bulk[1]
    capacity = floor * 100 // TIGHT_FLOOR_PCT
    connection.execute("UPDATE warehouses SET capacity_units=? WHERE id=?", (capacity, tight))
    inbound_volume = _volume(connection, inbound_product)
    inbound_qty = max(1, capacity * TIGHT_INBOUND_PCT // 100 // inbound_volume)
    connection.execute("INSERT INTO transfers VALUES('tr_seed_capacity',?,?,?,?,'in_transit')",
                       (spare, tight, inbound_product, inbound_qty))
    ready_volume = _volume(connection, ready_product)
    ready_qty = max(1, _capacity(connection, ready) * 4 // 100 // ready_volume)
    source = next(row[0] for row in connection.execute("SELECT id FROM warehouses ORDER BY id")
                  if row[0] not in (ready, tight))
    connection.execute("INSERT INTO transfers VALUES('tr_seed_ready',?,?,?,?,'in_transit')",
                       (source, ready, ready_product, ready_qty))

    inbound = inbound_qty * inbound_volume
    bulk_volume = bulk_qty * bulk[1]
    if not TIGHT_FLOOR_PCT - 1 <= floor * 100 // capacity <= TIGHT_FLOOR_PCT + 1:
        raise AssertionError(f"{tight} sits at {floor * 100 // capacity} percent on hand, not {TIGHT_FLOOR_PCT}")
    if floor + inbound <= capacity:
        raise AssertionError("the planted inbound must be more volume than the tight site has room for")
    if (floor - bulk_volume + inbound) * 10 >= capacity * 8:
        raise AssertionError("moving the planted block out must be enough to clear the 80 percent line")
    spare_free = _capacity(connection, spare) - _on_hand_units(connection, spare)
    if spare_free < bulk_volume:
        raise AssertionError(f"{spare} has {spare_free} free units, which cannot take the {bulk_volume} that must leave {tight}")
    ready_free = _capacity(connection, ready) - _on_hand_units(connection, ready)
    if ready_free < ready_qty * ready_volume:
        raise AssertionError(f"{ready} cannot put away the transfer planted as receivable")


def _assert_texture(connection: sqlite3.Connection) -> None:
    """The data has to carry the variation the retrieval templates ask about.

    Each of these was a constant before: full stock coverage, one status, one placement date,
    two transfers, and a supplier for everything. A template that asks about a constant has the
    same answer on every seed, which is a template that measures nothing.
    """
    coverage = connection.execute(
        "SELECT count(*)*1.0/((SELECT count(*) FROM warehouses)*(SELECT count(*) FROM products)) FROM stock").fetchone()[0]
    if not 0.5 <= coverage <= 0.95:
        raise AssertionError(f"stock coverage is {coverage:.2f}, outside the plausible sparsity band")
    for region, missing in connection.execute(
        "SELECT w.region, count(*) FROM warehouses w JOIN products p "
        "WHERE NOT EXISTS(SELECT 1 FROM stock s WHERE s.product_id=p.id AND s.warehouse_id IN "
        "(SELECT id FROM warehouses WHERE region=w.region)) GROUP BY w.region"):
        raise AssertionError(f"{missing} products are stocked nowhere in {region}, so no regional allocation exists")
    statuses = dict(connection.execute("SELECT status,count(*) FROM orders GROUP BY status"))
    if len(statuses) < 4 or statuses.get("pending", 0) < 40:
        raise AssertionError(f"the order book needs a status mix with pending work in it, not {statuses}")
    spread = connection.execute("SELECT count(DISTINCT date(placed_at)) FROM orders").fetchone()[0]
    if spread < 30:
        raise AssertionError(f"orders are placed across {spread} days, which is not a book with history")
    transfers = dict(connection.execute("SELECT status,count(*) FROM transfers GROUP BY status"))
    if transfers.get("draft", 0) < 4 or transfers.get("received", 0) < 4 or transfers.get("in_transit", 0) != 2:
        raise AssertionError(f"the transfer book must carry drafts and receipts and exactly two in transit, "
                             f"not {transfers}")
    unsourced = connection.execute(
        "SELECT count(*) FROM products p WHERE NOT EXISTS(SELECT 1 FROM supplier_products WHERE product_id=p.id)").fetchone()[0]
    if not 0 < unsourced < connection.execute("SELECT count(*) FROM products").fetchone()[0] // 3:
        raise AssertionError(f"{unsourced} products have no supplier, which is not a plausible sourcing gap")


def _plant_transfers(connection: sqlite3.Connection, rng, warehouses, products, scenario) -> None:
    """A transfer book with history, not the two rows the scenarios need.

    With two transfers in the whole table, "how many transfers are in transit" had the answer
    one, and the draft the readiness task must leave alone was the only draft in existence, so
    restraint was indistinguishable from doing nothing anywhere.

    Every planted transfer is draft or received.  The two in-transit rows are planted by
    `_plant_capacity` against measured volumes - one that cannot be put away and one that can -
    and a third would move a figure three templates are measured against.
    """
    ordinary = [product for index, product in enumerate(products) if index not in scenario]
    for index in range(24):
        source, destination = rng.sample(warehouses, 2)
        product = rng.choice(ordinary) if ordinary else rng.choice(products)
        held = connection.execute("SELECT qty_on_hand FROM stock WHERE warehouse_id=? AND product_id=?",
                                  (source, product)).fetchone()
        if not held or held[0] < 4:
            continue
        connection.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?)", (
            f"tr_hist_{index + 1:02d}", source, destination, product, rng.randint(1, 3),
            rng.choices(("draft", "received"), (2, 3))[0]))


def _plant_allocation(connection: sqlite3.Connection, candidates: list[str]) -> str:
    """Reserve the first of the candidate orders an in-region warehouse can actually hold.

    Every task about reservations needs stock that is already committed, and a fresh
    seed otherwise reserves nothing.  The reservation is written as ordinary suite
    rows so the engine sees exactly the state a prior allocation would have left.

    2.5: the order is drawn per seed rather than being `ord_0004`, so several candidates are
    offered and the first feasible one takes the role. Nothing downstream names it - the binders
    read the allocation back out of the table.
    """
    def holds(warehouse: str, product: str, qty: int) -> bool:
        # A site that does not carry the product at all has no row, and the stock matrix is
        # deliberately sparse, so a missing row is an ordinary answer rather than an error.
        row = connection.execute("SELECT qty_on_hand-qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?",
                                 (warehouse, product)).fetchone()
        return bool(row) and row[0] >= qty
    for order_id in candidates:
        order = connection.execute("SELECT region,placed_at FROM orders WHERE id=?", (order_id,)).fetchone()
        lines = connection.execute("SELECT product_id,qty FROM order_lines WHERE order_id=? ORDER BY product_id", (order_id,)).fetchall()
        for warehouse in connection.execute("SELECT id FROM warehouses WHERE region=? ORDER BY id", (order[0],)):
            if all(holds(warehouse[0], line[0], line[1]) for line in lines):
                for line in lines:
                    connection.execute("UPDATE stock SET qty_reserved=qty_reserved+? WHERE warehouse_id=? AND product_id=?",
                                       (line[1], warehouse[0], line[0]))
                connection.execute("INSERT INTO allocations VALUES(?,?,?)", (order_id, warehouse[0], order[1]))
                connection.execute("UPDATE orders SET status='allocated' WHERE id=?", (order_id,))
                return order_id
    raise AssertionError(f"no in-region warehouse can hold a planted allocation for any of {candidates}")
