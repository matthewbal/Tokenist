"""Exact paired inference on the bundle contrast, pooled and per shape.

D2: the primary correctness analysis was a linear-probability mixed model on binary outcomes
with a random intercept per task, fitted at sample sizes where the variance component sits on
its boundary. It produced a zero-width interval on the retrieval stratum and reported it as a
clean row. The design is paired by construction - the same task on the same seed is run in
both cells - so the primary analysis is the exact test for that design, and the model becomes
supporting evidence with its convergence state attached.
"""

from __future__ import annotations

import math
import random

from scipy import stats

ALL_OFF = "F000000"
ALL_ON = "F111111"


def _success(run) -> bool:
    return bool(run.get("success", run.get("checker_passed", False)))


def _cell(run) -> str:
    return str(run.get("cell", run.get("cell_id", "")))


def _pair_key(run) -> tuple:
    # Everything the two arms hold constant. Repeat is part of the key so a second repeat pairs
    # with its own counterpart rather than being matched arbitrarily against the first.
    return (str(run.get("suite", run.get("suite_id", ""))), run.get("seed", 0),
            str(run.get("task", run.get("task_id", ""))), str(run.get("transport", "")),
            run.get("repeat", 0))


def _binomial_tail(k: int, n: int) -> float:
    return sum(math.comb(n, index) for index in range(0, k + 1)) / (2 ** n) if n else 1.0


def exact_mcnemar(discordant_off: int, discordant_on: int) -> float:
    """Two-sided exact binomial p over the discordant pairs, which is McNemar's exact test."""
    n = discordant_off + discordant_on
    if n == 0:
        return 1.0
    return min(1.0, 2 * _binomial_tail(min(discordant_off, discordant_on), n))


def paired_risk_difference(pairs) -> dict:
    """On minus off, with the CI that respects the pairing.

    The interval is the standard paired one: its width comes from the discordant pairs alone,
    which is why a design with few discordances honestly reports a wide interval instead of a
    tight one borrowed from the concordant pairs.
    """
    n = len(pairs)
    if not n:
        return {"n_pairs": 0, "risk_difference": None, "ci95": [None, None],
                "p_value": None, "discordant_off_only": 0, "discordant_on_only": 0}
    off_only = sum(1 for off, on in pairs if off and not on)
    on_only = sum(1 for off, on in pairs if on and not off)
    difference = (on_only - off_only) / n
    variance = (off_only + on_only - (on_only - off_only) ** 2 / n) / n ** 2
    half = 1.96 * math.sqrt(max(variance, 0.0))
    return {"n_pairs": n, "risk_difference": difference,
            "ci95": [max(-1.0, difference - half), min(1.0, difference + half)],
            "p_value": exact_mcnemar(off_only, on_only),
            "discordant_off_only": off_only, "discordant_on_only": on_only,
            "bundle_off_pass_rate": sum(off for off, _ in pairs) / n,
            "bundle_on_pass_rate": sum(on for _, on in pairs) / n}


def _cluster_key(run) -> tuple:
    """The template, which is what repeats, seeds, and transports are re-runs of."""
    return (str(run.get("suite", run.get("suite_id", ""))), str(run.get("task", run.get("task_id", ""))))


def paired_runs(runs):
    """Every complete off/on pair, as (template, off run, on run).

    One place decides what a pair is, so the correctness primary and the cost primary are
    paired identically and a run counted by one is counted by the other.
    """
    by_key: dict[tuple, dict[str, dict]] = {}
    clusters: dict[tuple, tuple] = {}
    for run in runs:
        cell = _cell(run)
        if cell in (ALL_OFF, ALL_ON):
            key = _pair_key(run)
            by_key.setdefault(key, {})[cell] = run
            clusters[key] = _cluster_key(run)
    return [(clusters[key], entry[ALL_OFF], entry[ALL_ON]) for key, entry in by_key.items()
            if ALL_OFF in entry and ALL_ON in entry]


def _pairs(runs, keyed=False):
    triples = [(cluster, _success(off), _success(on)) for cluster, off, on in paired_runs(runs)]
    return triples if keyed else [(off, on) for _, off, on in triples]


# Enumerating every sign assignment is exact, and 2^18 is a fifth of a second. Above that the
# permutation is sampled, from a fixed seed, because an analysis that moves between two runs of
# the same report is not an analysis.
_EXACT_CLUSTER_LIMIT = 18
_PERMUTATION_DRAWS = 20_000
_PERMUTATION_SEED = 20260730


def _sign_flip_p(totals: list[int], observed: float) -> tuple[float, str]:
    """Two-sided p for the cluster totals under sign flips of whole clusters.

    Randomisation happened within a pair, but the pairs of one template are not independent, so
    the exchangeable unit is the template: flipping a cluster's sign flips every pair in it
    together. With a within-template correlation of 1 this is exactly the right amount of
    evidence, where treating each pair as its own unit inflates it by the cluster size.
    """
    live = [total for total in totals if total]
    if not live:
        return 1.0, "cluster sign-flip permutation (no discordant template)"
    target = abs(observed) - 1e-12
    if len(live) <= _EXACT_CLUSTER_LIMIT:
        hits = total_count = 0
        for mask in range(1 << len(live)):
            statistic = sum(value if mask >> index & 1 else -value for index, value in enumerate(live))
            hits += abs(statistic) >= target
            total_count += 1
        return hits / total_count, "cluster sign-flip permutation (exact)"
    rng = random.Random(_PERMUTATION_SEED)
    hits = 0
    for _ in range(_PERMUTATION_DRAWS):
        statistic = sum(value if rng.random() < 0.5 else -value for value in live)
        hits += abs(statistic) >= target
    # The plus-one keeps the p-value from ever being reported as an impossible zero.
    return (hits + 1) / (_PERMUTATION_DRAWS + 1), f"cluster sign-flip permutation ({_PERMUTATION_DRAWS} draws)"


