"""Frozen capability-neutral interface declaration."""

from spec.operations import OperationError
from spec.surface import ErrorSpec, HelpNode, HintRule, OperationSpec, SuiteSurface, SummaryRule, scoped_taxonomy

_READ = ("list_orders", "get_order", "get_stock", "list_warehouses", "list_transfers", "list_suppliers")
_WRITE = ("allocate_order", "deallocate_order", "update_order_line", "create_transfer", "receive_transfer", "create_purchase_order", "batch_allocate", "batch_update_stock", "record_report")

# Which codes each operation can actually return, from a hand audit of the engine's raise sites
# (2.4). Every mutating operation used to declare the whole taxonomy, which was wrong twice over:
# `record_report` cannot refuse anything but a malformed call, and nine codes the engine does
# raise - the `*_not_found` family, `warehouse_invalid`, `quantity_invalid`,
# `supplier_product_invalid`, `allocation_not_found`, `line_not_found` - were declared by no
# operation at all, so their hints never fired and F4-on rendered nothing beyond their message.
# `tests/test_error_declarations.py` re-derives this table from the engine source, so a new
# failure branch cannot arrive undeclared.
#
# A batch operation declares `partial_batch_failure` and nothing else: whatever an item fails
# with, the call's own result code is the partial failure, and the item's code travels in the
# per-item results the response already carries.
_RAISES = {
    "list_orders": ("page_cursor_invalid",),
    "get_order": ("order_not_found",),
    "get_stock": ("page_cursor_invalid",),
    "list_warehouses": (),
    "list_transfers": ("page_cursor_invalid",),
    "list_suppliers": ("page_cursor_invalid",),
    # No `capacity_exceeded`: reserving stock moves no volume, so an allocation cannot run a
    # warehouse out of space (2.6). Capacity is a precondition of the movement operations.
    "allocate_order": ("order_not_found", "warehouse_not_found", "order_status_invalid", "line_discontinued", "insufficient_unreserved_stock", "wrong_region_precondition"),
    "deallocate_order": ("allocation_not_found",),
    "update_order_line": ("order_not_found", "order_status_invalid", "line_not_found", "product_not_found", "line_discontinued"),
    "create_transfer": ("quantity_invalid", "warehouse_invalid", "warehouse_not_found", "product_not_found", "stock_not_found", "insufficient_unreserved_stock", "capacity_exceeded"),
    "receive_transfer": ("transfer_not_found", "transfer_not_receivable", "capacity_exceeded"),
    "create_purchase_order": ("supplier_product_invalid", "quantity_invalid"),
    "record_report": (),
    "batch_allocate": ("partial_batch_failure",),
    "batch_update_stock": ("partial_batch_failure",),
    "allocate_orders": ("partial_batch_failure",),
    "stock_shortfall": (),
}

# F4's on pole: the precondition the call violated, the enumerated values where the operand has a
# closed set, and an alternative *operation*. No entry names the resolution - which warehouse
# would fit, which product replaces a discontinued line - because those are the deciding answers
# of the allocation and replacement families (1.2). The `message` column used to be a second copy
# of the precondition, which rendered the same sentence twice in the F6 catalogue.
_ERRORS = {
    "order_not_found": ("order_id", "The order does not exist.", "Use an order id a listing returned.", ()),
    "warehouse_not_found": ("warehouse_id", "The warehouse does not exist.", "Use a warehouse id the warehouse listing returned.", ()),
    "warehouse_invalid": ("to_warehouse", "The source and destination are the same warehouse.", "A transfer must move stock between two different warehouses.", ()),
    "product_not_found": ("product_id", "The product does not exist.", "Use a product id a stock row or an order line names.", ()),
    "stock_not_found": ("product_id", "No stock row exists for that warehouse and product.", "The warehouse must already carry the product.", ()),
    "transfer_not_found": ("transfer_id", "The transfer does not exist.", "Use a transfer id the transfer listing returned.", ()),
    "line_not_found": ("product_id", "The order has no line for that product.", "Use a product id one of the order's lines names.", ()),
    "allocation_not_found": ("order_id", "The order has no allocation to release.", "The order must be allocated.", ()),
    "capacity_exceeded": ("to_warehouse", "The destination has no free storage space for this volume.", "Stock on hand plus inbound volume must not exceed the destination's capacity, and a receipt must fit on the floor beside what is already there.", ("list_warehouses",)),
    "insufficient_unreserved_stock": ("qty", "The source lacks unreserved stock for this quantity.", "Available quantity is on hand minus reserved.", ("create_transfer", "create_purchase_order")),
    "wrong_region_precondition": ("warehouse_id", "A regional rule refused this allocation.", "Use an in-region warehouse whenever one can fulfill the order.", ("list_warehouses",)),
    "order_status_invalid": ("order_id", "The order's status does not admit this change.", "The order must be pending.", ("get_order",)),
    "line_discontinued": ("product_id", "A line names a discontinued product.", "Replace or remove discontinued lines.", ("update_order_line",)),
    "transfer_not_receivable": ("transfer_id", "The transfer's status does not admit receipt.", "The transfer must be in transit.", ()),
    "quantity_invalid": ("qty", "The quantity is not a positive whole number of units.", "Quantities must be positive integers.", ()),
    "supplier_product_invalid": ("supplier_id", "The supplier does not carry that product.", "Order from a supplier whose catalogue lists the product.", ("list_suppliers",)),
    "partial_batch_failure": (None, "One or more items failed; the successful ones are durable.", "Inspect every item result and retry only failed work.", ()),
    "page_cursor_invalid": ("cursor", "The cursor is malformed or belongs to another query.", "Reuse a cursor only with its original filters.", ()),
    "invalid_argument": (None, "An operand is undeclared, missing, or of the wrong type.", "Use only the operands the operation declares, each with its declared type.", ()),
}


