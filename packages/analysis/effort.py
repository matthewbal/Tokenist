"""What a task cost in work rather than in tokens: model-side tool calls.

The count was recorded from the first campaign and was never a declared endpoint, so a bundle
that halved the calls could only have been reported as an observation someone happened to
notice.  It is declared now, before the campaign, because a measure chosen after the data is a
measure chosen for its number.

Assistant turns were declared alongside it on 2026-07-31 and withdrawn the same day, before
any run was planned against the snapshot.  The calibration probe showed why: Claude Code's
`num_turns` counts tool round-trips, so `turns == tool_calls + 1` held on all 359 runs of it.
Two endpoints where the data carries one measure would have entered the primary family twice
and spent alpha on a copy.  The turn cap went with it: `--max-turns` does not bound
`num_turns` either, so a censoring flag read off that comparison would have marked long runs
as bounded ones and missed any run that genuinely hit the cap.

The estimator is the paired one the correctness and cost primaries already use: the same
template, seed, transport, and repeat in both cells, clustered on template.
"""

from __future__ import annotations

import math

from .paired import clustered_mean, paired_runs

MEASURES = ("tool_calls",)


def _value(run, measure: str) -> float | None:
    value = run.get(measure)
    return None if value is None else float(value)


def _panel(runs, measure: str) -> dict:
    """One measure's paired contrast, in both the additive and the proportional form."""
    differences, ratios, used = [], [], 0
    for cluster, off, on in paired_runs(runs):
        off_value, on_value = _value(off, measure), _value(on, measure)
        if off_value is None or on_value is None:
            continue
        used += 1
        differences.append((cluster, on_value - off_value))
        # A ratio needs both sides positive. A pair where either side did no work at all is a
        # real observation for the difference and undefined for the ratio, so it is dropped
        # from one and kept in the other rather than dropped from both.
        if off_value > 0 and on_value > 0:
            ratios.append((cluster, math.log(on_value / off_value)))
    difference = clustered_mean(differences)
    ratio = clustered_mean(ratios)
    return {"measure": measure, "n_pairs": used, "n_pairs_with_ratio": len(ratios),
            "difference": difference,
            "log_ratio": {**ratio,
                          "ratio": math.exp(ratio["estimate"]) if ratio["estimate"] is not None else None,
                          "ratio_ci95": [math.exp(value) for value in ratio["ci95"]]
                          if ratio["ci95"][0] is not None else [None, None]}}


def _cell_means(runs, measure: str) -> list[dict]:
    cells: dict[str, list[float]] = {}
    for run in runs:
        value = _value(run, measure)
        if value is not None:
            cells.setdefault(str(run.get("cell", run.get("cell_id", "unknown"))), []).append(value)
    return [{"cell_id": cell, "n": len(values), "mean": sum(values) / len(values)}
            for cell, values in sorted(cells.items())]


def paired_effort(runs) -> dict:
    """Model-side tool calls, paired on the shared template and per cell.

    Deliberately not pooled with the token cost into one "effort" score.  A bundle that trades
    more calls for a smaller context and a bundle that reduces both are different findings, and
    a composite index would report them as the same number.
    """
    measures = [_panel(runs, measure) for measure in MEASURES]
    # Nothing pairable means nothing to report, and an empty block is what makes the coverage
    # rule call this endpoint omitted. A block full of zeroes would read as a measured null.
    if not any(panel["n_pairs"] for panel in measures):
        return {}
    return {"unit": "calls per run",
            "measures": measures,
            "per_cell": {measure: _cell_means(runs, measure) for measure in MEASURES},
            "role": "secondary; the interface's effect on work done, beside its effect on "
                    "tokens spent, and never combined with it into one index"}
