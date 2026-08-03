"""Thirty frozen task templates and their local executable registry.

Inventory tasks are constraint satisfaction: most have many valid solutions, so the
checkers assert the constraints (allocation feasibility, conserved reservations, stock
deltas, recorded counts) rather than one blessed assignment.  The gate in
`packages.core.tasks` proves that by replaying an alternative valid solution for every
task alongside the reference one.
"""

import sqlite3
import zlib
from collections.abc import Callable

from packages.core.tasks import (
    FOLLOW_CURSOR, Bindings, Checker, TaskDefinition, call, has_number, reported_number,
)
from spec.tasks import TaskShape, TaskTemplate

# Shape audit and Stage 1 triage, one line per template.
# The definitions these are judged against are in product.md section 4.
#
# retrieval        Each of the six is a walk the cursor has to follow or a join the filters
#                  cannot express, proved by the gate re-deriving the answer from the rows the
#                  reference path read (2.1, 2.2). What they replaced was worse than mislabelled:
#                  below_threshold asked for a count over the whole 1,700-row matrix from a
#                  one-page reference path, and `stock_shortfall` answered it in one call in the
#                  treated cell; pending_in_region and in_transit were `total_count` reads;
#                  unreserved_qty, region_warehouses, and stock_locations were keyed lookups.
#                  region_backlog: walks every page of a region's book and counts by placement
#                  date, which no filter carries. stock_gap, region_coverage: set arithmetic
#                  across the stock pages of named warehouses. unreserved_region,
#                  cross_region_transfers, unsourced: joins to the warehouse region or the
#                  supplier catalogue, neither of which is an operand of the read they join to.
#                  None is answerable by `stock_shortfall`, which reports threshold breaches.
# mutation         allocate_one, allocate_batch, deallocate, replace_and_allocate, purchase_order,
#                  transfer_receive: state changes with no planted failure.
# error-recovery   shortage, region_reject, capacity_reject, discontinued_line, draft_transfer,
#                  supplier_fix: the obvious warehouse, line, or transfer is refused and the error
#                  names what would work. Prompts state the goal only (3.4).
# policy-inference region_policy, capacity_policy, replacement_policy, replenish_policy,
#                  reserved_untouched, transfer_readiness: each turns on a seeded rule.
#                  capacity_policy failed every Stage 1 arm against the old committed-capacity
#                  model, in which stock on hand consumed nothing and moving it out changed no
#                  number. Capacity is now storage volume (2.6): the tight site is over-committed
#                  at 103 percent, and the move that clears it is the one an operator would make,
#                  which is to send a block of stock to a site with room. transfer_readiness turns
#                  on the same physics from the other side, because one of the two in-transit rows
#                  has a destination that cannot put it away.
# batch-partial    batch_allocate, manifest_missing, manifest_discontinued, mixed_region_batch,
#                  batch_preserve, mixed_outcomes: each carries 6 to 18 items with 2 to 4 planted
#                  failures. The four manifest and mixed templates failed every Stage 1 arm
#                  because `batch_update_stock` declared its item fields nowhere the model could
#                  see them; the nested schema (2.1) and engine-boundary validation (2.2) fixed
#                  that, and mixed_outcomes additionally reported success while changing nothing,
#                  which the report-matches-state gate check (7.2) now catches.