S = {"type": "string"}
N = {"type": "integer"}
# The cap rose with the data (5.2). A stock matrix of two thousand rows at a hundred a
# page needs more turns to walk than the run has, and letting the cap define difficulty
# would make the corpus a test of the page size rather than of the interface.
PAGE = {"page_size": {"type": "integer", "minimum": 1, "maximum": 200}, "cursor": {"type": ["string", "null"]}}


def _schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def _items(properties, required):
    return {"type": "array", "items": _schema(properties, required)}


# Argument names are the engine's own contract, declared once here so both transports and
# every cell expose the same operand vocabulary. F6 changes how much of this an agent sees
# at a time; it never changes what the operations accept.
_SCHEMAS = {
    "list_orders": (_schema({"status": S, "region": S, **PAGE}), "List orders, optionally filtered by status and region."),
    "get_order": (_schema({"order_id": S}, ("order_id",)), "Get one order with its lines and current allocation."),
    "get_stock": (_schema({"warehouse_id": S, "product_id": S, **PAGE}), "List stock rows with each product's reorder threshold and unit volume."),
    "list_warehouses": (_schema({}), "List warehouses with region, storage capacity, and what occupies it. Committed units are the volume of stock on hand plus the volume of transfers in transit to the site; reserving stock for an order occupies nothing extra."),
    "list_transfers": (_schema({"status": S, **PAGE}), "List stock transfers and their current status."),
    "list_suppliers": (_schema({"product_id": S, **PAGE}), "List suppliers and the products each one carries."),
    "allocate_order": (_schema({"order_id": S, "warehouse_id": S}, ("order_id", "warehouse_id")), "Reserve a pending order's lines at one warehouse."),
    "deallocate_order": (_schema({"order_id": S}, ("order_id",)), "Release an order's allocation and its reservations."),
    "update_order_line": (_schema({"order_id": S, "product_id": S, "replacement_product_id": {"type": ["string", "null"]}, "qty": N}, ("order_id", "product_id")), "Replace or remove one line of a pending order."),
    "create_transfer": (_schema({"from_warehouse": S, "to_warehouse": S, "product_id": S, "qty": N, "transfer_id": S}, ("from_warehouse", "to_warehouse", "product_id", "qty")), "Move unreserved stock between warehouses as an in-transit transfer."),
    # The conversion rule is engine mechanics, so its home is this description, which every cell
    # reads. It used to live only in an F5 hint, which meant F5-off cells could not learn it
    # anywhere (1.1 knowledge conservation).
    "receive_transfer": (_schema({"transfer_id": S}, ("transfer_id",)), "Receive an in-transit transfer into its destination. Receiving puts the transfer's volume on the destination's floor, so its inbound commitment becomes stock on hand and the volume has to fit there beside what the site already holds. Only in-transit transfers can be received."),
    "create_purchase_order": (_schema({"supplier_id": S, "product_id": S, "qty": N, "purchase_order_id": S, "eta": S}, ("supplier_id", "product_id", "qty")), "Order replenishment stock from a supplier."),
    "record_report": (_schema({"key": S, "value": {"type": ["string", "integer", "number"]}}, ("key", "value")), "Record a task answer under a report key."),
    "batch_allocate": (_schema({"items": _items({"order_id": S, "warehouse_id": S}, ("order_id", "warehouse_id"))}, ("items",)), "Allocate many orders, reporting each item's outcome."),
    "batch_update_stock": (_schema({"items": _items({"warehouse_id": S, "product_id": S, "delta": N}, ("warehouse_id", "product_id", "delta"))}, ("items",)), "Adjust many stock rows, reporting each item's outcome."),
}


