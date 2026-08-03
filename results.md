# Results

What the Tokenist campaigns measured, in the order they were run.
This file records findings; `README.md` is the write-up built on them and `product.md` holds the design they answer.

Every estimate here is Haiku-only (`claude-haiku-4-5-20251001`), on the three hand-built suites, at the factor doses recorded in `docs/modules/interface-layer.md` sections 2.1 to 2.3.
None of it generalises to another model tier without stage 4, and none of it generalises to interfaces built by someone other than this benchmark's author.

## 1. The headline screen, 2026-08-01

**Stage 1 is a clear positive on both primary endpoints.**
2,160 runs, all three suites, all 30 templates a suite, both transports, seeds 0, 7, and 20, two repeats.
All 2,160 reached `finished`, none failed, `usage_parsed` on every one, one resolved model throughout.
$59.18 imputed at $0.027 a run, 19.93 cpu-hours.
Planned from a clean tree at `c0c630f`, against the pre-registration snapshot committed at `preregistration/stage1.json` before a single run existed.
This is the second Stage 1: an earlier 360-run campaign was withdrawn after review, and section 4 is the before-and-after.

Published data: the per-cell and per-run summaries are in `viewer/data/stage-1/`, and the campaign database, the report, and one JSON file per run are the release artifact for this campaign.

### 1.1 The two primaries

| endpoint | estimator | estimate | 95% interval | p |
|---|---|---|---|---|
| correctness | paired risk difference, clustered on template | **+0.129** | +0.074 to +0.183 | < 0.0001 |
| cost | rate-weighted context tokens, tau 50,000 | **ratio 0.863** | 0.817 to 0.911 | < 0.0001 |

1,080 pairs across 90 template clusters.
33 clusters favour all-on, 6 favour all-off, 51 are tied.
The cost effect is -2,611 context tokens a run, about 14 percent.

The pre-registered provenance discount, which drops the 12 templates whose construction cannot be held at arm's length from the result, gives the number to quote as confirmatory: **+0.105, interval +0.055 to +0.154**, on 78 templates and 936 pairs.

### 1.2 Per shape

Exploratory, not confirmatory: `nominated_shape_cells` is empty in the snapshot, so these carry no correction across the five strata.

| shape | all-off | all-on | risk difference | 95% interval |
|---|---|---|---|---|
| batch with partial failure | 53.2% | 80.1% | +0.269 | +0.069 to +0.468 |
| error recovery | 59.3% | 79.2% | +0.199 | +0.070 to +0.328 |
| policy inference | 70.4% | 84.7% | +0.144 | +0.019 to +0.268 |
| retrieval | 83.8% | 86.6% | +0.028 | -0.017 to +0.073 |
| simple mutation | 93.5% | 94.0% | +0.005 | -0.018 to +0.027 |

All three shapes the calibration probe called in band moved positively with intervals excluding zero.
Both shapes it called at ceiling stayed flat.
That is the probe's per-shape prediction holding on 216 pairs a shape, and it is the strongest evidence that the stratification is measuring what it claims.

Policy inference is the one to look at twice.
It ran at **-0.083** in the withdrawn campaign and **+0.144** here.
The treatment redesign that followed the withdrawal (section 4) did not merely enlarge the effect, it reversed its sign, which is what a dose that a practitioner would recognise buys over a dose that was too small to do anything but confuse.

### 1.3 Per suite

Exploratory, like 1.2: the snapshot nominates no per-suite cell.
Reported because the analysis contract keeps pooled and per-suite effects together (`docs/modules/analysis.md`), and recomputable from the published per-run summaries: `paired_correctness(runs, strata=("suite",))` over `viewer/data/stage-1/runs.json`.

| suite | all-off | all-on | risk difference | 95% interval | permutation p |
|---|---|---|---|---|---|
| customer support | 53.3% | 68.9% | +0.156 | +0.049 to +0.262 | 0.0053 |
| incident alerting | 88.3% | 94.7% | +0.064 | +0.004 to +0.124 | 0.031 |
| inventory ops | 74.4% | 91.1% | +0.167 | +0.052 to +0.281 | 0.0014 |

360 pairs and 30 template clusters a suite, under the same cluster-honest estimator as 1.1.
Template clusters favouring on, favouring off, and tied: support 13, 3, and 14; alerting 6, 0, and 24; inventory 14, 3, and 13.

