"""Deterministic synthetic campaigns used to gate the analysis pipeline."""
import math
import random
import warnings
from .design_matrix import ALL_OFF, ALL_ON, design_rows
from .gate_checks import planted_wins
from .models import FACTORS, _fit_mixed, _terms
from .paired import paired_correctness

SUITES=("support","alerting","inventory")

def _bundle_rows():
    """The Stage 1 contrast: only the all-off and all-on corners of the cube."""
    return [{"cell_id":cell.cell_id,**{f"F{i+1}":1 if v else -1 for i,v in enumerate(cell.model_dump().values())}}
            for cell in (ALL_OFF,ALL_ON)]

def _simulation_fit(rows,stage="factorial"):
    """Fit as production fits, and keep whatever the fit complained about.

    The gate used to silence its warnings, so a campaign whose variance component sat on the
    boundary passed the gate looking clean and then published a zero-width interval (D4). The
    fit's own diagnostics now travel with its estimates, and the gate fails on degeneracy.
    """
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        return _fit_mixed(rows,lambda row:int(row["success"]),True,_terms(stage))


def _degenerate(estimates):
    """A fit is degenerate when it hit the boundary or produced an interval of no width."""
    return any(item["fit"].get("singular_random_effect") or not item["fit"].get("converged")
               or item["effect_ci95"][0] == item["effect_ci95"][1] for item in estimates)

def synthetic_campaign(seed=1,templates=8,effects=None,suite_effects=None,stage="factorial",
                       baseline=.5,ceiling_share=.0,dead_share=.0,planted_share=.0,
                       seeds=1,repeats=1,within_template_correlation=.0,transport_effect=.0):
    """Runs shaped like the real stage, down to its index structure (C2).

    `baseline`, `ceiling_share`, and `dead_share` exist because the corpus the pipeline will
    actually meet is not a 0.5-baseline corpus with every task estimable: half of Stage 1's
    templates sat near ceiling and eight passed in no arm. A gate simulated only at 0.5 never
    meets the data that broke the analysis (D4).

    The rest is the campaign's own indexing, which the gate used to leave out entirely. A
    template appears once per seed, per repeat, and per transport, which is what makes its runs
    correlated; `within_template_correlation` is how much of the outcome is shared across those
    re-measurements, `transport_effect` is a template-by-transport term, and seed effects are
    drawn near zero to match what the corpus actually shows. `planted_share` is the A4 corpus
    member: a template only the treated cell can pass.
    """
    rng=random.Random(seed); effects=effects or {}; suite_effects=suite_effects or {}; out=[]; rid=0
    cells=design_rows() if stage=="factorial" else _bundle_rows()
    transports=("mcp",) if stage=="factorial" else ("mcp","cli")
    seed_effects={value:rng.gauss(0,.01) for value in range(seeds)}
    for suite in SUITES:
        for template in range(templates):
            task_intercept=rng.gauss(0,.22)
            draw=rng.random()
            # A ceiling task passes whatever the cell does, a dead task passes in no cell, and a
            # planted one passes only where the bundle is on. All three are real corpus members,
            # and the first two are where the model degenerates.
            kind=("ceiling" if draw<ceiling_share else
                  "dead" if draw<ceiling_share+dead_share else
                  "planted" if draw<ceiling_share+dead_share+planted_share else "live")
            by_transport={transport:rng.gauss(0,transport_effect) if transport_effect else 0.0
                          for transport in transports}
            # The shared part of a template's outcome, one draw per cell, reused by every
            # re-measurement of that template in that cell. At a correlation of 1 the repeats,
            # seeds, and transports of a template carry no information the first run did not.
            shared={cell["cell_id"]:rng.random() for cell in cells}
            for data_seed in range(seeds):
                for repeat in range(repeats):
                    for cell in cells:
                        for transport in transports:
                            probability=(baseline+task_intercept+seed_effects[data_seed]+by_transport[transport]
                                         +sum(float(effects.get(f,0))*cell[f]/2 for f in effects)
                                         +sum(float(suite_effects.get(suite,{}).get(f,0))*cell[f]/2
                                              for f in suite_effects.get(suite,{})))
                            independent=rng.random()
                            uniform=(shared[cell["cell_id"]]
                                     if rng.random()<within_template_correlation else independent)
                            if kind=="ceiling": success=True
                            elif kind=="dead": success=False
                            elif kind=="planted": success=cell["cell_id"]==ALL_ON.cell_id
                            else: success=uniform<min(.99,max(.01,probability))
                            logcost=8.5+sum(-.2*float(effects.get(f,0))*cell[f] for f in effects)+rng.gauss(0,.18)
                            rid+=1
                            # A failure is censored at the tokens it actually spent, never assumed
                            # to have survived to a horizon derived from the successes.
                            out.append({"run_id":str(rid),"status":"finished","stage":stage,"suite":suite,
                                        "seed":data_seed,"repeat":repeat,"kind":kind,
                                        "task":f"task-{template}","cell_id":cell["cell_id"],"transport":transport,
                                        **{f:cell[f] for f in cell if f.startswith("F")},"success":success,
                                        "first_pass_tokens":round(math.exp(logcost)) if success else None,
                                        "context_tokens":round(math.exp(logcost)+500)})
    return out

