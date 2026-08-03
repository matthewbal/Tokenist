"""Run the task solvability gate for every suite over a range of seeds.

The gate proves three things per task: a reference path reaches the checker, a
differently worded but equivalent path also reaches it, and a plausible wrong path
does not.  Replaying only the reference path would let a checker that scores against
its own reference answer pass by construction, which is exactly how the placeholder
checkers of the first Phase 2 draft survived.
"""

import sys

from packages.core.store import connect
from packages.core.tasks import gate_suite
from packages.harness.registry import SUITES, engine_for


def main(seeds: tuple[int, ...] = (0, 1, 7, 20)) -> int:
    failures = 0
    for name, suite in SUITES.items():
        for seed in seeds:
            db = connect(":memory:")
            try:
                suite.generate(db, seed)
                skipped = gate_suite(db, engine_for(suite, seed).apply_op, suite.definitions, seed, suite.surface)
            except AssertionError as error:
                failures += 1
                print(f"FAIL {name} seed {seed}: {error}")
                continue
            finally:
                db.close()
            note = f", skipped {len(skipped)}: {', '.join(skipped)}" if skipped else ""
            print(f"ok   {name} seed {seed}: {len(suite.definitions)} tasks gated{note}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(tuple(int(value) for value in sys.argv[1:]) or (0, 1, 7, 20)))
