"""Transport-neutral, read-only application contracts for the v4 graph."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TypeAlias

from .v4_review_answers import AnswersDocument

JsonScalar: TypeAlias = None | bool | int | float | str
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]
JsonObject: TypeAlias = dict[str, JsonValue]

# A continuation token is opaque transport data, but it must remain bounded
# consistently at every public read boundary.
MAX_CURSOR_CHARS = 16_384


class ReadScopeKind(str, Enum):
    """The only authority scopes accepted by graph read operations."""

    GLOBAL_CLI = "global_cli"
    SUBSCRIPTION = "subscription"


@dataclass(frozen=True)
class GraphReadSession:
    """Explicit runtime identity; ``run_id`` is provenance, not authority."""

    agent_id: str | None
    task_id: str | None
    run_id: str | None
    consumer_id: str | None


@dataclass(frozen=True)
class GraphReadScope:
    """Authority scope of one graph read: the global CLI or one subscription.

    ``subscription_id`` names the subscription in ``SUBSCRIPTION`` scope and is
    ``None`` in ``GLOBAL_CLI`` scope. Nothing is checked at construction; the read
    service refuses a pair that does not fit.
    """

    kind: ReadScopeKind
    subscription_id: str | None = None


@dataclass(frozen=True)
class BrainStatusRequest:
    """Request for store health and graph state; the read service needs global scope.

    When ``consumer_id`` is given, the status of that consumer is included.
    """

    session: GraphReadSession
    scope: GraphReadScope
    consumer_id: str | None = None


@dataclass(frozen=True)
class RecallContextRequest:
    """Request for task context in subscription scope, or a search in global scope.

    In subscription scope only ``max_items``, ``max_chars`` and
    ``plan_fingerprint`` are used: the record budget, the character budget of the
    whole context, and a fingerprint for which a plan token is issued. In global
    scope ``query``, ``limit``, ``collections`` and ``subject_ids`` drive a search
    whose result list is cut to ``max_chars``, and ``at_watermark``, when given,
    must equal the current watermark.
    """

    session: GraphReadSession
    scope: GraphReadScope
    query: str = ""
    limit: int = 100
    collections: tuple[str, ...] = ()
    subject_ids: tuple[str, ...] = ()
    max_chars: int = 50_000
    at_watermark: int | None = None
    max_items: int = 100
    plan_fingerprint: str | None = None


@dataclass(frozen=True)
class LoopsReviewRequest:
    """Request for the overdue or old unfinished loops of one subscription.

    A loop with a checkpoint qualifies when it is more than ``overdue_days`` days
    past it; a loop without one qualifies when it was first observed more than
    ``age_days`` days ago. ``limit`` caps the items returned. The query kernel
    accepts ``limit`` from 1 to 20, ``age_days`` from 1 to 36,500 and
    ``overdue_days`` from 0 to 36,500.
    """

    session: GraphReadSession
    scope: GraphReadScope
    overdue_days: int = 0
    age_days: int = 30
    limit: int = 20


@dataclass(frozen=True)
class ReviewQueueRequest:
    """Request to list what waits on a person in one subscription.

    ``limit`` caps each section of the queue; the review kernel accepts 1 to 50.
    """

    session: GraphReadSession
    scope: GraphReadScope
    limit: int = 20


@dataclass(frozen=True)
class FoldCandidatesRequest:
    """Request to list unfolded notes and the claim slots that could absorb them.

    ``subject_id`` narrows notes and slots to one entity and ``family`` narrows
    the notes to one family. ``limit`` caps the notes; the review kernel accepts
    1 to 50. The read service needs subscription scope.
    """

    session: GraphReadSession
    scope: GraphReadScope
    subject_id: str | None = None
    family: str | None = None
    limit: int = 20


@dataclass(frozen=True)
class ReviewAnswersRequest:
    """Reviewed answers, already decoded and validated at the caller's boundary."""

    session: GraphReadSession
    scope: GraphReadScope
    document: AnswersDocument


@dataclass(frozen=True)
class SearchMemoryRequest:
    """Request to search the records that one subscription may read.

    ``match`` is ``all``, ``any``, ``auto`` or ``subject``. Subject lookup
    takes an exact label and an optional exact fact key in ``facet``. The read
    service accepts a ``limit`` of at most 100 and cuts the result list to
    ``max_chars`` characters. ``offset`` skips up to 100 ranked hits. Topic
    searches can prefer replaced evidence with ``order="history"`` within
    a match tier. Neither order filters out the other period.
    """

    session: GraphReadSession
    scope: GraphReadScope
    query: str
    limit: int = 10
    max_chars: int = 12_000
    match: str = "auto"
    facet: str | None = None
    offset: int = 0
    order: str = "current"


@dataclass(frozen=True)
class PullChangesRequest:
    """Request for one page of changes from a subscription inbox or the global feed.

    In subscription scope only ``limit``, ``cursor`` and ``through_watermark`` are
    used. In global scope the page holds changes after ``since_watermark``, and
    ``subject_ids`` and ``discovery_kinds`` narrow it. A blank ``cursor`` counts
    as no cursor.
    """

    session: GraphReadSession
    scope: GraphReadScope
    since_watermark: int = 0
    through_watermark: int | None = None
    cursor: str | None = None
    limit: int = 100
    subject_ids: tuple[str, ...] = ()
    discovery_kinds: tuple[str, ...] = ()


@dataclass(frozen=True)
class GraphReadResult:
    """Outcome of one graph read: the operation name, its payload and its warnings."""

    operation: str
    payload: JsonObject
    warnings: tuple[str, ...] = ()


class GraphReadErrorCategory(str, Enum):
    """Public category of a failed graph read, carried by ``GraphReadError``."""

    INVALID_REQUEST = "invalid_request"
    UNAVAILABLE_CAPABILITY = "unavailable_capability"
    AUTHORITY_DENIED = "authority_denied"
    SCOPE_DENIED = "scope_denied"
    STALE_STATE = "stale_state"
    CONFLICT = "conflict"
    UNHEALTHY_GRAPH = "unhealthy_graph"
    INTERNAL_ERROR = "internal_error"


class GraphReadError(RuntimeError):
    """A typed failure whose public text is safe for every transport."""

    def __init__(self, category: GraphReadErrorCategory, message: str) -> None:
        self.category = category
        super().__init__(message)


@dataclass(frozen=True)
class GraphReadFailure:
    """A composition-root-classified backend failure with safe public text."""

    category: GraphReadErrorCategory
    message: str


__all__ = [
    "BrainStatusRequest",
    "FoldCandidatesRequest",
    "GraphReadError",
    "GraphReadErrorCategory",
    "GraphReadFailure",
    "GraphReadResult",
    "GraphReadScope",
    "GraphReadSession",
    "JsonObject",
    "MAX_CURSOR_CHARS",
    "LoopsReviewRequest",
    "JsonScalar",
    "JsonValue",
    "PullChangesRequest",
    "ReadScopeKind",
    "RecallContextRequest",
    "ReviewAnswersRequest",
    "ReviewQueueRequest",
    "SearchMemoryRequest",
]
