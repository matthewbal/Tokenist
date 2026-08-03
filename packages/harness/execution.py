"""Hermetic run preparation, Claude subprocess execution, and persistence."""
import json, os, signal, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path

from packages.core.store import canonical_dump, connect
from packages.core.seeding import instantiate
from packages.interface.construction import build_interface
from packages.interface.document import interface_document
from spec.factors import FactorVector
from .bash_guard import FANOUT, FILTERS
from .environment import ProxyConfigured, child_environment as _child_environment, environment_fingerprint
from .planning import generator_hash, interface_hash
from .registry import SUITES, bind, checker
from .store import CampaignStore, now
from .usage import composition_counts, final_result, parse_usage, rate_limited, stream as _stream, tool_token_timeline

# Cell-invariant, suite-generic, task-independent. Says an interface exists and
# nothing about which operations, strategies, or affordances it offers, so the
# briefing cannot carry a factor's treatment.
TRANSPORT_BRIEFING = {
    # Deliberately parallel to the CLI briefing. Telling the MCP agent to wait for its
    # server would be a strategy hint the CLI agent never gets, inside the very comparison
    # the headline stage is built to make. The second sentence is this arm's analogue of the
    # CLI's composition sentence: it states a capability the arm has and the other does not,
    # which leaves the two briefings symmetric instead of one naming its affordances and the
    # other naming none. Both are recorded verbatim in campaign meta.
    "mcp": "The tools you have been given are the only interface to this workspace's system. Use them to do the work. "
           "Several tools may be called in parallel within a single message.",
    # The sentence that differs states the arm's own capability rather than a strategy.
    # Without it the affordance is untested, and it names no operation and no task.
    "cli": "A command-line program named tokenist is on PATH and is the only interface to this workspace's system. Use it to do the work. Its interface is documented below. Its output may be piped into "
           + ", ".join(FILTERS) + f", or into {FANOUT} to run further tokenist commands, and commands may be chained with &&.",
}

# The two arms trade one thing against the other, and that trade is what the headline stage
# measures. MCP is handed the whole surface up front, as schemas the protocol injects before
# the first turn, and validates arguments itself. The CLI is handed the same surface as a
# generated document, and in exchange can work on a result with standard shell filters
# before it ever reaches the model's context, which MCP cannot do at all.
#
# The document half is a fairness repair, not a grant: of 615 Bash calls in a 60-run smoke
# campaign, 27 percent were `--help` discovery and 25 percent were malformed arguments, all
# of it buying what MCP is given. It is generated from the same declarations the MCP tool
# list is built from, so it restates rather than adds.
def _system_prompt(suite, factors, transport):
    briefing = TRANSPORT_BRIEFING[transport]
    if transport != "cli":
        return briefing
    return briefing + "\n\n" + interface_document(build_interface(suite.surface, FactorVector(**factors)))

# Every built-in Claude Code tool. The agent's only capability must be the emitted suite
# interface: Read/Bash would let it query the suite DB directly, and Task/ToolSearch are a
# second progressive-disclosure layer that would confound F6.
DISABLED_BUILTINS = ("Task", "Edit", "Write", "Read", "Glob", "Grep", "NotebookEdit", "WebFetch",
                     "WebSearch", "CronCreate", "CronDelete", "CronList", "DesignSync",
                     "EnterWorktree", "ExitWorktree", "Monitor", "PushNotification", "RemoteTrigger",
                     "ReportFindings", "ScheduleWakeup", "SendMessage", "TaskCreate", "TaskGet",
                     "TaskList", "TaskOutput", "TaskStop", "TaskUpdate", "Workflow", "ToolSearch",
                     "ListMcpResourcesTool", "ReadMcpResourceTool", "ReadMcpResourceDirTool")

class AuthError(RuntimeError):
    """Claude refused the subprocess for authentication reasons; abort the campaign."""

class RateLimitAbort(RuntimeError):
    """The usage window ran out mid-run; the partial run was discarded and requeued."""

# Roughly a 30 percent chance of losing the startup race leaves about one run in 1,200
# still unserved after four attempts, which is below the rate at which anything else here
# fails and small enough not to bias the transport contrast.
MCP_START_ATTEMPTS = 4

class McpNotStarted(RuntimeError):
    """The stdio server was still connecting when the model answered, so the run had no interface.

    This is a startup race, not a result: the model was never offered the operations the
    cell is meant to test.  Scoring it would charge the MCP transport for the harness's
    own latency, which matters because transport is a blocking factor.
    """

