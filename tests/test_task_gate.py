"""The gate has to catch the defects that reference replay cannot see.

Two are about the checker: one that scores against its own reference sentence, and one
that any answer satisfies.  Two are about solvability: an answer no operation can see,
and an entity the prompt withholds.  A task with either of the second pair scores zero
in every cell regardless of the interface, which would look like a factor effect.
"""

import sqlite3

import pytest

from packages.core.determinism import frozen_utc_timestamp
from packages.core.tasks import (
    FOLLOW_CURSOR, TaskDefinition, call, has_number, longest_page_walk, mentions, numbers,
    replay_path, run_task_gate, verdict,
)
from packages.suites.incident_alerting import IncidentAlertingEngine, generate
from spec.tasks import TaskShape, TaskTemplate

TEMPLATE = TaskTemplate(id="probe.report", shape=TaskShape.RETRIEVAL,
                        prompt_template="Record the operator on call for {team_id} under answer key {report_key}.")
TEAM = "team-1"
RECORD = lambda value: call("record_report", key="probe", value=value)
LOOKUP = call("get_oncall", team_id=TEAM)
# Moves the answer without touching anything else, which is what makes an invisible
# answer distinguishable from one the surface genuinely reports.
REASSIGN = "UPDATE schedules SET operator_id=(SELECT min(id) FROM operators WHERE id<>schedules.operator_id)"


def database(seed=1):
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.row_factory = sqlite3.Row
    generate(connection, seed)
    return connection


def _oncall(db):
    """Whoever the shift covering the frozen present belongs to, as `get_oncall` reports it."""
    now = frozen_utc_timestamp(1).isoformat()
    return db.execute("SELECT operator_id FROM schedules WHERE team_id=? AND start_utc<=? AND end_utc>? "
                      "ORDER BY start_utc DESC LIMIT 1", (TEAM, now, now)).fetchone()[0]


def _definition(checker_builder, **overrides):
    definition = TaskDefinition(
        template=TEMPLATE,
        binder=lambda db, seed: {"report_key": "probe", "team_id": TEAM, "expected": _oncall(db)},
        checker_builder=checker_builder,
        reference_builder=lambda db, bindings: (LOOKUP, RECORD(bindings["expected"])),
        variant_builder=lambda db, bindings: (LOOKUP, RECORD(f"The pager is with {bindings['expected']} right now.")),
        wrong_builder=lambda db, bindings: (RECORD("nobody at all"),),
        answer_perturbation=lambda db: db.executescript(REASSIGN),
        answer_derivation=lambda reads, given: {
            "expected": next(data["id"] for name, data in reads if name == "get_oncall")},
    )
    return TaskDefinition(**{**definition.__dict__, **overrides})


def _value(db):
    row = db.execute("SELECT value FROM reports WHERE key='probe'").fetchone()
    return row[0] if row else None


def _gate(definition):
    connection = database()
    engine = IncidentAlertingEngine(frozen_utc_timestamp(1).isoformat())
    run_task_gate(connection, engine.apply_op, definition, definition.bind(connection, 1), 1)


def test_reference_scoring_by_the_back_door_is_rejected():
    """A checker comparing against its own reference sentence passes replay but not the gate."""
    exact = _definition(lambda db, bindings: (lambda c: _value(c) == bindings["expected"]))
    with pytest.raises(AssertionError, match="rejected an equivalent correct answer"):
        _gate(exact)


def test_placeholder_checkers_are_rejected():
    """The Phase 2 placeholder shape: any recorded answer satisfies it."""
    placeholder = _definition(lambda db, bindings: (lambda c: _value(c) is not None))
    with pytest.raises(AssertionError, match="accepted an incorrect answer"):
        _gate(placeholder)


def _tolerant(**overrides):
    return _definition(lambda db, bindings: (lambda c: bool(_value(c)) and mentions(_value(c), bindings["expected"])),
                       **overrides)


