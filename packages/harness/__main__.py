import fcntl
import hashlib
import json
from pathlib import Path
import typer
from packages.analysis.design_matrix import PreregistrationError, design_hash, verify_preregistration
from .environment import ProxyConfigured, assert_no_proxy, environment_fingerprint
from .execution import TRANSPORT_BRIEFING, RateLimitAbort, resolve_model, run_queue
from .export import export_campaign
from .planning import DATA_STAGES, plan as make_plan, probe_resolution
from .store import CampaignStore
from .usage import PRICING_SNAPSHOT

app = typer.Typer(help="Durable Tokenist campaign harness")

def _merged(store: CampaignStore, key: str, additions: dict[str, str]) -> dict[str, str]:
    row = store.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return (json.loads(row[0]) if row else {}) | additions

@app.command("plan")
def plan_command(stage: str, campaign: Path = Path("campaign.sqlite"), suites: str = "all", model: str = "haiku",
                 max_runs: int = 2000, max_projected_seconds: float = 200000, repeats: int = 0,
                 seeds: str = "0", trust_proxy: bool = False, resolve: bool = True, claude: str = "claude",
                 preregistration: Path | None = None, tasks: str = ""):
    # A data stage is only planned against a snapshot that is already committed, and the
    # snapshot has to describe this code's design. Prose pre-registration spread over three
    # documents is what let Stage 1's probe and its success@budget curves disappear.
    snapshot = None
    if preregistration is not None:
        try:
            snapshot = verify_preregistration(json.loads(preregistration.read_text()),
                                              require_power=stage in DATA_STAGES)
        except PreregistrationError as error:
            raise typer.BadParameter(str(error)) from None
    elif stage in DATA_STAGES:
        raise typer.BadParameter(
            f"stage {stage} is a data stage and needs --preregistration pointing at a committed snapshot; "
            "write one with `python -m packages.analysis preregister`")
    selected = None if suites == "all" else tuple(x.strip() for x in suites.split(","))
    seed_values = tuple(int(value) for value in seeds.split(",") if value.strip())
    # The reduced screen names its template subset by design, and a smoke campaign wants a
    # handful of templates rather than a stage's worth, so the subset `plan()` has always
    # accepted is reachable from the command line.
    task_names = tuple(x.strip() for x in tasks.split(",") if x.strip())
    specs, projected = make_plan(stage, selected, model, seeds=seed_values, max_runs=max_runs,
                                 max_projected_seconds=max_projected_seconds, repeats=repeats or None,
                                 trust_proxy=trust_proxy, tasks=task_names, preregistration=snapshot)
    # 3.3: a probe is sized for what it has to decide, so its resolution is stated when the runs
    # are committed rather than inferred from the report afterwards.
    if stage == "calibration":
        resolution = probe_resolution(seed_values, repeats or None)
        typer.echo(f"calibration resolution: {resolution['off_runs_per_template']} untreated runs "
                   f"per template, regime {resolution['regime']}. {resolution['note']}")
    # One throwaway call, once per campaign, so every run can be checked against a fully
    # qualified id instead of an alias that a rollover could silently redefine.
    expected = resolve_model(model, claude=claude) if resolve else None
    store = CampaignStore(campaign); added = store.enqueue(specs)
    # A campaign is planned one suite at a time whenever the stage restricts itself to one,
    # so these maps accumulate rather than replace; overwriting would leave meta describing
    # only the suite planned last while the run rows carried all three.
    interface_hashes=_merged(store,"interface_code_sha256",{spec["suite"]:spec["interface_hash"] for spec in specs})
    generator_hashes=_merged(store,"generator_versions",{spec["suite"]:spec["generator_version"] for spec in specs})
    meta = {"stage":stage,"pricing_snapshot":json.dumps(PRICING_SNAPSHOT,sort_keys=True),"design_matrix":json.dumps(sorted({x['cell'] for x in specs})),
            "design_matrix_sha256":design_hash(),
            "interface_code_sha256":json.dumps(interface_hashes,sort_keys=True),
            "generator_versions":json.dumps(generator_hashes,sort_keys=True),
            "trust_proxy":"1" if trust_proxy else "0",
            "parent_environment":json.dumps(environment_fingerprint(trust_proxy),sort_keys=True),
            # Both briefings verbatim, so the one asymmetry inside the transport comparison
            # is auditable per campaign rather than only readable in the source.
            "transport_briefings":json.dumps(TRANSPORT_BRIEFING,sort_keys=True),
            "knowledge_probe_status":"omitted_same_context_continuation_not_validated"}
    if expected: meta["expected_resolved_model"]=expected
    if snapshot is not None:
        meta["preregistration"]=json.dumps(snapshot,sort_keys=True)
        meta["preregistration_path"]=str(preregistration)
        meta["preregistration_sha256"]=hashlib.sha256(preregistration.read_bytes()).hexdigest()
    store.db.executemany("INSERT OR REPLACE INTO meta VALUES(?,?)", meta.items()); store.close()
    typer.echo(f"planned={len(specs)} added={added} projected_seconds={projected:.0f} "
               f"revision={specs[0]['interface_hash'] if specs else 'none'} model={expected or model}")

