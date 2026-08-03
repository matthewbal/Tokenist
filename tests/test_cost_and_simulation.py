"""The cost unit is declared and both units are emitted; the gate simulates the real corpus."""

from packages.analysis.cost import cost_units, paired_cost, rate_weighted_context_tokens, weights
from packages.analysis.gate_checks import planted_wins
from packages.analysis.simulate import SCENARIOS, scenario_calibration, synthetic_campaign


def _run(cell, read=9000, create=500, fresh=1000):
    return {"cell": cell, "model": "haiku", "input_tokens": fresh,
            "cache_creation_input_tokens": create, "cache_read_input_tokens": read,
            "context_tokens": fresh + create + read}


def test_the_two_cost_units_disagree_and_both_are_reported():
    """A cache-read-dominated run is expensive in tokens and cheap in money (D10)."""
    report = cost_units([_run("F000000"), _run("F111111", read=2000)])
    assert report["primary_unit"] == "rate_weighted_context_tokens"
    assert report["mechanism_unit"] == "context_tokens"
    pooled = report["pooled"]
    assert pooled["rate_weighted_context_tokens_mean"] < pooled["context_tokens_mean"]
    assert report["weights"]["cache_read_input_tokens"] == 0.1 and report["imputed"]
    assert [item["cell_id"] for item in report["per_cell"]] == ["F000000", "F111111"]


def test_a_run_whose_usage_never_parsed_is_missing_rather_than_zero():
    assert rate_weighted_context_tokens({"model": "haiku"}) is None
    assert rate_weighted_context_tokens(_run("F000000")) == 1000 + 0.1 * 9000 + 1.25 * 500
    assert weights("opus")["cache_read_input_tokens"] == 0.1


def test_the_generator_can_produce_ceiling_and_dead_templates():
    runs = synthetic_campaign(4, 12, stage="screen", baseline=0.9, ceiling_share=0.3, dead_share=0.3)
    by_task = {}
    for run in runs:
        by_task.setdefault((run["suite"], run["task"]), []).append(bool(run["success"]))
    assert any(all(values) for values in by_task.values()), "no template sits at ceiling"
    assert any(not any(values) for values in by_task.values()), "no template is dead"


def test_every_scenario_keeps_the_primary_estimator_calibrated_and_reports_degeneracy():
    for scenario in SCENARIOS:
        result = scenario_calibration(scenario, campaigns=12, primary_campaigns=150)
        assert result["calibrated"], result
        # The criterion is a bound, not a point: a rate read off sixty campaigns cannot tell
        # alpha from twice alpha, and an exact test is allowed to sit below alpha but not above.
        assert result["primary_rate_ci95"][0] <= result["alpha"] <= result["primary_rate_ci95"][1] + 0.05
        # The model's degeneracy is counted, not silenced. It is why it is supporting only.
        assert 0.0 <= result["degenerate_fit_rate"] <= 1.0
        assert result["primary_per_test_rate"] is not None


def test_the_naive_pooled_test_breaks_where_the_clustered_primary_holds():
    """C1: repeats of one template are re-measurements, and counting them as trials inflates
    the evidence by the cluster size. The clustered scenarios are where that shows."""
    clustered = [item for item in SCENARIOS if item["name"].startswith("clustered")]
    assert clustered, "the scenario set must include the campaign's own index structure"
    for scenario in clustered:
        result = scenario_calibration(scenario, campaigns=6, primary_campaigns=150)
        assert result["naive_pooled_rate"] > 0.20, result
        assert result["primary_per_test_rate"] < 0.10, result


def test_a_planted_win_is_caught_by_the_gate_check_that_looks_for_it():
    """A4: a template only the treated cell can pass is a win by construction, and the
    simulator can now produce one, so the check that must catch it is exercised."""
    runs = synthetic_campaign(11, 12, stage="screen", baseline=0.7, planted_share=0.25)
    scored = [{**run, "cell": run["cell_id"], "checker_passed": run["success"]} for run in runs]
    planted = {item["task"] for item in planted_wins(scored)}
    expected = {run["task"] for run in runs if run["kind"] == "planted"}
    assert expected and expected <= planted


def test_cost_has_a_paired_primary_in_both_forms():
    """C5: the only per-factor cost estimator was conditioned on success, which is post-treatment."""
    runs = []
    for template in range(10):
        for repeat in range(2):
            shared = dict(suite="s", task=f"t{template}", seed=repeat, transport="mcp", model="haiku")
            runs.append({**shared, "cell": "F000000", "input_tokens": 1000,
                         "cache_creation_input_tokens": 500, "cache_read_input_tokens": 20000, "success": True})
            runs.append({**shared, "cell": "F111111", "input_tokens": 900,
                         "cache_creation_input_tokens": 400, "cache_read_input_tokens": 14000, "success": False})
    report = paired_cost(runs, tau=50_000)
    assert report["n_pairs_with_usage"] == 20 and report["difference"]["n_clusters"] == 10
    # A failure still contributes what it spent: dropping it is the censoring that flatters
    # whichever cell gives up on the hard tasks, so the treated cell's saving is still counted.
    assert report["difference"]["estimate"] < 0 and report["log_ratio"]["ratio"] < 1
    assert report["difference"]["p_value"] < 0.01 and report["unit"] == "rate_weighted_context_tokens"


def test_the_horizon_is_pinned_by_the_snapshot_not_by_the_caller():
    from packages.analysis.design_matrix import COST_UNITS, preregistration_snapshot
    assert COST_UNITS["tau"] == preregistration_snapshot()["cost_units"]["tau"] == 50_000
    # Restriction is what makes the horizon matter: at a tau below the spend, both arms are
    # counted at the horizon and the contrast is zero by construction.
    runs = [{"suite": "s", "task": "t", "seed": 0, "transport": "mcp", "cell": cell, "model": "haiku",
             "input_tokens": tokens, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
             "success": True} for cell, tokens in (("F000000", 9000), ("F111111", 4000))]
    assert paired_cost(runs, tau=50_000)["difference"]["estimate"] == -5000
    assert paired_cost(runs, tau=1_000)["difference"]["estimate"] == 0