def _assert_tool_surface(output, transport):
    """Fail loudly if a Claude Code version change reopens a capability we disabled."""
    messages = _stream(output)
    init = next((x for x in messages if x.get("type") == "system" and x.get("subtype") == "init"), None)
    if init is None: return
    # WaitForMcpServers only blocks until the stdio server is up; it reads no state and
    # cannot substitute for an interface operation, so it is not a capability.
    tools = set(init.get("tools") or ()) - {"WaitForMcpServers"}
    allowed = {"Bash"} if transport == "cli" else set()
    leaked = {name for name in tools if name not in allowed and not name.startswith("mcp__tokenist__")}
    if leaked:
        raise RuntimeError(f"run exposed non-interface tools {sorted(leaked)}; refusing to score it")
    # init is a snapshot taken while the stdio server may still be connecting, so an empty
    # tool list only condemns the run if the interface never appeared later either.
    if transport == "mcp" and not any(name.startswith("mcp__tokenist__") for name in _tool_uses(messages)):
        if not _mcp_connected(init):
            raise McpNotStarted("MCP server was still starting when the model answered")
        # Connected means the schemas were injected: a healthy init lists every tokenist tool.
        # So a connected run with none of them offered is the capability failure this guard
        # exists to catch, and still blocks.
        if not any(name.startswith("mcp__tokenist__") for name in tools):
            raise RuntimeError("MCP run was offered no tokenist tool although the server "
                               "reported connected; refusing to score it")
        # Offered and not used is a null result, not a broken interface. Decided
        # 2026-07-31, on the one such run in the calibration probe: the model answered from the
        # prompt in 9 seconds. Failing it would take a real behaviour out of the denominator and
        # quietly flatter whichever arm the model happens to guess in.

class ModelDrift(RuntimeError):
    """The model that answered is not the one the campaign was pinned to."""

def _init_message(output):
    return next((x for x in _stream(output)
                 if x.get("type") == "system" and x.get("subtype") == "init"), None)

def resolved_model(output):
    """The fully qualified model id that actually answered, read from the init message.

    `runs.model` records the alias a campaign was planned with, which pins nothing: a
    rollover mid-campaign would move every run onto a different model and leave no trace
    outside the transcripts.
    """
    init = _init_message(output)
    value = (init or {}).get("model")
    return str(value) if value else None

def resolve_model(alias, claude="claude", timeout=120):
    """Ask Claude Code once, at plan time, which model an alias currently means."""
    executable = shutil.which(claude)
    if not executable:
        raise FileNotFoundError(f"Claude executable not found: {claude}")
    command = [executable, "-p", "Reply with the single word ok.", "--output-format", "stream-json",
               "--verbose", "--max-turns", "1", "--model", alias, "--setting-sources", "",
               "--disable-slash-commands", "--no-chrome", "--no-session-persistence", "--strict-mcp-config"]
    code, output, error, timed_out = _run_process(command, cwd=None, env=_child_environment(), timeout=timeout)
    found = resolved_model(output)
    if not found:
        raise RuntimeError(f"could not resolve model alias {alias!r}: exit={code} timed_out={timed_out} {error[-400:]}")
    return found

def _mcp_connected(init):
    """Whether the interface server had connected by the time the model was first prompted."""
    return any(server.get("name") == "tokenist" and server.get("status") == "connected"
               for server in init.get("mcp_servers") or ())

def _tool_uses(messages):
    for item in messages:
        message = item.get("message") if item.get("type") == "assistant" else None
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else ():
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield str(block.get("name", ""))

def _definition(suite, task):
    return next(d for d in suite.definitions if d.template.id == task)

def _surface_exposure(suite, factors, transport):
    """How much interface the cell put in front of the model before its first turn.

    F6 is a claim about the cost of a declared surface, so the surface has to be weighed.
    The declared figure is transport-neutral, built from the one derivation both arms are
    emitted from; the briefing figure is the literal system prompt each arm was given.
    """
    from packages.interface.declaration import arguments, describe, tool_names
    model = build_interface(suite.surface, FactorVector(**factors))
    declared = [{"name": name, "description": describe(model, name),
                 "input_schema": {"type": "object",
                                  "properties": {item.name: item.json_schema for item in arguments(model, name)},
                                  "required": [item.name for item in arguments(model, name) if item.required]}}
                for name in tool_names(model)]
    from packages.interface.tokens import approx_tokens
    declared_text = json.dumps(declared, sort_keys=True)
    briefing = _system_prompt(suite, factors, transport)
    # 1.5g: every surveyed AXI CLI front-loads a skill document of 1,005 to 1,785 tokens, so the
    # CLI arm's briefing is attested practice rather than a handicap. Both arms' fixed costs are
    # recorded in both units and printed side by side, because a transport estimate read without
    # them is a comparison of two different entry fees.
    return {"surface_declared_bytes": len(declared_text.encode()),
            "surface_declared_tokens": approx_tokens(declared_text),
            "surface_briefing_bytes": len(briefing.encode()),
            "surface_briefing_tokens": approx_tokens(briefing)}

