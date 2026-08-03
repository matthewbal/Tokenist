import json

def event_diagnostics(runs,events,recovery_k=3):
    by={str(r.get("run_id",r.get("id"))):r for r in runs}; seq={}
    for e in events: seq.setdefault(str(e.get("run_id")),[]).append(e)
    calls=invalid=recovered=redundant=outputs=passing=wrongsev=overflow=0
    output_tokens_available=False
    for rid,es in seq.items():
        es.sort(key=lambda e:e.get("sequence",0)); seen=set()
        for i,e in enumerate(es):
            calls+=1; result=e.get("result",{}); result=result if isinstance(result,dict) else {}
            bad=bool(e.get("error") or result.get("error") or e.get("valid") is False); invalid+=bad
            if bad and any(not (x.get("error") or (x.get("result") if isinstance(x.get("result"),dict) else {}).get("error")) for x in es[i+1:i+1+recovery_k]): recovered+=1
            response=e.get("response",result); key=json.dumps(response,sort_keys=True,default=str); redundant+=key in seen; seen.add(key)
            if e.get("output_tokens") is not None:
                output_tokens_available=True; outputs+=int(e["output_tokens"])
            passing+=bool(e.get("checker_passed")); wrongsev+=float(e.get("wrong_action_severity",0) or 0); overflow+=bool(e.get("context_overflow"))
    total_tokens=sum(float(r.get("context_tokens",0) or 0) for r in runs); first=sum(float(r.get("first_pass_tokens",0) or 0) for r in runs)
    return {"invalid_call_rate":invalid/calls if calls else None,"error_recovery_rate":recovered/invalid if invalid else None,"redundant_call_rate":redundant/calls if calls else None,"context_efficiency":outputs/passing if passing and output_tokens_available else None,"overshoot_tokens":total_tokens-first,"context_overflow_rate":overflow/len(runs) if runs else None,"wrong_action_severity":wrongsev}

def startup_race_rate(runs, attempts):
    """MCP startup races per transport arm, reported as a rate and never as an absence.

    The retry re-runs in place, so without its own attempt row a raced run is indistinguishable
    from a clean one. The race conditions on the model answering before its server connects, so
    it sits inside the transport contrast rather than outside it as a nuisance.
    """
    races = {}
    for attempt in attempts:
        if str(attempt.get("outcome")) == "mcpNotStarted":
            races[str(attempt.get("run_id"))] = races.get(str(attempt.get("run_id")), 0) + 1
    arms = {}
    for run in runs:
        arm = arms.setdefault(str(run.get("transport")), {"runs": 0, "raced_runs": 0, "races": 0})
        arm["runs"] += 1
        count = races.get(str(run.get("run_id")), 0)
        arm["raced_runs"] += bool(count)
        arm["races"] += count
    return [{"transport": name, **value,
             "raced_run_rate": value["raced_runs"] / value["runs"] if value["runs"] else None}
            for name, value in sorted(arms.items())]


def probe_brier(probes):
    groups={}
    for p in probes:
        prob=p.get("probability_true",p.get("probability")); truth=p.get("truth",p.get("outcome")); parsed=p.get("parse_success",prob is not None)
        key=(str(p.get("suite",p.get("suite_id","pooled"))),str(p.get("condition",p.get("cell_id","unknown"))),str(p.get("kind",p.get("relevance","relevant"))))
        g=groups.setdefault(key,{"offered":0,"parsed":0,"losses":[]}); g["offered"]+=1
        if parsed and prob is not None and truth is not None: g["parsed"]+=1; g["losses"].append((float(prob)-int(truth))**2)
    return [{"suite":k[0],"condition":k[1],"proposition_group":k[2],"completion_rate":g["parsed"]/g["offered"],"mean_brier":sum(g["losses"])/len(g["losses"]) if g["losses"] else None,"n_valid":len(g["losses"])} for k,g in sorted(groups.items())]
