"""Item 2.4: what an operation declares it can fail with must be what it can fail with.

Two suites declared their whole error taxonomy on every mutating operation.  That is wrong in
both directions at once, and both directions cost a treatment:

- Codes an operation cannot return were documented on it, so the F6 catalogue charged context
  for failures that cannot happen and `record_report`, which can only ever refuse a malformed
  call, carried nine.
- Codes an operation *can* return were declared by no operation, because the taxonomy itself was
  short of them.  A hint rule is built from the declared codes, so the hint for a missing code
  never fired however stuck the agent was, and the F4-on renderer looks its precondition up in
  the taxonomy, so an undeclared code rendered nothing beyond its message in the treated cell.

The audit below is mechanical rather than a list kept by hand, because a list kept by hand is
what drifted.  It reads each engine's source and works out, per handler, which codes can reach
the caller: the codes the handler raises itself, plus the codes of any helper or sibling handler
whose *result it returns*.  A helper whose result is inspected but not returned contributes
nothing, which is the difference between `return self._paged(...)` and the on-call lookup inside
`notify`, whose failure the handler never passes on.

Codes raised inside a nested function are excluded for the same reason: those are the per-item
actions of a batch, and the batch's own result code is `partial_batch_failure` whatever an item
failed with.
"""

import ast
import pathlib
import sqlite3

import pytest

from packages.suites.customer_support.surface import SURFACE as SUPPORT
from packages.suites.incident_alerting.surface import SURFACE as ALERTING
from packages.suites.inventory_ops.surface import SURFACE as INVENTORY
from spec.errors import kind_of
from spec.operations import OperationCall

SUITES = {
    "customer_support": (SUPPORT, ("_",)),
    "incident_alerting": (ALERTING, ("_",)),
    "inventory_ops": (INVENTORY, ("_op_", "_")),
}
# Raised by the shared dispatcher for any call whose arguments the declared schema rejects, so
# every operation declares it and no engine body contains it.
BOUNDARY = "invalid_argument"

# The one place the source audit over-approximates, recorded rather than hidden inside the
# walker. `page_oncall` hands back whatever `notify` returns, and `notify` refuses an operator id
# it cannot resolve - but the id `page_oncall` passes is one it has just read out of the operators
# table, so that branch is unreachable through the composite. Declaring the code anyway would put
# a hint and a catalogue line on a failure the operation cannot produce, which is the defect this
# item exists to remove.
UNREACHABLE = {("incident_alerting", "page_oncall"): {"operator_not_found"}}


def _codes_in(node: ast.AST) -> set[str]:
    """The error codes one call site names, including a conditional between two of them."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.IfExp):
        return _codes_in(node.body) | _codes_in(node.orelse)
    return set()


def _walk(*roots: ast.AST) -> list[ast.AST]:
    """Every node under these roots except those inside a nested function or lambda.

    Stopping at a nested definition is what keeps a batch's per-item action out of the batch
    operation's own codes: `_batch(items, lambda item: self._allocate(item))` returns
    `partial_batch_failure`, and whatever the lambda raised travels in the per-item results.
    """
    found: list[ast.AST] = []
    pending: list[ast.AST] = list(roots)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        found.append(node)
        pending.extend(ast.iter_child_nodes(node))
    return found


def _shallow(function: ast.FunctionDef) -> list[ast.AST]:
    return _walk(*function.body)


def _method_call(node: ast.AST) -> str | None:
    """The name of the method a `self._x(...)` call names, if that is what this node is."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "self"):
        return node.func.attr
    return None


def _local_codes(function: ast.FunctionDef) -> dict[str, set[str]]:
    """Local names bound to an error code, so `code = a if x else b; _failure(code, ...)` reads."""
    bound: dict[str, set[str]] = {}
    for node in _shallow(function):
        if isinstance(node, ast.Assign) and (codes := _codes_in(node.value)):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    bound.setdefault(target.id, set()).update(codes)
    return bound


def _raised(function: ast.FunctionDef) -> set[str]:
    codes, bound = set(), _local_codes(function)
    resolve = lambda node: _codes_in(node) | (bound.get(node.id, set()) if isinstance(node, ast.Name) else set())
    for node in _shallow(function):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id in ("_error", "_failure") and node.args:
            codes |= resolve(node.args[0])
        if node.func.id == "OperationError":
            for keyword in node.keywords:
                if keyword.arg == "code":
                    codes |= resolve(keyword.value)
    return codes


