"""The cost unit, declared and computed rather than implied by a column name.

D10: the token curve weighs every context class equally while the price list weighs a cache
read at a tenth of fresh input, and this workload is cache-read dominated, so "tokens" and
"money" are not proportional. Publishing one number labelled cost hides which was meant.

Primary is rate-weighted context tokens: the same context classes, each multiplied by its
price relative to fresh input, so the unit is "fresh-input-token equivalents" and moves the
way a bill moves. The unweighted count stays as the mechanism diagnostic, because
context-window pressure is a real quantity and it is what the compaction factor acts on.
Both are imputed from a committed pricing snapshot, and both are labelled as such.
"""

from __future__ import annotations

import math

from packages.harness.usage import PRICING_SNAPSHOT

from .paired import clustered_mean, paired_runs

CLASSES = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def weights(model: str = "haiku") -> dict[str, float]:
    """Each context class priced against fresh input, from the committed snapshot."""
    prices = next((value for name, value in PRICING_SNAPSHOT["models"].items() if name in model.lower()),
                  PRICING_SNAPSHOT["models"]["haiku"])
    base = prices["input"]
    return {"input_tokens": 1.0,
            "cache_creation_input_tokens": prices["cache_creation"] / base,
            "cache_read_input_tokens": prices["cache_read"] / base}


def rate_weighted_context_tokens(run, model: str | None = None) -> float | None:
    """One run's context in fresh-input-token equivalents, or None when usage never parsed."""
    scale = weights(model or str(run.get("model", "haiku")))
    parts = [(key, run.get(key)) for key in CLASSES]
    if all(value is None for _, value in parts):
        return None
    return sum(scale[key] * float(value or 0) for key, value in parts)


def _restricted(run, tau: float) -> float | None:
    """One run's rate-weighted context, restricted at tau.

    The pre-registered censoring rule applies to cost the same way in both arms: a run that
    spent past the horizon is counted at the horizon, and a failure is counted at what it
    actually spent rather than dropped, because dropping failures is the informative censoring
    that flatters whichever cell gives up on the hard tasks (D3).
    """
    value = rate_weighted_context_tokens(run)
    return None if value is None else min(float(value), float(tau))


def paired_cost(runs, tau: float) -> dict:
    """The cost primary on a two-cell stage: paired, clustered on template, in both forms (C5).

    Cost had only two estimators: a restricted mean per cell, which is not a contrast, and a
    log model conditioned on success, which the analysis itself demoted. This is the contrast,
    computed on the same pairs the correctness primary uses, so a run counted by one is counted
    by the other. The difference is in fresh-input-token equivalents and the log ratio is
    unitless; both are reported because a fixed overhead and a proportional saving are
    different claims.
    """
    differences, ratios, used = [], [], 0
    for cluster, off, on in paired_runs(runs):
        off_value, on_value = _restricted(off, tau), _restricted(on, tau)
        if off_value is None or on_value is None:
            continue
        used += 1
        differences.append((cluster, on_value - off_value))
        if off_value > 0 and on_value > 0:
            ratios.append((cluster, math.log(on_value / off_value)))
    difference = clustered_mean(differences)
    ratio = clustered_mean(ratios)
    return {"unit": "rate_weighted_context_tokens", "tau": float(tau),
            "n_pairs_with_usage": used,
            "difference": difference,
            "log_ratio": {**ratio,
                          "ratio": math.exp(ratio["estimate"]) if ratio["estimate"] is not None else None,
                          "ratio_ci95": [math.exp(value) for value in ratio["ci95"]]
                          if ratio["ci95"][0] is not None else [None, None]},
            "censoring_rule": "each run restricted at tau; failures enter at what they spent, "
                              "not dropped and not imputed to the horizon",
            "role": "primary cost estimator on two-cell stages; the per-cell restricted mean is "
                    "the same quantity without a contrast, and the success-conditioned log model "
                    "is descriptive"}


def cost_units(runs, model: str = "haiku") -> dict:
    """Both units, per cell and pooled, with the snapshot they were imputed from."""
    scale = weights(model)
    cells: dict[str, list] = {}
    for run in runs:
        cells.setdefault(str(run.get("cell", run.get("cell_id", "unknown"))), []).append(run)

    def panel(rows):
        weighted = [value for value in (rate_weighted_context_tokens(row) for row in rows) if value is not None]
        unweighted = [float(row["context_tokens"]) for row in rows if row.get("context_tokens") is not None]
        return {"n": len(rows), "n_with_usage": len(weighted),
                "rate_weighted_context_tokens_mean": sum(weighted) / len(weighted) if weighted else None,
                "context_tokens_mean": sum(unweighted) / len(unweighted) if unweighted else None}

    return {"primary_unit": "rate_weighted_context_tokens",
            "mechanism_unit": "context_tokens",
            "weights": scale, "pricing_snapshot": PRICING_SNAPSHOT["verified_at"],
            "imputed": True,
            "rule": "no table header may use the bare word cost; every cost figure carries its unit",
            "pooled": panel(runs),
            "per_cell": [{"cell_id": cell, **panel(rows)} for cell, rows in sorted(cells.items())]}
