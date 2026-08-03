# Module: Interface Layer (Factors & Emitters)

Phase 3, `packages/interface`.
Takes a suite's operation surface plus a factor vector and emits the interface the agent actually sees, as both an MCP server and a CLI.
Everything a factor changes lives here; emitters contain no design decisions; both transports call the same engine `apply_op`.

## 1. The contract

```
SuiteSurface (ops, schemas, errors)  --factor passes-->  InterfaceModel  --emit-->  MCP server | CLI
                                                              |
                          engine.apply_op(db, call) <---------+   (same semantics both transports)
```

- `InterfaceModel` holds: tool list, response renderer (F1), error renderer (F4), summary rules (F3), hint rules (F5), help tree (F6), composite ops (F2).
- A factor pass is a pure transform `(InterfaceModel, SuiteSurface) -> InterfaceModel`.
- Genericity rule (enforced by `scripts/check_generic.py` + review): no pass may branch on suite identity, seed, or task text. Passes may use the surface's structure (schemas, error metadata, operation graph), never its content.

## 2. The six factors

| | Off | On | Mechanical implementation |
|---|---|---|---|
| F1 Compaction | Pretty-printed enterprise API envelope | Envelope dropped, nulls dropped, TOON tabular encoding | Boundary renderer, both poles built from the same fact. Off: `api_version`, `status`, `data`, `error`, `pagination` beside the payload, two-space indent, nulls written out. On: nulls dropped, envelope dropped, then TOON when it decodes back to exactly the same value and is smaller, otherwise minified JSON. Fallback behaviour is part of the measured treatment. See section 2.1 for the calibration. |
| F2 Aggregation | 1 tool per op | Purpose-built composite operations | Composites are ordinary engine operations declared in the frozen surface, implemented in the engine, and live in every cell; the pass exposes them as tools only when F2 is on. They add no reachable state and no fact a base-op sequence cannot produce, which the per-suite parity test asserts against a replayed base sequence. See section 2.2. |
| F3 Summaries | Payload only | Result/state summaries | Summary rules derived from op metadata (counts, success/failure tallies, derived percentages declared in the surface schema). |
| F4 Actionable errors | Bare code + message | Field, valid values, precondition, alternatives | Error metadata (fields, preconditions, alternative ops) lives in the suite's error taxonomy; the pass renders it. Off condition drops the metadata at the boundary; engine facts identical. |
| F5 Hints | None | 1-3 next-step options | Rule-generated from engine state via hint rules declared as (condition on last result, suggested op) pairs in surface metadata. Never model-generated. |
| F6 Progressive disclosure | Full generated entry per operation up front | One-line abstract + drill-down help | Off: each operation's description is its whole entry, generated from the declaration - prose, every operand with type and requirement, an example call, and every error code with its message and precondition. On: the description collapses to its first sentence and the entry moves behind `help <operation>`, which returns exactly the text the off cell carried. Both transports read the same collapsed or expanded description, so neither is charged differently. See section 2.3. |

### 2.1 F1 calibration

Three passes, and the second one overshot.

The first build made F1 a contrast between compact single-line JSON and TOON, which is a contrast within compact and not the one the guideline is about, so Stage 1's F1 null measured almost nothing.
The first repair replaced that with an off pole modelled on how a *human* reads a Zendesk or PagerDuty response: a five-key envelope, pretty-printed at two spaces, nulls written out.
The survey then measured what actually arrives in a model's context (`research/mcp-axi-tool-research-results.md`), and that pole is attested nowhere: 0 of 2 JSON-emitting servers pretty-print at the tool boundary and 0 of 4 write null or absent fields out.
Those two components were worth roughly 1.55x to 1.61x of a measured 1.94x to 2.47x dose, so the majority of the second pole's contrast was a strawman.

The off pole is therefore the measured median: **the envelope kept, minified, absent fields omitted.**
The envelope survives because it is attested, in 3 of 5 servers, at 15 percent of a small list for GitHub and about 45 percent for Netdata.
Decided 2026-07-30: the honest pole, rather than keeping the verbose pole under a "worst case anchor" label, because the estimand's off pole is what a typical deployment ships.

The on pole is unchanged: envelope dropped, nulls dropped, uniform arrays in TOON when the encoding round-trips and is smaller.
Both poles state the same facts, and the parity test holds that: `extract_facts` normalises the envelope away and drops nulls on both sides, because an absent field and a null field are the same fact.

One interaction had to be resolved to keep the on pole honest rather than accidentally weak.
Dropping nulls destroys row uniformity, and the tabular encoder then falls back to JSON on exactly the widest responses in the corpus: `get_stock` rendered at 1.01x, so inventory's whole treatment was being lost on its biggest page.
`_tabulated` restores the union of columns for a list of records before encoding, which is what four of five surveyed CLIs ship (a header-declared table over a projected field set with blank cells), and the round-trip check compares the decoded value *with nulls dropped* against the original, so no fact is added.

