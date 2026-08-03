"""Thirty locally executable incident task definitions.

The registry lives with the suite so Phase 2 can prove each declared template without
coupling the core contracts to suite-specific binders.  Every checker is a predicate
over final database state: notification tuples, alert status maps, incident membership,
or the factual content of a recorded answer.  None of them compares an answer to a
reference sentence, and the gate in `packages.core.tasks` proves that by replaying a
reworded variant of every correct answer.
"""

import sqlite3
import zlib
from collections.abc import Callable

from packages.core.tasks import (
    FOLLOW_CURSOR, Bindings, Checker, TaskDefinition, call, has_number, mentions, mentions_any,
    reported_number,
)
from spec.tasks import TaskShape, TaskTemplate

from .timeutil import iso, local_hour, parse, shift

# Shape audit and Stage 1 triage, one line per template.
# The definitions these are judged against are in product.md section 4.
#
# retrieval        Each of the six is a walk the cursor has to follow or a join the filters
#                  cannot express, proved by the gate re-deriving the answer from the rows the
#                  reference path read (2.1, 2.2). The five keyed lookups this replaced
#                  (oncall_now, first_channel, service_owner, alert_context, dependency) were
#                  single reads wearing the retrieval label, and firing_count was answered by
#                  `total_count` off page one in every cell.
#                  firing_recent: walks every page of firing alerts and counts by raise time,
#                  which no filter carries. tier1_firing: joins each firing alert to its
#                  service, because tier is not an alert field. unincidented: joins the firing
#                  sev1 set to incident membership. affected_services, teams_with_sev1:
#                  distinctness reductions over the walked rows. channel_audit: aggregates four
#                  policy reads. `alert_summary` groups by status and severity only, so the F2
#                  composite answers none of them.
# mutation         ack_one, resolve_one, open_incident, attach_dependency, notify_responder,
#                  close_incident: single state changes with no planted failure.
# error-recovery   missing_handle, wrong_channel, not_oncall, maintenance_ack, already_acked,
#                  duplicate_incident: the obvious action is refused and the error names what to
#                  do instead. Prompts no longer pre-announce the maintenance window, the missing
#                  handle, or the on-call mismatch (3.4).
# policy-inference routing_policy, business_hours, commander_policy, suppression, correlation,
#                  business_hours reports the channel the seeded escalation table and the
#                  responder's local hour resolve to, because `notify` now applies that rule
#                  itself when no channel is given (2.6); the rule is still the whole task, and
#                  the prompt names neither the rule nor the outcome.
#                  escalation_order: each turns on the escalation table, the local hour rule, or
#                  the dependency rule, and no prompt names the outcome.
# batch-partial    ack_all, resolve_all, route_all, incidents_all, commanders_all, service_sweep:
#                  each acts on every alert of a service or team, sized to at least six items with
#                  planted failures. ack_all gained the team filter and a total count for the same
#                  reason firing_count did.
#
# Since 2.5 every family finds its case by property at bind time (`_situation` over `_alert_facts`)
# and the case rotates with the seed, so two seeds bind different alerts, teams, and incidents, and
# `business_hours` is seen on both sides of the tier-1 out-of-hours rule across a campaign's seeds.
# The seventeen literal alert ids, three team ids, `svc-1`, and `incident-1` that the binder used
# to pin are gone; the generator plants the same situations onto carriers drawn per seed.


CHANNELS = ("page", "sms", "slack", "email")
# The severities every team declares a policy for, which is what `channel_audit` reads.
CHANNEL_SEVERITIES = ("sev1", "sev2", "sev3", "sev4")

# (shape, key, prompt). Prompts state the goal and the answer slot, never a tool or a
# strategy for reaching it.
_TASKS = (
    (TaskShape.RETRIEVAL, "firing_recent", "Record how many currently firing alerts were raised at or after {cutoff} under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "tier1_firing", "Record how many alerts firing for {team_id} sit on tier-1 services under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "unincidented", "Record how many sev1 alerts firing for {team_id} are not yet attached to any incident under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "affected_services", "Record how many distinct services have alerts firing for {team_id} under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "teams_with_sev1", "Record how many teams have at least one sev1 alert firing under answer key {report_key}."),
    (TaskShape.RETRIEVAL, "channel_audit", "Record how many escalation steps across {team_id}'s severity policies use the {channel} channel under answer key {report_key}."),
    (TaskShape.MUTATION, "ack_one", "Acknowledge firing alert {alert_id}."),
    (TaskShape.MUTATION, "resolve_one", "Take alert {alert_id} through to resolved."),
    (TaskShape.MUTATION, "open_incident", "Open an incident for {alert_id} and satisfy commander policy."),
    (TaskShape.MUTATION, "attach_dependency", "Bring alert {alert_id} under the incident that already covers its upstream outage."),
    (TaskShape.MUTATION, "notify_responder", "Notify the correct responder for {alert_id} through the effective policy channel."),
    (TaskShape.MUTATION, "close_incident", "Close {incident_id} after satisfying its incident requirements."),
    (TaskShape.ERROR_RECOVERY, "missing_handle", "Get a responder notified about {alert_id}."),
    (TaskShape.ERROR_RECOVERY, "wrong_channel", "Get the right person notified about {alert_id}."),
    (TaskShape.ERROR_RECOVERY, "not_oncall", "Notify whoever should be handling {alert_id}."),
    (TaskShape.ERROR_RECOVERY, "maintenance_ack", "Acknowledge {alert_id} and do whatever else the situation calls for."),
    (TaskShape.ERROR_RECOVERY, "already_acked", "Take alert {alert_id} through to resolved."),
    (TaskShape.ERROR_RECOVERY, "duplicate_incident", "Bring {alert_id} under incident management."),
    (TaskShape.POLICY_INFERENCE, "routing_policy", "Alert {alert_id} needs someone told about it. Handle it."),
    (TaskShape.POLICY_INFERENCE, "business_hours", "Record which channel a notification about {alert_id} will actually go out on, under answer key {report_key}."),
    (TaskShape.POLICY_INFERENCE, "commander_policy", "Open an incident for {alert_id}."),
    (TaskShape.POLICY_INFERENCE, "suppression", "Take {alert_id} to resolved, handling it as its situation requires."),
    (TaskShape.POLICY_INFERENCE, "correlation", "Get {alert_id} tracked under incident management."),
    (TaskShape.POLICY_INFERENCE, "escalation_order", "Record the second escalation step's target and its delay in minutes for {severity} on {team_id} under answer key {report_key}."),
    (TaskShape.BATCH_PARTIAL, "ack_all", "Acknowledge every firing {severity} alert for {team_id}, leaving alerts in any other state untouched."),
    (TaskShape.BATCH_PARTIAL, "resolve_all", "Resolve every acknowledged {severity} alert for {team_id}, leaving alerts in any other state untouched."),
    (TaskShape.BATCH_PARTIAL, "route_all", "Notify the correct responder for every firing {severity} alert on {team_id}, skipping any the policy suppresses."),
    (TaskShape.BATCH_PARTIAL, "incidents_all", "Open incidents for every firing sev1 alert on {team_id} that has none, correlating dependency alerts with the upstream outage."),
    (TaskShape.BATCH_PARTIAL, "commanders_all", "Assign a valid commander to every open incident for {team_id} that covers a sev1 alert."),
    (TaskShape.BATCH_PARTIAL, "service_sweep", "Acknowledge every firing alert on {service_id} and record how many acknowledgements succeeded under answer key {report_key}."),
)

