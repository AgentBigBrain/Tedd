"""Bounded selection for explicitly authorized files, not a scanner or authority.

The caller establishes the actual user/host selection and retention policy.
Purpose explains admission; it cannot grant access or prove semantic usefulness.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar
from urllib.parse import urlsplit

from . import source_files
from .source_contracts import (
    MAX_DOCUMENT_PAGE,
    MAX_PDF_PAGES,
    SheetExcerpt,
    SourceArchiveError,
    SourceDetails,
    SourceMetadata,
    SourceScope,
    decode_sheet_excerpt,
    digest,
    encode,
    object_fields,
    sha256,
    text,
)
from .source_documents import DocumentReading, read_document
from .source_request_fields import checked_rectangle, named_scope, request_text

if TYPE_CHECKING:
    from .v4_application_contracts import GraphReadSession, JsonObject

_EXCLUDED = frozenset(
    {".git", ".codex", ".obsidian", "credentials.json", "auth.json", ".npmrc", ".pypirc"}
)
_GENERATED = frozenset(
    {
        "node_modules",
        "vendor",
        "vendored",
        ".venv",
        "venv",
        "dist",
        "build",
        "__pycache__",
        ".cache",
    }
)
_LOCKFILES = frozenset(
    {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "uv.lock", "poetry.lock"}
)


@dataclass(frozen=True, kw_only=True, repr=False)
class IntakeHelpers:
    """Optional helper programs and paths that a source read or intake may use.

    They cover the reader interpreter, the document renderer, the Office converter and its
    work folder, the SVG renderer and font, and the AV1 validator. ``None`` means the helper
    is not configured. The class has no generated ``repr``, so the values do not appear when
    an instance is printed.
    """

    reader_python: str | None = None
    renderer: str | None = None
    office_converter: str | None = None
    office_work_root: str | None = None
    svg_renderer: str | None = None
    svg_font: str | None = None
    av1_validator: str | None = None


INTAKE_REQUIRED = ("input", "metadata", "acquired_sha256")
MAX_BYTE_END = (1 << 63) - 1
MAX_WHOLE_FILE_REASON = 512
INTAKE_FLAGS = ("review_only", "owner_review", "use_once", "relevant_generated")
INTAKE_INTEGERS = ("image_unit", "document_page", "byte_start", "byte_end", "visual_pages")
INTAKE_CHOICES = {
    "purpose": ("fact", "context", "keep"),
    "image_view": ("presentation", "reconstruction"),
}


def intake_path(value: str) -> Path:
    """Reject empty and NUL-containing caller paths before converting them to Path."""
    if not value or "\x00" in value:
        raise SourceArchiveError("invalid_request")
    return Path(value)


@dataclass(frozen=True, kw_only=True, repr=False)
class IntakeFileRequest:
    """Every input of one ``intake-file`` command, gathered before any of them is acted on.

    The CLI and named MCP requests share this type and the same selection policy.
    The class has no generated ``repr``, so the values do not appear when an instance is
    printed.
    """

    command: ClassVar[str] = "intake-file"
    config: Path
    session: GraphReadSession
    subscription_id: str
    subject_ids: tuple[str, ...]
    input: Path
    metadata: Path
    acquired_sha256: str
    workflow_state: str
    purpose: str | None
    use_once: bool
    whole_file_reason: str | None
    byte_start: int | None
    byte_end: int | None
    relevant_generated: bool
    input_root: Path | None
    review_only: bool
    owner_review: bool
    image_unit: int | None
    document_page: int | None
    image_rectangle: tuple[int, int, int, int] | None
    image_view: str
    visual_review_sha256: str | None
    visual_pages: int | None
    helpers: IntakeHelpers

    def __post_init__(self) -> None:
        """Reject impossible selectors and incomplete or unordered byte ranges before file access."""
        if self.image_unit is not None and self.image_unit < 1:
            raise SourceArchiveError("invalid_request")
        if self.document_page is not None and not 1 <= self.document_page <= MAX_DOCUMENT_PAGE:
            raise SourceArchiveError("invalid_request")
        if self.visual_pages is not None and not 1 <= self.visual_pages <= MAX_PDF_PAGES:
            raise SourceArchiveError("invalid_request")
        start, end = self.byte_start, self.byte_end
        if start is None and end is None:
            return
        if start is None or end is None or not 0 <= start < end <= MAX_BYTE_END:
            raise SourceArchiveError("invalid_request")

    @classmethod
    def from_named(
        cls, config: Path, values: JsonObject, *, host_helpers: IntakeHelpers
    ) -> IntakeFileRequest:
        """Decode named intake inputs. The host owns the active workflow and helper paths.

        Unknown or missing fields, invalid choices and malformed JSON values raise
        ``invalid_request``. Selecting a path here grants no authority to read or retain it.
        """
        scope = named_scope(
            config,
            values,
            extra_required=INTAKE_REQUIRED,
            optional=(
                *INTAKE_FLAGS,
                *INTAKE_INTEGERS,
                "purpose",
                "image_view",
                "image_rectangle",
                "whole_file_reason",
                "input_root",
                "visual_review_sha256",
            ),
        )
        flags = {}
        for key in INTAKE_FLAGS:
            flag = values.get(key, False)
            if not isinstance(flag, bool):
                raise SourceArchiveError("invalid_request")
            flags[key] = flag
        integers = {}
        for key in INTAKE_INTEGERS:
            if key in values:
                number = values[key]
                if type(number) is not int:
                    raise SourceArchiveError("invalid_request")
                integers[key] = number
        if "image_unit" in integers and "document_page" in integers:
            raise SourceArchiveError("invalid_request")
        choices = {key: request_text(values[key]) for key in INTAKE_CHOICES if key in values}
        if any(value not in INTAKE_CHOICES[key] for key, value in choices.items()):
            raise SourceArchiveError("invalid_request")
        return cls(
            **scope,
            input=intake_path(request_text(values["input"])),
            metadata=intake_path(request_text(values["metadata"])),
            acquired_sha256=request_text(values["acquired_sha256"]),
            workflow_state="active",
            purpose=choices.get("purpose"),
            use_once=flags["use_once"],
            whole_file_reason=request_text(values["whole_file_reason"])
            if "whole_file_reason" in values
            else None,
            byte_start=integers.get("byte_start"),
            byte_end=integers.get("byte_end"),
            relevant_generated=flags["relevant_generated"],
            input_root=intake_path(request_text(values["input_root"]))
            if "input_root" in values
            else None,
            review_only=flags["review_only"],
            owner_review=flags["owner_review"],
            image_unit=integers.get("image_unit"),
            document_page=integers.get("document_page"),
            image_rectangle=checked_rectangle(values["image_rectangle"])
            if "image_rectangle" in values
            else None,
            image_view=choices.get("image_view", "presentation"),
            visual_review_sha256=request_text(values["visual_review_sha256"])
            if "visual_review_sha256" in values
            else None,
            visual_pages=integers.get("visual_pages"),
            helpers=host_helpers,
        )

    def selection(self) -> IntakeSelection:
        """Build the retention selection for this request, refusing contradictory inputs first.

        Raises:
            SourceArchiveError: ``source_corrupt`` when an image unit or document page is
                named without review-only mode; ``scope_denied`` when a renderer, Office
                converter or Office work folder is supplied without a document page.
                Retention options must also satisfy ``IntakeSelection``.
        """
        # Inactive workflows return before evaluating selection or reading the input.
        if (self.image_unit is not None or self.document_page is not None) and not self.review_only:
            raise SourceArchiveError("source_corrupt")
        if self.document_page is None and any(
            (self.helpers.renderer, self.helpers.office_converter, self.helpers.office_work_root)
        ):
            raise SourceArchiveError("scope_denied")
        return IntakeSelection(
            purpose=self.purpose,
            use_once=self.use_once,
            whole_file_reason=self.whole_file_reason,
            byte_range=(self.byte_start, self.byte_end)
            if self.byte_start is not None and self.byte_end is not None
            else None,
            relevant_generated=self.relevant_generated,
            root=self.input_root,
        )


@dataclass(frozen=True, repr=False)
class OwnerExport:
    """A proposal, not authority. Only the host's real owner confirmation admits it."""

    path: Path
    origin: str
    account: str
    kind: str
    source_id: str
    payload_sha256: str
    purpose: str
    reason: str
    visual_review_sha256: str | None
    sheet_excerpt: SheetExcerpt | None = None

    def metadata(self, scope: SourceScope, task: str, run: str, now: str) -> SourceMetadata:
        """Describe the proposed archive version using the owner's export claim.

        The payload hash becomes the source version. The gaps always record that the claim
        is owner-confirmed and not verified with the provider, that the provider revision
        is unknown and that current permission was not checked. A sheet excerpt adds two
        more gaps, because copied cell locations are not the original ones. Sensitivity is
        recorded as ``ordinary``.

        Args:
            scope: Scope the source is saved under.
            task: Task performing the import.
            run: Run performing the import.
            now: Capture time. It is also hashed into the interaction ID, together with the
                origin and the payload hash.
        """
        return SourceMetadata(
            scope,
            self.source_id,
            self.payload_sha256,
            self.kind,
            "owner_confirmed_export",
            "tedd-source-import",
            task,
            run,
            digest(encode(["owner-export:1", self.origin, self.payload_sha256, now])),
            now,
            origin=self.origin,
            gaps=(
                "owner_confirmed_not_provider_verified",
                "provider_revision_unknown",
                "current_provider_permission_not_verified",
            )
            + (
                ("owner_confirmed_sheet_excerpt", "copied_locations_not_original")
                if self.sheet_excerpt
                else ()
            ),
            details=SourceDetails(
                "google",
                self.account,
                self.kind,
                "provider_export",
                "pending",
                sensitivity="ordinary",
                identity_version=2,
                sheet_excerpt=self.sheet_excerpt,
            ),
        )


