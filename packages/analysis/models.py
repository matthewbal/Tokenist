"""Primary analyses over normalized campaign run dictionaries."""
from __future__ import annotations
import math
from statistics import NormalDist
from .cost import rate_weighted_context_tokens
from .paired import paired_correctness
from .statistics import holm, regress

FACTORS=tuple(f"F{i}" for i in range(1,7))
def _v(r,k):
    if k == "bundle": return 1 if all(_v(r,f)==1 for f in FACTORS) else -1
    if k == "transport": return 1 if str(r.get("transport","mcp")).lower()=="cli" else -1
    if ":" in k:
        left,right=k.split(":",1); return _v(r,left)*_v(r,right)
    v=r.get(k,r.get(k.lower()))
    return (1 if v in (True,1,"1","true","on") else -1)
def _success(r): return int(bool(r.get("success",r.get("checker_passed",False))))
def _terms(stage):
    # The screen's pre-registered model is bundle by transport including their interaction,
    # which is the term that answers whether the guidelines pay off more over one transport
    # than the other. See docs/modules/analysis.md section 3a. The shakeout is a smoke test
    # and is never reported, so it stays on the two main effects.
    if stage == "screen": return ("bundle","transport","bundle:transport")
    if stage == "shakeout": return ("bundle","transport")
    if stage == "tier": return ("bundle",)
    if stage == "factorial": return FACTORS
    if stage == "transport": return (*FACTORS,"transport",*(f"{factor}:transport" for factor in FACTORS))
    raise ValueError(f"unsupported analysis stage: {stage}")
def _matrix(rows,terms):
    tasks=sorted({f"{r.get('suite',r.get('suite_id','unknown'))}/{r.get('seed',0)}/{r.get('task',r.get('task_id','unknown'))}" for r in rows})
    # Fixed strata are a valid fallback approximation to random intercepts.
    x=[]
    for r in rows:
        task=f"{r.get('suite',r.get('suite_id','unknown'))}/{r.get('seed',0)}/{r.get('task',r.get('task_id','unknown'))}"
        x.append([1]+[_v(r,term) for term in terms]+[int(task==t) for t in tasks[1:]])
    return x
def _exp(x):
    """Ratios from a separated fit are unbounded; report infinity rather than crashing."""
    try: return math.exp(x)
    except OverflowError: return math.inf
def _estimates(terms, values, logistic):
    raw=[]
    for term,(b,se,p) in zip(terms,values):
        lo,hi=b-1.96*se,b+1.96*se
        raw.append({"factor":term,"estimate":b,"coefficient_ci95":[lo,hi],"effect_size":"odds_ratio" if logistic else "token_ratio","effect":_exp(2*b),"effect_ci95":[_exp(2*lo),_exp(2*hi)],"p_value":p,"p_holm":None})
    primary=[index for index,item in enumerate(raw) if item["factor"] in FACTORS or item["factor"]=="bundle"]
    for index,adjusted in zip(primary,holm([raw[index]["p_value"] for index in primary])): raw[index]["p_holm"]=adjusted
    return raw
def _fit_fixed(rows,outcome,logistic,terms):
    vals=regress(_matrix(rows,terms),[outcome(r) for r in rows],logistic)
    raw=_estimates(terms,vals[1:1+len(terms)],logistic)
    # Same labelling as the mixed fit: a model row is supporting evidence and says so, and
    # carries what is known about its fit. Fixed strata cannot hit a variance boundary.
    for item in raw:
        item["fit"]={"converged":True,"group_variance":None,"warnings":[],"singular_random_effect":False,
                     "note":"fixed task strata rather than random intercepts"}
        item["supporting_only"]=True
    return raw

