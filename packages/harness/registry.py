"""Runtime registry for the three frozen suites.

Suites load on first lookup.  A transport subprocess serves exactly one suite, and
importing the other two costs it their generators and Faker before the MCP server can
answer, which is long enough for the model to answer without tools.
"""
from collections.abc import Mapping
from dataclasses import dataclass
from importlib import import_module
from typing import Any

from packages.core.determinism import frozen_utc_timestamp

@dataclass(frozen=True)
class Suite:
    generate: Any
    surface: Any
    engine: Any
    definitions: Any
    generator_version: str

# The version a run row records, bumped whenever a seed's data changes shape, so results from
# two corpora can never be pooled by accident. Alerting and inventory moved to v2 when their
# scenario carriers were changed to rotate per seed.
_MODULES = {"customer_support": ("CustomerSupportEngine", "customer-support-v2"),
            "incident_alerting": ("IncidentAlertingEngine", "incident-alerting-v2"),
            "inventory_ops": ("InventoryOpsEngine", "inventory-ops-v2")}

class _Suites(Mapping):
    """The registry's public shape, with each suite imported only when it is asked for."""

    def __init__(self):
        self._loaded: dict[str, Suite] = {}

    def __getitem__(self, name: str) -> Suite:
        if name not in self._loaded:
            engine_name, version = _MODULES[name]
            module = import_module(f"packages.suites.{name}")
            self._loaded[name] = Suite(module.generate, module.SURFACE, getattr(module, engine_name),
                                       tuple(module.TASK_DEFINITIONS), version)
        return self._loaded[name]

    def __iter__(self):
        return iter(_MODULES)

    def __len__(self) -> int:
        return len(_MODULES)

SUITES = _Suites()

def engine_for(suite: Suite, seed: int, task_checker=None):
    return suite.engine(frozen_utc_timestamp(seed).isoformat(), task_checker)

def bind(definition: Any, db: Any, seed: int):
    return definition.bind(db, seed)

def checker(definition: Any, db: Any, bindings: dict):
    return definition.checker(db, bindings)
