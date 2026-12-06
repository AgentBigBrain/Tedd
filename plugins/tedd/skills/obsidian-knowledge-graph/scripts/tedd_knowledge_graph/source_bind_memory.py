"""Named source bindings for the graph's existing validated CaptureRequest builder."""

from __future__ import annotations

from .legacy_migrations import SOURCE_TIERS
from .source_contracts import SourceArchiveError
from .source_request_fields import MAX_TEXT, request_text
from .v4_application_contracts import JsonObject
from .v4_contracts import DISCOVERY_KINDS

MAX_CAPTURE_PATH = 4096
_PATHS = {
    "input": "Path to the private graph packet that cites the archived source.",
    "plan_output": "New private file for the signed plan from a dry run.",
    "expect_plan_file": "Signed plan file from the reviewed dry run.",
}
_TEXT_FIELDS = (
    "expect_fingerprint",
    "expect_plan_token",
    "producer_agent_id",
    "task_id",
    "parent_task_id",
    "producer_run_id",
    "handoff_prompt_id",
    "consumer_id",
    "source_subscription_id",
)
_FLAGS = ("dry_run", "project", "allow_replace", "allow_redirect", "handoff")
_INTEGERS = ("expect_watermark", "based_on_watermark")
_REPEATED = ("source_subject_id", "expect_revision", "expect_absent")
_CHOICES = {
    "mode": ("review_safe", "operator_full"),
    "authority_ceiling": tuple(sorted(SOURCE_TIERS)),
    "discovery_kind": tuple(sorted(DISCOVERY_KINDS)),
}


def bind_memory_fields() -> JsonObject:
    """Describe the graph capture options available through the source endpoint."""
    text: JsonObject = {"type": "string", "maxLength": MAX_TEXT}
    return {
        **{key: text for key in _TEXT_FIELDS},
        **{
            key: {
                **text,
                "minLength": 1,
                "maxLength": MAX_CAPTURE_PATH,
                "pattern": r"^[^\u0000]+$",
                "description": desc,
            }
            for key, desc in _PATHS.items()
        },
        **{key: {"type": "boolean", "default": False} for key in _FLAGS},
        **{key: {"type": "integer"} for key in _INTEGERS},
        **{key: {"type": "array", "maxItems": 64, "items": text} for key in _REPEATED},
        **{key: {**text, "enum": list(choices)} for key, choices in _CHOICES.items()},
    }


def bind_memory_flags(values: JsonObject) -> list[str]:
    """Feed named fields through the same graph parser, snapshots and capture checks as CLI flags."""
    if "input" not in values:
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
            flags.append(f"{option}={request_text(value)}")
        elif key in _REPEATED and isinstance(value, list) and len(value) <= 64:
            flags.extend(f"{option}={request_text(item)}" for item in value)
        elif key in _INTEGERS and type(value) is int:
            flags.append(f"{option}={value}")
        elif key in _FLAGS and isinstance(value, bool):
            if value:
                flags.append(option)
        else:
            raise SourceArchiveError("invalid_request")
    return flags
