"""Atomic operations and policy enforcement for Customer Support Desk."""

import sqlite3

from packages.core.engine import BaseEngine
from packages.core.pagination import CursorCodec, InvalidCursor, paginate
from packages.core.validation import declared_schemas
from spec.operations import OperationError, OperationResult

from .surface import SURFACE


def _failure(code, message, **kwargs):
    return OperationResult.failure(OperationError(code=code, message=message, **kwargs))


class CustomerSupportEngine(BaseEngine):
    def __init__(self, frozen_timestamp: str, checker=None):
        self.timestamp = frozen_timestamp
        self.codecs = {name: CursorCodec(b"customer-support-v1", context=name) for name in ("tickets", "orders", "kb")}
        # Composites are handled in every cell; only the interface decides who may call them.
        names = ("search_tickets", "get_ticket", "get_customer", "list_orders", "get_order", "search_kb", "get_kb_article", "issue_refund", "update_ticket", "add_note", "get_ticket_context", "check_refund_eligibility", "record_report")
        super().__init__({name: getattr(self, f"_{name}") for name in names}, frozen_timestamp, checker, declared_schemas(SURFACE))

    @staticmethod
    def _row(row):
        return dict(row) if row else None

    def _paged(self, name, rows, args, query):
        try:
            # Clamped into the range the schema declares, both ends. Only the upper end was
            # clamped, so a declared minimum of 1 was a promise the engine did not keep and a
            # limit of 0 fell through to the cursor error, which names the wrong operand (2.4).
            page = paginate([dict(r) for r in rows], min(max(int(args.get("limit", 20)), 1), 20), self.codecs[name], cursor=args.get("cursor"), query=query)
            return OperationResult.success({"items": page.items, "next_cursor": page.next_cursor, "total_count": page.total_count, "offset": page.offset})
        except (InvalidCursor, ValueError, TypeError):
            return _failure("page_cursor_invalid", "cursor or page limit is invalid", field="cursor")

    def _search_tickets(self, db, args):
        """Find tickets by their fields or by their words.

        Every helpdesk product has full-text ticket search. Without one, a ticket could only
        be reached by an id the prompt handed over, which is why no support task ever did any
        entity resolution: the surface made it impossible rather than the tasks making it easy.
        """
        filters = {k: args.get(k) for k in ("status", "priority", "customer_id") if args.get(k) is not None}
        where = [f"{k}=?" for k in filters]
        values = list(filters.values())
        query = str(args.get("query") or "").strip().lower()
        if query:
            where.append("lower(subject||' '||body) LIKE ?")
            values.append(f"%{query}%")
        rows = db.execute("SELECT * FROM tickets WHERE " + (" AND ".join(where) or "1=1") + " ORDER BY id",
                          tuple(values)).fetchall()
        return self._paged("tickets", rows, args, {**filters, "query": query})

    def _get_ticket(self, db, args):
        ticket = self._row(db.execute("SELECT * FROM tickets WHERE id=?", (args.get("ticket_id"),)).fetchone())
        if not ticket:
            return _failure("not_found", "ticket not found", field="ticket_id")
        ticket["messages"] = [dict(r) for r in db.execute("SELECT * FROM ticket_messages WHERE ticket_id=? ORDER BY created_at,id", (ticket["id"],))]
        return OperationResult.success(ticket)

    def _get_customer(self, db, args):
        row = self._row(db.execute("SELECT * FROM customers WHERE id=?", (args.get("customer_id"),)).fetchone())
        return OperationResult.success(row) if row else _failure("not_found", "customer not found", field="customer_id")

    def _list_orders(self, db, args):
        query = {"customer_id": args.get("customer_id")}
        rows = db.execute("SELECT * FROM orders WHERE customer_id=? ORDER BY placed_at DESC,id", (args.get("customer_id"),)).fetchall()
        return self._paged("orders", rows, args, query)

    def _get_order(self, db, args):
        order = self._row(db.execute("SELECT * FROM orders WHERE id=?", (args.get("order_id"),)).fetchone())
        if not order:
            return _failure("not_found", "order not found", field="order_id")
        order["lines"] = [dict(r) for r in db.execute("SELECT l.*,p.sku,p.name,p.category,p.warranty_months,p.discontinued FROM order_lines l JOIN products p ON p.id=l.product_id WHERE l.order_id=? ORDER BY l.id", (order["id"],))]
        return OperationResult.success(order)

    def _search_kb(self, db, args):
        term = str(args["query"]).lower()
        rows = db.execute("SELECT id,title,category FROM kb_articles WHERE lower(title||' '||body||' '||category) LIKE ? ORDER BY id", (f"%{term}%",)).fetchall()
        return self._paged("kb", rows, args, {"query": term})

    def _get_kb_article(self, db, args):
        row = self._row(db.execute("SELECT * FROM kb_articles WHERE id=?", (args.get("article_id"),)).fetchone())
        return OperationResult.success(row) if row else _failure("not_found", "KB article not found", field="article_id")

    def _open_ticket(self, db, ticket_id):
        row = db.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
        if not row:
            return None, _failure("not_found", "ticket not found", field="ticket_id")
        if row["status"] == "closed":
            return None, _failure("ticket_state_invalid", "closed tickets cannot be changed", precondition="ticket status is not closed",
                                  details={"ticket_status": row["status"]})
        return row, None

    def _line_context(self, db, order_line_id):
        return db.execute("SELECT l.*,o.customer_id,o.delivered_at,o.region,p.category,c.tier FROM order_lines l JOIN orders o ON o.id=l.order_id JOIN products p ON p.id=l.product_id JOIN customers c ON c.id=o.customer_id WHERE l.id=?", (order_line_id,)).fetchone()

    def _windows(self, db, line):
        """The effective refund policy for one line: the two windows, the age, the threshold.

        One derivation, read by `issue_refund` when it enforces the policy and by
        `check_refund_eligibility` when it states the policy, so a cell that has the composite
        can never be told something the cell without it would not be told.
        """
        now = db.execute("SELECT value FROM tokenist_meta WHERE key='frozen_now'").fetchone()[0]
        age = db.execute("SELECT CAST(julianday(?) - julianday(?) AS INTEGER)", (now, line["delivered_at"])).fetchone()[0] if line["delivered_at"] else None
        policy = db.execute("SELECT * FROM policies WHERE category=?", (line["category"],)).fetchone()
        config = dict(db.execute("SELECT key,value FROM policy_config"))
        extension = int(config.get(f"{line['tier']}_extension", 0))
        regional_minimum = int(config["statutory_days"]) if line["region"] == config["statutory_region"] else 0
        return {"days_since_delivery": age,
                "original_window_days": max(policy["refund_days"], regional_minimum) + extension,
                "store_credit_window_days": policy["credit_days"] + extension,
                "tier_extension_days": extension,
                "approval_threshold": float(config["approval_threshold"])}

    def _issue_refund(self, db, args):
        ticket, error = self._open_ticket(db, args.get("ticket_id"))
        if error:
            return error
        line = self._line_context(db, args.get("order_line_id"))
        if not line:
            return _failure("not_found", "order line not found", field="order_line_id")
        if line["customer_id"] != ticket["customer_id"]:
            return _failure(
                "order_customer_mismatch",
                "ticket customer does not own the refunded order line",
                field="order_line_id",
                precondition="ticket customer owns the order line",
                details={"ticket_customer_id": ticket["customer_id"], "order_line_customer_id": line["customer_id"]},
            )
        qty = args.get("qty")
        if not isinstance(qty, int) or qty < 1 or qty > line["qty"] - line["refunded_qty"]:
            code = "already_fully_refunded" if line["refunded_qty"] == line["qty"] else "refund_qty_exceeds_purchased"
            return _failure(code, "requested quantity is not refundable", field="qty",
                            details={"purchased_qty": line["qty"], "already_refunded_qty": line["refunded_qty"],
                                     "refundable_qty": line["qty"] - line["refunded_qty"]})
        if not line["delivered_at"]:
            return _failure("refund_window_exceeded", "order has not been delivered", field="order_line_id",
                            details={"delivered_at": None})
        windows = self._windows(db, line)
        age, original_days, credit_days = windows["days_since_delivery"], windows["original_window_days"], windows["store_credit_window_days"]
        config = {"approval_threshold": windows["approval_threshold"]}
        # The article that states the rule being enforced, so a refused refund names the policy
        # it was refused by instead of leaving the agent to pick between it and its decoys.
        # Seeding writes the current returns policy first and the superseded edition after it.
        article = db.execute("SELECT id FROM kb_articles WHERE category='returns' ORDER BY id LIMIT 1").fetchone()
        windows_detail = {"days_since_delivery": age, "original_window_days": original_days,
                          "store_credit_window_days": credit_days,
                          "policy_article_id": article[0] if article else None}
        method = args.get("method")
        if method not in ("original", "store_credit"):
            return _failure("method_not_allowed", "refund method is invalid", field="method", valid_values=("original", "store_credit"), details=windows_detail)
        eligible = self._eligible_method(age, original_days, credit_days)
        if age > credit_days:
            return _failure("refund_window_exceeded", "all refund windows have elapsed", field="order_line_id", details=windows_detail)
        if method == "original" and age > original_days:
            return _failure("method_not_allowed", "the original payment window has elapsed for this line", field="method", details={**windows_detail, "eligible_method": eligible})
        if method == "store_credit" and age <= original_days:
            return _failure("method_not_allowed", "the original payment window has not elapsed for this line", field="method", details={**windows_detail, "eligible_method": eligible})
        amount = round(qty * line["unit_price"], 2)
        if amount > float(config["approval_threshold"]):
            return _failure("approval_required", "the refund amount exceeds the approval threshold", details={"amount": amount, "approval_threshold": config["approval_threshold"], "max_qty_without_approval": int(config["approval_threshold"] // line["unit_price"]) if line["unit_price"] else 0})
        refund_id = db.execute("SELECT COALESCE(MAX(id),0)+1 FROM refunds").fetchone()[0]
        db.execute("INSERT INTO refunds VALUES (?,?,?,?,?,?,?)", (refund_id, line["id"], ticket["id"], qty, amount, method, self.timestamp))
        db.execute("UPDATE order_lines SET refunded_qty=refunded_qty+? WHERE id=?", (qty, line["id"]))
        return OperationResult.success({"refund_id": refund_id, "amount": amount, "method": method}, mutated=True)

    def _eligible_method(self, age, original_days, credit_days):
        """The one method `issue_refund` would accept at this delivery age, or None."""
        if age is None or age > credit_days:
            return None
        return "original" if age <= original_days else "store_credit"

    def _get_ticket_context(self, db, args):
        """A ticket with its thread, its customer, and that customer's recent orders in one call.

        The navigation bundle the independent derivation put first for this suite, and the
        closest analogue in the sample: Zendesk's sideloading
        (`GET /api/v2/tickets/{id}?include=users,organizations`) and Intercom's conversation
        object, which embeds the contact inline. It decides nothing. Every field is a stored
        fact that `get_ticket`, `get_customer`, `list_orders`, and `get_order` already return,
        and the aggregation is the four-to-eight calls it replaces.
        """
        ticket = self._get_ticket(db, args)
        if not ticket.ok:
            return ticket
        customer = self._get_customer(db, {"customer_id": ticket.data["customer_id"]})
        limit = args.get("order_limit")
        limit = 5 if not isinstance(limit, int) else max(1, min(limit, 20))
        orders = []
        for row in db.execute("SELECT id FROM orders WHERE customer_id=? ORDER BY placed_at DESC,id LIMIT ?",
                              (ticket.data["customer_id"], limit)):
            order = self._get_order(db, {"order_id": row[0]})
            if order.ok:
                orders.append(order.data)
        total = db.execute("SELECT count(*) FROM orders WHERE customer_id=?", (ticket.data["customer_id"],)).fetchone()[0]
        return OperationResult.success({"ticket": ticket.data, "customer": customer.data,
                                        "recent_orders": orders, "order_count": total,
                                        "orders_shown": len(orders)})

    def _check_refund_eligibility(self, db, args):
        """State the refund policy's inputs for one line instead of making an agent read them.

        Independently derived as the analogue of Shopify's
        `POST /orders/{id}/refunds/calculate.json`, which returns what a refund would look like
        without committing it, so the shape is attested. What is deliberately absent is the pick:
        the composite reports the delivery age, both windows, the refundable quantity, the
        unrefunded amount, and the approval threshold, and the caller compares them. It used to
        report `eligible_method`, which on this policy is always a single value and is therefore
        the deciding answer of six task families rather than a narrowing of the caller's options.
        """
        ticket = db.execute("SELECT * FROM tickets WHERE id=?", (args.get("ticket_id"),)).fetchone()
        if not ticket:
            return _failure("not_found", "ticket not found", field="ticket_id")
        line = self._line_context(db, args.get("order_line_id"))
        if not line:
            return _failure("not_found", "order line not found", field="order_line_id")
        if line["customer_id"] != ticket["customer_id"]:
            return _failure("order_customer_mismatch", "ticket customer does not own the order line",
                            field="order_line_id", precondition="ticket customer owns the order line")
        windows = self._windows(db, line)
        refundable = line["qty"] - line["refunded_qty"]
        # Shopify's calculate endpoint reports whether a refund is possible at all, so the
        # blocking state stays. What method is possible does not: that is the comparison the
        # policy-inference families exist to ask for, and both windows are right here to make it.
        blocking = None
        if ticket["status"] == "closed":
            blocking = "ticket_state_invalid"
        elif not refundable:
            blocking = "already_fully_refunded"
        elif self._eligible_method(windows["days_since_delivery"], windows["original_window_days"],
                                   windows["store_credit_window_days"]) is None:
            blocking = "refund_window_exceeded"
        return OperationResult.success({
            "ticket_id": ticket["id"], "order_line_id": line["id"], "delivered_at": line["delivered_at"],
            "refundable_qty": refundable, "unit_price": line["unit_price"],
            "unrefunded_amount": round(refundable * line["unit_price"], 2), **windows,
            "blocking_code": blocking,
        })

    def _update_ticket(self, db, args):
        # Reopening is the one change a closed ticket admits. Without it, an agent that
        # closed a ticket before adding its note had permanently forfeited the task, which is
        # an engine trap rather than a policy the suite means to teach; every helpdesk product
        # reopens. Everything else about a closed ticket stays frozen.
        reopening = args.get("status") in ("open", "pending") and set(args) <= {"ticket_id", "status", "priority"}
        row = db.execute("SELECT * FROM tickets WHERE id=?", (args.get("ticket_id"),)).fetchone()
        if row is not None and row["status"] == "closed" and reopening:
            ticket, error = row, None
        else:
            ticket, error = self._open_ticket(db, args.get("ticket_id"))
        if error:
            return error
        fields = {k: args[k] for k in ("status", "priority") if k in args}
        valid = {"status": ("open", "pending", "solved", "closed"), "priority": ("low", "normal", "high", "urgent")}
        if not fields or any(v not in valid[k] for k, v in fields.items()):
            return _failure("invalid_argument", "provide a valid status or priority")
        db.execute("UPDATE tickets SET " + ",".join(f"{k}=?" for k in fields) + " WHERE id=?", (*fields.values(), ticket["id"]))
        return OperationResult.success({"ticket_id": ticket["id"], **fields}, mutated=True)

    def _record_report(self, db, args):
        """File an answer under a key, which is how the count and lookup tasks are answered."""
        db.execute("INSERT INTO reports VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                   (args["key"], str(args["value"])))
        return OperationResult.success({"key": args["key"]}, mutated=True)

    def _add_note(self, db, args):
        ticket, error = self._open_ticket(db, args.get("ticket_id"))
        if error:
            return error
        body = str(args["body"]).strip()
        if not body:
            return _failure("invalid_argument", "note body is required", field="body")
        message_id = db.execute("SELECT COALESCE(MAX(id),0)+1 FROM ticket_messages").fetchone()[0]
        db.execute("INSERT INTO ticket_messages VALUES (?,?,?,?,?)", (message_id, ticket["id"], "agent", body, self.timestamp))
        return OperationResult.success({"message_id": message_id}, mutated=True)