def _fit_mixed(rows, outcome, logistic, terms):
    """Fit the pre-registered random-intercept model with statsmodels."""
    import pandas as pd
    import statsmodels.formula.api as smf

    records=[]
    for row in rows:
        records.append({"outcome":outcome(row), "suite":str(row.get("suite",row.get("suite_id","unknown"))),
                        "group":f"{row.get('suite',row.get('suite_id','unknown'))}/{row.get('seed',0)}/{row.get('task',row.get('task_id','unknown'))}",
                        **{term.replace(":","_x_"):_v(row,term) for term in terms}})
    frame=pd.DataFrame.from_records(records)
    columns=[term.replace(":","_x_") for term in terms]
    formula="outcome ~ " + " + ".join((*columns,"C(suite)"))
    model=smf.mixedlm(formula,frame,groups=frame["group"])
    # Warnings are counted, not silenced: a fit whose variance component sits on its boundary
    # produced the zero-width retrieval interval Stage 1 published as a clean row (D2).
    import warnings as _warnings
    with _warnings.catch_warnings(record=True) as caught:
        _warnings.simplefilter("always")
        try:
            result=model.fit(reml=False,method="lbfgs",disp=False)
        except (ValueError, ArithmeticError):
            result=model.fit(reml=False,method="powell",disp=False)
    messages=[str(item.message) for item in caught]
    diagnostics={"converged":bool(getattr(result,"converged",True)),
                 "group_variance":float(result.cov_re.iloc[0,0]) if getattr(result,"cov_re",None) is not None else None,
                 "warnings":messages}
    diagnostics["singular_random_effect"]=bool(diagnostics["group_variance"] is not None
                                               and diagnostics["group_variance"]<1e-8) or any(
        "boundary" in message.lower() for message in messages)
    values=[(float(result.params[column]),float(result.bse[column]),float(result.pvalues[column])) for column in columns]
    # Success uses a linear-probability mixed model, so report on/off risk differences.
    raw=_estimates(terms,values,False)
    if logistic:
        for item in raw:
            item["effect_size"]="risk_difference"; item["effect"]=2*item["estimate"]
            item["effect_ci95"]=[2*x for x in item["coefficient_ci95"]]
    for item in raw:
        item["fit"]=dict(diagnostics)
        item["supporting_only"]=True
    return raw

def _fit(rows,outcome,logistic,backend,terms):
    if backend == "mixed": return _fit_mixed(rows,outcome,logistic,terms)
    if backend == "fixed": return _fit_fixed(rows,outcome,logistic,terms)
    raise ValueError(f"unknown analysis backend: {backend}")

def analyze_effects(runs, *, backend="mixed", stage=None, tau=None):
    # `failed` is a harness/infrastructure outcome, not an agent failure, so it is
    # excluded rather than scored as a zero. `timedOut` is a genuine agent failure.
    finished=[r for r in runs if str(r.get("status","finished")) in ("finished","timedOut")]
    stages={r.get("stage") for r in finished if r.get("stage")}
    if stage is None:
        if len(stages)>1: raise ValueError("refusing to pool campaign stages")
        stage=next(iter(stages),"factorial")
    terms=_terms(stage)
    # A shakeout where nothing (or everything) passes separates the fit perfectly. That is
    # a finding about the campaign, not an estimate, so it is reported as an empty family.
    outcomes={_success(r) for r in finished}
    notes=[] if len(outcomes)>1 else ["success outcome has no variation; no effect is estimable"]
    success=_fit(finished,_success,True,backend,terms) if len(outcomes)>1 else []
    paid=[r for r in finished if _success(r) and r.get("first_pass_tokens") is not None and float(r["first_pass_tokens"])>0]
    cost=_fit(paid,lambda r:math.log(float(r["first_pass_tokens"])),False,backend,terms) if paid else []
    # C5: the only per-factor cost estimator was the one conditioned on success, which is a
    # post-treatment variable. This one runs over every finished run in the primary unit with
    # the censoring rule applied, so a cell that fails the hard tasks cannot look cheap by
    # having spent nothing on them.
    horizon=float(tau) if tau else None
    weighted=[r for r in finished if rate_weighted_context_tokens(r) is not None] if horizon else []
    rate_weighted=_fit(weighted,lambda r:math.log(max(1.0,min(rate_weighted_context_tokens(r),horizon))),
                       False,backend,terms) if weighted else []
    suites=_stratify(finished,"suite",backend,terms,fallback="suite_id")
    # Correctness is reported per task shape as well as pooled, because the shapes do not
    # share a baseline: the retrieval templates sit near ceiling, where the pre-registered
    # +0.15 cannot arise arithmetically, and pooling them in would pull any real effect on
    # the other shapes toward zero while looking like evidence of absence. Pre-registered
    # before Stage 1 data existed, on a Stage 0 measurement over every template in both cells.
    shapes=_stratify(finished,"shape",backend,terms)
    # The primary correctness estimate on a two-cell stage is the paired one clustered on
    # template, because the design is paired by construction, its pairs repeat within a
    # template, and the model's intervals are not trustworthy at these sample sizes (D2, C1).
    # The model stays, labelled as supporting, with its fit state.
    paired = paired_correctness(finished) if stage in ("screen","tier","shakeout") else None
    return {"backend":backend,"stage":stage,"notes":notes,
            "primary_correctness":paired,
            "pooled":{"success":success,"log_cost_successes":cost,
                      "log_rate_weighted_context_censored":rate_weighted},
            "per_suite":suites,"per_shape":shapes,
            "model_role":"supporting; the cluster-honest paired estimate is primary for "
                         "correctness on two-cell stages, and every model row carries its "
                         "convergence state",
            "cost_primary":"paired_cost on two-cell stages and "
                           "log_rate_weighted_context_censored on factorial stages, both over "
                           "all runs in the primary unit with the censoring rule applied; "
                           "log_cost_successes conditions on success and is descriptive",
            "cost_censoring_note":"log-cost conditions on success, which is informative "
                                  "censoring: a cell that fails the hard tasks looks cheap. The "
                                  "all-runs restricted mean is the primary cost endpoint, and "
                                  "cost is also reported on templates that pass in every arm, "
                                  "where no conditioning is needed"}