def test_content_checker_passes_the_gate():
    _gate(_tolerant())


def test_a_wrong_path_that_changes_nothing_proves_nothing():
    idle = _tolerant(wrong_builder=lambda db, bindings: (call("ack_alert", alert_id="missing"),))
    with pytest.raises(AssertionError, match="no operation succeeded"):
        _gate(idle)


def test_an_answer_no_operation_can_see_is_rejected():
    """The Stage 0 defect: the answer is true in the database and invisible through the surface."""
    blind = _tolerant(reference_builder=lambda db, bindings: (RECORD(bindings["expected"]),),
                      variant_builder=lambda db, bindings: (RECORD(f"It is {bindings['expected']}."),))
    with pytest.raises(AssertionError, match="cannot reach what the answer depends on"):
        _gate(blind)


def test_a_perturbation_that_leaves_the_answer_alone_is_rejected():
    inert = _tolerant(answer_perturbation=lambda db: db.execute("UPDATE reports SET value=value"))
    with pytest.raises(AssertionError, match="left the answer unchanged"):
        _gate(inert)


def test_retrieval_tasks_must_declare_a_perturbation():
    with pytest.raises(AssertionError, match="must declare an answer perturbation"):
        _gate(_tolerant(answer_perturbation=None))


def test_acting_on_an_entity_the_prompt_withholds_is_rejected():
    """A solution turning on an unnamed, unreturned identifier is not reachable by any agent."""
    # A firing alert found by state rather than by id, because since 2.5 no alert id is fixed
    # across seeds: an entity the prompt withholds has to be refused for being unreachable, not
    # for being in the wrong state.
    firing = lambda db: db.execute("SELECT id FROM alerts WHERE status='firing' ORDER BY id LIMIT 1").fetchone()[0]
    guessed = _tolerant(reference_builder=lambda db, bindings: (call("ack_alert", alert_id=firing(db)), LOOKUP,
                                                               RECORD(bindings["expected"])))
    with pytest.raises(AssertionError, match="no earlier read returned"):
        _gate(guessed)


def test_answer_predicates_read_facts_not_phrasing():
    assert numbers("Open tickets: 1,024 of 2,000") == {1024.0, 2000.0}
    assert has_number("we found 24", 24) and not has_number("we found 24", 25)
    assert mentions("The pager is with op-2.", "op-2") and not mentions("op-20 is on call", "op-2")
    assert verdict("Yes, still covered", True) and not verdict("yes, but no longer covered", True)


def _gate_with_surface(definition, surface=None, max_turns=40):
    connection = database()
    engine = IncidentAlertingEngine(frozen_utc_timestamp(1).isoformat())
    run_task_gate(connection, engine.apply_op, definition, definition.bind(connection, 1), 1,
                  surface=surface, max_turns=max_turns)


def test_a_reference_path_using_an_undeclared_operand_fails_the_gate():
    """The A2 class, caught at the gate rather than in a live campaign.

    The old gate proved an oracle path with correct arguments and never asked whether the
    declared surface communicates those arguments, so four templates whose operand no
    transport ever named passed it and then failed every arm.
    """
    from packages.suites.incident_alerting import SURFACE

    good = _definition(lambda db, bindings: (lambda c: mentions(_value(c) or "", bindings["expected"])))
    _gate_with_surface(good, SURFACE)
    undeclared = _definition(
        lambda db, bindings: (lambda c: mentions(_value(c) or "", bindings["expected"])),
        reference_builder=lambda db, bindings: (
            call("get_oncall", team_id=TEAM, roster="primary"), RECORD(bindings["expected"])),
    )
    # Either guard is enough: the engine boundary rejects the call during replay, and the
    # declared-surface check names it directly when replay would otherwise have tolerated it.
    with pytest.raises(AssertionError, match="invalid_argument|does not communicate"):
        _gate_with_surface(undeclared, SURFACE)


