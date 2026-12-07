"""Explicit source operations bound to Codex's actual in-memory turn lifecycle.

The qualified stdio host supplies transport metadata separately from tool input.
Only lifecycle-hook calls (not model tool calls) may begin a turn. No prompts,
messages, event ledger or independent workflow database are stored here.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit
from urllib.request import url2pathname

from .source_bind_memory import BIND_MEMORY_REQUIRED, bind_memory_fields
from .source_contracts import (
    COLLECTION_STATES,
    DEFAULT_INSPECT_CHARS,
    GOOGLE_RESOURCE_ID,
    MAX_DOCUMENT_PAGE,
    MAX_GOOGLE_ID_CHARS,
    MAX_INSPECT_CHARS,
    MAX_PDF_PAGES,
    SourceArchiveError,
    SourceMetadata,
    decoded_png,
    digest,
    encode,
    identifier,
)
from .source_intake import INTAKE_CHOICES, INTAKE_REQUIRED, MAX_BYTE_END, MAX_WHOLE_FILE_REASON
from .source_macos_host import MacOSWorkerUnavailable
from .source_read_requests import OPTIONAL_TEXT
from .source_request_fields import MAX_TEXT, REQUIRED_TEXT
from .source_review import ReviewBook, SourceProgress
from .v4_application_contracts import JsonObject, JsonValue
from .v4_mcp_contracts import (
    METHOD_NOT_FOUND,
    McpProtocolError,
    decode_request_line,
    encode_response,
    result_message,
)
from .v4_mcp_stdio import McpLifecycle


@dataclass(repr=False)
class SourceTurn:
    """In-memory state of one active source turn.

    It holds the Google IDs and local paths the user linked directly, those of them
    excluded from retention, the turn's image review book, and a cancellation flag
    with the lock that serializes publication against it. ``provider_hold`` and
    ``local_delivery_hold`` are set by the host operation that needs them and are
    cleared when the next ordinary tool call starts.
    """

    cancelled: threading.Event = field(default_factory=threading.Event)
    publication: threading.RLock = field(default_factory=threading.RLock)
    google_files: frozenset[str] = frozenset()
    google_folders: frozenset[str] = frozenset()
    local_files: frozenset[str] = frozenset()
    local_folders: frozenset[str] = frozenset()
    local_denials: frozenset[str] = frozenset()
    google_denials: frozenset[str] = frozenset()
    google_denied_folders: frozenset[str] = frozenset()
    reviews: ReviewBook = field(default_factory=ReviewBook)
    # Set only by the active host operation when it uses provider-backed data.
    # Ordinary operations are serialized; the separate control never resets it.
    provider_hold: Callable[[], AbstractContextManager[None]] | None = None
    local_delivery_hold: Callable[[], AbstractContextManager[None]] | None = None

    def authorize_local(self, path: Path) -> bool:
        """Return whether a linked local path may be retained in this turn.

        An excluded path or its descendant returns false. A cancelled turn, invalid path
        or path outside the turn's linked files and folders raises ``SourceArchiveError``
        with ``scope_denied``.
        """
        if not path.is_absolute() or ".." in path.parts or self.cancelled.is_set():
            raise SourceArchiveError("scope_denied")
        path = Path(os.path.abspath(path))
        if not any(Path(selected) == path for selected in self.local_files) and not any(
            Path(root) in path.parents for root in self.local_folders
        ):
            raise SourceArchiveError("scope_denied")
        return not any(
            Path(denied) == path or Path(denied) in path.parents for denied in self.local_denials
        )

    def check_retention(self, metadata: SourceMetadata) -> None:
        """Refuse to retain a source that this turn's exclusions cover or cannot rule out.

        Returns without error when retention is not excluded. A source without details,
        or whose provider is neither ``google`` nor ``local``, is checked for
        cancellation only.

        Raises:
            SourceArchiveError: ``scope_denied`` when the turn is cancelled; for a Google
                source, when its ID or its sheet excerpt's source ID is excluded or any
                Google folder is excluded in this turn; for a local source while local
                exclusions exist, when its origin is not a ``file`` URI without query
                or fragment that maps back to the same absolute path, or when that path
                is an excluded path or lies under one.
        """
        if self.cancelled.is_set():
            raise SourceArchiveError("scope_denied")
        if metadata.details is not None and metadata.details.provider == "google":
            # A saved version cannot establish current or earlier folder ancestry.
            # Folder exclusions therefore refuse Google retention in this task;
            # no extra provider lookup is made to try to weaken that exclusion.
            excerpt = metadata.details.sheet_excerpt
            if (
                metadata.source_id in self.google_denials
                or (excerpt is not None and excerpt.source_id in self.google_denials)
                or self.google_denied_folders
            ):
                raise SourceArchiveError("scope_denied")
            return
        if (
            not self.local_denials
            or metadata.details is None
            or metadata.details.provider != "local"
        ):
            return
        # Old manifests may lack a mapped origin. With an active negative control
        # we cannot establish that such a source is unrelated, so refuse binding.
        origin = urlsplit(metadata.origin or "")
        if origin.scheme != "file" or origin.query or origin.fragment:
            raise SourceArchiveError("scope_denied")
        raw_path = f"//{origin.netloc}{origin.path}" if origin.netloc else origin.path
        path = Path(url2pathname(raw_path))
        if not path.is_absolute() or path.as_uri() != metadata.origin:
            raise SourceArchiveError("scope_denied")
        if any(
            Path(denied) == path or Path(denied) in path.parents for denied in self.local_denials
        ):
            raise SourceArchiveError("scope_denied")

    @contextmanager
    def hold(self) -> Iterator[None]:
        """Serialize cancellation against the existing short publication section."""
        with self.publication:
            if self.cancelled.is_set():
                raise SourceArchiveError("scope_denied")
            yield

    def cancel(self) -> None:
        """Signal cancellation and wait for the publication reservation before retiring reviews."""
        self.cancelled.set()
        # A publication already holding the reservation finishes before this
        # acknowledgement; no later operation may enter it. Network I/O is never
        # performed in this reservation.
        with self.publication:
            self.reviews.close()

    @contextmanager
    def delivery(self) -> Iterator[None]:
        """Credential generation first, then short turn/publication reservation."""
        with self.provider_hold() if self.provider_hold is not None else nullcontext():
            with self.hold():
                yield


def _prompt_parts(prompt: str) -> tuple[str, tuple[str, ...]]:
    """Separate direct user prose and attachment paths; neither is source content."""
    lines = []
    attachments: list[str] = []
    file_list = False
    fence = ""
    for line in prompt.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if (
                marker
                and marker[1][0] == fence[0]
                and len(marker[1]) >= len(fence)
                and not marker[2].strip()
            ):
                fence = ""
            continue
        if marker:
            fence = marker[1]
        elif not line.lstrip().startswith(">") and not line.startswith(("    ", "\t")):
            if line in ("# Files mentioned by the user:", "# Files pasted by the user:"):
                file_list = True
                continue
            if file_list and not line.strip():
                continue
            if (
                file_list
                and line.startswith("## ")
                and line
                not in (
                    "## My request:",
                    "## My request for Codex:",
                )
            ):
                # Labels can contain quoted paths or URLs. Only the actual path
                # after the label is a selection; never mine the label for grants.
                if len(line) > 8192:
                    raise SourceArchiveError("limit_exceeded")
                paths = []
                for delimiter in re.finditer(": ", line):
                    candidate = line[delimiter.end() :].strip()
                    if len(candidate) <= 4096 and Path(candidate).is_absolute():
                        paths.append(candidate)
                if len(paths) == 1:
                    attachments.append(paths[0])
                continue
            file_list = False
            lines.append(line)
    return "\n".join(lines), tuple(attachments)


def _direct_prompt(prompt: str, *, keep_inline: bool = False) -> str:
    """Exclude source/code quotations and attachment labels, not classify intent."""
    direct, _ = _prompt_parts(prompt)
    return (
        direct
        if keep_inline
        else re.sub(r"(?<!`)(`+)(?!`)(.*?)(?<!`)\1(?!`)", "", direct, flags=re.DOTALL)
    )


def _local_paths(prompt: str) -> tuple[frozenset[str], frozenset[str]]:
    """Direct quoted paths or a standalone path line, not paths in source blocks.

    This identifies the supplied object, not natural-language retention intent.
    It neither opens file bodies nor resolves links. Retention still needs the
    configured scope policy and an explicit intake purpose; use-once wins.
    """
    direct, attachments = _prompt_parts(prompt)
    quoted = re.findall(r'(?<!`)`([^`\r\n]+)`(?!`)|"([^"\r\n]+)"', direct)
    candidates = [
        *((next(value for value in pair if value), False) for pair in quoted),
        *((line, False) for line in direct.splitlines()),
        *((path, True) for path in attachments),
    ]
    files: set[str] = set()
    folders: set[str] = set()
    for candidate, attachment in candidates:
        raw = candidate.strip()
        if len(raw) > 4096 or "\x00" in raw:
            continue
        path = Path(raw)
        if not path.is_absolute() or ".." in path.parts or path in (Path(path.anchor), Path.home()):
            continue
        normalized = str(Path(os.path.abspath(path)))
        if path.is_dir():
            if attachment:
                continue  # A file attachment can never enroll a folder's contents.
            folders.add(normalized)
        else:
            files.add(normalized)
        if len(files) + len(folders) > 256:
            raise SourceArchiveError("limit_exceeded")
    return frozenset(files), frozenset(folders)


class CodexSourceLifecycle:
    def __init__(self) -> None:
        self._active: dict[tuple[str, str], SourceTurn] = {}
        self._retired: set[tuple[str, str]] = set()
        self._lock = threading.RLock()
        self._closed = False
        self._links: dict[str, tuple[frozenset[str], frozenset[str]]] = {}
        self._local_links: dict[str, tuple[frozenset[str], frozenset[str]]] = {}
        self._local_denials: dict[str, frozenset[str]] = {}
        self._google_denials: dict[str, tuple[frozenset[str], frozenset[str]]] = {}

    def link_sources(self, arguments: Mapping[str, object], metadata: Mapping[str, object]) -> None:
        """Record the prompt hook's linked resources and retention exclusions for this thread."""
        if set(arguments) != {"session_id", "turn_id", "prompt"}:
            raise SourceArchiveError("scope_denied")
        binding = {key: arguments[key] for key in ("session_id", "turn_id")}
        key = self._hook(binding, metadata)
        prompt = arguments["prompt"]
        if not isinstance(prompt, str) or len(prompt) > 131072:
            raise SourceArchiveError("limit_exceeded")
        # Do not treat quoted source blocks as user resource selection. Prompts
        # are reduced to resource IDs, local paths and exclusions before storage.
        direct = _direct_prompt(prompt)
        local_files, local_folders = _local_paths(prompt)
        # Recognize explicit negative controls, never infer permission from prose.
        # Conservative turn-wide refusal also covers a bare "do not retain that".
        # Source/code quotations have already been removed. Ambiguous usefulness
        # remains the caller's job; a positive purpose cannot clear these denials.
        deny_retention = (
            re.search(
                r"\b(?:do not|don['\u2019]t|never)\s+(?:save|retain|remember|archive|store)\b|"
                r"\b(?:use[ -]once|temporary[ -]only)\b|\buse\b[^\n]{0,4096}\bonce\b",
                _direct_prompt(prompt, keep_inline=True),
                re.IGNORECASE,
            )
            is not None
        )
        files: set[str] = set()
        folders: set[str] = set()
        for raw in re.findall(r"https://[^\s<>\"'`]+", direct):
            try:
                url = urlsplit(raw.rstrip(".,;:!?)]}"))
            except ValueError:
                continue
            if url.netloc == "drive.google.com":
                match = re.fullmatch(
                    r"/drive/(?:u/[0-9]+/)?folders/([A-Za-z0-9_-]{1,256})/?", url.path
                )
                if match:
                    folders.add(match[1])
                else:
                    match = re.fullmatch(r"/file/d/([A-Za-z0-9_-]{1,256})(?:/[^/]*)?", url.path)
                    if match:
                        files.add(match[1])
            elif url.netloc == "docs.google.com":
                match = re.fullmatch(
                    r"/(?:document|spreadsheets|presentation)/d/([A-Za-z0-9_-]{1,256})(?:/[^/]*)?",
                    url.path,
                )
                if match:
                    files.add(match[1])
        self.begin(binding, metadata)
        with self._lock:
            previous_files, previous_folders = self._links.get(key[0], (frozenset(), frozenset()))
            combined = (previous_files | files, previous_folders | folders)
            previous_local = self._local_links.get(key[0], (frozenset(), frozenset()))
            combined_local = (previous_local[0] | local_files, previous_local[1] | local_folders)
            if sum(map(len, (*combined, *combined_local))) > 256 or (
                key[0] not in self._links and len(self._links) >= 1024
            ):
                raise SourceArchiveError("limit_exceeded")
            turn = self._active.get(key)
            if turn is None or turn.cancelled.is_set():
                raise SourceArchiveError("scope_denied")
            self._links[key[0]] = combined
            self._local_links[key[0]] = combined_local
            denials = self._local_denials.get(key[0], frozenset())
            if deny_retention:
                denials |= combined_local[0] | combined_local[1]
            self._local_denials[key[0]] = denials
            google_denials = self._google_denials.get(key[0], (frozenset(), frozenset()))
            if deny_retention:
                google_denials = (google_denials[0] | combined[0], google_denials[1] | combined[1])
            self._google_denials[key[0]] = google_denials
            turn.google_files, turn.google_folders = combined
            turn.local_files, turn.local_folders = combined_local
            turn.local_denials = denials
            turn.google_denials, turn.google_denied_folders = google_denials

    @staticmethod
    def _hook(arguments: Mapping[str, object], metadata: Mapping[str, object]) -> tuple[str, str]:
        """Validate a lifecycle hook's identity separately from ordinary tool call metadata.

        Raise SourceArchiveError with ``scope_denied`` for an unexpected argument set,
        call metadata or a thread ID different from the supplied session.
        """
        if (
            set(arguments) != {"session_id", "turn_id"}
            or "callId" in metadata
            or "x-codex-turn-metadata" in metadata
        ):
            raise SourceArchiveError("scope_denied")
        thread = identifier(arguments["session_id"])
        turn = identifier(arguments["turn_id"])
        if metadata.get("threadId") != thread:
            raise SourceArchiveError("scope_denied")
        return thread, turn

    def begin(self, arguments: Mapping[str, object], metadata: Mapping[str, object]) -> None:
        """Activate the verified turn and retire other active turns for the same thread.

        Raise SourceArchiveError with ``capability_unavailable`` for a closed lifecycle,
        a retired turn, 64 active turns or a retired set of 1,024 entries.
        """
        key = self._hook(arguments, metadata)
        retired: list[SourceTurn] = []
        with self._lock:
            if (
                self._closed
                or key in self._retired
                or len(self._active) >= 64
                or len(self._retired) >= 1024
            ):
                raise SourceArchiveError("capability_unavailable")
            for previous in tuple(self._active):
                if previous[0] == key[0] and previous != key:
                    old = self._active.pop(previous)
                    old.cancelled.set()
                    retired.append(old)
                    self._retired.add(previous)
            self._active.setdefault(key, SourceTurn())
        for old in retired:
            old.cancel()

    def end(self, arguments: Mapping[str, object], metadata: Mapping[str, object]) -> None:
        """Retire the verified turn and cancel any active operation belonging to it.

        Close the lifecycle if the 1,024-entry retired-turn set is already full.
        """
        key = self._hook(arguments, metadata)
        with self._lock:
            active = self._active.pop(key, None)
            full = len(self._retired) >= 1024
            if not full:
                self._retired.add(key)
        if active is not None:
            active.cancel()
        if full:
            self.close()

    def acquire(self, metadata: Mapping[str, object]) -> SourceTurn:
        """Return the active turn matching the call's session, thread and turn metadata.

        Raise SourceArchiveError with ``capability_unavailable`` for a missing metadata
        object or call ID, or ``scope_denied`` for mismatched IDs or an inactive turn.
        """
        context = metadata.get("x-codex-turn-metadata")
        if not isinstance(context, dict) or not isinstance(metadata.get("callId"), str):
            raise SourceArchiveError("capability_unavailable")
        thread = identifier(context.get("thread_id"))
        turn = identifier(context.get("turn_id"))
        if metadata.get("threadId") != thread or context.get("session_id") != thread:
            raise SourceArchiveError("scope_denied")
        with self._lock:
            active = self._active.get((thread, turn))
            if self._closed or active is None or active.cancelled.is_set():
                raise SourceArchiveError("scope_denied")
            return active

    def close(self) -> None:
        """Discard stored links and exclusions, close the lifecycle and cancel all active turns."""
        with self._lock:
            self._closed = True
            active = tuple(self._active.values())
            self._active.clear()
            self._links.clear()
            self._local_links.clear()
            self._local_denials.clear()
            self._google_denials.clear()
        for turn in active:
            turn.cancel()


