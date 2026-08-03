# Where the F2 composites come from

Written 2026-07-30.

The problem this page answers is not whether the composites work.
It is that the six composites the first repair shipped were written after Stage 1, by the author of the tasks, with Stage 1's failures in hand, and they absorbed the deciding computation of most planted task families.
An F2 estimate measured against those composites would be leakage, not aggregation: the treatment would be "the interface already did the task".

The fix taken: derive the composite set from a workflow specification written from public product knowledge only, by a party that has not seen the task files, the checkers, or the generators.

## 1. The blinding protocol, and exactly what it saw

An isolated agent session was given one file and told it was the whole of what it might use.
An isolated session with a recorded context is the acceptable stand-in for a second human, which is what the provenance bounds in `docs/modules/interface-layer.md` section 2.5 also rely on.

The context file was generated mechanically and contained, per suite:

- the suite's `CREATE TABLE` schema, verbatim;
- the base operation list with each operation's name, operands, required flag, mutating flag, and one-line description;
- the set of error codes the suite can raise.

It contained nothing else. No task prompts, no checkers, no reference paths, no binder code, no generator, no planted scenarios, no suite docs, no notes about which operations agents find hard, and no mention that a benchmark exists.
The session was instructed not to read any other file, not to explore the repository, and not to use web search, and it reported reading only that file.

The prompt asked for the composite operations a competent vendor shipping this API would ship, grounded in named real products, and required each composite to state explicitly whether it makes a decision on the caller's behalf or only assembles and aggregates, and whether real vendors return the resolved outcome of a business policy.
Products it was pointed at, as a starting list rather than an answer: Zendesk, Freshdesk, Intercom; PagerDuty, Opsgenie, Grafana OnCall; NetSuite, Manhattan, Shopify Fulfillment, and standard WMS practice.

## 2. What it derived

Twelve composites across three suites, which it grouped into four archetypes:

| Archetype | Derived examples | Decides anything? |
|---|---|---|
| Navigation bundle | `get_ticket_context`, `get_alert_context`, `check_order_availability`'s assembly half | No. Selects scope; every field is a stored fact. |
| Page-walk aggregator | `count_tickets`, `stock_summary` | No. Removes an error class (miscounting across pages) rather than a step. |
| Named mutation bundle | `apply_macro`, `open_incident` | No, unless a defaulted argument smuggles one in. |
| Policy resolver | `check_refund_eligibility`, `page_oncall`, `escalate_incident`, `allocate_order_auto`, `replenishment_plan` | Yes, and the derivation argues at length that real vendors do this as a matter of course. |

Its closing argument is worth quoting, because it is the opposite of what the review expected to find and it was written without sight of the corpus:

> Real vendors overwhelmingly return the resolved outcome of a business policy rather than the raw policy. Shopify computes the refund. PagerDuty computes who is on duty and pages them. NetSuite computes the reorder and names the supplier. [...] The API that ships only the `policies` table, the `schedules` rows, and the `stock` rows, and expects the caller to do the interpolation and the subtraction, is not the neutral baseline - it is the unusual one.

And its constraint on that:

> The honest constraint is transparency, not restraint: a resolver must expose the inputs it used (`policy`, `policy_step`, `reason`, `commander_source`) so the caller can audit the verdict instead of merely trusting it.

The named analogues it gave, which the survey (`research/mcp-axi-tool-research-results.md`) independently supports as the dominant design move at scale:

| Derived composite | Modelled on | Closeness |
|---|---|---|
| `get_ticket_context` | Zendesk `GET /tickets/{id}?include=users,organizations`; Intercom's conversation object | exact analogue, same domain |
| `check_refund_eligibility` | Shopify `POST /orders/{id}/refunds/calculate.json` | exact analogue, same domain |
| `count_tickets` | Zendesk `GET /tickets/count.json`; Freshdesk filter `total` | exact analogue |
| `get_alert_context` | PagerDuty `GET /incidents/{id}?include[]=services,escalation_policies` | exact analogue, same domain |
| `page_oncall` | PagerDuty Events API v2 `POST /v2/enqueue`; Opsgenie `POST /v2/alerts` | same decision surface, different argument shape |
| `alert_summary` / `stock_summary` | the `count` and `total` convention Zendesk and PagerDuty both ship | general practice |
| `allocate_order_auto` | NetSuite automatic location assignment; Manhattan Active Allocation sourcing | exact analogue, same domain |
| `replenishment_plan` | NetSuite item replenishment, which splits transfer from purchase | exact analogue |

