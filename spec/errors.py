"""What an error is allowed to say, and which pole says it.

Item 1.2 of the second work order: F4's on pole was computing resolutions rather than reporting
constraints.  An error that names the eligible refund method, the operator actually on call, or
the warehouses that would fit is an oracle beyond the guideline, and it was built with knowledge
of the checkers.  Item 1.5b then moved the off pole up to surveyed practice, because four of five
surveyed MCP servers name the offending field and value in their ordinary, untuned error path.

So every detail an engine emits carries a class, declared here once for all three suites, and the
renderer is what enforces it:

- `DIAGNOSIS` - the state that violated the constraint, or arithmetic over values the same
  response already carries.  Elapsed days, both windows, free units, the required channel, which
  products are short.  These are F4's on-pole treatment.
- `PRESCRIPTION` - the computed resolution.  The eligible method, the on-call's identity, the
  warehouses with room, the replacement product.  These are never rendered, in any cell, because
  no surveyed system ships them and because each one is a task family's deciding answer.
- `PAYLOAD` - the result speaking through the error, which belongs to the response and its
  summary rather than to F4's dose.  A partial batch's per-item results are the only case.

`OperationError` validates against this table, so an engine cannot introduce an unclassified
detail: the error would fail to construct the moment its branch is exercised.  The precedent
column and the boundary-case decision are recorded in `docs/modules/interface-layer.md` 2.6.
"""

DIAGNOSIS = frozenset({
    # Shared boundary
    "sqlite_error",
    # Customer Support Desk
    "ticket_status", "ticket_customer_id", "order_line_customer_id", "purchased_qty",
    "already_refunded_qty", "refundable_qty", "delivered_at", "days_since_delivery",
    "original_window_days", "store_credit_window_days", "tier_extension_days", "amount",
    "approval_threshold",
    # Incident Alerting & Routing
    "service_id", "window_ends_utc", "required_channel", "severity", "service_tier",
    "operator_id", "team_id", "configured_target", "step_order", "eligible_after_minutes",
    "elapsed_minutes", "minutes_to_wait", "incident_id", "dependency_service_id",
    "alert_status",
    # Order & Inventory Ops
    "order_status", "discontinued_product_ids", "short_product_ids", "capacity_units",
    "committed_units", "free_units", "order_region", "available_qty", "requested_qty",
    "shortfall_qty", "transfer_status", "warehouse_id", "qty_on_hand", "qty_reserved",
    "min_delta", "required_units", "on_hand_units",
})

# Kept in the table rather than deleted from the engines, so the classification is auditable and
# a field cannot quietly come back as a diagnosis. Each entry names why it is a resolution.
PRESCRIPTION = {
    "reopen_with": "a per-code remedy string; the named alternative operation channel carries this",
    "eligible_method": "the refund method the policy would accept, which is the deciding answer "
                       "of the policy-inference families",
    "policy_article_id": "which of the returns articles is current, which defuses the superseded "
                         "edition the corpus plants",
    "max_qty_without_approval": "a feasibility computation over the threshold and the unit price",
    "max_qty_that_fits": "a feasibility computation over free capacity and unit volume",
    "team_lead_id": "a resolved identity; the escalation policy names the target, the roster "
                    "resolves it",
    "actual_oncall": "a resolved identity, and the deciding answer of the routing families",
    "upstream_incident_id": "the incident the alert should be attached to, which is the deciding "
                            "answer of the dependency-grouping family; the diagnosis is that the "
                            "dependency already has an open incident",
    "required_commander": "a resolved identity, and the deciding answer of the commander family",
    "deallocate_first": "a computed remedy flag for one code",
    "replacement_product_ids": "the replacement products, which is the deciding answer of the "
                               "discontinued-line families",
    "replacement_product_id": "as above, for the batch branch",
    "warehouses_with_room": "a feasibility computation over every warehouse; quota-axi's "
                            "limitingWindowIds names the constraint that bound, not a set of "
                            "alternative resources that would satisfy the request",
    "in_region_warehouses": "as above, restricted to the order's region",
    "suggested_warehouses": "as above, carried on a batch item",
}

