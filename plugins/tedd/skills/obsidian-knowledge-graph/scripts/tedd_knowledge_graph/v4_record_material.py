"""Build search text and ordered references for current graph records."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence


def payload_search_text(
    collection: str, payload: Mapping[str, object], *, normalize_space: Callable[[object], str]
) -> str:
    """Build a bounded, deterministic current-record FTS document."""
    parts: list[str] = [collection, normalize_space(payload.get("id"))]
    for key in (
        "type",
        "namespace",
        "name",
        "title",
        "kind",
        "family",
        "key",
        "value",
        "summary",
        "rationale",
        "status",
        "resolution",
        "next_action",
        "terminal_condition",
        "uri",
    ):
        value = payload.get(key)
        if isinstance(value, (str, int, float, bool)):
            parts.append(normalize_space(value))
    aliases = payload.get("aliases", [])
    if isinstance(aliases, list):
        parts.extend(normalize_space(item) for item in aliases if isinstance(item, str))
    return normalize_space(" ".join(item for item in parts if item))[:32_000]


def extract_refs(
    payload: Mapping[str, object],
    explicit: Sequence[Mapping[str, object]],
    *,
    _valid_record_id: Callable[[object], str],
    normalize_key: Callable[[object], str],
) -> list[dict[str, object]]:
    """Return the outgoing references of one record as sorted rows without repeats.

    References are read from the payload's list fields (``entity_refs``,
    ``owner_refs``, ``subject_refs``, ``evidence_refs``, ``observation_refs``), its
    single-ID fields (``source_ref``, ``surface_ref``, ``superseded_by``,
    ``redirect_to``, ``redirect_source_ref``, ``source_entity_id``,
    ``target_entity_id``), the ``evidence_refs`` of each ``identity_keys`` item
    (kind ``identity_evidence``) and the ``explicit`` rows. Each payload field maps
    to a fixed kind. An explicit row without a kind gets ``related``. Empty values
    are skipped.

    The same target under the same kind is kept once, the first occurrence winning.
    An ordinal that is missing, or already taken within its kind, is replaced by a
    free ordinal of that kind.

    Returns:
        Rows holding ``target_id``, ``kind`` and ``ordinal``, sorted by kind, then
        ordinal, then target ID.

    Raises:
        ValueError: When a list field is not a list, a target is not a valid record
            ID, an explicit row is not a mapping, or an explicit ordinal is not
            numeric or is negative.
    """
    raw_refs: list[tuple[str, str, int | None]] = []
    list_fields = {
        "entity_refs": "entity",
        "owner_refs": "owner",
        "subject_refs": "subject",
        "evidence_refs": "evidence",
        "observation_refs": "observation",
    }
    scalar_fields = {
        "source_ref": "source",
        "surface_ref": "surface",
        "superseded_by": "superseded_by",
        "redirect_to": "redirect_target",
        "redirect_source_ref": "redirect_source",
        "source_entity_id": "relation_source",
        "target_entity_id": "relation_target",
    }
    for field, kind in list_fields.items():
        values = payload.get(field, [])
        if values is None:
            continue
        if not isinstance(values, list):
            raise ValueError(f"{field} must be a list")
        for ordinal, value in enumerate(values):
            if value:
                raw_refs.append((_valid_record_id(value), kind, ordinal))
    for field, kind in scalar_fields.items():
        value = payload.get(field)
        if value:
            raw_refs.append((_valid_record_id(value), kind, 0))
    identity_keys = payload.get("identity_keys", [])
    if isinstance(identity_keys, list):
        ordinal = 0
        for identity in identity_keys:
            if not isinstance(identity, Mapping):
                continue
            evidence = identity.get("evidence_refs", [])
            if not isinstance(evidence, list):
                continue
            for value in evidence:
                if value:
                    raw_refs.append((_valid_record_id(value), "identity_evidence", ordinal))
                    ordinal += 1
    for item in explicit:
        if not isinstance(item, Mapping):
            raise ValueError("Explicit refs must be objects")
        target = _valid_record_id(item.get("target_id"))
        kind = normalize_key(item.get("kind")) or "related"
        requested_ordinal_value = item.get("ordinal")
        if requested_ordinal_value is not None and not isinstance(
            requested_ordinal_value, (str, bytes, bytearray, int, float)
        ):
            raise ValueError("Reference ordinal must be numeric")
        requested_ordinal = (
            int(requested_ordinal_value) if requested_ordinal_value is not None else None
        )
        if requested_ordinal is not None:
            if requested_ordinal < 0:
                raise ValueError("Reference ordinals must be nonnegative")
        raw_refs.append((target, kind, requested_ordinal))
    # Keep the first semantic pair and preserve requested ordinals when free.
    unique: list[tuple[str, str, int | None]] = []
    seen: set[tuple[str, str]] = set()
    for target, kind, requested in raw_refs:
        signature = (target, kind)
        if signature not in seen:
            unique.append((target, kind, requested))
            seen.add(signature)
    counters: dict[str, int] = {}
    result: list[dict[str, object]] = []
    occupied: set[tuple[str, int]] = set()
    for target, kind, requested in unique:
        assigned_ordinal = requested
        if assigned_ordinal is None or (kind, assigned_ordinal) in occupied:
            assigned_ordinal = counters.get(kind, 0)
            while (kind, assigned_ordinal) in occupied:
                assigned_ordinal += 1
        occupied.add((kind, assigned_ordinal))
        counters[kind] = max(counters.get(kind, 0), assigned_ordinal + 1)
        result.append({"target_id": target, "kind": kind, "ordinal": assigned_ordinal})
    return sorted(result, key=lambda item: (item["kind"], item["ordinal"], item["target_id"]))
