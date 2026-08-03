"""Shared task contract: definitions, answer-tolerant predicates, and the gate.

Checkers are pure predicates over database state.  Retrieval tasks are answered in
prose, so their predicates read the *content* of an answer rather than compare it to
a reference string: any wording carrying the right facts passes.  `run_task_gate`
enforces that property by replaying a semantically equivalent variant path and a
plausible wrong path in addition to the reference path.

Replay alone proves a task is *achievable* by an oracle holding the bound answer.  It
does not prove the answer is *reachable* by an agent holding only the prompt and the
operation surface, and a task that fails that second test scores every cell zero no
matter what the interface does.  Three further checks close it: reported facts must move
when the database moves under them, the entities a correct solution acts on must be
named by the prompt or returned by an earlier read, and the answer must be *derivable*
from the rows the path's reads actually returned rather than merely true of the database.

That third check is what makes a paginated reference path honest.  A path that reads page
one of a seventeen-page matrix and then records a count over the whole matrix is an oracle
path: the rows carrying the answer were never returned, so its two-call length certifies
effort no agent could spend.  Paths therefore walk pages with `FOLLOW_CURSOR`, which the
replay resolves against the cursor the previous read of the same query returned, exactly
as an agent has to.
"""

import re
import sqlite3
import string
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from spec.operations import OperationCall
from spec.tasks import TaskShape, TaskTemplate

Bindings = dict[str, Any]
Checker = Callable[[sqlite3.Connection], bool]
Path = Sequence[OperationCall]
Perturbation = Callable[[sqlite3.Connection], None]
Reads = Sequence[tuple[str, Any]]
# Recomputes the answer from what the path's reads returned, plus the parameters the prompt
# states.  It is handed the bindings with every `expected*` key stripped, so a derivation
# cannot quietly return the answer it was supposed to recompute.
Derivation = Callable[[Reads, Bindings], Bindings]

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")

# A path asks for the next page of a query it already read by passing this as its cursor.
# Cursors are signed and query-bound, so a path cannot carry a literal one; and an agent
# cannot either, which is the point. `replay_path` substitutes the cursor the previous read
# of the same query returned, and a path that asks for a page the data does not have fails.
FOLLOW_CURSOR = "<follow>"

# Shapes whose deliverable is a reported fact rather than a state change.  They are the ones
# that owe both an answer perturbation and an answer derivation.
REPORTING_SHAPES = (TaskShape.RETRIEVAL,)

# The run cap the campaigns use, and the share of it a solvable task may consume.
# An agent has to discover its path as well as walk it, so a reference path that fills
# most of the budget leaves nothing for reading, retrying, or being wrong once.
MAX_TURNS = 40
BUDGET_FRACTION = 0.6


def numbers(text: Any) -> set[float]:
    """Every number appearing in an answer, thousands separators removed."""
    return {float(match) for match in _NUMBER.findall(str(text).replace(",", ""))}


def sentences(text: Any) -> list[str]:
    """The answer split into statements, which is the unit a claim is made in."""
    return [part for part in re.split(r"[.;\n!?]+", str(text)) if part.strip()]


def has_number(text: Any, value: Any, *context: str) -> bool:
    """Whether the answer states this number, and states it about the thing asked about.

    Without context this is the old rule and stays available for answers that are a single
    field. With context the number must appear in a sentence that also names one of the
    context words, which is what stops "I checked 12 orders and found 3" from passing a task
    whose answer is 12: the number has to be next to the claim, not merely in the text.
    """
    wanted = float(value)
    if not context:
        return wanted in numbers(text)
    # The sentence has to name what the number is about. "I read 12 pages of results" states
    # nothing about orders, and accepting it because a 12 is in the text is the false positive
    # this rule exists to close.
    return any(wanted in numbers(part) and mentions_any(part, *context) for part in sentences(text))


def reported_number(value: Any, expected: Any) -> bool:
    """A structured answer field carries one number, and it is the right one.

    `record_report` is a field an agent fills, not prose, so "8 of 12" is not a report of 12.
    Requiring the field to carry exactly one number removes the false-positive class that
    prose adjacency can only narrow.
    """
    found = numbers(value)
    return len(found) == 1 and float(expected) in found


