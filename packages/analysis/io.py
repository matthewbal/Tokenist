"""Defensive campaign.sqlite reader tolerant of additive harness schema changes."""
import json
import sqlite3


def load_campaign(path):
    db=sqlite3.connect(path); db.row_factory=sqlite3.Row
    tables={r[0] for r in db.execute("select name from sqlite_master where type='table'")}
    if "runs" not in tables: raise ValueError("campaign database has no runs table")
    def rows(name): return [dict(x) for x in db.execute(f'SELECT * FROM "{name}"')] if name in tables else []
    runs=rows("runs"); byid={str(r.get("run_id",r.get("id"))):r for r in runs}
    for item in rows("usage"):
        byid.get(str(item.get("run_id")),{}).update(item)
    for item in rows("checker_evals"):
        run = byid.get(str(item.get("run_id")), {})
        if item.get("passed") and (run.get("first_pass_call_index") is None or item.get("call_index", 0) < run["first_pass_call_index"]):
            run["first_pass_call_index"] = item.get("call_index")
            run["first_pass_tokens"] = item.get("token_count")
    for run in runs:
        run["cell_id"] = run.get("cell_id", run.get("cell"))
        run["success"] = bool(run.get("success", run.get("checker_passed", False)))
        factors = run.get("factors")
        if isinstance(factors, str):
            try: factors = json.loads(factors)
            except ValueError: factors = {}
        if isinstance(factors, dict):
            names = ("compaction", "aggregation", "summaries", "actionable_errors", "hints", "progressive_disclosure")
            for index, name in enumerate(names, 1): run[f"F{index}"] = 1 if factors.get(name) else -1
    events=rows("events")
    for e in events:
        for key in ("record","payload","data"):
            if isinstance(e.get(key),str):
                try: e.update(json.loads(e[key]))
                except (ValueError,TypeError): pass
    probes=[]
    for probe in rows("knowledge_probes"):
        try: truths=json.loads(probe.get("truths_json","[]"))
        except (TypeError,ValueError): truths=[]
        try: probabilities=json.loads(probe.get("probabilities_json") or "null")
        except (TypeError,ValueError): probabilities=None
        probability_by_id={str(item.get("id",index)):item.get("probability_true") for index,item in enumerate(probabilities or [])} if isinstance(probabilities,list) else {}
        for index, proposition in enumerate(truths if isinstance(truths,list) else []):
            identity=str(proposition.get("id",index)); probability=probability_by_id.get(identity)
            probes.append({"run_id":probe.get("run_id"),"suite":byid.get(str(probe.get("run_id")),{}).get("suite"),
                           "condition":byid.get(str(probe.get("run_id")),{}).get("cell"),
                           "kind":proposition.get("kind",proposition.get("relevance","relevant")),
                           "truth":proposition.get("truth"),"probability_true":probability,
                           "parse_success":probe.get("parse_status")=="parsed" and probability is not None})
    exposure=rows("factor_exposure")
    attempts=rows("attempt_outcomes")
    meta=rows("meta")
    # Never pool a stage across code/generator versions.
    for key in ("interface_hash","generator_version"):
        groups={}
        for r in runs:
            if r.get(key) is not None: groups.setdefault((r.get("stage"),r.get("suite")),set()).add(r[key])
        if any(len(v)>1 for v in groups.values()): raise ValueError(f"refusing to aggregate stage across {key} changes")
    db.close(); return {"runs":runs,"events":events,"knowledge_probes":probes,"meta":meta,
                        "factor_exposure":exposure,"attempt_outcomes":attempts}
