"""Filesystem trust, atomic publication, and lock policy for legacy stores.

The functions here decide whether a state path can be trusted
(``secure_state_path``, ``ensure_private_directory``), report a configuration or
store path that sits inside the Obsidian vault (``state_privacy_warnings``),
write a file through a synced temporary file (``atomic_write``), and open and
hold the lock file of a store (``open_private_lock_descriptor``, ``store_lock``).

Platform-specific operations (the current-user owner check, permission changes,
file locking, descriptor handling, clocks and sleeping) are not called here
directly. The caller passes them as hooks in ``PathSecurityDependencies``,
``AtomicWriteDependencies`` and ``LockDependencies``.
"""

from __future__ import annotations

import contextlib
import stat
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Protocol

JsonObject = dict[str, object]


class ModeHasAny(Protocol):
    def __call__(self, subject: str | Path | int, mask: int) -> bool: ...


class OwnerIsCurrentUser(Protocol):
    def __call__(
        self,
        subject: str | Path | int,
        *,
        allow_root: bool = False,
    ) -> bool: ...


class WaitForWindowsInitialization(Protocol):
    def __call__(
        self,
        descriptor: int,
        lock_path: Path,
        label: str,
        flags: int,
        acquisition_deadline: float,
    ) -> int | None: ...


@dataclass(frozen=True)
class PathSecurityDependencies:
    """Platform hooks used to validate and harden canonical state paths."""

    absolute_path: Callable[[str], str]
    uses_posix_permissions: Callable[[], bool]
    mode_has_any: ModeHasAny
    owner_is_current_user: OwnerIsCurrentUser
    is_link_or_reparse_point: Callable[[Path], bool]
    set_private_path_mode: Callable[[Path, int], None]


@dataclass(frozen=True)
class AtomicWriteDependencies:
    """Hooks required to stage, sync, and atomically publish one file."""

    sync_descriptor: Callable[[int], None]
    set_private_path_mode: Callable[[Path, int], None]
    open_temp_text: Callable[[int], AbstractContextManager[IO[str]]]
    make_temp_file: Callable[[str, str], tuple[int, str]]
    ensure_private_directory: Callable[[Path], None]
    replace_file_atomically: Callable[[Path, Path], None]
    fsync_parent_directory: Callable[[Path], None]


@dataclass(frozen=True)
class LockDependencies:
    """Hooks required to create, validate, wait for, and release one lock."""

    windows_lock_initialization_timeout_seconds: float
    windows_lock_initialization_poll_seconds: float
    open_read_write: int
    open_create: int
    open_exclusive: int
    open_no_follow: int
    uses_posix_permissions: Callable[[], bool]
    owner_is_current_user: OwnerIsCurrentUser
    is_link_or_reparse_point: Callable[[Path], bool]
    set_private_fd_mode: Callable[[int, int], None]
    try_file_lock: Callable[[IO[str]], None]
    unlock_file: Callable[[IO[str]], None]
    descriptor_stat: Callable[[int], object]
    open_existing_descriptor: Callable[[Path, int], int]
    create_descriptor: Callable[[Path, int, int], int]
    close_descriptor: Callable[[int], None]
    open_lock_text: Callable[[int], AbstractContextManager[IO[str]]]
    monotonic: Callable[[], float]
    sleep: Callable[[float], None]
    ensure_private_directory: Callable[[Path], None]
    validate_open_lock_descriptor: Callable[[int, Path, str], None]
    open_existing_lock_descriptor: Callable[[Path, str, int], int]
    wait_before_lock_path_retry: Callable[[Path, str, float], None]
    wait_for_windows_lock_initialization: WaitForWindowsInitialization
    open_private_lock_descriptor: Callable[[Path, str, float], int]


def _descriptor_mode(stat_result: object) -> int:
    mode = getattr(stat_result, "st_mode", None)
    if not isinstance(mode, int):
        raise TypeError("Descriptor stat must include an integer st_mode")
    return mode


