import html
import json
from pathlib import Path
from .design_matrix import endpoint_coverage, preregistration_snapshot
from .cost import cost_units, paired_cost
from .decomposition import positive_reading
from .diagnostics import event_diagnostics, probe_brier, startup_race_rate
from .effort import paired_effort
from .exposure import composition_report, exposure_report, untested_by_stratum
from .models import analyze_effects, cost_on_always_passing_templates, power_reanalysis, restricted_mean_cost, success_at_budget

def build_results(campaign,tau,backend="mixed",preregistration=None,feasibility=None):
    runs=campaign["runs"]
    tau=float(tau)
    cells={}
    for r in runs: cells.setdefault(str(r.get("cell_id","unknown")),[]).append(r)
    exposure_rows=campaign.get("factor_exposure",[])
    snapshot=preregistration or preregistration_snapshot()
    result=_results(campaign,runs,cells,tau,backend,exposure_rows,snapshot)
    # 5.1: a positive headline is only readable beside the templates that produced it, so the
    # decomposition and the discounted confirmatory estimate are built here and not on request.
    result["positive_reading"]=positive_reading(runs,snapshot,feasibility or campaign.get("feasibility"))
    _label_families(result["effects"],snapshot,result["factor_exposure"])
    # The reporting rule, applied to the report itself: a pre-registered endpoint is either
    # estimated here or recorded as omitted with a reason. Stage 1's probe and its
    # success@budget curves simply disappeared, which is what this makes impossible.
    result["endpoint_coverage"]=endpoint_coverage(snapshot,result)
    return result

def _label_families(effects,snapshot,exposure=None):
    """Mark every estimate confirmatory or exploratory, as the snapshot declared.

    D4: per-shape leads steered the programme without ever entering a correction. The label
    now travels with the estimate, so an exploratory number cannot reach a summary table
    without saying what it is.

    C4: the same is true of the dose. Tested-versus-untested was judged campaign-wide while the
    estimates that carried the narrative were per shape, so a factor that fired on every error
    recovery run and on no retrieval run read as tested in both. Every stratum estimate is now
    labelled from the dose measured inside its own stratum.
    """
    unexposed=untested_by_stratum(exposure or {})
    multiplicity=snapshot.get("multiplicity") or {}
    nominated={tuple(item) if isinstance(item,(list,tuple)) else (item,)
               for item in multiplicity.get("nominated_shape_cells",())}
    family=list(snapshot.get("primary_family",()))
    for item in effects.get("pooled",{}).get("success",[]) + effects.get("pooled",{}).get("log_cost_successes",[]):
        item["family"]="confirmatory" if item["factor"] in family or item["factor"]=="bundle" else "supporting"
    for layer,key in (("per_shape","shape"),("per_suite","suite")):
        for level,entry in (effects.get(layer) or {}).items():
            missing=unexposed.get((key,level),[])
            entry["unexposed_factors"]=missing
            for estimates in (entry.get("success") or [],entry.get("log_cost") or []):
                for item in estimates:
                    nominated_here=(level,item["factor"]) in nominated or (level,) in nominated
                    item["family"]="confirmatory (nominated)" if nominated_here and key=="shape" else "exploratory"
                    _label_stratum_exposure(item,missing,key,level)
            entry["family"]="confirmatory (nominated)" if (level,) in nominated else "exploratory"
    _label_paired_strata(effects.get("primary_correctness"),unexposed)
    effects["family_rules"]={"primary_family":family,
                             "cross_shape_rule":multiplicity.get("cross_shape_rule"),
                             "labelling_rule":multiplicity.get("labelling_rule"),
                             "nominated_shape_cells":multiplicity.get("nominated_shape_cells",[])}
    if effects.get("primary_correctness"):
        effects["primary_correctness"]["family"]="confirmatory"
    return effects

def _factors_behind(factor):
    """Which factors a term's dose depends on. `bundle` moves all six at once."""
    if factor=="bundle": return [f"F{i}" for i in range(1,7)]
    return [part for part in factor.split(":") if part.startswith("F")]

def _label_stratum_exposure(item,missing,stratum,level):
    """Hold one stratum estimate to the dose measured inside that stratum."""
    behind=[f for f in _factors_behind(item["factor"]) if f in missing]
    item["untested_in_stratum"]=bool(behind)
    if not behind: return item
    item["untested_factors_in_stratum"]=behind
    item["exposure_verdict"]=(f"untested in this {stratum} ({level}): "
                              f"{', '.join(behind)} carried no dose here, so this estimate is not "
                              "evidence of absence and may not be quoted as confirmatory or steering")
    item["family"]="untested in this stratum"
    return item

