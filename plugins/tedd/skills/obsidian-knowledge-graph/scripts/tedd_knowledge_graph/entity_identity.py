"""Identity key normalization and deterministic IDs shared by graph capture and planning."""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Mapping, Sequence


def identity_key_signature(
    raw: Mapping[str, object], default_namespace: str, normalize_key: Callable[[object], str]
) -> tuple[str, str, str]:
    """Return a normalized scheme, namespace and case-preserving NFC identity value."""
    scheme = normalize_key(raw.get("scheme"))
    namespace = normalize_key(raw.get("namespace")) or default_namespace
    value = unicodedata.normalize("NFC", str(raw.get("value") or "").strip())
    if not scheme or not value:
        raise ValueError("Entity identity keys require nonempty scheme and value fields")
    return scheme, namespace, value


def derived_entity_id(
    namespace: str,
    entity_type: str,
    name_key: str,
    identity_keys: Sequence[tuple[str, str, str]],
    stable_id: Callable[[str, object], str],
) -> str:
    """Derive the fallback ID from normalized declaration fields."""
    identity: dict[str, object] = {"namespace": namespace, "type": entity_type}
    if identity_keys:
        identity["identity_key"] = min(identity_keys)
    else:
        identity["name"] = name_key
    return stable_id("entity", identity)