def _handed_back(node: ast.AST | None) -> set[str]:
    """The names a return statement hands back as the result itself.

    A name the returned expression merely reads - `return _ok(seen.ok)` - is not one of these,
    because whatever `seen` failed with never becomes this function's own failure.
    """
    if isinstance(node, ast.Name):
        return {node.id}
    if isinstance(node, ast.IfExp):
        return _handed_back(node.body) | _handed_back(node.orelse)
    if isinstance(node, ast.BoolOp):
        return set().union(set(), *(_handed_back(item) for item in node.values))
    return set()


def _returned_names(function: ast.FunctionDef) -> set[str]:
    names: set[str] = set()
    for node in _shallow(function):
        if isinstance(node, ast.Return):
            names |= _handed_back(node.value)
    return names


def _propagating(function: ast.FunctionDef) -> set[str]:
    """The methods whose failure this function hands back to its caller.

    A call inside a `return`, or one assigned to a name the function later returns.  Anything
    else - a lookup whose `.data` is read, a result whose `ok` decides a branch but is never
    passed on - cannot deliver that method's code as this operation's own result.
    """
    returned, methods = _returned_names(function), set()
    for node in _shallow(function):
        if isinstance(node, ast.Return) and node.value is not None:
            methods |= {name for item in _walk(node.value) if (name := _method_call(item))}
        if isinstance(node, ast.Assign) and (name := _method_call(node.value)):
            targets = {item.id for target in node.targets for item in ast.walk(target)
                       if isinstance(item, ast.Name)}
            if targets & returned:
                methods.add(name)
    return methods


def _reachable_codes(module: ast.Module) -> dict[str, set[str]]:
    """Per method, every code a caller of it can be handed back."""
    functions = {node.name: node for node in ast.walk(module) if isinstance(node, ast.FunctionDef)}
    direct = {name: _raised(node) for name, node in functions.items()}
    edges = {name: _propagating(node) for name, node in functions.items()}
    codes = {name: set(value) for name, value in direct.items()}
    changed = True
    while changed:
        changed = False
        for name, callees in edges.items():
            grown = codes[name] | set().union(set(), *(codes.get(callee, set()) for callee in callees))
            if grown != codes[name]:
                codes[name], changed = grown, True
    return codes


def _audit(suite_id: str) -> dict[str, set[str]]:
    source = pathlib.Path("packages/suites") / suite_id / "engine.py"
    codes = _reachable_codes(ast.parse(source.read_text()))
    surface, prefixes = SUITES[suite_id]
    found = {}
    for operation in (*surface.operations, *surface.composites):
        handler = next((prefix + operation.name for prefix in prefixes
                        if prefix + operation.name in codes), None)
        assert handler is not None, f"{suite_id}.{operation.name} has no handler in the engine"
        excluded = UNREACHABLE.get((suite_id, operation.name), set())
        found[operation.name] = (codes[handler] | {BOUNDARY}) - excluded
    return found


@pytest.mark.parametrize("suite_id", sorted(SUITES))
def test_declared_errors_are_the_codes_the_engine_can_return(suite_id):
    surface, _ = SUITES[suite_id]
    reachable = _audit(suite_id)
    for operation in (*surface.operations, *surface.composites):
        assert set(operation.errors) == reachable[operation.name], (
            f"{suite_id}.{operation.name} declares {sorted(operation.errors)} but the engine can "
            f"return {sorted(reachable[operation.name])}")


@pytest.mark.parametrize("suite_id", sorted(SUITES))
def test_every_declared_code_is_described_and_classified(suite_id):
    """A declared code with no taxonomy entry documents nothing and treats nothing.

    This is the half that made F4-on inert for the whole `*_not_found` family in two suites:
    the renderer looks the precondition up by code, and the F6 catalogue prints the message it
    finds there, so a code the taxonomy omits costs the same turns and carries no treatment.
    """
    surface, _ = SUITES[suite_id]
    described = {spec.error.code for spec in surface.error_taxonomy}
    for operation in (*surface.operations, *surface.composites):
        for code in operation.errors:
            assert code in described, f"{suite_id}.{operation.name} declares undescribed {code}"
            kind_of(code)


@pytest.mark.parametrize("suite_id", sorted(SUITES))
def test_taxonomy_entries_are_scoped_to_the_operations_that_declare_them(suite_id):
    surface, _ = SUITES[suite_id]
    declaring: dict[str, set[str]] = {}
    for operation in (*surface.operations, *surface.composites):
        for code in operation.errors:
            declaring.setdefault(code, set()).add(operation.name)
    for spec in surface.error_taxonomy:
        assert set(spec.operation_names) == declaring.get(spec.error.code, set()), (
            f"{suite_id} taxonomy entry {spec.error.code} is scoped to "
            f"{sorted(spec.operation_names)}, not to the operations that declare it")


