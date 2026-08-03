import hashlib, json, os, stat
from datetime import UTC, datetime, timedelta

import pytest

from packages.analysis.design_matrix import ALL_ON
from packages.harness.execution import AuthError, _assert_tool_surface, _classify, run_queue
from packages.harness.export import export_campaign
from packages.harness.planning import GuardError, plan
from packages.harness.store import CampaignStore
from packages.harness.usage import parse_usage


def test_usage_object_array_ndjson_and_missing_zero():
    result = {"type":"result","num_turns":2,"usage":{"input_tokens":0,"output_tokens":3,"cache_creation_input_tokens":4,"cache_read_input_tokens":5}}
    for text in (json.dumps(result), json.dumps([{"type":"assistant"},result]), "{}\n"+json.dumps(result)):
        usage=parse_usage(text); assert usage.usage_parsed and usage.input_tokens == 0
        assert usage.cache_creation_input_tokens == 4 and usage.cache_read_input_tokens == 5
        assert usage.imputed_cost_usd is not None
    missing=parse_usage('{"type":"result"}')
    assert not missing.usage_parsed and missing.input_tokens is None


def test_imputed_cost_matches_the_pricing_snapshot():
    """Cost is imputed from token counts, so the arithmetic itself has to be checked."""
    from packages.harness.usage import PRICING_SNAPSHOT
    result={"type":"result","num_turns":3,"usage":{"input_tokens":1_000_000,"output_tokens":1_000_000,
            "cache_creation_input_tokens":1_000_000,"cache_read_input_tokens":1_000_000}}
    haiku=PRICING_SNAPSHOT["models"]["haiku"]
    # A million of each class costs exactly the four per-million rates added together.
    assert parse_usage(json.dumps(result),model="haiku").imputed_cost_usd == pytest.approx(sum(haiku.values()))
    assert haiku["cache_creation"] == pytest.approx(haiku["input"]*1.25)
    assert haiku["cache_read"] == pytest.approx(haiku["input"]*0.1)
    realistic=parse_usage(json.dumps({"type":"result","usage":{"input_tokens":12_000,"output_tokens":1_500,
        "cache_creation_input_tokens":8_000,"cache_read_input_tokens":140_000}}),model="haiku")
    assert realistic.imputed_cost_usd == pytest.approx((12_000*1.0+1_500*5.0+8_000*1.25+140_000*0.1)/1e6)
    assert realistic.pricing_label == "imputed"


def test_enqueue_is_deterministic_and_stale_resume(tmp_path):
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    one=specs[:1]
    assert store.enqueue(one)==1 and store.enqueue(one)==0
    row=store.claim(); assert row["status"] == "running"
    old=(datetime.now(UTC)-timedelta(hours=2)).isoformat()
    store.db.execute("UPDATE runs SET started_at=?",(old,))
    assert store.reset_stale(60)==1 and store.counts()=={"queued":1}


