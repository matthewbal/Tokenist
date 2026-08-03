"""Pure deterministic operation engine for inventory operations."""

import sqlite3

from packages.core.engine import BaseEngine
from packages.core.pagination import CursorCodec, InvalidCursor, paginate
from packages.core.validation import declared_schemas
from spec.operations import OperationCall, OperationError, OperationResult

from .surface import SURFACE


def _error(code, message, field=None, details=None, alternatives=()):
    return OperationResult.failure(OperationError(code=code, message=message, field=field, details=details or {}, alternatives=alternatives))


class InventoryOpsEngine(BaseEngine):
    """Inventory engine using the shared transactional dispatcher."""

    def __init__(self, frozen_timestamp: str, checker=None):
        self._timestamp = frozen_timestamp
        names = ("list_orders", "get_order", "get_stock", "list_warehouses", "list_transfers",
                 "list_suppliers", "allocate_order",
                 "deallocate_order", "update_order_line", "create_transfer", "receive_transfer",
                 "create_purchase_order", "record_report", "batch_allocate", "batch_update_stock",
                 # Composites: handled in every cell, exposed only where F2 is on.
                 "allocate_orders", "stock_shortfall")
        super().__init__({name: getattr(self, f"_op_{name}") for name in names}, frozen_timestamp, checker,
                         declared_schemas(SURFACE))

    def _page(self, rows, args, context, query):
        try:
            size = min(max(int(args.get("page_size", 25)), 1), 200)
            page = paginate([dict(row) for row in rows], size, CursorCodec(b"inventory-ops-v1", context=context), cursor=args.get("cursor"), query=query)
            return OperationResult.success({"items": page.items, "next_cursor": page.next_cursor, "total_count": page.total_count, "offset": page.offset})
        except (InvalidCursor, ValueError):
            return _error("page_cursor_invalid", "cursor is invalid for this query", "cursor")

    def _op_list_orders(self, c, a):
        query = {"status": a.get("status"), "region": a.get("region")}
        sql, values = "SELECT * FROM orders WHERE 1=1", []
        for field in ("status", "region"):
            if query[field] is not None:
                sql += f" AND {field}=?"; values.append(query[field])
        return self._page(c.execute(sql + " ORDER BY id", values).fetchall(), a, "orders", query)

    def _op_get_order(self, c, a):
        row = c.execute("SELECT * FROM orders WHERE id=?", (a.get("order_id"),)).fetchone()
        if not row: return _error("order_not_found", "order was not found", "order_id")
        # Lines carry their product's discontinued state and replacement, because the
        # replacement policy is unusable if the replacement can only be guessed at.
        data = dict(row); data["lines"] = [dict(x) for x in c.execute("SELECT l.product_id,l.qty,p.discontinued,p.replacement_product_id FROM order_lines l JOIN products p ON p.id=l.product_id WHERE l.order_id=? ORDER BY l.product_id", (row["id"],))]
        allocation = c.execute("SELECT warehouse_id,created_at FROM allocations WHERE order_id=?", (row["id"],)).fetchone()
        data["allocation"] = dict(allocation) if allocation else None
        return OperationResult.success(data)

    def _op_get_stock(self, c, a):
        query = {"warehouse_id": a.get("warehouse_id"), "product_id": a.get("product_id")}
        # Unreserved quantity is the number every rule in this suite is written against, so it
        # is returned rather than left to be subtracted row by row. Same fact in every cell.
        sql = "SELECT s.*,s.qty_on_hand-s.qty_reserved available,p.reorder_threshold,p.unit_volume,p.discontinued,p.replacement_product_id FROM stock s JOIN products p ON p.id=s.product_id WHERE 1=1"; values=[]
        for field in ("warehouse_id", "product_id"):
            if query[field]: sql += f" AND s.{field}=?"; values.append(query[field])
        return self._page(c.execute(sql + " ORDER BY s.warehouse_id,s.product_id", values).fetchall(), a, "stock", query)

    def _op_list_transfers(self, c, a):
        """Transfers in flight, which nothing else exposes and three tasks turn on."""
        query = {"status": a.get("status")}
        sql, values = "SELECT * FROM transfers WHERE 1=1", []
        if query["status"] is not None: sql += " AND status=?"; values.append(query["status"])
        return self._page(c.execute(sql + " ORDER BY id", values).fetchall(), a, "transfers", query)

    def _op_list_suppliers(self, c, a):
        """Suppliers with the products they carry, so eligibility can be read not guessed."""
        query = {"product_id": a.get("product_id")}
        sql, values = ("SELECT s.* FROM suppliers s JOIN supplier_products sp ON sp.supplier_id=s.id WHERE sp.product_id=?",
                       [query["product_id"]]) if query["product_id"] else ("SELECT * FROM suppliers", [])
        rows = []
        for row in c.execute(sql + " ORDER BY s.id" if query["product_id"] else sql + " ORDER BY id", values):
            supplier = dict(row)
            supplier["product_ids"] = [r[0] for r in c.execute(
                "SELECT product_id FROM supplier_products WHERE supplier_id=? ORDER BY product_id", (supplier["id"],))]
            rows.append(supplier)
        return self._page(rows, a, "suppliers", query)

    def _op_list_warehouses(self, c, a):
        """Warehouses with their capacity and what occupies it.

        Capacity is physical storage volume (2.6). What consumes it is stock standing on the
        floor plus the volume of transfers already in transit to the site, which is space that
        is spoken for and cannot be sold twice. Reserving stock for an order consumes nothing,
        because picking a case for an order does not make the case take up more room; that is
        why the capacity precondition is on the movement operations and not on `allocate_order`.
        The split is reported per component so the rule is readable rather than inferable.
        """
        rows = c.execute("""SELECT w.*,
          coalesce((SELECT sum(s.qty_on_hand*p.unit_volume) FROM stock s JOIN products p ON p.id=s.product_id WHERE s.warehouse_id=w.id),0) on_hand_units,
          coalesce((SELECT sum(t.qty*p.unit_volume) FROM transfers t JOIN products p ON p.id=t.product_id WHERE t.to_warehouse=w.id AND t.status='in_transit'),0) inbound_units,
          coalesce((SELECT sum(s.qty_on_hand*p.unit_volume) FROM stock s JOIN products p ON p.id=s.product_id WHERE s.warehouse_id=w.id),0)
          + coalesce((SELECT sum(t.qty*p.unit_volume) FROM transfers t JOIN products p ON p.id=t.product_id WHERE t.to_warehouse=w.id AND t.status='in_transit'),0) committed_units
          FROM warehouses w ORDER BY w.id""").fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["free_units"] = item["capacity_units"] - item["committed_units"]
            item["committed_pct"] = round(100.0 * item["committed_units"] / item["capacity_units"], 1)
            items.append(item)
        return OperationResult.success({"items": items})

    def _requirements(self, c, order_id):
        return c.execute("SELECT l.product_id,l.qty,p.unit_volume,p.discontinued FROM order_lines l JOIN products p ON p.id=l.product_id WHERE l.order_id=?", (order_id,)).fetchall()

    def _warehouse_fits(self, c, warehouse_id, requirements):
        """Whether a warehouse can serve an order: unreserved stock, line by line.

        Capacity is not consulted (2.6). The order's units are already standing in the
        building; reserving them moves no volume in or out, so a site that is physically full
        can still allocate. Space is what movement operations have to buy.
        """
        for line in requirements:
            stock = c.execute("SELECT qty_on_hand-qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?", (warehouse_id,line["product_id"])).fetchone()
            if not stock or stock[0] < line["qty"]: return False
        return bool(c.execute("SELECT 1 FROM warehouses WHERE id=?", (warehouse_id,)).fetchone())

    def _op_allocate_order(self, c, a):
        order = c.execute("SELECT * FROM orders WHERE id=?", (a.get("order_id"),)).fetchone()
        warehouse = c.execute("SELECT * FROM warehouses WHERE id=?", (a.get("warehouse_id"),)).fetchone()
        if not order: return _error("order_not_found", "order was not found", "order_id")
        if not warehouse: return _error("warehouse_not_found", "warehouse was not found", "warehouse_id")
        if order["status"] != "pending": return _error("order_status_invalid", "only pending orders can be allocated", "order_id", details={"order_status": order["status"], "deallocate_first": order["status"] == "allocated"})
        req = self._requirements(c, order["id"])
        discontinued = [x["product_id"] for x in req if x["discontinued"]]
        if discontinued:
            replacements = {row[0]: row[1] for row in c.execute("SELECT id,replacement_product_id FROM products WHERE id IN (%s)" % ",".join("?" * len(discontinued)), discontinued)}
            return _error("line_discontinued", "replace or remove discontinued lines before allocation", alternatives=("update_order_line",),
                          details={"discontinued_product_ids": discontinued,
                                   "replacement_product_ids": [replacements[identity] for identity in discontinued if replacements.get(identity)]})
        if not self._warehouse_fits(c, warehouse["id"], req):
            short = [line["product_id"] for line in req
                     if not ((row := c.execute("SELECT qty_on_hand-qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?", (warehouse["id"], line["product_id"])).fetchone()) and row[0] >= line["qty"])]
            # Which warehouses have room is the fact that turns a refusal into a next move,
            # and it is the same computation the composite makes, so the cells agree.
            fitting = self._fitting_warehouses(c, req, order["region"])
            return _error("insufficient_unreserved_stock", "warehouse cannot fulfill this order", "warehouse_id", alternatives=("create_transfer", "create_purchase_order"),
                          details={"warehouses_with_room": fitting[:5], "short_product_ids": short})
        if warehouse["region"] != order["region"]:
            local = [x[0] for x in c.execute("SELECT id FROM warehouses WHERE region=? ORDER BY id", (order["region"],))]
            fitting = [identity for identity in local if self._warehouse_fits(c, identity, req)]
            if fitting: return _error("wrong_region_precondition", "an in-region warehouse can fulfill this order", "warehouse_id",
                                      details={"order_region": order["region"], "in_region_warehouses": fitting[:5]})
        for line in req: c.execute("UPDATE stock SET qty_reserved=qty_reserved+? WHERE warehouse_id=? AND product_id=?", (line["qty"],warehouse["id"],line["product_id"]))
        c.execute("INSERT INTO allocations VALUES(?,?,?)", (order["id"],warehouse["id"],self._timestamp or c.execute("SELECT value FROM tokenist_meta WHERE key='frozen_now'").fetchone()[0]))
        c.execute("UPDATE orders SET status='allocated' WHERE id=?", (order["id"],))
        return OperationResult.success({"order_id": order["id"], "warehouse_id": warehouse["id"]}, mutated=True)

    def _op_deallocate_order(self, c, a):
        allocation = c.execute("SELECT * FROM allocations WHERE order_id=?", (a.get("order_id"),)).fetchone()
        if not allocation: return _error("allocation_not_found", "order has no allocation", "order_id")
        for line in self._requirements(c, allocation["order_id"]): c.execute("UPDATE stock SET qty_reserved=qty_reserved-? WHERE warehouse_id=? AND product_id=?", (line["qty"],allocation["warehouse_id"],line["product_id"]))
        c.execute("DELETE FROM allocations WHERE order_id=?", (allocation["order_id"],)); c.execute("UPDATE orders SET status='pending' WHERE id=?", (allocation["order_id"],))
        return OperationResult.success({"order_id": allocation["order_id"]}, mutated=True)

    def _op_update_order_line(self, c, a):
        order_id, old = a.get("order_id"), a.get("product_id")
        order = c.execute("SELECT status FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order: return _error("order_not_found", "order was not found", "order_id")
        if order[0] != "pending": return _error("order_status_invalid", "lines can only change while pending", "order_id")
        line = c.execute("SELECT qty FROM order_lines WHERE order_id=? AND product_id=?", (order_id,old)).fetchone()
        if not line: return _error("line_not_found", "order line was not found", "product_id")
        new = a.get("replacement_product_id")
        if new is None:
            c.execute("DELETE FROM order_lines WHERE order_id=? AND product_id=?", (order_id,old))
        else:
            product = c.execute("SELECT discontinued FROM products WHERE id=?", (new,)).fetchone()
            if not product: return _error("product_not_found", "replacement product was not found", "replacement_product_id")
            if product[0]: return _error("line_discontinued", "replacement product is discontinued", "replacement_product_id")
            c.execute("DELETE FROM order_lines WHERE order_id=? AND product_id=?", (order_id,old))
            c.execute("INSERT INTO order_lines VALUES(?,?,?) ON CONFLICT(order_id,product_id) DO UPDATE SET qty=qty+excluded.qty", (order_id,new,a.get("qty",line[0])))
        return OperationResult.success({"order_id":order_id}, mutated=True)

    def _on_hand_units(self,c,w):
        """Volume standing on the floor, reserved or not."""
        return c.execute("SELECT coalesce(sum(s.qty_on_hand*p.unit_volume),0) FROM stock s JOIN products p ON p.id=s.product_id WHERE s.warehouse_id=?",(w,)).fetchone()[0]

    def _inbound_units(self,c,w):
        """Volume already in transit to the site, which is space spoken for."""
        return c.execute("SELECT coalesce(sum(t.qty*p.unit_volume),0) FROM transfers t JOIN products p ON p.id=t.product_id WHERE t.to_warehouse=? AND t.status='in_transit'",(w,)).fetchone()[0]

    def _capacity_used(self,c,w):
        return self._on_hand_units(c,w)+self._inbound_units(c,w)

    def _op_create_transfer(self,c,a):
        source,dest,product,qty=a.get("from_warehouse"),a.get("to_warehouse"),a.get("product_id"),a.get("qty")
        if not isinstance(qty,int) or qty<=0: return _error("quantity_invalid","quantity must be positive","qty")
        if source == dest: return _error("warehouse_invalid","source and destination must differ","to_warehouse")
        if not c.execute("SELECT 1 FROM warehouses WHERE id=?",(source,)).fetchone(): return _error("warehouse_not_found","source warehouse was not found","from_warehouse")
        volume=c.execute("SELECT unit_volume FROM products WHERE id=?",(product,)).fetchone()
        if not volume: return _error("product_not_found","product was not found","product_id")
        available=c.execute("SELECT qty_on_hand-qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?",(source,product)).fetchone()
        if not available: return _error("stock_not_found","source stock was not found","product_id")
        if available[0]<qty: return _error("insufficient_unreserved_stock","source lacks unreserved stock","qty",details={"available_qty":available[0],"requested_qty":qty,"shortfall_qty":qty-available[0]})
        target=c.execute("SELECT capacity_units FROM warehouses WHERE id=?",(dest,)).fetchone()
        if not target: return _error("warehouse_not_found","destination warehouse was not found","to_warehouse")
        used=self._capacity_used(c,dest)
        if used+qty*volume[0]>target[0]:
            # How much would fit is what turns "too big" into a transfer the agent can make.
            return _error("capacity_exceeded","destination capacity would be exceeded","to_warehouse",
                          details={"capacity_units":target[0],"committed_units":used,
                                   "free_units":target[0]-used,"max_qty_that_fits":max(0,(target[0]-used)//volume[0])})
        transfer_id=a.get("transfer_id") or f"tr_{c.execute('SELECT count(*)+1 FROM transfers').fetchone()[0]:05d}"
        c.execute("UPDATE stock SET qty_on_hand=qty_on_hand-? WHERE warehouse_id=? AND product_id=?",(qty,source,product))
        c.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?)",(transfer_id,source,dest,product,qty,"in_transit"))
        return OperationResult.success({"transfer_id":transfer_id,"status":"in_transit"},mutated=True)

    def _op_receive_transfer(self,c,a):
        transfer=c.execute("SELECT * FROM transfers WHERE id=?",(a.get("transfer_id"),)).fetchone()
        if not transfer: return _error("transfer_not_found","transfer was not found","transfer_id")
        if transfer["status"]!="in_transit": return _error("transfer_not_receivable","only in-transit transfers can be received","transfer_id",details={"transfer_status":transfer["status"]})
        # Putaway is the moment the volume has to physically fit, and it is checked against what
        # is already on the floor: the transfer's own inbound claim converts into that floor space
        # rather than adding to it. A site whose stock has grown since dispatch can therefore
        # refuse a transfer it accepted, which is the situation `capacity_policy` turns on.
        capacity=c.execute("SELECT capacity_units FROM warehouses WHERE id=?",(transfer["to_warehouse"],)).fetchone()[0]
        volume=c.execute("SELECT unit_volume FROM products WHERE id=?",(transfer["product_id"],)).fetchone()[0]
        on_hand=self._on_hand_units(c,transfer["to_warehouse"])
        if on_hand+transfer["qty"]*volume>capacity:
            return _error("capacity_exceeded","destination cannot take this volume on hand","to_warehouse",
                          details={"warehouse_id":transfer["to_warehouse"],"capacity_units":capacity,
                                   "on_hand_units":on_hand,"free_units":capacity-on_hand,
                                   "required_units":transfer["qty"]*volume})
        c.execute("INSERT INTO stock VALUES(?,?,?,0) ON CONFLICT(warehouse_id,product_id) DO UPDATE SET qty_on_hand=qty_on_hand+excluded.qty_on_hand",(transfer["to_warehouse"],transfer["product_id"],transfer["qty"]))
        c.execute("UPDATE transfers SET status='received' WHERE id=?",(transfer["id"],))
        return OperationResult.success({"transfer_id":transfer["id"],"status":"received"},mutated=True)

    def _op_create_purchase_order(self,c,a):
        supplier,product,qty=a.get("supplier_id"),a.get("product_id"),a.get("qty")
        supplied=c.execute("SELECT 1 FROM supplier_products WHERE supplier_id=? AND product_id=?",(supplier,product)).fetchone()
        if not supplied: return _error("supplier_product_invalid","supplier does not supply this product","supplier_id")
        if not isinstance(qty,int) or qty<=0: return _error("quantity_invalid","quantity must be positive","qty")
        po_id=a.get("purchase_order_id") or f"po_{c.execute('SELECT count(*)+1 FROM purchase_orders').fetchone()[0]:05d}"
        eta=a.get("eta") or c.execute("SELECT value FROM tokenist_meta WHERE key='frozen_now'").fetchone()[0]
        c.execute("INSERT INTO purchase_orders VALUES(?,?,?,?,?,?)",(po_id,supplier,product,qty,"ordered",eta))
        return OperationResult.success({"purchase_order_id":po_id},mutated=True)

    def _op_record_report(self,c,a):
        c.execute("INSERT INTO reports VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(a.get("key"),str(a.get("value"))))
        return OperationResult.success({"key":a.get("key")},mutated=True)

    def _op_batch_allocate(self,c,a):
        return self._batch(c,a["items"],lambda item:self._op_allocate_order(c,item))

    def _op_batch_update_stock(self,c,a):
        def update(item):
            product=c.execute("SELECT discontinued,replacement_product_id FROM products WHERE id=?",(item.get("product_id"),)).fetchone()
            if not product:return _error("product_not_found","product was not found","product_id")
            if product[0]:return _error("line_discontinued","discontinued stock cannot be adjusted","product_id",details={"replacement_product_id":product[1]})
            row=c.execute("SELECT qty_on_hand,qty_reserved FROM stock WHERE warehouse_id=? AND product_id=?",(item.get("warehouse_id"),item.get("product_id"))).fetchone()
            if not row:return _error("stock_not_found","stock row was not found","product_id")
            new=row[0]+item["delta"]
            if new<row[1]:return _error("insufficient_unreserved_stock","adjustment would consume reserved stock","delta",details={"qty_on_hand":row[0],"qty_reserved":row[1],"min_delta":row[1]-row[0]})
            c.execute("UPDATE stock SET qty_on_hand=? WHERE warehouse_id=? AND product_id=?",(new,item["warehouse_id"],item["product_id"]))
            return OperationResult.success({"qty_on_hand":new},mutated=True)
        return self._batch(c,a["items"],update)

    def _fitting_warehouses(self,c,requirements,region=None):
        """Warehouses that could take this order now, in-region ones first.

        The order is the rule `allocate_order` enforces: an out-of-region warehouse is refused
        while any in-region one fits, so choosing in-region first is the only choice that is
        never refused for a reason the agent could not have known.
        """
        # A discontinued line is refused wherever it is sent, so no warehouse fits and naming
        # one would be advice that cannot be taken.
        if any(line["discontinued"] for line in requirements): return []
        rows=[r[0] for r in c.execute("SELECT id FROM warehouses ORDER BY (region=?) DESC,id",(region,))]
        return [identity for identity in rows if self._warehouse_fits(c,identity,requirements)]

    # The tie-break an auto-allocator must publish. The independent derivation is blunt about it:
    # a vendor that picks the resource has to state the rule it picked by, so the caller can audit
    # the choice instead of trusting it. Stating the rule is not stating the answer.
    ALLOCATION_RULE = "in-region warehouses first, then the lowest warehouse id that fits"

    def _op_allocate_orders(self,c,a):
        """Choose a warehouse per order and allocate there, reporting each order's outcome.

        Independently derived as the analogue of NetSuite's automatic location assignment and
        Manhattan's order sourcing, both of which pick the source warehouse and commit against it,
        so the decision this makes is attested practice rather than a benchmark convenience.
        What it no longer returns is the set of warehouses that *would* have fitted where it
        failed: computing feasible alternatives is the deciding computation of the allocation
        families, and no surveyed system ships it.
        """
        def allocate(order_id):
            order=c.execute("SELECT * FROM orders WHERE id=?",(order_id,)).fetchone()
            if not order: return _error("order_not_found","order was not found","order_id")
            fitting=self._fitting_warehouses(c,self._requirements(c,order["id"]),order["region"])
            # With nothing fitting there is still an outcome to report, and the honest one is
            # what `allocate_order` says about the warehouse the agent would have tried first.
            fallback=c.execute("SELECT id FROM warehouses ORDER BY (region=?) DESC,id",(order["region"],)).fetchone()
            chosen=fitting[0] if fitting else (fallback[0] if fallback else None)
            if chosen is None: return _error("warehouse_not_found","no warehouse exists","warehouse_id")
            return self._op_allocate_order(c,{"order_id":order_id,"warehouse_id":chosen})
        outcome=self._batch(c,[{"order_id":identity} for identity in a["order_ids"]],
                            lambda item:allocate(item["order_id"]))
        if outcome.ok:
            return OperationResult.success({**outcome.data,"selection_rule":self.ALLOCATION_RULE},
                                           mutated=outcome.mutated)
        return outcome

    def _op_stock_shortfall(self,c,a):
        """Rows below their reorder threshold, over the whole matrix rather than one page.

        Every field is one `get_stock` already returns; `list_warehouses` supplies the region.
        The composite does the filtering and the subtraction, which is the work, and returns
        no row an agent walking the pages could not have found.
        """
        sql=("SELECT s.warehouse_id,w.region,s.product_id,s.qty_on_hand,s.qty_reserved,"
             "s.qty_on_hand-s.qty_reserved available,p.reorder_threshold,"
             "p.reorder_threshold-(s.qty_on_hand-s.qty_reserved) deficit "
             "FROM stock s JOIN products p ON p.id=s.product_id JOIN warehouses w ON w.id=s.warehouse_id "
             "WHERE s.qty_on_hand-s.qty_reserved<p.reorder_threshold")
        values=[]
        for key,column in (("region","w.region"),("product_id","s.product_id")):
            if a.get(key) is not None:
                sql+=f" AND {column}=?"; values.append(a[key])
        items=[dict(row) for row in c.execute(sql+" ORDER BY s.warehouse_id,s.product_id",values)]
        return OperationResult.success({"items":items,"total_count":len(items),
                                        "total_deficit":sum(item["deficit"] for item in items)})

    def _batch(self,c,items,action):
        results=[]; failures=0
        for index,item in enumerate(items):
            c.execute(f"SAVEPOINT batch_{index}")
            result=action(item)
            if result.ok:c.execute(f"RELEASE batch_{index}")
            else:c.execute(f"ROLLBACK TO batch_{index}");c.execute(f"RELEASE batch_{index}");failures+=1
            results.append({"index":index,"ok":result.ok,"data":result.data,
                            "error_code":result.error.code if result.error else None})
        if failures:
            result = _error("partial_batch_failure","one or more batch items failed","items",details={"results":results,"succeeded":len(items)-failures,"failed":failures})
            mutated = len(items) > failures
            # The shared dispatcher rolls back ordinary failures. A partial failure is a
            # documented commit boundary because its successful items are durable.
            return result.model_copy(update={"mutated": mutated})
        return OperationResult.success({"results":results,"succeeded":len(items)},mutated=bool(items))
