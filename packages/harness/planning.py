"""Deterministic staged campaign planning and refusal guards."""
import hashlib
import subprocess
from pathlib import Path
from typing import Iterable

from packages.analysis.design_matrix import ALL_OFF, ALL_ON, DESIGN_CELLS, justification_error
from packages.core.seeding import instantiate
from packages.core.store import connect
from spec.factors import Transport
from .environment import ProxyConfigured, assert_no_proxy
from .registry import SUITES, bind

class GuardError(ValueError): pass

ROOT = Path(__file__).resolve().parents[2]

def _git(*arguments) -> str:
    result = subprocess.run(["git", "-C", str(ROOT), *arguments], capture_output=True, text=True)
    if result.returncode:
        raise GuardError(f"git {' '.join(arguments)} failed: {result.stderr.strip()}")
    return result.stdout

def working_tree_changes() -> tuple[str, ...]:
    """Paths git reports as modified, staged, or untracked, in porcelain order."""
    return tuple(line[3:] for line in _git("status", "--porcelain").splitlines() if line.strip())

def repo_revision() -> str:
    """The commit the code came from, plus a digest of whatever the tree adds to it.

    This replaces a hand-maintained list of files.  The list was the whole guarantee that two
    pooled cells came from the same code, and it missed `tasks.py`, `registry.py`, and the
    engines, which is where this review's defects turned out to live.  A commit SHA cannot
    miss a file, and the dirty digest covers uncommitted and untracked work too, so a one-line
    edit mid-campaign stops the remaining queue instead of silently changing the experiment.
    """
    head = _git("rev-parse", "HEAD").strip()
    changes = working_tree_changes()
    if not changes:
        return head
    digest = hashlib.sha256(_git("status", "--porcelain").encode() + _git("diff", "HEAD").encode())
    for name in _git("ls-files", "--others", "--exclude-standard").splitlines():
        path = ROOT / name
        if path.is_file():
            digest.update(name.encode())
            digest.update(path.read_bytes())
    return f"{head}-dirty-{digest.hexdigest()[:16]}"

def interface_hash(suite_name: str) -> str:
    return repo_revision()

def generator_hash(suite_name: str) -> str:
    return repo_revision()

DATA_STAGES = ("screen", "reduced", "factorial", "transport", "tier")


def probe_resolution(seeds, repeats: int | None = None, transports: int = 2) -> dict:
    """What a calibration probe of this size is entitled to decide (3.3).

    The probe answers two questions with one set of runs, and they need different evidence: a
    per-shape baseline pools six templates, and a per-template disposition rests on that
    template's untreated runs alone. This is the arithmetic that says which of the two the
    campaign about to be planned can support.
    """
    from packages.analysis.calibration import disposition_rule

    return disposition_rule(transports * (repeats or 2) * len(tuple(seeds)))

