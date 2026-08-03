# Tokenist

A benchmark that asks a practical question: when you follow the popular guidelines for agent-facing interface design, does your agent actually get cheaper and more correct, and by how much?

## Abstract

Agent-facing interface (AXI) guidelines tell tool builders to compact their output, aggregate multi-step lookups, summarise results, make errors actionable, suggest next steps, and disclose the tool surface progressively.
These recommendations are new, as is the field of agentic tooling in general, and there aren't many benchmarks testing them empirically.
I built three realistic enterprise tool suites (a customer support desk, an incident alerting system, and an order and inventory system), implemented the six guidelines as mechanical toggles over identical underlying engines, and ran the same 90 tasks with everything on versus everything off, crossed with the two ways teams actually ship tools to agents: an MCP server and a CLI.
Stage 1 of this benchmark is 2,160 runs of Claude Haiku 4.5, and it was pre-registered: I committed the full analysis plan (the endpoints, the statistical estimators, even the rule for discarding suspect tasks) before running anything, so no analysis choice could be made after seeing the data.
The AXI guidelines raised task success from 72.0% to 84.9% (a 12.9-point gain, 95% CI: 7.4 to 18.3 points) and cut context-token spend by about 14% (95% CI: 9% to 18%).
On the pre-registered confirmatory subset, which discounts 12 templates whose construction cannot be held at arm's length from the result, the gain is 10.5 points (95% CI: 5.5 to 15.4), and that is the number I treat as the finding.
The gains concentrate where tasks involve errors, partial failures, or policies the agent has to discover; tasks the model already aced moved barely at all.
The saving comes from smaller responses, not fewer steps: tool calls per run did not change (-0.2 calls, 95% CI: -1.5 to +1.1).
Transport did not change the correctness story: the guidelines helped identically over MCP and CLI.
On cost the transports differ in both directions: the CLI arm spent about 21% more context than MCP overall, while the saving from the AXI guidelines was slightly larger on the CLI.

