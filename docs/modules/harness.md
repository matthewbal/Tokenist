# Module: Harness (Runner)

Phase 4, `packages/harness`.
Local campaign runner: durable queue, hermetic run execution via `claude -p`, usage parsing, run guard.
Everything here is shaped by the execution constraint: subscription billing, local machine, days-long campaigns that will be interrupted.

## 1. Queue

- SQLite-backed (`campaign.sqlite`), one row per run tuple (suite, seed, task, cell, transport, repeat, model) with status: `queued / running / finished / failed / timedOut / rateLimited`.
- Deterministic run ID = hash of the tuple. Re-enqueueing or re-running a completed ID is a no-op, so the harness is idempotent and resumable: kill it anywhere, restart, it continues.
- Concurrency is a flag, default 3 (measured in stage 0 whether higher helps; parallel runs share one subscription's limits).
- Rate limits stop the campaign. A run cut off by an exhausted usage window is not a measurement: the agent's context was truncated mid-task, so its transcript, events, and token counts describe a run that never got to finish. The harness deletes that attempt's artifacts, parks the run back to `queued` with no backoff, records a `rateLimited` outcome row for the audit trail, and aborts the executor with a non-zero exit. The operator re-runs the same command when the window resets.
- Interruption is safe by construction: a run's results are written in a single transaction, so it is either fully `finished` or not persisted at all. Restarting requeues only rows left `running`; `finished` rows are never re-claimed. `failed` and `timedOut` are terminal and returned to the queue only by an explicit `requeue`.

## 2. Run execution

Per run:

1. Create hermetic workdir: no global skills, no project CLAUDE.md, nothing else on PATH; suite DB generated fresh from seed; interface emitted for the run's (cell, transport).
   The task's bindings are bound once against that pristine database and written into the run's private config, which is what the transport process and the post-run scoring both read. Nothing rebinds against a database the agent has already changed.
2. Launch `claude -p` with the task prompt (byte-identical across cells, hash-asserted against the template registry), `--max-turns`, model pin, and for MCP runs the workdir `.mcp.json`.
   The system prompt carries the transport briefing, and for the CLI arm the generated interface document, which is the same declaration MCP injects as tool schemas.
   The CLI arm also carries a `PreToolUse` hook, which keeps its commands inside the interface being measured: data comes from `tokenist`, results may be piped into standard filters, and nothing may reach the run's private directory. Permissions alone cannot draw this line, so the hook does; see `docs/modules/interface-layer.md` section 3.
3. Engine wrapper logs every tool call, response, error, and checker evaluation into the run's event log; checker runs after every mutating call recording `first_pass_tokens` / `first_pass_call_index`.
   Tokens are attributed to invocations by matching each tool call against the operations its command names, because one call is not one invocation: `&&` chaining names each operation once and `xargs` repeats one an unknown number of times. An invocation no call accounts for keeps no attribution rather than inheriting a neighbour's.
   The curve is billed context tokens, deduplicated per assistant message id, which reconciles exactly with the final usage report. Per-message output counts are mid-stream snapshots and are not on the curve; see `product.md` section 5. Model-side tool calls are counted separately in `tool_calls`.
4. Hard timeout 30 minutes, kill and record `timedOut`.
5. Parse usage from the final `result` message (never from the array), carry `usageParsed` so missing is distinguishable from zero, compute imputed cost from `pricing.json`, label imputed everywhere. This reimplements v1's parser and its regression tests (array vs object vs NDJSON, missing vs zero); the v1 bench 002 zeroed-cost bug is the reason the flag exists.
6. Persist to `campaign.sqlite`: run row, events, full transcript, checker timeline, final-state snapshot (for checker audit), usage, outcome.

## 3. Stage 1 knowledge probe

The Brier-scored knowledge probe is a pre-registered secondary diagnostic on a deterministic, task-shape-balanced subset of Stage 1 runs only.
The initial subset is 10 task instances per suite, balanced across the five task shapes, crossed with all-off and all-on, both transports, and both repeats, for 240 probed runs.
The exact task IDs are frozen before Stage 1 results exist.

The probe is sent after the task has ended, without advance notice in the task prompt, by continuing the same model context with suite tools disabled.
A fresh model call supplied with the transcript is not an acceptable substitute because it measures transcript extraction rather than retained task context.
Same-context continuation had to be proved reliable before the probe could run, and it never was, so **the probe was omitted from Stage 1** and the campaign records `knowledge_probe_status = omitted_same_context_continuation_not_validated`.
The design below is what would be administered if that gate is met in a later stage.

Each probe contains six mechanically generated binary propositions derived from structured suite policy data: two task-relevant questions, two nearby transfer questions, one exception or boundary question, and one plausible false statement.
The response schema requires one `probability_true` value from 0 through 1 per proposition.
Malformed or missing probe responses remain missing and never become zero scores.
The harness stores the probe prompt, truth values, response probabilities, parse status, raw Brier components, and probe usage separately from the task run metrics.

## 4. Run guard

Refuses to start rather than warns:

- Max runs per campaign, max projected wall-clock per campaign (printed before start), max wall-clock per run.
- Prompt-hash check across cells before the first run.
- Generator version and interface code hash recorded per campaign; the analysis package refuses to aggregate across a hash change within a stage.

## 5. Storage layout

- `campaign.sqlite` per campaign: `runs`, `events`, `transcripts`, `checker_evals`, `usage`, `knowledge_probes`, `meta` (hashes, versions, pricing snapshot, design matrix).
- Ephemeral per-run suite DBs are not stored (recreatable from seed); the final-state snapshot is stored for audit.
- An export step writes JSON summaries (per-campaign overview, per-cell aggregates, per-run index) next to the sqlite for the viewer's fast paths.
- Publishing a campaign means committing its JSON summaries and shipping the bulk (the database, the per-run files, the report) as that campaign's release artifact with a checksum manifest; see `docs/modules/viewer.md`.

## 6. Running a campaign

Work in a scratch directory outside the repo, so the campaign database and its per-run workdirs stay out of it.
`plan` is idempotent, so re-planning the same stage adds nothing; `run` takes an exclusive lock, so a second executor refuses to start rather than double-claiming.
Plan one suite at a time when the stage restricts itself to one, as the shakeout does.

```bash
mkdir -p ~/tokenist-runs/<name>
uv run python -m packages.harness plan <stage> --campaign ~/tokenist-runs/<name>/campaign.sqlite --suites <suite> --model haiku
uv run python -m packages.harness run --campaign ~/tokenist-runs/<name>/campaign.sqlite --concurrency 4
uv run python -m packages.harness status --campaign ~/tokenist-runs/<name>/campaign.sqlite   # from another terminal
uv run python scripts/gate_report.py ~/tokenist-runs/<name>/campaign.sqlite                  # every pass criterion, cost, ceiling, dead and planted templates
```

Before spending quota, run `pytest`, `check_purity.py`, `check_generic.py`, `check_feasibility.py`, and `check_solvability.py 0 1 7 20`, and confirm `claude -p` answers without printing `Not logged in`.

`gate_report.py` carries two template checks that only a campaign can make, because offline the reference path runs identically in every cell.
A template that passed in no arm is dead, and a template whose passes are confined to one cell while another cell was tried and never won is a planted win: it contributes its whole weight to the bundle effect while saying nothing about the interface.
Both fail the gate, and both are the same rule in `packages/analysis/gate_checks.py` seen from opposite sides.

### Interruption

Stopping part-way is safe and expected, and nothing finished is repeated.
A run is claimed in a transaction and all of its results are written in one transaction at the end, so a run is either fully `finished` or not persisted at all.
On restart, `reset_stale(0)` returns rows still marked `running` to `queued` and only those are re-attempted; `claim` never selects a `finished` row.
A killed run leaves its hermetic workdir under `<campaign dir>/runs/`, which is disk litter rather than data.

An exhausted usage window is detected from the final result message and treated as void rather than as a result, because such a run had its context truncated mid-task.
Its transcript, events, checker timeline, and usage row are deleted, the run returns to `queued`, a `rateLimited` attempt row is kept for the audit trail, and the executor aborts with exit code 2.
Re-run the same command when the window resets.

`failed` and `timedOut` are terminal and are not retried, because most of them are results rather than flakes.
Put them back deliberately with `requeue --status failed` if the cause was environmental and is now fixed; `finished` can never be requeued.

### When a checker fails on a live run

A failing checker is not automatically a checker bug, but it is worth ten minutes.
Every run stores enough to settle it offline: `events` for what the agent did, `transcripts` for what it said including stderr, `checker_evals` for when if ever it first passed, and `runs.final_snapshot` for replaying the checker against the end state.
Failing in every cell and both transports is the signature worth looking at first.
If the agent reached a correct end state and the checker still said no, that is a defect: fix the checker, add the wording as the definition's variant path, and re-run.
If the agent did something else or ran out of turns, that is a result.

### Failure modes

| Symptom | Cause | Action |
|---|---|---|
| `Not logged in` in the first result message | subscription auth missing in the allowlisted environment | log in with `claude` in a normal shell; never add an API key |
| Executor exits 2 saying it was rate limited | five-hour subscription limit | expected; the interrupted run was discarded and requeued |
| `run exposed non-interface tools [...]` | Claude Code changed its default tool surface | re-check the environment facts in CLAUDE.md, update `DISABLED_BUILTINS` |
| `MCP run never saw a tokenist tool` | the stdio server did not connect while already `connected` | a real capability failure, not the startup race |
| `campaign code hash changed after planning` | a file inside `interface_hash` was edited mid-campaign | re-plan into a fresh campaign file |
| Everything `timedOut` at the turn cap (40, `MAX_TURNS` in `packages/core/tasks.py`) | `--max-turns` too tight, or the interface is unusable in that cell | inspect a transcript before touching the cap |

## 7. CLI sketch

Every command takes `--campaign <file>`, omitted here for width.

```
python -m packages.harness plan screen --seeds 0,7,20 --repeats 2 --max-runs 2200
python -m packages.harness run --concurrency 3                  # resumable executor
python -m packages.harness status                               # queue and outcome counts
python -m packages.harness export --directory viewer/data/<id>  # JSON exports for the viewer
python -m packages.analysis report                              # effects, exposure, endpoint coverage
```

The run cap is 2,000 by default and the headline screen is 2,160 runs, so that stage has to raise it deliberately, which is the guard doing its job rather than an inconvenience.
