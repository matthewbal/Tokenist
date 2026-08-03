# Module: Analysis

Phase 5, `packages/analysis`.
Owns the design matrix, the statistical models, the simulation that validates them, and the report exports.
Written and validated before any real campaign runs (analysis-first): writing the analysis after seeing results is how pre-registration becomes decoration.

## 1. Design matrix

Single source of truth for cell definitions: the 2^(6-2) resolution IV fraction (16 cells), plus the all-off and all-on cells used by stages 0-1.
Generated programmatically with the aliasing structure documented in the output, so the confounding of two-factor interactions is stated, not discovered.

### 1a. The factor couplings the repair designed in

The six factors are not independent treatments, and three of the couplings are deliberate rather than accidental.
F3's summary rules render on composite responses, so several rollups exist only when F2 is on.
Some F5 ok-hints name fields only a composite returns, so those hints fire only when F2 is on.
And a composite returns one assembled response where the base surface returns several, so F2-on shrinks the number of responses F1 compacts, and with it F1's dose.

None of this is visible inside Stage 1, which contrasts the whole bundle against nothing.
It is load-bearing for anything finer: in the resolution IV fraction the F1F2, F2F3, and F2F5 interactions are aliased with other two-factor interactions, and they are not nuisance terms that might be small, because the interface makes them non-zero on purpose.

The disposition, recorded in `FACTOR_COUPLING` and carried in every pre-registration snapshot, is to report the couplings as achieved doses per cell rather than to model them.
The exposure report already prints each factor's dose inside every cell and stratum, so an F1 estimate drawn from F2-on cells is read against the smaller dose it actually rendered there.
This is live now: Stage 1 returned a clear bundle effect, so the fraction is the next stage, the three pairs are declared confounded in advance, and no main effect of F1, F2, F3, or F5 from it may be quoted without the per-cell dose beside it.
A reduced screen that contrasts one factor at a time against all-off would be unaffected, since nothing is aliased there, and it stays the fallback if the fraction cannot resolve a factor.
What was deliberately not done is a fold-over to de-alias them, which costs eight further cells and buys a decomposition the couplings' declared doses already make readable.

## 2. Models

Fit with statsmodels (mixedlm) or pymer4 if we want lme4 semantics:

```
success ~ F1 + F2 + F3 + F4 + F5 + F6 + transport + (1 | suite/task)
logcost ~ F1 + F2 + F3 + F4 + F5 + F6 + transport + (1 | suite/task)   # successes only, censoring noted
```

- Six main effects means multiplicity: Holm correction across the pre-registered primary family.
- Effect sizes with confidence intervals; never bare p-values or bare deltas; never a single run.
- Suite is a fixed stratum with three levels: pooled effects and per-suite effects are always reported together, and a factor that helps in one suite only is reported as such.
- Cost-to-success handles right-censoring (failures) via restricted-mean reporting, not a naive mean over successes.
- success@budget curves computed exactly from `first_pass_tokens` across a threshold sweep, retiring the budget-choice sensitivity threat.

## 3. Simulation gate (build this first)

`simulate.py` generates synthetic run tables from the real design matrix with known injected effects:

1. Inject a known factor effect; assert the pipeline recovers it within tolerance.
2. Inject zero effect; assert false-positive rate sits near alpha across many simulated campaigns.
3. Inject suite-heterogeneous effects; assert per-suite reporting surfaces them.
4. Inject a template only the treated cell can pass; assert the planted-win check catches it.

Stage 1's observed variance feeds a power re-analysis before stage 2 is committed.

The synthetic campaign carries the real campaign's index structure, which it did not until 2026-07-30.
A template appears once per seed, per repeat, and per transport, with a template random effect, a template-by-transport term, seed effects drawn near zero to match what the corpus shows, and a `within_template_correlation` parameter controlling how much of a template's outcome is shared across those re-measurements.
Two of the six scenarios use it, because a gate that only ever simulates one observation per template cannot see the dependence that the estimator has to survive.

