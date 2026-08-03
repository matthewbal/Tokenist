"""Typer CLI adapter generated from an InterfaceModel."""

import enum
import inspect
import json
import os
from typing import Any

from packages.core.store import connect

from .declaration import Argument, arguments, describe, tool_names
from .execution import Execution, Executor, record_exposure
from .rendering import help_index, help_topic

_SCALARS = {"integer": int, "number": float, "boolean": bool, "string": str}


def invoke_in_process(executor: Executor, connection: Any, operation: str, arguments: dict[str, Any] | None = None) -> Execution:
    return executor.invoke(connection, operation, arguments)


def _annotation(item: Argument) -> Any:
    """The click-side annotation for one declared operand.

    Containers and multi-typed scalars arrive as text and are converted afterwards, because
    click has no equivalent of either; everything else is a real type, so the command's own
    help states it and click rejects the wrong one without spending an engine call.
    """
    if item.enum_values:
        base: Any = enum.Enum(item.name, {value: value for value in item.enum_values})
    else:
        scalars = [name for name in item.type_names if name in _SCALARS]
        base = _SCALARS[scalars[0]] if len(scalars) == 1 and not item.structured else str
    return base if item.required else base | None


def _convert(item: Argument, value: Any) -> Any:
    """Recover the declared type from what click could carry.

    A multi-typed operand is deliberately left as the text it arrived as: every such
    schema also admits a string, and guessing a narrower type here would make the same
    call reach the engine differently through the two transports.
    """
    if isinstance(value, enum.Enum):
        return value.value
    if item.structured and isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON for {item.flag}: {error}") from None
    return value


def _parameter(item: Argument, option: Any) -> inspect.Parameter:
    annotation = _annotation(item)
    # Both spellings are accepted because agents reach for either, and a rejected spelling
    # buys a retry turn that MCP's named arguments never charge for.
    names = [item.flag] + ([f"--{item.name}"] if "_" in item.name else [])
    # The metavar is the document's own type notation, so `--help` and the interface
    # document state the operand identically rather than in two dialects.
    default = option(... if item.required else None, *names, metavar=f"<{item.label}>")
    return inspect.Parameter(item.name, inspect.Parameter.KEYWORD_ONLY, annotation=annotation, default=default)


def create_app(model: Any, engine: Any) -> Any:
    import typer

    # The index is stated in both poles (1.5c). With F6 off it is the single `<operation>` row,
    # which is how that cell reaches the error catalogue; with F6 on it is the topic tree as well.
    index = help_index(model)
    app_help = model.suite_id + ("\n\n" + "\n".join(f"{x['name']}: {x['summary']}" for x in index) if index else "")
    # Plain click formatting, not rich: the boxed layout costs the agent tokens on every
    # help turn and differs from nothing the factors are meant to vary.
    app = typer.Typer(help=app_help, no_args_is_help=True, rich_markup_mode=None, add_completion=False)
    executor = Executor(model, engine)

    def make_command(operation_name: str) -> Any:
        declared = arguments(model, operation_name)
        def command(**supplied: Any) -> None:
            try:
                payload = {item.name: _convert(item, supplied[item.name])
                           for item in declared if supplied.get(item.name) is not None}
                with connect(os.environ["TOKENIST_DB"]) as connection:
                    execution = executor.invoke(connection, operation_name, payload)
            except ValueError as error:
                # Word for word what the MCP SDK reports, so a rejected call reads the same
                # in both transports. Letting this escape printed a Python traceback that
                # disclosed the harness source paths to the agent.
                typer.echo(f"Error executing tool {operation_name}: {error}", err=True)
                raise typer.Exit(1) from None
            typer.echo("\n".join(execution.rendered))
        parameters = [_parameter(item, typer.Option) for item in declared]
        command.__signature__ = inspect.Signature(parameters)  # type: ignore[attr-defined]
        command.__annotations__ = {item.name: parameter.annotation for item, parameter in zip(declared, parameters)}
        return command

    for name in tool_names(model):
        app.command(name=name, help=describe(model, name))(make_command(name))
    def help_command(topic: str = typer.Argument(None, help="A topic name from the index.")) -> None:
        """Show one operation's full entry, including every error code it can return. With no topic, list the topics available."""
        with connect(os.environ["TOKENIST_DB"]) as connection:
            record_exposure(connection, {"f6_help_calls": 1})
        typer.echo(json.dumps(help_topic(model, topic) if topic else help_index(model)))
    app.command(name="help")(help_command)
    return app
