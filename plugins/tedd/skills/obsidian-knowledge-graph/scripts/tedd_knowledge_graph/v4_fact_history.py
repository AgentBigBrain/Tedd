"""Prove which evidence and occupied slots belong to reviewed personal edits."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from .v4_cli_contracts import EditRefusal
from .v4_reviewed_edit import MAX_MEMBERS, FactChange, previous


@dataclass(frozen=True)
class _Edit:
    action: str
    target: str
    revision: int
    source: str
    observed: str
    successor: str | None
    changes: dict[str, int]


def conflicting_history() -> EditRefusal:
    """Ask for a review without disclosing another statement or identity."""
    return EditRefusal(
        "Review the conflicting history and dates. Keep later or disputed reports intact.",
        code="conflicting_history",
    )


def cancel_claim(row: dict[str, object], observed: str) -> None:
    """Retain a zero-width revision on the same person, value and effective date."""
    row.update(
        active=False,
        lifecycle="canceled",
        valid_to=row["valid_from"],
        ended_at=observed,
        superseded_by=None,
    )


def _edit(connection: sqlite3.Connection, key: str, revision: int) -> _Edit | None:
    """Resolve a revision to the same capture's target, new source and sole successor."""
    row = connection.execute(
        """SELECT m.watermark, m.source_ref, m.details_json, t.record_id, t.revision,
                  json_extract(p.payload_json,'$.observed_at') AS observed
           FROM record_revision_headers h
           JOIN mutation_changes c ON c.watermark=h.watermark AND c.record_id=h.record_id
               AND c.revision=h.revision AND c.payload_hash=h.payload_hash
           JOIN mutations m ON m.watermark=h.watermark AND m.action='capture'
           JOIN mutation_changes t ON t.watermark=m.watermark AND t.collection='claims'
               AND t.record_id=json_extract(m.details_json,'$.fact_change.target_id')
           JOIN mutation_changes s ON s.watermark=m.watermark AND s.collection='sources'
               AND s.record_id=m.source_ref AND s.revision=1
           JOIN records r ON r.record_id=s.record_id AND r.current_revision=s.revision
           JOIN record_revision_payloads p ON p.record_id=s.record_id AND p.revision=s.revision
           WHERE h.record_id=? AND h.revision=? AND t.revision>1
               AND r.sensitive=0 AND r.lifecycle='active' AND r.source_tier='explicit_user_statement'
               AND json_extract(p.payload_json,'$.role')='user'""",
        (key, revision),
    ).fetchone()
    if not row or not isinstance(row["observed"], str):
        return None
    details = json.loads(row["details_json"])
    outcomes = details.get("claim_outcomes")
    action = details["fact_change"].get("action")
    if not isinstance(outcomes, dict) or action not in ("correct", "reassign", "end", "undo"):
        return None
    if len(outcomes) != int(action in ("correct", "reassign")):
        return None
    changes = dict(
        connection.execute(
            """SELECT record_id,revision FROM mutation_changes
               WHERE watermark=? AND collection='claims' LIMIT 4""",
            (row["watermark"],),
        )
    )
    successor = next(iter(outcomes), None)
    if (
        len(changes) > 3
        or successor == row["record_id"]
        or (successor is not None and successor not in changes)
    ):
        return None
    return _Edit(
        action,
        row["record_id"],
        row["revision"],
        row["source_ref"],
        row["observed"],
        successor,
        changes,
    )


def _reversed(connection: sqlite3.Connection, original: _Edit, undo: _Edit, keys: set[str]) -> bool:
    """Verify exactly the effects on the claims under review, never opening other payloads."""
    if original.target != undo.target or original.changes.keys() != undo.changes.keys():
        return False
    for key in keys:
        revision = original.changes[key]
        after = undo.changes[key]
        if after <= revision:
            return False
        restored = previous(connection, key, after + 1)
        if revision == 1:
            if key != original.successor:
                return False
            expected = previous(connection, key, after)
            cancel_claim(expected, undo.observed)
        else:
            expected = previous(connection, key, revision)
            if key == original.target:
                refs = expected.get("evidence_refs")
                if not isinstance(refs, list):
                    return False
                expected["evidence_refs"] = [*refs, undo.source]
        if restored != expected:
            return False
    return True