Calibration is judged on a bound, not on a point.
Each scenario runs 300 null campaigns for the primary estimator, a Wilson interval is taken on the rejection rate, and the scenario passes when that interval's lower bound does not exceed alpha: an exact, discrete test is allowed to sit below alpha, and what it may not do is sit above it.
The naive run-level rate is reported beside it, and under the clustered scenarios it rejects roughly 37 percent of null campaigns against the primary's 2 to 5, which is the evidence for the demotion in section 3b.

## 3b. The primary correctness estimator

The design is paired by construction: the same template on the same seed runs in both cells.
The primary estimate is therefore the paired risk difference, and since 2026-07-30 it is **clustered on template**.

- The point estimate is unchanged: the mean of the per-pair difference.
- The interval is cluster-robust, clustered on `(suite, template)`, with the usual small-sample correction and a Student t quantile on the number of clusters, so a corpus of 90 templates is read as 90 units rather than as however many runs the seeds and repeats multiplied it into.
- The p-value comes from flipping the sign of whole clusters, enumerated exactly at 18 or fewer discordant templates and sampled from a fixed seed above that. Randomisation happened within a pair, but pairs of one template are not independent, so the template is the exchangeable unit.
- An interval of zero width is labelled rather than printed bare. Every template moving by the same amount leaves no between-template variance, which is a real reading of the data and also the shape that caught the mixed model publishing a zero-width retrieval interval as a clean row; the permutation p is what carries the uncertainty there.

The run-level exact McNemar is kept beside it as description, and the mixed model remains supporting evidence carrying its convergence state.
The reason the run-level test cannot be primary is measurable: at a within-template correlation of 1 it rejects a true null in about 37 percent of simulated campaigns.

## 3a. The Stage 1 headline model

Stage 1 is a 2x2 of bundle (all-off, all-on) by transport (MCP, CLI), so its model is a strict simplification of the six-factor decomposition, not a new one.
Fixed effects are bundle, transport, and their interaction; suite and task are random effects, and task is what makes the arms paired, since every task appears in all four arms.
The interaction is the finding to look for hardest: it answers whether the guidelines pay off more over MCP than over CLI.

Three results are reported together, each pooled and per suite: correctness, imputed cost, and success@budget.

Correctness is additionally reported **per task shape**, pre-registered on 2026-07-29 before any Stage 1 run existed.
The reason is measured, not stylistic.
Stage 0 and a paired probe over every template put the bundle-off baseline at 93 percent on the retrieval and simple-mutation templates and 70 percent on error recovery, policy inference, and batch with partial failure.
At 93 percent the most a perfect interface could add is about 7 points, which is under half the +0.15 the study is sized to detect, so on those shapes the pre-registered effect cannot arise arithmetically.
Pooling them with the rest would pull a real effect on the other shapes toward zero and return a null that looks like evidence of absence.
The shapes are therefore reported side by side, and a flat pair on a shape whose baseline is already near 100 percent is read as a ceiling rather than as a null.
Cost and call counts stay pooled across all 30 templates, where the retrieval tasks remain informative.

Cost is always imputed and must be labelled so wherever it is reported.
`claude -p` on a subscription reports `total_cost_usd` as zero or garbage, so the harness ignores it and multiplies the four token classes by the rates in `packages/harness/pricing.json`, a dated snapshot copied into `campaign.sqlite`'s `meta` table at plan time so a campaign's numbers survive a price move.
The cache classes are what dominate: an agent re-reading a long tool surface every turn spends most of its input allowance at the cache-read rate rather than the full one, which is exactly the quantity compaction is supposed to move.
`usage_parsed = 0` means the counts were missing, not that the run was free, so those rows are excluded rather than treated as zero.
The go/no-go reading is stated in advance.
A clear bundle effect commits stage 2.
A null bundle effect with a wide interval means underpowered, and the second repeat is the response.
A null bundle effect with a tight interval means the six factors do not help in combination, which sends the question to a reduced per-factor screen rather than to the full 1,440-run factorial, because factors that cancel would still be invisible in the aggregate.
Stage 1 read as the first of those: a clear effect on both primaries, which commits stage 2.

