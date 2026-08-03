#!/usr/bin/env python3
"""Prove every template is winnable in the untreated cell before a campaign spends runs.

A template whose honest all-off solution cannot physically complete carries no information
about the treatment contrast: it is a zero in one cell by construction, which is the inverse
of the dead templates the first review found and just as empty.
`inventory.below_threshold` was the example - a count over a seventeen-page stock matrix,
rendered as pretty JSON at 31 kB a page - and nothing in the gate could see it, because the
gate replayed a two-call oracle path.

Two budgets bound "physically complete", and both are declared design parameters rather than
emergent difficulty (2.3):

- **Turns.** The run cap is `MAX_TURNS`, and a solvable task may spend `BUDGET_FRACTION` of it,
  because an agent has to discover its path as well as walk it. The gate already fails a path
  over that ceiling; this script reports how close each one sits, because a path at 90 percent
  of the ceiling leaves no room to be wrong once.
- **Context.** Every tool result stays in the transcript and is re-sent on every later turn, so
  the reads alone are a floor on context pressure. F1-off is the expensive pole, so that is the
  rendering measured. A path whose raw reads exceed `CONTEXT_SHARE` of the window is flagged:
  not impossible, but a template whose all-off arm is mostly a context-management exercise.

    python -m scripts.check_feasibility [--seeds 0,7] [--json]
"""

from __future__ import annotations

import argparse
import json
import sys

from packages.analysis.design_matrix import ALL_OFF
from packages.core.store import connect
from packages.core.tasks import BUDGET_FRACTION, MAX_TURNS, replay_path
from packages.harness.registry import SUITES, engine_for
from packages.interface.construction import build_interface
from packages.interface.rendering import render

# Haiku's window, and the share of it the untreated reads of one task may occupy. A quarter
# leaves the briefing, the prompt, the model's own reasoning, and the retries the rest.
CONTEXT_WINDOW_TOKENS = 200_000
CONTEXT_SHARE = 0.25
# Bytes per token for JSON-shaped English. Deliberately coarse: this is a screening threshold,
# and the campaign records the real figure per run as `context_tokens`.
BYTES_PER_TOKEN = 4
# How much of the solvable-path ceiling a template may use before it is worth a second look.
TURN_SHARE = 0.75

CEILING_CALLS = max(1, int(MAX_TURNS * BUDGET_FRACTION))
TOKEN_CEILING = int(CONTEXT_WINDOW_TOKENS * CONTEXT_SHARE)


def measure(seeds=(0, 7)) -> dict:
    """Per template, the honest all-off path length and the bytes its reads render to."""
    rows = []
    for name in sorted(SUITES):
        suite = SUITES[name]
        model = build_interface(suite.surface, ALL_OFF)
        operations = {item.name: item for item in (*suite.surface.operations, *suite.surface.composites)}
        for seed in seeds:
            db = connect(":memory:")
            suite.generate(db, seed)
            apply_op = engine_for(suite, seed).apply_op
            for definition in suite.definitions:
                bindings = definition.bind(db, seed)
                if bindings is None:
                    continue
                path = tuple(definition.reference(db, bindings))
                clone = connect(":memory:")
                db.backup(clone)
                read_bytes = 0
                for call, result in replay_path(clone, apply_op, path):
                    if call.operation in operations:
                        read_bytes += len(render(result, operations[call.operation], model, call.arguments)[0])
                clone.close()
                tokens = read_bytes // BYTES_PER_TOKEN
                rows.append({
                    "suite": name, "seed": seed, "template": definition.template.id,
                    "shape": definition.template.shape.value, "calls": len(path),
                    "turn_use": round(len(path) / CEILING_CALLS, 2),
                    "off_read_bytes": read_bytes, "off_read_tokens": tokens,
                    "context_use": round(tokens / TOKEN_CEILING, 2),
                    "flags": [flag for flag, tripped in (
                        ("over_turn_ceiling", len(path) > CEILING_CALLS),
                        ("near_turn_ceiling", len(path) > CEILING_CALLS * TURN_SHARE),
                        ("over_context_share", tokens > TOKEN_CEILING),
                    ) if tripped],
                })
            db.close()
    # A budget a template *exceeds* is a defect: that template cannot be won in the untreated
    # cell, so it measures the budget rather than the interface. A budget it merely approaches is
    # a warning that travels with the campaign, because a long batch task is long by definition.
    failures = [row for row in rows if any(flag.startswith("over_") for flag in row["flags"])]
    warnings = [row for row in rows if any(flag.startswith("near_") for flag in row["flags"])]
    return {
        "seeds": list(seeds), "per_template": rows, "failures": failures, "warnings": warnings,
        "budget": {"max_turns": MAX_TURNS, "budget_fraction": BUDGET_FRACTION,
                   "solvable_path_ceiling_calls": CEILING_CALLS, "turn_share_warning": TURN_SHARE,
                   "context_window_tokens": CONTEXT_WINDOW_TOKENS, "context_share": CONTEXT_SHARE,
                   "context_ceiling_tokens": TOKEN_CEILING, "bytes_per_token": BYTES_PER_TOKEN,
                   "rendering": "all factors off, which is the expensive pole"},
        "worst": {
            "calls": max(rows, key=lambda row: row["calls"]),
            "context": max(rows, key=lambda row: row["off_read_tokens"]),
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", default="0,7")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--top", type=int, default=8, help="how many heaviest templates to print")
    args = parser.parse_args(argv)
    report = measure(tuple(int(value) for value in args.seeds.split(",")))
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 1 if report["failures"] else 0
    budget = report["budget"]
    print(f"all-off feasibility over seeds {report['seeds']}: "
          f"{budget['solvable_path_ceiling_calls']} calls and {budget['context_ceiling_tokens']} tokens per task")
    heaviest = sorted(report["per_template"], key=lambda row: row["off_read_tokens"], reverse=True)
    for row in heaviest[:args.top]:
        print(f"  {row['template']:34s} seed {row['seed']:2d} {row['calls']:3d} calls "
              f"({row['turn_use']:.0%} of ceiling) {row['off_read_tokens']:6d} tokens "
              f"({row['context_use']:.0%} of share) {','.join(row['flags'])}")
    for row in report["warnings"]:
        print(f"warn {row['template']} seed {row['seed']}: {','.join(row['flags'])}")
    for row in report["failures"]:
        print(f"FAIL {row['template']} seed {row['seed']}: {','.join(row['flags'])}")
    print(f"{len(report['per_template'])} template instances measured, "
          f"{len(report['failures'])} over a budget, {len(report['warnings'])} near one")
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
