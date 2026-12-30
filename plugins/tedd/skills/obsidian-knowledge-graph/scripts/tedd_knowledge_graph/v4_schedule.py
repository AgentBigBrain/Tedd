"""Reviewed changes to one pending instruction or reported intention in v4.

The on-disk primitives are ordinary revisions, evidence links and claim
intervals. A new effective start requires a new claim ID. An earlier reader
must never see a canceled claim as the current registry entry.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping

from .v4_claim_dates import claim_period, instant
from .v4_cli_contracts import V4CLIError
from .v4_contracts import time_value
from .v4_fact_history import corrected_interval
from .v4_reviewed_edit import MAX_MEMBERS, ScheduleChange, require_eligible_time
from .v4_reviewed_edit import denied as _denied
from .v4_reviewed_edit import previous as _previous

MAX_EDITED_INTERVALS = 3


def _original_interval(
    connection: sqlite3.Connection,
    key: str,
    revision: int,
    start: object,
    records: Mapping[str, dict[str, object]],
) -> tuple[bool, str | None]:
    """Recover the prior dispute status and independent expiry, never a new assertion."""
    predecessor = key
    for _ in range(64):
        if revision == 1:
            # A middle occurrence can have been created already superseded.
            # Follow the reviewed postponement or correction to the original interval.
            earlier = connection.execute(
                """
                SELECT old.record_id,old.revision FROM mutation_changes n
                JOIN mutations m ON m.watermark=n.watermark
                JOIN mutation_changes old ON old.watermark=n.watermark
                  AND old.record_id=CASE
                    WHEN json_extract(m.details_json,'$.schedule_change.action')='reschedule'
                      THEN json_extract(m.details_json,'$.schedule_change.target_id')
                    WHEN json_extract(m.details_json,'$.fact_change.action')='correct'
                      THEN json_extract(m.details_json,'$.fact_change.target_id')
                  END
                WHERE n.record_id=? AND n.revision=1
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
        if prior.get("active") is True and prior.get("lifecycle") in ("current", "conflicting"):
            disputed = prior["lifecycle"] == "conflicting"
            if disputed:
                # Only a retained version of this very claim is evidence of its
                # dispute. Never transfer it from another scheduled occurrence.
                if key != predecessor or any(
                    prior.get(field) != records[key].get(field)
                    for field in (
                        "surface_ref",
                        "value",
                        "source_tier",
                        "entity_refs",
                        "evidence_refs",
                    )
                ):
                    break
            end = prior.get("valid_to")
            if end is None or isinstance(end, str) and instant(end):
                return disputed, end
            break
        if prior.get("lifecycle") == "canceled":
            # A fresh correction inherits its target's interval. Only an
            # undo can recover this slot's own earlier occurrence.
            corrected = corrected_interval(connection, key, revision + 1)
            if corrected and corrected[0] in records:
                key, revision = corrected
                continue
            restored = connection.execute(
                """
                SELECT 1 FROM mutation_changes c JOIN mutations m ON m.watermark=c.watermark
                WHERE c.record_id=? AND c.revision=?
                  AND ((json_extract(m.details_json,'$.schedule_change.target_id')=c.record_id
                       AND json_extract(m.details_json,'$.schedule_change.action')='undo')
                   OR (json_extract(m.details_json,'$.fact_change.target_id')=c.record_id
                       AND json_extract(m.details_json,'$.fact_change.action')='undo'))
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


def _review_gap(
    edit: ScheduleChange,
    start: str,
    until: str | None,
    records: dict[str, Record],
    previous: dict[str, tuple[bool, str | None]],
) -> Record:
    """Keep disputed intervals bounded. A later confirmation need not move the target."""
    ends = {}
    for key, (disputed, expiry) in previous.items():
        old = records[key]
        end = str(old["valid_to"])
        first = instant(old.get("valid_from"))
        if (
            not disputed
            or not instant(end)
            or first is None
            or first > time_value(start)
            or time_value(end) < first
        ):
            raise _denied()
        if expiry and time_value(expiry) < time_value(end):
            # Older replacement captures wrote the successor's date even
            # when this statement had its own earlier, independent expiry.
            if time_value(expiry) <= first:
                raise _denied()
            end = expiry
            old["valid_to"] = expiry
        ends[key] = end
    latest = max(ends.values(), key=time_value)
    overlaps = time_value(latest) > time_value(start)
    if overlaps and (
        not edit.gap_policy or len(ends) > 1 or (until and time_value(latest) > time_value(until))
    ):
        raise V4CLIError(
            "The earlier and pending intervals overlap. Confirmation did not move the start. "
            "Review both dates. Only use gap_policy keep_prior_ends to retain one earlier "
            "interval and leave no overlap with the new start.",
            code="review_required",
        )
    if not edit.gap_policy:
        raise V4CLIError(
            "An earlier value was disputed. Review the dates. Use gap_policy keep_prior_ends "
            "only to keep earlier cutoffs and leave any uncovered time unset.",
            code="review_required",
        )
    fully_covered = until and time_value(latest) == time_value(until)
    return {
        "policy": edit.gap_policy,
        "from": start,
        "until": until,
        "prior_ends": ends,
        "unset_from": None if fully_covered else latest,
    }


def _reschedule_claim(
    connection: sqlite3.Connection,
    edit: ScheduleChange,
    target: Record,
    records: dict[str, Record],
    revisions: Mapping[str, int],
    stable_id: Callable[[str, object], str],
    source: Record,
    now: str,
) -> tuple[str | None, str, Record | None]:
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
    previous = {}
    for key, item in records.items():
        if key == edit.target_id or key == later or item.get("lifecycle") == "canceled":
            continue
        if item.get("active") or item.get("lifecycle") != "superseded":
            raise _denied()
        if item.get("superseded_by") == edit.target_id:
            if item.get("active") is not False or not instant(item.get("valid_to")):
                raise _denied()
            previous[key] = _original_interval(
                connection, key, revisions[key], item.get("valid_from"), records
            )
        elif not instant(item.get("valid_to")) or time_value(str(item["valid_to"])) > time_value(
            start
        ):
            raise _denied()
    gap = None
    if any(disputed for disputed, _ in previous.values()):
        require_eligible_time(source, start, now)
        gap = _review_gap(edit, start, edit.new_start or end, records, previous)
    elif len(previous) > 1:
        raise _denied()
    elif edit.gap_policy:
        raise V4CLIError("No disputed predecessor to retain", code="invalid_request")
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
    if previous and not gap:
        key, (_, original) = next(iter(previous.items()))
        old = records[key]
        if old.get("valid_to") != start:
            raise _denied()
        until = edit.new_start or end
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
    return successor, start, gap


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
        LIMIT ?""",
        (edit.target_id, edit.expected_revision, MAX_EDITED_INTERVALS + 1),
    ).fetchall()
    if not changes or len(changes) > MAX_EDITED_INTERVALS:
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
            old = _previous(connection, key, revision)
            # A replacement may already have overwritten the earlier claim's
            # own expiry. Undo the edit without reviving that expired period.
            expiry = instant(records[key].get("valid_to"))
            original = instant(old.get("valid_to"))
            if (
                old.get("superseded_by") == edit.target_id
                and expiry is not None
                and original is not None
                and expiry < original
            ):
                old["valid_to"] = records[key]["valid_to"]
            records[key] = old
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
    gap = None
    overlaps = {}
    if edit.action == "undo":
        deadline = _undo(connection, edit, records, revisions, now)
        if deadline:
            # Undo may put an explicitly reviewed overlap back in view.
            for key, row in records.items():
                end = instant(row.get("valid_to"))
                if (
                    row.get("superseded_by") == edit.target_id
                    and end
                    and end > time_value(deadline)
                ):
                    overlaps[key] = row["valid_to"]
    elif target.get("surface_ref"):
        if target.get("lifecycle") == "conflicting":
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
        successor, deadline, gap = _reschedule_claim(
            connection, edit, target, records, revisions, stable_id, source, now
        )
    else:
        if (
            edit.gap_policy
            or target.get("kind") != "intention"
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
    if len(intervals) > MAX_EDITED_INTERVALS:
        # Do not approve a larger edit than _undo can compensate.
        raise V4CLIError("Review the earlier expiries separately", code="review_required")
    return {
        "action": edit.action,
        "target_id": edit.target_id,
        "successor": successor,
        "intervals": intervals,
        **({"gap": gap} if gap else {}),
        **({"restored_overlaps": overlaps} if overlaps else {}),
    }, deadline
