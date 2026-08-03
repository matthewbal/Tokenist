"""The CLI's interface document, generated from the same declarations MCP publishes.

MCP injects every tool's name, description, and argument schema into the model's context
before the first turn. A CLI agent that has to buy the same facts with `--help` turns is
not being compared on transport, it is being charged for a harness choice, so the CLI arms
are given this document in their system prompt the way a real deployment ships one.

It is generated, never written: every operation, operand, type, and requirement in it comes
from `declaration.arguments`, which is also what the MCP tool list is built from. F6 governs
its prose exactly as it governs the MCP tool descriptions, because the descriptions it
prints are the ones the factor pass already collapsed.
"""

from spec.factors import InterfaceModel

from .declaration import Argument, arguments, describe, tool_names

PREAMBLE = """# tokenist

`tokenist` is a command-line program and is the interface to the {suite_id} workspace.

Every command takes named flags and prints its result to stdout. A failed command prints
its error and exits 1. Flags accept either spelling, `--order-id` or `--order_id`. Flags
shown in brackets are optional. A value written `a|b` accepts only those words, and a
value written `JSON array` takes a JSON literal as one argument.
"""

# Stated in both poles, because `help <command>` is where the error catalogue lives in both
# poles (1.5c). If only the disclosure cell were told the command existed, that cell could reach
# a fact the other could not, which is a capability difference rather than a disclosure one.
HELP = """## Help

Run `tokenist help <command>` for a command's full entry, including every error code it can
return, and `tokenist <command> --help` for its flags alone.
"""

DISCLOSURE = """Commands are also grouped into topics. Run `tokenist help` for the index and
`tokenist help <topic>` to drill into one.
"""


def operand(item: Argument) -> str:
    text = f"{item.flag} <{item.label}>"
    return text if item.required else f"[{text}]"


def usage(model: InterfaceModel, name: str) -> str:
    return " ".join(["tokenist", name, *(operand(item) for item in arguments(model, name))])


def interface_document(model: InterfaceModel) -> str:
    lines = [PREAMBLE.format(suite_id=model.suite_id), "## Commands", ""]
    for name in tool_names(model):
        description = describe(model, name)
        # The description is whatever the F6 pass left: a full entry when disclosure is off, a
        # one-line abstract when it is on. A multi-line entry is indented under its usage line
        # rather than flattened onto it, which is how the same text reads in MCP's tool list.
        lines.append(f"- `{usage(model, name)}`")
        head, *rest = description.splitlines()
        lines[-1] += f" - {head}"
        lines += [f"    {item}" if item else "" for item in rest]
    lines += ["", HELP]
    if model.help_tree:
        lines += [DISCLOSURE]
        lines += [f"- {node.name}: {node.summary}" for node in model.help_tree]
    return "\n".join(lines) + "\n"
