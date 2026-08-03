# Recoverability audit

Every state a reasonable ordering of operations can reach, and whether the agent can get back out of it.

The audit exists because of one Stage 1 trace.
On `incident.business_hours`, the all-on agent explored the situation first, acknowledged the alert, and then found `notify` refusing with `already_acked` for the rest of the run.
One benign ordering choice forfeited the task, and the write-up read that as the bundle degrading policy inference.
A state that a sensible ordering can reach and never leave is an engine trap, and a trap scores the interface for something the interface did not do.

The rule this audit applies: for each such state, either make it recoverable, make the checker accept the alternative correct end state, or write down why the trap is realistic and intended.
Nothing is left undecided.

## Incident Alerting & Routing

| state | reached by | recoverable | decision |
|---|---|---|---|
| alert acknowledged, notification still required | `ack_alert` before `notify` | yes, since this audit | **Fixed.** `notify` no longer refuses an acknowledged alert. Real pagers notify on acknowledged incidents routinely, so the old refusal was not modelling anything. Only `resolved` still blocks, under the new code `alert_already_resolved`. |
| alert resolved, notification still required | `resolve_alert` before `notify` | no | **Intended.** Resolution is a deliberate terminal act on an alert, not a step on the way to anything, and no template asks for a notification after one. An agent that resolves first has made a substantive mistake rather than an ordering one. |
| alert attached to the wrong incident | `create_incident` or `update_incident` on the wrong grouping | yes, since this audit | **Fixed.** `update_incident` now moves an alert that is attached elsewhere instead of failing on the unique constraint. Correlation tasks are about grouping judgement, and one wrong grouping used to be permanent. |
| sev1 incident open with no commander | `create_incident` with a commander, then wanting to close | yes | Assign through `update_incident`; the refusal names what is missing. |
| escalation step 2 not yet eligible | notifying the team lead before the step delay elapses | yes | The clock is frozen, so the delay never passes, but step 1 remains available and is the correct action. The error names the elapsed and required minutes. Intended: it is a wrong-target signal, not a dead end. |
| notification suppressed by maintenance | any `notify` on a service inside its window | no, by design | **Intended and realistic.** Suppression during maintenance is the policy under test; the correct end state is not notifying. |

## Customer Support Desk

| state | reached by | recoverable | decision |
|---|---|---|---|
| ticket closed, note or status change still required | `update_ticket` to `closed` before `add_note` | yes, since this audit | **Fixed.** A closed ticket may be reopened to `open` or `pending` through `update_ticket`; every other mutation stays refused. Closing early was an ordering slip that used to end the run. |
| refund issued against the wrong line | `issue_refund` before reading the order | no | **Intended and realistic.** A refund moves money and no support desk reverses one through the agent console. The prompts name the situation, and reading before acting is the behaviour under test. |
| refund window elapsed | nothing the agent does; it is the seeded situation | not applicable | The correct end state is a note explaining the refusal, which the checkers accept. |
| approval threshold exceeded | nothing the agent does | not applicable | The correct end state is restraint plus a pending status and a note. |

## Order & Inventory Ops

| state | reached by | recoverable | decision |
|---|---|---|---|
| order allocated, lines still need editing | `allocate_order` before `update_order_line` | yes | `deallocate_order` returns the order to `pending` and releases its reservations. The error names the precondition. |
| transfer created to the wrong destination | `create_transfer` with the wrong `to_warehouse` | yes, in two steps | Receive it, then transfer back. Stock is conserved throughout. Intended: a transfer in flight is a real commitment, and undoing it costs a step rather than being impossible. |
| order line deleted | `update_order_line` with no `replacement_product_id` | no | **Intended.** Removing a line is the documented way to handle a discontinued product with no replacement, and no benign ordering deletes a line by accident: it requires naming the line and omitting the replacement. |
| destination capacity exceeded on receipt | receiving into a warehouse that filled up meanwhile | yes | Transfer stock out, or receive elsewhere. The error names warehouses with room once F4 is on. |
| stock adjusted below what is reserved | `batch_update_stock` with a negative delta | refused, not reached | The engine refuses rather than allowing the state, and since the operand validation landed a malformed item is refused too rather than silently applying nothing. |