_COMMANDS = {
    "intake_file": "intake-file",
    "import_exports": "import-exports",
    "list_google": "list-google",
    "capture_google": "capture-google",
    "inspect": "inspect",
    "render_image": "render-image",
    "render_document": "render-document",
    "lookup": "lookup",
    "owner_view": "owner-view",
    "bind_memory": "capture",
    "check_memory": "source-evidence",
}
SOURCE_COMMANDS = frozenset(_COMMANDS.values())
_HOOKS = {"begin_turn", "end_turn", "link_sources"}
_CONTROLS = {"disconnect_google", "reconnect_google"}
_HOOK_SCHEMA: JsonObject = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"session_id": {"type": "string"}, "turn_id": {"type": "string"}},
    "required": ["session_id", "turn_id"],
}
_TEXT: JsonObject = {"type": "string", "maxLength": MAX_TEXT}
_INTAKE_PATH: JsonObject = {**_TEXT, "minLength": 1, "pattern": r"^[^\u0000]+$"}


def _command_schema(fields: JsonObject, required: tuple[str, ...]) -> JsonObject:
    """Advertise mutually exclusive named fields and the compatible flag array."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            **fields,
            "argv": {"type": "array", "maxItems": 64, "items": _TEXT, "deprecated": True},
        },
        "oneOf": [
            {"required": list(required), "not": {"required": ["argv"]}},
            {"required": ["argv"], "maxProperties": 1},
        ],
    }


def _scoped_schema(fields: JsonObject, *, required: tuple[str, ...] = ()) -> JsonObject:
    return _command_schema(
        {
            **{key: _TEXT for key in REQUIRED_TEXT},
            "subscription_id": {
                **_TEXT,
                "description": "The current task's approved subscription.",
            },
            "subject_id": {
                "type": "array",
                "minItems": 1,
                "maxItems": 64,
                "items": _TEXT,
                "description": "The exact entity IDs in the subscription's approved source scope.",
            },
            **fields,
        },
        (*REQUIRED_TEXT, "subject_id", *required),
    )


_SOURCE_URI = {**_TEXT, "description": "The saved source URI with the anchor of the unit to read."}
_IMAGE_VIEW: JsonObject = {
    "type": "string",
    "enum": ["presentation", "reconstruction"],
    "description": "Use presentation for the displayed image, or reconstruction for a supported uncropped container view.",
}
_IMAGE_FIELDS: JsonObject = {
    "image_rectangle": {
        "type": "array",
        "items": {"type": "integer"},
        "minItems": 4,
        "maxItems": 4,
        "description": "Native detail in oriented image coordinates: left, top, right, bottom. Right and bottom are exclusive.",
    },
    "image_view": {**_IMAGE_VIEW, "default": "presentation"},
}
_NAMED_SCHEMAS = {
    "bind_memory": _command_schema(bind_memory_fields(), tuple(BIND_MEMORY_REQUIRED)),
    "capture_google": _scoped_schema(
        {
            "metadata": {
                **_INTAKE_PATH,
                "description": "Path to the private metadata for this Google source and task.",
            },
            "workflow_state": {
                "type": "string",
                "enum": list(COLLECTION_STATES),
                "description": "The current workflow state. The host separately checks turn and retention permissions.",
            },
            "acquired_sha256": {
                "type": "string",
                "pattern": "^[a-f0-9]{64}$",
                "minLength": 64,
                "maxLength": 64,
                "description": "Optional SHA-256 digest of the expected provider bytes.",
            },
        },
        required=("metadata", "workflow_state"),
    ),
    "import_exports": _scoped_schema(
        {"input": {**_INTAKE_PATH, "description": "Path to the private export batch descriptor."}},
        required=("input",),
    ),
    "owner_view": _scoped_schema(
        {
            "source_uri": {
                **_TEXT,
                "description": "Exact archived source URI for the owner's viewer.",
            },
            "max_chars": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_INSPECT_CHARS,
                "default": DEFAULT_INSPECT_CHARS,
                "description": "Character budget for whole encoded source units.",
            },
            "page": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_PDF_PAGES,
                "description": "PDF page; choose only one display mode.",
            },
            "document_page": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_DOCUMENT_PAGE,
                "description": "Office page; choose only one display mode.",
            },
            "image": {
                "type": "boolean",
                "default": False,
                "description": "Display an image in the owner's viewer.",
            },
            **_IMAGE_FIELDS,
            "image_view": {
                **_IMAGE_VIEW,
                "description": "Only with image set to true. Omit for presentation or select reconstruction for a supported uncropped view.",
            },
        },
        required=("source_uri",),
    ),
    "intake_file": _scoped_schema(
        {
            "input": {**_INTAKE_PATH, "description": "Exact local file selected for this turn."},
            "metadata": {
                **_INTAKE_PATH,
                "description": "Path to the private source metadata descriptor.",
            },
            "acquired_sha256": {**_TEXT, "description": "SHA-256 of the selected bytes."},
            "visual_review_sha256": {
                **_TEXT,
                "description": "Original file digest after visual review.",
            },
            "whole_file_reason": {
                "type": "string",
                "minLength": 1,
                "maxLength": MAX_WHOLE_FILE_REASON,
                "description": "Give a nonblank reason for keeping the complete file. Omit when selecting a byte range.",
            },
            "input_root": {
                **_INTAKE_PATH,
                "description": "Optional absolute directory that must contain the selected file.",
            },
            "review_only": {
                "type": "boolean",
                "default": False,
                "description": "Return a review of the selected image or Office file without saving it.",
            },
            "owner_review": {
                "type": "boolean",
                "default": False,
                "description": "Request image review in the private viewer for the owner.",
            },
            "use_once": {
                "type": "boolean",
                "default": False,
                "description": "Treat this file as temporary and skip preservation.",
            },
            "relevant_generated": {
                "type": "boolean",
                "default": False,
                "description": "Allow a relevant byte range from generated or dependency files.",
            },
            "byte_start": {
                "type": "integer",
                "minimum": 0,
                "maximum": MAX_BYTE_END - 1,
                "description": "First byte to keep, counted from zero. Supply byte_end as well.",
            },
            "byte_end": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_BYTE_END,
                "description": "Exclusive end of the selected range. Must be greater than byte_start.",
            },
            "image_unit": {
                "type": "integer",
                "minimum": 1,
                "description": "One-based unit from the review inventory. Use with review_only.",
            },
            "document_page": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_DOCUMENT_PAGE,
                "description": "One-based Office layout page to render with review_only.",
            },
            "visual_pages": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_PDF_PAGES,
                "description": "Number of PDF pages visually reviewed. Must match the reader's page count.",
            },
            "purpose": {
                **_TEXT,
                "enum": list(INTAKE_CHOICES["purpose"]),
                "description": "Why the file is needed: evidence for a fact, task context, or an explicit request to keep it.",
            },
            **_IMAGE_FIELDS,
        },
        required=INTAKE_REQUIRED,
    ),
    "list_google": _scoped_schema(
        {
            "folder_id": {
                "type": "string",
                "minLength": 1,
                "maxLength": MAX_GOOGLE_ID_CHARS,
                "pattern": f"^{GOOGLE_RESOURCE_ID.pattern}$",
                "description": "The ID from the linked Google Drive folder URL, or an in-scope descendant folder ID.",
            },
            "page_token": {
                **_TEXT,
                "default": "",
                "description": "Omit for the first page. For the next page, use the previous reply's next_page.",
            },
        },
        required=("folder_id",),
    ),
    "lookup": _scoped_schema(
        {
            **{key: _TEXT for key in OPTIONAL_TEXT},
            "offset": {
                "type": "integer",
                "default": 0,
                "description": "For the next page, use next_offset from the previous reply.",
            },
            "snapshot_sha256": {
                **_TEXT,
                "description": "For the next page, reuse the previous reply's digest and search arguments.",
            },
        }
    ),
    "render_document": _scoped_schema(
        {
            "source_uri": {
                **_TEXT,
                "description": "The exact saved Office source URI. Use document_page to select the page.",
            },
            "document_page": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_DOCUMENT_PAGE,
                "description": "One-based page number in the rendered Office document.",
            },
        },
        required=("source_uri", "document_page"),
    ),
    "render_image": _scoped_schema(
        {
            "source_uri": _SOURCE_URI,
            **_IMAGE_FIELDS,
        },
        required=("source_uri",),
    ),
    "inspect": _scoped_schema(
        {
            "source_uri": _SOURCE_URI,
            "max_chars": {
                "type": "integer",
                "default": DEFAULT_INSPECT_CHARS,
                "minimum": 1,
                "maximum": MAX_INSPECT_CHARS,
                "description": "Character budget for the inspection reply (1 to 48,000).",
            },
        },
        required=("source_uri",),
    ),
    "check_memory": _scoped_schema(
        {
            "id": {
                **_TEXT,
                "maxLength": 128,
                "description": "The saved memory record ID to check.",
            },
            "revision": {
                "type": "integer",
                "minimum": 1,
                "maximum": (1 << 63) - 1,
                "description": "A specific revision of the memory. Defaults to its current revision.",
            },
            "max_chars": {
                "type": "integer",
                "minimum": 201,
                "maximum": 48_000,
                "default": 12_000,
                "description": "Total character budget for the reply.",
            },
            "max_versions": {
                "type": "integer",
                "minimum": 1,
                "maximum": 5,
                "default": 5,
                "description": "Maximum number of source versions to examine.",
            },
        },
        required=("id",),
    ),
}


def command_arguments(name: str, arguments: JsonObject) -> list[str] | JsonObject:
    """Return a source tool's arguments as named inputs or as an ``argv`` list.

    A tool that has a named-input schema and is called without ``argv`` gets its
    arguments back unchanged; they are not validated here. Every other call must
    consist of ``argv`` alone.

    Raises:
        SourceArchiveError: ``invalid_request`` when ``argv`` is required and the
            arguments hold any other key, or ``argv`` is not a list of at most 64
            strings of at most ``MAX_TEXT`` characters each.
    """
    if name in _NAMED_SCHEMAS and "argv" not in arguments:
        return arguments
    argv = arguments.get("argv")
    if (
        set(arguments) != {"argv"}
        or not isinstance(argv, list)
        or len(argv) > 64
        or any(not isinstance(item, str) or len(item) > MAX_TEXT for item in argv)
    ):
        raise SourceArchiveError("invalid_request")
    return cast(list[str], argv)


_LINK_SCHEMA: JsonObject = {
    **_HOOK_SCHEMA,
    "properties": {
        "session_id": {"type": "string"},
        "turn_id": {"type": "string"},
        "prompt": {"type": "string", "maxLength": 131072},
    },
    "required": ["session_id", "turn_id", "prompt"],
}
_IMAGE_SELECTOR_DESCRIPTION = (
    " For image detail, --image-rectangle takes four separate argv strings: left top right bottom. "
    'Example: ["--image-rectangle", "10", "20", "110", "220"]. '
    "Use zero-based, orientation-corrected full-resolution coordinates, not resized overview "
    "coordinates or x/y/width/height; right and bottom are exclusive. Each crop side must be "
    "at most 2048 pixels. An overview does not establish readable inspection of small text."
)
_COMMAND_DESCRIPTIONS = {
    "capture_google": "Capture a linked Google source using named fields or the existing flags in argv alone. "
    "The host checks permission and obtains the provider bytes.",
    "owner_view": "Display an exact saved source in the owner's private viewer. Use named fields "
    "or pass argv alone with --private-viewer. Set image to true to use image_rectangle "
    "(left, top, right, bottom) or image_view. The reply is a receipt. Content goes to the viewer.",
    "intake_file": "Review or preserve a local file selected for this turn. Use named inputs "
    "or the older argv array alone. For named image detail, pass image_rectangle as four integers.",
    "render_document": "Render one page of a saved Office document. Pass its source URI, "
    "page number and task scope as named inputs, or use the older argv array alone.",
    "render_image": "Render the saved standalone or embedded image at the exact unit anchor. "
    "For detail on a supported standalone image, pass [left, top, right, bottom] as four integers "
    "in image_rectangle. Omit it for an overview. The older argv form is also supported.",
    "list_google": "List one page of metadata from a linked Google Drive folder or its descendant. "
    "Folder listing requires a reusable drive.readonly connection and may open browser consent. "
    "Selected-file drive.file access covers individual files only. Use named inputs or argv alone.",
    "lookup": "Search saved source metadata in the authorized scope. Use the named inputs. "
    "Older callers may send the CLI flags in argv alone. Claude Code checks local permissions. "
    "In Codex, checking a linked Google resource can require consent for a reusable connection.",
    "inspect": "Read the exact saved source in the authorized scope. Use named inputs or the older argv array.",
    "check_memory": "Check a saved memory against its cited source evidence. Use named inputs or "
    "pass the graph source-evidence flags in argv alone.",
    "bind_memory": "Bind a saved source to graph memory using the graph capture command in "
    "review_safe mode. Send named fields or its capture flags in argv alone. Review a dry run "
    "before applying the same packet and scope. The host supplies the configuration.",
    "import_exports": "Import copies from the configured export folder after private owner "
    "confirmation. Send the batch path and task scope as named fields or pass the flags in argv alone. "
    "Cleanup attempts to remove each verified copy even if a later import fails.",
}
TOOLS: tuple[JsonObject, ...] = tuple(
    {
        "name": name,
        "description": (
            "Codex lifecycle hook only; model calls cannot grant or revoke authority."
            if name in _HOOKS
            else _COMMAND_DESCRIPTIONS.get(
                name,
                "Explicit scoped source operation. argv contains this tedd_sources subcommand's "
                "flags, never --config or a command name.",
            )
        )
        + (
            " Google access may open browser consent: the host discloses either selected-file "
            "drive.file access or an explicitly configured reusable drive.readonly connection. "
            "Folder access requires a direct user link."
            if name in _COMMANDS
            and name
            not in {
                "lookup",
                "list_google",
                "intake_file",
                "import_exports",
            }
            else ""
        )
        + (
            _IMAGE_SELECTOR_DESCRIPTION
            if name in {"intake_file", "render_image", "owner_view"}
            else ""
        )
        + (
            " For standalone images, set review_only to true and image_unit to the unit's one-based "
            "position. Inspect the returned image, then call acknowledge_review with its exact review_id. Review each "
            "unit's full presentation and each available reconstruction before preservation. "
            "Request and acknowledge detail before relying on small wording. Saving the original "
            "requires a separately authorized intake with review_only omitted. owner_review uses "
            "the private human viewer; model acknowledgment cannot confirm owner-only review."
            if name == "intake_file"
            else ""
        ),
        "inputSchema": _LINK_SCHEMA
        if name == "link_sources"
        else _HOOK_SCHEMA
        if name in _HOOKS
        else _NAMED_SCHEMAS[name],
    }
    for name in ("begin_turn", "end_turn", "link_sources", *_COMMANDS)
)
TOOLS += (
    {
        "name": "acknowledge_review",
        "description": "Acknowledge the exact image rendering you reviewed in this turn. "
        "An overview does not establish readable inspection of small text. "
        "This never confirms owner-only viewing or grants retention permission.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {"review_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"}},
            "required": ["review_id"],
        },
    },
)
TOOLS += tuple(
    {
        "name": name,
        "description": "Request the host's separate Google disconnect or recovery confirmation. "
        "Model arguments cannot approve the action or choose credentials. "
        "Disconnection remains available while a source operation is running. "
        "Recovery never silently opens consent or declares old revocation resolved.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    }
    for name in sorted(_CONTROLS)
)


class SourceMcpServer(McpLifecycle):
    """Source MCP endpoint with separate worker slots for source calls and Google controls.

    Lifecycle hooks run inline even while both slots are occupied.
    """

    def __init__(
        self,
        operation: Callable[[str, list[str] | JsonObject, SourceTurn], JsonObject],
        *,
        control: Callable[[str, str, SourceTurn], JsonObject] | None = None,
    ) -> None:
        super().__init__(
            name="tedd-sources",
            tools=TOOLS,
            instructions="Explicit source access only. Never use retrieval exposure "
            "as capture permission. Human-only viewing returns no evidence text.",
        )
        self.lifecycle = CodexSourceLifecycle()
        self._operation = operation
        self._busy = threading.Lock()
        self._control = control
        self._control_busy = threading.Lock()

    def close(self) -> None:
        """Close the source lifecycle and cancel its active turns."""
        self.lifecycle.close()

    def receive_line(self, line: bytes, reply: Callable[[JsonObject], None]) -> None:
        """Handle lifecycle hooks inline and run ordinary and Google control calls on workers.

        Requests other than identified tool calls with object parameters go to the base
        handler. The two Google control tools share one worker slot. Other non-hook tools
        share a second slot. A call whose slot is busy returns ``capability_unavailable``
        immediately. A worker releases its slot after its reply.
        """
        try:
            request = decode_request_line(line)
        except McpProtocolError:
            return super().receive_line(line, reply)
        params = request.get("params")
        if (
            request.get("method") != "tools/call"
            or "id" not in request
            or not isinstance(params, dict)
            or (isinstance(params.get("name"), str) and params.get("name") in _HOOKS)
        ):
            return super().receive_line(line, reply)
        is_control = (
            params.get("name") in _CONTROLS if isinstance(params.get("name"), str) else False
        )
        busy = self._control_busy if is_control else self._busy
        if not busy.acquire(blocking=False):
            reply(
                result_message(
                    cast(str | int | None, request.get("id")),
                    {"status": "capability_unavailable"},
                    is_error=True,
                )
            )
            return

        def guarded_reply(response: JsonObject) -> None:
            """Send a successful result only while the calling turn can still receive it.

            A response that is not a successful result is sent unchanged. A successful one
            is sent inside the turn's reservation: ``hold`` for a control tool, otherwise
            ``delivery`` within the turn's local delivery hold when one is set. A string
            ``review_id`` in the structured content is then marked as delivered in the
            turn's review book. When the request metadata is missing, the turn is no longer
            active or a hold refuses, an error result carrying that ``SourceArchiveError``
            code is sent instead.
            """
            result = response.get("result")
            if isinstance(result, dict) and not result.get("isError"):
                try:
                    metadata = params.get("_meta")
                    if not isinstance(metadata, dict):
                        raise SourceArchiveError("scope_denied")
                    turn = self.lifecycle.acquire(metadata)
                    # Include serialization and the transport write in the
                    # reservation: cancellation must also stop late read output.
                    # Match publication ordering: config/store/archive, then
                    # credential generation and the short turn reservation.
                    # A control reply must never inherit ordinary-operation locks.
                    with (
                        turn.local_delivery_hold()
                        if not is_control and turn.local_delivery_hold is not None
                        else nullcontext()
                    ):
                        with turn.hold() if is_control else turn.delivery():
                            reply(response)
                            content = result.get("structuredContent")
                            token = content.get("review_id") if isinstance(content, dict) else None
                            if isinstance(token, str):
                                turn.reviews.delivered(token)
                    return
                except SourceArchiveError as error:
                    response = result_message(
                        cast(str | int | None, request.get("id")),
                        {"status": error.code, "reason": error.reason}
                        if isinstance(error, MacOSWorkerUnavailable)
                        else {"status": error.code},
                        is_error=True,
                    )
            reply(response)

        def run() -> None:
            try:
                super(SourceMcpServer, self).receive_line(line, guarded_reply)
            finally:
                busy.release()

        threading.Thread(target=run, name="tedd-source-operation", daemon=True).start()

    def _call_tool(self, request_id: str | int | None, params: JsonValue | None) -> JsonObject:
        """Run one tool call and return its result message.

        Lifecycle hooks go to the turn lifecycle. The two Google control tools need
        empty arguments, a configured control callback and an active turn, and receive
        an operation ID derived from the tool name and the transport's thread and call
        IDs. Every other tool needs an active turn and first clears that turn's provider
        and local delivery holds; ``acknowledge_review`` records the model's
        acknowledgment of a delivered rendering, and the remaining tools call the
        operation callback with their command name and ``command_arguments``.

        A payload with ``png_base64`` must have status ``source_review`` or ``rendered``
        and a PNG that matches ``png_sha256``; its ``review_id``, when present, must
        name a rendering offered to the model with that PNG digest. The image is
        returned as a separate content item and left out of the structured content.

        Returns:
            The result message. A ``SourceArchiveError`` raised on the way becomes an
            error result whose status is the error code, for example ``scope_denied``
            without an active turn, ``invalid_request`` for a command of an active turn
            whose arguments are not an object, ``capability_unavailable`` for a control
            tool that has arguments or no callback, and ``limit_exceeded`` when the
            response with its image cannot be encoded.

        Raises:
            McpProtocolError: ``METHOD_NOT_FOUND`` when the tool name is not supported.
                Protocol errors from the parameter checks and from ``result_message``
                are raised unchanged.
        """
        values = self._params(params)
        self._closed_protocol(values, {"name", "arguments"})
        name, arguments, metadata = (values.get(key) for key in ("name", "arguments", "_meta"))
        if not isinstance(name, str) or name not in _HOOKS | _CONTROLS | _COMMANDS.keys() | {
            "acknowledge_review"
        }:
            raise McpProtocolError(METHOD_NOT_FOUND, "tool is not supported")
        try:
            if not isinstance(metadata, dict):
                raise SourceArchiveError("scope_denied")
            if not isinstance(arguments, dict):
                if name in _COMMANDS:
                    # Only a caller with an active turn can receive argument diagnostics.
                    self.lifecycle.acquire(metadata)
                    raise SourceArchiveError("invalid_request")
                raise SourceArchiveError("scope_denied")
            if name in _HOOKS:
                hook = {
                    "begin_turn": self.lifecycle.begin,
                    "end_turn": self.lifecycle.end,
                    "link_sources": self.lifecycle.link_sources,
                }[name]
                hook(arguments, metadata)
                payload: JsonObject = {}
            elif name in _CONTROLS:
                if arguments or self._control is None:
                    raise SourceArchiveError("capability_unavailable")
                turn = self.lifecycle.acquire(metadata)
                # Host transport identity, not a model-provided operation ID or
                # newly invented ID on each retry. It reveals no task IDs on disk.
                operation_id = digest(
                    encode(
                        [
                            "tedd-google-control-v1",
                            name,
                            metadata.get("threadId"),
                            metadata.get("callId"),
                        ]
                    )
                )
                payload = self._control(name, operation_id, turn)
            else:
                turn = self.lifecycle.acquire(metadata)
                # Every new ordinary operation gets its own provider binding,
                # including a local review acknowledgment. Controls never clear
                # the fence protecting an ordinary operation still in flight.
                turn.provider_hold = None
                turn.local_delivery_hold = None
                if name == "acknowledge_review":
                    token = arguments.get("review_id")
                    if set(arguments) != {"review_id"} or not isinstance(token, str):
                        raise SourceArchiveError("scope_denied")
                    with turn.hold():
                        rendering = turn.reviews.acknowledge(token, audience="model")
                    payload = {
                        "status": "source_review",
                        "stage": SourceProgress("reviewed").stage,
                        "unit_id": rendering.unit_id,
                        "coverage": "overview" if rendering.rectangle is None else "native_detail",
                        "rectangle": list(rendering.rectangle)
                        if rendering.rectangle is not None
                        else None,
                    }
                else:
                    payload = self._operation(
                        _COMMANDS[name], command_arguments(name, arguments), turn
                    )
            if "review_id" in payload and "png_base64" not in payload:
                raise SourceArchiveError()
            if "png_base64" in payload:
                if payload.get("status") not in ("source_review", "rendered"):
                    raise SourceArchiveError()
                decoded_png(payload)
                if "review_id" in payload:
                    token, checksum = payload["review_id"], payload.get("png_sha256")
                    if not isinstance(token, str) or not isinstance(checksum, str):
                        raise SourceArchiveError()
                    self.lifecycle.acquire(metadata).reviews.for_delivery(
                        token,
                        audience="model",
                        png_sha256=checksum,
                    )
                metadata_only = {
                    key: value for key, value in payload.items() if key != "png_base64"
                }
                response = result_message(request_id, metadata_only)
                result = cast(JsonObject, response["result"])
                content = cast(list[JsonValue], result["content"])
                content.append(
                    {"type": "image", "mimeType": "image/png", "data": payload["png_base64"]}
                )
                try:
                    encode_response(response)
                except McpProtocolError:
                    raise SourceArchiveError("limit_exceeded") from None
                return response
            return result_message(request_id, payload)
        except SourceArchiveError as error:
            return result_message(
                request_id,
                {"status": error.code, "reason": error.reason}
                if isinstance(error, MacOSWorkerUnavailable)
                else {"status": error.code},
                is_error=True,
            )
