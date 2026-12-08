"""Named source bindings for the graph's existing validated CaptureRequest builder."""

from __future__ import annotations

from .legacy_migrations import SOURCE_TIERS
from .source_contracts import SourceArchiveError
from .source_request_fields import MAX_TEXT, request_text
from .v4_application_contracts import JsonObject
from .v4_contracts import DISCOVERY_KINDS

MAX_CAPTURE_PATH = 4096
BIND_MEMORY_REQUIRED = {
    "input": "Path to the private graph packet that cites the archived source.",
    "consumer_id": "Registered graph consumer for this task.",
    "producer_agent_id": "Agent instance registered for the consumer.",
    "task_id": "Task registered for the consumer.",
    "producer_run_id": "Run that produced this capture.",
    "discovery_kind": "Kind of discovery recorded by the capture.",
    "based_on_watermark": "Committed graph watermark the producer read before preparing the packet.",
    "source_subscription_id": "Active subscription that authorizes access to the cited source.",
    "source_subject_id": "Exact entity IDs in the subscription's approved source scope.",
}
_PATHS = ("input", "plan_output", "expect_plan_file")
_TEXT_FIELDS = (
    "expect_fingerprint",
    "producer_agent_id",
    "task_id",
    "parent_task_id",
    "producer_run_id",
    "handoff_prompt_id",
    "consumer_id",
    "source_subscription_id",
)
_FLAGS = ("dry_run", "allow_replace", "allow_redirect", "handoff")
_INTEGERS = ("expect_watermark", "based_on_watermark")
_REPEATED = ("source_subject_id", "expect_revision")
_CHOICES = {
    "authority_ceiling": tuple(sorted(SOURCE_TIERS)),
    "discovery_kind": tuple(sorted(DISCOVERY_KINDS)),
}


def bind_memory_fields() -> JsonObject:
    """Describe the named fields for a reviewed, source-backed graph capture."""
    text: JsonObject = {"type": "string", "maxLength": MAX_TEXT}
    required_text: JsonObject = {**text, "minLength": 1, "pattern": r"\S"}
    path: JsonObject = {**required_text, "maxLength": MAX_CAPTURE_PATH, "pattern": r"^[^\u0000]+$"}
    repeated: JsonObject = {"type": "array", "maxItems": 64, "items": text}
    fields: dict[str, JsonObject] = {
        **{key: required_text if key in BIND_MEMORY_REQUIRED else text for key in _TEXT_FIELDS},
        "input": path,
        "plan_output": {
            **path,
            "description": "New private file for the signed plan from a dry run.",
        },
        "expect_plan_file": {**path, "description": "Signed plan file from the reviewed dry run."},
        **{key: {"type": "boolean", "default": False} for key in _FLAGS},
        "expect_watermark": {"type": "integer"},
        "based_on_watermark": {"type": "integer", "minimum": 0},
        "expect_revision": repeated,
        "source_subject_id": {**repeated, "minItems": 1, "items": required_text},
        **{key: {**text, "enum": list(choices)} for key, choices in _CHOICES.items()},
    }
    for key, description in BIND_MEMORY_REQUIRED.items():
        fields[key] = {**fields[key], "description": description}
    return dict(fields)


def _binding_text(key: str, value: object) -> str:
    """Reject blank scope and provenance values before invoking graph capture."""
    text = request_text(value)
    if key in BIND_MEMORY_REQUIRED and not text.strip():
        raise SourceArchiveError("invalid_request")
    return text


def bind_memory_flags(values: JsonObject) -> list[str]:
    """Feed named fields through the same graph parser, snapshots and capture checks as CLI flags."""
    if not BIND_MEMORY_REQUIRED.keys() <= values.keys():
        raise SourceArchiveError("invalid_request")
    flags: list[str] = []
    for key, value in values.items():
        option = "--" + key.replace("_", "-")
        if key in _PATHS:
            path = request_text(value)
            if not 1 <= len(path) <= MAX_CAPTURE_PATH or "\x00" in path:
                raise SourceArchiveError("invalid_request")
            flags.append(f"{option}={path}")
        elif key in _TEXT_FIELDS or key in _CHOICES:
            # Attach each value to its own option, including text starting with "--".
            # The graph parser checks the enumerated choices.
            flags.append(f"{option}={_binding_text(key, value)}")
        elif key in _REPEATED and isinstance(value, list) and len(value) <= 64:
            if key == "source_subject_id" and not value:
                raise SourceArchiveError("invalid_request")
            flags.extend(f"{option}={_binding_text(key, item)}" for item in value)
        elif key in _INTEGERS and type(value) is int:
            if key == "based_on_watermark" and value < 0:
                raise SourceArchiveError("invalid_request")
            flags.append(f"{option}={value}")
        elif key in _FLAGS and isinstance(value, bool):
            if value:
                flags.append(option)
        else:
            raise SourceArchiveError("invalid_request")
    return flags
