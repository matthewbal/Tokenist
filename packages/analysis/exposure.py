"""Manipulation checks: what dose of each factor actually reached the model.

Stage 1 reported six nulls without being able to say whether any of the six treatments ever
manifested.  A factor whose artifact never rendered has not been tested and must not be
written up as a null, so every effect estimate is now published next to the exposure of the
factor it belongs to, and a near-zero dose is labelled `untested` rather than left to read as
evidence of absence.

The counters themselves are server-side, recorded by the interface as it renders (invariant 4);
this module only aggregates and judges them.
"""

from __future__ import annotations

# Per factor: the counter that proves the treatment reached the model, and how much of it per
# run counts as a dose a practitioner would recognise. F1 is a ratio rather than a count,
# because compaction's dose is the distance between the two renderings of the same fact.
COUNTED_DOSE = {
    "F2": ("f2_composite_invocations", "composite invocations"),
    "F3": ("f3_summary_responses", "responses carrying a summary"),
    "F4": ("f4_actionable_error_responses", "errors carrying an actionable payload"),
    "F5": ("f5_hint_responses", "responses carrying a hint"),
    "F6": ("f6_help_calls", "help calls"),
}
MINIMUM_PER_RUN = 0.25
MINIMUM_COMPACTION_RATIO = 1.2
# The archetypes the blinded derivation returned (1.5f). A navigation bundle and a page-walk
# aggregator save turns; a decision composite also takes a choice out of the agent's hands, which
# is the part of F2 the provenance work in 1.3 exists to bound.
COMPOSITE_ROLES = ("navigation", "aggregation", "decision")

_FACTOR_FIELD = {"F1": "compaction", "F2": "aggregation", "F3": "summaries",
                 "F4": "actionable_errors", "F5": "hints", "F6": "progressive_disclosure"}


def _on(run, factor):
    return run.get(factor) == 1


def _totals(rows):
    totals: dict[str, int] = {}
    for row in rows:
        totals[row["metric"]] = totals.get(row["metric"], 0) + int(row["value"])
    return totals


def _panel(runs, exposure_by_run):
    """One row of counters per group, plus the derived rates a reader needs."""
    rows = [item for run in runs for item in exposure_by_run.get(str(run.get("run_id")), ())]
    totals = _totals(rows)
    n = max(1, len(runs))
    responses = max(1, totals.get("responses", 0))
    panel = {"n_runs": len(runs), "totals": totals,
             "per_run": {metric: value / n for metric, value in sorted(totals.items())}}
    off, on = totals.get("f1_off_bytes", 0), totals.get("f1_on_bytes", 0)
    panel["compaction_ratio"] = (off / on) if on else None
    # F4's dose is content, not incidence: an error that names the current on-call and one
    # that repeats a static precondition both count as actionable, and only bytes separate them.
    errors = totals.get("f4_actionable_error_responses", 0)
    panel["actionable_error_bytes_per_error"] = (totals.get("f4_actionable_error_bytes", 0) / errors) if errors else 0
    panel["error_rate_per_run"] = totals.get("error_responses", 0) / n
    panel["rendered_bytes_per_response"] = totals.get("rendered_bytes", 0) / responses
    panel["toon_share"] = totals.get("f1_toon_responses", 0) / responses
    # 3.7: the same ratio in the unit the claim is about. Bytes and tokens diverge exactly where
    # compaction operates, so the two are reported together rather than one standing in for both.
    off_tokens, on_tokens = totals.get("f1_off_tokens", 0), totals.get("f1_on_tokens", 0)
    panel["compaction_ratio_tokens"] = (off_tokens / on_tokens) if on_tokens else None
    panel["bytes_per_token"] = (totals.get("rendered_bytes", 0) / totals["rendered_tokens"]
                                if totals.get("rendered_tokens") else None)
    # 1.5e: a hint block is a large share of a small response, and F5-on opposes F1-on on
    # detail-shaped tasks, so the hint's own size is on record beside the response it rode in on.
    hint_responses = totals.get("f5_hint_responses", 0)
    panel["hint_bytes_per_hinted_response"] = (totals.get("f5_hint_bytes", 0) / hint_responses) if hint_responses else 0
    panel["hint_tokens_per_hinted_response"] = (totals.get("f5_hint_tokens", 0) / hint_responses) if hint_responses else 0
    panel["hint_share_of_rendered_bytes"] = (totals.get("f5_hint_bytes", 0) / totals["rendered_bytes"]
                                             if totals.get("rendered_bytes") else None)
    # 1.5f: per role, because the survey attests page-walk aggregators broadly and decision-making
    # composites narrowly, and a pooled invocation count reads as one treatment.
    panel["composite_invocations_by_role"] = {
        role: totals.get(f"f2_{role}_invocations", 0) / n for role in COMPOSITE_ROLES}
    # 1.5g: both arms' entry fees, in both units, so a transport estimate is never read without them.
    panel["fixed_cost"] = {metric: totals.get(metric, 0) / n for metric in
                           ("surface_declared_bytes", "surface_declared_tokens",
                            "surface_briefing_bytes", "surface_briefing_tokens")}
    return panel


