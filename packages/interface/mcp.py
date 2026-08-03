"""Official MCP SDK stdio adapter generated from an InterfaceModel."""

import inspect
import os
from typing import Annotated, Any

from pydantic import Field

from packages.core.store import connect

from .declaration import arguments, describe, tool_names
from .execution import Execution, Executor, record_exposure
from .rendering import help_index, help_topic


def invoke_in_process(executor: Executor, connection: Any, operation: str, arguments: dict[str, Any] | None = None) -> Execution:
    return executor.invoke(connection, operation, arguments)


def _annotation(item: Any) -> Any:
    """The MCP-side annotation, carrying the operand's whole declared schema.

    A container annotated only as its Python container type publishes `{"type": "array"}`
    and nothing about what belongs in each element, which is how `batch_update_stock`'s
    `delta` stayed invisible. The declared schema is attached verbatim instead, so the
    injected tool list names every item field exactly as the CLI's document does.
    """
    if not item.structured:
        return item.annotation
    schema = item.json_schema

    def replace(generated: dict[str, Any]) -> None:
        generated.clear()
        generated.update(schema)

    return Annotated[item.annotation, Field(json_schema_extra=replace)]


def create_server(model: Any, engine: Any) -> Any:
    from mcp.server.fastmcp import FastMCP

    server = FastMCP(model.suite_id)
    executor = Executor(model, engine)
    def make_tool(operation_name: str) -> Any:
        # The signature is built from the declared schema rather than taking one opaque
        # object, so the tool list injected into the model's context names every operand
        # and its type. That declaration is what the CLI's interface document restates.
        declared = arguments(model, operation_name)
        def tool(**supplied: Any) -> list[str]:
            with connect(os.environ["TOKENIST_DB"]) as connection:
                return list(executor.invoke(connection, operation_name, supplied).rendered)
        parameters = [inspect.Parameter(item.name, inspect.Parameter.KEYWORD_ONLY,
                                        annotation=_annotation(item),
                                        default=inspect.Parameter.empty if item.required else None)
                      for item in declared]
        tool.__signature__ = inspect.Signature(parameters)  # type: ignore[attr-defined]
        tool.__annotations__ = {item.name: _annotation(item) for item in declared}
        tool.__name__ = operation_name
        tool.__doc__ = describe(model, operation_name)
        return tool

    for name in tool_names(model):
        server.tool(name=name)(make_tool(name))
    # `help` is offered in both poles (1.5c). What F6 varies is how much of an operation's entry
    # a cell carries up front, not whether the entry can be asked for: the error catalogue sits
    # behind this call in either cell, because no surveyed server ships one up front and a cell
    # that could reach facts the other could not would be a capability difference, not a
    # disclosure one.
    def help(topic: str | None = None) -> Any:
        """Show one operation's full entry, including every error code it can return. With no topic, list the topics available."""
        with connect(os.environ["TOKENIST_DB"]) as connection:
            record_exposure(connection, {"f6_help_calls": 1})
        return help_topic(model, topic) if topic else help_index(model)
    server.tool(name="help")(help)
    return server


def run_stdio(model: Any, engine: Any) -> None:
    create_server(model, engine).run(transport="stdio")
