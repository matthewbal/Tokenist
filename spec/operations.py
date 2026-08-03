from typing import Any

from pydantic import Field, model_validator

from .common import ContractModel
from .errors import assert_classified


class OperationCall(ContractModel):
    operation: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_]*$")
    arguments: dict[str, Any] = Field(default_factory=dict)
    call_id: str | None = None


class OperationError(ContractModel):
    code: str = Field(min_length=1, pattern=r"^[a-z][a-z0-9_]*$")
    message: str = Field(min_length=1)
    field: str | None = None
    valid_values: tuple[str, ...] = ()
    precondition: str | None = None
    alternatives: tuple[str, ...] = ()
    details: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def details_are_classified(self) -> "OperationError":
        """1.2: no unclassified detail may exist, so a new oracle cannot arrive unnoticed.

        Enforced at construction rather than at rendering, because an engine branch that invents
        a field is the thing to catch, and every test that exercises the branch then catches it.
        """
        assert_classified(self.details)
        return self


class OperationResult(ContractModel):
    ok: bool
    data: Any | None = None
    error: OperationError | None = None
    mutated: bool = False

    def model_post_init(self, __context: Any) -> None:
        if self.ok == (self.error is not None):
            raise ValueError("successful results cannot have an error and failures must have one")

    @classmethod
    def success(cls, data: Any = None, *, mutated: bool = False) -> "OperationResult":
        return cls(ok=True, data=data, mutated=mutated)

    @classmethod
    def failure(cls, error: OperationError, *, mutated: bool = False) -> "OperationResult":
        """Return an expected failure.

        ``mutated`` is reserved for intentionally partial operations.  It tells
        the engine to retain those effects and evaluate the task checker.
        """
        return cls(ok=False, error=error, mutated=mutated)