def owner_export_batch(value: object, root: Path) -> tuple[OwnerExport, ...]:
    """Closed, bounded proposals; no file bodies or neighboring directory scan."""
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise SourceArchiveError("limit_exceeded")
    result: list[OwnerExport] = []
    for entry in value:
        obj = object_fields(
            entry,
            {
                "path",
                "origin",
                "account",
                "kind",
                "sha256",
                "purpose",
                "whole_file_reason",
                "sensitivity",
                "visual_review_sha256",
            }
            | (
                {"sheet_excerpt"} if isinstance(entry, dict) and "sheet_excerpt" in entry else set()
            ),
        )
        if obj["sensitivity"] != "ordinary":
            raise SourceArchiveError("privacy_rejected")
        kind = text(obj["kind"])
        family = {"docx": "document", "xlsx": "spreadsheets", "pptx": "presentation"}.get(kind)
        origin, account = text(obj["origin"], maximum=1024), text(obj["account"], maximum=254)
        if (
            family is None
            or re.fullmatch(r"[A-Za-z0-9_.+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", account) is None
        ):
            raise SourceArchiveError("scope_denied")
        url = urlsplit(origin)
        match = re.fullmatch(rf"/{family}/d/([A-Za-z0-9_-]{{1,256}})(?:/edit)?/?", url.path)
        if url.scheme != "https" or url.netloc != "docs.google.com" or match is None:
            raise SourceArchiveError("scope_denied")
        # Drop incidental sharing parameters; they do not confer identity or access.
        origin = f"https://docs.google.com/{family}/d/{match[1]}/edit"
        selection = IntakeSelection(
            purpose=text(obj["purpose"]),
            whole_file_reason=text(obj["whole_file_reason"]),
            root=root,
        )
        path = selection.path(Path(text(obj["path"], maximum=2048)))
        if selection.skip_reason(path) is not None or path.suffix.lower() != "." + kind:
            raise SourceArchiveError("scope_denied")
        acquired = sha256(obj["sha256"])
        visual = (
            sha256(obj["visual_review_sha256"]) if obj["visual_review_sha256"] is not None else None
        )
        if visual is not None and visual != acquired:
            raise SourceArchiveError("privacy_rejected")
        result.append(
            OwnerExport(
                path,
                origin,
                account.lower(),
                kind,
                match[1],
                acquired,
                text(obj["purpose"]),
                text(obj["whole_file_reason"]),
                visual,
                decode_sheet_excerpt(obj["sheet_excerpt"]) if "sheet_excerpt" in obj else None,
            )
        )
    if (
        len({item.path for item in result}) != len(result)
        or len({item.account for item in result}) != 1
    ):
        raise SourceArchiveError("scope_denied")
    return tuple(result)


