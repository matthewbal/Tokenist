import itertools

from packages.analysis.design_matrix import ALL_OFF, ALL_ON, DESIGN_CELLS
from packages.interface.construction import build_interface, capability_operations
from packages.interface.rendering import (encode_compact, encode_value, encode_verbose, extract_facts,
                                          is_list_shaped, parse_rendered, render_result)
from packages.suites.inventory_ops import SURFACE
from spec.factors import FactorVector
from spec.operations import OperationError, OperationResult


def test_resolution_iv_design_generators_and_orthogonality():
    assert len(DESIGN_CELLS) == len({c.cell_id for c in DESIGN_CELLS}) == 16
    levels=[[1 if getattr(c,name) else -1 for c in DESIGN_CELLS] for name in FactorVector.model_fields]
    assert levels[4] == [a*b*c for a,b,c in zip(*levels[:3])]
    assert levels[5] == [a*b*d for a,b,d in zip(levels[0],levels[1],levels[3])]
    for a,b in itertools.combinations(levels,2): assert sum(x*y for x,y in zip(a,b)) == 0
    assert all(sum(column)==0 for column in levels)


def test_tabular_roundtrip_plain_paginated_and_fallback():
    for value in ([{"b":2,"a":1},{"a":3,"b":4}], {"items":[{"id":1},{"id":2}],"next_cursor":"x"}, [{"a":[]},{"a":[]}], {"different":"shape"}):
        assert parse_rendered(encode_value(value, True)) == value
    assert "[2]{a}:" in encode_value([{"a":1},{"a":2}],True)
    assert encode_value([{"a":[]},{"a":[]}],True).startswith("[")


def test_every_factor_manifestation_and_error_fact_parity():
    off,on=build_interface(SURFACE,ALL_OFF),build_interface(SURFACE,ALL_ON)
    assert off.renderer.response_format=='json' and on.renderer.response_format=='toon'
    assert not off.composites and on.composites
    assert not off.renderer.include_summaries and on.renderer.include_summaries
    assert not off.renderer.actionable_errors and on.renderer.actionable_errors
    assert not off.renderer.include_hints and on.renderer.include_hints
    assert not off.help_tree and on.help_tree
    assert capability_operations(off)==capability_operations(on)
    operation=next(x for x in SURFACE.operations if x.name=='allocate_order')
    failure=OperationResult.failure(OperationError(code='capacity_exceeded',message='same'))
    a,b=render_result(failure,operation,off),render_result(failure,operation,on)
    assert extract_facts(a)==extract_facts(b)=={'error':{'code':'capacity_exceeded','message':'same'}}
    assert 'precondition' not in a and 'precondition' in b


def test_f1_off_condition_is_the_surveyed_median_not_a_strawman():
    """1.5a: the off pole is minified with the envelope kept and nulls dropped.

    Pretty-printing and written-out nulls are attested nowhere in the survey, so they are no
    longer a pole; the verbose form survives only as the anchor that decomposes the dose.
    """
    rows=[{"sku":f"SKU-{i}","name":f"Widget {i}","qty":i,"reserved":None,"updated_at":"2026-07-01T00:00:00Z"} for i in range(8)]
    value={"result":{"items":rows,"next_cursor":None,"total_count":8}}
    off,on,verbose=encode_value(value,False),encode_value(value,True),encode_verbose(value)
    assert '"api_version"' in off and '"pagination"' in off
    assert "\n" not in off and "null" not in off
    assert '"reserved": null' in verbose and "\n  " in verbose
    assert "reserved" not in on and "[8]{" in on
    # A list-shaped response still clears the survey's honest range, and the term the old pole
    # was mostly made of is now reported separately instead of being folded into the dose.
    assert 1.3 <= len(off.encode())/len(on.encode()) <= 2.6
    assert len(verbose.encode()) > len(off.encode())
    assert extract_facts(off)==extract_facts(on)==extract_facts(verbose)


def test_the_dose_is_split_by_response_shape():
    """The survey's clearest number: the tabular saving is a function of row count.

    On a single record TOON buys nothing and the whole remaining dose is the envelope, which is
    why the two halves are reported separately: an F1 estimate pooled over both says little.
    """
    single={"result":{"order_id":"O-1","region":"north","status":"pending","placed_at":"2026-07-01",
                      "warehouse_id":"wh_01","customer_ref":"C-9","carrier":"none","weight_kg":4}}
    listed={"result":{"items":[{"id":i,"qty":i} for i in range(30)],"total_count":30}}
    assert not is_list_shaped(single) and is_list_shaped(listed)
    thin=len(encode_value(single,False).encode())/len(encode_value(single,True).encode())
    thick=len(encode_value(listed,False).encode())/len(encode_value(listed,True).encode())
    assert 1.0 < thin < thick


def test_compaction_takes_toon_only_when_it_is_lossless_and_smaller():
    nested={"order_id":"O-1","lines":[{"sku":"A","qty":1},{"sku":"B","qty":2}]}
    assert encode_compact(nested)==(encode_value(nested,True),True) and "lines[2]{sku,qty}:" in encode_value(nested,True)
    assert parse_rendered(encode_value(nested,True))==nested
    assert encode_compact([{"a":[]},{"a":[]}])[1] is False


def test_all_cells_capability_and_success_facts_are_equal():
    models=[build_interface(SURFACE,c) for c in (*DESIGN_CELLS,ALL_OFF,ALL_ON)]
    assert len({capability_operations(m) for m in models})==1
    op=SURFACE.operations[0]; result=OperationResult.success({"items":[{"id":1},{"id":2}]})
    facts=[extract_facts(render_result(result,op,m)) for m in models]
    assert all(f==facts[0] for f in facts)
