"""Read-only query kernels for the v4 knowledge graph.

The public storage facade owns connection lifetime and supplies its live policy
callbacks on every invocation.  This module performs no writes, starts no
transactions, and never imports the facade back into itself.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import AbstractSet, Protocol, TypeAlias, TypedDict, cast

from .v4_claim_dates import CONFIRMING_TIERS, VISIBLE_PREFERENCE_SUBJECT, instant
from .v4_search_terms import INDEX_DOCUMENT_MATCH, MAX_SCOPED_SEARCH_CHARS, compile_query

JsonScalar: TypeAlias = None | bool | int | float | str
JsonValue: TypeAlias = JsonScalar | list["JsonValue"] | dict[str, "JsonValue"]


class GraphState(TypedDict):
    """The store's singleton state row: identity, watermark and journal hashes.

    ``watermark`` is the committed watermark and ``journal_head_hash`` the entry
    hash at that watermark. The journal anchor fields give the watermark and entry
    hash that the first stored mutation must follow.
    """

    schema_version: str
    store_id: str
    generation: int
    watermark: int
    journal_head_hash: str
    journal_anchor_watermark: int
    journal_anchor_hash: str
    created_at: str
    updated_at: str


class CurrentRevision(TypedDict):
    """Current revision number, payload hash and last watermark of one record."""

    record_id: str
    collection: str
    revision: int
    payload_hash: str
    last_watermark: int


class RecordSnapshot(TypedDict):
    """One revision of a record together with its payload, when that is still stored.

    ``payload_available`` is false, and ``payload`` is ``None``, when the revision
    has no stored payload row. ``watermark`` is the record's last watermark in a
    snapshot of the current revision and the revision's own watermark in a
    snapshot of a requested revision.
    """

    record_id: str
    collection: str
    revision: int
    watermark: int
    payload_hash: str
    payload_available: bool
    payload: JsonValue | None


class Producer(TypedDict, total=False):
    agent_id: str
    task_id: str
    parent_task_id: str
    run_id: str


class HistoryEntry(TypedDict):
    revision: int
    watermark: int
    change_kind: str
    discovery_kind: str
    payload_hash: str
    payload_available: bool
    payload: JsonValue | None
    producer: Producer
    based_on_watermark: int | None
    created_at: str


class HistoryResult(TypedDict):
    """One page of a record's revision history, newest first.

    ``next_before_revision`` is the lowest revision on the page when ``has_more``
    is true, to be passed as ``before_revision`` for the next page; otherwise it
    is ``None``.
    """

    record_id: str
    history: list[HistoryEntry]
    has_more: bool
    next_before_revision: int | None


class _SearchWarnings(TypedDict, total=False):
    warnings: list[str]


class SearchResult(_SearchWarnings):
    query: str
    watermark: int
    result_count: int
    results: list[RecordSnapshot]


class ScopedRecordSnapshot(RecordSnapshot, total=False):
    """A scoped match; partial matches name the query terms they contain."""

    matched_terms: list[str]
    matched_subject: dict[str, JsonValue]


class ScopedSearchResult(_SearchWarnings):
    """Result of a search limited to the records one subscription may read.

    ``match_mode`` names the literal, partial or exact subject pass that
    produced ``results``. ``considered_terms`` lists the query terms that pass
    used, with a trailing star on prefixes. ``truncated`` is true when more
    eligible matches exist than the limit allowed.
    """

    subscription_id: str
    query: str
    watermark: int
    result_count: int
    results: list[ScopedRecordSnapshot]
    truncated: bool
    match_mode: str
    considered_terms: list[str]


class RecordsLoader(Protocol):
    def __call__(self, record_ids: Iterable[str]) -> list[RecordSnapshot]: ...


@dataclass(frozen=True)
class QueryDependencies:
    """Facade policy resolved at the time of each public query."""

    collection_set: AbstractSet[str]
    max_history_limit: int
    valid_record_id: Callable[[object], str]
    normalize_key: Callable[[object], str]
    normalize_space: Callable[[object], str]
    stable_hash: Callable[[object], str]
    store_format_error_type: type[Exception]
    validation_error_type: type[Exception]


def _load_json(value: str) -> JsonValue:
    """Narrow the standard-library JSON decoder's dynamic stub result."""

    return cast(JsonValue, json.loads(value))


def _record_payload(record: RecordSnapshot) -> dict[str, JsonValue]:
    """Narrow payloads guaranteed to be objects by canonical validation."""

    return cast(dict[str, JsonValue], record["payload"] or {})


def _record_snapshot(row: sqlite3.Row) -> RecordSnapshot:
    payload_text = row["payload_json"]
    return {
        "record_id": str(row["record_id"]),
        "collection": str(row["collection"]),
        "revision": int(row["revision"]),
        "watermark": int(row["watermark"]),
        "payload_hash": str(row["payload_hash"]),
        "payload_available": payload_text is not None,
        "payload": _load_json(str(payload_text)) if payload_text else None,
    }


