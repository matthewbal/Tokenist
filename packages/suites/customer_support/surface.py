"""Factor-neutral operation metadata for Customer Support Desk."""

from spec.operations import OperationError
from spec.surface import ErrorSpec, HelpNode, HintRule, OperationSpec, SuiteSurface, SummaryRule, scoped_taxonomy


def _object(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


ID = {"type": "integer", "minimum": 1}
PAGE = {"cursor": {"type": ["string", "null"]}, "limit": {"type": "integer", "minimum": 1, "maximum": 20}}


# F5's on condition. One rule per error code this suite can produce, so a hint fires wherever
# an agent is actually stuck, rather than on the two codes the first draft happened to cover.
# Each is a fixed next step for a fixed code: no model, no reading of the payload's meaning.
#
# 1.1 draws the content line these texts sit on. A hint may state engine mechanics, arithmetic
# over facts the response already carries, or a pointer to where a rule lives. It may not state
# seeded policy content, the terminal actions a checker scores, or a trap the corpus plants.
# Three of these were rewritten on that rule: `approval_required` and `refund_window_exceeded`
# quoted the checkers' rubric, and `ticket_state_invalid` carried engine mechanics whose home is
# `update_ticket`'s base description, where every cell can read it.
_ERROR_HINTS = {
    "not_found": ("search_tickets", "Look the entity up by its own operation before acting on it."),
    "order_customer_mismatch": ("list_orders", "List the ticket customer's own orders and refund a line from one of them."),
    "page_cursor_invalid": ("search_tickets", "Restart the search without a cursor, keeping the same filters."),
    "refund_window_exceeded": ("search_kb", "No refund method is still open for this line at its delivery age. The workflow articles cover how to close out a request that cannot be fulfilled."),
    "refund_qty_exceeds_purchased": ("get_order", "Read the line's purchased and refunded quantities, then refund at most the difference."),
    "already_fully_refunded": ("get_order", "This line has nothing left to refund. Check the order's other lines."),
    "method_not_allowed": ("get_kb_article", "Read the returns policy and issue by the method the delivery age still allows."),
    "approval_required": ("search_kb", "This refund exceeds what you can issue yourself. The workflow articles describe the escalation procedure; follow it rather than retrying."),
    "ticket_state_invalid": ("update_ticket", "Closed tickets refuse changes. Check whether this ticket can be reopened before acting on it."),
    "invalid_argument": ("search_tickets", "Check the operand names and types this operation declares, then retry."),
}


# A line per operand, which is the attested bulk of a real tool declaration and what F6's off
# pole is now made of instead of an up-front error catalogue (1.5c). Keyed by operand name, with
# a per-operation entry where the same name means something different: `status` filters a search
# in one operation and sets a value in another.
#
# The content rule is the one 1.1 wrote for hints, applied here because this text is cell-varying
# and so is a treatment: schema and engine mechanics only. No seeded policy, no threshold, no
# terminal action a checker scores.
_OPERAND_DOCS = {
    "ticket_id": "Numeric id of the ticket, as returned by a ticket search.",
    "customer_id": "Numeric id of the customer, as carried on a ticket or returned by a search.",
    "order_id": "Numeric id of the order, as returned by the customer's order listing.",
    "order_line_id": "Numeric id of one line of an order, which is per line and not per product.",
    "article_id": "Numeric id of a knowledge-base article, as returned by a search.",
    "query": "Free text matched case-insensitively against the record's own words.",
    "status": "Ticket status to filter on. Omit to match every status.",
    "priority": "Ticket priority to filter on. Omit to match every priority.",
    "cursor": "Opaque continuation token from the previous page's next_cursor. Valid only for the same filters; omit for the first page.",
    "limit": "Rows per page. Values outside the declared range are clamped into it.",
    "qty": "Number of units, counted in units of the order line rather than in currency.",
    "method": "How the money goes back to the customer.",
    "body": "The note's text, which is appended to the ticket thread as an agent message.",
    "key": "The report key the question names. Use it verbatim.",
    "value": "The answer itself: a number for a count, an identifier for a lookup, a verdict for a judgement.",
    "order_limit": "How many of the customer's most recent orders to include. Older ones are reached by paging the order listing.",
}
_OPERAND_OVERRIDES = {
    ("update_ticket", "status"): "The status to set. A closed ticket accepts open or pending and nothing else.",
    ("update_ticket", "priority"): "The priority to set. Omit to leave it unchanged.",
    ("search_tickets", "customer_id"): "Restrict the search to one customer's tickets. Omit to search every customer's.",
}


def _operand_docs(name, properties):
    return tuple((operand, _OPERAND_OVERRIDES.get((name, operand)) or _OPERAND_DOCS[operand])
                 for operand in properties)


def _codes(errors):
    """The codes one operation declares: its own raise sites plus the one any call can produce.

    `invalid_argument` comes from the engine boundary, which validates every call against its
    declared schema, so it is declared on every operation rather than on the three that also
    raise it from their own body (2.4).
    """
    return tuple(dict.fromkeys((*errors, "invalid_argument")))


def _op(name, description, properties, required=(), *, mutating=False, errors=(), hints=(), summaries=(), role=""):
    codes = _codes(errors)
    rules = tuple(HintRule(result_code=code, suggested_operation=_ERROR_HINTS[code][0], text=_ERROR_HINTS[code][1])
                  for code in codes if code in _ERROR_HINTS)
    return OperationSpec(name=name, description=description, input_schema=_object(properties, required), output_schema={"type": "object"}, mutating=mutating, errors=codes, operand_docs=_operand_docs(name, properties), hint_rules=rules + tuple(hints), summary_rules=summaries, composite_role=role)


# F3 rolls a paginated read up to what is still unseen, which is what decides whether to
# keep paging; a count of the rows already on screen decides nothing.
UNSEEN = SummaryRule(path="items", aggregation="remaining", label="not yet returned")

OPERATIONS = (
    _op("search_tickets", "Find tickets by free-text query and optional status, priority, and customer filters.", {"query": {"type": "string"}, "status": {"type": "string"}, "priority": {"type": "string"}, "customer_id": ID, **PAGE}, errors=("page_cursor_invalid",), summaries=(UNSEEN, SummaryRule(path="items.status", aggregation="tally", label="status counts on this page", scope="page")), hints=(HintRule(result_code="ok", suggested_operation="search_tickets", text="More tickets match than this page carries. Narrow the filters or page on with the cursor.", when_path="next_cursor"),)),
    _op("get_ticket", "Get a ticket and its complete ordered message thread.", {"ticket_id": ID}, ("ticket_id",), errors=("not_found",)),
    _op("get_customer", "Get a customer profile and service tier.", {"customer_id": ID}, ("customer_id",), errors=("not_found",)),
    _op("list_orders", "List a customer's orders in stable newest-first pages.", {"customer_id": ID, **PAGE}, ("customer_id",), errors=("page_cursor_invalid",), summaries=(UNSEEN,), hints=(HintRule(result_code="ok", suggested_operation="list_orders", text="More orders exist than this page carries. Page on with the cursor before concluding.", when_path="next_cursor"),)),
    _op("get_order", "Get an order and all uniquely identified product lines.", {"order_id": ID}, ("order_id",), errors=("not_found",), hints=(HintRule(result_code="ok", suggested_operation="issue_refund", text="Check each line's refunded quantity and the order's delivery date against the returns policy before issuing.", when_path="lines"),)),
    _op("search_kb", "Search policy article titles, categories, and bodies.", {"query": {"type": "string"}, **PAGE}, ("query",), errors=("page_cursor_invalid",), summaries=(UNSEEN,), hints=(HintRule(result_code="ok", suggested_operation="search_kb", text="More articles match than this page carries. Page on with the cursor before choosing one.", when_path="next_cursor"),)),
    _op("get_kb_article", "Read a complete policy article.", {"article_id": ID}, ("article_id",), errors=("not_found",)),
    _op("issue_refund", "Issue one eligible refund against a specific order line and ticket.", {"ticket_id": ID, "order_line_id": ID, "qty": ID, "method": {"enum": ["original", "store_credit"]}}, ("ticket_id", "order_line_id", "qty", "method"), mutating=True, errors=("not_found", "order_customer_mismatch", "ticket_state_invalid", "refund_window_exceeded", "refund_qty_exceeds_purchased", "already_fully_refunded", "method_not_allowed", "approval_required"), hints=(HintRule(result_code="ok", suggested_operation="add_note", text="The refund is issued. Record the outcome on the ticket.", when_path="refund_id"),), summaries=(SummaryRule(path="amount", aggregation="value", label="refund issued"),)),
    # The reopening rule is engine mechanics, so it lives here, in a description every cell
    # reads, rather than in an F5 hint the off cells could never see (1.1 knowledge conservation).
    _op("update_ticket", "Change ticket status and/or priority. A closed ticket accepts one change only: reopening it to open or pending. Every other change to a closed ticket is refused.", {"ticket_id": ID, "status": {"enum": ["open", "pending", "solved", "closed"]}, "priority": {"enum": ["low", "normal", "high", "urgent"]}}, ("ticket_id",), mutating=True, errors=("not_found", "ticket_state_invalid", "invalid_argument")),
    _op("record_report", "Record an answer under a report key, for questions that ask for a value rather than an action.", {"key": {"type": "string"}, "value": {"type": ["string", "integer", "number"]}}, ("key", "value"), mutating=True, errors=("invalid_argument",)),
    _op("add_note", "Append an agent-authored note to a ticket thread.", {"ticket_id": ID, "body": {"type": "string", "minLength": 1}}, ("ticket_id", "body"), mutating=True, errors=("not_found", "ticket_state_invalid", "invalid_argument")),
)

# F2's on condition: engine operations that live in every cell and are exposed as tools only
# when aggregation is on. The set is derived from a workflow specification written from public
# product knowledge by a session that had not seen this benchmark's tasks or checkers
# (`docs/suites/composite-provenance.md`), so overlap with what an agent needs here is evidence
# about workflows rather than a composite built from the answer key.
#
# `get_ticket_context` is the navigation bundle that derivation put first, modelled on Zendesk's
# sideloading. `check_refund_eligibility` is Shopify's refund-calculate shape, and it reports the
# policy's inputs rather than its verdict. `refund_with_policy`, which issued by whichever method
# the policy allowed, is gone: nothing in the derivation attests a policy-resolving refund
# mutation (Shopify calculates, then the caller commits), and it performed the deciding
# computation of six task families.
COMPOSITES = (
    _op("get_ticket_context", "Get a ticket, its full message thread, its customer's profile and tier, and that customer's most recent orders with their lines, in one call.", {"ticket_id": ID, "order_limit": {"type": "integer", "minimum": 1, "maximum": 20}}, ("ticket_id",), errors=("not_found",), summaries=(SummaryRule(path="order_count", aggregation="value", label="orders this customer has"),), hints=(HintRule(result_code="ok", suggested_operation="list_orders", text="Only the most recent orders are shown. Page the customer's orders if the one you need is older.", when_path="order_count"),), role="navigation"),
    _op("check_refund_eligibility", "Check one order line against the effective refund policy and report the elapsed delivery age, the window each method allows for this customer's tier and region, the refundable quantity, the unrefunded amount, and the approval threshold.", {"ticket_id": ID, "order_line_id": ID}, ("ticket_id", "order_line_id"), errors=("not_found", "order_customer_mismatch"), summaries=(SummaryRule(path="unrefunded_amount", aggregation="value", label="unrefunded amount"),), hints=(HintRule(result_code="ok", suggested_operation="add_note", text="Something blocks this refund. Resolve the blocking code or record the outcome instead of issuing.", when_path="blocking_code"), HintRule(result_code="ok", suggested_operation="issue_refund", text="Compare the delivery age against both windows, then issue by the method whose window is still open.", when_path="refundable_qty")), role="decision"),
)

# The on pole's static half (1.5b): the precondition, the enumerated valid values of the operand
# at fault, and an alternative *operation* that pursues the same intent another way. What is
# deliberately absent is the workflow that follows a refusal - "set pending, then add a note" is
# the checkers' rubric, it lives in KB article 9 where every cell can read it, and an error that
# names it hands two task families their terminal actions.
#
# The scope of each entry is derived from the declarations rather than listed here, because the
# hand list had drifted: `not_found` named the seven base operations that raise it and neither
# composite, so a `get_ticket_context` miss rendered no precondition in the F4-on cell (2.4).
ERRORS = scoped_taxonomy(tuple(ErrorSpec(error=OperationError(code=code, message=message, precondition=precondition, valid_values=valid_values, alternatives=alternatives)) for code, message, precondition, valid_values, alternatives in (
    ("not_found", "The requested entity does not exist.", "Use an identifier returned by a lookup operation.", (), ()),
    ("order_customer_mismatch", "The ticket customer does not own this order line.", "Use a line from an order belonging to the ticket customer.", (), ()),
    ("page_cursor_invalid", "The cursor is malformed or belongs to another query.", "Restart pagination without a cursor.", (), ()),
    ("refund_window_exceeded", "No refund method remains eligible.", "Delivery age must be within an applicable window.", (), ()),
    ("refund_qty_exceeds_purchased", "Quantity exceeds the unrefunded quantity.", "Request no more than purchased minus refunded.", (), ()),
    ("already_fully_refunded", "The line has no refundable quantity.", "Choose another line.", (), ()),
    ("method_not_allowed", "That refund method is not eligible at this delivery age.", "Read the seeded returns policy.", ("original", "store_credit"), ()),
    ("approval_required", "The amount exceeds the seeded approval threshold.", "The amount must not exceed the approval threshold.", (), ()),
    ("ticket_state_invalid", "Closed tickets cannot be mutated.", "Use a non-closed ticket.", (), ("update_ticket",)),
    ("invalid_argument", "An operand is undeclared, missing, or of the wrong type.", "Use only the operands the operation declares, each with its declared type.", (), ()),
)), OPERATIONS, COMPOSITES)

SURFACE = SuiteSurface(suite_id="customer_support", version="1", description="Customer support desk for a fictional consumer-goods retailer.", operations=OPERATIONS, error_taxonomy=ERRORS, composites=COMPOSITES, help_tree=(HelpNode(name="lookup", summary="Find tickets, customers, orders, and policy articles.", children=(HelpNode(name="tickets", summary="search_tickets and get_ticket"), HelpNode(name="commerce", summary="get_customer, list_orders, and get_order"), HelpNode(name="knowledge", summary="search_kb and get_kb_article"))), HelpNode(name="actions", summary="Issue refunds and maintain ticket state and notes.")))
