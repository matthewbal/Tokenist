from typing import Any

from pydantic import Field, model_validator

from .common import ContractModel
from .operations import OperationError


class FieldMetadata(ContractModel):
    name: str
    description: str = ""
    required: bool = False


class SummaryRule(ContractModel):
    """One mechanical rollup of a response the interface adds when F3 is on.

    Count-of-items rules restate what the caller can already see, which is why Stage 1's F3
    was a null over a treatment that said nothing.  The per-row kinds below exist so a summary
    can state what the caller needs instead: which rows are below their threshold, which batch
    items failed and why, how much of a paginated result is still unseen.

    Every kind is arithmetic over values the engine already returned.  Nothing here interprets
    policy, and nothing branches on suite identity (invariant 6): what to roll up is declared
    by each suite's frozen surface, and this is only how.
    """

    path: str
    aggregation: str = Field(pattern=r"^(value|count|sum|percentage|tally|mean|max|keyed|flagged|remaining)$")
    label: str
    # 1.5d: what population the rollup claims to be about. `response` means the whole result
    # set, so on a page that does not cover it the field is omitted rather than approximated -
    # the suppression discipline three surveyed tools implement independently. `page` means the
    # rollup is about the rows shown and says so in its own label, which a test asserts.
    scope: str = Field(default="response", pattern=r"^(response|page)$")
    # Per-row kinds read `path` as "<list path>.<field>" and these as sibling fields of the
    # same row: what to call the row, what it must stay above, and when to skip it.
    key_path: str = ""
    against_path: str = ""
    unless_path: str = ""
    limit: int = 10


class HintRule(ContractModel):
    """One next-step suggestion F5 renders after a result whose code it names.

    `when_path` keeps an ok-result hint from firing on every success: the rule fires only when
    the payload carries a truthy value at that path, which is the "payload shape" condition
    invariant 6 allows and is still mechanical - no model, no policy reading, no task text.
    """

    result_code: str
    suggested_operation: str
    text: str
    when_path: str = ""


class OperationSpec(ContractModel):
    """One operation as the suite declares it, before any factor touches it.

    `operand_docs` is a line per operand, keyed by operand name.  It is the largest attested
    component of a real tool declaration - playwright's 137 operand descriptions are more than
    twice the size of all 69 of its tool descriptions put together - and 1.5c is where it
    replaced the up-front error catalogue, which no surveyed server ships.

    It lives here rather than inside the JSON Schema on purpose.  MCP injects the schema in
    every cell while the CLI's document is what F6 collapses, so a description carried in the
    schema would reach the MCP arm's F6-on cell and not the CLI arm's, and F6's dose would
    differ by transport.  Carried here, it renders into the operation entry, which is the same
    channel in both transports.
    """

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    mutating: bool = False
    # Which archetype of the blinded derivation a composite belongs to, empty for a base
    # operation. 1.5f: an aggregator that saves a page walk and a composite that resolves a
    # policy are different treatments, and only one of five surveyed servers returns totals, so
    # F2's estimate is reported per role rather than over one pooled invocation count. The roles
    # and their real-product analogues are `docs/suites/composite-provenance.md`.
    composite_role: str = Field(default="", pattern=r"^(navigation|aggregation|decision|)$")
    errors: tuple[str, ...] = ()
    operand_docs: tuple[tuple[str, str], ...] = ()
    summary_rules: tuple[SummaryRule, ...] = ()
    hint_rules: tuple[HintRule, ...] = ()


class HelpNode(ContractModel):
    name: str
    summary: str
    children: tuple["HelpNode", ...] = ()


class ErrorSpec(ContractModel):
    error: OperationError
    operation_names: tuple[str, ...] = ()


def scoped_taxonomy(taxonomy: tuple[ErrorSpec, ...], *groups) -> tuple[ErrorSpec, ...]:
    """Fill each error's `operation_names` from the operations that declare its code.

    The declarations are the single source of truth, so the taxonomy cannot drift away from
    them: an operation that gains a failure branch gains the taxonomy entry with it, and an
    entry no operation declares keeps whatever scope it was given (an empty tuple, meaning
    every operation, is what a boundary error such as `store_transaction_failed` wants).

    Item 2.4 exists because that drift had happened three times over: two suites declared the
    whole taxonomy on every mutating operation, so an error hint fired for codes the operation
    could not raise and none fired for half the codes it could, and the support taxonomy scoped
    `not_found` to base operations only, so a composite's `not_found` rendered no precondition
    in the F4-on cell.
    """
    declared: dict[str, list[str]] = {}
    for operations in groups:
        for operation in operations:
            for code in operation.errors:
                declared.setdefault(code, []).append(operation.name)
    return tuple(spec.model_copy(update={"operation_names": tuple(declared[spec.error.code])})
                 if spec.error.code in declared else spec
                 for spec in taxonomy)


class SuiteSurface(ContractModel):
    """One suite's whole declared surface, frozen before any campaign runs.

    `composites` are ordinary operations with their own handlers in the engine, live in every
    cell, and are exposed as tools only when F2 is on.  They were op-sequence recipes, which
    replayed base operations with one broadcast argument set; no agent ever called one, because
    a recipe that cannot decide anything between its steps saves nothing a `&&` chain does not.
    A composite must add no reachable state and no fact a base-op sequence cannot produce,
    which is what each suite's parity test asserts; it may do the work in between.
    """

    suite_id: str
    version: str
    description: str
    operations: tuple[OperationSpec, ...]
    error_taxonomy: tuple[ErrorSpec, ...] = ()
    composites: tuple[OperationSpec, ...] = ()
    help_tree: tuple[HelpNode, ...] = ()

    @model_validator(mode="after")
    def composites_are_not_base_capability(self) -> "SuiteSurface":
        names = {operation.name for operation in self.operations}
        clash = names & {composite.name for composite in self.composites}
        if clash:
            raise ValueError(f"composites must not shadow base operations: {sorted(clash)}")
        return self
