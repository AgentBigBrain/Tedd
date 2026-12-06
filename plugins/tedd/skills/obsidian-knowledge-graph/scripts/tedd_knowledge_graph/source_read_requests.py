"""Typed inputs shared by source commands and the MCP host.

Each request class holds the inputs of one source command and can be built two ways:
``from_cli`` from parsed command-line arguments and ``from_named`` from a JSON object
of named inputs. Both build the same class, so the code that runs a request does not
depend on how the inputs arrived.

The module checks shape only: required and unknown fields, text length, integer
types, the source URI, the Google folder ID and the order of an image crop's
coordinates. Apart from ``LookupRequest.discover``, which runs the lookup on an
archive it is given, nothing here reads the archive, authorizes a read or contacts a
provider. Owner view parses its source URI after the host checks access.

The request classes are ``LookupRequest``, ``InspectRequest``, ``ListGoogleRequest``,
``CheckMemoryRequest``, ``RenderImageRequest``, ``RenderDocumentRequest`` and ``OwnerViewRequest``.
``ImportExportsRequest`` and ``CaptureGoogleRequest`` describe source captures. ``ScopedSourceRequest`` holds the shared scope.
"""

from __future__ import annotations

from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Literal

from .source_contracts import (
    COLLECTION_STATES,
    DEFAULT_INSPECT_CHARS,
    GOOGLE_RESOURCE_ID,
    MAX_DOCUMENT_PAGE,
    MAX_INSPECT_CHARS,
    MAX_PDF_PAGES,
    SourceArchiveError,
    SourceDiscovery,
    SourceRef,
    parse_source_uri,
    positive,
)
from .source_intake import IntakeHelpers, intake_path
from .source_request_fields import (
    ScopeFields,
    checked_rectangle,
    cli_scope,
    named_scope,
    request_text,
)
from .v4_application_contracts import GraphReadSession, JsonObject

if TYPE_CHECKING:
    from .source_archive import Archive


OPTIONAL_TEXT = ("source_id", "source_version", "query", "snapshot_sha256")


@dataclass(frozen=True, kw_only=True)
class ScopedSourceRequest:
    """Identity and scope fields that every source read request carries.

    ``session`` names the producer agent, task, run and consumer asking. ``subscription_id``
    and ``subject_ids`` name the scope the caller asks to read within. The request only
    carries these values; the command that runs it decides whether the read is allowed.
    """

    config: Path
    session: GraphReadSession
    subscription_id: str
    subject_ids: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class CaptureGoogleRequest(ScopedSourceRequest):
    """One Google observation selected for capture in the current workflow."""

    metadata: Path
    workflow_state: str
    acquired_sha256: str | None

    @classmethod
    def from_cli(cls, args: Namespace) -> CaptureGoogleRequest:
        """Bind CLI flags to the same scope and metadata as a named request."""
        return cls(
            **cli_scope(args),
            metadata=intake_path(args.metadata),
            workflow_state=args.workflow_state,
            acquired_sha256=args.acquired_sha256,
        )

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> CaptureGoogleRequest:
        """Check the field types, metadata path, and workflow state at the MCP boundary."""
        scope = named_scope(
            config,
            values,
            extra_required=("metadata", "workflow_state"),
            optional=("acquired_sha256",),
        )
        state = request_text(values["workflow_state"])
        if state not in COLLECTION_STATES:
            raise SourceArchiveError("invalid_request")
        return cls(
            **scope,
            metadata=intake_path(request_text(values["metadata"])),
            workflow_state=state,
            acquired_sha256=request_text(values["acquired_sha256"])
            if "acquired_sha256" in values
            else None,
        )


