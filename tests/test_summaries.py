"""F3: the summary states what the caller has to act on, not how many rows it can see.

Stage 1's F3 rendered "item count: 25" beside twenty-five visible items, so the treatment had
nothing to move and its null said nothing about summaries. These assert the four rollups the
corpus actually needs, over real engine responses rather than hand-built payloads.
"""

import pytest

from packages.analysis.design_matrix import ALL_OFF, ALL_ON
from packages.core.store import connect
from packages.harness.registry import SUITES, engine_for
from packages.interface.construction import build_interface
from packages.interface.rendering import (extract_facts, parse_rendered, render, render_result,
                                          summary_fields)
from spec.operations import OperationCall

SEED = 0


@pytest.fixture
def inventory():
    suite = SUITES["inventory_ops"]
    db = connect(":memory:")
    suite.generate(db, SEED)
    operations = {item.name: item for item in (*suite.surface.operations, *suite.surface.composites)}
    return suite, db, engine_for(suite, SEED).apply_op, operations


def _rendered(apply_op, db, operations, name, factors, **arguments):
    suite_model = build_interface(SUITES["inventory_ops"].surface, factors)
    result = apply_op(db, OperationCall(operation=name, arguments=arguments))
    return render(result, operations[name], suite_model)[0], result


def test_a_partial_batch_failure_names_the_failed_items_and_their_codes(inventory):
    """The acceptance case: the response most worth summarising is a failure, not a success."""
    suite, db, apply_op, operations = inventory
    items = [{"warehouse_id": "wh_01", "product_id": "prod_001", "delta": 5},
             {"warehouse_id": "wh_01", "product_id": "no_such_product", "delta": 5},
             {"warehouse_id": "wh_01", "product_id": "prod_002", "delta": -10**6}]
    on, result = _rendered(apply_op, db, operations, "batch_update_stock", ALL_ON, items=items)
    assert not result.ok and result.error.code == "partial_batch_failure"
    assert "failed items" in on and "failure codes" in on
    for code in {entry["error_code"] for entry in result.error.details["results"] if entry["error_code"]}:
        assert code in on
    off, _ = _rendered(apply_op, db, operations, "batch_update_stock", ALL_OFF, items=items)
    assert "failed items" not in off
    # The treatment is presentation: both cells state the same engine facts.
    assert extract_facts(off) == extract_facts(on)


def test_a_stock_page_reports_what_is_below_threshold_and_what_is_unseen(inventory):
    suite, db, apply_op, operations = inventory
    model = build_interface(suite.surface, ALL_ON)
    first = apply_op(db, OperationCall(operation="get_stock", arguments={"page_size": 5}))
    text = render(first, operations["get_stock"], model)[0]
    assert "below reorder threshold on this page" in text and "not yet returned" in text
    breaches = [row for row in first.data["items"] if row["available"] < row["reorder_threshold"]]
    summary = parse_rendered(text)["summary"]
    assert summary["below reorder threshold on this page"]["count"] == len(breaches)
    assert set(summary["below reorder threshold on this page"]["worst"]) == {row["product_id"] for row in breaches}
    # Unseen rows are counted from where the page starts, so the rollup stays true on page two.
    second = apply_op(db, OperationCall(operation="get_stock",
                                        arguments={"page_size": 5, "cursor": first.data["next_cursor"]}))
    assert second.data["offset"] == 5
    remaining = first.data["total_count"] - second.data["offset"] - len(second.data["items"])
    assert str(remaining) in render(second, operations["get_stock"], model)[0]


def test_warehouse_utilisation_is_reported_as_the_suite_doc_promises(inventory):
    suite, db, apply_op, operations = inventory
    model = build_interface(suite.surface, ALL_ON)
    result = apply_op(db, OperationCall(operation="list_warehouses", arguments={}))
    text = render(result, operations["list_warehouses"], model)[0]
    assert "committed percent of capacity" in text and "fullest warehouse" in text
    fullest = max(result.data["items"], key=lambda row: (row["committed_pct"], row["id"]))
    assert str(fullest["committed_pct"]) in text and fullest["id"] in text