COUNT_TEMPLATE = TaskTemplate(id="probe.count", shape=TaskShape.RETRIEVAL,
                              prompt_template="Record how many firing alerts are sev1 under answer key {report_key}.")
PAGE = 20


def _firing(db):
    return db.execute("SELECT count(*) FROM alerts WHERE status='firing'").fetchone()[0]


def _firing_sev1(db):
    return db.execute("SELECT count(*) FROM alerts WHERE status='firing' AND severity='sev1'").fetchone()[0]


def _rows(reads):
    return [row for name, data in reads if name == "list_alerts" for row in data["items"]]


def _count_definition(pages=None, **overrides):
    """A count of the sev1 share of every firing alert, read as `pages(bindings)` pages of twenty.

    The counted subset is deliberately narrower than the walk: a question whose answer is the
    walk's own size is answered by `total_count` off page one, which the gate refuses.
    """
    pages = pages or (lambda bindings: -(-bindings["firing"] // PAGE))
    def walk(bindings):
        return (call("list_alerts", status="firing", page_size=PAGE),) + tuple(
            call("list_alerts", status="firing", page_size=PAGE, cursor=FOLLOW_CURSOR)
            for _ in range(pages(bindings) - 1))
    definition = TaskDefinition(
        template=COUNT_TEMPLATE,
        binder=lambda db, seed: {"report_key": "probe", "firing": _firing(db),
                                 "expected_count": _firing_sev1(db)},
        checker_builder=lambda db, bindings: (lambda c: has_number(_value(c) or "", bindings["expected_count"])),
        reference_builder=lambda db, bindings: walk(bindings) + (RECORD(str(bindings["expected_count"])),),
        variant_builder=lambda db, bindings: walk(bindings) + (RECORD(f"{bindings['expected_count']} alerts are firing."),),
        wrong_builder=lambda db, bindings: walk(bindings) + (RECORD(str(bindings["expected_count"] + 1)),),
        # Some sev1 alerts stop firing, which moves the answer without emptying the walk.
        answer_perturbation=lambda db: db.executescript(
            "UPDATE alerts SET status='resolved' WHERE status='firing' AND severity='sev1' AND id LIKE '%1'"),
        answer_derivation=lambda reads, given: {
            "expected_count": sum(1 for row in _rows(reads) if row["severity"] == "sev1")},
    )
    return TaskDefinition(**{**definition.__dict__, **overrides})


def test_a_first_page_read_cannot_answer_a_question_about_every_page():
    """B1, the defect this check exists for: a two-call path certifying a twenty-call answer."""
    with pytest.raises(AssertionError, match="derive .* but the task's answer is"):
        _gate(_count_definition(lambda bindings: 1))


def test_a_path_that_walks_every_page_passes_and_is_counted_as_a_walk():
    connection = database()
    definition = _count_definition()
    bindings = definition.bind(connection, 1)
    _gate(definition)
    assert longest_page_walk(definition.reference(connection, bindings)) >= 3
    assert bindings["firing"] > 2 * PAGE, "the probe only tests paging if the walk spans pages"


def test_following_a_cursor_past_the_last_page_is_refused():
    too_many = _count_definition(lambda bindings: -(-bindings["firing"] // PAGE) + 1)
    with pytest.raises(AssertionError, match="past the last page"):
        _gate(too_many)


def test_a_retrieval_task_without_a_derivation_fails_the_gate():
    with pytest.raises(AssertionError, match="must declare an answer derivation"):
        _gate(_tolerant(answer_derivation=None))


def test_the_walk_resolves_each_cursor_from_the_previous_page():
    """Two pages of the same query return disjoint rows, which is what a real walk does."""
    connection = database()
    engine = IncidentAlertingEngine(frozen_utc_timestamp(1).isoformat())
    path = (call("list_alerts", status="firing", page_size=PAGE),
            call("list_alerts", status="firing", page_size=PAGE, cursor=FOLLOW_CURSOR))
    pages = [result.data["items"] for _, result in replay_path(connection, engine.apply_op, path)]
    assert len(pages) == 2 and all(len(page) == PAGE for page in pages)
    assert not {row["id"] for row in pages[0]} & {row["id"] for row in pages[1]}


def test_a_reference_path_that_fills_the_turn_budget_fails_the_gate():
    """An agent has to discover its path as well as walk it."""
    from packages.suites.incident_alerting import SURFACE

    long_path = _definition(
        lambda db, bindings: (lambda c: mentions(_value(c) or "", bindings["expected"])),
        reference_builder=lambda db, bindings: tuple([LOOKUP] * 30) + (RECORD(bindings["expected"]),),
    )
    with pytest.raises(AssertionError, match="turn budget"):
        _gate_with_surface(long_path, SURFACE, max_turns=40)


# The corpus-level promise 5.2 made and nothing verified: the retrieval shape is only about
# pagination if some template's honest path actually follows a cursor several times, on every
# seed rather than on the one the author happened to check.
GATE_SEEDS = (0, 1, 7, 20)
REQUIRED_WALK = 3


@pytest.mark.parametrize("suite_name", ["customer_support", "incident_alerting", "inventory_ops"])
def test_every_suite_keeps_a_retrieval_template_that_walks_three_pages(suite_name):
    from packages.core.store import connect
    from packages.harness.registry import SUITES

    suite = SUITES[suite_name]
    for seed in GATE_SEEDS:
        db = connect(":memory:")
        suite.generate(db, seed)
        walks = {}
        for definition in suite.definitions:
            if definition.template.shape is not TaskShape.RETRIEVAL:
                continue
            bindings = definition.bind(db, seed)
            walks[definition.template.id] = longest_page_walk(definition.reference(db, bindings))
        db.close()
        assert len(walks) == 6, f"{suite_name} seed {seed}: {len(walks)} retrieval templates, not six"
        assert max(walks.values()) >= REQUIRED_WALK, (
            f"{suite_name} seed {seed}: the longest cursor walk in the retrieval shape is "
            f"{max(walks.values())} reads, under the required {REQUIRED_WALK}: {walks}")


@pytest.mark.parametrize("suite_name", ["customer_support", "incident_alerting", "inventory_ops"])
def test_every_reporting_template_declares_a_derivation(suite_name):
    """Without one the gate cannot tell a path that shows the work from an oracle path."""
    from packages.harness.registry import SUITES

    for definition in SUITES[suite_name].definitions:
        if definition.template.shape is TaskShape.RETRIEVAL:
            assert definition.answer_derivation is not None, definition.template.id


def test_no_template_is_unwinnable_in_the_untreated_cell():
    """A4/2.3: a template whose all-off arm cannot complete is a planted win, not a hard task.

    The two budgets are the pre-registered ones, and the script reports how close each template
    sits to them; exceeding either is a failure, approaching the turn ceiling is a warning that
    travels with the campaign (the long inventory batch does).
    """
    from scripts.check_feasibility import measure

    report = measure(seeds=(0, 7))
    assert not report["failures"], report["failures"]
    assert report["worst"]["context"]["off_read_tokens"] < report["budget"]["context_ceiling_tokens"]
    assert {row["template"] for row in report["warnings"]} <= {"inventory.batch_allocate"}


def test_the_snapshot_declares_the_budget_the_feasibility_audit_uses():
    from packages.analysis.design_matrix import BUDGET, preregistration_snapshot
    from scripts.check_feasibility import CONTEXT_SHARE, CONTEXT_WINDOW_TOKENS

    budget = preregistration_snapshot()["budget"]
    assert budget == BUDGET
    assert (budget["context_window_tokens"], budget["context_share_per_task"]) == (
        CONTEXT_WINDOW_TOKENS, CONTEXT_SHARE)