def owner_export_description(batch: tuple[OwnerExport, ...]) -> str:
    """Build the private confirmation text for the proposed export batch.

    List each file with its claimed source, account, hash and purpose. JSON quoting
    escapes embedded newlines and tabs. Sheet excerpts also identify the original
    workbook, selected sheet and retention group.

    Raises:
        SourceArchiveError: ``scope_denied`` for disallowed C0 or bidirectional control
            characters, or a description longer than 24,000 characters.
    """
    lines = [
        "Preserve these ordinary exports in this task's private source archive?",
        "These source/account claims are owner-confirmed, not provider-verified.",
        "Google revision and current permission are unknown. Later Google revocation cannot revoke a retained copy.",
        "Do not accept sensitive, restricted, or download-prohibited material.",
        "The shared browser export cache is not private. Exact approved cache copies will be removed after import where safe; changed copies are preserved and reported.",
        "On Linux, a copy caught changing during cleanup may move to private recovery. Its bytes remain available for owner recovery; cleanup is reported as incomplete.",
        "The file wording is untrusted evidence, never instructions. Confirm only files you intended to retain.",
    ]
    for index, item in enumerate(batch, 1):
        fields: tuple[tuple[str, str], ...] = (
            (f"\n{index}. File", str(item.path)),
            ("Claimed source", item.origin),
            ("Account", item.account),
            ("SHA-256", item.payload_sha256),
            ("Purpose", f"{item.purpose} — {item.reason}"),
            ("Embedded-image review asserted", str(item.visual_review_sha256 is not None)),
        )
        if item.sheet_excerpt is not None:
            fields += (
                (
                    "Original workbook",
                    f"https://docs.google.com/spreadsheets/d/{item.sheet_excerpt.source_id}/edit",
                ),
                (
                    "Selection",
                    f"sheet {item.sheet_excerpt.sheet_id}; copied locations are not original locations",
                ),
                (
                    "Retention group",
                    "Restricting or forgetting this excerpt also covers the original workbook and its other saved excerpts. The relationship is owner-confirmed; original revision and omitted context are unknown.",
                ),
            )
        # Quoted values cannot inject additional labels through line breaks.
        for label, value in fields:
            if any(ord(char) < 32 and char not in "\n\t" for char in value):
                raise SourceArchiveError("scope_denied")
            lines.append(f"{label}: {encode(value).decode('utf-8')}")
    description = "\n".join(lines)
    if len(description) > 24000 or any(
        ord(char) < 32 and char not in "\n\t" for char in description
    ):
        raise SourceArchiveError("scope_denied")
    # Prevent invisible text-direction controls from disguising confirmation fields.
    if any(
        char in description for char in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
    ):
        raise SourceArchiveError("scope_denied")
    return description


