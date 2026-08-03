# Tokenist - Product Design

Status: phases 0 to 6 built and signed off; Stage 1, the headline screen, has run.
This document is the single source of truth for goals and design decisions.
Module-level detail lives in `docs/`, the findings are in `results.md`, and the write-up is `README.md`.

---

## 1. What Tokenist is

Tokenist is a benchmark for agent-facing interface design.
It measures which AXI guidelines actually make an agent cheaper, faster, and more correct, on realistic enterprise workloads.

Three questions, in priority order:

1. **Which affordances carry the effect?** Per-guideline deltas with confidence intervals, not one aggregate number.
2. **Does transport matter?** CLI versus MCP, measured across all affordance combinations, so we can answer "is CLI better only when paired with the other affordances?"
3. **How big is the bundle effect?** Everything-on versus everything-off, the number people will quote.

The primary axes of comparison are cost (tokens, with imputed dollars), tool calls (totals and failures), and correctness (checker pass rate).

## 2. History and rationale for v3

- **v1 (built):** an alchemist-workshop puzzle with three hand-built arms (naive MCP, ergonomic MCP, AXI CLI). Its measurement machinery was good; its evidence was one anecdote on one synthetic game.
- **v2 (designed, never built):** generated synthetic service domains with compiled interfaces and a blinding protocol. Statistically strong but abstract, expensive, and hard for practitioners to relate to.
- **v3 (this):** hand-built realistic suites with seeded data and mechanically toggled affordances. It trades v2's generality claim for realism and relatability, and keeps v2's measurement invariants wholesale.

The v2 design remains the reference for a follow-up generality study.
Its fairness invariants, harness design, and analysis discipline carry into v3 unchanged.

## 3. Design decisions

Each decision is settled and has a short rationale here so it is not relitigated mid-build.

### D1. Realistic hand-built suites over generated synthetic domains

Realism is the point of v3: tasks like "customer asks about a refund, find the right policy for the right product" are what enterprises actually run agents on, and results phrased in those terms travel further.
The cost is two known critiques, addressed in section 9.

### D2. Three suites: Customer Support Desk, Incident Alerting & Routing, Order & Inventory Ops

Chosen from a brainstorm of eight for coverage of the five task shapes (retrieval under pagination, multi-step mutation, error recovery, policy inference, batch with partial failure) and for spanning data shapes from nested ticket threads to flat stock tables, which matters for the compaction factor.
HR/IT Service Desk is the designated fourth suite if replication needs it.
Rejected: Finance (overlaps support), CRM (shallow tasks), DevOps (heavily contaminated), BI (tests the model, not the interface).

### D3. Fixed schema, seeded data

Each suite's schema, tools, policies, and error taxonomy are hand-built once and frozen.
All content (people, products, services, schedules, stock, timestamps, policy parameters) is generated per seed with seeded Faker.
Same format every seed, unique content every seed.
No task instance is answerable from memory, every run is deterministic and replayable, and fresh held-out task sets can be minted at any time.
See `docs/modules/seeding.md`.

### D4. Real-looking fictional data

Data reads like a real company (fictional names, products, teams), not synthetic vocabulary.
Pretraining priors about, say, refund workflows are identical in every cell, so factor deltas remain attributable to the interface.
Difficulty lives in seed-specific policy parameters and data, which priors cannot answer.

### D5. Six factors plus transport as a blocking factor

| Factor | Off | On |
|---|---|---|
| F1 Compaction | Raw JSON responses | TOON tabular encoding at the output boundary |
| F2 Aggregation | One tool per operation | Composite ops for common multi-call sequences |
| F3 Summaries | Raw payload only | Pre-computed result and state summaries |
| F4 Actionable errors | Bare code and message | Error plus offending field, valid values, precondition |
| F5 Hints | None | 1-3 rule-generated next-step options per response |
| F6 Progressive disclosure | Full flat schema up front | Short surface with drill-down help |

Transport (MCP server versus CLI) is a blocking factor: every cell is emitted as both, from the same interface model, over the same engine.
Factor implementations are mechanical and suite-generic (invariant 6 in `CLAUDE.md`).
See `docs/modules/interface-layer.md`.

### D6. Resolution IV fractional factorial, 16 cells

Full factorial over six factors is 64 cells per transport, infeasible under a subscription.
A 2^(6-2) resolution IV design (16 cells) estimates all six main effects unconfounded with two-factor interactions.
Two-factor interactions are confounded in pairs; we state that limitation rather than quietly reporting interactions.
The transport-by-affordance question is answered in the dedicated transport stage.

