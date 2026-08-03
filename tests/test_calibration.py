"""The difficulty probe, the design it sizes, and the guards that stop it being skipped."""

import pytest

from packages.analysis.calibration import TARGET_BAND, calibration_report, minimum_detectable_effect, power_section
from packages.analysis.design_matrix import ALL_OFF, ALL_ON, PreregistrationError, preregistration_snapshot, verify_preregistration
from packages.harness.planning import GuardError, plan


def _runs(shape, off_rate, on_rate, pairs=20):
    rows = []
    for index in range(pairs):
        rows.append({"suite": "s", "task": f"{shape}_{index % 4}", "shape": shape, "cell": ALL_OFF.cell_id,
                     "success": index < off_rate * pairs})
        rows.append({"suite": "s", "task": f"{shape}_{index % 4}", "shape": shape, "cell": ALL_ON.cell_id,
                     "success": index < on_rate * pairs})
    return rows


def test_the_probe_labels_a_shape_at_ceiling_and_one_in_band():
    report = calibration_report(_runs("retrieval", 0.95, 1.0) + _runs("error_recovery", 0.5, 0.6))
    shapes = {item["shape"]: item for item in report["per_shape"]}
    assert shapes["retrieval"]["verdict"].startswith("at ceiling") and not shapes["retrieval"]["in_target_band"]
    assert shapes["error_recovery"]["in_target_band"]
    # Every shape carries what it could have detected, which is the figure Stage 1 never printed.
    assert all(item["minimum_detectable_risk_difference"] > 0 for item in report["per_shape"])
    assert "s.retrieval_0" in report["templates_to_triage"]


def test_detectable_effect_shrinks_with_pairs_and_is_undefined_below_two():
    assert minimum_detectable_effect(0.5, 2) > minimum_detectable_effect(0.5, 200)
    assert minimum_detectable_effect(0.5, 1) is None


def test_a_data_stage_cannot_be_planned_until_the_power_section_is_filled():
    snapshot = preregistration_snapshot()
    with pytest.raises(PreregistrationError):
        verify_preregistration(snapshot)
    report = calibration_report(_runs("retrieval", 0.6, 0.7) + _runs("mutation", 0.5, 0.55))
    # Without the planned pairing there is no detectable effect for the stage, so the section
    # stays incomplete rather than inheriting the probe's own smaller one.
    snapshot["power"] = power_section(report, "resolution IV 16-cell fraction", 480, "rationale")
    assert not snapshot["power"]["complete"]
    with pytest.raises(PreregistrationError):
        verify_preregistration(snapshot)
    snapshot["power"] = power_section(report, "resolution IV 16-cell fraction", 480, "rationale", 216)
    assert snapshot["power"]["complete"]
    # The limit a null is read against is the planned stage's, and the probe's travels beside it.
    entry = snapshot["power"]["per_endpoint"]["retrieval"]
    assert entry["planned_paired_observations"] == 216
    assert entry["minimum_detectable_risk_difference"] < entry["probe_minimum_detectable_risk_difference"]
    assert verify_preregistration(snapshot) is snapshot
    assert set(snapshot["power"]["per_endpoint"]) == {"retrieval", "mutation"}
    assert TARGET_BAND == (0.35, 0.75)


def test_the_calibration_probe_covers_every_template_of_one_suite_in_both_cells():
    specs, _ = plan("calibration", ["customer_support"], max_projected_seconds=10**9)
    assert {item["cell"] for item in specs} == {ALL_OFF.cell_id, ALL_ON.cell_id}
    assert {item["transport"] for item in specs} == {"mcp", "cli"}
    assert len({item["task"] for item in specs}) == 30 and {item["repeat"] for item in specs} == {0, 1}
    with pytest.raises(GuardError, match="one suite at a time"):
        plan("calibration", ["customer_support", "inventory_ops"], max_projected_seconds=10**9)


def test_the_reduced_screen_refuses_a_thin_design_and_an_unchosen_corpus():
    subset = ["ticket_lookup"]
    with pytest.raises(GuardError, match="at least 3 seeds"):
        plan("reduced", ["customer_support"], seeds=(0,), tasks=subset, max_projected_seconds=10**9)
    with pytest.raises(GuardError, match="2 repeats"):
        plan("reduced", ["customer_support"], seeds=(0, 7, 20), repeats=1, tasks=subset, max_projected_seconds=10**9)
    with pytest.raises(GuardError, match="template subset"):
        plan("reduced", ["customer_support"], seeds=(0, 7, 20), max_projected_seconds=10**9)