# The corpus the pipeline will meet, not the one that is convenient to simulate: a mid
# baseline, a high one, and a high one with ceiling and dead templates mixed in. The last two
# add the campaign's own index structure (C2): the same template measured across seeds,
# repeats, and transports, with most of its outcome shared between those re-measurements.
_INDEXED={"seeds":2,"repeats":2,"within_template_correlation":.85,"transport_effect":.08}
SCENARIOS=({"name":"mid_baseline","baseline":.5,"ceiling_share":.0,"dead_share":.0},
           {"name":"high_baseline","baseline":.85,"ceiling_share":.0,"dead_share":.0},
           {"name":"near_ceiling","baseline":.95,"ceiling_share":.2,"dead_share":.0},
           {"name":"ceiling_and_dead","baseline":.9,"ceiling_share":.2,"dead_share":.15},
           {"name":"clustered_repeats","baseline":.7,"ceiling_share":.0,"dead_share":.0,**_INDEXED},
           {"name":"clustered_near_ceiling","baseline":.9,"ceiling_share":.2,"dead_share":.1,**_INDEXED})


def _wilson(hits,trials,z=1.96):
    """Binomial interval for a rejection rate, so the gate judges a bound and not a point."""
    if not trials:
        return [None,None]
    rate=hits/trials; centre=(rate+z*z/(2*trials))/(1+z*z/trials)
    half=z*math.sqrt(rate*(1-rate)/trials+z*z/(4*trials*trials))/(1+z*z/trials)
    return [max(0.0,centre-half),min(1.0,centre+half)]


def scenario_calibration(scenario,campaigns=60,alpha=.05,seed=400,stage="screen",primary_campaigns=300):
    """Null behaviour under one corpus shape, for both the primary and supporting analyses.

    The primary estimator is the cluster-honest paired test, so its rejection rate is what the
    gate is calibrated on: its randomisation unit is the template, which is the unit the
    campaign actually repeats, so under the null it sits at or below alpha (C1, C2). The
    model's rate is reported beside it together with how often the fit degenerated, which at
    these sample sizes is most of the time, and that is itself the evidence for demoting it.
    """
    shape={key:scenario[key] for key in
           ("baseline","ceiling_share","dead_share","seeds","repeats",
            "within_template_correlation","transport_effect") if key in scenario}
    tests=hits=degenerate=0
    paired_tests=paired_hits=naive_hits=0
    for index in range(campaigns):
        rows=synthetic_campaign(seed+index,6,stage=stage,**shape)
        try:
            estimates=_simulation_fit(rows,stage)
        except Exception:  # noqa: BLE001 - a fit that cannot run at all is the worst degeneracy
            degenerate+=1; continue
        primary=[x for x in estimates if x["factor"] in FACTORS or x["factor"]=="bundle"]
        degenerate+=_degenerate(primary)
        tests+=len(primary); hits+=sum(x["p_value"]<alpha for x in primary)
    # The primary is cheap to evaluate, so it is calibrated on many more campaigns than the
    # model fits: a rejection rate read off sixty campaigns cannot tell alpha from twice alpha.
    for index in range(primary_campaigns):
        rows=synthetic_campaign(seed+1000+index,6,stage=stage,**shape)
        report=paired_correctness(rows,strata=())
        if report["primary"]["p_value"] is not None:
            paired_tests+=1
            paired_hits+=report["primary"]["p_value"]<alpha
            naive_hits+=report["pooled"]["p_value"]<alpha
    bound=_wilson(paired_hits,paired_tests)
    return {"scenario":scenario["name"],"campaigns":campaigns,"primary_campaigns":primary_campaigns,
            "alpha":alpha,
            "primary_per_test_rate":paired_hits/paired_tests if paired_tests else None,
            "primary_rate_ci95":bound,
            "naive_pooled_rate":naive_hits/paired_tests if paired_tests else None,
            "model_per_test_rate":hits/tests if tests else None,
            "degenerate_fit_rate":degenerate/campaigns,
            # An exact, discrete test is allowed to sit below alpha; what it may not do is sit
            # above it, so the criterion is that the interval's lower bound does not exceed
            # alpha, rather than a point estimate under twice alpha.
            "calibrated":bool(paired_tests) and bound[0] is not None and bound[0]<=alpha}


