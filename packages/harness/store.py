"""Durable SQLite campaign queue and result store."""

import hashlib
import json
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS runs (
 run_id TEXT PRIMARY KEY, suite TEXT NOT NULL, seed INTEGER NOT NULL, task TEXT NOT NULL, shape TEXT,
 cell TEXT NOT NULL, factors TEXT NOT NULL, transport TEXT NOT NULL, repeat INTEGER NOT NULL,
 model TEXT NOT NULL, prompt TEXT NOT NULL, prompt_sha256 TEXT NOT NULL,
 stage TEXT NOT NULL, interface_hash TEXT NOT NULL, generator_version TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
 not_before TEXT, started_at TEXT, finished_at TEXT, wall_seconds REAL,
 final_snapshot BLOB, last_error TEXT, checker_passed INTEGER,
 first_pass_tokens INTEGER, first_pass_call_index INTEGER, context_tokens INTEGER, tool_calls INTEGER,
 resolved_model TEXT,
 UNIQUE(suite,seed,task,cell,transport,repeat,model));
CREATE TABLE IF NOT EXISTS attempt_outcomes (
 id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(run_id), attempt INTEGER NOT NULL,
 outcome TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT NOT NULL,
 exit_code INTEGER, detail TEXT);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(run_id), sequence INTEGER NOT NULL, record TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transcripts (run_id TEXT PRIMARY KEY REFERENCES runs(run_id), format TEXT NOT NULL, content TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checker_evals (id INTEGER PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(run_id), call_index INTEGER, passed INTEGER NOT NULL, token_count INTEGER);
CREATE TABLE IF NOT EXISTS usage (run_id TEXT PRIMARY KEY REFERENCES runs(run_id), usage_parsed INTEGER NOT NULL, input_tokens INTEGER, output_tokens INTEGER, cache_creation_input_tokens INTEGER, cache_read_input_tokens INTEGER, turns INTEGER, imputed_cost_usd REAL, pricing_label TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS knowledge_probes (run_id TEXT PRIMARY KEY REFERENCES runs(run_id), prompt TEXT NOT NULL, truths_json TEXT NOT NULL, probabilities_json TEXT, parse_status TEXT NOT NULL, brier_components_json TEXT, usage_json TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- Manipulation checks, one row per run per metric. A factor's effect is only interpretable
-- next to its dose: Stage 1 could not say whether any hint rendered, whether a composite was
-- ever called, or how many bytes F1 removed, so its nulls could not be told from zero doses.
CREATE TABLE IF NOT EXISTS factor_exposure (
 run_id TEXT NOT NULL REFERENCES runs(run_id), metric TEXT NOT NULL, value INTEGER NOT NULL,
 PRIMARY KEY(run_id, metric)) WITHOUT ROWID;
"""

def now() -> str:
    return datetime.now(UTC).isoformat()

def run_id(spec: dict[str, Any]) -> str:
    keys = ("suite", "seed", "task", "cell", "transport", "repeat", "model")
    material = json.dumps([spec[k] for k in keys], separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(material.encode()).hexdigest()

class CampaignStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.execute("PRAGMA busy_timeout=10000")

    def _migrate(self):
        """Add columns a published campaign file predates.

        A campaign is read long after the code that produced it, so the file has to describe
        itself. `shape` arrived once correctness had to be reported per task shape; campaigns
        planned before it keep NULL rather than requiring the repo at the matching commit.
        """
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(runs)")}
        if "shape" not in columns:
            self.db.execute("ALTER TABLE runs ADD COLUMN shape TEXT")
        # `model` holds the alias the campaign was planned with; only the transcript knew
        # which model actually answered, so a rollover mid-campaign was invisible in the
        # runs table and no two campaigns could be compared on a pinned model.
        if "resolved_model" not in columns:
            self.db.execute("ALTER TABLE runs ADD COLUMN resolved_model TEXT")

    def close(self): self.db.close()

    def enqueue(self, specs: Iterable[dict[str, Any]]) -> int:
        specs = tuple(specs)
        stage_versions: dict[tuple[str, str], tuple[str, str]] = {}
        for spec in specs:
            key = spec["stage"], spec["suite"]
            version = spec["interface_hash"], spec["generator_version"]
            previous = stage_versions.setdefault(key, version)
            if previous != version:
                raise ValueError(f"stage/suite {key} spans interface or generator hash changes")
        for stage, suite, interface_hash, generator_version in self.db.execute(
            "SELECT stage,suite,interface_hash,generator_version FROM runs GROUP BY stage,suite,interface_hash,generator_version"
        ):
            requested = stage_versions.get((stage, suite))
            if requested and requested != (interface_hash, generator_version):
                raise ValueError(f"stage/suite {(stage, suite)} already contains a different interface or generator hash")
        added = 0
        with self.db:
            for spec in specs:
                rid = run_id(spec)
                digest = hashlib.sha256(spec["prompt"].encode()).hexdigest()
                if digest != spec["prompt_sha256"]:
                    raise ValueError(f"prompt hash mismatch for {spec['task']}")
                cur = self.db.execute("""INSERT OR IGNORE INTO runs
                    (run_id,suite,seed,task,shape,cell,factors,transport,repeat,model,prompt,prompt_sha256,
                     stage,interface_hash,generator_version)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (rid, spec["suite"], spec["seed"], spec["task"], spec["shape"], spec["cell"],
                    json.dumps(spec["factors"], sort_keys=True), spec["transport"], spec["repeat"], spec["model"], spec["prompt"], digest,
                    spec["stage"], spec["interface_hash"], spec["generator_version"]))
                added += cur.rowcount
        return added

    def reset_stale(self, seconds: int = 3600) -> int:
        cutoff = (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()
        cur = self.db.execute("UPDATE runs SET status='queued',started_at=NULL WHERE status='running' AND started_at<?", (cutoff,))
        return cur.rowcount

    def claim(self):
        stamp = now()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute("SELECT * FROM runs WHERE status='queued' AND (not_before IS NULL OR not_before<=?) ORDER BY run_id LIMIT 1", (stamp,)).fetchone()
            if row:
                self.db.execute("UPDATE runs SET status='running',started_at=?,attempts=attempts+1 WHERE run_id=?", (stamp,row["run_id"]))
                row = self.db.execute("SELECT * FROM runs WHERE run_id=?", (row["run_id"],)).fetchone()
            self.db.commit(); return row
        except Exception:
            self.db.rollback(); raise

    def release(self, row) -> None:
        """Park a claimed run back on the queue without consuming an attempt."""
        self.db.execute("UPDATE runs SET status='queued',started_at=NULL WHERE run_id=?", (row["run_id"],))

    def counts(self) -> dict[str, int]:
        return dict(self.db.execute("SELECT status,count(*) FROM runs GROUP BY status"))

    def seconds_until_ready(self) -> float | None:
        row = self.db.execute("SELECT min(not_before) FROM runs WHERE status='queued'").fetchone()
        if not row or row[0] is None:
            return 0.0 if self.db.execute("SELECT 1 FROM runs WHERE status='queued' LIMIT 1").fetchone() else None
        return max(0.0, datetime.fromisoformat(row[0]).timestamp() - time.time())
