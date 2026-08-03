# Suite: Order & Inventory Ops

Shopify-admin/WMS-shaped scenario for the same fictional retailer as the support suite (shared flavour, independent data).
The agent plays an operations coordinator moving stock and orders around under capacity and status constraints.
This is the heaviest mutation workload and the best fit for measuring aggregation, batch semantics, and compaction on large flat tables.

## 1. The situation

Orders flow into regional warehouses with finite capacity.
Stock runs low, products get discontinued, transfers move inventory between warehouses, and purchase orders replenish from suppliers with lead times.
Tasks are the daily grind of ops: allocate orders, rebalance stock, reconcile bulk changes, and do it without violating capacity or status rules.
Constraint satisfaction is the difficulty core: most tasks have many valid solutions and the checker accepts any state satisfying the constraints, never one blessed path.

## 2. Data model

- `products` - id, sku, name, category, unit_volume, discontinued flag, replacement_product_id (nullable).
- `warehouses` - id, name, region, capacity_units.
- `stock` - warehouse_id, product_id, qty_on_hand, qty_reserved.
- `orders` - id, region, status (pending/allocated/picking/shipped/cancelled), placed_at.
- `order_lines` - order_id, product_id, qty.
- `allocations` - order_id, warehouse_id, created_at.
- `transfers` - id, from_warehouse, to_warehouse, product_id, qty, status (draft/in_transit/received).
- `suppliers` - id, name, lead_time_days, products supplied.
- `purchase_orders` - id, supplier_id, product_id, qty, status, eta.

## 3. Rules (where the difficulty lives)

Engine-enforced, parameters seeded:

- Warehouse capacity: `capacity_units` is physical storage volume. What occupies it is stock on hand plus the volume of transfers already in transit to the site, and `list_warehouses` reports the two components and their total separately.
  Reserving stock for an order occupies nothing extra, so the capacity precondition sits on `create_transfer` (committed volume plus the consignment must fit) and on `receive_transfer` (the volume must fit on the floor beside what is already there), and not on `allocate_order`.
  This replaced a model in which reservations and inbound volume consumed capacity while stock on hand consumed nothing, under which moving stock out of a full warehouse changed no number and receiving a lorry freed space.
- Region preference: orders should allocate to an in-region warehouse when one can fulfill them; cross-region allocation is allowed only when no in-region warehouse can (engine enforces the precondition).
- Discontinued rule: an order containing a discontinued product cannot leave `pending` unless the line is swapped to the replacement product (when one exists) or removed.
- Reservation rule: allocating reserves stock; qty_on_hand minus qty_reserved is the only allocatable quantity.
- Transfer rule: transfers ship only from unreserved stock; receiving is not instant (in_transit until a `receive_transfer` call), which creates the suite's eventually-consistent read.
- Reorder threshold: a seeded per-product threshold under which replenishment is expected; used by retrieval tasks and hints.

## 4. Tools

| Tool | Behaviour |
|---|---|
| `list_orders` | Filter by status/region, cursor-paginated, deliberately long lists |
| `get_order` | Order with lines, each carrying its product's discontinued flag and replacement |
| `get_stock` | Stock for warehouse or product, paginated, with reorder threshold, unit volume, discontinued flag, and replacement |
| `list_warehouses` | Warehouses with capacity, stock on hand, inbound volume, free space, and committed percent |
| `list_transfers` | Transfers and their status, filterable by status, paginated |
| `list_suppliers` | Suppliers with the products each carries, filterable by product, paginated |
| `allocate_order` | Allocate an order to a warehouse (validates all rules) |
| `deallocate_order` | Reverse an allocation |
| `update_order_line` | Swap or remove a line (discontinued handling) |
| `create_transfer` / `receive_transfer` | Move stock between warehouses |
| `create_purchase_order` | Replenish from a supplier |
| `batch_allocate` | Allocate many orders in one call; partial-failure semantics with per-item results |
| `batch_update_stock` | Bulk stock adjustment; partial-failure semantics |

With F2 on, two composite operations appear: `allocate_orders(order_ids)`, which picks an in-region warehouse that can fulfill each order, allocates it, and names the warehouses that would have fitted where it cannot; and `stock_shortfall(region)`, which returns every stock row whose unreserved quantity is below the product's reorder threshold, with the deficit.
Both are engine operations present in every cell and exposed as tools only when F2 is on.
Composites never bypass rules: `allocate_orders` allocates through the same `allocate_order` enforcement, so the regional and stock preconditions refuse the same work, and `stock_shortfall` returns no row a walk of `get_stock` would not find.
The parity test in `tests/test_composites.py` proves both per seed.

## 5. Error taxonomy

- `capacity_exceeded`, `insufficient_unreserved_stock`, `wrong_region_precondition`
- `order_status_invalid`, `line_discontinued`, `no_replacement_available`
- `transfer_not_receivable` (still in transit), `partial_batch_failure` (with per-item detail)
- `not_found` variants, `page_cursor_invalid`

## 6. Task templates and checkers

