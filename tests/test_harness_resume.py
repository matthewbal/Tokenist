"""A killed executor must keep every finished run and redo only what was in flight.

Campaigns are long enough that they will be interrupted: an exhausted usage window, a
closed laptop, a Ctrl-C. This exercises the real path, a killed `harness run`
subprocess, rather than trusting the queue's bookkeeping by inspection.
"""

import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from packages.harness.planning import plan
from packages.harness.store import CampaignStore

REPO = Path(__file__).resolve().parents[1]
SLOW_CLAUDE = '''#!/usr/bin/env python3
import json, time
time.sleep(2)
print(json.dumps({"type":"result","num_turns":1,"usage":{"input_tokens":5,"output_tokens":1}}))
'''


def _executor(campaign: Path, fake: Path):
    return subprocess.Popen(
        [sys.executable, "-m", "packages.harness", "run", "--campaign", str(campaign),
         "--concurrency", "1", "--claude", str(fake), "--timeout", "300"],
        cwd=REPO, env={**os.environ, "PYTHONPATH": str(REPO)},
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True, text=True)


def _rows(campaign: Path):
    store = CampaignStore(campaign)
    try:
        return {row["run_id"]: dict(row) for row in store.db.execute("SELECT * FROM runs")}
    finally:
        store.close()


@pytest.mark.slow
def test_kill_keeps_finished_runs_and_reruns_only_the_interrupted_one(tmp_path):
    fake = tmp_path / "claude"
    fake.write_text(SLOW_CLAUDE)
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    campaign = tmp_path / "campaign.sqlite"
    store = CampaignStore(campaign)
    specs, _ = plan("shakeout", ["inventory_ops"], max_projected_seconds=10**9)
    store.enqueue(specs[:4])
    store.close()

    process = _executor(campaign, fake)
    # Generous on purpose: the fake sleeps two seconds and the assertion is about what the
    # store holds, not about speed, so a machine busy with another test's subprocesses must
    # not read as an executor that never got going.
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        statuses = [row["status"] for row in _rows(campaign).values()]
        if statuses.count("finished") >= 1 and "running" in statuses:
            break
        time.sleep(0.2)
    else:
        process.kill()
        pytest.fail("executor never reached a finished run with another in flight")
    before = _rows(campaign)
    os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=30)

    completed = {run_id: row for run_id, row in before.items() if row["status"] == "finished"}
    interrupted = {run_id for run_id, row in before.items() if row["status"] == "running"}
    assert completed and interrupted

    # A fresh executor is what a person actually does after running out of quota.
    resumed = _executor(campaign, fake)
    assert resumed.wait(timeout=180) == 0

    after = _rows(campaign)
    assert {row["status"] for row in after.values()} == {"finished"}
    for run_id, row in completed.items():
        assert after[run_id]["finished_at"] == row["finished_at"], "a finished run was redone"
        assert after[run_id]["attempts"] == row["attempts"] == 1
        assert after[run_id]["wall_seconds"] == row["wall_seconds"]
    for run_id in interrupted:
        assert after[run_id]["attempts"] == 2, "the in-flight run was not retried"
        assert after[run_id]["finished_at"]
