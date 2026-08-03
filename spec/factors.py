from enum import StrEnum

from .common import ContractModel
from .surface import ErrorSpec, HelpNode, OperationSpec


class Factor(StrEnum):
    COMPACTION = "F1"
    AGGREGATION = "F2"
    SUMMARIES = "F3"
    ACTIONABLE_ERRORS = "F4"
    HINTS = "F5"
    PROGRESSIVE_DISCLOSURE = "F6"


class Transport(StrEnum):
    MCP = "mcp"
    CLI = "cli"


class FactorVector(ContractModel):
    compaction: bool = False
    aggregation: bool = False
    summaries: bool = False
    actionable_errors: bool = False
    hints: bool = False
    progressive_disclosure: bool = False

    @property
    def cell_id(self) -> str:
        values = (self.compaction, self.aggregation, self.summaries,
                  self.actionable_errors, self.hints, self.progressive_disclosure)
        return "F" + "".join("1" if value else "0" for value in values)


class RendererMetadata(ContractModel):
    response_format: str = "json"
    actionable_errors: bool = False
    include_summaries: bool = False
    include_hints: bool = False


class InterfaceModel(ContractModel):
    suite_id: str
    factors: FactorVector
    operations: tuple[OperationSpec, ...]
    renderer: RendererMetadata = RendererMetadata()
    composites: tuple[OperationSpec, ...] = ()
    help_tree: tuple[HelpNode, ...] = ()
    # The full entry for every operation, whatever the cell shows up front. F6-on collapses
    # descriptions to an abstract and serves these through `help`, so disclosure defers
    # information rather than deleting it.
    documentation: dict[str, str] = {}
    error_taxonomy: tuple[ErrorSpec, ...] = ()
