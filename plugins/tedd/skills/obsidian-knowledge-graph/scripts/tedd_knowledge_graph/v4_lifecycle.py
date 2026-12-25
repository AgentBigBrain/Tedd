"""Initialization and reviewed lifecycle-mutation services for v4.

The flat integration module supplies legacy and storage policy at call time.
Keeping those dependencies explicit makes this module acyclic and lets the
compatibility facade preserve its historical monkeypatch seams.
"""

from __future__ import annotations

import argparse
import copy
import json
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TypedDict, cast

from tedd_knowledge_graph import v4_projection
from tedd_knowledge_graph.v4_claim_dates import CONFIRMING_TIERS
from tedd_knowledge_graph.v4_cli_contracts import InitializeRequest
from tedd_knowledge_graph.v4_transactions import RedactionGuard


class ProducerArguments(TypedDict):
    """Producer identity and base watermark handed to ``apply_changes`` for a mutation."""

    producer_agent_id: str
    task_id: str
    parent_task_id: str | None
    run_id: str
    based_on_watermark: int


class PriorRecord(TypedDict):
    collection: str
    revision: int
    payload: dict[str, object]


class LifecycleStore(Protocol):
    """The part of an open v4 store that initialization and lifecycle mutations use.

    The store is a context manager. ``watermark`` is its committed watermark.
    """

    connection: sqlite3.Connection
    readonly: bool

    def __enter__(self) -> LifecycleStore: ...

    def __exit__(self, *_: object) -> None: ...

    def close(self) -> None: ...

    @property
    def watermark(self) -> int: ...

    def validate(self, *, full: bool = False) -> dict[str, object]: ...

    def state(self) -> Mapping[str, object]: ...

    def checkpoint(self, mode: str = "PASSIVE") -> Mapping[str, object]: ...

    def get_record(self, record_id: str, revision: int | None = None) -> Mapping[str, object]: ...

    def records_referencing(
        self,
        target_ids: Sequence[str],
        *,
        ref_kinds: Sequence[str] | None = None,
        limit: int = 500,
    ) -> Sequence[Mapping[str, object]]: ...

    def apply_changes(
        self,
        changes: Sequence[object],
        *,
        fingerprint: str,
        action: str,
        discovery_kind: str,
        producer_agent_id: str,
        task_id: str,
        parent_task_id: str | None,
        run_id: str,
        based_on_watermark: int,
        expected_revisions: Mapping[str, object],
        idempotency_key: str,
        redaction_count: int = 0,
        preflight: Callable[[], None] | None = None,
    ) -> dict[str, object]: ...


class StoreLock(Protocol):
    """Call shape of the lock factory: a context manager that holds one path's lock.

    ``timeout_seconds`` is how long to wait for the lock.
    """

    def __call__(self, path: Path, timeout_seconds: float) -> AbstractContextManager[None]: ...


class OpenStore(Protocol):
    """Call shape of the function that opens the existing store at ``path``."""

    def __call__(
        self,
        path: str | Path,
        *,
        readonly: bool = False,
        plan_hmac_key: bytes | str | None = None,
    ) -> LifecycleStore: ...


class CreateStore(Protocol):
    """Call shape of the function that creates a new store at ``path`` and opens it."""

    def __call__(
        self, path: str | Path, *, plan_hmac_key: bytes | str | None = None
    ) -> LifecycleStore: ...


class RecordChangeFactory(Protocol):
    """Call shape of the constructor for one record change given to ``apply_changes``."""

    def __call__(
        self,
        record_id: str,
        collection: str,
        payload: Mapping[str, object],
        change_kind: str = "upsert",
        expected_revision: object = ...,
        refs: Sequence[Mapping[str, object]] = (),
        semantic_keys: Sequence[object] = (),
        search_text: str | None = None,
    ) -> object: ...


