"""Static JSON exports for the viewer.

The viewer is a static site with no server and no WASM database. Everything it needs is
written here as plain JSON: three small index files it loads up front, and one file per
run holding that run's whole evidence trail, fetched only when someone drills into it.
The campaign sqlite stays the source of truth and is published alongside; this is the
read path, not a second copy of the schema.

One file per run is what makes the site scale. A campaign's sqlite passes GitHub's 100 MB
limit somewhere inside the factorial, and a single-file database would have to be fetched
whole before the first page could render either way.
"""
import json
from pathlib import Path

from .store import CampaignStore

# Enough to filter, sort, and rank a run list without fetching a single run detail.
_INDEX_COLUMNS = """run_id,suite,seed,task,shape,cell,transport,repeat,model,stage,status,attempts,
    wall_seconds,checker_passed,first_pass_tokens,first_pass_call_index,context_tokens,tool_calls"""


def _write(target: Path, name: str, value) -> Path:
    path = target / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    return path


def _rows(store: CampaignStore, sql: str, *args) -> list[dict]:
    return [dict(row) for row in store.db.execute(sql, args)]


def export_campaign(store: CampaignStore, directory=None):
    target = Path(directory or store.path.parent)
    target.mkdir(parents=True, exist_ok=True)
    meta = {key: value for key, value in store.db.execute("SELECT key,value FROM meta")}

    runs = _rows(store, f"SELECT {_INDEX_COLUMNS} FROM runs ORDER BY run_id")
    usage = {row["run_id"]: row for row in _rows(store, "SELECT * FROM usage")}
    for run in runs:
        run["imputed_cost_usd"] = (usage.get(run["run_id"]) or {}).get("imputed_cost_usd")

    cells = _rows(store, """SELECT cell,transport,count(*) runs,
            sum(status='finished') finished, sum(coalesce(checker_passed,0)) passed,
            avg(wall_seconds) mean_wall_seconds, avg(context_tokens) mean_context_tokens,
            avg(tool_calls) mean_tool_calls
        FROM runs GROUP BY cell,transport ORDER BY cell,transport""")
    cost = {(row["cell"], row["transport"]): row for row in _rows(store, """
        SELECT r.cell,r.transport,sum(u.imputed_cost_usd) imputed_cost_usd,
               avg(u.imputed_cost_usd) mean_imputed_cost_usd
        FROM usage u JOIN runs r USING(run_id) WHERE u.usage_parsed=1
        GROUP BY r.cell,r.transport""")}
    # Exposure travels with the cell it belongs to, so a reader cannot see an effect
    # estimate without seeing whether the treatment behind it ever rendered.
    doses: dict[tuple[str, str], dict[str, int]] = {}
    for row in _rows(store, """SELECT r.cell,r.transport,f.metric,sum(f.value) total
            FROM factor_exposure f JOIN runs r USING(run_id) GROUP BY r.cell,r.transport,f.metric"""):
        doses.setdefault((row["cell"], row["transport"]), {})[row["metric"]] = row["total"]
    for cell in cells:
        match = cost.get((cell["cell"], cell["transport"]), {})
        cell["imputed_cost_usd"] = match.get("imputed_cost_usd")
        cell["mean_imputed_cost_usd"] = match.get("mean_imputed_cost_usd")
        cell["exposure"] = doses.get((cell["cell"], cell["transport"]), {})

    overview = {"total": len(runs), "counts": store.counts(), "meta": meta,
                "suites": sorted({run["suite"] for run in runs}),
                "cells": sorted({run["cell"] for run in runs}),
                "transports": sorted({run["transport"] for run in runs}),
                "models": sorted({run["model"] for run in runs}),
                "by_suite": _rows(store, """SELECT suite,cell,count(*) runs,sum(coalesce(checker_passed,0)) passed
                    FROM runs WHERE status='finished' GROUP BY suite,cell ORDER BY suite,cell"""),
                "by_task": _rows(store, """SELECT suite,task,shape,cell,count(*) runs,sum(coalesce(checker_passed,0)) passed
                    FROM runs WHERE status='finished' GROUP BY suite,task,cell ORDER BY suite,task,cell"""),
                # Shapes do not share a baseline, so a pooled pass rate hides which of them
                # had room to move at all. See packages/analysis/models.py.
                "by_shape": _rows(store, """SELECT shape,cell,count(*) runs,sum(coalesce(checker_passed,0)) passed,
                        avg(context_tokens) mean_context_tokens
                    FROM runs WHERE status='finished' AND shape IS NOT NULL
                    GROUP BY shape,cell ORDER BY shape,cell"""),
                "shapes": sorted({run["shape"] for run in runs if run["shape"]}),
                "usage_unparsed": store.db.execute("SELECT count(*) FROM usage WHERE usage_parsed=0").fetchone()[0]}

    written = [_write(target, "overview.json", overview),
               _write(target, "runs.json", runs),
               _write(target, "cells.json", cells)]
    written.extend(_export_run(store, target, run["run_id"]) for run in runs)
    return tuple(written)


def _export_run(store: CampaignStore, target: Path, run_id: str) -> Path:
    run = dict(store.db.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone())
    snapshot = run.pop("final_snapshot", None)
    run["factors"] = json.loads(run["factors"]) if run.get("factors") else None
    detail = {
        "run": run,
        # The snapshot is a canonical text dump, so it survives JSON as-is and stays diffable.
        "final_snapshot": snapshot.decode("utf-8") if isinstance(snapshot, bytes) else snapshot,
        "usage": next((dict(row) for row in store.db.execute("SELECT * FROM usage WHERE run_id=?", (run_id,))), None),
        "attempts": _rows(store, "SELECT attempt,outcome,started_at,finished_at,exit_code,detail "
                                 "FROM attempt_outcomes WHERE run_id=? ORDER BY attempt", run_id),
        "checker_evals": _rows(store, "SELECT call_index,passed,token_count FROM checker_evals "
                                      "WHERE run_id=? ORDER BY call_index", run_id),
        "factor_exposure": dict(store.db.execute(
            "SELECT metric,value FROM factor_exposure WHERE run_id=? ORDER BY metric", (run_id,))),
        # Each event holds the call and the response rendered exactly as the agent saw it,
        # which is what makes a cell's interface inspectable rather than merely described.
        "events": [json.loads(row["record"]) for row in
                   store.db.execute("SELECT record FROM events WHERE run_id=? ORDER BY sequence", (run_id,))],
        "transcript": next((dict(row) for row in
                            store.db.execute("SELECT format,content FROM transcripts WHERE run_id=?", (run_id,))), None),
    }
    return _write(target, f"runs/{run_id}.json", detail)
