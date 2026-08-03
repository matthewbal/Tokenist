"""Per-run transport subprocess entry point emitted by the harness."""
import json, os, sys
from packages.interface import build_interface
from packages.interface.cli import create_app
from packages.interface.mcp import run_stdio
from spec.factors import FactorVector
from .registry import SUITES, bind, checker, engine_for

def main():
    config = json.loads(open(os.environ["TOKENIST_RUN_CONFIG"], encoding="utf-8").read())
    suite = SUITES[config["suite"]]
    model = build_interface(suite.surface, FactorVector(**config["factors"]))
    definition = next(item for item in suite.definitions if item.template.id == config["task"])
    from packages.core.store import connect
    with connect(os.environ["TOKENIST_DB"]) as connection:
        # The harness freezes bindings at planning time; a CLI process starting mid-run
        # would otherwise rebind against state the agent has already changed.
        bindings = config.get("bindings") or bind(definition, connection, config["seed"])
        task_checker = checker(definition, connection, bindings)
    engine = engine_for(suite, config["seed"], task_checker)
    if config["transport"] == "mcp": run_stdio(model, engine)
    else: create_app(model, engine)()

if __name__ == "__main__": main()
