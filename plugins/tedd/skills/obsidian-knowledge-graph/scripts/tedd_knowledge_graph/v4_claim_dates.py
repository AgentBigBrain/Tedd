"""Effective intervals for v4 claims. A date describes an assertion, never proof of an event."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

from .v4_contracts import parse_iso_datetime, time_value

CONFIRMING_TIERS = ("validated_structured_candidate", "explicit_user_statement")

# sp is the claim surface payload. er and ep are the subject and its payload.
VISIBLE_PREFERENCE_SUBJECT = """
    json_array_length(sp.payload_json,'$.subject_refs')=1
    AND er.collection='entities' AND er.sensitive=0 AND er.lifecycle='active'
    AND json_extract(ep.payload_json,'$.redirect_to') IS NULL
"""


def instant(value: object) -> datetime | None:
    """Normalize a stored timestamp. An unreadable boundary cannot establish validity."""
    if not isinstance(value, str):
        return None
    try:
        date = parse_iso_datetime(value)
        return date.astimezone(timezone.utc) if date.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def claim_period(
    lifecycle: object, active: object, tier: object, start: object, end: object, at: datetime
) -> str:
    """Classify the recorded interval without promoting a withdrawn or undated value."""
    if tier not in CONFIRMING_TIERS:
        return "unavailable"
    if lifecycle == "superseded":
        if end is None or active != 0:
            return "unavailable"
    elif lifecycle not in ("current", "conflicting") or active != 1:
        return "unavailable"

    first = instant(start)
    last = instant(end)
    if first is None or (end is not None and (last is None or last <= first)):
        return "unavailable"
    if at < first:
        return "upcoming"
    if last is not None and at >= last:
        return "historical"
    return "effective"


class ReadClock:
    """One store-local UTC instant shared by nested reads, including SQLite predicates."""

    _now: str | None = None
    _instant: datetime | None = None

    @contextmanager
    def pin(self, clock: Callable[[], str]) -> Iterator[None]:
        """Sample once per outer read, even inside an existing transaction."""
        if self._now is not None:
            yield
            return
        now = clock()
        self._instant = time_value(now)
        self._now = now
        try:
            yield
        finally:
            self._now = self._instant = None

    @property
    def now(self) -> str:
        """Return the timestamp of the current snapshot or refuse an unpinned read."""
        if self._now is None:
            raise RuntimeError("A read snapshot is required")
        return self._now

    def period(
        self, lifecycle: object, active: object, tier: object, start: object, end: object
    ) -> str:
        """Return the period for a claim in this snapshot."""
        if self._instant is None:
            raise RuntimeError("A read snapshot is required")
        return claim_period(lifecycle, active, tier, start, end, self._instant)

    def label(self, records: object) -> None:
        """Label recall evidence outside the signed payload. Preserve raw get and history."""
        if not isinstance(records, list):
            return
        for record in records:
            if not isinstance(record, dict) or record.get("collection") != "claims":
                continue
            payload = record.get("payload")
            if isinstance(payload, dict):
                record["claim_period"] = self.period(
                    payload.get("lifecycle"),
                    payload.get("active"),
                    payload.get("source_tier"),
                    payload.get("valid_from"),
                    payload.get("valid_to"),
                )
