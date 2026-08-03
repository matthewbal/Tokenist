"""5.1: a positive headline has to be readable in the report that announces it.

The null had a written reading rule and the positive did not, which is the asymmetry that let a
pooled risk difference stand in for a finding. These assert the three things the rule promises:
the templates that moved are listed, the templates the untreated cell could never win are taken
out of the confirmatory estimate by a pre-registered rule rather than by judgement, and both
numbers appear so the discount is visible as a difference the reader can see.
"""

from packages.analysis.decomposition import discounted_templates, positive_reading, template_flips
from packages.analysis.design_matrix import ALL_OFF, ALL_ON, preregistration_snapshot
from packages.analysis.report import export_report

SNAPSHOT = preregistration_snapshot()


def _pair(task, off, on, repeat=0, shape="error recovery", transport="mcp"):
    common = {"suite": "support", "task": task, "shape": shape, "seed": 0, "repeat": repeat,
              "transport": transport, "status": "finished", "stage": "screen"}
    return [{**common, "run_id": f"{task}-{repeat}-{transport}-off", "cell": ALL_OFF.cell_id,
             "cell_id": ALL_OFF.cell_id, "success": off, "checker_passed": off,
             "first_pass_tokens": 4_000 if off else None, "context_tokens": 40_000,
             **{f"F{index}": -1 for index in range(1, 7)}},
            {**common, "run_id": f"{task}-{repeat}-{transport}-on", "cell": ALL_ON.cell_id,
             "cell_id": ALL_ON.cell_id, "success": on, "checker_passed": on,
             "first_pass_tokens": 4_000 if on else None, "context_tokens": 40_000,
             **{f"F{index}": 1 for index in range(1, 7)}}]


def _campaign():
    """One honest win, one planted win, one dead template, and one that did not move."""
    runs = []
    for transport in ("mcp", "cli"):
        for repeat in range(2):
            runs += _pair("honest", off=repeat == 0, on=True, repeat=repeat, transport=transport)
            runs += _pair("planted", off=False, on=True, repeat=repeat, transport=transport)
            runs += _pair("dead", off=False, on=False, repeat=repeat, transport=transport)
            runs += _pair("steady", off=True, on=True, repeat=repeat, transport=transport)
    return {"runs": runs, "factor_exposure": [], "events": [], "knowledge_probes": []}


def test_the_panel_names_the_templates_that_moved():
    panel = {item["template"]: item for item in template_flips(_campaign()["runs"])}
    assert panel["support.honest"]["direction"] == "treated"
    assert panel["support.honest"]["flips_to_treated"] == 2
    assert panel["support.steady"]["direction"] == "none"
    assert panel["support.dead"]["untreated_passes"] == panel["support.dead"]["treated_passes"] == 0


def test_the_discount_rule_takes_out_what_the_untreated_cell_could_not_win():
    runs = _campaign()["runs"]
    excluded = discounted_templates(runs, feasibility={"support.steady": ["over_context_share"]})
    assert "planted win" in " ".join(excluded["support.planted"])
    assert "dead" in " ".join(excluded["support.dead"])
    assert "infeasible" in " ".join(excluded["support.steady"])
    # An honest win is not discounted: the untreated cell won it too, just less often.
    assert "support.honest" not in excluded


def test_the_confirmatory_estimate_is_the_discounted_one_and_both_are_reported():
    result = positive_reading(_campaign()["runs"], SNAPSHOT)
    # The planted template contributes its whole weight to the pooled estimate and nothing to
    # the confirmatory one, which is the entire point of the rule.
    assert result["all_templates"]["estimate"] > result["confirmatory"]["estimate"]
    assert result["n_templates"] == 4 and result["n_templates_discounted"] == 2
    assert result["rule"] == SNAPSHOT["positive_reading"]["discount_rule"]
    assert "author" in result["provenance_caveat"]


def test_the_report_emits_the_panel_and_the_rule(tmp_path):
    result = export_report(_campaign(), tmp_path, tau=30_000, backend="fixed")
    assert (tmp_path / "positive_reading.json").exists()
    page = (tmp_path / "report.html").read_text()
    assert "What moved, and what the discount rule takes out" in page
    assert "support.planted" in page and "support.honest" in page
    assert "Confirmatory (discounted)" in page
    coverage = {item["endpoint"]: item for item in result["endpoint_coverage"]}
    assert coverage["positive_headline_decomposition"]["reported"]
