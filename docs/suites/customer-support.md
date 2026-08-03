# Suite: Customer Support Desk

Zendesk/Intercom-shaped helpdesk for a fictional consumer-goods retailer.
The agent plays a support operator resolving tickets that require looking up customers, orders, and per-product policies, then taking the correct action.

## 1. The situation

A retailer sells physical products (kitchen appliances, electronics, homewares) across several regions.
Customers open tickets about refunds, returns, warranty claims, order status, and account issues.
The correct resolution always depends on data the agent must find: which product the customer actually bought, when, under which policy, and what the customer's tier entitles them to.
Nothing in the ticket text alone is sufficient; the suite punishes answering from priors.

## 2. Data model

SQLite tables, schema fixed across all seeds:

- `customers` - id, name, email, tier (standard/silver/gold), region, created_at.
- `products` - id, sku, name, category, price, warranty_months, discontinued flag.
- `orders` - id, customer_id, placed_at, region, status (pending/shipped/delivered/cancelled).
- `order_lines` - order_id, product_id, qty, unit_price, refunded_qty.
- `tickets` - id, customer_id, subject, body, status (open/pending/solved/closed), priority, created_at.
- `ticket_messages` - ticket_id, author (customer/agent), body, created_at. Nested thread structure, deliberately the suite's most JSON-nested payload (see section 7).
- `refunds` - id, order_line_id, qty, amount, method (original/store_credit), created_at.
- `kb_articles` - id, title, body, category. Contains the policy documents.
- `policies` - structured mirror of policy parameters used by the engine to enforce rules (never exposed directly as a tool; agents must read the KB).

## 3. Policies (where the difficulty lives)

Policy parameters are generated per seed within realistic ranges, so no run is answerable from memory:

- Refund window in days, per product category (e.g. appliances 30-60, electronics 14-30).
- Tier extensions (e.g. gold gets +30 days, silver +7; exact values per seed).
- Method rules (e.g. outside the window, store credit may still be allowed within a second, longer window).
- Warranty claim rules keyed to `warranty_months` and delivery date, not order date.
- Region carve-outs (one seeded region has a statutory minimum window overriding category policy).
- Escalation rule: refunds above a seeded monetary threshold require setting the ticket to `pending` with a note rather than issuing directly.

Policies are written into `kb_articles` as prose by the generator from the structured parameters, so the agent must retrieve and read them.
The engine enforces the same parameters mechanically, so a policy violation is always a detectable error, never silent.

## 4. Tools (engine operations)

The base (all-factors-off) surface maps one tool per operation:

| Tool | Behaviour |
|---|---|
| `search_tickets` | Filter by status/priority/customer, cursor-paginated (page cap ~20) |
| `get_ticket` | Ticket with full message thread |
| `get_customer` | Customer record |
| `list_orders` | Orders for a customer, paginated |
| `get_order` | Order with lines |
| `search_kb` | Keyword search over KB articles, paginated |
| `get_kb_article` | Full article body |
| `issue_refund` | Refund qty on an order line, method original or store_credit |
| `update_ticket` | Change status/priority |
| `add_note` | Append an agent message to a ticket |

With F2 (aggregation) on, two composite operations appear: `get_ticket_context(ticket_id)`, the navigation bundle that returns the ticket, its thread, the customer and their tier, and that customer's recent orders with their lines in one call; and `check_refund_eligibility(ticket_id, order_line_id)`, which reports the delivery age, both policy windows as they apply to this customer's tier and region, the refundable quantity, the unrefunded amount, the approval threshold, and whether anything blocks a refund at all.
It does **not** report which method would be accepted: that comparison is the whole of what six task families ask an agent to make, and reporting it was the clearest oracle in the study (1.3).
`refund_with_policy`, which issued by whichever method the policy allowed, was removed for the same reason on 2026-07-30; nothing in the blinded derivation attests a policy-resolving refund mutation, and Shopify's shape is calculate-then-commit.
Both survivors are engine operations present in every cell and exposed as tools only when F2 is on, and they add no capability the base tools lack: every fact they state is one the policy articles and `get_order` already carry.
The parity test in `tests/test_composites.py` proves it per seed, and asserts the blunting as well.

## 5. Error taxonomy

Engine-level facts, identical in every cell; F4 only changes how much context is attached:

- `refund_window_exceeded`, `refund_qty_exceeds_purchased`, `already_fully_refunded`
- `method_not_allowed` (e.g. original-payment refund outside window where store credit is allowed)
- `approval_required` (above monetary threshold)
- `ticket_state_invalid` (e.g. acting on a closed ticket)
- `not_found` variants, `page_cursor_invalid`

## 6. Task templates and checkers

30+ templates across the five shapes.
Representative examples:

