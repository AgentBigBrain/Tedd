"""Recall-index and projection coordination for legacy CLI operations."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

JsonObject = dict[str, object]


class RecallIndexHealthy(Protocol):
    def __call__(self, path: Path, /, *, full: bool = False) -> bool: ...


class EnsureRecallIndex(Protocol):
    def __call__(
        self,
        graph: JsonObject,
        store_path: Path,
        canonical_digest: str,
        timeout_seconds: float,
        *,
        force: bool = False,
    ) -> JsonObject: ...


class ProjectLatestFromStore(Protocol):
    def __call__(
        self,
        store_path: Path,
        vault: Path,
        root_name: str,
        mode: str,
        manifest_key: str,
        root_id: str | None,
        timeout_seconds: float,
        force_current_digest: str | None = None,
    ) -> JsonObject: ...


@dataclass(frozen=True)
class CoordinationDependencies:
    """Facade hooks and schema versions used by the coordination functions.

    ``default_lock_timeout_seconds`` is the lock timeout ``maybe_project_latest``
    uses when the parsed arguments carry no ``lock_timeout``.
    """

    index_schema_version: str
    graph_schema_version: str
    default_lock_timeout_seconds: float
    recall_index_path: Callable[[Path], Path]
    read_recall_index_meta: Callable[[Path], dict[str, str]]
    recall_index_healthy: RecallIndexHealthy
    committed_watermark: Callable[[JsonObject], int]
    load_graph_with_digest: Callable[[Path], tuple[JsonObject, str, str]]
    ensure_recall_index: EnsureRecallIndex
    resolve_projection: Callable[[argparse.Namespace, JsonObject], tuple[Path, str]]
    project_latest_from_store: ProjectLatestFromStore
    normalize_space: Callable[[object], str]


def index_status(
    graph: JsonObject,
    store_path: Path,
    canonical_digest: str,
    dependencies: CoordinationDependencies,
) -> JsonObject:
    """Describe the recall index of a store and whether it matches the given graph.

    Returns:
        A mapping with the index path, whether the file exists, the result of the
        full health check, the index metadata, and the graph's digest and committed
        watermark. ``current`` is true only when the index is healthy and its
        metadata records the expected index schema version, graph schema version,
        canonical digest and committed watermark.
    """
    path = dependencies.recall_index_path(store_path)
    metadata = dependencies.read_recall_index_meta(path)
    healthy = dependencies.recall_index_healthy(path, full=True)
    current = bool(
        healthy
        and metadata.get("index_schema_version") == dependencies.index_schema_version
        and metadata.get("graph_schema_version") == dependencies.graph_schema_version
        and metadata.get("canonical_sha256") == canonical_digest
        and metadata.get("canonical_watermark") == str(dependencies.committed_watermark(graph))
    )
    return {
        "path": str(path),
        "exists": path.is_file(),
        "healthy": healthy,
        "current": current,
        "canonical_sha256": canonical_digest,
        "canonical_watermark": dependencies.committed_watermark(graph),
        "metadata": metadata,
    }


def ensure_latest_recall_index(
    store_path: Path,
    timeout_seconds: float,
    dependencies: CoordinationDependencies,
) -> JsonObject:
    """Refresh the recall index and confirm the store did not change meanwhile.

    Loads the graph, refreshes the index for its digest, then loads the store again.
    When the digest is unchanged the index result is returned. After three attempts
    that each saw a different digest, the last result is returned with ``status`` set
    to ``canonical_advanced_during_reindex`` and ``current`` set to false.
    """
    result: JsonObject = {}
    for _ in range(3):
        graph, digest, _ = dependencies.load_graph_with_digest(store_path)
        result = dependencies.ensure_recall_index(graph, store_path, digest, timeout_seconds)
        _, latest_digest, _ = dependencies.load_graph_with_digest(store_path)
        if latest_digest == digest:
            return result
    return {
        **result,
        "status": "canonical_advanced_during_reindex",
        "current": False,
    }


def maybe_project_latest(
    args: argparse.Namespace,
    config: JsonObject,
    store_path: Path,
    dependencies: CoordinationDependencies,
) -> JsonObject | None:
    """Project the store into the configured vault when ``--project`` was requested.

    A missing ``mode`` argument defaults to ``review_safe`` and a missing
    ``lock_timeout`` to ``dependencies.default_lock_timeout_seconds``.

    Returns:
        The projection result, or ``None`` when ``args.project`` is missing or false.
    """
    if not getattr(args, "project", False):
        return None
    vault, root_name = dependencies.resolve_projection(args, config)
    return dependencies.project_latest_from_store(
        store_path,
        vault,
        root_name,
        getattr(args, "mode", "review_safe"),
        dependencies.normalize_space(config.get("projection_manifest_key")),
        dependencies.normalize_space(config.get("projection_root_id")) or None,
        getattr(args, "lock_timeout", dependencies.default_lock_timeout_seconds),
    )


def migration_backup_path(
    store_path: Path,
    stored_version: str,
    watermark: int,
    digest: str,
) -> Path:
    """Return the backup path for a store that is about to be migrated.

    The path is beside the store. Its name is the store file name followed by the
    stored schema version, ``watermark-`` and the watermark, the first 12 characters
    of the digest, and ``backup``, joined by dots. Nothing is written.
    """
    return store_path.with_name(
        f"{store_path.name}.{stored_version}.watermark-{watermark}.{digest[:12]}.backup"
    )


__all__ = [
    "CoordinationDependencies",
    "ensure_latest_recall_index",
    "index_status",
    "maybe_project_latest",
    "migration_backup_path",
]
