"""Reading a positive headline (5.1), in the same report that announces it.

The programme had a written rule for reading a null - a wide interval means underpowered, a tight
one sends the question to a reduced per-factor screen - and no rule at all for reading the result
the repaired instrument is now likely to produce. A positive bundle effect can come from the
interface, or from a handful of templates the untreated cell was never able to compete for, and
those two look identical in a pooled risk difference.

So a positive result travels with a decomposition: which templates moved and in which direction,
which of them the untreated cell never won, which no cell won, and what the confirmatory estimate
becomes once those are taken out. The discount rule is pre-registered in the snapshot
(`POSITIVE_READING`), so the exclusion is a rule applied to data rather than a judgement made
after seeing it.
"""

from __future__ import annotations

from .gate_checks import dead_templates, planted_wins
from .paired import clustered_risk_difference, paired_runs


def _identity(suite, task) -> str:
    return f"{suite}.{task}"


def _success(run) -> bool:
    return bool(run.get("success", run.get("checker_passed", False)))


def template_flips(runs) -> list[dict]:
    """Per template, what the pairs did: how many moved to the treated cell and how many away.

    This is the panel a headline is traced through. A bundle effect of +0.10 over ninety
    templates and the same effect carried by nine of them are different findings, and only the
    per-template list tells them apart.
    """
    grouped: dict[tuple, list[tuple[bool, bool]]] = {}
    for cluster, off, on in paired_runs(runs):
        grouped.setdefault(cluster, []).append((_success(off), _success(on)))
    panel = []
    for (suite, task), pairs in sorted(grouped.items()):
        to_on = sum(1 for off, on in pairs if on and not off)
        to_off = sum(1 for off, on in pairs if off and not on)
        panel.append({
            "template": _identity(suite, task), "suite": suite, "task": task,
            "n_pairs": len(pairs),
            "untreated_passes": sum(1 for off, _ in pairs if off),
            "treated_passes": sum(1 for _, on in pairs if on),
            "flips_to_treated": to_on, "flips_to_untreated": to_off,
            "net": (to_on - to_off) / len(pairs) if pairs else 0.0,
            "direction": "treated" if to_on > to_off else "untreated" if to_off > to_on else "none",
        })
    return panel


def discounted_templates(runs, feasibility=None) -> dict:
    """The templates the discount rule takes out of the confirmatory estimate, with the reason.

    Three classes, all of them already named elsewhere rather than invented here: a planted win
    (1.4), a template no cell passed (1.4), and a template the offline audit says the untreated
    arm cannot walk inside the budget (2.3). Each contributes weight to a pooled estimate while
    saying nothing about the interface, so each is reported on its own.
    """
    scored = [{**run, "cell": str(run.get("cell", run.get("cell_id", ""))),
               "checker_passed": _success(run)} for run in runs]
    reasons: dict[str, list[str]] = {}
    for item in planted_wins(scored):
        reasons.setdefault(_identity(item["suite"], item["task"]), []).append(
            f"planted win: passes confined to {item['cell']} (1.4)")
    for item in dead_templates(scored):
        reasons.setdefault(_identity(item["suite"], item["task"]), []).append(
            "dead: no cell passed it (1.4)")
    for template, flags in (feasibility or {}).items():
        over = [flag for flag in flags if str(flag).startswith("over_")]
        if over:
            reasons.setdefault(str(template), []).append(
                f"all-off infeasible under budget: {', '.join(sorted(over))} (2.3)")
    return {template: sorted(items) for template, items in sorted(reasons.items())}


def positive_reading(runs, snapshot: dict, feasibility=None) -> dict:
    """The decomposition panel and the discounted confirmatory estimate (5.1).

    The all-template estimate stays in the report as descriptive rather than being replaced, so
    the discount is visible as a difference between two numbers the reader can see.
    """
    rule = (snapshot.get("positive_reading") or {})
    excluded = discounted_templates(runs, feasibility)
    keyed = [(cluster, _success(off), _success(on)) for cluster, off, on in paired_runs(runs)]
    kept = [item for item in keyed if _identity(*item[0]) not in excluded]
    panel = template_flips(runs)
    return {
        "rule": rule.get("discount_rule"),
        "confirmatory_claim": rule.get("confirmatory_claim"),
        "provenance_caveat": rule.get("provenance_caveat"),
        "template_flips": panel,
        "templates_that_moved": [item["template"] for item in panel if item["direction"] != "none"],
        "discounted_templates": excluded,
        "all_templates": clustered_risk_difference(keyed),
        "confirmatory": clustered_risk_difference(kept),
        "n_templates": len({item["template"] for item in panel}),
        "n_templates_discounted": len(excluded),
        "reading": ("no template was discounted, so the confirmatory estimate is the pooled one"
                    if not excluded else
                    f"{len(excluded)} of {len({item['template'] for item in panel})} templates are "
                    "excluded from the confirmatory estimate by the pre-registered discount rule "
                    "and reported above with their reason"),
    }