### D7. Python everywhere, JS only in the viewer

The workload is dominated by `claude -p` subprocesses, so performance is irrelevant and velocity plus the statistics ecosystem decide.
Python with Typer for CLIs, the official MCP Python SDK for servers, pytest for tests, uv for environments, statsmodels/pymer4 for mixed-effects models.
The results viewer is a static site and must run in a browser, so it is the one JS component.

### D8. Local subscription execution

All runs are local `claude -p` subprocesses billed to a Claude Code subscription.
Haiku is the primary model (cheap, and weaker models plausibly benefit most from affordances), concurrency 3-5, with rate limits treated as normal events.
Dollar cost is imputed from token counts and published per-million rates, always labelled imputed.
This constraint shapes the harness; see `docs/modules/harness.md`.

### D9. SQLite state, everything published

Each run gets an ephemeral suite DB built from its seed; tool calls mutate it; checkers read it.
All results (runs, tool-call events, transcripts, checker timelines, usage) land in a durable `campaign.sqlite`, committed to GitHub, and browsed through a static viewer on GitHub Pages that drills down to raw transcripts.
See `docs/modules/harness.md` and `docs/modules/viewer.md`.

### D10. Knowledge probe as a scoped Stage 1 diagnostic

The v1 Brier-scored knowledge probe carries into v3 as a pre-registered secondary diagnostic on a deterministic, task-shape-balanced subset of Stage 1 runs.
The probe is administered only after task completion, without advance notice, in the same model context with tools disabled.
It uses mechanically generated binary propositions grounded in structured suite policy data and reports raw mean Brier loss, with completion rate reported separately.
It is excluded from the main factorial, transport, and tier stages.
If `claude -p` cannot reliably continue the same context, the probe is omitted rather than approximated with a fresh model reading the transcript.

## 4. The corpus

Each suite ships 30-50 seeded task templates stratified by shape:

| Shape | Example |
|---|---|
| Retrieval under pagination | "How many open tickets mention the Nimbus X2 across all pages?" |
| Multi-step mutation | "Reallocate pending orders in region R to warehouses with spare capacity." |
| Error recovery | Obvious approach hits a fixable error; success requires reading it and correcting. |
| Policy inference | Solvable only by finding and applying the right seed-specific policy. |
| Batch and partial failure | Bulk operation where a subset fails and must be reconciled. |

### Shape definitions

Shape is a reporting stratum, so the label has to be a definition rather than an impression.
Several templates carried the wrong one: a task that added a single note sat in batch-partial, and batches of two items were called batch work.
Each of the 90 templates was re-audited against these definitions, and each suite's `tasks.py` records the label and its one-line justification per template.

| Shape | A template carries this label only if |
|---|---|
| Retrieval | The answer is a value the agent reports rather than a state change, and reaching it needs either a walk the cursor has to follow or a join the surface's filters cannot express. Reading a count field off page one does not qualify, whatever the row set behind it. |
| Mutation | The task is one or more state changes with no planted failure and no policy to infer; success is the final state. |
| Error recovery | A correct first attempt hits a planted engine error, and success requires reading that error and taking a different action. The prompt must not name the error or the recovery. |
| Policy inference | The correct action depends on a seeded policy that is only discoverable from the data (a policy article, a schedule, an escalation table), and the prompt must not name the outcome. |
| Batch and partial failure | At least 6 independent work items in one call or one loop, of which at least one is planted to fail, and success requires reconciling the successes with the failures. |

Every suite carries 6 templates of each shape, so the per-shape strata are balanced by construction and a shape's estimate is never dominated by one suite.
A template that fits no definition is rewritten or, failing that, labelled `other` and excluded from confirmatory per-shape analysis; none currently carry that label.

The retrieval definition was tightened on 2026-07-30 and all eighteen retrieval templates were rewritten against it.
The old wording, "at least one paginated read", was satisfied by reading `total_count` off the first page of a paginated operation, which is what five of the count templates had become in every cell.
Two mechanical checks now enforce the new wording instead of the audit comment asserting it: the gate re-derives each answer from only the rows the reference path's reads returned, and it refuses any reported answer equal to the `total_count` of the read the question is about.
The first of those is also what makes a paginated reference path honest, because a path that reads one page of a seventeen-page question no longer passes.