**Achieved dose**, measured by `scripts/measure_doses.py` over every reference-path response of all 90 tasks on seeds 0 and 7:

| Suite | Responses | List-shaped | verbose/off (the term the old pole added) | off/on, all | off/on, list-shaped | off/on, single-record | off/on, **tokens** | TOON share |
|---|---|---|---|---|---|---|---|---|
| Customer Support Desk | 239 | 122 | 1.44 | 1.39 | 1.41 | 1.27 | 1.49 | 1.00 |
| Incident Alerting & Routing | 312 | 52 | 1.55 | 1.66 | 1.66 | 1.64 | 1.82 | 0.82 |
| Order & Inventory Ops | 254 | 122 | 1.77 | 2.65 | 2.69 | 1.65 | 2.70 | 0.97 |

The token column is the offline half of quoting the dose in the unit the claim is about, and it moves the dose the way the mechanism predicts.
What a tabular encoding removes is mostly punctuation and repeated keys, and punctuation runs near one token per character while the words that stay run near four, so a byte ratio understates compaction: 1.49 against 1.39 on support, 1.82 against 1.66 on alerting, and near enough unchanged on inventory (2.70 against 2.65) where the dose is already carried by removing whole repeated keys.
Measured bytes per token are 1.73 to 1.79 on the off pole and 1.82 to 1.90 on the on pole, which is the same fact stated the other way round.
The estimate is `packages/interface/tokens.py`, a declared structural approximation rather than a measurement, because Claude's tokenizer is not available offline and the runs execute on a subscription; the reconciliation against billed context on the calibration probe is what will turn it into one, and until that runs every token figure here carries this sentence.

Re-measured on 2026-07-30 after the retrieval templates were rewritten: the response mix is what the dose is averaged over, and paths that walk pages and join across reads made list-shaped responses 40 percent of the corpus rather than 25 percent.
The dose itself did not move materially (support fell 0.06, alerting rose 0.11, inventory fell 0.03), which is the point of recording the figure per campaign rather than quoting it once.
Re-measured again on 2026-07-30 after the support families were made to bind by property: the refund families now walk the customer's book to find the order their prompt withholds, which is 35 further responses and 33 further list-shaped ones, and support's dose rose 0.04 because those extra responses are exactly the tabular kind compaction pays on.
Re-measured again the same day after the inventory capacity model was rebuilt and `business_hours` became a reported answer: the two reference paths that changed read the warehouse listing and a warehouse's stock page where they used to read the transfer list, which is why inventory gained six list-shaped responses.
Every figure moved by 0.01 to 0.02 except inventory's single-record term, and the doses are re-pinned here rather than quietly left stale.
Re-measured a fourth time on 2026-07-31, after the alerting and inventory families were rebuilt the same way: alerting's reference paths lost sixteen responses because the notification families now bind alerts whose team resolves in one lookup rather than the three the pinned scenario alerts needed, and its dose rose 0.02 in bytes and 0.03 in tokens; inventory gained five list-shaped responses and lost one single-record one, which moved its single-record term by 0.05; support's own mix moved by three responses from the shortest-book rule and its list term by 0.01.
No movement here is a treatment change: the poles are untouched and every one of these is the response mix the dose is averaged over.

