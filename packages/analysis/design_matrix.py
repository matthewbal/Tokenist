"""Canonical 2^(6-2) resolution IV design.

F1-F4 are the basic factors and the generators are F5=F1*F2*F3 and
F6=F1*F2*F4 in +/-1 notation.
The defining relation is I=F1F2F3F5=F1F2F4F6=F3F4F5F6, whose shortest
word has length four, so no main effect is aliased with a two-factor effect.
"""

import hashlib
import json
from itertools import product
from pathlib import Path

from packages.core.tasks import BUDGET_FRACTION, MAX_TURNS
from spec.factors import FactorVector

# 0.1: one page defines the estimand, and the snapshot inherits its scope sentence verbatim
# rather than paraphrasing it. Paraphrase is exactly how the programme drifted between "do
# these guidelines help agents" and "does polish help Haiku on three fixtures".
ESTIMAND_PAGE = Path(__file__).resolve().parents[2] / "docs" / "estimand.md"


class EstimandError(RuntimeError):
    """The estimand page is missing or carries no scope sentence to inherit."""


def scope_sentence(page: Path | None = None) -> str:
    """The estimand page's scope sentence, read from the page rather than copied from it."""
    path = page or ESTIMAND_PAGE
    if not path.exists():
        raise EstimandError(f"the estimand page is missing at {path}; 0.1 is a precondition for planning")
    quoted = [line.lstrip("> ").strip() for line in path.read_text(encoding="utf-8").splitlines()
              if line.startswith(">")]
    sentence = " ".join(part for part in quoted if part)
    if not sentence:
        raise EstimandError(f"{path} carries no blockquoted scope sentence")
    return sentence


# Section 7 of the estimand page, mechanised: the only forms an external write-up may use.
CLAIM_TEMPLATES = (
    "bundle: on these three suites, AXI guidelines as implemented at the doses in the exposure "
    "report moved Haiku's pass rate by X (95% CI a to b) under the named harness version, "
    "measured on the held-out panel",
    "cost: context cost moved by a factor of X (95% CI a to b) in rate-weighted context tokens, "
    "imputed from the committed pricing snapshot",
    "per factor: within the resolution IV fraction, Fn's main effect on this corpus was X "
    "(95% CI a to b), aliased with the two-factor terms listed in this snapshot",
    "null: on this corpus, at these doses, with these detectability limits, the bundle did not "
    "move correctness; the interval excludes effects larger than X",
)


def _vector(levels: tuple[int, ...]) -> FactorVector:
    return FactorVector(**dict(zip(FactorVector.model_fields, (x == 1 for x in levels))))


DESIGN_CELLS: tuple[FactorVector, ...] = tuple(
    _vector((a, b, c, d, a * b * c, a * b * d))
    for a, b, c, d in product((-1, 1), repeat=4)
)
FACTOR_NAMES = tuple(f"F{i}" for i in range(1, 7))
DEFINING_WORDS = ("F1F2F3F5", "F1F2F4F6", "F3F4F5F6")
ALL_OFF = FactorVector()
ALL_ON = FactorVector(**{name: True for name in FactorVector.model_fields})

_BY_ID = {cell.cell_id: cell for cell in (*DESIGN_CELLS, ALL_OFF, ALL_ON)}


def cell_by_id(cell_id: str) -> FactorVector:
    """Look up a factorial, all-off, or all-on cell by its stable ID."""
    try:
        return _BY_ID[cell_id]
    except KeyError as exc:
        raise ValueError(f"unknown cell ID: {cell_id}") from exc


def design_rows() -> list[dict[str, int | str]]:
    """Return the canonical fraction in stable, serializable +/-1 notation."""
    return [{"cell_id": c.cell_id, **{f"F{i + 1}": 1 if v else -1 for i, v in enumerate(c.model_dump().values())}}
            for c in DESIGN_CELLS]


def alias_structure() -> dict[str, list[str]]:
    """Main-effect aliases implied by the defining contrast subgroup."""
    words = [set(w.replace("F", "").strip()) for w in DEFINING_WORDS]
    out = {}
    for i in range(1, 7):
        aliases = []
        for word in words:
            term = word ^ {str(i)}
            aliases.append(":".join(f"F{x}" for x in sorted(term)))
        out[f"F{i}"] = aliases
    return out


