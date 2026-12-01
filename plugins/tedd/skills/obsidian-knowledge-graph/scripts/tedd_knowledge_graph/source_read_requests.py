"""Inputs shared by command-line and hosted source reads."""

from __future__ import annotations

from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Literal, TypedDict

from .source_contracts import (
    DEFAULT_INSPECT_CHARS,
    MAX_INSPECT_CHARS,
    SourceArchiveError,
    SourceDiscovery,
    SourceRef,
    parse_source_uri,
    positive,
)
from .source_intake import IntakeHelpers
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
class _ScopedRequest:
    config: Path
    session: GraphReadSession
    subscription_id: str
    subject_ids: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class LookupRequest(_ScopedRequest):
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
class InspectRequest(_ScopedRequest):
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


SourceReadRequest = LookupRequest | InspectRequest


@dataclass(frozen=True, kw_only=True)
class OwnerViewRequest(_ScopedRequest):
    source_uri: str
    private_viewer: bool
    max_chars: int
    page: int | None
    image: bool
    document_page: int | None
    image_rectangle: tuple[int, ...] | None
    image_view: str
    helpers: IntakeHelpers

    @classmethod
    def from_cli(cls, args: Namespace) -> OwnerViewRequest:
        return cls(
            **_cli_scope(args),
            source_uri=args.source_uri,
            private_viewer=args.private_viewer,
            max_chars=args.max_chars,
            page=args.page,
            image=args.image,
            document_page=args.document_page,
            image_rectangle=tuple(args.image_rectangle)
            if args.image_rectangle is not None
            else None,
            image_view=args.image_view,
            helpers=IntakeHelpers(
                reader_python=args.reader_python,
                renderer=args.renderer,
                svg_renderer=args.svg_renderer,
                svg_font=args.svg_font,
                av1_validator=args.av1_validator,
                office_converter=args.office_converter,
                office_work_root=args.office_work_root,
            ),
        )

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> OwnerViewRequest:
        scope = _named_scope(
            config,
            values,
            extra_required=("source_uri",),
            optional=(
                "private_viewer",
                "max_chars",
                "page",
                "image",
                "document_page",
                "image_rectangle",
                "image_view",
            ),
        )

        def integer(value: object) -> int:
            if type(value) is not int:
                raise SourceArchiveError("invalid_request")
            return value

        private = values.get("private_viewer", False)
        image = values.get("image", False)
        view = values.get("image_view", "presentation")
        if (
            not isinstance(image, bool)
            or not isinstance(private, bool)
            or not isinstance(view, str)
            or view not in ("presentation", "reconstruction")
        ):
            raise SourceArchiveError("invalid_request")
        if int(image) + ("page" in values) + ("document_page" in values) > 1:
            raise SourceArchiveError("invalid_request")
        rectangle = None
        if "image_rectangle" in values:
            coords = values["image_rectangle"]
            if not isinstance(coords, list) or len(coords) != 4:
                raise SourceArchiveError("invalid_request")
            rectangle = tuple(integer(coord) for coord in coords)
        return cls(
            **scope,
            source_uri=_string(values["source_uri"]),
            private_viewer=private,
            max_chars=integer(values.get("max_chars", DEFAULT_INSPECT_CHARS)),
            page=integer(values["page"]) if "page" in values else None,
            document_page=integer(values["document_page"]) if "document_page" in values else None,
            image=image,
            image_view=view,
            image_rectangle=rectangle,
            helpers=IntakeHelpers(),
        )