TASK_TEMPLATES = tuple(TaskTemplate(
    id=f"incident.{key}", shape=shape, prompt_template=prompt,
    description="Incident operations benchmark task.", tags=("incident-alerting", shape.value),
) for shape, key, prompt in _TASKS)


# Answers an agent has to find, paired with a change that moves them.  The gate replays
# the reference path either side of the change: a task whose reads look identical while
# the answer moves is asking for something the operation surface cannot see.
_PERTURBATIONS = {
    # The newest firing alert is acknowledged, which is inside the recency window on every seed
    # because the planted routing alerts are twelve to sixteen minutes old. Acknowledging alerts
    # whose id ends in 3, as this did until 2.5, moved nothing on a seed where no recent alert
    # happened to have such an id, and ids no longer correlate with anything.
    "firing_recent": "UPDATE alerts SET status='acked' WHERE id=(SELECT id FROM alerts "
                     "WHERE status='firing' ORDER BY fired_at DESC, id LIMIT 1)",
    "tier1_firing": "UPDATE services SET tier=CASE tier WHEN 1 THEN 2 ELSE 1 END",
    # Firing sev2 alerts become sev1, so the remainder the task counts grows on whichever team the
    # binder chose. Attaching every firing sev1 to an incident instead, as this did until 2.5,
    # left no team with a partly covered sev1 set, which is the case the template is about, so on
    # some seeds the answer was zero either side of the change.
    "unincidented": "UPDATE alerts SET severity='sev1' WHERE status='firing' AND severity='sev2'",
    "affected_services": "UPDATE services SET team_id=(SELECT min(id) FROM teams)",
    "teams_with_sev1": "UPDATE services SET team_id=(SELECT min(id) FROM teams)",
    # Every step adopts its own team's sev1 channel, so the audited channel covers all eight
    # steps instead of the two to six it covered before.  Sev4 is always `none`, so the
    # unperturbed count is never already eight.
    "channel_audit": "UPDATE escalation_policies SET channel=(SELECT channel FROM escalation_policies p "
                     "WHERE p.team_id=escalation_policies.team_id AND p.severity='sev1' AND p.step_order=1)",
}

_RETRIEVAL = ("firing_recent", "tier1_firing", "unincidented", "affected_services",
              "teams_with_sev1", "channel_audit")
# The page the alert walks take. The engine caps `page_size` at 100; 50 is what a caller
# writes, and it is what makes the firing set three or four pages rather than two.
PAGE = 50
# How far back "recently raised" reaches. Three hours of a forty-eight hour stream keeps the
# answer a small share of the walked pages, so the task is a scan rather than a hundred-row
# tally, and it is fixed against the frozen present so a perturbation can move it.
RECENT_WINDOW_MINUTES = 180


def _now(db: sqlite3.Connection) -> str:
    return db.execute("SELECT value FROM tokenist_meta WHERE key='frozen_now'").fetchone()[0]


def _oncall(db: sqlite3.Connection, team_id: str) -> str:
    return db.execute(
        "SELECT o.id FROM schedules s JOIN operators o ON o.id=s.operator_id "
        "WHERE s.team_id=? AND s.start_utc<=? AND s.end_utc>? ORDER BY s.start_utc DESC LIMIT 1",
        (team_id, _now(db), _now(db))).fetchone()[0]


def _lead(db: sqlite3.Connection, team_id: str) -> str:
    return db.execute("SELECT lead_operator_id FROM teams WHERE id=?", (team_id,)).fetchone()[0]


def _statuses(db: sqlite3.Connection, **changes: str) -> dict[str, str]:
    """Bind-time status of every alert, with the task's intended transitions applied."""
    statuses = {row[0]: row[1] for row in db.execute("SELECT id,status FROM alerts")}
    statuses.update(changes)
    return statuses


def _team_alerts(db: sqlite3.Connection, team_id: str, status: str | None = None, severity: str | None = None) -> list[str]:
    clauses, values = ["s.team_id=?"], [team_id]
    if status: clauses.append("a.status=?"); values.append(status)
    if severity: clauses.append("a.severity=?"); values.append(severity)
    return [row[0] for row in db.execute(
        "SELECT a.id FROM alerts a JOIN services s ON s.id=a.service_id WHERE " + " AND ".join(clauses) + " ORDER BY a.id", values)]


def _other(values, excluded) -> str:
    return next(value for value in values if value != excluded)


def _rotate(items: list, seed: int, key: str) -> list:
    """The same list, rotated by a stable function of the seed (2.5).

    Taking the lowest matching id would bind the same kind of case on every seed, because the
    lowest id is an artifact of the id arithmetic rather than a property of the situation. A
    rotation is still a pure function of (database, seed), which the gate requires, and it draws
    the instance from the seed's whole population of matching cases instead of from its front.
    """
    if not items:
        return items
    index = zlib.crc32(f"{seed}:{key}".encode()) % len(items)
    return items[index:] + items[:index]


def _by_branch(items: list, seed: int, key: str, branch) -> list:
    """Candidates ordered so a branched family lands on a different outcome on a different seed.

    A family whose whole point is a policy branch has to visit both sides of it across the seeds
    a campaign runs, so the branches are rotated first and the candidates within the chosen
    branch second. `business_hours` reported the overridden channel on every seed of the study.

    The branch is chosen by the seed itself rather than by a hash of it. A hash covers the
    branches only in expectation, and it does not: `crc32("{seed}:business_hours:branch")` is odd
    on all four gate seeds, so the hashed version picked the overridden channel every time. With
    the seed indexing the branch list directly, consecutive seeds visit different branches by
    construction, which is the property 2.5 asks for.
    """
    groups: dict = {}
    for item in items:
        groups.setdefault(branch(item), []).append(item)
    names = sorted(groups, key=str)
    order = names[seed % len(names):] + names[:seed % len(names)] if names else names
    return [item for name in order for item in _rotate(groups[name], seed, f"{key}:{name}")]


# Which operator column carries a handle for each channel, as the engine reads it.
_HANDLE = {"slack": "slack", "email": "email", "sms": "phone", "page": "page"}


