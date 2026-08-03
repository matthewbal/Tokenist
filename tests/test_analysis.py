import json
import sqlite3

import pytest

from packages.analysis.design_matrix import (EstimandError, PreregistrationError, alias_structure, design_hash,
                                             design_rows, preregistration_snapshot, scope_sentence,
                                             verify_preregistration)
from packages.analysis.diagnostics import probe_brier
from packages.analysis.io import load_campaign
from packages.analysis.models import restricted_mean_cost, success_at_budget
from packages.analysis.report import export_report
from packages.analysis.simulate import null_false_positive_rate, simulation_gate, synthetic_campaign
from packages.harness.planning import plan
from packages.harness.store import CampaignStore

def test_resolution_iv_and_snapshot_stable():
    rows=design_rows(); assert len(rows)==16 and len({r["cell_id"] for r in rows})==16
    for f in range(1,7): assert sum(r[f"F{f}"] for r in rows)==0
    for a in range(1,7):
        for b in range(a+1,7): assert sum(r[f"F{a}"]*r[f"F{b}"] for r in rows)==0
    assert len(design_hash())==64 and preregistration_snapshot()["resolution"]==4
    assert all(all(alias.count(":")>=2 for alias in v) for v in alias_structure().values())

def test_snapshot_inherits_the_estimand_scope_verbatim(tmp_path):
    """0.1: the snapshot quotes the estimand page, and a snapshot that stops matching is refused."""
    snapshot=preregistration_snapshot()
    assert snapshot["scope"]==scope_sentence() and "Haiku" in snapshot["scope"]
    assert snapshot["claim_templates"] and all(len(t)>40 for t in snapshot["claim_templates"])
    verify_preregistration(snapshot,require_power=False)
    with pytest.raises(PreregistrationError):
        verify_preregistration({**snapshot,"scope":"AXI guidelines help agents"},require_power=False)
    page=tmp_path/"estimand.md"; page.write_text("# no scope here\n")
    with pytest.raises(EstimandError): scope_sentence(page)

def test_simulation_recovers_injected_effect_with_covering_interval():
    # Sized down from the gate's own defaults (60 model fits and 300 primary campaigns per
    # scenario) because this test runs twice for the determinism check. The full-size run is
    # what `python -m packages.analysis simulate` does; the calibration criterion itself is
    # asserted at its own campaign counts in `test_cost_and_simulation.py`.
    gate=simulation_gate(campaigns=8,primary_campaigns=80)
    assert gate["effect_recovered"] and gate["heterogeneity_recovered"]
    low,high=gate["effect_ci95"]; assert low <= .24 <= high
    assert gate["planted_wins_caught"], gate["planted_templates"]
    assert simulation_gate(campaigns=8,primary_campaigns=80)==gate

def test_null_false_positive_rate_sits_near_alpha():
    """Pre-registered tolerance, not an interval so wide that any pipeline passes.

    300 null campaigns give a binomial standard error near 0.013 on the family-wise rate
    and 0.005 on the per-test rate, so these bounds are roughly two to four standard
    errors around alpha and a degenerate pipeline reporting nothing fails the lower bound.
    """
    result=null_false_positive_rate(300)
    assert result["familywise_rate"] <= .10
    assert .030 <= result["per_test_rate"] <= .080
    # The screen stage fits the same model on a quarter of the data, and its rate is not held
    # to alpha: measured across three independent streams it ran 0.04, 0.055, and 0.09, which
    # is the anti-conservatism that demoted this model to supporting (D2). What the band still
    # catches is a pipeline that has stopped testing at all, or one that rejects constantly.
    # The estimator the screen's claims rest on is the paired primary, and its calibration is
    # asserted in `test_cost_and_simulation.py` under the clustered scenarios (C1, C2).
    screen=null_false_positive_rate(150,stage="screen")
    assert .020 <= screen["per_test_rate"] <= .120
    assert null_false_positive_rate(20)==null_false_positive_rate(20)

def test_censoring_budget_probe_and_exports(tmp_path):
    runs=[{"success":True,"first_pass_tokens":10},{"success":False,"first_pass_tokens":None},{"success":True,"first_pass_tokens":30}]
    assert restricted_mean_cost(runs,20)=={"tau":20,"restricted_mean":50/3,"n":3,"censored":2}
    assert success_at_budget(runs,[10,20,30])[-1]["success_rate"]==2/3
    scores=probe_brier([{"suite":"s","condition":"all-on","kind":"relevant","truth":1,"probability_true":.8},{"suite":"s","condition":"all-on","kind":"relevant","truth":0,"parse_success":False}])
    assert scores[0]["mean_brier"]==(.8-1)**2 and scores[0]["completion_rate"]==.5
    campaign={"runs":synthetic_campaign(3,2),"events":[],"knowledge_probes":[]}
    export_report(campaign,tmp_path,tau=3_000,backend="fixed")
    assert (tmp_path/"report.html").read_text().startswith("<!doctype html>")
    assert len(json.loads((tmp_path/"effect_estimates.json").read_text())["pooled"]["success"])==6

def test_defensive_sqlite_loading(tmp_path):
    p=tmp_path/"campaign.sqlite"; db=sqlite3.connect(p)
    db.executescript("create table runs(run_id text, status text, stage text, interface_hash text); create table usage(run_id text, first_pass_tokens int); create table events(run_id text, record text);")
    db.execute("insert into runs values('r','finished','screen','h')"); db.execute("insert into usage values('r',42)"); db.execute("insert into events values('r',?)",(json.dumps({"sequence":1}),)); db.commit(); db.close()
    loaded=load_campaign(p); assert loaded["runs"][0]["first_pass_tokens"]==42 and loaded["events"][0]["sequence"]==1

def test_real_harness_factor_mapping_is_not_alphabetical(tmp_path, clean_tree, justified_snapshot):
    specs,_=plan("factorial",["inventory_ops"],max_projected_seconds=10**9,
                 preregistration=justified_snapshot("factorial"))
    store=CampaignStore(tmp_path/"real.sqlite"); store.enqueue(specs[:1]); store.close()
    row=load_campaign(tmp_path/"real.sqlite")["runs"][0]
    expected=specs[0]["factors"]
    names=("compaction","aggregation","summaries","actionable_errors","hints","progressive_disclosure")
    assert [row[f"F{i}"] for i in range(1,7)] == [1 if expected[name] else -1 for name in names]