Read the table as three claims.
The honest dose is 1.4x to 2.7x in bytes, inside the 1.3x to 2.0x the survey predicted for list-shaped responses and above it on the inventory surface, which is the widest list surface in the corpus.
The `verbose/off` column is what the withdrawn pole was mostly made of, and it is reported separately so no dose here is ever quoted beside the withdrawn Stage 1 numbers.
The shape split is small in these suites (support's single-record dose is close to its list dose) because the envelope is a fixed cost that dominates a small record, so most of the single-record term is envelope removal rather than tabular encoding.

The same three renderings are recorded per run as `f1_verbose_bytes`, `f1_off_bytes`, and `f1_on_bytes`, split by `f1_list_responses`, so the exposure report prints the dose the campaign achieved rather than the dose this note predicts, and `packages/analysis/exposure.py` labels F1 `untested` below 1.2.

**Two levers F1 does not measure**, carried into the report templates because they bound what an F1 null can mean.
Caller field selection (GitHub's `fields` enum, gh-axi's `--fields`) and truncation with a named escape hatch (four of five CLIs, two of five servers) are the compaction levers practice reaches for first, and both are outside the locked factor set.
F1 measures the rendering lever only.

### 2.2 F2 composites

The first build made a composite an op-sequence recipe: a name, a list of base operations, and one argument set broadcast across all of them.
Stage 1 recorded zero composite calls in every F2-on run, which is what a recipe deserves.
It cannot decide anything between its steps, so it saves nothing an agent does not already get from `&&` chaining, and it charges a calling convention neither transport uses.

A composite is now an operation like any other: its handler lives in the suite engine, it is dispatched in every cell, it declares its own operands, and the interface exposes it as a tool only when F2 is on.
The parity rule enforced is "no new reachable state and no new facts", not "no computation", which is the over-strict reading the recipes came from.

The set itself was then rebuilt on provenance rather than on the author's judgement.
The six composites the first repair shipped were written after Stage 1 by the author of the tasks, and they had absorbed the deciding computation of most planted families, so an F2 estimate would have measured leakage rather than aggregation.
The independent-derivation option was taken: an isolated session, given only the schemas, the base operations, and the error codes, and no task, checker, generator, or suite doc, derived the composites a competent vendor would ship from public product knowledge.
The specification, the blinding protocol, the verbatim output, and the per-composite disposition are in `docs/suites/composite-provenance.md` and `docs/suites/composite-derivation-blinded.md`.

| Suite | Composite | The work it does | Provenance |
|---|---|---|---|
| Support | `get_ticket_context` | Ticket, thread, customer, and that customer's recent orders with their lines, in one call | added; Zendesk sideloading, decides nothing |
| Support | `check_refund_eligibility` | Delivery age, both policy windows for this tier and region, refundable quantity, unrefunded amount, approval threshold, blocking state | kept, blunted; Shopify's `refunds/calculate`. `eligible_method` removed: on this policy the permissible set is always one value, so reporting it *is* the pick |
| Alerting | `get_alert_context` | Alert, service, its dependency, owning team and lead, the escalation policy for this severity, and any incident it belongs to | added; PagerDuty's incident include parameters. The on-call is deliberately absent |
| Alerting | `page_oncall` | Resolves the on-call at the frozen time and the channel severity, service tier, and local hour require, then notifies | kept unchanged; an exact analogue of PagerDuty Events API v2, independently proposed by the blinded session as such |
| Alerting | `alert_summary` | Counts a team's alerts by status and by severity over every page | kept; page-walk aggregator, reported separately |
| Inventory | `allocate_orders` | Chooses an in-region warehouse that fits each order, allocates, and publishes the selection rule | kept, blunted; NetSuite auto location assignment. The feasible-warehouse set is gone |
| Inventory | `stock_shortfall` | Every below-threshold row in a region with its deficit | kept; the aggregation half of NetSuite's reorder-point screen, reported separately |

`refund_with_policy`, which issued by whichever method the policy allowed, was removed: nothing in the derivation attests a policy-resolving refund mutation, and the review recorded in `docs/suites/composite-provenance.md` predicted the headline would be driven mechanically by it.

`tests/test_composites.py` proves the parity claim per composite per seed by replaying the base sequence on a clone of the same database and comparing the facts and the suite tables, ignoring the event log, which necessarily differs because the calls differ.
It also asserts the blunting: the eligibility composite carries no `eligible_method`, the allocation composite names no alternative warehouses, and the two navigation bundles carry no resolved policy outcome.
`capability_operations` excludes composites, so the "same reachable state space" test still compares base capability across cells.
The exposure counter `f2_composite_invocations` decides whether F2 was tested at all: if agents ignore composites that a reasonable agent would want, that is a reportable finding about aggregation, which the recipes could never have supported.

Three caveats travel with every F2 estimate, and belong in the report templates.
One tool per operation is a finer-grained off pole than practice, where GitHub packs about 170 operations into 115 tools by method dispatch, so part of the contrast is against an unusually granular surface; that is a declared lower anchor held constant across cells.
The two page-walk aggregators are reported separately from the decision composites, because avoiding a page walk and making a decision are different mechanisms.
And `page_oncall` remains a decision endpoint, so if the effect concentrates on the routing families the honest reading is about that design rather than about aggregation in general.

### 2.3 F6 calibration

The surface was grown rather than left small, and the reason is that the small-surface alternative concedes the question.
Ten to sixteen tools with one-line descriptions is below the regime where disclosure can help, so a null there would say nothing about progressive disclosure and everything about the surface it was measured on.

The off condition is the whole entry per operation, generated in `construction.documentation` from the declaration: the suite's prose, then every operand with a line of its own describing it, its type, whether it is required, its enumerated values where it has them, and the fields inside it where it is a container, and finally an example call and a second one naming every operand.
That composition is what a real MCP server ships.
It is not what the first draft shipped, and the tool survey supplied the correction.

The survey (`research/mcp-axi-tool-research-results.md` section 3.6) measured both halves of the old claim.
The operand block is well attested: GitHub declares types, descriptions, enums, `required`, and nested item properties for all 115 of its tools, and playwright's 137 operand descriptions come to 1,721 tokens against 747 tokens for all 69 of its tool descriptions put together, so the operand text is more than twice the prose.
The up-front error catalogue is attested nowhere: zero of five surveyed servers document error codes in a tool description or schema.
The old off pole was made of both, and the unattested half was carrying more than half its weight.

So the catalogue moved behind `help <operation>` and the operand block grew into the attested shape.
Two consequences are load-bearing.

The catalogue is behind `help` in **both** poles, not only the collapsed one, and `help` is therefore offered in both.
Deferring it in the on pole alone would have left the treated cell able to reach a fact the untreated cell could not, which is a capability difference wearing a factor's name; F6 varies how much of an entry a cell carries up front, never what it can ask for.
The CLI's document states the drill-down in both poles for the same reason, and adds the topic index only when F6 is on.

Operand descriptions are cell-varying text, so they are treatment content and are held to the same content rule as the hints (section 2.4): schema and engine mechanics only.
No operand line states a seeded policy, a threshold, or a terminal action a checker scores, and each suite's `_OPERAND_DOCS` records that constraint beside the table.
They are carried on `OperationSpec.operand_docs` rather than inside the JSON Schema on purpose: MCP injects the schema in every cell while the CLI's document is what F6 collapses, so a description carried in the schema would reach the MCP arm's F6-on cell and not the CLI arm's, and F6's dose would differ by transport.

Measured context cost of the interface document, all-off against all-on, over seeds 0 and 7, re-measured after 2.4's error-declaration repair and again after 2.6 rewrote the capacity and channel descriptions:

| Suite | Off lines | Off bytes | On bytes | Ratio | Off tokens | On tokens | Ratio, **tokens** |
|---|---|---|---|---|---|---|---|
| Customer Support Desk | 187 | 7445 | 2958 | 2.52 | 3275 | 1468 | 2.23 |
| Incident Alerting & Routing | 242 | 8990 | 3499 | 2.57 | 3975 | 1761 | 2.26 |
| Order & Inventory Ops | 255 | 10609 | 3518 | 3.02 | 4663 | 1756 | 2.66 |

The token ratio is lower than the byte ratio here, and for the same reason it is higher on F1: a document is prose and prose tokenises efficiently, so the bytes a collapsed entry saves buy fewer tokens than they look like buying.
F1's dose is understated by bytes and F6's is overstated by them, which is why every dose is quoted in the unit the claim is about rather than the unit that was convenient.

Two divergences from the survey travel with that table.

**Magnitude sits at the low end of practice, and the honest repair is what put it there.**
The up-front entry is 107 to 127 tokens per operation against GitHub's roughly 344 per tool including its schema; asking for the entry costs 219 to 234.
Removing an unattested component necessarily shrinks the pole, and the attested one was grown to its limit: what GitHub has and this surface does not is more operands per tool, not more text per operand.
The alternative was keeping the catalogue and labelling it an exceedance, which the survey rated less defensible.

**The abstract is a fatter index than any surveyed ladder.**
A first sentence per operation is 29 to 32 percent of the corpus; every surveyed index is 3 to 20 percent, which caps the achievable ratio.
Leaning it further was offered as optional and is not taken, because a shorter abstract than a sentence is where F6-on started and it deleted information rather than deferring it.

The same contrast is recorded per run as `surface_declared_bytes` and `surface_briefing_bytes`, so the campaign reports the cost each cell actually paid, and `f6_help_calls` now counts drill-downs in both poles rather than only the collapsed one.
`tests/test_disclosure.py` asserts the dose, that the abstract is a sentence rather than a name, that one `help` call recovers the off cell's entry and the catalogue beyond it, that no pole states the catalogue up front, and that both transports state the same abstract.

One divergence is not ours to close, and it decides how an F6 result reads.
Practice's dominant disclosure mechanism is startup-time surface gating: GitHub groups 115 tools into 26 toolsets of which 6 are on by default, and playwright puts 44 of its 69 tools behind `--caps`.
Varying the tool list would vary capability and break invariant 1, so F6 tests the description-depth form, which is the minority form, and every F6 estimate is reported as bounding that form only.

Operand declarations come from one place, `packages/interface/declaration.py`, for both transports.
MCP builds each tool's signature from it, so the tool list injected into the model's context names every operand and its type; the CLI builds its flags and its interface document from the same declarations.
Before this, every MCP tool took a single opaque `arguments` object and every CLI command took one positional JSON blob, which charged both transports for guessing an argument format and charged the CLI twice.

### 2.4 F5 hint content rule

Dose was the first repair's test for a treatment; provenance is the second's.
A minority of the hint texts the first repair shipped restated seeded policy rules and checker rubrics verbatim, so F5-on handed over the answers the policy-inference and error-recovery shapes exist to make an agent find.
The rule below is what a hint's content is now held to, and it holds in both directions: about three quarters of the hint tables were already exactly what the guideline asks for and were left alone, because rewriting everything into "consult the documentation" would zero the dose and re-create Stage 1's untestable F5.

A hint MAY contain:

1. **Engine and schema mechanics**, identical on every seed. "Only in-transit transfers can be received." "A resolved alert no longer escalates." A real vendor documents its own state machine.
2. **Payload arithmetic**: how to read facts the response already carries. "Refund at most purchased minus refunded." "Page on with the cursor before concluding."
3. **Pointers to where a rule lives**: the operation or document that answers the question, without the answer. "The channel comes from the team's escalation policy for this severity."

A hint MUST NOT contain:

4. **Seeded policy content**: any fact that lives in the policy tables, team docs, KB bodies, or config, and varies by seed or exists to be discovered.
5. **Checker rubric**: the terminal actions or wording a checker scores.
6. **Planted-trap references**: text naming a specific trap the corpus plants.

Two litmus tests, one per failure direction.
The *cheating test*: could this hint have been written by someone holding only the schemas, the error taxonomy, and the engine's documented mechanics, who has never seen the task files or the generators?
The *pablum test*: does the hint name a concrete operation and something an agent could do on its next turn?

Both are mechanised in `tests/test_hints.py` rather than left to review.
The cheating test extracts every hint text and asserts it shares no sentence and no content-bearing 4-gram with the policy corpus each gate seed generates (KB bodies, team docs, escalation policies, policy config, warehouse and product parameters), with function-word-only overlaps excluded so a coincidence is not read as a quotation.
The pablum test asserts each hint's `suggested_operation` exists on the surface and its text carries an action or a statement about the payload, and both guards are themselves tested against a synthetic leak and a synthetic platitude so they cannot pass vacuously.

**Knowledge conservation.**
Every policy fact removed from a hint has to still exist in the world, identical in every cell, or the repair silently makes a task unsolvable.
Two facts moved rather than vanished: the closed-ticket reopening rule now lives in `update_ticket`'s description, and the transfer-receipt conversion rule in `receive_transfer`'s, both read by every cell.
Two procedures the hints used to state are asserted in the support generator on every seed: KB article 9 states the pending-plus-note escalation procedure, and the workflow article states how to close out a request the policy refuses.

**Dose after the rewrite.**
The rewrite changed texts, not firing conditions, so the measured dose was unchanged and is pinned in the test.
It was re-pinned once, on 2026-07-30, when 2.1 and 2.2 lengthened the retrieval reference paths: hints fire on 46 of 60 support paths (135 hints), 32 of 60 alerting paths (40 hints), and 32 of 60 inventory paths (101 hints), over seeds 0 and 7.
It stands at 46 paths and 136 hints on support, 32 and 43 on alerting, and 34 and 103 on inventory after the capacity rebuild and the three per-suite bind-by-property repairs; every re-pin moved the hint count by one or two and left the path counts alone, which is the figure that would move if a firing condition had.
The hint count is per rendered response, so a path that walks eight pages renders the continuation hint eight times; the number of *paths* carrying a hint is the figure that would move if firing conditions had changed, and it moved only where two templates gained a read that can raise one.

**What a hint costs, which the survey asked to be instrumented.**
No pole moved: one to three conditional options at 10 to 41 tokens each is the cheap end of a 10 to 330 token practice range, and conditionality is already the design.
What was missing was the size of the thing, and F5-on pushes directly against F1-on: measured over the same reference paths, a hint block is 191 to 216 bytes and 101 to 112 tokens, which is 19 percent of everything rendered on the support corpus and 7 to 8 percent on the other two, where responses are larger.
On a two-row response it is about half the payload.
So `f5_hint_bytes` and `f5_hint_tokens` are recorded per run and the exposure panel prints the share, because without them an F1-by-F5 interaction estimate cannot be told from an accounting artifact.
One bounded-treatment note travels with every F5 estimate: our hints are surface-declared tables keyed on a result code, and the strongest hints in practice are computed from the payload, so the on pole tests the table form.

Where a factor needs suite-declared metadata (F2 composites, F5 hint rules), that metadata is part of the frozen suite surface and identical across all cells.
It is not, however, innocent of the corpus: the composites, error metadata, and hint tables were rewritten on 2026-07-30 with Stage 1's failures in hand, by the author of the tasks.
Section 2.5 records what bounds that knowledge and what each factor's estimate may therefore be read as.

### 2.5 What the designer knew, and what bounds it

This section exists because the sentence it replaces was false.
The doc used to say that suite-declared factor metadata was "written during Phase 2 before any campaign", which was true of the surface skeleton and untrue of the thing that matters: the composites, the error metadata, and the hint tables were rewritten on 2026-07-30, after Stage 1 ran, by the author of the tasks, with Stage 1's failures in hand.
Every mechanical guard in this repository constrains reporting and rendering; none constrains what the designer knew.

Four things bound that knowledge, and each one is a different kind of bound rather than four versions of the same reassurance.

1. **Poles pinned to measured practice.** F1's off pole, F4's off pole, and F6's composition are the surveyed medians rather than the designer's estimate of what a deployment ships (`research/mcp-axi-tool-research-results.md`). A pole that matches an outside measurement cannot be tuned to this corpus without the measurement moving.
2. **Composite provenance.** The composite set is derived from a blinded session's workflow specification, not from the answer key, and the one composite that performs a task family's deciding computation and survived (`page_oncall`) survived because that session independently proposed it as a real product's flagship endpoint. See `docs/suites/composite-provenance.md`.
3. **Content rules with mechanical guards.** Section 2.4's hint rule and section 2.6's detail classification are enforced by tests over the generated policy corpus and by validation at error construction, so a leak has to defeat a check rather than merely escape a review.
4. **A held-out panel.** The planned panel mints task instances and whole families after the treatments freeze, and the confirmatory headline for any external write-up quotes that panel. Agreement between panels is the only evidence that ends the argument; divergence is itself a finding about how much of the benefit was anticipation.

Until that panel exists, every F2, F4, and F5 estimate carries the provenance caveat, and the claim templates in `docs/estimand.md` section 7 name the benchmark's own author explicitly.

### 2.6 F4 poles, and the diagnosis-versus-prescription line

Both poles moved, for opposite reasons.

**The off pole moved up.**
Four of five surveyed servers name the offending field and its value in their ordinary, untuned error path ("missing required parameter: run_id", "'after' (1784900000) must be earlier than 'before' (1784800000)").
A bare code plus message was therefore below practice, and most of the measured F4 dose was the distance to a strawman.
The off pole now carries `code`, `message`, `field`, and `offending_value`, the last taken mechanically from the call's own arguments at the boundary, so no engine states it twice.

**The on pole moved down.**
It was computing resolutions: the eligible refund method, the operator actually on call, the warehouses that would fit, the replacement products.
Those are not what the guideline claims and no surveyed system ships them, and each one was written by the author of the tasks whose deciding answer it is.
The on pole is now exactly what untuned errors lack: a kind from a closed set, the enumerated valid values, the precondition, a named alternative operation, and the *diagnosis* details.

The line between the two is declared once, in `spec/errors.py`, and `OperationError` refuses to construct with an unclassified detail, so a new oracle cannot arrive unnoticed.

| Detail | Class | Rendered | Precedent |
|---|---|---|---|
| `days_since_delivery`, `original_window_days`, `store_credit_window_days`, `tier_extension_days` | diagnosis | F4-on | the state that violated the constraint; GitHub names the offending values in `StructuredResolutionError` |
| `amount`, `approval_threshold` | diagnosis | F4-on | as above |
| `purchased_qty`, `already_refunded_qty`, `refundable_qty` | diagnosis | F4-on | arithmetic over values the same response carries |
| `ticket_status`, `order_status`, `transfer_status`, `alert_status` | diagnosis | F4-on | the target's own state; every surveyed server names it |
| `required_channel`, `severity`, `service_tier` | diagnosis | F4-on | the constraint that was violated, not the identity that satisfies it |
| `eligible_after_minutes`, `elapsed_minutes`, `minutes_to_wait`, `step_order`, `configured_target` | diagnosis | F4-on | quota-axi's `boundedBy` and `limitingWindowIds` name the window that bound |
| `capacity_units`, `committed_units`, `free_units`, `short_product_ids`, `discontinued_product_ids` | diagnosis | F4-on | as above |
| `available_qty`, `requested_qty`, `shortfall_qty`, `qty_on_hand`, `qty_reserved`, `min_delta` | diagnosis | F4-on | arithmetic over values the same response carries |
| `dependency_service_id`, `incident_id` (already attached), `sqlite_error` | diagnosis | F4-on | naming the conflicting record is standard in "already exists" errors |
| `valid_values` (the operand's enum) | on-pole field | F4-on | **attested**: GitHub's `candidates`, quota-axi's supported-provider list |
| `kind` (closed set of six) | on-pole field | F4-on | **attested**: GitHub `kind`, AXI CLIs at 4 to 9 kinds |
| `alternatives` (operations only) | on-pole field | F4-on | **attested**: quota-axi's `remedyCommand`, Netdata's "use the list_nodes tool" |
| `eligible_method` | prescription | never | the deciding answer of the policy-inference families; unattested |
| `policy_article_id` | prescription | never | defuses the superseded-edition trap the corpus plants |
| `actual_oncall`, `team_lead_id`, `required_commander` | prescription | never | resolved identities; no surveyed system resolves a roster inside an error |
| `upstream_incident_id` | prescription | never | the deciding answer of the dependency-grouping family |
| `warehouses_with_room`, `in_region_warehouses`, `suggested_warehouses` | prescription | never | feasibility computation; see the boundary case below |
| `max_qty_that_fits`, `max_qty_without_approval` | prescription | never | feasibility computation over a fact the payload does not carry |
| `replacement_product_id`, `replacement_product_ids` | prescription | never | the deciding answer of the discontinued-line families |
| `reopen_with`, `deallocate_first` | prescription | never | per-code remedy strings; the `alternatives` field is the attested channel |
| `results`, `succeeded`, `failed` | payload | F4-on scalars only | the operation's own output; the rows stay out by the guidance rule |

**The boundary case, decided rather than left silent.**
`capacity_exceeded` naming the warehouses with room is arguably a candidate set for the `warehouse_id` operand, and quota-axi's `limitingWindowIds` is the colourable precedent.
It is classified prescription and dropped, because `limitingWindowIds` names the constraint that bound the request, not a set of alternative resources that would satisfy it, and computing which warehouses fit is the whole of what the allocation families ask an agent to work out.
The diagnosis half of the same error (`capacity_units`, `committed_units`, `free_units`, `short_product_ids`) stays, so the refusal still says why.

**One further leak closed in a field, not a detail.**
The taxonomy was using `alternatives` to carry the refund method that would have worked, and two engine messages said "store credit remains eligible" outright.
`alternatives` now names operations only, asserted by a test, and it names an operation that pursues the same intent another way, never the sequence of operations that constitutes a refused request's follow-up workflow, since that sequence is the checkers' rubric and lives in KB article 9 where every cell can read it.

**Dose.**
No error fires on any reference path, by construction (reference paths are optimal), so the F4 dose is not measurable offline the way F1's is; it is `f4_actionable_error_bytes` per error, recorded per run, and it will be smaller than the withdrawn Stage 1 figure in both directions at once, since the off pole gained bytes and the on pole lost them.
It must not be quoted beside the withdrawn numbers.

### 2.7 F3 poles, and the suppression invariant

Neither pole moved: "payload only" is the surveyed median off pole, with four of five servers carrying no summary of what the caller must act on and GitHub, the most heavily engineered server in the sample, carrying none at all on success.
That makes F3 the factor with the least strawman risk of the six.

What the survey added is a rule the on pole has to obey.
Three independent tools implement the same discipline: quota-axi drops `effectivePercentRemaining` and `limitingWindowIds` on a stale report rather than presenting a stale number as headroom, gh-axi drops a total the lagging search index made smaller than the page on screen, and lavish-axi returns only findings that clear its severity filter.
A summary you cannot compute correctly must be absent, not approximate.

Without the rule, F3-on can score by asserting something the payload does not support, which is a measurement artifact wearing a treatment's name.
So `_uncomputable` in `packages/interface/rendering.py` omits a field in four cases, and `f3_summary_fields_suppressed` counts every omission so the silence is measured rather than invisible:

| Case | What used to render | What renders now |
|---|---|---|
| the path is not in the payload | `0`, `{}`, or a one-element list of `None` | nothing |
| a rollup claims the whole result set from a page that does not cover it | the aggregate over the rows on screen | nothing |
| a proportion or mean whose denominator is unknown | `0` | nothing |
| a superlative over no rows | `null` | nothing |

The second case is where the rule needed a declaration rather than an inference, because "the rows on screen" is a legitimate thing to summarise and playwright's shipped `Page` section is exactly that.
A `SummaryRule` therefore declares its `scope`.
`response` claims the whole result set and is suppressed on a short page; `page` claims the rows returned and must say so in its own label, which `test_every_page_scoped_rollup_names_the_page_in_its_label` asserts, so the flag cannot be used as an opt-out.
Three rules declare page scope: the status tallies on `list_alerts`, `list_incidents`, and `search_tickets`, whose labels already said "on this page", and `get_stock`'s reorder-threshold exception list, now labelled "below reorder threshold on this page".
That last one is the treatment's most valuable rollup on a seventeen-page surface, and the honest options were to suppress it on almost every call or to state its scope; stating the scope keeps the dose and matches what the one surveyed implementation ships.

**Declared narrowing.** The one shipped implementation attaches its state line to *every* response after a state change, unconditionally; ours renders where a suite declared a rollup.
That is a narrower treatment than practice and is recorded here rather than closed, because widening it would change every response in the corpus after the doses were pinned.

## 3. Transports

Two arms, both emitted from the same `InterfaceModel`.

**`mcp`:** official Python SDK server over stdio, one server per run, loaded into the hermetic workdir's `.mcp.json`.
**`cli`:** Typer app with real flags derived from the operation schemas, plus the shell filters that ship on any Linux system; state lives in the run's suite DB path passed by env var set by the harness (agent never chooses it).

Transport equivalence test: replaying the same op sequence through any transport yields identical engine event logs and final DB state.

### Equal information, not equal capability

MCP injects its tool schemas into the model's context for free, and validates arguments at the protocol boundary.
A CLI that has to buy the same information with `--help` turns, and then guess an argument format, is not being compared on transport - it is being charged for the harness's choices.
Measured on a live smoke campaign, that charge was 54 percent of every CLI call: 27 percent `--help` discovery, 25 percent malformed arguments, 2 percent denied.

So the CLI arm is given an equivalent up-front interface document, generated mechanically from the same `InterfaceModel`, and supplied as a skill document in the system prompt the way a real deployment ships one.
F6 progressive disclosure governs how much of it appears, exactly as it governs the MCP tool descriptions: the full surface when F6 is off, an index plus drill-down when it is on.
This grants no capability MCP lacks, and the parity test below is what proves it.

### The trade the arms exist to measure

The two arms are not the same interface in two wrappers, and pretending otherwise would test nothing worth knowing.
MCP is handed the whole surface before the first turn and validates arguments at the protocol boundary.
The CLI is handed the same surface as a document, and in exchange it can filter, reshape, and fan out over a result with standard shell tools before that result reaches the model's context at all, which MCP cannot do.
That is the choice a team makes when it decides what to ship, so it is the choice the headline stage measures.

The CLI's affordances are the tools that ship on any Linux system: `grep`, `awk`, `sed`, `head`, `tail`, `sort`, `uniq`, `wc`, `cut`, `tr`, and `xargs` with `tokenist` as its child, plus `&&` chaining.
`jq` is excluded deliberately: it is not standard, and an arm credited with it would be measuring an affordance many deployments do not have.
One consequence is worth watching, because it may be the sharpest result the benchmark produces.
JSON resists `grep` and `awk`; TOON is line-oriented and tabular and does not.
So F1 compaction may be what makes the CLI's own advantage usable, and the F1-by-transport interaction is where that would show up.

Permissions cannot hold any of this, which is worth stating because it is not obvious.
Verified against Claude Code 2.1.220 under `--permission-mode dontAsk` with only `Bash(tokenist *)` allowed: `tokenist x | grep y` runs, and so does a bare `grep`, because some read-only commands are permission-free; command substitution is refused whatever the allowlist says.
The boundary is therefore a `PreToolUse` hook, `packages/harness/bash_guard.py`, mechanical and identical for every suite, seed, and cell.
It is a safety boundary rather than the definition of the arm: the first command of any pipeline must be `tokenist`, so data always comes from the interface, and redirection, substitution, variable expansion, subshells, and the run's own private directory are refused, since each is a route to state the interface does not expose or to the config that names the cell.
Single-quoted filter arguments are allowed, because `awk '{print $1}'` is the ordinary way to use awk, but a filter argument that turns a filter into a file reader (`system(`, `getline`) is not.

## 4. Parity test (the load-bearing test)

For every cell pair, assert:

1. Same reachable state space: every engine op is invocable in every cell (directly or via composite expansion).
2. Same facts: for a corpus of probe calls, the information content of responses is equal up to rendering (structured facts extracted from both renderings compare equal).
3. Same errors: identical engine error codes fire for identical action sequences.
4. Same declared surface: the operations, arguments, and errors named in the CLI's skill document are exactly those the MCP tool schemas declare for the same cell. This is what keeps the CLI's interface document a fairness repair rather than a hint.

This is the test that answers "the ergonomic arm secretly knew more".

## 5. Cell definitions

Factor vectors for the 16-cell resolution IV fraction are generated in `packages/analysis` (single source of truth for the design matrix) and consumed here by ID, e.g. cell `F101100`.
The all-off and all-on cells always exist regardless of the fraction, since stages 0-1 use them.