def _call_tokens(timeline, invocations):
    """Context tokens billed by the tool call that made each invocation.

    One call is not one invocation. `&&` chaining names each operation once and `xargs`
    repeats one an unknown number of times, both of which are affordances the CLI arm is
    measured on, so calls are matched to invocations by the operations the command names,
    in order. An invocation no call accounts for keeps no attribution rather than inheriting
    a neighbour's, since a wrong number here is worse than a missing one.
    """
    tokens = [None] * len(invocations)
    index = 0
    for operations, billed in timeline:
        for name, fanout in operations:
            if index >= len(invocations) or invocations[index][0] != name: continue
            tokens[index] = billed; index += 1
            while fanout and index < len(invocations) and invocations[index][0] == name:
                tokens[index] = billed; index += 1
    return tokens

def _classify(code, stderr, timed_out, result):
    """Map the subprocess outcome to a run status from the final result message.

    Never scans raw stdout: the stream always carries `rate_limit_event` records
    with status `allowed`, so substring matching there would park healthy runs.
    """
    if timed_out: return "timedOut"
    if result is not None and result.get("is_error"):
        detail = " ".join(str(result.get(key) or "") for key in ("result", "subtype", "api_error_status", "terminal_reason"))
        if "authentication" in detail.lower() or "not logged in" in detail.lower():
            raise AuthError(f"claude is not authenticated for subscription runs: {detail.strip()}")
        # Exhausting --max-turns is the agent running out of its budget, the same kind of
        # failure as the wall-clock timeout, not a harness fault to be excluded.
        if result.get("terminal_reason") == "max_turns" or result.get("subtype") == "error_max_turns": return "timedOut"
        return "rateLimited" if rate_limited(detail) else "failed"
    if code or result is None:
        return "rateLimited" if rate_limited(stderr) else "failed"
    return "finished"