**The direction replicates on every suite and the size does not**, which is the right way round.
No suite runs against the guidelines and no interval crosses zero, so the pooled headline is not one suite's artifact.
Alerting starts at 88.3% and moves least; the pooled effect is carried by the two suites with headroom, which is 1.2's ceiling story at suite grain.

Context tokens, raw per-run means of the mechanism unit (the rate-weighted contrast is pooled-only, 1.1):

| suite | all-off mean context tokens | all-on mean context tokens | ratio |
|---|---|---|---|
| customer support | 73,866 | 70,595 | 0.956 |
| incident alerting | 71,453 | 59,806 | 0.837 |
| inventory ops | 98,029 | 76,657 | 0.782 |

The saving ranks exactly with the compaction dose each suite's data shape allows: 1.49x in tokens on support's nested ticket threads, 1.82x on alerting, 2.70x on inventory's wide listings (`docs/modules/interface-layer.md` 2.1).
Dose predicted saving across suites, which is 1.7's manipulation-check logic pointing the other way: where the treatment was deliverable, it delivered.

### 1.4 Transport

| split | risk difference | 95% interval |
|---|---|---|
| cli | +0.130 | +0.075 to +0.184 |
| mcp | +0.128 | +0.064 to +0.191 |

**The guidelines help both transports identically on correctness.**
The bundle-by-transport interaction is +0.0009, p = 0.935.
Whatever AXI is doing, it is not a property of the protocol.

**Cost is where the transports differ**, in both directions.

- CLI spends about 21 percent more context than MCP overall (model ratio 1.208).
- The bundle's saving is about 4 percent larger on CLI than on MCP: interaction ratio 0.959, interval 0.940 to 0.979, p = 0.00006.

That interaction is the estimate the two-arm design was drawn to produce, and it took the sample size to resolve: the same term was ratio 0.952 at p = 0.065 on the withdrawn campaign's 360 runs.
The direction is the one the design predicted, and the mechanism is visible in the raw cell means: the CLI arm's filters only pay off once responses are compact enough to filter.

### 1.5 Per cell

| cell | transport | pass | mean context tokens | mean tool calls | imputed cost |
|---|---|---|---|---|---|
| all-off | cli | 391/540 | 94,196 | 5.40 | $17.02 |
| all-off | mcp | 387/540 | 68,036 | 6.47 | $14.07 |
| all-on | cli | 461/540 | 79,938 | 5.21 | $14.81 |
| all-on | mcp | 456/540 | 58,101 | 6.26 | $13.28 |

### 1.6 Work done did not move

Tool calls: -0.197 a run, interval -1.53 to +1.14, p = 0.82.
The log ratio is 0.895, interval 0.794 to 1.008, p = 0.066.

**The saving is in what each call returns, not in how many calls get made.**
This is the most useful negative in the stage, because it rules out the obvious mechanism.
An interface that made agents take fewer steps would show up here, and it does not.
What moved is the size of each step's answer.

This endpoint was declared before Stage 1 collected a row, and its twin was withdrawn in the same window: assistant turns turned out to be `tool_calls + 1` on all 359 calibration runs, because Claude Code's `num_turns` counts tool round-trips. See section 3.

### 1.7 The manipulation check, and the limit it puts on the headline

Five of six factors reached a dose above their declared minimum.
**F6, progressive disclosure, did not.**

| factor | dose measure | value | minimum | verdict |
|---|---|---|---|---|
| F1 compaction | off/on rendered byte ratio | 1.665 | 1.2 | tested |
| F2 aggregation | composite invocations per run | 0.945 | 0.25 | tested |
| F3 summaries | responses carrying a summary per run | 2.608 | 0.25 | tested |
| F4 actionable errors | errors carrying an actionable payload per run | 0.454 | 0.25 | tested |
| F5 hints | responses carrying a hint per run | 2.864 | 0.25 | tested |
| **F6 disclosure** | help calls per run | **0.019** | 0.25 | **untested** |

So **the headline is a five-factor bundle, not a six-factor one**.
Haiku was given a surface it could drill into and essentially never did, at 0.019 help calls a run.
No effect estimate may be reported for F6 from this stage, and the exposure counters are what makes that visible rather than letting a null for an unadministered treatment pass as evidence of no effect.

