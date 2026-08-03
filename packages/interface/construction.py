"""Pure, suite-generic interface-model construction."""

from spec.factors import FactorVector, InterfaceModel, RendererMetadata
from spec.surface import OperationSpec, SuiteSurface

from .declaration import item_fields, operation_arguments


def _sentence(text: str) -> str:
    """The first sentence, which is the one-line abstract F6-on keeps."""
    head = text.split(". ")[0].strip()
    return head if head.endswith(".") or not text else head + "."


def documentation(operation: OperationSpec) -> str:
    """The full entry for one operation: what it does, its operands, and how it is called.

    Real MCP servers ship this much per tool, and F6 is a claim about what that verbosity
    costs. A surface of one-line descriptions is below the regime where disclosure can help,
    so the off condition is grown to what a real deployment declares rather than shrunk to
    what is convenient to inject. It is generated from the declared schema, so it is the same
    text in both transports and no suite can be described better than another by hand.

    What a real deployment declares is the operand block, and 1.5c measured how far the first
    draft's composition was from the surveyed sample: the magnitude was in range, but it was
    made partly of an up-front error catalogue that none of the five surveyed servers ships.
    The catalogue moved into `reference` (behind `help <operation>`, reachable in both poles),
    and the operand block grew into the attested shape instead - each operand's type, whether
    it is required, its enumerated values where it has them, and the fields inside a container,
    which GitHub publishes for every structured parameter.
    """
    declared = operation_arguments(operation)
    documented = dict(operation.operand_docs)
    lines = [operation.description, "", "Operands:"]
    if not declared:
        lines.append("  none")
    for item in declared:
        lines.append(f"  {item.name}")
        if documented.get(item.name):
            lines.append(f"    {documented[item.name]}")
        lines.append(f"    type: {item.label}")
        lines.append(f"    required: {'yes' if item.required else 'no'}")
        if item.enum_values:
            lines.append(f"    one of: {', '.join(item.enum_values)}")
        fields = item_fields(item)
        if fields:
            lines.append("    fields:")
            lines += [f"      {name} ({label}, {'required' if needed else 'optional'})"
                      for name, label, needed in fields]
    required = ", ".join(f"{item.name}=<{item.label}>" for item in declared if item.required)
    whole = ", ".join(f"{item.name}=<{item.label}>" for item in declared)
    lines += ["", f"Example: {operation.name}({required})"]
    if whole != required:
        lines.append(f"With every operand: {operation.name}({whole})")
    return "\n".join(lines)


def reference(operation: OperationSpec, taxonomy: tuple = ()) -> str:
    """The entry plus the catalogue of codes this operation can return.

    This is what `help <operation>` answers with, in both poles.  Nothing in the surveyed
    sample ships an error catalogue up front, so leaving it in the F6-off description charged
    that pole for a component practice does not have; putting it behind `help` in the on pole
    only would have made the treated cell the one with more information, which is the opposite
    of what a disclosure factor may do (1.5c).
    """
    lines = [documentation(operation)]
    if operation.errors:
        described = {spec.error.code: spec.error for spec in taxonomy
                     if not spec.operation_names or operation.name in spec.operation_names}
        lines += ["", "Errors:"]
        for code in operation.errors:
            error = described.get(code)
            detail = f" - {error.message}" if error else ""
            precondition = f" Precondition: {error.precondition}" if error and error.precondition else ""
            lines.append(f"  {code}{detail}{precondition}")
    return "\n".join(lines)


def build_interface(surface: SuiteSurface, factors: FactorVector) -> InterfaceModel:
    """Mechanically apply all factors without inspecting suite content."""
    operations, composites = surface.operations, (surface.composites if factors.aggregation else ())
    # Two texts per operation, because they are reached differently. The entry is what a cell
    # carries up front; the reference adds the error catalogue and is what `help <operation>`
    # answers with in either pole, so no cell has a fact the other cannot ask for (1.5c).
    entries = {operation.name: documentation(operation) for operation in (*operations, *composites)}
    references = {operation.name: reference(operation, surface.error_taxonomy)
                  for operation in (*operations, *composites)}
    if factors.progressive_disclosure:
        # On: a one-line abstract with the full entry a `help <operation>` call away. Replacing
        # a description with the operation's own name deleted information rather than deferring
        # it, which is not the guideline and made F6-on strictly worse than F6-off.
        collapse = lambda item: item.model_copy(update={"description": _sentence(item.description)})
        operations, composites = tuple(map(collapse, operations)), tuple(map(collapse, composites))
    else:
        expand = lambda item: item.model_copy(update={"description": entries[item.name]})
        operations, composites = tuple(map(expand, operations)), tuple(map(expand, composites))
    return InterfaceModel(
        suite_id=surface.suite_id,
        factors=factors,
        operations=operations,
        renderer=RendererMetadata(
            response_format="toon" if factors.compaction else "json",
            actionable_errors=factors.actionable_errors,
            include_summaries=factors.summaries,
            include_hints=factors.hints,
        ),
        composites=composites,
        help_tree=surface.help_tree if factors.progressive_disclosure else (),
        documentation=references,
        error_taxonomy=surface.error_taxonomy,
    )


def operation_index(model: InterfaceModel) -> dict[str, object]:
    return {operation.name: operation for operation in model.operations}


def capability_operations(model: InterfaceModel) -> frozenset[str]:
    """The underlying engine capabilities, which every cell must expose identically.

    Composites are excluded because each one is reproducible from these, so a cell that has
    them can reach no state a cell without them cannot.  What F2 varies is how many turns and
    how much context that reachable state costs.
    """
    return frozenset(operation.name for operation in model.operations)
