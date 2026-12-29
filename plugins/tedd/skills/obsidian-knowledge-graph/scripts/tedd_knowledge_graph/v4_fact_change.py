"""Bounded corrections of a single person's directly supported fact.

Use the ordinary capture normalizer for a new subject. Keep the
old claim ID with its original value and compensate through new revisions.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from typing import cast

from .v4_claim_dates import CONFIRMING_TIERS, instant
from .v4_cli_contracts import EditRefusal, V4CLIError
from .v4_contracts import time_value
from .v4_fact_history import corrected_predecessor, single_report, undone_successor
from .v4_reviewed_edit import MAX_MEMBERS, FactChange, denied, previous

Row = dict[str, object]


def _review() -> EditRefusal:
    return EditRefusal(
        "Review the conflicting history and dates. Keep later or disputed reports intact.",
        code="conflicting_history",
    )


def select(
    connection: sqlite3.Connection,
    edit: FactChange,
    members: set[str],
    digest: Callable[[object], str],
) -> set[str]:
    """Bind the second person and slot on a transfer, undo or authorized retry.

    The source and destination subjects must already be in the task. Refuse
    additional dependents rather than revising a summary or another surface.
    """
    selected = set(members)
    if edit.subject_id:
        selected.add(edit.subject_id)
        slot = connection.execute(
            """SELECT s.surface_id FROM records r JOIN record_revision_payloads p
               ON p.record_id=r.record_id AND p.revision=r.current_revision
               JOIN claim_surface_constraints s
               ON s.family=json_extract(p.payload_json,'$.family')
               AND s.key_name=json_extract(p.payload_json,'$.key')
               WHERE r.record_id=? AND s.subject_signature=?""",
            (edit.target_id, digest([edit.subject_id])),
        ).fetchone()
        if slot:
            selected.add(str(slot[0]))
            rows = connection.execute(
                """SELECT r.record_id FROM revision_refs rr JOIN records r
                   ON r.record_id=rr.record_id AND r.current_revision=rr.revision
                   WHERE rr.target_record_id=? AND rr.ref_kind='surface' LIMIT ?""",
                (slot[0], MAX_MEMBERS + 1),
            ).fetchall()
            if not rows:
                raise denied()
            members.update(str(row[0]) for row in rows)
            selected.update(members)
    if len(members) > MAX_MEMBERS:
        raise denied()
    return selected


def check_dependencies(
    connection: sqlite3.Connection, members: set[str], subjects: set[str] | None
) -> None:
    """Name the reason only if every dependent record is safe in this scope."""
    marks = ",".join("?" for _ in members)
    rows = connection.execute(
        f"""SELECT r.sensitive, r.lifecycle, r.source_tier,
                   json_extract(p.payload_json,'$.entity_refs') AS subjects
            FROM revision_refs rr JOIN records r
            ON r.record_id=rr.record_id AND r.current_revision=rr.revision
            LEFT JOIN record_revision_payloads p ON p.record_id=r.record_id
                AND p.revision=r.current_revision
            WHERE rr.target_record_id IN ({marks}) AND rr.record_id NOT IN ({marks}) LIMIT ?""",
        (*members, *members, MAX_MEMBERS + 1),
    ).fetchall()
    if len(rows) > MAX_MEMBERS:
        raise denied()
    for row in rows:
        refs = json.loads(row["subjects"] or "[]")
        if (
            row["sensitive"]
            or row["source_tier"] not in CONFIRMING_TIERS
            or row["lifecycle"] in ("redacted", "tombstoned", "redirected")
            or not refs
            or (subjects is not None and not set(refs).issubset(subjects))
        ):
            raise denied()
    if rows:
        raise EditRefusal(
            "Review the dependent records together before changing this fact.",
            code="affected_dependencies",
        )


def require_people(
    edit: FactChange,
    target: Row,
    entities: list[Row],
    surfaces: list[Row],
    claims: list[Row],
) -> None:
    """Check the original and destination identities before any write or receipt."""
    people = {
        str(e["id"]): e
        for e in entities
        if e.get("type") == "person" and e.get("source_tier") in CONFIRMING_TIERS
    }
    surface = next((s for s in surfaces if s["id"] == target.get("surface_ref")), None)
    refs = target.get("entity_refs")
    if (
        target.get("family") != "personal"
        or target.get("observation_refs")
        or not isinstance(refs, list)
        or len(refs) != 1
        or refs[0] not in people
    ):
        raise EditRefusal(
            "Choose one directly supported personal fact. Review other types separately.",
            code="unsupported_record_type",
        )
    if (
        not surface
        or surface.get("lifecycle") != "active"
        or refs != surface.get("subject_refs")
        or target.get("source_tier") not in CONFIRMING_TIERS
    ):
        raise denied()
    person = refs[0]
    if edit.subject_id:
        second = people.get(edit.subject_id)
        if (
            not second
            or edit.subject_id == person
            or not second.get("namespace")
            or second["namespace"] != people[person].get("namespace")
        ):
            raise denied()
    for item in claims:
        if (
            item.get("source_tier") not in CONFIRMING_TIERS
            or item.get("observation_refs")
            or not isinstance(item.get("evidence_refs"), list)
        ):
            raise denied()
        if item["surface_ref"] == surface["id"]:
            if item.get("entity_refs") != refs:
                raise denied()
        elif not edit.subject_id or item.get("entity_refs") != [edit.subject_id]:
            raise denied()


def prepare(
    edit: FactChange,
    packet: Row,
    target: Row,
    surfaces: list[Row],
    stable_id: Callable[[str, object], str],
) -> None:
    """Build one replacement using the ordinary claim normalizer and redaction rules."""
    if edit.action not in ("correct", "reassign"):
        return
    source = cast(Row, packet["source"])
    value = source.get("excerpt")
    if not isinstance(value, str) or not value.strip():
        raise V4CLIError(
            "Supply the exact corrected value in source.excerpt", code="invalid_request"
        )
    subject = edit.subject_id or cast(list[str], target["entity_refs"])[0]
    raw: Row = {
        "family": "personal",
        "key": target["key"],
        "value": value,
        "subject_refs": [subject],
        "entity_refs": [subject],
        "valid_from": target["valid_from"],
    }
    raw["surface_id"] = (
        stable_id(
            "surface", {"family": "personal", "key": target["key"], "subject_refs": [subject]}
        )
        if edit.subject_id
        else target["surface_ref"]
    )
    if edit.subject_id and any(
        s["id"] not in (target["surface_ref"], raw["surface_id"]) for s in surfaces
    ):
        raise _review()
    packet["claims"] = [raw]


def _window(item: Row) -> Row:
    return {
        k: item.get(k)
        for k in (
            "entity_refs",
            "key",
            "value",
            "evidence_refs",
            "lifecycle",
            "valid_from",
            "valid_to",
            "superseded_by",
        )
    }


def _withdraw(row: Row, observed: str) -> None:
    row.update(
        active=False,
        lifecycle="canceled",
        valid_to=row["valid_from"],
        ended_at=observed,
        superseded_by=None,
    )


def _check_chain(target: Row, records: dict[str, Row], observed: str) -> Row | None:
    """Accept a nonoverlapping interval on a forward-only chain, or request review."""
    start = str(target["valid_from"])
    end = target.get("valid_to")
    if (
        instant(start) is None
        or time_value(start) > time_value(observed)
        or (
            end is not None
            and (
                not isinstance(end, str) or not instant(end) or time_value(end) <= time_value(start)
            )
        )
    ):
        raise _review()
    if target.get("lifecycle") == "current" and target.get("active") is True:
        if target.get("superseded_by"):
            raise _review()
    elif (
        target.get("lifecycle") != "superseded" or target.get("active") is not False or end is None
    ):
        raise _review()
    predecessor = None
    for row in records.values():
        if row["lifecycle"] == "canceled":
            if (
                row.get("active") is not False
                or row.get("valid_to") != row.get("valid_from")
                or row.get("superseded_by")
            ):
                raise _review()
            continue
        if row.get("surface_ref") != target["surface_ref"]:
            raise _review()
        if row["lifecycle"] not in ("current", "superseded") or not instant(row.get("valid_from")):
            raise _review()
        nxt = row.get("superseded_by")
        if nxt:
            later = records.get(str(nxt))
            if (
                not later
                or later["valid_from"] != row["valid_to"]
                or later["lifecycle"] == "canceled"
                or time_value(str(later["valid_from"])) <= time_value(str(row["valid_from"]))
            ):
                raise _review()
        if nxt == target["id"]:
            if predecessor:
                raise _review()
            predecessor = row
        if row is target:
            continue
        if row.get("valid_to") is not None and time_value(str(row["valid_to"])) <= time_value(
            start
        ):
            continue
        if end is None or time_value(str(row["valid_from"])) < time_value(str(end)):
            raise _review()
    return predecessor


def _undo(
    connection: sqlite3.Connection,
    edit: FactChange,
    records: dict[str, Row],
    revisions: Mapping[str, int],
    observed: str,
) -> None:
    """Undo only an intact prior correction on these same people and revisions."""
    changes = connection.execute(
        """SELECT c.record_id,c.revision,m.details_json,m.watermark
           FROM mutation_changes t JOIN mutations m ON m.watermark=t.watermark
           JOIN mutation_changes c ON c.watermark=m.watermark
           WHERE t.record_id=? AND t.revision=? AND c.collection='claims' LIMIT 4""",
        (edit.target_id, edit.expected_revision),
    ).fetchall()
    if not changes or len(changes) > 3:
        raise _review()
    details = json.loads(changes[0]["details_json"] or "{}").get("fact_change", {})
    if (
        details.get("action") not in ("correct", "reassign", "end")
        or details.get("target_id") != edit.target_id
        or (details["action"] == "reassign") != bool(edit.subject_id)
    ):
        raise _review()
    marks = ",".join("?" for _ in records)
    if connection.execute(
        f"SELECT 1 FROM records WHERE record_id IN ({marks}) AND last_watermark>? LIMIT 1",
        (*records, changes[0]["watermark"]),
    ).fetchone():
        raise _review()
    for row in changes:
        key = str(row["record_id"])
        revision = int(row["revision"])
        if key not in records or revisions.get(key) != revision:
            raise _review()
        if revision == 1:
            _withdraw(records[key], observed)
        else:
            restored = previous(connection, key, revision)
            if restored.get("entity_refs") != records[key].get("entity_refs"):
                raise denied()
            records[key] = restored


def _replacement(
    connection: sqlite3.Connection,
    edit: FactChange,
    records: dict[str, Row],
    revisions: Mapping[str, int],
    added: Row,
    prior: Row | None,
    source: Row,
) -> str:
    """Replace just the reviewed interval, preserving independent history on both people."""
    target = records[edit.target_id]
    successor = str(added["id"])
    if not single_report(connection, edit, cast(list[str], target["evidence_refs"])):
        raise EditRefusal(
            "Review all supporting statements. A single edit cannot replace independent evidence.",
            code="independent_support",
        )
    if not edit.subject_id and added["value"] == target["value"]:
        raise EditRefusal(
            "The value is unchanged. Keep the current fact or supply the corrected value.",
            code="unchanged_value",
        )
    if (
        added.get("lifecycle") != "current"
        or added["valid_from"] != target["valid_from"]
        or added["value"] != source.get("excerpt")
        or (edit.subject_id and added["value"] != target["value"])
    ):
        raise _review()
    if successor in records:
        if records[successor]["lifecycle"] != "canceled" or not undone_successor(
            connection, edit, successor, revisions[successor]
        ):
            raise _review()
    elif len(records) >= MAX_MEMBERS:
        raise _review()
    if edit.subject_id:
        if (
            prior
            or target.get("valid_to") is not None
            or added.get("entity_refs") != [edit.subject_id]
        ):
            raise _review()
        for key, row in records.items():
            if key in (edit.target_id, successor):
                continue
            if row["lifecycle"] != "canceled" or row["surface_ref"] != target["surface_ref"]:
                raise _review()
            if not (
                undone_successor(connection, edit, key, revisions[key])
                or corrected_predecessor(connection, key, revisions, edit.target_id)
            ):
                raise _review()
    else:
        if added["surface_ref"] != target["surface_ref"]:
            raise denied()
        for field in ("active", "lifecycle", "valid_to", "ended_at", "superseded_by"):
            added[field] = target[field]
        if prior:
            prior["superseded_by"] = successor
    records[successor] = added
    return successor


def revise(
    connection: sqlite3.Connection,
    edit: FactChange,
    original: dict[str, Row],
    revisions: Mapping[str, int],
    items: list[Row],
    source: Row,
    now: str,
) -> Row:
    """Limit edits to the signed history. Preserve each independent later fact."""
    target_id = edit.target_id
    observed = str(source["observed_at"])
    if (
        time_value(observed) > time_value(now)
        or source.get("source_tier") != "explicit_user_statement"
    ):
        raise _review()
    if len(items) != int(edit.action in ("correct", "reassign")):
        raise denied()
    records = {k: dict(row) for k, row in original.items()}
    target = records[target_id]
    successor = None
    if edit.action == "undo":
        _undo(connection, edit, records, revisions, observed)
    else:
        prior = _check_chain(target, records, observed)
        if edit.action == "end":
            if (
                target["lifecycle"] != "current"
                or target["valid_to"] is not None
                or time_value(observed) <= time_value(str(target["valid_from"]))
            ):
                raise _review()
            target.update(
                active=False, lifecycle="superseded", valid_to=observed, ended_at=observed
            )
        else:
            successor = _replacement(connection, edit, records, revisions, items[0], prior, source)
            _withdraw(target, observed)
    intervals: Row = {}
    for key, row in records.items():
        before = original.get(key)
        if before == row:
            continue
        if key == target_id:
            refs = row.get("evidence_refs")
            if not isinstance(refs, list):
                raise denied()
            row["evidence_refs"] = [*refs, source["id"]]
        intervals[key] = {"before": _window(before) if before else None, "after": _window(row)}
    items[:] = records.values()
    return {
        "action": edit.action,
        "target_id": target_id,
        "intervals": intervals,
        "observed_at": observed,
        "successor": successor,
    }
