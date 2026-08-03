from spec.operations import OperationError
from spec.surface import ErrorSpec, HelpNode, HintRule, OperationSpec, SuiteSurface, SummaryRule, scoped_taxonomy


def _schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


S = {"type": "string"}
# The engine clamps a page size into this range rather than refusing one outside it, and the
# declaration now says so, as the other two suites' do (2.4). A declared range the engine does
# not honour is a fact the agent is charged for reading and cannot use.
PAGE_SIZE = {"type": "integer", "minimum": 1, "maximum": 100}
# F3 rolls a paginated read up to what is still unseen, which is what decides whether to
# keep paging; a count of the rows already on screen decides nothing.
UNSEEN = SummaryRule(path="items", aggregation="remaining", label="not yet returned")

# A line per operand, the attested bulk of a real tool declaration and what F6's off pole is now
# made of instead of an up-front error catalogue (1.5c). Held to 1.1's content rule, because this
# text is cell-varying and therefore a treatment: schema and engine mechanics only, no seeded
# policy. Nothing here states which channel a severity requires, who qualifies as commander, or
# when an override applies; those live in the escalation policies and team docs every cell reads.
_OPERAND_DOCS = {
    "alert_id": "Id of the alert, as returned by an alert listing.",
    "service_id": "Id of the service, as named by an alert.",
    "team_id": "Id of the owning team, as named by a service.",
    "operator_id": "Id of the operator to act on, as returned by a rotation or a team.",
    "commander_id": "Id of the operator to record as incident commander.",
    "incident_id": "Id of the incident. Supply an existing one to reference it; on creation, omit it to have one assigned.",
    "severity": "Severity band, which is a property of the alert rather than a choice.",
    "status": "Status to filter on. Omit to match every status.",
    "channel": "The delivery channel to notify through. Omit it and the effective policy's own channel is used; supply it and it must match what that policy permits.",
    "page_size": "Rows per page. Values outside the declared range are clamped into it.",
    "cursor": "Opaque continuation token from the previous page's next_cursor. Valid only for the same filters; omit for the first page.",
    "key": "The report key the question names. Use it verbatim.",
    "value": "The answer itself: a number for a count, an identifier for a lookup, a verdict for a judgement.",
}
_OPERAND_OVERRIDES = {
    ("update_incident", "alert_id"): "Alert to attach to this incident. An alert attached elsewhere is moved.",
    ("update_incident", "status"): "Incident status to set.",
    ("get_escalation_policy", "severity"): "The severity band whose policy steps to return.",
    ("page_oncall", "team_id"): "Team whose current on-call operator to resolve and notify.",
    ("alert_summary", "team_id"): "Restrict the counts to one team's alerts. Omit to count every team's.",
    ("alert_summary", "service_id"): "Restrict the counts to one service's alerts. Omit to count every service's.",
    ("list_incidents", "service_id"): "Restrict to incidents with an alert on this service.",
    ("list_incidents", "team_id"): "Restrict to incidents with an alert owned by this team.",
    ("notify", "incident_id"): "Incident to record the notification against, if it belongs to one.",
    ("page_oncall", "incident_id"): "Incident to record the notification against, if it belongs to one.",
}


def _operand_docs(name, schema):
    return tuple((operand, _OPERAND_OVERRIDES.get((name, operand)) or _OPERAND_DOCS[operand])
                 for operand in schema.get("properties", {}))


