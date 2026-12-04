"""Typed contracts for the project recall lab.

The lab reuses the memory evaluation lab's scenario, packet, and observation
types unchanged and adds only what a project-sized question needs: where the
needed records sit in the project's history, and what a whole context response
delivered beyond its records list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from tedd_memory_eval.contracts import Budget, ContextPacket, Observation, Scenario

PROTOCOL_ID = "tedd-project-recall-protocol-v1"
SCENARIO_CATALOG_ID = "tedd-project-recall-scenarios-v1"
REPORT_SCHEMA_ID = "tedd-project-recall-report-v1"
WARMUPS = 1
REPETITIONS = 3

STANDARD_BUDGET = Budget(name="standard", max_items=12, max_chars=12_000)
DEFAULT_BUDGET = Budget(name="default", max_items=100, max_chars=50_000)
BUDGETS = (STANDARD_BUDGET, DEFAULT_BUDGET)
# The shipped ``search_memory`` defaults, used for the search that follows a context.
SEARCH_STEP_BUDGET = Budget(name="search_step", max_items=10, max_chars=12_000)

ARM_IDS = (
    "no_memory_v1",
    "context_response_v1",
    "recall_fts_v1",
    "mcp_search_v1",
    "mcp_context_search_v1",
    "oracle_v1",
)

Placement = Literal["outside_recall", "recent_work", "fits_one_recall"]
PLACEMENTS: tuple[Placement, ...] = ("outside_recall", "recent_work", "fits_one_recall")


@dataclass(frozen=True)
class ProjectCase:
    """One question asked of one synthetic project.

    ``placement`` states where the required records sit by design.  Only
    ``outside_recall`` cases put them beyond what the default budget can hold;
    the other two are controls that today's recency order should satisfy.
    """

    scenario: Scenario
    placement: Placement

    @property
    def case_id(self) -> str:
        """Return the scenario ID used to join this case to its measurements."""
        return self.scenario.case_id

    @property
    def control(self) -> bool:
        return self.placement != "outside_recall"


@dataclass(frozen=True)
class Delivery:
    """Measurements of one arm's responses to a synthetic project question.

    ``packet`` is the records list, measured by the memory evaluation lab's
    frozen rules. When section measurement is enabled, ``listed_ids`` holds
    distinct section item IDs in first-seen order. ``carried_ids`` holds required
    IDs whose asserted fields all match in one item. ``withheld_sections`` counts
    sections marked omitted. ``sections_sha256`` covers every measured section's
    name and content and is empty when section measurement is disabled.
    ``limit_violations`` counts calls that exceeded their limits. Response sizes
    cover the canonical JSON of each complete decoded response.
    """

    packet: ContextPacket
    listed_ids: tuple[str, ...]
    carried_ids: tuple[str, ...]
    response_chars: int
    response_tokens: int
    payload_mismatches: int
    withheld_sections: int = 0
    sections_sha256: str = ""
    limit_violations: int = 0


@dataclass(frozen=True)
class DeliveryObservation:
    """One scored arm, budget, case, and repetition.

    ``records`` is the memory evaluation lab's observation for the records
    list alone. ``listed_recall`` counts required IDs in the records list or a
    measured reserved section. ``delivered_recall`` counts IDs in the records
    list and required IDs whose asserted fields all arrived in a single
    section item. Payload mismatches are reported separately. ``allowed_chars``
    is the arm's character allowance for this read.
    """

    records: Observation
    placement: Placement
    listed_recall: float
    delivered_recall: float
    sufficient: bool
    stale_named: int
    section_items: int
    withheld_sections: int
    section_scope_exposure: int
    response_chars: int
    response_tokens: int
    payload_mismatches: int
    named_ids: tuple[str, ...]
    sections_sha256: str
    allowed_chars: int
    limit_violations: int


@dataclass(frozen=True)
class FullContext:
    """Counts and serialized payload size of the project's authored record fixtures."""

    case_id: str
    placement: Placement
    record_count: int
    payload_chars: int
    evaluation_tokens: int
    stale_records: int


__all__ = [
    "ARM_IDS",
    "BUDGETS",
    "DEFAULT_BUDGET",
    "PLACEMENTS",
    "PROTOCOL_ID",
    "REPETITIONS",
    "REPORT_SCHEMA_ID",
    "SCENARIO_CATALOG_ID",
    "SEARCH_STEP_BUDGET",
    "STANDARD_BUDGET",
    "WARMUPS",
    "Delivery",
    "DeliveryObservation",
    "FullContext",
    "Placement",
    "ProjectCase",
]
