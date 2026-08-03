"""Emit the only file a blinded derivation session is allowed to read.

Used for 1.3 (the composite provenance) and available for 5.2 (the held-out families). The point
is that the context is generated rather than curated, so what a blinded session saw is
reproducible and auditable instead of being a claim in a document.

It carries the stored schema, the base operations with their operands, and the error codes. It
carries no task, no checker, no reference path, no generator, and no note about difficulty.

    python -m scripts.blinded_context > context.md
"""

from __future__ import annotations

from packages.harness.registry import SUITES

SCHEMAS = {
    "customer_support": "packages.suites.customer_support.generator",
    "incident_alerting": "packages.suites.incident_alerting.generator",
    "inventory_ops": "packages.suites.inventory_ops.generator",
}


def _schema(suite_name: str) -> str:
    from importlib import import_module
    return import_module(SCHEMAS[suite_name]).SCHEMA.strip()


def context() -> str:
    lines = ["# Blinded context: three enterprise suites, their stored data and their base operations",
             "",
             "This is the whole of what you may use. It contains no benchmark tasks, no checkers, no",
             "test data, and no notes about which operations agents find hard.",
             ""]
    for name in sorted(SUITES):
        surface = SUITES[name].surface
        lines += [f"## Suite `{name}`: {surface.description}", "", "### Stored data", "", "```sql",
                  _schema(name), "```", "",
                  "### Base operations (one per operation, no composites listed)", ""]
        for operation in surface.operations:
            properties = (operation.input_schema or {}).get("properties", {})
            required = set((operation.input_schema or {}).get("required", []))
            operands = ", ".join(f"{key}{'*' if key in required else ''}" for key in properties)
            kind = "[mutating]" if operation.mutating else "[read]"
            lines.append(f"- `{operation.name}({operands})` {kind} - {operation.description}")
        codes = sorted({code for operation in surface.operations for code in operation.errors})
        lines += ["", "### Error codes this suite can raise", "",
                  ", ".join(f"`{code}`" for code in codes) or "none declared", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    print(context())
