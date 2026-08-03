import asyncio
import json
import os
import re
import sqlite3

import pytest
from typer.testing import CliRunner

from packages.analysis.design_matrix import ALL_OFF, ALL_ON
from packages.core.determinism import frozen_utc_timestamp
from packages.core.store import canonical_dump
from packages.harness.registry import SUITES
from packages.interface.cli import create_app
from packages.interface.construction import build_interface
from packages.interface.declaration import declared_field_names, tool_names
from packages.interface.document import interface_document, usage
from packages.interface.mcp import create_server
from packages.suites.inventory_ops import InventoryOpsEngine, SURFACE, generate
from spec.factors import FactorVector


def make_db(path, seed=9):
    c=sqlite3.connect(path,isolation_level=None); c.row_factory=sqlite3.Row; generate(c,seed); c.close()


def test_real_cli_and_registered_fastmcp_tools_are_equivalent(tmp_path, monkeypatch):
    cli_db,mcp_db=tmp_path/'cli.sqlite',tmp_path/'mcp.sqlite'; make_db(cli_db); make_db(mcp_db)
    factors=FactorVector(progressive_disclosure=True)
    model=build_interface(SURFACE,factors); engine=InventoryOpsEngine(frozen_utc_timestamp(9).isoformat())
    app=create_app(model,engine); runner=CliRunner()
    monkeypatch.setenv('TOKENIST_DB',str(cli_db))
    help_result=runner.invoke(app,['--help'])
    assert help_result.exit_code==0 and 'orders' in help_result.stdout
    for key,value in [('one','1'),('two','2')]:
        result=runner.invoke(app,['record_report','--key',key,'--value',value])
        assert result.exit_code==0, result.stderr
    server=create_server(model,engine)
    assert server._tool_manager.get_tool('help') is not None
    monkeypatch.setenv('TOKENIST_DB',str(mcp_db))
    async def replay():
        help_value=await server._tool_manager.call_tool('help',{})
        assert help_value
        for key,value in [('one','1'),('two','2')]:
            assert await server._tool_manager.call_tool('record_report',{'key':key,'value':value})
    asyncio.run(replay())
    a=sqlite3.connect(cli_db); b=sqlite3.connect(mcp_db)
    a.row_factory=sqlite3.Row; b.row_factory=sqlite3.Row
    # Transport output differs, but calls reaching the engine and durable state do not.
    assert list(a.execute('select record from tokenist_events order by sequence')) == list(b.execute('select record from tokenist_events order by sequence'))
    assert canonical_dump(a)==canonical_dump(b)

def test_rejected_cli_call_reports_like_mcp_instead_of_a_traceback(tmp_path, monkeypatch):
    """A raw traceback would leak harness source paths to the agent and break F4 parity."""
    db=tmp_path/'cli.sqlite'; make_db(db)
    model=build_interface(SURFACE,FactorVector()); engine=InventoryOpsEngine(frozen_utc_timestamp(9).isoformat())
    runner=CliRunner()
    monkeypatch.setenv('TOKENIST_DB',str(db))
    # Malformed flags are click's to reject, and it does so before the engine is reached.
    for arguments in (['record_report','--key','one'],['record_report','--key','one','--value','1','--nope','2']):
        result=runner.invoke(create_app(model,engine),arguments)
        combined=result.stdout+(result.stderr or '')
        assert result.exit_code==2 and 'Traceback' not in combined and 'packages/interface' not in combined
    # A value click cannot type-check still fails at the boundary, worded as MCP words it.
    result=runner.invoke(create_app(model,engine),['batch_update_stock','--items','not json'])
    combined=result.stdout+(result.stderr or '')
    assert result.exit_code==1
    assert 'Error executing tool batch_update_stock:' in combined
    assert 'Traceback' not in combined and 'packages/interface' not in combined


def _documented_surface(model):
    """What a CLI agent is told, read back out of the document it is actually given."""
    surface={}
    for line in interface_document(model).splitlines():
        match=re.match(r"- `tokenist (\w+)([^`]*)`", line)
        if not match: continue
        surface[match.group(1)]={flag.replace('-','_'):{'required':bracket!='[','label':label}
                                 for bracket,flag,label in re.findall(r"(\[?)--([\w-]+) <([^>]+)>", match.group(2))}
    return surface


def _declared_schemas(model, engine):
    schemas={}
    for tool in asyncio.run(create_server(model,engine).list_tools()):
        if tool.name=='help': continue
        required=set(tool.inputSchema.get('required',()))
        schemas[tool.name]={key:{'required':key in required,'schema':value}
                            for key,value in tool.inputSchema['properties'].items()}
    return schemas


def _enum_values(schema):
    for candidate in (schema,*schema.get('anyOf',())):
        if 'enum' in candidate: return set(candidate['enum'])
    return None


