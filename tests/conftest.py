"""Test-session environment.

The harness now refuses to plan or run while a network-interception proxy is configured,
which is the guard that should have existed before Stage 1 ran through llmtrim.  The test
suite must not depend on whichever shell happens to invoke it, so the proxy variables are
cleared for every test; the guard's own behaviour is proved explicitly in test_environment.py
rather than by accident of the developer's environment.

The suite must also never reach a real model.  Every harness test passes `--claude` a stub
it wrote itself, but the arguments default to the bare name `claude`, so one forgotten
argument would resolve the developer's own install and spend a subscription turn per test.
`_no_real_claude_on_path` makes that impossible rather than merely unlikely: a refusing
shim of that name is prepended to PATH for every test, so a forgotten argument fails loudly
instead of talking to Anthropic.
"""

import os
import stat

import pytest

from packages.harness.environment import PROXY_VARIABLES

REFUSING_CLAUDE = """#!/usr/bin/env python3
import sys
sys.stderr.write(
    "tokenist tests resolved the bare name 'claude' and reached this shim.\\n"
    "No test may invoke the real Claude Code binary: pass --claude <stub> "
    "(see tests/test_harness.py) instead.\\n")
raise SystemExit(97)
"""


@pytest.fixture(autouse=True)
def _hermetic_proxy_environment(monkeypatch):
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def _refusing_claude(tmp_path_factory):
    shim = tmp_path_factory.mktemp("no-real-claude") / "claude"
    shim.write_text(REFUSING_CLAUDE)
    shim.chmod(shim.stat().st_mode | stat.S_IXUSR)
    return shim.parent


@pytest.fixture(autouse=True)
def _no_real_claude_on_path(monkeypatch, _refusing_claude):
    monkeypatch.setenv("PATH", str(_refusing_claude) + os.pathsep + os.environ.get("PATH", ""))


@pytest.fixture
def clean_tree(monkeypatch):
    """Let a test plan a data stage while the working tree is being edited.

    Planning a data stage from a dirty tree is refused, because a published campaign has to
    be attributable to a commit anyone else can check out. A test that plans one is not
    publishing anything, so it declares the pretence explicitly instead of the guard being
    weakened for everybody.
    """
    from packages.harness import planning

    monkeypatch.setattr(planning, "working_tree_changes", lambda: ())


@pytest.fixture
def justified_snapshot():
    """A snapshot that justifies a data stage at the size a test plans it.

    C6 holds every data stage to the reduced screen's floor of three seeds and two repeats,
    and below it a stage is planned only against a committed justification. A test plans one
    run, not a campaign, so it declares the pretence the way a real plan would rather than
    the guard being loosened for everybody.
    """
    from packages.analysis.design_matrix import DESIGN_FLOOR, preregistration_snapshot

    def build(stage, seeds=1, repeats=1, rationale=None):
        snapshot = preregistration_snapshot()
        snapshot["design_justification"] = {stage: {
            "seeds": seeds, "repeats": repeats, "floor": dict(DESIGN_FLOOR),
            "rationale": rationale or ("a unit test plans this stage to inspect one run spec, "
                                       "and nothing it produces is ever pooled or published")}}
        return snapshot

    return build