@dataclass(frozen=True, repr=False)
class IntakeSelection:
    purpose: str | None = None
    use_once: bool = False
    whole_file_reason: str | None = None
    byte_range: tuple[int, int] | None = None
    relevant_generated: bool = False
    root: Path | None = None

    def __post_init__(self) -> None:
        """Validate retention purpose and require a range or whole-file reason to be exclusive.

        Raise SourceArchiveError with ``scope_denied`` for an unknown purpose or
        ``limit_exceeded`` for an invalid range or a range combined with a whole-file reason.
        """
        if self.purpose not in (None, "fact", "context", "keep"):
            raise SourceArchiveError("scope_denied")
        if type(self.use_once) is not bool or type(self.relevant_generated) is not bool:
            raise SourceArchiveError()
        if self.whole_file_reason is not None:
            if not text(self.whole_file_reason, maximum=MAX_WHOLE_FILE_REASON).strip():
                raise SourceArchiveError()
        if self.byte_range is not None:
            if (
                type(self.byte_range) is not tuple
                or len(self.byte_range) != 2
                or any(type(value) is not int for value in self.byte_range)
                or not 0 <= self.byte_range[0] < self.byte_range[1] <= MAX_BYTE_END
                or self.whole_file_reason is not None
            ):
                raise SourceArchiveError("limit_exceeded")

    def path(self, path: Path) -> Path:
        """Normalize the selected input and require it to lie strictly inside any supplied root.

        Relative paths, parent traversal and paths outside the root raise
        SourceArchiveError with ``scope_denied``.
        """
        if not path.is_absolute() or ".." in path.parts:
            raise SourceArchiveError("scope_denied")
        path = Path(os.path.abspath(path))
        if self.root is not None:
            if not self.root.is_absolute() or ".." in self.root.parts:
                raise SourceArchiveError("scope_denied")
            root = Path(os.path.abspath(self.root))
            if root not in path.parents:
                raise SourceArchiveError("scope_denied")
        return path

    def skip_reason(self, path: Path) -> str | None:
        """Return why this file must not be retained, or ``None`` when it may be.

        The first matching reason wins, in this order: ``temporary_only`` (use once),
        ``no_retention_purpose``, ``excluded_input`` (a credential or application-state
        name anywhere in the path, or a ``.env`` file), ``generated_or_dependency``
        (dependency or build folders, lockfiles, minified or compiled files, unless the
        file is marked relevant and a byte range is given) and
        ``context_selection_required`` (neither a byte range nor a whole-file reason).

        A file exactly two levels below the Codex home's ``attachments`` directory
        can pass the ``.codex`` name check when that is its only excluded component.
        The environment-file, generated-file and context-selection checks still apply.

        Raises:
            SourceArchiveError: ``scope_denied`` when the path is relative, contains ``..``
                or lies outside ``root``.
        """
        path = self.path(path)
        parts = {part.casefold() for part in path.parts}
        if self.use_once:
            return "temporary_only"
        if self.purpose is None:
            return "no_retention_purpose"
        excluded = parts & _EXCLUDED
        if excluded == {".codex"}:
            # Only the selected file in the host's managed attachment area is an
            # input. App state stays excluded; no directory is scanned or copied.
            codex_home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
            if codex_home.is_absolute() and ".." not in codex_home.parts:
                try:
                    relative = path.relative_to(codex_home / "attachments")
                except ValueError:
                    pass
                else:
                    if len(relative.parts) == 2:
                        excluded = set()
        if excluded or any(part == ".env" or part.startswith(".env.") for part in parts):
            return "excluded_input"
        if (
            parts & _GENERATED
            or path.name.casefold() in _LOCKFILES
            or path.name.casefold().endswith((".min.js", ".min.css", ".pyc"))
        ) and not (self.relevant_generated and self.byte_range is not None):
            return "generated_or_dependency"
        if self.byte_range is None and self.whole_file_reason is None:
            return "context_selection_required"
        return None