## 3c. The cost primary, and its horizon

Cost had a per-cell restricted mean, which is not a contrast, and a log model conditioned on success, which the analysis itself demoted for conditioning on a post-treatment variable.
Since 2026-07-30 there is a contrast.

- **Two-cell stages**: `paired_cost` takes the same pairs the correctness primary uses, so a run counted by one is counted by the other. It reports the difference in rate-weighted context tokens and the log ratio, both clustered on template, because a fixed overhead and a proportional saving are different claims.
- **Factorial stages**: the factor model is additionally fitted on log rate-weighted context over every finished run with the censoring rule applied, and the success-conditioned fit stays as description.
- **Failures are not dropped.** Each run enters restricted at tau, and a failure enters at what it spent. Dropping failures is the informative censoring that flatters whichever cell gives up on the hard tasks.

Tau is pinned in the pre-registration at 50,000 rate-weighted context tokens, which is the per-task context share `BUDGET` already declares, not a quantile of the data chosen after seeing it.
`python -m packages.analysis report` refuses a data-stage report at any other horizon.

## 3c2. Work done, beside tokens spent

Model-side tool calls were recorded from the first campaign and were never a declared endpoint, so an interface that halved them could only have been reported as an observation someone happened to make.
The count is a declared endpoint as of 2026-07-31, before the Stage 1 campaign collected any data, which is the only time a measure can be added without choosing it for its number.

`paired_effort` in `packages/analysis/effort.py` uses the same pairs as the correctness and cost primaries, clustered on template, and reports the measure as a difference and as a log ratio.

- **Work done stays separate from tokens spent.** A bundle that spends more calls on a smaller context is a finding rather than a wash, and one composite effort index would print it as no effect at all.
- **A run that recorded no count is skipped, not read as zero**, so a usage parse failure cannot enter as free work.
- With nothing pairable the block is empty, so the coverage rule records the endpoint as omitted with a reason rather than printing a table of zeroes that would read as a measured null.

**Assistant turns were declared beside it on 2026-07-31 and withdrawn the same day**, before any run was planned against the snapshot.
The calibration mini-probe measured `turns == tool_calls + 1` on all 359 of its runs, because Claude Code's `num_turns` counts tool round-trips rather than assistant messages.
Declaring both would have entered one measure into the family twice and spent alpha on a copy.
The turn-cap censoring flag went with it: `--max-turns` does not bound `num_turns` either, so a run reached 98 turns under a cap of 40 and finished, and a flag read off that comparison would have marked long runs as bounded ones while missing any run that genuinely hit the cap.

## 3d. The design floor

The reduced screen refuses fewer than three seeds or fewer than two repeats, and the headline screen was re-inheriting one of each because nothing asked.
`DESIGN_FLOOR` is now one number pair, shared by both, and `plan` holds every data stage to it.
Below the floor a stage is planned only against a committed snapshot carrying a `design_justification` for that stage, written with `python -m packages.analysis justify`, and the justification records the exact seed and repeat count it covers so a later change to the size does not inherit it.

## 3d2. Reading a positive headline

The programme had a written rule for reading a null and none for reading a positive, which is the asymmetry that would have let a pooled risk difference stand in for a finding.
A positive bundle effect can come from the interface or from a handful of templates the untreated cell was never able to compete for, and in a pooled estimate those are the same number.

So `positive_reading` in `packages/analysis/decomposition.py` is built with every report and is a declared primary endpoint rather than an appendix:

- **`template_flips`** is the per-template panel: untreated and treated pass counts, how many pairs flipped each way, and the direction. An effect of +0.10 spread over ninety templates and the same effect carried by nine of them are different findings.
- **`discounted_templates`** applies the pre-registered discount rule. Three classes come out of the confirmatory estimate, each already named by another check rather than invented here: a planted win, a template no cell passed, and a template whose untreated path the offline audit says exceeds the budget. Each carries its reason.
- **`confirmatory`** is the clustered risk difference on what survives; **`all_templates`** is the same estimator over everything and stays in the report as descriptive, so the discount is visible as the difference between two numbers a reader can see rather than as a silently smaller headline.
- The per-stratum exposure from 3.5 sits beside it, so a stratum estimate is read against the dose that actually reached that stratum.

