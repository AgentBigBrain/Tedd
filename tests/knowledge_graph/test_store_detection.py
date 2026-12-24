"""Format detection must distinguish an inaccessible store from a missing one."""

from __future__ import annotations

import errno
import os
import time
import unittest
from pathlib import Path
from unittest import mock

import knowledge_graph_v4 as v4
import platform_support
from tedd_knowledge_graph import v4_store

from tests.support.graph_cases import V4TestCase


class StoreDetectionTests(V4TestCase):
    def test_known_missing_empty_and_unsupported_formats(self) -> None:
        self.assertEqual(v4.detect_store(self.store_path), "missing")
        self.assertEqual(v4.detect_store(self.root), "unknown")
        for content, expected in (
            (b"", "unknown"),
            (b"{broken", "unknown"),
            (b'{"schema_version": "v2"}', "json_other"),
            (b'{"schema_version": "v3"}', "json_v3"),
            (b"SQLite format 3\x00" + b"!" * 512, "sqlite_other"),
        ):
            with self.subTest(expected=expected):
                self.store_path.write_bytes(content)
                self.assertEqual(v4.detect_store(self.store_path), expected)
                self.assertEqual(self.store_path.read_bytes(), content)

    def test_sqlite_header_uses_read_only_connection(self) -> None:
        path = self.root / "stores #25% é.sqlite3"
        with self.create_store(path):
            original = path.read_bytes()
            with mock.patch.object(
                v4_store.sqlite3, "connect", wraps=v4_store.sqlite3.connect
            ) as connect:
                self.assertEqual(v4.detect_store(path), "sqlite_v4")
            connect.assert_called_once_with(v4._sqlite_readonly_uri(path), uri=True)
            self.assertIn("mode=ro", connect.call_args.args[0])
            self.assertEqual(path.read_bytes(), original)

    def test_stat_denial_is_not_missing(self) -> None:
        with mock.patch.object(Path, "lstat", autospec=True, side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                v4.detect_store(self.store_path)

    def test_json_access_failure_is_not_an_unknown_format(self) -> None:
        self.store_path.write_bytes(b'{"schema_version": "v3"}')
        with mock.patch.object(v4_store.mmap, "mmap", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                v4.detect_store(self.store_path)
        self.store_path.unlink()

    def test_header_and_json_use_one_descriptor(self) -> None:
        self.store_path.write_bytes(b'{"schema_version": "v3"}')
        read = os.read
        mapped = v4_store.mmap.mmap
        with (
            mock.patch.object(v4_store.os, "read", wraps=read) as header,
            mock.patch.object(v4_store.mmap, "mmap", wraps=mapped) as content,
            mock.patch.object(v4, "open_store_probe", wraps=v4.open_store_probe) as opened,
        ):
            self.assertEqual(v4.detect_store(self.store_path), "json_v3")
        opened.assert_called_once_with(self.store_path)
        self.assertEqual(header.call_args.args[0], content.call_args.args[0])
        with self.assertRaises(OSError):
            os.fstat(header.call_args.args[0])

    def test_disappearance_after_lookup_does_not_allow_creation(self) -> None:
        self.store_path.write_bytes(b'{"schema_version": "v3"}')
        opener = v4.open_store_probe

        def remove(path: Path) -> int:
            path.unlink()
            return opener(path)

        with mock.patch.object(v4, "open_store_probe", side_effect=remove):
            with self.assertRaises(FileNotFoundError):
                self.create_store()
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(os.name == "posix", "POSIX link and nonblocking FIFO opens")
    def test_replacement_link_or_pipe_is_not_read(self) -> None:
        target = self.root / "original"
        target.write_bytes(b'{"schema_version": "v3"}')
        opener = v4.open_store_probe
        for kind in ("link", "pipe"):
            with self.subTest(kind=kind):
                self.store_path.touch()

                def replace(path: Path, kind: str = kind) -> int:
                    path.unlink()
                    if kind == "link":
                        path.symlink_to(target)
                    else:
                        os.mkfifo(path)
                    return opener(path)

                with mock.patch.object(v4, "open_store_probe", side_effect=replace):
                    with self.assertRaises(OSError):
                        v4.detect_store(self.store_path)
                self.store_path.unlink()

    def test_unclassified_permission_denial_propagates_without_waiting(self) -> None:
        self.store_path.touch()
        boundary = "_windows_read_descriptor" if os.name == "nt" else "open"
        module = platform_support if os.name == "nt" else os
        error = PermissionError(errno.EACCES, "access denied")
        with (
            mock.patch.object(module, boundary, side_effect=error) as attempt,
            mock.patch.object(time, "sleep") as wait,
        ):
            with self.assertRaises(PermissionError) as denied:
                v4.detect_store(self.store_path)
        self.assertIs(denied.exception, error)
        attempt.assert_called_once()
        wait.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "native Windows error codes")
    def test_windows_sharing_wait_is_bounded_and_only_for_sharing(self) -> None:
        import ctypes

        self.store_path.touch()
        for code, attempts in ((32, 11), (5, 1), (33, 1)):
            with (
                self.subTest(code=code),
                mock.patch.object(
                    platform_support, "_windows_read_descriptor", side_effect=ctypes.WinError(code)
                ) as opened,
                mock.patch.object(time, "monotonic", return_value=0),
                mock.patch.object(time, "sleep") as wait,
            ):
                with self.assertRaises(OSError) as denied:
                    v4.detect_store(self.store_path)
                self.assertEqual(denied.exception.winerror, code)
                self.assertEqual(opened.call_count, attempts)
                self.assertEqual(wait.call_count, attempts - 1)

    @unittest.skipUnless(os.name == "nt", "native Windows error codes")
    def test_windows_expired_wait_stops_before_reopening(self) -> None:
        import ctypes

        self.store_path.touch()
        with (
            mock.patch.object(
                platform_support, "_windows_read_descriptor", side_effect=ctypes.WinError(32)
            ) as opened,
            mock.patch.object(time, "monotonic", side_effect=[0, 0, 1]),
            mock.patch.object(time, "sleep") as wait,
        ):
            with self.assertRaises(OSError):
                v4.detect_store(self.store_path)
        wait.assert_called_once()
        opened.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "requires Windows file sharing")
    def test_windows_conflict_clears_before_header_and_json_inspection(self) -> None:
        import ctypes

        self.store_path.write_bytes(b'{"schema_version": "v3"}')
        kernel = platform_support._KERNEL32
        # Keep a real, exclusive reader until detection encounters the conflict.
        handle = kernel.CreateFileW(str(self.store_path), 0x80000000, 0, None, 3, 0x80, None)
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)

        def release(_seconds: float) -> None:
            nonlocal handle
            self.assertTrue(kernel.CloseHandle(handle))
            handle = None

        try:
            with mock.patch.object(time, "sleep", side_effect=release) as wait:
                self.assertEqual(v4.detect_store(self.store_path), "json_v3")
            wait.assert_called_once()
        finally:
            if handle is not None:
                kernel.CloseHandle(handle)
