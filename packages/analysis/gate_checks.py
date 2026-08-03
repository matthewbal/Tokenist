"""Two symmetric campaign checks over per-template pass counts.

A template that no cell can pass and a template that only one cell can pass are the same
defect seen from opposite sides, and neither is visible offline: the solvability gate replays
the reference path, which runs identically in every cell by construction.

- `dead_templates` catches the first. Eight Stage 1 templates failed in every arm and were read
  as headroom for the treated cell to win back.
- `planted_wins` catches the second. A template the untreated cell never wins and the treated cell does
  win contributes its whole weight to the bundle effect without saying anything about the
  interface, because the untreated cell was never able to compete for it.

Both take run dictionaries with `suite`, `task`, `cell`, and `checker_passed`, so a campaign
row and a simulated row are read the same way.
"""

from collections.abc import Iterable, Sequence


def _by_template(runs: Iterable[dict]) -> dict[tuple[str, str], dict[str, list[dict]]]:
    grouped: dict[tuple[str, str], dict[str, list[dict]]] = {}
    for run in runs:
        cells = grouped.setdefault((str(run.get("suite")), str(run.get("task"))), {})
        cells.setdefault(str(run.get("cell")), []).append(run)
    return grouped


def _passed(runs: Sequence[dict]) -> int:
    return sum(1 for run in runs if run.get("checker_passed"))


def dead_templates(runs: Iterable[dict]) -> list[dict]:
    """Templates with no pass anywhere, in template order."""
    found = []
    for (suite, task), cells in sorted(_by_template(runs).items()):
        attempts = [run for group in cells.values() for run in group]
        if attempts and not _passed(attempts):
            found.append({"suite": suite, "task": task, "runs": len(attempts)})
    return found


def planted_wins(runs: Iterable[dict]) -> list[dict]:
    """Templates whose passes are confined to one cell while another cell was tried and never won.

    A template observed in one cell only is not evidence of confinement, so it is skipped:
    the check is about a contrast that exists, not about a cell that was never planned.
    """
    found = []
    for (suite, task), cells in sorted(_by_template(runs).items()):
        if len(cells) < 2:
            continue
        winning = {cell: group for cell, group in cells.items() if _passed(group)}
        if len(winning) != 1:
            continue
        cell, group = next(iter(winning.items()))
        found.append({
            "suite": suite, "task": task, "cell": cell,
            "passed": _passed(group), "runs": len(group),
            "shut_out": sorted((other, len(rows)) for other, rows in cells.items() if other != cell),
        })
    return found