@dataclass(frozen=True, kw_only=True)
class ImportExportsRequest(ScopedSourceRequest):
    """One private export batch to present for owner confirmation."""

    input: Path
    reader_python: str | None = None

    @classmethod
    def from_cli(cls, args: Namespace) -> ImportExportsRequest:
        """Bind the batch descriptor and any reader supplied at the CLI."""
        return cls(
            **cli_scope(args), input=intake_path(args.input), reader_python=args.reader_python
        )

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> ImportExportsRequest:
        """Accept only the task scope and the descriptor path."""
        scope = named_scope(config, values, extra_required=("input",), optional=())
        return cls(**scope, input=intake_path(request_text(values["input"])))


@dataclass(frozen=True, kw_only=True)
class LookupRequest(ScopedSourceRequest):
    """Request to discover saved sources by ID, version, query text or snapshot.

    ``from_cli`` copies values that argparse has already typed. ``from_named`` validates a
    JSON object of named inputs and raises ``SourceArchiveError`` with code
    ``invalid_request`` for a missing or unknown field, a text value that is not a string
    or is longer than ``MAX_TEXT``, a subject list that does not hold 1 to 64 strings, or
    an ``offset`` whose type is not exactly ``int`` (a boolean is refused).
    """

    command: ClassVar[Literal["lookup"]] = "lookup"
    source_id: str | None
    source_version: str | None
    query: str | None
    offset: int
    snapshot_sha256: str | None

    @classmethod
    def from_cli(cls, args: Namespace) -> LookupRequest:
        """Bind parsed lookup filters and pagination to the supplied CLI session and scope."""
        return cls(
            **cli_scope(args),
            source_id=args.source_id,
            source_version=args.source_version,
            query=args.query,
            offset=args.offset,
            snapshot_sha256=args.snapshot_sha256,
        )

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> LookupRequest:
        """Validate named lookup fields and default the offset to zero.

        Raise SourceArchiveError with ``invalid_request`` for missing scope fields,
        unexpected fields or an offset whose type is not exactly int.
        """
        scope = named_scope(config, values, extra_required=(), optional=(*OPTIONAL_TEXT, "offset"))
        offset = values.get("offset", 0)
        if type(offset) is not int:
            raise SourceArchiveError("invalid_request")
        optional = {key: request_text(values[key]) for key in OPTIONAL_TEXT if key in values}
        return cls(
            **scope,
            source_id=optional.get("source_id"),
            source_version=optional.get("source_version"),
            query=optional.get("query"),
            offset=offset,
            snapshot_sha256=optional.get("snapshot_sha256"),
        )

    def discover(self, archive: Archive) -> SourceDiscovery:
        """Return an archive discovery page for the bound filters, offset and snapshot digest."""
        return archive.discover(
            source_id=self.source_id,
            source_version=self.source_version,
            query=self.query,
            offset=self.offset,
            snapshot_sha256=self.snapshot_sha256,
        )


def _request_ref(uri: str) -> SourceRef:
    try:
        return parse_source_uri(uri)
    except SourceArchiveError as error:
        raise SourceArchiveError("invalid_request") from error


def _request_positive(value: object, *, maximum: int) -> int:
    """Return a caller's integer from 1 through maximum or raise ``invalid_request``."""
    try:
        return positive(value, maximum=maximum)
    except SourceArchiveError as error:
        raise SourceArchiveError("invalid_request") from error


@dataclass(frozen=True, kw_only=True)
class InspectRequest(ScopedSourceRequest):
    """Request to read one saved source, named by its source URI, within a character budget.

    Both constructors raise ``SourceArchiveError`` with code ``invalid_request`` when the
    URI does not parse or ``max_chars`` is not an ``int`` from 1 to ``MAX_INSPECT_CHARS``.
    ``from_named`` also refuses a missing or unknown field and defaults the budget to
    ``DEFAULT_INSPECT_CHARS``.
    """

    command: ClassVar[Literal["inspect"]] = "inspect"
    source_ref: SourceRef
    max_chars: int

    @classmethod
    def _from_fields(cls, scope: ScopeFields, uri: str, budget: object) -> InspectRequest:
        max_chars = _request_positive(budget, maximum=MAX_INSPECT_CHARS)
        return cls(**scope, source_ref=_request_ref(uri), max_chars=max_chars)

    @classmethod
    def from_cli(cls, args: Namespace) -> InspectRequest:
        """Build an inspection request after checking the source URI and character budget."""
        return cls._from_fields(cli_scope(args), args.source_uri, args.max_chars)

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> InspectRequest:
        """Validate named inspection fields and use the default budget when max_chars is absent.

        Raise SourceArchiveError with ``invalid_request`` for an invalid URI or budget.
        """
        scope = named_scope(config, values, extra_required=("source_uri",), optional=("max_chars",))
        return cls._from_fields(
            scope,
            request_text(values["source_uri"]),
            values.get("max_chars", DEFAULT_INSPECT_CHARS),
        )