def design_hash() -> str:
    payload = {"rows": design_rows(), "defining_words": DEFINING_WORDS}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# Every endpoint the programme will report, named before the data exists. The reporting rule
# is mechanical: each one appears in the report with an estimate or with an explicit omission
# and a reason. Stage 1's pre-registered knowledge probe and success@budget curves both
# vanished from the conclusions without a word, which is the failure pre-registration exists
# to prevent, and prose in three documents could not prevent it.
ENDPOINTS = (
    {"name": "correctness", "role": "primary", "report_key": "effects",
     # C1: seeds, repeats, and transports are re-measurements of one template, so the exact
     # test's independence assumption is the design's own dependence structure denied.
     "estimator": "paired risk difference clustered on template, with a cluster-robust interval "
                  "and a cluster sign-flip permutation p-value; the run-level exact McNemar is "
                  "descriptive and the mixed model is supporting, neither is primary"},
    {"name": "cost_rate_weighted_context", "role": "primary", "report_key": "paired_cost",
     "estimator": "paired difference and log ratio of rate-weighted context tokens on the "
                  "shared template, clustered on template, each run restricted at tau; the "
                  "per-cell restricted mean is the same quantity without a contrast"},
    {"name": "cost_context_tokens", "role": "mechanism", "report_key": "restricted_mean_cost",
     "estimator": "unweighted context tokens; tracks context-window pressure, not money"},
    {"name": "cost_log_first_pass_successes", "role": "descriptive", "report_key": "effects",
     "estimator": "log first-pass tokens on successes only; conditions on a post-treatment "
                  "variable and is demoted to descriptive for that reason"},
    {"name": "success_at_budget", "role": "secondary", "report_key": "success_at_budget",
     "estimator": "empirical success rate at each first-pass token budget"},
    # Declared before the campaign, not after it. The count was recorded from the first campaign
    # and was never an endpoint, so an interface that halved the calls could only have been
    # reported as an observation someone happened to make.
    # Assistant turns were declared beside it and withdrawn the same day, before any run was
    # planned against this snapshot: the calibration probe showed `turns == tool_calls + 1` on
    # all 359 of its runs, because Claude Code's `num_turns` counts tool round-trips. Declaring
    # both would have entered one measure in the primary family twice.
    {"name": "effort_tool_calls", "role": "secondary", "report_key": "paired_effort",
     "estimator": "paired difference and log ratio of model-side tool calls on the shared "
                  "template, clustered on template"},
    {"name": "knowledge_probe", "role": "secondary", "report_key": "knowledge_probe",
     "estimator": "Brier score over a task-shape-balanced subset; omission is an allowed "
                  "outcome and must be reported as one"},
    {"name": "factor_exposure", "role": "manipulation-check", "report_key": "factor_exposure",
     # C4: the dose is judged where the estimate is quoted. A campaign-wide dose says nothing
     # about the shape stratum whose number carries the narrative.
     "estimator": "per-factor dose per run, campaign-wide and inside every shape and suite "
                  "stratum; a factor below its minimum dose is reported untested, and a stratum "
                  "estimate whose factor was unexposed in that stratum carries the label there"},
    {"name": "composition_rate", "role": "secondary", "report_key": "composition",
     "estimator": "composed Bash calls over Bash calls, from the campaign being reported"},
    {"name": "startup_race_rate", "role": "diagnostic", "report_key": "startup_race_rate",
     "estimator": "runs with at least one mcpNotStarted attempt, per transport"},
    {"name": "positive_headline_decomposition", "role": "primary", "report_key": "positive_reading",
     # 5.1: the confirmatory correctness estimate is the discounted one, so the decomposition is
     # not an appendix - it is where the headline is computed.
     "estimator": "per-template flip panel, the discount rule's exclusions with their reasons, "
                  "and the clustered risk difference on the templates that survive it, beside "
                  "the all-template estimate as descriptive"},
    {"name": "per_shape_correctness", "role": "exploratory", "report_key": "effects",
     "estimator": "the primary correctness estimator inside each task shape"},
)