The provenance caveat travels with the panel: the doses are the author's implementation, F2's composite set has an independent blinded derivation, F4 renders diagnosis and no prescription, and F5's hints are held to a mechanical leak test - and until a held-out panel exists, each of those constrains the designer rather than replacing a held-out corpus.

`verify_preregistration` refuses a snapshot whose discount rule is not this code's, so the rule cannot be written after the number is in hand.

## 3e. What the calibration probe is sized to decide

The probe answers two questions from one set of runs, and they need different amounts of evidence.
A per-shape baseline pools six templates per suite, so the probe as planned measures it well.
A per-template disposition rests on that template's untreated runs alone, and the probe's design gives four of them: two transports by two repeats by one seed.

At four untreated runs the disposition rule is barely better than a coin, and `disposition_rule` computes exactly how much better rather than asserting it.
The ceiling rule fires when every untreated run passes, so a template whose true pass rate is 0.8 is called ceiling 41 percent of the time and dropped; the floor rule fires when none passes, so a true-0.2 template is called unwinnable 41 percent of the time.
At eight untreated runs both fall to 17 percent, which is why `MIN_OFF_RUNS_PER_TEMPLATE` is 8.

So the probe has two regimes and states which one it is in.
Below the floor the report's dispositions are marked `provisional` and the next stage's template subset is chosen by shape verdict plus the offline feasibility flags (`screen_subset`), which is the alternative to buying more runs.
At or above it the subset is chosen by per-template untreated rates.
`probe_resolution` prints the regime and its error rates when the probe is planned, so the decision is made where the runs are committed, and the rule and the subset it produced both travel into the pre-registration's power section, so a dropped template's error rate is pre-registered rather than discovered.

Earning the per-template regime costs one more seed, which is 240 more runs per suite: `plan("calibration", [suite], seeds=(0, 7))`.
That is the operator's call to spend, and the default is the cheaper regime with the honest label.

## 4. Stage 1 knowledge probe

The probe was **omitted from Stage 1**, which the pre-registration permits: same-context continuation was never validated, and the standing rule is to omit rather than substitute a fresh transcript-reading call.
The specification below is what would be administered if a later stage meets that gate.

The knowledge probe is a secondary diagnostic and is not part of the Holm-corrected primary family.
For proposition outcome \(y \in \{0,1\}\) and reported probability \(p\), the canonical loss is \((p-y)^2\).
The run-level result is raw mean Brier loss across valid propositions, with lower values better.
No clamping, flooring, pass threshold, or nonlinear point transformation is allowed.
Probe completion and parse success are reported separately, and missing responses are not imputed.

Results are reported for the Stage 1 all-off versus all-on bundle, pooled and by suite, with task-relevant and transfer propositions separated.
Probe score is interpreted as a downstream mechanism diagnostic because interface condition affects which policies the agent encounters during task execution.
It is not interpreted as an independent treatment effect or a replacement for task correctness.

## 5. Outputs

- `report.html` - self-contained (v1 pattern): factor effect plot with CIs, cost/correctness frontier per cell, the work-done table from 3c2, per-suite panels, diagnostics tables.
- JSON exports consumed by the viewer (per-cell aggregates, effect estimates).
- A pre-registration snapshot (hypotheses, primary family, exclusion rules, design matrix hash) committed before stage 2 runs.

## 6. Diagnostics computed here

From the event logs: invalid-call rate, error-recovery rate (corrected call within k turns), redundant-call rate (byte-identical responses), context efficiency (tool-output tokens per checker-passing action), overshoot (`context_tokens - first_pass_tokens`, both billed context tokens on one scale), context overflow rate, and the alerting suite's wrong-action severity.
These are the explanatory payload for the write-up: they say why a factor moved the primary measures.
