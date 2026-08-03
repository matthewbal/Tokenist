import sqlite3

import pytest

from packages.core.determinism import frozen_utc_timestamp
from packages.core.store import canonical_dump
from packages.core.tasks import gate_suite
from packages.suites.inventory_ops import InventoryOpsEngine, TASK_DEFINITIONS, generate
from spec.operations import OperationCall
from spec.tasks import TaskShape


def db(seed):
    c=sqlite3.connect(":memory:",isolation_level=None); c.row_factory=sqlite3.Row; generate(c,seed); return c
def call(e,c,name,**arguments): return e.apply_op(c,OperationCall(operation=name,arguments=arguments))


@pytest.mark.parametrize("seed",(1,20))
def test_determinism_ranges_and_plants(seed):
    a,b=db(seed),db(seed); assert canonical_dump(a)==canonical_dump(b)
    assert 100<=a.execute("select count(*) from products").fetchone()[0]<=150
    assert 12<=a.execute("select count(*) from warehouses").fetchone()[0]<=16
    assert 2000<=a.execute("select count(*) from orders").fetchone()[0]<=3000
    # The volume compaction, aggregation, and pagination are supposed to pay on. A stock
    # matrix that fits in one page gives every one of them nothing to do.
    assert a.execute("select count(*) from stock").fetchone()[0]>=1200
    assert a.execute("select count(*) from products where discontinued=1").fetchone()[0]>=2
    assert a.execute("select count(*) from stock s join products p on p.id=s.product_id where qty_on_hand-qty_reserved<reorder_threshold").fetchone()[0]>0
    assert a.execute("select status from transfers where id='tr_seed_capacity'").fetchone()[0]=='in_transit'


@pytest.mark.parametrize("seed",(1,7))
def test_definitions_pass_the_gate_and_leave_source_unchanged(seed):
    source=db(seed); before=canonical_dump(source)
    assert len(TASK_DEFINITIONS)==30
    assert all(sum(d.template.shape==shape for d in TASK_DEFINITIONS)==6 for shape in TaskShape)
    engine=InventoryOpsEngine(frozen_utc_timestamp(seed).isoformat())
    assert gate_suite(source,engine.apply_op,TASK_DEFINITIONS,seed)==()
    assert canonical_dump(source)==before


def test_allocation_region_reserve_deallocate_replacement_transfer_and_errors():
    c=db(3); e=InventoryOpsEngine(frozen_utc_timestamp(3).isoformat())
    # Found by property, because since 2.5 which order carries the replaceable discontinued line,
    # which product is retired, and which site is tight are all drawn per seed.
    order,retired,replacement=c.execute(
        "select l.order_id,l.product_id,p.replacement_product_id from order_lines l "
        "join products p on p.id=l.product_id join orders o on o.id=l.order_id "
        "where p.discontinued=1 and p.replacement_product_id is not null and o.status='pending' "
        "order by l.order_id limit 1").fetchone()
    region=c.execute("select region from orders where id=?",(order,)).fetchone()[0]
    site=c.execute("select id from warehouses where region=? order by id limit 1",(region,)).fetchone()[0]
    assert call(e,c,"allocate_order",order_id=order,warehouse_id=site).error.code=='line_discontinued'
    assert call(e,c,"update_order_line",order_id=order,product_id=retired,replacement_product_id=replacement).ok
    # Select a genuinely fitting local warehouse, then verify reservation reversal.
    chosen=next(w[0] for w in c.execute("select id from warehouses where region=?",(region,)) if e._warehouse_fits(c,w[0],e._requirements(c,order)))
    before=c.execute("select sum(qty_reserved) from stock where warehouse_id=?",(chosen,)).fetchone()[0]
    assert call(e,c,"allocate_order",order_id=order,warehouse_id=chosen).ok
    assert c.execute("select sum(qty_reserved) from stock where warehouse_id=?",(chosen,)).fetchone()[0]>before
    assert call(e,c,"deallocate_order",order_id=order).ok
    assert c.execute("select sum(qty_reserved) from stock where warehouse_id=?",(chosen,)).fetchone()[0]==before
    assert call(e,c,"receive_transfer",transfer_id="tr_seed_draft").error.code=='transfer_not_receivable'
    # The two planted in-transit rows differ in one thing only: whether the destination has floor
    # space for the volume (2.6). The blocked one can be received once its site has been cleared.
    assert call(e,c,"receive_transfer",transfer_id="tr_seed_capacity").error.code=='capacity_exceeded'
    assert call(e,c,"receive_transfer",transfer_id="tr_seed_ready").ok
    assert call(e,c,"receive_transfer",transfer_id="tr_seed_ready").error.code=='transfer_not_receivable'
    # The tight site is the destination of the inbound that cannot be put away, and the spare one
    # is wherever its overflow legally fits.
    tight=c.execute("select to_warehouse from transfers where id='tr_seed_capacity'").fetchone()[0]
    block=c.execute("select s.product_id,s.qty_on_hand-s.qty_reserved from stock s join products p on p.id=s.product_id "
                    "where s.warehouse_id=? and s.qty_on_hand>s.qty_reserved "
                    "order by (s.qty_on_hand-s.qty_reserved)*p.unit_volume desc limit 1",(tight,)).fetchone()
    spare=c.execute("select from_warehouse from transfers where id='tr_seed_capacity'").fetchone()[0]
    assert call(e,c,"create_transfer",from_warehouse=tight,to_warehouse=spare,product_id=block[0],qty=block[1]).ok
    assert call(e,c,"receive_transfer",transfer_id="tr_seed_capacity").ok


def test_partial_batch_retains_success_and_pagination_errors():
    c=db(4); e=InventoryOpsEngine(frozen_utc_timestamp(4).isoformat())
    site,product=c.execute("select s.warehouse_id,s.product_id from stock s join products p on p.id=s.product_id "
                           "where p.discontinued=0 order by s.warehouse_id,s.product_id limit 1").fetchone()
    old=c.execute("select qty_on_hand from stock where warehouse_id=? and product_id=?",(site,product)).fetchone()[0]
    r=call(e,c,"batch_update_stock",items=[{"warehouse_id":site,"product_id":product,"delta":1},{"warehouse_id":site,"product_id":"missing","delta":1}])
    assert not r.ok and r.mutated and r.error.code=='partial_batch_failure'
    assert c.execute("select qty_on_hand from stock where warehouse_id=? and product_id=?",(site,product)).fetchone()[0]==old+1
    assert call(e,c,"list_orders",cursor="bad").error.code=='page_cursor_invalid'


def test_replay_determinism():
    states=[]
    for _ in range(2):
        c=db(5); e=InventoryOpsEngine(frozen_utc_timestamp(5).isoformat())
        call(e,c,"record_report",key="answer",value="7"); call(e,c,"receive_transfer",transfer_id="tr_seed_capacity")
        states.append((canonical_dump(c),[tuple(x) for x in c.execute("select * from tokenist_events order by sequence")]))
    assert states[0]==states[1]