PAYLOAD = frozenset({"results", "succeeded", "failed"})

# 1.5b: a closed, documented kind set, which every surveyed AXI CLI ships (4 to 9 kinds) and
# which GitHub's engineered error path carries as `kind`. Codes are what an agent branches on;
# kinds are what it can branch on without knowing the suite, so the set is fixed here and a code
# outside it is a build error rather than an unlabelled error at runtime.
KINDS = ("not_found", "invalid_argument", "precondition_failed", "policy_violation", "conflict",
         "partial_failure")
KIND_OF = {
    # not_found
    **{code: "not_found" for code in (
        "not_found", "alert_not_found", "service_not_found", "team_not_found", "operator_not_found",
        "policy_not_found", "incident_not_found", "order_not_found", "warehouse_not_found",
        "product_not_found", "stock_not_found", "transfer_not_found", "line_not_found",
        "allocation_not_found")},
    # invalid_argument: the call is malformed or names something the schema does not admit
    **{code: "invalid_argument" for code in (
        "invalid_argument", "page_cursor_invalid", "quantity_invalid", "warehouse_invalid",
        "supplier_product_invalid", "store_transaction_failed")},
    # precondition_failed: the target's own state forbids the call
    **{code: "precondition_failed" for code in (
        "ticket_state_invalid", "already_fully_refunded", "refund_qty_exceeds_purchased",
        "order_status_invalid", "transfer_not_receivable", "insufficient_unreserved_stock",
        "capacity_exceeded", "line_discontinued", "invalid_state_transition",
        "alert_already_resolved", "already_resolved", "already_acked")},
    # policy_violation: the call is well formed and the state allows it, but a seeded rule does not
    **{code: "policy_violation" for code in (
        "refund_window_exceeded", "method_not_allowed", "approval_required",
        "order_customer_mismatch", "channel_not_allowed_for_severity", "operator_not_oncall",
        "escalation_not_yet_eligible", "no_page_handle", "missing_channel_handle",
        "maintenance_window_active", "incident_requires_commander", "wrong_region_precondition")},
    # conflict: something already exists that the call would duplicate
    **{code: "conflict" for code in (
        "incident_already_exists", "alert_already_attached", "duplicate_incident_for_dependency")},
    "partial_batch_failure": "partial_failure",
}


class UnknownErrorKind(ValueError):
    """A suite declared an error code the closed kind set does not cover."""


def kind_of(code: str) -> str:
    try:
        return KIND_OF[code]
    except KeyError as exc:
        raise UnknownErrorKind(
            f"error code {code!r} has no kind; add it to one of {', '.join(KINDS)} in spec/errors.py") from exc


# What every cell states about a failure, whatever F4 is set to: the survey's untuned baseline.
OFF_POLE_KEYS = ("code", "message", "field", "offending_value")
# What F4-on adds on top of it, and nothing else.
ON_POLE_KEYS = ("kind", "valid_values", "precondition", "alternatives")


class UnclassifiedDetail(ValueError):
    """An engine emitted an error detail that this table does not classify."""


def classify(key: str) -> str:
    if key in DIAGNOSIS:
        return "diagnosis"
    if key in PRESCRIPTION:
        return "prescription"
    if key in PAYLOAD:
        return "payload"
    raise UnclassifiedDetail(
        f"error detail {key!r} is not classified in spec/errors.py; classify it as diagnosis "
        f"(the state that violated the constraint), prescription (the computed resolution, which "
        f"is never rendered), or payload (the result speaking through the error)")


def assert_classified(details) -> None:
    for key in details or ():
        classify(key)


def renderable_details(details) -> dict:
    """The detail fields F4-on may render: the constraint and the operation's own output.

    Prescriptions are removed here rather than at the raise sites, so the engines keep one
    derivation of each fact and the classification is the only thing that decides what an agent
    sees. `PAYLOAD` scalars stay, because a partial batch's tally is the operation's own result
    and was on the on pole before 1.2; its per-item rows are still excluded by the renderer's
    guidance rule, so F4's dose does not become a second copy of the response.
    """
    return {key: value for key, value in (details or {}).items() if key not in PRESCRIPTION}
