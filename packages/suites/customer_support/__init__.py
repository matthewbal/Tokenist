"""Deterministic Customer Support Desk suite."""

from .engine import CustomerSupportEngine
from .generator import GENERATOR_VERSION, SCHEMA, generate
from .surface import SURFACE
from .tasks import TASK_DEFINITIONS, TASK_REGISTRY, TEMPLATES, generate_tasks, representative_tasks, run_solvability_gate

__all__ = [
    "CustomerSupportEngine", "GENERATOR_VERSION", "SCHEMA", "SURFACE", "TEMPLATES",
    "generate", "generate_tasks", "TASK_DEFINITIONS", "TASK_REGISTRY", "representative_tasks",
    "run_solvability_gate",
]