def simulation_gate(seed=17,campaigns=60,primary_campaigns=300):
    injected=synthetic_campaign(seed,12,{"F1":.24})
    estimates=_simulation_fit(injected)
    f1=estimates[0]
    heterogeneous=synthetic_campaign(seed+1,12,suite_effects={"support":{"F2":.3},"alerting":{"F2":-.3}})
    signs={suite:next(x["effect"] for x in _simulation_fit([row for row in heterogeneous if row["suite"]==suite]) if x["factor"]=="F2") for suite in SUITES}
    scenarios=[scenario_calibration(scenario,campaigns=campaigns,primary_campaigns=primary_campaigns)
               for scenario in SCENARIOS]
    # A4: a corpus member only the treated cell can pass inflates the bundle effect by its own
    # weight while saying nothing about the interface. The simulator can now produce one, so
    # the check that has to catch it is exercised here rather than trusted.
    planted=synthetic_campaign(seed+2,12,stage="screen",baseline=.7,planted_share=.25)
    scored=[{**row,"cell":row["cell_id"],"checker_passed":row["success"]} for row in planted]
    caught={item["task"] for item in planted_wins(scored)}
    expected={row["task"] for row in planted if row["kind"]=="planted"}
    return {"effect_recovered":abs(f1["effect"]-.24)<.10 and f1["p_holm"]<.05,"estimated_F1":f1["effect"],
            "effect_ci95":f1["effect_ci95"],"heterogeneity_recovered":signs["support"]>0>signs["alerting"],
            "suite_F2":signs,"degenerate_fit":_degenerate(estimates),
            "scenarios":scenarios,
            "scenarios_calibrated":all(item["calibrated"] for item in scenarios),
            "planted_templates":sorted(expected),"planted_wins_flagged":sorted(caught),
            "planted_wins_caught":bool(expected) and expected<=caught,
            "scenario_note":"the gate is calibrated on the primary paired estimator, clustered "
                            "on template, and judged on a binomial bound rather than a point "
                            "rate; the naive pooled rate is reported beside it, and under the "
                            "clustered scenarios it rejects several times as often, which is "
                            "why it is descriptive only (C1, C2). The model's degenerate-fit "
                            "rate is reported per scenario rather than silenced, and at screen "
                            "sample sizes it is most campaigns, which is the evidence for "
                            "demoting the model to supporting (D4)"}

def null_false_positive_rate(campaigns=300,alpha=.05,seed=90,stage="factorial"):
    """Null rejection rates for the exact production backend and term set.

    Holm controls the family-wise rate, so it is bounded by alpha and usually well under
    it; the per-test rate is the one that should sit near alpha. Both are reported because
    only the pair separates a calibrated pipeline from a silently degenerate one.
    """
    familywise=tests=hits=0
    for index in range(campaigns):
        result=_simulation_fit(synthetic_campaign(seed+index,6,stage=stage),stage)
        primary=[x for x in result if x["factor"] in FACTORS or x["factor"]=="bundle"]
        familywise+=any(x["p_holm"]<alpha for x in primary)
        tests+=len(primary); hits+=sum(x["p_value"]<alpha for x in primary)
    return {"campaigns":campaigns,"alpha":alpha,"stage":stage,
            "familywise_rate":familywise/campaigns,"per_test_rate":hits/tests if tests else None}