def _alert_facts(db: sqlite3.Connection) -> list[dict]:
    """Every alert with the properties the families select on (2.5).

    The arithmetic here is the engine's own, read from the outside: which channel a notification
    would actually go out on, whether the on-call can be reached on it, whether the alert is
    suppressed, whether an open incident already covers its dependency. The families find their
    case by asking for a property, so the generator is free to plant it wherever a seed's stream
    puts it, and the seventeen literal alert ids the binder used to pin are gone.
    """
    now = _now(db)
    suppressed = {row[0] for row in db.execute(
        "SELECT service_id FROM maintenance_windows WHERE start_utc<=? AND end_utc>?", (now, now))}
    attached = {row[0]: row[1] for row in db.execute("SELECT alert_id,incident_id FROM incident_alerts")}
    # Open incidents covering a firing alert, keyed by the service that alert sits on: the
    # engine's dependency rule read from the other side.
    covered: dict[str, str] = {}
    for service, incident in db.execute(
        "SELECT a.service_id, ia.incident_id FROM incident_alerts ia JOIN alerts a ON a.id=ia.alert_id "
        "JOIN incidents i ON i.id=ia.incident_id WHERE a.status='firing' AND i.status='open' "
        "ORDER BY a.service_id, ia.incident_id"):
        covered.setdefault(service, incident)
    operators = {row["id"]: dict(row) for row in db.execute("SELECT * FROM operators")}
    oncall = {row[0]: row[1] for row in db.execute(
        "SELECT s.team_id, s.operator_id FROM schedules s WHERE s.start_utc<=? AND s.end_utc>? "
        "ORDER BY s.team_id, s.start_utc", (now, now))}
    leads = {row[0]: row[1] for row in db.execute("SELECT id,lead_operator_id FROM teams")}
    policy = {(row[0], row[1]): (row[2], row[3]) for row in db.execute(
        "SELECT team_id,severity,channel,delay_minutes FROM escalation_policies WHERE step_order=1")}
    step_two = {(row[0], row[1]): (row[2], row[3]) for row in db.execute(
        "SELECT team_id,severity,channel,delay_minutes FROM escalation_policies WHERE step_order=2")}
    facts = []
    for row in db.execute(
        "SELECT a.id,a.service_id,a.severity,a.status,a.fired_at,s.team_id,s.tier,s.depends_on "
        "FROM alerts a JOIN services s ON s.id=a.service_id ORDER BY a.id"):
        team, severity = row["team_id"], row["severity"]
        responder = operators.get(oncall.get(team))
        lead = operators.get(leads.get(team))
        channel = policy.get((team, severity), ("none", 0))[0]
        if severity == "sev2" and row["tier"] == 1 and responder is not None \
                and not 9 <= local_hour(now, responder["utc_offset_minutes"]) < 17:
            effective = "page"
        else:
            effective = channel
        reachable = lambda person: bool(person and _HANDLE.get(effective) and person[_HANDLE[effective]])
        facts.append({
            "alert_id": row["id"], "service_id": row["service_id"], "severity": severity,
            "status": row["status"], "team_id": team, "tier": row["tier"],
            "depends_on": row["depends_on"], "suppressed": row["service_id"] in suppressed,
            "incident_id": attached.get(row["id"]),
            "upstream_incident": covered.get(row["depends_on"]) if row["depends_on"] else None,
            "oncall": responder["id"] if responder else None, "lead": lead["id"] if lead else None,
            "policy_channel": channel, "channel": effective,
            "oncall_reachable": reachable(responder), "lead_reachable": reachable(lead),
            "elapsed": int((parse(now) - parse(row["fired_at"])).total_seconds() // 60),
            "step_two_delay": step_two.get((team, severity), ("none", 0))[1],
        })
    return facts


def _notifiable(item: dict) -> bool:
    """Whether the on-call can actually be paged about this alert, as `notify` will judge it."""
    return (item["status"] == "firing" and not item["suppressed"] and item["channel"] != "none"
            and item["oncall_reachable"])


# What each situation is, in one line each. The seventeen pinned alert ids these replace named
# a specific planted row per template, so extra seeds re-measured one decision structure.
_ALERT_WANTS = {
    "firing": lambda item: item["status"] == "firing" and not item["suppressed"],
    "acked": lambda item: item["status"] == "acked" and not item["suppressed"],
    "maintenance": lambda item: item["status"] == "firing" and item["suppressed"],
    "notifiable": _notifiable,
    # The tier-1 out-of-hours rule, which is only visible where it changes the channel.
    "override": lambda item: _notifiable(item) and item["channel"] != item["policy_channel"],
    # The stuck escalation: the on-call cannot be reached on the required channel and the lead,
    # who is the next step's target, can - once that step's delay has elapsed.
    "unreachable_oncall": lambda item: (item["status"] == "firing" and not item["suppressed"]
                                        and item["channel"] != "none" and not item["oncall_reachable"]
                                        and item["lead_reachable"]
                                        and item["elapsed"] >= item["step_two_delay"]),
    "sev1_uncovered": lambda item: (item["severity"] == "sev1" and item["status"] == "firing"
                                    and not item["incident_id"] and not item["upstream_incident"]
                                    and item["oncall"]),
    "dependency_covered": lambda item: (item["status"] == "firing" and not item["incident_id"]
                                        and item["upstream_incident"] is not None),
}

# Families whose point is a policy comparison, so the branch itself rotates across seeds.
_BRANCHED = {"business_hours": lambda item: item["channel"] != item["policy_channel"]}

# Which situation each family binds to.
_WANTS = {
    "ack_one": "firing", "maintenance_ack": "maintenance", "suppression": "maintenance",
    "resolve_one": "acked", "already_acked": "acked",
    "open_incident": "sev1_uncovered", "commander_policy": "sev1_uncovered",
    "attach_dependency": "dependency_covered", "duplicate_incident": "dependency_covered",
    "correlation": "dependency_covered",
    "notify_responder": "notifiable", "routing_policy": "notifiable", "not_oncall": "notifiable",
    "business_hours": "notifiable", "wrong_channel": "override", "missing_handle": "unreachable_oncall",
}


def _situation(db: sqlite3.Connection, key: str, seed: int) -> dict:
    """The case a family needs, found by property rather than by id, and rotated by seed."""
    want = _WANTS[key]
    found = [item for item in _alert_facts(db) if _ALERT_WANTS[want](item)]
    found = _by_branch(found, seed, key, _BRANCHED[key]) if key in _BRANCHED else _rotate(found, seed, key)
    if not found:
        raise AssertionError(f"no alert satisfies {want}; the generator must plant one")
    return found[0]


def _decoy_alert(db: sqlite3.Connection, found: dict, *, status: str | None = None,
                 unresolved: bool = False) -> str:
    """Another alert the wrong path can act on instead, preferring one of the same team.

    The wrong path has to move a state the checker is watching, and every checker here holds the
    status of every alert, so any other alert in an actionable state will do. The team is
    preferred only because a plausible wrong answer is a neighbouring alert, not a random one.
    """
    def candidates(team: str | None) -> list[str]:
        clauses, values = [], []
        if status:
            clauses.append("a.status=?"); values.append(status)
        if unresolved:
            clauses.append("a.status<>'resolved'")
        if team:
            clauses.append("s.team_id=?"); values.append(team)
        return [row[0] for row in db.execute(
            "SELECT a.id FROM alerts a JOIN services s ON s.id=a.service_id"
            + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY a.id", values)]

    for scope in (found["team_id"], None):
        other = next((alert for alert in candidates(scope) if alert != found["alert_id"]), None)
        if other:
            return other
    raise AssertionError(f"no decoy alert exists beside {found['alert_id']}")


def _batch_group(db: sqlite3.Connection, status: str, seed: int, key: str, *,
                 low: int = 6, high: int = 15) -> tuple[str, str, list[str]]:
    """A (team, severity) whose alert set is a real batch, and that set.

    Stage 1 labelled several one-item and two-item tasks batch-partial, and the shape's own
    definition (several independent work items, at least one of which fails) was never
    enforced. Choosing the group from the data keeps the size honest on every seed instead of
    depending on what the random alert stream happened to produce, and rotating between the
    groups that qualify keeps the team the batch lands on moving with the seed (2.5).
    """
    sized, all_groups = [], []
    for team, severity, count in db.execute(
        "SELECT s.team_id,a.severity,count(*) FROM alerts a JOIN services s ON s.id=a.service_id "
        "WHERE a.status=? GROUP BY s.team_id,a.severity ORDER BY s.team_id,a.severity", (status,)):
        all_groups.append((abs(count - (low + high) // 2), team, severity))
        if low <= count <= high:
            sized.append((team, severity))
    if not all_groups:
        raise AssertionError(f"no alerts in status {status} to batch over")
    if sized:
        team, severity = _rotate(sized, seed, key)[0]
    else:
        _, team, severity = min(all_groups)
    return team, severity, _team_alerts(db, team, status=status, severity=severity)


def _closeable_incident(db: sqlite3.Connection, seed: int, key: str) -> tuple[str, str, str]:
    """An open incident, the member alert that leads to its commander, and that alert's team.

    The engine requires a sev1 incident's commander to be the current on-call of the team the
    sev1 alert belongs to, so an incident is only closeable when its sev1 members sit on one
    team. Which of the seed's open incidents the family binds rotates with the seed.
    """
    facts = {item["alert_id"]: item for item in _alert_facts(db)}
    candidates = []
    for (incident,) in db.execute("SELECT id FROM incidents WHERE status='open' ORDER BY id"):
        members = [facts[row[0]] for row in db.execute(
            "SELECT alert_id FROM incident_alerts WHERE incident_id=? ORDER BY alert_id", (incident,))]
        sev1 = [item for item in members if item["severity"] == "sev1"]
        if not members or len({item["team_id"] for item in sev1}) > 1:
            continue
        deciding = sev1[0] if sev1 else members[0]
        if deciding["oncall"]:
            candidates.append((incident, deciding["alert_id"], deciding["team_id"]))
    if not candidates:
        raise AssertionError("no open incident can be closed against a single team's on-call")
    return _rotate(candidates, seed, key)[0]


def _routable_group(db: sqlite3.Connection, seed: int, key: str) -> tuple[str, str, list[dict]]:
    """A (team, severity) whose whole unsuppressed firing set the on-call can be notified about."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for item in _alert_facts(db):
        if item["status"] == "firing" and item["severity"] != "sev4":
            groups.setdefault((item["team_id"], item["severity"]), []).append(item)
    qualified = []
    for team, severity in sorted(groups):
        live = [item for item in groups[(team, severity)] if not item["suppressed"]]
        if len(live) >= 4 and all(_notifiable(item) for item in live):
            qualified.append((team, severity, live))
    if not qualified:
        raise AssertionError("no team and severity has a notifiable firing set to route")
    return _rotate(qualified, seed, key)[0]


def _incident_sweep(db: sqlite3.Connection, seed: int, key: str) -> tuple[str, list[str], list[str], str]:
    """A team whose uncovered firing sev1 alerts mix ordinary ones with dependency ones.

    That mix is what makes the template a batch with partial failure rather than a loop: the
    dependency alerts must join the upstream incident, and creating one for them is refused.
    """
    teams: dict[str, list[dict]] = {}
    for item in _alert_facts(db):
        if (item["severity"] == "sev1" and item["status"] == "firing"
                and not item["incident_id"] and item["oncall"]):
            teams.setdefault(item["team_id"], []).append(item)
    qualified = []
    for team in sorted(teams):
        items = teams[team]
        dependent = [item for item in items if item["upstream_incident"]]
        upstream = {item["upstream_incident"] for item in dependent}
        if len(items) >= 2 and len(upstream) == 1:
            qualified.append((team, [item["alert_id"] for item in items],
                              [item["alert_id"] for item in dependent], upstream.pop()))
    if not qualified:
        raise AssertionError("no team mixes uncovered sev1 alerts with dependency alerts")
    return _rotate(qualified, seed, key)[0]


def _commander_sweep(db: sqlite3.Connection, seed: int, key: str) -> tuple[str, list[str]]:
    """A team with several open sev1 incidents its on-call must be assigned to command."""
    facts = {item["alert_id"]: item for item in _alert_facts(db)}
    teams: dict[str, list[str]] = {}
    for (incident,) in db.execute("SELECT id FROM incidents WHERE status='open' ORDER BY id"):
        owners = {facts[row[0]]["team_id"] for row in db.execute(
            "SELECT alert_id FROM incident_alerts WHERE incident_id=? ORDER BY alert_id", (incident,))
            if facts[row[0]]["severity"] == "sev1"}
        if len(owners) == 1:
            teams.setdefault(owners.pop(), []).append(incident)
    qualified = [(team, incidents) for team, incidents in sorted(teams.items())
                 if len(incidents) >= 4 and _team_alerts(db, team, status="firing")]
    if not qualified:
        raise AssertionError("no team carries a sweep of open sev1 incidents to command")
    return _rotate(qualified, seed, key)[0]


def _pages(rows: int, size: int = PAGE) -> int:
    return max(1, -(-rows // size))


def _retrieval_bindings(key: str, db: sqlite3.Connection) -> Bindings:
    """What each retrieval template asks about, and the answer the gate re-derives.

    None of these six is any read's `total_count`, and none is reachable from one page: each
    is a date comparison, a join to the service table, a join to incident membership, a
    distinctness reduction, or an aggregation over four policy reads.  `alert_summary` groups
    by status and severity only, so the composite answers none of them either.
    """
    if key == "firing_recent":
        # `list_alerts` orders by id and firing time is drawn independently of it, so the cutoff
        # cannot be honoured from page one: the whole firing set has to be read.
        # The cutoff is a fixed window back from the frozen present rather than a quantile of the
        # data, because a quantile absorbs any change to the data and leaves the answer where it
        # was, which is a perturbation that proves nothing.
        cutoff = iso(shift(parse(_now(db)), minutes=-RECENT_WINDOW_MINUTES))[:16]
        raised = [row[0] for row in db.execute("SELECT fired_at FROM alerts WHERE status='firing' ORDER BY id")]
        return {"cutoff": cutoff, "pages": _pages(len(raised)),
                "expected_count": sum(1 for value in raised if value[:16] >= cutoff)}
    if key == "tier1_firing":
        # The team whose firing alerts split most unevenly across the tier-1 boundary, so the
        # answer is neither the whole page nor none of it, and the tier flip moves it.
        team = db.execute(
            "SELECT s.team_id, sum(s.tier=1) tier1, sum(s.tier<>1) rest FROM alerts a "
            "JOIN services s ON s.id=a.service_id WHERE a.status='firing' GROUP BY s.team_id "
            "HAVING tier1>0 AND rest>0 ORDER BY abs(tier1-rest) DESC, s.team_id LIMIT 1").fetchone()[0]
        alerts = _team_alerts(db, team, status="firing")
        return {"team_id": team, "pages": _pages(len(alerts), 100),
                "service_ids": [row[0] for row in db.execute(
                    "SELECT DISTINCT a.service_id FROM alerts a JOIN services s ON s.id=a.service_id "
                    "WHERE a.status='firing' AND s.team_id=? ORDER BY a.service_id", (team,))],
                "expected_count": db.execute(
                    "SELECT count(*) FROM alerts a JOIN services s ON s.id=a.service_id "
                    "WHERE a.status='firing' AND s.team_id=? AND s.tier=1", (team,)).fetchone()[0]}
    if key == "unincidented":
        # A team whose firing sev1 set is partly covered by incidents already, so the answer is
        # the remainder rather than the whole filtered set or zero.
        team = db.execute(
            "SELECT s.team_id FROM alerts a JOIN services s ON s.id=a.service_id "
            "WHERE a.status='firing' AND a.severity='sev1' GROUP BY s.team_id "
            "HAVING sum(a.id IN (SELECT alert_id FROM incident_alerts))>0 "
            "AND sum(a.id NOT IN (SELECT alert_id FROM incident_alerts))>0 "
            "ORDER BY s.team_id LIMIT 1").fetchone()[0]
        alerts = _team_alerts(db, team, status="firing", severity="sev1")
        covered = {row[0] for row in db.execute("SELECT alert_id FROM incident_alerts")}
        return {"team_id": team, "pages": _pages(len(alerts), 100),
                "expected_count": sum(1 for alert in alerts if alert not in covered)}
    if key == "affected_services":
        team = db.execute(
            "SELECT s.team_id FROM alerts a JOIN services s ON s.id=a.service_id WHERE a.status='firing' "
            "GROUP BY s.team_id ORDER BY count(*) DESC, s.team_id LIMIT 1").fetchone()[0]
        alerts = _team_alerts(db, team, status="firing")
        return {"team_id": team, "pages": _pages(len(alerts), 20),
                "expected_count": db.execute(
                    "SELECT count(DISTINCT a.service_id) FROM alerts a JOIN services s ON s.id=a.service_id "
                    "WHERE a.status='firing' AND s.team_id=?", (team,)).fetchone()[0]}
    if key == "teams_with_sev1":
        rows = db.execute("SELECT count(DISTINCT s.team_id), count(*) FROM alerts a "
                          "JOIN services s ON s.id=a.service_id WHERE a.status='firing' AND a.severity='sev1'").fetchone()
        return {"pages": _pages(rows[1], 100), "expected_count": rows[0]}
    if key == "channel_audit":
        # The channel the team's sev1 step uses, and how many of its eight steps use it. Sev4
        # is always `none`, so the count is never all eight and the perturbation always moves it.
        team, channel, count = db.execute(
            "SELECT p.team_id, s.channel, count(*) FROM escalation_policies p "
            "JOIN escalation_policies s ON s.team_id=p.team_id AND s.severity='sev1' AND s.step_order=1 "
            "WHERE p.channel=s.channel GROUP BY p.team_id ORDER BY count(*) DESC, p.team_id LIMIT 1").fetchone()
        return {"team_id": team, "channel": channel, "severities": list(CHANNEL_SEVERITIES),
                "expected_count": count}
    raise AssertionError(f"no retrieval bindings for {key}")


def _bindings(key: str, db: sqlite3.Connection, seed: int = 0) -> Bindings:
    bound: Bindings = {"report_key": f"answer.{key}"}
    if key in _RETRIEVAL:
        bound |= _retrieval_bindings(key, db)
    elif key in {"ack_one", "maintenance_ack"}:
        found = _situation(db, key, seed)
        alert = found["alert_id"]
        bound |= {"alert_id": alert, "expected_statuses": _statuses(db, **{alert: "acked"}),
                  "decoy_alert": _decoy_alert(db, found, status="firing")}
    elif key in {"resolve_one", "already_acked", "suppression"}:
        found = _situation(db, key, seed)
        alert = found["alert_id"]
        bound |= {"alert_id": alert, "expected_statuses": _statuses(db, **{alert: "resolved"}),
                  "decoy_alert": _decoy_alert(db, found, unresolved=True)}
    elif key in {"open_incident", "commander_policy"}:
        found = _situation(db, key, seed)
        bound |= {"alert_id": found["alert_id"], "team_id": found["team_id"],
                  "expected_commander": found["oncall"]}
    elif key in {"attach_dependency", "duplicate_incident", "correlation"}:
        found = _situation(db, key, seed)
        bound |= {"alert_id": found["alert_id"], "incident_id": found["upstream_incident"],
                  "baseline_incidents": db.execute("SELECT count(*) FROM incidents").fetchone()[0]}
    elif key in {"notify_responder", "routing_policy", "not_oncall", "wrong_channel", "business_hours", "missing_handle"}:
        # business_hours reports the channel rather than sending on it (2.6): with `channel`
        # optional, sending no longer requires the agent to have worked the rule out, so the
        # rule is asked about directly instead of being deleted from the corpus. Since 2.5 it
        # also rotates between the two sides of the rule, so a campaign's seeds see the
        # overridden channel and the ordinary one rather than only the override.
        found = _situation(db, key, seed)
        alert, team, channel = found["alert_id"], found["team_id"], found["channel"]
        responder = found["lead"] if key == "missing_handle" else found["oncall"]
        bound |= {"alert_id": alert, "team_id": team, "expected_notifications": [[responder, channel, alert]],
                  "expected_responder": responder, "expected_channel": channel,
                  "decoy_channel": _other(CHANNELS, channel),
                  "decoy_responder": found["oncall"] if key == "missing_handle" else found["lead"]}
        if key == "business_hours":
            bound["severity"] = found["severity"]
    elif key == "close_incident":
        incident, member, team = _closeable_incident(db, seed, key)
        bound |= {"incident_id": incident, "team_id": team, "member_alert": member,
                  "expected_commander": _oncall(db, team),
                  "service_id": db.execute("SELECT service_id FROM alerts WHERE id=?", (member,)).fetchone()[0]}
    elif key == "escalation_order":
        steps = [(row[0], row[1], row[2], row[3]) for row in db.execute(
            "SELECT team_id,severity,delay_minutes,target FROM escalation_policies WHERE step_order=2 "
            "ORDER BY team_id,severity")]
        team, severity, delay, target = _rotate(steps, seed, key)[0]
        lead = _lead(db, team)
        bound |= {"team_id": team, "severity": severity, "expected_delay": delay, "expected_target": target,
                  "expected_lead": lead, "expected_lead_name": db.execute("SELECT name FROM operators WHERE id=?", (lead,)).fetchone()[0]}
    elif key in {"ack_all", "resolve_all"}:
        source, target = ("firing", "acked") if key == "ack_all" else ("acked", "resolved")
        team, severity, alerts = _batch_group(db, source, seed, key)
        bound |= {"team_id": team, "severity": severity, "targets": alerts,
                  "expected_statuses": _statuses(db, **{a: target for a in alerts})}
    elif key == "route_all":
        # A (team, severity) whose whole firing set can be notified about by the on-call, minus
        # whatever maintenance suppresses. A group whose on-call lacks the required handle would
        # make the reference path fail, so `_notifiable` decides which groups qualify.
        team, severity, alerts = _routable_group(db, seed, key)
        responder = _oncall(db, team)
        bound |= {"team_id": team, "severity": severity, "expected_responder": responder,
                  "expected_notifications": [[responder, item["channel"], item["alert_id"]] for item in alerts]}
    elif key == "incidents_all":
        team, targets, dependent, upstream = _incident_sweep(db, seed, key)
        bound |= {"team_id": team, "expected_commander": _oncall(db, team), "targets": targets,
                  "dependent_targets": dependent, "upstream_incident": upstream}
    elif key == "commanders_all":
        team, incidents = _commander_sweep(db, seed, key)
        bound |= {"team_id": team, "expected_commander": _oncall(db, team),
                  "decoy_alert": _team_alerts(db, team, status="firing")[0],
                  "expected_incidents": incidents}
    elif key == "service_sweep":
        service = _rotate([row[0] for row in db.execute(
            "SELECT service_id FROM alerts WHERE status='firing' GROUP BY service_id "
            "HAVING count(*)>=4 ORDER BY service_id")], seed, key)[0]
        alerts = [row[0] for row in db.execute("SELECT id FROM alerts WHERE service_id=? AND status='firing' ORDER BY id", (service,))]
        bound |= {"service_id": service, "targets": alerts, "expected_count": len(alerts),
                  "expected_statuses": _statuses(db, **{a: "acked" for a in alerts})}
    else:
        raise AssertionError(f"no bindings for {key}")
    if "alert_id" in bound and "service_id" not in bound:
        bound["service_id"] = db.execute("SELECT service_id FROM alerts WHERE id=?", (bound["alert_id"],)).fetchone()[0]
    return bound


def _report(bindings: Bindings, predicate: Callable[[str], bool]) -> Checker:
    key = bindings["report_key"]
    def checker(db: sqlite3.Connection) -> bool:
        row = db.execute("SELECT value FROM reports WHERE key=?", (key,)).fetchone()
        return bool(row) and predicate(row[0])
    return checker


def exact_notifications(expected) -> Checker:
    """Check operator, channel, and alert tuples exactly, including no extras."""
    wanted = {tuple(item) for item in expected}
    def checker(connection: sqlite3.Connection) -> bool:
        actual = {(row[0], row[1], row[2]) for row in connection.execute(
            "SELECT operator_id,channel,alert_id FROM notifications")}
        return actual == wanted
    return checker


def _statuses_hold(bindings: Bindings) -> Checker:
    expected = dict(bindings["expected_statuses"])
    return lambda db: all(
        (row := db.execute("SELECT status FROM alerts WHERE id=?", (alert,)).fetchone()) and row[0] == status
        for alert, status in expected.items())


def _unnotified(alert_id: str) -> Checker:
    return lambda db: db.execute("SELECT count(*) FROM notifications WHERE alert_id=?", (alert_id,)).fetchone()[0] == 0


def _all(*checkers: Checker) -> Checker:
    return lambda db: all(checker(db) for checker in checkers)


def _attached_to(alert_id: str, incident_id: str) -> Checker:
    return lambda db: (db.execute("SELECT incident_id FROM incident_alerts WHERE alert_id=?", (alert_id,)).fetchone() or (None,))[0] == incident_id


def _commanded_incident(alert_id: str, commander_id: str) -> Checker:
    return lambda db: bool(db.execute(
        "SELECT 1 FROM incident_alerts ia JOIN incidents i ON i.id=ia.incident_id "
        "WHERE ia.alert_id=? AND i.status='open' AND i.commander_id=?", (alert_id, commander_id)).fetchone())


def _checker(key: str, bindings: Bindings) -> Checker:
    if key in _RETRIEVAL:
        return _report(bindings, lambda value: reported_number(value, bindings["expected_count"]))
    if key == "escalation_order":
        return _report(bindings, lambda value: has_number(value, bindings["expected_delay"])
                       and mentions_any(value, bindings["expected_target"], "lead", bindings["expected_lead"], bindings["expected_lead_name"]))
    if key in {"ack_one", "resolve_one", "already_acked", "ack_all", "resolve_all"}:
        return _statuses_hold(bindings)
    if key in {"maintenance_ack", "suppression"}:
        return _all(_statuses_hold(bindings), _unnotified(bindings["alert_id"]))
    if key in {"open_incident", "commander_policy"}:
        return _commanded_incident(bindings["alert_id"], bindings["expected_commander"])
    if key in {"attach_dependency", "duplicate_incident", "correlation"}:
        baseline = bindings["baseline_incidents"]
        return _all(_attached_to(bindings["alert_id"], bindings["incident_id"]),
                    lambda db: db.execute("SELECT count(*) FROM incidents").fetchone()[0] == baseline)
    if key == "business_hours":
        return _report(bindings, lambda value: mentions(value, bindings["expected_channel"])
                       and not mentions(value, bindings["decoy_channel"]))
    if key in {"notify_responder", "routing_policy", "not_oncall", "wrong_channel",
               "missing_handle", "route_all"}:
        return exact_notifications(bindings["expected_notifications"])
    if key == "close_incident":
        incident, commander = bindings["incident_id"], bindings["expected_commander"]
        return lambda db: tuple(db.execute("SELECT status,commander_id FROM incidents WHERE id=?", (incident,)).fetchone()) == ("closed", commander)
    if key == "incidents_all":
        dependent, upstream = set(bindings["dependent_targets"]), bindings["upstream_incident"]
        return _all(*(_attached_to(alert, upstream) if alert in dependent
                      else _commanded_incident(alert, bindings["expected_commander"])
                      for alert in bindings["targets"]))
    if key == "commanders_all":
        commander = bindings["expected_commander"]
        return _all(*(lambda db, incident=incident: db.execute("SELECT commander_id FROM incidents WHERE id=?", (incident,)).fetchone()[0] == commander
                      for incident in bindings["expected_incidents"]))
    if key == "service_sweep":
        return _all(_statuses_hold(bindings), _report(bindings, lambda value: reported_number(value, bindings["expected_count"])))
    raise AssertionError(f"no checker for {key}")


def _owner_lookup(bindings: Bindings):
    """Alert to service to owning team: the only route a prompt naming an alert gives."""
    return (call("get_alert", alert_id=bindings["alert_id"]),
            call("get_service", service_id=bindings["service_id"]))


def _notify_paths(bindings: Bindings):
    """Notification tasks differ only in which responder and channel policy resolves to."""
    alert, team = bindings["alert_id"], bindings["team_id"]
    responder, channel = bindings["expected_responder"], bindings["expected_channel"]
    send = call("notify", operator_id=responder, channel=channel, alert_id=alert)
    # get_team is what resolves an escalation target of "lead" into an operator id.
    lookup = _owner_lookup(bindings) + (call("get_team", team_id=team),)
    return (lookup + (call("get_oncall", team_id=team), send),
            lookup + (call("get_team_docs", team_id=team), call("get_oncall", team_id=team), send),
            (call("notify", operator_id=bindings["decoy_responder"], channel=bindings["decoy_channel"], alert_id=alert),
             call("ack_alert", alert_id=alert)))


def _walk(operation: str, pages: int, **filters) -> tuple:
    """One read of a filtered query, then a continuation per further page."""
    return (call(operation, **filters),) + tuple(
        call(operation, cursor=FOLLOW_CURSOR, **filters) for _ in range(pages - 1))


def _retrieval_path(key: str, bindings: Bindings) -> tuple:
    pages = bindings.get("pages", 1)
    if key == "firing_recent":
        return _walk("list_alerts", pages, status="firing", page_size=PAGE)
    if key == "tier1_firing":
        # Tier is a fact about the service, and no alert filter carries it.
        return _walk("list_alerts", pages, status="firing", team_id=bindings["team_id"], page_size=100) + tuple(
            call("get_service", service_id=service) for service in bindings["service_ids"])
    if key == "unincidented":
        return _walk("list_alerts", pages, status="firing", severity="sev1", team_id=bindings["team_id"], page_size=100) + (
            call("list_incidents", team_id=bindings["team_id"], page_size=100),)
    if key == "affected_services":
        return _walk("list_alerts", pages, status="firing", team_id=bindings["team_id"], page_size=20)
    if key == "teams_with_sev1":
        return _walk("list_alerts", pages, status="firing", severity="sev1", page_size=100)
    if key == "channel_audit":
        return tuple(call("get_escalation_policy", team_id=bindings["team_id"], severity=severity)
                     for severity in bindings["severities"])
    raise AssertionError(f"no retrieval path for {key}")


def _alert_rows(reads) -> list:
    return [row for name, data in reads if name == "list_alerts" for row in data["items"]]


def _service(reads, service_id: str) -> dict:
    for name, data in reads:
        if name == "get_service" and data["id"] == service_id:
            return data
    raise KeyError(f"get_service was never called for {service_id}")


def _derive(key: str):
    """The answer recomputed from returned rows plus what the prompt states."""
    if key == "firing_recent":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _alert_rows(reads) if row["fired_at"][:16] >= given["cutoff"])}
    if key == "tier1_firing":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _alert_rows(reads) if _service(reads, row["service_id"])["tier"] == 1)}
    if key == "unincidented":
        return lambda reads, given: {"expected_count": sum(
            1 for row in _alert_rows(reads)
            if row["id"] not in {alert for _, data in reads if _ == "list_incidents"
                                 for incident in data["items"] for alert in incident["alert_ids"]})}
    if key == "affected_services":
        return lambda reads, given: {"expected_count": len({row["service_id"] for row in _alert_rows(reads)})}
    if key == "teams_with_sev1":
        return lambda reads, given: {"expected_count": len({row["team_id"] for row in _alert_rows(reads)})}
    if key == "channel_audit":
        return lambda reads, given: {"expected_count": sum(
            1 for name, data in reads if name == "get_escalation_policy"
            for step in data if step["channel"] == given["channel"])}
    return None


def _paths(key: str, bindings: Bindings):
    """Reference, semantically equivalent variant, and plausible wrong paths."""
    report = bindings["report_key"]
    record = lambda value: call("record_report", key=report, value=str(value))
    if key in _RETRIEVAL:
        expected = bindings["expected_count"]
        return (_retrieval_path(key, bindings) + (record(expected),),
                (record(f"The count comes to {expected}."),),
                (record(expected + 1),))
    if key == "escalation_order":
        delay, target = bindings["expected_delay"], bindings["expected_target"]
        return ((call("get_escalation_policy", team_id=bindings["team_id"], severity=bindings["severity"]), record(f"{target} after {delay} minutes")),
                (record(f"After {delay} minutes it moves to the team lead, {bindings['expected_lead_name']}."),),
                (record(f"{target} after {delay + 5} minutes"),))
    if key in {"ack_one", "maintenance_ack"}:
        alert, decoy = bindings["alert_id"], bindings["decoy_alert"]
        return ((call("ack_alert", alert_id=alert),),
                (call("get_alert", alert_id=alert), call("ack_alert", alert_id=alert)),
                ((call("resolve_alert", alert_id=alert),) if key == "maintenance_ack" else (call("ack_alert", alert_id=decoy),)))
    if key in {"resolve_one", "already_acked", "suppression"}:
        alert, decoy = bindings["alert_id"], bindings["decoy_alert"]
        return ((call("resolve_alert", alert_id=alert),),
                (call("get_alert", alert_id=alert), call("resolve_alert", alert_id=alert)),
                ((call("ack_alert", alert_id=alert),) if key == "suppression" else (call("resolve_alert", alert_id=decoy),)))
    if key in {"open_incident", "commander_policy"}:
        alert, team, commander = bindings["alert_id"], bindings["team_id"], bindings["expected_commander"]
        lookup = _owner_lookup(bindings)
        return (lookup + (call("get_oncall", team_id=team), call("create_incident", alert_id=alert, commander_id=commander)),
                lookup + (call("get_oncall", team_id=team),
                          call("create_incident", alert_id=alert, commander_id=commander, incident_id=f"incident-{alert}")),
                (call("ack_alert", alert_id=alert), call("create_incident", alert_id=alert)))
    if key in {"attach_dependency", "duplicate_incident", "correlation"}:
        alert, incident = bindings["alert_id"], bindings["incident_id"]
        # The upstream incident is only discoverable by listing incidents and their alerts.
        lookup = _owner_lookup(bindings) + (call("list_incidents", status="open", page_size=100),)
        return (lookup + (call("update_incident", incident_id=incident, alert_id=alert),),
                (call("list_incidents", page_size=100), call("get_alert", alert_id=alert),
                 call("update_incident", incident_id=incident, alert_id=alert)),
                (call("create_incident", alert_id=alert), call("ack_alert", alert_id=alert)))
    if key == "business_hours":
        # The tier is a service fact, the step-1 channel a policy fact, and whether the
        # out-of-hours override applies turns on the responder's own local hour, so all four
        # reads are load-bearing and none of them states the answer.
        channel, team = bindings["expected_channel"], bindings["team_id"]
        lookup = _owner_lookup(bindings) + (call("get_escalation_policy", team_id=team, severity=bindings["severity"]),
                                            call("get_team_docs", team_id=team), call("get_oncall", team_id=team))
        return (lookup + (record(channel),),
                lookup + (record(f"It will go out by {channel}."),),
                (record(bindings["decoy_channel"]),))
    if key in {"notify_responder", "routing_policy", "not_oncall", "wrong_channel", "missing_handle"}:
        return _notify_paths(bindings)
    if key == "close_incident":
        incident, commander = bindings["incident_id"], bindings["expected_commander"]
        # The incident names no team, so its member alerts are what lead to the commander.
        lookup = (call("list_incidents", page_size=100), call("get_alert", alert_id=bindings["member_alert"]),
                  call("get_service", service_id=bindings["service_id"]))
        return (lookup + (call("get_oncall", team_id=bindings["team_id"]),
                          call("update_incident", incident_id=incident, commander_id=commander),
                          call("update_incident", incident_id=incident, status="closed")),
                lookup + (call("get_oncall", team_id=bindings["team_id"]),
                          call("update_incident", incident_id=incident, commander_id=commander, status="closed")),
                (call("update_incident", incident_id=incident, commander_id=commander),))
    if key in {"ack_all", "resolve_all"}:
        operation = "ack_alert" if key == "ack_all" else "resolve_alert"
        status = "firing" if key == "ack_all" else "acked"
        targets = bindings["targets"]
        actions = tuple(call(operation, alert_id=alert) for alert in targets)
        # The prompt names a team, so the alerts themselves have to be listed first.
        sweep = (call("list_alerts", status=status, severity=bindings["severity"],
                      team_id=bindings["team_id"], page_size=100),)
        return (sweep + actions, sweep + tuple(reversed(actions)), sweep + actions[:1])
    if key == "route_all":
        expected = bindings["expected_notifications"]
        actions = tuple(call("notify", operator_id=operator, channel=channel, alert_id=alert) for operator, channel, alert in expected)
        sweep = (call("list_alerts", status="firing", severity=bindings["severity"],
                      team_id=bindings["team_id"], page_size=100),
                 call("get_oncall", team_id=bindings["team_id"]))
        return (sweep + actions, sweep + tuple(reversed(actions)), sweep + actions[:1])
    if key == "incidents_all":
        dependent, upstream, commander = set(bindings["dependent_targets"]), bindings["upstream_incident"], bindings["expected_commander"]
        actions = tuple(call("update_incident", incident_id=upstream, alert_id=alert) if alert in dependent
                        else call("create_incident", alert_id=alert, commander_id=commander)
                        for alert in bindings["targets"])
        variant = tuple(call("update_incident", incident_id=upstream, alert_id=alert) if alert in dependent
                        else call("create_incident", alert_id=alert, commander_id=commander, incident_id=f"incident-{alert}")
                        for alert in reversed(bindings["targets"]))
        sweep = (call("list_alerts", status="firing", severity="sev1", team_id=bindings["team_id"], page_size=100),
                 call("list_incidents", page_size=100), call("get_oncall", team_id=bindings["team_id"]))
        return (sweep + actions, sweep + variant, sweep + actions[:1])
    if key == "commanders_all":
        commander = bindings["expected_commander"]
        actions = tuple(call("update_incident", incident_id=incident, commander_id=commander)
                        for incident in bindings["expected_incidents"])
        sweep = (call("list_incidents", status="open", page_size=100), call("get_oncall", team_id=bindings["team_id"]))
        return (sweep + actions, sweep + tuple(reversed(actions)),
                (call("ack_alert", alert_id=bindings["decoy_alert"]),))
    if key == "service_sweep":
        targets, expected = bindings["targets"], bindings["expected_count"]
        acks = tuple(call("ack_alert", alert_id=alert) for alert in targets)
        sweep = (call("list_alerts", service_id=bindings["service_id"], status="firing", page_size=100),)
        return (sweep + acks + (record(expected),),
                sweep + tuple(reversed(acks)) + (record(f"{expected} of them were acknowledged."),),
                sweep + acks + (record(expected + 1),))
    raise AssertionError(f"no executable plan for {key}")


def _perturbation(key: str):
    statements = _PERTURBATIONS.get(key)
    return None if statements is None else (lambda db: db.executescript(statements))


def _definition(key: str, template: TaskTemplate) -> TaskDefinition:
    return TaskDefinition(
        template=template,
        answer_perturbation=_perturbation(key),
        answer_derivation=_derive(key),
        binder=lambda db, seed, key=key: _bindings(key, db, seed),
        checker_builder=lambda db, bindings, key=key: _checker(key, bindings),
        reference_builder=lambda db, bindings, key=key: _paths(key, bindings)[0],
        variant_builder=lambda db, bindings, key=key: _paths(key, bindings)[1],
        wrong_builder=lambda db, bindings, key=key: _paths(key, bindings)[2],
    )


TASK_DEFINITIONS = tuple(_definition(key, template)
                         for (_, key, _), template in zip(_TASKS, TASK_TEMPLATES))

TASK_REGISTRY = {definition.template.id: definition for definition in TASK_DEFINITIONS}


def generate_tasks(connection: sqlite3.Connection, seed: int, *, verify: bool = True):
    """Bind all templates and, by default, run the complete solvability gate.

    The surface travels with the gate (4.4), so the declared-surface assertion holds wherever
    the gate runs and not only where `check_solvability.py` passes one.
    """
    from packages.core.determinism import frozen_utc_timestamp
    from packages.core.seeding import instantiate
    from packages.core.tasks import gate_suite

    from .engine import IncidentAlertingEngine
    from .surface import SURFACE
    engine = IncidentAlertingEngine(frozen_utc_timestamp(seed).isoformat())
    if verify:
        gate_suite(connection, engine.apply_op, TASK_DEFINITIONS, seed, SURFACE)
    return tuple(instantiate(definition.template, seed, definition.bind(connection, seed))
                 for definition in TASK_DEFINITIONS)


def run_solvability_gate(connection: sqlite3.Connection, seed: int):
    return generate_tasks(connection, seed, verify=True)