@dataclass(frozen=True, kw_only=True)
class ListGoogleRequest(ScopedSourceRequest):
    """Request to list a Google folder by ID, optionally continuing from a page token.

    Construction raises ``SourceArchiveError`` with code ``invalid_request`` when
    ``folder_id`` does not match ``GOOGLE_RESOURCE_ID``, whichever constructor built the
    request. ``from_named`` also refuses a missing or unknown field and defaults
    ``page_token`` to an empty string.
    """

    command: ClassVar[Literal["list-google"]] = "list-google"
    folder_id: str
    page_token: str

    def __post_init__(self) -> None:
        """Reject malformed Google folder IDs with SourceArchiveError ``invalid_request``."""
        if GOOGLE_RESOURCE_ID.fullmatch(self.folder_id) is None:
            raise SourceArchiveError("invalid_request")

    @classmethod
    def from_cli(cls, args: Namespace) -> ListGoogleRequest:
        """Build a scoped folder listing for the parsed folder ID and page token."""
        return cls(**cli_scope(args), folder_id=args.folder_id, page_token=args.page_token)

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> ListGoogleRequest:
        """Validate a folder listing and select its first page when the token is omitted."""
        scope = named_scope(config, values, extra_required=("folder_id",), optional=("page_token",))
        return cls(
            **scope,
            folder_id=request_text(values["folder_id"]),
            page_token=request_text(values.get("page_token", "")),
        )


@dataclass(frozen=True, kw_only=True)
class CheckMemoryRequest(ScopedSourceRequest):
    """Request to check one memory record, optionally at one revision, within read budgets.

    ``from_named`` requires ``id`` and raises ``SourceArchiveError`` with code
    ``invalid_request`` for a missing or unknown field, or for a ``revision``,
    ``max_chars`` or ``max_versions`` whose type is not exactly ``int``. It defaults
    ``max_chars`` to 12,000 and ``max_versions`` to 5. Neither constructor checks the range
    of those numbers.
    """

    record_id: str
    revision: int | None
    max_chars: int
    max_versions: int

    @classmethod
    def from_cli(cls, args: Namespace) -> CheckMemoryRequest:
        """Bind the requested record revision and evidence limits to the parsed source scope."""
        return cls(
            **cli_scope(args),
            record_id=args.id,
            revision=args.revision,
            max_chars=args.max_chars,
            max_versions=args.max_versions,
        )

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> CheckMemoryRequest:
        """Build an evidence request with defaults of 12,000 characters and five versions.

        A supplied revision or limit whose type is not exactly int raises
        SourceArchiveError with ``invalid_request``.
        """
        scope = named_scope(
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
            record_id=request_text(values["id"]),
            revision=integer(values["revision"]) if "revision" in values else None,
            max_chars=integer(values.get("max_chars", 12_000)),
            max_versions=integer(values.get("max_versions", 5)),
        )


