"""Typed persistence service for the legacy JSON graph store.

Decoded JSON is the sole dynamic boundary.  Filesystem publication and clocks
are supplied by the flat compatibility facade so its safety hooks remain
replaceable at call time.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

from tedd_knowledge_graph import legacy_migrations, legacy_values

JsonObject = legacy_migrations.JsonObject
PrepareGraph = Callable[[object], tuple[JsonObject, str]]
AtomicWriter = Callable[[Path, str], None]
Clock = Callable[[], str]


class MissingGraphConfig(FileNotFoundError):
    """The caller's explicit graph configuration was absent at read time."""


class MissingGraphStore(FileNotFoundError):
    """The canonical graph file was absent when it was needed."""

    def __init__(self, path: Path) -> None:
        super().__init__(f"No graph exists at {path}.")
        self.path = path


def blank_graph(*, clock: Clock = legacy_values.utc_now) -> JsonObject:
    """Return a new empty version-3 graph stamped with the clock's current time.

    Every collection is an empty list, ``next_watermark`` is 1 and the journal
    anchor is watermark 0 with an empty hash.
    """
    now = clock()
    return {
        "schema_version": legacy_migrations.GRAPH_SCHEMA_VERSION,
        "updated_at": now,
        "next_watermark": 1,
        "journal_anchor": {"watermark": 0, "entry_hash": ""},
        "entities": [],
        "relations": [],
        "observations": [],
        "claim_surfaces": [],
        "claims": [],
        "events": [],
        "decisions": [],
        "open_loops": [],
        "receipts": [],
        "sources": [],
        "journal": [],
    }


def committed_watermark(graph: JsonObject) -> int:
    """Return the highest watermark assigned so far, or 0 when none has been.

    This is ``next_watermark`` minus one, floored at zero; a graph without
    ``next_watermark`` gives 0.
    """
    return max(0, int(cast(int | str, graph.get("next_watermark", 1))) - 1)


def _read_json(path: Path) -> object:
    try:
        decoded: object = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON at {path}: {error}") from error
    return decoded


def load_json(path: Path, default: object) -> object:
    """Return the decoded JSON at ``path``, or a deep copy of ``default`` if missing.

    Raises:
        ValueError: When the file is not valid JSON.
    """
    try:
        return _read_json(path)
    except FileNotFoundError:
        return copy.deepcopy(default)


def load_config(config_path: Path, required: bool = False) -> JsonObject:
    """Return the configuration object stored at ``config_path``.

    Returns:
        The decoded JSON object, or an empty dict when the file is missing and
        ``required`` is false.

    Raises:
        MissingGraphConfig: When the file is missing and ``required`` is true.
        ValueError: When the file is not valid JSON or is not a JSON object.
    """
    try:
        config = _read_json(config_path)
    except FileNotFoundError as error:
        if required:
            raise MissingGraphConfig(
                f"No configuration file at {config_path}. Check the --config path."
            ) from error
        return {}
    if not isinstance(config, dict):
        raise ValueError(f"Configuration at {config_path} must be a JSON object")
    mapping = cast(dict[object, object], config)
    if not all(isinstance(key, str) for key in mapping):
        raise ValueError(f"Configuration at {config_path} must use string keys")
    return cast(JsonObject, config)


def load_graph_with_digest(
    store_path: Path,
    *,
    prepare: PrepareGraph = legacy_migrations.prepare_graph,
) -> tuple[JsonObject, str, str]:
    """Load the canonical graph with its file digest and stored schema version.

    The file is not changed. With the default ``prepare``, a stored version-2 graph
    is returned as a version-3 copy migrated in memory.

    Returns:
        The prepared graph, the SHA-256 hex digest of the file's bytes, and the
        schema version reported by ``prepare`` for the stored file.

    Raises:
        MissingGraphStore: When ``store_path`` does not exist.
        ValueError: When the file is not valid JSON, or when the default ``prepare``
            finds a root that is not an object or an unsupported schema version.
    """
    try:
        payload = store_path.read_bytes()
    except FileNotFoundError as error:
        raise MissingGraphStore(store_path) from error
    try:
        raw_graph: object = json.loads(payload.decode("utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON at {store_path}: {error}") from error
    graph, stored_version = prepare(raw_graph)
    return graph, hashlib.sha256(payload).hexdigest(), stored_version


def load_graph(
    store_path: Path,
    *,
    prepare: PrepareGraph = legacy_migrations.prepare_graph,
) -> JsonObject:
    """Return the prepared canonical graph at ``store_path``.

    This is ``load_graph_with_digest`` without the digest and the stored version;
    it raises the same errors.
    """
    graph, _, _ = load_graph_with_digest(
        store_path,
        prepare=prepare,
    )
    return graph


def save_graph(
    store_path: Path,
    graph: JsonObject,
    *,
    clock: Clock,
    writer: AtomicWriter,
) -> str:
    """Stamp ``graph`` and hand its JSON text to ``writer`` for ``store_path``.

    ``graph`` is changed in place: ``schema_version`` is set to the current graph
    schema version and ``updated_at`` to the clock's time. The text is JSON with
    sorted keys, two-space indentation and a trailing newline. This function takes
    no lock and does not validate the graph.

    Returns:
        The SHA-256 hex digest of the text passed to ``writer``, encoded as UTF-8.
    """
    graph["schema_version"] = legacy_migrations.GRAPH_SCHEMA_VERSION
    graph["updated_at"] = clock()
    content = json.dumps(graph, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    writer(store_path, content)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()
