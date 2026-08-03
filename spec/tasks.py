from enum import StrEnum
from typing import Any

from pydantic import Field

from .common import ContractModel


class TaskShape(StrEnum):
    RETRIEVAL = "retrieval"
    MUTATION = "mutation"
    ERROR_RECOVERY = "error-recovery"
    POLICY_INFERENCE = "policy-inference"
    BATCH_PARTIAL = "batch-partial"


class TaskTemplate(ContractModel):
    id: str = Field(min_length=1)
    shape: TaskShape
    prompt_template: str = Field(min_length=1)
    description: str = ""
    tags: tuple[str, ...] = ()


class TaskInstance(ContractModel):
    id: str = Field(min_length=1)
    template_id: str = Field(min_length=1)
    seed: int = Field(ge=0)
    shape: TaskShape
    prompt: str = Field(min_length=1)
    bindings: dict[str, Any] = Field(default_factory=dict)
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