@dataclass(frozen=True, kw_only=True)
class RenderImageRequest(ScopedSourceRequest):
    """Request to render a saved image source, whole or cropped, in one of two views.

    Construction raises ``SourceArchiveError`` with code ``invalid_request`` unless the
    crop satisfies ``0 <= left < right`` and ``0 <= top < bottom``. The check runs when the
    request is built, before the request is authorized or run. Whether the crop fits inside
    the image is not known here; it is checked when the pixels are read.

    ``from_named`` also refuses a rectangle that is not a list of four values whose type is
    exactly ``int``, and a view other than ``presentation`` or ``reconstruction``. It
    always takes helper programs from the host. ``from_cli`` takes them from the arguments
    unless the host supplies its own; naming any helper on the command line as well then
    raises ``SourceArchiveError`` with code ``scope_denied``.
    """

    command: ClassVar[Literal["render-image"]] = "render-image"
    source_ref: SourceRef
    image_rectangle: tuple[int, int, int, int] | None
    image_view: str
    helpers: IntakeHelpers

    def __post_init__(self) -> None:
        """Require nonnegative crop origins and positive width and height when cropping.

        Invalid coordinate bounds raise SourceArchiveError with ``invalid_request``.
        """
        if self.image_rectangle is not None:
            checked_rectangle(self.image_rectangle)

    @classmethod
    def from_cli(
        cls, args: Namespace, *, host_helpers: IntakeHelpers | None = None
    ) -> RenderImageRequest:
        """Build an image request with either CLI-selected helpers or the host's helpers.

        Raise SourceArchiveError with ``scope_denied`` if the caller supplied helper paths
        when host helpers are present.
        """
        helpers = IntakeHelpers(
            reader_python=args.reader_python,
            av1_validator=args.av1_validator,
            svg_renderer=args.svg_renderer,
            svg_font=args.svg_font,
        )
        if host_helpers is not None and helpers != IntakeHelpers():
            raise SourceArchiveError("scope_denied")
        return cls(
            **cli_scope(args),
            source_ref=_request_ref(args.source_uri),
            image_rectangle=tuple(args.image_rectangle)
            if args.image_rectangle is not None
            else None,
            image_view=args.image_view,
            helpers=helpers if host_helpers is None else host_helpers,
        )

    @classmethod
    def from_named(
        cls, config: Path, values: JsonObject, *, host_helpers: IntakeHelpers
    ) -> RenderImageRequest:
        """Bind a validated source URI, crop and view to the host's image helpers.

        A crop requires four integer coordinates. The view defaults to presentation.
        Unsupported fields or invalid values raise SourceArchiveError with ``invalid_request``.
        """
        scope = named_scope(
            config,
            values,
            extra_required=("source_uri",),
            optional=("image_rectangle", "image_view"),
        )
        rectangle = None
        if "image_rectangle" in values:
            coords = values["image_rectangle"]
            if not isinstance(coords, list):
                raise SourceArchiveError("invalid_request")
            rectangle = checked_rectangle(coords)
        view = values.get("image_view", "presentation")
        if not isinstance(view, str) or view not in ("presentation", "reconstruction"):
            raise SourceArchiveError("invalid_request")
        return cls(
            **scope,
            source_ref=_request_ref(request_text(values["source_uri"])),
            image_rectangle=rectangle,
            image_view=view,
            helpers=host_helpers,
        )


@dataclass(frozen=True, kw_only=True)
class RenderDocumentRequest(ScopedSourceRequest):
    """A request for one numbered page of a saved Office document."""

    command: ClassVar[Literal["render-document"]] = "render-document"
    source_ref: SourceRef
    document_page: int
    helpers: IntakeHelpers

    @classmethod
    def from_cli(cls, args: Namespace) -> RenderDocumentRequest:
        """Read the page and helper settings from parsed flags.

        A malformed source URI or a page outside 1 to 256 raises ``invalid_request``.
        """
        return cls(
            **cli_scope(args),
            source_ref=_request_ref(args.source_uri),
            document_page=_request_positive(args.document_page, maximum=MAX_DOCUMENT_PAGE),
            helpers=IntakeHelpers(
                reader_python=args.reader_python,
                renderer=args.renderer,
                office_converter=args.office_converter,
                office_work_root=args.office_work_root,
            ),
        )

    @classmethod
    def from_named(cls, config: Path, values: JsonObject) -> RenderDocumentRequest:
        """Read the saved source URI and page number from the caller's named fields.

        A malformed URI or a page other than an integer from 1 to 256 raises
        ``invalid_request``. The host supplies the conversion helpers.
        """
        scope = named_scope(
            config, values, extra_required=("source_uri", "document_page"), optional=()
        )
        return cls(
            **scope,
            source_ref=_request_ref(request_text(values["source_uri"])),
            document_page=_request_positive(values["document_page"], maximum=MAX_DOCUMENT_PAGE),
            helpers=IntakeHelpers(),
        )


