"""Prove which evidence and occupied slots belong to reviewed personal edits."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from .v4_reviewed_edit import FactChange, previous


@dataclass(frozen=True)
class _Edit:
    action: str
    target: str
    revision: int
    source: str
    successor: str | None


def _edit(connection: sqlite3.Connection, key: str, revision: int) -> _Edit | None:
    """Resolve a revision to the same capture's target, new source and sole successor."""
    row = connection.execute(
        """SELECT m.source_ref, m.details_json, t.record_id, t.revision
           FROM record_revision_headers h
           JOIN mutation_changes c ON c.watermark=h.watermark AND c.record_id=h.record_id
               AND c.revision=h.revision AND c.payload_hash=h.payload_hash
           JOIN mutations m ON m.watermark=h.watermark AND m.action='capture'
           JOIN mutation_changes t ON t.watermark=m.watermark AND t.collection='claims'
               AND t.record_id=json_extract(m.details_json,'$.fact_change.target_id')
           JOIN mutation_changes s ON s.watermark=m.watermark AND s.collection='sources'
               AND s.record_id=m.source_ref AND s.revision=1
           WHERE h.record_id=? AND h.revision=?""",
        (key, revision),
    ).fetchone()
    if not row:
        return None
    details = json.loads(row["details_json"])
    outcomes = details.get("claim_outcomes")
    action = details["fact_change"].get("action")
    if not isinstance(outcomes, dict) or not isinstance(action, str):
        return None
    if len(outcomes) != int(action in ("correct", "reassign")):
        return None
    return _Edit(
        action, row["record_id"], row["revision"], row["source_ref"], next(iter(outcomes), None)
    )


def single_report(connection: sqlite3.Connection, edit: FactChange, refs: list[str]) -> bool:
    """Discount only the append made by a verified end or compensating undo.

    A later change may have advanced the claim revision without adding evidence.
    Look up each additional source at its creation, never by text or position alone.
    """
    key = edit.target_id
    limit = edit.expected_revision
    for index in range(len(refs) - 1, 0, -1):
        entry = _edit(connection, refs[index], 1)
        if (
            entry is None
            or entry.target != key
            or entry.source != refs[index]
            or entry.action not in ("end", "undo")
            or not 1 < entry.revision <= limit
        ):
            return False
        limit = entry.revision - 1
        if entry.action == "undo":
            prior = _edit(connection, key, limit)
            if (
                not prior
                or prior.target != key
                or prior.action not in ("correct", "reassign", "end")
            ):
                return False
            limit -= 1
        if previous(connection, key, limit + 1).get("evidence_refs") != refs[:index]:
            return False
    return bool(refs)


def undone_successor(
    connection: sqlite3.Connection, edit: FactChange, key: str, revision: int
) -> bool:
    """Only reuse a claim canceled by undo of this target's own replacement."""
    undo = _edit(connection, key, revision)
    if not undo or undo.action != "undo" or undo.target != edit.target_id:
        return False
    original = _edit(connection, key, revision - 1)
    return bool(
        original
        and original.target == undo.target
        and original.revision + 1 == undo.revision
        and original.successor == key
    )


def corrected_predecessor(
    connection: sqlite3.Connection, key: str, revisions: Mapping[str, int], target: str
) -> bool:
    """A replaced value on the original person cannot occupy the move destination."""
    entry = _edit(connection, key, revisions[key])
    return bool(
        entry and entry.target == key and entry.action == "correct" and entry.successor == target
    )