Shape is not only a coverage goal, it is a reporting stratum.
Measured on Stage 0 and a paired probe over every template, Haiku's bundle-off baseline is about 93 percent on retrieval and simple mutation and about 70 percent on the other three shapes.
The first group is at ceiling: the most a perfect interface could add there is roughly 7 points, well under the +0.15 this study is sized to detect, so no pre-registered effect can appear on those shapes whatever the interface does.
Correctness is therefore reported per shape as well as pooled, decided 2026-07-29 before any Stage 1 run existed; see `docs/modules/analysis.md`.
Dropping those templates instead was considered and rejected, because they are the retrieval and simple-mutation shapes in their entirety and removing them would delete a whole row of this table from the benchmark.

A task template plus a seed yields a task instance: a natural-language prompt with seed-specific entities, and a programmatic checker (a pure predicate over DB state).
Checkers never inspect the trajectory; there is no reference solution path in scoring.
Answers given in prose are scored on the facts they carry (the number, the identifier, the verdict), never on matching a reference sentence, so any correct wording passes.

Every generated instance passes a solvability gate that replays three paths on a throwaway clone: a reference path the checker must accept, a semantically equivalent but differently expressed path it must also accept, and a plausible wrong path it must reject.
Replaying only the reference path is not enough - a checker that scores against its own reference string satisfies itself by construction, and a placeholder predicate that anything satisfies passes too.

## 5. Measures

Primary, matching the three axes:

- **Correctness:** fraction of task instances whose checker passes, plus success@budget curves.
- **Cost:** input, output, and cache tokens; imputed dollars; turns; wall-clock.
- **Tool calls:** totals, failed calls, invalid-argument calls, redundant (byte-identical response) calls.

The checker is evaluated server-side after every mutating call, recording `first_pass_tokens` and `first_pass_call_index`.
This makes success@budget exact at any threshold and makes overshoot (`context_tokens - first_pass_tokens`) a free diagnostic.

Both of those token figures are billed context tokens: fresh input, cache writes, and cache reads, excluding output.
Deduplicated per assistant message they reconcile exactly with the run's final usage report, whereas the per-message output count is a mid-stream snapshot that reads as single digits against a real several hundred, so no output figure can be attributed to a particular call.
Output is therefore reported per run only, and it is the smaller part: 2 to 4 percent of tokens in live Haiku runs.
Context is also the part an interface can actually change, which is what the benchmark is asking about.

Tool calls are counted separately from tokens (`tool_calls`), because one shell call can make several engine invocations and the two axes then move independently.
A CLI run that chains six lookups into one call spends one call's context and six invocations' work; both numbers are the finding.

Secondary diagnostics: error-recovery rate, context efficiency (tool-output tokens per useful action), context overflow rate, and wrong-action severity where the suite defines it (paging the wrong person is worse than a wrong Slack ping).

All metrics come from the server-side event log, never agent self-report.

## 6. Analysis

Mixed-effects models with task as a random effect and suite reported both pooled and per-suite:

```
success ~ F1 + F2 + F3 + F4 + F5 + F6 + transport + (1|suite/task)
logcost ~ F1 + F2 + F3 + F4 + F5 + F6 + transport + (1|suite/task)
```

With three suites, suite is honestly a fixed stratum, not a sampled population.
The claim is "on these three realistic workloads", stated plainly.
A factor that helps on only one suite is itself a finding, so per-suite effects are always reported alongside pooled ones.

Effect sizes with confidence intervals, Holm correction on the primary family, no bare p-values, no single runs.
The analysis script is written and validated on simulated data (known injected effect recovered, false-positive rate near alpha) before any real campaign.
See `docs/modules/analysis.md`.

## 7. Campaign plan

Staged, each stage gating the next.
Wall-clock assumes roughly 3 minutes per Haiku run at concurrency 4, running in the background, with rate-limit backoff.

| Stage | Design | Runs | Purpose |
|---|---|---|---|
| 0 Shakeout | 1 suite, 10 tasks, 2 cells, all transports | ~60 per suite | Harness, queue, usage parsing, viewer end to end |
| 1 Headline screen | all-off vs all-on x 3 suites x 30 tasks x 2 transports x 3 seeds x 2 repeats | 2,160 | Is AXI worth measuring at all, and does transport change the answer |
| 2 Factorial | 16 cells x 3 suites x 30 tasks x 1 transport | 1,440 | **Per-principle main effects: which of F1-F6 actually pays** |
| 3 Transport | 16 cells x task subset x 2 transports | ~1,000 | Per-principle transport interactions |
| 4 Tier check | top 2 factors on Sonnet and Opus, small slice | ~300 | Do effects hold above Haiku |