# F3's on condition. A count of the rows the caller is already looking at is not a summary,
# which is what Stage 1's F3 measured; these state what the caller has to act on. Every one is
# arithmetic over values the engine already returned in the same response.
_PAGED = ("list_orders", "get_stock", "list_transfers", "list_suppliers")
_UNSEEN = SummaryRule(path="items", aggregation="remaining", label="not yet returned")
_BATCH_SUMMARIES = (
    SummaryRule(path="results.error_code", aggregation="keyed", label="failed items", key_path="index", unless_path="ok"),
    SummaryRule(path="results.error_code", aggregation="tally", label="failure codes", unless_path="ok"),
    SummaryRule(path="succeeded", aggregation="value", label="succeeded"),
)
_SUMMARIES = {
    "list_warehouses": (SummaryRule(path="items.committed_pct", aggregation="keyed", label="committed percent of capacity", key_path="id", limit=20),
                        SummaryRule(path="items.committed_pct", aggregation="max", label="fullest warehouse", key_path="id"),
                        SummaryRule(path="items.free_units", aggregation="max", label="most free space", key_path="id")),
    "get_stock": (SummaryRule(path="items.available", aggregation="flagged", label="below reorder threshold on this page", key_path="product_id", against_path="reorder_threshold", scope="page"), _UNSEEN),
    "batch_allocate": _BATCH_SUMMARIES,
    "batch_update_stock": _BATCH_SUMMARIES,
    "allocate_orders": _BATCH_SUMMARIES,
    "stock_shortfall": (SummaryRule(path="total_deficit", aggregation="value", label="total units short"),
                        SummaryRule(path="items.deficit", aggregation="max", label="largest shortfall", key_path="product_id")),
}


# F5's on condition: a rule for every code this suite can produce, so a hint fires wherever an
# agent is stuck rather than only after a partial batch. Each is a fixed next step for a code.
#
# 1.1 rewrote three of these. They named the move that solves the task (receive the inbound
# transfer, allocate in region) rather than the constraint that blocked it, which handed the
# error-recovery shape its own answer.
_ERROR_HINTS = {
    "capacity_exceeded": ("list_warehouses", "The destination has no room for this volume. Compare on-hand and committed units against capacity across warehouses before choosing again."),
    "insufficient_unreserved_stock": ("create_transfer", "Unreserved stock is short. Transfer stock in from another warehouse or raise a purchase order."),
    "wrong_region_precondition": ("list_warehouses", "A regional rule blocked this allocation. Check which warehouses serve the order's region and what each can fulfil."),
    "order_status_invalid": ("get_order", "Only pending orders can change. Deallocate first if the order is already allocated."),
    "line_discontinued": ("update_order_line", "Replace the discontinued line with its replacement product, or remove it, before allocating."),
    "transfer_not_receivable": ("list_transfers", "Only in-transit transfers can be received. Check the transfer's status."),
    # Two codes the engine has always raised and no operation declared, so F5 had no rule for
    # them however often an agent hit one (2.4).
    "transfer_not_found": ("list_transfers", "List transfers and use an id the listing returned."),
    "warehouse_invalid": ("list_warehouses", "A transfer moves stock between two different warehouses. Choose a destination other than the source."),
    "partial_batch_failure": ("get_stock", "Some items succeeded and are durable. Read the failed items' codes and retry only those."),
    "page_cursor_invalid": ("list_orders", "Restart pagination without a cursor, keeping the same filters."),
    "order_not_found": ("list_orders", "List orders and use an id the listing returned."),
    "warehouse_not_found": ("list_warehouses", "Use a warehouse id the warehouse listing returned."),
    "product_not_found": ("get_stock", "Use a product id a stock row names."),
    "stock_not_found": ("get_stock", "No stock row exists for that warehouse and product. Read the stock matrix first."),
    "supplier_product_invalid": ("list_suppliers", "List suppliers for the product and order from one that carries it."),
    "quantity_invalid": ("get_stock", "Quantities are whole units. Retry with a positive whole number."),
    "allocation_not_found": ("get_order", "The order has no allocation to release."),
    "line_not_found": ("get_order", "Read the order's lines and use a product id one of them names."),
    "invalid_argument": ("get_order", "Check the operand names and types this operation declares, then retry."),
}
_OK_HINTS = {
    "get_order": (HintRule(result_code="ok", suggested_operation="allocate_order", text="Read the order's lines and its current status before acting on it.", when_path="lines"),),
    "list_warehouses": (HintRule(result_code="ok", suggested_operation="list_transfers", text="Compare each warehouse's committed units against its capacity before planning movements. Committed units are stock on hand plus inbound volume, and list_transfers shows which transfers make up that inbound figure.", when_path="items"),),
    "get_stock": (HintRule(result_code="ok", suggested_operation="get_stock", text="More stock rows match than this page carries. Page on with the cursor before concluding.", when_path="next_cursor"),),
    "list_orders": (HintRule(result_code="ok", suggested_operation="list_orders", text="More orders match than this page carries. Page on with the cursor before concluding.", when_path="next_cursor"),),
    "list_transfers": (HintRule(result_code="ok", suggested_operation="list_transfers", text="More transfers match than this page carries. Page on with the cursor before concluding.", when_path="next_cursor"),),
    "list_suppliers": (HintRule(result_code="ok", suggested_operation="list_suppliers", text="More suppliers match than this page carries. Page on with the cursor before concluding.", when_path="next_cursor"),),
    "stock_shortfall": (HintRule(result_code="ok", suggested_operation="create_purchase_order", text="Rows are below their reorder threshold. Transfer stock in or order replenishment for them.", when_path="total_count"),),
}


