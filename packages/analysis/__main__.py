"""Command-line entry points for frozen analysis and report generation."""
import json
from pathlib import Path

import typer

from .calibration import calibration_report, power_section
from .design_matrix import (COST_UNITS, DESIGN_FLOOR, PreregistrationError, design_hash,
                            preregistration_snapshot, verify_preregistration)
from .io import load_campaign
from .report import export_report
from .simulate import null_false_positive_rate, simulation_gate

app = typer.Typer(help="Tokenist preregistered campaign analysis")

@app.command("simulate")
def simulate(campaigns: int = 100):
    result = simulation_gate()
    result["null_familywise_false_positive_rate"] = null_false_positive_rate(campaigns)
    typer.echo(json.dumps(result, indent=2, sort_keys=True))

@app.command("preregister")
def preregister(path: Path):
    """Write the snapshot a data stage must be planned against.

    Its power section is deliberately empty: it has to be filled from the calibration probe's
    measured baselines and committed before the stage is planned, because a per-shape null
    reported without its detectability limit is what Stage 1 published.
    """
    if path.exists():
        raise typer.BadParameter("refusing to overwrite an existing preregistration")
    path.write_text(json.dumps(preregistration_snapshot(), indent=2, sort_keys=True) + "\n")
    typer.echo(path)

@app.command("verify-preregistration")
def verify(path: Path, require_power: bool = True):
    """Check a committed snapshot against this code before a campaign is planned against it."""
    try:
        verify_preregistration(json.loads(path.read_text()), require_power=require_power)
    except PreregistrationError as error:
        raise typer.BadParameter(str(error)) from None
    typer.echo(f"{path}: matches design {design_hash()}")

@app.command("calibrate")
def calibrate(campaign: Path, out: Path | None = None, seeds: str = "0,7"):
    """Turn a calibration probe into per-shape baselines and detectable effects.

    The offline feasibility audit runs alongside it, so a template at floor carries the reason:
    hard, or not winnable in the untreated cell at all (2.3).
    """
    from scripts.check_feasibility import measure

    audit = measure(tuple(int(value) for value in seeds.split(",")))
    report = calibration_report(load_campaign(campaign).get("runs", []),
                                feasibility=_feasibility_flags(seeds))
    report["feasibility_budget"] = audit["budget"]
    (out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n") if out
     else typer.echo(json.dumps(report, indent=2, sort_keys=True)))


@app.command("fill-power")
def fill_power(preregistration: Path, calibration: Path, design: str = "resolution IV 16-cell fraction",
               runs_per_contrast: int = 0, pairs_per_shape: int = 0,
               rationale: str = "The fraction estimates all six main effects from the same runs; "
                                "a one-at-a-time screen is only better under strong interactions, "
                                "which would invalidate it anyway."):
    """Write the power section a data stage may not be planned without.

    Separate from `preregister` on purpose: the snapshot is committed first and the numbers are
    measured second, so the design cannot be quietly reshaped to fit the result.

    `--pairs-per-shape` is the paired observations the *planned* stage gives each task shape,
    which is what its detectable effect is computed from. The probe's own pairing is smaller by
    construction and is recorded beside it rather than in place of it.
    """
    snapshot = json.loads(preregistration.read_text())
    report = json.loads(calibration.read_text())
    snapshot["power"] = power_section(report, design, runs_per_contrast, rationale,
                                      pairs_per_shape or None)
    if not snapshot["power"]["complete"]:
        raise typer.BadParameter(
            "the power section is incomplete: it needs per-shape detectable effects from the "
            "calibration report and --pairs-per-shape for the size the stage will run at")
    preregistration.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n")
    typer.echo(f"{preregistration}: power filled for {len(snapshot['power']['per_endpoint'])} shapes")


DATA_STAGES = ("screen", "factorial", "transport", "tier", "reduced", "calibration")


@app.command("justify")
def justify(preregistration: Path, stage: str, seeds: int, repeats: int, rationale: str):
    """Record why a data stage is planned below the design floor.

    C6: the reduced screen refuses fewer than three seeds or two repeats, and the headline
    screen re-inherited one of each because nothing asked. This does not lift the floor; it
    makes going below it a written, committed decision tied to the exact size it covers.
    """
    snapshot = json.loads(preregistration.read_text())
    if len(rationale.split()) < 12:
        raise typer.BadParameter("a rationale is a sentence about the trade, not a word")
    snapshot.setdefault("design_justification", {})[stage] = {
        "seeds": int(seeds), "repeats": int(repeats), "rationale": rationale,
        "floor": dict(DESIGN_FLOOR)}
    preregistration.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n")
    typer.echo(f"{preregistration}: {stage} justified at {seeds} seeds and {repeats} repeats")


def _feasibility_flags(seeds: str) -> dict[str, list[str]]:
    """The offline audit, keyed by template, as the discount rule and the calibration report read it."""
    from scripts.check_feasibility import measure

    flags: dict[str, list[str]] = {}
    for row in measure(tuple(int(value) for value in seeds.split(",")))["per_template"]:
        flags.setdefault(row["template"], []).extend(row["flags"])
    return {name: sorted(set(items)) for name, items in flags.items()}


@app.command("report")
def report(campaign: Path, directory: Path, tau: float = COST_UNITS["tau"],
           preregistration: Path | None = None, feasibility: bool = True, seeds: str = "0,7"):
    """Export the report, at the horizon the snapshot pinned.

    C5: tau decides what a censored cost estimate means, so on a data stage it is not a knob.
    A report at a different horizon is refused rather than quietly produced.

    5.1: the discount rule needs the offline feasibility audit to know which templates the
    untreated arm could not have walked, so it runs by default rather than on request.
    """
    snapshot = json.loads(preregistration.read_text()) if preregistration else None
    loaded = load_campaign(campaign)
    if feasibility:
        loaded["feasibility"] = _feasibility_flags(seeds)
    stages = {str(run.get("stage")) for run in loaded.get("runs", []) if run.get("stage")}
    pinned = float((snapshot or {}).get("cost_units", {}).get("tau", COST_UNITS["tau"]))
    if stages & set(DATA_STAGES) and float(tau) != pinned:
        raise typer.BadParameter(
            f"tau {tau} differs from the pre-registered horizon {pinned} for stages "
            f"{sorted(stages & set(DATA_STAGES))}; report at the pinned tau or amend the snapshot")
    export_report(loaded, directory, tau, preregistration=snapshot)
    typer.echo(directory / "report.html")

if __name__ == "__main__": app()