F4 is additionally untested within the mutation and retrieval strata, for the ordinary reason that those tasks produced almost no errors to carry a payload.

### 1.8 A worked example: how the effect actually arises

`inventory.manifest_missing`, seed 0, MCP, repeat 1. The prompt is byte-identical in both cells:

> Apply this delivery manifest at wh_13: 3 units of prod_001, 3 units of prod_002, 3 units of prod_003, 3 units of prod_005, 3 units of prod_007, 3 units of prod_997, 3 units of prod_999, 3 units of prod_008, 3 units of prod_009, 3 units of prod_011, 3 units of prod_012. Every row the catalogue accepts has to land.

Nine of the eleven products exist; `prod_997` and `prod_999` do not.
The checker requires each of the nine to end at exactly its starting quantity plus three.

**All factors on: one call, 20,395 context tokens, passed.**
The batch returned a structured partial failure naming the failed indices and their codes:

```json
{"summary": {"failed items": {"5": "product_not_found", "6": "product_not_found"},
             "failure codes": {"product_not_found": 2}, "succeeded": 9},
 "hints": [{"operation": "get_stock",
            "text": "Some items succeeded and are durable. Read the failed items' codes and retry only those."}]}
```

The agent read it, reported nine applied and two rejected, and stopped.

**All factors off: seven calls, 114,274 context tokens, failed.**
The same engine, the same nine successful writes, but the response said only:

```json
{"error": {"code": "partial_batch_failure", "field": "items",
           "message": "one or more batch items failed"}, "status": "error"}
```

Which items failed is absent, and so is the fact that the other nine had already landed durably.
The agent then read the warehouse stock, listed every warehouse, paged through stock three more times, hit an invalid-cursor error, concluded that `prod_997` and `prod_999` were the problem, and reapplied the manifest for the remaining nine.

**Those nine were already applied.** Final state:

| product | all-off | all-on | required |
|---|---|---|---|
| prod_001 | 25 | 22 | 22 |
| prod_002 | 22 | 19 | 19 |
| prod_003 | 43 | 40 | 40 |

Every one of the nine is three units over.
The agent had read the post-batch quantity as if it were the baseline, and its closing report presented "Before 22, After 25" as a success table.

**This is the mechanism the aggregate effect is made of, and it is worse than a token saving.**
The uninformative error did not merely cost 94,000 extra context tokens and six extra calls; it produced silent data corruption that the agent then reported as success.
On this task shape, `batch-partial`, that is the difference between 53.2 and 80.1 percent.

### 1.9 Diagnostics

- MCP startup races: 42 of 1,080 MCP runs, 3.9 percent, every one recovered by bounded in-place retry. Zero on CLI. A raced run never had an interface and is re-run, never scored.
- Context overflow rate: 0.
- Invalid call rate: 8.9 percent. Redundant call rate: 12.9 percent.
- The knowledge probe is recorded as omitted, which the pre-registration permits: same-context continuation was never validated, and the standing instruction is to omit rather than substitute a fresh transcript-reading call.
- Every other declared endpoint is reported. `endpoint_coverage.json` carries the full list.

### 1.10 What this gates

`product.md` section 7 makes a clear bundle effect the condition for **stage 2, the 16-cell resolution IV factorial**, and that condition is met on both primaries.
The question the factorial now has to answer is sharper than it was: the bundle moved correctness and cost together while leaving call counts alone, so the decomposition needs to say which of F1 to F5 carries that, and F6 needs a design in which it is actually administered before it can be estimated at all.

## 2. The calibration mini-probe, 2026-07-31

360 runs planned, 359 finished, all three suites, seed 0, one repeat, $9.71, 1.2 hours at concurrency 3.
A diagnostic, never pooled with a stage, so its runs are not published; its report is `preregistration/calibration-mini-probe.json`, which is the file the pre-registration's power section was filled from.

**It changed Stage 1's design.**
At three seeds and one repeat each shape gets 108 paired observations, where the minimum detectable risk difference is 0.165 to 0.186, above the +0.15 the study is sized for.
Two repeats gives 216 pairs and 0.117 to 0.131.
Decided 2026-07-31: two repeats, all 90 templates, accepting the ceiling on retrieval and mutation rather than cutting them, because both still carry the continuous endpoints.

**Its per-shape predictions all held.**

