"""Bounded v4-to-legacy projection kernels.

This module is a leaf: policy and facade callbacks are supplied by the flat
compatibility adapter for each call.  It therefore has no import edge back to
``knowledge_graph`` or ``knowledge_graph_v4``.
"""

from __future__ import annotations

import copy
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol, cast

from .projection_edits import WITHDRAWING, LockedStore, PreparedWithdrawal
from .v4_claim_dates import VISIBLE_PREFERENCE_SUBJECT, instant


class ProjectionStore(Protocol):
    """The part of an open v4 store that projection reads."""

    @property
    def connection(self) -> sqlite3.Connection: ...

    def read_snapshot(self) -> AbstractContextManager[None]: ...

    def state(self) -> Mapping[str, object]: ...

    def get_records(self, record_ids: Sequence[str]) -> Sequence[Mapping[str, object]]: ...


class ProjectGraph(Protocol):
    """Call shape of the legacy function that projects a legacy graph into a vault.

    ``digest`` is the hash of the graph as selected, and the two keyword arguments
    name the schema versions of the canonical store and of the projected payload.
    """

    def __call__(
        self,
        graph: dict[str, object],
        vault: Path,
        root_name: str,
        mode: str,
        manifest_key: str,
        root_id: str | None,
        digest: str,
        force_current_digest: str | None,
        *,
        canonical_store_schema_version: str,
        projection_payload_schema_version: str,
        locked_store: LockedStore,
    ) -> object: ...


@dataclass(frozen=True)
class ProjectionDependencies:
    """Legacy callbacks, schema versions and record limits for one projection.

    ``max_records`` is the largest number of records one projection may hold.
    ``max_root_records`` is the number of priority roots selected first when the
    store holds more records than that.
    """

    collections: tuple[str, ...]
    max_root_records: int
    max_records: int
    blank_graph: Callable[[], object]
    validate_graph: Callable[[Mapping[str, object]], object]
    stable_hash: Callable[[object, int], str]
    project_graph: ProjectGraph
    canonical_schema_version: str
    projection_schema_version: str


def object_dict(value: object, *, label: str) -> dict[str, object]:
    """Narrow one validated JSON boundary to a string-keyed object."""

    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    raw = cast(Mapping[object, object], value)
    if not all(isinstance(key, str) for key in raw):
        raise ValueError(f"{label} keys must be strings")
    return {str(key): child for key, child in raw.items()}


def graph_records(graph: Mapping[str, object], collection: str) -> list[dict[str, object]]:
    """Return one validated mutable legacy graph collection."""

    value = graph.get(collection, [])
    if not isinstance(value, list):
        raise ValueError(f"Graph collection {collection!r} must be a list")
    records = cast(list[object], value)
    if not all(isinstance(item, dict) for item in records):
        raise ValueError(f"Graph collection {collection!r} must contain objects")
    return cast(list[dict[str, object]], records)


def forward_closure(store: ProjectionStore, roots: Sequence[str]) -> set[str]:
    """Return the current forward-reference closure for bounded roots."""

    selected = set(roots)
    frontier = set(roots)
    while frontier:
        targets: set[str] = set()
        ordered = sorted(frontier)
        for start in range(0, len(ordered), 400):
            batch = ordered[start : start + 400]
            placeholders = ",".join("?" for _ in batch)
            rows = store.connection.execute(
                f"""
                SELECT DISTINCT rr.target_record_id
                FROM revision_refs rr
                JOIN records r ON r.record_id=rr.record_id
                              AND r.current_revision=rr.revision
                WHERE rr.record_id IN ({placeholders})
                """,
                batch,
            )
            targets.update(str(row[0]) for row in rows)
        frontier = targets - selected
        selected.update(frontier)
    return selected


def records_graph(
    store: ProjectionStore,
    record_ids: set[str],
    *,
    projection_metadata: Mapping[str, object] | None = None,
    dependencies: ProjectionDependencies,
) -> dict[str, object]:
    """Convert selected current records to the validated legacy graph shape."""

    graph = object_dict(dependencies.blank_graph(), label="Legacy graph")
    state = store.state()
    graph["updated_at"] = state["updated_at"]
    graph["next_watermark"] = int(cast(int, state["watermark"])) + 1
    graph["journal_anchor"] = {
        "watermark": int(cast(int, state["watermark"])),
        "entry_hash": state["journal_head_hash"],
    }
    ordered = sorted(record_ids)
    for start in range(0, len(ordered), 2_000):
        for item in store.get_records(ordered[start : start + 2_000]):
            payload = item.get("payload")
            if not isinstance(payload, dict):
                raise ValueError(f"Current payload is unavailable for {item['record_id']}")
            payload_object = object_dict(copy.deepcopy(payload), label="Current projection payload")
            graph_records(graph, str(item["collection"])).append(payload_object)
    for collection in dependencies.collections:
        graph_records(graph, collection).sort(key=lambda item: str(item.get("id", "")))
    if projection_metadata:
        graph["projection_hot_set"] = dict(projection_metadata)
    _validate_projection(graph, dependencies)
    return graph