def test_guards_and_prompt_hash(tmp_path):
    with pytest.raises(GuardError): plan("shakeout", ["inventory_ops"], max_runs=1)
    store=CampaignStore(tmp_path/"c.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    bad=dict(specs[0],prompt_sha256="0"*64)
    with pytest.raises(ValueError): store.enqueue([bad])


def test_export(tmp_path):
    store=CampaignStore(tmp_path/"campaign.sqlite")
    paths=export_campaign(store,tmp_path/"out")
    assert {p.name for p in paths} == {"overview.json","runs.json","cells.json"}
    assert json.loads((tmp_path/"out/overview.json").read_text())["total"] == 0


def test_fake_claude_execution_persists(tmp_path):
    fake=tmp_path/"claude"
    fake.write_text('#!/usr/bin/python3\nimport json\nprint(json.dumps({"type":"result","num_turns":1,"usage":{"input_tokens":2,"output_tokens":3,"cache_creation_input_tokens":0,"cache_read_input_tokens":1}}))\n')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store.enqueue(specs[:1]); run_queue(store,claude=str(fake),timeout=120)
    row=store.db.execute("SELECT * FROM runs").fetchone()
    assert row["status"] == "finished" and row["final_snapshot"]
    assert store.db.execute("SELECT usage_parsed FROM usage").fetchone()[0] == 1
    assert store.db.execute("SELECT count(*) FROM transcripts").fetchone()[0] == 1
    assert store.db.execute("SELECT outcome FROM attempt_outcomes").fetchone()[0] == "finished"


def test_cli_run_exposes_command_and_records_first_pass(tmp_path):
    fake=tmp_path/"claude"
    # The order comes out of the prompt, because since 2.5 which order carries the standing
    # allocation is drawn per seed rather than always being `ord_0004`.
    fake.write_text('''#!/usr/bin/python3
import json, re, subprocess, sys
order = re.search(r"ord_\\d+", " ".join(sys.argv)).group(0)
command = f"tokenist deallocate_order --order-id {order}"
subprocess.run(command, shell=True, check=True, capture_output=True, text=True)
print(json.dumps({"type":"assistant","message":{"usage":{"input_tokens":11,"output_tokens":2},"content":[{"type":"tool_use","name":"Bash","input":{"command":command}}]}}))
print(json.dumps({"type":"result","num_turns":1,"usage":{"input_tokens":11,"output_tokens":2}}))
''')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    cli=next(spec for spec in specs if spec["transport"] == "cli" and spec["task"] == "inventory.deallocate")
    store.enqueue([cli]); run_queue(store,claude=str(fake),timeout=120)
    row=store.db.execute("SELECT checker_passed,first_pass_call_index,first_pass_tokens,tool_calls FROM runs").fetchone()
    # 11 context tokens, not 13: output is reported per run only, because each assistant
    # message's own output count is a mid-stream snapshot that cannot be placed on the curve.
    assert tuple(row) == (1,1,11,1)
    evaluation=store.db.execute("SELECT call_index,passed,token_count FROM checker_evals").fetchone()
    assert tuple(evaluation) == (1,1,11)


def test_a_run_records_the_dose_of_treatment_it_actually_rendered(tmp_path):
    """Without this a null and a zero dose are the same row.

    Stage 1 could not say whether F1 removed a byte, whether a hint ever rendered, or
    whether any agent called a composite, so six nulls were uninterpretable. The counters
    are written by the interface as it renders and copied out with the rest of the run.
    """
    fake=tmp_path/"claude"
    fake.write_text('''#!/usr/bin/python3
import json, subprocess
command = "tokenist list_orders --status pending | head -5"
subprocess.run(command, shell=True, check=True, capture_output=True, text=True)
print(json.dumps({"type":"assistant","message":{"id":"m1","usage":{"input_tokens":11,"output_tokens":2},"content":[{"type":"tool_use","name":"Bash","input":{"command":command}}]}}))
print(json.dumps({"type":"result","num_turns":1,"usage":{"input_tokens":11,"output_tokens":2}}))
''')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    spec=next(s for s in specs if s["transport"]=="cli" and s["cell"]==ALL_ON.cell_id)
    store.enqueue([spec]); run_queue(store,claude=str(fake),timeout=120)
    exposure=dict(store.db.execute("SELECT metric,value FROM factor_exposure"))
    assert exposure["responses"] >= 1 and exposure["invocations"] >= 1
    # Both poles of F1 over the same fact, so the achieved dose is measurable rather than assumed.
    assert exposure["f1_off_bytes"] > 0 and exposure["f1_on_bytes"] > 0
    assert exposure["surface_declared_bytes"] > 0 and exposure["surface_briefing_bytes"] > 0
    # The CLI arm's own trade, counted in the campaign whose effects it will be quoted next to.
    assert exposure["bash_calls"] == 1 and exposure["piped_calls"] == 1 and exposure["composed_calls"] == 1


def test_a_task_correct_by_restraint_records_index_zero_rather_than_nothing(tmp_path):
    """`support.batch_closed` is satisfied by the pristine database, so no call flips it.

    NULL would say the attribution failed, which is a different fact and one the
    token curve must not confuse with being correct before spending anything.
    """
    fake=tmp_path/"claude"
    fake.write_text('''#!/usr/bin/python3
import json
print(json.dumps({"type":"result","num_turns":1,"usage":{"input_tokens":7,"output_tokens":3}}))
''')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("ceiling", ["customer_support"], max_projected_seconds=10**9)
    spec=next(s for s in specs if s["task"]=="support.batch_closed")
    store.enqueue([spec]); run_queue(store,claude=str(fake),timeout=120)
    row=store.db.execute("SELECT checker_passed,first_pass_call_index,first_pass_tokens FROM runs").fetchone()
    assert tuple(row) == (1,0,0)


def test_one_chained_call_attributes_tokens_to_every_invocation_it_made(tmp_path):
    """The CLI arm may do several things in one call, so attribution must survive that."""
    fake=tmp_path/"claude"
    fake.write_text('''#!/usr/bin/python3
import json, re, subprocess, sys
order = re.search(r"ord_\\d+", " ".join(sys.argv)).group(0)
command = f"tokenist get_order --order-id {order} && tokenist deallocate_order --order-id {order}"
subprocess.run(command, shell=True, check=True, capture_output=True, text=True)
print(json.dumps({"type":"system","subtype":"init","tools":["Bash"]}))
print(json.dumps({"type":"assistant","message":{"id":"m1","usage":{"input_tokens":11,"cache_read_input_tokens":4,"output_tokens":2},"content":[{"type":"tool_use","name":"Bash","input":{"command":command}}]}}))
print(json.dumps({"type":"result","num_turns":1,"usage":{"input_tokens":11,"cache_read_input_tokens":4,"output_tokens":2}}))
''')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    spec=next(s for s in specs if s["transport"]=="cli" and s["task"]=="inventory.deallocate")
    store.enqueue([spec]); run_queue(store,claude=str(fake),timeout=120)
    row=store.db.execute("SELECT checker_passed,first_pass_tokens,context_tokens,tool_calls FROM runs").fetchone()
    # Both invocations belong to the one call the model paid for, so both carry its tokens,
    # and the first pass can never cost more than the run's own budget.
    assert tuple(row) == (1,15,15,1)
    assert [tuple(x) for x in store.db.execute("SELECT sequence,record IS NOT NULL FROM events ORDER BY sequence")]
    assert all(x[0] == 15 for x in store.db.execute("SELECT token_count FROM checker_evals"))


def test_a_lost_mcp_startup_race_is_retried_in_place(tmp_path):
    """Most of the server's startup is the MCP SDK's own import, so the race is retried."""
    counter=tmp_path/"attempts"
    fake=tmp_path/"claude"
    fake.write_text(f'''#!/usr/bin/python3
import json, pathlib
counter = pathlib.Path({str(counter)!r})
attempt = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(attempt))
if attempt == 1:
    print(json.dumps({{"type":"system","subtype":"init","tools":["WaitForMcpServers"],
                      "mcp_servers":[{{"name":"tokenist","status":"pending"}}]}}))
else:
    print(json.dumps({{"type":"system","subtype":"init","tools":["mcp__tokenist__get_stock"],
                      "mcp_servers":[{{"name":"tokenist","status":"connected"}}]}}))
    print(json.dumps({{"type":"assistant","message":{{"usage":{{"input_tokens":1,"output_tokens":1}},
                      "content":[{{"type":"tool_use","name":"mcp__tokenist__get_stock","input":{{}}}}]}}}}))
print(json.dumps({{"type":"result","num_turns":1,"usage":{{"input_tokens":1,"output_tokens":1}}}}))
''')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    mcp=next(spec for spec in specs if spec["transport"] == "mcp")
    store.enqueue([mcp]); run_queue(store,claude=str(fake),timeout=120)
    row=store.db.execute("SELECT status,attempts FROM runs").fetchone()
    # The retry happens inside the run, so the queue never sees a failure to re-attempt.
    assert tuple(row) == ("finished", 1)
    assert int(counter.read_text()) == 2
    # The race leaves its own row. Without one, a campaign with no races and a campaign with
    # hundreds look identical, and the standing instruction to watch the rate cannot be carried out.
    outcomes=[r[0] for r in store.db.execute("SELECT outcome FROM attempt_outcomes ORDER BY id")]
    assert outcomes == ["mcpNotStarted", "finished"]
    from packages.analysis.diagnostics import startup_race_rate
    rates=startup_race_rate([{"run_id":row_id,"transport":"mcp"} for (row_id,) in store.db.execute("SELECT run_id FROM runs")],
                            [dict(r) for r in store.db.execute("SELECT * FROM attempt_outcomes")])
    assert rates == [{"transport":"mcp","runs":1,"raced_runs":1,"races":1,"raced_run_rate":1.0}]


def test_rate_limit_discards_the_partial_run_and_halts_the_campaign(tmp_path):
    """A run cut off by an exhausted window is not a measurement, so nothing is kept."""
    from packages.harness.execution import RateLimitAbort
    fake=tmp_path/"claude"
    fake.write_text('''#!/usr/bin/python3
import json, subprocess
subprocess.run("tokenist deallocate_order --order-id ord_0004", shell=True, capture_output=True)
print(json.dumps({"type":"result","is_error":True,"result":"Claude usage limit reached","usage":{"input_tokens":9,"output_tokens":1}}))
''')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store.enqueue([spec for spec in specs if spec["transport"]=="cli"][:3])
    with pytest.raises(RateLimitAbort):
        run_queue(store,claude=str(fake),timeout=120)
    assert store.counts() == {"queued":3}, "every run, including the interrupted one, stays runnable"
    for table in ("events","checker_evals","transcripts","usage"):
        assert store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
    assert store.db.execute("SELECT count(*) FROM runs WHERE checker_passed IS NOT NULL OR final_snapshot IS NOT NULL").fetchone()[0] == 0
    # The attempt is still audited, and the run is immediately eligible rather than backed off.
    assert store.db.execute("SELECT outcome FROM attempt_outcomes").fetchone()[0] == "rateLimited"
    assert store.db.execute("SELECT count(*) FROM runs WHERE not_before IS NOT NULL").fetchone()[0] == 0


def _stream(*messages):
    return "\n".join(json.dumps(m) for m in messages)


def test_error_results_are_not_scored_as_zero_token_successes():
    """The v1 bench 002 shape: an errored result still carries an all-zero usage object."""
    auth={"type":"result","is_error":True,"subtype":"success","result":"Not logged in · Please run /login",
          "terminal_reason":"api_error","usage":{"input_tokens":0,"output_tokens":0}}
    with pytest.raises(AuthError): _classify(1,"",False,auth)
    # Parsed-and-zero has to stay distinguishable from unparsed, which is the bug's whole shape.
    parsed = parse_usage(json.dumps(auth))
    assert parsed.usage_parsed and parsed.context_tokens == 0 and parsed.output_tokens == 0
    assert _classify(1,"",False,{"type":"result","is_error":True,"subtype":"error_max_turns","terminal_reason":"max_turns"}) == "timedOut"
    assert _classify(1,"",False,{"type":"result","is_error":True,"result":"API Error: SSL certificate verification failed"}) == "failed"
    assert _classify(1,"",False,{"type":"result","is_error":True,"api_error_status":"429","result":"rate limit"}) == "rateLimited"
    assert _classify(0,"",False,{"type":"result","is_error":False}) == "finished"
    assert _classify(0,"",False,None) == "failed"
    assert _classify(None,"",True,None) == "timedOut"


def test_healthy_stream_rate_limit_events_do_not_park_runs():
    """Every stream carries `rate_limit_event` records, so stdout must never be scanned."""
    healthy=_stream({"type":"rate_limit_event","rate_limit_info":{"status":"allowed","rateLimitType":"five_hour"}},
                    {"type":"result","is_error":False,"usage":{"input_tokens":5,"output_tokens":5}})
    from packages.harness.usage import final_result
    assert _classify(0,"",False,final_result(healthy)) == "finished"


def test_tool_surface_guard_rejects_builtin_leakage():
    connected=[{"name":"tokenist","status":"connected"}]
    mcp_init={"type":"system","subtype":"init","tools":["WaitForMcpServers","mcp__tokenist__get_stock"],
              "mcp_servers":connected}
    use={"type":"assistant","message":{"content":[{"type":"tool_use","name":"mcp__tokenist__get_stock","input":{}}]}}
    _assert_tool_surface(_stream(mcp_init,use),"mcp")
    # Connected with the tools listed and none of them called is the model declining to look,
    # which is a null result and must be scored. Decided 2026-07-31.
    _assert_tool_surface(_stream(mcp_init),"mcp")
    # Connected with none offered is the capability failure the guard exists for, and blocks.
    offered_none={"type":"system","subtype":"init","tools":["WaitForMcpServers"],"mcp_servers":connected}
    with pytest.raises(RuntimeError, match="offered no tokenist tool"):
        _assert_tool_surface(_stream(offered_none),"mcp")
    with pytest.raises(RuntimeError, match="non-interface tools"):
        _assert_tool_surface(_stream({"type":"system","subtype":"init","tools":["Bash","Read"]}),"cli")
    _assert_tool_surface(_stream({"type":"system","subtype":"init","tools":["Bash"]}),"cli")


def test_a_still_starting_mcp_server_is_a_race_not_a_result():
    """Charging the MCP transport for harness latency would bias the blocking factor."""
    from packages.harness.execution import McpNotStarted
    pending={"type":"system","subtype":"init","tools":["WaitForMcpServers"],
             "mcp_servers":[{"name":"tokenist","status":"pending"}]}
    with pytest.raises(McpNotStarted):
        _assert_tool_surface(_stream(pending),"mcp")


def test_release_returns_a_claimed_run_without_burning_an_attempt(tmp_path):
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store.enqueue(specs[:1]); row=store.claim()
    store.release(row)
    assert store.counts() == {"queued":1}
    assert store.db.execute("SELECT attempts,started_at FROM runs").fetchone()[0] == 1


def test_requeue_returns_failed_runs_and_never_finished_ones(tmp_path):
    from typer.testing import CliRunner
    from packages.harness.__main__ import app
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store.enqueue(specs[:3])
    ids=[row[0] for row in store.db.execute("SELECT run_id FROM runs ORDER BY run_id")]
    store.db.execute("UPDATE runs SET status='finished',finished_at='t' WHERE run_id=?",(ids[0],))
    store.db.execute("UPDATE runs SET status='failed' WHERE run_id=?",(ids[1],))
    store.db.execute("UPDATE runs SET status='timedOut' WHERE run_id=?",(ids[2],))
    store.close()
    result=CliRunner().invoke(app,["requeue","--campaign",str(tmp_path/"campaign.sqlite")])
    assert result.exit_code == 0 and "requeued=1" in result.stdout
    assert CliRunner().invoke(app,["requeue","--campaign",str(tmp_path/"campaign.sqlite"),"--status","finished"]).exit_code != 0
    store=CampaignStore(tmp_path/"campaign.sqlite")
    assert store.counts() == {"finished":1,"queued":1,"timedOut":1}


def test_every_planned_stage_maps_to_an_analysis_term_set(clean_tree, justified_snapshot):
    from packages.analysis.models import _terms
    for stage in ("shakeout","screen","factorial","transport","tier"):
        specs,_=plan(stage, ["inventory_ops"], max_projected_seconds=10**9, max_runs=10**6,
                     preregistration=justified_snapshot(stage))
        assert specs and _terms(stage)


def test_a_run_records_its_task_shape_so_a_published_campaign_explains_itself(tmp_path, clean_tree, justified_snapshot):
    """Correctness is reported per shape, and a campaign file is read long after its code."""
    store=CampaignStore(tmp_path/"campaign.sqlite")
    specs,_=plan("screen", ["inventory_ops"], max_projected_seconds=10**9, max_runs=10**6,
                 preregistration=justified_snapshot("screen"))
    store.enqueue(specs)
    shapes={row[0] for row in store.db.execute("SELECT DISTINCT shape FROM runs")}
    assert shapes == {"retrieval","mutation","error-recovery","policy-inference","batch-partial"}
    assert not store.db.execute("SELECT count(*) FROM runs WHERE shape IS NULL").fetchone()[0]


def test_a_campaign_planned_before_shape_existed_still_opens(tmp_path):
    """The migration is what lets an already-published campaign be re-read, so it is tested."""
    import sqlite3
    path=tmp_path/"old.sqlite"
    legacy=sqlite3.connect(path)
    legacy.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, suite TEXT, seed INTEGER, task TEXT)")
    legacy.execute("INSERT INTO runs VALUES('r1','inventory_ops',0,'inventory.deallocate')")
    legacy.commit(); legacy.close()
    store=CampaignStore(path)
    assert store.db.execute("SELECT shape FROM runs WHERE run_id='r1'").fetchone()[0] is None