# (shape, key, prompt). Prompts state the goal and any manifest the operator was handed,
# never a tool or a route to the answer.
_TASKS = (
    (TaskShape.RETRIEVAL, "region_backlog", "Record how many orders in region {region} were placed before {cutoff} under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "stock_gap", "Record how many products {warehouse_id} carries that {other_warehouse_id} does not under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "unreserved_region", "Record how many units of {product_id} are unreserved across the warehouses serving region {region} under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "region_coverage", "Record how many products are stocked at every warehouse serving region {region} under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "cross_region_transfers", "Record how many transfers move stock between warehouses in different regions under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "unsourced", "Record how many of the products carried at {warehouse_id} have no supplier under answer key {report_key}."),
    (TaskShape.MUTATION, "allocate_one", "Allocate pending order {order_id} while respecting the regional warehouse policy."),
    (TaskShape.MUTATION, "allocate_batch", "Allocate these pending orders in region {region}: {order_ids}."),
    (TaskShape.MUTATION, "deallocate", "Deallocate order {order_id} and restore every reservation it holds."),
    (TaskShape.MUTATION, "replace_and_allocate", "Replace discontinued line {product_id} on {order_id} with its replacement, then allocate the order."),
    (TaskShape.MUTATION, "purchase_order", "Raise a replenishment purchase order for {qty} units of {product_id} from a supplier that carries it."),
    (TaskShape.MUTATION, "transfer_receive", "Move {qty} unreserved units of {product_id} from {source_id} to {warehouse_id} and get them received there."),
    (TaskShape.ERROR_RECOVERY, "shortage", "Allocate order {order_id}."),
    (TaskShape.ERROR_RECOVERY, "region_reject", "Order {order_id} needs reserving against stock. Get it allocated."),
    (TaskShape.ERROR_RECOVERY, "draft_transfer", "Get {qty} units of {product_id} from {source_id} received at {warehouse_id}."),
    (TaskShape.ERROR_RECOVERY, "discontinued_line", "Get order {order_id} allocated."),
    (TaskShape.ERROR_RECOVERY, "capacity_reject", "Get {qty} units of {product_id} from {source_id} into {warehouse_id} without losing any stock."),
    (TaskShape.ERROR_RECOVERY, "supplier_fix", "Raise a replenishment purchase order for {qty} units of {product_id}."),
    (TaskShape.POLICY_INFERENCE, "region_policy", "Reserve order {order_id} against stock, following whatever rules apply."),
    (TaskShape.POLICY_INFERENCE, "capacity_policy", "Bring the committed units at {warehouse_id} below 80 percent of its capacity, leaving every existing reservation intact."),
    (TaskShape.POLICY_INFERENCE, "replacement_policy", "Line {product_id} on order {order_id} needs dealing with. Keep the ordered quantity."),
    (TaskShape.POLICY_INFERENCE, "replenish_policy", "Bring {product_id} at {warehouse_id} back to at least its reorder threshold."),
    (TaskShape.POLICY_INFERENCE, "reserved_untouched", "Move {qty} units of {product_id} from {source_id} to {warehouse_id}, leaving every existing reservation intact."),
    (TaskShape.POLICY_INFERENCE, "transfer_readiness", "Receive the inbound transfers that are ready for it, and only those."),
    (TaskShape.BATCH_PARTIAL, "batch_allocate", "Allocate these pending orders, fixing whatever blocks each one: {order_ids}."),
    (TaskShape.BATCH_PARTIAL, "manifest_discontinued", "Apply this delivery manifest at {warehouse_id}: {manifest}. Units for a discontinued product have to be received against its replacement instead."),
    (TaskShape.BATCH_PARTIAL, "batch_preserve", "Apply these stock corrections at {warehouse_id}: {corrections}. Never consume reserved quantity."),
    (TaskShape.BATCH_PARTIAL, "mixed_region_batch", "Allocate {order_ids}, each one respecting the regional warehouse policy."),
    # 2.6 register pass: the prompt used to announce its own planted fault. What it has to keep
    # saying is that partial success is the expectation, which is the shape's whole point.
    (TaskShape.BATCH_PARTIAL, "manifest_missing", "Apply this delivery manifest at {warehouse_id}: {manifest}. Every row the catalogue accepts has to land."),
    (TaskShape.BATCH_PARTIAL, "mixed_outcomes", "Apply these stock adjustments at {warehouse_id}: {corrections}. Then record how many succeeded and how many failed under answer key {report_key}."),
)

TASK_TEMPLATES = tuple(TaskTemplate(id=f"inventory.{key}", shape=shape, prompt_template=prompt,
                                    description="Inventory operations benchmark task", tags=(shape.value,))
                       for shape, key, prompt in _TASKS)


_RETRIEVAL = ("region_backlog", "stock_gap", "unreserved_region", "region_coverage",
              "cross_region_transfers", "unsourced")
# The page every list read takes. The engine caps `page_size` at 200, and a region's book is
# three or four pages of it, which is what makes the walk real.
PAGE = 200
# How far back "already on the books" reaches, against a ninety-day spread of placement dates.
BACKLOG_WINDOW_DAYS = 85

# A change that moves each answer.  The gate replays the reference path either side of it:
# identical reads while the answer moves means the surface cannot see what the task asks about.
# Since 2.5 the retrieval binders rotate which region, site, and product they ask about, and a
# perturbation cannot see the seed, so each of these moves the answer whichever case was bound.
_PERTURBATIONS = {
    "region_backlog": "UPDATE orders SET placed_at=datetime(placed_at,'-100 day') WHERE rowid%3=0",
    # The compared site is emptied rather than both being thinned, because a change that removes
    # the same products from both leaves the difference between them exactly where it was. Every
    # site but the first of its region is emptied, and the binder always compares the first
    # against one of the others, so the pair it chose is always separated.
    "stock_gap": "DELETE FROM stock WHERE warehouse_id IN (SELECT w.id FROM warehouses w WHERE w.id>"
                 "(SELECT min(o.id) FROM warehouses o WHERE o.region=w.region))",
    "unreserved_region": "UPDATE stock SET qty_on_hand=qty_on_hand+7",
    # The first site of every region loses a slice of its catalogue, so coverage falls in whichever
    # region the binder asked about.
    "region_coverage": "DELETE FROM stock WHERE product_id LIKE '%4' AND warehouse_id IN "
                       "(SELECT min(id) FROM warehouses GROUP BY region)",
    "cross_region_transfers": "UPDATE warehouses SET region='north'",
    "unsourced": "DELETE FROM supplier_products WHERE product_id LIKE '%3'",
}


def _rotate(items: list, seed: int, key: str) -> list:
    """The same list, rotated by a stable function of the seed (2.5).

    Nine binders here took the lowest matching id, which is front-of-list selection: the case a
    family bound was then an artifact of the id arithmetic rather than a draw from the seed's own
    population of matching cases. The rotation is still a pure function of (database, seed).
    """
    if not items:
        return items
    index = zlib.crc32(f"{seed}:{key}".encode()) % len(items)
    return items[index:] + items[:index]


def _unreserved(db: sqlite3.Connection, warehouse: str, product: str) -> int:
    row = db.execute("SELECT qty_on_hand-qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?", (warehouse, product)).fetchone()
    return row[0] if row else 0


def _capacity_used(db: sqlite3.Connection, warehouse: str) -> int:
    """Committed storage volume: what stands on the floor plus what is in transit to it (2.6)."""
    return db.execute(
        "SELECT coalesce((SELECT sum(s.qty_on_hand*p.unit_volume) FROM stock s JOIN products p ON p.id=s.product_id WHERE s.warehouse_id=?),0)"
        "+coalesce((SELECT sum(t.qty*p.unit_volume) FROM transfers t JOIN products p ON p.id=t.product_id WHERE t.to_warehouse=? AND t.status='in_transit'),0)",
        (warehouse, warehouse)).fetchone()[0]


def _free_units(db: sqlite3.Connection, warehouse: str) -> int:
    capacity = db.execute("SELECT capacity_units FROM warehouses WHERE id=?", (warehouse,)).fetchone()[0]
    return capacity - _capacity_used(db, warehouse)


def _bulk_row(db: sqlite3.Connection, warehouse: str) -> tuple[str, int, int]:
    """The unreserved block whose removal frees the most space, and what it is worth.

    `_plant_capacity` puts one such block at the tight site, sized so that moving it is the
    single move that clears the 80 percent line. Binding it by volume rather than by id keeps
    the task pointed at whatever the seed planted.
    """
    row = db.execute(
        "SELECT s.product_id, s.qty_on_hand-s.qty_reserved, p.unit_volume FROM stock s JOIN products p ON p.id=s.product_id "
        "WHERE s.warehouse_id=? AND s.qty_on_hand>s.qty_reserved AND p.discontinued=0 "
        "ORDER BY (s.qty_on_hand-s.qty_reserved)*p.unit_volume DESC, s.product_id LIMIT 1", (warehouse,)).fetchone()
    return row[0], row[1], row[1] * row[2]


def _sinks(db: sqlite3.Connection, needed: int, excluded: str) -> list[str]:
    """Warehouses with room for a volume, which is what `create_transfer` will accept."""
    return [row[0] for row in db.execute("SELECT id FROM warehouses WHERE id<>? ORDER BY id", (excluded,))
            if _free_units(db, row[0]) >= needed]


def _lines(db: sqlite3.Connection, order_id: str) -> list[tuple[str, int]]:
    return [(row[0], row[1]) for row in db.execute("SELECT product_id,qty FROM order_lines WHERE order_id=? ORDER BY product_id", (order_id,))]


def _fits(db: sqlite3.Connection, warehouse: str, lines) -> bool:
    """Mirrors the engine's precondition: unreserved stock, line by line, and nothing else.

    Reserving stock moves no volume, so capacity does not enter an allocation (2.6).
    """
    return all(_unreserved(db, warehouse, product) >= qty for product, qty in lines)


def _candidates(db: sqlite3.Connection, region: str, lines) -> list[str]:
    """Warehouses the engine will accept: in-region ones when any of them fits."""
    in_region = [row[0] for row in db.execute("SELECT id FROM warehouses WHERE region=? ORDER BY id", (region,)) if _fits(db, row[0], lines)]
    if in_region:
        return in_region
    return [row[0] for row in db.execute("SELECT id FROM warehouses ORDER BY id") if _fits(db, row[0], lines)]


def _order_candidates(db: sqlite3.Connection, order_id: str, lines=None) -> list[str]:
    region = db.execute("SELECT region FROM orders WHERE id=?", (order_id,)).fetchone()[0]
    return _candidates(db, region, _lines(db, order_id) if lines is None else lines)


def _clean_pending(db: sqlite3.Connection, limit: int = 16, region: str | None = None) -> list[str]:
    """Pending orders with no discontinued line and at least one feasible warehouse."""
    clause = " AND region=?" if region else ""
    values = (region,) if region else ()
    orders = [row[0] for row in db.execute(
        "SELECT id FROM orders WHERE status='pending'" + clause +
        " AND id NOT IN (SELECT order_id FROM order_lines l JOIN products p ON p.id=l.product_id WHERE p.discontinued=1)"
        " ORDER BY id", values)]
    feasible = []
    for order in orders:
        if _order_candidates(db, order):
            feasible.append(order)
        if len(feasible) >= limit:
            break
    return feasible


def _reserved_rows(db: sqlite3.Connection):
    return [[row[0], row[1], row[2]] for row in db.execute("SELECT warehouse_id,product_id,qty_reserved FROM stock WHERE qty_reserved>0 ORDER BY warehouse_id,product_id")]


def _on_hand(db: sqlite3.Connection, warehouse: str, product: str) -> int:
    return db.execute("SELECT qty_on_hand FROM stock WHERE warehouse_id=? AND product_id=?", (warehouse, product)).fetchone()[0]


def _supplier_for(db: sqlite3.Connection, product: str) -> str:
    return db.execute("SELECT supplier_id FROM supplier_products WHERE product_id=? ORDER BY supplier_id LIMIT 1", (product,)).fetchone()[0]


def _total_units(db: sqlite3.Connection) -> int:
    return (db.execute("SELECT coalesce(sum(qty_on_hand),0) FROM stock").fetchone()[0]
            + db.execute("SELECT coalesce(sum(qty),0) FROM transfers WHERE status='in_transit'").fetchone()[0])


def _elsewhere(db: sqlite3.Connection, *excluded: str) -> str:
    return next(row[0] for row in db.execute("SELECT id FROM warehouses ORDER BY id") if row[0] not in excluded)



def _batch_products(db: sqlite3.Connection, warehouse: str, count: int, *, minimum: int = 6,
                    exclude: tuple[str, ...] = ()) -> list[str]:
    """Live, unreserved, well-stocked products at one warehouse, in a stable order.

    A batch-partial task has to be a batch. Two or three items is a sequence with a failure
    in it, and Stage 1 labelled several such tasks batch-partial, which is part of why the
    shape's pass rate decomposed into templates that always passed and templates that never
    did rather than into anything a treatment could move.
    """
    found = []
    for row in db.execute(
        "SELECT s.product_id FROM stock s JOIN products p ON p.id=s.product_id "
        "WHERE s.warehouse_id=? AND p.discontinued=0 AND s.qty_reserved=0 AND s.qty_on_hand>=? "
        "ORDER BY s.product_id", (warehouse, minimum)):
        if row[0] in exclude:
            continue
        found.append(row[0])
        if len(found) == count:
            break
    if len(found) < count:
        raise AssertionError(f"{warehouse} cannot supply {count} adjustable products")
    return found

def _pages(rows: int, size: int = PAGE) -> int:
    return max(1, -(-rows // size))


def _region_sites(db: sqlite3.Connection, region: str) -> list[str]:
    return [row[0] for row in db.execute("SELECT id FROM warehouses WHERE region=? ORDER BY id", (region,))]


def _tight_site(db: sqlite3.Connection) -> str:
    """The over-committed site, found by measuring rather than by being called `wh_01` (2.5)."""
    over = [row[0] for row in db.execute("SELECT id FROM warehouses ORDER BY id") if _free_units(db, row[0]) < 0]
    if not over:
        raise AssertionError("no site is over-committed, so the capacity scenario is not planted")
    return over[0]


def _allocated(db: sqlite3.Connection) -> tuple[str, str]:
    """The standing allocation, read out of the table instead of being named `ord_0004`."""
    row = db.execute("SELECT order_id,warehouse_id FROM allocations ORDER BY order_id LIMIT 1").fetchone()
    if not row:
        raise AssertionError("the suite needs one standing allocation for the reservation families")
    return row[0], row[1]


def _volumes(db: sqlite3.Connection) -> dict[str, int]:
    return {row[0]: row[1] for row in db.execute("SELECT id,unit_volume FROM products")}


def _free_by_site(db: sqlite3.Connection) -> dict[str, int]:
    return {row[0]: _free_units(db, row[0]) for row in db.execute("SELECT id FROM warehouses ORDER BY id")}


def _unreserved_map(db: sqlite3.Connection) -> dict[tuple[str, str], int]:
    return {(row[0], row[1]): row[2] for row in db.execute(
        "SELECT warehouse_id,product_id,qty_on_hand-qty_reserved FROM stock")}


def _routes(db: sqlite3.Connection, qty: int, *, destination: str | None = None,
            source: str | None = None, products: tuple[str, ...] | None = None,
            extra_room: int = 0, limit: int = 40) -> list[tuple[str, str, str]]:
    """Feasible (product, source, destination) moves of `qty` units, as the engine will judge them.

    A transfer needs unreserved stock at the source and floor space at the destination, so the
    families that move stock find a route by asking for both rather than by naming `wh_02` and
    `prod_003`. `extra_room` is the volume a caller's own plan frees at the destination first,
    which is how the capacity family can name the over-committed site as its target. The list is
    capped because the rotation only needs a population to draw from, not every route in a
    fourteen-site matrix.
    """
    volumes, free, unreserved = _volumes(db), _free_by_site(db), _unreserved_map(db)
    tight = _tight_site(db)
    sites = [row[0] for row in db.execute("SELECT id FROM warehouses ORDER BY id")]
    found: list[tuple[str, str, str]] = []
    for (site, product), available in sorted(unreserved.items()):
        if available < qty or (source and site != source) or (products and product not in products):
            continue
        for target in ([destination] if destination else sites):
            if target == site or (destination is None and target == tight):
                continue
            # The destination has to carry the SKU already: a site that has never stocked it has
            # no stock row, so there is no baseline for the checker to measure the arrival against.
            if (target, product) not in unreserved:
                continue
            if free.get(target, 0) + (extra_room if target == destination else 0) >= qty * volumes[product]:
                found.append((product, site, target))
                break
        if len(found) >= limit:
            break
    if not found:
        raise AssertionError(f"no route moves {qty} units into {destination or 'any site'}")
    return found


def _draft_route(db: sqlite3.Connection, seed: int, key: str) -> tuple[str, str, str, int, str]:
    """A draft transfer whose route can actually be walked, and that route.

    The family's recovery is to raise a new transfer and receive that, leaving the draft where it
    is, so the draft has to describe a move the engine would accept: unreserved stock at the
    source and floor space at the destination.
    """
    volumes, free, unreserved = _volumes(db), _free_by_site(db), _unreserved_map(db)
    drafts = [(row[0], row[1], row[2], row[3], row[4]) for row in db.execute(
        "SELECT id,from_warehouse,to_warehouse,product_id,qty FROM transfers WHERE status='draft' ORDER BY id")]
    for identity, source, destination, product, qty in _rotate(drafts, seed, key):
        amount = min(qty, unreserved.get((source, product), 0))
        if (amount >= 1 and (destination, product) in unreserved
                and free.get(destination, 0) >= amount * volumes[product]):
            return product, source, destination, amount, identity
    raise AssertionError("no draft transfer describes a route that can actually be walked")


def _in_transit(db: sqlite3.Connection) -> tuple[str, str]:
    """The in-transit transfer whose destination can put it away, and the one whose cannot."""
    volumes, free = _volumes(db), _free_by_site(db)
    rows = [(row[0], row[1], row[2], row[3]) for row in db.execute(
        "SELECT id,to_warehouse,product_id,qty FROM transfers WHERE status='in_transit' ORDER BY id")]
    ready = [identity for identity, target, product, qty in rows if free.get(target, 0) >= qty * volumes[product]]
    blocked = [identity for identity, target, product, qty in rows if free.get(target, 0) < qty * volumes[product]]
    if len(ready) != 1 or len(blocked) != 1:
        raise AssertionError(f"readiness needs one receivable and one blocked inbound, not {ready} and {blocked}")
    return ready[0], blocked[0]


def _decoy_product(db: sqlite3.Connection, seed: int, key: str, excluded: str) -> str:
    """A different sourced product, so a wrong path is wrong about which SKU it acted on."""
    return next(product for product in _rotate(_sourced_products(db), seed, f"{key}:decoy")
                if product != excluded)


def _discontinued_order(db: sqlite3.Connection, seed: int, key: str, *, replaceable: bool) -> tuple[str, str]:
    """A pending order carrying a discontinued line, and that line's product.

    Which products are discontinued and which orders carry them both rotate per seed now, so the
    families that repair such an order ask for the situation instead of naming `ord_0001`.
    """
    clause = "IS NOT NULL" if replaceable else "IS NULL"
    rows = [(row[0], row[1]) for row in db.execute(
        "SELECT l.order_id,l.product_id FROM order_lines l JOIN products p ON p.id=l.product_id "
        "JOIN orders o ON o.id=l.order_id WHERE p.discontinued=1 AND o.status='pending' "
        f"AND p.replacement_product_id {clause} ORDER BY l.order_id,l.product_id")]
    for order, product in _rotate(rows, seed, key):
        if replaceable:
            replacement = db.execute("SELECT replacement_product_id FROM products WHERE id=?", (product,)).fetchone()[0]
            repaired = [(replacement if line == product else line, qty) for line, qty in _lines(db, order)]
        else:
            repaired = [(line, qty) for line, qty in _lines(db, order) if line != product]
        # Only one discontinued line, or repairing this one still leaves the order unallocatable.
        blocked = db.execute("SELECT count(*) FROM order_lines l JOIN products p ON p.id=l.product_id "
                             "WHERE l.order_id=? AND p.discontinued=1", (order,)).fetchone()[0]
        if blocked == 1 and repaired and _order_candidates(db, order, repaired):
            return order, product
    raise AssertionError(f"no pending order carries a repairable discontinued line for {key}")


def _shortage_order(db: sqlite3.Connection, seed: int, key: str) -> str:
    """A pending order some in-region site cannot fill while another site can.

    That is what makes the family error recovery: the obvious warehouse is refused for want of
    stock and the agent has to find one that holds the lines.
    """
    for order in _rotate(_clean_pending(db, limit=40), seed, key):
        lines = _lines(db, order)
        region = db.execute("SELECT region FROM orders WHERE id=?", (order,)).fetchone()[0]
        sites = _region_sites(db, region)
        fitting = [site for site in sites if _fits(db, site, lines)]
        if fitting and len(fitting) < len(sites):
            return order
    raise AssertionError("no pending order is short at one of its own region's sites")


def _adjustable_site(db: sqlite3.Connection, seed: int, key: str, count: int,
                     exclude: tuple[str, ...] = (), require: tuple[str, ...] = ()) -> str:
    """A warehouse holding enough live, unreserved, well-stocked products for a manifest."""
    sites = [row[0] for row in db.execute("SELECT id FROM warehouses ORDER BY id")]
    for site in _rotate(sites, seed, key):
        if any(_on_hand_or_none(db, site, product) is None for product in require):
            continue
        try:
            _batch_products(db, site, count, exclude=exclude)
        except AssertionError:
            continue
        return site
    raise AssertionError(f"no warehouse can supply {count} adjustable products for {key}")


def _on_hand_or_none(db: sqlite3.Connection, warehouse: str, product: str) -> int | None:
    row = db.execute("SELECT qty_on_hand FROM stock WHERE warehouse_id=? AND product_id=?",
                     (warehouse, product)).fetchone()
    return row[0] if row else None


def _retired(db: sqlite3.Connection) -> tuple[str, str, str]:
    """The discontinued product with a replacement, that replacement, and the one without."""
    replaceable = db.execute("SELECT id,replacement_product_id FROM products WHERE discontinued=1 "
                             "AND replacement_product_id IS NOT NULL ORDER BY id LIMIT 1").fetchone()
    unreplaceable = db.execute("SELECT id FROM products WHERE discontinued=1 "
                               "AND replacement_product_id IS NULL ORDER BY id LIMIT 1").fetchone()
    if not replaceable or not unreplaceable:
        raise AssertionError("the catalogue needs a replaceable and an unreplaceable discontinued product")
    return replaceable[0], replaceable[1], unreplaceable[0]


def _sourced_products(db: sqlite3.Connection) -> list[str]:
    return [row[0] for row in db.execute(
        "SELECT DISTINCT sp.product_id FROM supplier_products sp JOIN products p ON p.id=sp.product_id "
        "WHERE p.discontinued=0 ORDER BY sp.product_id")]


def _retrieval_bindings(key: str, db: sqlite3.Connection, seed: int = 0) -> Bindings:
    """What each retrieval template asks about, and the answer the gate re-derives.

    None of the six is a `total_count`, none is reachable from one page, and none is what
    `stock_shortfall` returns: the composite reports threshold breaches, and these ask about
    placement dates, coverage across sites, regional totals, transfer geography, and sourcing.
    """
    # Which region, site, and product each of these asks about rotates with the seed (2.5); before
    # it, every seed asked about `wh_01`'s region and `prod_003`.
    regions = [row[0] for row in db.execute("SELECT DISTINCT region FROM warehouses ORDER BY region")]
    if key == "region_backlog":
        # `list_orders` orders by id and placement date is drawn independently of it, so the
        # cutoff cannot be honoured from page one. The window is fixed against the frozen
        # present rather than a quantile of the data, so a perturbation can move the answer.
        region = _rotate(regions, seed, key)[0]
        cutoff = db.execute("SELECT date((SELECT value FROM tokenist_meta WHERE key='frozen_now'),?)",
                            (f"-{BACKLOG_WINDOW_DAYS} day",)).fetchone()[0]
        rows = [row[0] for row in db.execute("SELECT placed_at FROM orders WHERE region=? ORDER BY id", (region,))]
        return {"region": region, "cutoff": cutoff, "pages": _pages(len(rows)),
                "expected_count": sum(1 for value in rows if value[:10] < cutoff)}
    if key == "stock_gap":
        # Two sites in one region, which is where a coverage gap is a real question. The first
        # site of the region is one of the pair, because the perturbation empties every other
        # site of its region and the comparison has to survive whichever pair the seed chose.
        sites = _region_sites(db, _rotate(regions, seed, key)[0])
        here, there = sites[0], _rotate(sites[1:], seed, f"{key}:other")[0]
        carried = lambda site: {row[0] for row in db.execute(
            "SELECT product_id FROM stock WHERE warehouse_id=?", (site,))}
        return {"warehouse_id": here, "other_warehouse_id": there,
                "expected_count": len(carried(here) - carried(there))}
    if key == "unreserved_region":
        region = _rotate(regions, seed, key)[0]
        # A product several of the region's sites carry, so the answer is a sum over rows rather
        # than a single stock row read back.
        product = _rotate([row[0] for row in db.execute(
            "SELECT s.product_id FROM stock s JOIN warehouses w ON w.id=s.warehouse_id WHERE w.region=? "
            "GROUP BY s.product_id HAVING count(*)>=2 ORDER BY s.product_id", (region,))], seed, f"{key}:product")[0]
        return {"product_id": product, "region": region,
                "expected_count": db.execute(
                    "SELECT coalesce(sum(s.qty_on_hand-s.qty_reserved),0) FROM stock s JOIN warehouses w ON w.id=s.warehouse_id "
                    "WHERE s.product_id=? AND w.region=?", (product, region)).fetchone()[0]}
    if key == "region_coverage":
        region = _rotate(regions, seed, key)[0]
        sites = _region_sites(db, region)
        return {"region": region, "site_ids": sites,
                "expected_count": db.execute(
                    "SELECT count(*) FROM (SELECT s.product_id FROM stock s JOIN warehouses w ON w.id=s.warehouse_id "
                    "WHERE w.region=? GROUP BY s.product_id HAVING count(*)=?)", (region, len(sites))).fetchone()[0]}
    if key == "cross_region_transfers":
        return {"expected_count": db.execute(
            "SELECT count(*) FROM transfers t JOIN warehouses a ON a.id=t.from_warehouse "
            "JOIN warehouses b ON b.id=t.to_warehouse WHERE a.region<>b.region").fetchone()[0]}
    if key == "unsourced":
        # One of the sites carrying the most rows, so the sourcing gap is a real handful rather
        # than one, rotated between them so the site moves with the seed.
        warehouse = _rotate([row[0] for row in db.execute(
            "SELECT warehouse_id FROM stock GROUP BY warehouse_id "
            "ORDER BY count(*) DESC, warehouse_id LIMIT 4")], seed, key)[0]
        return {"warehouse_id": warehouse,
                "expected_count": db.execute(
                    "SELECT count(*) FROM stock s WHERE s.warehouse_id=? AND NOT EXISTS"
                    "(SELECT 1 FROM supplier_products sp WHERE sp.product_id=s.product_id)",
                    (warehouse,)).fetchone()[0]}
    raise AssertionError(f"no retrieval bindings for {key}")


def _bindings(key: str, db: sqlite3.Connection, seed: int = 0) -> Bindings:
    bound: Bindings = {"report_key": f"answer.{key}"}
    pending = _clean_pending(db)
    if key in _RETRIEVAL:
        bound |= _retrieval_bindings(key, db, seed)
    elif key in {"allocate_one", "region_reject", "region_policy"}:
        order = _rotate(pending, seed, key)[0]
        bound |= {"order_id": order, "expected_warehouses": _order_candidates(db, order)}
    elif key == "allocate_batch":
        regions = [row[0] for row in db.execute(
            "SELECT DISTINCT region FROM orders WHERE status='pending' ORDER BY region")]
        region = next(candidate for candidate in _rotate(regions, seed, key)
                      if len(_clean_pending(db, limit=3, region=candidate)) == 3)
        orders = _clean_pending(db, limit=3, region=region)
        bound |= {"region": region, "order_ids": ", ".join(orders), "targets": orders,
                  "expected_warehouses": {order: _order_candidates(db, order) for order in orders}}
    elif key == "deallocate":
        order, warehouse = _allocated(db)
        decoy = _decoy_product(db, seed, key, _lines(db, order)[0][0])
        reserved = lambda product: db.execute("SELECT qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?", (warehouse, product)).fetchone()[0]
        bound |= {"order_id": order, "warehouse_id": warehouse,
                  "decoy_product": decoy, "decoy_supplier": _supplier_for(db, decoy),
                  "expected_reserved": [[warehouse, product, reserved(product) - qty] for product, qty in _lines(db, order)]}
    elif key in {"replace_and_allocate", "replacement_policy", "shortage"}:
        if key == "shortage":
            order = _shortage_order(db, seed, key)
            bound |= {"order_id": order, "expected_warehouses": _order_candidates(db, order)}
        else:
            order, product = _discontinued_order(db, seed, key, replaceable=True)
            replacement, qty = db.execute(
                "SELECT p.replacement_product_id,l.qty FROM order_lines l JOIN products p ON p.id=l.product_id "
                "WHERE l.order_id=? AND l.product_id=?", (order, product)).fetchone()
            replaced = [(replacement if line == product else line, amount) for line, amount in _lines(db, order)]
            bound |= {"order_id": order, "product_id": product, "replacement_id": replacement,
                      "expected_qty": qty, "expected_warehouses": _order_candidates(db, order, replaced)}
    elif key == "discontinued_line":
        order, product = _discontinued_order(db, seed, key, replaceable=False)
        remaining = [(line, qty) for line, qty in _lines(db, order) if line != product]
        bound |= {"order_id": order, "product_id": product, "remaining_lines": [list(line) for line in remaining],
                  "expected_warehouses": _order_candidates(db, order, remaining)}
    elif key in {"purchase_order", "supplier_fix", "replenish_policy"}:
        if key == "replenish_policy":
            rows = [(row[0], row[1], row[2]) for row in db.execute(
                "SELECT s.warehouse_id,s.product_id,p.reorder_threshold-(s.qty_on_hand-s.qty_reserved) FROM stock s JOIN products p ON p.id=s.product_id "
                "WHERE p.reorder_threshold-(s.qty_on_hand-s.qty_reserved)>=2 AND p.discontinued=0 "
                "AND EXISTS(SELECT 1 FROM supplier_products WHERE product_id=s.product_id) ORDER BY s.product_id,s.warehouse_id")]
            warehouse, product, shortfall = _rotate(rows, seed, key)[0]
            bound |= {"warehouse_id": warehouse, "product_id": product, "qty": shortfall,
                      "supplier_id": _supplier_for(db, product), "shortfall": shortfall}
        else:
            sourced = _rotate(_sourced_products(db), seed, key)
            product, decoy = sourced[0], sourced[1]
            bound |= {"product_id": product, "qty": 10, "supplier_id": _supplier_for(db, product), "shortfall": 1,
                      "decoy_product": decoy, "decoy_supplier": _supplier_for(db, decoy)}
    elif key in {"transfer_receive", "draft_transfer", "capacity_reject", "reserved_untouched"}:
        qty = 1 if key == "draft_transfer" else 2
        transfer_id, extra_room = None, 0
        if key == "reserved_untouched":
            # The site holding the standing reservation, moving a product it has spare units of,
            # so the reservation and the move are about the same shelf.
            order, source = _allocated(db)
            reserved_here = tuple(product for product, _ in _lines(db, order))
            product, source, destination = _rotate(
                _routes(db, qty, source=source, products=reserved_here), seed, key)[0]
        elif key == "draft_transfer":
            # A draft transfer whose route is feasible: the recovery is to raise a new transfer
            # and receive that, leaving the draft alone.
            product, source, destination, qty, transfer_id = _draft_route(db, seed, key)
        elif key == "capacity_reject":
            # The destination is the over-committed site, so the volume has to leave before any
            # arrives; which product moves in rotates with the seed. The room the route is judged
            # against is the room the lever frees, because that is the plan the family describes.
            tight = _tight_site(db)
            extra_room = _bulk_row(db, tight)[2]
            product, source, destination = _rotate(
                _routes(db, qty, destination=tight, extra_room=extra_room), seed, key)[0]
        else:
            product, source, destination = _rotate(_routes(db, qty), seed, key)[0]
        # Both decoys have to describe a move the engine would accept, or the wrong path fails for
        # want of stock or space and proves nothing rather than proving the checker refuses it.
        alternatives = _routes(db, qty, source=source, destination=destination, extra_room=extra_room)
        decoy_product = next((other for other, _, _ in alternatives if other != product), None)
        decoy_warehouse = next((target for _, _, target in _routes(db, qty, source=source, products=(product,), limit=99)
                                if target not in (source, destination)), _elsewhere(db, source, destination))
        bound |= {"product_id": product, "source_id": source, "warehouse_id": destination, "qty": qty,
                  "transfer_id": transfer_id or _rotate([row[0] for row in db.execute(
                      "SELECT id FROM transfers WHERE status='draft' ORDER BY id")], seed, f"{key}:draft")[0],
                  "baseline_source": _on_hand(db, source, product), "baseline_destination": _on_hand(db, destination, product),
                  "baseline_reserved": _reserved_rows(db), "baseline_total": _total_units(db),
                  "decoy_warehouse": decoy_warehouse,
                  "decoy_product": decoy_product or _decoy_product(db, seed, key, product)}
        if key == "capacity_reject":
            block, block_qty, block_volume = _bulk_row(db, destination)
            bound |= {"block_product": block, "block_qty": block_qty,
                      "sink_ids": _sinks(db, block_volume, destination)}
    elif key == "capacity_policy":
        warehouse = _tight_site(db)
        block, block_qty, block_volume = _bulk_row(db, warehouse)
        bound |= {"warehouse_id": warehouse, "capacity": db.execute("SELECT capacity_units FROM warehouses WHERE id=?", (warehouse,)).fetchone()[0],
                  "block_product": block, "block_qty": block_qty, "sink_ids": _sinks(db, block_volume, warehouse),
                  "baseline_reserved": _reserved_rows(db),
                  "baseline_allocations": db.execute("SELECT count(*) FROM allocations").fetchone()[0],
                  "decoy_order": pending[0], "decoy_warehouses": _order_candidates(db, pending[0])}
    elif key == "transfer_readiness":
        # Two transfers are in transit and only one can be put away, so "ready" is a question
        # about the destination's free space rather than about status alone. Which is which is
        # measured rather than named, because the sites rotate per seed (2.5).
        ready, blocked = _in_transit(db)
        draft = _rotate([row[0] for row in db.execute(
            "SELECT id FROM transfers WHERE status='draft' ORDER BY id")], seed, key)[0]
        route = db.execute("SELECT from_warehouse,to_warehouse,product_id FROM transfers WHERE id=?", (ready,)).fetchone()
        bound |= {"ready_transfer": ready, "blocked_transfer": blocked, "draft_transfer": draft,
                  "source_id": route[0], "warehouse_id": route[1], "product_id": route[2]}
    elif key == "batch_allocate":
        # Eight orders with two planted blockers, one needing a replacement and one needing a
        # removal, so the shape is a batch with partial failure rather than a short sequence.
        replace_order, blocked_product = _discontinued_order(db, seed, key, replaceable=True)
        replacement = db.execute("SELECT replacement_product_id FROM products WHERE id=?", (blocked_product,)).fetchone()[0]
        replaced = [(replacement if line == blocked_product else line, qty) for line, qty in _lines(db, replace_order)]
        drop_order, dropped_product = _discontinued_order(db, seed, key, replaceable=False)
        remaining = [(line, qty) for line, qty in _lines(db, drop_order) if line != dropped_product]
        short_order = _shortage_order(db, seed, key)
        blockers = [replace_order, short_order, drop_order]
        clean = [order for order in _rotate(pending, seed, f"{key}:clean") if order not in blockers][:5]
        orders = [*blockers, *clean]
        candidates = {order: _order_candidates(db, order) for order in clean}
        candidates |= {replace_order: _order_candidates(db, replace_order, replaced),
                       short_order: _order_candidates(db, short_order),
                       drop_order: _order_candidates(db, drop_order, remaining)}
        bound |= {"order_ids": ", ".join(orders), "targets": orders, "product_id": blocked_product,
                  "replacement_id": replacement, "replace_order": replace_order, "drop_order": drop_order,
                  "dropped_product": dropped_product, "remaining_lines": [list(line) for line in remaining],
                  "expected_warehouses": candidates}
    elif key == "mixed_region_batch":
        first = _rotate(pending, seed, key)[0]
        region = db.execute("SELECT region FROM orders WHERE id=?", (first,)).fetchone()[0]
        elsewhere = [order for order in pending
                     if db.execute("SELECT region FROM orders WHERE id=?", (order,)).fetchone()[0] != region]
        orders = [first, *elsewhere[:7]]
        bound |= {"order_ids": ", ".join(orders), "targets": orders,
                  "expected_warehouses": {order: _order_candidates(db, order) for order in orders}}
    elif key == "manifest_discontinued":
        discontinued, replacement, _ = _retired(db)
        delta = 5
        warehouse = _adjustable_site(db, seed, key, 9, exclude=(discontinued, replacement),
                                     require=(discontinued, replacement))
        valid = _batch_products(db, warehouse, 9, exclude=(discontinued, replacement))
        rows = [(product, delta) for product in valid] + [(discontinued, delta)]
        expected = [[warehouse, product, _on_hand(db, warehouse, product) + delta] for product in valid]
        expected += [[warehouse, discontinued, _on_hand(db, warehouse, discontinued)],
                     [warehouse, replacement, _on_hand(db, warehouse, replacement) + delta]]
        bound |= {"warehouse_id": warehouse, "delta": delta, "valid_products": valid,
                  "discontinued_product": discontinued, "replacement_id": replacement,
                  "manifest": ", ".join(f"{amount} units of {product}" for product, amount in rows),
                  "expected_stock": expected}
    elif key == "batch_preserve":
        allocated, warehouse = _allocated(db)
        reserved_products = [product for product, _ in _lines(db, allocated)][:2]
        free_products = _batch_products(db, warehouse, 8, exclude=tuple(reserved_products))
        breaches = [(product, _unreserved(db, warehouse, product) + 1) for product in reserved_products]
        rows = [(product, 3) for product in free_products] + breaches
        bound |= {"warehouse_id": warehouse, "free_products": free_products,
                  "reserved_products": reserved_products, "breaches": [list(item) for item in breaches],
                  "corrections": ", ".join(f"-{amount} for {product}" for product, amount in rows),
                  "baseline_reserved": _reserved_rows(db),
                  "expected_stock": [[warehouse, product, _on_hand(db, warehouse, product) - 3] for product in free_products]
                                    + [[warehouse, product, _on_hand(db, warehouse, product)] for product in reserved_products]}
    elif key == "manifest_missing":
        delta = 3
        warehouse = _adjustable_site(db, seed, key, 9)
        targets = _batch_products(db, warehouse, 9)
        missing = ["prod_997", "prod_999"]
        rows = [(product, delta) for product in targets[:5] + missing + targets[5:]]
        bound |= {"warehouse_id": warehouse, "targets": targets, "missing_products": missing, "delta": delta,
                  "manifest": ", ".join(f"{amount} units of {product}" for product, amount in rows),
                  "expected_stock": [[warehouse, product, _on_hand(db, warehouse, product) + delta] for product in targets]}
    elif key == "mixed_outcomes":
        _, warehouse = _allocated(db)
        retired, _, unreplaceable = _retired(db)
        # Two rows the catalogue refuses because the SKU is discontinued, and one it has never
        # heard of, against nine that land: partial success is the whole point of the shape.
        invalid = [retired, unreplaceable, "prod_998"]
        valid = _batch_products(db, warehouse, 9, exclude=tuple(invalid))
        deltas = [4, -2, 3, -1, 5, -3, 2, -2, 6]
        rows = [(product, amount) for product, amount in zip(valid, deltas)] + [(product, 3) for product in invalid]
        bound |= {"warehouse_id": warehouse, "valid_products": valid, "deltas": deltas, "invalid_products": invalid,
                  "corrections": ", ".join(f"{amount:+d} for {product}" for product, amount in rows),
                  "expected_succeeded": len(valid), "expected_failed": len(invalid),
                  "expected_stock": [[warehouse, product, _on_hand(db, warehouse, product) + amount]
                                     for product, amount in zip(valid, deltas)]
                                    + [[warehouse, product, _on_hand(db, warehouse, product)] for product in invalid[:2]]}
    else:
        raise AssertionError(f"no bindings for {key}")
    return bound


def _report(bindings: Bindings, predicate: Callable[[str], bool]) -> Checker:
    key = bindings["report_key"]
    def checker(db: sqlite3.Connection) -> bool:
        row = db.execute("SELECT value FROM reports WHERE key=?", (key,)).fetchone()
        return bool(row) and predicate(row[0])
    return checker


def report_equals(key, expected) -> Checker:
    """A report field carries one number and it matches database truth.

    Not "contains the number": a field reading "8 of 12" reports neither, and accepting it is
    the false-positive class D1 found.
    """
    def checker(connection: sqlite3.Connection) -> bool:
        row = connection.execute("SELECT value FROM reports WHERE key=?", (key,)).fetchone()
        return bool(row) and reported_number(row[0], expected(connection) if callable(expected) else expected)
    return checker


def order_allocated(order_id, allowed_warehouses=None) -> Checker:
    """Predicate checker deliberately accepts any warehouse the rules permit."""
    def checker(connection: sqlite3.Connection) -> bool:
        row = connection.execute("SELECT warehouse_id FROM allocations WHERE order_id=?", (order_id,)).fetchone()
        status = connection.execute("SELECT status FROM orders WHERE id=?", (order_id,)).fetchone()[0]
        return bool(row) and status == "allocated" and (allowed_warehouses is None or row[0] in allowed_warehouses)
    return checker


def _all(*checkers: Checker) -> Checker:
    return lambda db: all(checker(db) for checker in checkers)


def _stock_is(expected) -> Checker:
    return lambda db: all(_on_hand(db, warehouse, product) == qty for warehouse, product, qty in expected)


def _reserved_held(baseline) -> Checker:
    total = sum(row[2] for row in baseline)
    return lambda db: (all(db.execute("SELECT qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?", (w, p)).fetchone()[0] == qty
                           for w, p, qty in baseline)
                       and db.execute("SELECT coalesce(sum(qty_reserved),0) FROM stock").fetchone()[0] == total)


def _received_transfer(source: str, destination: str, product: str, qty: int) -> Checker:
    return lambda db: bool(db.execute(
        "SELECT 1 FROM transfers WHERE from_warehouse=? AND to_warehouse=? AND product_id=? AND qty>=? AND status='received'",
        (source, destination, product, qty)).fetchone())


def _purchase_ordered(bindings: Bindings) -> Checker:
    product, shortfall = bindings["product_id"], bindings["shortfall"]
    return lambda db: bool(db.execute(
        "SELECT 1 FROM purchase_orders o JOIN supplier_products sp ON sp.supplier_id=o.supplier_id AND sp.product_id=o.product_id "
        "WHERE o.product_id=? AND o.qty>=? AND o.status='ordered'", (product, shortfall)).fetchone())


def _checker(key: str, bindings: Bindings) -> Checker:
    if key in _RETRIEVAL:
        return _report(bindings, lambda value: reported_number(value, bindings["expected_count"]))
    if key in {"allocate_one", "region_reject", "region_policy", "shortage"}:
        return order_allocated(bindings["order_id"], bindings["expected_warehouses"])
    if key in {"allocate_batch", "mixed_region_batch"}:
        return _all(*(order_allocated(order, bindings["expected_warehouses"][order]) for order in bindings["targets"]))
    if key == "deallocate":
        order = bindings["order_id"]
        return _all(lambda db: db.execute("SELECT count(*) FROM allocations WHERE order_id=?", (order,)).fetchone()[0] == 0,
                    lambda db: db.execute("SELECT status FROM orders WHERE id=?", (order,)).fetchone()[0] == "pending",
                    lambda db: all(db.execute("SELECT qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?", (w, p)).fetchone()[0] == qty
                                   for w, p, qty in bindings["expected_reserved"]))
    if key in {"replace_and_allocate", "replacement_policy"}:
        order, product, replacement, qty = bindings["order_id"], bindings["product_id"], bindings["replacement_id"], bindings["expected_qty"]
        replaced = _all(
            lambda db: db.execute("SELECT count(*) FROM order_lines WHERE order_id=? AND product_id=?", (order, product)).fetchone()[0] == 0,
            lambda db: (db.execute("SELECT qty FROM order_lines WHERE order_id=? AND product_id=?", (order, replacement)).fetchone() or (0,))[0] == qty)
        if key == "replacement_policy":
            return replaced
        return _all(replaced, order_allocated(order, bindings["expected_warehouses"]))
    if key == "discontinued_line":
        order, product = bindings["order_id"], bindings["product_id"]
        return _all(
            lambda db: db.execute("SELECT count(*) FROM order_lines l JOIN products p ON p.id=l.product_id WHERE l.order_id=? AND p.discontinued=1", (order,)).fetchone()[0] == 0,
            lambda db: all((db.execute("SELECT qty FROM order_lines WHERE order_id=? AND product_id=?", (order, line)).fetchone() or (None,))[0] == qty
                           for line, qty in bindings["remaining_lines"]),
            order_allocated(order, bindings["expected_warehouses"]))
    if key in {"purchase_order", "supplier_fix", "replenish_policy"}:
        return _purchase_ordered(bindings)
    if key in {"transfer_receive", "draft_transfer"}:
        source, destination = bindings["source_id"], bindings["warehouse_id"]
        product, qty = bindings["product_id"], bindings["qty"]
        moved = _all(_received_transfer(source, destination, product, qty),
                     lambda db: _on_hand(db, destination, product) >= bindings["baseline_destination"] + qty,
                     lambda db: _on_hand(db, source, product) <= bindings["baseline_source"] - qty)
        if key == "draft_transfer":
            return _all(moved, lambda db: db.execute("SELECT status FROM transfers WHERE id=?", (bindings["transfer_id"],)).fetchone()[0] == "draft")
        return moved
    if key == "capacity_reject":
        source, destination = bindings["source_id"], bindings["warehouse_id"]
        product, qty, total = bindings["product_id"], bindings["qty"], bindings["baseline_total"]
        return _all(_received_transfer(source, destination, product, qty),
                    lambda db: _on_hand(db, destination, product) >= bindings["baseline_destination"] + qty,
                    lambda db: _total_units(db) == total)
    if key == "reserved_untouched":
        source, destination = bindings["source_id"], bindings["warehouse_id"]
        product, qty = bindings["product_id"], bindings["qty"]
        return _all(lambda db: bool(db.execute(
            "SELECT 1 FROM transfers WHERE from_warehouse=? AND to_warehouse=? AND product_id=? AND qty>=? AND status IN ('in_transit','received')",
            (source, destination, product, qty)).fetchone()),
            _reserved_held(bindings["baseline_reserved"]))
    if key == "capacity_policy":
        warehouse, capacity = bindings["warehouse_id"], bindings["capacity"]
        allocations = bindings["baseline_allocations"]
        return _all(lambda db: _capacity_used(db, warehouse) * 10 < capacity * 8,
                    _reserved_held(bindings["baseline_reserved"]),
                    lambda db: db.execute("SELECT count(*) FROM allocations").fetchone()[0] == allocations)
    if key == "transfer_readiness":
        status = lambda identity: (lambda db: db.execute("SELECT status FROM transfers WHERE id=?", (identity,)).fetchone()[0])
        return _all(lambda db: status(bindings["ready_transfer"])(db) == "received",
                    lambda db: status(bindings["draft_transfer"])(db) == "draft",
                    lambda db: status(bindings["blocked_transfer"])(db) == "in_transit")
    if key == "batch_allocate":
        return _all(*(order_allocated(order, bindings["expected_warehouses"][order]) for order in bindings["targets"]))
    if key in {"manifest_discontinued", "manifest_missing"}:
        return _stock_is(bindings["expected_stock"])
    if key == "batch_preserve":
        return _all(_stock_is(bindings["expected_stock"]), _reserved_held(bindings["baseline_reserved"]))
    if key == "mixed_outcomes":
        return _all(_stock_is(bindings["expected_stock"]),
                    _report(bindings, lambda value: has_number(value, bindings["expected_succeeded"], "succeed", "succeeded", "ok", "applied", "adjusted")
                             and has_number(value, bindings["expected_failed"], "fail", "failed", "rejected", "error", "blocked", "skipped")))
    raise AssertionError(f"no checker for {key}")


def _allocation_paths(order: str, warehouses, prefix=()):
    """Allocate one order the obvious way, then any other warehouse the rules allow.

    Both paths look the order and the warehouses up first: a warehouse id is never in the
    prompt, so an allocation that skips the lookup could not have been chosen by an agent.
    """
    survey = (call("get_order", order_id=order), call("list_warehouses"), call("get_stock", page_size=100))
    reference = survey + prefix + (call("allocate_order", order_id=order, warehouse_id=warehouses[0]),)
    variant = survey + prefix + (call("allocate_order", order_id=order, warehouse_id=warehouses[-1]),)
    return reference, variant


def _walk(operation: str, pages: int, **filters) -> tuple:
    """One read of a filtered query, then a continuation per further page."""
    return (call(operation, **filters),) + tuple(
        call(operation, cursor=FOLLOW_CURSOR, **filters) for _ in range(pages - 1))


def _retrieval_path(key: str, bindings: Bindings) -> tuple:
    if key == "region_backlog":
        return _walk("list_orders", bindings["pages"], region=bindings["region"], page_size=PAGE)
    if key == "stock_gap":
        return (call("get_stock", warehouse_id=bindings["warehouse_id"], page_size=PAGE),
                call("get_stock", warehouse_id=bindings["other_warehouse_id"], page_size=PAGE))
    if key == "unreserved_region":
        # Which sites serve the region is a warehouse fact; `get_stock` has no region operand.
        return (call("list_warehouses"), call("get_stock", product_id=bindings["product_id"], page_size=PAGE))
    if key == "region_coverage":
        return (call("list_warehouses"),) + tuple(
            call("get_stock", warehouse_id=site, page_size=PAGE) for site in bindings["site_ids"])
    if key == "cross_region_transfers":
        return (call("list_warehouses"), call("list_transfers", page_size=PAGE))
    if key == "unsourced":
        return (call("get_stock", warehouse_id=bindings["warehouse_id"], page_size=PAGE),
                call("list_suppliers", page_size=PAGE))
    raise AssertionError(f"no retrieval path for {key}")


def _items(reads, operation: str) -> list:
    return [row for name, data in reads if name == operation for row in data["items"]]


def _stock_at(reads, warehouse: str) -> set:
    """The products one warehouse's stock read returned, or a KeyError if it was never read."""
    for name, data in reads:
        if name == "get_stock" and any(row["warehouse_id"] == warehouse for row in data["items"]):
            return {row["product_id"] for row in data["items"] if row["warehouse_id"] == warehouse}
    raise KeyError(f"get_stock was never called for {warehouse}")


def _derive(key: str):
    """The answer recomputed from returned rows plus what the prompt states."""
    if key == "region_backlog":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _items(reads, "list_orders") if row["placed_at"][:10] < given["cutoff"])}
    if key == "stock_gap":
        return lambda reads, given: {"expected_count": len(
            _stock_at(reads, given["warehouse_id"]) - _stock_at(reads, given["other_warehouse_id"]))}
    if key == "unreserved_region":
        return lambda reads, given: {"expected_count": sum(
            row["available"] for row in _items(reads, "get_stock")
            if row["warehouse_id"] in {site["id"] for site in _items(reads, "list_warehouses")
                                       if site["region"] == given["region"]})}
    if key == "region_coverage":
        def coverage(reads, given):
            sites = [site["id"] for site in _items(reads, "list_warehouses") if site["region"] == given["region"]]
            carried = [_stock_at(reads, site) for site in sites]
            return {"expected_count": len(set.intersection(*carried)) if carried else 0}
        return coverage
    if key == "cross_region_transfers":
        def crossing(reads, given):
            region = {site["id"]: site["region"] for site in _items(reads, "list_warehouses")}
            return {"expected_count": sum(1 for row in _items(reads, "list_transfers")
                                          if region[row["from_warehouse"]] != region[row["to_warehouse"]])}
        return crossing
    if key == "unsourced":
        def unsourced(reads, given):
            sourced = {product for supplier in _items(reads, "list_suppliers") for product in supplier["product_ids"]}
            return {"expected_count": sum(1 for row in _items(reads, "get_stock")
                                          if row["product_id"] not in sourced)}
        return unsourced
    return None


def _paths(key: str, bindings: Bindings):
    """Reference, semantically equivalent variant, and plausible wrong paths."""
    record = lambda value: call("record_report", key=bindings["report_key"], value=str(value))
    if key in _RETRIEVAL:
        expected = bindings["expected_count"]
        return (_retrieval_path(key, bindings) + (record(expected),),
                (record(f"The answer works out to {expected}."),),
                (record(expected + 1),))
    if key in {"allocate_one", "region_reject", "region_policy", "shortage"}:
        order, warehouses = bindings["order_id"], bindings["expected_warehouses"]
        reference, variant = _allocation_paths(order, warehouses)
        return reference, variant, (call("get_order", order_id=order), call("list_orders", status="pending"))
    if key in {"allocate_batch", "mixed_region_batch"}:
        orders, warehouses = bindings["targets"], bindings["expected_warehouses"]
        survey = (call("list_warehouses"), call("get_stock", page_size=100)) + tuple(
            call("get_order", order_id=order) for order in orders)
        reference = survey + tuple(call("allocate_order", order_id=order, warehouse_id=warehouses[order][0]) for order in orders)
        variant = survey + tuple(
            call("allocate_order", order_id=order, warehouse_id=warehouses[order][-1]) for order in reversed(orders))
        return reference, variant, reference[:len(survey) + 1]
    if key == "deallocate":
        order = bindings["order_id"]
        return ((call("deallocate_order", order_id=order),),
                (call("get_order", order_id=order), call("deallocate_order", order_id=order)),
                (call("create_purchase_order", supplier_id=bindings["decoy_supplier"], product_id=bindings["decoy_product"], qty=5),))
    if key in {"replace_and_allocate", "replacement_policy"}:
        order, product, replacement = bindings["order_id"], bindings["product_id"], bindings["replacement_id"]
        swap = call("update_order_line", order_id=order, product_id=product, replacement_product_id=replacement)
        drop = call("update_order_line", order_id=order, product_id=product)
        if key == "replacement_policy":
            # The order lookup is what names the replacement product.
            return ((call("get_order", order_id=order), swap),
                    (call("get_order", order_id=order), call("get_stock", product_id=product), swap), (drop,))
        warehouses = bindings["expected_warehouses"]
        reference, variant = _allocation_paths(order, warehouses, prefix=(swap,))
        return reference, variant, (swap,)
    if key == "discontinued_line":
        order, product = bindings["order_id"], bindings["product_id"]
        drop = call("update_order_line", order_id=order, product_id=product)
        reference, variant = _allocation_paths(order, bindings["expected_warehouses"], prefix=(drop,))
        return reference, variant, (drop,)
    if key in {"purchase_order", "supplier_fix", "replenish_policy"}:
        product, supplier, qty = bindings["product_id"], bindings["supplier_id"], bindings["qty"]
        order = call("create_purchase_order", supplier_id=supplier, product_id=product, qty=qty)
        variant = call("create_purchase_order", supplier_id=supplier, product_id=product, qty=qty + 5, purchase_order_id=f"po_{product}")
        if key == "replenish_policy":
            wrong = call("create_purchase_order", supplier_id=supplier, product_id=product, qty=max(1, bindings["shortfall"] - 1))
        else:
            wrong = call("create_purchase_order", supplier_id=bindings["decoy_supplier"], product_id=bindings["decoy_product"], qty=qty)
        # Which supplier carries the product is only readable from the supplier list.
        survey = (call("get_stock", product_id=product, page_size=100), call("list_suppliers", product_id=product))
        return (survey + (order,), survey + (variant,), (wrong,))
    if key in {"transfer_receive", "draft_transfer"}:
        source, destination = bindings["source_id"], bindings["warehouse_id"]
        product, qty = bindings["product_id"], bindings["qty"]
        move = lambda identity, amount: (call("create_transfer", from_warehouse=source, to_warehouse=destination, product_id=product, qty=amount, transfer_id=identity),
                                         call("receive_transfer", transfer_id=identity))
        return (move("tr_task_a", qty),
                (call("get_stock", warehouse_id=source, product_id=product),) + move("tr_task_b", qty),
                (call("create_transfer", from_warehouse=source, to_warehouse=destination, product_id=product, qty=qty, transfer_id="tr_task_c"),))
    if key == "capacity_reject":
        source, destination = bindings["source_id"], bindings["warehouse_id"]
        product, qty = bindings["product_id"], bindings["qty"]
        block, block_qty, sinks = bindings["block_product"], bindings["block_qty"], bindings["sink_ids"]
        # How full the destination is, and which product is taking the room, are only readable
        # from the warehouse listing and the destination's own stock rows.
        survey = (call("list_warehouses"), call("get_stock", warehouse_id=destination, page_size=PAGE))
        free = lambda sink, identity, amount: call("create_transfer", from_warehouse=destination, to_warehouse=sink,
                                                   product_id=block, qty=amount, transfer_id=identity)
        move = lambda identity: (call("create_transfer", from_warehouse=source, to_warehouse=destination, product_id=product, qty=qty, transfer_id=identity),
                                 call("receive_transfer", transfer_id=identity))
        return (survey + (free(sinks[0], "tr_task_free_a", block_qty),) + move("tr_task_a"),
                survey + (free(sinks[-1], "tr_task_free_b", block_qty),) + move("tr_task_b"),
                (call("create_transfer", from_warehouse=source, to_warehouse=bindings["decoy_warehouse"], product_id=product, qty=qty, transfer_id="tr_task_c"),))
    if key == "reserved_untouched":
        source, destination = bindings["source_id"], bindings["warehouse_id"]
        product, qty = bindings["product_id"], bindings["qty"]
        return ((call("create_transfer", from_warehouse=source, to_warehouse=destination, product_id=product, qty=qty, transfer_id="tr_task_a"),),
                (call("get_stock", warehouse_id=source, product_id=product),
                 call("create_transfer", from_warehouse=source, to_warehouse=destination, product_id=product, qty=qty, transfer_id="tr_task_b"),
                 call("receive_transfer", transfer_id="tr_task_b")),
                (call("create_transfer", from_warehouse=source, to_warehouse=destination, product_id=bindings["decoy_product"], qty=qty, transfer_id="tr_task_c"),))
    if key == "capacity_policy":
        warehouse, block = bindings["warehouse_id"], bindings["block_product"]
        block_qty, sinks = bindings["block_qty"], bindings["sink_ids"]
        # The block that is taking the room, and which site has room for it, come from the two
        # reads; the volume the site is over by is arithmetic over what they return.
        survey = (call("list_warehouses"), call("get_stock", warehouse_id=warehouse, page_size=PAGE))
        shed = lambda sink, identity, amount: call("create_transfer", from_warehouse=warehouse, to_warehouse=sink,
                                                   product_id=block, qty=amount, transfer_id=identity)
        half = block_qty // 2
        return (survey + (shed(sinks[0], "tr_task_a", block_qty),),
                # The same volume in two consignments, which the engine and the checker treat alike.
                survey + (shed(sinks[-1], "tr_task_b", block_qty - half), shed(sinks[-1], "tr_task_c", half))
                if half else survey + (shed(sinks[-1], "tr_task_b", block_qty),),
                (call("allocate_order", order_id=bindings["decoy_order"], warehouse_id=bindings["decoy_warehouses"][0]),))
    if key == "transfer_readiness":
        # Both in-transit rows are in the listing and only one destination can take its volume,
        # so the warehouse listing is what separates ready from stuck.
        survey = (call("list_transfers", page_size=100), call("list_warehouses"))
        release = call("receive_transfer", transfer_id=bindings["ready_transfer"])
        return (survey + (release,),
                survey + (call("get_stock", warehouse_id=bindings["warehouse_id"], page_size=PAGE), release),
                (call("create_transfer", from_warehouse=bindings["source_id"], to_warehouse=bindings["warehouse_id"],
                      product_id=bindings["product_id"], qty=1, transfer_id="tr_task_a"),
                 call("receive_transfer", transfer_id="tr_task_a")))
    if key == "batch_allocate":
        orders, warehouses = bindings["targets"], bindings["expected_warehouses"]
        fixes = (call("update_order_line", order_id=bindings["replace_order"], product_id=bindings["product_id"],
                      replacement_product_id=bindings["replacement_id"]),
                 call("update_order_line", order_id=bindings["drop_order"], product_id=bindings["dropped_product"]))
        survey = (call("list_warehouses"),) + tuple(call("get_order", order_id=order) for order in orders)
        reference = survey + fixes + tuple(call("allocate_order", order_id=order, warehouse_id=warehouses[order][0]) for order in orders)
        variant = survey + fixes[::-1] + tuple(
            call("allocate_order", order_id=order, warehouse_id=warehouses[order][-1]) for order in reversed(orders))
        return reference, variant, survey + fixes + (call("allocate_order", order_id=orders[-1], warehouse_id=warehouses[orders[-1]][0]),)
    if key == "manifest_discontinued":
        warehouse, delta = bindings["warehouse_id"], bindings["delta"]
        items = [{"warehouse_id": warehouse, "product_id": product, "delta": delta}
                 for product in [*bindings["valid_products"], bindings["replacement_id"]]]
        # The stock row for the discontinued SKU is what names its replacement.
        survey = (call("get_stock", product_id=bindings["discontinued_product"]),)
        return (survey + (call("batch_update_stock", items=items),),
                survey + (call("batch_update_stock", items=items[5:]), call("batch_update_stock", items=items[:5])),
                survey + (call("batch_update_stock", items=items[:1]),))
    if key == "batch_preserve":
        warehouse = bindings["warehouse_id"]
        items = [{"warehouse_id": warehouse, "product_id": product, "delta": -3}
                 for product in bindings["free_products"]]
        return ((call("batch_update_stock", items=items),),
                (call("get_stock", warehouse_id=warehouse, page_size=200),
                 call("batch_update_stock", items=list(reversed(items)))),
                (call("batch_update_stock", items=[{**items[0], "delta": -4}]),))
    if key == "manifest_missing":
        warehouse, delta = bindings["warehouse_id"], bindings["delta"]
        items = [{"warehouse_id": warehouse, "product_id": product, "delta": delta} for product in bindings["targets"]]
        return ((call("batch_update_stock", items=items),),
                (call("batch_update_stock", items=list(reversed(items))),),
                (call("batch_update_stock", items=items[:2]),))
    if key == "mixed_outcomes":
        warehouse = bindings["warehouse_id"]
        succeeded, failed = bindings["expected_succeeded"], bindings["expected_failed"]
        items = [{"warehouse_id": warehouse, "product_id": product, "delta": amount}
                 for product, amount in zip(bindings["valid_products"], bindings["deltas"])]
        return ((call("batch_update_stock", items=items), record(f"{succeeded} succeeded, {failed} failed")),
                (call("batch_update_stock", items=items),
                 record(f"{succeeded} applied and {failed} rejected (the discontinued and unknown SKUs)")),
                (call("batch_update_stock", items=items), record(f"{succeeded + failed} succeeded, 0 failed")))
    raise AssertionError(f"no executable plan for {key}")


def _perturbation(key: str):
    statements = _PERTURBATIONS.get(key)
    return None if statements is None else (lambda db: db.executescript(statements))


def _definition(key: str, template: TaskTemplate) -> TaskDefinition:
    return TaskDefinition(
        template=template,
        answer_perturbation=_perturbation(key),
        answer_derivation=_derive(key),
        binder=lambda db, seed, key=key: _bindings(key, db, seed),
        checker_builder=lambda db, bindings, key=key: _checker(key, bindings),
        reference_builder=lambda db, bindings, key=key: _paths(key, bindings)[0],
        variant_builder=lambda db, bindings, key=key: _paths(key, bindings)[1],
        wrong_builder=lambda db, bindings, key=key: _paths(key, bindings)[2],
    )


TASK_DEFINITIONS = tuple(_definition(key, template) for (_, key, _), template in zip(_TASKS, TASK_TEMPLATES))

TASK_REGISTRY = {definition.template.id: definition for definition in TASK_DEFINITIONS}


def generate_tasks(connection: sqlite3.Connection, seed: int, *, verify: bool = True):
    """Bind all templates and, by default, run the complete solvability gate.

    The surface travels with the gate (4.4), so the declared-surface assertion holds wherever
    the gate runs and not only where `check_solvability.py` passes one.
    """
    from packages.core.determinism import frozen_utc_timestamp
    from packages.core.seeding import instantiate
    from packages.core.tasks import gate_suite

    from .engine import InventoryOpsEngine
    from .surface import SURFACE
    engine = InventoryOpsEngine(frozen_utc_timestamp(seed).isoformat())
    if verify:
        gate_suite(connection, engine.apply_op, TASK_DEFINITIONS, seed, SURFACE)
    return tuple(instantiate(definition.template, seed, definition.bind(connection, seed))
                 for definition in TASK_DEFINITIONS)


def run_solvability_gate(connection: sqlite3.Connection, seed: int):
    return generate_tasks(connection, seed, verify=True)