def _stratify(finished,key,backend,terms,fallback=None):
    """Fit the same model inside each level of one grouping, reporting failures per level."""
    out={}
    levels={r.get(key,r.get(fallback) if fallback else None) for r in finished}
    for level in sorted(l for l in levels if l is not None):
        rs=[r for r in finished if r.get(key,r.get(fallback) if fallback else None)==level]
        try:
            if len({_success(r) for r in rs})<2: raise ValueError("success outcome has no variation; no effect is estimable")
            out[str(level)]={"n":len(rs),"success":_fit(rs,_success,True,backend,terms),
                             "log_cost":_fit([r for r in rs if _success(r) and r.get("first_pass_tokens")],
                                             lambda r:math.log(float(r["first_pass_tokens"])),False,backend,terms)}
        except ValueError as e: out[str(level)]={"n":len(rs),"error":str(e)}
    return out

def success_at_budget(runs,budgets=None):
    vals=sorted({float(r["first_pass_tokens"]) for r in runs if _success(r) and r.get("first_pass_tokens") is not None})
    budgets=list(budgets) if budgets is not None else vals
    return [{"budget":b,"success_rate":sum(_success(r) and r.get("first_pass_tokens") is not None and float(r["first_pass_tokens"])<=b for r in runs)/len(runs)} for b in budgets] if runs else []
def cost_on_always_passing_templates(runs,tau):
    """Cost where no conditioning is needed: templates every arm solved.

    The success-conditioned ratio is informative censoring in the direction that flatters a
    cell which fails the hard tasks. On the templates that pass in every arm, the comparison
    has nothing to condition on, so it is reported beside the restricted mean (D3).
    """
    by_template={}
    for row in runs:
        key=(str(row.get("suite","")),str(row.get("task","")))
        by_template.setdefault(key,[]).append(row)
    always=[key for key,group in by_template.items() if group and all(_success(r) for r in group)]
    kept=[row for row in runs if (str(row.get("suite","")),str(row.get("task",""))) in always]
    cells={}
    for row in kept: cells.setdefault(str(row.get("cell",row.get("cell_id","unknown"))),[]).append(row)
    return {"n_templates":len(always),"n_runs":len(kept),
            "templates":[f"{suite}.{task}" for suite,task in sorted(always)],
            "per_cell":[{"cell_id":cell,"n":len(rows),
                         "mean_first_pass_tokens":sum(float(r["first_pass_tokens"]) for r in rows
                                                      if r.get("first_pass_tokens"))/max(1,sum(
                             1 for r in rows if r.get("first_pass_tokens")))}
                        for cell,rows in sorted(cells.items())]}

def restricted_mean_cost(runs,tau):
    """Kaplan-Meier restricted mean token time to checker success."""
    observations=[]
    for row in runs:
        event=bool(_success(row) and row.get("first_pass_tokens") is not None)
        value=row.get("first_pass_tokens") if event else row.get("context_tokens",tau)
        observations.append((min(float(value),float(tau)),event and float(value)<=tau))
    if not observations: return {"tau":tau,"restricted_mean":None,"n":0,"censored":0}
    if max(value for value,_ in observations)<tau: raise ValueError("tau exceeds observed follow-up")
    survival=1.0; area=0.0; previous=0.0; at_risk=len(observations)
    for time in sorted({value for value,_ in observations if value<tau}):
        area+=(time-previous)*survival
        events=sum(event and value==time for value,event in observations)
        censored=sum(not event and value==time for value,event in observations)
        if at_risk: survival*=1-events/at_risk
        at_risk-=events+censored; previous=time
    area+=(tau-previous)*survival
    return {"tau":tau,"restricted_mean":area,"n":len(observations),"censored":sum(not event for _,event in observations)}

def power_reanalysis(runs, alpha=.05, power=.8):
    """Stage 1 two-arm approximation used before committing Stage 2 sample size."""
    n=len(runs); rate=sum(_success(row) for row in runs)/n if n else 0.5
    per_arm=max(1,n/2); normal=NormalDist()
    critical=normal.inv_cdf(1-alpha/2)+normal.inv_cdf(power)
    detectable=critical*math.sqrt(2*rate*(1-rate)/per_arm)
    return {"n":n,"observed_success_rate":rate,"alpha":alpha,"power":power,"minimum_detectable_risk_difference":detectable}
