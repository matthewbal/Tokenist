"""Per-shape difficulty calibration, and the power section it feeds.

Stage 1 sized itself on one assumed baseline and reported five per-shape nulls without saying
what any of them could have detected.  Half the corpus turned out to sit at ceiling, where no
treatment can show a gain, and the rest of the per-shape leads were three-run artifacts.

So the next data stage is sized from measured baselines: a calibration probe runs every
template in the two extreme cells, and this module turns its runs into a per-shape baseline, a
minimum detectable effect, and a verdict on whether the shape is in a band where an effect
could be seen at all.  `power_section` is what the pre-registration must carry before a data
stage may be planned (`verify_preregistration`).
"""

from __future__ import annotations

import math
from statistics import NormalDist

# The band a shape has to sit in for an interface effect to be visible at all: below it a shape
# is at floor and measures the model, above it the shape is at ceiling and no interface can add
# what is not left to add.
TARGET_BAND = (0.35, 0.75)

# The probe decides two different things and they need different amounts of evidence.
# A per-shape baseline pools six templates, so the current design measures it well. A
# per-template disposition is a call about one template from that template's own runs, and at
# the probe's four untreated runs it is barely better than a coin: a template whose true pass
# rate is 0.8 passes all four 41 percent of the time and is then called ceiling and dropped.
CEILING_RATE = 0.9
MIN_OFF_RUNS_PER_TEMPLATE = 8
# The rates the two rules mistake, computed rather than asserted. Both are the same binomial:
# the ceiling rule fires when every untreated run passes, and the floor rule when none does.
_CEILING_TRAP_RATE = 0.8
_FLOOR_TRAP_RATE = 0.2


def disposition_rule(off_runs_per_template: int) -> dict:
    """The per-template disposition rule and what it gets wrong at this many untreated runs.

    Pre-registering the rule without its operating characteristics is what let Stage 1's
    per-template readings look like measurements, so the error rates travel with the rule and
    the report says which of the two regimes it is entitled to use.
    """
    n = max(0, int(off_runs_per_template))
    ceiling_error = _CEILING_TRAP_RATE ** n if n else 1.0
    floor_error = (1 - _FLOOR_TRAP_RATE) ** n if n else 1.0
    return {
        "off_runs_per_template": n,
        "ceiling_rule": f"untreated pass rate above {CEILING_RATE} is called ceiling",
        "floor_rule": "untreated pass rate of exactly 0 is called not winnable there",
        "minimum_off_runs_for_a_per_template_call": MIN_OFF_RUNS_PER_TEMPLATE,
        "regime": ("per template" if n >= MIN_OFF_RUNS_PER_TEMPLATE else "shape level"),
        # Both are the probability of calling a template that has real headroom something else.
        "calls_a_true_0.8_template_ceiling": ceiling_error,
        "calls_a_true_0.2_template_unwinnable": floor_error,
        "note": ("a per-template disposition is confirmatory at this size"
                 if n >= MIN_OFF_RUNS_PER_TEMPLATE else
                 f"at {n} untreated runs per template a per-template disposition is provisional: "
                 f"{ceiling_error:.0%} of true-0.8 templates would be called ceiling and "
                 f"{floor_error:.0%} of true-0.2 templates unwinnable, so the screen's subset is "
                 "chosen by shape verdict plus the offline feasibility flags, not by per-template rates"),
    }


def _success(run) -> bool:
    return bool(run.get("success", run.get("checker_passed")))


def _bundle_off(run) -> bool:
    return str(run.get("cell", run.get("cell_id", ""))) == "F000000"


def minimum_detectable_effect(baseline: float, pairs: int, alpha: float = 0.05, power: float = 0.8) -> float | None:
    """The smallest risk difference a paired contrast of this size could find.

    Paired because every task is run in both cells on the same seed, and the pairing is the
    whole reason this design is worth running at these sample sizes.  Reported next to every
    per-shape estimate so a null is never read as an absence of effect.
    """
    if pairs < 2:
        return None
    normal = NormalDist()
    critical = normal.inv_cdf(1 - alpha / 2) + normal.inv_cdf(power)
    # Discordance is bounded by 2p(1-p) under independence of the two arms' errors, which is
    # the conservative direction: it overstates the detectable effect rather than flattering it.
    variance = max(2 * baseline * (1 - baseline), 1e-6)
    return critical * math.sqrt(variance / pairs)