def _descriptor_identity(stat_result: object) -> tuple[int, int]:
    device = getattr(stat_result, "st_dev", None)
    inode = getattr(stat_result, "st_ino", None)
    if not isinstance(device, int) or not isinstance(inode, int):
        raise TypeError("Descriptor stat must include integer device and inode values")
    return device, inode


def ensure_private_directory(path: Path, dependencies: PathSecurityDependencies) -> None:
    """Create ``path`` as a private directory when it does not exist yet.

    A new directory is created together with its missing parents; the directory
    itself is set to mode 0700 through ``dependencies.set_private_path_mode`` and
    then checked. An existing directory is accepted as it is: its permissions are
    neither changed nor checked.

    Raises:
        ValueError: When ``path`` exists and is not a directory, or when the new
            directory still grants a group or other permission.
    """
    if path.exists():
        if not path.is_dir():
            raise ValueError(f"Expected a directory: {path}")
        return
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    dependencies.set_private_path_mode(path, 0o700)
    if dependencies.mode_has_any(path, 0o077):
        raise ValueError(f"Could not make directory private: {path}")


def secure_state_path(
    value: object,
    label: str,
    dependencies: PathSecurityDependencies,
) -> Path:
    """Return the path of one private state file after checking that it can be trusted.

    The value is made absolute and its parent is resolved; the result is the
    resolved parent joined with the file name. Nothing is created or changed, and
    the file itself does not have to exist.

    Raises:
        ValueError: When the path itself is a symlink or reparse point; when a
            parent component is a symlink, unless POSIX permissions are in use, the
            link is owned by root and the directory holding it is not group or
            world writable; when an existing parent component is not owned by the
            current user or root, or is group or world writable without being a
            root-owned sticky directory; when the nearest existing parent is not a
            directory, is not owned by the current user or is group or world
            writable; or when the file exists and is not a regular file, is not
            owned by the current user or grants any group or other permission.
            Each message starts with ``label``.
    """
    lexical = Path(dependencies.absolute_path(str(value)))
    if dependencies.is_link_or_reparse_point(lexical):
        raise ValueError(f"{label} path cannot be a symlink: {lexical}")
    current = Path(lexical.anchor)
    for part in lexical.parent.parts[1:]:
        candidate_part = current / part
        if dependencies.is_link_or_reparse_point(candidate_part):
            link_stat = candidate_part.lstat()
            trusted_system_link = (
                dependencies.uses_posix_permissions()
                and link_stat.st_uid == 0
                and not dependencies.mode_has_any(current, 0o022)
            )
            if not trusted_system_link:
                raise ValueError(
                    f"{label} parent path contains an untrusted symlink: {candidate_part}"
                )
        if candidate_part.exists() and not dependencies.is_link_or_reparse_point(candidate_part):
            part_stat = candidate_part.stat()
            sticky_system_directory = bool(
                dependencies.uses_posix_permissions()
                and part_stat.st_uid == 0
                and dependencies.mode_has_any(candidate_part, stat.S_ISVTX)
            )
            if not dependencies.owner_is_current_user(candidate_part, allow_root=True) or (
                dependencies.mode_has_any(candidate_part, 0o022) and not sticky_system_directory
            ):
                raise ValueError(f"{label} parent path is not trusted: {candidate_part}")
        current = candidate_part
    resolved_parent = lexical.parent.resolve()
    candidate = resolved_parent / lexical.name
    if dependencies.is_link_or_reparse_point(candidate):
        raise ValueError(f"{label} path cannot be a symlink: {candidate}")
    existing_parent = resolved_parent
    while not existing_parent.exists() and existing_parent != existing_parent.parent:
        existing_parent = existing_parent.parent
    if not existing_parent.is_dir():
        raise ValueError(f"{label} parent is not a directory: {existing_parent}")
    if not dependencies.owner_is_current_user(existing_parent):
        raise ValueError(f"{label} parent is not owned by the current user: {existing_parent}")
    if dependencies.mode_has_any(existing_parent, 0o022):
        raise ValueError(f"{label} parent is group/world writable: {existing_parent}")
    if candidate.exists():
        candidate_stat = candidate.stat()
        if not stat.S_ISREG(candidate_stat.st_mode):
            raise ValueError(f"{label} must be a regular file: {candidate}")
        if not dependencies.owner_is_current_user(candidate):
            raise ValueError(f"{label} is not owned by the current user: {candidate}")
        if dependencies.mode_has_any(candidate, 0o077):
            raise ValueError(f"{label} permissions are too broad; require mode 0600: {candidate}")
    return candidate


