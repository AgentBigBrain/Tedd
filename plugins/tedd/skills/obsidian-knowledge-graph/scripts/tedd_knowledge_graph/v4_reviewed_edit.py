"""Common evidence, authority and history checks for bounded v4 capture edits."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from typing import cast

from .v4_claim_dates import CONFIRMING_TIERS, instant
from .v4_cli_contracts import CaptureRequest, EditRefusal, V4CLIError
from .v4_contracts import time_value
from .v4_coordination import current_record_predicate
from .v4_feed import Selector

MAX_MEMBERS = 128


@dataclass(frozen=True, kw_only=True)
class _Edit:
    """One reviewed revision, scoped to the same owner on preview, apply and retry."""

    subscription_id: str
    target_id: str
    expected_revision: int
    action: str


@dataclass(frozen=True, kw_only=True)
class FactChange(_Edit):
    """Correct one fact, change its subject, end a condition or undo an edit."""

    field = "fact_change"
    subject_id: str | None

    def fingerprint(self, source: str, consumer: str, digest: Callable[[object], str]) -> str:
        """Sign the original target, reviewed revision, destination and subscription."""
        return digest({"source": source, "consumer": consumer, self.field: asdict(self)})


@dataclass(frozen=True, kw_only=True)
class ScheduleChange(_Edit):
    """Change a pending instruction or reported intention."""

    field = "schedule_change"
    new_start: str | None
    gap_policy: str | None = None

    def fingerprint(self, source: str, consumer: str, digest: Callable[[object], str]) -> str:
        """Bind all edit fields without changing ordinary capture fingerprints."""
        change = asdict(self)
        if self.gap_policy is None:
            # Previously reviewed packets must still identify the same receipt.
            del change["gap_policy"]
        return digest({"source": source, "consumer": consumer, "schedule_change": change})


ReviewedEdit = ScheduleChange | FactChange


def _identifier(value: object, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise V4CLIError("Expected an exact record ID", code="invalid_request")
    return value


def decode(
    packet: dict[str, object], request: CaptureRequest, pattern: re.Pattern[str]
) -> ReviewedEdit | None:
    """Accept one local, explicitly supported edit. Leave only the ordinary source packet."""
    field = FactChange.field if FactChange.field in packet else ScheduleChange.field
    if field not in packet:
        return None
    change = packet.pop(field)
    source = packet.get("source")
    if not isinstance(change, dict) or set(packet) != {"source"} or not isinstance(source, dict):
        raise V4CLIError(f"Send one {field} and its source alone", code="invalid_request")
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
            "An edit needs an explicit dated statement and replacement approval",
            code="review_required",
        )
    action = change.get("action")
    revision = change.get("expected_revision")
    fields = {"subscription_id", "target_id", "expected_revision", "action"}
    if not fields.issubset(change) or type(revision) is not int or revision < 1:
        raise V4CLIError("Supply the exact target and revision", code="invalid_request")
    subscription = _identifier(change["subscription_id"], pattern)
    target = _identifier(change["target_id"], pattern)
    if field == FactChange.field:
        subject = None
        if action == "reassign" or (action == "undo" and "subject_id" in change):
            fields.add("subject_id")
            subject = _identifier(change.get("subject_id"), pattern)
        if action not in ("reassign", "correct", "end", "undo") or set(change) != fields:
            raise V4CLIError("Invalid fact action or fields", code="invalid_request")
        return FactChange(
            subscription_id=subscription,
            target_id=target,
            expected_revision=revision,
            action=action,
            subject_id=subject,
        )
    policy = change.get("gap_policy")
    if policy == "keep_prior_ends" and action in ("cancel", "reschedule"):
        fields.add("gap_policy")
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
    ):
        raise V4CLIError("Invalid schedule action, revision or fields", code="invalid_request")
    return ScheduleChange(
        subscription_id=subscription,
        target_id=target,
        expected_revision=revision,
        action=action,
        new_start=new_start,
        gap_policy=policy,
    )


def denied() -> V4CLIError:
    """Return a scope_denied error without revealing whether a record exists."""
    return EditRefusal("The edit is unavailable in this scope", code="scope_denied")


def scope(
    connection: sqlite3.Connection, edit: ReviewedEdit, consumer: str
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
        raise denied()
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
        raise denied()
    subjects = None if selector["all"] else set(selector["entity_ids"])
    if (
        isinstance(edit, FactChange)
        and edit.subject_id
        and subjects is not None
        and edit.subject_id not in subjects
    ):
        raise denied()
    for row in rows:
        if (
            not row["visible"]
            or row["sensitive"]
            or row["source_tier"] not in CONFIRMING_TIERS
            or row["lifecycle"] in ("redacted", "tombstoned")
        ):
            raise denied()
        refs = json.loads(row["subjects"] or "[]")
        if not refs or (subjects is not None and not set(refs).issubset(subjects)):
            raise denied()
    return {str(row["record_id"]) for row in rows}, subjects


def require_newer_source(source: Mapping[str, object], sources: list[dict[str, object]]) -> None:
    """A new action, including undo, cannot predate the current supporting statements."""
    observed = instant(source.get("observed_at"))
    if observed is None:
        raise denied()
    for row in sources:
        if row["id"] == source["id"]:
            continue
        prior = instant(row.get("observed_at"))
        if prior is None or prior >= observed:
            raise V4CLIError(
                "Use evidence newer than the existing evidence", code="review_required"
            )


def require_eligible_time(source: Mapping[str, object], deadline: str | None, now: str) -> None:
    """Check both bounds at planning time and under the lock for a fresh write."""
    if time_value(str(source["observed_at"])) > time_value(now):
        raise denied()
    if deadline and time_value(deadline) <= time_value(now):
        raise V4CLIError(
            "This change is no longer pending. Review the current state.", code="review_required"
        )


def previous(connection: sqlite3.Connection, key: str, revision: int) -> dict[str, object]:
    """Read a retained prior payload. Never fill a gap in revision history."""
    row = connection.execute(
        "SELECT payload_json FROM record_revision_payloads WHERE record_id=? AND revision=?",
        (key, revision - 1),
    ).fetchone()
    if row is None:
        raise denied()
    payload: object = json.loads(row[0])
    if (
        not isinstance(payload, dict)
        or payload.get("id") != key
        or payload.get("sensitive")
        or payload.get("source_tier") not in CONFIRMING_TIERS
    ):
        raise denied()
    return cast(dict[str, object], payload)