def test_a_rollup_the_response_cannot_support_is_omitted_not_approximated(inventory):
    """1.5d: the suppression rule three surveyed tools implement independently.

    quota-axi drops its headroom percentage on a stale report, gh-axi drops a total the lagging
    index made smaller than the page on screen, and lavish-axi returns only findings that clear
    its severity filter. The failure this forbids is F3-on scoring by asserting something the
    payload does not carry, which would be an artifact of the treatment rather than an effect of it.
    """
    suite, db, apply_op, operations = inventory
    stock = operations["get_stock"]
    page = apply_op(db, OperationCall(operation="get_stock", arguments={"page_size": 5}))
    assert page.data["total_count"] > len(page.data["items"])

    # The rule the suite ships declares page scope and says so in its label, so a short page is
    # its subject: the caller is told what to act on among the rows in front of them.
    fields, withheld = summary_fields(page.data, stock)
    assert "below reorder threshold on this page" in fields and not withheld

    # The same rollup claiming the whole result set is the case the invariant forbids. On a page
    # that does not cover the matrix it is omitted rather than computed over the rows on screen.
    whole_claim = stock.model_copy(update={"summary_rules": tuple(
        rule.model_copy(update={"scope": "response", "label": rule.label.replace(" on this page", "")})
        for rule in stock.summary_rules)})
    fields, withheld = summary_fields(page.data, whole_claim)
    assert withheld == ["below reorder threshold"] and "not yet returned" in fields

    # The last page of the same walk does cover what is left, so the claim becomes computable.
    cursor = page.data["next_cursor"]
    while cursor:
        last = apply_op(db, OperationCall(operation="get_stock",
                                         arguments={"page_size": 500, "cursor": cursor}))
        cursor = last.data["next_cursor"]
    fields, withheld = summary_fields(last.data, whole_claim)
    assert not withheld and "below reorder threshold" in fields

    # And a suppression is really absent from what the model sees, not merely from the dict.
    text, exposure = render(page, whole_claim, build_interface(suite.surface, ALL_ON))
    assert "below reorder threshold" not in text
    assert exposure["f3_summary_fields_suppressed"] == 1 and exposure["f3_summary_responses"] == 1


def test_a_missing_fact_and_an_unknown_denominator_are_both_silence(inventory):
    """Absent is not zero, and neither is renderable as a rollup."""
    suite, db, apply_op, operations = inventory
    shortfall = operations["stock_shortfall"]
    fields, withheld = summary_fields({"items": [], "total_count": 0, "total_deficit": 0}, shortfall)
    # An empty result set supports a total of zero and supports no superlative at all.
    assert fields == {"total units short": 0} and withheld == ["largest shortfall"]
    fields, withheld = summary_fields({"items": []}, shortfall)
    assert fields == {} and set(withheld) == {"total units short", "largest shortfall"}
    # `remaining` is the rule about incompleteness, so a payload with no cursor state suppresses
    # it rather than reporting zero rows left.
    fields, withheld = summary_fields({"items": [{"id": "a"}]}, operations["get_stock"])
    assert "not yet returned" in withheld


def test_every_page_scoped_rollup_names_the_page_in_its_label():
    """The scope flag is not an opt-out: what it declares has to be what the label says.

    A rule may be about the rows on screen, but then the reader must be told, or the honest
    computation is presented as the dishonest one it was allowed to replace.
    """
    for suite in SUITES.values():
        for operation in (*suite.surface.operations, *suite.surface.composites):
            for rule in operation.summary_rules:
                if rule.scope == "page":
                    assert "page" in rule.label, f"{suite.surface.suite_id}.{operation.name}: {rule.label}"
                elif rule.aggregation != "remaining" and rule.path.startswith("items"):
                    # A response-scoped rollup over page rows is allowed, and is what the
                    # suppression rule then acts on; what is not allowed is claiming the page.
                    assert "this page" not in rule.label


def test_summaries_never_appear_without_the_factor(inventory):
    suite, db, apply_op, operations = inventory
    for name, arguments in (("list_warehouses", {}), ("get_stock", {"page_size": 5}),
                            ("stock_shortfall", {})):
        result = apply_op(db, OperationCall(operation=name, arguments=arguments))
        off = render_result(result, operations[name], build_interface(suite.surface, ALL_OFF))
        on = render_result(result, operations[name], build_interface(suite.surface, ALL_ON))
        assert "summary" not in off and "summary" in on
        assert extract_facts(off) == extract_facts(on)