def _label_paired_strata(paired,unexposed):
    """The paired primary's own stratum panels, labelled by the same rule."""
    if not paired: return paired
    for key,layer in (paired.get("by") or {}).items():
        for level,entry in layer.items():
            missing=unexposed.get((key,level),[])
            entry["unexposed_factors"]=missing
            entry["untested_in_stratum"]=bool(missing)
            if missing:
                entry["exposure_verdict"]=(f"untested in this {key} ({level}): the bundle contrast "
                                           f"here moved {', '.join(missing)} by no measurable dose")
    return paired

def _results(campaign,runs,cells,tau,backend,exposure_rows,snapshot):
    return {"preregistration":snapshot,
            # Work done, beside tokens spent. The count was recorded from the first campaign
            # and was never declared, so it could only ever have been reported as something
            # someone noticed afterwards.
            "paired_effort":paired_effort(runs),
            # Read before the effects, not after: an effect estimate for a factor whose
            # exposure is near zero is a statement about a treatment that never happened.
            "factor_exposure":exposure_report(runs,exposure_rows),
            "composition":composition_report(runs,exposure_rows),
            "effects":analyze_effects(runs,backend=backend,tau=tau),"paired_cost":paired_cost(runs,tau),"power_reanalysis":power_reanalysis(runs) if any(r.get("stage")=="screen" for r in runs) else None,"per_cell":[{"cell_id":c,"n":len(rs),"success_rate":sum(bool(r.get("success",r.get("checker_passed"))) for r in rs)/len(rs),"restricted_mean":restricted_mean_cost(rs,tau)["restricted_mean"]} for c,rs in sorted(cells.items())],"success_at_budget":success_at_budget(runs),"cost_units":cost_units(runs),"restricted_mean_cost":restricted_mean_cost(runs,tau),"cost_unconditioned_subset":cost_on_always_passing_templates(runs,tau),"knowledge_probe":probe_brier(campaign.get("knowledge_probes",[])),"diagnostics":event_diagnostics(runs,campaign.get("events",[])),"startup_race_rate":startup_race_rate(runs,campaign.get("attempt_outcomes",[]))}