def path_is_within(path: Path, parent: Path) -> bool:
    """Return whether ``path`` is ``parent`` or lies below it after both are resolved."""
    resolved_path = path.resolve()
    resolved_parent = parent.resolve()
    return resolved_path == resolved_parent or resolved_parent in resolved_path.parents


def state_privacy_warnings(
    config_path: Path,
    store_path: Path,
    config: JsonObject,
    *,
    normalize_space: Callable[[object], str],
) -> list[str]:
    """Return warnings for a configuration or store path inside the Obsidian vault.

    Returns:
        One message for each of ``config_path`` and ``store_path`` that is the
        configured ``vault_path`` or lies below it. Empty when no vault is
        configured or neither path is inside it.
    """
    raw_vault = normalize_space(config.get("vault_path"))
    if not raw_vault:
        return []
    vault = Path(raw_vault).expanduser().resolve()
    warnings: list[str] = []
    if path_is_within(config_path, vault):
        warnings.append("configuration path is inside the Obsidian vault")
    if path_is_within(store_path, vault):
        warnings.append("canonical store path is inside the Obsidian vault")
    return warnings


def atomic_write(
    path: Path,
    content: str,
    mode: int,
    dependencies: AtomicWriteDependencies,
) -> None:
    """Write ``content`` to ``path`` by replacing it with a synced temporary file.

    The parent directory is prepared through
    ``dependencies.ensure_private_directory``. The text is written to a temporary
    file in that directory, flushed and synced, given ``mode``, and moved over
    ``path`` with ``dependencies.replace_file_atomically``; then the parent
    directory is synced. An existing file at ``path`` is replaced. The temporary
    file is removed when a step fails.
    """
    dependencies.ensure_private_directory(path.parent)
    descriptor, temp_name = dependencies.make_temp_file(f".{path.name}.", str(path.parent))
    temp_path = Path(temp_name)
    try:
        with dependencies.open_temp_text(descriptor) as handle:
            handle.write(content)
            handle.flush()
            dependencies.sync_descriptor(handle.fileno())
        dependencies.set_private_path_mode(temp_path, mode)
        dependencies.replace_file_atomically(temp_path, path)
        dependencies.fsync_parent_directory(path.parent)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temp_path.unlink()


def validate_open_lock_descriptor(
    descriptor: int,
    lock_path: Path,
    label: str,
    dependencies: LockDependencies,
) -> None:
    """Refuse an open lock descriptor that is not the regular file now at ``lock_path``.

    Raises:
        ValueError: When the descriptor or the path is not a regular file, when the
            path is a symlink or reparse point, or when the descriptor's device and
            inode differ from those of the path.
        TypeError: When the descriptor's stat result lacks an integer mode, device
            or inode.
    """
    opened_stat = dependencies.descriptor_stat(descriptor)
    if not stat.S_ISREG(_descriptor_mode(opened_stat)):
        raise ValueError(f"{label} lock must be a regular file: {lock_path}")
    if dependencies.is_link_or_reparse_point(lock_path):
        raise ValueError(f"{label} lock cannot be a symlink: {lock_path}")
    path_stat = lock_path.stat()
    if not stat.S_ISREG(path_stat.st_mode):
        raise ValueError(f"{label} lock must be a regular file: {lock_path}")
    if _descriptor_identity(opened_stat) != (path_stat.st_dev, path_stat.st_ino):
        raise ValueError(f"{label} lock changed while opening: {lock_path}")