Important disclaimer: every number here is specific to Haiku.
A stronger model might need the guidelines less (it recovers from bad errors anyway) or exploit the CLI more (Haiku rarely used the CLI's filters and command chaining).
In future experiments I will run similar tests with Sonnet, Opus, and open-source models like GLM 5.2 to see how model tier changes the picture.
I'd also like to decompose the guidelines and test each one individually, and to cover more of them: five of the ten published principles had to be left out of this design (explained below).
As it stands, this experiment indicates that for Haiku-class models the CLI costs more than MCP (the model rarely uses the shell leverage that justifies a CLI), while the AXI guidelines both cut token cost and help the agent complete tasks successfully.

## What I am testing

### The AXI guidelines

When people connect an agent to a tool, the tool usually returns whatever its API returns: a verbose JSON envelope, every field populated or null, no guidance about what to do next.
The agent pays for every one of those bytes in context, and when something goes wrong it gets `"error": "one or more batch items failed"` and has to guess which items and why.

AXI (Agent eXperience Interface) guidelines are the emerging folk wisdom about fixing this, written up as ten design principles at [axi.md](https://axi.md).
Tokenist tests the six that could be built as clean binary toggles over one engine, each mechanical and applied identically across all three suites:

| Factor | Off | On |
|---|---|---|
| F1 Compaction | Pretty-printed JSON API envelope | Compact tabular encoding (TOON), no envelope, nulls dropped |
| F2 Aggregation | One tool per operation | Composite operations for common multi-call sequences |
| F3 Summaries | Raw payload only | Pre-computed counts and outcome tallies on each response |
| F4 Actionable errors | Bare error code and message | The offending field, the valid values, and the precondition that failed |
| F5 Hints | Nothing | 1 to 3 rule-generated next-step suggestions tied to the result |
| F6 Progressive disclosure | Full documentation for every operation up front | One-line abstracts with drill-down help per operation |

These six factors cover five of the ten axi.md principles: token-efficient output (F1), pre-computed aggregates (split across F2 and F3), structured errors (F4), contextual disclosure (F5), and consistent help (F6).

Both poles of every factor are grounded in how tools are actually built.
Before freezing the factor designs, I surveyed ten real tools at source level: five MCP servers (Context7, GitHub's MCP server, Playwright MCP, Netdata, MarkItDown) and five AXI-style CLIs (gh-axi, chrome-devtools-axi, lavish-axi, quota-axi, npm-axi), measuring how each documents its operations, shapes its responses, renders its errors, and hands out hints, down to per-description token counts.
The survey was written before reading any of Tokenist's own interface code, so it describes practice rather than justifying the benchmark after the fact.
The survey found both ends of the spectrum in the wild.
Some tools are plain API wrappers: they pass the backend's JSON envelope straight through to the model, nulls and all, which is exactly what the all-off cell does.
Others have adopted AXI ideas: TOON output, next-step hints, structured errors.
So neither cell is invented for the experiment.
All-off imitates the wrapper end of shipped practice, and each all-on treatment copies a technique at least one surveyed tool ships.
The full survey is `research/mcp-axi-tool-research-results.md`; the realism audit built on it, which adjusted several factor designs, is `research/tooling-realism-assessment.md`.

The doses are real rather than cosmetic.
Compaction shrinks responses by 1.4x to 2.7x depending on the suite's data shape.
Disclosure collapses the up-front surface documentation by 2.2x to 2.7x.
Every factor's delivered dose is measured per run during the campaign, so a guideline that never manifested cannot quietly pass off "no effect" as a finding.
That measurement mattered: it is how I know F6 went untested (more on that in the results).

Stage 1 does not test the six factors individually.
It asks the prior question: are the AXI guidelines, taken together, worth anything at all?
If everything-on beats everything-off, a follow-up factorial splits the effect per guideline.
If it doesn't, there is nothing to split.

### The five principles left out

The other five axi.md principles are not in the experiment, and it is worth being explicit about what each omission could do to the numbers.
None of them can bias the measured comparisons, because every cell lacks them equally.
What they do is bound the claim, and mostly in one direction: the benchmark probably understates what full AXI adoption would deliver.

**Minimal default schemas** (return 3 to 4 fields per list item, not everything) and **content truncation** (cut large text fields, disclose the cut, offer an escape hatch) are the two biggest omissions.
They were left out because both change which facts a response carries, and the design's core invariant is that every cell exposes identical facts so that presentation is the only thing varying.
They are also the compaction levers real AXI tools reach for first, often ahead of TOON encoding.
Their absence means the measured 14% token saving is likely a floor on the efficiency side: there was more compaction available than F1 alone represents.
The correctness direction is less certain, since a trimmed or truncated response can also hide the one field an agent needed and cost it the task if it never uses the escape hatch.

**Definitive empty states** (an explicit "0 results found" instead of empty output) was left out because the harness's engines always return structured, well-formed responses, so the failure this principle prevents, an agent mistaking empty output for a broken command, barely exists here.
Against a naive tool that returns nothing on no-match, the all-off baseline would likely have done worse on the retrieval and counting tasks, which would have widened the measured gap.
Another reason to read the headline as conservative.

**Ambient context** (state injected automatically via session hooks) and **content first** (a bare command prints live data rather than help text) were left out for a structural reason: both are mechanisms of the surrounding session rather than of a tool response, and neither has an MCP equivalent, so varying them would have broken the transport comparison this benchmark is built around.
Ambient context could plausibly cut calls and tokens further by removing lookups entirely.
Content first mostly matters for open-ended exploration, and this corpus always hands the agent a goal, so its absence probably moves little here.

Net effect of the omissions: two principles that would likely have added savings, one that would likely have widened the correctness gap, and two that sit outside what a response-level benchmark can vary.
Nothing below is evidence about any of the five, and the headline numbers should be read as what five of the ten principles bought, not ten.

## MCP versus CLI

The second question is transport, because it is the choice a team actually faces: ship the tools as an MCP server, or ship a CLI and let the agent use the shell.
People argue about this one with conviction and, so far, without much data.

### The trade

The two transports are a real trade, not a strawman and a hero.

MCP hands the model the entire tool surface before the first turn, as schemas injected into context, and the protocol validates arguments structurally.
The model calls tools natively, never learns an invocation syntax, and can fire several calls in one message.
The price is that every response lands in the model's context in full, and the injected schemas are a fixed up-front cost on every single run.

A CLI gets the same surface as documentation, and the agent works through a shell.
Nothing validates its arguments before they hit the program, and every command is a string the model has to compose correctly.
In exchange it gets the filters that ship on any Linux box: `grep`, `awk`, `sed`, `head`, `sort`, `wc` and friends, plus `&&` chaining and `xargs` fan-out.
That means a CLI agent can cut a 300-row listing down to the 4 rows it needs before those rows ever reach its context, which MCP cannot do at all.
It can also chain six lookups into one command and pay one round trip for six answers.

So the theoretical case for MCP is safety and simplicity: validated arguments, no syntax to get wrong, everything known up front.
The theoretical case for the CLI is leverage: compute over results before they become context.
Which one wins should depend on how much of that leverage the model actually uses, and that is worth keeping in mind for the results.

### How the comparison was kept fair

An unfair version of this experiment is easy to build by accident, and early probes of this benchmark did: the first CLI arm spent 54% of its calls on `--help` archaeology and malformed-argument retries, which measures an agent fumbling with an undocumented binary, not a transport.
The shipped design closes those gaps:

- One declaration generates both surfaces. The MCP schemas and the CLI interface document are emitted from the same source, so every operation, operand, type, and enum appears identically on both sides. Fixing this cut both ways: the original MCP server took one opaque `arguments` object per tool, so it got real per-operand schemas in the same repair that gave the CLI real flags.
- The CLI gets its documentation up front, in the system prompt, the way a real deployment ships a CLI to an agent. After this change, `--help` discovery and malformed arguments went from half of all CLI activity to zero in a 40-call probe.
- The CLI takes real flags (`--order-id`, with the underscore spelling accepted too), not a positional JSON blob.
- Task prompts are byte-identical across cells and transports, hash-asserted by the harness, and never name tools or strategies.
- Neither arm is coached. A "wait for the server to connect" hint for MCP was tried and reverted; a "use grep to save tokens" hint for the CLI was never added. Both briefings are two sentences that say: this is the interface, use it to do the work.
- Infrastructure noise does not score. MCP servers occasionally lose a startup race against a fast model (3.9% of MCP runs here); those runs never had an interface, so they are re-run, not counted.
- The CLI's toolbox is bounded at what any Linux system ships. `jq` is deliberately excluded as non-standard, and a hook refuses anything that is not the interface or a standard filter.

The claim being tested is narrow and clean: same facts, same capabilities, same tasks, different presentation.

### What Haiku did with it

On correctness, transport did not matter: the AXI guidelines helped by +0.130 on the CLI and +0.128 on MCP, and the untreated pass rates were indistinguishable (72.4% CLI, 71.7% MCP).
On cost, the CLI arm spent about 21% more context than MCP while making fewer tool calls (5.40 versus 6.47 per run, since one chained command replaces several round trips).

The reason sits in the leverage question from above.
The CLI's whole advantage is filtering and chaining, and Haiku barely used it: only 24% of CLI runs invoked any shell filter at all, about 0.9 filter calls per run against a briefing that lists every available one.
Haiku paid the CLI's costs (reading the interface document, composing commands, receiving full listings it then did not filter) and collected almost none of its discount.
For a small model, the CLI turned out to be all price and no leverage.

That is a finding about Haiku, not a verdict on CLI transports.
A stronger model that reaches for `grep` and `head` by habit could shrink or flip the 21% gap, which is precisely what the tier check (Sonnet, stage 4) will measure.
What Stage 1 does establish: if your agent is a Haiku-class model, MCP is the cheaper transport, and the AXI guidelines pay equally either way.

## The three suites

Each suite is a hand-built, seeded simulation of an enterprise system: a real schema, a deterministic engine, a tool surface of 10 to 15 operations, and 30 task templates.
All data is generated per seed with seeded Faker, so every seed mints new customers, products, alerts, and policy parameters that no model can have memorised, while the schema and tools stay fixed.

**Customer Support Desk** is shaped like Zendesk: customers, orders, tickets with nested message threads, refunds, and a knowledge base whose articles carry the seed's actual policy parameters.
The agent works tickets: "Ticket 4821: customer asks to return their espresso machine bought 47 days ago. Action the ticket correctly."
Whether that means a refund, store credit, or a polite refusal depends on policy the agent has to look up.

**Incident Alerting & Routing** is shaped like PagerDuty plus Slack: services, teams, on-call schedules, escalation policies, and a stream of firing alerts.
The agent decides who to notify and how: "Sev1 on checkout-api: open an incident, notify per policy, assign a commander."
Notifying the wrong person, or someone in a maintenance window, is the failure mode.

**Order & Inventory Ops** is shaped like a Shopify admin backed by a warehouse system: products, warehouses, stock levels, orders, transfers, and purchase orders.
The agent moves stock under constraints: "Allocate every pending order in region NW without exceeding any warehouse capacity."
The checker accepts any valid solution, not one blessed path.

Every suite carries the same five task shapes, six templates each, and the shapes are where the results get interesting:

| Shape | What it demands |
|---|---|
| Retrieval | Report a value that takes real digging: pagination walks or joins the filters cannot express |
| Simple mutation | Make state changes with no traps planted |
| Error recovery | The obvious first attempt hits a planted error; success requires reading it and adapting |
| Policy inference | The correct action depends on a seeded policy discoverable only from the data |
| Batch with partial failure | A bulk operation where some items fail and the successes must be reconciled with the failures |

The prompts are where task realism should be judged, so two phrasing choices are worth naming.
Mutation and policy prompts are written in operator register ("Sort it out for them", "Handle the whole order correctly"), and prompts that used to name their own planted traps were rewritten so they no longer do.
Retrieval prompts end by naming an answer key, which no human ticket does: that is the benchmark's answer channel, present in every cell and never varied by a factor, so a reported count can be scored as a value rather than as prose.
And a real team would point SQL at a counting question rather than an agent; these tasks earn their place because they force pagination walks and joins across reads, which is the work any multi-read agent task is made of.
Everything else the suites deliberately leave out (no reply to the customer, no split shipments, manual escalation) is recorded in each suite doc's declared-scope section, and `docs/suites/realism-audit.md` carries every known deviation from the imitated products with a fixed-or-declared disposition.

Correctness is scored by pure predicates over final database state, evaluated server-side.
There is no LLM judge, no trajectory matching, and no required wording: a prose answer passes if it carries the right number, identifier, or verdict.

## The experiment

Stage 1 is a 2x2: all six factors off versus all six on, crossed with MCP versus CLI.

| | Runs |
|---|---|
| Cells | 2 (all-off, all-on) |
| Transports | 2 (MCP, CLI) |
| Suites x templates | 3 x 30 = 90 tasks |
| Seeds | 3 (0, 7, 20) |
| Repeats | 2 |
| **Total** | **2,160 runs** |

Every run is a fresh Claude Haiku 4.5 agent in a hermetic working directory, pointed at a pristine copy of the suite database for its seed.
Haiku is the deliberate choice for the screen: it is the tier where interface quality plausibly matters most, and holding the model constant means the interface is the only thing varying.
All 2,160 runs finished, with usage fully parsed, on one resolved model, over 19.9 cpu-hours.

The analysis was pre-registered: the snapshot in `preregistration/stage1.json` was committed before the first run, the campaign was planned from a clean tree, and the primary estimators, endpoints, and even the rule for discounting suspect task templates were fixed in advance.
A calibration probe (359 runs, discarded by design) sized the campaign beforehand: it showed one repeat could not detect the pre-registered +0.15 effect per shape, and two repeats could.

## Results

Every run behind these numbers is published and inspectable, not just the aggregates.
The per-run summaries ship in this repo under `viewer/data/stage-1/`, and a static viewer browses them: `cd viewer && python3 -m http.server 8777`, then open http://localhost:8777/.
Drilling into a single run (its transcript, every tool response exactly as the cell rendered it, the checker's verdict) needs the run files, which are too big to commit: download the campaign's release artifact and unpack it with `tar -xzf stage-1-runs.tar.gz -C viewer/data/stage-1/`.
`viewer/README.md` has the details, including the manifest of sha256 hashes for checking a downloaded copy against what was published.

### The headline

| Endpoint | Estimate | 95% CI | p |
|---|---|---|---|
| Task success (paired risk difference) | **+0.129** | +0.074 to +0.183 | < 0.0001 |
| Context tokens (rate-weighted ratio) | **0.863** | 0.817 to 0.911 | < 0.0001 |

Pooled success went from 72.0% (778/1080) with everything off to 84.9% (917/1080) with everything on.
Of the 90 task templates, 33 favoured all-on, 6 favoured all-off, and 51 were tied; confidence intervals are clustered on template, so correlated repeats of one task cannot manufacture significance.
On raw per-run means the token effect is about 12,000 context tokens (81,116 down to 69,020), roughly 14%.

A pre-registered discount rule drops 12 templates whose construction cannot be held at arm's length from the result (templates no cell ever passed, and templates whose passes were confined to a single cell).
On the remaining 78 templates the effect is +0.105 (CI +0.055 to +0.154).
That is the number I quote as confirmatory.

### Where the correctness gain lives

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/success-by-shape-dark.png">
  <img alt="Grouped bar chart of task success rate by task shape. Batch with partial failure rises from 53% to 80%, error recovery from 59% to 79%, policy inference from 70% to 85%, retrieval from 84% to 87%, and simple mutation stays at 94%." src="docs/assets/success-by-shape-light.png" width="760">
</picture>

*216 runs per bar. Per-shape estimates are exploratory (no shape was nominated in advance).*

| Shape | All-off | All-on | Difference | 95% CI |
|---|---|---|---|---|
| Batch with partial failure | 53.2% | 80.1% | +0.269 | +0.069 to +0.468 |
| Error recovery | 59.3% | 79.2% | +0.199 | +0.070 to +0.328 |
| Policy inference | 70.4% | 84.7% | +0.144 | +0.019 to +0.268 |
| Retrieval | 83.8% | 86.6% | +0.028 | -0.017 to +0.073 |
| Simple mutation | 93.5% | 94.0% | +0.005 | -0.018 to +0.027 |

The pattern is exactly what a calibration probe predicted on runs it never saw.
Retrieval and simple mutation sit near Haiku's ceiling: the model already succeeds without help, so help has nowhere to show up.
The three shapes with headroom all moved, and they are the shapes where the interface has something to say: which batch items failed, what an error actually means, where the policy lives.

### The three suites agree on direction, not size

Pooling three suites can hide a result that lives in only one of them, so here is the split.
Like the per-shape numbers, these are exploratory: no suite cell was nominated in advance.

| Suite | All-off | All-on | Difference | 95% CI | Mean context tokens, off to on |
|---|---|---|---|---|---|
| Customer support | 53.3% | 68.9% | +0.156 | +0.049 to +0.262 | 73,866 to 70,595 (-4%) |
| Incident alerting | 88.3% | 94.7% | +0.064 | +0.004 to +0.124 | 71,453 to 59,806 (-16%) |
| Inventory ops | 74.4% | 91.1% | +0.167 | +0.052 to +0.281 | 98,029 to 76,657 (-22%) |

*360 runs per suite per cell; correctness intervals clustered on template, as in the headline.*

The direction replicates: every suite moved in favour of the guidelines on both endpoints, and no interval crosses zero.
So the pooled headline is not an artifact of one workload, which a pooled number on its own cannot show.

The size does not replicate, and both disagreements have a mechanism.
On correctness, incident alerting starts at 88.3% and has almost nowhere to go, so the pooled gain is carried by the support desk and inventory ops.
That is the shape story again at suite grain: the guidelines pay where the model has headroom, and how much AXI buys you depends on how hard your workload is for your model.
On tokens, the saving ranks exactly with the compaction dose each suite's data shape allows.
Support-desk payloads are nested ticket threads, the worst case for tabular encoding, and compaction delivers only 1.49x there; alerting delivers 1.82x, and inventory's wide stock listings deliver 2.70x (measured per suite in `docs/modules/interface-layer.md` section 2.1).
The suites that could be compacted harder saved more.
Dose predicting saving across three independent workloads is the mechanism showing through, and a fluke would have no reason to line up that way.

### Tokens: both transports save, CLI saves more

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/context-tokens-dark.png">
  <img alt="Grouped bar chart of mean context tokens per run. MCP: 68.0k with guidelines off, 58.1k with guidelines on. CLI: 94.2k off, 79.9k on." src="docs/assets/context-tokens-light.png" width="720">
</picture>

*540 runs per bar.*

| Cell | Transport | Success | Mean context tokens | Mean tool calls |
|---|---|---|---|---|
| All-off | MCP | 387/540 | 68,036 | 6.47 |
| All-off | CLI | 391/540 | 94,196 | 5.40 |
| All-on | MCP | 456/540 | 58,101 | 6.26 |
| All-on | CLI | 461/540 | 79,938 | 5.21 |

Three things sit in this table.

First, the guidelines helped correctness identically on both transports: +0.130 on CLI, +0.128 on MCP, with a guidelines-by-transport interaction that is indistinguishable from zero (p = 0.935).
Whatever AXI is doing, it is not a property of the protocol.

Second, the CLI arm spends about 21% more context than MCP overall, while making fewer tool calls.
The document-and-filters arm reads more and calls less; the schemas-and-round-trips arm calls more and reads less, and on these workloads the round trips were cheaper.

Third, the token saving from the AXI guidelines is about 4% larger on the CLI than on MCP (interaction ratio 0.959, CI 0.940 to 0.979, p = 0.00006).
This is the one place transport and guidelines interact, and the mechanism is visible in the transcripts: shell filters only pay off once responses are compact and line-oriented enough to filter, so compaction makes the CLI's own advantage usable.

The 21% penalty carries the tier caveat from the transport section above: Haiku used the CLI's filters in only 24% of runs, so this is what a CLI costs when its main advantage goes unused.

### Tool calls: the null that explains the mechanism

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/tool-calls-dark.png">
  <img alt="Grouped bar chart of mean tool calls per run. MCP: 6.47 with guidelines off, 6.26 on. CLI: 5.40 off, 5.21 on." src="docs/assets/tool-calls-light.png" width="720">
</picture>

*540 runs per bar.*

Tool calls per run did not move: -0.20, with a confidence interval of -1.53 to +1.14 (p = 0.82).
This null is worth as much as the positives, because it rules out the obvious story.
The guidelines did not make agents take fewer steps.
They made each step's answer smaller and more informative, and that alone carried both the token saving and the correctness gain.

### One run, up close

The clearest way to see the mechanism is a single task, `inventory.manifest_missing`, seed 0, MCP, identical prompt in both cells: apply an eleven-row delivery manifest in which two products do not exist in the catalogue.

With everything on, the agent made one call and spent 20,395 context tokens.
The batch response named the two failed rows and their error codes, said the other nine had landed durably, and hinted that only failures should be retried.
The agent reported nine applied, two rejected, and passed.

With everything off, the same batch call returned `"one or more batch items failed"` and nothing else.
The agent listed every warehouse and paged through stock four times trying to work out what had happened, concluded the two bad products were the problem, and reapplied the manifest for the other nine rows.
Those nine were already applied.
Every one ended three units over, and the agent's closing report presented the corruption as a success table.
Seven calls, 114,274 context tokens, and a wrong final state delivered with confidence.

That is the anatomy of the batch-partial gap: the uninformative error did not just cost tokens, it induced silent double-writes.
(Full disclosure: this template's passes were confined to the all-on cell, so it is one of the 12 the pre-registered rule excludes from the confirmatory estimate. It is shown here because the mechanism it illustrates is the one the aggregate numbers are made of.)

### The asterisk: five factors, not six

The harness counts each factor's delivered dose per run.
Five factors cleared their pre-declared minimums comfortably.
Progressive disclosure did not: Haiku made 0.019 help calls per run against a declared minimum of 0.25.
The model was handed a short surface it could drill into, and it essentially never drilled.

So the headline covers five of the six AXI guidelines, and no effect estimate for F6 exists in this data.
An unexercised treatment is not a null result, and the exposure counters are what keeps that distinction honest.

## Conclusion

On these three enterprise workloads, with Haiku 4.5 as the agent, the AXI guidelines are a clear win on both axes that matter: about 13 points of task success (10.5 confirmatory after discounting suspect templates) and about 14% of context spend, at no cost in extra calls.

The win is not uniform, and the non-uniformity is the finding.
Tasks the model already handles are untouched; the guidelines pay precisely where the agent must understand a failure, reconcile a partial success, or discover a rule.
The same gradient runs across the suites: +6 points where Haiku was already near ceiling, +16 and +17 where it was not, with a token saving from 4% on nested ticket threads to 22% on wide tabular listings.
The mechanism is informational, not procedural: same number of steps, better information per step.
And the ugliest failure mode in the study, silent data corruption reported as success, was manufactured entirely by an uninformative error message.

On transport: the guidelines are protocol-neutral for correctness, MCP is meaningfully cheaper in context on these workloads, and the guidelines are worth slightly more on a CLI because compact output is what makes shell filtering viable.

Scope, stated plainly: one model tier, three suites, interfaces I built myself, five of six guidelines actually exercised, and per-shape and per-suite numbers exploratory.
The pre-registration, the exposure counters, and the discount rule exist so those limits are visible instead of buried.

## Future research

Stage 1 was the go/no-go, and it says go.
The next stage is the one the benchmark exists for: a 16-cell resolution IV fractional factorial (1,440 runs) that estimates each guideline's main effect separately.
The guidelines moved correctness and cost together while leaving call counts alone; the factorial has to say which of F1 to F5 carries that.

F6 needs something different: a design in which drill-down actually gets exercised, perhaps a surface large enough that reading it all up front is untenable, before any claim about progressive disclosure can be made in either direction.

After that, the tier check.
Everything here is Haiku; the plan is to rerun the top factors on Sonnet to see whether the effects shrink as the model gets stronger.
Both outcomes are interesting.
If the gains persist, the guidelines are general.
If they vanish, AXI is best understood as scaffolding for cheap models, which is its own useful result, because cheap models are where the volume is.
The tier check also re-opens the transport question: Haiku used the CLI's shell filters in only a quarter of its runs, and a stronger model that filters aggressively could change which transport is cheaper.

## A note from the author

Having run this: I would ship MCP, and I would apply the AXI guidelines to it.
MCP was consistently cheaper in context on these workloads, the guidelines helped it just as much as they helped the CLI, and nothing in the data justifies the extra fragility of an agent composing shell pipelines for this kind of work.
That verdict is scoped to Haiku-class agents, though: the CLI's advantage only exists if the model actually filters, Haiku rarely did, and I want to see what Sonnet does with the same shell before calling the transport question settled.
But I am not going to implement all six guidelines everywhere on the strength of an all-or-nothing comparison.
The whole point of the next stage is to find out which of these actually helped, and I would rather build the two or three that carry the effect than cargo-cult all six.