@dataclass(frozen=True)
class InitializeDependencies:
    """Configuration, locking and storage callbacks that ``initialize_v4`` needs."""

    config_schema_version: str
    store_lock: StoreLock
    load_config: Callable[[Path], object]
    normalize_space: Callable[[object], str]
    secure_state_path: Callable[[str, str], Path]
    detect_store: Callable[[str | Path], str]
    create_store: CreateStore
    open_store: OpenStore
    atomic_write: Callable[[Path, str, int], None]
    utc_now: Callable[[], str]


@dataclass(frozen=True)
class MutationDependencies:
    """Legacy and storage callbacks that the lifecycle mutations need.

    Used by ``producer_arguments``, ``resolve_loop_v4`` and ``redact_v4``.
    """

    collections: tuple[str, ...]
    producer_from_args: Callable[[argparse.Namespace], object]
    normalize_space: Callable[[object], str]
    normalize_key: Callable[[object], str]
    blank_graph: Callable[[], object]
    resolve_loop: Callable[[dict[str, object], str, str], object]
    redact_record: Callable[[dict[str, object], str], object]
    redact_payload: Callable[[dict[str, object]], None]
    concurrency_conflict: type[Exception]
    stable_hash: Callable[[object, int], str]
    canonical_json: Callable[[object], str]
    open_store: OpenStore
    record_change: RecordChangeFactory
    projection_dependencies: v4_projection.ProjectionDependencies


def _object_dict(value: object, *, label: str) -> dict[str, object]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    raw = cast(Mapping[object, object], value)
    if not all(isinstance(key, str) for key in raw):
        raise ValueError(f"{label} keys must be strings")
    return {str(key): child for key, child in raw.items()}


def _integer(value: object, *, label: str) -> int:
    if not isinstance(value, (str, bytes, bytearray, int, float)):
        raise ValueError(f"{label} must be numeric")
    return int(value)