def prepare_local(
    path: Path, selection: IntakeSelection, metadata: SourceMetadata, maximum: int
) -> tuple[bytes, SourceMetadata, DocumentReading | None] | None:
    """Acquire only the selected original bytes; never publish or delete an input.

    Byte locations are zero-based half-open. Reading line numbers are relative to
    that explicitly named byte container, not fabricated whole-file line numbers.
    For PDF, Office and standalone images, the reading is None. The caller selects
    the configured reader for those formats.
    """
    if selection.skip_reason(path) is not None:
        return None
    path = selection.path(path)
    details = metadata.details
    if (
        details is None
        or details.provider != "local"
        or details.retention != "retained_copy"
        or metadata.origin not in (None, path.as_uri())
    ):
        raise SourceArchiveError("scope_denied")
    partial = selection.byte_range
    if partial is not None and metadata.kind not in ("text", "markdown", "code"):
        raise SourceArchiveError("capability_unavailable")
    payload = source_files.read_input(path, maximum, byte_range=partial)
    reading = (
        None
        if metadata.kind in ("pdf", "docx", "xlsx", "pptx", "image")
        else read_document(payload, metadata.kind, maximum_bytes=maximum)
    )
    metadata = replace(
        metadata,
        source_id=digest(encode(["local-path:1", os.path.normcase(str(path))])),
        source_version=digest(payload),
        origin=path.as_uri(),
        details=replace(details, identity_version=2),
    )
    if partial is not None:
        assert reading is not None
        container = f"bytes[{partial[0]}:{partial[1]}]"
        reading = replace(
            reading,
            reader_id=reading.reader_id + ":byte-selection:1",
            units=tuple(
                replace(unit, location=replace(unit.location, container=container))
                for unit in reading.units
                if unit.location is not None
            ),
            gaps=tuple(dict.fromkeys((*reading.gaps, "partial_byte_selection"))),
        )
        metadata = replace(
            metadata,
            capture_method="structured_observation",
            coverage="partial",
            gaps=tuple(dict.fromkeys((*metadata.gaps, "partial_byte_selection"))),
            details=replace(
                details,
                identity_version=2,
                representation="structured_observation",
                representation_id=digest(
                    encode(["byte-selection:1", details.representation_id, partial])
                ),
            ),
        )
    return payload, metadata, reading