MULTIPLICITY = {
    "confirmatory_family": list(FACTOR_NAMES),
    "correction": "holm",
    "family_scope": "the per-factor contrasts on the primary endpoints, corrected together",
    # D4: Holm ran inside each stratum, so five shape strata multiplied the looks without
    # ever entering a correction, and the per-shape leads then steered the programme anyway.
    "cross_shape_rule": "per-shape estimates are exploratory unless a specific shape-by-factor "
                        "cell is nominated here in advance, in which case the correction spans "
                        "everything nominated",
    "nominated_shape_cells": [],
    "labelling_rule": "no exploratory estimate may appear in a summary table without an "
                      "explicit exploratory mark",
}

# The budgets a task is allowed to need, declared rather than emergent (2.3). A template whose
# honest untreated solution does not fit these is a zero in one cell by construction, and
# `scripts/check_feasibility.py` measures every template against them before a stage is planned.
BUDGET = {
    "max_turns": MAX_TURNS,
    "solvable_path_fraction": BUDGET_FRACTION,
    "solvable_path_ceiling_calls": max(1, int(MAX_TURNS * BUDGET_FRACTION)),
    "context_window_tokens": 200_000,
    "context_share_per_task": 0.25,
    "measured_at": "the all-off rendering of every reference path's reads, which is the "
                   "expensive pole; see scripts/check_feasibility.py",
    "rule": "a template over either budget is redesigned, not reported as headroom",
}

# C5: tau was a command-line argument, so the horizon a censored cost estimate is restricted at
# could differ between two reports of the same campaign. It is the context share a single task
# is budgeted (BUDGET), which is the turn cap's implied ceiling rather than a quantile of the
# data, because a quantile of the observed data is chosen after seeing it.
TAU = int(200_000 * 0.25)

# C6: the reduced screen refuses fewer than three seeds or fewer than two repeats, and the
# headline screen re-inherited one of each because nothing checked. The floor is
# the same design fact in both places; below it, a data stage is planned only against a
# justification written into the committed snapshot, so the choice is declared, not defaulted.
DESIGN_FLOOR = {"seeds": 3, "repeats": 2}


def justification_error(snapshot: dict, stage: str, seeds, repeats: int) -> str | None:
    """Why this stage may not be planned at this size, or None when it may."""
    seed_count = len(tuple(seeds))
    below = [name for name, value in (("seeds", seed_count), ("repeats", int(repeats)))
             if value < DESIGN_FLOOR[name]]
    if not below:
        return None
    entry = ((snapshot or {}).get("design_justification") or {}).get(stage)
    if not entry:
        return (f"stage {stage} is planned below the design floor on {', '.join(below)} "
                f"({seed_count} seeds, {repeats} repeats, floor {DESIGN_FLOOR}); the committed "
                f"snapshot carries no design_justification for it. Write one with "
                f"`python -m packages.analysis justify`, commit it, and plan again")
    if int(entry.get("seeds", -1)) != seed_count or int(entry.get("repeats", -1)) != int(repeats):
        return (f"the snapshot justifies {stage} at {entry.get('seeds')} seeds and "
                f"{entry.get('repeats')} repeats, not {seed_count} and {repeats}; a justification "
                f"covers the size it was written for")
    if len(str(entry.get("rationale", "")).split()) < 12:
        return f"the design_justification for {stage} is not a rationale: {entry.get('rationale')!r}"
    return None


