# The estimand

Written 2026-07-30, at the head of the second repair round, because every past over-claim in this programme traces to drift between two different questions: "do these six guidelines help agents" and "does interface polish help Haiku on these three fixtures".
This page fixes the second one as the thing actually measured, and every design choice downstream is checked against it.

It is deliberately short. If a claim, a table header, or a pre-registration section cannot be derived from this page, it is out of scope, and the fix is to change this page on purpose or to change the claim.

## 1. The scope sentence

This sentence is inherited verbatim by every pre-registration snapshot and by every external write-up:

> Tokenist estimates the effect of six AXI interface guidelines, at the doses recorded in the campaign's own exposure report and as implemented by the benchmark's author, on the correctness and context cost of Claude Haiku driven by `claude -p` under Claude Code, over instances of 90 hand-authored task families across three hand-built enterprise suites, presented over an MCP server and over a CLI with a fixed standard filter set.

Everything in the four sections below is that sentence unpacked.

## 2. What population of tasks the claim covers

The unit of analysis is a **task instance**: one of 90 task families instantiated against one seed.

- The families are hand-authored, 30 per suite, 6 per shape per suite, in three suites chosen for shape and data-shape coverage from a brainstorm of eight (`product.md` D2).
- They are not a sample from a measured workload distribution, and no such distribution exists for this study. The population is therefore **the families themselves**, and the claim generalises over *instances* of those families (seeds and parameter draws), not over enterprise workloads at large.
- A family is a parameterised generator rather than a fixed instance, so "instances of these families" is a real population with a sampling mechanism (the seed and the family's own parameter draws) rather than a euphemism for 90 fixed cases. That is what makes the effective sample size roughly the number of families and what makes a held-out panel mintable.
- Statistical dependence follows the same structure: runs of one family are correlated, so the family is the cluster and the primary inference is cluster-honest (3.1).

What the claim does not cover, stated so it cannot be quietly assumed: task shapes outside the five in `product.md` section 4, surfaces larger or smaller than 10 to 16 operations, workloads whose data is not seed-generated, and any workload where the agent writes code rather than calling operations.

## 3. What agent

Named exactly, because the tier and the harness are part of the estimand and not incidental:

- **Model:** Claude Haiku, resolved at plan time to a fully qualified model id which is stored in campaign meta and asserted on every run (`resolve_model` and `ModelDrift` in `packages/harness/execution.py`). A campaign that a different model answered is a failed run, not a data point.
- **Harness:** `claude -p` from Claude Code 2.1.220, `--permission-mode dontAsk`, `--setting-sources ""`, `ENABLE_TOOL_SEARCH=false`, a 40-turn cap, a 30-minute per-run timeout, a hermetic workdir, and the `PreToolUse` bash guard as the CLI arm's boundary. The environment facts this depends on are listed in `CLAUDE.md` and re-verified on upgrade.
- **Execution:** local subprocesses on a Claude Code subscription. Decided 2026-07-30: metered API execution was considered and rejected on cost, so the environment guards from the first repair (proxy refusal, model pinning, per-attempt recording) stay load-bearing rather than becoming belt-and-braces.
- **Transports:** an MCP stdio server, and a Typer CLI plus the filter set that ships on any Linux system (`grep`, `awk`, `sed`, `head`, `tail`, `sort`, `uniq`, `wc`, `cut`, `tr`, `xargs`, `&&`). `jq` is excluded on purpose.

Any headline names the tier and the harness version. "AXI helps agents" is not a sentence this design can produce; "AXI at these doses moved Haiku's correctness on these families by X under Claude Code 2.1.220" is.

## 4. What "effect" means

**Primary correctness contrast.** All-on minus all-off, as a paired risk difference over family-level clusters, tested with an exact paired test (`packages/analysis/paired.py`). The pairing is by (suite, family, seed, transport, repeat); the clustering is by (suite, family). Reported pooled, and per task shape as an exploratory stratum unless a shape-by-factor cell is nominated in the snapshot in advance.

**Primary cost unit.** Rate-weighted context tokens: fresh input, cache writes, and cache reads, each weighted by its price relative to fresh input from the committed pricing snapshot, so the unit is fresh-input-token equivalents and moves the way a bill moves. Unweighted context tokens are the mechanism unit, because context-window pressure is the quantity compaction acts on. Both are imputed and always labelled so; `total_cost_usd` from a subscription run is ignored. Output tokens are a per-run figure only, since the per-message counts are mid-stream snapshots.

**Task set for the primary.** Every family that passes the gate on the campaign's seeds, less two declared exclusion classes reported separately rather than deleted: templates flagged as planted wins and templates flagged all-off-infeasible (1.4, 5.1).

**Per-factor effects** are a Stage 2 or reduced-screen question, not a Stage 1 one. Stage 1's estimand is the bundle, and any per-factor reading of Stage 1 is a category error.

**Doses are part of the estimand, not implementation detail.** Each factor's on and off poles are calibrated against surveyed practice (`research/mcp-axi-tool-research-results.md`), and the achieved dose is measured per run and published beside the effect. A factor below its minimum dose is reported `untested`, never as a null.

## 5. What would falsify the guidelines' value on this workload

Stated in advance so a null cannot be re-read as underpowering after the fact:

- **The guidelines have no value on this workload** if the bundle contrast's paired risk difference has a 95 percent interval contained within plus or minus 0.05, with the primary cost unit's interval contained within 0.95 to 1.05, on a corpus whose per-shape baselines the calibration probe placed inside the 0.35 to 0.75 band, with every factor's exposure above its minimum dose, and with the held-out panel agreeing with the planted panel.
- **The result is uninformative rather than negative** if any of those conditions fails: a wide interval, a shape at ceiling or floor, an unexposed factor, or a planted-and-held-out disagreement. The response is named in advance for each (a second repeat, template redesign, a dose repair, an anticipation finding), and none of them is "report the null anyway".
- **A positive result is about the designer rather than the guidelines** if it survives only on the planted panel, if it concentrates on templates the planted-win flag caught, or if it disappears when the composites' checker-aligned outputs are removed. 5.1's decomposition panel exists so this is visible in the same report that announces the headline.

## 6. Every narrowing, recorded as a narrowing

A design constraint absorbed silently becomes an over-claim later, so each one is written here as a reduction of the claim rather than as a fact about the build.

| Narrowing | What it removes from the claim |
|---|---|
| Three hand-built suites | Any statement about enterprise workloads in general. The claim is about these three situations. |
| 90 hand-authored families | Any statement about a workload distribution. Generalisation is over instances of these families. |
| Haiku as the primary tier | Any statement about stronger models. Stage 4 is what would extend it, and until it runs the tier is part of the claim. |
| One harness (Claude Code 2.1.220) | Any statement about agents in general, including other Claude Code versions whose tool surface differs. |
| Subscription execution | Independent verification of billed tokens, and any claim in dollars that is not labelled imputed. |
| One seed at the screen stage | Any statement that separates the guidelines from this dataset. A screen planned below the reduced stage's floor carries the justification section 3.6 requires. |
| Author-implemented treatments | Any statement that the treatments are what a practitioner would independently build, except where a pole is pinned to the survey's measured median or a family is held out. |
| Capability parity (invariant 1) | Startup-time surface gating, the dominant shipped form of progressive disclosure. F6 bounds the description-depth form only. |
| The locked factor set | Caller field selection, truncation with an escape hatch, definitive empty states, ambient context, and machine remedy fields. All are shipped practice and none is measured here. |

## 7. Claim templates derived from this page

The only forms an external write-up may use. Anything else has to come back to this page first.

- Bundle: "On these three suites, AXI guidelines as implemented at the doses in the exposure report moved Haiku's pass rate by X (95% CI a to b) under Claude Code 2.1.220, measured on the held-out panel."
- Cost: "Context cost moved by a factor of X (95% CI a to b) in rate-weighted context tokens, imputed from the committed pricing snapshot."
- Per factor: "Within the resolution IV fraction, Fn's main effect on this corpus was X (95% CI a to b), aliased with the two-factor terms listed in the snapshot."
- Null: "On this corpus, at these doses, with these detectability limits, the bundle did not move correctness; the interval excludes effects larger than X."

No template in this list contains a population, an agent, or an effect that sections 2 to 4 do not.
