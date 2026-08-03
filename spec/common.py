from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """Strict immutable base for persisted and boundary contracts."""

    model_config = ConfigDict(extra="forbid", frozen=True)