def _validate_projection(graph: dict[str, object], dependencies: ProjectionDependencies) -> None:
    validation = object_dict(
        dependencies.validate_graph(graph), label="Projection graph validation"
    )
    if not bool(validation.get("valid")):
        errors_value = validation.get("errors", [])
        if not isinstance(errors_value, list):
            raise ValueError("Projection validation errors must be a list")
        errors = [str(item) for item in cast(list[object], errors_value)]
        raise ValueError("Generated bounded v4 graph is invalid: " + "; ".join(errors))


# The same authorized dates feed root selection and the labels on the selected notes.
_PERIODS = f"""
    SELECT c.record_id, s.record_id AS surface, c.lifecycle,
           json_extract(cp.payload_json,'$.valid_from') AS start,
           json_extract(cp.payload_json,'$.valid_to') AS finish,
           tedd_claim_period(c.lifecycle,json_extract(cp.payload_json,'$.active'),c.source_tier,
                 json_extract(cp.payload_json,'$.valid_from'),json_extract(cp.payload_json,'$.valid_to')) AS period
    FROM records c
    JOIN record_revision_payloads cp ON cp.record_id=c.record_id AND cp.revision=c.current_revision
    JOIN records s ON s.record_id=json_extract(cp.payload_json,'$.surface_ref')
    WHERE c.collection='claims' AND c.sensitive=0
      AND s.collection='claim_surfaces' AND s.lifecycle='active' AND s.sensitive=0
      AND c.lifecycle NOT IN ('redacted','tombstoned')
      AND (COALESCE(json_extract(cp.payload_json,'$.family'),'')<>'preference' OR EXISTS (
          SELECT 1 FROM record_revision_payloads sp
          JOIN records er ON er.record_id=json_extract(sp.payload_json,'$.subject_refs[0]')
          JOIN record_revision_payloads ep ON ep.record_id=er.record_id AND ep.revision=er.current_revision
          WHERE sp.record_id=s.record_id AND sp.revision=s.current_revision
            AND {VISIBLE_PREFERENCE_SUBJECT}))
"""


def _claim_window(
    store: ProjectionStore, selected: set[str], metadata: dict[str, object]
) -> dict[str, str]:
    """Keep only selected labels. Account for changes beyond the root limit in freshness."""
    periods: dict[str, str] = {}
    since: datetime | None = None
    until: datetime | None = None
    rows = store.connection.execute(f"""
        WITH intervals AS ({_PERIODS})
        SELECT record_id, lifecycle, start, finish, period,
               SUM(period='effective') OVER (PARTITION BY surface)
        FROM intervals
    """)
    for key, lifecycle, start, end, period, count in rows:
        if period == "unavailable":
            if key in selected and lifecycle in ("quarantined", "candidate"):
                periods[key] = "checking"
            continue
        if key in selected:
            conflict = period == "effective" and (lifecycle == "conflicting" or count > 1)
            periods[key] = "contested" if conflict else period
        # The most recent and next boundary identify a stable interval, even on clock rollback.
        previous = instant(end if period == "historical" else start)
        following = instant(start if period == "upcoming" else end)
        if period != "upcoming" and previous and (since is None or previous > since):
            since = previous
        if period != "historical" and following and (until is None or following < until):
            until = following
    if since:
        metadata["effective_since"] = since.isoformat()
    if until:
        metadata["refresh_at"] = until.isoformat()
    return periods


def projection_graph(
    store: ProjectionStore,
    *,
    dependencies: ProjectionDependencies,
) -> tuple[dict[str, object], dict[str, object]]:
    """Read roots, dates, closure, and payloads in one pinned snapshot."""
    with store.read_snapshot():
        return _selected_graph(store, dependencies)