def test_the_ceiling_probe_covers_the_templates_the_shakeout_never_reaches():
    """The shakeout's first ten templates cannot say whether the baseline is near ceiling."""
    from packages.analysis.design_matrix import ALL_OFF, ALL_ON
    shakeout,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    ceiling,_=plan("ceiling", ["inventory_ops"], max_projected_seconds=10**9)
    assert {spec["task"] for spec in shakeout}.isdisjoint({spec["task"] for spec in ceiling})
    assert {spec["cell"] for spec in ceiling} == {ALL_OFF.cell_id, ALL_ON.cell_id}
    assert {spec["transport"] for spec in ceiling} == {"mcp"}


def test_the_bash_guard_keeps_the_cli_arm_inside_its_own_interface():
    """Permissions cannot draw this line: `Bash(tokenist *)` already allows a pipe to grep."""
    from packages.harness.bash_guard import decision
    assert decision("tokenist get_order --order-id ord_1") is None
    assert decision("tokenist list_orders | grep pending | head -3") is None
    assert decision("tokenist list_orders && tokenist get_order --order-id ord_1") is None
    # Fan-out is how a shell feeds one result to the next without it passing through the
    # model, so it is allowed when the interface itself is the child.
    # A single-quoted awk program is inert to the shell, and banning `$` outright would
    # have left the arm with filters it cannot actually drive.
    assert decision("tokenist list_orders | awk '{print $1}' | xargs -I{} tokenist get_order --order-id {}") is None
    assert decision("tokenist list_orders | sed 's/pending/open/'") is None
    # Every route to state the interface does not expose is refused, whatever it pipes into.
    for command in ("tokenist get_order > out.txt", "grep a /etc/hosts", "cat $TOKENIST_DB",
                    "tokenist get_order; grep a", "tokenist get_order `ls`", "python3 -c 'import os'",
                    "tokenist a | python3 -c 'pass'", "tokenist a | xargs -I{} sh -c 'tokenist b'",
                    "tokenist a | jq .", "tokenist get_order --order-id $(tokenist a)",
                    # A filter that can read a file is a general-purpose reader, not a filter.
                    "tokenist a | awk 'BEGIN{system(\"cat /etc/passwd\")}'",
                    "tokenist a | awk '{while((getline line < \"/tmp/x\")>0) print line}'"):
        assert decision(command) is not None, command
    # The run's own directory is refused by name as well, since reading it would both
    # bypass the engine and disclose the cell.
    assert decision("tokenist a | grep x /run/private/suite.sqlite", "/run/private") is not None
    assert decision("tokenist a | grep x", "/run/private") is None


