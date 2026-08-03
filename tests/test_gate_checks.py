"""The two campaign-only template checks: nothing passes it, or only one cell can."""

from packages.analysis.design_matrix import ALL_OFF, ALL_ON
from packages.analysis.gate_checks import dead_templates, planted_wins


def _runs(task, off_passes, on_passes, attempts=4):
    rows = []
    for cell, passes in ((ALL_OFF.cell_id, off_passes), (ALL_ON.cell_id, on_passes)):
        for index in range(attempts):
            rows.append({"suite": "inventory_ops", "task": task, "cell": cell,
                         "checker_passed": 1 if index < passes else 0})
    return rows


def test_a_template_no_cell_can_pass_is_reported_dead():
    rows = _runs("broken", 0, 0) + _runs("healthy", 2, 3)
    assert [item["task"] for item in dead_templates(rows)] == ["broken"]
    assert dead_templates(rows)[0]["runs"] == 8


def test_a_template_only_the_treated_cell_wins_is_a_planted_win():
    """A4: the untreated cell was never able to compete, so the contrast measures nothing."""
    rows = _runs("planted", 0, 4) + _runs("hard", 1, 3) + _runs("broken", 0, 0)
    found = planted_wins(rows)
    assert [item["task"] for item in found] == ["planted"]
    assert found[0]["cell"] == ALL_ON.cell_id and found[0]["passed"] == 4
    assert found[0]["shut_out"] == [(ALL_OFF.cell_id, 4)]


def test_confinement_to_the_untreated_cell_counts_too():
    """The rule is one-sided in effect but not in direction: a treatment can break a template."""
    assert [item["cell"] for item in planted_wins(_runs("regressed", 3, 0))] == [ALL_OFF.cell_id]


def test_a_template_run_in_one_cell_only_is_not_confinement():
    """A cell that was never planned is an absence of contrast, not evidence of one."""
    single = [row for row in _runs("only_on", 0, 4) if row["cell"] == ALL_ON.cell_id]
    assert planted_wins(single) == []
    assert dead_templates(single) == []


def test_an_undeclared_operand_fails_the_gate_wherever_it_runs(monkeypatch):
    """4.4: the declared-surface assertion used to hold only where the script passed a surface.

    Every suite's `generate_tasks` now passes its own, so a reference path naming an operand no
    cell publishes is refused by the same call the suites' own tests make.
    """
    import dataclasses

    import pytest

    from packages.core.store import connect
    from packages.core.tasks import call
    from packages.suites.inventory_ops import tasks as inventory_tasks

    definitions = tuple(
        dataclasses.replace(definition, reference_builder=lambda db, bindings: (
            call("deallocate_order", order_id=bindings["order_id"], hurry=True),))
        if definition.template.id == "inventory.deallocate" else definition
        for definition in inventory_tasks.TASK_DEFINITIONS)
    monkeypatch.setattr(inventory_tasks, "TASK_DEFINITIONS", definitions)

    db = connect(":memory:")
    inventory_tasks_generate(db)
    # Two layers refuse it and the message says which: the engine validates every call against
    # the same declaration, so an undeclared operand is an `invalid_argument` at the boundary,
    # and `_assert_declared_surface` is what catches a path naming an operation no cell
    # publishes at all. Either way the gate stops, which is what 4.4 asks for.
    with pytest.raises(AssertionError, match="invalid_argument|does not declare"):
        inventory_tasks.generate_tasks(db, 0)
    db.close()


def inventory_tasks_generate(db):
    from packages.suites.inventory_ops import generate

    generate(db, 0)
