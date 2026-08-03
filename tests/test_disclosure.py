"""F6: the off condition is a surface worth collapsing, and the on condition defers rather than deletes.

Ten to sixteen tools with one-line descriptions is below the regime where disclosure can help,
and F6-on used to replace each description with the operation's own name, which deletes
information instead of moving it behind `help`. Option 1 of the work order was taken: grow the
declared surface to what a real deployment ships, and let F6-on collapse it to an abstract with
drill-down.
"""

import asyncio

import pytest
from typer.testing import CliRunner

from packages.core.determinism import frozen_utc_timestamp
from packages.harness.registry import SUITES
from packages.interface.cli import create_app
from packages.interface.construction import build_interface, capability_operations
from packages.interface.declaration import describe, tool_names
from packages.interface.document import interface_document
from packages.interface.rendering import help_index, help_topic
from spec.factors import FactorVector

OFF, ON = FactorVector(), FactorVector(progressive_disclosure=True)


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_the_declared_surface_costs_materially_more_with_disclosure_off(suite_name):
    surface = SUITES[suite_name].surface
    off, on = build_interface(surface, OFF), build_interface(surface, ON)
    off_document, on_document = interface_document(off), interface_document(on)
    assert off_document.count("\n") > 100, "the off surface is too small for disclosure to trade against"
    assert len(off_document.encode()) > 2 * len(on_document.encode())
    assert capability_operations(off) == capability_operations(on)


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_disclosure_defers_the_entry_rather_than_deleting_it(suite_name):
    surface = SUITES[suite_name].surface
    off, on = build_interface(surface, OFF), build_interface(surface, ON)
    index = help_index(on)
    assert index and index[-1]["name"] == "<operation>"
    for name in tool_names(on):
        abstract = describe(on, name)
        assert abstract != name, "the on condition must be an abstract, not the operation's own name"
        assert abstract.count("\n") == 0 and abstract.endswith(".")
        # Whatever the collapsed surface withheld is recoverable in one help call, and it
        # opens with exactly what the off surface carried up front.
        recovered = help_topic(on, name)["documentation"]
        assert recovered.startswith(describe(off, name))
        assert abstract.rstrip(".") in recovered and "Operands:" in recovered


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_the_error_catalogue_sits_behind_help_in_both_poles(suite_name):
    """1.5c: no surveyed server ships an error catalogue up front, so neither pole does.

    Both halves matter.  Leaving it in the off pole's description charged that pole for a
    component practice does not ship, which is where a large part of its magnitude came from;
    and if `help` existed only in the on pole, the treated cell would be the one able to reach
    a fact the untreated cell could not, which is a capability difference wearing a factor's
    name rather than a disclosure treatment.
    """
    surface = SUITES[suite_name].surface
    for factors in (OFF, ON):
        model = build_interface(surface, factors)
        declared = {item.name: item.errors for item in (*model.operations, *model.composites)}
        for name in tool_names(model):
            assert "Errors:" not in describe(model, name)
            recovered = help_topic(model, name)["documentation"]
            assert "Errors:" in recovered, f"{name}: no catalogue behind help at F6={factors.progressive_disclosure}"
            assert all(code in recovered for code in declared[name])


def test_an_agent_can_recover_the_entry_through_the_cli_help_command(tmp_path, monkeypatch):
    suite = SUITES["inventory_ops"]
    database = tmp_path / "suite.sqlite"
    import sqlite3
    connection = sqlite3.connect(database, isolation_level=None)
    connection.row_factory = sqlite3.Row
    suite.generate(connection, 9)
    connection.close()
    monkeypatch.setenv("TOKENIST_DB", str(database))
    model = build_interface(suite.surface, ON)
    engine = suite.engine(frozen_utc_timestamp(9).isoformat())
    runner = CliRunner()
    result = runner.invoke(create_app(model, engine), ["help", "get_stock"])
    assert result.exit_code == 0 and "Operands:" in result.stdout and "page_size" in result.stdout


def test_the_mcp_tool_list_carries_the_same_abstract_the_document_does():
    suite = SUITES["inventory_ops"]
    from packages.interface.mcp import create_server
    model = build_interface(suite.surface, ON)
    engine = suite.engine(frozen_utc_timestamp(9).isoformat())
    tools = {tool.name: tool.description for tool in asyncio.run(create_server(model, engine).list_tools())}
    for name in tool_names(model):
        assert tools[name].strip() == describe(model, name)