@pytest.mark.parametrize('suite_name',sorted(SUITES))
@pytest.mark.parametrize('factors',[ALL_OFF,ALL_ON],ids=['all-off','all-on'])
def test_the_cli_document_declares_exactly_what_mcp_declares(suite_name,factors):
    """Parity 4: the CLI's document is a restatement of the injected schemas, not an addition.

    This is the test that answers "the CLI arm secretly knew more". Both sides come from the
    same declarations, so a divergence means one transport was handed a fact the other was not.
    """
    suite=SUITES[suite_name]
    model=build_interface(suite.surface,factors)
    documented=_documented_surface(model)
    declared=_declared_schemas(model,suite.engine(frozen_utc_timestamp(0).isoformat()))
    assert documented.keys()==declared.keys()
    for name,arguments in declared.items():
        assert documented[name].keys()==arguments.keys(), name
        for key,item in arguments.items():
            assert documented[name][key]['required']==item['required'], f"{name}.{key}"
            values=_enum_values(item['schema'])
            if values: assert set(documented[name][key]['label'].split('|'))==values, f"{name}.{key}"
    # F6 is the only thing that changes how much of it is prose, exactly as it does for MCP.
    # The drill-down itself is stated in both poles, because the error catalogue sits
    # behind it in both; what F6 adds is the topic index over it.
    document=interface_document(model)
    assert 'tokenist help <command>' in document
    assert ('tokenist help <topic>' in document)==bool(model.help_tree)


def _schema_field_names(schema):
    """Every property name reachable in a rendered JSON schema, at any nesting depth."""
    found=set()
    if isinstance(schema,dict):
        for key,value in (schema.get('properties') or {}).items():
            found.add(key); found|=_schema_field_names(value)
        for branch in ('items',*schema.get('anyOf',())):
            found|=_schema_field_names(schema.get(branch) if isinstance(branch,str) else branch)
    return found


@pytest.mark.parametrize('suite_name',sorted(SUITES))
@pytest.mark.parametrize('factors',[ALL_OFF,ALL_ON],ids=['all-off','all-on'])
def test_every_nested_operand_field_is_named_by_both_transports(suite_name,factors):
    """Parity 5: a field an operation requires must be visible, not merely declared.

    `batch_update_stock` took items of `{warehouse_id, product_id, delta}` and both
    transports rendered the operand as a bare array, so no agent in any Stage 1 cell was
    ever told `delta` existed. Every agent guessed `qty`, and four templates were
    unwinnable by construction. Declaring the operand is not the same as declaring what
    goes in it, and this clause is what makes the difference fail the build.
    """
    suite=SUITES[suite_name]
    model=build_interface(suite.surface,factors)
    declared=_declared_schemas(model,suite.engine(frozen_utc_timestamp(0).isoformat()))
    for name in tool_names(model):
        expected=declared_field_names(model,name)
        assert expected<=_schema_field_names({'properties':{k:v['schema'] for k,v in declared[name].items()}}), name
        # Flags print in their dashed spelling; the underscored one is accepted too.
        line=usage(model,name).replace('-','_')
        for field in expected:
            assert field in line, f"the cli document never names {name}.{field}"


def test_the_batch_item_fields_are_named_rather_than_left_to_a_guess():
    """The silently-ignored-operand regression, stated as the smallest fact that would have caught it."""
    model=build_interface(SURFACE,FactorVector())
    assert 'delta' in usage(model,'batch_update_stock')
    schema=asyncio.run(create_server(model,InventoryOpsEngine(frozen_utc_timestamp(0).isoformat())).list_tools())
    items=next(t for t in schema if t.name=='batch_update_stock').inputSchema['properties']['items']
    assert set(items['items']['properties'])=={'warehouse_id','product_id','delta'}


def test_a_composite_is_one_operation_with_its_own_operands_in_both_transports(tmp_path, monkeypatch):
    """Aggregation must not cost an agent a calling convention neither transport uses.

    A composite is an engine operation, so it declares its own operands and takes them the
    way every other operation does: named arguments on MCP, flags on the CLI.
    """
    cli_db,mcp_db=tmp_path/'cli.sqlite',tmp_path/'mcp.sqlite'; make_db(cli_db); make_db(mcp_db)
    model=build_interface(SURFACE,FactorVector(aggregation=True))
    engine=InventoryOpsEngine(frozen_utc_timestamp(9).isoformat())
    assert 'allocate_orders' in tool_names(model) and 'allocate_orders' not in tool_names(build_interface(SURFACE,ALL_OFF))
    arguments={'order_ids':['ord_0001','ord_0002']}
    monkeypatch.setenv('TOKENIST_DB',str(cli_db))
    result=CliRunner().invoke(create_app(model,engine),['allocate_orders','--order-ids',json.dumps(arguments['order_ids'])])
    assert result.exit_code==0, result.stderr
    monkeypatch.setenv('TOKENIST_DB',str(mcp_db))
    server=create_server(model,engine)
    assert asyncio.run(server._tool_manager.call_tool('allocate_orders',arguments))
    a=sqlite3.connect(cli_db); b=sqlite3.connect(mcp_db)
    a.row_factory=sqlite3.Row; b.row_factory=sqlite3.Row
    assert list(a.execute('select record from tokenist_events order by sequence')) == list(b.execute('select record from tokenist_events order by sequence'))
    assert canonical_dump(a)==canonical_dump(b)
