# Tokenist - build notes

Tokenist is a benchmark that measures which AXI interface guidelines (compact output, aggregation, summaries, actionable errors, hints, progressive disclosure) actually make agents cheaper and more correct, on realistic enterprise tool suites.

`README.md` is the write-up and the place to start reading.
`product.md` is the full design, `results.md` is the findings record, and `docs/modules/` holds the module docs.
This page is the working brief for anyone changing the code: the rules a change has to respect, and the environment facts the harness depends on.

## Where the project is

Phases 0 to 6 are built and their gates are signed.
Stage 1, the headline screen, ran on 2026-08-01 over 2,160 runs and is reported in `results.md` and `README.md`.
Stage 2, the 16-cell fractional factorial that splits the bundle effect per guideline, is the next campaign and has not been run.

## Task checkers and the gate

`packages/core/tasks.py` holds the shared `TaskDefinition` and the gate; each suite's `tasks.py` supplies 30 definitions.

- Binders run once against the pristine seeded database and their result is frozen into the run's private config. Both the in-run transport process and post-run scoring read that frozen copy, because rebinding mid-run would describe a different task than was planned.
- Prose answers are scored on content: numbers via `has_number`, identifiers via whole-token `mentions`, verdicts via `verdict`. Never compare an answer to a reference sentence.
- Every definition declares reference, variant, and wrong paths. `run_task_gate` requires the checker to accept the first two and reject the third; `scripts/check_solvability.py` runs the whole thing per suite per seed.
- Those three paths run with the bound answer in hand, so they prove a task is achievable, not that an agent could find the answer. Two further checks prove reachability. Every entity the reference path acts on must be named in the prompt or returned by an earlier read in that same path, so reference paths must include the lookups a real solution needs. Every retrieval task declares an `answer_perturbation` that moves its answer; if the reference path's reads return the same thing either side of it, the surface cannot see what the task asks about and the gate fails.
- Reference paths are therefore part of the contract, not decoration. Adding an operation call to satisfy the reachability check is only correct when that call is how an agent would genuinely discover the value.
- Generators plant the situations tasks need and assert them afterwards, so binders find a real case on every seed instead of relying on the random stream.

## Environment facts the harness depends on

Verified against Claude Code 2.1.220. Re-verify on upgrade; `_assert_tool_surface` fails the run if the tool surface drifts.

- `--bare` forces API-key auth and cannot be used: subscription runs report `Not logged in`.
- `--safe-mode` disables MCP servers, including ones passed with `--mcp-config`, so it cannot be used either.
- Any `--tools` value other than `default`, and any `--disallowedTools` entry naming `ToolSearch`, also strips MCP tools from the model. The capability boundary therefore comes from `--allowedTools` under `--permission-mode dontAsk`, which does deny non-allowlisted commands.
- `ENABLE_TOOL_SEARCH=false` is required, or MCP tools are deferred behind Claude's own tool search, which confounds F6.
- Permissions cannot draw the CLI arm's boundary. With only `Bash(tokenist *)` allowed under `dontAsk`, `tokenist x | grep y` runs and so does a bare `grep`; only redirection and unlisted programs such as `jq` are refused. The boundary is a `PreToolUse` hook instead (`packages/harness/bash_guard.py`), passed through `--settings`, which still works with `--setting-sources ""`.
- Command substitution is refused by Claude Code itself under `dontAsk`, whatever the allowlist says. `xargs` fan-out is not, so that is how the shell arm loops.
- Assistant messages arrive once per content block, sharing one id and one usage snapshot; deduplicated by id their context classes reconcile exactly with the final result usage, but their `output_tokens` is a mid-stream snapshot and is unusable per call.
- Some Bash commands (`ls`) are permission-free, so per-run private files live outside the agent's cwd.

## Settled decisions

These are settled, and each one has cost a campaign or a review round to settle. Do not relitigate them mid-build.

