import sqlite3

import pytest

from packages.core.determinism import frozen_utc_timestamp
from packages.core.store import canonical_dump
from packages.core.tasks import gate_suite
from packages.suites.incident_alerting import IncidentAlertingEngine, TASK_DEFINITIONS, generate
from packages.suites.incident_alerting.tasks import exact_notifications
from spec.operations import OperationCall
from spec.tasks import TaskShape


def db(seed):
    c = sqlite3.connect(":memory:", isolation_level=None); c.row_factory = sqlite3.Row
    generate(c, seed); return c


@pytest.mark.parametrize("seed", (1, 20))
def test_canonical_determinism_ranges_schedule_and_policy(seed):
    a, b = db(seed), db(seed)
    assert canonical_dump(a) == canonical_dump(b)
    # Small-org scale, so a per-team question spans real pages and a filter earns its keep.
    for table, low, high in (("services",25,40),("teams",6,9),("operators",30,70),("alerts",190,360)):
        assert low <= a.execute(f"select count(*) from {table}").fetchone()[0] <= high
    now = a.execute("select value from tokenist_meta where key='frozen_now'").fetchone()[0]
    assert not a.execute("select id from teams where not exists (select 1 from schedules where team_id=teams.id and start_utc<=? and end_utc>?)", (now,now)).fetchall()
    for team, prose in a.execute("select team_id,prose from team_docs"):
        for sev, step, delay, channel, target in a.execute("select severity,step_order,delay_minutes,channel,target from escalation_policies where team_id=?",(team,)):
            assert f"target={target} channel={channel} delay_minutes={delay}" in prose


@pytest.mark.parametrize("seed", (1, 7))
def test_all_definitions_six_per_shape_and_pass_the_gate(seed):
    source = db(seed); before = canonical_dump(source)
    assert len(TASK_DEFINITIONS) == 30
    assert {s: sum(d.template.shape == s for d in TASK_DEFINITIONS) for s in TaskShape} == {s: 6 for s in TaskShape}
    engine = IncidentAlertingEngine(frozen_utc_timestamp(seed).isoformat())
    assert gate_suite(source, engine.apply_op, TASK_DEFINITIONS, seed) == ()
    assert canonical_dump(source) == before


def test_policy_matrix_offsets_escalation_maintenance_dependency_commander_and_exact_checker():
    c=db(1); e=IncidentAlertingEngine(frozen_utc_timestamp(1).isoformat())
    # Every entity here is found by property rather than by id, because since 2.5 which service
    # carries the maintenance window and which one depends on the outage rotate per seed.
    alert=c.execute("select a.id,s.team_id from alerts a join services s on s.id=a.service_id "
                    "where s.id in (select service_id from maintenance_windows) and a.status='firing' limit 1").fetchone()
    op=e.apply_op(c,OperationCall(operation="get_oncall",arguments={"team_id":alert[1]})).data
    # Maintenance always suppresses before channel validation.
    r=e.apply_op(c,OperationCall(operation="notify",arguments={"alert_id":alert[0],"operator_id":op['id'],"channel":"slack"}))
    assert r.error.code == "maintenance_window_active"
    # Dependency cannot create a duplicate incident; sev1 requires the exact on-call commander.
    dep=c.execute("select a.id from alerts a join services s on s.id=a.service_id "
                  "where s.depends_on is not null and a.status='firing' "
                  "and a.id not in (select alert_id from incident_alerts) limit 1").fetchone()[0]
    assert e.apply_op(c,OperationCall(operation="create_incident",arguments={"alert_id":dep})).error.code == "duplicate_incident_for_dependency"
    sev=c.execute("select a.id,s.team_id from alerts a join services s on s.id=a.service_id "
                  "where a.severity='sev1' and s.depends_on is null "
                  "and a.id not in (select alert_id from incident_alerts) limit 1").fetchone()
    assert e.apply_op(c,OperationCall(operation="create_incident",arguments={"alert_id":sev[0]})).error.code == "incident_requires_commander"
    assert exact_notifications(set())(c)
    bad=e.apply_op(c,OperationCall(operation="list_alerts",arguments={"cursor":"bad"}))
    assert bad.error.code == "page_cursor_invalid"


def test_replay_determinism():
    dumps=[]; events=[]
    for _ in range(2):
        c=db(7); e=IncidentAlertingEngine(frozen_utc_timestamp(7).isoformat())
        for call in (OperationCall(operation="ack_alert",arguments={"alert_id":"alert-2"}), OperationCall(operation="resolve_alert",arguments={"alert_id":"alert-2"})):
            e.apply_op(c,call)
        dumps.append(canonical_dump(c)); events.append([tuple(r) for r in c.execute("select * from tokenist_events order by sequence")])
    assert dumps[0] == dumps[1] and events[0] == events[1]