Stage 2 is the per-principle split and the reason the benchmark exists.
Stage 1 only asks whether the six guidelines together are worth anything; Stage 2 is what says which ones.
It is a resolution IV fractional factorial in 16 cells, so each of F1-F6 gets a main effect estimated clear of two-factor interactions - at the cost that the two-factor interactions are aliased with each other and cannot be separated.
That trade is deliberate: six clean main effects at 1,440 runs, against 3,840 for the full 2^6.

### Stage 1 is the go/no-go, and it is a 2x2

Stage 1 is the first stage that produces reportable data, and it is deliberately the whole question in miniature.
Transport is crossed with the bundle rather than held constant, which makes it a 2x2 rather than a three-arm comparison:

| | MCP | CLI |
|---|---|---|
| **All factors off** | naive-MCP | naive-CLI |
| **All factors on** | AXI-MCP | AXI-CLI |

The two arms embody the trade a team actually faces, and neither side of it is a handicap we imposed.
MCP is handed the entire surface before the first turn, as schemas the protocol injects, and it validates arguments itself.
The CLI is handed the same surface as a generated document, and in exchange it can work on a result with standard shell filters before that result ever reaches the model's context, which MCP cannot do at all.
Whichever way the comparison lands, it lands on that trade rather than on our own ergonomics.

The CLI arm's filters are the ones that ship on any Linux system: `grep`, `awk`, `sed`, `head`, `tail`, `sort`, `uniq`, `wc`, `cut`, `tr`, and `xargs`, plus `&&` chaining.
`jq` is deliberately excluded, because it is not standard and crediting the arm with it would measure an affordance many deployments do not have.
That exclusion couples F1 to the transport in a way worth watching: JSON is awkward to filter with `grep` and `awk`, while TOON is line-oriented and tabular, so compaction may be what makes the CLI's own advantage usable at all.

Crossing costs nothing extra and buys two things a single-transport design cannot give: the transport main effect, and the cell-by-transport interaction.
Whether the guidelines matter more over MCP than over CLI is arguably the most interesting single result the benchmark can produce, because it is the question a team choosing between an MCP server and a CLI actually faces.

**Why this size is enough.**
The extreme-cell contrast is the sum of all six factor effects, so the expected effect is much larger than any single factor and the required N collapses.
On cost, a single factor assumed at d=0.25 stacks to something like d=0.75 to 1.25, putting n per arm between 10 and 28.
On correctness, against a 0.70 baseline, detecting a combined +0.15 needs roughly 118 per arm, and +0.10 roughly 290; pairing by task pulls both down, because each task is its own control across cells.
The screen runs across seeds 0, 7, and 20 with 2 repeats, 2,160 runs, giving 540 task-paired observations in each of the four cells.
The second repeat is what the calibration mini-probe bought: at one repeat each task shape gets 108 paired observations and a minimum detectable risk difference of 0.165 to 0.186, above the +0.15 the study is sized for, and at two it gets 216 and 0.117 to 0.131.
Three seeds rather than one is a 2026-07-31 decision that follows from the task-family rebuild: once families plant by property and rotate their answers per seed, a new seed mints 90 genuinely new instances instead of correlated replicas, so seeds are where extra spend buys information.
The primary inference still clusters on family, so the effective sample size grows sub-linearly with seeds; the gain is concentrated exactly where it is needed, in the per-shape strata and in the interval width the falsification criterion in `docs/estimand.md` requires.
The three seeds are the reduced screen's own seeds, so the calibration probe (run on seeds 0 and 7) and both screen stages share one gate-tested seed set.
`--repeats 2` doubles the stage to 2,160 and exists as a deliberate top-up for a wide interval rather than as the default spend; the snapshot carries a design justification for the single repeat, since pairing already absorbs run-to-run noise.

**What it gates.**
Stage 1 gates stage 2: if all-on versus all-off shows nothing, the factorial cannot resolve individual factors and is not run, and that is learned for about 15 percent of the programme's cost.
The inference does not run the other way without care.
A null headline does not prove no factor matters, because six factors can partially cancel - compaction helping while hints hurt.
A null result therefore sends the question back to a reduced screen over individual factors, not to the end of the programme.

**What it gated.**
Stage 1 ran on 2026-08-01 and returned a clear effect on both primaries, so the gate opens and stage 2 is committed; the numbers are in `results.md` section 1.
One qualification travels with that: F6 was never administered at dose, so the factorial has to give progressive disclosure a design in which drill-down is actually exercised before it can be estimated at all.