def export_report(campaign,directory,tau,backend="mixed",preregistration=None,feasibility=None):
    """Write viewer JSON fast paths and a self-contained, no-CDN HTML report."""
    out=Path(directory); out.mkdir(parents=True,exist_ok=True); result=build_results(campaign,tau,backend,preregistration,feasibility)
    for name,value in (("analysis.json",result),("effect_estimates.json",result["effects"]),("per_cell.json",result["per_cell"]),("preregistration.json",result["preregistration"]),("factor_exposure.json",result["factor_exposure"]),("composition.json",result["composition"]),("endpoint_coverage.json",result["endpoint_coverage"]),("positive_reading.json",result["positive_reading"])): (out/name).write_text(json.dumps(value,indent=2,sort_keys=True),encoding="utf-8")
    payload=html.escape(json.dumps(result,indent=2,sort_keys=True))
    effects=result["effects"]["pooled"]["success"]
    marks="".join(f'<text x="5" y="{25+i*28}">{e["factor"]}</text><line x1="{200+60*(e["coefficient_ci95"][0])}" x2="{200+60*(e["coefficient_ci95"][1])}" y1="{20+i*28}" y2="{20+i*28}"/><circle cx="{200+60*e["estimate"]}" cy="{20+i*28}" r="4"/>' for i,e in enumerate(effects))
    plot=f'<svg role="img" aria-label="Pooled success effects and 95 percent confidence intervals" viewBox="0 0 420 190"><style>line{{stroke:#246}}circle{{fill:#d33}}text{{font:12px system-ui}}</style><line x1="200" x2="200" y1="0" y2="185"/>{marks}</svg>'
    # 1.5h: the divergences from surveyed practice print in the report, not only in the snapshot
    # JSON. A dose is a distance from practice, and a caveat a reader has to go and find is not one.
    notes="".join(f"<li>{html.escape(note)}</li>" for note in result["preregistration"].get("surveyed_practice_notes",()))
    fixed="".join(f"<tr><td>{html.escape(item['cell_id'])}</td><td>{html.escape(item['transport'])}</td>"
                  f"<td>{item['fixed_cost']['surface_declared_tokens']:.0f}</td>"
                  f"<td>{item['fixed_cost']['surface_briefing_tokens']:.0f}</td>"
                  f"<td>{(item['compaction_ratio_tokens'] or 0):.2f}</td>"
                  f"<td>{(item['hint_share_of_rendered_bytes'] or 0):.1%}</td></tr>"
                  for item in result["factor_exposure"].get("per_cell",()))
    # Work done, printed rather than left in the JSON. A secondary endpoint a reader has to go
    # and find is the same failure as an omitted one.
    effort=result["paired_effort"] or {}
    effort_cells=effort.get("per_cell") or {}
    def _cell_mean(measure,cell):
        return next((item["mean"] for item in effort_cells.get(measure,()) if item["cell_id"]==cell),None)
    effort_rows="".join(f"<tr><td>{html.escape(panel['measure'])}</td>"
                   f"<td>{(_cell_mean(panel['measure'],'F000000') or 0):.2f}</td>"
                   f"<td>{(_cell_mean(panel['measure'],'F111111') or 0):.2f}</td>"
                   f"<td>{panel['difference']['estimate']:+.2f}</td>"
                   f"<td>{panel['difference']['ci95'][0]:+.2f} to {panel['difference']['ci95'][1]:+.2f}</td>"
                   f"<td>{(panel['log_ratio']['ratio'] or 0):.3f}</td>"
                   f"<td>{panel['n_pairs']}</td></tr>"
                   for panel in effort.get("measures",())
                   if panel["difference"]["estimate"] is not None)
    reading=result["positive_reading"]
    moved="".join(f"<tr><td>{html.escape(item['template'])}</td><td>{item['untreated_passes']}/{item['n_pairs']}</td>"
                  f"<td>{item['treated_passes']}/{item['n_pairs']}</td><td>{item['direction']}</td>"
                  f"<td>{html.escape('; '.join(reading['discounted_templates'].get(item['template'], [])) or '-')}</td></tr>"
                  for item in reading["template_flips"] if item["direction"] != "none"
                  or item["template"] in reading["discounted_templates"])
    body="""<!doctype html><meta charset=utf-8><title>Tokenist analysis</title><style>body{font:14px system-ui;max-width:1100px;margin:auto;padding:2rem}table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:.35rem}pre{white-space:pre-wrap}h1{color:#243b53}svg{width:100%;max-width:700px}</style><h1>Tokenist campaign analysis</h1><p>Effect estimates include 95% confidence intervals and Holm-corrected p-values. Cost effects condition on success; restricted means include right-censored failures.</p><h2>Pooled success effects</h2>"""+plot+(
        "<h2>What moved, and what the discount rule takes out</h2>"
        f"<p>{html.escape(str(reading['rule'] or ''))}</p>"
        f"<p>{html.escape(reading['reading'])}</p>"
        "<table><tr><th>template</th><th>untreated</th><th>treated</th><th>moved</th>"
        "<th>discounted because</th></tr>"+moved+"</table>"
        f"<p>Confirmatory (discounted): {reading['confirmatory']['estimate']}, "
        f"all templates (descriptive): {reading['all_templates']['estimate']}. "
        f"{html.escape(str(reading['provenance_caveat'] or ''))}</p>") + (
        "<h2>Work done: tool calls</h2>"
        f"<p>{html.escape(str(effort.get('role','not estimable in this campaign: no run pairs carried the count')))}</p>"
        "<table><tr><th>measure</th><th>all-off mean</th><th>all-on mean</th><th>paired difference</th>"
        "<th>95% interval</th><th>ratio</th><th>pairs</th></tr>"+effort_rows+"</table>"
        "<h2>Doses against surveyed practice</h2><ul>"+notes+"</ul>"
        "<h2>Fixed costs per arm, and the two units</h2><table><tr><th>cell</th><th>transport</th>"
        "<th>declared schema tokens</th><th>briefing tokens</th><th>compaction ratio (tokens)</th>"
        "<th>hint share of rendered bytes</th></tr>"+fixed+"</table>"
        "<h2>Per-suite panels, cost/correctness frontier, and diagnostics</h2><pre>"+payload+"</pre>")
    (out/"report.html").write_text(body,encoding="utf-8"); return result