1. Three hand-built suites with seeded data: Customer Support Desk, Incident Alerting & Routing, Order & Inventory Ops. See `docs/suites/`.
2. Six binary factors F1-F6 (compaction, aggregation, summaries, actionable errors, hints, progressive disclosure), with transport (MCP vs CLI) as a blocking factor. See `docs/modules/interface-layer.md`.
3. Staged campaigns: shakeout, headline screen, 16-cell resolution IV fractional factorial, transport, tier check. See `product.md` section 7.
4. Stage 1 is the headline screen and the programme's go/no-go: all-off versus all-on crossed with transport, all three suites, all 30 tasks, seeds 0, 7, and 20, two repeats. Plan it with `--stage screen`, `seeds=(0, 7, 20)`, and `--repeats 2`. The second repeat is not a top-up: the calibration mini-probe put the one-repeat per-shape MDE at 0.165 to 0.186 against a pre-registered +0.15, and two repeats brings it to 0.117 to 0.131.
5. Two transport arms, `mcp` and `cli`, and they embody a trade rather than a handicap. MCP is handed the whole surface up front as injected schemas and validates arguments itself; the CLI is handed the same surface as a generated document and in exchange gets the shell filters that ship on any Linux system (`grep`, `awk`, `sed`, `head`, `tail`, `sort`, `uniq`, `wc`, `cut`, `tr`, `xargs`, `&&`), which let it work on a result before it reaches the model's context. `jq` is excluded on purpose as non-standard. An earlier three-arm split, which gave shell composition its own arm, was collapsed into these two on 2026-07-29 after transcripts showed the third arm never piped anything.
6. Both transports must be given the same information for free. MCP injects its tool schemas into context; the CLI therefore gets an equivalent generated skill document in its system prompt, and real flags rather than a positional JSON blob. This is a fairness repair, not a capability grant, and the parity test is what proves it.
7. Python everywhere (suites, interface layer, harness, analysis), Typer for CLIs, pytest for tests, uv for env management. JavaScript only inside the static results viewer.
8. Suite schemas and tools are hand-built once; all data is generated per seed with seeded Faker. Same shape every seed, unique content every seed. Real-looking fictional data, not synthetic vocabulary.
9. Runs execute locally as `claude -p` subprocesses on a Claude Code subscription. Haiku is the primary model, concurrency 3-5. Cost is imputed from token counts and always labelled imputed.
10. State: one ephemeral SQLite suite DB per run (recreated from seed), one durable `campaign.sqlite` for results. Summaries are published in this repo and the bulk artifacts as a release per campaign, browsed via the static viewer.
11. The Brier-scored knowledge probe runs as a pre-registered secondary diagnostic on a deterministic, task-shape-balanced subset of Stage 1 only. It appears after task completion without advance notice, in the same model context with tools disabled. If same-context continuation is not reliable, omit the probe rather than substitute a fresh transcript-reading call. It was omitted in Stage 1 on exactly that ground.

## Rules a campaign has to clear

Nothing may be planned as a data stage from a dirty tree, without a pre-registration snapshot whose power section was filled from a calibration probe, or (for the reduced screen) with fewer than three seeds and two repeats.
The pre-registration is a committed file, verified against the code about to run: `verify_preregistration` refuses a snapshot whose scope sentence, design hash, endpoint list, budget, or reading rules are not this code's.

## Phases and gates

Each phase has a gate. Do not start a phase until the previous gate passes.