# 1.5: what the survey of ten shipped tools says the poles are, and every place ours knowingly
# differ (`research/mcp-axi-tool-research-results.md`, `research/tooling-realism-assessment.md`).
# These travel in the snapshot and print in the report, because a dose is only meaningful as a
# distance from practice and a divergence a reader has to find in a research file is undeclared.
SURVEY_NOTES = (
    "F1 (1.5a): the off pole is the surveyed median, a minified envelope with absent fields "
    "omitted. The two compaction levers practice ships most, caller field selection and "
    "truncation with an escape hatch, are outside F1 and are not measured here.",
    "F3 (1.5d): a rollup the response cannot compute correctly is omitted, never approximated, "
    "which is the suppression discipline three surveyed tools implement independently. The one "
    "shipped implementation attaches its state line to every response after a state change; ours "
    "renders where a suite declared a rollup, which is a narrower treatment.",
    "F4 (1.5b): the off pole names the offending field and value, as four of five surveyed "
    "servers do, so the on-pole delta is only what untuned errors lack. Prescriptions render in "
    "no cell (1.2), and the F4 dose may not be quoted beside the withdrawn Stage 1 figure.",
    "F5 (1.5e): our hints are surface-declared tables at the cheap end of a 10 to 330 token "
    "practice range, so the on pole tests the table form; the strongest shipped hints are "
    "computed from the payload. Hint bytes and tokens are recorded per run because a hint block "
    "is a large share of a small response and F5-on opposes F1-on on detail-shaped tasks.",
    "F2 (1.5f): composites are the survey's best-attested pattern, and one tool per operation is "
    "finer-grained than practice, which is a declared lower anchor rather than a defect. "
    "Invocations are reported per role, since page-walk aggregators are attested broadly and "
    "decision-making composites narrowly.",
    "F6 (1.5c): practice's dominant disclosure mechanism is startup-time surface gating, which "
    "capability parity forbids us to test, so F6 bounds the description-depth form only. The "
    "up-front entry sits at the low end of practice and the abstract is a fatter index than any "
    "surveyed ladder; both are declared in interface-layer.md 2.3.",
    "Transports (1.5g): every surveyed AXI CLI front-loads a 1,005 to 1,785 token skill "
    "document, so the CLI arm's briefing cost is attested practice. Both arms' fixed costs print "
    "side by side in the exposure report.",
    "Divergences (1.5h): pagination and `total_count` on every list operation are justified by "
    "the imitated products (Zendesk, PagerDuty, an OMS) and by GitHub, the sample's one "
    "record-store server, not by the sample median; `additionalProperties: false` is stricter "
    "than practice, which constrains it in 0 of 5 servers; definitive empty states, truncation "
    "disclosure, ambient context, and machine remedy fields are shipped practices that no factor "
    "in this design covers.",
)

# 5.1: the programme had a written rule for reading a null (a wide interval means underpowered, a
# tight one sends the question to a reduced screen) and none for reading the result the repaired
# instrument is now likely to produce. A positive headline is only worth quoting if the same report
# says which templates moved, whether the untreated cell could have competed for them, and whether
# the factors behind the bundle carried a dose in the stratum being quoted.
POSITIVE_READING = {
    "decomposition_panel": [
        "template_flips: per template, the untreated and treated pass counts and the direction it "
        "moved, so a headline can be traced to the templates that produced it",
        "planted_wins: templates whose passes are confined to one cell while another cell was "
        "tried and never won (1.4)",
        "dead_templates: templates no cell passed, which are headroom for nobody (1.4)",
        "per_stratum exposure: the dose each factor achieved inside each shape and suite, so a "
        "stratum estimate is read against the treatment that reached it (3.5)",
    ],
    "discount_rule": "templates flagged as planted wins, as all-off infeasible under budget, or "
                     "as dead are excluded from the confirmatory bundle estimate and reported "
                     "separately with their own contribution, exactly as dead templates already "
                     "were; the all-template estimate stays in the report as descriptive",
    "confirmatory_claim": "the discounted estimate, on the held-out panel once 5.2 exists",
    "provenance_caveat": "AXI guidelines as implemented at the doses recorded in the exposure "
                         "report, by the benchmark's own author, on these three suites, on this "
                         "tier. F2's composite set has an independent blinded derivation (1.3), "
                         "F4 renders diagnosis and no prescription (1.2), and F5's hints are held "
                         "to a content rule with a mechanical leak test (1.1); until the held-out "
                         "panel exists, every one of those is a constraint on the designer rather "
                         "than a substitute for a held-out corpus",
}

