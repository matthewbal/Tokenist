import sqlite3
from typing import Any

from packages.core.engine import BaseEngine
from packages.core.pagination import CursorCodec, InvalidCursor, paginate
from packages.core.validation import declared_schemas
from spec.operations import OperationError, OperationResult

from .surface import SURFACE
from .timeutil import local_hour, parse


def _ok(data: Any = None, mutated: bool = False) -> OperationResult:
    return OperationResult.success(data, mutated=mutated)


def _error(code: str, message: str, field: str | None = None, **details: Any) -> OperationResult:
    """One failure. `field` names the operand at fault, which the off pole renders (1.5b)."""
    return OperationResult.failure(OperationError(code=code, message=message, field=field, details=details))


class IncidentAlertingEngine(BaseEngine):
    def __init__(self, frozen_timestamp: str, checker=None):
        self.now = frozen_timestamp
        self.codec = CursorCodec(f"incident:{frozen_timestamp}".encode(), context="incident-alerting")
        # Composites are handled in every cell; only the interface decides who may call them.
        names = ("list_alerts", "get_alert", "get_service", "get_oncall", "get_schedule", "get_escalation_policy", "get_team_docs", "get_team", "list_incidents", "notify", "ack_alert", "resolve_alert", "create_incident", "update_incident", "record_report", "get_alert_context", "page_oncall", "alert_summary")
        super().__init__({name: getattr(self, f"_{name}") for name in names}, frozen_timestamp, checker,
                         declared_schemas(SURFACE))

    def _one(self, db: sqlite3.Connection, table: str, identity: Any):
        return db.execute(f"SELECT * FROM {table} WHERE id=?", (identity,)).fetchone()

    # A per-team question used to force an N+1 join of `get_service` calls over paginated
    # output, because the surface had no team filter and PagerDuty-class products all do.
    # Difficulty that comes from a missing filter measures recovery from a surface mistake,
    # not the marginal value of the six guidelines.
    _ALERT_FILTERS = {"status": "a.status", "severity": "a.severity",
                      "service_id": "a.service_id", "team_id": "s.team_id"}

    def _list_alerts(self, db, a):
        clauses, values = [], []
        for key, column in self._ALERT_FILTERS.items():
            if a.get(key) is not None:
                clauses.append(f"{column}=?"); values.append(a[key])
        query = {key: a.get(key) for key in self._ALERT_FILTERS}
        rows = [dict(r) for r in db.execute(
            "SELECT a.*,s.team_id FROM alerts a JOIN services s ON s.id=a.service_id"
            + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY a.id", values)]
        try:
            page = paginate(rows, min(max(int(a.get("page_size", 20)), 1), 100), self.codec, cursor=a.get("cursor"), query=query)
        except (InvalidCursor, ValueError):
            return _error("page_cursor_invalid", "The page cursor is invalid for these filters.", "cursor")
        return _ok({"items": page.items, "next_cursor": page.next_cursor, "total_count": page.total_count, "offset": page.offset})

    def _get_alert(self, db, a):
        row = self._one(db, "alerts", a.get("alert_id"))
        return _ok(dict(row)) if row else _error("alert_not_found", "Alert was not found.", "alert_id")

    def _get_service(self, db, a):
        row = self._one(db, "services", a.get("service_id"))
        return _ok(dict(row)) if row else _error("service_not_found", "Service was not found.", "service_id")

    def _get_oncall(self, db, a):
        row = db.execute("SELECT o.* FROM schedules s JOIN operators o ON o.id=s.operator_id WHERE s.team_id=? AND s.start_utc<=? AND s.end_utc>? ORDER BY s.start_utc DESC LIMIT 1", (a.get("team_id"), self.now, self.now)).fetchone()
        return _ok(dict(row)) if row else _error("team_not_found", "No current on-call entry exists for the team.", "team_id")

    def _get_schedule(self, db, a):
        query = {"team_id": a.get("team_id")}
        rows = [dict(r) for r in db.execute("SELECT * FROM schedules WHERE team_id=? ORDER BY start_utc,id", (a.get("team_id"),))]
        try:
            page = paginate(rows, min(max(int(a.get("page_size", 20)), 1), 100), self.codec, cursor=a.get("cursor"), query=query)
        except (InvalidCursor, ValueError):
            return _error("page_cursor_invalid", "The page cursor is invalid for this schedule.", "cursor")
        return _ok({"items": page.items, "next_cursor": page.next_cursor, "total_count": page.total_count, "offset": page.offset})

    def _get_escalation_policy(self, db, a):
        rows = [dict(r) for r in db.execute("SELECT * FROM escalation_policies WHERE team_id=? AND severity=? ORDER BY step_order", (a.get("team_id"), a.get("severity")))]
        return _ok(rows) if rows else _error("policy_not_found", "Escalation policy was not found.", "team_id")

    def _get_team(self, db, a):
        """Team identity and its lead, which escalation targets name but do not resolve."""
        row = self._one(db, "teams", a.get("team_id"))
        return _ok(dict(row)) if row else _error("team_not_found", "Team was not found.", "team_id")

    def _list_incidents(self, db, a):
        """Incidents with the alerts already attached to them.

        Correlation tasks turn on whether an upstream outage is already covered, which
        is a fact about existing incidents; without this the answer is invisible.
        """
        query = {key: a.get(key) for key in ("status", "service_id", "team_id")}
        clauses, values = [], []
        if a.get("status") is not None:
            clauses.append("i.status=?"); values.append(a["status"])
        # Service and team filters, because an incident is looked up by what it affects far
        # more often than by its own status, and every real incident tracker filters that way.
        for key, column in (("service_id", "a.service_id"), ("team_id", "s.team_id")):
            if a.get(key) is not None:
                clauses.append(f"i.id IN (SELECT ia.incident_id FROM incident_alerts ia "
                               f"JOIN alerts a ON a.id=ia.alert_id JOIN services s ON s.id=a.service_id "
                               f"WHERE {column}=?)")
                values.append(a[key])
        rows = []
        for row in db.execute("SELECT i.* FROM incidents i"
                              + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY i.id", values):
            incident = dict(row)
            incident["alert_ids"] = [r[0] for r in db.execute(
                "SELECT alert_id FROM incident_alerts WHERE incident_id=? ORDER BY alert_id", (incident["id"],))]
            rows.append(incident)
        try:
            page = paginate(rows, min(max(int(a.get("page_size", 20)), 1), 100), self.codec, cursor=a.get("cursor"), query=query)
        except (InvalidCursor, ValueError):
            return _error("page_cursor_invalid", "The page cursor is invalid for these filters.", "cursor")
        return _ok({"items": page.items, "next_cursor": page.next_cursor, "total_count": page.total_count, "offset": page.offset})

    def _get_team_docs(self, db, a):
        row = db.execute("SELECT prose FROM team_docs WHERE team_id=?", (a.get("team_id"),)).fetchone()
        return _ok({"prose": row[0]}) if row else _error("team_not_found", "Team was not found.", "team_id")

    def _context(self, db, alert_id):
        return db.execute("SELECT a.*,s.team_id,s.tier,s.depends_on FROM alerts a JOIN services s ON s.id=a.service_id WHERE a.id=?", (alert_id,)).fetchone()

    def _required(self, db, alert, operator):
        channel = db.execute("SELECT channel FROM escalation_policies WHERE team_id=? AND severity=? AND step_order=1", (alert["team_id"], alert["severity"])).fetchone()[0]
        if alert["severity"] == "sev2" and alert["tier"] == 1 and not 9 <= local_hour(self.now, operator["utc_offset_minutes"]) < 17:
            channel = "page"
        return channel

    def _notify(self, db, a):
        alert = self._context(db, a.get("alert_id"))
        operator = self._one(db, "operators", a.get("operator_id"))
        if not alert: return _error("alert_not_found", "Alert was not found.", "alert_id")
        if not operator: return _error("operator_not_found", "Operator was not found.", "operator_id")
        window = db.execute("SELECT end_utc FROM maintenance_windows WHERE service_id=? AND start_utc<=? AND end_utc>?", (alert["service_id"], self.now, self.now)).fetchone()
        if window:
            return _error("maintenance_window_active", "Notifications are suppressed during maintenance.", "alert_id",
                          service_id=alert["service_id"], window_ends_utc=window[0])
        required = self._required(db, alert, operator)
        # `channel` is optional (2.6). Omitted, the product routes through the channel the
        # effective policy requires, which is what a paging tool does for its user rather than
        # making the caller restate a rule the tool already holds. Supplied, it is an explicit
        # override and has to comply, so the policy refusal stays reachable for the templates
        # that turn on it. The decisions left to the coordinator are who, whether, when, and
        # how to group, which are the ones a human actually makes.
        if required == "none" or (a.get("channel") is not None and a.get("channel") != required):
            return _error("channel_not_allowed_for_severity", "The channel does not match the effective severity policy.", "channel",
                          required_channel=required, severity=alert["severity"], service_tier=alert["tier"])
        handle_column = {"slack": "slack", "email": "email", "sms": "phone", "page": "page"}.get(required)
        if not handle_column or not operator[handle_column]:
            # Who can be reached on this channel is the fact a stuck escalation needs, and it
            # is the team lead, the one target the policy's later steps name.
            lead = db.execute("SELECT o.id FROM teams t JOIN operators o ON o.id=t.lead_operator_id WHERE t.id=?", (alert["team_id"],)).fetchone()
            return _error("no_page_handle" if required == "page" else "missing_channel_handle", "Operator has no handle for the required channel.", "operator_id",
                          required_channel=required, operator_id=operator["id"], team_lead_id=lead[0] if lead else None)
        # An acknowledged alert can still be notified about. Refusing made one benign ordering
        # (ack first, then page) permanently forfeit the task, which is not how real pagers
        # behave and turned an engine trap into what looked like a policy failure by the agent.
        # A resolved alert is genuinely over, so that refusal stays.
        if alert["status"] == "resolved":
            return _error("alert_already_resolved", "A resolved alert no longer escalates.", "alert_id", alert_status=alert["status"])
        oncall = self._get_oncall(db, {"team_id": alert["team_id"]})
        lead = db.execute("SELECT lead_operator_id FROM teams WHERE id=?", (alert["team_id"],)).fetchone()[0]
        if operator["id"] == oncall.data["id"]:
            step = 1
        elif operator["id"] == lead:
            step = 2
        else:
            return _error("operator_not_oncall", "Operator is not the target of an eligible escalation step.", "operator_id",
                          actual_oncall=oncall.data["id"], team_id=alert["team_id"], team_lead_id=lead)
        policy = db.execute("SELECT delay_minutes,target FROM escalation_policies WHERE team_id=? AND severity=? AND step_order=?", (alert["team_id"], alert["severity"], step)).fetchone()
        elapsed = int((parse(self.now) - parse(alert["fired_at"])).total_seconds() // 60)
        expected_target = "oncall" if step == 1 else "team_lead"
        if not policy or policy["target"] != expected_target:
            return _error("operator_not_oncall", "Operator does not match the configured escalation target.", "operator_id",
                          actual_oncall=oncall.data["id"], team_id=alert["team_id"], team_lead_id=lead,
                          configured_target=policy["target"] if policy else None, step_order=step)
        if elapsed < policy["delay_minutes"]:
            return _error("escalation_not_yet_eligible", "The selected policy step has not reached its delay.", "operator_id",
                          eligible_after_minutes=policy["delay_minutes"], elapsed_minutes=elapsed,
                          minutes_to_wait=policy["delay_minutes"] - elapsed, step_order=step)
        db.execute("INSERT INTO notifications(operator_id,channel,incident_id,alert_id,sent_at) VALUES(?,?,?,?,?)", (operator["id"], required, a.get("incident_id"), alert["id"], self.now))
        return _ok({"sent": True, "channel": required}, True)

    def _ack_alert(self, db, a):
        row = self._one(db, "alerts", a.get("alert_id"))
        if not row: return _error("alert_not_found", "Alert was not found.", "alert_id")
        if row["status"] == "acked": return _error("already_acked", "Alert is already acknowledged.", "alert_id", alert_status=row["status"])
        if row["status"] == "resolved": return _error("invalid_state_transition", "A resolved alert cannot be acknowledged.", "alert_id", alert_status=row["status"])
        db.execute("UPDATE alerts SET status='acked' WHERE id=?", (row["id"],))
        return _ok({"status": "acked"}, True)

    def _resolve_alert(self, db, a):
        row = self._one(db, "alerts", a.get("alert_id"))
        if not row: return _error("alert_not_found", "Alert was not found.", "alert_id")
        if row["status"] == "resolved": return _error("already_resolved", "Alert is already resolved.", "alert_id", alert_status=row["status"])
        db.execute("UPDATE alerts SET status='resolved' WHERE id=?", (row["id"],))
        return _ok({"status": "resolved"}, True)

    def _create_incident(self, db, a):
        alert = self._context(db, a.get("alert_id"))
        if not alert: return _error("alert_not_found", "Alert was not found.", "alert_id")
        existing = db.execute("SELECT incident_id FROM incident_alerts WHERE alert_id=?", (alert["id"],)).fetchone()
        if existing: return _error("alert_already_attached", "Alert is already attached to an incident.", "alert_id", incident_id=existing[0])
        if alert["depends_on"]:
            upstream = db.execute("SELECT ia.incident_id FROM incident_alerts ia JOIN alerts a ON a.id=ia.alert_id JOIN incidents i ON i.id=ia.incident_id WHERE a.service_id=? AND a.status='firing' AND i.status='open'", (alert["depends_on"],)).fetchone()
            if upstream: return _error("duplicate_incident_for_dependency", "An open incident already covers this alert's dependency.", "alert_id",
                                              dependency_service_id=alert["depends_on"], upstream_incident_id=upstream[0])
        commander = a.get("commander_id")
        if alert["severity"] == "sev1":
            oncall = self._get_oncall(db, {"team_id": alert["team_id"]}).data["id"]
            if not commander: return _error("incident_requires_commander", "A sev1 incident requires the current on-call commander.", "commander_id", severity=alert["severity"], required_commander=oncall)
            if commander != oncall: return _error("operator_not_oncall", "Commander must be current on-call.", "commander_id", actual_oncall=oncall)
        identity = a.get("incident_id") or f"incident-{db.execute('SELECT count(*)+1 FROM incidents').fetchone()[0]}"
        if self._one(db, "incidents", identity): return _error("incident_already_exists", "Incident id already exists.", "incident_id")
        db.execute("INSERT INTO incidents(id,status,commander_id,created_at) VALUES(?,'open',?,?)", (identity, commander, self.now))
        db.execute("INSERT INTO incident_alerts VALUES(?,?)", (identity, alert["id"]))
        return _ok({"incident_id": identity}, True)

    def _update_incident(self, db, a):
        incident = self._one(db, "incidents", a.get("incident_id"))
        if not incident: return _error("incident_not_found", "Incident was not found.", "incident_id")
        if a.get("alert_id"):
            alert = self._context(db, a["alert_id"])
            if not alert: return _error("alert_not_found", "Alert was not found.", "alert_id")
            # Attaching an alert that already sits on another incident moves it. The unique
            # constraint used to make one wrong attachment permanent, so an agent that grouped
            # correlated alerts under the wrong incident had forfeited the task with no way back.
            current = db.execute("SELECT incident_id FROM incident_alerts WHERE alert_id=?", (alert["id"],)).fetchone()
            if current and current[0] == incident["id"]:
                return _error("alert_already_attached", "Alert is already attached to this incident.")
            if current:
                db.execute("UPDATE incident_alerts SET incident_id=? WHERE alert_id=?", (incident["id"], alert["id"]))
            else:
                db.execute("INSERT INTO incident_alerts VALUES(?,?)", (incident["id"], alert["id"]))
        if a.get("commander_id"):
            alert = db.execute("SELECT a.*,s.team_id FROM incident_alerts ia JOIN alerts a ON a.id=ia.alert_id JOIN services s ON s.id=a.service_id WHERE ia.incident_id=? AND a.severity='sev1' LIMIT 1", (incident["id"],)).fetchone()
            if alert and self._get_oncall(db, {"team_id": alert["team_id"]}).data["id"] != a["commander_id"]: return _error("operator_not_oncall", "Commander must be current on-call.", "commander_id")
            db.execute("UPDATE incidents SET commander_id=? WHERE id=?", (a["commander_id"], incident["id"]))
        if a.get("status"):
            if a["status"] not in ("open", "closed"): return _error("invalid_state_transition", "Incident status must be open or closed.", "status")
            if a["status"] == "closed" and not (a.get("commander_id") or incident["commander_id"]) and db.execute("SELECT 1 FROM incident_alerts ia JOIN alerts a ON a.id=ia.alert_id WHERE ia.incident_id=? AND a.severity='sev1'", (incident["id"],)).fetchone(): return _error("incident_requires_commander", "A sev1 incident requires a commander before closing.", "commander_id")
            db.execute("UPDATE incidents SET status=?,closed_at=? WHERE id=?", (a["status"], self.now if a["status"] == "closed" else None, incident["id"]))
        return _ok({"incident_id": incident["id"]}, True)

    def _get_alert_context(self, db, a):
        """An alert with its service, its owning team, and that team's policy for this severity.

        The navigation bundle the independent derivation put first for this suite, modelled on
        PagerDuty's `GET /incidents/{id}?include[]=services,escalation_policies`. It decides
        nothing: the on-call is deliberately absent, because resolving the roster is the decision
        `get_oncall` makes and `page_oncall` inherits, and a bundle that quietly included it would
        hand the routing families their answer under cover of assembly.
        """
        alert = self._context(db, a.get("alert_id"))
        if not alert:
            return _error("alert_not_found", "Alert was not found.", "alert_id")
        service = self._get_service(db, {"service_id": alert["service_id"]})
        team = self._get_team(db, {"team_id": alert["team_id"]})
        policy = self._get_escalation_policy(db, {"team_id": alert["team_id"], "severity": alert["severity"]})
        dependency = self._get_service(db, {"service_id": alert["depends_on"]}) if alert["depends_on"] else None
        attached = db.execute("SELECT incident_id FROM incident_alerts WHERE alert_id=?", (alert["id"],)).fetchone()
        return _ok({"alert": {key: alert[key] for key in alert.keys() if key not in ("team_id", "tier", "depends_on")},
                    "service": service.data if service.ok else None,
                    "dependency_service": dependency.data if dependency and dependency.ok else None,
                    "team": team.data if team.ok else None,
                    "escalation_policy": policy.data if policy.ok else None,
                    "incident_id": attached[0] if attached else None})

    def _page_oncall(self, db, a):
        """Resolve the on-call and the channel the policy requires, then notify through it.

        The two decisions this makes are exactly the ones the base surface charges turns for:
        who is on call at the frozen time, and whether the alert's severity, the service tier,
        and the operator's local hour force a page instead of the step-1 channel. Enforcement
        stays in `notify`, so the same rules refuse the same calls in every cell.
        """
        alert = self._context(db, a.get("alert_id"))
        if not alert:
            return _error("alert_not_found", "Alert was not found.", "alert_id")
        oncall = self._get_oncall(db, {"team_id": a.get("team_id")})
        if not oncall.ok:
            return oncall
        operator = self._one(db, "operators", oncall.data["id"])
        channel = self._required(db, alert, operator)
        return self._notify(db, {"operator_id": operator["id"], "channel": channel,
                                 "alert_id": alert["id"], "incident_id": a.get("incident_id")})

    def _alert_summary(self, db, a):
        """Alert counts by status and by severity, over the whole filtered set.

        `list_alerts` already returns every one of these rows, a page at a time; the counts
        are what an agent computes from them, and computing them here is the aggregation.
        """
        clauses, values = [], []
        for key, column in (("team_id", "s.team_id"), ("service_id", "a.service_id")):
            if a.get(key) is not None:
                clauses.append(f"{column}=?"); values.append(a[key])
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = [dict(r) for r in db.execute(
            "SELECT a.status,a.severity,count(*) n FROM alerts a JOIN services s ON s.id=a.service_id"
            + where + " GROUP BY a.status,a.severity ORDER BY a.status,a.severity", values)]
        by_status: dict[str, int] = {}
        by_severity: dict[str, int] = {}
        for row in rows:
            by_status[row["status"]] = by_status.get(row["status"], 0) + row["n"]
            by_severity[row["severity"]] = by_severity.get(row["severity"], 0) + row["n"]
        return _ok({"team_id": a.get("team_id"), "by_status": by_status, "by_severity": by_severity,
                    "total_count": sum(by_status.values())})

    def _record_report(self, db, a):
        db.execute("INSERT OR REPLACE INTO reports VALUES(?,?)", (a["key"], str(a["value"])))
        return _ok(mutated=True)
