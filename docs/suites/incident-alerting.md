# Suite: Incident Alerting & Routing

PagerDuty-plus-Slack-shaped operations scenario for a fictional SaaS company.
The agent plays an on-call coordinator backstopping the paging automation: given firing alerts, it decides who to notify, whether to notify at all, when a step becomes eligible, and how alerts group into incidents, while the product itself routes each notification through the channel the effective policy requires.

## 1. The situation

The company runs a set of services (checkout-api, auth, billing-worker, etc., names seeded) monitored by alerts.
Operators are distributed across time zones with on-call schedules.
Escalation policies say who gets notified for which severity, through which channel, and in what order.
The core failure the suite measures is routing error: notifying the wrong person, escalating before a step is eligible, notifying into a maintenance window, or overriding the policy channel with one it does not permit.
This is the "alert the right people through the right channels" scenario, and it is rich in policy inference.

## 2. Data model

- `services` - id, name, team_id, tier (1-3), depends_on (service references).
- `teams` - id, name.
- `operators` - id, name, team_id, timezone, contact handles (slack, email, phone).
- `schedules` - team_id, operator_id, start_utc, end_utc. Rotations generated per seed.
- `escalation_policies` - team_id, severity, step order, delay_minutes, channel (slack/email/sms/page), target (oncall/team_lead/specific role).
- `alerts` - id, service_id, severity (sev1-sev4), fired_at, status (firing/acked/resolved), metric summary. The seed includes scenario data such as a service with sustained long response times, so alert context is coherent, not random noise.
- `incidents` - id, alert ids, status, commander (operator_id), created_at.
- `notifications` - id, operator_id, channel, incident_id/alert_id, sent_at. Written by the `notify` tool; the primary checker surface.
- `maintenance_windows` - service_id, start_utc, end_utc. Alerts inside a window must not page.

## 3. Policies (where the difficulty lives)

Seeded parameters:

- Severity-to-channel matrix per team (e.g. sev1 pages, sev2 sms + slack, sev3 slack only, sev4 none; exact mapping per seed).
- Business-hours rules keyed to the operator's own timezone (e.g. out-of-hours sev2 escalates to page for tier-1 services). Since 2.6 the product applies this itself when no channel is given, so it is asked about rather than performed: `business_hours` reports the channel a notification will actually go out on.
- Escalation chains: if unacked after N minutes, notify the next step. N seeded.
- Maintenance windows suppress notification entirely.
- Dependency rule: an alert on a service whose upstream dependency is already in a firing incident should be attached to the existing incident, not opened as a new one.
- Commander rule: sev1 incidents require assigning a commander who is currently on call for the owning team.

Policies are exposed through `get_escalation_policy` and a runbook-style `get_team_docs` article, so retrieval is required; the engine enforces them, so violations surface as errors or as wrong final state.

## 4. Tools

| Tool | Behaviour |
|---|---|
| `list_alerts` | Filter by status/severity/service, paginated |
| `get_alert` | Full alert with metric context |
| `get_service` | Service record with dependencies and tier |
| `get_oncall` | Who is on call now for a team (engine clock is frozen per run; deterministic) |
| `get_schedule` | Rotation entries for a team, paginated |
| `get_escalation_policy` | Policy steps for a team and severity |
| `get_team_docs` | Runbook prose (seeded from policy parameters) |
| `get_team` | Team name and its lead operator, which escalation targets name but do not resolve |
| `list_incidents` | Incidents with the alerts attached to each, filterable by status, paginated |
| `notify` | Notify an operator; the channel operand is optional and the effective policy's own channel is used when it is omitted, so supplying one is an explicit override that must comply |
| `ack_alert` / `resolve_alert` | State transitions |
| `create_incident` / `update_incident` | Open, attach alerts, assign commander, close |

With F2 on, two composite operations appear: `page_oncall(team_id, alert_id)`, which resolves the operator on call at the frozen time and the channel the effective policy requires, then notifies through it; and `alert_summary(team_id)`, which counts a team's alerts by status and by severity over every page.
Both are engine operations present in every cell and exposed as tools only when F2 is on.
`page_oncall` notifies through `notify`, so maintenance windows, escalation delays, and missing handles refuse the same work in every cell, and `alert_summary` counts only rows `list_alerts` returns.
The parity test in `tests/test_composites.py` proves both per seed.

Time is a frozen engine value per run (seeded "now"), never the wall clock, keeping determinism while making timezone reasoning real.

## 5. Error taxonomy

- `channel_not_allowed_for_severity`, `operator_not_oncall`, `no_page_handle`
- `maintenance_window_active`, `already_acked`, `incident_requires_commander`
- `duplicate_incident_for_dependency` (dependency rule violation)
- `not_found` variants, `page_cursor_invalid`

## 6. Task templates and checkers

Examples across the shapes:

