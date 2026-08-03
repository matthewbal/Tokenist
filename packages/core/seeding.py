import hashlib
import os
import sqlite3
from typing import Any, Protocol

from spec.tasks import TaskInstance, TaskTemplate
from .auth import authorize_seed


class Binder(Protocol):
    def __call__(self, connection: sqlite3.Connection, seed: int) -> dict[str, Any] | None: ...


class Checker(Protocol):
    def __call__(self, connection: sqlite3.Connection) -> bool: ...


class SuiteGenerator(Protocol):
    def generate(self, connection: sqlite3.Connection, seed: int) -> None: ...


def generate_authorized(connection: sqlite3.Connection, generator: SuiteGenerator, seed: int) -> None:
    """Authorized generation entry boundary and the sole environment reader."""
    authorized = authorize_seed(seed, os.environ)
    generator.generate(connection, authorized)


def instantiate(template: TaskTemplate, seed: int, bindings: dict[str, Any]) -> TaskInstance:
    prompt = template.prompt_template.format_map(bindings)
    digest = hashlib.sha256(prompt.encode()).hexdigest()
    return TaskInstance(
        id=f"{template.id}:{seed}", template_id=template.id, seed=seed,
        shape=template.shape, prompt=prompt, bindings=bindings, prompt_sha256=digest,
    )


# Solvability now lives in packages.core.tasks: proving a task solvable means replaying a
# reference path, an equivalent variant, and a wrong path, not the reference path alone.