def undo_revisions(
    connection: sqlite3.Connection, edit: FactChange, revisions: Mapping[str, int]
) -> dict[str, int]:
    """Find the last intact edit on the selected surfaces, skipping only proven reversals.

    Walk back from exact revision tips, never scanning unrelated journal entries.
    A non-edit write, missing member or unmatched compensation blocks the undo.
    """
    tips = dict(revisions)
    pending: list[_Edit] = []
    for _ in range(MAX_MEMBERS):
        marks = ",".join("(?,?)" for _ in tips)
        latest = connection.execute(
            f"""WITH tips(id,rev) AS (VALUES {marks})
                SELECT h.record_id,h.revision FROM tips
                CROSS JOIN record_revision_headers h ON h.record_id=tips.id AND h.revision=tips.rev
                ORDER BY h.watermark DESC LIMIT 1""",
            [value for item in tips.items() for value in item],
        ).fetchone()
        if not latest:
            break
        entry = _edit(connection, latest[0], latest[1])
        if not entry or any(tips.get(k) != v for k, v in entry.changes.items()):
            break
        if entry.action == "undo":
            pending.append(entry)
        elif pending:
            if not _reversed(connection, entry, pending.pop(), set(entry.changes)):
                break
        else:
            if entry.target != edit.target_id or (entry.action == "reassign") != bool(
                edit.subject_id
            ):
                break
            return entry.changes
        for key, revision in entry.changes.items():
            if revision == 1:
                del tips[key]
            else:
                tips[key] = revision - 1
        if not tips:
            break
    raise conflicting_history()


def _compensated(connection: sqlite3.Connection, undo: _Edit) -> _Edit | None:
    """Trace one target's retained provenance through nested reversals.

    Other people involved in a prior move need not be visible to this caller.
    Only the target's revisions are evidence for its administrative append.
    """
    pending = [undo]
    for offset in range(1, min(undo.revision, MAX_MEMBERS + 1)):
        revision = undo.revision - offset
        entry = _edit(connection, undo.target, revision)
        if not entry:
            break
        if entry.action == "undo":
            pending.append(entry)
        elif not _reversed(connection, entry, pending.pop(), {undo.target}):
            break
        elif not pending:
            return entry
    return None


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
            prior = _compensated(connection, entry)
            if not prior:
                return False
            limit = prior.revision - 1
        if previous(connection, key, limit + 1).get("evidence_refs") != refs[:index]:
            return False
    return bool(refs)


def undone_successor(connection: sqlite3.Connection, target: str, key: str, revision: int) -> bool:
    """Only reuse a claim canceled by undo of this target's own replacement."""
    undo = _edit(connection, key, revision)
    if not undo or undo.action != "undo" or undo.target != target:
        return False
    original = _compensated(connection, undo)
    return bool(
        original and original.successor == key and _reversed(connection, original, undo, {key})
    )


def replaced_by(
    connection: sqlite3.Connection, key: str, revision: int, target: str, source: str, action: str
) -> bool:
    """Require the exact edit which canceled this value and supplied the target's evidence."""
    entry = _edit(connection, key, revision)
    if (
        not entry
        or entry.target != key
        or entry.action != action
        or entry.successor != target
        or entry.source != source
    ):
        return False
    expected = previous(connection, key, revision)
    refs = expected.get("evidence_refs")
    if not isinstance(refs, list) or not refs or source in refs:
        return False
    cancel_claim(expected, entry.observed)
    expected["evidence_refs"] = [*refs, source]
    return expected == previous(connection, key, revision + 1)


def corrected_interval(
    connection: sqlite3.Connection, key: str, revision: int
) -> tuple[str, int] | None:
    """Locate the exact interval a correction replaced when it reused a canceled ID."""
    entry = _edit(connection, key, revision)
    if entry and entry.action == "correct" and entry.successor == key:
        return entry.target, entry.revision
    return None