OPS = (
    OperationSpec(name="list_alerts", description="List alerts filtered by status, severity, service, or owning team.", input_schema=_schema({"status": S, "severity": S, "service_id": S, "team_id": S, "page_size": PAGE_SIZE, "cursor": S}), output_schema={"type": "object"}, errors=("page_cursor_invalid",), summary_rules=(UNSEEN, SummaryRule(path="items.status", aggregation="tally", label="status counts on this page", scope="page")), hint_rules=(HintRule(result_code="ok", suggested_operation="list_alerts", text="More rows match than this page carries. Page on with the cursor before concluding.", when_path="next_cursor"),)),
    OperationSpec(name="get_alert", description="Get complete alert context.", input_schema=_schema({"alert_id": S}, ("alert_id",)), errors=("alert_not_found",)),
    OperationSpec(name="get_service", description="Get service ownership, tier, and dependency.", input_schema=_schema({"service_id": S}, ("service_id",)), errors=("service_not_found",)),
    OperationSpec(name="get_oncall", description="Get the operator on call at frozen suite time.", input_schema=_schema({"team_id": S}, ("team_id",)), errors=("team_not_found",), hint_rules=(HintRule(result_code="ok", suggested_operation="notify", text="Notify this operator through the channel the escalation policy requires for this severity. Teams document overrides in their runbook.", when_path="id"),)),
    OperationSpec(name="get_schedule", description="Get paginated team rotation entries.", input_schema=_schema({"team_id": S, "page_size": PAGE_SIZE, "cursor": S}, ("team_id",)), errors=("page_cursor_invalid",), summary_rules=(UNSEEN,), hint_rules=(HintRule(result_code="ok", suggested_operation="get_schedule", text="More rotation entries exist than this page carries. Page on with the cursor.", when_path="next_cursor"),)),
    OperationSpec(name="get_escalation_policy", description="Get ordered structured policy steps.", input_schema=_schema({"team_id": S, "severity": S}, ("team_id", "severity")), errors=("policy_not_found",), hint_rules=(HintRule(result_code="ok", suggested_operation="get_oncall", text="Step 1 targets the current on-call. A later step is only eligible once its delay has elapsed since the alert fired."),)),
    OperationSpec(name="get_team_docs", description="Read the team's routing runbook.", input_schema=_schema({"team_id": S}, ("team_id",)), errors=("team_not_found",)),
    OperationSpec(name="get_team", description="Get a team's name and its lead operator.", input_schema=_schema({"team_id": S}, ("team_id",)), errors=("team_not_found",)),
    OperationSpec(name="list_incidents", description="List incidents with their attached alerts, filtered by status, affected service, or owning team.", input_schema=_schema({"status": S, "service_id": S, "team_id": S, "page_size": PAGE_SIZE, "cursor": S}), output_schema={"type": "object"}, errors=("page_cursor_invalid",), summary_rules=(UNSEEN, SummaryRule(path="items.status", aggregation="tally", label="status counts on this page", scope="page")), hint_rules=(HintRule(result_code="ok", suggested_operation="list_alerts", text="More rows match than this page carries. Page on with the cursor before concluding.", when_path="next_cursor"),)),
    OperationSpec(name="notify", description="Notify an operator through the channel the effective policy requires, or through an explicit channel if one is given and it complies.", input_schema=_schema({"operator_id": S, "channel": S, "alert_id": S, "incident_id": S}, ("operator_id", "alert_id")), mutating=True, errors=("alert_not_found", "operator_not_found", "maintenance_window_active", "channel_not_allowed_for_severity", "no_page_handle", "missing_channel_handle", "alert_already_resolved", "operator_not_oncall", "escalation_not_yet_eligible"), summary_rules=(SummaryRule(path="channel", aggregation="value", label="channel used"),), hint_rules=(HintRule(result_code="operator_not_oncall", suggested_operation="get_oncall", text="Retrieve the current on-call operator."),)),
    OperationSpec(name="ack_alert", description="Acknowledge a firing alert.", input_schema=_schema({"alert_id": S}, ("alert_id",)), mutating=True, errors=("alert_not_found", "already_acked", "invalid_state_transition")),
    OperationSpec(name="resolve_alert", description="Resolve an active alert.", input_schema=_schema({"alert_id": S}, ("alert_id",)), mutating=True, errors=("alert_not_found", "already_resolved")),
    OperationSpec(name="create_incident", description="Create an incident and atomically attach its initial alert.", input_schema=_schema({"incident_id": S, "alert_id": S, "commander_id": S}, ("alert_id",)), mutating=True, errors=("alert_not_found", "alert_already_attached", "duplicate_incident_for_dependency", "incident_requires_commander", "operator_not_oncall", "incident_already_exists")),
    OperationSpec(name="update_incident", description="Attach an alert, assign commander, or change incident status.", input_schema=_schema({"incident_id": S, "alert_id": S, "commander_id": S, "status": S}, ("incident_id",)), mutating=True, errors=("incident_not_found", "alert_not_found", "alert_already_attached", "operator_not_oncall", "incident_requires_commander", "invalid_state_transition")),
    # The answer channel, identical in all three suites (2.4): the same operands, the same value
    # types, and the same one error, so a task's answer is filed the same way whichever suite
    # asks for it and no suite's report key is a different instrument from another's.
    OperationSpec(name="record_report", description="Record a retrieval answer for deterministic checking.", input_schema=_schema({"key": S, "value": {"type": ["string", "integer", "number"]}}, ("key", "value")), mutating=True),
)