@dataclass(frozen=True, kw_only=True)
class OwnerViewRequest(ScopedSourceRequest):
    """A scoped request to display one source in the owner's private viewer."""

    command: ClassVar[Literal["owner-view"]] = "owner-view"
    source_uri: str
    private_viewer: bool
    max_chars: int
    page: int | None
    image: bool
    document_page: int | None
    image_rectangle: tuple[int, int, int, int] | None
    image_view: str
    helpers: IntakeHelpers

    @property
    def source_ref(self) -> SourceRef:
        """Parse the caller's URI after the viewer has checked subscription and owner access."""
        return _request_ref(self.source_uri)

    @classmethod
    def from_cli(cls, args: Namespace) -> OwnerViewRequest:
        """Bind the CLI viewer switch and refuse image-only options outside image mode."""
        if not args.image and (args.image_view is not None or args.image_rectangle is not None):
            raise SourceArchiveError("invalid_request")
        return cls(
            **cli_scope(args),
            source_uri=args.source_uri,
            private_viewer=args.private_viewer,
            max_chars=_request_positive(args.max_chars, maximum=MAX_INSPECT_CHARS),
            page=_request_positive(args.page, maximum=MAX_PDF_PAGES)
            if args.page is not None
            else None,
            image=args.image,
            document_page=_request_positive(args.document_page, maximum=MAX_DOCUMENT_PAGE)
            if args.document_page is not None
            else None,
            image_rectangle=checked_rectangle(args.image_rectangle)
            if args.image_rectangle is not None
            else None,
            image_view=args.image_view or "presentation",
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
        """Select the private viewer. Unknown or inapplicable fields raise ``invalid_request``."""
        scope = named_scope(
            config,
            values,
            extra_required=("source_uri",),
            optional=(
                "max_chars",
                "page",
                "image",
                "document_page",
                "image_rectangle",
                "image_view",
            ),
        )

        image = values.get("image", False)
        view = values.get("image_view", "presentation")
        if (
            not isinstance(image, bool)
            or not isinstance(view, str)
            or view not in ("presentation", "reconstruction")
        ):
            raise SourceArchiveError("invalid_request")
        if not image and ("image_rectangle" in values or "image_view" in values):
            raise SourceArchiveError("invalid_request")
        if int(image) + ("page" in values) + ("document_page" in values) > 1:
            raise SourceArchiveError("invalid_request")
        return cls(
            **scope,
            source_uri=request_text(values["source_uri"]),
            private_viewer=True,
            max_chars=_request_positive(
                values.get("max_chars", DEFAULT_INSPECT_CHARS), maximum=MAX_INSPECT_CHARS
            ),
            page=_request_positive(values["page"], maximum=MAX_PDF_PAGES)
            if "page" in values
            else None,
            document_page=_request_positive(values["document_page"], maximum=MAX_DOCUMENT_PAGE)
            if "document_page" in values
            else None,
            image=image,
            image_view=view,
            image_rectangle=checked_rectangle(values["image_rectangle"])
            if "image_rectangle" in values
            else None,
            helpers=IntakeHelpers(),
        )


SourceReadRequest = LookupRequest | InspectRequest | RenderImageRequest | RenderDocumentRequest