# C7: the treatments are not independent by construction, and the repair made three of the
# couplings deliberate. Invisible inside Stage 1, which contrasts the whole bundle against nothing;
# load-bearing for the reduced screen and for stage 2, whose resolution IV fraction aliases
# two-factor interactions with each other, because these are interactions the design has designed
# in rather than nuisances it hopes are small. Carried in the snapshot so the position is on the
# record before the fraction is planned, not argued afterwards from the estimates.
FACTOR_COUPLING = {
    "designed_in": [
        "F3 on F2: a summary rule renders on a composite's response, so several F3 rollups only "
        "exist when F2 is on. F3's dose is therefore larger in F2-on cells.",
        "F5 on F2: some ok-hints name fields that only a composite returns, so those hints fire "
        "only when F2 is on.",
        "F1 against F2: a composite returns one assembled response where the base surface returns "
        "several, so F2-on shrinks the number of responses F1 compacts and with it F1's dose in "
        "bytes and tokens.",
    ],
    "consequence": "in the resolution IV fraction the F1F2, F2F3, and F2F5 interactions are "
                   "aliased with other two-factor interactions, and they are not nuisance terms: "
                   "the interface deliberately makes them non-zero, so a main effect estimated in "
                   "the fraction carries part of a coupling the design created.",
    "disposition": "the couplings are reported as achieved doses per cell rather than modelled: "
                   "the exposure report already prints each factor's dose inside every cell and "
                   "stratum, so an F1 estimate from F2-on cells is read against the smaller dose "
                   "it actually rendered there. The reduced per-factor screen is unaffected by the "
                   "aliasing, because it contrasts one factor at a time against all-off, and it is "
                   "the stage this programme is now routed to; if stage 2's fraction is ever run, "
                   "the aliased pairs above are declared confounded in advance and no main effect "
                   "of F1, F2, F3, or F5 from it may be quoted without the per-cell dose beside it.",
    "not_done": "no fold-over or added cells to de-alias the three pairs, which would cost eight "
                "further cells and buy a decomposition the programme has no use for while the "
                "headline is a null.",
}

# D2: the headline is a sum over five task shapes whose effects the corpus has already shown
# moving in opposite directions, which is a poor shape for a single go/no-go number. The
# mitigation exists (per-shape panels, and a pre-registered null routing to the per-factor
# screen); this line records that the routing, not the pooled estimate, is the decision path.
HEADLINE_READING = (
    "the pooled bundle estimate is a sum of deliberately opposed terms: Stage 1 measured "
    "+0.111 on error recovery and -0.083 on policy inference, which cancel in the pool. The "
    "per-shape panel is read before the pooled number, and the decision the programme acts on is "
    "the pre-registered routing (a null with a tight interval goes to the reduced per-factor "
    "screen, a null with a wide one to a second repeat), not the pooled point estimate."
)

COST_UNITS = {
    "primary": "rate_weighted_context_tokens",
    "mechanism": "context_tokens",
    "tau": TAU,
    "tau_rule": "the per-task context share declared in BUDGET, in rate-weighted context "
                "tokens; a report run at a different tau is refused for a data stage",
    # D10: the token curve weighs all context classes equally while dollars weigh cache reads
    # at 0.1x, and the workload is cache-read dominated, so the two are far from proportional.
    "rule": "no table header may use the bare word cost; every cost figure carries its unit",
}


def preregistration_snapshot(power=None, nominated_shape_cells=()) -> dict:
    """Machine-readable, immutable analysis declaration for campaign metadata.

    `power` is left empty by the generator on purpose.  It has to come from the calibration
    probe's measured baselines, and a minimum detectable effect asserted without one is how
    Stage 1 came to size itself on a 0.70 baseline that held on one shape out of five.
    """
    multiplicity = dict(MULTIPLICITY, nominated_shape_cells=list(nominated_shape_cells))
    return {
        "scope": scope_sentence(), "claim_templates": list(CLAIM_TEMPLATES),
        "estimand_page": "docs/estimand.md",
        "design_hash": design_hash(), "resolution": 4, "design": design_rows(),
        "defining_words": list(DEFINING_WORDS), "aliases": alias_structure(),
        "primary_family": list(FACTOR_NAMES),
        "hypotheses": {f: "two-sided main effect on success and successful-run log cost" for f in FACTOR_NAMES},
        "endpoints": [dict(item) for item in ENDPOINTS],
        "multiplicity": multiplicity,
        "cost_units": dict(COST_UNITS),
        "surveyed_practice_notes": list(SURVEY_NOTES),
        "factor_coupling": {key: (list(value) if isinstance(value, (list, tuple)) else value)
                            for key, value in FACTOR_COUPLING.items()},
        "headline_reading": HEADLINE_READING,
        "positive_reading": {key: (list(value) if isinstance(value, tuple) else value)
                             for key, value in POSITIVE_READING.items()},
        "budget": dict(BUDGET),
        "design_floor": dict(DESIGN_FLOOR),
        # Filled by `python -m packages.analysis justify`, never by the generator: a stage
        # planned below the floor states why in the artifact that is committed before it runs.
        "design_justification": {},
        "power": power or {"source": "calibration probe",
                           "per_endpoint": {}, "complete": False},
        "exclusions": ["non-finished runs remain failures/right-censored, not deleted", "unparsed usage is missing", "probe missingness is not imputed"],
    }


