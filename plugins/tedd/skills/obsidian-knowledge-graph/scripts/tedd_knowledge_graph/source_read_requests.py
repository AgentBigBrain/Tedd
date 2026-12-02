"""Inputs shared by command-line and hosted source reads."""

from __future__ import annotations

from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Literal, TypedDict

from .source_contracts import (
    DEFAULT_INSPECT_CHARS,
    GOOGLE_RESOURCE_ID,
    MAX_INSPECT_CHARS,
    SourceArchiveError,
    SourceDiscovery,
    SourceRef,
    parse_source_uri,
    positive,
)
from .v4_application_contracts import GraphReadSession, JsonObject

if TYPE_CHECKING:
    from .source_archive import Archive


REQUIRED_TEXT = (
    "consumer_id",
    "producer_agent_id",
    "task_id",
    "producer_run_id",
    "subscription_id",
)
OPTIONAL_TEXT = ("source_id", "source_version", "query", "snapshot_sha256")
MAX_TEXT = 8192


def _string(value: object) -> str:
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise SourceArchiveError("invalid_request")
    return value


class _ScopeFields(TypedDict):
    config: Path
    session: GraphReadSession
    subscription_id: str
    subject_ids: tuple[str, ...]


def _cli_scope(args: Namespace) -> _ScopeFields:
    return _ScopeFields(
        config=Path(args.config),
        session=GraphReadSession(
            args.producer_agent_id, args.task_id, args.producer_run_id, args.consumer_id
        ),
        subscription_id=args.subscription_id,
        subject_ids=tuple(args.subject_id),
    )


def _named_scope(
    config: Path, values: JsonObject, *, extra_required: tuple[str, ...], optional: tuple[str, ...]
) -> _ScopeFields:
    required = {*REQUIRED_TEXT, "subject_id", *extra_required}
    if not required <= values.keys() <= required.union(optional):
        raise SourceArchiveError("invalid_request")
    subjects = values["subject_id"]
    if not isinstance(subjects, list) or not 1 <= len(subjects) <= 64:
        raise SourceArchiveError("invalid_request")
    return _ScopeFields(
        config=config,
        session=GraphReadSession(
            _string(values["producer_agent_id"]),
            _string(values["task_id"]),
            _string(values["producer_run_id"]),
            _string(values["consumer_id"]),
        ),
        subscription_id=_string(values["subscription_id"]),
        subject_ids=tuple(_string(item) for item in subjects),
    )


@dataclass(frozen=True, kw_only=True)
class ScopedSourceRequest:
    config: Path
    session: GraphReadSession
    subscription_id: str
    subject_ids: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class LookupRequest(ScopedSourceRequest):
    command: ClassVar[Literal["lookup"]] = "lookup"
    source_id: str | None
    source_version: str | None
    query: str | None
    offset: int
    snapshot_sha256: str | None

    @classmethod
    def from_cli(cls, args: Namespace) -> LookupRequest:
        return cls(
            **_cli_scope(args),
            source_id=args.source_id,
            source_version=args.source_version,
            query=args.query,
            offset=args.offset,
            snapshot_sha256=args.snapshot_sha256,
        )

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> LookupRequest:
        scope = _named_scope(config, values, extra_required=(), optional=(*OPTIONAL_TEXT, "offset"))
        offset = values.get("offset", 0)
        if type(offset) is not int:
            raise SourceArchiveError("invalid_request")
        optional = {key: _string(values[key]) for key in OPTIONAL_TEXT if key in values}
        return cls(
            **scope,
            source_id=optional.get("source_id"),
            source_version=optional.get("source_version"),
            query=optional.get("query"),
            offset=offset,
            snapshot_sha256=optional.get("snapshot_sha256"),
        )

    def discover(self, archive: Archive) -> SourceDiscovery:
        return archive.discover(
            source_id=self.source_id,
            source_version=self.source_version,
            query=self.query,
            offset=self.offset,
            snapshot_sha256=self.snapshot_sha256,
        )


@dataclass(frozen=True, kw_only=True)
class InspectRequest(ScopedSourceRequest):
    command: ClassVar[Literal["inspect"]] = "inspect"
    source_ref: SourceRef
    max_chars: int

    @classmethod
    def _from_fields(cls, scope: _ScopeFields, uri: str, budget: object) -> InspectRequest:
        try:
            ref = parse_source_uri(uri)
            max_chars = positive(budget, maximum=MAX_INSPECT_CHARS)
        except SourceArchiveError as error:
            raise SourceArchiveError("invalid_request") from error
        return cls(**scope, source_ref=ref, max_chars=max_chars)

    @classmethod
    def from_cli(cls, args: Namespace) -> InspectRequest:
        return cls._from_fields(_cli_scope(args), args.source_uri, args.max_chars)

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> InspectRequest:
        scope = _named_scope(
            config, values, extra_required=("source_uri",), optional=("max_chars",)
        )
        return cls._from_fields(
            scope, _string(values["source_uri"]), values.get("max_chars", DEFAULT_INSPECT_CHARS)
        )


@dataclass(frozen=True, kw_only=True)
class ListGoogleRequest(ScopedSourceRequest):
    command: ClassVar[Literal["list-google"]] = "list-google"
    folder_id: str
    page_token: str

    def __post_init__(self) -> None:
        if GOOGLE_RESOURCE_ID.fullmatch(self.folder_id) is None:
            raise SourceArchiveError("invalid_request")

    @classmethod
    def from_cli(cls, args: Namespace) -> ListGoogleRequest:
        return cls(**_cli_scope(args), folder_id=args.folder_id, page_token=args.page_token)

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> ListGoogleRequest:
        scope = _named_scope(
            config, values, extra_required=("folder_id",), optional=("page_token",)
        )
        return cls(
            **scope,
            folder_id=_string(values["folder_id"]),
            page_token=_string(values.get("page_token", "")),
        )


SourceReadRequest = LookupRequest | InspectRequest


@dataclass(frozen=True, kw_only=True)
class CheckMemoryRequest(ScopedSourceRequest):
    record_id: str
    revision: int | None
    max_chars: int
    max_versions: int

    @classmethod
    def from_cli(cls, args: Namespace) -> CheckMemoryRequest:
        return cls(
            **_cli_scope(args),
            record_id=args.id,
            revision=args.revision,
            max_chars=args.max_chars,
            max_versions=args.max_versions,
        )

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> CheckMemoryRequest:
        scope = _named_scope(
            config,
            values,
            extra_required=("id",),
            optional=("revision", "max_chars", "max_versions"),
        )

        def integer(value: object) -> int:
            if type(value) is not int:
                raise SourceArchiveError("invalid_request")
            return value

        return cls(
            **scope,
            record_id=_string(values["id"]),
            revision=integer(values["revision"]) if "revision" in values else None,
            max_chars=integer(values.get("max_chars", 12_000)),
            max_versions=integer(values.get("max_versions", 5)),
        )