def _run_process(command, *, cwd, env, timeout):
    # DEVNULL, not inherited: claude waits on stdin for three seconds otherwise.
    # start_new_session so the timeout kill reaches MCP and Bash descendants too.
    process = subprocess.Popen(command, cwd=cwd, env=env, text=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
        return process.returncode, stdout, stderr, False
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        stdout, stderr = process.communicate()
        return None, stdout, stderr, True

def _meta(store, key, default=None):
    found = store.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return found[0] if found else default

def execute_one(store: CampaignStore, row, *, claude="claude", timeout=1800, max_turns=40, work_root=None):
    started = time.monotonic(); stamp = row["started_at"] or now()
    # Read from the campaign, not from the invocation: a resumed campaign must inherit the
    # environment it declared at plan time rather than whatever shell resumes it.
    trust_proxy = _meta(store, "trust_proxy", "0") == "1"
    expected_model = _meta(store, "expected_resolved_model")
    root = Path(work_root or store.path.parent / "runs"); root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=row["run_id"][:12]+"-", dir=root))
    # Claude's cwd is an empty sibling of the run's private files. Directory listing is
    # one of the permission-free Bash commands, so run.json would otherwise disclose the
    # cell's factor vector to the agent.
    workspace = work / "workspace"; private = work / "private"; binaries = private / "bin"
    for directory in (workspace, private, binaries): directory.mkdir()
    suite = SUITES[row["suite"]]; db_path = private / "suite.sqlite"
    db = connect(db_path); suite.generate(db, row["seed"]); db.close()
    if interface_hash(row["suite"]) != row["interface_hash"] or generator_hash(row["suite"]) != row["generator_version"]:
        raise RuntimeError("campaign code hash changed after planning")
    db = connect(db_path)
    planned_definition = _definition(suite, row["task"])
    planned_bindings = bind(planned_definition, db, row["seed"])
    current_task = instantiate(planned_definition.template, row["seed"], planned_bindings)
    db.close()
    if current_task.prompt != row["prompt"] or current_task.prompt_sha256 != row["prompt_sha256"]:
        raise RuntimeError("task prompt changed after planning")
    factors = json.loads(row["factors"])
    # Bindings travel with the run instead of being recomputed. They name the task's
    # subject and its bind-time truth, both of which the run itself may overwrite, so a
    # later rebind against mutated state would score a different task than was planned.
    config = {"suite": row["suite"], "seed": row["seed"], "task": row["task"],
              "factors": factors, "transport": row["transport"], "bindings": planned_bindings}
    config_path = private / "run.json"; config_path.write_text(json.dumps(config), encoding="utf-8")
    repo = Path(__file__).resolve().parents[2]
    launcher = binaries / "tokenist"
    launcher.write_text(f"#!{sys.executable}\nfrom packages.harness.transport import main\nmain()\n", encoding="utf-8")
    launcher.chmod(0o755)
    claude_path = shutil.which(claude)
    if not claude_path:
        raise FileNotFoundError(f"Claude executable not found: {claude}")
    env = _child_environment(trust_proxy=trust_proxy)
    env.update({"PATH": str(binaries) + os.pathsep + str(Path(claude_path).parent) + os.pathsep + "/usr/bin:/bin",
                "TOKENIST_DB": str(db_path), "TOKENIST_RUN_CONFIG": str(config_path),
                "PYTHONPATH": str(repo), "LANG": "C.UTF-8", "CLAUDE_CODE_DISABLE_BUNDLED_SKILLS": "1",
                # Deferred tools would put the MCP interface behind Claude's own tool search.
                "ENABLE_TOOL_SEARCH": "false"})
    mcp_path = private / "mcp.json"
    if row["transport"] == "mcp":
        mcp_path.write_text(json.dumps({"mcpServers":{"tokenist":{"command":str(launcher),"env":{"TOKENIST_DB":str(db_path),"TOKENIST_RUN_CONFIG":str(config_path),"PYTHONPATH":str(repo)}}}}), encoding="utf-8")
    # --safe-mode is deliberately not used: it disables MCP servers outright, including
    # the ones passed by --mcp-config, and forces API-key auth away from the subscription.
    command = [claude_path, "-p", row["prompt"], "--output-format", "stream-json", "--verbose",
               "--max-turns", str(max_turns), "--model", row["model"], "--setting-sources", "",
               "--disable-slash-commands", "--no-chrome", "--no-session-persistence",
               "--strict-mcp-config", "--permission-mode", "dontAsk",
               "--append-system-prompt", _system_prompt(suite, factors, row["transport"])]
    # Both transports get the same built-in tool surface and draw the capability boundary
    # the same way, with permissions under dontAsk. Restricting --tools instead would be
    # asymmetric: any value other than "default" also strips MCP tools from the model.
    disallowed = [*DISABLED_BUILTINS] + (["Bash"] if row["transport"] == "mcp" else [])
    command += ["--tools", "default", "--disallowedTools", *disallowed]
    if row["transport"] == "mcp":
        command += ["--allowedTools", "mcp__tokenist__*", "--mcp-config", str(mcp_path)]
    else:
        # Permissions cannot draw this boundary on their own, so the PreToolUse hook does;
        # the allowlist is what the hook sits behind. Every filter is named explicitly
        # rather than relying on which commands Claude Code treats as permission-free,
        # since that set is undocumented and would drift under us.
        allowed = ["Bash(tokenist *)"] + [f"Bash({name} *)" for name in (*FILTERS, FANOUT)]
        guard = f"{sys.executable} -m packages.harness.bash_guard --private {private}"
        settings = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": guard}]}]}}
        command += ["--allowedTools", *allowed, "--settings", json.dumps(settings)]
        # Linked into the run's own bin rather than trusted to /usr/bin, so the arm's
        # affordances are the declared list on every machine and a missing one fails the
        # run instead of silently shrinking what the CLI arm can do.
        for name in (*FILTERS, FANOUT):
            found = shutil.which(name)
            if not found:
                raise FileNotFoundError(f"the cli transport requires {name} on PATH")
            (binaries / name).symlink_to(found)
    # The stdio server cannot be made fast enough to always win: most of its startup is
    # the MCP SDK's own import, and a small model can answer in less time than that. A run
    # that lost the race called nothing, so the suite database is still pristine and the
    # attempt can simply be made again in place. Attempts are bounded so a server that is
    # genuinely broken still fails the run rather than looping.
    for attempt in range(MCP_START_ATTEMPTS):
        code, output, error, timed_out = _run_process(command, cwd=workspace, env=env, timeout=timeout)
        outcome = _classify(code, error, timed_out, final_result(output))
        if outcome == "rateLimited": break
        try:
            _assert_tool_surface(output, row["transport"])
            break
        except McpNotStarted:
            # Recorded, not just retried. The race rate sits inside the transport contrast,
            # because it conditions on the model answering faster than the server starts, so
            # it is not a nuisance number; and a retry that leaves no row makes it impossible
            # to tell a campaign with no races from a campaign with hundreds.
            with store.db:
                store.db.execute("INSERT INTO attempt_outcomes(run_id,attempt,outcome,started_at,finished_at,exit_code,detail) VALUES(?,?,?,?,?,?,?)",
                                 (row["run_id"],row["attempts"],"mcpNotStarted",stamp,now(),code,
                                  f"startup race on in-place retry {attempt + 1} of {MCP_START_ATTEMPTS}"))
            if attempt == MCP_START_ATTEMPTS - 1: raise
    answered_by = resolved_model(output)
    if expected_model and answered_by and answered_by != expected_model:
        raise ModelDrift(f"campaign is pinned to {expected_model} but {answered_by} answered this run")
    elapsed = time.monotonic()-started; finished = now(); usage = parse_usage(output, model=row["model"])
    db = connect(db_path)
    definition = _definition(suite, row["task"])
    passed = bool(checker(definition, db, json.loads(config_path.read_text(encoding="utf-8"))["bindings"])(db))
    snapshot = canonical_dump(db)
    events = list(db.execute("SELECT sequence,record FROM tokenist_events ORDER BY sequence"))
    invocations = list(db.execute("SELECT operation,first_event_sequence,last_event_sequence FROM tokenist_invocations ORDER BY sequence"))
    exposure = dict(db.execute("SELECT metric,value FROM tokenist_exposure"))
    db.close()
    exposure |= _surface_exposure(suite, factors, row["transport"])
    if row["transport"] == "cli":
        exposure |= composition_counts(output, filters=FILTERS, fanout=FANOUT)
    records = [json.loads(event[1]) for event in events]
    passing = [record for record in records if record.get("checker_passed") is True]
    timeline = tool_token_timeline(output)
    event_tokens: list[int | None] = [None] * len(records)
    for tokens, (_, first_event, last_event) in zip(_call_tokens(timeline, invocations), invocations):
        if tokens is None: continue
        for event_index in range(first_event - 1, last_event): event_tokens[event_index] = tokens
    if passing:
        first_pass_call_index = passing[0]["sequence"]
        first_pass_tokens = (event_tokens[first_pass_call_index - 1]
                             if len(event_tokens) >= first_pass_call_index else None)
    elif passed:
        # A task whose correct behaviour is restraint is already satisfied by the pristine
        # database, so no call ever flips the checker and there is nothing to attribute to.
        # Index 0 records that it was correct before the agent spent anything, which is a
        # different fact from a token count we failed to attribute and must not read as one.
        first_pass_call_index, first_pass_tokens = 0, 0
    else:
        first_pass_call_index = first_pass_tokens = None
    if outcome == "rateLimited":
        # A run cut off by a rate limit is not a measurement: the agent's context was
        # truncated mid-task, so its transcript, event log, and token counts describe a
        # run that never had the chance to finish. Discard the whole attempt, park the
        # run for a clean re-run, and stop the campaign rather than half-scoring it.
        with store.db:
            for table in ("events", "checker_evals", "transcripts", "usage", "factor_exposure"):
                store.db.execute(f"DELETE FROM {table} WHERE run_id=?", (row["run_id"],))
            store.db.execute("INSERT INTO attempt_outcomes(run_id,attempt,outcome,started_at,finished_at,exit_code,detail) VALUES(?,?,?,?,?,?,?)",
                             (row["run_id"],row["attempts"],outcome,stamp,finished,code,error[-2000:]))
            store.db.execute("""UPDATE runs SET status='queued',started_at=NULL,finished_at=NULL,wall_seconds=NULL,
                final_snapshot=NULL,checker_passed=NULL,first_pass_tokens=NULL,first_pass_call_index=NULL,
                context_tokens=NULL,tool_calls=NULL,not_before=NULL,last_error=? WHERE run_id=?""", (error[-2000:] or "rate limited", row["run_id"]))
        shutil.rmtree(work)
        raise RateLimitAbort(f"rate limited on {row['suite']}/{row['task']}; the interrupted run was discarded and requeued")
    with store.db:
        store.db.execute("DELETE FROM events WHERE run_id=?", (row["run_id"],))
        store.db.execute("DELETE FROM checker_evals WHERE run_id=?", (row["run_id"],))
        store.db.execute("DELETE FROM factor_exposure WHERE run_id=?", (row["run_id"],))
        store.db.executemany("INSERT INTO factor_exposure(run_id,metric,value) VALUES(?,?,?)",
                             ((row["run_id"], metric, int(value)) for metric, value in sorted(exposure.items())))
        store.db.execute("INSERT OR REPLACE INTO transcripts VALUES(?,?,?)", (row["run_id"],"stream-json",output + ("\n[stderr]\n"+error if error else "")))
        store.db.executemany("INSERT INTO events(run_id,sequence,record) VALUES(?,?,?)", ((row["run_id"],e[0],e[1]) for e in events))
        store.db.executemany("INSERT INTO checker_evals(run_id,call_index,passed,token_count) VALUES(?,?,?,?)",
            ((row["run_id"], record["sequence"], int(record["checker_passed"]),
              event_tokens[record["sequence"] - 1] if len(event_tokens) >= record["sequence"] else None)
             for record in records if record.get("checker_passed") is not None))
        store.db.execute("INSERT OR REPLACE INTO usage VALUES(?,?,?,?,?,?,?,?,?)", (row["run_id"],int(usage.usage_parsed),usage.input_tokens,usage.output_tokens,usage.cache_creation_input_tokens,usage.cache_read_input_tokens,usage.turns,usage.imputed_cost_usd,usage.pricing_label))
        store.db.execute("INSERT INTO attempt_outcomes(run_id,attempt,outcome,started_at,finished_at,exit_code,detail) VALUES(?,?,?,?,?,?,?)", (row["run_id"],row["attempts"],outcome,stamp,finished,code,error[-2000:]))
        store.db.execute("""UPDATE runs SET status=?,finished_at=?,wall_seconds=?,final_snapshot=?,last_error=?,
            checker_passed=?,first_pass_tokens=?,first_pass_call_index=?,context_tokens=?,tool_calls=?,
            resolved_model=? WHERE run_id=?""",
            (outcome,finished,elapsed,snapshot,error[-2000:] or None,int(passed),first_pass_tokens,
             first_pass_call_index,usage.context_tokens,len(timeline),answered_by,row["run_id"]))
    shutil.rmtree(work)
    return outcome

