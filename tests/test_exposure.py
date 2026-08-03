"""3.5: the dose is judged inside the stratum whose estimate is quoted.

C4 was that tested-versus-untested was decided campaign-wide while every number that steered
the programme was per shape. A factor that fires on every error-recovery run and on no
retrieval run then reads as tested in both, and its retrieval null reads as evidence of absence.
"""
from packages.analysis.exposure import exposure_report, untested_by_stratum
from packages.analysis.report import build_results, export_report

ALL_OFF, ALL_ON = "F000000", "F111111"
SHAPES = ("retrieval", "error recovery")


def _campaign():
    """A two-shape screen where F4's artifact only ever renders on one of the shapes."""
    runs, exposure = [], []
    for shape in SHAPES:
        for template in range(6):
            for cell in (ALL_OFF, ALL_ON):
                for transport in ("mcp", "cli"):
                    run_id = f"{shape}-{template}-{cell}-{transport}".replace(" ", "_")
                    on = cell == ALL_ON
                    # Enough variation for the model to fit, and a real bundle effect on the
                    # shape where the treatment actually manifested.
                    success = (template % 3 != 0) or (on and shape == "error recovery")
                    runs.append({"run_id": run_id, "status": "finished", "stage": "screen",
                                 "suite": "support" if template < 3 else "alerting",
                                 "seed": 0, "repeat": 0, "task": f"task-{template}", "shape": shape,
                                 "cell_id": cell, "cell": cell, "transport": transport,
                                 **{f"F{index}": 1 if on else -1 for index in range(1, 7)},
                                 "success": success, "checker_passed": success,
                                 "first_pass_tokens": 4_000 if success else None,
                                 "context_tokens": 40_000})
                    counters = {"responses": 8, "rendered_bytes": 4_000,
                                "f1_off_bytes": 4_000, "f1_on_bytes": 4_000,
                                "f1_toon_responses": 0}
                    if on:
                        counters |= {"f1_on_bytes": 1_500, "f1_toon_responses": 8,
                                     "f2_composite_invocations": 2, "f3_summary_responses": 3,
                                     "f5_hint_responses": 4, "f5_hint_bytes": 400,
                                     "f6_help_calls": 1}
                        if shape == "error recovery":
                            counters |= {"error_responses": 2, "f4_actionable_error_responses": 2,
                                         "f4_actionable_error_bytes": 260}
                    exposure += [{"run_id": run_id, "metric": metric, "value": value}
                                 for metric, value in counters.items()]
    return {"runs": runs, "factor_exposure": exposure, "events": [], "knowledge_probes": []}


def test_dose_is_measured_inside_every_shape_and_suite_stratum():
    campaign = _campaign()
    report = exposure_report(campaign["runs"], campaign["factor_exposure"])
    strata = {(entry["stratum"], entry["level"]): entry for entry in report["per_stratum"]}
    assert set(strata) == {("shape", "retrieval"), ("shape", "error recovery"),
                           ("suite", "support"), ("suite", "alerting")}
    # Campaign-wide, F4 looks tested: half the runs carry the artifact, which is a dose.
    assert not report["untested_factors"]
    assert untested_by_stratum(report) == {("shape", "retrieval"): ["F4"],
                                           ("shape", "error recovery"): [],
                                           ("suite", "support"): [], ("suite", "alerting"): []}
    retrieval = {item["factor"]: item for item in strata[("shape", "retrieval")]["per_factor"]}
    assert retrieval["F4"]["value"] == 0 and "untested" in retrieval["F4"]["verdict"]
    assert retrieval["F1"]["value"] > 1.2 and retrieval["F1"]["verdict"] == "tested"