# A line per operand, the attested bulk of a real tool declaration and what F6's off pole is now
# made of instead of an up-front error catalogue (1.5c). Held to 1.1's content rule, because this
# text is cell-varying and therefore a treatment: schema and engine mechanics only. Nothing here
# says which warehouse would fit, which product replaces a discontinued one, or what the regional
# rule decides; those are the deciding answers of the allocation and replacement families.
_OPERAND_DOCS = {
    "order_id": "Id of the order, as returned by an order listing.",
    "warehouse_id": "Id of the warehouse, as returned by the warehouse listing.",
    "product_id": "Id of the product, as named by a stock row or an order line.",
    "transfer_id": "Id of the transfer. Supply an existing one to reference it; on creation, omit it to have one assigned.",
    "supplier_id": "Id of the supplier, as returned by the supplier listing.",
    "purchase_order_id": "Id to give the purchase order. Omit to have one assigned.",
    "replacement_product_id": "Product to put in the line's place. Pass null to remove the line instead.",
    "from_warehouse": "Warehouse the stock leaves. Its unreserved quantity is what can move.",
    "to_warehouse": "Warehouse the stock is bound for. Its free storage space is what limits the volume.",
    "qty": "Number of units, a positive whole number.",
    "delta": "Signed change in units on hand. A negative delta may not take on hand below what is reserved.",
    "status": "Status to filter on. Omit to match every status.",
    "region": "Region to filter on. Omit to match every region.",
    "eta": "Expected arrival, as an ISO-8601 timestamp. Omit to record the current suite time.",
    "items": "One entry per row to act on. Each is attempted independently and reported separately.",
    "order_ids": "The orders to allocate, each attempted independently and reported separately.",
    "page_size": "Rows per page. Values outside the declared range are clamped into it.",
    "cursor": "Opaque continuation token from the previous page's next_cursor. Valid only for the same filters; omit for the first page.",
    "key": "The report key the question names. Use it verbatim.",
    "value": "The answer itself: a number for a count, an identifier for a lookup, a verdict for a judgement.",
}
_OPERAND_OVERRIDES = {
    ("allocate_order", "warehouse_id"): "Warehouse to reserve the order's lines at.",
    ("get_stock", "warehouse_id"): "Restrict to one warehouse's rows. Omit to read every warehouse's.",
    ("get_stock", "product_id"): "Restrict to one product's rows. Omit to read every product's.",
    ("list_suppliers", "product_id"): "Restrict to suppliers carrying this product. Omit to list every supplier.",
    ("stock_shortfall", "product_id"): "Restrict to one product. Omit to cover every product.",
    ("stock_shortfall", "region"): "Restrict to the warehouses of one region. Omit to cover every region.",
    ("update_order_line", "product_id"): "Product the line to change currently names.",
    ("update_order_line", "qty"): "Units the replacement line should carry. Omit to keep the current quantity.",
    ("create_purchase_order", "product_id"): "Product to order, which the supplier's catalogue must carry.",
}


