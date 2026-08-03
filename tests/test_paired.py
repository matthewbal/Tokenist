"""The primary correctness estimator: exact, paired, and honest about a thin contrast."""

import math

from packages.analysis.models import analyze_effects, cost_on_always_passing_templates
from packages.analysis.paired import ALL_OFF, ALL_ON, exact_mcnemar, paired_correctness
from packages.analysis.simulate import synthetic_campaign


def _run(task, cell, success, shape="retrieval", seed=0, transport="mcp", tokens=100, stage="screen"):
    return {"suite": "s", "seed": seed, "task": task, "shape": shape, "cell": cell,
            "transport": transport, "repeat": 0, "success": success, "status": "finished",
            "stage": stage, "first_pass_tokens": tokens}


def test_the_exact_test_uses_only_the_discordant_pairs():
    # Ten pairs, one discordant each way: no evidence either way, whatever the pass rate.
    assert exact_mcnemar(1, 1) == 1.0
    assert exact_mcnemar(0, 0) == 1.0
    assert exact_mcnemar(0, 10) < 0.01
    assert math.isclose(exact_mcnemar(0, 5), 2 * (1 / 32))


def test_a_paired_estimate_reports_the_discordances_that_produced_it():
    runs = []
    for index in range(20):
        runs.append(_run(f"t{index}", ALL_OFF, index >= 6))
        runs.append(_run(f"t{index}", ALL_ON, index >= 2))
    report = paired_correctness(runs)
    pooled = report["pooled"]
    assert pooled["n_pairs"] == 20 and pooled["discordant_on_only"] == 4 and pooled["discordant_off_only"] == 0
    assert math.isclose(pooled["risk_difference"], 0.2)
    assert pooled["ci95"][0] < pooled["risk_difference"] < pooled["ci95"][1]
    assert pooled["p_value"] < 0.13
    assert set(report["by"]) == {"shape", "suite", "transport"}


def test_a_contrast_with_no_discordance_reports_a_zero_effect_not_a_zero_width_interval():
    runs = [row for index in range(10) for row in
            (_run(f"t{index}", ALL_OFF, True), _run(f"t{index}", ALL_ON, True))]
    pooled = paired_correctness(runs)["pooled"]
    assert pooled["risk_difference"] == 0 and pooled["p_value"] == 1.0
    # Everything concordant means nothing was learnt about the difference, and the interval
    # says so rather than borrowing width from the concordant pairs.
    assert pooled["ci95"] == [0.0, 0.0] and pooled["n_pairs"] == 10
    assert pooled["bundle_off_pass_rate"] == 1.0


def test_repeats_of_one_template_are_not_counted_as_independent_evidence():
    """C1's acceptance case: within-template correlation of 1.

    Each template is measured twelve times per cell and every measurement agrees, so the
    campaign holds twenty pieces of evidence and not two hundred and forty. The run-level test
    reads it as the latter and rejects at p < 1e-10 off three templates; the primary reads the
    template as the unit and reports the quarter of the permutation distribution it is.
    """
    runs = []
    for template in range(20):
        for repeat in range(6):
            for transport in ("mcp", "cli"):
                moved = template < 3
                runs.append(_run(f"t{template}", ALL_OFF, not moved, transport=transport, seed=repeat))
                runs.append(_run(f"t{template}", ALL_ON, True, transport=transport, seed=repeat))
    report = paired_correctness(runs, strata=())
    assert report["pooled"]["n_pairs"] == 240 and report["pooled"]["p_value"] < 1e-9
    primary = report["primary"]
    assert primary["n_clusters"] == 20 and primary["n_pairs"] == 240
    assert math.isclose(primary["risk_difference"], report["pooled"]["risk_difference"])
    assert primary["p_value"] == 0.25 and primary["p_value_method"].endswith("(exact)")
    assert primary["clusters_favouring_on"] == 3 and primary["clusters_tied"] == 17
    assert primary["ci95"][0] < 0 < primary["ci95"][1]


def test_a_uniform_move_reports_its_zero_width_interval_as_one():
    """The pathology D2 caught in the mixed model, labelled rather than printed as a clean row."""
    runs = [row for template in range(6) for repeat in range(3) for row in
            (_run(f"t{template}", ALL_OFF, False, seed=repeat), _run(f"t{template}", ALL_ON, True, seed=repeat))]
    primary = paired_correctness(runs, strata=())["primary"]
    assert primary["risk_difference"] == 1.0 and primary["zero_width_interval"]
    assert primary["p_value"] < 0.05 and primary["clusters_favouring_on"] == 6


def test_the_screen_reports_the_paired_test_as_primary_and_the_model_as_supporting():
    runs = synthetic_campaign(seed=3, repeats=6, effects={"F1": .1}, stage="screen")
    effects = analyze_effects(runs, backend="fixed")
    pooled = effects["primary_correctness"]["pooled"]
    assert pooled["n_pairs"] == len(runs) // 2 and pooled["ci95"][0] < pooled["ci95"][1]
    assert "supporting" in effects["model_role"] and effects["cost_primary"].startswith("paired_cost")
    assert all(item.get("supporting_only") for item in effects["pooled"]["success"])


def test_cost_is_also_reported_where_nothing_needs_conditioning():
    runs = [_run("always", ALL_OFF, True, tokens=100), _run("always", ALL_ON, True, tokens=60),
            _run("hard", ALL_OFF, False, tokens=900), _run("hard", ALL_ON, True, tokens=50)]
    subset = cost_on_always_passing_templates(runs, tau=1000)
    assert subset["templates"] == ["s.always"] and subset["n_runs"] == 2
    assert {item["cell_id"] for item in subset["per_cell"]} == {ALL_OFF, ALL_ON}


def test_every_estimate_carries_the_family_it_belongs_to():
    """D4: an exploratory per-shape lead cannot reach a table without saying what it is."""
    from packages.analysis.design_matrix import preregistration_snapshot
    from packages.analysis.report import build_results
    runs = synthetic_campaign(seed=5, repeats=6, effects={"F1": .2}, stage="screen")
    snapshot = preregistration_snapshot(nominated_shape_cells=[["retrieval", "bundle"]])
    effects = build_results({"runs": runs, "events": [], "knowledge_probes": []}, tau=3_000,
                            backend="fixed", preregistration=snapshot)["effects"]
    assert effects["primary_correctness"]["family"] == "confirmatory"
    assert all(item["family"] in ("confirmatory", "supporting") for item in effects["pooled"]["success"])
    for entry in effects["per_shape"].values():
        for item in entry.get("success", []):
            assert item["family"] in ("exploratory", "confirmatory (nominated)")
    assert effects["family_rules"]["nominated_shape_cells"] == [["retrieval", "bundle"]]
    assert "exploratory" in effects["family_rules"]["labelling_rule"]