def _selected_graph(
    store: ProjectionStore, dependencies: ProjectionDependencies
) -> tuple[dict[str, object], dict[str, object]]:
    """Select and materialize the bounded current-state projection."""

    total = int(store.connection.execute("SELECT COUNT(*) FROM records").fetchone()[0])
    if total <= dependencies.max_records:
        roots = [
            str(row[0])
            for row in store.connection.execute("SELECT record_id FROM records ORDER BY record_id")
        ]
        selected = set(roots)
        strategy = "complete_current_state"
    else:
        roots = [
            str(row[0])
            for row in store.connection.execute(
                f"""
                WITH intervals AS ({_PERIODS})
                SELECT r.record_id
                FROM records r
                LEFT JOIN intervals i ON i.record_id=r.record_id
                LEFT JOIN record_revision_payloads p
                  ON r.collection IN ('open_loops','decisions')
                  AND p.record_id=r.record_id AND p.revision=r.current_revision
                ORDER BY
                  CASE
                    WHEN i.period='effective' THEN 2
                    WHEN r.lifecycle IN ('redacted','tombstoned','superseded') THEN 11
                    WHEN r.collection='open_loops'
                      AND json_extract(p.payload_json,'$.status') IN ('open','candidate')
                      AND json_extract(p.payload_json,'$.resolved_at') IS NULL THEN 0
                    WHEN r.collection='decisions'
                      AND json_extract(p.payload_json,'$.status') IN ('accepted','current')
                      AND json_extract(p.payload_json,'$.superseded_by') IS NULL THEN 1
                    WHEN i.period='upcoming' THEN 3
                    WHEN r.collection='claims' THEN 10
                    WHEN r.collection='decisions' THEN 3
                    WHEN r.collection='open_loops' THEN 4
                    WHEN r.collection='receipts' THEN 5
                    WHEN r.collection='events' THEN 6
                    WHEN r.collection='claim_surfaces' THEN 7
                    WHEN r.collection='entities' THEN 8
                    WHEN r.collection='observations' THEN 9
                    ELSE 10
                  END,
                  CASE WHEN r.lifecycle='conflicting' THEN 0 ELSE 1 END,
                  r.last_watermark DESC,
                  r.record_id
                LIMIT ?
                """,
                (dependencies.max_root_records,),
            )
        ]
        selected = forward_closure(store, roots)
        while len(selected) > dependencies.max_records and len(roots) > 1:
            roots = roots[: max(1, len(roots) // 2)]
            selected = forward_closure(store, roots)
        if len(selected) > dependencies.max_records:
            raise ValueError("One projection root expands beyond the bounded hot-set limit")
        strategy = "priority_hot_set_with_reference_closure"
    metadata: dict[str, object] = {
        "strategy": strategy,
        "canonical_record_count": total,
        "root_record_count": len(roots),
        "projected_record_count": len(selected),
        "record_limit": dependencies.max_records,
        "complete": len(selected) == total,
    }
    periods = _claim_window(store, selected, metadata)
    graph = records_graph(store, selected, projection_metadata=metadata, dependencies=dependencies)
    if (
        periods
        or graph_records(graph, "claims")
        or "refresh_at" in metadata
        or "effective_since" in metadata
    ):
        graph["claim_periods"] = periods
    return graph, metadata


def mask_source_uris(graph: dict[str, object]) -> None:
    """Keep archived source identifiers out of ordinary review-safe projection."""
    for source in graph_records(graph, "sources"):
        uri = source.get("uri")
        if isinstance(uri, str) and uri.strip().casefold().startswith("tedd-source:"):
            source["uri"] = "[withheld in review_safe mode]"


def project_locked(
    store: ProjectionStore,
    *,
    vault: Path,
    root_name: str,
    mode: str,
    manifest_key: str,
    root_id: str | None,
    force_current_digest: str | None,
    dependencies: ProjectionDependencies,
    withdrawal: PreparedWithdrawal | None = None,
) -> dict[str, object]:
    """Select after taking the vault lock. A pending withdrawal can only retire files."""

    with store.read_snapshot():
        state = store.state()
        graph, hot_set = _selected_graph(store, dependencies)
        locked_store = LockedStore(
            str(state["store_id"]),
            int(cast(int, state["generation"])),
            int(cast(int, state["watermark"])) - int(withdrawal is not None),
            withdrawal,
        )
    digest = dependencies.stable_hash(graph, 64)
    if mode == "review_safe":
        mask_source_uris(graph)
        _validate_projection(graph, dependencies)
    result = object_dict(
        dependencies.project_graph(
            graph,
            vault,
            root_name,
            mode,
            manifest_key,
            root_id,
            digest,
            force_current_digest,
            canonical_store_schema_version=dependencies.canonical_schema_version,
            projection_payload_schema_version=dependencies.projection_schema_version,
            locked_store=locked_store,
        ),
        label="Projection result",
    )
    if withdrawal is not None:
        publish = withdrawal.publish
        if result.get("status") != WITHDRAWING or publish is None:
            raise ValueError("Retirement did not finish")
        withdrawal.state = dict(state)
        withdrawal.publish = lambda: _report(publish(), hot_set, digest)
        return result
    return _report(result, hot_set, digest)


def _report(
    result: dict[str, object], hot_set: dict[str, object], digest: str
) -> dict[str, object]:
    """Attach selection details only after publication has a real outcome."""
    if result.get("publication_complete") is False:
        # The selection can be complete even when the files on disk are stale.
        hot_set["selection_complete"] = hot_set.pop("complete")
        hot_set["selected_record_count"] = hot_set.pop("projected_record_count")
    return {**result, "hot_set": hot_set, "projection_digest": digest}


__all__ = [
    "ProjectionDependencies",
    "ProjectionStore",
    "forward_closure",
    "graph_records",
    "object_dict",
    "project_locked",
    "projection_graph",
    "records_graph",
]
