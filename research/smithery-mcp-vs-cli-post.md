# Smithery "MCP vs CLI Is the Wrong Fight" - the post, and how Tokenist relates

Captured 2026-07-30.
Source: Smithery blog, published 2026-03-17, authors Henry Mao and Rach Pradhan.
Code they reference: `smithery-ai/mcp-vs-cli-bench`.
Purpose of this file: summarize the closest published prior work, plus our analysis of how it differs from Tokenist, so the write-up can position our results against it without re-deriving the comparison.
Sections 3 to 5 were written on 2026-07-30, before the F1 pole repair, so dose figures cited there are the pre-repair ones; `docs/modules/interface-layer.md` carries the shipped doses.
Read alongside `research/tooling-realism-assessment.md`, which covers what shipped servers do; this file covers what published benchmarks claim.

## 1. Why this post matters to us

It is the nearest published experiment to Tokenist: same harnesses (`claude -p` with Haiku among them), same held-fixed-backend design instinct, same success-plus-tokens outcome pair, and it directly compares MCP against CLI transports.
Its headline is that native MCP wins on success (91.7% vs 83.3% on the small suites, 100% vs 87.5% on the 826-tool catalog) and that CLI costs 2.9x tokens and 2.4x latency on success.
Its stated conclusion is that MCP vs CLI is the wrong fight and that the harness should own context engineering.
Section 3 below argues the niche Tokenist fills is the one this post explicitly leaves open.

## 2. The post, summarized

The post itself is Smithery's; this file summarizes it rather than reproducing it, and the source link above is the text of record.

They ran 756 benchmark runs across raw APIs, MCP, and CLI to test what makes agents succeed at API tasks, prompted by an X debate in which one camp declared MCP dead in favour of the APIs and CLIs models already know, and the other defended MCP for selective exposure, standard auth, and agent-friendly context.
Their framing move is to separate three questions the debate conflates: how agents discover and use capabilities, the human experience of installing MCP servers and CLIs, and how auth and governance standardize.
Their experiment narrows to the first: holding the backend and tasks fixed, which interface form gives agents the best chance of succeeding, measured on success rate and token efficiency.

