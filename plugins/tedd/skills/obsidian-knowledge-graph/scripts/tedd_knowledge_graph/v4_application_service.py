"""Private, transport-neutral read application service for the v4 graph.

All filesystem, security, storage, and disclosure policies arrive through
``GraphReadDependencies``.  This module intentionally does not know about a
CLI, MCP, configured graph path, or compatibility facade.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from enum import Enum
from operator import itemgetter
from pathlib import Path
from typing import Literal, NoReturn, Protocol, cast

from .v4_application_contracts import (
    MAX_CURSOR_CHARS,
    BrainStatusRequest,
    FoldCandidatesRequest,
    GraphReadError,
    GraphReadErrorCategory,
    GraphReadFailure,
    GraphReadResult,
    GraphReadScope,
    GraphReadSession,
    JsonObject,
    JsonValue,
    LoopsReviewRequest,
    PullChangesRequest,
    ReadScopeKind,
    RecallContextRequest,
    ReviewAnswersRequest,
    ReviewQueueRequest,
    SearchMemoryRequest,
)
from .v4_review_answers import AnswersError, StoredRecord, build_answers_packet

# Disclosed-section ceilings, in characters of sanitized JSON.
CURRENT_STATE_CHARS = 2_400
OVERDUE_CHARS = 1_500
PREFERENCE_CHARS = 2_000
# The current-state sheet never takes more than this share of a context budget.
CURRENT_STATE_BUDGET_DIVISOR = 4


class GraphReadStore(Protocol):
    """The strictly read-only subset of the v4 store facade."""

    readonly: bool

    def read_snapshot(self) -> AbstractContextManager[None]: ...

    def state(self) -> Mapping[str, object]: ...

    def search(
        self,
        query: str,
        *,
        limit: int = 100,
        collections: Iterable[str] | None = None,
        subject_ids: Iterable[str] = (),
    ) -> Mapping[str, object]: ...

    def search_subscription(
        self,
        subscription_id: str,
        query: str,
        *,
        limit: int = 10,
        match: str = "all",
        facet: str | None = None,
        offset: int = 0,
        order: str = "current",
    ) -> Mapping[str, object]: ...

    def mutation_feed(
        self,
        since_watermark: int,
        *,
        through_watermark: int | None = None,
        cursor: str | None = None,
        limit: int = 100,
        selector: Mapping[str, object] | None = None,
    ) -> Mapping[str, object]: ...

    def consumer_status(self, consumer_id: str) -> Mapping[str, object]: ...

    def subscription_identity(self, subscription_id: str) -> Mapping[str, object] | None: ...

    def context_pack(
        self, subscription_id: str, *, max_items: int = 100, max_chars: int = 50_000
    ) -> Mapping[str, object]: ...

    def context_decisions(
        self,
        subscription_id: str,
        *,
        before: int,
        checks: Sequence[str],
        max_chars: int,
        decision_ids: tuple[str, ...] | None = None,
    ) -> tuple[list[str], Sequence[Mapping[str, object]]]: ...

    def review_loops(
        self,
        subscription_id: str,
        *,
        overdue_days: int = 0,
        age_days: int = 30,
        limit: int = 20,
        accepted_only: bool = False,
        record_ids: Sequence[str] | None = None,
    ) -> Mapping[str, object]: ...

    def preferences(self, subscription_id: str) -> Mapping[str, object]: ...

    def current_state(self, subscription_id: str) -> Mapping[str, object]: ...

    def context_waiting(
        self, subscription_id: str, *, oldest: int | None, packed_items: int, max_chars: int
    ) -> tuple[Mapping[str, object], tuple[str, ...] | None]: ...

    def review_queue(self, subscription_id: str, *, limit: int = 20) -> Mapping[str, object]: ...

    def fold_candidates(
        self,
        subscription_id: str,
        *,
        subject_id: str | None = None,
        family: str | None = None,
        limit: int = 20,
    ) -> Mapping[str, object]: ...

    def scoped_records(
        self, subscription_id: str, record_ids: Iterable[str]
    ) -> Mapping[str, StoredRecord]: ...

    def create_plan_token(self, record_ids: Iterable[str], *, fingerprint: str) -> str: ...

    def inbox(
        self,
        subscription_id: str,
        *,
        limit: int = 100,
        cursor: str | None = None,
        through_watermark: int | None = None,
    ) -> Mapping[str, object]: ...


class LoadConfig(Protocol):
    def __call__(self) -> object: ...


class ResolveStorePath(Protocol):
    def __call__(self, config: object) -> Path: ...


class ValidateStorePath(Protocol):
    def __call__(self, config: object, path: Path) -> None: ...


class DetectStore(Protocol):
    def __call__(self, path: Path) -> str: ...


class InspectStore(Protocol):
    def __call__(self, path: Path) -> Mapping[str, object]: ...


class LoadPlanKey(Protocol):
    def __call__(self, config: object, path: Path) -> bytes | str | None: ...


class OpenReadStore(Protocol):
    def __call__(
        self,
        path: Path,
        *,
        readonly: bool,
        plan_hmac_key: bytes | str | None,
    ) -> AbstractContextManager[GraphReadStore]: ...


class ResultSanitizer(Protocol):
    def __call__(self, value: JsonObject) -> object: ...


class ErrorClassifier(Protocol):
    def __call__(self, error: Exception) -> GraphReadFailure: ...


@dataclass(frozen=True)
class GraphReadLimits:
    """Upper bounds that a ``GraphReadService`` applies to request values.

    ``max_page_size`` bounds result limits and context item budgets and counts
    items; the other fields count characters. ``max_context_chars`` bounds every
    character budget a request may ask for.
    """

    max_query_chars: int = 2_000
    max_page_size: int = 500
    max_context_chars: int = 100_000
    max_subscription_identity_chars: int = 512
    max_cursor_chars: int = MAX_CURSOR_CHARS


class ReadAuthorityMode(str, Enum):
    """Whether a subscription must carry an exact runtime owner session."""

    EXACT_SESSION = "exact_session"
    TRUSTED_LOCAL_CLI = "trusted_local_cli"


@dataclass(frozen=True)
class GraphReadDependencies:
    """Injected policies and callbacks that a ``GraphReadService`` reads through.

    For every read the service calls ``load_config``, ``resolve_store_path``,
    ``validate_store_path``, ``detect_store``, ``load_plan_key`` and ``open_store``
    in that order; ``inspect_store`` is used only by the brain status read.
    ``sanitize`` is applied to each payload before it is returned. Set
    ``independent_records`` only if sanitizing each context record is independent
    of the rest of the list and of the other sections, and vice versa.
    ``classify_error`` turns an unexpected exception into a category and public
    message. When it is ``None`` the service maps ``OSError`` to
    ``unavailable_capability``, ``ValueError`` to ``invalid_request`` and anything
    else to ``internal_error``. ``authority_mode`` decides whether a subscription
    read must carry the session of the subscription's owner.
    """

    load_config: LoadConfig
    resolve_store_path: ResolveStorePath
    validate_store_path: ValidateStorePath
    detect_store: DetectStore
    inspect_store: InspectStore
    load_plan_key: LoadPlanKey
    open_store: OpenReadStore
    sanitize: ResultSanitizer
    limits: GraphReadLimits = GraphReadLimits()
    classify_error: ErrorClassifier | None = None
    authority_mode: ReadAuthorityMode = ReadAuthorityMode.EXACT_SESSION
    independent_records: bool = False


def _public_store_health(assessment: Mapping[str, object]) -> JsonObject:
    """Project a verified store assessment onto the public health contract."""

    safe = assessment.get("safe")
    scope = assessment.get("coordination_scope")
    if not isinstance(safe, bool) or scope != "same-machine-only":
        raise ValueError("store health is invalid")
    return {"safe": safe, "coordination_scope": "same-machine-only"}


# The item-list sections that grow one item at a time inside their own ceilings.
_SectionName = Literal["current_state", "overdue", "preferences"]


@dataclass(frozen=True)
class _ContextSections:
    """The parts of one subscription context that are budgeted independently."""

    records: list[JsonValue]
    current_state: JsonObject
    waiting: JsonObject
    overdue: JsonObject
    preferences: JsonObject

    def section(self, name: _SectionName) -> JsonObject:
        if name == "current_state":
            return self.current_state
        if name == "overdue":
            return self.overdue
        return self.preferences

    def with_section(self, name: _SectionName, section: JsonObject) -> _ContextSections:
        if name == "current_state":
            return replace(self, current_state=section)
        if name == "overdue":
            return replace(self, overdue=section)
        return replace(self, preferences=section)


def _record_ceiling(disclosed: JsonObject, budget: int) -> int:
    """Bound a prefix by its already sanitized JSON, without estimating signature size.

    Both output modes preserve each record independently. These sections stay
    fixed while fitting records. Leave counts, flags, and the token out of the
    lower bound because they can change when a prefix is shortened.
    """
    rows = disclosed["records"]
    if not isinstance(rows, list):
        raise TypeError("Context records must be a list")
    used = sum(
        len(json.dumps(disclosed[key], ensure_ascii=False))
        for key in ("current_state", "waiting", "overdue", "preferences")
    )
    for index, record in enumerate(rows):
        used += len(json.dumps(record, ensure_ascii=False)) + (2 if index else 0)
        if used > budget:
            return index
    return len(rows)


def _replaceable_checks(records: list[JsonValue]) -> list[str]:
    """Protect the six newest records and at least two successful checks."""
    slots = []
    for index, row in enumerate(records):
        if not isinstance(row, dict) or row.get("collection") != "receipts":
            continue
        receipt = row.get("payload")
        if (
            isinstance(receipt, dict)
            and receipt.get("kind") == "verification"
            and receipt.get("verified") is True
            and receipt.get("status") == "recorded"
        ):
            slots.append((index, str(row["record_id"])))
    return [key for index, key in slots[2:] if index >= 6]


class GraphReadService:
    """Execute scope-safe graph reads without persisting any state."""

    def __init__(self, dependencies: GraphReadDependencies) -> None:
        self._dependencies = dependencies

    def brain_status(self, request: BrainStatusRequest) -> GraphReadResult:
        """Return public store health, graph state, and any requested consumer's status.

        The request must pass session and scope validation. A valid subscription scope
        raises GraphReadError with category ``scope_denied`` because status requires global CLI scope.
        """
        self._validate_scope(request.session, request.scope)
        if request.scope.kind is not ReadScopeKind.GLOBAL_CLI:
            self._raise(GraphReadErrorCategory.SCOPE_DENIED, "brain status requires global scope")

        def operation(store: GraphReadStore, path: Path) -> JsonObject:
            payload: JsonObject = {
                "store": _public_store_health(
                    self._json_object(self._dependencies.inspect_store(path))
                ),
                "graph": self._json_object(store.state()),
            }
            if request.consumer_id is not None:
                payload["consumer"] = self._json_object(store.consumer_status(request.consumer_id))
            return payload

        return self._execute("brain_status", operation)

    def recall_context(self, request: RecallContextRequest) -> GraphReadResult:
        """Return task context for a subscription, or search results in global scope.

        In subscription scope the result is the subscription's context pack together
        with its ``preferences``, ``current_state``, ``waiting`` counts and up to five
        ``overdue`` loops, fitted to ``max_chars``. ``max_items`` bounds the records,
        including older decisions that replace routine checks in crowded contexts.
        One such check can also give way to a first overdue reminder.
        A ``plan_token`` is added when ``plan_fingerprint`` is given. The search
        fields of the request are not used in this scope.

        In global scope the result is a search for ``query`` narrowed by
        ``collections`` and ``subject_ids``. Results are dropped from the end until
        the list fits ``max_chars``; ``truncated_by_char_budget`` is then set to true.

        Raises:
            GraphReadError: ``stale_state`` when ``at_watermark`` is given in global
                scope and is not the current watermark. ``invalid_request`` when a
                limit or budget is not a positive integer or exceeds the service
                limits, when the query is too long or ``max_chars`` is below 2 in
                global scope, when the plan fingerprint is blank or longer than 256
                characters, or when ``max_chars`` cannot hold the context metadata.
                Scope, ownership and backend failures are raised as the helpers
                classify them.
        """
        self._validate_scope(request.session, request.scope)
        if request.scope.kind is ReadScopeKind.SUBSCRIPTION:
            subscription_id = self._require_subscription(request.session, request.scope)

            # Only these two callbacks share the snapshot. Keep possible IDs
            # out of the payload, including the sanitizer and signed read set.
            decision_ids: tuple[str, ...] | None = None

            def subscription_operation(store: GraphReadStore, _path: Path) -> JsonObject:
                """Read the authorized sections and reserve decision IDs for fitting only."""
                nonlocal decision_ids
                self._validate_subscription_owner(store, subscription_id, request.session)
                payload = self._json_object(
                    store.context_pack(
                        subscription_id,
                        max_items=self._bounded_positive(request.max_items, "context item budget"),
                        max_chars=self._bounded_context_chars(request.max_chars),
                    )
                )
                overdue = self._json_object(
                    store.review_loops(subscription_id, limit=5, accepted_only=True)
                )
                payload["overdue"] = {
                    "items": overdue["items"],
                    "truncated": overdue["truncated"],
                    "omitted": False,
                }
                preferences = self._json_object(store.preferences(subscription_id))
                current_state = self._json_object(store.current_state(subscription_id))
                records = self._json_list(payload.get("records"))
                oldest = (
                    self._json_object(records[-1]).get("watermark")
                    if _replaceable_checks(records)
                    else None
                )
                waiting, decision_ids = store.context_waiting(
                    subscription_id,
                    oldest=oldest if type(oldest) is int else None,
                    packed_items=len(records),
                    max_chars=request.max_chars,
                )
                return {
                    "preferences": preferences,
                    "current_state": current_state,
                    "waiting": self._json_object(waiting),
                    **payload,
                }

            return self._execute(
                "recall_context",
                subscription_operation,
                disclose=lambda store, payload: self._subscription_context_disclosure(
                    store, payload, request, decision_ids
                ),
            )

        max_chars = self._search_char_budget(request.max_chars)

        def global_operation(store: GraphReadStore, _path: Path) -> JsonObject:
            if request.at_watermark is not None:
                state = self._json_object(store.state())
                if request.at_watermark != state.get("watermark"):
                    self._raise(
                        GraphReadErrorCategory.STALE_STATE, "recall requires current graph state"
                    )
            query = request.query.strip()
            if len(query) > self._dependencies.limits.max_query_chars:
                self._raise(GraphReadErrorCategory.INVALID_REQUEST, "recall query is too large")
            value = self._json_object(
                store.search(
                    query,
                    limit=self._bounded_positive(request.limit, "recall limit"),
                    collections=request.collections or None,
                    subject_ids=request.subject_ids,
                )
            )
            if request.subject_ids:
                value["subject_ids"] = list(request.subject_ids)
            return value

        result = self._execute("recall_context", global_operation)
        if self._truncate_search(result.payload, max_chars):
            result.payload["truncated_by_char_budget"] = True
        return result

    def loops_review(self, request: LoopsReviewRequest) -> GraphReadResult:
        """Read loops from the session's subscription with the requested limits and age filters.

        Validate subscription ownership before querying the store. A global-scope request
        raises GraphReadError with category ``scope_denied``.
        """
        self._validate_scope(request.session, request.scope)
        if request.scope.kind is not ReadScopeKind.SUBSCRIPTION:
            self._raise(
                GraphReadErrorCategory.SCOPE_DENIED, "loop review requires subscription scope"
            )
        subscription_id = self._require_subscription(request.session, request.scope)

        def operation(store: GraphReadStore, _path: Path) -> JsonObject:
            self._validate_subscription_owner(store, subscription_id, request.session)
            return self._json_object(
                store.review_loops(
                    subscription_id,
                    overdue_days=request.overdue_days,
                    age_days=request.age_days,
                    limit=request.limit,
                )
            )

        return self._execute("loops_review", operation)

    def _split_subject_labels(self, sheet: JsonObject) -> tuple[JsonObject, dict[int, JsonValue]]:
        """Keep label groups indexed by their position in the ordered fact prefix."""
        plain: list[JsonValue] = []
        labels: dict[int, JsonValue] = {}
        for index, raw in enumerate(self._json_list(sheet["items"])):
            item = self._json_object(raw)
            if "subject_labels" in item:
                labels[index] = item.pop("subject_labels")
            plain.append(item)
        return {**sheet, "items": plain}, labels

    def _section_prefix(self, section: JsonObject, count: int) -> JsonObject:
        items = self._json_list(section["items"])
        return {
            **section,
            "items": items[:count],
            "truncated": bool(section["truncated"]) or count < len(items),
            "omitted": False,
        }

    def _fit_fact_details(
        self,
        sheet: JsonObject,
        labels: dict[int, JsonValue],
        selected: JsonObject,
        safe: JsonObject,
        try_sheet: Callable[[JsonObject], JsonObject | None],
    ) -> tuple[JsonObject, JsonObject]:
        """Keep the ordinary selection and add only what fits the filtered reply."""

        def fit_names(section: JsonObject, reply: JsonObject) -> tuple[JsonObject, JsonObject]:
            for index, names in labels.items():
                items = list(self._json_list(section["items"]))
                if index >= len(items):
                    break
                item = self._json_object(items[index])
                if "subject_labels" in item:
                    continue
                items[index] = {**item, "subject_labels": names}
                trial = {**section, "items": items}
                candidate = try_sheet(trial)
                if candidate is not None:
                    section, reply = trial, candidate
            return section, reply

        selected, safe = fit_names(selected, safe)
        trial = self._with_next_fact(sheet, selected)
        if trial is not None:
            candidate = try_sheet(trial)
            if candidate is not None:
                return fit_names(trial, candidate)
        return selected, safe

    def _with_next_fact(self, sheet: JsonObject, selected: JsonObject) -> JsonObject | None:
        """Offer the next complete fact by sharing only known date metadata."""
        shown = self._json_list(selected["items"])
        claims = self._json_list(sheet["items"])
        if not shown or len(shown) == len(claims):
            return None
        # Start from the displayed items so we retain their names.
        rows = [self._json_object(item) for item in [*shown, claims[len(shown)]]]
        if any(
            row.get("basis") != "dated_assertion"
            or row.get("time_basis") not in ("observed_at", "asserted_at")
            for row in rows
        ):
            return None
        # In a mixed sheet keep each assertion-time fallback explicit.
        observed = any(row["time_basis"] == "observed_at" for row in rows)
        default = "observed_at" if observed else "asserted_at"
        for row in rows:
            del row["basis"]
            if row["time_basis"] == default:
                del row["time_basis"]
        return {
            **self._section_prefix(sheet, len(rows)),
            "item_defaults": {"basis": "dated_assertion", "time_basis": default},
            "items": [*rows],
        }

    def _context_read_set(self, sections: _ContextSections) -> list[str]:
        """Include each displayed item's own identity and any entities supplying names."""
        ids = [str(self._json_object(item)["record_id"]) for item in sections.records]
        for section in (sections.current_state, sections.overdue, sections.preferences):
            ids.extend(
                str(self._json_object(item)["id"]) for item in self._json_list(section["items"])
            )
        for item in self._json_list(sections.current_state["items"]):
            labels = self._json_list(self._json_object(item).get("subject_labels", []))
            ids.extend(str(self._json_object(label)["id"]) for label in labels)
        return ids

    def _subscription_context_disclosure(
        self,
        store: GraphReadStore,
        payload: JsonObject,
        request: RecallContextRequest,
        decision_ids: tuple[str, ...] | None,
    ) -> JsonObject:
        """Fit one context inside the caller's budget.

        Reserve waiting counts and a bounded fact sheet, then fit recent records,
        overdue details and preferences. Try names before an extra fact. In a
        crowded single-subject view earlier decisions and a first overdue
        reminder can replace up to three successful checks in total.
        """

        fingerprint = request.plan_fingerprint
        if fingerprint is not None:
            fingerprint = fingerprint.strip()
            if not fingerprint or len(fingerprint) > 256:
                self._raise(GraphReadErrorCategory.INVALID_REQUEST, "plan fingerprint is invalid")
        exhausted: JsonObject = {"truncated": True, "omitted": True, "reason": "budget_exhausted"}
        sheet, labels = self._split_subject_labels(self._json_object(payload["current_state"]))
        full = _ContextSections(
            records=self._json_list(payload.get("records")),
            current_state=sheet,
            waiting=self._json_object(payload["waiting"]),
            overdue=self._json_object(payload["overdue"]),
            preferences=self._json_object(payload["preferences"]),
        )

        def withheld(section: JsonObject) -> JsonObject:
            # An empty section is a true "nothing here"; only withheld items are omissions.
            return {**section, "items": [], **exhausted} if section["items"] else section

        filtered: list[JsonValue] | None = None

        def disclose(sections: _ContextSections) -> JsonObject:
            """Return the sanitized context payload for one choice of sections.

            When the chosen records differ from the initial list, ``item_count``,
            ``char_count`` and ``truncated`` are rewritten to describe the included
            records. When the request carries a plan fingerprint, ``plan_token`` is
            signed over the included records and the included items of the
            current-state, overdue and preference sections, including the entities
            supplying displayed names. Sanitize each trial from the original values.
            """
            candidate = {
                **payload,
                "records": sections.records,
                "current_state": sections.current_state,
                "waiting": sections.waiting,
                "overdue": sections.overdue,
                "preferences": sections.preferences,
            }
            if sections.records != full.records:
                candidate["item_count"] = len(sections.records)
                candidate["char_count"] = sum(
                    len(
                        json.dumps(
                            self._json_object(item).get("payload"),
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=True,
                        )
                    )
                    for item in sections.records
                )
                candidate["truncated"] = True
            if fingerprint is not None:
                candidate["plan_token"] = store.create_plan_token(
                    self._context_read_set(sections), fingerprint=fingerprint
                )
            # During sizing, only the prefix length varies. Reuse the records that
            # already passed this request's filter, keeping every section at its
            # original depth. The final reply passes through the full policy below.
            if filtered is not None:
                candidate["records"] = []
                trial = self._json_object(self._dependencies.sanitize(candidate))
                trial["records"] = filtered[: len(sections.records)]
                return trial
            return self._json_object(self._dependencies.sanitize(candidate))

        def size(value: JsonValue) -> int:
            return len(json.dumps(value, ensure_ascii=False))

        def fill(
            chosen: _ContextSections, safe: JsonObject, name: _SectionName, ceiling: int
        ) -> tuple[_ContextSections, JsonObject]:
            """Grow one section an item at a time while it and the whole context fit."""

            section = full.section(name)
            for count in range(1, len(self._json_list(section["items"])) + 1):
                trial = chosen.with_section(name, self._section_prefix(section, count))
                candidate = disclose(trial)
                if size(candidate[name]) > ceiling or size(candidate) > request.max_chars:
                    break
                chosen, safe = trial, candidate
            return chosen, safe

        sheet_budget = min(CURRENT_STATE_CHARS, request.max_chars // CURRENT_STATE_BUDGET_DIVISOR)
        chosen = _ContextSections(
            records=[],
            current_state=withheld(full.current_state),
            waiting=dict(exhausted),
            overdue=withheld(full.overdue),
            preferences=withheld(full.preferences),
        )
        safe = disclose(chosen)
        if size(safe) > request.max_chars:
            self._raise(
                GraphReadErrorCategory.INVALID_REQUEST, "context budget cannot fit its metadata"
            )
        counted = replace(chosen, waiting=full.waiting)
        candidate = disclose(counted)
        if size(candidate) <= request.max_chars:
            chosen, safe = counted, candidate
        chosen, safe = fill(chosen, safe, "current_state", sheet_budget)
        records = full.records

        def try_sheet(section: JsonObject) -> JsonObject | None:
            candidate = disclose(replace(chosen, current_state=section))
            if (
                size(candidate["current_state"]) <= sheet_budget
                and size(candidate) <= request.max_chars
            ):
                return candidate
            return None

        # Try the next fact once with all the work and records. Only an
        # independent filter can reuse that record page if the reply is too large.
        independent = fingerprint is None and self._dependencies.independent_records
        if independent and not labels and records:
            expanded = self._with_next_fact(sheet, chosen.current_state)
            if expanded is not None:
                expanded_sections = replace(full, current_state=expanded)
                complete = disclose(expanded_sections)
                if (
                    size(complete["current_state"]) <= sheet_budget
                    and size(complete["overdue"]) <= OVERDUE_CHARS
                    and size(complete["preferences"]) <= PREFERENCE_CHARS
                    and size(complete) <= request.max_chars
                ):
                    # The entire reminder section already fits on this path.
                    _, complete, _ = self._fit_decisions(
                        store, request, expanded_sections, complete, disclose, decision_ids
                    )
                    return complete
                filtered = self._json_list(complete["records"])

        while records:
            candidate = disclose(replace(chosen, records=records))
            if records is full.records and independent and labels:
                filtered = self._json_list(candidate["records"])
            if size(candidate) <= request.max_chars:
                chosen, safe = replace(chosen, records=records), candidate
                break
            count = len(records) - 1
            if records is full.records:
                count = min(count, _record_ceiling(candidate, request.max_chars))
            records = records[:count]
        chosen, safe = fill(chosen, safe, "overdue", OVERDUE_CHARS)
        chosen, safe = fill(chosen, safe, "preferences", PREFERENCE_CHARS)

        selected, safe = self._fit_fact_details(
            sheet, labels, chosen.current_state, safe, try_sheet
        )
        chosen = replace(chosen, current_state=selected)
        # The entire original list may still fit even if its labels do not.
        # End prefix reuse here in either case, before exchanging any records.
        used_prefix = filtered is not None and safe["records"] is not filtered
        filtered = None
        if used_prefix:
            complete = disclose(chosen)
            if complete != safe or size(complete) > request.max_chars:
                self._raise(
                    GraphReadErrorCategory.INTERNAL_ERROR,
                    "Context redaction changed during fitting",
                )
            safe = complete
        chosen, safe, slots = self._fit_decisions(
            store, request, chosen, safe, disclose, decision_ids
        )
        return self._fit_first_reminder(store, request, chosen, safe, disclose, full.overdue, slots)

    def _fit_decisions(
        self,
        store: GraphReadStore,
        request: RecallContextRequest,
        chosen: _ContextSections,
        safe: JsonObject,
        disclose: Callable[[_ContextSections], JsonObject],
        decision_ids: tuple[str, ...] | None,
    ) -> tuple[_ContextSections, JsonObject, list[str]]:
        """Return the selected records, disclosure and any unused authorized check slots."""
        if safe.get("truncated") is not True:
            return chosen, safe, []
        records = chosen.records
        checks = _replaceable_checks(records)
        if not checks:
            return chosen, safe, []
        before = self._json_object(records[-1]).get("watermark")
        if type(before) is not int:
            return chosen, safe, []
        subscription_id = self._require_subscription(request.session, request.scope)
        slots, decisions = store.context_decisions(
            subscription_id,
            before=before,
            checks=checks,
            max_chars=request.max_chars,
            decision_ids=decision_ids,
        )
        older = [self._json_object(row) for row in decisions]
        for row in older:
            row.pop("payload_available", None)
        if not older:
            return chosen, safe, slots

        def attempt(
            group: list[JsonObject],
        ) -> tuple[_ContextSections, JsonObject, list[str]] | None:
            dropped = slots[-len(group) :]
            trial = [row for row in records if self._json_object(row)["record_id"] not in dropped]
            ordered = sorted(group, key=itemgetter("record_id"))
            ordered.sort(key=itemgetter("watermark"), reverse=True)
            trial.extend(ordered)
            selected = replace(chosen, records=trial)
            candidate = disclose(selected)
            if len(json.dumps(candidate, ensure_ascii=False)) <= request.max_chars:
                return selected, candidate, slots[: -len(group)]
            return None

        # Try the whole group once. A shorter decision may still fit even
        # when the first choice cannot.
        complete = attempt(older)
        if complete is not None:
            return complete
        fitted: list[JsonObject] = []
        result = chosen, safe, slots
        for decision in older:
            if len(fitted) + 1 == len(older):
                break  # This would repeat the failed full group.
            group = [*fitted, decision]
            partial = attempt(group)
            if partial is not None:
                fitted, result = group, partial
        return result

    def _fit_first_reminder(
        self,
        store: GraphReadStore,
        request: RecallContextRequest,
        selected: _ContextSections,
        safe: JsonObject,
        disclose: Callable[[_ContextSections], JsonObject],
        overdue: JsonObject,
        slots: list[str],
    ) -> JsonObject:
        """Use spare room or one more successful check only when no due work is visible."""
        if not overdue["items"] or selected.overdue["items"]:
            return safe
        waiting = self._json_object(safe["waiting"])
        counts = self._json_object(waiting.get("commitments", {}))
        count = counts.get("overdue")
        if type(count) is not int or count < 1:
            return safe
        reminder = self._section_prefix(overdue, 1)
        if len(json.dumps(reminder, ensure_ascii=False)) > OVERDUE_CHARS:
            return safe
        # A sixth or later commitment can be present even though the reminder
        # query stopped at five. Use its exact scope, clock and acceptance rules.
        visible = self._json_list(safe["records"])
        loops = [
            str(row["record_id"])
            for row in visible
            if isinstance(row, dict) and row.get("collection") == "open_loops"
        ]
        if (
            loops
            and store.review_loops(
                self._require_subscription(request.session, request.scope),
                limit=1,
                accepted_only=True,
                record_ids=loops,
            )["items"]
        ):
            return safe

        # Try spare space first, then one slot at a time, oldest first. Each
        # offer starts from the same fitted page, even when a check is tiny.
        for drop in (None, *reversed(slots)):
            records = selected.records
            if drop is not None:
                records = [row for row in records if self._json_object(row)["record_id"] != drop]
            trial = disclose(replace(selected, records=records, overdue=reminder))
            if trial["overdue"] != reminder or (
                request.plan_fingerprint and not trial.get("plan_token")
            ):
                return safe
            if len(json.dumps(trial, ensure_ascii=False)) > request.max_chars:
                continue
            # A custom policy can couple fields. Never trade away other
            # evidence because disclosing a reminder changed its visibility.
            retained = [row for row in visible if self._json_object(row)["record_id"] != drop]
            mutable = {"records", "item_count", "char_count", "plan_token", "overdue"}
            if trial["records"] != retained or any(
                trial.get(key) != value for key, value in safe.items() if key not in mutable
            ):
                return safe
            return trial
        return safe

    def review_queue(self, request: ReviewQueueRequest) -> GraphReadResult:
        """List what waits on a person in one existing subscription."""

        return self._subscription_read(
            "review_queue",
            request.session,
            request.scope,
            lambda store, subscription_id: self._json_object(
                store.review_queue(subscription_id, limit=request.limit)
            ),
        )

    def fold_candidates(self, request: FoldCandidatesRequest) -> GraphReadResult:
        """List unfolded notes and the claim slots that could absorb them."""

        return self._subscription_read(
            "fold_candidates",
            request.session,
            request.scope,
            lambda store, subscription_id: self._json_object(
                store.fold_candidates(
                    subscription_id,
                    subject_id=request.subject_id,
                    family=request.family,
                    limit=request.limit,
                )
            ),
        )

    def review_answers(self, request: ReviewAnswersRequest) -> GraphReadResult:
        """Turn reviewed answers into one capture packet without saving anything.

        Records outside the subscription, sensitive records, and answers that do
        not fit a record's current status are refused as ``invalid_request``.
        The packet repeats stored titles exactly, so compose this service
        without a review sanitizer and keep the result in private storage.
        """

        def read(store: GraphReadStore, subscription_id: str) -> JsonObject:
            records = store.scoped_records(subscription_id, request.document.record_ids())
            try:
                built = build_answers_packet(request.document, records)
            except AnswersError as error:
                self._raise(GraphReadErrorCategory.INVALID_REQUEST, str(error))
            return {
                "packet": built["packet"],
                "answers": [
                    {"id": item["id"], "collection": item["collection"], "answer": item["answer"]}
                    for item in built["answers"]
                ],
            }

        return self._subscription_read("review_answers", request.session, request.scope, read)

    def _subscription_read(
        self,
        operation: str,
        session: GraphReadSession,
        scope: GraphReadScope,
        read: Callable[[GraphReadStore, str], JsonObject],
    ) -> GraphReadResult:
        """Run one read that only an exact, owned subscription may perform."""

        self._validate_scope(session, scope)
        if scope.kind is not ReadScopeKind.SUBSCRIPTION:
            self._raise(
                GraphReadErrorCategory.SCOPE_DENIED,
                f"{operation.replace('_', ' ')} requires subscription scope",
            )
        subscription_id = self._require_subscription(session, scope)

        def callback(store: GraphReadStore, _path: Path) -> JsonObject:
            self._validate_subscription_owner(store, subscription_id, session)
            return read(store, subscription_id)

        return self._execute(operation, callback)

    def search_memory(self, request: SearchMemoryRequest) -> GraphReadResult:
        """Search the records one owned subscription may read and return the matches.

        Results are dropped from the end until the list fits ``max_chars``. The
        payload's ``truncated`` is true when that happened or when the store reported
        truncation itself.

        Raises:
            GraphReadError: ``scope_denied`` when the scope is not a subscription.
                ``invalid_request`` when the query is not text, is blank or exceeds
                ``max_query_chars``; when ``limit`` is not a positive integer or is
                above 100 or ``max_page_size``; when ``offset`` is not an integer
                from 0 to 100; when ``max_chars`` is not an integer
                from 2 to ``max_context_chars``; or when ``match`` is not ``all``,
                ``any``, ``auto`` or ``subject``. Only subject lookup accepts a facet.
                Order must be current, or history for topic searches.
                Other scope failures, ownership failures and backend failures are
                raised as the helpers classify them.
        """
        self._validate_scope(request.session, request.scope)
        if request.scope.kind is not ReadScopeKind.SUBSCRIPTION:
            self._raise(GraphReadErrorCategory.SCOPE_DENIED, "search requires subscription scope")
        subscription_id = self._require_subscription(request.session, request.scope)
        if (
            not isinstance(request.query, str)
            or not request.query.strip()
            or len(request.query) > self._dependencies.limits.max_query_chars
        ):
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "search query is invalid")
        limit = self._bounded_positive(request.limit, "search limit")
        if limit > 100:
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "search limit is too large")
        if type(request.offset) is not int or not 0 <= request.offset <= 100:
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "search offset is invalid")
        max_chars = self._search_char_budget(request.max_chars)
        if request.match not in ("all", "any", "auto", "subject"):
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "search match is invalid")
        if request.order != "current" and (
            request.order != "history" or request.match == "subject"
        ):
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "search order is invalid")

        if request.facet is not None and (
            request.match != "subject"
            or not isinstance(request.facet, str)
            or not request.facet.strip()
            or len(request.facet) > 512
        ):
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "search facet is invalid")

        def operation(store: GraphReadStore, _path: Path) -> JsonObject:
            self._validate_subscription_owner(store, subscription_id, request.session)
            return self._json_object(
                store.search_subscription(
                    subscription_id,
                    request.query,
                    limit=limit,
                    match=request.match,
                    facet=request.facet,
                    order=request.order,
                    offset=request.offset,
                )
            )

        result = self._execute("search_memory", operation)
        trimmed = self._truncate_search(result.payload, max_chars)
        result.payload["truncated"] = trimmed or bool(result.payload.get("truncated"))
        return result

    def pull_changes(self, request: PullChangesRequest) -> GraphReadResult:
        """Return one page of changes from a subscription inbox or the global feed.

        In subscription scope the page comes from the subscription's inbox, which
        starts at its last acknowledged watermark and uses its stored selector, so
        ``since_watermark``, ``subject_ids`` and ``discovery_kinds`` are not used.
        Reading a page does not acknowledge it.

        In global scope the page comes from the mutation feed after
        ``since_watermark``. With ``subject_ids`` or ``discovery_kinds`` it holds only
        changes that reference one of those subjects or carry one of those kinds;
        with neither it holds every change.

        A blank ``cursor`` counts as no cursor.

        Raises:
            GraphReadError: ``invalid_request`` when the cursor is not text or exceeds
                ``max_cursor_chars``, when ``limit`` is not a positive integer or
                exceeds ``max_page_size``, and in global scope when ``since_watermark``
                is negative or ``through_watermark`` precedes it. Scope, ownership and
                backend failures are raised as the helpers classify them.
        """
        self._validate_scope(request.session, request.scope)
        cursor = self._optional_cursor(request.cursor)
        if request.scope.kind is ReadScopeKind.SUBSCRIPTION:
            subscription_id = self._require_subscription(request.session, request.scope)

            def subscription_operation(store: GraphReadStore, _path: Path) -> JsonObject:
                self._validate_subscription_owner(store, subscription_id, request.session)
                return self._json_object(
                    store.inbox(
                        subscription_id,
                        limit=self._bounded_positive(request.limit, "inbox limit"),
                        cursor=cursor,
                        through_watermark=request.through_watermark,
                    )
                )

            return self._execute("pull_changes", subscription_operation)

        def global_operation(store: GraphReadStore, _path: Path) -> JsonObject:
            if request.since_watermark < 0:
                self._raise(
                    GraphReadErrorCategory.INVALID_REQUEST, "watermark must not be negative"
                )
            if (
                request.through_watermark is not None
                and request.through_watermark < request.since_watermark
            ):
                self._raise(GraphReadErrorCategory.INVALID_REQUEST, "watermark range is invalid")
            return self._json_object(
                store.mutation_feed(
                    request.since_watermark,
                    through_watermark=request.through_watermark,
                    cursor=cursor,
                    limit=self._bounded_positive(request.limit, "change limit"),
                    selector={
                        "all": not bool(request.subject_ids or request.discovery_kinds),
                        "entity_ids": list(request.subject_ids),
                        "record_ids": [],
                        "collections": [],
                        "discovery_kinds": list(request.discovery_kinds),
                    },
                )
            )

        return self._execute("pull_changes", global_operation)

    def _execute(
        self,
        operation: str,
        callback: Callable[[GraphReadStore, Path], JsonObject],
        *,
        disclose: Callable[[GraphReadStore, JsonObject], JsonObject] | None = None,
    ) -> GraphReadResult:
        """Run one read inside a snapshot of the read-only store and return its result.

        The configured path is resolved and validated, the store is opened read-only
        and ``callback`` runs inside one read snapshot. Its payload then goes through
        ``disclose`` when given, still inside that snapshot, and otherwise through the
        injected sanitizer. ``warnings`` on the result are the payload's ``warnings``
        when that is a list of text, else empty.

        Raises:
            GraphReadError: ``unavailable_capability`` when the path does not hold a
                ``sqlite_v4`` store or the opened store is not read-only. A
                ``GraphReadError`` raised inside passes through unchanged. Any other
                exception is replaced by the category and public message that the
                error classifier returns for it.
        """
        try:
            config = self._dependencies.load_config()
            path = self._dependencies.resolve_store_path(config)
            self._dependencies.validate_store_path(config, path)
            if self._dependencies.detect_store(path) != "sqlite_v4":
                self._raise(GraphReadErrorCategory.UNAVAILABLE_CAPABILITY, "graph is unavailable")
            key = self._dependencies.load_plan_key(config, path)
            with self._dependencies.open_store(path, readonly=True, plan_hmac_key=key) as store:
                if getattr(store, "readonly", False) is not True:
                    self._raise(
                        GraphReadErrorCategory.UNAVAILABLE_CAPABILITY,
                        "read-only graph access is unavailable",
                    )
                with store.read_snapshot():
                    payload = callback(store, path)
                    # Context must sign its final read set in this same snapshot.
                    safe_payload = (
                        disclose(store, payload)
                        if disclose is not None
                        else self._json_object(self._dependencies.sanitize(payload))
                    )
            return GraphReadResult(
                operation=operation,
                payload=safe_payload,
                warnings=self._warnings(safe_payload),
            )
        except GraphReadError:
            raise
        except Exception as error:
            failure = self._classify_error(error)
            self._raise(failure.category, failure.message)
        raise AssertionError("unreachable")

    def _validate_scope(self, session: GraphReadSession, scope: GraphReadScope) -> None:
        """Refuse a scope and session pair that cannot authorize a read.

        This checks the request only and does not read the store. Whether the stored
        subscription belongs to the session is checked by
        ``_validate_subscription_owner``.

        Raises:
            GraphReadError: ``invalid_request`` when the scope kind is not a
                ``ReadScopeKind``, or when a subscription read has a missing or
                blank subscription ID or an unsupported authority mode. ``scope_denied``
                when a global scope names a subscription or its session names a
                consumer. ``authority_denied`` when, in ``EXACT_SESSION`` mode, a
                subscription scope comes without a consumer ID, agent ID or task ID;
                ``TRUSTED_LOCAL_CLI`` mode skips that check.
        """
        if not isinstance(scope.kind, ReadScopeKind):
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "read scope is invalid")
        if scope.kind is ReadScopeKind.GLOBAL_CLI:
            if scope.subscription_id is not None or session.consumer_id is not None:
                self._raise(
                    GraphReadErrorCategory.SCOPE_DENIED,
                    "global scope cannot use subscription state",
                )
            return
        if scope.kind is ReadScopeKind.SUBSCRIPTION:
            if not isinstance(scope.subscription_id, str) or not scope.subscription_id.strip():
                self._raise(GraphReadErrorCategory.INVALID_REQUEST, "subscription ID is required")
            if self._dependencies.authority_mode is ReadAuthorityMode.TRUSTED_LOCAL_CLI:
                return
            if self._dependencies.authority_mode is not ReadAuthorityMode.EXACT_SESSION:
                self._raise(
                    GraphReadErrorCategory.INVALID_REQUEST, "read authority mode is invalid"
                )
            if not self._nonblank_text(session.consumer_id):
                self._raise(
                    GraphReadErrorCategory.AUTHORITY_DENIED, "subscription consumer is required"
                )
            if not self._nonblank_text(session.agent_id) or not self._nonblank_text(
                session.task_id
            ):
                self._raise(
                    GraphReadErrorCategory.AUTHORITY_DENIED, "subscription owner is required"
                )
            return

    def _require_subscription(self, session: GraphReadSession, scope: GraphReadScope) -> str:
        """Check the read scope and return the subscription ID with outer whitespace removed."""
        self._validate_scope(session, scope)
        subscription_id = scope.subscription_id
        if subscription_id is None:
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "subscription ID is required")
        if len(subscription_id) > self._dependencies.limits.max_subscription_identity_chars:
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "subscription ID is too large")
        return subscription_id.strip()

    def _validate_subscription_owner(
        self,
        store: GraphReadStore,
        subscription_id: str,
        session: GraphReadSession,
    ) -> None:
        """Refuse the read unless the stored subscription matches this session.

        A backend failure other than ``ValueError`` propagates unchanged; it is not
        reported as a missing subscription.

        Raises:
            GraphReadError: ``invalid_request`` when the store refuses the ID with
                ``ValueError``. ``scope_denied`` when no active subscription has
                exactly this ID, or when the session names a consumer other than the
                subscription's. ``authority_denied`` when the stored agent ID or task
                ID differs from the session's; ``TRUSTED_LOCAL_CLI`` mode skips that
                last check.
        """
        try:
            identity = store.subscription_identity(subscription_id)
        except GraphReadError:
            raise
        except ValueError:
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "subscription ID is invalid")
        # Backend failures retain their safe category through _execute; a failed
        # lookup does not establish that an active subscription is missing.
        if not isinstance(identity, Mapping) or not bool(identity.get("active")):
            self._raise(GraphReadErrorCategory.SCOPE_DENIED, "subscription scope is unavailable")
        if identity.get("subscription_id") != subscription_id:
            self._raise(GraphReadErrorCategory.SCOPE_DENIED, "subscription scope is unavailable")
        if session.consumer_id is not None and identity.get("consumer_id") != session.consumer_id:
            self._raise(
                GraphReadErrorCategory.SCOPE_DENIED, "subscription scope does not match consumer"
            )
        if self._dependencies.authority_mode is ReadAuthorityMode.TRUSTED_LOCAL_CLI:
            return
        if (
            identity.get("agent_id") != session.agent_id
            or identity.get("task_id") != session.task_id
        ):
            self._raise(
                GraphReadErrorCategory.AUTHORITY_DENIED, "subscription owner does not match session"
            )

    def _bounded_positive(self, value: int, label: str) -> int:
        """Accept page sizes from one through the configured maximum.

        Raise GraphReadError with category ``invalid_request`` for other values.
        """
        number = self._positive(value, label)
        if number > self._dependencies.limits.max_page_size:
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, f"{label} is too large")
        return number

    def _positive(self, value: int, label: str) -> int:
        """Accept positive integers, raising GraphReadError with ``invalid_request`` for others."""
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, f"{label} must be positive")
        return value

    def _bounded_context_chars(self, value: int) -> int:
        """Accept positive character budgets through the configured context limit.

        Raise GraphReadError with category ``invalid_request`` outside that range.
        """
        number = self._positive(value, "context character budget")
        if number > self._dependencies.limits.max_context_chars:
            self._raise(
                GraphReadErrorCategory.INVALID_REQUEST,
                "context character budget is too large",
            )
        return number

    def _optional_cursor(self, value: object) -> str | None:
        """Strip the cursor and treat missing or blank text as the first page.

        Raise GraphReadError with category ``invalid_request`` for nontext or oversized cursors.
        """
        if value is None:
            return None
        if not isinstance(value, str):
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "cursor is invalid")
        cursor = value.strip()
        if not cursor:
            return None
        if len(cursor) > self._dependencies.limits.max_cursor_chars:
            self._raise(GraphReadErrorCategory.INVALID_REQUEST, "cursor is too large")
        return cursor

    @staticmethod
    def _nonblank_text(value: object) -> bool:
        return isinstance(value, str) and bool(value.strip())

    def _search_char_budget(self, value: int) -> int:
        """Accept search budgets of at least two characters within the context limit.

        Raise GraphReadError with category ``invalid_request`` for unsupported budgets.
        """
        max_chars = self._bounded_context_chars(value)
        if max_chars < 2:
            self._raise(
                GraphReadErrorCategory.INVALID_REQUEST, "search character budget is too small"
            )
        return max_chars

    def _truncate_search(self, value: JsonObject, max_chars: int) -> bool:
        """Fit the disclosed JSON result list, including its brackets and separators."""
        results = self._json_list(value.get("results"))
        used = 2
        for index, item in enumerate(results):
            used += len(json.dumps(item, ensure_ascii=False)) + (2 if index else 0)
            if used > max_chars:
                value["results"] = results[:index]
                value["result_count"] = index
                return True
        value["result_count"] = len(results)
        return False

    @staticmethod
    def _json_object(value: object) -> JsonObject:
        if not isinstance(value, Mapping):
            raise ValueError("graph result is not an object")
        return cast(JsonObject, dict(value))

    @staticmethod
    def _json_list(value: JsonValue | None) -> list[JsonValue]:
        if not isinstance(value, list):
            raise ValueError("graph result list is invalid")
        return value

    def _classify_error(self, error: Exception) -> GraphReadFailure:
        if self._dependencies.classify_error is not None:
            return self._dependencies.classify_error(error)
        if isinstance(error, (OSError, FileNotFoundError)):
            return GraphReadFailure(
                GraphReadErrorCategory.UNAVAILABLE_CAPABILITY, "graph is unavailable"
            )
        if isinstance(error, ValueError):
            return GraphReadFailure(
                GraphReadErrorCategory.INVALID_REQUEST, "graph request is invalid"
            )
        return GraphReadFailure(
            GraphReadErrorCategory.INTERNAL_ERROR, "graph request could not be completed"
        )

    @staticmethod
    def _warnings(payload: JsonObject) -> tuple[str, ...]:
        raw_warnings = payload.get("warnings")
        if not isinstance(raw_warnings, list) or not all(
            isinstance(item, str) for item in raw_warnings
        ):
            return ()
        return tuple(cast(list[str], raw_warnings))

    @staticmethod
    def _raise(category: GraphReadErrorCategory, message: str) -> NoReturn:
        """Raise the public GraphReadError with the supplied category and message."""
        raise GraphReadError(category, message) from None


__all__ = [
    "GraphReadDependencies",
    "GraphReadLimits",
    "GraphReadService",
    "GraphReadStore",
    "ReadAuthorityMode",
]
