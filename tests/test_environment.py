"""Reproducibility guards: the proxy, the model, and the revision.

Each of these existed only as a sentence in a document when Stage 1 ran.  The proxy was
disclosed after the fact, the model alias pinned nothing, and the interface hash was a
hand-maintained file list that missed the files an internal review's defects lived in.
"""

import shutil
import stat
from pathlib import Path

import pytest

from packages.harness.environment import (PROXY_VARIABLES, ProxyConfigured, assert_no_proxy,
                                          child_environment, environment_fingerprint)
from packages.harness.execution import ModelDrift, resolved_model, run_queue
from packages.harness.planning import GuardError, plan, repo_revision, working_tree_changes
from packages.harness.store import CampaignStore


def test_a_configured_proxy_refuses_the_campaign_and_names_the_variables(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:43117")
    monkeypatch.setenv("NODE_EXTRA_CA_CERTS", "/tmp/llmtrim-ca.pem")
    with pytest.raises(ProxyConfigured) as error:
        assert_no_proxy()
    assert "HTTPS_PROXY" in str(error.value) and "NODE_EXTRA_CA_CERTS" in str(error.value)
    with pytest.raises(GuardError):
        plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    # The opt-in exists for a machine that genuinely needs one, and it is never silent.
    assert_no_proxy(trust_proxy=True)
    assert "HTTPS_PROXY" in child_environment(trust_proxy=True)


def test_proxy_variables_are_not_forwarded_into_a_run_by_default(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:43117")
    monkeypatch.setenv("HOME", "/home/tokenist")
    inherited = child_environment(trust_proxy=True)
    assert inherited["HOME"] == "/home/tokenist" and "HTTP_PROXY" in inherited
    monkeypatch.delenv("HTTP_PROXY")
    assert not any(name in child_environment() for name in PROXY_VARIABLES)


def test_the_environment_fingerprint_records_names_without_leaking_values(monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "sk-secret-value")
    fingerprint = environment_fingerprint()
    assert fingerprint["proxy_variables_set"] == [] and fingerprint["trust_proxy"] is False
    assert "sk-secret-value" not in str(fingerprint)
    assert len(fingerprint["allowlist"]["CLAUDE_CODE_OAUTH_TOKEN"]) == 16


def test_the_revision_stamp_is_a_commit_and_says_when_the_tree_adds_to_it():
    revision = repo_revision()
    head, _, extra = revision.partition("-dirty-")
    assert len(head) == 40 and all(character in "0123456789abcdef" for character in head)
    assert bool(extra) == bool(working_tree_changes())


def test_a_data_stage_refuses_a_dirty_tree_and_a_diagnostic_does_not(monkeypatch, justified_snapshot):
    from packages.harness import planning

    monkeypatch.setattr(planning, "working_tree_changes", lambda: ("packages/interface/rendering.py",))
    with pytest.raises(GuardError) as error:
        planning.plan("screen", ["inventory_ops"], max_projected_seconds=10**9, max_runs=10**6,
                      preregistration=justified_snapshot("screen"))
    assert "rendering.py" in str(error.value)
    assert planning.plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)[0]


def test_an_edit_after_planning_stops_the_remaining_queue(tmp_path, monkeypatch):
    """The guarantee the hash exists to give: two pooled cells came from the same code."""
    from packages.harness import execution

    fake = tmp_path / "claude"
    fake.write_text('#!/usr/bin/python3\nimport json\nprint(json.dumps({"type":"result","num_turns":1,'
                    '"usage":{"input_tokens":1,"output_tokens":1}}))\n')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store = CampaignStore(tmp_path / "campaign.sqlite")
    specs, _ = plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store.enqueue(specs[:1])
    monkeypatch.setattr(execution, "interface_hash", lambda suite: "a-different-revision")
    run_queue(store, claude=str(fake), timeout=120)
    row = store.db.execute("SELECT status,last_error FROM runs").fetchone()
    assert row["status"] == "failed" and "code hash changed" in row["last_error"]


def test_a_data_stage_needs_a_committed_preregistration_that_matches_this_code(tmp_path):
    import json

    from typer.testing import CliRunner

    from packages.analysis.design_matrix import PreregistrationError, preregistration_snapshot, verify_preregistration
    from packages.harness.__main__ import app

    snapshot = preregistration_snapshot()
    with pytest.raises(PreregistrationError, match="power section is incomplete"):
        verify_preregistration(snapshot)
    verify_preregistration(snapshot, require_power=False)
    with pytest.raises(PreregistrationError, match="design matrix hash"):
        verify_preregistration(dict(snapshot, design_hash="0" * 64), require_power=False)
    with pytest.raises(PreregistrationError, match="omits endpoints"):
        verify_preregistration(dict(snapshot, endpoints=[]), require_power=False)
    path = tmp_path / "prereg.json"
    path.write_text(json.dumps(snapshot))
    result = CliRunner().invoke(app, ["plan", "screen", "--campaign", str(tmp_path / "c.sqlite"), "--no-resolve"])
    assert result.exit_code == 2 and "needs --preregistration" in (result.output + str(result.exception))


def test_every_preregistered_endpoint_is_reported_or_recorded_as_omitted():
    """The probe and the success@budget curves vanished from Stage 1's conclusions."""
    from packages.analysis.design_matrix import endpoint_coverage, preregistration_snapshot

    snapshot = preregistration_snapshot()
    coverage = endpoint_coverage(snapshot, {"effects": {"pooled": {}}, "knowledge_probe": []})
    names = {item["endpoint"] for item in coverage}
    assert names == {item["name"] for item in snapshot["endpoints"]}
    probe = next(item for item in coverage if item["endpoint"] == "knowledge_probe")
    assert not probe["reported"] and probe["omission_reason"]


def test_the_test_suite_cannot_reach_the_real_claude_binary(tmp_path):
    """No test may spend a subscription turn, whatever it forgets to pass.

    Every harness test hands `--claude` a stub it wrote, but the argument defaults to the
    bare name `claude`, so a single omission would resolve the developer's own install and
    run 361 real sessions.  conftest prepends a refusing shim of that name to PATH; this
    asserts the shim is what a bare resolution finds, and that a run defaulting to it fails
    rather than talking to Anthropic.
    """
    assert Path(shutil.which("claude")).read_text().startswith("#!/usr/bin/env python3")
    store = CampaignStore(tmp_path / "campaign.sqlite")
    specs, _ = plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store.enqueue(specs[:1])
    run_queue(store, timeout=120)
    status, error = store.db.execute("SELECT status, last_error FROM runs").fetchone()
    assert status != "finished" and "reached this shim" in (error or "")


def test_a_run_records_which_model_answered_and_refuses_a_different_one(tmp_path):
    init = ('{"type":"system","subtype":"init","tools":["Bash"],"model":"claude-haiku-4-5-20251001"}')
    assert resolved_model(init) == "claude-haiku-4-5-20251001"
    fake = tmp_path / "claude"
    fake.write_text(f'''#!/usr/bin/python3
import json
print({init!r})
print(json.dumps({{"type":"result","num_turns":1,"usage":{{"input_tokens":1,"output_tokens":1}}}}))
''')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    store = CampaignStore(tmp_path / "campaign.sqlite")
    specs, _ = plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store.enqueue([spec for spec in specs if spec["transport"] == "cli"][:2])
    store.db.execute("INSERT OR REPLACE INTO meta VALUES('expected_resolved_model','claude-haiku-4-5-20251001')")
    run_queue(store, claude=str(fake), timeout=120)
    assert {row[0] for row in store.db.execute("SELECT resolved_model FROM runs")} == {"claude-haiku-4-5-20251001"}
    # A rollover mid-campaign has to stop the campaign, not silently change what it measured.
    store.db.execute("INSERT OR REPLACE INTO meta VALUES('expected_resolved_model','claude-haiku-9')")
    store.db.execute("UPDATE runs SET status='queued',finished_at=NULL")
    with pytest.raises(ModelDrift):
        run_queue(store, claude=str(fake), timeout=120)