The arms are a ladder of packagings over the same backends: raw API access, API plus specs, an auto-generated CLI (`benchctl list / describe / call`), that CLI plus a search command, and native MCP.
Backends span three small services of 8 to 24 operations (GitHub, Linear, Singapore's bus API) plus an 826-tool catalog for scale.
Tasks are read-chains (search, extract an identifier, fetch), capped at 10 turns, scored by whether the agent completes the full ordered chain of correct tool calls with valid arguments.

Headline results: the packaging ladder runs 53% (raw), 76% (specs), 88% (CLI plus search), 92% (native MCP); on the small suites MCP beats the CLI 91.7% to 83.3%, on the 826-tool catalog 100% to 87.5%; and the CLI costs 2.9x tokens and 2.4x latency on success.
Two decompositions stand out: adding descriptions to the bare CLI hierarchy lifted success from 45.8% to 79.2% while the hierarchy alone did nothing, and a blind-provider split (GitHub 91.7%, Linear 16.7%, Singapore Bus 41.7%) exposed how much training prior carries when the interface does not.
A GraphQL arm scored 16.7% at 5x tokens.
Cells are 12 to 24 runs, reported as point estimates without intervals, with admitted cross-family baseline drift (75% versus 79.2% for the same nominal condition).

Their conclusion is that MCP versus CLI is the wrong fight: agents do best when APIs are well described and exposed through the harness's native tool interface, which MCP packages best today, and the harness should own context engineering.
Their stated limitation is the one Tokenist occupies: "What this does not settle is whether a hand-crafted, agent-first CLI could close the remaining gap. Our CLI was auto-generated from API specs."

## 3. How Tokenist differs, point by point

### 3.1 Different estimand

Their question: which form factor (raw API, API + specs, auto-generated CLI, native MCP) gives agents the best chance of succeeding, holding backend and tasks fixed.
Transport is their headline effect.
Our question: which interface guidelines (F1 compaction, F2 aggregation, F3 summaries, F4 actionable errors, F5 hints, F6 progressive disclosure) causally move agent cost and correctness, at measured doses, inside each transport.
Transport is our blocking factor, not our headline (locked decision 2 and 5).
The two studies are adjacent, not overlapping: they compare packagings of one fixed presentation, we compare presentations inside two fixed packagings.

### 3.2 They tested an auto-generated CLI and say so

Their own limitations paragraph: "What this does not settle is whether a hand-crafted, agent-first CLI could close the remaining gap. Our CLI was auto-generated from API specs."
That open question is Tokenist's CLI arm exactly: a hand-built surface with real flags, a generated skill document granted in the system prompt for information parity, and the standard shell filters as an explicit capability trade (locked decisions 5 and 6).
Their `benchctl list / describe / call` design also forces the agent to spend turns discovering what MCP gets injected for free, so part of their measured "interaction overhead" is an information asymmetry, not a transport property.
Our parity invariant removes that asymmetry by construction, and the parity test proves it.
Consequence for the write-up: if our transport contrast is smaller than their 2.9x token and 8-12 point success gap, the parity repair and the hand-built surface are the candidate explanations, and that is itself a finding about how much of the "MCP wins" result is packaging versus information.

### 3.3 Their treatment is a bundle; ours is a factorial

"Native MCP" in their design bundles typed schemas, harness-native injection, zero discovery turns, and description quality into one lever, so their ladder (53% raw, 76% specs, 88% CLI + search, 92% MCP) cannot say which ingredient did the work.
Their one act of decomposition, the CLI topology experiment, is the closest thing to our factor design and its finding (descriptions lift success 45.8% to 79.2%, bare hierarchy does nothing) is directionally about our F6 pole design.
Tokenist unbundles six presentation dimensions, each mechanical and suite-generic (invariant 6), each with a measured dose (F1 renders 1.9x to 3.6x against TOON, F6 collapses 130 to 240 surface lines to an abstract with drill-down), run as a fractional factorial with a pre-registered screen in front of it.

### 3.4 Their scoring is trajectory-match; ours is banned from being that

They "measure success by whether the agent completes the full ordered chain of correct tool calls with valid arguments, propagating data between steps."
That is trajectory scoring, which Tokenist's invariant 5 prohibits: our checkers are pure predicates over final or intermediate DB state and answer content (`has_number`, whole-token `mentions`, `verdict`), so an agent that reaches the correct outcome by a different valid route still scores.
Trajectory scoring interacts badly with their CLI arm in particular, because shell composition (one piped command replacing two tool calls) is precisely the behaviour their metric cannot credit and our design treats as the CLI's compensating strength.

### 3.5 Statistical footing

Their cells are 12 to 24 runs, reported as point estimates with no intervals, no pairing, and admitted cross-family baseline drift (75% versus 79.2% for the same nominal condition).
At n=24, the 91.7% versus 83.3% headline gap is a two-run difference.
Tokenist's primary estimator is McNemar's exact paired test with a paired risk-difference interval, pre-registered, powered from a calibration probe, with a minimum of three seeds and two repeats for the reduced screen, and a gate that proves every task solvable and reachable on every seed before any run counts.
This is not a criticism we invented for them; it is the same criticism the internal review made of our own first Stage 1, which is why that campaign was withdrawn and repaired.

### 3.6 Training priors: they sample the confound, we remove it

Their strongest incidental result is the prior gradient: blind GitHub 91.7%, blind Linear 16.7%, blind Singapore Bus 41.7%.
They handle it by including one low-prior API.
Tokenist removes the confound by construction: three fictional enterprise suites, hand-built schemas, seeded Faker data unique per seed, deterministic engines, so no cell can be rescued by memorised API shape.
Their own framing concedes this is where interface design matters most: "especially for internal enterprise APIs where models have zero training priors."
Tokenist is entirely inside that regime.

### 3.7 Scale regime

Their small suites are 8 to 24 operations and their large catalog is 826 tools; the interesting middle, a realistic single-team enterprise surface, is unsampled.
Tokenist's suites sit in that middle (surfaces of 130 to 240 rendered lines, tool counts in line with the surveyed median of 13 from `research/tooling-realism-assessment.md`), and F6 tests progressive disclosure at that scale rather than at 826 tools where any disclosure mechanism trivially wins.

### 3.8 Task shape

Their tasks are read-chains: search, extract identifier, fetch, capped at 10 turns.
Tokenist's 90 tasks span retrieval and mutation, are bound against seeded state, carry reference, variant, and wrong paths, and every retrieval task proves reachability through an answer perturbation.
Mutation tasks are where actionable errors (F4) and aggregation (F2) earn their keep, and their benchmark contains none.

## 4. Where their results help us

- Their transport result (MCP wins success, CLI 2.9x tokens on success) is a published prior for our blocking factor.
  Agreement strengthens both studies; disagreement is attributable to the parity repair and hand-built CLI, which is section 3.2's point and worth a paragraph in the final write-up either way.
- Their "don't over-optimize the interface" bitter-lesson conclusion is consistent with a null on our factors.
  If the Stage 1 rerun stays null, we can say the same thing they said, but with paired intervals per guideline and measured doses, which upgrades their editorial into an estimate.
  If any factor is non-null, we have located exactly the optimization their advice would have discarded.
- Their descriptions result (45.8% to 79.2%) and search result (75% to 87.5%) bound expectations for F6's drill-down pole and support the claim that discoverability mechanisms are the highest-leverage lever at scale.
- Their GraphQL result (16.7% at 5x tokens) supports our decision to build RPC-shaped tools rather than a query language, if that choice ever needs defending.
- Their untested "distractor tools" problem is also outside our scope, and the final write-up should say so rather than imply we cover it.

## 5. One-paragraph positioning for the final write-up

Draft, to be revised against final results:

Smithery's March 2026 benchmark asked which packaging of a fixed API surface agents succeed with, and found native MCP ahead of an auto-generated CLI on success rate, attributing the CLI's 2.9x token cost to interaction overhead.
Tokenist asks the question that study explicitly left open: holding the packaging fixed in both of its forms, which of the interface guidelines practitioners actually apply (compaction, aggregation, summaries, actionable errors, hints, progressive disclosure) measurably move cost and correctness, when the CLI is hand-built rather than generated, both transports receive identical information, tasks include mutations against zero-prior enterprise state, scoring is over outcomes rather than tool-call trajectories, and effects are estimated with paired exact tests from a pre-registered design rather than read off 12-to-24-run point estimates.