def test_record_report_is_the_same_operation_in_every_suite():
    """The answer channel is one instrument, so its declaration cannot vary by suite.

    Alerting declared `value` as a string while the other two accepted a number, so a count
    answered as an integer was refused at the boundary in one suite of three and accepted in the
    other two - a difference in what a task costs that has nothing to do with any factor.
    """
    declarations = {suite_id: next(operation for operation in surface.operations
                                   if operation.name == "record_report")
                    for suite_id, (surface, _) in SUITES.items()}
    schemas = {suite_id: operation.input_schema for suite_id, operation in declarations.items()}
    assert len(set(map(str, map(sorted, (schema.items() for schema in schemas.values()))))) == 1, schemas
    assert {operation.errors for operation in declarations.values()} == {(BOUNDARY,)}
    assert {operation.mutating for operation in declarations.values()} == {True}


# What each suite's engine clamps a page request into, read off its `paginate` call.
CLAMPS = {"customer_support": ("limit", 1, 20), "incident_alerting": ("page_size", 1, 100),
          "inventory_ops": ("page_size", 1, 200)}


@pytest.mark.parametrize("suite_id", sorted(SUITES))
def test_declared_page_range_is_the_range_the_engine_clamps_to(suite_id):
    """A declared range the engine does not honour is a fact the agent cannot use.

    Alerting declared `page_size` as a bare integer while clamping it to 1..100, and support
    declared a minimum of 1 while clamping only the upper end.  The declaration is what both
    transports publish, so it is the only statement of the range an agent ever sees.
    """
    surface, _ = SUITES[suite_id]
    operand, low, high = CLAMPS[suite_id]
    declared = [operation for operation in surface.operations if operand in operation.input_schema["properties"]]
    assert declared, f"{suite_id} declares no {operand} operand"
    for operation in declared:
        schema = operation.input_schema["properties"][operand]
        assert (schema.get("minimum"), schema.get("maximum")) == (low, high), (
            f"{suite_id}.{operation.name} declares {operand} as {schema}, not {low}..{high}")


# One paginated listing per suite, with the operands it needs to return a full page.
LISTINGS = {"customer_support": ("search_tickets", {}),
            "incident_alerting": ("list_alerts", {}),
            "inventory_ops": ("get_stock", {})}


@pytest.mark.parametrize("suite_id", sorted(SUITES))
def test_the_engine_clamps_where_the_declaration_says_it_does(suite_id):
    """The other half: the clamp itself, exercised rather than read off the source."""
    from packages.core.determinism import frozen_utc_timestamp
    from packages.harness.registry import SUITES

    operand, low, high = CLAMPS[suite_id]
    name, extra = LISTINGS[suite_id]
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.row_factory = sqlite3.Row
    suite = SUITES[suite_id]
    suite.generate(connection, 7)
    engine = suite.engine(frozen_utc_timestamp(7).isoformat())
    for requested, expected in ((0, low), (high + 500, high)):
        call = OperationCall(operation=name, arguments={**extra, operand: requested})
        result = engine.apply_op(connection, call)
        assert result.ok, (suite_id, requested, result.error)
        assert len(result.data["items"]) == min(expected, result.data["total_count"])


def test_the_audit_notices_an_undeclared_branch():
    """The audit must fail on a handler that gained a code, or it proves nothing."""
    module = ast.parse(
        "class E:\n"
        "    def _op_x(self, c, a):\n"
        "        if not a: return _error('order_not_found', 'no')\n"
        "        return self._helper(c)\n"
        "    def _helper(self, c):\n"
        "        return _error('page_cursor_invalid', 'no')\n"
        "    def _op_y(self, c, a):\n"
        "        seen = self._helper(c)\n"
        "        return _ok(seen.ok)\n")
    codes = _reachable_codes(module)
    assert codes["_op_x"] == {"order_not_found", "page_cursor_invalid"}
    # `_op_y` inspects the helper's result and returns something else, so the helper's code is
    # not one of `_op_y`'s own. This is the distinction the on-call lookup inside `notify` needs.
    assert codes["_op_y"] == set()


def test_the_audit_keeps_per_item_codes_out_of_a_batch():
    module = ast.parse(
        "class E:\n"
        "    def _op_batch(self, c, a):\n"
        "        return self._batch(c, a['items'], lambda item: _error('stock_not_found', 'no'))\n"
        "    def _batch(self, c, items, action):\n"
        "        return _error('partial_batch_failure', 'no')\n")
    assert _reachable_codes(module)["_op_batch"] == {"partial_batch_failure"}