@app.command("run")
# 40, not 30. The suites now carry enterprise-plausible volume (5.2) and the batch shapes
# carry eight to fifteen items (3.5), so a 30-turn cap would have silently defined task
# difficulty rather than the interface doing it. Recorded here and in campaign meta.
def run_command(campaign: Path = Path("campaign.sqlite"), concurrency: int = 3, claude: str = "claude", timeout: int = 1800, max_turns: int = 40):
    if concurrency < 1: raise typer.BadParameter("concurrency must be positive")
    if timeout < 1 or timeout > 1800: raise typer.BadParameter("timeout must be between 1 and the 1800 second run cap")
    lock_path=campaign.with_suffix(campaign.suffix+".lock")
    with lock_path.open("w") as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: raise typer.BadParameter("campaign already has a running executor")
        store=CampaignStore(campaign)
        declared=store.db.execute("SELECT value FROM meta WHERE key='trust_proxy'").fetchone()
        try: assert_no_proxy(declared is not None and declared[0]=="1")
        except ProxyConfigured as error:
            store.close(); raise typer.BadParameter(str(error)) from None
        # The cap the snapshot declared is the cap the feasibility audit certified every template
        # against, so running under a different one runs a study the pre-registration does not
        # describe (2.3).
        committed=store.db.execute("SELECT value FROM meta WHERE key='preregistration'").fetchone()
        if committed:
            declared_turns=(json.loads(committed[0]).get("budget") or {}).get("max_turns")
            if declared_turns is not None and declared_turns != max_turns:
                store.close()
                raise typer.BadParameter(
                    f"this campaign's committed pre-registration declares a {declared_turns}-turn cap, "
                    f"not {max_turns}; the cap decides which templates are winnable at all")
        try:
            store.db.execute("INSERT OR REPLACE INTO meta VALUES('max_turns',?)", (str(max_turns),))
            run_queue(store, concurrency=concurrency, claude=claude, timeout=timeout, max_turns=max_turns)
        except RateLimitAbort as abort:
            counts=store.counts()
            typer.echo(f"{abort}. {counts.get('queued',0)} runs remain queued; "
                       "re-run this command when your usage window resets.", err=True)
            raise typer.Exit(code=2) from None
        finally: store.close()

@app.command("requeue")
def requeue(campaign: Path = Path("campaign.sqlite"), status: str = "failed"):
    """Put terminally unsuccessful runs back on the queue.

    Rate limits park themselves and resume without help. A `failed` or `timedOut` run
    is terminal on purpose, because most of them are real results rather than flakes,
    so returning one to the queue is a deliberate act.
    """
    if status not in ("failed", "timedOut"):
        raise typer.BadParameter("only failed or timedOut runs may be requeued")
    store = CampaignStore(campaign)
    with store.db:
        changed = store.db.execute(
            "UPDATE runs SET status='queued',started_at=NULL,not_before=NULL WHERE status=?", (status,)).rowcount
    typer.echo(f"requeued={changed} status={status}"); store.close()

@app.command("status")
def status(campaign: Path = Path("campaign.sqlite")):
    store=CampaignStore(campaign); counts=store.counts()
    mean=store.db.execute("SELECT avg(wall_seconds) FROM runs WHERE status='finished'").fetchone()[0]
    payload={"counts":counts,"eta_seconds":(counts.get("queued",0)+counts.get("running",0))*(mean or 0)}
    typer.echo(json.dumps(payload,sort_keys=True)); store.close()

@app.command("export")
def export(campaign: Path = Path("campaign.sqlite"), directory: Path | None = None):
    store=CampaignStore(campaign)
    for path in export_campaign(store,directory): typer.echo(path)
    store.close()

if __name__ == "__main__": app()