def _drain(store, halt, **kwargs):
    """Claim and execute until the queue empties or the campaign is halted.

    Auth failures and rate limits stop the whole campaign rather than the one worker:
    neither is recoverable by trying the next run, and continuing past a rate limit
    would burn the remaining queue against a window that has already closed.
    """
    while not halt.is_set():
        if row := store.claim():
            try:
                execute_one(store, row, **kwargs)
            except (AuthError, ModelDrift, ProxyConfigured):
                # None of the three is recoverable by trying the next run, and each
                # invalidates every run that would follow it rather than just this one.
                store.release(row); halt.set(); raise
            except RateLimitAbort:
                # execute_one already discarded the partial attempt and requeued the run.
                halt.set(); raise
            except Exception as exc:
                finished = now()
                with store.db:
                    store.db.execute("INSERT INTO attempt_outcomes(run_id,attempt,outcome,started_at,finished_at,detail) VALUES(?,?,?,?,?,?)",
                                     (row["run_id"],row["attempts"],"failed",row["started_at"],finished,str(exc)[:2000]))
                    store.db.execute("UPDATE runs SET status='failed',finished_at=?,last_error=? WHERE run_id=?",
                                     (finished,str(exc)[:2000],row["run_id"]))
            continue
        delay = store.seconds_until_ready()
        if delay is None: break
        time.sleep(min(max(delay, 0.05), 5.0))

def run_queue(store, *, concurrency=1, **kwargs):
    store.reset_stale(0)
    halt = threading.Event()
    if concurrency == 1:
        _drain(store, halt, **kwargs)
        return
    from concurrent.futures import ThreadPoolExecutor
    path = store.path
    def worker():
        local = CampaignStore(path)
        try: _drain(local, halt, **kwargs)
        finally: local.close()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        # Surface the first halting failure once every worker has stopped claiming.
        list(pool.map(lambda _: worker(), range(concurrency)))