The Haiku-first headline is always reported with its tier; stage 4 exists to check whether effects shrink on stronger models.
If affordances matter most for cheap models, that is itself a headline ("AXI lets you ship Haiku where you needed Sonnet").

## 8. Execution constraints

Inherited from the v2 design and unchanged in substance:

- Durable on-disk queue: one row per (suite, task, cell, transport, repeat), deterministic run IDs, idempotent re-runs, kill-and-resume anywhere.
- `rateLimited` is a first-class run outcome, distinct from `timedOut` and `finished`, with automatic parking and backoff.
- Run guard: refuse to start a campaign whose projected wall-clock exceeds the cap; hard per-run timeout (30 minutes) and a 40-turn cap.
  The cap is one number in one place, `MAX_TURNS` in `packages/core/tasks.py`: the feasibility check measures every template against it, the pre-registration snapshot inherits it through `BUDGET`, and `tokenist run` refuses a `--max-turns` that contradicts the committed snapshot.
- Usage parsed from the final `result` message with a `usageParsed` flag, so a missing parse is never mistaken for a genuine zero (the v1 bench 002 bug).
- Hermetic run workdirs: no global skills, no project CLAUDE.md, nothing else on PATH.

## 9. Validity

The two critiques the v2 design was built to kill return with hand-built suites, so the defence is explicit:

**Pretraining contamination.**
The model knows what refund workflows look like in general.
Mitigation: priors are constant across cells, so factor deltas isolate the interface; and all task-deciding content (policy parameters, schedules, stock, entities) is seed-generated and unmemorisable.

**Designer knew the answer.**
Whoever builds an ergonomic interface for tasks they wrote can bake solutions in.
Mitigation: (1) all factor implementations are mechanical and suite-generic, enforced by lint; (2) a parity test asserts every cell exposes identical facts and capabilities; (3) task instances and expected outcomes are generated from seeds after the interface layer is frozen; (4) everything is published, down to raw transcripts, so anyone can audit.

**Scope of the claim.**
Three suites cannot support "AXI works in general".
The claim is scoped to these workloads; a generated-domain design remains available as the follow-up generality study.

**Model-tier specificity.**
The factorial runs on Haiku; stage 4 replicates top factors on Sonnet and Opus; the write-up names the tier in every headline.

## 10. Non-goals

- No LLM-as-judge, no trajectory-match metrics, no reference-trajectory scoring.
- No cloud fan-out, managed eval products, or real-time dashboards.
- No game framing, economy, or compounding resource loops.
- No dependence on `total_cost_usd` from subscription runs.
- No hand-tuning any interface per suite beyond the mechanical factor implementations.

## 11. Repo layout

```
README.md                    the write-up: what was tested and what Stage 1 found
CLAUDE.md                    build notes: invariants, settled decisions, environment facts
product.md                   this document
results.md                   findings, campaign by campaign
docs/
  estimand.md                the scope sentence every claim is checked against
  suites/                    one doc per suite, plus the realism and provenance audits
  modules/                   seeding.md, interface-layer.md, harness.md, analysis.md, viewer.md
  assets/                    the README's charts
research/                    the survey of shipped MCP servers and AXI CLIs the poles are pinned to
preregistration/             the Stage 1 snapshot and the calibration probe behind its power section
spec/                        frozen contracts (pydantic models)
packages/
  core/                      engine protocol, store, seeding framework, task gate
  suites/                    one package per suite
  interface/                 factor passes + MCP and CLI emitters
  harness/                   queue, run guard, claude -p driver, usage parsing
  analysis/                  paired estimators, mixed models, simulation, exports
viewer/                      static site (JS) over the JSON exports
scripts/                     purity, genericity, solvability, feasibility, dose measurement
tests/                       pytest suite
```

## 12. Glossary

- **Suite:** one enterprise scenario (schema + engine + tools + policies), e.g. Customer Support Desk.
- **Seed:** integer that deterministically generates a suite's data and task instances.
- **Task template / instance:** a parameterised task shape / that template instantiated against one seed's data, with prompt and checker.
- **Factor:** one binary AXI affordance toggle (F1-F6).
- **Cell:** one combination of factor values.
- **Transport:** MCP or CLI presentation of the same interface model.
- **Run:** one agent attempt at one (suite, task, cell, transport, repeat) tuple.
- **Campaign:** a set of runs executed together under one queue and run guard.
- **Stage:** a gated phase of the campaign plan (0 shakeout through 4 tier check).