class PreregistrationError(ValueError):
    """The committed snapshot does not describe the campaign being planned."""


def verify_preregistration(snapshot: dict, *, require_power: bool = True) -> dict:
    """Check a committed snapshot against the code that is about to generate runs."""
    # The scope sentence is checked, not just carried: a snapshot whose scope no longer matches
    # the estimand page describes a different study from the one about to run.
    if (snapshot.get("scope") or "") != scope_sentence():
        raise PreregistrationError(
            "the snapshot's scope sentence is not the estimand page's; re-generate the snapshot, "
            "or change docs/estimand.md on purpose and say what the claim now covers")
    if snapshot.get("design_hash") != design_hash():
        raise PreregistrationError(
            f"design matrix hash {snapshot.get('design_hash')} does not match this code's {design_hash()}")
    declared = {item["name"] for item in snapshot.get("endpoints", ())}
    missing = {item["name"] for item in ENDPOINTS} - declared
    if missing:
        raise PreregistrationError(f"snapshot omits endpoints: {', '.join(sorted(missing))}")
    # The turn cap and the context share a task may need are design parameters, so a snapshot
    # that declares different ones from the code about to run describes a different study: the
    # same template is winnable under one cap and impossible under another (2.3).
    declared_budget = snapshot.get("budget") or {}
    if {key: declared_budget.get(key) for key in BUDGET} != BUDGET:
        raise PreregistrationError(
            f"the snapshot's budget {declared_budget} is not this code's {BUDGET}; the turn cap and "
            f"context share decide which templates are winnable at all")
    # A divergence from surveyed practice bounds what the doses mean, so a snapshot that has
    # dropped one describes a study whose treatments are calibrated against nothing (1.5h).
    if list(snapshot.get("surveyed_practice_notes", ())) != list(SURVEY_NOTES):
        raise PreregistrationError(
            "the snapshot's surveyed-practice notes are not this code's; a pole that moved must "
            "carry the note that says how far it now sits from what shipped tools do")
    # 5.1: the rule for reading a positive result is part of the design, not something written
    # once the number is in hand, so a snapshot that has dropped it is refused like any other
    # missing endpoint.
    if (snapshot.get("positive_reading") or {}).get("discount_rule") != POSITIVE_READING["discount_rule"]:
        raise PreregistrationError(
            "the snapshot carries no discount rule for a positive headline, or not this code's; "
            "a positive result has to be readable in the report that announces it")
    # C7 and D2: the factor couplings the repair designed in, and the reading of a pooled headline
    # that sums opposed terms, are positions the programme took before the data. A snapshot that
    # has dropped either describes a study whose aliasing and whose decision path are undeclared.
    if (snapshot.get("factor_coupling") or {}).get("disposition") != FACTOR_COUPLING["disposition"]:
        raise PreregistrationError(
            "the snapshot carries no disposition for the designed-in factor couplings, or not this "
            "code's; the fraction's aliased pairs include interactions the interface creates")
    if snapshot.get("headline_reading") != HEADLINE_READING:
        raise PreregistrationError(
            "the snapshot carries no reading for the pooled headline, or not this code's; the "
            "per-shape routing is the decision path and has to say so before the number exists")
    if list(snapshot.get("primary_family", ())) != list(FACTOR_NAMES):
        raise PreregistrationError(
            f"snapshot's confirmatory family {snapshot.get('primary_family')} is not this code's "
            f"{list(FACTOR_NAMES)}; the family a correction spans cannot be decided after the data")
    power = snapshot.get("power") or {}
    if require_power and not power.get("complete"):
        raise PreregistrationError(
            "the snapshot's power section is incomplete; fill it from the calibration probe "
            "so no per-shape null is ever reported without its detectability limit")
    return snapshot


def endpoint_coverage(snapshot: dict, result: dict) -> list[dict]:
    """The reporting rule, mechanised: every declared endpoint present or explicitly omitted."""
    coverage = []
    for endpoint in snapshot.get("endpoints", ENDPOINTS):
        value = result.get(endpoint["report_key"])
        reported = value not in (None, [], {}, ())
        coverage.append({"endpoint": endpoint["name"], "role": endpoint["role"],
                         "reported": reported,
                         "omission_reason": None if reported else
                         f"no value under {endpoint['report_key']} in this campaign"})
    return coverage
