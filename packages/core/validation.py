"""Suite-generic argument validation at the engine boundary.

The engines used to read operands with `dict.get(name, default)`, which turns a misspelled
field into a silent no-op: `batch_update_stock` applied a delta of zero and reported OK, so
the agent was told its work succeeded, the state never moved, and the checker charged the
agent for the interface's own defect.  That breaks the invariant every suite doc states, that
a violation is a detectable error and never silent.

This runs identically in every cell and on both transports, so it is capability rather than
treatment.  F4 governs only how much context the resulting error carries.

Ranges (`minimum`, `maximum`, `minLength`) are deliberately not enforced here: the engines
clamp page sizes rather than refusing them, and turning a clamp into a rejection would change
what tasks are solvable rather than what the surface communicates.
"""

from typing import Any

_TYPES: dict[str, Any] = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
                          "object": dict, "array": list, "null": type(None)}


def declared_schemas(surface: Any) -> dict[str, dict[str, Any]]:
    """The input schema of every operation a surface declares, keyed by operation name.

    Composites are included: the engine implements them in every cell, so their operands are
    checked the same way, and only the interface decides whether a cell exposes them.
    """
    return {operation.name: operation.input_schema
            for operation in (*surface.operations, *surface.composites)}


def _type_names(schema: dict[str, Any]) -> list[str]:
    names = schema.get("type")
    return names if isinstance(names, list) else ([names] if names else [])


def _matches(schema: dict[str, Any], value: Any) -> bool:
    names = _type_names(schema)
    expected = tuple(_TYPES[name] for name in names if name in _TYPES)
    if not expected:
        return True
    if isinstance(value, bool) and "boolean" not in names:
        # `True` is an int in Python and nothing declares an integer meaning to accept one.
        return False
    return isinstance(value, expected)


def check_arguments(schema: dict[str, Any], value: Any, path: str = "") -> str | None:
    """Return the first violation as human-readable text, or None when the value conforms.

    The text names the offending field, because "which field" is the fact an agent needs and
    the fact the old silent default withheld.
    """
    if not schema:
        return None
    if not _matches(schema, value):
        return f"{path or 'value'} must be {' or '.join(_type_names(schema))}"
    if "enum" in schema and value not in schema["enum"]:
        return f"{path or 'value'} must be one of {', '.join(str(item) for item in schema['enum'])}"
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        # An undeclared name is reported before a missing required one, because when both
        # hold the undeclared name is almost always the misspelling that caused the other,
        # and naming it alongside the declared set is what tells the agent the real field.
        if schema.get("additionalProperties") is False:
            for name in sorted(value.keys() - properties.keys()):
                return (f"{path + '.' if path else ''}{name} is not an operand of this operation; "
                        f"the declared ones are {', '.join(sorted(properties))}")
        for name in sorted(set(schema.get("required", ())) - value.keys()):
            return f"{path + '.' if path else ''}{name} is required"
        for name, item in value.items():
            if name in properties:
                found = check_arguments(properties[name], item, f"{path + '.' if path else ''}{name}")
                if found:
                    return found
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            found = check_arguments(schema["items"], item, f"{path or 'items'}[{index}]")
            if found:
                return found
    return None