def _t_quantile_95(degrees: int) -> float:
    """Two-sided 95 percent Student t quantile, which matters when clusters are few."""
    if degrees < 1:
        return float("inf")
    return float(stats.t.ppf(0.975, degrees))


def clustered_mean(keyed_values) -> dict:
    """The mean of a per-pair quantity, with a cluster-robust interval and a permutation p (C1).

    Pairs of the same template across seeds, repeats, and transports are re-measurements of one
    task, not independent trials. Counting them as independent is what makes the run-level test
    reject a true null in a third of simulated campaigns once the within-template correlation is
    high, which is the correlation a corpus of ceiling and dead templates actually has.
    """
    if not keyed_values:
        return {"n_pairs": 0, "n_clusters": 0, "estimate": None, "ci95": [None, None],
                "p_value": None, "p_value_method": None, "zero_width_interval": False}
    n = len(keyed_values)
    grouped: dict[tuple, list[float]] = {}
    for cluster, value in keyed_values:
        grouped.setdefault(cluster, []).append(float(value))
    estimate = sum(sum(values) for values in grouped.values()) / n
    groups = len(grouped)
    residuals = [sum(values) - len(values) * estimate for values in grouped.values()]
    correction = groups / (groups - 1) if groups > 1 else 1.0
    variance = correction * sum(residual ** 2 for residual in residuals) / n ** 2
    half = _t_quantile_95(groups - 1) * math.sqrt(max(variance, 0.0))
    totals = [sum(values) for values in grouped.values()]
    p_value, method = _sign_flip_p(totals, sum(totals))
    return {"n_pairs": n, "n_clusters": groups, "estimate": estimate,
            "ci95": [estimate - half, estimate + half],
            # Every template moving by the same amount leaves no between-template variance and
            # therefore no width. That is a real reading of the data, but it is the shape D2
            # caught the mixed model publishing as a clean row, so it is labelled rather than
            # printed bare: the permutation p is what carries the uncertainty in that case.
            "zero_width_interval": half == 0.0,
            "p_value": p_value, "p_value_method": method}


def clustered_risk_difference(keyed_pairs) -> dict:
    """The cluster-honest correctness primary: same point estimate, honest width, honest p."""
    values = [(cluster, int(on) - int(off)) for cluster, off, on in keyed_pairs]
    base = clustered_mean(values)
    if not values:
        return {**base, "risk_difference": None, "clusters_favouring_on": 0,
                "clusters_favouring_off": 0, "clusters_tied": 0}
    signed: dict[tuple, int] = {}
    for cluster, value in values:
        signed[cluster] = signed.get(cluster, 0) + value
    totals = list(signed.values())
    return {**base, "risk_difference": base["estimate"],
            "ci95": [max(-1.0, base["ci95"][0]), min(1.0, base["ci95"][1])],
            "clusters_favouring_on": sum(1 for total in totals if total > 0),
            "clusters_favouring_off": sum(1 for total in totals if total < 0),
            "clusters_tied": sum(1 for total in totals if total == 0),
            "template_exact_p": exact_mcnemar(sum(1 for total in totals if total < 0),
                                              sum(1 for total in totals if total > 0))}


def paired_correctness(runs, strata=("shape", "suite", "transport")) -> dict:
    """The primary correctness estimate for a two-cell stage, pooled and inside each stratum.

    `primary` is the cluster-honest estimate and is what a confirmatory claim rests on.
    `pooled` is the run-level exact test, kept beside it as description: it is the same point
    estimate with an interval that assumes independence the design does not have (C1).
    """
    pooled = paired_risk_difference(_pairs(runs))
    primary = clustered_risk_difference(_pairs(runs, keyed=True))
    layers = {}
    for key in strata:
        levels: dict[str, list] = {}
        for run in runs:
            value = run.get(key)
            if value is not None:
                levels.setdefault(str(value), []).append(run)
        layers[key] = {level: {**paired_risk_difference(_pairs(group)),
                               "primary": clustered_risk_difference(_pairs(group, keyed=True))}
                       for level, group in sorted(levels.items())}
    unpaired = len([run for run in runs if _cell(run) in (ALL_OFF, ALL_ON)]) - 2 * pooled["n_pairs"]
    return {"estimator": "cluster-robust paired risk difference, clustered on template, with a "
                         "cluster sign-flip permutation p-value",
            "contrast": "all-on minus all-off", "primary": primary, "pooled": pooled, "by": layers,
            "unpaired_runs": max(0, unpaired),
            "pooled_role": "descriptive: run-level McNemar, which treats repeats, seeds, and "
                           "transports of one template as independent",
            "note": "primary for correctness on two-cell stages; the mixed model is supporting "
                    "evidence and carries its convergence state"}
