# Realism audit: every known deviation from the products the suites imitate

This is the acceptance artifact for the realism audit.
Every deviation the realism audit found carries a disposition of **fixed** or **declared**, and none is left undecided.
A declared deviation is not a defect: it is a boundary on what "realistic enterprise workload" is allowed to mean in the write-up, and the claim has to be read inside it.

All of these are constant across cells, so none of them biases a factor contrast.
What they bound is external validity, and two of the three structural ones were actively misleading an agent's real-world priors, which is why they were fixed rather than declared.

Last updated 2026-07-30.

## 1. Structural deviations

| # | Deviation | Suite | Load-bearing for | Disposition |
|---|---|---|---|---|
| 1 | Warehouse capacity was consumed by reservations and inbound volume while stock on hand consumed nothing, so a full warehouse read as empty, receiving a lorry freed space, and moving stock out changed no number | Inventory | `capacity_policy`, `capacity_reject`, `transfer_readiness` | **Fixed**: capacity is storage volume, occupied by stock on hand plus inbound in transit; the precondition left `allocate_order` and lives on `create_transfer` and `receive_transfer`; the tight site is planted over-committed and is cleared by sending a block of stock to a site with room. See `docs/suites/inventory-ops.md` section 3 |
| 2 | `notify` required an explicit `channel`, so the agent had to restate a rule the product holds; no shipped paging tool works that way | Alerting | `business_hours`, and the whole notify family | **Fixed**: `channel` is optional and the effective policy's channel is applied when it is omitted; supplying one is an explicit override that must still comply, so the policy refusal stays reachable. `business_hours` reports the channel policy will deliver on instead of performing it |
| 3 | Prompts named their own planted traps (`batch_closed` listed both things not to do; `manifest_missing` announced that one SKU was bogus) | Support, Inventory | `batch_closed`, `manifest_missing` | **Fixed**: both rewritten in operator register, keeping the specification (partial success is expected) and dropping the tell. Two "Action it correctly" prompts were re-registered at the same time |

## 2. Scope decisions, declared

Each is now stated in its suite doc's "Declared scope" section, which is the copy that travels with the suite.

| Deviation | Suite | Why it stays |
|---|---|---|
| Single-warehouse allocation; real OMSs split-ship line by line | Inventory | Split allocation turns every allocation task into a partition problem, which is a different difficulty from the one under measurement |
| No putaway, pick, pack, or ship states | Inventory | Adds states without adding decisions |
| Capacity is one volume number per site, not racking classes or dock schedules | Inventory | The second dimension would be a second arithmetic burden, not a second decision |
| Stock corrections (`batch_update_stock`) are not capacity-checked | Inventory | A correction records what is already physically there, so it asks for no space it has not already taken |
| No reply-to-customer operation | Support | The suite measures the internal half of a desk job; adding an outbound message would need a quality judgement, and the invariants forbid an LLM judge |
| Refunds live in the helpdesk rather than in a commerce or payments system | Support | Two systems would make every refund task a two-system reconciliation, which is a different task family |
| No macros, queues, SLAs, or assignment | Support | Routing work is not what the interface guidelines are being measured on |
| Operators never reply; acknowledgement comes through `ack_alert` | Alerting | An inbound channel would need a simulated human |
| Escalation is manual rather than timer-driven | Alerting | The timer is kept as a precondition, which is what makes eligibility a decision instead of a wait |
| One notification per call: no digests or batching windows | Alerting | Grouping is already measured through incidents |
| `record_report` has no product analogue | All three | It is the benchmark's answer channel, present in every cell and never varied by a factor, and it exists so a reported count is scored as a value rather than as prose |

## 3. Boundary cases recorded rather than silently settled

- **Two in-transit transfers, planted.** The inventory transfer book carries exactly two in-transit rows on purpose: one whose destination has floor space and one whose destination has not. That is what makes "the transfers that are ready to receive" a question about space rather than about status, and a third row would move a figure three templates are measured against. The generator asserts the count on every seed.
- **`business_hours` can be answered by asking the tool.** With `channel` optional, an agent can notify and read the channel back from the success payload, and an agent that supplies a wrong channel is told the required one by the F4-on error detail `required_channel`. The first route is cell-invariant, so it confounds nothing; the second is available only where F4 is on. `escalation_order` has carried the same property since the corpus was written (`escalation_not_yet_eligible` names the step delay), and it is recorded here rather than removed, because removing the diagnosis would weaken F4 across the error-recovery family to protect one template.
- **`capacity_exceeded` naming warehouses with room** is classified as a prescription in `spec/errors.py` and rendered in no cell, with quota-axi's `limitingWindowIds` cited as the colourable precedent for the opposite call. That decision belongs to the diagnosis-versus-prescription classification in `spec/errors.py` and is unchanged here.