def _verdict(baseline: float) -> str:
    if baseline > TARGET_BAND[1]:
        return "at ceiling: report as such, no interface effect is reachable here"
    if baseline < TARGET_BAND[0]:
        return "at floor: triage the templates before pooling this shape"
    return "in band"


def calibration_report(runs, alpha: float = 0.05, power: float = 0.8, feasibility=None) -> dict:
    """Per shape and per template: measured baseline, contrast size, and detectability.

    `feasibility` is the offline audit from `scripts.check_feasibility`, keyed by template id.
    It is what separates the two reasons a template can sit at zero in the untreated cell: a
    task nobody can win there is a planted win for the treated cell and has to be redesigned,
    while a task that is merely hard is the headroom the screen exists to measure. Reading the
    first as the second is the planted-win defect, and it is why this column travels with the report.
    """
    shapes: dict[str, list] = {}
    templates: dict[tuple[str, str], list] = {}
    for run in runs:
        shapes.setdefault(str(run.get("shape", "unknown")), []).append(run)
        templates.setdefault((str(run.get("suite")), str(run.get("task"))), []).append(run)
    per_shape = []
    for shape, group in sorted(shapes.items()):
        off = [run for run in group if _bundle_off(run)]
        on = [run for run in group if not _bundle_off(run)]
        baseline = sum(map(_success, off)) / len(off) if off else 0.0
        pairs = min(len(off), len(on))
        per_shape.append({
            "shape": shape, "n_runs": len(group), "n_bundle_off": len(off), "n_bundle_on": len(on),
            "bundle_off_pass_rate": baseline,
            "bundle_on_pass_rate": (sum(map(_success, on)) / len(on)) if on else None,
            "paired_observations": pairs,
            "minimum_detectable_risk_difference": minimum_detectable_effect(baseline, pairs, alpha, power),
            "in_target_band": TARGET_BAND[0] <= baseline <= TARGET_BAND[1],
            "verdict": _verdict(baseline),
        })
    audit = dict(feasibility or {})
    per_template = []
    for (suite, task), group in sorted(templates.items()):
        off = [run for run in group if _bundle_off(run)]
        rate = sum(map(_success, off)) / len(off) if off else 0.0
        flags = list(audit.get(task) or audit.get(f"{suite}.{task}") or ())
        # The audit splits the two ways a template can be flagged at a zero baseline. A path that
        # *exceeds* the budget cannot be walked in the untreated cell at all, so the template
        # measures the budget and has to be redesigned rather than banked as headroom; a path
        # that merely approaches it is a hard task, and hard is what the screen is looking for.
        over_budget = [flag for flag in flags if flag.startswith("over_")]
        per_template.append({"suite": suite, "task": task, "shape": str(group[0].get("shape", "unknown")),
                             "n_bundle_off": len(off), "bundle_off_pass_rate": rate,
                             "feasibility_flags": flags,
                             # A disposition read off fewer untreated runs than the rule
                             # needs is provisional, and says so beside itself rather than being
                             # spent as though it were measured.
                             "provisional": len(off) < MIN_OFF_RUNS_PER_TEMPLATE,
                             "disposition": "harden or accept as ceiling" if rate > CEILING_RATE else
                                            "redesign: all-off infeasible under budget"
                                            if rate == 0 and over_budget else
                                            "redesign: not winnable in the untreated cell"
                                            if rate == 0 and flags else
                                            "triage" if rate == 0 else "keep"})
    observed_off = min((item["n_bundle_off"] for item in per_template), default=0)
    rule = disposition_rule(observed_off)
    report = {"alpha": alpha, "power": power, "target_band": list(TARGET_BAND),
              "per_shape": per_shape, "per_template": per_template,
              "disposition_rule": rule,
              "shapes_out_of_band": [item["shape"] for item in per_shape if not item["in_target_band"]],
              "templates_to_triage": [f"{item['suite']}.{item['task']}" for item in per_template
                                      if item["disposition"] != "keep"]}
    report["screen_subset"] = screen_subset(report)
    return report