- **Multi-step mutation (flagship):** "Allocate every pending order in region {r} without exceeding any warehouse capacity." Checker: all such orders allocated, capacity constraints hold, region preference satisfied. Any valid assignment passes.
- **Constraint + transfer:** the tight site is over-committed at 103 percent of its capacity, and the task is to bring its committed units under 80 percent without disturbing a reservation. The move is to send a block of stock to a site with room, which is also what unblocks the inbound transfer that cannot be put away. Checker: utilisation predicate, reservations conserved, allocation count unchanged.
- **Batch partial failure:** "Bulk-adjust stock from this delivery manifest" where some SKUs are discontinued; checker verifies correct rows updated, failures reconciled via replacement products.
- **Error recovery:** obvious allocation hits `insufficient_unreserved_stock`; correct path creates and receives a transfer first.
- **Retrieval:** "How many orders in region {r} were placed before {date}?" The count is filed under an answer key the prompt names, and the checker requires that field to carry exactly one number. A region's book is three or four pages, placement date is not a filter, and `list_orders` orders by id, so the honest path follows the cursor to the end. The other five are set arithmetic and joins across reads: what one site carries that another does not, what every site in a region carries, a region's unreserved units of one SKU, which transfers cross a region boundary, and which stocked products have no supplier.
  "How many SKUs are below their reorder threshold across all warehouses" was this suite's retrieval flagship until 2026-07-30. It was withdrawn for being two different tasks: seventeen pages of stock in the untreated cell and one `stock_shortfall` call in the treated one, which is a win planted by construction rather than an effect of the interface.

## 7. Seeding

- Counts per seed: 100-150 products, 12-16 warehouses, 2000-3000 orders, stock levels drawn to guarantee task tension (the generator plants shortage and over-capacity situations deliberately, then verifies solvability).
- The data carries the variation the questions ask about, and the generator asserts each of these on every seed. Stock covers 60 to 85 percent of the warehouse-by-product matrix rather than all of it, with every product held at one site per region so a regional allocation always exists. Orders past the first forty carry a status mix and a ninety-day spread of placement dates. The transfer book holds two dozen drafts and receipts beside exactly two in-transit rows, and a third would move a figure three templates are measured against. About 15 percent of products have no supplier.
- Capacity is derived from the stock the seed actually placed, because it is a property of the building: every site is set to 55 to 75 percent full, the spare site to 40 percent, and the tight site to 91 percent with a further 12 percent in transit to it. One unreserved block worth 30 percent of the tight site's capacity is the lever, so a single transfer clears the over-commitment. The two in-transit rows differ in one thing only, which is whether their destination has floor space for them.
- Since 2.5 (2026-07-31) every scenario role is drawn per seed rather than pinned to an id. Six scenario products are sampled per seed and take the roles the first six SKUs used to hold: which two are discontinued, which one replaces the retired one, and which one the transfer families move. The tight, spare, and ready warehouses are sampled instead of being `wh_01`, `wh_02`, and `wh_03`, and the orders carrying the shortage, the replaceable line, the unreplaceable line, and the standing allocation are drawn from the pending block. The binders find each of these by measuring - the over-committed site is the one whose committed volume exceeds its capacity, the standing allocation is read out of the allocations table - so nothing downstream names an id.
- Faker plus a product-name generator shared with the support suite for brand coherence.
- Capacity, thresholds, lead times drawn from realistic ranges per seed.
- One order is planted already allocated, so every task about reservations starts from stock that is genuinely committed; a fresh seed otherwise reserves nothing.
- The solvability gate is critical here: it computes a feasible assignment for every constraint task and asserts the checker passes on it, then replays a second, different feasible assignment to prove the checker accepts any valid solution rather than one blessed one, and a near-miss assignment it must reject. All are discarded.

## 8. Factor manifestation notes

- F1 compaction has its best case here: long uniform order and stock tables are exactly what TOON compresses well; contrast with the support suite's nested threads gives the per-data-shape compaction result.
- F2 aggregation is most valuable here (rebalancing is many calls when done atomically); expect the largest F2 delta in this suite.
- F3 summaries turn `list_warehouses` raw numbers into utilisation percentages and name the site with the most free space; the off condition forces the agent to do arithmetic, a deliberate, realistic contrast.
- F4 errors carry the constraint that bound and the state that violated it (`capacity_exceeded`: capacity, what is on the floor, free units); which warehouses would fit is a prescription and is rendered in no cell.
- F5 hints suggest next steps after partial batch failures.

## 9. Declared scope

What this suite deliberately does not model, recorded so "realistic enterprise workload" is bounded rather than implied. The audit table is in `docs/suites/realism-audit.md`.

- **Single-warehouse allocation.** An order is reserved at one site or not at all. Real order management systems split-ship across sites and reserve line by line; adding that would make every allocation task a partition problem rather than a choice, which is a different difficulty from the one being measured.
- **No putaway, pick, pack, or ship.** Stock becomes on hand the moment a transfer is received, and an allocation is the last state an order reaches here.
- **Capacity is one number.** Real warehouses have racking classes, temperature zones, and dock schedules; this surface has one volume figure per site.
- **`record_report` has no product analogue.** It is the benchmark's answer channel, present in every cell, and it exists so a reported count can be scored as a value rather than as prose.

### Divergences from surveyed practice (1.5h)

Identical to the other two suites; see `docs/suites/customer-support.md` section 9 for the full statement and `research/mcp-axi-tool-research-results.md` for the evidence.

- Pagination with `total_count` is justified by the order-management systems this suite imitates and by GitHub, not by the sample median.
- `additionalProperties: false` is stricter than practice (0 of 5).
- One tool per operation is finer-grained than practice.
- Definitive empty states, truncation disclosure, ambient context, and machine remedy fields are shipped practices no factor in this design covers.
