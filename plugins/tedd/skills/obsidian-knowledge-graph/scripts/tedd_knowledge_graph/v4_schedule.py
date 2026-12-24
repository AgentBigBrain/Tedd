"""Reviewed changes to one pending instruction or reported intention in v4.

The on-disk primitives are ordinary revisions, evidence links and claim
intervals. A new effective start requires a new claim ID. An earlier reader
must never see a canceled claim as the current registry entry.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import cast

from .v4_claim_dates import CONFIRMING_TIERS, claim_period, instant
from .v4_cli_contracts import CaptureRequest, V4CLIError
from .v4_contracts import time_value
from .v4_coordination import current_record_predicate
from .v4_feed import Selector

MAX_MEMBERS = 128


@dataclass(frozen=True, kw_only=True)
class ScheduleChange:
    """One reviewed revision, scoped to the same owner on preview, apply and retry."""

    subscription_id: str
    target_id: str
    expected_revision: int
    action: str
    new_start: str | None

    def fingerprint(self, source: str, consumer: str, digest: Callable[[object], str]) -> str:
        """Bind all edit fields without changing ordinary capture fingerprints."""
        return digest({"source": source, "consumer": consumer, "schedule_change": asdict(self)})


def _identifier(value: object, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise V4CLIError("Expected an exact schedule ID", code="invalid_request")
    return value


def decode(
    packet: dict[str, object], request: CaptureRequest, pattern: re.Pattern[str]
) -> ScheduleChange | None:
    """Accept one local, explicitly supported edit. Leave only the ordinary source packet."""
    if "schedule_change" not in packet:
        return None
    change = packet.pop("schedule_change")
    source = packet.get("source")
    if not isinstance(change, dict) or set(packet) != {"source"} or not isinstance(source, dict):
        raise V4CLIError("Send one schedule_change and its source alone", code="invalid_request")
    if (
        not request.allow_replace
        or request.authority_ceiling != "explicit_user_statement"
        or source.get("role") != "user"
        or source.get("source_tier") != "explicit_user_statement"
        or source.get("sensitive")
        or source.get("uri")
        or not isinstance(source.get("excerpt", ""), str)
        or len(source.get("excerpt", "")) > 1200
        or not isinstance(source.get("title"), str)
        or not source["title"].strip()
        or "[redacted" in (source["title"] + str(source.get("excerpt", ""))).casefold()
        or instant(source.get("observed_at")) is None
    ):
        raise V4CLIError(
            "A schedule change needs an explicit dated statement and replacement approval",
            code="review_required",
        )
    action = change.get("action")
    revision = change.get("expected_revision")
    fields = {"subscription_id", "target_id", "expected_revision", "action"}
    new_start = None
    if action == "reschedule":
        fields.add("new_start")
        when = instant(change.get("new_start"))
        if when is None:
            raise V4CLIError("Use an exact new_start with an offset", code="invalid_request")
        new_start = when.isoformat().replace("+00:00", "Z")
    if (
        not isinstance(action, str)
        or action not in ("reschedule", "cancel", "undo")
        or set(change) != fields
        or type(revision) is not int
        or revision < 1
    ):
        raise V4CLIError("Invalid schedule action, revision or fields", code="invalid_request")
    return ScheduleChange(
        subscription_id=_identifier(change["subscription_id"], pattern),
        target_id=_identifier(change["target_id"], pattern),
        expected_revision=revision,
        action=action,
        new_start=new_start,
    )


def _denied() -> V4CLIError:
    return V4CLIError("The schedule is unavailable in this scope", code="scope_denied")


def scope(
    connection: sqlite3.Connection, edit: ScheduleChange, consumer: str
) -> tuple[set[str], set[str] | None]:
    """Require the active owner's permission for the target and its entire bounded history.

    Check again under the writer lock, including for an idempotent receipt.
    The predicate is the same one used for ordinary current-record reads.
    """
    subscription = connection.execute(
        "SELECT selector_json FROM subscriptions WHERE subscription_id=? AND consumer_id=? AND active=1",
        (edit.subscription_id, consumer),
    ).fetchone()
    if subscription is None:
        raise _denied()
    selector = cast(Selector, json.loads(subscription[0]))
    predicate, parameters = current_record_predicate(selector)
    rows = connection.execute(
        f"""WITH surface AS (
            SELECT rr.target_record_id AS id FROM revision_refs rr
            JOIN records t ON t.record_id=rr.record_id AND t.current_revision=rr.revision
            WHERE t.record_id=? AND t.collection='claims' AND rr.ref_kind='surface'
        ), members AS (
            SELECT ? AS id UNION
            SELECT rr.record_id FROM surface s JOIN revision_refs rr ON rr.target_record_id=s.id
            JOIN records t ON t.record_id=rr.record_id AND t.current_revision=rr.revision
            WHERE rr.ref_kind='surface' AND t.collection='claims'
        )
        SELECT r.record_id, r.sensitive, r.lifecycle, r.source_tier, ({predicate}) AS visible,
               json_extract(p.payload_json,'$.entity_refs') AS subjects
        FROM members m JOIN records r ON r.record_id=m.id
        JOIN record_revision_headers h ON h.record_id=r.record_id AND h.revision=r.current_revision
        JOIN record_revision_payloads p ON p.record_id=r.record_id AND p.revision=r.current_revision
        WHERE r.collection IN ('claims','events') LIMIT ?""",
        (edit.target_id, edit.target_id, *parameters, MAX_MEMBERS + 1),
    ).fetchall()
    if not rows or len(rows) > MAX_MEMBERS:
        raise _denied()
    subjects = None if selector["all"] else set(selector["entity_ids"])
    for row in rows:
        if (
            not row["visible"]
            or row["sensitive"]
            or row["source_tier"] not in CONFIRMING_TIERS
            or row["lifecycle"] in ("redacted", "tombstoned")
        ):
            raise _denied()
        refs = json.loads(row["subjects"] or "[]")
        if not refs or (subjects is not None and not set(refs).issubset(subjects)):
            raise _denied()
    return {str(row["record_id"]) for row in rows}, subjects


def require_newer_source(source: Mapping[str, object], sources: list[dict[str, object]]) -> None:
    """A new action, including undo, cannot predate the current supporting statements."""
    observed = instant(source.get("observed_at"))
    if observed is None:
        raise _denied()
    for row in sources:
        if row["id"] == source["id"]:
            continue
        prior = instant(row.get("observed_at"))
        if prior is None or prior >= observed:
            raise V4CLIError("Use evidence newer than the schedule", code="review_required")


def require_eligible_time(source: Mapping[str, object], deadline: str | None, now: str) -> None:
    """Check both bounds at planning time and under the lock for a fresh write."""
    if time_value(str(source["observed_at"])) > time_value(now):
        raise _denied()
    if deadline and time_value(deadline) <= time_value(now):
        raise V4CLIError(
            "This change is no longer pending. Review the current state.", code="review_required"
        )


def _previous(connection: sqlite3.Connection, key: str, revision: int) -> dict[str, object]:
    """Read a retained prior payload. Never fill a gap in revision history."""
    row = connection.execute(
        "SELECT payload_json FROM record_revision_payloads WHERE record_id=? AND revision=?",
        (key, revision - 1),
    ).fetchone()
    if row is None:
        raise _denied()
    payload: object = json.loads(row[0])
    if (
        not isinstance(payload, dict)
        or payload.get("id") != key
        or payload.get("sensitive")
        or payload.get("source_tier") not in CONFIRMING_TIERS
    ):
        raise _denied()
    return cast(dict[str, object], payload)


def _original_end(
    connection: sqlite3.Connection,
    key: str,
    revision: int,
    start: object,
    records: Mapping[str, dict[str, object]],
) -> str | None:
    """Recover independent expiry before a replacement shortened the earlier interval."""
    for _ in range(64):
        if revision == 1:
            # A middle occurrence can have been created already superseded.
            # Follow the reviewed postponement back to its original interval.
            earlier = connection.execute(
                """
                SELECT old.record_id,old.revision FROM mutation_changes n
                JOIN mutations m ON m.watermark=n.watermark
                JOIN mutation_changes old ON old.watermark=n.watermark
                  AND old.record_id=json_extract(m.details_json,'$.schedule_change.target_id')
                WHERE n.record_id=? AND n.revision=1
                  AND json_extract(m.details_json,'$.schedule_change.action')='reschedule'
                """,
                (key,),
            ).fetchone()
            if not earlier or earlier["record_id"] not in records:
                break
            key = str(earlier["record_id"])
            revision = int(earlier["revision"])
            start = records[key]["valid_from"]
        prior = _previous(connection, key, revision)
        revision -= 1
        if prior.get("valid_from") != start:
            break
        if prior.get("active") is True and prior.get("lifecycle") == "current":
            end = prior.get("valid_to")
            if end is None or isinstance(end, str) and instant(end):
                return end
            break
        if prior.get("lifecycle") == "canceled":
            # A restored interval can cross a cancellation only when its next
            # revision is the signed undo of that exact occurrence.
            restored = connection.execute(
                """
                SELECT 1 FROM mutation_changes c JOIN mutations m ON m.watermark=c.watermark
                WHERE c.record_id=? AND c.revision=?
                  AND json_extract(m.details_json,'$.schedule_change.target_id')=c.record_id
                  AND json_extract(m.details_json,'$.schedule_change.action')='undo'
                """,
                (key, revision + 1),
            ).fetchone()
            if restored:
                continue
        if prior.get("lifecycle") != "superseded":
            break
    raise _denied()


def _window(item: Mapping[str, object]) -> dict[str, object]:
    if item.get("kind") == "intention":
        return {k: item.get(k) for k in ("status", "summary", "occurred_at")}
    return {k: item.get(k) for k in ("lifecycle", "valid_from", "valid_to", "superseded_by")}


Record = dict[str, object]


def _reschedule_claim(
    connection: sqlite3.Connection,
    edit: ScheduleChange,
    target: Record,
    records: dict[str, Record],
    revisions: Mapping[str, int],
    stable_id: Callable[[str, object], str],
    now: str,
) -> tuple[str | None, str]:
    """Close an unstarted occurrence at zero width. Preserve any later replacement."""
    start = target.get("valid_from")
    end = target.get("valid_to")
    later = target.get("superseded_by")
    if not isinstance(start, str) or not instant(start):
        raise _denied()
    if target.get("lifecycle") == "superseded":
        nxt = records.get(str(later))
        if (
            target.get("active") is not False
            or nxt is None
            or nxt.get("valid_from") != end
            or nxt.get("lifecycle") != "current"
            or nxt.get("active") is not True
        ):
            raise _denied()
    elif target.get("lifecycle") != "current" or target.get("active") is not True or later:
        raise _denied()
    if end is not None and (
        not isinstance(end, str) or not instant(end) or time_value(end) <= time_value(start)
    ):
        raise _denied()
    if edit.new_start and (
        time_value(edit.new_start) <= time_value(start)
        or isinstance(end, str)
        and time_value(edit.new_start) >= time_value(end)
    ):
        raise V4CLIError("Postpone within the pending interval", code="invalid_request")
    previous = []
    for key, item in records.items():
        if key == edit.target_id or key == later or item.get("lifecycle") == "canceled":
            continue
        if item.get("active") or item.get("lifecycle") != "superseded":
            raise _denied()
        if item.get("superseded_by") == edit.target_id:
            if item.get("valid_to") != start:
                raise _denied()
            previous.append(key)
        elif not instant(item.get("valid_to")) or time_value(str(item["valid_to"])) > time_value(
            start
        ):
            raise _denied()
    if len(previous) > 1:
        raise _denied()
    successor = None
    if edit.new_start:
        if len(records) >= MAX_MEMBERS:
            raise V4CLIError("The schedule reached its review limit", code="limit_exceeded")
        replacement = {**target, "valid_from": edit.new_start}
        successor = stable_id(
            "claim",
            {k: replacement[k] for k in ("family", "key", "value", "surface_ref", "valid_from")},
        )
        if successor in records:
            raise V4CLIError("The new start already has a history", code="review_required")
        replacement["id"] = successor
        records[successor] = replacement
    if previous:
        key = previous[0]
        old = records[key]
        until = edit.new_start or end
        original = _original_end(connection, key, revisions[key], old.get("valid_from"), records)
        next_id = successor or later
        if original and (not until or time_value(original) < time_value(str(until))):
            until = original
            next_id = None
        if until is None:
            old.update(
                active=True, lifecycle="current", valid_to=None, ended_at=None, superseded_by=None
            )
        else:
            old.update(valid_to=until, superseded_by=next_id)
    target.update(
        active=False, lifecycle="canceled", valid_to=start, ended_at=now, superseded_by=successor
    )
    return successor, start


def _undo(
    connection: sqlite3.Connection,
    edit: ScheduleChange,
    records: dict[str, Record],
    revisions: Mapping[str, int],
    now: str,
) -> str | None:
    """Compensate only the exact latest edit, before its original effective boundary."""
    changes = connection.execute(
        """
        SELECT c.record_id,c.revision,m.details_json,m.watermark
        FROM mutation_changes t JOIN mutation_changes c ON c.watermark=t.watermark
        JOIN mutations m ON m.watermark=t.watermark
        WHERE t.record_id=? AND t.revision=? AND c.collection IN ('events','claims')
        LIMIT 4""",
        (edit.target_id, edit.expected_revision),
    ).fetchall()
    if not changes or len(changes) > 3:
        raise _denied()
    marks = ",".join("?" for _ in records)
    if connection.execute(
        f"SELECT 1 FROM records WHERE record_id IN ({marks}) AND last_watermark>? LIMIT 1",
        (*records, changes[0]["watermark"]),
    ).fetchone():
        raise V4CLIError("A later change requires a fresh correction", code="review_required")
    prior = json.loads(changes[0]["details_json"] or "{}").get("schedule_change", {})
    if prior.get("target_id") != edit.target_id or prior.get("action") not in (
        "reschedule",
        "cancel",
    ):
        raise _denied()
    deadline = None
    for change in changes:
        key = str(change["record_id"])
        revision = int(change["revision"])
        if revisions.get(key) != revision or key not in records:
            raise _denied()
        if revision == 1:
            item = records[key]
            item.update(
                lifecycle="canceled",
                active=False,
                valid_to=item["valid_from"],
                superseded_by=None,
                ended_at=now,
            )
        else:
            records[key] = _previous(connection, key, revision)
        if key == edit.target_id and "valid_from" in records[key]:
            deadline = str(records[key]["valid_from"])
    return deadline


def revise(
    connection: sqlite3.Connection,
    edit: ScheduleChange,
    members: set[str],
    revisions: Mapping[str, int],
    items: list[Record],
    source: Record,
    stable_id: Callable[[str, object], str],
    now: str,
) -> tuple[Record, str | None]:
    """Plan the edit on the closed in-memory slice. The signed writer applies its diff."""
    if revisions.get(edit.target_id) != edit.expected_revision:
        raise V4CLIError("The schedule revision changed. Preview again.", code="review_required")
    original = {str(item["id"]): item for item in items if item["id"] in members}
    if set(original) != members:
        raise _denied()
    records = {k: dict(row) for k, row in original.items()}
    target = records[edit.target_id]
    observed = str(source["observed_at"])
    if source.get("source_tier") != "explicit_user_statement" or source.get("role") != "user":
        raise _denied()
    successor = None
    deadline = None
    if edit.action == "undo":
        deadline = _undo(connection, edit, records, revisions, now)
    elif target.get("surface_ref"):
        if target.get("lifecycle") == "conflicting":
            # This refusal exits before the normal post-edit time check.
            require_eligible_time(source, None, now)
            period = claim_period(
                target["lifecycle"],
                target.get("active"),
                target.get("source_tier"),
                target.get("valid_from"),
                target.get("valid_to"),
                time_value(now),
            )
            if period != "upcoming" or target.get("superseded_by"):
                raise _denied()
            raise V4CLIError(
                "The pending change is marked as conflicting. "
                "Review the versions and confirm what should apply and when.",
                code="review_required",
            )
        successor, deadline = _reschedule_claim(
            connection, edit, target, records, revisions, stable_id, now
        )
    else:
        if (
            target.get("kind") != "intention"
            or target.get("status") != "planned"
            or time_value(observed)
            <= time_value(str(target.get("last_observed_at") or target["occurred_at"]))
        ):
            raise _denied()
        if edit.new_start:
            deadline = edit.new_start
            replacement = source.get("excerpt")
            if not isinstance(replacement, str) or edit.new_start not in replacement:
                raise V4CLIError(
                    "Supply the complete revised plan with its UTC start in the source excerpt",
                    code="invalid_request",
                )
            target["summary"] = replacement
        else:
            target["status"] = "canceled"
    require_eligible_time(source, deadline, now)
    intervals = {}
    for key, row in records.items():
        prior = original.get(key)
        if prior == row:
            continue
        intervals[key] = {"before": _window(prior) if prior else None, "after": _window(row)}
        refs = row.get("evidence_refs", [])
        if not isinstance(refs, list):
            raise _denied()
        # The new statement concerns this occurrence. Repairing a neighbour's
        # boundary must not move its last confirmation date.
        if key == edit.target_id or key == successor:
            row["evidence_refs"] = [*refs, source["id"]]
        if row.get("kind") == "intention":
            row["last_observed_at"] = observed
        if prior is None:
            items.append(row)
        else:
            prior.update(row)
    return {
        "action": edit.action,
        "target_id": edit.target_id,
        "successor": successor,
        "intervals": intervals,
    }, deadline