# F2's on condition: engine operations present in every cell, exposed only when aggregation is
# on. The set is derived from the workflow specification in `docs/suites/composite-provenance.md`,
# written from public product knowledge without sight of this benchmark's tasks. All three are
# attested there: a navigation bundle (PagerDuty's incident include parameters), a decision
# endpoint (PagerDuty's Events API v2 enqueue, which picks the target and the channel itself), and
# a page-walk counter (the `total` convention every surveyed product ships).
COMPOSITES = (
    OperationSpec(name="get_alert_context", description="Get an alert with its service, that service's dependency, the owning team and its lead, the escalation policy for this alert's severity, and the incident it already belongs to, in one call.", input_schema=_schema({"alert_id": S}, ("alert_id",)), errors=("alert_not_found",), hint_rules=(HintRule(result_code="ok", suggested_operation="get_oncall", text="The policy's step targets are named here but not resolved. Retrieve the operator each target refers to before notifying.", when_path="escalation_policy"),), composite_role="navigation"),
    OperationSpec(name="page_oncall", description="Notify a team's current on-call operator about an alert through the channel the effective policy requires, resolving both.", input_schema=_schema({"team_id": S, "alert_id": S, "incident_id": S}, ("team_id", "alert_id")), mutating=True, errors=("alert_not_found", "team_not_found", "maintenance_window_active", "channel_not_allowed_for_severity", "no_page_handle", "missing_channel_handle", "alert_already_resolved", "operator_not_oncall", "escalation_not_yet_eligible"), summary_rules=(SummaryRule(path="channel", aggregation="value", label="channel used"),), composite_role="decision"),
    # It counts rows and filters are optional, so there is no id it can fail to resolve: the
    # `team_not_found` it used to declare was a code this operation cannot return.
    OperationSpec(name="alert_summary", description="Count a team's alerts by status and by severity in one call, over every page.", input_schema=_schema({"team_id": S, "service_id": S}), summary_rules=(SummaryRule(path="total_count", aggregation="value", label="alerts counted"),), composite_role="aggregation"),
)

# F5's on condition: one rule per error code the suite can produce, so a hint fires wherever
# an agent is stuck rather than on the single code the first draft covered. Each is a fixed
# next step for a fixed code.
#
# 1.1 rewrote eight of these. They named the channel the policy requires, the fallback target
# that has a page handle, the commander rule, and the dependency-grouping rule, all of which are
# seeded policy content the policy-inference and error-recovery shapes exist to make an agent
# find. What replaces them points at the operation or document that holds the rule.
_ERROR_HINTS = {
    "channel_not_allowed_for_severity": ("get_escalation_policy", "The required channel comes from the team's escalation policy for this severity, and teams document overrides in their runbook. Read both before retrying."),
    "operator_not_oncall": ("get_oncall", "Retrieve the operator on call for the owning team and notify that operator."),
    "escalation_not_yet_eligible": ("get_escalation_policy", "That escalation step is not yet eligible. Re-read the escalation policy's step order and delays."),
    "no_page_handle": ("get_escalation_policy", "This operator has no page handle. The escalation policy names the other targets who can be reached."),
    "missing_channel_handle": ("get_escalation_policy", "This operator has no page handle. The escalation policy names the other targets who can be reached."),
    "maintenance_window_active": ("get_team_docs", "Notifications to this service are currently suppressed. The team docs cover maintenance-window handling; read them before retrying."),
    "incident_requires_commander": ("get_team_docs", "This incident needs a valid commander. The team docs state who qualifies at each severity."),
    "duplicate_incident_for_dependency": ("list_incidents", "An open incident already covers this alert's dependency. List the open incidents for the affected services before creating another."),
    "alert_already_attached": ("update_incident", "The alert already belongs to an incident. Move it with update_incident if it belongs elsewhere."),
    "alert_already_resolved": ("list_alerts", "A resolved alert no longer escalates. Work the firing ones."),
    "already_resolved": ("list_alerts", "The alert is already resolved. Work the firing ones."),
    "invalid_state_transition": ("get_alert", "Read the alert's current status before transitioning it."),
    "already_acked": ("get_alert", "The alert is already acknowledged. Continue with notification or incident work."),
    "page_cursor_invalid": ("list_alerts", "Restart pagination without a cursor, keeping the same filters."),
    "alert_not_found": ("list_alerts", "List alerts and use an id the listing returned."),
    "team_not_found": ("get_team", "Use a team id an alert's service names."),
    "service_not_found": ("get_alert", "Use the service id the alert names."),
    "operator_not_found": ("get_oncall", "Use an operator id the schedule or the team returns."),
    "policy_not_found": ("get_escalation_policy", "Use the owning team and the alert's own severity."),
    "incident_not_found": ("list_incidents", "List incidents and use an id the listing returned."),
    "incident_already_exists": ("list_incidents", "That incident id is taken. Attach to it or choose another id."),
    "invalid_argument": ("list_alerts", "Check the operand names and types this operation declares, then retry."),
}
def _declared(operation):
    """Add the code any operation can return, then attach a hint rule for every declared code.

    `invalid_argument` is declared on every operation rather than on the handful that raise it
    from their own body, because the engine boundary validates every call against its schema
    and can produce it anywhere.  Declaring it is what makes its hint fire.
    """
    codes = tuple(dict.fromkeys((*operation.errors, "invalid_argument")))
    declared = tuple(HintRule(result_code=code, suggested_operation=_ERROR_HINTS[code][0], text=_ERROR_HINTS[code][1])
                     for code in codes if code in _ERROR_HINTS)
    existing = tuple(rule for rule in operation.hint_rules if rule.result_code not in {r.result_code for r in declared})
    return operation.model_copy(update={"errors": codes, "hint_rules": declared + existing,
                                        "operand_docs": _operand_docs(operation.name, operation.input_schema)})