def _empty_store_operational_counts(store: LifecycleStore) -> dict[str, int]:
    tables = (
        "idempotency_keys",
        "identity_schemes",
        "consumers",
        "subscriptions",
        "audit_checkpoints",
        "schema_migrations",
        "migration_metadata",
    )
    return {
        table: int(store.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        for table in tables
    }


def initialize_v4(
    request: InitializeRequest,
    *,
    config_path: Path,
    lock_timeout: float,
    dependencies: InitializeDependencies,
) -> dict[str, object]:
    """Create and bind one valid, empty v4 store without seeding knowledge."""

    target = request.target_path
    created = False
    store: LifecycleStore | None = None
    cleanup = (
        target,
        Path(f"{target}-wal"),
        Path(f"{target}-shm"),
        target.with_name(f"{target.name}.plan.key"),
    )
    preexisting_artifacts = {candidate: candidate.exists() for candidate in cleanup}
    with dependencies.store_lock(config_path, lock_timeout):
        current_config = _object_dict(
            dependencies.load_config(config_path),
            label="Knowledge graph configuration",
        )
        configured_raw = dependencies.normalize_space(current_config.get("store_path"))
        if configured_raw:
            configured = dependencies.secure_state_path(
                configured_raw, "Configured canonical store"
            )
            if configured != target:
                raise ValueError("Configuration no longer points at the requested fresh v4 target")

        with dependencies.store_lock(target, lock_timeout):
            detected = dependencies.detect_store(target)
            if detected == "json_v3":
                raise ValueError(
                    "init-v4 is only for a fresh installation; use upgrade-v4 for a v3 JSON graph"
                )
            if detected not in {"missing", "sqlite_v4"}:
                raise ValueError(f"Refusing to initialize over existing {detected} state: {target}")
            try:
                if detected == "missing":
                    created = True
                    store = dependencies.create_store(target)
                    status = "initialized_empty_store"
                else:
                    store = dependencies.open_store(target, readonly=True)
                    status = "already_initialized"

                validation = store.validate(full=True)
                operational_counts = _empty_store_operational_counts(store)
                canonical_counts = _object_dict(
                    validation.get("counts", {}), label="Validation counts"
                )
                empty = (
                    validation.get("valid") is True
                    and _integer(canonical_counts.get("records", -1), label="record count") == 0
                    and _integer(canonical_counts.get("revisions", -1), label="revision count") == 0
                    and _integer(canonical_counts.get("mutations", -1), label="mutation count") == 0
                    and all(count == 0 for count in operational_counts.values())
                )
                if not validation.get("valid"):
                    errors_value = validation.get("errors", [])
                    if not isinstance(errors_value, list):
                        raise ValueError("Fresh v4 validation errors must be a list")
                    errors = [str(item) for item in cast(list[object], errors_value)]
                    raise ValueError("Fresh v4 store failed full validation: " + "; ".join(errors))
                if not configured_raw and not empty:
                    raise ValueError(
                        "Refusing to adopt an unbound v4 store that contains canonical or coordination state"
                    )
                if created and not empty:
                    raise ValueError("Fresh v4 initialization unexpectedly created graph data")

                state = dict(store.state())
                if not store.readonly:
                    store.checkpoint("TRUNCATE")
                store.close()
                store = None

                plan_key_path = target.with_name(f"{target.name}.plan.key")
                if not plan_key_path.exists():
                    with dependencies.open_store(target, readonly=False) as writable_store:
                        writable_store.checkpoint("TRUNCATE")

                activated_config = copy.deepcopy(current_config)
                activated_config.update(
                    {
                        "schema_version": dependencies.config_schema_version,
                        "store_path": str(target),
                        "canonical_store_format": "sqlite_v4_wal",
                        "updated_at": dependencies.utc_now(),
                    }
                )
                config_changed = any(
                    current_config.get(key) != activated_config.get(key)
                    for key in (
                        "schema_version",
                        "store_path",
                        "canonical_store_format",
                    )
                )
                if config_changed:
                    dependencies.atomic_write(
                        config_path,
                        json.dumps(activated_config, indent=2, sort_keys=True) + "\n",
                        0o600,
                    )
                if detected == "sqlite_v4" and not configured_raw:
                    status = "recovered_empty_store"
                return {
                    "status": status,
                    "target": str(target),
                    "config": str(config_path),
                    "config_changed": config_changed,
                    "seeded_records": 0,
                    "plan_key_created": (
                        not preexisting_artifacts[plan_key_path] and plan_key_path.exists()
                    ),
                    "operational_counts": operational_counts,
                    "target_state": state,
                    "target_validation": validation,
                }
            except Exception:
                if store is not None:
                    store.close()
                    store = None
                if created:
                    for candidate in cleanup:
                        if not preexisting_artifacts[candidate] and candidate.exists():
                            candidate.unlink()
                raise


def producer_arguments(
    args: argparse.Namespace,
    store: LifecycleStore,
    *,
    dependencies: MutationDependencies,
) -> ProducerArguments:
    """Return the producer identity and base watermark for a maintenance mutation.

    The identity comes from the ``producer_from_args`` callback and the watermark
    from ``args.based_on_watermark``.

    Raises:
        ValueError: When the producer agent, task or run ID is empty; when the
            based-on watermark is missing or not numeric; or when it lies outside
            the range 0 to the store's watermark.
    """
    producer = _object_dict(dependencies.producer_from_args(args), label="Mutation producer")
    agent_id = dependencies.normalize_space(producer.get("agent_id"))
    task_id = dependencies.normalize_space(producer.get("task_id"))
    run_id = dependencies.normalize_space(producer.get("run_id"))
    if not agent_id or not task_id or not run_id:
        raise ValueError("v4 maintenance mutations require producer agent, task, and run IDs")
    parent_task_id = dependencies.normalize_space(producer.get("parent_task_id")) or None
    based_on = getattr(args, "based_on_watermark", None)
    if based_on is None:
        raise ValueError("v4 maintenance mutations require --based-on-watermark")
    based_on_watermark = _integer(based_on, label="based-on watermark")
    if not 0 <= based_on_watermark <= store.watermark:
        raise ValueError("based-on watermark is outside committed v4 state")
    return {
        "producer_agent_id": agent_id,
        "task_id": task_id,
        "parent_task_id": parent_task_id,
        "run_id": run_id,
        "based_on_watermark": based_on_watermark,
    }


def resolve_loop_v4(
    store_path: Path,
    args: argparse.Namespace,
    *,
    dependencies: MutationDependencies,
) -> dict[str, object]:
    """Resolve one open loop and record the change as one journal mutation.

    Opens the store for writing and hands the loop's current payload, inside an
    otherwise blank legacy graph, to the ``resolve_loop`` callback. When the
    callback reports a change, the payload is written back with change kind
    ``resolve_loop`` against the revision that was read.

    Args:
        args: Supplies ``id``, ``resolution``, the producer fields,
            ``based_on_watermark`` and an optional ``discovery_kind`` (default
            ``loop_resolution``).

    Returns:
        The callback's ``result`` and the store watermark. When the callback
        reports no change, ``status`` is ``unchanged``. Otherwise ``apply_changes``
        supplies the status (``applied`` or ``duplicate``) and mutation details.

    Raises:
        KeyError: When the store has no record with the requested loop ID.
        ValueError: When ``producer_arguments`` refuses the producer or watermark,
            when the loop ID or the resolution is empty, or when the record is
            redacted, withheld or outside ``open_loops``.
    """
    with dependencies.open_store(store_path, readonly=False) as store:
        producer = producer_arguments(args, store, dependencies=dependencies)
        record_id = dependencies.normalize_space(getattr(args, "id", None))
        resolution = dependencies.normalize_space(getattr(args, "resolution", None))
        if not record_id or not resolution:
            raise ValueError("Loop ID and resolution are required")
        item = store.get_record(record_id)
        if item["collection"] != "open_loops":
            raise ValueError(f"Record is not an open loop: {record_id}")
        payload = _object_dict(copy.deepcopy(item["payload"]), label="Open-loop payload")
        result = _object_dict(
            dependencies.resolve_loop(
                {
                    **_object_dict(dependencies.blank_graph(), label="Legacy graph"),
                    "open_loops": [payload],
                },
                record_id,
                resolution,
            ),
            label="Loop-resolution result",
        )
        if not result.get("changed"):
            return {
                "status": "unchanged",
                "result": result,
                "watermark": store.watermark,
            }
        fingerprint = dependencies.stable_hash(
            {
                "action": "resolve_loop",
                "record_id": record_id,
                "revision": item["revision"],
                "resolution": resolution,
            },
            64,
        )
        change = dependencies.record_change(
            record_id,
            "open_loops",
            payload,
            change_kind="resolve_loop",
            expected_revision=int(cast(int, item["revision"])),
        )
        applied = store.apply_changes(
            [change],
            fingerprint=fingerprint,
            action="resolve_loop",
            discovery_kind=(
                dependencies.normalize_key(getattr(args, "discovery_kind", None))
                or "loop_resolution"
            ),
            producer_agent_id=producer["producer_agent_id"],
            task_id=producer["task_id"],
            parent_task_id=producer["parent_task_id"],
            run_id=producer["run_id"],
            based_on_watermark=producer["based_on_watermark"],
            expected_revisions={record_id: item["revision"]},
            idempotency_key=f"resolve_loop:{record_id}:{fingerprint}",
        )
        return {"status": "updated", "result": result, **applied}


_REDACTION_LIMIT = 2_000


def _links(payload: Mapping[str, object], field: str) -> set[str]:
    values = payload.get(field, [])
    if not isinstance(values, list) or not all(isinstance(key, str) for key in values):
        raise ValueError(f"Invalid {field} in redaction lineage")
    return set(cast(list[str], values))


def _incoming(
    store: LifecycleStore, targets: set[str], kind: str | None = None
) -> list[Mapping[str, object]]:
    """Refuse to plan a partial cascade when a reverse lookup might have been capped."""
    if len(targets) > _REDACTION_LIMIT:
        raise ValueError("Redaction lineage exceeds the reviewed maintenance bound")
    ordered = sorted(targets)
    rows: dict[str, Mapping[str, object]] = {}
    for start in range(0, len(ordered), 500):
        batch = store.records_referencing(
            ordered[start : start + 500], ref_kinds=[kind] if kind else None, limit=_REDACTION_LIMIT
        )
        rows.update((str(row["record_id"]), row) for row in batch)
        if len(batch) == _REDACTION_LIMIT or len(rows) > _REDACTION_LIMIT:
            raise ValueError("Redaction lineage exceeds the reviewed maintenance bound")
    return list(rows.values())


def _redaction_selection(store: LifecycleStore, record_id: str) -> set[str]:
    """Include claims citing the withdrawn notes and candidate follow-ups from their sources."""
    target = store.get_record(record_id)
    related = _incoming(store, {record_id})
    selected = {record_id, *(str(row["record_id"]) for row in related)}
    if target["collection"] == "observations":
        citations = related
    else:
        payload = _object_dict(target["payload"], label="Redaction target")
        citations = _incoming(store, _links(payload, "observation_refs"), "observation")
    sources: set[str] = set()
    for row in citations:
        if row["collection"] == "claims" and row["record_id"] != record_id:
            claim = _object_dict(row["payload"], label="Citing claim")
            if claim.get("lifecycle") != "redacted":
                selected.add(str(row["record_id"]))
                sources.update(_links(claim, "evidence_refs"))
    for row in _incoming(store, sources, "evidence"):
        if row["collection"] == "open_loops":
            loop = _object_dict(row["payload"], label="Related open loop")
            if loop.get("status") == "candidate":
                selected.add(str(row["record_id"]))
    selected = v4_projection.forward_closure(
        cast(v4_projection.ProjectionStore, store), sorted(selected)
    )
    if len(selected) > _REDACTION_LIMIT:
        raise ValueError("Redaction closure exceeds the reviewed maintenance bound")
    return selected


@dataclass(frozen=True)
class _Support:
    basis: dict[str, dict[str, str]]
    schedule_sources: set[str]
    rescheduled_from: dict[str, str]

    def kind(self, source: str, origins: Sequence[str]) -> str | None:
        """Match a source to the occurrence it originally supported."""
        inputs = self.basis[source]
        return next((inputs[key] for key in origins if key in inputs), None)

    def origins(self, identifier: str) -> list[str]:
        """Follow only new occurrences created by reviewed reschedules."""
        chain = [identifier]
        while identifier in self.rescheduled_from:
            identifier = self.rescheduled_from[identifier]
            if identifier in chain:
                raise ValueError("Invalid reschedule lineage")
            chain.append(identifier)
        return chain


def _support_by_source(store: LifecycleStore, graph: dict[str, object]) -> _Support:
    """Read the origin of each live confirming packet once, inside the redaction bound.

    A pre-existing source without per-item provenance has an empty map. Never
    infer a second direct assertion from the number of capture envelopes.
    """
    support: dict[str, dict[str, str]] = {}
    schedule_sources: set[str] = set()
    rescheduled_from: dict[str, str] = {}
    for row in v4_projection.graph_records(graph, "sources"):
        if row.get("lifecycle") == "active" and row.get("source_tier") in CONFIRMING_TIERS:
            support[str(row["id"])] = {}
    sources = sorted(support)
    for start in range(0, len(sources), 500):
        batch = sources[start : start + 500]
        slots = ",".join("?" for _ in batch)
        for source, identifier, kind, target, successor in store.connection.execute(
            f"""
            SELECT h.record_id, b.key, b.value,
                   json_extract(m.details_json, '$.schedule_change.target_id'), n.record_id
            FROM record_revision_headers h
            JOIN mutations m ON m.watermark=h.watermark AND m.source_ref=h.record_id
            LEFT JOIN json_each(m.details_json, '$.input_basis') b
            LEFT JOIN mutation_changes n ON n.watermark=m.watermark
              AND n.collection='claims' AND n.revision=1
              AND json_extract(m.details_json, '$.schedule_change.action')='reschedule'
            WHERE h.revision=1 AND h.record_id IN ({slots})
            """,
            batch,
        ):
            if target:
                # An edit supplies a date, never independent support for the fact.
                schedule_sources.add(source)
                if successor:
                    rescheduled_from[successor] = target
            elif identifier:
                support[source][identifier] = kind
    return _Support(support, schedule_sources, rescheduled_from)


def _hold_suggestions(
    graph: dict[str, object],
    support: dict[str, dict[str, str]],
    affected: set[tuple[str, frozenset[str]]],
    dependencies: MutationDependencies,
) -> set[str]:
    """Pause an unconfirmed same-subject suggestion with no separate confirmation.

    Sharing a source cannot prove dependence. Replace only the active text,
    retain the earlier revision for explicit review and report the hold.
    """
    held: set[str] = set()
    for loop in v4_projection.graph_records(graph, "open_loops"):
        if loop.get("status") != "candidate" or loop.get("lifecycle") == "tombstoned":
            continue
        evidence = _links(loop, "evidence_refs")
        subjects = frozenset(_links(loop, "entity_refs"))
        same = {key for key in evidence if (key, subjects) in affected}
        if not same or not subjects:
            continue
        identifier = str(loop["id"])
        if any(
            support[key].get(identifier) == "direct" for key in (evidence - same) & support.keys()
        ):
            continue
        held.add(identifier)
        dependencies.redact_payload(loop)
        loop.pop("redacted_at")
        loop.update(
            lifecycle="tombstoned",
            status="withheld",
            authority_state="withheld",
            title=f"Withheld suggestion {dependencies.stable_hash(identifier, 16)}",
        )
    return held


def _predates_fold(
    store: LifecycleStore, claim: Mapping[str, object], origin: str, live_sources: set[str]
) -> bool:
    """Recognize an older graph's original independent assertion of the same fact.

    Later revisions merge citations. Only an uncited initial assertion with
    its own surviving evidence establishes this without per-input provenance.
    """
    payload = store.get_record(origin, 1)["payload"]
    if payload is None:
        return False
    original = _object_dict(payload, label="First claim revision")
    return (
        original.get("source_tier") in CONFIRMING_TIERS
        and not _links(original, "observation_refs")
        and bool(_links(original, "evidence_refs") & live_sources)
        and original["surface_ref"] == claim["surface_ref"]
        and original["value"] == claim["value"]
        and _links(original, "entity_refs") == _links(claim, "entity_refs")
    )


def _retire_recaps(
    store: LifecycleStore,
    graph: dict[str, object],
    result: dict[str, object],
    dependencies: MutationDependencies,
) -> set[str]:
    """Retire folds with no live basis, preserving uncertain history and independent evidence."""
    cascade = cast(list[str], result["cascaded_ids"])
    notes = {str(row["id"]): row for row in v4_projection.graph_records(graph, "observations")}
    withdrawn = notes.keys() & set(cascade)
    if not withdrawn:
        return set()
    live_notes = {key for key, row in notes.items() if row.get("lifecycle") == "active"}
    support = _support_by_source(store, graph)
    affected: set[tuple[str, frozenset[str]]] = set()
    uncertain: set[str] = set()
    for claim in v4_projection.graph_records(graph, "claims"):
        cited = _links(claim, "observation_refs")
        if claim.get("lifecycle") in ("redacted", "tombstoned") or not cited & withdrawn:
            continue
        identifier = str(claim["id"])
        sources = _links(claim, "evidence_refs") - support.schedule_sources
        # Automatic folds also name the note's own source. It cannot serve
        # as an independent confirmation, even if the archive retains it.
        other = sources - {str(notes[key]["source_ref"]) for key in cited}
        confirming = other & support.basis.keys()
        origins = support.origins(identifier)
        kinds = {support.kind(source, origins) for source in confirming}
        if "direct" in kinds or (
            None in kinds and _predates_fold(store, claim, origins[-1], confirming)
        ):
            continue
        subjects = frozenset(_links(claim, "entity_refs"))
        remaining = cited & live_notes
        if any(
            notes[key]["value"] == claim["value"]
            and _links(notes[key], "entity_refs") == subjects
            and notes[key]["source_tier"] in CONFIRMING_TIERS
            and notes[key]["source_ref"] in support.basis
            for key in remaining
        ):
            continue
        affected.update((source, subjects) for source in sources)
        if remaining or "mixed" in kinds or (None in kinds and len(sources) > 1):
            # Joint notes and older merged references can leave the basis unclear.
            uncertain.add(identifier)
            claim.update(active=False, lifecycle="tombstoned", value="[withheld]")
        else:
            dependencies.redact_payload(claim)
            cascade.append(identifier)
    held = _hold_suggestions(graph, support.basis, affected, dependencies)
    if held:
        result["withheld_candidate_ids"] = sorted(held)
    if uncertain:
        result["withheld_claim_ids"] = sorted(uncertain)
    return held | uncertain


def redact_v4(
    store_path: Path,
    args: argparse.Namespace,
    *,
    dependencies: MutationDependencies,
    retire: Callable[[v4_projection.ProjectionStore], None] | None = None,
) -> dict[str, object]:
    """Redact one record and its dependents and record it as one journal mutation.

    Include claims citing the affected notes in the bounded selection. Redact
    a recap that loses its last support. Withhold ambiguous candidate text in a
    separate revision without erasing its history. Refuse a concurrent change
    to the selected graph before writing any of these changes.

    An archived source record (URI starting with ``tedd-source:``) other than the
    target is not redacted: its prior payload is put back, it is removed from the
    result's ``cascaded_ids``, and the result gains a ``source_retention`` entry.
    Erasing a whole archived source is a separate, explicit operation.

    Args:
        args: Supplies ``id``, the producer fields, ``based_on_watermark`` and an
            optional ``discovery_kind`` (default ``redaction``).

    Returns:
        The callback's ``result`` and the store watermark. When the callback
        reports no change, ``status`` is ``unchanged``. Otherwise ``apply_changes``
        supplies the status (``applied`` or ``duplicate``) and mutation details.

    Raises:
        KeyError: When the store has no record with the requested ID.
        ValueError: When ``producer_arguments`` refuses the producer or watermark,
            when the record ID is empty, when the selection holds more than 2,000
            records, or when the selection cannot be converted to a valid legacy
            graph.
    """
    with dependencies.open_store(store_path, readonly=False) as store:
        producer = producer_arguments(args, store, dependencies=dependencies)
        record_id = dependencies.normalize_space(getattr(args, "id", None))
        if not record_id:
            raise ValueError("Redaction record ID is required")
        watermark = store.watermark
        selected = _redaction_selection(store, record_id)
        projection_store = cast(v4_projection.ProjectionStore, store)
        graph = v4_projection.records_graph(
            projection_store,
            selected,
            dependencies=dependencies.projection_dependencies,
        )
        before: dict[str, PriorRecord] = {}
        for collection in dependencies.collections:
            for payload in v4_projection.graph_records(graph, collection):
                payload_id = dependencies.normalize_space(payload.get("id"))
                if not payload_id:
                    raise ValueError(f"Graph {collection} record is missing an ID")
                record = store.get_record(payload_id)
                before[payload_id] = {
                    "collection": collection,
                    "revision": int(cast(int, record["revision"])),
                    "payload": copy.deepcopy(payload),
                }
        # An archived source is an independently retained original, not part of
        # one claim's text. A claim-only redaction blocks that claim's historical
        # evidence path, but must not erase shared originals or source records.
        # Whole-source erasure is the separate, explicit archive-forget operation.
        retained_sources = {
            key
            for key, prior in before.items()
            if key != record_id
            and prior["collection"] == "sources"
            and str(prior["payload"].get("uri", "")).startswith("tedd-source:")
        }
        result = _object_dict(
            dependencies.redact_record(graph, record_id), label="Redaction result"
        )
        if retained_sources:
            for source in v4_projection.graph_records(graph, "sources"):
                source_id = str(source.get("id", ""))
                if source_id in retained_sources:
                    source.clear()
                    source.update(copy.deepcopy(before[source_id]["payload"]))
            cascaded = result.get("cascaded_ids", [])
            if isinstance(cascaded, list):
                result["cascaded_ids"] = [item for item in cascaded if item not in retained_sources]
            result["source_retention"] = {
                "status": "shared_source_retained",
                "retained_source_records": len(retained_sources),
                "redacted_lineage_readable": False,
                "archive_erased": False,
                "whole_source_forget_requires_explicit_request": True,
            }
        if not result.get("changed"):
            return {
                "status": "unchanged",
                "result": result,
                "watermark": store.watermark,
            }
        held = _retire_recaps(store, graph, result, dependencies)
        changes: list[object] = []
        changed_record_ids: list[str] = []
        for collection in dependencies.collections:
            for payload in v4_projection.graph_records(graph, collection):
                payload_id = dependencies.normalize_space(payload.get("id"))
                if not payload_id:
                    raise ValueError(f"Graph {collection} record is missing an ID")
                prior = before[payload_id]
                if dependencies.canonical_json(payload) == dependencies.canonical_json(
                    prior["payload"]
                ):
                    continue
                changes.append(
                    dependencies.record_change(
                        payload_id,
                        collection,
                        payload,
                        change_kind="withhold" if payload_id in held else "redact",
                        expected_revision=prior["revision"],
                    )
                )
                changed_record_ids.append(payload_id)
        expected_revisions = {
            changed_id: before[changed_id]["revision"] for changed_id in changed_record_ids
        }
        fingerprint = dependencies.stable_hash(
            {
                "action": "redact",
                "record_id": record_id,
                "revisions": expected_revisions,
            },
            64,
        )

        def ensure_unchanged() -> None:
            if store.watermark != watermark:
                raise dependencies.concurrency_conflict("Graph changed during redaction review")

        guard: Callable[[], None] = ensure_unchanged
        if retire is not None:
            guard = RedactionGuard(ensure_unchanged, lambda: retire(projection_store))

        applied = store.apply_changes(
            changes,
            fingerprint=fingerprint,
            action="redact",
            discovery_kind=(
                dependencies.normalize_key(getattr(args, "discovery_kind", None)) or "redaction"
            ),
            producer_agent_id=producer["producer_agent_id"],
            task_id=producer["task_id"],
            parent_task_id=producer["parent_task_id"],
            run_id=producer["run_id"],
            based_on_watermark=producer["based_on_watermark"],
            expected_revisions=expected_revisions,
            idempotency_key=f"redact:{record_id}:{fingerprint}",
            redaction_count=len(changes) - len(held),
            preflight=guard,
        )
        return {"status": "updated", "result": result, **applied}


__all__ = [
    "CreateStore",
    "InitializeDependencies",
    "LifecycleStore",
    "MutationDependencies",
    "OpenStore",
    "RecordChangeFactory",
    "StoreLock",
    "initialize_v4",
    "producer_arguments",
    "redact_v4",
    "resolve_loop_v4",
]