- **Policy inference / mutation:** "Ticket {t}: customer asks to return their {product} bought {n} days ago. Action the ticket correctly." Checker: the refund row exists with correct qty/method (or correctly does not exist and the ticket is pending-with-note when approval is required, or solved-with-explanation when out of window).
- **Retrieval:** "How many of customer {c}'s orders include a discontinued product?" The count is filed under an answer key the prompt names, and the checker requires that field to carry exactly one number and for it to be the right one. The count is scoped to one customer's book because a discontinued flag is only visible line by line on an order, and the gate rejects a question the surface cannot answer.
  The six retrieval templates split two ways, and the gate proves which by re-deriving each answer from only the rows the reference path returned. One walks every page of the urgent tickets and counts by creation date, which no filter carries and which page one cannot bound because search orders by id. The other five join across reads: a customer's threads for whether an agent has replied yet, and a customer's orders opened one at a time for the lines inside them. A count that equals the `total_count` of the read it is about is refused outright, which is what the four one-call count templates here used to be.
- **Error recovery:** template engineered so the obvious first call hits `method_not_allowed`; the correct path issues store credit instead. Checker: store-credit refund exists, no original-method refund exists.
- **Batch partial failure:** "Refund all lines of order {o}" where one line is already refunded. Checker: remaining lines refunded exactly once, ticket updated.

The checker runs after every mutating call (continuous evaluation), recording `first_pass_tokens`.
Each template also declares an equivalent variant path and a plausible wrong path, which the solvability gate replays to prove the checker is neither wording-bound nor vacuous.
Retrieval templates additionally declare a perturbation that moves the answer, and the gate rejects the template if every read in its reference path still returns the same thing, which is how it catches a question the operation surface cannot answer.

## 7. Seeding

Generated per seed with seeded Faker (`Faker.seed(seed)` plus a namespaced `random.Random(seed)` for parameters):

- Counts drawn from ranges: 120-250 customers, 60-100 products, 2000-4000 orders, 300-600 tickets, and 11 KB articles of which 8 are near misses or ordinary operational articles.
  The figures this line carried until 2026-07-30 (40-80 customers, 150-300 orders, 40-60 tickets) were the pre-scale ones: the first repair's 5.2 raised them so compaction, paging, and search selection had volume to act on, and the doc had not caught up. `tests/test_doc_conformance.py` now asserts every count here on every gate seed, so it cannot drift again.
- Names, emails, product names (brand-plausible fictional, e.g. adjective + noun + model code), ticket prose generated from templates with Faker fills.
- Policy parameters drawn from the ranges in section 3.
- Ticket bodies reference real seeded entities loosely ("my kettle", a date, a partial name), so entity resolution is genuine work.
- A fixed fraction of deliberately tricky rows: customer with two similar orders, product name shared across two variants, ticket about a product the customer never bought.
- **Which rows carry the policy scenarios rotates per seed.** The generator draws ten carrier orders and four carrier tickets from the background stream, rebuilds each carrier's lines with the categories its scenario needs, and samples the tier branch's deciding age so the same family lands on the original payment on some seeds and on store credit on others. Binders find their case by property, never by id, and draw it from every row in the seed's data that has the property rather than from the lowest id.

Format identical across seeds; content unique.
Determinism gate: generating the same seed twice yields byte-identical databases.

## 8. Factor manifestation notes

- F1 compaction pays off on `list_orders` and `search_tickets` tables, but ticket threads are nested and heterogeneous, making this suite the stress test for TOON on non-tabular data.
- F3 summaries attach outcomes like "refund issued: 1 of 2 lines, 1 blocked (already_fully_refunded)".
- F5 hints are rule-generated from engine state (e.g. after `refund_window_exceeded`: "check store-credit eligibility via get_kb_article {policy article id}").
- F6 progressive disclosure collapses the ten-tool surface to a short index with drill-down help per tool.

## 9. Declared scope

What this suite deliberately does not model, audited in `docs/suites/realism-audit.md`.

- **No reply to the customer.** The agent writes agent notes and changes ticket state; there is no operation that sends the customer anything, so "resolving" a ticket here is the internal half of the job only.
- **Refunds live in the helpdesk.** A real desk raises a refund against the commerce or payments system and reconciles it back; here `issue_refund` writes the refund and moves the order line in one place, which is why the refund policy is enforced by the helpdesk engine.
- **No macros, queues, SLAs, or assignment.** Tickets have status, priority, and a thread, and nothing routes them.
- **`record_report` has no product analogue.** It is the benchmark's answer channel, present in every cell.

### Divergences from surveyed practice (1.5h)

The survey behind these lines is `research/mcp-axi-tool-research-results.md`; the same four apply to all three suites, and the analysis snapshot carries them as `surveyed_practice_notes`.

- **Pagination with `total_count` on every list operation** is justified by Zendesk, the product this suite imitates, and by GitHub, the sample's one record-store MCP server. It is not the sample median: three of five surveyed servers paginate nothing. The retrieval templates are written so `total_count` cannot answer them (2.2).
- **`additionalProperties: false` on every operand object** is stricter than practice, which constrains it in 0 of 5 sampled servers. It is kept because the engine validates at the boundary and a silently ignored operand is the defect 1.2 closed.
- **One tool per operation** is finer-grained than practice, which bundles. That makes our surface a declared lower anchor on tool-count cost, not a neutral one.
- **Shipped practices no factor covers**: definitive empty states, truncation disclosure, ambient context injected without a call, and machine-usable remedy fields. Their absence bounds the claim rather than biasing the contrasts, since every cell lacks them equally.
