"""Protect owner changes during ordinary generated note and Base publication."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from . import source_files

# Generated subdirectories reject unexpected entries. The dashboard lives at
# the root, where other, human-authored directories are allowed.
PENDING = ".tedd-pending-page"
INCOMPLETE = "projection_incomplete"
WITHDRAWING = "withdrawal_pending"


@dataclass
class PreparedWithdrawal:
    """A single-use publication which can only run under the original lock."""

    state: Mapping[str, object] | None = None
    publish: Callable[[], dict[str, object]] | None = None


@dataclass(frozen=True)
class LockedStore:
    """Identity read after taking the vault lock, with the last committed revision."""

    store_id: str
    generation: int
    committed: int
    withdrawal: PreparedWithdrawal | None

    def pending(
        self, key: str, root_id: str, mode: str, expected: dict[str, str], minimum: int
    ) -> dict[str, object]:
        """Sign retry baselines separately from any claim that files were published."""
        data: dict[str, object] = {
            "status": WITHDRAWING,
            "root_id": root_id,
            "mode": mode,
            "store_id": self.store_id,
            "generation": self.generation,
            "minimum_revision": minimum,
            "expected_hashes": expected,
        }
        payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        data["signature"] = hmac.digest(key.encode(), payload, "sha256").hex()
        return data


class EditedPage(ValueError):
    """Only the local path digest can be shared outside the vault."""

    def __init__(self, name: str) -> None:
        super().__init__(
            "Edited page needs review. Save and move it outside the managed folders "
            f"before retrying. Relative path SHA-256: {path_hash(name)}"
        )


def preserved_files(manifest: dict[str, object], hashes: dict[str, str], schema: str) -> list[str]:
    """Validate the incomplete inventory before authenticating it or acting on it."""
    if "preserved_edit_files" not in manifest and "status" not in manifest:
        return []
    names = manifest.get("preserved_edit_files")
    if (
        manifest.get("schema_version") != schema
        or manifest.get("status") != INCOMPLETE
        or not isinstance(names, list)
        or not names
        or not all(isinstance(name, str) and name in hashes for name in names)
        or names != sorted(set(names))
    ):
        raise ValueError("Invalid incomplete projection manifest")
    return names


def path_hash(relative: str) -> str:
    """Identify a path in the local manifest without copying a title into a response."""
    return hashlib.sha256(relative.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CheckedPage:
    """The file version checked before publication, including its read bound."""

    identity: tuple[int, int]
    digest: str
    size: int


def inspect_page(path: Path) -> CheckedPage:
    """Hash a private regular file without loading an untrusted edit into memory."""
    info = source_files.check_entry(path)
    identity = info.st_dev, info.st_ino
    fd, before = source_files.descriptor(path, identity)
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as stream:
        remaining = before.st_size
        while remaining:
            chunk = stream.read(min(1024 * 1024, remaining))
            if not chunk:
                raise ValueError("Managed page changed during inspection")
            digest.update(chunk)
            remaining -= len(chunk)
        after = os.fstat(fd)
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("Managed page changed during inspection")
    return CheckedPage(identity, digest.hexdigest(), before.st_size)


def mutate_page(
    path: Path, identity: tuple[int, int], expected: bytes, replacement: bytes | None
) -> bool:
    """Retire or replace an authenticated page only while its identity and bytes match.

    Windows can pin the file through deletion. POSIX lacks conditional unlink.
    Move the entry into a fresh private directory and recheck the moved entry
    before discarding it. Restore a disputed entry without clobbering a new
    occupant. Leave the private copy for inspection if restoration is blocked.
    """
    if os.name == "nt":
        return source_files.mutate_owned_preview(path, identity, expected, replacement)

    approved = CheckedPage(identity, hashlib.sha256(expected).hexdigest(), len(expected))
    if inspect_page(path) != approved:
        return False
    pending = path.parent / PENDING
    pending.mkdir(mode=0o700)
    saved = pending / "page"
    try:
        path.rename(saved)
        try:
            if inspect_page(saved) != approved:
                raise ValueError("Managed page changed during publication")
            if replacement is not None:
                source_files.write_bytes(path, replacement)
                # An editor may still have the original inode open across rename.
                if inspect_page(saved) != approved:
                    raise ValueError("The prior managed page changed during replacement")
        except (OSError, ValueError):
            # A competing create must never be overwritten, even during recovery.
            if os.path.lexists(path):
                raise ValueError(
                    f"Preserved {PENDING}/page. Review both versions before retrying."
                ) from None
            os.link(saved, path, follow_symlinks=False)
            saved.unlink()
            raise
        saved.unlink()
    finally:
        if not os.path.lexists(saved):
            pending.rmdir()
        source_files.fsync_directory(path.parent)
    return True