def test_a_template_at_floor_is_separated_from_one_that_cannot_be_won_untreated():
    """2.3: zero in the untreated cell means two different things and needs two dispositions.

    A hard template is the headroom the screen exists to measure. A template whose untreated arm
    cannot physically complete is a win planted in the treated cell, and reading the second as
    the first is the A4 defect.
    """
    runs = _runs("batch", 0.0, 0.6)
    hard = {item["task"]: item for item in calibration_report(runs)["per_template"]}
    assert hard["batch_0"]["disposition"] == "triage (3.1)"
    assert hard["batch_0"]["feasibility_flags"] == []
    infeasible = {item["task"]: item for item in calibration_report(
        runs, feasibility={"batch_0": ["over_context_share"]})["per_template"]}
    assert infeasible["batch_0"]["disposition"].startswith("redesign")
    assert infeasible["batch_1"]["disposition"] == "triage (3.1)"
    # 1.4 separates the two flag classes: a path that exceeds the budget cannot be walked in the
    # untreated cell at all, while a path that approaches it is the hard template the screen wants.
    over = {item["task"]: item for item in calibration_report(
        runs, feasibility={"batch_0": ["over_turn_ceiling"]})["per_template"]}
    near = {item["task"]: item for item in calibration_report(
        runs, feasibility={"batch_0": ["near_turn_ceiling"]})["per_template"]}
    assert over["batch_0"]["disposition"] == "redesign: all-off infeasible under budget (1.4)"
    assert near["batch_0"]["disposition"] == "redesign: not winnable in the untreated cell (2.3)"


def test_a_per_template_disposition_states_the_error_rate_it_is_made_at():
    """3.3: the probe decides two things and only one of them fits in four untreated runs."""
    from packages.analysis.calibration import MIN_OFF_RUNS_PER_TEMPLATE, disposition_rule
    from packages.harness.planning import probe_resolution

    thin = disposition_rule(4)
    assert thin["regime"] == "shape level"
    # The number the rule exists to publish: at four runs, two in five templates with real
    # headroom at 0.8 pass all four and would be dropped as ceiling.
    assert round(thin["calls_a_true_0.8_template_ceiling"], 2) == 0.41
    assert "provisional" in thin["note"]
    thick = disposition_rule(MIN_OFF_RUNS_PER_TEMPLATE)
    assert thick["regime"] == "per template" and thick["calls_a_true_0.8_template_ceiling"] < 0.2
    # The probe as planned today is the thin one, and adding a second seed is what earns the
    # per-template call: two transports by two repeats by two seeds.
    assert probe_resolution((0,), 2)["regime"] == "shape level"
    assert probe_resolution((0, 7), 2)["regime"] == "per template"


def test_the_screen_subset_is_chosen_at_the_resolution_the_probe_supports():
    """3.3: at four untreated runs the subset comes from shapes and flags, not template rates."""
    runs = _runs("retrieval", 0.95, 1.0) + _runs("error_recovery", 0.5, 0.6)
    report = calibration_report(runs, feasibility={"error_recovery_2": ["over_context_share"]})
    subset = report["screen_subset"]
    assert subset["regime"] == "shape level"
    # A ceiling shape is out, and so is the one template the offline audit says the untreated
    # arm cannot walk, but a merely unlucky template of an in-band shape stays in.
    assert "s.error_recovery_0" in subset["templates"]
    assert "s.error_recovery_2" not in subset["templates"]
    assert not any(name.startswith("s.retrieval") for name in subset["templates"])
    excluded = {item["template"]: item["reason"] for item in subset["excluded"]}
    assert excluded["s.error_recovery_2"].startswith("redesign")
    assert excluded["s.retrieval_0"] == "shape out of band: retrieval"
    # Every per-template disposition here is marked provisional, because four runs made it.
    assert all(item["provisional"] for item in report["per_template"])
    # And the rule travels into the pre-registration's power section with the subset it produced.
    section = power_section(report, "resolution IV 16-cell fraction", 480, "rationale " * 12, 216)
    assert section["disposition_rule"]["regime"] == "shape level"
    assert section["screen_subset"]["templates"] == subset["templates"]


def test_a_data_stage_below_the_design_floor_needs_a_written_justification(clean_tree, justified_snapshot):
    """C6: the headline screen re-inherited one seed and one repeat while the reduced stage forbids exactly that."""
    from packages.analysis.design_matrix import DESIGN_FLOOR, preregistration_snapshot

    with pytest.raises(GuardError, match="design floor"):
        plan("screen", ["inventory_ops"], max_projected_seconds=10**9, max_runs=10**6,
             preregistration=preregistration_snapshot())
    # A justification covers the size it was written for, so a later change to that size
    # invalidates it rather than inheriting it.
    with pytest.raises(GuardError, match="justifies screen"):
        plan("screen", ["inventory_ops"], seeds=(0, 7), max_projected_seconds=10**9, max_runs=10**6,
             preregistration=justified_snapshot("screen"))
    with pytest.raises(GuardError, match="not a rationale"):
        plan("screen", ["inventory_ops"], max_projected_seconds=10**9, max_runs=10**6,
             preregistration=justified_snapshot("screen", rationale="because"))
    assert plan("screen", ["inventory_ops"], max_projected_seconds=10**9, max_runs=10**6,
                preregistration=justified_snapshot("screen"))[0]
    # At or above the floor no justification is needed, and the floor is the one the reduced
    # screen already enforced rather than a second number to keep in step.
    assert DESIGN_FLOOR == {"seeds": 3, "repeats": 2}
    assert preregistration_snapshot()["design_floor"] == DESIGN_FLOOR
    assert plan("screen", ["inventory_ops"], seeds=(0, 7, 20), repeats=2, max_projected_seconds=10**9,
                max_runs=10**6, preregistration=preregistration_snapshot())[0]