| Phase | Deliverable | Gate | |
|---|---|---|---|
| 0 Planning | `product.md` + all module docs | Design sign-off | **signed** |
| 1 Core | `spec/` contracts, seeding framework, store schema, engine protocol | Determinism test: same seed twice gives byte-identical DBs | **signed** |
| 2 Suites | support desk, then alerting, then inventory ops | Per suite: determinism, task solvability gate (reference, variant, and wrong paths), engine purity check | **signed** |
| 3 Interface layer | factor toggles + MCP and CLI emitters | Parity test (identical facts every cell) + transport equivalence test | **signed** |
| 4 Harness | durable queue, run guard, `claude -p` driver, usage parsing | Stage 0 shakeout campaign completes and resumes after a kill | **signed** |
| 5 Analysis | mixed models + simulation | Simulation recovers a known injected effect; false-positive rate near alpha | **signed** |
| 6 Viewer | static site over the campaign exports | Drill-down to a raw transcript works from a published file | **signed** |
| 7 Campaigns | stages 1-4 | Each stage gates the next (see `product.md` section 7) | stage 1 done |

## Invariants (violating any invalidates results)

1. One engine per suite, identical semantics in every cell. Cells differ in presentation, aggregation, and guidance only, never in underlying facts or capability.
2. Task prompts are byte-identical across cells, hash-asserted by the harness. Prompts never name tools or strategies.
3. The suite engine is deterministic: final state is a pure function of (seed, ordered action list). No `random`, `datetime.now`, clock, network, or env reads inside engine code. Enforced by a purity check script.
4. All metrics are computed server-side from the run event log, never from agent self-report.
5. Checkers are pure predicates over final (or intermediate) DB state. Never inspect the agent's trajectory, never use an LLM judge, and never require an exact answer string.
6. Factor implementations are mechanical and suite-generic. No factor code may branch on suite identity, seed, or task text.
7. Runs execute in a hermetic workdir: no global skills, no project CLAUDE.md, no other Tokenist tooling on PATH.

## Never reintroduce

- LLM-as-judge or trajectory-match scoring.
- Cloud fan-out, managed eval products, real-time dashboards.
- Dependence on `total_cost_usd` from `claude -p` (subscription runs report it as zero or garbage; use token counts and imputed cost, and keep the `usageParsed` flag so missing is distinguishable from zero).
- A "wait for the MCP server to connect" line in the MCP briefing. It was tried and reverted: it is a strategy hint the CLI arm never gets, sitting inside the comparison the headline stage exists to make. The bounded startup retry is the fix.
- `$(...)` substitution in the shell arm's guard. Claude Code denies command substitution under `dontAsk` regardless of the allowlist, so the guard would advertise what the environment blocks.
- Assistant turns as an endpoint. Claude Code's `num_turns` counts tool round-trips, so `turns == tool_calls + 1` held on all 359 calibration runs, and declaring both would put one measure in the primary family twice.
- Output tokens on the token curve. Per-message `output_tokens` in the stream are mid-stream snapshots, single digits against a real several hundred; only the run total is trustworthy, which is why the curve is billed context tokens.

## Repo map

- `README.md` - the write-up: what was tested, how it was kept fair, and what Stage 1 found.
- `product.md` - full design: goals, decisions, measures, campaign plan.
- `results.md` - the findings record, campaign by campaign, with the standing limits on every number.
- `docs/estimand.md` - the scope sentence every claim is checked against.
- `docs/suites/` - one doc per suite: situation, data model, tools, policies, seeding, tasks; plus the realism and recoverability audits and the composite provenance record.
- `docs/modules/` - seeding, interface layer, harness, analysis, viewer.
- `research/` - the survey of ten shipped MCP servers and AXI CLIs the factor poles are calibrated against, and the realism assessment built on it.
- `preregistration/` - the Stage 1 snapshot, committed before the first run existed, and the calibration probe its power section was filled from.
- `scripts/` - `check_purity.py` (engine purity), `check_generic.py` (factor code is suite-generic), `check_solvability.py` (task gate for every suite and seed), `check_feasibility.py` (every template against the turn cap), `measure_doses.py` (factor doses).

## Conventions

- Long Markdown: one sentence per physical line. Never use the em dash character, use "-".
- Column and code names follow the glossary in `product.md` (suite, task, cell, factor, transport, run, campaign, stage).