def test_a_filter_may_filter_its_input_but_may_not_read_a_path():
    """D3: every way a standard filter can be turned into a general-purpose file reader.

    The hole was that only the first command of a pipeline was checked for being the interface.
    A filter further down could name a file, and then the pipeline was reading the disk rather
    than a result: the suite database, the private config that names the cell, or anything else.
    """
    from packages.harness.bash_guard import decision
    bypasses = (
        "tokenist a | head /etc/hosts",                    # a bare operand is a filename
        "tokenist a | grep pending /etc/hosts",             # a second operand is one too
        "tokenist a | awk '{print}' /etc/hosts",
        "tokenist a | grep -f /etc/hosts",                  # patterns read from a file
        "tokenist a | grep --file=/etc/hosts",
        "tokenist a | awk -f /tmp/program.awk",
        "tokenist a | sed -f /tmp/program.sed",
        "tokenist a | sort -o /tmp/out",                    # a filter that writes
        "tokenist a | sort --output=/tmp/out",
        "tokenist a | sed -i 's/a/b/'",                     # in-place edit
        "tokenist a | sed -i.bak 's/a/b/'",
        "tokenist a | tail -f /var/log/system.log",
        "tokenist a | sed '1r /etc/passwd'",                # read a file into the stream
        "tokenist a | sed 'R /etc/passwd'",
        "tokenist a | sed 'w /tmp/out'",                    # write the stream to a file
        "tokenist a | sed '/x/w /tmp/out'",
        "tokenist a | sed 's/a/b/w /tmp/out'",              # the same hole through an s/// flag
        "tokenist a | sed '1e cat /etc/passwd'",            # run a shell
        "tokenist a | awk '{print > \"/tmp/out\"}'",        # redirection inside a quoted program
        "tokenist a | awk '{print | \"sh\"}'",
        "tokenist a | wc --files0-from=/tmp/list",
    )
    for command in bypasses:
        assert decision(command) is not None, command
    # And the filtering the arm exists to do is untouched, including every form that looks like
    # a file argument and is not: a bare pattern, a flag's value, and tr's two character sets.
    allowed = (
        "tokenist a | grep pending",
        "tokenist a | grep -i pending",
        "tokenist a | grep -e pending -e shipped",
        "tokenist a | grep -c pending",
        "tokenist a | head -5",
        "tokenist a | head -n 5",
        "tokenist a | tail -n 3",
        "tokenist a | cut -d, -f2",
        "tokenist a | cut -d ',' -f 2",
        "tokenist a | sort -k 2 -t ,",
        "tokenist a | sort -u | uniq -c | wc -l",
        "tokenist a | uniq -f 1",
        "tokenist a | tr -d ' '",
        "tokenist a | tr 'a-z' 'A-Z'",
        "tokenist a | awk '{print $1}'",
        "tokenist a | awk -F, '{print $2}'",
        "tokenist a | awk -v n=2 '{print $n}'",
        "tokenist a | sed -n '2p'",
        "tokenist a | sed 's/pending/open/g'",
        "tokenist a | sed -e 's/a/b/'",
        "tokenist a | sed '2,5d'",
        "tokenist a | sed 's|/x/|/y/|'",
        "tokenist a | grep pending | awk '{print $1}' | sort -u | wc -l",
    )
    for command in allowed:
        assert decision(command) is None, command


