"""Work done as a declared endpoint: model-side tool calls, paired like every other primary."""

import math

from packages.analysis.design_matrix import ENDPOINTS, endpoint_coverage, preregistration_snapshot
from packages.analysis.effort import paired_effort
from packages.analysis.paired import ALL_OFF, ALL_ON


def _run(task, cell, calls, seed=0, transport="mcp"):
    return {"suite": "s", "seed": seed, "task": task, "shape": "retrieval", "cell": cell,
            "transport": transport, "repeat": 0, "success": True, "status": "finished",
            "stage": "screen", "tool_calls": calls}


def _panel(report, measure):
    return next(item for item in report["measures"] if item["measure"] == measure)


def test_a_bundle_that_saves_calls_is_estimated_in_both_forms():
    runs = [row for index in range(12) for row in
            (_run(f"t{index}", ALL_OFF, 10), _run(f"t{index}", ALL_ON, 6))]
    calls = _panel(paired_effort(runs), "tool_calls")
    assert calls["n_pairs"] == 12
    assert math.isclose(calls["difference"]["estimate"], -4.0)
    # An additive saving and a proportional one are different claims, so both are reported.
    assert math.isclose(calls["log_ratio"]["ratio"], 0.6)


def test_turns_are_not_a_second_endpoint():
    """`num_turns` counts tool round-trips, so it is `tool_calls + 1` and carries nothing new.

    Declared and withdrawn on 2026-07-31, before any run was planned against the snapshot. The
    calibration probe measured the identity on all 359 of its runs.
    """
    declared = {item["name"] for item in ENDPOINTS}
    assert "effort_turns" not in declared
    from packages.analysis.effort import MEASURES
    assert MEASURES == ("tool_calls",)
    # And no estimate may be censored on a cap that does not bound what it is compared against.
    runs = [row for index in range(4) for row in
            (_run(f"t{index}", ALL_OFF, 5), _run(f"t{index}", ALL_ON, 5))]
    assert "n_pairs_at_turn_cap" not in _panel(paired_effort(runs), "tool_calls")


def test_work_done_is_never_pooled_with_tokens_spent():
    # A bundle that spends more calls on a smaller context is a finding, not a wash, so the
    # report keeps the two apart rather than summing them into one effort index.
    runs = [row for index in range(10) for row in
            (_run(f"t{index}", ALL_OFF, 4), _run(f"t{index}", ALL_ON, 8))]
    report = paired_effort(runs)
    assert math.isclose(_panel(report, "tool_calls")["difference"]["estimate"], 4.0)
    assert report["unit"] == "calls per run"
    assert "never combined with it into one index" in report["role"]


def test_a_run_that_never_recorded_a_count_is_skipped_not_read_as_zero():
    runs = [_run("t0", ALL_OFF, 5), _run("t0", ALL_ON, 5),
            _run("t1", ALL_OFF, None), _run("t1", ALL_ON, 5)]
    assert _panel(paired_effort(runs), "tool_calls")["n_pairs"] == 1


def test_the_count_is_a_declared_endpoint_and_the_report_carries_it():
    declared = {item["name"]: item for item in ENDPOINTS}
    assert declared["effort_tool_calls"]["report_key"] == "paired_effort"
    runs = [_run("t0", ALL_OFF, 5), _run("t0", ALL_ON, 4)]
    reported = {item["endpoint"]: item["reported"] for item in
                endpoint_coverage(preregistration_snapshot(), {"paired_effort": paired_effort(runs)})}
    assert reported["effort_tool_calls"] is True
    # And with nothing pairable it is recorded as omitted with a reason, rather than as a block
    # of zeroes that would read as a measured null.
    omitted = {item["endpoint"]: item for item in
               endpoint_coverage(preregistration_snapshot(), {"paired_effort": paired_effort([])})}
    assert omitted["effort_tool_calls"]["reported"] is False
    assert "paired_effort" in omitted["effort_tool_calls"]["omission_reason"]