| shape | probe all-off | probe all-on | Stage 1 all-off | Stage 1 all-on |
|---|---|---|---|---|
| batch-partial | 61.1% | 77.8% | 53.2% | 80.1% |
| error-recovery | 61.1% | 80.6% | 59.3% | 79.2% |
| policy-inference | 75.0% | 88.9% | 70.4% | 84.7% |
| retrieval | 86.1% | 86.1% | 83.8% | 86.6% |
| mutation | 94.4% | 94.4% | 93.5% | 94.0% |

Both ceiling calls held and all three in-band shapes moved in the direction the probe indicated, on runs the probe never saw.

**It found three defects**, all fixed before Stage 1 was planned. See section 3.

## 3. Defects found by running things

Each of these was invisible to every offline check and cost one live campaign to find.
The pattern is now consistent enough to state as a rule: **the measurement apparatus fails in ways only real runs expose**, which is the entire argument for smoke campaigns and probes that are thrown away by design.

| found by | defect | why it mattered |
|---|---|---|
| calibration probe | `turns` was `tool_calls + 1` on all 359 runs | Claude Code's `num_turns` counts tool round-trips. Declaring both would have entered one measure into the primary family twice and spent alpha on a copy. Withdrawn before any run was planned against the snapshot. |
| calibration probe | the turn-cap censoring flag compared two different scales | `--max-turns 40` does not bound `num_turns`; a run reached 98 and finished. The flag would have marked long runs as bounded and missed real cap hits. Deleted. |
| calibration probe | a connected-but-unused MCP interface was charged as a capability failure | The model answering in 9 seconds without calling a tool is a null result, not a broken interface. Failing it removes a real behaviour from the denominator. The guard still blocks a run offered no tools while the server reports connected. |
| filling the power section | `power_section` recorded the probe's own detectable effect | Stage 1 would have pre-registered 0.32 as the limit a per-shape null is read against, while the design achieves 0.13. That is the failure the section exists to prevent, with the wrong number rather than no number. MDE is now computed at the planned pairing. |

Earlier rounds of shakeout runs found the same class of thing: unmeasurable correctness (two suites scoring every task with a placeholder predicate), unreachable answers (a task asking for a count no operation could enumerate), a 15 percent MCP startup race, and a CLI arm spending 54 percent of its calls on `--help` discovery.

## 4. The withdrawn campaign, 2026-07-29

360 runs. Its headline claims are withdrawn and must not be cited.
An internal review found the corpus, the treatments, and the analysis were each measuring less than they claimed, and the repair that followed is what Stage 1 ran on.
The campaign is kept privately, and appears here only as the before-and-after that makes the repair legible.

| measure | withdrawn campaign | Stage 1 |
|---|---|---|
| correctness | +0.000, -0.040 to +0.040 | **+0.129, +0.074 to +0.183** |
| cost ratio | 1.001, 0.950 to 1.055 | **0.863, 0.817 to 0.911** |
| policy inference | -0.083 | **+0.144** |
| bundle x transport on cost | 0.952, p = 0.065 | **0.959, p = 0.00006** |

The corpus, the treatments, and the analysis were each measuring less than they claimed.
Four batch templates were unwinnable because `batch_update_stock` published its item fields nowhere the model could see them, which is exactly the operation section 1.8's worked example turns on.
The null was real for the interface as it was then implemented, and it was not evidence about the guidelines.

## 5. Standing limits on every number above

1. **Haiku only.** Locked decision 9. Model tier is held constant through stages 1 to 3 so that bundle, transport, and the six factors are the only things varying. Stage 4 is the tier check, and at roughly 300 runs on the top two factors it is sized to detect whether effects shrink, not to re-estimate them per shape.
2. **Five factors, not six.** F6 was never administered at dose. See section 1.7.
3. **Author-built interfaces.** The provenance caveat is pre-registered and the discounted estimate is the one to quote.
4. **Per-shape and per-suite estimates are exploratory.** No shape or suite cell was nominated in advance.
5. **The mixed model is supporting only.** Every model row carries its convergence state; the cluster-honest paired estimate is primary for correctness on two-cell stages.
6. **Cost is imputed** from token counts against the pricing snapshot in campaign meta, always labelled imputed. `total_cost_usd` from `claude -p` is unusable on a subscription.
