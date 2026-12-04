"""Decode the scope and bounded scalar fields shared by source tool requests."""

from __future__ import annotations

from argparse import Namespace
from pathlib import Path
from typing import TypedDict

from .source_contracts import SourceArchiveError
from .v4_application_contracts import GraphReadSession, JsonObject

REQUIRED_TEXT = (
    "consumer_id",
    "producer_agent_id",
    "task_id",
    "producer_run_id",
    "subscription_id",
)
MAX_TEXT = 8192


def request_text(value: object) -> str:
    """Require bounded JSON text or raise invalid_request."""
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise SourceArchiveError("invalid_request")
    return value


class ScopeFields(TypedDict):
    """Host configuration and the task scope supplied to a source command."""

    config: Path
    session: GraphReadSession
    subscription_id: str
    subject_ids: tuple[str, ...]


def cli_scope(args: Namespace) -> ScopeFields:
    """Bind the session and all subjects parsed from the CLI."""
    return ScopeFields(
        config=Path(args.config),
        session=GraphReadSession(
            args.producer_agent_id, args.task_id, args.producer_run_id, args.consumer_id
        ),
        subscription_id=args.subscription_id,
        subject_ids=tuple(args.subject_id),
    )


def named_scope(
    config: Path, values: JsonObject, *, extra_required: tuple[str, ...], optional: tuple[str, ...]
) -> ScopeFields:
    """Require the declared field set and a bounded, nonempty list of subjects."""
    required = {*REQUIRED_TEXT, "subject_id", *extra_required}
    if not required <= values.keys() <= required.union(optional):
        raise SourceArchiveError("invalid_request")
    subjects = values["subject_id"]
    if not isinstance(subjects, list) or not 1 <= len(subjects) <= 64:
        raise SourceArchiveError("invalid_request")
    return ScopeFields(
        config=config,
        session=GraphReadSession(
            request_text(values["producer_agent_id"]),
            request_text(values["task_id"]),
            request_text(values["producer_run_id"]),
            request_text(values["consumer_id"]),
        ),
        subscription_id=request_text(values["subscription_id"]),
        subject_ids=tuple(request_text(item) for item in subjects),
    )


def checked_rectangle(value: object) -> tuple[int, int, int, int]:
    """Read four full-resolution coordinates, refusing malformed or empty crops."""
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        raise SourceArchiveError("invalid_request")
    left, top, right, bottom = value
    if (
        type(left) is not int
        or type(top) is not int
        or type(right) is not int
        or type(bottom) is not int
        or not (0 <= left < right and 0 <= top < bottom)
    ):
        raise SourceArchiveError("invalid_request")
    return left, top, right, bottom