def _operand_docs(name, schema):
    return tuple((operand, _OPERAND_OVERRIDES.get((name, operand)) or _OPERAND_DOCS[operand])
                 for operand in schema.get("properties", {}))


def _codes(name):
    """The codes one operation declares: its audited raise sites plus the boundary's own.

    `invalid_argument` is declared on every operation because the engine validates every call
    against its declared schema before dispatching it, so any operation can return it.
    """
    return tuple(dict.fromkeys((*_RAISES[name], "invalid_argument")))


def _hint_rules(name, errors):
    return tuple(HintRule(result_code=code, suggested_operation=_ERROR_HINTS[code][0], text=_ERROR_HINTS[code][1])
                 for code in errors if code in _ERROR_HINTS) + _OK_HINTS.get(name, ())


def _operation(name):
    errors = _codes(name)
    summaries = _SUMMARIES.get(name, (_UNSEEN,) if name in _PAGED else ())
    input_schema, description = _SCHEMAS[name]
    return OperationSpec(name=name, description=description, input_schema=input_schema, output_schema={"type":"object"}, mutating=name in _WRITE, errors=errors, operand_docs=_operand_docs(name, input_schema), summary_rules=summaries, hint_rules=_hint_rules(name, errors))


# F2's on condition. Both are engine operations, live in every cell and exposed only when
# aggregation is on, and both are attested in the independently derived workflow specification
# (`docs/suites/composite-provenance.md`): auto-allocation is NetSuite's and Manhattan's shape,
# and a shortfall list is NetSuite's reorder-point screen. `allocate_orders` publishes the rule it
# chose by, as a vendor that picks a resource must; it no longer names the warehouses that would
# have fitted where it failed, which was a feasibility computation and the allocation families'
# own deciding answer.
_COMPOSITE_SCHEMAS = {
    "allocate_orders": (_schema({"order_ids": {"type": "array", "items": S}}, ("order_ids",)),
                        "Allocate many orders, choosing an in-region warehouse that can fulfill each one, and report each order's outcome and the selection rule used."),
    "stock_shortfall": (_schema({"region": S, "product_id": S}),
                        "List every stock row whose unreserved quantity is below the product's reorder threshold, with the deficit, across all warehouses in a region."),
}
# 1.5f: the role each one plays, declared rather than inferred, because an aggregator that saves
# a page walk and a composite that decides where stock goes are different treatments.
_COMPOSITE_ROLES = {"allocate_orders": "decision", "stock_shortfall": "aggregation"}
COMPOSITES = tuple(
    OperationSpec(name=name, description=description, input_schema=schema, output_schema={"type": "object"},
                  mutating=name == "allocate_orders", composite_role=_COMPOSITE_ROLES[name],
                  errors=_codes(name), operand_docs=_operand_docs(name, schema),
                  summary_rules=_SUMMARIES[name],
                  hint_rules=_hint_rules(name, _codes(name)))
    for name, (schema, description) in _COMPOSITE_SCHEMAS.items()
)

OPERATIONS = tuple(_operation(name) for name in _READ + _WRITE)

SURFACE = SuiteSurface(
    suite_id="inventory_ops", version="1", description="Regional order allocation and inventory movement.",
    operations=OPERATIONS,
    error_taxonomy=scoped_taxonomy(tuple(ErrorSpec(error=OperationError(code=code, message=message, field=field, precondition=precondition, alternatives=alternatives)) for code,(field,message,precondition,alternatives) in _ERRORS.items()), OPERATIONS, COMPOSITES),
    composites=COMPOSITES,
    help_tree=(
        HelpNode(name="orders", summary="Find, inspect, allocate, and deallocate orders."),
        HelpNode(name="inventory", summary="Inspect stock and move or replenish it."),
        HelpNode(name="batch", summary="Run deterministic per-item partial-success work."),
    ),
)