def plan(stage: str, suites: Iterable[str] | None = None, model: str = "haiku", seeds=(0,),
         max_runs: int = 2000, max_projected_seconds: float = 200_000,
         projected_run_seconds: float = 180, concurrency: int = 3, repeats: int | None = None,
         trust_proxy: bool = False, tasks: Iterable[str] | None = None,
         preregistration: dict | None = None):
    # The environment refusal runs before anything is enumerated, so a shell with llmtrim
    # still configured cannot get as far as writing a campaign file.
    try:
        assert_no_proxy(trust_proxy)
    except ProxyConfigured as error:
        raise GuardError(str(error)) from None
    names = tuple(suites or SUITES)
    unknown = set(names) - SUITES.keys()
    if unknown: raise GuardError(f"unknown suites: {', '.join(sorted(unknown))}")
    task_start = 0
    # A named subset, so the budget can be spent on templates the calibration probe showed have
    # headroom rather than on the ones it showed are at ceiling.
    task_names = frozenset(tasks or ())
    if stage == "shakeout": names, cells, transports, repeats, task_limit = names[:1], (ALL_OFF, ALL_ON), tuple(Transport), 1, 10
    # A diagnostic, not a stage of the campaign plan. The shakeout only ever exercises the
    # first ten templates, and those turn out to be the short ones, so it can say neither
    # whether the all-off baseline is near ceiling on the rest nor whether the bundle moves
    # cost once a task takes more than three calls. Both are what the headline screen's
    # sizing rests on. This plans the untouched templates as the same paired contrast the
    # screen makes, on one transport to keep it cheap. Its runs are never pooled with a stage.
    elif stage == "ceiling": cells, transports, repeats, task_start, task_limit = (ALL_OFF, ALL_ON), (Transport.MCP,), 1, 10, 30
    # The headline screen is a 2x2 of bundle by transport over every task, so one repeat
    # already gives 90 task-paired observations per arm. A second repeat is a deliberate
    # top-up for a borderline result, not the default spend.
    elif stage == "screen": cells, transports, repeats, task_limit = (ALL_OFF, ALL_ON), tuple(Transport), repeats or 1, 30
    # The difficulty probe 6.1 asks for: every template, both extreme cells, both transports,
    # two repeats, one suite at a time so a long suite can be calibrated without waiting on the
    # others. A diagnostic, never pooled: its output is a per-shape baseline and the minimum
    # detectable effect that the next stage's power section is written from.
    elif stage == "calibration":
        if len(names) != 1:
            raise GuardError("plan the calibration probe one suite at a time: pass exactly one suite")
        cells, transports, repeats, task_limit = (ALL_OFF, ALL_ON), tuple(Transport), repeats or 2, 30
        # 3.3: the probe's size decides what it is allowed to conclude, and its untreated runs
        # per template are transports times repeats times seeds. Below the disposition rule's
        # floor the report selects the next stage's subset by shape rather than per template,
        # which `probe_resolution` states at plan time so the choice is made when the runs are
        # spent rather than discovered when they are read.
    # The reduced per-factor screen. The resolution IV fraction is chosen over a one-at-a-time
    # screen because it estimates all six main effects from the same runs, and a one-at-a-time
    # design is only better under strong interactions, which would invalidate it anyway (7.7).
    # Seeds and repeats are part of the design here, not a top-up: one seed confounds the
    # guidelines with one dataset and one repeat leaves within-configuration variance unknown.
    elif stage == "reduced":
        cells, transports, repeats, task_limit = DESIGN_CELLS, (Transport.MCP,), repeats or 2, 30
        if len(tuple(seeds)) < 3:
            raise GuardError("the reduced screen is planned across at least 3 seeds; cut templates, not seeds")
        if repeats < 2:
            raise GuardError("the reduced screen needs at least 2 repeats so within-cell variance is estimable")
        if not task_names:
            raise GuardError("the reduced screen names its template subset, chosen from the calibration report")
    elif stage == "factorial": cells, transports, repeats, task_limit = DESIGN_CELLS, (Transport.MCP,), 1, 30
    elif stage == "transport": cells, transports, repeats, task_limit = DESIGN_CELLS, tuple(Transport), 1, 10
    # Stage 4 replicates the bundle contrast on a stronger model; the model is the treatment,
    # so the cell set stays the Stage 1 contrast and only `model` changes between campaigns.
    elif stage == "tier": cells, transports, repeats, task_limit = (ALL_OFF, ALL_ON), (Transport.MCP,), 1, 10
    else: raise GuardError(f"unsupported stage: {stage}")
    # A data stage is what gets published and pooled, so it must be attributable to a commit
    # anyone else can check out. Diagnostics (shakeout, ceiling, calibration) are exempt,
    # because their whole purpose is to be run against work in progress. This is checked after
    # the stage's own design, so a malformed plan is reported as one whatever the tree holds.
    # C6: every data stage is held to the floor the reduced screen already enforced. A stage
    # below it is planned only against a snapshot that says why, at that exact size.
    if stage in DATA_STAGES and (complaint := justification_error(preregistration, stage, seeds, repeats)):
        raise GuardError(complaint)
    if stage in DATA_STAGES and (changed := working_tree_changes()):
        raise GuardError("refusing to plan a data stage from a dirty tree; commit or stash: "
                         + ", ".join(changed[:20]) + (" ..." if len(changed) > 20 else ""))
    specs = []
    for name in names:
        suite = SUITES[name]
        suite_interface_hash = interface_hash(name)
        suite_generator_hash = generator_hash(name)
        for seed in seeds:
            db = connect(":memory:"); suite.generate(db, seed)
            try:
                for definition in suite.definitions[task_start:task_limit]:
                    if task_names and definition.template.id not in task_names: continue
                    bindings = bind(definition, db, seed)
                    if bindings is None: continue
                    instance = instantiate(definition.template, seed, bindings)
                    for cell in cells:
                        for transport in transports:
                            for repeat in range(repeats):
                                specs.append({"suite": name, "seed": seed, "task": instance.template_id,
                                    "shape": definition.template.shape.value,
                                    "cell": cell.cell_id, "factors": cell.model_dump(), "transport": transport.value,
                                    "repeat": repeat, "model": model, "prompt": instance.prompt,
                                    "prompt_sha256": instance.prompt_sha256, "stage": stage,
                                    "interface_hash": suite_interface_hash,
                                    "generator_version": suite_generator_hash})
            finally: db.close()
    # A named subset that matches nothing plans an empty campaign, and an empty campaign is
    # indistinguishable from a finished one once it is on disk. A misspelt template is the
    # likely cause, so it is named rather than silently dropped.
    if missing := sorted(task_names - {spec["task"] for spec in specs}):
        raise GuardError(f"no planned run for: {', '.join(missing)}")
    if not specs: raise GuardError(f"stage {stage} planned no runs")
    # Prompt identity is grouped by the actual task instance, independent of presentation.
    hashes = {}
    for item in specs:
        key = item["suite"], item["seed"], item["task"]
        hashes.setdefault(key, set()).add(item["prompt_sha256"])
    if any(len(values) != 1 for values in hashes.values()): raise GuardError("prompts differ across cells")
    projected = len(specs) * projected_run_seconds / max(1, concurrency)
    if len(specs) > max_runs: raise GuardError(f"planned {len(specs)} runs exceeds cap {max_runs}")
    if projected > max_projected_seconds: raise GuardError(f"projected wall-clock {projected:.0f}s exceeds cap")
    return specs, projected