def test_a_chained_or_fanned_out_command_names_every_operation_it_runs():
    """Token attribution reads commands through this, so evaluation order has to be right."""
    from packages.harness.bash_guard import invoked_operations
    assert invoked_operations("tokenist a && tokenist b") == [("a",False),("b",False)]
    assert invoked_operations("tokenist list_orders | xargs -I{} tokenist get_order --order-id {}") == [
        ("list_orders",False),("get_order",True)]
    # Help reaches no engine, so counting it would steal the next real call's attribution.
    assert invoked_operations("tokenist get_order --help") == []
    assert invoked_operations("tokenist --help") == []


def test_the_cli_arm_is_given_the_document_and_the_standard_filters(tmp_path):
    """The two halves of the transport trade: MCP gets schemas free, the CLI gets a shell."""
    record=tmp_path/"argv.json"
    fake=tmp_path/"claude"
    fake.write_text(f'''#!/usr/bin/python3
import json, pathlib, shutil, sys
pathlib.Path({str(record)!r}).write_text(json.dumps(
    {{"argv":sys.argv[1:],"resolved":{{name:shutil.which(name) for name in ("grep","awk","xargs","jq")}}}}))
print(json.dumps({{"type":"system","subtype":"init","tools":["Bash"]}}))
print(json.dumps({{"type":"result","num_turns":1,"usage":{{"input_tokens":1,"output_tokens":1}}}}))
''')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    specs,_=plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store=CampaignStore(tmp_path/"cli.sqlite")
    store.enqueue([next(spec for spec in specs if spec["transport"]=="cli")])
    run_queue(store,claude=str(fake),timeout=120)
    assert store.db.execute("SELECT status FROM runs").fetchone()[0]=="finished"
    captured=json.loads(record.read_text()); argv=captured["argv"]
    prompt=argv[argv.index("--append-system-prompt")+1]
    # Every operand MCP declares is stated up front, so no turn is spent discovering it.
    assert "`tokenist get_order --order-id <string>`" in prompt
    assert "bash_guard" in argv[argv.index("--settings")+1]
    assert "Bash(grep *)" in argv and "Bash(xargs *)" in argv
    assert captured["resolved"]["grep"] and captured["resolved"]["xargs"]
    # jq is deliberately absent: it does not ship on a default Linux system, so crediting
    # the CLI arm with it would measure an affordance many deployments do not have.
    assert "Bash(jq *)" not in argv and captured["resolved"]["jq"] is None
    store.close()