def screen_subset(report: dict) -> dict:
    """The templates the next stage should run, chosen at the resolution the probe supports.

    Under the per-template regime this is every template the rule says to keep. Under the shape
    regime it is every template of an in-band shape that the offline audit did not flag, because
    at four untreated runs the per-template rates cannot tell a hard template from an unlucky one
    and spending the screen's budget on that distinction would be spending it on noise.
    """
    rule = report.get("disposition_rule") or disposition_rule(0)
    in_band = {item["shape"] for item in report.get("per_shape", ()) if item["in_target_band"]}
    chosen, excluded = [], []
    for item in report.get("per_template", ()):
        identity = f"{item['suite']}.{item['task']}"
        infeasible = any(flag.startswith("over_") for flag in item.get("feasibility_flags", ()))
        if rule["regime"] == "per template":
            reason = None if item["disposition"] == "keep" else item["disposition"]
        elif infeasible:
            reason = "redesign: all-off infeasible under budget"
        elif item["shape"] not in in_band:
            reason = f"shape out of band: {item['shape']}"
        else:
            reason = None
        (chosen if reason is None else excluded).append(identity if reason is None
                                                        else {"template": identity, "reason": reason})
    return {"regime": rule["regime"], "selected_by": (
        "per-template untreated pass rate" if rule["regime"] == "per template"
        else "shape verdict plus the offline feasibility flags"),
        "templates": chosen, "excluded": excluded}


def power_section(report: dict, design: str, runs_per_contrast: int, rationale: str,
                  paired_observations_per_shape: int | None = None) -> dict:
    """The pre-registration's power section, filled from a calibration report.

    The probe measures the baseline; the *planned stage* is what has to carry a detectability
    limit, so the unqualified `minimum_detectable_risk_difference` is computed at the size the
    stage will actually run and the probe's own figure travels beside it under its own name.
    Publishing the probe's limit as the stage's would understate the design by the ratio of
    their pairings, which for the Stage 1 campaign is 0.32 against 0.13.

    `complete` is only true when every shape carries a measured baseline and a detectable
    effect at the planned size, because that is exactly the pairing whose absence let Stage 1
    publish five nulls with no detectability limit beside them.  A caller that does not state
    the planned pairing therefore cannot produce a complete section, rather than quietly
    inheriting the probe's.
    """
    alpha, power = report.get("alpha", 0.05), report.get("power", 0.8)
    per_endpoint = {}
    for item in report.get("per_shape", ()):
        baseline = item["bundle_off_pass_rate"]
        planned = (minimum_detectable_effect(baseline, paired_observations_per_shape, alpha, power)
                   if paired_observations_per_shape else None)
        per_endpoint[item["shape"]] = {
            "baseline": baseline,
            "planned_paired_observations": paired_observations_per_shape,
            "minimum_detectable_risk_difference": planned,
            "probe_paired_observations": item["paired_observations"],
            "probe_minimum_detectable_risk_difference": item["minimum_detectable_risk_difference"],
            "in_target_band": item["in_target_band"], "verdict": item["verdict"]}
    complete = bool(per_endpoint) and all(
        entry["minimum_detectable_risk_difference"] is not None for entry in per_endpoint.values())
    return {"source": "calibration probe", "design": design,
            "runs_per_contrast": runs_per_contrast, "design_rationale": rationale,
            "alpha": report.get("alpha"), "target_power": report.get("power"),
            # The subset selection has error rates, so they are pre-registered with the rule
            # that produces them rather than discovered when a dropped template turns out to have
            # had headroom all along.
            "disposition_rule": dict(report.get("disposition_rule") or disposition_rule(0)),
            "screen_subset": dict(report.get("screen_subset") or {}),
            "per_endpoint": per_endpoint, "complete": complete}