OPS = tuple(_declared(operation) for operation in OPS)
COMPOSITES = tuple(_declared(operation) for operation in COMPOSITES)

# F4's on pole for this suite: the precondition the call violated, the enumerated values where
# the operand has a closed set, and an alternative *operation*. Before 2.4 this table held ten of
# the suite's twenty-two codes, so more than half of every failure an agent actually hit rendered
# nothing beyond its message in the F4-on cell, and the `message` column was a second copy of the
# precondition. Nothing here names the resolution: which operator is on call, which channel the
# policy requires, and which incident the alert belongs under are the deciding answers of the
# routing, policy-inference, and correlation families (1.2).
ERRORS = scoped_taxonomy(tuple(
    ErrorSpec(error=OperationError(code=code, message=message, precondition=precondition,
                                   valid_values=valid_values, alternatives=alternatives))
    for code, message, precondition, valid_values, alternatives in (
        ("alert_not_found", "The alert does not exist.", "Use an alert id a listing returned.", (), ()),
        ("service_not_found", "The service does not exist.", "Use the service id an alert names.", (), ()),
        ("team_not_found", "The team does not exist, or has no rotation entry covering the current time.", "Use a team id a service names.", (), ()),
        ("operator_not_found", "The operator does not exist.", "Use an operator id a schedule or a team returns.", (), ()),
        ("policy_not_found", "No escalation policy exists for that team at that severity.", "Use the owning team and the alert's own severity.", ("sev1", "sev2", "sev3", "sev4"), ()),
        ("incident_not_found", "The incident does not exist.", "Use an incident id a listing returned.", (), ()),
        ("page_cursor_invalid", "The cursor is malformed or belongs to another query.", "Reuse a cursor only with its original filters.", (), ()),
        ("channel_not_allowed_for_severity", "The channel does not match the effective severity policy.", "The channel must be the one effective policy requires.", ("slack", "email", "sms", "page"), ("get_escalation_policy",)),
        ("operator_not_oncall", "The operator is not the target of an eligible escalation step.", "The operator must be the eligible step's configured target.", (), ()),
        ("escalation_not_yet_eligible", "The selected escalation step has not reached its delay.", "The step's delay must have elapsed since the alert fired.", (), ()),
        ("no_page_handle", "The operator has no page handle.", "The target must be reachable on the required channel.", (), ("get_escalation_policy",)),
        ("missing_channel_handle", "The operator has no handle for the required channel.", "The target must be reachable on the required channel.", (), ("get_escalation_policy",)),
        ("maintenance_window_active", "An active maintenance window suppresses notifications for this service.", "The affected service must not be in a maintenance window.", (), ()),
        ("incident_requires_commander", "The incident has no commander and its severity requires one.", "A sev1 incident must carry a commander.", (), ()),
        ("duplicate_incident_for_dependency", "An open incident already covers this alert's dependency.", "No open incident may already cover the dependency.", (), ("list_incidents",)),
        ("alert_already_attached", "The alert already belongs to an incident.", "An alert belongs to at most one incident.", (), ("update_incident",)),
        ("alert_already_resolved", "A resolved alert no longer escalates.", "The alert must not be resolved.", (), ()),
        ("already_resolved", "The alert is already resolved.", "The alert must be active.", (), ()),
        ("already_acked", "The alert is already acknowledged.", "The alert must be firing.", (), ()),
        ("invalid_state_transition", "The requested state change is not reachable from the current state.", "The transition must be one the current state admits.", (), ()),
        ("incident_already_exists", "That incident id is already taken.", "Incident ids must be unique.", (), ("update_incident",)),
        ("invalid_argument", "An operand is undeclared, missing, or of the wrong type.", "Use only the operands the operation declares, each with its declared type.", (), ()),
    )), OPS, COMPOSITES)

SURFACE = SuiteSurface(
    suite_id="incident_alerting", version="1", description="Deterministic incident routing and response operations.", operations=OPS,
    error_taxonomy=ERRORS,
    composites=COMPOSITES,
    help_tree=(HelpNode(name="alerts", summary="Discover alert and service context."), HelpNode(name="routing", summary="Retrieve schedules, policy, and team docs."), HelpNode(name="response", summary="Notify, transition alerts, and manage incidents.")),
)