- **Policy inference / mutation:** "Alert {a} on {service} just fired. Handle notification per policy." Checker: `notifications` contains exactly the operators/channels the seeded policy requires, and nothing more. Over-notification (paging for a sev4) fails the checker; the wrong-action severity diagnostic grades how bad the miss was.
- **Multi-step mutation:** "Sev1 on {service}: open an incident, notify per policy, assign a commander." Checker: incident exists with a valid commander, correct notifications, alert attached.
- **Retrieval:** "How many alerts firing for {team} sit on tier-1 services?" The count is filed under an answer key the prompt names, and the checker requires that field to carry exactly one number. Tier is a fact about the service, so the answer is a join `list_alerts` cannot be asked for; the sibling templates walk every page of the firing set and count by raise time, or reduce the walked rows to distinct services, affected teams, or the sev1 alerts no incident covers yet. "Who is on call for {team}" was a template here until 2026-07-30 and was removed as a keyed lookup wearing the retrieval label.
- **Error recovery:** template where the obvious target operator lacks a page handle; correct path escalates to the next policy step.
- **Batch partial failure:** "Ack all firing alerts for team {t}" where one alert sits in a maintenance window and one is already acked.

## 7. Seeding

- Counts per seed: 25-40 services, 6-9 teams, 30-70 operators, 240-340 alerts, schedule covering the frozen "now" plus escalation horizon.
  Sixty-four of those alerts carry a planted situation; the rest are background stream.
  The floor moved from 180 to 240 on 2026-07-31, when the planted situations stopped being appended as extra rows and started being written onto alerts drawn from the stream (2.5), so the total is now the stream itself.
- The background alert stream draws severity, status, and raise time independently of the alert id. While they were functions of it, `list_alerts` (which orders by id) leaked all three: sev1 alerts landed only on every fourth service, every firing alert preceded every resolved one, and the newest alerts were exactly page one, so a question about raise time needed no walk.
- Faker for names and handles; service names from a seeded compound-word generator; timezones drawn from a realistic set so on-call math varies.
- Scenario coherence: the generator plants the same set of narrative situations every seed, so each task template binds to a real case rather than to whatever the background alert stream produced. The planted set is: an upstream outage already in an open incident with four dependency alerts behind it, a team that pages for sev1 whose current on-call has no page handle (the escalation-to-lead case), a tier-1 service whose on-call sits outside local business hours (the sms-becomes-page override), two firing alerts inside a maintenance window, three routable alerts on a quiet team, and acknowledged alerts for the resolve paths.
- Since 2.5 (2026-07-31) *which* team, service, and alert carries each situation is drawn per seed, and the carriers come from the background stream rather than being appended with recognisable `alert-rt-1`-style ids.
  Four teams are sampled per seed to take the escalation, override, routing, and dependency roles; a service of each is drawn from the ones that team owns; the upstream and maintenance services are drawn from what is left.
  Before that, every seed put the escalation case on `team-1`, the override on `team-2`, routing on `team-3`, and the upstream outage on `svc-1`, so extra seeds re-measured one decision structure with different operator names on it.
- After planting, the generator asserts each situation holds by property rather than by id: the channel is really `page`, the on-call handle is really missing, the lead is really reachable, the recipient's local hour is really outside 09:00-17:00, and the dependent service really depends on the service the open incident covers.
- Policy matrices, escalation delays, and thresholds drawn per seed from realistic ranges.
- Determinism gate as per the core framework.

## 8. Factor manifestation notes

- F1 compaction applies to schedules and alert lists (flat, tabular, good TOON fit) and to policy steps.
- F3 summaries matter after `notify` batches ("3 sent, 1 skipped: maintenance_window_active").
- F4 actionable errors shine here: `operator_not_oncall` with the actual on-call operator named versus the bare code is plausibly a large delta.
- F5 hints can encode the escalation chain ("unacked sev1: next step in 15m is sms to {role}").
- Wrong-action severity is a suite-specific diagnostic: page > sms > email > slack ranked distance between required and actual notification set.

## 9. Declared scope

What this suite deliberately does not model, audited in `docs/suites/realism-audit.md`.

- **No inbound channel.** Operators are notified and never reply, so acknowledgement arrives through `ack_alert` rather than from the notification itself.
- **Escalation is manual.** A real pager escalates on a timer; here the timer is a precondition the coordinator has to respect, which is what makes eligibility a decision rather than a wait.
- **One notification per call.** No digests, no batching windows, no notification suppression beyond maintenance windows.
- **`record_report` has no product analogue.** It is the benchmark's answer channel, present in every cell.

### Divergences from surveyed practice (1.5h)

Identical to the other two suites; see `docs/suites/customer-support.md` section 9 for the full statement and `research/mcp-axi-tool-research-results.md` for the evidence.

- Pagination with `total_count` is justified by PagerDuty, the product this suite imitates, and by GitHub, not by the sample median.
- `additionalProperties: false` is stricter than practice (0 of 5).
- One tool per operation is finer-grained than practice.
- Definitive empty states, truncation disclosure, ambient context, and machine remedy fields are shipped practices no factor in this design covers.
