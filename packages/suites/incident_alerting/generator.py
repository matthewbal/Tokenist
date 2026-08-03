import sqlite3

from packages.core.determinism import frozen_utc_timestamp, namespace_rng
from packages.core.faker import english_faker
from packages.core.store import initialize_schema

from .timeutil import iso, local_hour, shift

SCHEMA = """
CREATE TABLE teams(id TEXT PRIMARY KEY, name TEXT NOT NULL, lead_operator_id TEXT);
CREATE TABLE operators(id TEXT PRIMARY KEY, name TEXT NOT NULL, team_id TEXT NOT NULL REFERENCES teams(id), role TEXT NOT NULL, timezone TEXT NOT NULL, utc_offset_minutes INTEGER NOT NULL, slack TEXT, email TEXT, phone TEXT, page TEXT);
CREATE TABLE services(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, team_id TEXT NOT NULL REFERENCES teams(id), tier INTEGER NOT NULL CHECK(tier BETWEEN 1 AND 3), depends_on TEXT REFERENCES services(id));
CREATE TABLE schedules(id INTEGER PRIMARY KEY, team_id TEXT NOT NULL REFERENCES teams(id), operator_id TEXT NOT NULL REFERENCES operators(id), start_utc TEXT NOT NULL, end_utc TEXT NOT NULL);
CREATE TABLE escalation_policies(team_id TEXT NOT NULL REFERENCES teams(id), severity TEXT NOT NULL, step_order INTEGER NOT NULL, delay_minutes INTEGER NOT NULL, channel TEXT NOT NULL, target TEXT NOT NULL, PRIMARY KEY(team_id,severity,step_order));
CREATE TABLE team_docs(team_id TEXT PRIMARY KEY REFERENCES teams(id), prose TEXT NOT NULL);
CREATE TABLE alerts(id TEXT PRIMARY KEY, service_id TEXT NOT NULL REFERENCES services(id), severity TEXT NOT NULL, fired_at TEXT NOT NULL, status TEXT NOT NULL, metric_summary TEXT NOT NULL);
CREATE TABLE incidents(id TEXT PRIMARY KEY, status TEXT NOT NULL, commander_id TEXT REFERENCES operators(id), created_at TEXT NOT NULL, closed_at TEXT);
CREATE TABLE incident_alerts(incident_id TEXT NOT NULL REFERENCES incidents(id), alert_id TEXT UNIQUE NOT NULL REFERENCES alerts(id), PRIMARY KEY(incident_id,alert_id));
CREATE TABLE notifications(id INTEGER PRIMARY KEY AUTOINCREMENT, operator_id TEXT NOT NULL REFERENCES operators(id), channel TEXT NOT NULL, incident_id TEXT REFERENCES incidents(id), alert_id TEXT REFERENCES alerts(id), sent_at TEXT NOT NULL);
CREATE TABLE maintenance_windows(id INTEGER PRIMARY KEY, service_id TEXT NOT NULL REFERENCES services(id), start_utc TEXT NOT NULL, end_utc TEXT NOT NULL);
CREATE TABLE reports(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

TZ = (("America/Los_Angeles", -420), ("America/New_York", -240), ("Europe/London", 60), ("Europe/Berlin", 120), ("Asia/Tokyo", 540))
CHANNEL_OPTIONS = {
    "sev1": ("page", "sms"), "sev2": ("sms", "page", "slack"),
    "sev3": ("slack", "email"), "sev4": ("none",),
}


# Which team and which service carries each planted situation is drawn per seed (2.5). Until
# this rotated, the escalation scenario was always team-1, the tier-1 out-of-hours override was
# always team-2, routing was always team-3, and the upstream outage was always svc-1, so every
# seed re-measured one decision structure with different names on the operators.
ROLES = ("escalation", "override", "routing", "dependency", "upstream", "maintenance")
# Alerts drawn from the background stream to carry the planted situations, rather than appended
# as a recognisable block of `alert-rt-1`-style ids. Seventeen scenario carriers, thirty-eight
# batch carriers, eight commander carriers, and the upstream outage.
CARRIER_COUNT = 64


def generate(connection: sqlite3.Connection, seed: int) -> None:
    rng = namespace_rng(seed, "incident:data")
    fake = english_faker(seed, "incident:people")
    now = frozen_utc_timestamp(seed)
    initialize_schema(connection, SCHEMA, metadata={"suite": "incident_alerting", "generator_version": "2", "frozen_now": iso(now), "seed": str(seed)})
    # Small-org scale rather than fixture scale (5.2). At 37 alerts over 8 services a
    # per-team question fitted inside one page, so pagination was nominal and there was
    # nothing for a filter or a compaction to save.
    team_count = rng.randint(6, 9)
    operator_count = rng.randint(team_count * 5, 70)
    service_count = rng.randint(25, 40)
    for i in range(team_count):
        connection.execute("INSERT INTO teams VALUES(?,?,NULL)", (f"team-{i+1}", f"{fake.unique.color_name()} Operations"))
    teams = [f"team-{i+1}" for i in range(team_count)]
    # The four teams that carry a planted routing situation, drawn per seed.
    role_teams = dict(zip(ROLES[:4], rng.sample(teams, 4)))
    for i in range(operator_count):
        team = teams[i % team_count]
        name = fake.unique.name()
        user = ''.join(c for c in name.lower().replace(' ', '.') if c.isalnum() or c == '.')
        role = "team_lead" if i < team_count else rng.choice(("engineer", "responder", "manager"))
        timezone, offset = rng.choice(TZ)
        connection.execute("INSERT INTO operators VALUES(?,?,?,?,?,?,?,?,?,?)", (f"op-{i+1}", name, team, role, timezone, offset, f"@{user}", f"{user}@example.test", f"+1555{i+1000:07d}", f"pager:{user}"))
    for i, team in enumerate(teams):
        lead = f"op-{i+1}"
        connection.execute("UPDATE teams SET lead_operator_id=? WHERE id=?", (lead, team))
        members = [r[0] for r in connection.execute("SELECT id FROM operators WHERE team_id=? ORDER BY id", (team,))]
        for slot in range(-2, 4):
            start = shift(now, hours=slot * 24 - 12)
            connection.execute("INSERT INTO schedules(team_id,operator_id,start_utc,end_utc) VALUES(?,?,?,?)", (team, members[(slot + 2) % len(members)], iso(start), iso(shift(start, hours=24))))
        if team == role_teams["escalation"]:
            # members[2] is the operator the slot-0 schedule puts on call at the frozen present.
            # The situation is "the on-call cannot be paged and the lead can", so when the roster
            # puts the lead on call the lead moves rather than the situation being lost: operator
            # ids sort as text, so members[2] is the lead on some seeds and not on others.
            oncall = members[2]
            if oncall == lead:
                lead = next(member for member in members if member != oncall)
                connection.execute("UPDATE teams SET lead_operator_id=? WHERE id=?", (lead, team))
            connection.execute("UPDATE operators SET page=NULL WHERE id=?", (oncall,))
        lines = ["Routing policy for this team."]
        for severity, choices in CHANNEL_OPTIONS.items():
            channel = rng.choice(choices)
            delay = rng.choice((5, 10, 15, 20))
            # Two planted routing situations, so every escalation branch stays bindable: the
            # escalation team pages for sev1 while its current on-call has no page handle, and
            # the override team uses sms for sev2 so the tier-1 out-of-hours override is
            # observable. Which teams those are is now the seed's business.
            if (team, severity) == (role_teams["escalation"], "sev1"):
                channel = "page"
            if (team, severity) == (role_teams["override"], "sev2"):
                channel = "sms"
            connection.execute("INSERT INTO escalation_policies VALUES(?,?,?,?,?,?)", (team, severity, 1, 0, channel, "oncall"))
            connection.execute("INSERT INTO escalation_policies VALUES(?,?,?,?,?,?)", (team, severity, 2, delay, channel, "team_lead"))
            lines.append(f"{severity}: step 1 target=oncall channel={channel} delay_minutes=0; step 2 target=team_lead channel={channel} delay_minutes={delay}, eligible only while unacknowledged.")
        lines.append("For tier-1 sev2 alerts outside the recipient's local 09:00-17:00 business hours, use page instead of sms.")
        lines.append("Maintenance suppresses all notification. Dependency alerts join the upstream firing incident. Sev1 commanders must be currently on call.")
        connection.execute("INSERT INTO team_docs VALUES(?,?)", (team, "\n".join(lines)))
    words = ("checkout", "identity", "billing", "catalog", "search", "delivery", "gateway", "ledger", "profile", "events", "media", "session", "audit", "pricing", "workflow")
    for i in range(service_count):
        name = f"{words[i % len(words)]}-{rng.choice(('api','worker','relay'))}-{i+1}"
        connection.execute("INSERT INTO services VALUES(?,?,?,?,NULL)", (f"svc-{i+1}", name, teams[i % team_count], rng.randint(1, 3)))
    services = _role_services(connection, rng, role_teams)
    connection.execute("UPDATE services SET tier=1 WHERE id=?", (services["override"],))
    connection.execute("UPDATE services SET depends_on=? WHERE id=?", (services["upstream"], services["dependency"]))
    # The tier-1 out-of-hours override is only observable when the recipient's own local time is
    # outside business hours, so the override team's current on-call is given such an offset.
    oncall = connection.execute(
        "SELECT operator_id FROM schedules WHERE team_id=? AND start_utc<=? AND end_utc>? ORDER BY start_utc DESC LIMIT 1",
        (role_teams["override"], iso(now), iso(now))).fetchone()[0]
    timezone, offset = next((zone, value) for zone, value in TZ if not 9 <= local_hour(iso(now), value) < 17)
    connection.execute("UPDATE operators SET timezone=?,utc_offset_minutes=? WHERE id=?", (timezone, offset, oncall))
    # Enough of a stream that the fifty-nine carriers the scenarios rewrite stay a minority of it.
    alert_count = rng.randint(240, 340)
    # Severity, status, and raise time are drawn independently of the alert id. When they were
    # functions of it, `list_alerts` (which orders by id) leaked all three: sev1 alerts landed
    # only on every fourth service, every firing alert had a lower id than every resolved one,
    # and the newest alerts were exactly page one, so a question about raise time was answerable
    # without walking. A monitoring stream has no such order.
    for i in range(alert_count):
        service = f"svc-{rng.randint(1, service_count)}"
        severity = rng.choices(("sev1", "sev2", "sev3", "sev4"), (2, 3, 3, 2))[0]
        status = rng.choices(("firing", "acked", "resolved"), (5, 2, 3))[0]
        summary = "Sustained p99 response time above 1800ms for 20 minutes" if i < 3 else rng.choice(("Error rate above threshold", "Queue depth increasing", "Health checks failing"))
        connection.execute("INSERT INTO alerts VALUES(?,?,?,?,?,?)", (
            f"alert-{i+1}", service, severity, iso(shift(now, minutes=-rng.randint(5, 2880))), status, summary))
    connection.execute("INSERT INTO maintenance_windows VALUES(1,?,?,?)",
                       (services["maintenance"], iso(shift(now, hours=-1)), iso(shift(now, hours=1))))
    # 2.5: the situations are written onto alerts drawn from the background stream, so a family
    # binds a different alert id on every seed and nothing downstream can key on a scenario
    # prefix. The plants themselves are unchanged; only their carriers rotate.
    carriers = iter([f"alert-{index}" for index in sorted(rng.sample(range(1, alert_count + 1), CARRIER_COUNT))])
    _plant_scenarios(connection, now, services, carriers)
    _plant_batches(connection, now, services, carriers)
    # The upstream outage the correlation rule is written against: a firing sev1 alert on the
    # service the dependent service depends on, already covered by an open incident.
    upstream_alert = next(carriers)
    connection.execute("UPDATE alerts SET service_id=?,severity='sev1',status='firing',fired_at=? WHERE id=?",
                       (services["upstream"], iso(shift(now, minutes=-150)), upstream_alert))
    connection.execute("INSERT INTO incidents VALUES('incident-1','open',NULL,?,NULL)", (iso(shift(now, minutes=-30)),))
    connection.execute("INSERT INTO incident_alerts VALUES('incident-1',?)", (upstream_alert,))
    connection.commit()
    _assert_policy_recoverable(connection)
    _assert_scenarios_planted(connection, iso(now), services, role_teams)
    _assert_batches_planted(connection, services)


def _role_services(connection: sqlite3.Connection, rng, role_teams: dict[str, str]) -> dict[str, str]:
    """One service per planted role, drawn per seed from the services the role's team owns.

    The four routing roles have to sit on their own team's service, because the situation is a
    property of the team's policy and its on-call. The upstream outage and the maintenance window
    are properties of a service alone, so they are drawn from whatever is left: what matters is
    that they are not the same service as a routing role, or a suppressed window would silence a
    notification family and the two situations would be indistinguishable.
    """
    owned: dict[str, list[str]] = {}
    for identity, team in connection.execute("SELECT id,team_id FROM services ORDER BY id"):
        owned.setdefault(team, []).append(identity)
    services = {role: rng.choice(owned[team]) for role, team in role_teams.items()}
    # A second service on the dependency team, so its uncovered sev1 alerts are a mix of ones that
    # must join the upstream incident and ones that need an incident of their own. Without the
    # mix, `incidents_all` is a loop rather than a batch with partial failure.
    services["dependency_peer"] = rng.choice(
        [identity for identity in owned[role_teams["dependency"]] if identity != services["dependency"]])
    spare = [identity for identity, in connection.execute("SELECT id FROM services ORDER BY id")
             if identity not in services.values()]
    services["upstream"], services["maintenance"] = rng.sample(spare, 2)
    return services


# Narrative situations every seed must contain, so each task template binds to a real
# case rather than to whatever the background alert stream happened to produce. Each row is
# (role, severity, age in minutes, status, summary); which service carries the role, and which
# alert of the background stream carries the row, are both drawn per seed (2.5).
SCENARIO_ALERTS = (
    ("escalation", "sev1", 120, "firing", "Replication lag climbing past the alerting floor"),
    ("escalation", "sev1", 90, "firing", "Checkout error budget exhausted in under an hour"),
    ("escalation", "sev1", 75, "firing", "Write path returning 5xx for a third of requests"),
    ("upstream", "sev2", 18, "acked", "Cache hit rate degraded after the morning deploy"),
    ("escalation", "sev3", 22, "acked", "Background job backlog above the daily average"),
    ("override", "sev2", 30, "firing", "Latency doubled on the tier-1 payment path"),
    ("override", "sev2", 40, "firing", "Retries climbing on the tier-1 payment path"),
    ("override", "sev1", 55, "firing", "Payment capture failing outright"),
    ("dependency", "sev2", 20, "firing", "Downstream timeouts tracking the upstream outage"),
    ("dependency", "sev3", 25, "firing", "Queue depth rising while upstream is unavailable"),
    ("dependency", "sev3", 35, "firing", "Read replica errors mirroring the upstream fault"),
    ("dependency", "sev1", 45, "firing", "Session store unavailable behind the upstream outage"),
    ("routing", "sev3", 12, "firing", "Disk usage above the warning threshold"),
    ("routing", "sev3", 14, "firing", "Connection pool saturated for ten minutes"),
    ("routing", "sev3", 16, "firing", "Slow query rate above the weekly baseline"),
    ("maintenance", "sev3", 15, "firing", "Health checks failing during scheduled maintenance"),
    ("maintenance", "sev3", 45, "firing", "Synthetic probe failing during scheduled maintenance"),
)

# What a carrier looks like once a situation has been written onto it.
_CARRIER = "UPDATE alerts SET service_id=?,severity=?,fired_at=?,status=?,metric_summary=? WHERE id=?"


def _plant_scenarios(connection: sqlite3.Connection, now, services: dict[str, str], carriers) -> None:
    """Write each narrative situation onto an alert drawn from the background stream."""
    for role, severity, age, status, summary in SCENARIO_ALERTS:
        connection.execute(_CARRIER, (services[role], severity, iso(shift(now, minutes=-age)), status,
                                      summary, next(carriers)))


# Batch-partial tasks need batches, and a batch that depends on what the random alert stream
# happened to produce is a batch of one or two on some seeds. These are planted like every
# other scenario: asserted afterwards, and sized so the shape's own definition (several
# independent work items, at least one of which fails) actually holds.
BATCH_PLANTS = (
    ("escalation", "sev3", "acked", 12, "Backlog alarm cleared by the on-call and awaiting closure"),
    ("upstream", "sev3", "firing", 9, "Repeated timeouts on the upstream service"),
    ("override", "sev1", "firing", 6, "Capture pipeline stalled on the tier-1 path"),
    ("routing", "sev3", "firing", 6, "Resource pressure climbing on the routing fleet"),
    # Sev1 alerts on the dependency team's other service: these need incidents of their own while
    # the alerts on the dependent service must join the upstream one, which is the partial failure
    # `incidents_all` is about.
    ("dependency_peer", "sev1", "firing", 5, "Ingest pipeline stalled independently of the upstream fault"),
)
# Open sev1 incidents with no commander, so assigning commanders is a sweep rather than a
# single update mislabelled as one.
COMMANDER_SWEEP = 8


def _plant_batches(connection: sqlite3.Connection, now, services: dict[str, str], carriers) -> None:
    for role, severity, status, count, summary in BATCH_PLANTS:
        for index in range(count):
            connection.execute(_CARRIER, (services[role], severity, iso(shift(now, minutes=-(200 + index * 3))),
                                          status, summary, next(carriers)))
    for index in range(COMMANDER_SWEEP):
        alert = next(carriers)
        connection.execute(_CARRIER, (services["escalation"], "sev1", iso(shift(now, minutes=-(300 + index * 3))),
                                      "firing", "Error budget burn on the primary path", alert))
        connection.execute("INSERT INTO incidents VALUES(?,?,NULL,?,NULL)",
                           (f"incident-cmd-{index + 1}", "open", iso(shift(now, minutes=-(299 + index * 3)))))
        connection.execute("INSERT INTO incident_alerts VALUES(?,?)", (f"incident-cmd-{index + 1}", alert))


def _count(connection: sqlite3.Connection, service: str, severity: str, status: str) -> int:
    return connection.execute("SELECT count(*) FROM alerts WHERE service_id=? AND severity=? AND status=?",
                              (service, severity, status)).fetchone()[0]


def _assert_batches_planted(connection: sqlite3.Connection, services: dict[str, str]) -> None:
    """The batches are asserted by property, because their carriers no longer share a prefix."""
    for role, severity, status, count, _ in BATCH_PLANTS:
        found = _count(connection, services[role], severity, status)
        if found < count:
            raise AssertionError(f"the {role} batch holds {found} {severity} alerts in {status}, not the {count} planted")
    uncommanded = connection.execute(
        "SELECT count(*) FROM incidents i JOIN incident_alerts ia ON ia.incident_id=i.id JOIN alerts a ON a.id=ia.alert_id "
        "WHERE i.status='open' AND i.commander_id IS NULL AND a.severity='sev1' AND a.service_id=?",
        (services["escalation"],)).fetchone()[0]
    if uncommanded < COMMANDER_SWEEP:
        raise AssertionError(f"the commander sweep needs {COMMANDER_SWEEP} open sev1 incidents without a commander, not {uncommanded}")


def _oncall_of(connection: sqlite3.Connection, team: str, now: str):
    return connection.execute(
        "SELECT o.* FROM schedules s JOIN operators o ON o.id=s.operator_id WHERE s.team_id=? "
        "AND s.start_utc<=? AND s.end_utc>? ORDER BY s.start_utc DESC LIMIT 1", (team, now, now)).fetchone()


def _assert_scenarios_planted(connection: sqlite3.Connection, now: str, services: dict[str, str],
                              role_teams: dict[str, str]) -> None:
    """Every planted situation must survive whatever the random stream produced.

    Since 2.5 these are properties of a role rather than of a named team or alert id: the
    assertions say the situation exists, not that it exists at `team-1` or `alert-biz-1`.
    """
    for role, severity, _, status, _ in SCENARIO_ALERTS:
        if not _count(connection, services[role], severity, status):
            raise AssertionError(f"no {severity} alert in {status} on the {role} service")
    escalation = _oncall_of(connection, role_teams["escalation"], now)
    channel = connection.execute("SELECT channel FROM escalation_policies WHERE team_id=? AND severity='sev1' AND step_order=1",
                                 (role_teams["escalation"],)).fetchone()[0]
    if escalation["page"] is not None or channel != "page":
        raise AssertionError("the escalation team must page for sev1 while its on-call lacks a page handle")
    lead_page = connection.execute("SELECT page FROM operators WHERE id=(SELECT lead_operator_id FROM teams WHERE id=?)",
                                   (role_teams["escalation"],)).fetchone()[0]
    if not lead_page:
        raise AssertionError("the escalation team's lead must be reachable by page for the escalation path")
    if 9 <= local_hour(now, _oncall_of(connection, role_teams["override"], now)["utc_offset_minutes"]) < 17:
        raise AssertionError("the override team's on-call must sit outside business hours at the frozen time")
    tier = connection.execute("SELECT tier FROM services WHERE id=?", (services["override"],)).fetchone()[0]
    if tier != 1:
        raise AssertionError("the business-hours scenario needs a tier-1 service")
    if connection.execute("SELECT depends_on FROM services WHERE id=?", (services["dependency"],)).fetchone()[0] != services["upstream"]:
        raise AssertionError("the dependency scenario needs a service depending on the upstream one")
    upstream = connection.execute(
        "SELECT a.service_id,a.severity,a.status FROM incident_alerts ia JOIN alerts a ON a.id=ia.alert_id "
        "JOIN incidents i ON i.id=ia.incident_id WHERE i.status='open' AND a.service_id=?",
        (services["upstream"],)).fetchone()
    if not upstream or tuple(upstream)[1:] != ("sev1", "firing"):
        raise AssertionError("the upstream outage must be a firing sev1 alert covered by an open incident")
    if connection.execute("SELECT count(*) FROM alerts WHERE service_id=? AND status='firing'",
                          (services["maintenance"],)).fetchone()[0] < 2:
        raise AssertionError("the maintenance window needs firing alerts under it")


def _assert_policy_recoverable(connection: sqlite3.Connection) -> None:
    rows = connection.execute("SELECT team_id,severity,step_order,delay_minutes,channel,target FROM escalation_policies ORDER BY team_id,severity,step_order").fetchall()
    expected = connection.execute("SELECT count(*)*8 FROM teams").fetchone()[0]
    if len(rows) != expected:
        raise AssertionError("every team must have two steps for all four severities")
    for team in connection.execute("SELECT id FROM teams"):
        docs = connection.execute("SELECT prose FROM team_docs WHERE team_id=?", team).fetchone()[0]
        for row in connection.execute("SELECT severity,step_order,delay_minutes,channel,target FROM escalation_policies WHERE team_id=?", team):
            fragment = f"target={row[4]} channel={row[3]} delay_minutes={row[2]}"
            if fragment not in docs:
                raise AssertionError(f"structured policy not recoverable from prose: {fragment}")
