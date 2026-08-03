"""Argument declarations derived mechanically from the operation schemas.

Both transports are emitted from this one derivation. MCP publishes it as each tool's
`inputSchema`, the CLI publishes it as flags and as the generated interface document, so
the CLI's document restates what MCP already injects rather than adding to it.
"""

from dataclasses import dataclass
from functools import reduce
from typing import Any, Literal

from spec.factors import InterfaceModel
from spec.surface import OperationSpec

# JSON Schema subset the surfaces actually use, mapped to the annotations both a pydantic
# model (MCP) and click (CLI) understand.
_PYTHON: dict[str, Any] = {"string": str, "integer": int, "number": float, "boolean": bool,
                           "object": dict[str, Any], "array": list[Any], "null": type(None)}
_LABEL = {"string": "string", "integer": "integer", "number": "number", "boolean": "boolean",
          "object": "JSON object", "array": "JSON array", "null": "null"}


@dataclass(frozen=True)
class Argument:
    """One declared operand of a command or tool."""

    name: str
    schema: dict[str, Any]
    required: bool

    @property
    def flag(self) -> str:
        return "--" + self.name.replace("_", "-")

    @property
    def type_names(self) -> tuple[str, ...]:
        names = self.schema.get("type", "string")
        return tuple(names) if isinstance(names, list) else (names,)

    @property
    def enum_values(self) -> tuple[str, ...]:
        return tuple(str(value) for value in self.schema.get("enum", ()))

    @property
    def structured(self) -> bool:
        """Whether the value is a container, and therefore given to the CLI as JSON text."""
        return not self.enum_values and bool({"array", "object"} & set(self.type_names))

    @property
    def label(self) -> str:
        if self.enum_values:
            return "|".join(self.enum_values)
        if self.structured:
            return _structured_label(self.schema)
        return "|".join(_LABEL.get(name, name) for name in self.type_names if name != "null")

    @property
    def annotation(self) -> Any:
        """The MCP-side annotation, including the optionality the schema declares."""
        if self.enum_values:
            base: Any = Literal[self.enum_values]
        else:
            base = reduce(lambda left, right: left | right,
                          [_PYTHON.get(name, str) for name in self.type_names])
        return base if self.required else base | None

    @property
    def json_schema(self) -> dict[str, Any]:
        """The whole declared schema, which for a container includes its item shape.

        Collapsing this to a bare container type is what made `batch_update_stock`'s
        `delta` invisible to every agent in every cell: the operand was declared, the
        fields inside it were not, and both transports rendered the same blank.
        """
        schema = dict(self.schema)
        if not self.required and "null" not in self.type_names:
            schema = {"anyOf": [schema, {"type": "null"}], "default": None}
        return schema

    @property
    def field_names(self) -> frozenset[str]:
        """Every field name reachable inside this operand, the operand itself included."""
        return frozenset({self.name}) | _reachable_names(self.schema)


def _reachable_names(schema: dict[str, Any]) -> frozenset[str]:
    """Field names declared anywhere inside a schema, however deeply nested."""
    found: set[str] = set()
    for key, value in schema.get("properties", {}).items():
        found.add(key)
        found |= _reachable_names(value)
    items = schema.get("items")
    if isinstance(items, dict):
        found |= _reachable_names(items)
    return frozenset(found)


def _field_label(name: str, schema: dict[str, Any], required: bool) -> str:
    names = schema.get("type", "string")
    names = names if isinstance(names, list) else [names]
    if schema.get("enum"):
        text = "|".join(str(value) for value in schema["enum"])
    elif "object" in names or "array" in names:
        text = _structured_label(schema)
    else:
        text = "|".join(_LABEL.get(item, item) for item in names if item != "null")
    return f"{name}:{text}" if required else f"[{name}:{text}]"


def _structured_label(schema: dict[str, Any]) -> str:
    """A container's shape written out, so its item fields are named rather than implied."""
    names = schema.get("type", "object")
    names = names if isinstance(names, list) else [names]
    if "array" in names:
        items = schema.get("items")
        inner = _structured_label(items) if isinstance(items, dict) else "value"
        return f"JSON array of {inner}"
    properties = schema.get("properties") or {}
    if not properties:
        return "JSON object"
    required = set(schema.get("required", ()))
    body = ", ".join(_field_label(name, value, name in required) for name, value in properties.items())
    return "{" + body + "}"


def specification(model: InterfaceModel, name: str) -> OperationSpec:
    """The one operation a tool name denotes, base or composite."""
    for operation in (*model.operations, *model.composites):
        if operation.name == name:
            return operation
    raise KeyError(name)


def item_fields(argument: Argument) -> tuple[tuple[str, str, bool], ...]:
    """The fields inside a container operand, one level down, as (name, label, required).

    A container's shape is attested practice - GitHub publishes the nested schema of every
    structured parameter - and it is the operand block's largest honest component, so F6's off
    pole writes it out a field a line rather than folding it into one bracketed label (1.5c).
    """
    schema = argument.schema
    names = schema.get("type", "object")
    names = names if isinstance(names, list) else [names]
    if "array" in names:
        items = schema.get("items")
        schema = items if isinstance(items, dict) else {}
    properties = schema.get("properties") or {}
    required = set(schema.get("required", ()))
    return tuple((name, _field_type(value), name in required) for name, value in properties.items())


def _field_type(schema: dict[str, Any]) -> str:
    names = schema.get("type", "string")
    names = names if isinstance(names, list) else [names]
    if schema.get("enum"):
        return "|".join(str(value) for value in schema["enum"])
    if {"object", "array"} & set(names):
        return _structured_label(schema)
    return "|".join(_LABEL.get(item, item) for item in names if item != "null")


def operation_arguments(operation: OperationSpec) -> tuple[Argument, ...]:
    """The operands one operation declares, in schema order."""
    schema = operation.input_schema
    required = set(schema.get("required", ()))
    return tuple(Argument(name=key, schema=item, required=key in required)
                 for key, item in schema.get("properties", {}).items())


def arguments(model: InterfaceModel, name: str) -> tuple[Argument, ...]:
    """The operands one command or tool declares, in schema order.

    A composite declares its own operands like any other operation.  While composites were
    op-sequence recipes this had to union the steps' schemas and broadcast values across them,
    which is a calling convention no real aggregated tool uses.
    """
    return operation_arguments(specification(model, name))


def tool_names(model: InterfaceModel) -> tuple[str, ...]:
    return tuple([operation.name for operation in model.operations] +
                 [recipe.name for recipe in model.composites])


def declared_field_names(model: InterfaceModel, name: str) -> frozenset[str]:
    """Every operand and nested field name one command or tool declares.

    The parity test compares this against what each transport actually renders, so a
    field the declaration knows about and a transport drops fails the build.
    """
    declared = arguments(model, name)
    return frozenset().union(frozenset(), *(item.field_names for item in declared))


def describe(model: InterfaceModel, name: str) -> str:
    return specification(model, name).description