def test_a_stratum_estimate_is_labelled_by_its_own_stratums_dose(tmp_path):
    result = build_results(_campaign(), tau=30_000, backend="fixed")
    per_shape = result["effects"]["per_shape"]
    assert per_shape["retrieval"]["unexposed_factors"] == ["F4"]
    assert per_shape["error recovery"]["unexposed_factors"] == []
    bundle = next(item for item in per_shape["retrieval"]["success"] if item["factor"] == "bundle")
    assert bundle["untested_in_stratum"] and bundle["untested_factors_in_stratum"] == ["F4"]
    assert bundle["family"] == "untested in this stratum"
    assert "not evidence of absence" in bundle["exposure_verdict"]
    treated = next(item for item in per_shape["error recovery"]["success"] if item["factor"] == "bundle")
    assert not treated["untested_in_stratum"] and treated["family"] == "exploratory"
    # The transport main effect moves no factor, so no stratum dose can bound it.
    transport = next(item for item in per_shape["retrieval"]["success"] if item["factor"] == "transport")
    assert not transport["untested_in_stratum"]
    # The paired primary's own shape panels carry the same label.
    layers = result["effects"]["primary_correctness"]["by"]["shape"]
    assert layers["retrieval"]["untested_in_stratum"] and layers["retrieval"]["unexposed_factors"] == ["F4"]
    assert not layers["error recovery"]["untested_in_stratum"]


def test_the_panel_reports_what_the_survey_says_a_reader_needs(tmp_path):
    """1.5e, 1.5f, and 1.5g: hint size, composites by role, and both arms' entry fees."""
    campaign = _campaign()
    # The counters the interface and the harness actually record, added to the two arms of one cell.
    for row in campaign["runs"]:
        if row["cell_id"] != ALL_ON:
            continue
        cli = row["transport"] == "cli"
        campaign["factor_exposure"] += [
            {"run_id": row["run_id"], "metric": "rendered_tokens", "value": 1_000},
            {"run_id": row["run_id"], "metric": "f1_off_tokens", "value": 1_000},
            {"run_id": row["run_id"], "metric": "f1_on_tokens", "value": 400},
            {"run_id": row["run_id"], "metric": "f5_hint_tokens", "value": 100},
            {"run_id": row["run_id"], "metric": "f2_navigation_invocations", "value": 1},
            {"run_id": row["run_id"], "metric": "f2_decision_invocations", "value": 1},
            {"run_id": row["run_id"], "metric": "surface_declared_bytes", "value": 8_000},
            {"run_id": row["run_id"], "metric": "surface_declared_tokens", "value": 2_000},
            {"run_id": row["run_id"], "metric": "surface_briefing_bytes", "value": 6_000 if cli else 900},
            {"run_id": row["run_id"], "metric": "surface_briefing_tokens", "value": 1_500 if cli else 220},
        ]
    report = exposure_report(campaign["runs"], campaign["factor_exposure"])
    treated = {(item["cell_id"], item["transport"]): item for item in report["per_cell"]}
    cli, mcp = treated[(ALL_ON, "cli")], treated[(ALL_ON, "mcp")]
    # Tokens are reported beside bytes, and the two ratios differ, which is the point of 3.7.
    assert cli["compaction_ratio_tokens"] == 2.5 and cli["compaction_ratio"] != 2.5
    assert cli["bytes_per_token"] == 4.0
    # A hint block is a large share of a small response, so its own size is on the panel.
    assert cli["hint_bytes_per_hinted_response"] == 100 and cli["hint_tokens_per_hinted_response"] == 25
    assert 0 < cli["hint_share_of_rendered_bytes"] < 1
    # Composites are counted by role rather than pooled.
    assert cli["composite_invocations_by_role"] == {"navigation": 1.0, "aggregation": 0.0, "decision": 1.0}
    # And the two arms' fixed costs sit side by side in both units.
    assert cli["fixed_cost"]["surface_briefing_tokens"] == 1_500
    assert mcp["fixed_cost"]["surface_briefing_tokens"] == 220
    assert cli["fixed_cost"]["surface_declared_tokens"] == mcp["fixed_cost"]["surface_declared_tokens"]
    # The report prints them rather than leaving them in the JSON only (1.5h).
    result = build_results(campaign, tau=30_000, backend="fixed")
    export_report(campaign, tmp_path, tau=30_000, backend="fixed")
    page = (tmp_path / "report.html").read_text()
    assert "Doses against surveyed practice" in page and "briefing tokens" in page
    # Each note's own factor prefix, since the page carries them HTML-escaped.
    assert all(note.split(":")[0] in page for note in result["preregistration"]["surveyed_practice_notes"])


def test_exposure_report_survives_a_campaign_with_no_instrumentation():
    campaign = _campaign()
    report = exposure_report(campaign["runs"], [])
    assert not report["available"] and report["per_stratum"] == []
    assert untested_by_stratum(report) == {}