def open_existing_lock_descriptor(
    lock_path: Path,
    label: str,
    flags: int,
    dependencies: LockDependencies,
) -> int:
    """Open an existing lock file and return its descriptor after validating it.

    The caller must close the returned descriptor. It is closed here when
    ``dependencies.validate_open_lock_descriptor`` raises, and that error
    propagates. Errors from the open call itself propagate unchanged.

    Raises:
        ValueError: When ``lock_path`` is a symlink or reparse point.
    """
    if dependencies.is_link_or_reparse_point(lock_path):
        raise ValueError(f"{label} lock cannot be a symlink: {lock_path}")
    descriptor = dependencies.open_existing_descriptor(lock_path, flags)
    try:
        dependencies.validate_open_lock_descriptor(descriptor, lock_path, label)
    except BaseException:
        dependencies.close_descriptor(descriptor)
        raise
    return descriptor


def wait_before_lock_path_retry(
    lock_path: Path,
    label: str,
    acquisition_deadline: float,
    dependencies: LockDependencies,
) -> None:
    """Sleep up to one poll interval before a lock path is tried again.

    The sleep is cut short at ``acquisition_deadline``, a time on the
    ``dependencies.monotonic`` clock.

    Raises:
        TimeoutError: When the deadline has passed before the sleep or is reached
            after it.
    """
    remaining = acquisition_deadline - dependencies.monotonic()
    if remaining <= 0:
        raise TimeoutError(
            f"Timed out waiting for {label.lower()} lock path to stabilize: {lock_path}"
        )
    dependencies.sleep(min(dependencies.windows_lock_initialization_poll_seconds, remaining))
    if dependencies.monotonic() >= acquisition_deadline:
        raise TimeoutError(
            f"Timed out waiting for {label.lower()} lock path to stabilize: {lock_path}"
        )


def wait_for_windows_lock_initialization(
    descriptor: int,
    lock_path: Path,
    label: str,
    flags: int,
    acquisition_deadline: float,
    dependencies: LockDependencies,
) -> int | None:
    """Wait for a Windows lock file to show the current user as its owner.

    ``descriptor`` is returned at once when POSIX permissions are in use, or when
    the file's owner fails the owner check even with ``allow_root``. Otherwise the
    descriptor is closed and the lock file is reopened once per poll interval until
    its owner is the current user or fails the check with ``allow_root``. The wait
    ends at the earlier of ``acquisition_deadline`` and the configured
    initialization timeout.

    Returns:
        An open descriptor, which may be a reopened one and which the caller must
        still check and close, or ``None`` when the wait ran out. The descriptor
        passed in has then been closed. An open descriptor is also closed before an
        exception propagates.
    """
    current: int | None = descriptor
    try:
        assert current is not None
        if dependencies.uses_posix_permissions() or not dependencies.owner_is_current_user(
            current, allow_root=True
        ):
            return current
        initialization_deadline = min(
            acquisition_deadline,
            dependencies.monotonic() + dependencies.windows_lock_initialization_timeout_seconds,
        )
        while True:
            remaining = initialization_deadline - dependencies.monotonic()
            if remaining <= 0:
                assert current is not None
                dependencies.close_descriptor(current)
                return None
            assert current is not None
            dependencies.close_descriptor(current)
            current = None
            dependencies.sleep(
                min(dependencies.windows_lock_initialization_poll_seconds, remaining)
            )
            if dependencies.monotonic() >= initialization_deadline:
                return None
            current = dependencies.open_existing_lock_descriptor(lock_path, label, flags)
            if dependencies.owner_is_current_user(current):
                return current
            if not dependencies.owner_is_current_user(current, allow_root=True):
                return current
    except BaseException:
        if current is not None:
            dependencies.close_descriptor(current)
        raise


