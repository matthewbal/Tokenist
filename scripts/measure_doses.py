"""Measure each rendering factor's achieved dose over every reference path.

The doses in `docs/modules/interface-layer.md` are published numbers, so they are computed by a
script anyone can re-run rather than quoted from a session. Three renderings of every response
(1.5a) give the decomposition, the shape split says where compaction can pay at all, and F4's
dose is what the on pole adds beyond the surveyed off pole (1.5b).

    python -m scripts.measure_doses [--seeds 0,7]
"""

from __future__ import annotations

import argparse
import json

from packages.analysis.design_matrix import ALL_OFF, ALL_ON
from packages.core.store import connect
from packages.core.tasks import replay_path
from packages.harness.registry import SUITES, engine_for
from packages.interface.construction import build_interface
from packages.interface.document import interface_document
from packages.interface.rendering import render
from packages.interface.tokens import approx_tokens


def _ratio(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 2) if denominator else None


def measure(seeds=(0, 7)) -> dict:
    report = {"seeds": list(seeds), "per_suite": []}
    for name in sorted(SUITES):
        suite = SUITES[name]
        on_model = build_interface(suite.surface, ALL_ON)
        off_model = build_interface(suite.surface, ALL_OFF)
        operations = {item.name: item for item in (*suite.surface.operations, *suite.surface.composites)}
        totals: dict[str, int] = {}
        f4_on_bytes = f4_off_bytes = f4_errors = 0
        for seed in seeds:
            db = connect(":memory:")
            suite.generate(db, seed)
            apply_op = engine_for(suite, seed).apply_op
            for definition in suite.definitions:
                bindings = definition.bind(db, seed)
                if bindings is None:
                    continue
                clone = connect(":memory:")
                db.backup(clone)
                # Through the shared walk, so a path that follows a cursor is measured on the
                # pages it actually reads rather than on a rejected cursor.
                for call, result in replay_path(clone, apply_op, definition.reference(db, bindings)):
                    if call.operation not in operations:
                        continue
                    operation = operations[call.operation]
                    _, exposure = render(result, operation, on_model, call.arguments)
                    for metric, value in exposure.items():
                        totals[metric] = totals.get(metric, 0) + value
                    if not result.ok:
                        f4_errors += 1
                        f4_on_bytes += exposure["f4_actionable_error_bytes"]
                        f4_off_bytes += render(result, operation, off_model, call.arguments)[1][
                            "f4_actionable_error_bytes"]
                clone.close()
            db.close()
        document_off_text = interface_document(off_model)
        document_on_text = interface_document(build_interface(suite.surface, ALL_ON))
        document_off = len(document_off_text.encode())
        document_on = len(document_on_text.encode())
        report["per_suite"].append({
            "suite": name,
            "responses": totals.get("responses", 0),
            "list_shaped_responses": totals.get("f1_list_responses", 0),
            "f1_verbose_over_off": _ratio(totals.get("f1_verbose_bytes", 0), totals.get("f1_off_bytes", 0)),
            "f1_off_over_on": _ratio(totals.get("f1_off_bytes", 0), totals.get("f1_on_bytes", 0)),
            # 3.7: the same ratio in the unit the claim is about. Bytes understate compaction,
            # because what a tabular encoding removes is punctuation and punctuation is close to
            # one token per character while the words that stay are close to four.
            "f1_off_over_on_tokens": _ratio(totals.get("f1_off_tokens", 0), totals.get("f1_on_tokens", 0)),
            "f1_bytes_per_token_off": _ratio(totals.get("f1_off_bytes", 0), totals.get("f1_off_tokens", 0)),
            "f1_bytes_per_token_on": _ratio(totals.get("f1_on_bytes", 0), totals.get("f1_on_tokens", 0)),
            "f5_hint_bytes_per_hinted_response": _ratio(totals.get("f5_hint_bytes", 0),
                                                        totals.get("f5_hint_responses", 0)),
            "f5_hint_tokens_per_hinted_response": _ratio(totals.get("f5_hint_tokens", 0),
                                                         totals.get("f5_hint_responses", 0)),
            "f5_hint_share_of_rendered_bytes": _ratio(totals.get("f5_hint_bytes", 0),
                                                      totals.get("rendered_bytes", 0)),
            "f1_off_over_on_list": _ratio(totals.get("f1_off_bytes_list", 0), totals.get("f1_on_bytes_list", 0)),
            "f1_off_over_on_single": _ratio(totals.get("f1_off_bytes_single", 0), totals.get("f1_on_bytes_single", 0)),
            "f1_off_bytes_per_response": _ratio(totals.get("f1_off_bytes", 0), totals.get("responses", 0)),
            "f1_on_bytes_per_response": _ratio(totals.get("f1_on_bytes", 0), totals.get("responses", 0)),
            "toon_share": _ratio(totals.get("f1_toon_responses", 0), totals.get("responses", 0)),
            "f4_errors_on_reference_paths": f4_errors,
            "f4_on_bytes_per_error": _ratio(f4_on_bytes, f4_errors),
            "f4_off_bytes_per_error": _ratio(f4_off_bytes, f4_errors),
            "f6_document_bytes_off": document_off,
            "f6_document_bytes_on": document_on,
            "f6_off_over_on": _ratio(document_off, document_on),
            "f6_document_tokens_off": approx_tokens(document_off_text),
            "f6_document_tokens_on": approx_tokens(document_on_text),
            "f6_off_over_on_tokens": _ratio(approx_tokens(document_off_text), approx_tokens(document_on_text)),
        })
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", default="0,7")
    arguments = parser.parse_args()
    seeds = tuple(int(part) for part in arguments.seeds.split(","))
    print(json.dumps(measure(seeds), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