def state(
    connection: sqlite3.Connection,
    *,
    dependencies: QueryDependencies,
) -> GraphState:
    """Return the store's singleton graph state.

    Raises:
        dependencies.store_format_error_type: When the ``graph_state`` row is
            missing.
    """
    row = connection.execute("SELECT * FROM graph_state WHERE singleton=1").fetchone()
    if row is None:
        raise dependencies.store_format_error_type("Missing graph_state singleton")
    return {
        "schema_version": str(row["schema_version"]),
        "store_id": str(row["store_id"]),
        "generation": int(row["generation"]),
        "watermark": int(row["committed_watermark"]),
        "journal_head_hash": str(row["journal_head_hash"]),
        "journal_anchor_watermark": int(row["journal_anchor_watermark"]),
        "journal_anchor_hash": str(row["journal_anchor_hash"]),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def current_revisions(
    connection: sqlite3.Connection,
    record_ids: Iterable[str],
    *,
    dependencies: QueryDependencies,
) -> dict[str, CurrentRevision | None]:
    """Map each record ID to its current revision, or to ``None`` when it is unknown.

    The result has one key per distinct ID, in the order the IDs were first given.

    Raises:
        ValueError: When more than 2,000 distinct IDs are given.
    """
    ids = list(dict.fromkeys(dependencies.valid_record_id(item) for item in record_ids))
    if len(ids) > 2_000:
        raise ValueError("current_revisions is bounded to 2,000 record IDs")
    result: dict[str, CurrentRevision | None] = {item: None for item in ids}
    if not ids:
        return result
    placeholders = ",".join("?" for _ in ids)
    for row in connection.execute(
        f"SELECT record_id, collection, current_revision, current_payload_hash, "
        f"last_watermark FROM records WHERE record_id IN ({placeholders})",
        ids,
    ):
        record_id = str(row["record_id"])
        result[record_id] = {
            "record_id": record_id,
            "collection": str(row["collection"]),
            "revision": int(row["current_revision"]),
            "payload_hash": str(row["current_payload_hash"]),
            "last_watermark": int(row["last_watermark"]),
        }
    return result


def get_record(
    connection: sqlite3.Connection,
    record_id: str,
    revision: int | None = None,
    *,
    dependencies: QueryDependencies,
) -> RecordSnapshot:
    """Return one record at its current revision, or at ``revision`` when given.

    Raises:
        KeyError: When the record, or the requested revision of it, does not exist.
    """
    record_id = dependencies.valid_record_id(record_id)
    if revision is None:
        row = connection.execute(
            """
            SELECT r.record_id, r.collection, r.current_revision AS revision,
                   r.last_watermark AS watermark, r.current_payload_hash AS payload_hash,
                   p.payload_json
            FROM records r
            LEFT JOIN record_revision_payloads p
              ON p.record_id=r.record_id AND p.revision=r.current_revision
            WHERE r.record_id=?
            """,
            (record_id,),
        ).fetchone()
    else:
        row = connection.execute(
            """
            SELECT r.record_id, r.collection, h.revision, h.watermark,
                   h.payload_hash, p.payload_json
            FROM records r
            JOIN record_revision_headers h ON h.record_id=r.record_id
            LEFT JOIN record_revision_payloads p
              ON p.record_id=h.record_id AND p.revision=h.revision
            WHERE r.record_id=? AND h.revision=?
            """,
            (record_id, int(revision)),
        ).fetchone()
    if row is None:
        raise KeyError(record_id if revision is None else f"{record_id}@{revision}")
    return _record_snapshot(row)


def get_records(
    connection: sqlite3.Connection,
    record_ids: Iterable[str],
    *,
    dependencies: QueryDependencies,
) -> list[RecordSnapshot]:
    """Return current snapshots of the given records, skipping IDs that do not exist.

    Duplicate IDs are dropped and the result keeps the order in which the IDs were
    first given.

    Raises:
        ValueError: When more than 2,000 distinct IDs are given.
    """
    ids = list(dict.fromkeys(dependencies.valid_record_id(item) for item in record_ids))
    if len(ids) > 2_000:
        raise ValueError("get_records is bounded to 2,000 record IDs")
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = connection.execute(
        f"""
        SELECT r.record_id, r.collection, r.current_revision AS revision,
               r.last_watermark AS watermark, r.current_payload_hash AS payload_hash,
               p.payload_json
        FROM records r
        LEFT JOIN record_revision_payloads p
          ON p.record_id=r.record_id AND p.revision=r.current_revision
        WHERE r.record_id IN ({placeholders})
        """,
        ids,
    ).fetchall()
    snapshots = {str(row["record_id"]): _record_snapshot(row) for row in rows}
    return [snapshots[item] for item in ids if item in snapshots]


def history(
    connection: sqlite3.Connection,
    record_id: str,
    *,
    limit: int = 100,
    before_revision: int | None = None,
    dependencies: QueryDependencies,
) -> HistoryResult:
    """Return one page of a record's revisions, newest first.

    Args:
        limit: Clamped to the range 1 to ``dependencies.max_history_limit``.
        before_revision: Return only revisions lower than this one.

    Returns:
        A page whose ``has_more`` is true when older revisions remain. Each entry's
        ``producer`` holds only the IDs that were recorded, and its ``payload`` is
        ``None`` when the payload is no longer stored. An unknown record ID yields
        an empty ``history`` rather than an error.
    """
    record_id = dependencies.valid_record_id(record_id)
    limit = max(1, min(int(limit), dependencies.max_history_limit))
    clauses = ["h.record_id=?"]
    parameters: list[object] = [record_id]
    if before_revision is not None:
        clauses.append("h.revision < ?")
        parameters.append(int(before_revision))
    parameters.append(limit + 1)
    rows = connection.execute(
        f"""
        SELECT h.*, p.payload_json
        FROM record_revision_headers h
        LEFT JOIN record_revision_payloads p
          ON p.record_id=h.record_id AND p.revision=h.revision
        WHERE {" AND ".join(clauses)}
        ORDER BY h.revision DESC LIMIT ?
        """,
        parameters,
    ).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    entries: list[HistoryEntry] = []
    for row in rows:
        producer: Producer = {}
        if row["producer_agent_id"]:
            producer["agent_id"] = str(row["producer_agent_id"])
        if row["task_id"]:
            producer["task_id"] = str(row["task_id"])
        if row["parent_task_id"]:
            producer["parent_task_id"] = str(row["parent_task_id"])
        if row["run_id"]:
            producer["run_id"] = str(row["run_id"])
        payload_text = row["payload_json"]
        entries.append(
            {
                "revision": int(row["revision"]),
                "watermark": int(row["watermark"]),
                "change_kind": str(row["change_kind"]),
                "discovery_kind": str(row["discovery_kind"]),
                "payload_hash": str(row["payload_hash"]),
                "payload_available": payload_text is not None,
                "payload": _load_json(str(payload_text)) if payload_text else None,
                "producer": producer,
                "based_on_watermark": (
                    int(row["based_on_watermark"])
                    if row["based_on_watermark"] is not None
                    else None
                ),
                "created_at": str(row["created_at"]),
            }
        )
    return {
        "record_id": record_id,
        "history": entries,
        "has_more": more,
        "next_before_revision": entries[-1]["revision"] if more and entries else None,
    }


def entity_label_ids(
    connection: sqlite3.Connection,
    names: Sequence[str],
    *,
    normalize_key: Callable[[object], str],
    limit: int,
    namespace: str | None = None,
    entity_type: str | None = None,
    current_primary_name: bool = False,
) -> list[str]:
    """Return distinct entity IDs matching the requested labels and type before the limit.

    Capture resolves declarations by current primary name. Ordinary name references
    may also match aliases. Registry rows retain old labels after renames.
    """
    if not names:
        return []
    placeholders = ",".join("?" for _ in names)
    clause = f"a.label_norm IN ({placeholders})"
    parameters: list[object] = [normalize_key(name) for name in names]
    joins = ""
    if namespace is not None:
        clause += " AND a.namespace=?"
        parameters.append(normalize_key(namespace) or "global")
    if current_primary_name or entity_type is not None:
        joins = " JOIN records r ON r.record_id=a.entity_id"
    if entity_type is not None:
        joins += " JOIN record_revision_payloads p ON p.record_id=r.record_id AND p.revision=r.current_revision"
        type_key = "tedd_normalize_key(json_extract(p.payload_json,'$.type'))"
        if current_primary_name:
            type_key = f"COALESCE(NULLIF({type_key},''),'thing')"
        clause += f" AND {type_key}=?"
        parameters.append(normalize_key(entity_type))
    if current_primary_name:
        clause += " AND a.label_kind='name' AND a.last_watermark=r.last_watermark"
        clause += " AND COALESCE(r.lifecycle,'')!='redacted'"
    parameters.append(limit)
    return [
        str(row[0])
        for row in connection.execute(
            f"SELECT DISTINCT a.entity_id FROM entity_aliases a {joins} WHERE {clause} "
            "ORDER BY a.entity_id LIMIT ?",
            parameters,
        )
    ]


def find_entities(
    connection: sqlite3.Connection,
    *,
    identity_keys: Sequence[Mapping[str, object]] = (),
    namespace: str | None = None,
    entity_type: str | None = None,
    names: Sequence[str] = (),
    limit: int = 100,
    records_loader: RecordsLoader,
    dependencies: QueryDependencies,
) -> list[RecordSnapshot]:
    """Return the entities found by identity key or by alias name.

    Each identity key (``scheme``, ``value`` and an optional ``namespace``) is
    looked up exactly. Its namespace falls back to ``namespace`` and then to
    ``global``, and its value is case-folded when the scheme's normalization is
    ``casefold``. ``names`` are matched against normalized alias labels, within
    ``namespace`` when one is given. The IDs from both lookups are merged, sorted
    and cut to ``limit`` after matching the requested entity type.

    Args:
        limit: Clamped to the range 1 to 500. It also caps the alias lookup.
    """
    limit = max(1, min(int(limit), 500))
    ids: set[str] = set()
    for item in identity_keys:
        scheme = dependencies.normalize_key(item.get("scheme"))
        key_namespace = (
            dependencies.normalize_key(item.get("namespace"))
            or dependencies.normalize_key(namespace)
            or "global"
        )
        value = unicodedata.normalize("NFC", str(item.get("value") or "").strip())
        scheme_row = connection.execute(
            "SELECT normalization FROM identity_schemes WHERE scheme=?", (scheme,)
        ).fetchone()
        value_key = value.casefold() if scheme_row and scheme_row[0] == "casefold" else value
        row = connection.execute(
            "SELECT entity_id FROM entity_identity_keys "
            "WHERE scheme=? AND namespace=? AND value_key=?",
            (scheme, key_namespace, value_key),
        ).fetchone()
        if row:
            ids.add(str(row[0]))
    if ids and entity_type is not None:
        target = dependencies.normalize_key(entity_type)
        ordered_ids = sorted(ids)
        ids = {
            item["record_id"]
            for start in range(0, len(ordered_ids), 500)
            for item in records_loader(ordered_ids[start : start + 500])
            if dependencies.normalize_key(_record_payload(item).get("type")) == target
        }
    ids.update(
        entity_label_ids(
            connection,
            names,
            namespace=namespace,
            entity_type=entity_type,
            limit=limit,
            normalize_key=dependencies.normalize_key,
        )
    )
    return records_loader(sorted(ids)[:limit])


def _reference_targets(target_ids: Iterable[str], dependencies: QueryDependencies) -> list[str]:
    """Validate and deduplicate target IDs in input order before querying references.

    Raise ValueError if more than 500 distinct target IDs remain.
    """
    targets = list(dict.fromkeys(dependencies.valid_record_id(item) for item in target_ids))
    if len(targets) > 500:
        raise ValueError("Reference queries are bounded to 500 targets")
    return targets


def records_referencing(
    connection: sqlite3.Connection,
    target_ids: Iterable[str],
    *,
    ref_kinds: Iterable[str] | None = None,
    limit: int = 500,
    records_loader: RecordsLoader,
    dependencies: QueryDependencies,
) -> list[RecordSnapshot]:
    """Return records whose current revision references any of the target records.

    Results are ordered by last watermark, newest first, then by record ID.

    Args:
        ref_kinds: When it names at least one kind, only references of those kinds
            count.
        limit: Clamped to the range 1 to 2,000. Matches beyond it are left out and
            the result does not say so.

    Returns:
        An empty list when no target ID is given.

    Raises:
        ValueError: When more than 500 distinct target IDs are given.
    """
    targets = _reference_targets(target_ids, dependencies)
    if not targets:
        return []
    parameters: list[object] = [*targets]
    target_placeholders = ",".join("?" for _ in targets)
    clause = f"rr.target_record_id IN ({target_placeholders})"
    kinds = sorted(
        {
            dependencies.normalize_key(item)
            for item in ref_kinds or []
            if dependencies.normalize_space(item)
        }
    )
    if kinds:
        clause += f" AND rr.ref_kind IN ({','.join('?' for _ in kinds)})"
        parameters.extend(kinds)
    parameters.append(max(1, min(int(limit), 2_000)))
    ids = [
        str(row[0])
        for row in connection.execute(
            f"""
            SELECT DISTINCT rr.record_id
            FROM revision_refs rr
            JOIN records r ON r.record_id=rr.record_id
                          AND r.current_revision=rr.revision
            WHERE {clause}
            ORDER BY r.last_watermark DESC, rr.record_id
            LIMIT ?
            """,
            parameters,
        )
    ]
    return records_loader(ids)


def find_claim_surfaces(
    connection: sqlite3.Connection,
    *,
    surface_id: str | None = None,
    family: str | None = None,
    key: str | None = None,
    subject_signature: str | None = None,
    subject_ids: Sequence[str] | None = None,
    limit: int = 100,
    records_loader: RecordsLoader,
    dependencies: QueryDependencies,
) -> list[RecordSnapshot]:
    """Return claim surfaces that match every given predicate, ordered by surface ID.

    ``family`` and ``key`` are normalized before comparison. When ``subject_ids``
    is given, the hash of the sorted IDs replaces ``subject_signature``.

    Args:
        limit: Clamped to the range 1 to 500.

    Raises:
        ValueError: When none of ``surface_id``, ``family``, ``key``,
            ``subject_signature`` and ``subject_ids`` is given.
    """
    clauses: list[str] = []
    parameters: list[object] = []
    if surface_id:
        clauses.append("surface_id=?")
        parameters.append(dependencies.valid_record_id(surface_id))
    if family is not None:
        clauses.append("family=?")
        parameters.append(dependencies.normalize_key(family))
    if key is not None:
        clauses.append("key_name=?")
        parameters.append(dependencies.normalize_key(key))
    if subject_ids is not None:
        subject_signature = dependencies.stable_hash(
            sorted(dependencies.valid_record_id(item) for item in subject_ids)
        )
    if subject_signature is not None:
        clauses.append("subject_signature=?")
        parameters.append(subject_signature)
    if not clauses:
        raise ValueError("find_claim_surfaces requires an identifying predicate")
    parameters.append(max(1, min(int(limit), 500)))
    ids = [
        str(row[0])
        for row in connection.execute(
            f"SELECT surface_id FROM claim_surface_constraints "
            f"WHERE {' AND '.join(clauses)} ORDER BY surface_id LIMIT ?",
            parameters,
        )
    ]
    return records_loader(ids)


def current_claims(
    connection: sqlite3.Connection,
    surface_ids: Iterable[str],
    *,
    limit: int = 500,
    dependencies: QueryDependencies,
) -> list[RecordSnapshot]:
    """Return the current claims registered for the given claim surfaces.

    Only claims listed in ``claim_current_registry`` whose record lifecycle is
    ``current`` are returned, ordered by last watermark, newest first, then by
    record ID.

    Args:
        limit: Clamped to the range 1 to 2,000.

    Returns:
        An empty list when no surface ID is given.

    Raises:
        ValueError: When more than 500 distinct surface IDs are given.
    """
    surfaces = sorted({dependencies.valid_record_id(item) for item in surface_ids})
    if not surfaces:
        return []
    if len(surfaces) > 500:
        raise ValueError("current_claims is bounded to 500 surfaces")
    limit = max(1, min(int(limit), 2_000))
    placeholders = ",".join("?" for _ in surfaces)
    rows = connection.execute(
        f"""
        SELECT r.record_id, r.collection, r.current_revision AS revision,
               r.last_watermark AS watermark, r.current_payload_hash AS payload_hash,
               p.payload_json
        FROM claim_current_registry c
        JOIN records r ON r.record_id=c.claim_id
        LEFT JOIN record_revision_payloads p
          ON p.record_id=r.record_id AND p.revision=r.current_revision
        WHERE c.surface_id IN ({placeholders})
          AND r.collection='claims'
          AND r.lifecycle='current'
        ORDER BY r.last_watermark DESC, r.record_id
        LIMIT ?
        """,
        [*surfaces, limit],
    ).fetchall()
    return [_record_snapshot(row) for row in rows]


def semantic_key_owner(
    connection: sqlite3.Connection,
    collection: str,
    key_kind: str,
    key: str,
    *,
    dependencies: QueryDependencies,
) -> str | None:
    """Return the ID of the record that owns a semantic key, or ``None`` if unowned.

    The key is looked up by its hash within ``collection`` and the normalized
    ``key_kind``; a kind that normalizes to nothing is treated as ``semantic``.

    Raises:
        ValueError: When ``collection`` is not a known collection.
    """
    if collection not in dependencies.collection_set:
        raise ValueError(f"Unknown collection: {collection}")
    row = connection.execute(
        "SELECT record_id FROM semantic_registry WHERE collection=? AND key_kind=? AND key_hash=?",
        (
            collection,
            dependencies.normalize_key(key_kind) or "semantic",
            dependencies.stable_hash(str(key)),
        ),
    ).fetchone()
    return str(row[0]) if row else None


SCOPED_MATCH_MODES = ("all", "any", "auto", "subject")

# A fixed window keeps page boundaries independent of the requested page size.
# It covers the largest offset plus a full page and a lookahead for truncation.
_SEARCH_WINDOW = 512
_TOPIC_WINDOW = 4096
_PAGE_HORIZON = 100 + 100 + 1  # Maximum offset, page size and truncation lookahead.

# Function words dropped only when ranking partial matches. An all-terms search
# still requires every literal word, so this list never widens a strict match.
_PARTIAL_MATCH_STOP_WORDS = frozenset(
    "a about after am an and any are as at be been before but by can could did do does for from "
    "had has have how i if in into is it its may me my of on or our shall should so than that the "
    "their them then there these they this those to us was we were what when where which who whom "
    "whose why will with would you your".split()
)


def _partial_match_terms(terms: Sequence[str]) -> list[str]:
    """Keep explicit prefixes and literals longer than one character outside the stop list."""

    kept: list[str] = []
    for term in terms:
        literal = term[1:-2] if term.endswith("*") else term[1:-1]
        if term.endswith("*") or (len(literal) > 1 and literal not in _PARTIAL_MATCH_STOP_WORDS):
            kept.append(term)
    return kept


def _display_term(term: str) -> str:
    return f"{term[1:-2]}*" if term.endswith("*") else term[1:-1]


_INDEX_MISMATCH = (
    f"records_fts.record_id IS NOT r.record_id OR ({INDEX_DOCUMENT_MATCH}) IS NOT TRUE"
)


def _index_warnings(connection: sqlite3.Connection, *, observed: bool = False) -> _SearchWarnings:
    """Flag visible gaps without scanning the index or certifying unsampled rows.

    Check both ends and three interior rowids in this snapshot. Derive
    the range from the edges to avoid counting or paging through the index.
    A watermark cannot detect index-only damage or repair. Never disclose
    sample IDs or counts.
    """
    sample = f"""
        WITH edges AS (
            SELECT * FROM (SELECT rowid FROM records ORDER BY rowid LIMIT 8)
            UNION ALL
            SELECT * FROM (SELECT rowid FROM records ORDER BY rowid DESC LIMIT 8)
        ), bounds AS (
            SELECT MIN(rowid) AS lo, MAX(rowid) AS hi FROM edges
        ), quarters(n) AS (VALUES (1), (2), (3)),
        sample AS (
            SELECT * FROM edges
            UNION ALL
            SELECT rowid FROM records WHERE rowid IN (
                SELECT lo + (hi - lo) * n / 4 FROM bounds, quarters
            )
        )
        SELECT 1 FROM sample s CROSS JOIN records r ON r.rowid=s.rowid
        LEFT JOIN records_fts ON records_fts.rowid=r.rowid
        WHERE {_INDEX_MISMATCH} LIMIT 1
        """
    if observed or connection.execute(sample).fetchone():
        return {
            "warnings": ["Search index is incomplete. Validate the graph before relying on search."]
        }
    return {}


# r and p are the current entity and payload. A stronger old statement can
# raise the entity tier without ever confirming the current display name.
DISPLAY_NAME_TIER = """(
    SELECT json_extract(prior.payload_json,'$.source_tier')
    FROM record_revision_headers h0 JOIN record_revision_payloads prior
      ON prior.record_id=h0.record_id AND prior.revision=h0.revision
    WHERE h0.record_id=r.record_id AND h0.watermark=(
        SELECT min(label.first_watermark) FROM entity_aliases label
        WHERE label.entity_id=r.record_id
          AND label.label_norm=tedd_normalize_key(json_extract(p.payload_json,'$.name')))
)"""


def _resolve_subject(
    connection: sqlite3.Connection,
    label: str,
    eligible: str,
    parameters: Sequence[object],
) -> tuple[sqlite3.Row | None, str]:
    """Resolve a normalized label only when one readable entity confirms it.

    Keep the two eligibility checks in the caller's snapshot. Registry entries
    outlive a rename. Ignore stale spellings and never follow a redirect. A
    mention in a record, including an indexed nickname, cannot establish its subject.
    """
    # Start with the registry. Starting with records can decode every readable
    # entity payload just to rule out an ordinary topic that names nobody.
    people = connection.execute(
        f"""
        SELECT r.record_id,r.current_revision,r.source_tier,min(a.first_watermark) AS introduced,
               json_extract(p.payload_json,'$.name') AS name, {DISPLAY_NAME_TIER} AS name_tier
        FROM entity_aliases a CROSS JOIN records r ON r.record_id=a.entity_id
        {eligible}
          AND r.collection='entities' AND r.lifecycle='active'
          AND a.label_norm=?
          AND json_extract(p.payload_json,'$.redirect_to') IS NULL
          AND (tedd_normalize_key(json_extract(p.payload_json,'$.name'))=a.label_norm
            OR EXISTS (SELECT 1 FROM json_each(p.payload_json,'$.aliases') alias
                       WHERE alias.type='text' AND tedd_normalize_key(alias.value)=a.label_norm))
        GROUP BY r.record_id LIMIT 2""",
        (*parameters, label),
    ).fetchall()
    if len(people) != 1:
        return None, "ambiguous_subject" if people else "subject"
    person = people[0]
    key = str(person["record_id"])
    # Check current membership in the payload but count the earliest use
    # across both spellings of the role. A rename may turn a name into an alias.
    origin = connection.execute(
        """SELECT json_extract(p.payload_json,'$.source_tier')
           FROM record_revision_headers h JOIN record_revision_payloads p
            ON p.record_id=h.record_id AND p.revision=h.revision
           WHERE h.record_id=? AND h.watermark=?""",
        (key, person["introduced"]),
    ).fetchone()
    if (
        person["source_tier"] not in CONFIRMING_TIERS
        or person["name_tier"] not in CONFIRMING_TIERS
        or not origin
        or origin[0] not in CONFIRMING_TIERS
    ):
        return None, "unconfirmed_subject"
    return person, "subject"


def _search_subject(
    connection: sqlite3.Connection,
    label: str,
    facet: str | None,
    eligible: str,
    parameters: Sequence[object],
    limit: int,
    offset: int,
    records_loader: RecordsLoader,
    normalize: Callable[[object], str],
) -> tuple[list[ScopedRecordSnapshot], int, str]:
    """Read the confirmed subject or its independently eligible current facts."""
    person, mode = _resolve_subject(connection, normalize(label), eligible, parameters)
    if person is None:
        return [], 0, mode
    key = str(person["record_id"])
    if facet is None:
        ids = [key]
    else:
        rows = connection.execute(
            f"""
            SELECT r.record_id FROM records r
            {eligible}
              AND r.collection='claims'
              AND json_extract(p.payload_json,'$.family')<>'preference'
              AND r.record_id IN (
                SELECT fact.record_id FROM revision_refs subject
                JOIN records surface ON surface.record_id=subject.record_id
                  AND surface.current_revision=subject.revision
                JOIN record_revision_payloads sp ON sp.record_id=surface.record_id
                  AND sp.revision=surface.current_revision
                JOIN revision_refs fact ON fact.target_record_id=surface.record_id
                JOIN records current ON current.record_id=fact.record_id
                  AND current.current_revision=fact.revision
                JOIN record_revision_payloads cp ON cp.record_id=fact.record_id AND cp.revision=fact.revision
                WHERE subject.target_record_id=? AND subject.ref_kind='subject'
                  AND surface.collection='claim_surfaces' AND surface.sensitive=0
                  AND surface.lifecycle='active' AND fact.ref_kind='surface'
                  AND json_extract(cp.payload_json,'$.surface_ref')=surface.record_id
                  AND EXISTS (SELECT 1 FROM json_each(sp.payload_json,'$.subject_refs') s
                              WHERE s.value=subject.target_record_id))
              AND tedd_normalize_key(json_extract(p.payload_json,'$.key'))=?
              AND tedd_claim_period(r.lifecycle,json_extract(p.payload_json,'$.active'),r.source_tier,
                  json_extract(p.payload_json,'$.valid_from'),json_extract(p.payload_json,'$.valid_to'))='effective'
            ORDER BY r.last_watermark DESC, r.record_id LIMIT ?""",
            (*parameters, key, normalize(facet), offset + limit + 1),
        )
        ids = [str(row[0]) for row in rows]
    records = [
        cast(ScopedRecordSnapshot, row) for row in records_loader(ids[offset : offset + limit])
    ]
    for item in records:
        item["matched_subject"] = {
            "record_id": key,
            "revision": int(person["current_revision"]),
            "name": person["name"],
            "basis": "name" if normalize(person["name"]) == normalize(label) else "alias",
        }
    return records, len(ids), "subject"


def _match_metadata(connection: sqlite3.Connection, rows: list[sqlite3.Row]) -> sqlite3.Cursor:
    """Load one batch of eligible payloads by snapshot-local rowid, in rank order."""
    return connection.execute(
        """
        SELECT json_extract(p.payload_json,'$.status') AS status,
               json_extract(p.payload_json,'$.authority_state') AS authority,
               substr(json_extract(p.payload_json,'$.summary'),1,513) AS summary,
               substr(json_extract(p.payload_json,'$.title'),1,513) AS title,
               substr(json_extract(p.payload_json,'$.entity_refs'),1,513) AS subjects,
               CASE WHEN json_type(p.payload_json,'$.active') IS NOT NULL THEN
                   tedd_claim_period(json_extract(p.payload_json,'$.lifecycle'),
                       json_extract(p.payload_json,'$.active'),json_extract(p.payload_json,'$.source_tier'),
                       json_extract(p.payload_json,'$.valid_from'),json_extract(p.payload_json,'$.valid_to'))
               END AS period
        FROM json_each(?) candidates CROSS JOIN record_revision_payloads p ON p.rowid=candidates.value
        ORDER BY candidates.key
        """,
        (json.dumps([row["payload_id"] for row in rows]),),
    )


@dataclass(slots=True)
class _UpdateSeries:
    """Share a count across hits without retaining each copy of the normalized text."""

    count: int = 0
    first_hit: int | None = None

    @property
    def recurring(self) -> bool:
        return self.count >= 3


def _update_pattern(row: sqlite3.Row, info: sqlite3.Row) -> tuple[object, ...]:
    """Group short numbered updates. Keep accepted and clipped evidence separate."""
    status, authority, summary, title, subjects, _ = info
    if not summary or authority == "accepted":
        return ()
    if len(summary) > 512 or len(title or "") > 512 or len(subjects or "") > 512:
        return ()
    words = summary.casefold().split()
    if len(words) < 6:
        return ()
    # Normalize standalone sequence numbers. Keep punctuation in dates, prices and IDs.
    for index, word in enumerate(words):
        if word[0].isdecimal() and word.rstrip(".,;:!?").isdecimal():
            words[index] = ""
    return (
        row["collection"],
        row["lifecycle"],
        status,
        row["source_tier"],
        title,
        subjects,
        tuple(words),
    )


_SERIAL = re.compile(r" \d+[.,;:!?]*(?= |$)")


def _repeat_key(row: sqlite3.Row, info: sqlite3.Row) -> tuple[object, ...]:
    """Recognize a strict subset of the updates grouped by _update_pattern."""
    status, authority, summary, title, subjects, _ = info
    collection = row["collection"]
    if collection == "claims" or not summary or len(summary) > 512:
        return ()
    # Only one standalone number may differ. Other whitespace, case and
    # punctuation must match literally or we repeat the full comparison.
    return (
        collection,
        row["lifecycle"],
        row["source_tier"],
        status,
        authority,
        title,
        subjects,
        tuple(_SERIAL.split(summary, 1)),
    )


def _evidence_order(row: sqlite3.Row, info: sqlite3.Row, order: str) -> int:
    """A superseded claim can still be effective until its replacement starts."""
    if row["collection"] == "claims":
        period = info["period"]
        if period not in ("historical", "effective"):
            return 2  # An upcoming or unverified value establishes neither past nor present.
        past = period == "historical"
    else:
        past = row["lifecycle"] == "superseded" or info["status"] in ("superseded", "resolved")
    return int(past != (order == "history"))


def _accepted_work(row: sqlite3.Row, info: sqlite3.Row) -> bool:
    """Recognize an accepted decision or open commitment from a confirming source."""
    return (
        row["source_tier"] in CONFIRMING_TIERS
        and row["lifecycle"] in (None, "active")
        and info["authority"] == "accepted"
        and (row["collection"], info["status"])
        in {("decisions", "accepted"), ("open_loops", "open")}
    )


def _can_lead_topic(row: sqlite3.Row, info: sqlite3.Row) -> bool:
    """A matching label cannot establish authority for a suggestion or disputed item."""
    return _accepted_work(row, info) or (
        row["source_tier"] in CONFIRMING_TIERS
        and row["lifecycle"] in (None, "active")
        and info["authority"] in (None, "accepted")
        and (row["collection"], info["status"]) in {("entities", "current"), ("events", "recorded")}
    )


def _surface_work(
    results: list[sqlite3.Row],
    threads: list[tuple[_UpdateSeries, sqlite3.Row, bool]],
    decision: sqlite3.Row | None,
) -> None:
    """Keep the first two hits, then make room for one open item and one accepted decision."""
    selected = None
    for group, row, accepted in threads:
        if accepted:
            selected = row
            break
        # Earlier records can describe open work without establishing approval.
        if selected is None and not group.recurring:
            selected = row
    slot = 2
    for item in (selected, decision):
        if item is None:
            continue
        position = results.index(item)
        if position < slot:
            continue
        if position > slot:
            results.insert(slot, results.pop(position))
        slot += 1


def _rank_matches(
    connection: sqlite3.Connection,
    cursor: sqlite3.Cursor,
    *,
    partial: bool,
    order: str,
    named: Callable[[sqlite3.Row, sqlite3.Row], bool],
) -> list[sqlite3.Row]:
    """Order eligible hits within the fixed window before taking any page."""
    groups: defaultdict[tuple[object, ...], _UpdateSeries] = defaultdict(_UpdateSeries)
    repeats: dict[tuple[object, ...], _UpdateSeries] = {}
    distinct = _UpdateSeries()
    tiers: defaultdict[tuple[int, int, bool], list[tuple[_UpdateSeries, sqlite3.Row]]] = (
        defaultdict(list)
    )
    threads = []
    decision = None
    first_named = None
    current_topic = not partial and order == "current"
    preferred = 0
    batch = cursor.fetchmany(_SEARCH_WINDOW)
    if len(batch) < 2:
        return batch
    while batch:
        for row, info in zip(batch, _match_metadata(connection, batch), strict=True):
            coverage = row["matched_count"] if partial else row["exact"]
            if repeats and (repeat := repeats.get(_repeat_key(row, info))) is not None:
                # Only recurring, current full matches enter this table.
                # Accepted work is always distinct, and claims need a date check.
                preferred += 1
                repeat.count += 1
                tiers[-coverage, 0, False].append((repeat, row))
                continue
            priority = _evidence_order(row, info, order)
            group = distinct
            if priority == 0:
                preferred += 1
                if current_topic and first_named is None and named(row, info):
                    # Resolve title ties by the existing order, before checking authority.
                    first_named = (row, info)
                key = _update_pattern(row, info)
                if key:
                    if partial:
                        key = (tuple(sorted(row["matched_terms"].split(","))), key)
                    group = groups[key]
                    group.count += 1
                    if group.count == 1:
                        group.first_hit = row["hit"]
                    elif current_topic and group.count == 3 and (key := _repeat_key(row, info)):
                        repeats[key] = group
                if (
                    current_topic
                    and decision is None
                    and row["collection"] == "decisions"
                    and _accepted_work(row, info)
                ):
                    decision = row
                if current_topic and row["collection"] == "open_loops" and info["status"] == "open":
                    accepted = _accepted_work(row, info)
                    if accepted or (
                        row["lifecycle"] == "active"
                        and row["source_tier"] in CONFIRMING_TIERS
                        and info["authority"] is None
                    ):
                        threads.append((group, row, accepted))
                if preferred <= 2:
                    group = distinct  # Keep the two newest hits from the requested period.
            tiers[-coverage, priority, partial and not _accepted_work(row, info)].append(
                (group, row)
            )
        # Use the same horizon on every page, even when the caller asks for one result.
        if (
            preferred >= _PAGE_HORIZON
            and 2 * sum(g.count for g in groups.values() if g.recurring) < preferred
        ):
            break
        batch = cursor.fetchmany(_SEARCH_WINDOW)
    results = []
    for tier in sorted(tiers):
        repeated = []
        for group, row in tiers[tier]:
            # In shorter conversations a numbered update may recur just once.
            # Keep its newest example and page the second behind distinct work.
            if group.recurring or (
                current_topic and group.count == 2 and row["hit"] != group.first_hit
            ):
                repeated.append(row)
            else:
                results.append(row)
        results.extend(repeated)
    # Prefer one directly named current hit over mentions, behind exact IDs and aliases.
    if first_named is not None and not results[0]["exact"] and _can_lead_topic(*first_named):
        results.insert(0, results.pop(results.index(first_named[0])))
    _surface_work(results, threads, decision)
    return results


def _mismatched_hits(connection: sqlite3.Connection, rows: list[sqlite3.Row]) -> bool:
    """Check the entire ranked window, including hits outside the index health sample."""
    if not rows:
        return False
    mismatch = connection.execute(
        f"""
        SELECT 1 FROM json_each(?) hits
        CROSS JOIN records r ON r.rowid=hits.value
        LEFT JOIN records_fts ON records_fts.rowid=r.rowid
        WHERE {_INDEX_MISMATCH}
        LIMIT 1
        """,
        (json.dumps([row["hit"] for row in rows]),),
    ).fetchone()
    return mismatch is not None


def search_scoped(
    connection: sqlite3.Connection,
    subscription_id: str,
    query: str,
    predicate: str,
    parameters: Sequence[object],
    *,
    limit: int = 10,
    match: str = "all",
    facet: str | None = None,
    offset: int = 0,
    order: str = "current",
    collection_scope: bool = False,
    records_loader: RecordsLoader,
    watermark_loader: Callable[[], int],
    dependencies: QueryDependencies,
) -> ScopedSearchResult:
    """Search within a resolved subscription scope. Subject mode uses an exact label
    and optionally an exact effective fact key, independently of full-text matching.

    ``all`` requires every term or an exact ID or confirmed alias.
    ``any`` ranks records that contain at least one
    meaningful term. ``auto`` returns the all-terms result and ranks partial
    matches only when no eligible record contains every term. Topic ordering
    favors current or past evidence without changing the records in scope.
    """

    if not isinstance(query, str) or not query.strip() or len(query) > MAX_SCOPED_SEARCH_CHARS:
        raise ValueError("Search query must contain 1 to 2,000 characters")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise ValueError("Search limit must be between 1 and 100")
    if type(offset) is not int or not 0 <= offset <= 100:
        raise ValueError("Search offset must be between 0 and 100")
    if match not in SCOPED_MATCH_MODES:
        raise ValueError("Search match must be all, any, auto or subject")
    if order != "current" and (order != "history" or match == "subject"):
        raise ValueError("Invalid search order")
    if facet is not None and (
        match != "subject" or not isinstance(facet, str) or not facet.strip() or len(facet) > 512
    ):
        raise ValueError("Invalid search facet")
    query = dependencies.normalize_space(query)
    current = """
        JOIN record_revision_headers h
          ON h.record_id=r.record_id AND h.revision=r.current_revision
        JOIN record_revision_payloads p
          ON p.record_id=r.record_id AND p.revision=r.current_revision
    """
    eligible = f"""
        WHERE ({predicate}) AND r.sensitive=0
          AND COALESCE(r.lifecycle,'') NOT IN ('redacted','tombstoned')
    """
    observed_damage = False
    label: str | None = None
    person: sqlite3.Row | None = None

    def named(row: sqlite3.Row, info: sqlite3.Row) -> bool:
        if row["collection"] == "entities":
            return person is not None and row["record_id"] == person["record_id"]
        title = info["title"]
        return (
            label is not None
            and title is not None
            and len(title) <= 512
            and dependencies.normalize_key(title) == label
        )

    def ranked_candidates(
        sql: str, bindings: list[object], window: int, *, partial: bool
    ) -> list[sqlite3.Row]:
        """Reselect before LIMIT on damage so a false hit cannot crowd out valid evidence."""
        nonlocal observed_damage
        cursor = connection.execute(sql, [*bindings, False, window])
        rows = _rank_matches(connection, cursor, partial=partial, order=order, named=named)
        if _mismatched_hits(connection, rows):
            cursor = connection.execute(sql, [*bindings, True, window])
            rows = _rank_matches(connection, cursor, partial=partial, order=order, named=named)
            # Do not let a warning tell the caller which discarded text matched.
            observed_damage = observed_damage or _mismatched_hits(connection, rows)
        return rows

    def result(
        records: list[ScopedRecordSnapshot], found: int, mode: str, considered: Sequence[str]
    ) -> ScopedSearchResult:
        return {
            "subscription_id": subscription_id,
            "query": query,
            "watermark": watermark_loader(),
            "result_count": len(records),
            "results": records,
            "truncated": found > offset + limit,
            "match_mode": mode,
            "considered_terms": [_display_term(term) for term in considered],
            **_index_warnings(connection, observed=observed_damage),
        }

    if match == "subject":
        items, found, mode = _search_subject(
            connection,
            query,
            facet,
            current + eligible,
            parameters,
            limit,
            offset,
            records_loader,
            dependencies.normalize_key,
        )
        return result(items, found, mode, [])

    expressions = dict(
        compile_query(
            connection,
            query,
            dependencies.normalize_key,
            current + eligible,
            parameters,
            scoped=True,
            collection_scope=collection_scope,
        )
    )
    terms = list(expressions)
    # On intact graphs, locate candidates by integer rowid and verify only the
    # bounded window. When a label is damaged, the text and collection must
    # still agree with the authorized record in that slot. Never follow the label.
    verified = f"""(NOT ? OR (
        SELECT {INDEX_DOCUMENT_MATCH} FROM records_fts WHERE records_fts.rowid=r.rowid
    ))"""

    if match != "any":
        # A new alias is absent from older text indexes. Only a complete,
        # confirmed label can add the entity itself. Never expand a word in
        # a longer question or grant access to another record through a link.
        alias_id = None
        if "*" not in query:
            label = dependencies.normalize_key(query)
            person, _ = _resolve_subject(connection, label, current + eligible, parameters)
            if person is not None and dependencies.normalize_key(person["name"]) != label:
                alias_id = person["record_id"]
        # Do not use corpus-wide BM25 here: unrelated records must not affect the
        # ordering of authorized matches.
        window = _TOPIC_WINDOW if len(terms) > 1 else _SEARCH_WINDOW
        rows = ranked_candidates(
            f"""
            WITH hits(hit, exact) AS (
                SELECT rowid, CASE WHEN record_id=? THEN 2 ELSE 1 END
                FROM records WHERE record_id IN (?, ?)
                UNION ALL
                SELECT rowid, 0 FROM records_fts WHERE records_fts MATCH ?
            )
            SELECT r.record_id, hits.exact, hits.hit, r.collection, r.lifecycle, r.source_tier,
                   p.rowid AS payload_id
            FROM hits CROSS JOIN records r ON r.rowid=hits.hit
            {current}
            {eligible}
              AND (hits.exact OR (r.record_id<>? AND r.record_id IS NOT ? AND {verified}))
            ORDER BY hits.exact DESC, r.last_watermark DESC, r.record_id
            LIMIT ?
            """,
            [
                query,
                query,
                alias_id,
                " AND ".join(expressions.values()),
                *parameters,
                query,
                alias_id,
            ],
            window,
            partial=False,
        )
        partial_terms = _partial_match_terms(terms)
        # A one-term query has no partial form: the strict pass already ran it.
        if match == "all" or rows or not partial_terms or len(terms) == 1:
            page = rows[offset : offset + limit]
            strict = [
                cast(ScopedRecordSnapshot, record)
                for record in records_loader(str(row[0]) for row in page)
            ]
            return result(strict, len(rows), "all_terms", terms)
    else:
        partial_terms = _partial_match_terms(terms)
        if not partial_terms:
            return result([], 0, "any_terms", [])
    # Rank by how many distinct query terms one record contains. That count is a
    # property of the record alone, so no other record, in or out of scope, can
    # change it. Eligibility is applied before the limit, as in the strict path.
    # Large rowids often correspond to recent inserts. Feed those to the
    # bounded sort first, while watermark and ID still decide the order.
    arms = " UNION ALL ".join(
        f"SELECT rowid AS hit, {index} AS term FROM records_fts WHERE records_fts MATCH ?"
        for index in range(len(partial_terms))
    )
    sql = f"""
        WITH hits(hit, term) AS ({arms}),
        matched(hit, matched_count, matched_terms) AS (
            SELECT hit, COUNT(*), GROUP_CONCAT(term) FROM hits GROUP BY hit ORDER BY hit DESC
        )
        SELECT r.record_id, m.matched_terms, m.matched_count, m.hit, r.collection,
               r.lifecycle, r.source_tier, p.rowid AS payload_id
        FROM matched m
        JOIN records r ON r.rowid=m.hit
        {current}
        {eligible} AND {verified}
        ORDER BY m.matched_count DESC, r.last_watermark DESC, r.record_id
        LIMIT ?
    """
    bindings = [*(expressions[term] for term in partial_terms), *parameters]

    rows = ranked_candidates(sql, bindings, _SEARCH_WINDOW, partial=True)
    matched_terms = {
        str(row[0]): [
            _display_term(partial_terms[index])
            for index in sorted(int(item) for item in str(row[1]).split(","))
        ]
        for row in rows[offset : offset + limit]
    }
    partial = [
        cast(
            ScopedRecordSnapshot,
            {**record, "matched_terms": matched_terms[record["record_id"]]},
        )
        for record in records_loader(matched_terms)
    ]
    return result(partial, len(rows), "any_terms", partial_terms)


def search(
    connection: sqlite3.Connection,
    query: str,
    *,
    limit: int = 20,
    collections: Iterable[str] | None = None,
    subject_ids: Iterable[str] = (),
    records_loader: RecordsLoader,
    watermark_loader: Callable[[], int],
    dependencies: QueryDependencies,
) -> SearchResult:
    """Return current records ranked by full-text relevance to ``query``.

    A record whose ID equals the query comes first. The other results contain at
    least one of the first 32 query tokens of two or more characters and are
    ordered by BM25 rank. ``collections`` and ``subject_ids`` restrict both the
    exact match and the ranked matches; a subject restricts the results to records
    whose current revision references it. This function applies no sensitivity or
    lifecycle filter.

    Args:
        limit: Clamped to the range 1 to 100.

    Raises:
        ValueError: When the query is empty after normalization, when a collection
            is unknown, or when more than 500 distinct subject IDs are given.
        dependencies.validation_error_type: When the full-text query fails with an
            SQLite operational error.
    """
    query = dependencies.normalize_space(query)
    if not query:
        raise ValueError("Search query is required")
    limit = max(1, min(int(limit), 100))
    collection_filter = sorted(set(collections or []))
    if any(item not in dependencies.collection_set for item in collection_filter):
        raise ValueError("Search collection filter contains an unknown collection")
    subjects = _reference_targets(subject_ids, dependencies)

    # The exact match and the ranked page must draw from the same eligible records.
    filters = ""
    if collection_filter:
        filters += f" AND r.collection IN ({','.join('?' for _ in collection_filter)})"
    if subjects:
        filters += (
            " AND EXISTS (SELECT 1 FROM revision_refs rr WHERE rr.record_id=r.record_id"
            " AND rr.revision=r.current_revision"
            f" AND rr.target_record_id IN ({','.join('?' for _ in subjects)}))"
        )
    filter_values = [*collection_filter, *subjects]
    ids: list[str] = []
    mislabeled = False
    exact = connection.execute(
        f"SELECT r.record_id FROM records r WHERE r.record_id=?{filters}",
        (query, *filter_values),
    ).fetchone()
    if exact:
        ids.append(str(exact[0]))
    try:
        terms = compile_query(
            connection,
            query,
            dependencies.normalize_key,
            f"WHERE 1 {filters}",
            filter_values,
            scoped=False,
            collection_scope=bool(collection_filter),
        )
        if terms:
            expression = " OR ".join(expr for _, expr in terms)
            rows = connection.execute(
                "SELECT r.record_id, records_fts.record_id IS NOT r.record_id "
                "FROM records_fts JOIN records r ON r.rowid=records_fts.rowid "
                f"WHERE records_fts MATCH ?{filters} AND {INDEX_DOCUMENT_MATCH} "
                "ORDER BY bm25(records_fts) LIMIT ?",
                (expression, *filter_values, limit),
            )
            for row in rows:
                record_id = str(row[0])
                mislabeled = mislabeled or bool(row[1])
                if record_id not in ids:
                    ids.append(record_id)
    except sqlite3.OperationalError as error:
        raise dependencies.validation_error_type(
            f"FTS query failed; run validation/reindex: {error}"
        ) from error
    records = records_loader(ids[:limit])
    return {
        "query": query,
        "watermark": watermark_loader(),
        "result_count": len(records),
        "results": records,
        **_index_warnings(connection, observed=mislabeled),
    }


def preference_subject_sql(subjects: Sequence[str]) -> str:
    """Restrict recall and folding to visible, explicitly approved subjects.

    Binding IDs directly avoids initializing a json_each virtual table under
    the read-only queue authorizer on older SQLite versions.
    """
    slots = ",".join("?" for _ in subjects) or "NULL"
    return f"{VISIBLE_PREFERENCE_SUBJECT} AND (? OR er.record_id IN ({slots}))"


def _preference_time(value: object) -> str | None:
    """Comparable UTC instants without SQLite's millisecond rounding."""
    date = instant(value)
    return date.isoformat(timespec="microseconds") if date else None


def _preference_query(
    predicate: str,
    parameters: Sequence[object],
    *,
    subject_ids: Sequence[str],
    all_subjects: bool,
) -> tuple[str, list[object]]:
    """Count eligible values in this scope before either disclosure limit."""
    sql = f"""
        SELECT r.record_id,r.current_revision,p.payload_json,
               (COUNT(*) OVER (PARTITION BY sr.record_id)>1
                OR json_extract(p.payload_json,'$.lifecycle')='conflicting') AS effective_conflict,
               json_extract(sp.payload_json,'$.subject_refs[0]') AS subject_id,
               CASE WHEN substr(er.record_id,1,34)='entity_scope_operator_preferences_' THEN 2
                    WHEN json_extract(ep.payload_json,'$.type')='client' THEN 1 ELSE 0 END AS priority
        FROM records r
        JOIN record_revision_headers h ON h.record_id=r.record_id AND h.revision=r.current_revision
        JOIN record_revision_payloads p ON p.record_id=r.record_id AND p.revision=r.current_revision
        JOIN records sr ON sr.record_id=json_extract(p.payload_json,'$.surface_ref')
        JOIN record_revision_payloads sp ON sp.record_id=sr.record_id AND sp.revision=sr.current_revision
        JOIN records er ON er.record_id=json_extract(sp.payload_json,'$.subject_refs[0]')
        JOIN record_revision_payloads ep ON ep.record_id=er.record_id AND ep.revision=er.current_revision
        WHERE ({predicate}) AND r.collection='claims' AND r.sensitive=0
          AND json_extract(p.payload_json,'$.family')='preference'
          AND tedd_claim_period(r.lifecycle,json_extract(p.payload_json,'$.active'),r.source_tier,
                 json_extract(p.payload_json,'$.valid_from'),json_extract(p.payload_json,'$.valid_to'))='effective'
          AND sr.collection='claim_surfaces' AND sr.sensitive=0 AND sr.lifecycle='active'
          AND {preference_subject_sql(subject_ids)}
        """
    return sql, [*parameters, all_subjects, *subject_ids]


def mark_preference_conflicts(
    connection: sqlite3.Connection,
    records: Sequence[dict[str, object]],
    predicate: str,
    parameters: Sequence[object],
    *,
    subject_ids: Sequence[str],
    all_subjects: bool,
) -> None:
    """Keep a dispute visible even when its separate preference summary will not fit."""
    candidates = {
        record["record_id"]: record
        for record in records
        if record["collection"] == "claims"
        and isinstance(payload := record["payload"], dict)
        and payload.get("family") == "preference"
    }
    if not candidates:
        return
    sql, values = _preference_query(
        predicate,
        parameters,
        subject_ids=subject_ids,
        all_subjects=all_subjects,
    )
    # Filtering inside the window would hide a competitor outside the recent records.
    rows = connection.execute(
        f"SELECT record_id FROM ({sql}) WHERE effective_conflict "
        "AND record_id IN (SELECT value FROM json_each(?))",
        [*values, json.dumps(list(candidates))],
    )
    for row in rows:
        candidates[row["record_id"]]["effective_conflict"] = True


def preferences(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    subject_ids: Sequence[str],
    all_subjects: bool,
) -> dict[str, object]:
    """Current stated preferences on explicitly approved, visible subjects."""
    sql, values = _preference_query(
        predicate,
        parameters,
        subject_ids=subject_ids,
        all_subjects=all_subjects,
    )
    connection.create_function("tedd_preference_time", 1, _preference_time, deterministic=True)
    rows = connection.execute(
        f"""
        {sql}
        ORDER BY priority,tedd_preference_time(json_extract(p.payload_json,'$.valid_from')) DESC,r.record_id
        LIMIT 13
        """,
        values,
    ).fetchall()
    items: list[dict[str, object]] = []
    for row in rows[:12]:
        payload = cast(dict[str, JsonValue], _load_json(str(row["payload_json"])))
        items.append(
            {
                "id": str(row["record_id"]),
                "revision": int(row["current_revision"]),
                "subject_id": str(row["subject_id"]),
                "surface_ref": payload.get("surface_ref"),
                "value": payload.get("value"),
                "valid_from": payload.get("valid_from"),
                "valid_to": payload.get("valid_to"),
                "source_tier": payload.get("source_tier"),
                "lifecycle": payload.get("lifecycle"),
                "effective_conflict": bool(row["effective_conflict"]),
            }
        )
    return {
        "label": "stated preferences, with dates",
        "items": items,
        "truncated": len(rows) > 12,
        "omitted": False,
    }


ACCEPTED_COMMITMENT = (
    "json_extract(p.payload_json,'$.status')='open' "
    "AND json_extract(p.payload_json,'$.authority_state')='accepted'"
)


def context_check_slots(
    connection: sqlite3.Connection, checks: Sequence[str], subject: str
) -> list[str]:
    """Keep shared or uncertain checks in place, even in a single-subject scope.

    The caller supplies only fitted, successful checks. A revision can carry
    explicit links separately from the payload. Require a direct entity link
    and reject competing links. Source and evidence links describe provenance.
    """
    placeholders = ",".join("?" for _ in checks)
    rows = connection.execute(
        f"""
        SELECT r.record_id FROM records r
        JOIN revision_refs rr ON rr.record_id=r.record_id AND rr.revision=r.current_revision
        JOIN records e ON e.record_id=rr.target_record_id AND e.collection='entities'
        JOIN record_revision_payloads p ON p.record_id=r.record_id AND p.revision=r.current_revision
        WHERE r.record_id IN ({placeholders}) AND r.collection='receipts'
          AND rr.ref_kind='entity' AND rr.target_record_id=?
          AND r.sensitive=0 AND (r.lifecycle IS NULL OR r.lifecycle='active')
          AND (json_type(p.payload_json,'$.entity_refs') IS NULL OR (
              json_array_length(p.payload_json,'$.entity_refs')=1
              AND json_extract(p.payload_json,'$.entity_refs[0]')=rr.target_record_id))
          AND NOT EXISTS (
              SELECT 1 FROM revision_refs other
              WHERE other.record_id=r.record_id AND other.revision=r.current_revision
                AND other.target_record_id<>rr.target_record_id
                AND other.ref_kind NOT IN ('evidence','source'))
        """,
        (*checks, subject),
    )
    allowed = {row["record_id"] for row in rows}
    return [key for key in checks if key in allowed][-3:]


DECISION_HORIZON = 128
# Bind the two confirming tiers, the caller's character budget, then the subject.
CONTEXT_DECISION = """
    (r.lifecycle IS NULL OR r.lifecycle='active') AND r.sensitive=0
    AND r.source_tier IN (?,?)
    AND json_extract(p.payload_json,'$.authority_state')='accepted'
    AND json_extract(p.payload_json,'$.status')='accepted'
    AND length(p.payload_json)<=?
    AND json_array_length(p.payload_json,'$.entity_refs')=1
    AND json_extract(p.payload_json,'$.entity_refs[0]')=?
    AND json_type(p.payload_json,'$.rationale')='text'
    AND trim(json_extract(p.payload_json,'$.rationale'))<>''
    AND json_type(p.payload_json,'$.title')='text'
    AND length(json_extract(p.payload_json,'$.title')) BETWEEN 1 AND 512
"""


def dense_subject(connection: sqlite3.Connection, subject: str) -> bool:
    """Check whether a distinct reverse lookup could process over 4,096 links."""
    return (
        connection.execute(
            "SELECT 1 FROM revision_refs WHERE target_record_id=? LIMIT 1 OFFSET 4096", (subject,)
        ).fetchone()
        is not None
    )


def context_decisions(
    connection: sqlite3.Connection,
    predicate: str,
    parameters: Sequence[object],
    *,
    subject: str,
    before: int,
    limit: int,
    max_chars: int,
    records_loader: RecordsLoader,
    decision_ids: tuple[str, ...] | None = None,
) -> list[RecordSnapshot]:
    """Find distinctive earlier decisions for a crowded single-subject context.

    Rank only current, confirmed decisions with a reason. Repeated vocabulary
    in this subscription counts less. Ties retain recency and ID order.
    """
    # For a small scope, start with its indexed references instead of probing
    # membership for every decision in the store. A single revision can link
    # to the subject in several ways. Count it only once before the LIMIT.
    source = "records r"
    if decision_ids is not None:
        # A complete superset from the same snapshot, never a partial page.
        # Still enforce scope, eligibility and the actual fitted cutoff below.
        source = "json_each(?) d CROSS JOIN records r ON r.record_id=d.value"
        parameters = [json.dumps(decision_ids), *parameters]
    elif not dense_subject(connection, subject):
        # CROSS JOIN keeps SQLite on the bounded side first. Dense scopes use
        # the collection index, with the same eligibility and depth.
        source = """
            (SELECT DISTINCT record_id,revision FROM revision_refs WHERE target_record_id=?) member
            CROSS JOIN records r ON r.record_id=member.record_id AND r.current_revision=member.revision
        """
        parameters = [subject, *parameters]
    rows = connection.execute(
        f"""
        SELECT r.record_id, json_extract(p.payload_json, '$.title') AS title
        FROM {source}
        JOIN record_revision_headers h ON h.record_id=r.record_id AND h.revision=r.current_revision
        JOIN record_revision_payloads p ON p.record_id=r.record_id AND p.revision=r.current_revision
        WHERE ({predicate}) AND r.collection='decisions'
          AND r.last_watermark < ? AND {CONTEXT_DECISION}
        ORDER BY r.last_watermark DESC,r.record_id LIMIT {DECISION_HORIZON}
        """,
        (*parameters, before, *CONFIRMING_TIERS, max_chars, subject),
    )
    titles = {
        row["record_id"]: set(
            re.findall(r"\w+", unicodedata.normalize("NFC", row["title"]).casefold())
        )
        for row in rows
    }
    frequency = Counter(term for words in titles.values() for term in words)

    def distinctiveness(key: str) -> float:
        words = titles[key]
        return math.fsum(1 / frequency[word] for word in words) / len(words) if words else 0.0

    selected = sorted(titles, key=distinctiveness, reverse=True)[:limit]
    return records_loader(selected) if selected else []


def review_loops(
    connection: sqlite3.Connection,
    subscription_id: str,
    predicate: str,
    parameters: Sequence[object],
    *,
    now: str,
    overdue_days: int = 0,
    age_days: int = 30,
    limit: int = 20,
    accepted_only: bool = False,
) -> dict[str, object]:
    """Limit automatic reminders to accepted work. Explicit review also finds candidates."""

    for value, minimum, maximum, label in (
        (limit, 1, 20, "loop limit"),
        (age_days, 1, 36_500, "loop age"),
        (overdue_days, 0, 36_500, "overdue days"),
    ):
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{label} is outside its supported range")
    rows = connection.execute(
        f"""
        WITH scoped AS (
            SELECT r.record_id,p.payload_json,
                   json_extract(p.payload_json,'$.checkpoint_at') AS checkpoint,
                   julianday(?) - julianday(COALESCE(
                       json_extract(p.payload_json,'$.checkpoint_at'),
                       json_extract(p.payload_json,'$.first_observed_at'))) AS elapsed
            FROM records r
            JOIN record_revision_headers h
              ON h.record_id=r.record_id AND h.revision=r.current_revision
            JOIN record_revision_payloads p
              ON p.record_id=r.record_id AND p.revision=r.current_revision
            WHERE ({predicate}) AND r.collection='open_loops' AND r.sensitive=0
              AND COALESCE(r.lifecycle,'') NOT IN ('redacted','tombstoned')
              AND {ACCEPTED_COMMITMENT if accepted_only else "json_extract(p.payload_json,'$.status') IN ('open','candidate')"}
        )
        SELECT record_id,payload_json,
               CAST(elapsed - CASE WHEN checkpoint IS NULL THEN ? ELSE 0 END AS INTEGER)
                   AS days_overdue
        FROM scoped
        WHERE (checkpoint IS NOT NULL AND elapsed>?)
           OR (checkpoint IS NULL AND elapsed>?)
        ORDER BY days_overdue DESC,record_id
        LIMIT ?
        """,
        [now, *parameters, age_days, overdue_days, age_days, limit + 1],
    ).fetchall()
    items: list[dict[str, object]] = []
    for row in rows[:limit]:
        payload = cast(dict[str, JsonValue], _load_json(str(row["payload_json"])))
        items.append(
            {
                "id": str(row["record_id"]),
                "title": payload.get("title"),
                "status": payload.get("status"),
                "source_tier": payload.get("source_tier"),
                "authority_state": payload.get("authority_state"),
                "owner_refs": payload.get("owner_refs", []),
                "next_action": payload.get("next_action"),
                "checkpoint_at": payload.get("checkpoint_at"),
                "days_overdue": int(row["days_overdue"]),
            }
        )
    return {"subscription_id": subscription_id, "items": items, "truncated": len(rows) > limit}


__all__ = [
    "CurrentRevision",
    "GraphState",
    "HistoryResult",
    "JsonValue",
    "QueryDependencies",
    "RecordSnapshot",
    "SearchResult",
    "ScopedSearchResult",
    "current_claims",
    "current_revisions",
    "find_claim_surfaces",
    "find_entities",
    "get_record",
    "get_records",
    "history",
    "records_referencing",
    "review_loops",
    "search",
    "search_scoped",
    "semantic_key_owner",
    "state",
]