## 3. What that changed in the built composite set

The comparison decided each composite on its own evidence rather than by a blanket rule.

| Composite | Before | After | Why |
|---|---|---|---|
| `get_ticket_context` | did not exist | added | The derivation put a navigation bundle first for this suite and it is the sample's most attested shape. It decides nothing, and it collapses the four-to-eight-call walk every support family starts with. |
| `check_refund_eligibility` | reported `eligible_method` and `approval_required_above_qty` | reports the delivery age, both windows, the refundable quantity, the unrefunded amount, the approval threshold, and `blocking_code` | The derived version returns `permitted_methods[]`, a *set*, and draws the line at picking from it. On this policy the permissible set is always a single value, so a set and a pick are the same object, and the pick is the deciding answer of six families. The inputs stay because Shopify's calculate endpoint returns them; the verdict goes. `blocking_code` stays: whether a refund is possible at all is Shopify's `eligible` flag, and it names no method. |
| `refund_with_policy` | issued by whichever method the policy allowed | removed | Nothing in the derivation attests a policy-resolving refund *mutation*. Shopify calculates and the caller then commits, naming the transactions itself. This composite was the single clearest oracle in the study, and the review predicted the headline would be driven mechanically by it. |
| `get_alert_context` | did not exist | added | Same reasoning as `get_ticket_context`, on PagerDuty's include parameters. The resolved on-call is deliberately absent, because assembling context and resolving a roster are different acts and a bundle that quietly did both would hand the routing families their answer under cover of assembly. |
| `page_oncall` | resolves the on-call and the channel, then notifies | unchanged | This is the case the protocol existed to adjudicate. It is maximally decision-making, and it is an exact analogue of PagerDuty's flagship ingestion endpoint, independently proposed as such by a session that had never seen a routing task. That is evidence about workflows, not leakage, and it stays. |
| `alert_summary` | counts a team's alerts by status and severity over every page | unchanged | Page-walk aggregator, attested. Reported separately from the decision composites per 1.5f, since part of its effect is a pagination artifact. |
| `allocate_orders` | chose a warehouse, allocated, and named the warehouses that *would* have fitted on failure | chooses, allocates, publishes `selection_rule`; no longer names alternatives | Auto-allocation is attested (NetSuite, Manhattan), so the choice stays. The feasible-alternative set is the deciding computation of the allocation families and no surveyed system ships it. The derivation's own condition on a resource-picking composite is that it publish its tie-break rule, so it does. |
| `stock_shortfall` | every below-threshold row in a region with its deficit | unchanged | The aggregation half of `replenishment_plan`. Our version stops before naming a source warehouse or a supplier, which the derived version does; that is the conservative side of the line. Reported separately per 1.5f. |

Two composites the derivation proposed were not built.
`count_tickets` is attested and would be cheap, but 2.2 is simultaneously rewriting the count templates into joins the surface's filters cannot shortcut, so a count composite would answer none of them and would only add surface.
`apply_macro` was rejected on a specific hazard: a macro is a *named* bundle, and the names this corpus would want ("escalate for approval", "close out unfulfillable") are the checkers' rubrics with a label on.

## 4. What an F2 estimate may now be read as

The remaining set is two navigation bundles, two page-walk aggregators, and two policy resolvers, each resolver attested as an exact analogue of a real product's endpoint.
So F2's estimate is no longer "does the interface doing the task help the agent do the task".

Three caveats travel with it anyway, and belong in the report templates:

1. **One tool per operation is the off pole**, which is finer-grained than practice: GitHub packs about 170 operations into 115 tools by method dispatch. The F2 contrast is therefore partly an effect against an unusually granular surface. That is a declared lower anchor held constant across cells, not a defect.
2. **The two aggregators are reported separately from the four other composites**, because avoiding a page walk and making a decision are different mechanisms and only one of five surveyed servers returns totals.
3. **`page_oncall` remains a decision endpoint.** If the bundle effect concentrates on the routing families, the honest reading is "an interface that resolves the roster and the channel, as PagerDuty's does, helps a small model route alerts", which is a finding about that design and not about aggregation in general.

The session's output is stored verbatim in `docs/suites/composite-derivation-blinded.md`, and the context it was given is regenerated by `python -m scripts.blinded_context`, so the protocol is auditable rather than asserted.