def normalized(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def mentions(text: Any, *needles: Any) -> bool:
    """True when every needle appears as a whole normalized token sequence."""
    body = f" {normalized(text)} "
    return all(f" {normalized(needle)} " in body for needle in needles if normalized(needle))


def mentions_any(text: Any, *needles: Any) -> bool:
    return any(mentions(text, needle) for needle in needles)


def verdict(text: Any, expected: bool, *, positive: str = "yes", negative: str = "no") -> bool:
    """A yes/no answer is judged on the verdict it lands on, not on the words it passes through.

    Failing on any co-occurrence marked "It is not covered by warranty, so no" wrong, because
    the reasoning names both words. The last verdict token is the one the answer commits to,
    which is how a reader takes it too.
    """
    body = f" {normalized(text)} "
    positions = [(body.rfind(f" {normalized(word)} "), word) for word in (positive, negative)]
    latest = max(positions, key=lambda item: item[0])
    return latest[0] >= 0 and latest[1] == (positive if expected else negative)


def not_asserted(text: Any, value: Any, *context: str) -> bool:
    """A decoy is only wrong when the answer asserts it, not when the answer mentions it.

    An agent that writes "warehouse wh_03 holds 40, which is not the answer" was being failed
    for showing its work; what must not happen is the decoy being stated as the answer.
    """
    return not has_number(text, value, *context) if context else float(value) not in numbers(text)


@dataclass(frozen=True)
class TaskDefinition:
    """One frozen template plus the runtime behaviour that proves it is solvable."""

    template: TaskTemplate
    binder: Callable[[sqlite3.Connection, int], Bindings | None]
    checker_builder: Callable[[sqlite3.Connection, Bindings], Checker]
    reference_builder: Callable[[sqlite3.Connection, Bindings], Path]
    variant_builder: Callable[[sqlite3.Connection, Bindings], Path]
    wrong_builder: Callable[[sqlite3.Connection, Bindings], Path]
    answer_perturbation: Perturbation | None = None
    # Re-derives the reported answer from the rows the reference path's reads returned, and
    # nothing else.  Required of every task that reports a fact, because that is the only
    # thing separating a path that shows the work from one that certifies an oracle.
    answer_derivation: Derivation | None = None
    skip_reason: str | None = None
    initially_satisfied_justification: str | None = None

    def bind(self, connection: sqlite3.Connection, seed: int) -> Bindings | None:
        return self.binder(connection, seed)

    def checker(self, connection: sqlite3.Connection, bindings: Bindings) -> Checker:
        return self.checker_builder(connection, bindings)

    def reference(self, connection: sqlite3.Connection, bindings: Bindings) -> Path:
        return self.reference_builder(connection, bindings)

    def variant(self, connection: sqlite3.Connection, bindings: Bindings) -> Path:
        return self.variant_builder(connection, bindings)

    def wrong(self, connection: sqlite3.Connection, bindings: Bindings) -> Path:
        return self.wrong_builder(connection, bindings)


def _clone(connection: sqlite3.Connection) -> sqlite3.Connection:
    clone = sqlite3.connect(":memory:", isolation_level=None)
    clone.row_factory = sqlite3.Row
    connection.backup(clone)
    return clone


def _query_key(call: OperationCall) -> tuple:
    """What identifies the paginated query a call continues: everything but the cursor."""
    return (call.operation, tuple(sorted((name, repr(value)) for name, value in call.arguments.items()
                                         if name != "cursor")))


def page_walks(path: Path) -> dict[tuple, int]:
    """How many reads each continued query in a path takes, keyed by the query.

    Suite tests use this to assert the corpus still contains a genuine multi-page walk: the
    promise the raised data scale made and nothing verified.  A query nothing continues is not
    a walk at all, so it does not appear here; one the path continues twice is three reads.
    """
    reads: dict[tuple, int] = {}
    continued: set[tuple] = set()
    for call in path:
        key = _query_key(call)
        reads[key] = reads.get(key, 0) + 1
        if call.arguments.get("cursor") == FOLLOW_CURSOR:
            continued.add(key)
    return {key: count for key, count in reads.items() if key in continued}


def longest_page_walk(path: Path) -> int:
    """The most reads any one paginated query in the path takes."""
    return max(page_walks(path).values(), default=0)


def replay_path(clone: sqlite3.Connection, apply_op: Any, path: Path):
    """Replay a path against a database, resolving cursor continuations as an agent must.

    Yields the call as issued (cursor substituted) and its result, so every caller sees the
    same resolution: the gate's checks, the dose measurement, and the feasibility audit.
    """
    cursors: dict[tuple, Any] = {}
    for call in path:
        if call.arguments.get("cursor") == FOLLOW_CURSOR:
            key = _query_key(call)
            if key not in cursors:
                raise AssertionError(f"{call.operation}: the path follows a cursor no earlier read of the "
                                     f"same query returned")
            if cursors[key] is None:
                raise AssertionError(f"{call.operation}: the path follows a cursor past the last page, so it "
                                     f"describes pages the data does not have")
            call = OperationCall(operation=call.operation, arguments={**call.arguments, "cursor": cursors[key]})
        result = apply_op(clone, call)
        if result.ok and isinstance(result.data, dict) and "next_cursor" in result.data:
            cursors[_query_key(call)] = result.data["next_cursor"]
        yield call, result


def _replay(connection, apply_op, path: Path, checker: Checker, label: str, *, require_ok: bool) -> None:
    clone = _clone(connection)
    try:
        succeeded = 0
        for call, result in replay_path(clone, apply_op, path):
            succeeded += bool(result.ok)
            if require_ok and not result.ok:
                raise AssertionError(f"{label}: operation {call.operation} failed with {result.error.code}")
        if not require_ok and not succeeded:
            raise AssertionError(f"{label}: no operation succeeded, so the path proves nothing")
        return checker(clone)
    finally:
        clone.close()


def _scalars(value: Any) -> set:
    """Every scalar reachable inside an argument list or a result payload."""
    if isinstance(value, dict):
        return set().union(set(), *(_scalars(item) for item in value.values()))
    if isinstance(value, (list, tuple)):
        return set().union(set(), *(_scalars(item) for item in value))
    return {value} if isinstance(value, (str, int, float)) and not isinstance(value, bool) else set()


def _identifiers(value: Any) -> set:
    """Argument values naming an entity, taken from `id` and `*_id` argument names.

    Reading intent from the argument name rather than the value keeps enum operands
    (`method`, `status`, `channel`) and quantities out of the reachability check, which
    is about *which* entity a solution touches, not how it configures the call.
    """
    found: set = set()
    if isinstance(value, dict):
        for name, item in value.items():
            found |= _scalars(item) if name == "id" or name.endswith("_id") else _identifiers(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            found |= _identifiers(item)
    return found


def _entity_ids(connection: sqlite3.Connection) -> set:
    """Primary keys of everything the seed planted, so invented ids are not demanded."""
    ids: set = set()
    for (table,) in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        if any(row[1] == "id" for row in connection.execute(f"PRAGMA table_info({table})")):
            ids.update(row[0] for row in connection.execute(f"SELECT id FROM {table}"))
    return ids


def _prompt_text(template: TaskTemplate, bindings: Bindings) -> str:
    fields = {name for _, name, _, _ in string.Formatter().parse(template.prompt_template) if name}
    return template.prompt_template.format(**{name: bindings.get(name, "") for name in fields})


def _observed_reads(connection: sqlite3.Connection, apply_op: Any, path: Path) -> list:
    """Replay a path and keep what its non-mutating operations showed the agent."""
    clone = _clone(connection)
    try:
        return [(call.operation, result.data) for call, result in replay_path(clone, apply_op, path)
                if result.ok and not result.mutated]
    finally:
        clone.close()


def _assert_targets_reachable(connection: sqlite3.Connection, apply_op: Any, definition: TaskDefinition,
                              bindings: Bindings) -> None:
    """Every entity the reference path acts on must be findable from the prompt alone.

    A task whose solution turns on an identifier the prompt withholds and no operation
    returns is unsolvable through the interface however the interface is presented, so
    it measures nothing.
    """
    identity = definition.template.id
    prompt = _prompt_text(definition.template, bindings)
    seeded = _entity_ids(connection)
    reachable: set = set()
    clone = _clone(connection)
    try:
        for call, result in replay_path(clone, apply_op, definition.reference(connection, bindings)):
            for target in sorted(_identifiers(call.arguments) & seeded, key=str):
                if target in reachable or mentions(prompt, target):
                    continue
                raise AssertionError(
                    f"{identity}: the reference path acts on {target!r}, which the prompt does not name and "
                    f"no earlier read returned, so no agent could find it")
            if result.ok and not result.mutated:
                reachable |= _scalars(result.data)
    finally:
        clone.close()


def _assert_answer_visible(connection: sqlite3.Connection, apply_op: Any, definition: TaskDefinition,
                           bindings: Bindings, seed: int) -> None:
    """A reported fact must be visible through the surface, not merely true in the database.

    The perturbation moves the answer without touching anything else.  If every read in
    the reference path still returns exactly what it returned before, the surface cannot
    see what the answer depends on and the agent is guessing.
    """
    identity = definition.template.id
    answer = lambda values: {name: value for name, value in values.items() if name.startswith("expected")}
    perturbed = _clone(connection)
    try:
        definition.answer_perturbation(perturbed)
        moved = definition.bind(perturbed, seed)
        if moved is None or answer(moved) == answer(bindings):
            raise AssertionError(f"{identity}: the perturbation left the answer unchanged, so it proves nothing")
        before = _observed_reads(connection, apply_op, definition.reference(connection, bindings))
        after = _observed_reads(perturbed, apply_op, definition.reference(perturbed, moved))
        if before == after:
            raise AssertionError(
                f"{identity}: the answer changed but every read in the reference path returned the same thing, "
                f"so the surface cannot reach what the answer depends on")
    finally:
        perturbed.close()


def _answer_facts(bindings: Bindings) -> Bindings:
    """The bound facts a task asks the agent to report."""
    return {name: value for name, value in bindings.items() if name.startswith("expected")}


def _assert_answer_derivable(connection: sqlite3.Connection, apply_op: Any, definition: TaskDefinition,
                             bindings: Bindings) -> None:
    """The answer must follow from the rows the path's reads returned, not from the database.

    This is the pages-required check.  `below_threshold` read page one of a seventeen-page
    stock matrix and reported a count over all of it: the binding was right, the path was an
    oracle, and the turn-budget check then certified two calls of work for twenty calls of
    reading.  Re-deriving the answer from the returned rows alone fails such a path, whether
    what it skipped was a cursor continuation, a per-entity lookup, or a join.
    """
    identity = definition.template.id
    reads = _observed_reads(connection, apply_op, definition.reference(connection, bindings))
    given = {name: value for name, value in bindings.items() if not name.startswith("expected")}
    try:
        derived = definition.answer_derivation(reads, given)
    except (KeyError, IndexError, TypeError, StopIteration) as exc:
        raise AssertionError(f"{identity}: the answer cannot be derived from what the reference path read "
                            f"({type(exc).__name__}: {exc}), so the path does not show the work") from exc
    expected = _answer_facts(bindings)
    if derived != expected:
        raise AssertionError(f"{identity}: the rows the reference path read derive {derived!r} but the task's "
                             f"answer is {expected!r}, so the path is an oracle rather than a solution")


def _assert_no_metadata_shortcut(connection: sqlite3.Connection, apply_op: Any, definition: TaskDefinition,
                                 bindings: Bindings) -> None:
    """A reported count must not be the total the question's own population read hands over.

    Every paginated read returns `total_count`, which is realistic and stays, so five count
    templates became "read the metadata off page one" in every cell while their audit comments
    still claimed pagination.  A retrieval task whose answer equals its population's declared
    total is a metadata lookup wearing the retrieval label, and this refuses the label rather
    than the field.

    The population is the operation the path opens with, which is the read the question is
    about; totals of the *other* reads a join makes are not compared, because an incident count
    that happens to equal an alert count is a coincidence rather than a shortcut.
    """
    path = tuple(definition.reference(connection, bindings))
    if not path:
        return
    population = path[0].operation
    totals = {data["total_count"] for name, data in _observed_reads(connection, apply_op, path)
              if name == population and isinstance(data, dict) and isinstance(data.get("total_count"), int)}
    for name, value in _answer_facts(bindings).items():
        if isinstance(value, int) and not isinstance(value, bool) and value in totals:
            raise AssertionError(f"{definition.template.id}: {name} is {value}, which {population} already returns as "
                                 f"its total_count, so the question is answered by metadata rather than by the rows")


def _assert_declared_surface(surface: Any, definition: TaskDefinition, path: Path) -> None:
    """Every call a correct solution makes must be one the declared surface admits.

    The gate proved an oracle path with correct arguments; it never asked whether the surface
    communicates those arguments. `batch_update_stock` declared items of
    `{warehouse_id, product_id, delta}` and both transports rendered the operand as a bare
    array, so four templates were unwinnable and the gate passed them all.
    """
    from .validation import check_arguments, declared_schemas
    schemas = declared_schemas(surface)
    for call in path:
        if call.operation not in schemas:
            raise AssertionError(f"{definition.template.id}: the reference path calls {call.operation!r}, "
                                 f"which the surface does not declare")
        detail = check_arguments(schemas[call.operation], call.arguments)
        if detail:
            raise AssertionError(f"{definition.template.id}: the reference path's {call.operation} call uses "
                                 f"{detail}, so the declaration does not communicate what the task needs")


def _assert_within_budget(definition: TaskDefinition, path: Path, max_turns: int) -> None:
    """A task whose oracle path barely fits the turn budget is measuring the budget."""
    limit = max(1, int(max_turns * BUDGET_FRACTION))
    if len(path) > limit:
        raise AssertionError(f"{definition.template.id}: the reference path is {len(path)} calls against a "
                             f"{max_turns}-turn budget, over the {BUDGET_FRACTION:.0%} ceiling of {limit}; "
                             f"an agent has to discover the path as well as walk it")


def _assert_reports_match_state(connection: sqlite3.Connection, apply_op: Any, definition: TaskDefinition,
                                path: Path) -> None:
    """A mutating call that reports success must actually have changed something.

    When the interface and the engine disagree, the checker charges the agent: the
    `mixed_outcomes` agent reported "2 succeeded, 1 failed" because that is exactly what the
    interface told it, and failed because no stock had moved.
    """
    from .store import canonical_dump
    clone = _clone(connection)
    try:
        before = canonical_dump(clone)
        for call, result in replay_path(clone, apply_op, path):
            changed = canonical_dump(clone) != before
            before = canonical_dump(clone)
            if result.ok and result.mutated and not changed:
                raise AssertionError(f"{definition.template.id}: {call.operation} reported success and mutation "
                                     f"but changed no state, so a correct answer would be scored wrong")
            if not result.ok and not result.mutated and changed:
                raise AssertionError(f"{definition.template.id}: {call.operation} reported failure but changed state")
    finally:
        clone.close()


def run_task_gate(connection: sqlite3.Connection, apply_op: Any, definition: TaskDefinition,
                  bindings: Bindings, seed: int = 0, surface: Any = None, max_turns: int = MAX_TURNS) -> None:
    """Prove a task is solvable, its checker is wording-independent, and it can fail.

    The reference and variant paths must both satisfy the checker; replaying only the
    reference path would let a checker that compares against its own reference string
    pass by construction.  The wrong path must leave the checker false, which is what
    rules out a placeholder predicate that anything satisfies.  Both paths run with the
    bound answer in hand, so the last two checks ask the separate question of whether an
    agent holding only the prompt could have found it.
    """
    identity = definition.template.id
    checker = definition.checker(connection, bindings)
    if checker(connection) and not definition.initially_satisfied_justification:
        raise AssertionError(f"checker initially true: {identity}")
    reference = tuple(definition.reference(connection, bindings))
    variant = tuple(definition.variant(connection, bindings))
    wrong = tuple(definition.wrong(connection, bindings))
    if not reference or not variant or not wrong:
        raise AssertionError(f"{identity} must declare reference, variant, and wrong paths")
    if not _replay(connection, apply_op, reference, checker, f"{identity} reference", require_ok=True):
        raise AssertionError(f"{identity}: reference path did not satisfy the checker")
    if not _replay(connection, apply_op, variant, checker, f"{identity} variant", require_ok=True):
        raise AssertionError(f"{identity}: checker rejected an equivalent correct answer")
    if _replay(connection, apply_op, wrong, checker, f"{identity} wrong", require_ok=False):
        raise AssertionError(f"{identity}: checker accepted an incorrect answer")
    _assert_targets_reachable(connection, apply_op, definition, bindings)
    _assert_within_budget(definition, reference, max_turns)
    _assert_reports_match_state(connection, apply_op, definition, reference)
    if surface is not None:
        _assert_declared_surface(surface, definition, reference)
        _assert_declared_surface(surface, definition, variant)
    if definition.template.shape in REPORTING_SHAPES:
        if definition.answer_perturbation is None:
            raise AssertionError(f"{identity}: a retrieval task must declare an answer perturbation")
        if definition.answer_derivation is None:
            raise AssertionError(f"{identity}: a retrieval task must declare an answer derivation, so the gate can "
                                 f"prove the reference path returned the rows the answer is computed from")
    if definition.answer_perturbation is not None:
        _assert_answer_visible(connection, apply_op, definition, bindings, seed)
    if definition.answer_derivation is not None:
        _assert_answer_derivable(connection, apply_op, definition, bindings)
    if definition.template.shape in REPORTING_SHAPES:
        _assert_no_metadata_shortcut(connection, apply_op, definition, bindings)


def gate_suite(connection: sqlite3.Connection, apply_op: Any, definitions: Sequence[TaskDefinition],
               seed: int, surface: Any = None) -> tuple[str, ...]:
    """Run the gate for every definition and return the templates that were skipped."""
    skipped = []
    for definition in definitions:
        bindings = definition.bind(connection, seed)
        if bindings is None:
            if not definition.skip_reason:
                raise AssertionError(f"{definition.template.id} neither bound nor explicitly skippable")
            skipped.append(definition.template.id)
            continue
        run_task_gate(connection, apply_op, definition, bindings, seed, surface=surface)
    return tuple(skipped)


def call(operation: str, **arguments: Any) -> OperationCall:
    return OperationCall(operation=operation, arguments=arguments)