def factor_doses(runs, exposure_by_run):
    """Per factor, over whatever set of runs is handed in: the dose and the tested verdict.

    Taking the run set as an argument is what lets the same rule be applied campaign-wide and
    inside one stratum (C4), rather than the campaign-wide judgement standing in for both.
    """
    per_factor = []
    for factor in sorted(_FACTOR_FIELD):
        on_runs = [run for run in runs if _on(run, factor)]
        panel = _panel(on_runs, exposure_by_run) if on_runs else None
        entry = {"factor": factor, "n_runs_on": len(on_runs)}
        if factor == "F1":
            ratio = panel["compaction_ratio"] if panel else None
            entry |= {"dose": "off/on rendered byte ratio", "value": ratio,
                      "minimum": MINIMUM_COMPACTION_RATIO,
                      "untested": not ratio or ratio < MINIMUM_COMPACTION_RATIO}
        else:
            metric, label = COUNTED_DOSE[factor]
            value = panel["per_run"].get(metric, 0.0) if panel else 0.0
            entry |= {"dose": f"{label} per run", "value": value, "minimum": MINIMUM_PER_RUN,
                      "untested": value < MINIMUM_PER_RUN}
        entry["verdict"] = ("untested: report no effect estimate for this factor as a null"
                            if entry["untested"] else "tested")
        per_factor.append(entry)
    return per_factor


# The strata the narrative is actually told in. A campaign-wide dose says nothing about the
# shape whose estimate is being quoted: F4 can fire on every error-recovery run and on none of
# the retrieval runs, and the pooled counter reads as though both were treated.
STRATA = ("shape", "suite")


def stratum_doses(runs, exposure_by_run, strata=STRATA):
    """The same dose judgement inside every level of every stratum the report quotes."""
    out = []
    for key in strata:
        levels: dict[str, list] = {}
        for run in runs:
            value = run.get(key, run.get(f"{key}_id"))
            if value is not None:
                levels.setdefault(str(value), []).append(run)
        for level, group in sorted(levels.items()):
            doses = factor_doses(group, exposure_by_run)
            out.append({"stratum": key, "level": level, "n_runs": len(group),
                        "per_factor": doses,
                        "untested_factors": [item["factor"] for item in doses if item["untested"]]})
    return out


def untested_by_stratum(exposure_report_result):
    """`(stratum, level) -> untested factors`, the lookup the report labels estimates from."""
    if not (exposure_report_result or {}).get("available"):
        return {}
    return {(entry["stratum"], entry["level"]): list(entry["untested_factors"])
            for entry in exposure_report_result.get("per_stratum", ())}


def exposure_report(runs, exposure_rows):
    """Per cell, per transport, per factor, and per stratum: the dose and whether it was tested."""
    by_run: dict[str, list] = {}
    for row in exposure_rows:
        by_run.setdefault(str(row.get("run_id")), []).append(row)
    if not by_run:
        return {"available": False, "note": "campaign predates factor exposure instrumentation",
                "per_cell": [], "per_factor": [], "per_stratum": []}
    cells: dict[tuple[str, str], list] = {}
    for run in runs:
        cells.setdefault((str(run.get("cell_id", run.get("cell"))), str(run.get("transport"))), []).append(run)
    per_cell = [{"cell_id": cell, "transport": transport, **_panel(group, by_run)}
                for (cell, transport), group in sorted(cells.items())]
    per_factor = factor_doses(runs, by_run)
    per_stratum = stratum_doses(runs, by_run)
    return {"available": True, "per_cell": per_cell, "per_factor": per_factor,
            "per_stratum": per_stratum,
            "untested_factors": [item["factor"] for item in per_factor if item["untested"]],
            "stratum_rule": "a stratum estimate quoted as confirmatory or steering is held to the "
                            "dose measured inside that stratum, not to the campaign-wide dose",
            "untested_strata": [{"stratum": entry["stratum"], "level": entry["level"],
                                 "untested_factors": entry["untested_factors"]}
                                for entry in per_stratum if entry["untested_factors"]]}


def composition_report(runs, exposure_rows):
    """Per transport arm, how often the model composed a pipeline (the CLI arm's whole trade).

    Reported beside every transport estimate, because a composition rate quoted from another
    campaign says nothing about the effects being discussed.
    """
    by_run: dict[str, list] = {}
    for row in exposure_rows:
        by_run.setdefault(str(row.get("run_id")), []).append(row)
    arms: dict[str, list] = {}
    for run in runs:
        arms.setdefault(str(run.get("transport")), []).append(run)
    report = []
    for transport, group in sorted(arms.items()):
        totals = _totals([item for run in group for item in by_run.get(str(run.get("run_id")), ())])
        calls = totals.get("bash_calls", 0)
        report.append({"transport": transport, "n_runs": len(group), "bash_calls": calls,
                       "composed_calls": totals.get("composed_calls", 0),
                       "piped_calls": totals.get("piped_calls", 0),
                       "chained_calls": totals.get("chained_calls", 0),
                       "fanout_calls": totals.get("fanout_calls", 0),
                       "composition_rate": (totals.get("composed_calls", 0) / calls) if calls else None})
    return report