def open_private_lock_descriptor(
    lock_path: Path,
    label: str,
    acquisition_deadline: float,
    dependencies: LockDependencies,
) -> int:
    """Create or open the lock file at ``lock_path`` and return a checked descriptor.

    The file is created exclusively with mode 0600 or, when it already exists,
    opened; both use the ``dependencies.open_no_follow`` flag. The descriptor's mode
    is then set to 0600, its owner must be the current user, and it must be the
    regular file at ``lock_path``. When the file disappears between the attempts the
    open is retried until ``acquisition_deadline``. No file lock is taken here. The
    caller must close the returned descriptor; on an error it is closed here.

    Raises:
        ValueError: When the lock file is not owned by the current user, also after
            the Windows initialization wait, or when descriptor validation fails.
        TimeoutError: When the lock path does not settle before the deadline.
    """
    flags = dependencies.open_read_write | dependencies.open_no_follow
    while True:
        try:
            descriptor = dependencies.create_descriptor(
                lock_path,
                flags | dependencies.open_create | dependencies.open_exclusive,
                0o600,
            )
            created = True
        except FileExistsError:
            try:
                descriptor = dependencies.open_existing_lock_descriptor(lock_path, label, flags)
            except FileNotFoundError:
                dependencies.wait_before_lock_path_retry(lock_path, label, acquisition_deadline)
                continue
            created = False
        try:
            if created:
                dependencies.validate_open_lock_descriptor(descriptor, lock_path, label)
            if not created and not dependencies.owner_is_current_user(descriptor):
                waiting_descriptor = descriptor
                descriptor = -1
                try:
                    reopened = dependencies.wait_for_windows_lock_initialization(
                        waiting_descriptor,
                        lock_path,
                        label,
                        flags,
                        acquisition_deadline,
                    )
                except FileNotFoundError:
                    dependencies.wait_before_lock_path_retry(lock_path, label, acquisition_deadline)
                    continue
                descriptor = -1 if reopened is None else reopened
                if descriptor == -1 or not dependencies.owner_is_current_user(descriptor):
                    raise ValueError(f"{label} lock is not owned by the current user: {lock_path}")
            dependencies.set_private_fd_mode(descriptor, 0o600)
            if not dependencies.owner_is_current_user(descriptor):
                raise ValueError(f"{label} lock is not owned by the current user: {lock_path}")
            dependencies.validate_open_lock_descriptor(descriptor, lock_path, label)
        except BaseException:
            if descriptor != -1:
                dependencies.close_descriptor(descriptor)
            raise
        return descriptor


@contextlib.contextmanager
def store_lock(
    store_path: Path,
    timeout_seconds: float,
    dependencies: LockDependencies,
) -> Iterator[None]:
    """Hold the file lock of a canonical store while the ``with`` block runs.

    The lock file is the store path with ``.lock`` appended; its directory is
    created when missing. While another holder has the lock, wait up to 0.05
    seconds between attempts, bounded by the time left in ``timeout_seconds``.
    A negative timeout counts as zero. The lock is released when the block ends.
    The lock file is left in place.

    Raises:
        TimeoutError: When the lock is still held elsewhere at the deadline.
    """
    lock_path = store_path.with_suffix(store_path.suffix + ".lock")
    dependencies.ensure_private_directory(lock_path.parent)
    deadline = dependencies.monotonic() + max(0.0, timeout_seconds)
    descriptor = dependencies.open_private_lock_descriptor(lock_path, "Store", deadline)
    with dependencies.open_lock_text(descriptor) as handle:
        while True:
            try:
                dependencies.try_file_lock(handle)
                break
            except BlockingIOError:
                if dependencies.monotonic() >= deadline:
                    raise TimeoutError(
                        "Timed out waiting for canonical graph lock after "
                        f"{timeout_seconds:g}s: {lock_path}"
                    ) from None
                dependencies.sleep(min(0.05, max(0.0, deadline - dependencies.monotonic())))
        try:
            yield
        finally:
            dependencies.unlock_file(handle)


__all__ = [
    "AtomicWriteDependencies",
    "LockDependencies",
    "PathSecurityDependencies",
    "atomic_write",
    "ensure_private_directory",
    "open_existing_lock_descriptor",
    "open_private_lock_descriptor",
    "path_is_within",
    "secure_state_path",
    "state_privacy_warnings",
    "store_lock",
    "validate_open_lock_descriptor",
    "wait_before_lock_path_retry",
    "wait_for_windows_lock_initialization",
]
