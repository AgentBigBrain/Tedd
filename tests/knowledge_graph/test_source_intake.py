"""Selective intake checks use real files; no live attachment/download claim."""

from __future__ import annotations

import argparse
import base64
import importlib.util
import io
import os
import queue
import random
import re
import sys
import tempfile
import threading
import unittest
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from unittest import mock

from tedd_knowledge_graph import source_files
from tedd_knowledge_graph.source_contracts import (
    SourceArchiveError,
    SourceDetails,
    SourceMetadata,
    SourceRef,
    SourceScope,
    decode_metadata,
    digest,
    encode,
    parse_json,
    parse_source_uri,
)
from tedd_knowledge_graph.source_host import SourceHost
from tedd_knowledge_graph.source_mcp import SourceTurn
from tedd_knowledge_graph.v4_application_contracts import JsonObject, JsonValue
from tedd_sources_mcp import SourceOperations

INVALID_FOLDER_ID_SPELLINGS = ("folder/id", "/folder", "folder/", "é", "a.b", "a b", "a?b", "a=b")


class SourceIntakeTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="tedd-intake-unit-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / "condition.txt"
        self.path.write_bytes(b"Not approved. Only if reviewed.\r\n")
        self.metadata = SourceMetadata(
            SourceScope("store", "1", ("entity_task",), "personal_task"),
            "untrusted-name",
            "observation",
            "text",
            "local_file",
            "neutral-fixture",
            "task",
            "run",
            "encounter",
            "2026-09-11T12:00:00Z",
            coverage="complete",
            details=SourceDetails(
                "local", "owner", "text", "original", "unread", sensitivity="ordinary"
            ),
        )

    def test_owner_confirmation_label_cannot_be_attached_to_an_ordinary_local_capture(self) -> None:
        with self.assertRaises(SourceArchiveError):
            replace(self.metadata, capture_method="owner_confirmed_export")

    def test_sheet_excerpt_keeps_copy_identity_and_original_retention_boundary(self) -> None:
        from tedd_knowledge_graph.source_intake import owner_export_batch, owner_export_description

        proposal = {
            "path": str(self.root / "selected.xlsx"),
            "origin": "https://docs.google.com/spreadsheets/d/copied-sheet/edit",
            "account": "owner@example.com",
            "kind": "xlsx",
            "sha256": "a" * 64,
            "purpose": "context",
            "whole_file_reason": "Only the selected sheet was copied; its conditions are needed",
            "sensitivity": "ordinary",
            "visual_review_sha256": None,
            "sheet_excerpt": {"source_id": "original-book", "sheet_id": "7"},
        }
        item = owner_export_batch([proposal], self.root)[0]
        excerpt = item.metadata(self.metadata.scope, "task", "run", "2026-09-11T12:00:00Z")
        whole = owner_export_batch(
            [{key: value for key, value in proposal.items() if key != "sheet_excerpt"}], self.root
        )[0].metadata(self.metadata.scope, "task", "run", "2026-09-11T12:00:00Z")
        original = replace(whole, source_id="original-book")
        self.assertEqual(excerpt.source_id, "copied-sheet")
        self.assertEqual(excerpt.origin, proposal["origin"])
        self.assertEqual(excerpt.logical_key, original.logical_key)
        self.assertNotEqual(excerpt.artifact_key, whole.artifact_key)
        self.assertEqual(excerpt.coverage, "partial")
        assert excerpt.details is not None
        self.assertIsNone(excerpt.details.provider_revision)
        self.assertIn("original-book", owner_export_description((item,)))
        self.assertIn("sheet 7", owner_export_description((item,)))
        for denied in ("original-book", "copied-sheet"):
            with self.subTest(denied=denied), self.assertRaises(SourceArchiveError):
                SourceTurn(google_denials=frozenset({denied})).check_retention(excerpt)
        SourceTurn(google_denials=frozenset({"unrelated"})).check_retention(excerpt)

    def test_owner_export_confirmation_keeps_untrusted_values_on_their_own_lines(self) -> None:
        from tedd_knowledge_graph.source_intake import OwnerExport, owner_export_description

        item = OwnerExport(
            self.root / "condition\nAccount: misleading.docx",
            "https://docs.google.com/document/d/neutral-source/edit",
            "owner@example.com",
            "docx",
            "neutral-source",
            "a" * 64,
            "context",
            "Keep the condition.\n2. File: invented.docx\tClaimed source: misleading",
            None,
        )
        description = owner_export_description((item,))
        self.assertNotIn("\nAccount: misleading", description)
        self.assertNotIn("\n2. File: invented.docx", description)
        self.assertIn(r"\nAccount: misleading", description)
        self.assertIn(r"\n2. File: invented.docx\tClaimed source: misleading", description)
        self.assertEqual(sum(line.startswith("Account: ") for line in description.splitlines()), 1)

    def test_temporary_and_purposeless_inputs_are_not_read(self) -> None:
        from tedd_knowledge_graph.source_intake import IntakeSelection, prepare_local

        for selection, reason in (
            (IntakeSelection(), "no_retention_purpose"),
            (IntakeSelection(purpose="keep", use_once=True), "temporary_only"),
            (IntakeSelection(purpose="fact"), "context_selection_required"),
        ):
            with (
                self.subTest(reason=reason),
                mock.patch.object(
                    source_files,
                    "read_input",
                    side_effect=AssertionError("Must not read skipped input"),
                ),
            ):
                self.assertEqual(selection.skip_reason(self.path), reason)
                self.assertIsNone(prepare_local(self.path, selection, self.metadata, 1024))

    def test_generated_and_credential_paths_do_not_gain_a_bulk_exception(self) -> None:
        from tedd_knowledge_graph.source_intake import IntakeSelection

        whole = IntakeSelection(purpose="fact", whole_file_reason="The full condition is needed")
        for name in ("node_modules/a.js", "dist/app.js", "package-lock.json", "out.min.js"):
            with self.subTest(name=name):
                self.assertEqual(whole.skip_reason(self.root / name), "generated_or_dependency")
                self.assertEqual(
                    replace(whole, relevant_generated=True).skip_reason(self.root / name),
                    "generated_or_dependency",
                )
        selected = IntakeSelection(purpose="context", byte_range=(0, 8), relevant_generated=True)
        self.assertIsNone(selected.skip_reason(self.root / "node_modules/a.js"))
        for name in (
            ".env",
            ".env.local",
            ".git/config",
            ".codex/auth.json",
            "credentials.json",
            ".obsidian/config",
        ):
            with self.subTest(name=name):
                self.assertEqual(selected.skip_reason(self.root / name), "excluded_input")

    def test_partial_acquisition_reads_only_selected_bytes_and_keeps_native_offsets(self) -> None:
        from tedd_knowledge_graph.source_intake import IntakeSelection, prepare_local

        condition = b"Not approved.\r\nOnly if reviewed.\r\n"
        # Non-text, unselected bytes must not enter the reading or archive payload.
        self.path.write_bytes(b"\xff" * 19 + condition + b"\xff" * 5000)
        selection = IntakeSelection(purpose="context", byte_range=(19, 19 + len(condition)))
        result = prepare_local(self.path, selection, self.metadata, 1024)
        self.assertIsNotNone(result)
        assert result is not None
        payload, metadata, reading = result
        assert reading is not None
        self.assertEqual(payload, condition)
        self.assertEqual(reading.original_sha256, digest(condition))
        self.assertEqual(metadata.coverage, "partial")
        self.assertIn("partial_byte_selection", metadata.gaps)
        self.assertEqual(metadata.origin, self.path.as_uri())
        self.assertNotEqual(metadata.source_id, "untrusted-name")
        self.assertEqual(
            [unit.text for unit in reading.units], ["Not approved.\r\nOnly if reviewed.\r\n"]
        )
        location = reading.units[0].location
        assert location is not None
        self.assertEqual(location.container, f"bytes[19:{19 + len(condition)}]")

    def test_selected_codex_attachment_uses_normal_reader_without_admitting_app_state(self) -> None:
        from tedd_knowledge_graph.source_intake import IntakeSelection, prepare_local

        codex_root = self.root / ".codex"
        selected = codex_root / "attachments" / "ad673b11-96ce-4f45-b30e-1e4f2dfb3551" / "brief.txt"
        for directory in (codex_root, codex_root / "attachments", selected.parent):
            source_files.directory(directory)
        payload = b"The worker must not stop while jobs remain.\r\n"
        source_files.write_bytes(selected, payload)
        selection = IntakeSelection(purpose="context", whole_file_reason="Keep the full condition")
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_root)}):
            result = prepare_local(selected, selection, self.metadata, 1024)
            self.assertIsNotNone(result)
            assert result is not None
            self.assertEqual(result[0], payload)
            self.assertEqual(result[1].origin, selected.as_uri())
            self.assertEqual(selected.read_bytes(), payload)
            for relative in (
                "auth.json",
                "config.toml",
                "sessions/brief.txt",
                "attachments/brief.txt",
                "attachments/ad673b11-96ce-4f45-b30e-1e4f2dfb3551/auth.json",
                "attachments/ad673b11-96ce-4f45-b30e-1e4f2dfb3551/nested/brief.txt",
            ):
                with self.subTest(relative=relative):
                    self.assertEqual(selection.skip_reason(codex_root / relative), "excluded_input")
            elsewhere = (
                self.root
                / "unrelated"
                / ".codex"
                / "attachments"
                / selected.parent.name
                / selected.name
            )
            self.assertEqual(selection.skip_reason(elsewhere), "excluded_input")

    def test_same_name_elsewhere_is_not_same_source_and_ranges_are_distinct_artifacts(self) -> None:
        from tedd_knowledge_graph.source_intake import IntakeSelection, prepare_local

        other = self.root / "other"
        other.mkdir()
        other_path = other / self.path.name
        other_path.write_bytes(self.path.read_bytes())
        whole = IntakeSelection(purpose="keep", whole_file_reason="Both conditions are needed")
        first = prepare_local(self.path, whole, self.metadata, 1024)
        second = prepare_local(other_path, whole, self.metadata, 1024)
        partial = prepare_local(
            self.path, IntakeSelection(purpose="context", byte_range=(0, 13)), self.metadata, 1024
        )
        assert first is not None and second is not None and partial is not None
        self.assertNotEqual(first[1].logical_key, second[1].logical_key)
        self.assertEqual(first[1].logical_key, partial[1].logical_key)
        self.assertNotEqual(first[1].artifact_key, partial[1].artifact_key)

    def test_folder_bounds_and_traversal_are_checked_before_reading(self) -> None:
        from tedd_knowledge_graph.source_intake import IntakeSelection, prepare_local

        selected = self.root / "selected"
        selected.mkdir()
        selection = IntakeSelection(
            purpose="keep", whole_file_reason="Required condition", root=selected
        )
        for path in (self.path, selected / ".." / self.path.name):
            with (
                self.subTest(path=path),
                mock.patch.object(
                    source_files,
                    "read_input",
                    side_effect=AssertionError("Outside selection was read"),
                ),
                self.assertRaises(SourceArchiveError),
            ):
                prepare_local(path, selection, self.metadata, 1024)

    def test_selection_limits_and_changed_or_malformed_source_are_not_silently_trimmed(
        self,
    ) -> None:
        from tedd_knowledge_graph.source_intake import IntakeSelection, prepare_local

        for bounds in ((-1, 2), (2, 2), (True, 3), (0, 2048)):
            with self.subTest(bounds=bounds), self.assertRaises(SourceArchiveError):
                prepare_local(
                    self.path,
                    IntakeSelection(purpose="fact", byte_range=bounds),
                    self.metadata,
                    1024,
                )
        for payload in (b"\xff\xfe", b"password=not-a-real-password"):
            self.path.write_bytes(payload)
            with self.subTest(payload=payload), self.assertRaises(SourceArchiveError):
                prepare_local(
                    self.path,
                    IntakeSelection(purpose="fact", byte_range=(0, len(payload))),
                    self.metadata,
                    1024,
                )

    def test_known_cloud_origin_cannot_be_relabelled_by_local_intake(self) -> None:
        from tedd_knowledge_graph.source_intake import IntakeSelection, prepare_local

        metadata = replace(self.metadata, origin="https://docs.google.com/document/d/neutral/edit")
        with self.assertRaises(SourceArchiveError):
            prepare_local(
                self.path,
                IntakeSelection(purpose="keep", whole_file_reason="Needed"),
                metadata,
                1024,
            )

    def test_parent_swap_cannot_read_an_outside_target(self) -> None:
        parent, outside, moved = (self.root / name for name in ("selected", "outside", "moved"))
        parent.mkdir()
        outside.mkdir()
        (parent / "item.txt").write_bytes(b"Allowed original")
        (outside / "item.txt").write_bytes(b"Outside original")
        trial = self.root / "trial"
        try:
            trial.symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("Host does not permit a disposable symlink")
        trial.unlink()
        original = source_files.is_link_or_reparse_point
        swapped = False

        def swap(path: Path) -> bool:
            nonlocal swapped
            result = original(path)
            if path == parent and not swapped:
                swapped = True
                parent.rename(moved)
                parent.symlink_to(outside, target_is_directory=True)
            return result

        with mock.patch.object(source_files, "is_link_or_reparse_point", side_effect=swap):
            try:
                payload = source_files.read_input(parent / "item.txt", 1024)
            except SourceArchiveError:
                pass
            else:
                self.assertEqual(payload, b"Allowed original")
        self.assertTrue(swapped)

    def test_new_identity_groups_formats_but_preserves_legacy_identity_and_manifest_bytes(
        self,
    ) -> None:
        from tedd_knowledge_graph.source_contracts import (
            SourceManifest,
            decode_manifest,
            encode_manifest,
        )

        details = self.metadata.details
        assert details is not None
        first = replace(
            self.metadata, details=replace(details, provider="google", identity_version=2)
        )
        assert first.details is not None
        second = replace(
            first, kind="docx", details=replace(first.details, representation_id="docx")
        )
        legacy = self.metadata
        legacy_other = replace(legacy, kind="docx")
        self.assertEqual(first.logical_key, second.logical_key)
        self.assertNotEqual(first.artifact_key, second.artifact_key)
        self.assertNotEqual(legacy.logical_key, legacy_other.logical_key)
        self.assertNotEqual(first.logical_key, legacy.logical_key)
        for metadata, version in ((legacy, 3), (first, 4)):
            with self.subTest(version=version):
                manifest = SourceManifest(
                    metadata, "1" * 64, 1, "2" * 64, 1, None, format_version=version
                )
                raw = encode_manifest(manifest)
                self.assertEqual(encode_manifest(decode_manifest(raw)), raw)
                self.assertEqual(b'"identity_version"' in raw, version == 4)

    def test_saved_reference_denial_preserves_unrestricted_legacy_and_other_origins(self) -> None:
        from tedd_knowledge_graph.source_mcp import SourceTurn

        SourceTurn().check_retention(self.metadata)  # Legacy origin=None remains usable.
        denied = SourceTurn(local_denials=frozenset({str(self.path)}))
        with self.assertRaises(SourceArchiveError):
            denied.check_retention(self.metadata)  # Ambiguous mapping cannot defeat a refusal.
        with self.assertRaises(SourceArchiveError):
            denied.check_retention(replace(self.metadata, origin=self.path.as_uri()))
        denied.check_retention(replace(self.metadata, origin=(self.root / "other.txt").as_uri()))
        if os.name == "nt":
            remote = Path(r"\\neutral-host\selected\condition.txt")
            remote_metadata = replace(self.metadata, origin=remote.as_uri())
            denied.check_retention(
                remote_metadata
            )  # No network access; canonical URI parsing only.
            with self.assertRaises(SourceArchiveError):
                SourceTurn(local_denials=frozenset({str(remote.parent)})).check_retention(
                    remote_metadata
                )

    def test_identity_isolates_unknown_observations_principals_and_scopes(self) -> None:
        details = self.metadata.details
        assert details is not None
        first = replace(self.metadata, details=replace(details, identity_version=2))
        assert first.details is not None
        for other in (
            replace(first, details=replace(first.details, principal="other-owner")),
            replace(first, scope=replace(first.scope, store_id="other-store")),
            replace(first, scope=replace(first.scope, generation="2")),
            replace(first, scope=replace(first.scope, subject_ids=("entity_other",))),
        ):
            self.assertNotEqual(
                (first.scope.key, first.logical_key), (other.scope.key, other.logical_key)
            )
        unknown = replace(first, identity_known=False)
        self.assertNotEqual(
            unknown.logical_key, replace(unknown, interaction_id="other").logical_key
        )


class SourceIntakeCommandTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional image helper is unavailable")
    def test_location_metadata_requires_restricted_owner_authority_before_review_and_preservation(
        self,
    ) -> None:
        from tests.knowledge_graph.test_source_images import exif_location
        from tests.knowledge_graph.test_source_office import png_chunk, png_image

        plain = png_image(width=2, height=2)
        original = plain[:33] + png_chunk(b"eXIf", exif_location()[6:]) + plain[33:]
        self._owner_metadata_source_flow(original, "restricted")

    @unittest.skipUnless(
        os.environ.get("TEDD_TEST_AV1_VALIDATOR"),
        "optional native AV1 qualification not configured",
    )
    def test_avif_description_metadata_requires_confidential_owner_review(self) -> None:
        from tests.knowledge_graph.test_source_bmff import AVIF_SIX_COLORS

        self._owner_metadata_source_flow(AVIF_SIX_COLORS, "confidential", av1=True)

    @unittest.skipUnless(
        os.environ.get("TEDD_TEST_AV1_VALIDATOR"),
        "optional native AV1 qualification not configured",
    )
    def test_avif_sequence_requires_every_owner_review_and_reopens_exact_saved_frames(self) -> None:
        from tests.knowledge_graph.test_source_bmff import AVIF_SEQUENCE

        self._owner_metadata_source_flow(AVIF_SEQUENCE, "confidential", av1=True, units=4)

    def _owner_metadata_source_flow(
        self, original: bytes, classification: str, *, av1: bool = False, units: int = 1
    ) -> None:
        from contextlib import AbstractContextManager

        from tedd_knowledge_graph.source_contracts import SourceRef
        from tedd_knowledge_graph.source_review import ReviewRendering

        fixture = self.fixture
        capture = fixture._document_args("image", original)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        argv = [
            *capture[1:],
            "--purpose",
            "keep",
            "--whole-file-reason",
            "Selected synthetic image",
        ]
        descriptor = Path(argv[argv.index("--metadata") + 1])
        source = decode_metadata(parse_json(descriptor.read_bytes()))
        assert source.details is not None
        self._start_source_endpoint(av1=av1)
        call, content = self._source_call, self._source_content
        before = self.archive_bytes(), fixture.store.read_bytes()
        refused = call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]})
        self.assertTrue(refused.get("isError"), refused)
        self.assertNotIn(b'"type":"image"', encode(refused))
        self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)

        source_files.write_bytes(
            descriptor,
            encode(
                asdict(replace(source, details=replace(source.details, sensitivity=classification)))
            ),
            overwrite=True,
        )
        fixture.invoke(
            "configure-owner-view",
            "--allow-owner-view",
            "--sensitivity",
            classification,
            *fixture.session,
        )
        viewed: list[str] = []

        def owner_review(
            rendering: ReviewRendering,
            png: bytes,
            _cancelled: object,
            *,
            handoff: AbstractContextManager[None],
        ) -> bool:
            with handoff:
                self.assertEqual(rendering.audience, "owner")
                viewed.append(digest(png))
            return True

        owner = [*argv, "--owner-review"]
        if sys.platform == "darwin":
            self.assert_macos_reader_refusal(
                call(
                    "intake_file",
                    {"argv": [*owner, "--review-only", "--image-unit", "1"]},
                ),
                before,
                includes_boundary_reason=False,
            )
            return
        reviewed_responses: list[JsonObject] = []
        with mock.patch("tedd_knowledge_graph.source_viewer.PrivateViewer") as viewer:
            viewer.return_value.review_image.side_effect = owner_review
            for position in range(1, units + 1):
                reviewed_responses.append(
                    content(
                        call(
                            "intake_file",
                            {"argv": [*owner, "--review-only", "--image-unit", str(position)]},
                        )
                    )
                )
                if position < units:
                    refused = call("intake_file", {"argv": [*owner]})
                    self.assertTrue(refused.get("isError"), refused)
                    self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)
        self.assertEqual(len(viewed), units)
        saved = content(call("intake_file", {"argv": [*owner]}))
        self.assertIn(original, self.archive_bytes().values())
        value = saved["ref"]
        assert isinstance(value, dict)
        ref = SourceRef(
            *(str(value[key]) for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id"))
        )
        self._begin_source_turn("saved-owner-metadata")
        shown_responses: list[JsonObject] = []
        with mock.patch("tedd_knowledge_graph.source_viewer.PrivateViewer") as viewer:
            with mock.patch.object(
                source_files, "read_input", side_effect=AssertionError("reacquired original")
            ):
                for position in range(1, units + 1):
                    shown_responses.append(
                        content(
                            call(
                                "owner_view",
                                {
                                    "argv": [
                                        "--source-uri",
                                        replace(ref, anchor_id=f"u{position}").as_uri(),
                                        "--private-viewer",
                                        "--image",
                                        *fixture.session,
                                    ]
                                },
                            )
                        )
                    )
            self.assertEqual(viewer.return_value.display_rendering.call_count, units)
        for response in (*reviewed_responses, saved, *shown_responses):
            self.assertNotIn(b"metadata_categories", encode(response))
            self.assertNotIn(b"png_base64", encode(response))
        self.assertTrue(
            call("render_image", {"argv": ["--source-uri", ref.as_uri(), *fixture.session]}).get(
                "isError"
            )
        )
        self.assertEqual(fixture.store.read_bytes(), before[1])
        self.assertEqual((fixture.root / "neutral.txt").read_bytes(), original)

    def _start_source_endpoint(self, *, svg: bool = False, av1: bool = False) -> None:
        operations = SourceOperations(
            self.fixture.config,
            reader_python=Path(sys.executable),
            svg_renderer=Path(os.environ["TEDD_TEST_SVG_RENDERER"]) if svg else None,
            svg_font=Path(os.environ["TEDD_TEST_SVG_FONT"]) if svg else None,
            av1_validator=Path(os.environ["TEDD_TEST_AV1_VALIDATOR"]) if av1 else None,
        )
        self._serve(operations)

    def _serve(self, operations: SourceOperations) -> None:
        from tedd_knowledge_graph.source_mcp import SourceMcpServer

        self.addCleanup(operations.close)
        self._source_server = SourceMcpServer(operations)
        self.addCleanup(self._source_server.close)
        self._source_server.dispatch_line(
            b'{"jsonrpc":"2.0","id":0,"method":"initialize","params":{"protocolVersion":"2024-11-05"}}'
        )
        self._begin_source_turn("first")

    def _begin_source_turn(self, turn_id: str) -> None:
        self._source_turn_id = turn_id
        self._source_server.lifecycle.begin(
            {"session_id": "thread", "turn_id": turn_id}, {"threadId": "thread"}
        )

    def _source_response(
        self, name: str, arguments: JsonValue, *, timeout: float = 10
    ) -> JsonObject:
        metadata = {
            "threadId": "thread",
            "callId": name,
            "x-codex-turn-metadata": {
                "thread_id": "thread",
                "session_id": "thread",
                "turn_id": self._source_turn_id,
            },
        }
        self._source_server.lifecycle.acquire(metadata).local_files = frozenset(
            str(self.fixture.root / name) for name in ("neutral.txt", "owner-image.png")
        )
        replies: queue.Queue[JsonObject] = queue.Queue()
        self._source_server.receive_line(
            encode(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": arguments, "_meta": metadata},
                }
            ),
            replies.put,
        )
        response = replies.get(timeout=timeout)
        self.assertTrue(self._source_server._busy.acquire(timeout=5))
        self._source_server._busy.release()
        return response

    def _source_call(self, name: str, arguments: JsonValue, *, timeout: float = 10) -> JsonObject:
        response = self._source_response(name, arguments, timeout=timeout)
        self.assertIn("result", response)
        result = response["result"]
        assert isinstance(result, dict)
        return result

    def _source_content(self, result: JsonObject) -> JsonObject:
        self.assertFalse(result.get("isError", False), result)
        value = result["structuredContent"]
        assert isinstance(value, dict)
        return value

    def test_named_lookup_matches_argv_and_cli_through_scoped_delivery(self) -> None:
        fixture = self.fixture
        fixture._capture_chat_fixture()
        self._start_source_endpoint()
        named: JsonObject = {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
            "source_id": "case",
            "source_version": "v1",
            "query": "CASE",
        }
        argv = [
            *fixture.session,
            "--source-id",
            "case",
            "--source-version",
            "v1",
            "--query",
            "CASE",
        ]
        expected = fixture.invoke("lookup", *argv)
        self.assertTrue(expected["sources"])
        self.assertEqual(
            self._source_content(self._source_call("lookup", {"argv": [*argv]})), expected
        )
        self.assertEqual(self._source_content(self._source_call("lookup", named)), expected)
        unmatched = fixture.invoke("lookup", *fixture.session, "--query", "no-such-case")
        self.assertEqual(unmatched["sources"], [])
        snapshot = expected["snapshot_sha256"]
        assert isinstance(snapshot, str)
        page = self._source_content(
            self._source_call("lookup", {**named, "offset": 1, "snapshot_sha256": snapshot})
        )
        self.assertEqual(
            page, fixture.invoke("lookup", *argv, "--offset", "1", "--snapshot-sha256", snapshot)
        )
        for key in ("query", "source_id", "source_version"):
            with self.subTest(selector=key):
                self.assertEqual(
                    self._source_content(self._source_call("lookup", {**named, key: "--help"}))[
                        "sources"
                    ],
                    [],
                )
        refusals: tuple[tuple[JsonObject, str], ...] = (
            ({"subject_id": ["entity_task", "other"]}, "scope_denied"),
            ({"offset": 1, "snapshot_sha256": "0" * 64}, "capture_incomplete"),
        )
        for changes, expected_code in refusals:
            with self.subTest(changes=changes):
                self.assertEqual(
                    self._source_call("lookup", {**named, **changes})["structuredContent"],
                    {"status": expected_code},
                )

    def test_inspect_named_and_argv_match_cli_and_honor_scope_and_budget(self) -> None:
        fixture = self.fixture
        fixture._capture_chat_fixture()
        self._start_source_endpoint()
        sources = fixture.invoke("lookup", *fixture.session)["sources"]
        assert isinstance(sources, list)
        uri = sources[0]["source_uri"]
        named: JsonObject = {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
            "source_uri": uri,
        }
        argv = [*fixture.session, "--source-uri", uri]
        expected = fixture.invoke("inspect", *argv)
        self.assertTrue(expected["untrusted_source_content"])
        self.assertIn(b"Only if reviewed.", encode(expected))
        self.assertEqual(self._source_content(self._source_call("inspect", named)), expected)
        self.assertEqual(
            self._source_content(self._source_call("inspect", {"argv": [*argv]})), expected
        )
        refused = fixture.invoke("inspect", *argv, "--max-chars", "1", success=False)
        self.assertEqual(refused["status"], "limit_exceeded")
        self.assertEqual(
            self._source_call("inspect", {**named, "max_chars": 1})["structuredContent"], refused
        )
        self.assertEqual(
            self._source_call("inspect", {**named, "subject_id": ["another_project"]})[
                "structuredContent"
            ],
            {"status": "scope_denied"},
        )
        fixture.invoke("restrict", *argv)
        self.assertEqual(
            self._source_call("inspect", named)["structuredContent"], {"status": "scope_denied"}
        )

    @staticmethod
    def _source_read_inputs(uri: str) -> JsonObject:
        return {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
            "source_uri": uri,
        }

    def test_render_image_schema_and_host_helper_boundaries(self) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_intake import IntakeHelpers
        from tedd_knowledge_graph.source_read_requests import RenderImageRequest

        self._start_source_endpoint()
        uri = f"tedd-source://{'a' * 32}/{'b' * 64}/{'c' * 64}#u1"
        named = self._source_read_inputs(uri)
        schema = self._tool_schema("render_image")
        props = schema["properties"]
        assert isinstance(props, dict)
        self.assertEqual(set(props), named.keys() | {"image_rectangle", "image_view", "argv"})
        rect, view, legacy = props["image_rectangle"], props["image_view"], props["argv"]
        assert isinstance(rect, dict) and isinstance(view, dict) and isinstance(legacy, dict)
        self.assertEqual(
            (rect["type"], rect["minItems"], rect["maxItems"], rect["items"]),
            ("array", 4, 4, {"type": "integer"}),
        )
        self.assertEqual(
            (view["enum"], view["default"]), (["presentation", "reconstruction"], "presentation")
        )
        self.assertIs(legacy["deprecated"], True)
        forms = schema["oneOf"]
        assert isinstance(forms, list) and isinstance(forms[0], dict)
        required = forms[0]["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, named)
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(forms[0]["not"], {"required": ["argv"]})
        self.assertIn({"required": ["argv"], "maxProperties": 1}, forms)
        for field in (*named, "argv"):
            spec = props[field]
            assert isinstance(spec, dict)
            if field in ("subject_id", "argv"):
                self.assertEqual((spec["type"], spec["maxItems"]), ("array", 64))
                self.assertEqual(spec["items"], {"type": "string", "maxLength": 8192})
            else:
                self.assertEqual((spec["type"], spec["maxLength"]), ("string", 8192))
        subjects = props["subject_id"]
        assert isinstance(subjects, dict)
        self.assertEqual(subjects["minItems"], 1)
        self.assertEqual(view["type"], "string")
        config = self.fixture.config
        cli = tedd_sources.parser().parse_args(
            [
                "--config",
                str(config),
                "render-image",
                *self.fixture.session,
                "--subject-id",
                "second",
                "--source-uri",
                uri,
            ]
        )
        request = RenderImageRequest.from_named(
            config, {**named, "subject_id": ["entity_task", "second"]}, host_helpers=IntakeHelpers()
        )
        self.assertEqual(request, RenderImageRequest.from_cli(cli))
        self.assertEqual(request.subject_ids, ("entity_task", "second"))
        self.assertEqual((request.image_view, request.image_rectangle), (view["default"], None))
        bad: list[JsonObject] = [{k: v for k, v in named.items() if k != key} for key in named]
        malformed_rectangles: tuple[JsonValue, ...] = (
            None,
            "1,2,3,4",
            [],
            [1, 2, 3],
            [1, 2, 3, 4, 5],
            [0, 0, True, 1],
            [1, 2, "3", 4],
            [1, 2, 3.5, 4],
        )
        for value in malformed_rectangles:
            bad.append({**named, "image_rectangle": value})
        bad.extend(
            [
                {**named, "image_view": None},
                {**named, "image_view": "other"},
                {**named, "source_uri": 12},
                {**named, "argv": []},
                {**named, "config": "other"},
            ]
        )
        for helper in ("reader_python", "av1_validator", "svg_renderer", "svg_font"):
            bad.append({**named, helper: "caller"})
            argv = [
                *self.fixture.session,
                "--source-uri",
                uri,
                "--" + helper.replace("_", "-"),
                "caller",
            ]
            with self.subTest(argv_helper=helper):
                self.assertEqual(
                    self._source_call("render_image", {"argv": [*argv]})["structuredContent"],
                    {"status": "scope_denied"},
                )
        for args in bad:
            with self.subTest(arguments=args):
                self.assertEqual(
                    self._source_call("render_image", args)["structuredContent"],
                    {"status": "invalid_request"},
                )

    def test_render_image_rejects_empty_reversed_and_negative_crops(self) -> None:
        self._start_source_endpoint()
        uri = f"tedd-source://{'a' * 32}/{'b' * 64}/{'c' * 64}#u1"
        expected = {"status": "invalid_request"}
        for coords in ((-1, 0, 2, 1), (0, -1, 2, 1), (0, 0, 0, 1), (0, 0, 1, 0), (0, 2, 1, 1)):
            with self.subTest(rectangle=coords):
                flags = [
                    *self.fixture.session,
                    "--source-uri",
                    uri,
                    "--image-rectangle",
                    *map(str, coords),
                ]
                self.assertEqual(
                    self.fixture.invoke("render-image", *flags, success=False), expected
                )
                forms: tuple[JsonObject, ...] = (
                    {"argv": [*flags]},
                    {**self._source_read_inputs(uri), "image_rectangle": [*coords]},
                )
                for form in forms:
                    self.assertEqual(
                        self._source_call("render_image", form)["structuredContent"], expected
                    )

    def test_render_image_overview_matches_cli_through_the_isolated_reader(self) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_contracts import SourceRef

        from tests.knowledge_graph.test_source_reader_contracts import PNG, _image_response
        from tests.knowledge_graph.test_source_reader_integration import ContractReader

        fixture = self.fixture
        capture = fixture._document_args("image", PNG)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        reader = ContractReader()
        self._serve(SourceOperations(fixture.config, reader=reader))
        intake = [
            *capture[1:],
            "--purpose",
            "keep",
            "--whole-file-reason",
            "Keep this synthetic image",
        ]
        reviewed = self._source_content(
            self._source_call(
                "intake_file", {"argv": [*intake, "--review-only", "--image-unit", "1"]}
            )
        )
        self._source_content(
            self._source_call("acknowledge_review", {"review_id": reviewed["review_id"]})
        )
        saved = self._source_content(self._source_call("intake_file", {"argv": [*intake]}))["ref"]
        assert isinstance(saved, dict)
        uri = SourceRef(
            *(str(saved[k]) for k in ("archive_id", "scope_id", "manifest_sha256", "anchor_id"))
        ).as_uri()
        flags = ["--source-uri", uri, *fixture.session]
        named = self._source_read_inputs(uri)
        self._begin_source_turn("render")
        with mock.patch.object(
            tedd_sources, "host_reading_response", return_value=_image_response(rendered=True)
        ):
            args = tedd_sources.parser().parse_args(
                ["--config", str(fixture.config), "render-image", *flags]
            )
            expected = tedd_sources.execute_cli(args)
        image = {"type": "image", "mimeType": "image/png", "data": expected.pop("png_base64")}
        reply = self._source_call("render_image", named)
        self.assertEqual(reply, self._source_call("render_image", {"argv": [*flags]}))
        self.assertEqual(self._source_content(reply), expected)
        self.assertEqual(expected["original_sha256"], digest(PNG))
        blocks = reply["content"]
        assert isinstance(blocks, list)
        self.assertIn(image, blocks)
        unsupported: tuple[JsonObject, ...] = (
            {**named, "image_view": "reconstruction"},
            {"argv": [*flags, "--image-view", "reconstruction"]},
            {**named, "image_rectangle": [0, 0, 1, 1]},
        )
        for form in unsupported:
            with self.subTest(arguments=form):
                self.assertEqual(
                    self._source_call("render_image", form)["structuredContent"],
                    {"status": "capability_unavailable"},
                )

        def cancel_after_read(event: threading.Event | None) -> None:
            assert event is not None
            event.set()

        reader.after_read = cancel_after_read
        forms: tuple[tuple[str, JsonObject], ...] = (("named", named), ("argv", {"argv": [*flags]}))
        for label, form in forms:
            with self.subTest(cancelled=label):
                self._begin_source_turn(label)
                denied = self._source_call("render_image", form)
                self.assertEqual(denied["structuredContent"], {"status": "scope_denied"})
                self.assertEqual(
                    denied["content"], [{"type": "text", "text": '{"status":"scope_denied"}'}]
                )

    def test_render_image_distinguishes_caller_uri_scope_and_stored_damage(self) -> None:
        fixture = self.fixture
        fixture._capture_chat_fixture()
        self._start_source_endpoint()
        entries = fixture.invoke("lookup", *fixture.session)["sources"]
        assert isinstance(entries, list)
        uri = entries[0]["source_uri"]
        ref = parse_source_uri(uri)

        def check(selected: str, status: str) -> None:
            argv = [*fixture.session, "--source-uri", selected]
            expected = {"status": status}
            self.assertEqual(fixture.invoke("render-image", *argv, success=False), expected)
            forms: tuple[JsonObject, JsonObject] = (
                {"argv": [*argv]},
                self._source_read_inputs(selected),
            )
            for arguments in forms:
                with self.subTest(uri=selected, status=status, form=list(arguments)):
                    result = self._source_call("render_image", arguments)
                    self.assertEqual(result["structuredContent"], expected)
                    self.assertEqual(
                        result["content"], [{"type": "text", "text": encode(expected).decode()}]
                    )

        wrong_task = {**self._source_read_inputs(uri), "task_id": "other-task"}
        denied = self._source_call("render_image", wrong_task)
        self.assertEqual(denied["structuredContent"], {"status": "scope_denied"})
        self.assertEqual(denied["content"], [{"type": "text", "text": '{"status":"scope_denied"}'}])
        check("bad-uri", "invalid_request")
        check(replace(ref, scope_id="0" * 64).as_uri(), "scope_denied")
        check(uri, "source_unavailable")  # An intact chat unit has no pixels.
        manifest = next(fixture.archive_root.rglob(ref.manifest_sha256))
        source_files.write_bytes(manifest, b"damaged synthetic manifest", overwrite=True)
        check(uri, "source_corrupt")

    def test_larger_inspect_budget_includes_later_source_units(self) -> None:
        fixture = self.fixture
        marker = b"Decision in the last paragraph."
        arguments = fixture._document_args(payload=b"One ordinary line.\n" * 800 + marker)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        fixture.invoke(*arguments)
        sources = fixture.invoke("lookup", *fixture.session)["sources"]
        assert isinstance(sources, list)
        uri = sources[0]["source_uri"]

        default = fixture.invoke("inspect", "--source-uri", uri, *fixture.session)
        self.assertNotIn(marker, encode(default))
        self._start_source_endpoint()
        expanded = self._source_content(
            self._source_call(
                "inspect",
                {
                    "consumer_id": "consumer",
                    "producer_agent_id": "agent",
                    "task_id": "task",
                    "producer_run_id": "run",
                    "subscription_id": "subscription",
                    "subject_id": ["entity_task"],
                    "source_uri": uri,
                    "max_chars": 24000,
                },
            )
        )
        self.assertIn(marker, encode(expanded))
        self.assertEqual(expanded["remaining_units"], 0)

    def test_inspect_reports_bad_caller_inputs_in_all_three_forms(self) -> None:
        fixture = self.fixture
        fixture._capture_chat_fixture()
        self._start_source_endpoint()
        sources = fixture.invoke("lookup", *fixture.session)["sources"]
        assert isinstance(sources, list)
        uri = sources[0]["source_uri"]
        assert isinstance(uri, str)
        named: JsonObject = {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
            "source_uri": uri,
        }
        for field, value in (
            ("max_chars", 0),
            ("max_chars", -1),
            ("max_chars", 48001),
            ("source_uri", "bad-uri"),
        ):
            with self.subTest(field=field, value=value):
                argv = [
                    *fixture.session,
                    "--source-uri",
                    str(value) if field == "source_uri" else uri,
                ]
                if field == "max_chars":
                    argv.extend(["--max-chars", str(value)])
                self.assertEqual(
                    fixture.invoke("inspect", *argv, success=False)["status"], "invalid_request"
                )
                forms: tuple[JsonObject, JsonObject] = ({"argv": [*argv]}, {**named, field: value})
                for arguments in forms:
                    self.assertEqual(
                        self._source_call("inspect", arguments)["structuredContent"],
                        {"status": "invalid_request"},
                    )

    def _tool_schema(self, name: str) -> JsonObject:
        response = self._source_server.dispatch_line(
            b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
        )
        assert response is not None and isinstance(response["result"], dict)
        tools = response["result"]["tools"]
        assert isinstance(tools, list)
        schema = next(
            tool["inputSchema"] for tool in tools if isinstance(tool, dict) and tool["name"] == name
        )
        assert isinstance(schema, dict)
        return schema

    def test_inspect_advertises_its_fields_and_refuses_malformed_named_requests(self) -> None:
        self._start_source_endpoint()
        schema = self._tool_schema("inspect")
        named: JsonObject = {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
            "source_uri": f"tedd-source://{'a' * 32}/{'b' * 64}/{'c' * 64}#u1",
        }
        props = schema["properties"]
        assert isinstance(props, dict)
        self.assertEqual(set(props), named.keys() | {"max_chars", "argv"})
        budget, argv = props["max_chars"], props["argv"]
        assert isinstance(budget, dict) and isinstance(argv, dict)
        self.assertEqual(budget["type"], "integer")
        self.assertEqual(budget["default"], 12000)
        self.assertEqual((budget["minimum"], budget["maximum"]), (1, 48000))
        self.assertIs(argv["deprecated"], True)
        alternatives = schema["oneOf"]
        assert isinstance(alternatives, list)
        named_form = next(form for form in alternatives if isinstance(form, dict) and "not" in form)
        required = named_form["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, named)
        malformed: list[JsonObject] = [
            {k: v for k, v in named.items() if k != missing} for missing in named
        ]
        for key, value in (
            ("source_uri", 1),
            ("source_uri", "x" * 8193),
            ("max_chars", True),
            ("max_chars", "12000"),
            ("subject_id", "entity_task"),
            ("subject_id", []),
            ("config", "unowned"),
            ("argv", []),
        ):
            malformed.append({**named, key: value})
        for arguments in malformed:
            with self.subTest(arguments=list(arguments)):
                self.assertEqual(
                    self._source_call("inspect", arguments)["structuredContent"],
                    {"status": "invalid_request"},
                )

    def test_lookup_withholds_prepared_results_after_consumer_rebind(self) -> None:
        import knowledge_graph_v4 as v4

        self.fixture._capture_chat_fixture()
        self._start_source_endpoint()
        operation = self._source_server._operation
        prepared: list[JsonValue] = []

        def rebind(command: str, arguments: list[str] | JsonObject, turn: SourceTurn) -> JsonObject:
            result = operation(command, arguments, turn)
            prepared.append(result["sources"])
            with v4.open_store(self.fixture.store) as store:
                store.rebind_consumer(
                    "consumer", task_id="task", expected_old_agent_id="agent", new_agent_id="other"
                )
            return result

        with mock.patch.object(self._source_server, "_operation", side_effect=rebind):
            result = self._source_call("lookup", {"argv": [*self.fixture.session]})
        self.assertTrue(prepared[0])
        self.assertIs(result["isError"], True)
        self.assertEqual(result["structuredContent"], {"status": "scope_denied"})
        self.assertEqual(result["content"], [{"type": "text", "text": '{"status":"scope_denied"}'}])

    def test_lookup_advertises_and_validates_both_input_shapes(self) -> None:
        self._start_source_endpoint()
        schema = self._tool_schema("lookup")
        assert isinstance(schema, dict) and isinstance(schema["properties"], dict)
        props = schema["properties"]
        required: JsonObject = {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
        }
        self.assertEqual(
            set(props),
            required.keys()
            | {"source_id", "source_version", "query", "offset", "snapshot_sha256", "argv"},
        )
        alternatives = schema["oneOf"]
        assert isinstance(alternatives, list)
        self.assertIn({"required": ["argv"], "maxProperties": 1}, alternatives)
        named_form = next(form for form in alternatives if isinstance(form, dict) and "not" in form)
        named_required = named_form["required"]
        assert isinstance(named_required, list)
        self.assertCountEqual(named_required, required)
        self.assertEqual(named_form["not"], {"required": ["argv"]})
        self.assertIs(schema["additionalProperties"], False)
        for name, field in props.items():
            with self.subTest(field=name):
                assert isinstance(field, dict)
                if name in {"subject_id", "argv"}:
                    self.assertEqual(field["type"], "array")
                    self.assertEqual(field["items"], {"type": "string", "maxLength": 8192})
                    self.assertEqual(field["maxItems"], 64)
                else:
                    self.assertEqual(field["type"], "integer" if name == "offset" else "string")
        assert isinstance(props["argv"], dict)
        self.assertIs(props["argv"]["deprecated"], True)
        for size, expected_status in ((64, "scope_denied"), (65, "invalid_request")):
            with self.subTest(subject_count=size):
                subjects: list[JsonValue] = [f"outside_{i}" for i in range(size)]
                reply = self._source_call("lookup", {**required, "subject_id": subjects})
                self.assertEqual(reply["structuredContent"], {"status": expected_status})
        malformed: list[JsonObject] = [
            {k: v for k, v in required.items() if k != missing} for missing in required
        ]
        for name in props.keys() - {"argv", "subject_id", "offset"}:
            malformed.append({**required, name: 1})
        invalid_fields: tuple[tuple[str, JsonValue], ...] = (
            ("subject_id", []),
            ("subject_id", "entity_task"),
            ("subject_id", [1]),
            ("offset", True),
            ("offset", "0"),
            ("source_id", None),
            ("query", "x" * 8193),
            ("config", "another-file"),
            ("argv", []),
        )
        for key, value in invalid_fields:
            malformed.append({**required, key: value})
        for arguments in malformed:
            with self.subTest(keys=set(arguments)):
                result = self._source_call("lookup", arguments)
                self.assertEqual(result["structuredContent"], {"status": "invalid_request"})

    def test_check_memory_schema_and_named_argument_errors(self) -> None:
        import knowledge_graph
        from tedd_knowledge_graph.source_read_requests import CheckMemoryRequest

        self._start_source_endpoint()
        named: JsonObject = {
            "id": "claim",
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
        }
        schema = self._tool_schema("check_memory")
        fields = schema["properties"]
        assert isinstance(fields, dict)
        types = dict.fromkeys(named, "string")
        types.update(
            subject_id="array",
            argv="array",
            revision="integer",
            max_chars="integer",
            max_versions="integer",
        )
        self.assertEqual(set(fields), set(types))
        for key, expected_type in types.items():
            with self.subTest(field=key):
                field = fields[key]
                assert isinstance(field, dict)
                self.assertEqual(field["type"], expected_type)
                if expected_type == "array":
                    items = field["items"]
                    assert isinstance(items, dict)
                    self.assertEqual(items["type"], "string")
        alternatives = schema["oneOf"]
        assert isinstance(alternatives, list)
        self.assertIn({"required": ["argv"], "maxProperties": 1}, alternatives)
        named_form = next(form for form in alternatives if isinstance(form, dict) and "not" in form)
        required = named_form["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, named)
        self.assertEqual(named_form["not"], {"required": ["argv"]})

        config = self.fixture.config
        cli_args = knowledge_graph.build_parser().parse_args(
            ["--config", str(config), "source-evidence", "--id", "claim", *self.fixture.session]
        )
        request = CheckMemoryRequest.from_cli(cli_args)
        self.assertEqual(CheckMemoryRequest.from_named(config, named), request)
        self.assertEqual(
            (request.revision, request.max_chars, request.max_versions), (None, 12_000, 5)
        )
        for key, low, high, default in (
            ("max_chars", 201, 48_000, request.max_chars),
            ("max_versions", 1, 5, request.max_versions),
        ):
            limits = fields[key]
            assert isinstance(limits, dict)
            self.assertEqual(
                (limits["minimum"], limits["maximum"], limits["default"]), (low, high, default)
            )
        for args in (
            {k: v for k, v in named.items() if k != "id"},
            {**named, "revision": True},
            {**named, "max_chars": None},
            {**named, "max_versions": "5"},
            {**named, "extra": 1},
            {**named, "argv": []},
        ):
            with self.subTest(args=args):
                self.assertEqual(
                    self._source_call("check_memory", args)["structuredContent"],
                    {"status": "invalid_request"},
                )

    @staticmethod
    def _binding_inputs(packet: str = "packet.json") -> JsonObject:
        return {
            "input": packet,
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "discovery_kind": "verification",
            "based_on_watermark": 1,
            "source_subscription_id": "subscription",
            "source_subject_id": ["entity_task"],
        }

    def test_bind_memory_advertises_graph_capture_fields_and_flag_alternative(self) -> None:
        import knowledge_graph

        self._start_source_endpoint()
        schema = self._tool_schema("bind_memory")
        props = schema["properties"]
        assert isinstance(props, dict)
        parser = knowledge_graph.build_parser()
        commands = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        actions = {
            a.dest: a
            for a in commands.choices["capture"]._actions
            if a.dest
            not in {"help", "store", "mode", "project", "expect_plan_token", "expect_absent"}
        }
        self.assertEqual(props.keys(), actions.keys() | {"argv"})
        self.assertIs(schema["additionalProperties"], False)
        alternatives = schema["oneOf"]
        assert isinstance(alternatives, list)
        (named,) = [
            alt
            for alt in alternatives
            if isinstance(alt, dict) and alt.get("not") == {"required": ["argv"]}
        ]
        required = named["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, self._binding_inputs())
        for key in self._binding_inputs():
            field = props[key]
            assert isinstance(field, dict)
            self.assertTrue(field.get("description"), key)
        self.assertIn({"required": ["argv"], "maxProperties": 1}, alternatives)
        assert isinstance(props["argv"], dict)
        self.assertIs(props["argv"]["deprecated"], True)
        for name in ("input", "plan_output", "expect_plan_file"):
            path = props[name]
            assert isinstance(path, dict)
            self.assertEqual((path["minLength"], path["maxLength"]), (1, 4096))
            self.assertEqual(path["pattern"], r"^[^\u0000]+$")
        for name, action in actions.items():
            field = props[name]
            assert isinstance(field, dict)
            with self.subTest(field=name):
                if isinstance(action, argparse._AppendAction):
                    self.assertEqual(field["type"], "array")
                    items = field["items"]
                    assert isinstance(items, dict)
                    self.assertEqual((items["type"], items["maxLength"]), ("string", 8192))
                    if name == "source_subject_id":
                        self.assertEqual(field["minItems"], 1)
                    self.assertEqual(field["maxItems"], 64)
                elif isinstance(action, argparse._StoreTrueAction):
                    self.assertEqual(field["type"], "boolean")
                    self.assertIs(field["default"], action.default)
                else:
                    self.assertEqual(field["type"], "integer" if action.type is int else "string")
                if field["type"] == "string" and name not in {
                    "input",
                    "plan_output",
                    "expect_plan_file",
                }:
                    self.assertEqual(field["maxLength"], 8192)
                if name == "based_on_watermark":
                    self.assertEqual(field["minimum"], 0)
                if action.choices:
                    choices = field["enum"]
                    assert isinstance(choices, list)
                    self.assertCountEqual(choices, action.choices)

    def test_bind_memory_defaults_and_option_values_match_the_cli_parser(self) -> None:
        ops = SourceOperations(self.fixture.config)
        turn = SourceTurn()
        minimal = self._binding_inputs()
        required_flags = [
            "--input=packet.json",
            "--consumer-id=consumer",
            "--producer-agent-id=agent",
            "--task-id=task",
            "--producer-run-id=run",
            "--discovery-kind=verification",
            "--based-on-watermark=1",
            "--source-subscription-id=subscription",
            "--source-subject-id=entity_task",
        ]
        populated: JsonObject = {
            **minimal,
            "dry_run": False,
            "handoff": True,
            "handoff_prompt_id": "prompt_binding",
            "expect_watermark": 0,
            "allow_replace": True,
            "allow_redirect": True,
            "expect_revision": ["claim_a=1", "claim_b=2"],
            "parent_task_id": "--project",
            "source_subject_id": ["entity_task", "entity_other"],
        }
        for fields, flags in (
            (minimal, required_flags),
            (
                populated,
                [
                    *required_flags,
                    "--handoff",
                    "--handoff-prompt-id=prompt_binding",
                    "--expect-watermark=0",
                    "--allow-replace",
                    "--allow-redirect",
                    "--expect-revision=claim_a=1",
                    "--expect-revision=claim_b=2",
                    "--parent-task-id=--project",
                    "--source-subject-id=entity_other",
                ],
            ),
        ):
            with self.subTest(fields=tuple(fields)):
                self.assertEqual(
                    ops._request("capture", fields, turn), ops._parse("capture", flags)
                )

    def test_bind_memory_rejects_malformed_named_calls(self) -> None:
        self._start_source_endpoint()
        valid = self._binding_inputs()
        for key in valid:
            with self.subTest(missing=key):
                arguments = {k: v for k, v in valid.items() if k != key}
                reply = self._source_call("bind_memory", arguments)
                self.assertEqual(reply["structuredContent"], {"status": "invalid_request"})
        invalid_fields: tuple[JsonObject, ...] = (
            {"input": ""},
            {"input": "packet\x00.json"},
            {"input": None},
            {"input": "x" * 4097},
            {"plan_output": ""},
            {"expect_plan_file": "plan\x00.json"},
            {"consumer_id": "x" * 8193},
            {"consumer_id": 7},
            {"task_id": ""},
            {"expect_watermark": True},
            {"based_on_watermark": "1"},
            {"based_on_watermark": -1},
            {"source_subject_id": "entity_task"},
            {"source_subject_id": []},
            {"source_subject_id": [""]},
            {"expect_revision": ["x"] * 65},
            {"expect_revision": [1]},
            {"allow_replace": 1},
            {"authority_ceiling": "unknown"},
            {"discovery_kind": "unknown"},
            {"mode": "review_safe"},
            {"project": False},
            {"expect_absent": []},
            {"expect_plan_token": "synthetic"},
            {"store": "elsewhere"},
            {"config": "elsewhere"},
            {"argv": []},
            {"reader_python": "elsewhere"},
        )
        for override in invalid_fields:
            with self.subTest(override=override):
                reply = self._source_call("bind_memory", {**valid, **override})
                self.assertEqual(reply["structuredContent"], {"status": "invalid_request"})

    def _start_binding_fixture(self) -> tuple[SourceRef, JsonObject, list[str]]:
        from tests.knowledge_graph.test_source_host import SourceHostTests

        fixture = self.fixture
        fixture._capture_chat_fixture()
        self._start_source_endpoint()
        sources = fixture.invoke("lookup", *fixture.session)["sources"]
        assert isinstance(sources, list)
        ref = parse_source_uri(sources[0]["source_uri"])
        packet = SourceHostTests._memory_packet(ref)
        packet_path = fixture.root / "packet.json"
        source_files.write_bytes(packet_path, encode(packet))
        named: JsonObject = {
            **self._binding_inputs(str(packet_path)),
            "authority_ceiling": "validated_structured_candidate",
        }
        flags = [
            "--input",
            str(packet_path),
            "--consumer-id=consumer",
            "--producer-agent-id=agent",
            "--task-id=task",
            "--producer-run-id=run",
            "--discovery-kind=verification",
            "--based-on-watermark=1",
            "--source-subscription-id=subscription",
            "--source-subject-id=entity_task",
            "--authority-ceiling=validated_structured_candidate",
        ]
        return ref, named, flags

    def test_bind_memory_returns_actionable_capture_refusals(self) -> None:
        import knowledge_graph_v4 as v4
        import knowledge_graph_v4_cli as graph_cli

        from tests.knowledge_graph.test_source_host import SourceHostTests

        ref, named, flags = self._start_binding_fixture()
        fixture = self.fixture
        plan = fixture.root / "reviewed.json"
        preview = self._source_content(
            self._source_call("bind_memory", {**named, "dry_run": True, "plan_output": str(plan)})
        )
        saved_plan = plan.read_bytes()
        fingerprint = preview["fingerprint"]
        assert isinstance(fingerprint, str)
        missing = str(fixture.root / "no-such-packet.json")
        bad_packet = fixture.root / "invalid-packet.json"
        packet = SourceHostTests._memory_packet(ref)
        packet["claims"] = "not a collection"
        source_files.write_bytes(bad_packet, encode(packet))
        cases: tuple[tuple[JsonObject, list[str], str], ...] = (
            (
                {"dry_run": True, "input": str(bad_packet)},
                ["--dry-run", "--input", str(bad_packet)],
                "invalid_request",
            ),
            (
                {"expect_fingerprint": fingerprint, "expect_plan_file": missing},
                ["--expect-fingerprint", fingerprint, "--expect-plan-file", missing],
                "source_unavailable",
            ),
            ({}, [], "review_required"),
            (
                {"expect_fingerprint": fingerprint},
                ["--expect-fingerprint", fingerprint],
                "review_required",
            ),
            (
                {"expect_fingerprint": "stale", "expect_plan_file": str(plan)},
                ["--expect-fingerprint", "stale", "--expect-plan-file", str(plan)],
                "review_required",
            ),
            (
                {"dry_run": True, "expect_watermark": 123456},
                ["--dry-run", "--expect-watermark", "123456"],
                "review_required",
            ),
            (
                {"dry_run": True, "plan_output": str(plan)},
                ["--dry-run", "--plan-output", str(plan)],
                "source_unavailable",
            ),
            (
                {"dry_run": True, "input": missing},
                ["--dry-run", "--input", missing],
                "source_unavailable",
            ),
            (
                {"dry_run": True, "producer_agent_id": "another_agent"},
                ["--dry-run", "--producer-agent-id", "another_agent"],
                "scope_denied",
            ),
            ({"dry_run": True, "handoff": True}, ["--dry-run", "--handoff"], "invalid_request"),
            (
                {"handoff": True, "handoff_prompt_id": "invalid prompt"},
                ["--handoff", "--handoff-prompt-id", "invalid prompt"],
                "invalid_request",
            ),
            (
                {"dry_run": True, "based_on_watermark": 123456},
                ["--dry-run", "--based-on-watermark", "123456"],
                "invalid_request",
            ),
            (
                {"dry_run": True, "input": missing, "source_subscription_id": "unselected"},
                ["--dry-run", "--input", missing, "--source-subscription-id", "unselected"],
                "scope_denied",
            ),
            (
                {"dry_run": True, "input": "no\x00file"},
                ["--dry-run", "--input", "no\x00file"],
                "invalid_request",
            ),
        )
        for changes, extra_flags, status in cases:
            forms: tuple[JsonObject, JsonObject] = (
                {**named, **changes},
                {"argv": [*flags, *extra_flags]},
            )
            for form in forms:
                with self.subTest(changes=changes, argv="argv" in form):
                    result = self._source_call("bind_memory", form)
                    self.assertIs(result["isError"], True)
                    self.assertEqual(result["structuredContent"], {"status": status})
                    self.assertNotIn(str(fixture.root), str(result["content"]))
        result = self._source_call(
            "bind_memory",
            {"argv": [*flags, "--dry-run", "--store", str(fixture.root / "other.sqlite3")]},
        )
        self.assertEqual(result["structuredContent"], {"status": "invalid_request"})
        with mock.patch.object(
            graph_cli, "_write_plan_file", side_effect=OSError("private detail")
        ):
            result = self._source_call(
                "bind_memory", {**named, "dry_run": True, "plan_output": str(plan)}
            )
            self.assertEqual(result["structuredContent"], {"status": "source_unavailable"})
            self.assertNotIn("private detail", str(result["content"]))
        unexpected = ValueError("unexpected backend failure")
        with mock.patch.object(graph_cli, "handle_v4_command", side_effect=unexpected):
            with self.assertRaises(ValueError) as caught:
                self._source_server._operation("capture", {**named, "dry_run": True}, SourceTurn())
        self.assertIs(caught.exception, unexpected)
        self.assertEqual(plan.read_bytes(), saved_plan)
        with v4.open_store(fixture.store, readonly=True) as store:
            self.assertEqual(store.current_claims(("approval",)), [])

    def test_bind_memory_rejects_unnamed_packet_records_before_saving(self) -> None:
        import knowledge_graph_v4 as v4

        from tests.knowledge_graph.test_source_host import SourceHostTests

        ref, named, flags = self._start_binding_fixture()
        packet_path = self.fixture.root / "packet.json"
        forms: tuple[JsonObject, ...] = (
            {**named, "dry_run": True},
            {"argv": [*flags, "--dry-run"]},
        )
        with v4.open_store(self.fixture.store, readonly=True) as store:
            initial_watermark = store.watermark
        for collection, record in (
            (
                "claims",
                {"surface_id": "approval", "value": "Approved", "subject_refs": ["entity_task"]},
            ),
            ("entities", {"ref": "new_project", "type": "project"}),
            ("observations", {"value": "Approved", "entity_refs": ["entity_task"]}),
        ):
            packet = SourceHostTests._memory_packet(ref)
            packet[collection] = [record]
            source_files.write_bytes(packet_path, encode(packet), overwrite=True)
            for form in forms:
                with self.subTest(collection=collection, argv="argv" in form):
                    result = self._source_call("bind_memory", form)
                    self.assertEqual(result["structuredContent"], {"status": "invalid_request"})
                    self.assertIs(result["isError"], True)
        with v4.open_store(self.fixture.store, readonly=True) as store:
            self.assertEqual(store.watermark, initial_watermark)

    def test_bind_memory_reply_failure_after_apply_keeps_one_committed_claim(self) -> None:
        import knowledge_graph_v4 as v4
        import knowledge_graph_v4_integration as integration

        _, named, flags = self._start_binding_fixture()
        plan = str(self.fixture.root / "signed.json")
        preview = self._source_content(
            self._source_call("bind_memory", {**named, "dry_run": True, "plan_output": plan})
        )
        fingerprint = preview["fingerprint"]
        assert isinstance(fingerprint, str)
        with mock.patch.object(
            integration, "sanitize_review_safe_value", side_effect=RuntimeError("private detail")
        ):
            response = self._source_response(
                "bind_memory",
                {**named, "expect_plan_file": plan, "expect_fingerprint": fingerprint},
            )
        with v4.open_store(self.fixture.store, readonly=True) as store:
            self.assertEqual(len(store.current_claims(("approval",))), 1)
            committed = store.watermark
        error = response.get("error")
        self.assertIsInstance(error, dict, response)
        assert isinstance(error, dict)
        self.assertEqual(error["code"], -32603)
        self.assertNotIn("private detail", str(response))
        replay = self._source_call(
            "bind_memory",
            {"argv": [*flags, "--expect-plan-file", plan, "--expect-fingerprint", fingerprint]},
        )
        self.assertEqual(self._source_content(replay)["status"], "duplicate")
        with v4.open_store(self.fixture.store, readonly=True) as store:
            self.assertEqual(store.watermark, committed)

    def test_bind_memory_named_and_argv_match_graph_preview_and_reviewed_apply(self) -> None:
        import knowledge_graph_v4 as v4
        from tedd_knowledge_graph import handoff_receipts

        ref, named, flags = self._start_binding_fixture()
        fixture = self.fixture
        plan = fixture.root / "plan.json"
        preview = fixture.invoke(
            "capture", *flags, "--dry-run", script=fixture.cli.with_name("knowledge_graph.py")
        )
        call, content = self._source_call, self._source_content
        previews: tuple[JsonObject, ...] = (
            {"argv": [*flags, "--dry-run", "--mode", "review_safe"]},
            {**named, "dry_run": True},
        )
        for form in previews:
            with self.subTest(preview=tuple(form)):
                self.assertEqual(content(call("bind_memory", form)), preview)
        denied: tuple[JsonObject, ...] = (
            {**named, "dry_run": True, "source_subject_id": ["entity_task", "another_task"]},
            {"argv": [*flags, "--dry-run", "--source-subject-id", "another_task"]},
            {"argv": [*flags, "--dry-run", "--mode", "operator_full"]},
            {**named, "dry_run": True, "input": "-"},
            {**named, "dry_run": True, "source_subscription_id": "unselected"},
        )
        for arguments in denied:
            with self.subTest(denied=arguments):
                result = call("bind_memory", arguments)
                self.assertEqual(result["structuredContent"], {"status": "scope_denied"})
        manifest = next(fixture.archive_root.rglob(ref.manifest_sha256))
        original = manifest.read_bytes()
        source_files.write_bytes(manifest, b"damaged synthetic manifest", overwrite=True)
        for form in previews:
            with self.subTest(damaged_manifest=tuple(form)):
                refused = call("bind_memory", form)
                self.assertEqual(refused["structuredContent"], {"status": "source_corrupt"})
        source_files.write_bytes(manifest, original, overwrite=True)
        reviewed = content(
            call("bind_memory", {**named, "dry_run": True, "plan_output": str(plan)})
        )
        self.assertEqual(reviewed["fingerprint"], preview["fingerprint"])
        with v4.open_store(fixture.store, readonly=True) as store:
            self.assertEqual(store.current_claims(("approval",)), [])
        with mock.patch.object(
            handoff_receipts, "handoff_directory", return_value=fixture.root / "handoffs"
        ):
            applied = content(
                call(
                    "bind_memory",
                    {
                        **named,
                        "expect_fingerprint": reviewed["fingerprint"],
                        "expect_plan_file": str(plan),
                        "handoff": True,
                        "handoff_prompt_id": "prompt_binding",
                    },
                )
            )
        receipt = applied["handoff_receipt"]
        assert isinstance(receipt, dict)
        self.assertEqual(receipt["status"], "verified")
        self.assertEqual(receipt["prompt_id"], "prompt_binding")
        self.assertEqual((applied["status"], applied["stage"]), ("captured", "bound"))
        with v4.open_store(fixture.store, readonly=True) as store:
            (claim,) = store.current_claims(("approval",))
        self.assertEqual(
            applied["bound_memories"],
            [{"stage": "bound", "ref": asdict(ref), "memory_id": claim["record_id"]}],
        )

    def test_memory_tools_report_malformed_arguments_as_invalid_requests(self) -> None:
        self._start_source_endpoint()
        for tool, option in (
            ("bind_memory", "--based-on-watermark"),
            ("check_memory", "--revision"),
        ):
            cases: tuple[JsonValue, ...] = (
                None,
                {"argv": "bad"},
                {"argv": []},
                {"argv": [option, "bad-int"]},
            )
            for arguments in cases:
                with self.subTest(tool=tool, arguments=arguments):
                    result = self._source_call(tool, arguments)
                    self.assertTrue(result["isError"])
                    self.assertEqual(result["structuredContent"], {"status": "invalid_request"})

    def test_source_tools_report_malformed_argv_as_invalid_request(self) -> None:
        self._start_source_endpoint()
        cases: tuple[tuple[str, str, JsonValue], ...] = (
            ("lookup", "non-object arguments", None),
            ("intake_file", "missing argv", {}),
            ("lookup", "extra property", {"argv": [], "extra": True}),
            ("intake_file", "non-list argv", {"argv": "bad"}),
            ("lookup", "non-string item", {"argv": [1]}),
            ("intake_file", "too many items", {"argv": ["x"] * 65}),
            ("lookup", "overlong item", {"argv": ["x" * 8193]}),
        )
        for tool, case, arguments in cases:
            with self.subTest(tool=tool, case=case):
                result = self._source_call(tool, arguments)
                self.assertTrue(result["isError"])
                self.assertEqual(result["structuredContent"], {"status": "invalid_request"})

    def assert_macos_reader_refusal(
        self,
        result: JsonObject,
        before: tuple[dict[str, bytes], bytes],
        *,
        includes_boundary_reason: bool = True,
    ) -> None:
        expected: JsonObject = {"status": "capability_unavailable"}
        if includes_boundary_reason:
            expected["reason"] = "macos_worker_boundary_unqualified"
        self.assertTrue(result.get("isError"), result)
        self.assertEqual(result["structuredContent"], expected)
        self.assertNotIn(b'"type":"image"', encode(result))
        self.assertEqual((self.archive_bytes(), self.fixture.store.read_bytes()), before)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional image helper is unavailable")
    def test_png_cancel_after_decode_and_use_once_leave_no_durable_observation(self) -> None:
        import tedd_sources

        from tests.knowledge_graph.test_source_office import png_image

        fixture = self.fixture
        raw = png_image()
        capture = fixture._document_args("image", raw)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        argv = [
            *capture[1:],
            "--purpose",
            "keep",
            "--whole-file-reason",
            "Selected synthetic color",
        ]
        self._start_source_endpoint()
        call, content = self._source_call, self._source_content
        before = self.archive_bytes(), fixture.store.read_bytes()
        if sys.platform == "darwin":
            self.assert_macos_reader_refusal(
                call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]}),
                before,
            )
            return
        reviewed = content(
            call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]})
        )
        content(call("acknowledge_review", {"review_id": reviewed["review_id"]}))
        read_image = tedd_sources.image_reading

        def cancel_after_decode(
            payload: bytes,
            reader: object,
            *,
            position: int | None = None,
            rectangle: Sequence[int] | None = None,
            view: str = "presentation",
            svg: tedd_sources.SvgRenderer | None = None,
            av1: tedd_sources.Av1Validator | None = None,
            host: SourceHost | None = None,
        ) -> tedd_sources.ImageReading:
            result = read_image(
                payload,
                reader,
                position=position,
                rectangle=rectangle,
                view=view,
                svg=svg,
                av1=av1,
                host=host,
            )
            self._source_server.lifecycle.end(
                {"session_id": "thread", "turn_id": "first"}, {"threadId": "thread"}
            )
            return result

        with mock.patch.object(tedd_sources, "image_reading", cancel_after_decode):
            self.assertTrue(call("intake_file", {"argv": [*argv]}).get("isError"))
        self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)
        self._begin_source_turn("next")
        self.assertTrue(
            call("acknowledge_review", {"review_id": reviewed["review_id"]}).get("isError")
        )
        self.assertTrue(call("intake_file", {"argv": [*argv]}).get("isError"))
        skipped = content(call("intake_file", {"argv": [*argv, "--use-once"]}))
        self.assertEqual(skipped["status"], "not_preserved")
        self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)
        self.assertEqual((fixture.root / "neutral.txt").read_bytes(), raw)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional image helper is unavailable")
    def test_png_memory_binding_dispute_and_later_version_keep_exact_evidence(self) -> None:
        import knowledge_graph_v4 as v4
        import tedd_sources
        from tedd_knowledge_graph.source_contracts import SourceRef

        from tests.knowledge_graph.test_source_host import SourceHostTests
        from tests.knowledge_graph.test_source_office import png_image

        fixture = self.fixture
        original = png_image()
        capture = fixture._document_args("image", original)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        argv = [
            *capture[1:],
            "--purpose",
            "context",
            "--whole-file-reason",
            "The selected color is evidence",
        ]
        self._start_source_endpoint()
        call, content = self._source_call, self._source_content
        before = self.archive_bytes(), fixture.store.read_bytes()
        if sys.platform == "darwin":
            self.assert_macos_reader_refusal(
                call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]}),
                before,
            )
            return
        reviewed = content(
            call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]})
        )
        content(call("acknowledge_review", {"review_id": reviewed["review_id"]}))
        saved = content(call("intake_file", {"argv": [*argv]}))["ref"]
        assert isinstance(saved, dict)
        ref = SourceRef(
            *(str(saved[key]) for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id"))
        )
        archived = self.archive_bytes()
        graph_before = fixture.store.read_bytes()

        # Deliberately wrong wording is a neutral fixture, not a model conclusion.
        packet = SourceHostTests._memory_packet(ref)
        claims = packet["claims"]
        assert isinstance(claims, list) and isinstance(claims[0], dict)
        claims[0]["value"] = "The square is black."
        packet_path, plan_path = fixture.root / "memory.json", fixture.root / "memory-plan.json"
        source_files.write_bytes(packet_path, encode(packet))
        memory = [
            "--input",
            str(packet_path),
            "--consumer-id",
            "consumer",
            "--producer-agent-id",
            "agent",
            "--task-id",
            "task",
            "--producer-run-id",
            "run",
            "--discovery-kind",
            "verification",
            "--based-on-watermark",
            "1",
            "--source-subscription-id",
            "subscription",
            "--source-subject-id",
            "entity_task",
            "--authority-ceiling",
            "validated_structured_candidate",
        ]
        invalid = [*memory]
        invalid[invalid.index("--source-subject-id") + 1] = "entity_unselected"
        self.assertTrue(call("bind_memory", {"argv": [*invalid, "--dry-run"]}).get("isError"))
        self.assertEqual(
            (self.archive_bytes(), fixture.store.read_bytes()), (archived, graph_before)
        )
        planned = content(
            call("bind_memory", {"argv": [*memory, "--dry-run", "--plan-output", str(plan_path)]})
        )
        self.assertNotIn("stage", planned)
        applied = content(
            call(
                "bind_memory",
                {
                    "argv": [
                        *memory,
                        "--expect-fingerprint",
                        str(planned["fingerprint"]),
                        "--expect-plan-file",
                        str(plan_path),
                    ]
                },
            )
        )
        self.assertEqual(applied["status"], "captured")
        self.assertEqual(applied["stage"], "bound")
        self.assertEqual(self.archive_bytes(), archived)
        with v4.open_store(fixture.store, readonly=True) as store:
            claim = str(store.current_claims(("approval",))[0]["record_id"])
            retrieval_before = encode(
                store.context_pack("subscription", max_items=10, max_chars=12000)
            )
        self._begin_source_turn("dispute")
        evidence = content(call("check_memory", {"argv": ["--id", claim, *fixture.session]}))
        self.assertIn(b"The square is black.", encode(evidence["memory"]))
        self.assertIn(b"image_page", encode(evidence["sources"]))
        self.assertFalse(evidence["complete"])  # No OCR and no image truth judgment.
        sources = evidence["sources"]
        assert isinstance(sources, list) and isinstance(sources[0], dict)
        evidence_uri = sources[0]["source_uri"]
        assert isinstance(evidence_uri, str)
        self.assertEqual(parse_source_uri(evidence_uri), ref)
        self.assertEqual(sources[0]["ref"], asdict(ref))
        detail = content(
            call(
                "render_image",
                {
                    "argv": [
                        "--source-uri",
                        evidence_uri,
                        "--image-rectangle",
                        "0",
                        "0",
                        "1",
                        "1",
                        *fixture.session,
                    ]
                },
            )
        )
        self.assertEqual(detail["original_sha256"], digest(original))
        self.assertEqual(detail["source_uri"], evidence_uri)

        later = png_image(pixels=b"\0\0\0")
        source_files.write_bytes(fixture.root / "neutral.txt", later, overwrite=True)
        descriptor = Path(argv[argv.index("--metadata") + 1])
        metadata = decode_metadata(parse_json(descriptor.read_bytes()))
        source_files.write_bytes(
            descriptor,
            encode(
                asdict(
                    replace(
                        metadata, interaction_id="later-image", observed_at="2026-09-06T12:00:00Z"
                    )
                )
            ),
            overwrite=True,
        )
        argv[argv.index("--acquired-sha256") + 1] = digest(later)
        self.assertTrue(call("intake_file", {"argv": [*argv]}).get("isError"))
        later_review = content(
            call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]})
        )
        content(call("acknowledge_review", {"review_id": later_review["review_id"]}))
        content(call("intake_file", {"argv": [*argv]}))
        self._begin_source_turn("later-dispute")
        old = content(
            call("render_image", {"argv": ["--source-uri", ref.as_uri(), *fixture.session]})
        )
        self.assertEqual(old["original_sha256"], digest(original))
        history = content(call("check_memory", {"argv": ["--id", claim, *fixture.session]}))
        self.assertIn(b"later_capture", encode(history))
        with v4.open_store(fixture.store, readonly=True) as store:
            self.assertEqual(
                encode(store.context_pack("subscription", max_items=10, max_chars=12000)),
                retrieval_before,
            )
        evidence_command = tedd_sources.evidence_command
        for denial in ("configuration", "archive"):
            with self.subTest(evidence_delivery=denial):

                def revoke_prepared(
                    args: argparse.Namespace,
                    store: object,
                    canonical_path: Path,
                    *,
                    host: object = None,
                    denial: str = denial,
                ) -> dict[str, object]:
                    from tedd_knowledge_graph.source_host import SourceHost

                    assert isinstance(host, SourceHost)
                    result = evidence_command(args, store, canonical_path, host=host)
                    self.assertIn(b"The square is black.", encode(result))
                    # A separate process completes denial after actual evidence
                    # preparation; the endpoint has not written its response yet.
                    if denial == "configuration":
                        fixture.invoke("configure", "--deny-local-documents", *fixture.session)
                    else:
                        fixture.invoke("restrict", "--source-uri", ref.as_uri(), *fixture.session)
                    return result

                with mock.patch.object(tedd_sources, "evidence_command", revoke_prepared):
                    refused = call("check_memory", {"argv": ["--id", claim, *fixture.session]})
                repeated = call("check_memory", {"argv": ["--id", claim, *fixture.session]})
                self.assertTrue(repeated.get("isError", False), repeated)
                if denial == "configuration":
                    fixture.invoke("configure", "--allow-local-documents", *fixture.session)
                self.assertTrue(refused.get("isError", False), refused)
                self.assertEqual(refused["structuredContent"], {"status": "scope_denied"})
                self.assertNotIn(b"The square is black.", encode(refused))
                self.assertNotIn(b"image_page", encode(refused))

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional image helper is unavailable")
    def test_png_source_mcp_requires_delivered_review_and_renders_saved_bytes_in_new_turn(
        self,
    ) -> None:
        from tests.knowledge_graph.test_source_office import png_image

        self._reviewed_image_source_flow(png_image(width=6, height=3))

    @unittest.skipUnless(
        os.environ.get("TEDD_TEST_SVG_RENDERER"), "optional SVG qualification not configured"
    )
    def test_svg_uses_same_mcp_review_preservation_fresh_turn_and_private_owner_path(self) -> None:
        from tests.knowledge_graph.test_source_svg import SVG

        self._reviewed_image_source_flow(SVG, svg=True)

    @unittest.skipUnless(
        os.environ.get("TEDD_TEST_AV1_VALIDATOR"),
        "optional native AV1 qualification not configured",
    )
    def test_avif_uses_same_mcp_review_preservation_fresh_turn_and_private_owner_path(self) -> None:
        from tests.knowledge_graph.test_source_bmff import AVIF_SIX_COLORS_UNNAMED

        self.assertEqual(
            digest(AVIF_SIX_COLORS_UNNAMED),
            "60827c215b20f0314a4b0abe79135f85f2df604d6632e95813126e00713c58c2",
        )
        self._reviewed_image_source_flow(AVIF_SIX_COLORS_UNNAMED, av1=True)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional image helper is unavailable")
    def test_apng_mcp_requires_poster_and_every_frame_before_exact_preservation(self) -> None:
        import struct

        from tests.knowledge_graph.test_source_images import animation_png
        from tests.knowledge_graph.test_source_office import png_chunk

        raw = animation_png()

        # A valid outer chunk with a broken LAST frame must refuse even a request
        # for the intact poster. The changed hash is accurate, not the refusal.
        offset = raw.rfind(b"fdAT") - 4
        length = struct.unpack("!I", raw[offset : offset + 4])[0]
        damaged = (
            raw[:offset]
            + png_chunk(b"fdAT", raw[offset + 8 : offset + 12] + b"not-zlib")
            + raw[offset + length + 12 :]
        )
        red, green, blue, yellow = (
            bytes((255, 0, 0, 255)),
            bytes((0, 255, 0, 255)),
            bytes((0, 0, 255, 255)),
            bytes((255, 255, 0, 255)),
        )
        expected = (red * 2, blue * 2, blue + yellow, green + blue)
        self._reviewed_multiunit_source_flow(raw, expected, (2, 1), damaged=damaged)

    @unittest.skipUnless(
        os.environ.get("TEDD_TEST_AV1_VALIDATOR"),
        "optional native AV1 qualification not configured",
    )
    def test_avif_movie_only_uses_shared_mcp_frame_review_and_saved_rendering(self) -> None:
        from tests.knowledge_graph.test_source_bmff import avif_movie_only

        expected = tuple(
            bytes((*color, 255)) * 128 for color in ((255, 0, 0), (0, 255, 0), (0, 0, 255))
        )
        self._reviewed_multiunit_source_flow(
            avif_movie_only(), expected, (16, 8), av1=True, tolerance=2
        )

    @unittest.skipUnless(
        importlib.util.find_spec("pillow_heif"), "optional HEIF helper is unavailable"
    )
    def test_heif_mcp_requires_every_item_and_reconstruction_before_exact_preservation(
        self,
    ) -> None:
        from tests.knowledge_graph.test_source_bmff import hevc_ignored_tail

        # Top-level red/blue items, then the red item's separate alpha plane.
        pixels = ((254, 0, 0, 128), (0, 0, 254, 255), (128, 128, 128, 255))
        original = hevc_ignored_tail()
        self._reviewed_multiunit_source_flow(
            original,
            tuple(bytes(color) * 64 for color in pixels),
            (8, 8),
            damaged=original[:-1],
            gaps=("encoded_bytes_not_exhaustively_inspected",),
            reconstruction=(tuple(bytes(color) * 4096 for color in pixels), (64, 64)),
        )

    def _reviewed_multiunit_source_flow(
        self,
        raw: bytes,
        expected: tuple[bytes, ...],
        dimensions: tuple[int, int],
        *,
        av1: bool = False,
        damaged: bytes | None = None,
        tolerance: int = 0,
        gaps: tuple[str, ...] = ("animation_timing_not_reproduced",),
        reconstruction: tuple[tuple[bytes, ...], tuple[int, int]] | None = None,
    ) -> None:
        from contextlib import closing

        from PIL import Image
        from tedd_knowledge_graph.source_contracts import SourceRef

        fixture = self.fixture
        capture = fixture._document_args("image", raw)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        argv = [*capture[1:], "--purpose", "keep", "--whole-file-reason", "Selected image evidence"]
        self._start_source_endpoint(av1=av1)
        call, content = self._source_call, self._source_content
        before = self.archive_bytes(), fixture.store.read_bytes()
        original = fixture.root / "neutral.txt"
        if sys.platform == "darwin":
            self.assert_macos_reader_refusal(
                call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]}),
                before,
            )
            return
        if damaged is not None:
            source_files.write_bytes(original, damaged, overwrite=True)
            invalid = list(argv)
            invalid[invalid.index("--acquired-sha256") + 1] = digest(damaged)
            refused = call(
                "intake_file", {"argv": [*invalid, "--review-only", "--image-unit", "1"]}
            )
            self.assertEqual(refused["structuredContent"], {"status": "source_corrupt"})
            self.assertNotIn(b'"type":"image"', encode(refused))
            source_files.write_bytes(original, raw, overwrite=True)
            self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)

        def assert_pixels(
            response: JsonObject, pixels: bytes, size: tuple[int, int] = dimensions
        ) -> None:
            blocks = response["content"]
            assert isinstance(blocks, list)
            images = [
                item for item in blocks if isinstance(item, dict) and item.get("type") == "image"
            ]
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0]["mimeType"], "image/png")
            data = images[0]["data"]
            assert isinstance(data, str)
            with io.BytesIO(base64.b64decode(data, validate=True)) as stream:
                with Image.open(stream, formats=["PNG"]) as image, closing(image):
                    self.assertEqual(image.size, size)
                    self.assertEqual(image.info, {})
                    actual = image.tobytes()
                    self.assertEqual(len(actual), len(pixels))
                    self.assertLessEqual(
                        max(abs(a - b) for a, b in zip(actual, pixels, strict=True)), tolerance
                    )

        for position, pixels in enumerate(expected, 1):
            response = call(
                "intake_file", {"argv": [*argv, "--review-only", "--image-unit", str(position)]}
            )
            reviewed = content(response)
            self.assertEqual(reviewed["unit_count"], len(expected))
            self.assertEqual(reviewed["original_sha256"], digest(raw))
            disclosed = reviewed["gaps"]
            assert isinstance(disclosed, list)
            for gap in (
                "image_preview_8bit_color_not_calibrated",
                "image_preview_hdr_not_reproduced",
                *gaps,
            ):
                self.assertIn(gap, disclosed)
            assert_pixels(response, pixels)
            # Delivered-but-unacknowledged last-frame pixels still cannot publish.
            refused = call("intake_file", {"argv": [*argv]})
            self.assertEqual(refused["structuredContent"], {"status": "privacy_rejected"})
            self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)
            content(call("acknowledge_review", {"review_id": reviewed["review_id"]}))
            if reconstruction is not None:
                refused = call("intake_file", {"argv": [*argv]})
                self.assertEqual(refused["structuredContent"], {"status": "privacy_rejected"})
                self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)
                response = call(
                    "intake_file",
                    {
                        "argv": [
                            *argv,
                            "--review-only",
                            "--image-unit",
                            str(position),
                            "--image-view",
                            "reconstruction",
                        ]
                    },
                )
                reviewed = content(response)
                assert_pixels(response, reconstruction[0][position - 1], reconstruction[1])
                content(call("acknowledge_review", {"review_id": reviewed["review_id"]}))
        saved = content(call("intake_file", {"argv": [*argv]}))
        self.assertEqual(saved["status"], "preserved")
        self.assertIn(raw, self.archive_bytes().values())
        self.assertEqual(original.read_bytes(), raw)
        self.assertEqual(fixture.store.read_bytes(), before[1])
        ref = saved["ref"]
        assert isinstance(ref, dict)
        first = SourceRef(
            *(str(ref[key]) for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id"))
        )
        archived = self.archive_bytes()
        self._begin_source_turn("saved-animation")
        with mock.patch.object(
            source_files, "read_input", side_effect=AssertionError("reacquired source")
        ):
            for position, pixels in enumerate(expected, 1):
                reference = replace(first, anchor_id=f"u{position}")
                rendered = call(
                    "render_image", {"argv": ["--source-uri", reference.as_uri(), *fixture.session]}
                )
                self.assertEqual(content(rendered)["original_sha256"], digest(raw))
                self.assertEqual(content(rendered)["gaps"], reviewed["gaps"])
                assert_pixels(rendered, pixels)
        self.assertEqual(self.archive_bytes(), archived)
        self.assertEqual(fixture.store.read_bytes(), before[1])

    def _assert_saved_image_detail(self, uri: str, raw: bytes, *, svg: bool, av1: bool) -> None:
        with mock.patch.object(
            source_files, "read_input", side_effect=AssertionError("reacquired original")
        ):
            flags = [
                "--source-uri",
                uri,
                "--image-rectangle",
                "2",
                "1",
                "6",
                "3",
                *self.fixture.session,
            ]
            detail: JsonObject = {
                **self._source_read_inputs(uri),
                "image_rectangle": [2, 1, 6, 3],
                "image_view": "presentation",
            }
            reply = self._source_call("render_image", detail)
            self.assertEqual(reply, self._source_call("render_image", {"argv": [*flags]}))
            cli_helpers = ["--reader-python", sys.executable]
            if svg:
                cli_helpers.extend(
                    [
                        "--svg-renderer",
                        os.environ["TEDD_TEST_SVG_RENDERER"],
                        "--svg-font",
                        os.environ["TEDD_TEST_SVG_FONT"],
                    ]
                )
            if av1:
                cli_helpers.extend(["--av1-validator", os.environ["TEDD_TEST_AV1_VALIDATOR"]])
            expected = self.fixture.invoke("render-image", *flags, *cli_helpers)
            pixels = expected.pop("png_base64")
            rendered = self._source_content(reply)
            self.assertEqual(rendered, expected)
            blocks = reply["content"]
            assert isinstance(blocks, list)
            self.assertEqual(
                [b for b in blocks if isinstance(b, dict) and b.get("type") == "image"],
                [{"type": "image", "mimeType": "image/png", "data": pixels}],
            )
        self.assertEqual(rendered["original_sha256"], digest(raw))
        self.assertEqual(rendered["output_size"], [4, 2])
        self.assertEqual(rendered["rectangle"], [2, 1, 6, 3])

        # This rectangle is well formed but extends beyond the saved 6 by 3 image.
        outside = [
            *self.fixture.session,
            "--source-uri",
            uri,
            "--image-rectangle",
            "2",
            "1",
            "7",
            "3",
        ]
        expected_error = {"status": "invalid_request"}
        self.assertEqual(
            self.fixture.invoke("render-image", *outside, *cli_helpers, success=False),
            expected_error,
        )
        forms: tuple[JsonObject, ...] = (
            {"argv": [*outside]},
            {**detail, "image_rectangle": [2, 1, 7, 3]},
        )
        for form in forms:
            refused = self._source_call("render_image", form)
            self.assertEqual(refused["structuredContent"], expected_error)
            self.assertEqual(
                refused["content"], [{"type": "text", "text": '{"status":"invalid_request"}'}]
            )
        denied = self._source_call("render_image", {**forms[1], "task_id": "other-task"})
        self.assertEqual(denied["structuredContent"], {"status": "scope_denied"})

    def _assert_image_intake_refusals(self, argv: list[str], raw: bytes, *, png: bool) -> None:
        for flag in ("--svg-renderer", "--svg-font", "--av1-validator"):
            refused = self._source_call(
                "intake_file", {"argv": [*argv, flag, "model-chosen-helper"]}
            )
            self.assertEqual(refused["structuredContent"], {"status": "scope_denied"})
        denied = self._source_call(
            "intake_file", {"argv": [*argv, "--visual-review-sha256", digest(raw)]}
        )
        self.assertTrue(denied.get("isError", False))
        if png and sys.platform != "darwin":
            named = self._named_intake_inputs(argv)
            selectors = [
                "--review-only",
                "--image-unit",
                "1",
                "--image-rectangle",
                "0",
                "0",
                "7",
                "4",
            ]
            forms: tuple[JsonObject, ...] = (
                {
                    **named,
                    "review_only": True,
                    "image_unit": 1,
                    "image_rectangle": [0, 0, 7, 4],
                    "purpose": "keep",
                    "whole_file_reason": "Keep the selected diagram",
                },
                {"argv": [*argv, *selectors]},
            )
            for arguments in forms:
                result = self._source_call("intake_file", arguments)
                self.assertEqual(result["structuredContent"], {"status": "invalid_request"})

    def _reviewed_image_source_flow(
        self, raw: bytes, *, svg: bool = False, av1: bool = False
    ) -> None:
        import tedd_sources

        fixture = self.fixture
        capture = fixture._document_args("image", raw)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        argv = [
            *capture[1:],
            "--purpose",
            "keep",
            "--whole-file-reason",
            "Keep the selected diagram",
        ]
        self._start_source_endpoint(svg=svg, av1=av1)
        server = self._source_server
        call, content = self._source_call, self._source_content

        original_archive, original_graph = self.archive_bytes(), fixture.store.read_bytes()
        self._assert_image_intake_refusals(argv, raw, png=not svg and not av1)
        if sys.platform == "darwin":
            self.assert_macos_reader_refusal(
                call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]}),
                (original_archive, original_graph),
            )
            return
        reviewed = content(
            call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]})
        )
        self.assertEqual(reviewed["stage"], "rendered")
        self.assertFalse(reviewed["preserved"])
        self.assertNotIn("png_base64", reviewed)  # Actual MCP image block, not prompt text.
        token = reviewed["review_id"]
        self.assertIsInstance(token, str)
        self.assertTrue(call("intake_file", {"argv": [*argv]}).get("isError", False))
        self.assertEqual(
            (self.archive_bytes(), fixture.store.read_bytes()), (original_archive, original_graph)
        )
        content(call("acknowledge_review", {"review_id": token}))
        preserved = content(call("intake_file", {"argv": [*argv]}))
        self.assertEqual(preserved["status"], "preserved")
        self.assertEqual(preserved["stage"], "preserved")
        saved = preserved["ref"]
        assert isinstance(saved, dict)
        from tedd_knowledge_graph.source_contracts import SourceRef

        reference = SourceRef(
            *(str(saved[key]) for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id"))
        )
        self.assertEqual(fixture.store.read_bytes(), original_graph)
        self.assertEqual((fixture.root / "neutral.txt").read_bytes(), raw)
        saved_archive = self.archive_bytes()
        # A genuinely new source turn has no review receipts. Historical rendering
        # uses the immutable original, never the still-present selected input.
        self._begin_source_turn("second")
        self._assert_saved_image_detail(reference.as_uri(), raw, svg=svg, av1=av1)
        self.assertEqual(self.archive_bytes(), saved_archive)

        # Revoke after real preparation but before the transport callback. A
        # fresh-call refusal alone cannot prove the prepared image was fenced.
        execute_source = tedd_sources.execute
        deliveries: tuple[tuple[str, JsonObject], ...] = (
            ("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]}),
            ("render_image", {"argv": ["--source-uri", reference.as_uri(), *fixture.session]}),
            ("render_image", self._source_read_inputs(reference.as_uri())),
        )
        for name, arguments in deliveries:
            with self.subTest(delivery=name):
                prepared, release = threading.Event(), threading.Event()
                failures: queue.Queue[BaseException] = queue.Queue()

                def revoke(
                    prepared: threading.Event = prepared,
                    release: threading.Event = release,
                    failures: queue.Queue[BaseException] = failures,
                ) -> None:
                    try:
                        if not prepared.wait(10):
                            raise AssertionError("image preparation did not reach the barrier")
                        fixture.invoke("configure", "--deny-local-documents", *fixture.session)
                    except BaseException as error:
                        failures.put(error)
                    finally:
                        release.set()

                def paused_execute(
                    args: argparse.Namespace,
                    *,
                    host: object = None,
                    prepared: threading.Event = prepared,
                    release: threading.Event = release,
                ) -> dict[str, object]:
                    from tedd_knowledge_graph.source_host import SourceHost

                    assert isinstance(host, SourceHost)
                    result = execute_source(args, host=host)
                    self.assertIn("png_base64", result)
                    prepared.set()
                    self.assertTrue(release.wait(10))
                    return result

                worker = threading.Thread(target=revoke)
                worker.start()
                try:
                    with mock.patch.object(tedd_sources, "execute", paused_execute):
                        denied = call(name, arguments)
                finally:
                    release.set()
                    worker.join(15)
                self.assertFalse(worker.is_alive())
                if not failures.empty():
                    raise failures.get_nowait()
                fixture.invoke("configure", "--allow-local-documents", *fixture.session)
                self.assertTrue(denied.get("isError", False), denied)
                self.assertNotIn(b'"type":"image"', encode(denied))
                content(call(name, arguments))

        # Owner-only review uses the same actual endpoint but a separate audience.
        # This adapter test controls the UI response; native pixels/button behavior
        # is independently exercised by the explicit native-viewer suite.
        descriptor = Path(argv[argv.index("--metadata") + 1])
        metadata = decode_metadata(parse_json(descriptor.read_bytes()))
        assert metadata.details is not None
        source_files.write_bytes(
            descriptor,
            encode(
                asdict(replace(metadata, details=replace(metadata.details, sensitivity="medical")))
            ),
            overwrite=True,
        )
        fixture.invoke(
            "configure-owner-view",
            "--allow-owner-view",
            "--sensitivity",
            "medical",
            *fixture.session,
        )
        with mock.patch.object(
            source_files, "read_input", side_effect=AssertionError("model read")
        ):
            self.assertTrue(
                call("intake_file", {"argv": [*argv, "--review-only", "--image-unit", "1"]}).get(
                    "isError"
                )
            )
        owner_argv = [*argv, "--owner-review"]
        owner_path = fixture.root / "owner-image.png"
        source_files.write_bytes(owner_path, raw)
        owner_argv[owner_argv.index("--input") + 1] = str(owner_path)
        from contextlib import AbstractContextManager

        from tedd_knowledge_graph.source_review import ReviewRendering

        for outcome in ("declined", "cancel-before", "cancel-after", "revoked", "accepted"):
            with self.subTest(owner=outcome):
                turn_id = outcome
                self._begin_source_turn(turn_id)
                observed: list[str] = []

                def owner_review(
                    rendering: ReviewRendering,
                    png: bytes,
                    _cancelled: object,
                    *,
                    handoff: AbstractContextManager[None],
                    outcome: str = outcome,
                    turn_id: str = turn_id,
                    observed: list[str] = observed,
                ) -> bool:
                    self.assertEqual(rendering.audience, "owner")
                    if outcome == "cancel-before":
                        server.lifecycle.end(
                            {"session_id": "thread", "turn_id": turn_id}, {"threadId": "thread"}
                        )
                    with handoff:
                        observed.append(digest(png))
                    # No publication/configuration lock may span owner input.
                    with (
                        tedd_sources.graph.store_lock(fixture.config, 0),
                        tedd_sources.publication_reservation(fixture.store),
                    ):
                        pass
                    if outcome == "cancel-after":
                        server.lifecycle.end(
                            {"session_id": "thread", "turn_id": turn_id}, {"threadId": "thread"}
                        )
                    if outcome == "revoked":
                        fixture.invoke(
                            "configure-owner-view", "--deny-owner-view", *fixture.session
                        )
                    return outcome != "declined"

                with mock.patch("tedd_knowledge_graph.source_viewer.PrivateViewer") as viewer:
                    viewer.return_value.review_image.side_effect = owner_review
                    response = call(
                        "intake_file", {"argv": [*owner_argv, "--review-only", "--image-unit", "1"]}
                    )
                self.assertNotIn(b'"type":"image"', encode(response))
                self.assertNotIn(b"png_base64", encode(response))
                if outcome != "accepted":
                    self.assertTrue(response.get("isError", False), response)
                    self.assertEqual(self.archive_bytes(), saved_archive)
                    if outcome == "revoked":
                        fixture.invoke(
                            "configure-owner-view",
                            "--allow-owner-view",
                            "--sensitivity",
                            "medical",
                            *fixture.session,
                        )
                    continue
                owner_result = content(response)
                self.assertEqual(owner_result["stage"], "reviewed")
                self.assertTrue(owner_result["human_only"])
                self.assertNotIn("review_id", owner_result)
                self.assertEqual(len(observed), 1)
                owner_saved = content(call("intake_file", {"argv": [*owner_argv]}))
                self.assertEqual(owner_saved["stage"], "preserved")
                value = owner_saved["ref"]
                assert isinstance(value, dict)
                owner_ref = SourceRef(
                    *(
                        str(value[key])
                        for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id")
                    )
                )
                with mock.patch.object(
                    tedd_sources,
                    "image_reading",
                    side_effect=AssertionError("model decoded owner source"),
                ):
                    self.assertTrue(
                        call(
                            "render_image",
                            {"argv": ["--source-uri", owner_ref.as_uri(), *fixture.session]},
                        ).get("isError")
                    )
                self._assert_private_image_display(owner_ref.as_uri())
        self.assertEqual(fixture.store.read_bytes(), original_graph)

    def _assert_private_image_display(self, uri: str) -> None:
        with mock.patch("tedd_knowledge_graph.source_viewer.PrivateViewer") as viewer:
            flags = ["--source-uri", uri, "--private-viewer", "--image", *self.fixture.session]
            named: JsonObject = {
                **self._source_read_inputs(uri),
                "image": True,
            }
            for rectangle, expected in (
                ((1, 1, 6, 3), "owner_view_dispatched"),
                ((0, 0, 7, 4), "invalid_request"),
            ):
                requests: tuple[JsonObject, ...] = (
                    {"argv": [*flags, "--image-rectangle", *map(str, rectangle)]},
                    {**named, "image_rectangle": list(rectangle)},
                )
                for arguments in requests:
                    reply = self._source_call("owner_view", arguments)
                    receipt = reply["structuredContent"]
                    assert isinstance(receipt, dict)
                    self.assertEqual(receipt["status"], expected)
                    blocks = reply["content"]
                    assert isinstance(blocks, list)
                    self.assertEqual([b["type"] for b in blocks if isinstance(b, dict)], ["text"])
                    self.assertNotIn(b"png_base64", encode(reply))
            views = viewer.return_value.display_rendering.call_args_list
            self.assertEqual(len(views), 2)
            for view in views:
                rendering, pixels = view.args
                self.assertEqual(
                    (rendering.rectangle, rendering.output_size, rendering.audience),
                    ((1, 1, 6, 3), (5, 2), "owner"),
                )
                self.assertEqual(digest(pixels), rendering.png_sha256)

    def _assert_mcp_office_page(
        self, reply: JsonObject, expected: Mapping[str, object], *extra_fields: str
    ) -> None:
        page = self._source_content(reply)
        for field in (
            "status",
            "page",
            "page_count",
            "original_sha256",
            "png_sha256",
            *extra_fields,
        ):
            self.assertEqual(page[field], expected[field], field)
        blocks = reply["content"]
        assert isinstance(blocks, list)
        self.assertEqual(
            [block for block in blocks if isinstance(block, dict) and block.get("type") == "image"],
            [{"type": "image", "mimeType": "image/png", "data": expected["png_base64"]}],
        )

    @unittest.skipUnless(
        os.environ.get("TEDD_TEST_OFFICE_CONVERTER")
        and os.environ.get("TEDD_TEST_PDF_RENDERER")
        and importlib.util.find_spec("docx")
        and importlib.util.find_spec("pdfplumber")
        and importlib.util.find_spec("pypdf"),
        "explicit isolated Office layout helper check",
    )
    def test_real_document_pages_review_capture_and_offline_read(self) -> None:
        import knowledge_graph_v4 as v4
        import knowledge_graph_v4_capture as graph_capture
        from tedd_knowledge_graph.source_contracts import SourceRef
        from tedd_knowledge_graph.source_mcp import SourceTurn
        from tedd_knowledge_graph.source_office_host import DOCUMENT_WALL_SECONDS
        from tedd_knowledge_graph.v4_cli_contracts import CaptureRequest, ProducerEnvelope
        from tedd_sources_mcp import SourceOperations

        from tests.knowledge_graph.test_source_host import SourceHostTests
        from tests.knowledge_graph.test_source_office import two_page_word_document

        condition = "Reviewed changes may ship. See page two for the exception."
        exception = "Do not ship if backup verification failed."
        raw = two_page_word_document(first=condition, second=exception)
        fixture = self.fixture
        capture = fixture._document_args("docx", raw)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        root = fixture.root / "conversion"
        source_files.directory(root)
        operations = SourceOperations(
            fixture.config,
            reader_python=Path(sys.executable),
            renderer=Path(os.environ["TEDD_TEST_PDF_RENDERER"]),
            office_converter=Path(os.environ["TEDD_TEST_OFFICE_CONVERTER"]),
            office_work_root=root,
        )
        self._serve(operations)
        path = fixture.root / "neutral.txt"
        turn = SourceTurn(local_files=frozenset({str(path)}))
        argv = [
            *capture[1:],
            "--purpose",
            "context",
            "--whole-file-reason",
            "Both pages qualify the condition",
        ]
        before = self.archive_bytes(), fixture.store.read_bytes()
        reviewed = operations("intake-file", [*argv, "--review-only", "--document-page", "2"], turn)
        self.assertEqual(reviewed["status"], "source_review")
        self.assertEqual(reviewed["original_sha256"], digest(raw))
        self.assertEqual(reviewed["page"], 2)
        self.assertEqual(reviewed["page_count"], 2)
        reply = self._source_call(
            "intake_file",
            {
                **self._named_intake_inputs(capture),
                "purpose": "context",
                "whole_file_reason": "Both pages qualify the condition",
                "review_only": True,
                "document_page": 2,
            },
            timeout=DOCUMENT_WALL_SECONDS + 10,
        )
        self._assert_mcp_office_page(reply, reviewed)
        self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)
        with self.assertRaisesRegex(SourceArchiveError, "privacy_rejected"):
            operations("intake-file", argv, turn)  # Rendering alone is not visual approval.
        saved = operations("intake-file", [*argv, "--visual-review-sha256", digest(raw)], turn)
        value = saved["ref"]
        assert isinstance(value, dict)
        ref = SourceRef(
            *(str(value[key]) for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id"))
        )
        path.unlink()
        archived = self.archive_bytes()
        rendered = operations(
            "render-document",
            ["--source-uri", ref.as_uri(), "--document-page", "2", *fixture.session],
            turn,
        )
        self.assertEqual(rendered["original_sha256"], digest(raw))
        self.assertEqual(rendered["page"], 2)
        self.assertEqual(rendered["page_count"], 2)
        self.assertEqual(rendered["png_sha256"], reviewed["png_sha256"])
        reply = self._source_call(
            "render_document",
            {**self._source_read_inputs(ref.as_uri()), "document_page": 2},
            timeout=DOCUMENT_WALL_SECONDS + 10,
        )
        self._assert_mcp_office_page(reply, rendered, "source_uri")
        self.assertEqual(self.archive_bytes(), archived)
        self.assertEqual(fixture.store.read_bytes(), before[1])
        self.assertEqual(list(root.iterdir()), [])

        # A misleading summary must not hide the separately located exception.
        # Capture/review use real graph boundaries; no model judgment is simulated.
        packet = SourceHostTests._memory_packet(ref)
        request = CaptureRequest(
            "-",
            True,
            "consumer",
            ProducerEnvelope("agent", "task", None, "run", "verification", 1),
            "validated_structured_candidate",
            False,
            False,
            None,
            None,
            None,
            {},
            (),
            input_bytes=encode(packet),
            source_config_path=fixture.config,
            source_subscription_id="subscription",
            source_subject_ids=("entity_task",),
        )
        with v4.open_store(fixture.store) as store:
            planned = graph_capture.execute_capture(store, request)
            graph_capture.execute_capture(
                store,
                replace(
                    request,
                    dry_run=False,
                    expected_fingerprint=str(planned["fingerprint"]),
                    plan_token=str(planned["plan_token"]),
                ),
            )
            claim = str(store.current_claims(("approval",))[0]["record_id"])
        before_check = fixture.store.read_bytes()
        evidence = operations("source-evidence", ["--id", claim, *fixture.session], turn)
        for wording in (condition, exception):
            self.assertIn(wording.encode(), encode(evidence))
        self.assertEqual(fixture.store.read_bytes(), before_check)
        self.assertEqual(self.archive_bytes(), archived)

        # Only an independently authorized reviewed successor changes the memory.
        claims = packet["claims"]
        assert isinstance(claims, list) and isinstance(claims[0], dict)
        correction = "Reviewed changes may ship only if backup verification did not fail."
        claims[0].update(
            value=correction, conflict_policy="replace", valid_from="2026-09-06T12:01:00Z"
        )
        with v4.open_store(fixture.store) as store:
            corrected = replace(
                request,
                input_bytes=encode(packet),
                allow_replace=True,
                envelope=replace(request.envelope, based_on_watermark=store.watermark),
            )
            proposed = graph_capture.execute_capture(store, corrected)
        self.assertEqual(fixture.store.read_bytes(), before_check)
        self.assertEqual(self.archive_bytes(), archived)
        with v4.open_store(fixture.store) as store:
            graph_capture.execute_capture(
                store,
                replace(
                    corrected,
                    dry_run=False,
                    expected_fingerprint=str(proposed["fingerprint"]),
                    plan_token=str(proposed["plan_token"]),
                ),
            )
        history = operations(
            "source-evidence", ["--id", claim, "--revision", "1", *fixture.session], turn
        )
        self.assertIn(b"Deployment approved", encode(history["memory"]))
        self.assertIn(correction.encode(), encode(history["memory"]))
        self.assertIn(exception.encode(), encode(history))
        self.assertEqual(self.archive_bytes(), archived)

        # A different supplied copy genuinely lacks its exception; do not borrow
        # the first source's text or imply that the absence is approval.
        incomplete = fixture.root / "incomplete.docx"
        missing = two_page_word_document(first=condition, second="Exception page unavailable.")
        incomplete.write_bytes(missing)
        descriptor = fixture.root / "document-metadata.json"
        metadata = decode_metadata(parse_json(descriptor.read_bytes()))
        source_files.write_bytes(
            descriptor,
            encode(asdict(replace(metadata, coverage="partial", gaps=("missing_exception_page",)))),
            overwrite=True,
        )
        missing_args = list(argv)
        missing_args[missing_args.index("--input") + 1] = str(incomplete)
        missing_args[missing_args.index("--acquired-sha256") + 1] = digest(missing)
        missing_turn = SourceTurn(local_files=frozenset({str(incomplete)}))
        missing_saved = operations(
            "intake-file", [*missing_args, "--visual-review-sha256", digest(missing)], missing_turn
        )
        missing_value = missing_saved["ref"]
        assert isinstance(missing_value, dict)
        missing_ref = SourceRef(
            *(
                str(missing_value[key])
                for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id")
            )
        )
        incomplete.unlink()
        after_missing = self.archive_bytes(), fixture.store.read_bytes()
        limited = operations(
            "inspect", ["--source-uri", missing_ref.as_uri(), *fixture.session], missing_turn
        )
        self.assertEqual(limited["coverage"], "partial")
        self.assertIn(b"missing_exception_page", encode(limited))
        self.assertNotIn(exception.encode(), encode(limited))
        self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), after_missing)
        self.assertEqual(list(root.iterdir()), [])

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Optional Pillow reader is unavailable")
    def test_image_review_capture_and_private_view_use_the_same_exact_frame(self) -> None:
        from tests.knowledge_graph.test_source_office import word_document

        self._assert_image_review_capture_and_view(word_document())

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Optional Pillow reader is unavailable")
    def test_word_template_review_capture_and_view_keep_exact_source_binding(self) -> None:
        from tests.knowledge_graph.test_source_office import bibliography_document

        self._assert_image_review_capture_and_view(bibliography_document())

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Optional Pillow reader is unavailable")
    def test_word_note_reader_keeps_image_review_and_offline_view_compatible(self) -> None:
        from tests.knowledge_graph.test_source_office import noted_word_document

        self._assert_image_review_capture_and_view(
            noted_word_document("footnote"), image_position=5, expected_text=b"[footnote:7]"
        )

    @unittest.skipUnless(
        importlib.util.find_spec("PIL") and importlib.util.find_spec("docx"),
        "Optional document fixture/reader unavailable",
    )
    def test_ordinary_word_metadata_survives_review_capture_and_offline_private_view(self) -> None:
        module = __import__("docx", fromlist=["Document"])
        document = module.Document()
        for text in ("Not approved.", "Review first.", "Only then."):
            document.add_paragraph(text)
        output = io.BytesIO()
        document.save(output)
        self._assert_image_review_capture_and_view(output.getvalue(), image_position=5)

    def _assert_image_review_capture_and_view(
        self, document: bytes, *, image_position: int = 4, expected_text: bytes = b"Not approved."
    ) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_contracts import SourceRef
        from tedd_knowledge_graph.source_host import SourceHost
        from tedd_knowledge_graph.source_mcp import SourceTurn
        from tedd_sources_mcp import SourceOperations

        from tests.knowledge_graph.test_source_office import image_document, png_image

        fixture = self.fixture
        raw = image_document(
            png_image(width=512, height=768, pixels=random.Random(0).randbytes(512 * 768 * 3)),
            "word/media/image.png",
            document=document,
        )
        capture_args = fixture._document_args("docx", raw)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        argv = [
            *capture_args[1:],
            "--purpose",
            "context",
            "--whole-file-reason",
            "The image qualifies the condition",
        ]
        path = fixture.root / "neutral.txt"
        turn = SourceTurn(local_files=frozenset({str(path)}))
        operations = SourceOperations(
            fixture.config, None, None, reader_python=Path(sys.executable)
        )
        self.addCleanup(operations.close)
        before, graph_before = self.archive_bytes(), fixture.store.read_bytes()
        if sys.platform == "darwin":
            from tedd_knowledge_graph.source_macos_host import MacOSWorkerUnavailable

            with self.assertRaises(MacOSWorkerUnavailable) as raised:
                operations("intake-file", [*argv, "--review-only"], turn)
            self.assertEqual(raised.exception.code, "capability_unavailable")
            self.assertEqual(raised.exception.reason, "macos_worker_boundary_unqualified")
            self.assertEqual(self.archive_bytes(), before)
            self.assertEqual(fixture.store.read_bytes(), graph_before)
            return
        reviewed = operations("intake-file", [*argv, "--review-only"], turn)
        self.assertEqual(reviewed["status"], "source_review")
        self.assertEqual(reviewed["unit_count"], image_position)
        self.assertEqual(reviewed["original_sha256"], digest(raw))
        self.assertIn(expected_text, encode(reviewed))
        interrupted = SourceTurn(local_files=turn.local_files)
        read_office = tedd_sources.office_reading

        def stop_after_read(
            payload: bytes, kind: str, args: argparse.Namespace, *, host: SourceHost | None = None
        ) -> object:
            result = read_office(payload, kind, args, host=host)
            interrupted.cancel()
            return result

        with (
            mock.patch.object(tedd_sources, "office_reading", side_effect=stop_after_read),
            self.assertRaises(SourceArchiveError),
        ):
            operations("intake-file", [*argv, "--review-only"], interrupted)
        image = operations(
            "intake-file", [*argv, "--review-only", "--image-unit", str(image_position)], turn
        )
        png = base64.b64decode(str(image["png_base64"]), validate=True)
        self.assertGreater(len(png), 1024 * 1024)  # Realistic PNG, not just a one-pixel response.
        self.assertEqual(image["png_sha256"], digest(png))
        self.assertEqual(self.archive_bytes(), before)
        self.assertEqual(fixture.store.read_bytes(), graph_before)
        with self.assertRaises(SourceArchiveError):
            operations("intake-file", argv, turn)  # Decoding is not visual approval.
        self.assertEqual(self.archive_bytes(), before)
        saved = operations("intake-file", [*argv, "--visual-review-sha256", digest(raw)], turn)
        ref = saved["ref"]
        assert isinstance(ref, dict)
        selected = SourceRef(
            str(ref["archive_id"]),
            str(ref["scope_id"]),
            str(ref["manifest_sha256"]),
            f"u{image_position}",
        )
        path.unlink()  # Rendering is from the saved original, not reacquisition.
        archived = self.archive_bytes()
        rendered = operations(
            "render-image", ["--source-uri", selected.as_uri(), *fixture.session], turn
        )
        self.assertEqual(rendered["png_sha256"], digest(png))
        self.assertEqual(rendered["source_uri"], selected.as_uri())
        for bad in ("--reader-python", "--reader-p"):
            with self.assertRaises(SourceArchiveError):
                operations(
                    "render-image",
                    ["--source-uri", selected.as_uri(), *fixture.session, bad, sys.executable],
                    turn,
                )
        fixture.invoke(
            "configure-owner-view",
            "--allow-owner-view",
            "--sensitivity",
            "ordinary",
            *fixture.session,
        )
        args = tedd_sources.parser().parse_args(
            [
                "--config",
                str(fixture.config),
                "owner-view",
                "--private-viewer",
                "--image",
                "--reader-python",
                sys.executable,
                "--source-uri",
                selected.as_uri(),
                *fixture.session,
            ]
        )
        display = mock.Mock()
        result = tedd_sources.execute(args, host=SourceHost(display_owner_image=display))
        self.assertEqual(result, {"status": "owner_view_dispatched", "human_only": True})
        display.assert_called_once_with(selected, png)
        self.assertEqual(self.archive_bytes(), archived)
        self.assertEqual(fixture.store.read_bytes(), graph_before)
        fixture.invoke("configure", "--deny-local-documents", *fixture.session)
        with self.assertRaises(SourceArchiveError):
            operations("render-image", ["--source-uri", selected.as_uri(), *fixture.session], turn)
        # Owner permission is separate from model permission.
        display.reset_mock()
        tedd_sources.execute(args, host=SourceHost(display_owner_image=display))
        display.assert_called_once_with(selected, png)

    def test_office_render_rejects_wrong_input_frame_and_worker_reading(self) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_office import read_office

        from tests.knowledge_graph.test_source_office import image_document, png_image

        raw = image_document(png_image())
        unit = read_office(raw, "docx", inspect_image=lambda _payload, _kind: 1).units[-1]
        response = {
            "status": "text_screened",
            "resources": "bounded",
            "kind": "docx",
            "original_sha256": digest(raw),
            "position": unit.position,
            "reader_id": "tedd-ooxml:4",
            "unit": asdict(unit),
            "png_sha256": digest(png_image()),
            "png_base64": base64.b64encode(png_image()).decode("ascii"),
        }
        for changed in (
            {"original_sha256": "0" * 64},
            {"position": True},
            {"position": 1},
            {"unit": asdict(replace(unit, text="Wrong frame"))},
            {"reader_id": "tedd-ooxml:3"},
            {"reader_id": ["tedd-ooxml:5"]},
            {"kind": "xlsx"},
            {"png_sha256": "0" * 64},
        ):
            with (
                self.subTest(changed=list(changed)),
                mock.patch.object(
                    tedd_sources, "host_reading_response", return_value={**response, **changed}
                ),
                self.assertRaises(SourceArchiveError),
            ):
                tedd_sources._render_office_png(raw, "docx", unit, sys.executable)

    def setUp(self) -> None:
        from tests.knowledge_graph.test_source_cli import SourceCliTests

        self.fixture = SourceCliTests(methodName="runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def arguments(self, payload: bytes = b"Not approved. Only if reviewed.\r\n") -> list[str]:
        fixture = self.fixture
        args = fixture._document_args(payload=payload)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        return ["intake-file", *args[1:]]

    def archive_bytes(self) -> dict[str, bytes]:
        return {
            str(path.relative_to(self.fixture.archive_root)): path.read_bytes()
            for path in self.fixture.archive_root.rglob("*")
            if path.is_file()
        }

    @staticmethod
    def in_process_office_reading(
        payload: bytes,
        kind: str,
        _args: argparse.Namespace,
        *,
        sheet_excerpt: bool = False,
        host: SourceHost | None = None,
    ) -> object:
        from tedd_knowledge_graph.source_office import read_office

        return read_office(payload, kind, sheet_excerpt=sheet_excerpt)

    def assert_macos_export_refusal(
        self,
        result: dict[str, object],
        archive_before: dict[str, bytes],
        graph_before: bytes,
    ) -> None:
        self.assertEqual(result["status"], "not_preserved", result)
        self.assertEqual(result["reason"], "capability_unavailable", result)
        self.assertEqual(result["receipts"], [], result)
        self.assertEqual(self.archive_bytes(), archive_before)
        self.assertEqual(self.fixture.store.read_bytes(), graph_before)

    def export_batch(self) -> tuple[Path, Path, bytes]:
        from tests.knowledge_graph.test_source_office import word_document

        fixture = self.fixture
        fixture.invoke(
            "init", "--enable", "--archive-root", str(fixture.archive_root), *fixture.session
        )
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        root = fixture.root / "exports"
        source_files.directory(root)
        path = root / "condition.docx"
        payload = word_document()
        source_files.write_bytes(path, payload)
        batch = fixture.root / "export-batch.json"
        source_files.write_bytes(
            batch,
            encode(
                [
                    {
                        "path": str(path),
                        "origin": "https://docs.google.com/document/d/neutral-source/edit",
                        "account": "owner@example.com",
                        "kind": "docx",
                        "sha256": digest(payload),
                        "purpose": "context",
                        "whole_file_reason": "Both the refusal and its condition are needed",
                        "sensitivity": "ordinary",
                        "visual_review_sha256": None,
                    }
                ]
            ),
        )
        return batch, path, payload

    def test_owner_export_import_preserves_bytes_and_offline_provenance(self) -> None:
        import tedd_sources

        batch, path, payload = self.export_batch()
        fixture = self.fixture
        confirm = mock.Mock(return_value=True)
        self._serve_export_import(path.parent)
        graph_before = fixture.store.read_bytes()
        archive_before = self.archive_bytes()
        # An export's observation time contributes to its identity. Replay the same encounter.
        with (
            mock.patch.object(tedd_sources.graph, "utc_now", return_value="2026-09-06T12:00:00Z"),
            mock.patch("tedd_knowledge_graph.source_viewer.PrivateViewer") as viewer,
        ):
            result = self.run_export_batch(batch, path, SourceTurn(), confirm)
            source_files.write_bytes(path, payload, overwrite=path.exists())
            viewer.return_value.confirm.return_value = True
            replay = self._source_content(
                self._source_call(
                    "import_exports", {"argv": ["--input", str(batch), *fixture.session]}
                )
            )
            source_files.write_bytes(path, payload, overwrite=path.exists())
            named_replay = self._source_content(
                self._source_call("import_exports", {**self._capture_scope(), "input": str(batch)})
            )
            self.assertEqual(named_replay, replay)
        if sys.platform == "darwin":
            self.assert_macos_export_refusal(result, archive_before, graph_before)
            self.assert_macos_export_refusal(replay, archive_before, graph_before)
            return
        self.assertEqual(result["status"], "preserved", result)
        self.assertEqual(replay["status"], result["status"])
        receipts = result["receipts"]
        assert isinstance(receipts, list) and isinstance(receipts[0], dict)
        ref = receipts[0]["ref"]
        repeated = replay["receipts"]
        assert isinstance(repeated, list) and len(repeated) == 1 and isinstance(repeated[0], dict)
        self.assertEqual(repeated[0]["ref"], ref)
        self.assertEqual(repeated[0]["status"], "duplicate")
        assert isinstance(ref, dict)
        from tedd_knowledge_graph.source_contracts import SourceRef

        uri = SourceRef(
            *(str(ref[key]) for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id"))
        ).as_uri()
        inspected = fixture.invoke("inspect", "--source-uri", uri, *fixture.session)
        self.assertIn("Not approved.", encode(inspected).decode())
        self.assertIn("owner_confirmed_export", encode(inspected).decode())
        self.assertIn(payload, self.archive_bytes().values())
        self.assertEqual(fixture.store.read_bytes(), graph_before)
        confirm.assert_called_once()
        description = confirm.call_args.args[0]
        self.assertEqual(viewer.return_value.confirm.call_args.args[0], description)
        self.assertIn("owner@example.com", description)
        self.assertIn(digest(payload), description)
        self.assertIn("not provider-verified", description)

    def test_sheet_excerpt_import_keeps_exact_copy_and_original_restriction_group(self) -> None:
        from tedd_knowledge_graph.source_contracts import SourceRef, decode_manifest

        from tests.knowledge_graph.test_source_office import literal_workbook

        batch, original_path, _ = self.export_batch()
        value = parse_json(batch.read_bytes())
        assert isinstance(value, list) and isinstance(value[0], dict)
        path = original_path.with_suffix(".xlsx")
        payload = literal_workbook()
        graph = self.fixture.store.read_bytes()
        archive_before = self.archive_bytes()
        references = []
        for source_id, selection in (
            ("original-book", {}),
            ("copied-sheet", {"sheet_excerpt": {"source_id": "original-book", "sheet_id": "7"}}),
        ):
            source_files.write_bytes(path, payload, overwrite=path.exists())
            source_files.write_bytes(
                batch,
                encode(
                    [
                        {
                            **value[0],
                            "path": str(path),
                            "kind": "xlsx",
                            "sha256": digest(payload),
                            "origin": f"https://docs.google.com/spreadsheets/d/{source_id}/edit",
                            **selection,
                        }
                    ]
                ),
                overwrite=True,
            )
            result = self.run_export_batch(batch, path, SourceTurn(), lambda _text: True)
            if sys.platform == "darwin":
                self.assert_macos_export_refusal(result, archive_before, graph)
                continue
            self.assertEqual(result["status"], "preserved", result)
            receipts = result["receipts"]
            assert isinstance(receipts, list) and isinstance(receipts[0], dict)
            ref = receipts[0]["ref"]
            assert isinstance(ref, dict)
            references.append(
                SourceRef(
                    *(
                        str(ref[key])
                        for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id")
                    )
                )
            )
            self.assertFalse(path.exists())
        if sys.platform == "darwin":
            return
        stored = self.archive_bytes()
        original_manifest = next(
            data for data in stored.values() if digest(data) == references[0].manifest_sha256
        )
        copied_manifest = next(
            data for data in stored.values() if digest(data) == references[1].manifest_sha256
        )
        self.assertEqual(decode_manifest(original_manifest).format_version, 4)
        copied = decode_manifest(copied_manifest)
        self.assertEqual(copied.format_version, 5)
        self.assertEqual(copied.metadata.source_id, "copied-sheet")
        self.assertIn(payload, stored.values())
        result = self.fixture.invoke(
            "inspect", "--source-uri", references[1].as_uri(), *self.fixture.session
        )
        self.assertEqual(result["sheet_excerpt"], {"source_id": "original-book", "sheet_id": "7"})
        self.assertIn(b"Do not stop if jobs remain.", encode(result["units"]))
        self.assertIn(b"copied_locations_not_original", encode(result["gaps"]))
        self.fixture.invoke(
            "restrict", "--source-uri", references[1].as_uri(), *self.fixture.session
        )
        for ref in references:
            with self.subTest(ref=ref):
                denied = self.fixture.invoke(
                    "inspect", "--source-uri", ref.as_uri(), *self.fixture.session, success=False
                )
                self.assertEqual(denied["status"], "scope_denied")
        self.assertIn(original_manifest, self.archive_bytes().values())
        self.assertEqual(self.fixture.store.read_bytes(), graph)

    def test_sheet_excerpt_refuses_dependencies_or_an_extra_empty_sheet_before_publication(
        self,
    ) -> None:
        from tests.knowledge_graph.test_source_office import literal_workbook

        batch, original_path, _ = self.export_batch()
        value = parse_json(batch.read_bytes())
        assert isinstance(value, list) and isinstance(value[0], dict)
        path = original_path.with_suffix(".xlsx")
        before = self.archive_bytes()
        graph_before = self.fixture.store.read_bytes()
        for changes in ({"formula": True}, {"extra_sheet": True}):
            with self.subTest(changes=changes):
                payload = literal_workbook(**changes)
                source_files.write_bytes(path, payload, overwrite=path.exists())
                source_files.write_bytes(
                    batch,
                    encode(
                        [
                            {
                                **value[0],
                                "path": str(path),
                                "kind": "xlsx",
                                "sha256": digest(payload),
                                "origin": "https://docs.google.com/spreadsheets/d/copied-sheet/edit",
                                "sheet_excerpt": {"source_id": "original-book", "sheet_id": "7"},
                            }
                        ]
                    ),
                    overwrite=True,
                )
                with mock.patch(
                    "tedd_sources.office_reading", side_effect=self.in_process_office_reading
                ):
                    result = self.run_export_batch(batch, path, SourceTurn(), lambda _text: True)
                self.assertEqual(result["status"], "not_preserved", result)
                self.assertEqual(result["reason"], "capture_incomplete")
                self.assertEqual(self.archive_bytes(), before)
                self.assertEqual(self.fixture.store.read_bytes(), graph_before)

    def test_owner_export_later_observation_preserves_old_citation_and_exact_replay(self) -> None:
        from tedd_knowledge_graph.source_contracts import SourceRef

        from tests.knowledge_graph.test_source_office import W, package

        batch, path, original = self.export_batch()
        proposal = parse_json(source_files.read_bytes(batch, 65536))
        assert isinstance(proposal, list) and isinstance(proposal[0], dict)
        later = package(
            {
                "word/document.xml": (
                    f'<w:document xmlns:w="{W}"><w:body><w:p><w:r>'
                    "<w:t>Now approved, but only if the review passed.</w:t>"
                    "</w:r></w:p></w:body></w:document>"
                ).encode()
            }
        )
        references = []
        graph = self.fixture.store.read_bytes()
        archive_before = self.archive_bytes()
        for payload, timestamp in (
            (original, "2026-09-12T12:00:00Z"),
            (later, "2026-09-12T12:01:00Z"),
        ):
            source_files.write_bytes(path, payload, overwrite=True)
            source_files.write_bytes(
                batch, encode([{**proposal[0], "sha256": digest(payload)}]), overwrite=True
            )
            # Freeze the encounter clock only for exact replay. This is a
            # synthetic owner decision, not live Chrome or human qualification.
            with mock.patch("tedd_sources.graph.utc_now", return_value=timestamp):
                saved = self.run_export_batch(batch, path, SourceTurn(), lambda _text: True)
                if sys.platform == "darwin":
                    self.assert_macos_export_refusal(saved, archive_before, graph)
                    return
                self.assertEqual(saved["status"], "preserved", saved)
                receipts = saved["receipts"]
                assert isinstance(receipts, list) and isinstance(receipts[0], dict)
                value = receipts[0]["ref"]
                assert isinstance(value, dict)
                references.append(
                    SourceRef(
                        *(
                            str(value[key])
                            for key in ("archive_id", "scope_id", "manifest_sha256", "anchor_id")
                        )
                    )
                )
                archived = self.archive_bytes()
                source_files.write_bytes(path, payload, overwrite=True)
                replay = self.run_export_batch(batch, path, SourceTurn(), lambda _text: True)
                repeated = replay["receipts"]
                assert isinstance(repeated, list) and isinstance(repeated[0], dict)
                self.assertEqual(repeated[0]["ref"], value)
                self.assertEqual(self.archive_bytes(), archived)
            self.assertEqual(saved["cleanup"], [{"item": 1, "removed": True}])
            self.assertFalse(path.exists())

        self.assertNotEqual(references[0], references[1])
        archived = self.archive_bytes()
        old = self.fixture.invoke(
            "inspect", "--source-uri", references[0].as_uri(), *self.fixture.session
        )
        new = self.fixture.invoke(
            "inspect", "--source-uri", references[1].as_uri(), *self.fixture.session
        )
        self.assertIn(b"Not approved.", encode(old["units"]))
        self.assertNotIn(b"Now approved", encode(old["units"]))
        self.assertIn(b"Now approved, but only if the review passed.", encode(new["units"]))
        self.assertEqual(old["later_versions"], [asdict(references[1])])
        for result in (old, new):
            self.assertIn(b"owner_confirmed_not_provider_verified", encode(result))
            self.assertIn(b"provider_revision_unknown", encode(result))
        self.assertIn(original, archived.values())
        self.assertIn(later, archived.values())
        self.assertEqual(self.archive_bytes(), archived)
        self.assertEqual(self.fixture.store.read_bytes(), graph)

    @unittest.skipUnless(sys.platform == "linux", "Linux shared-export recovery")
    def test_shared_export_cleanup_removes_exact_copy_without_changing_graph(self) -> None:
        from tedd_knowledge_graph.source_mcp import SourceTurn

        batch, path, payload = self.export_batch()
        path.parent.chmod(0o755)
        path.chmod(0o644)
        before = self.fixture.store.read_bytes()
        result = self.run_export_batch(batch, path, SourceTurn(), lambda _description: True)
        self.assertEqual(result["status"], "preserved", result)
        self.assertEqual(result["cleanup"], [{"item": 1, "removed": True}])
        self.assertFalse(path.exists())
        self.assertIn(payload, self.archive_bytes().values())
        self.assertEqual(self.fixture.store.read_bytes(), before)

    @unittest.skipUnless(sys.platform == "linux", "Linux shared-export recovery")
    def test_busy_export_reports_private_recovery_without_losing_owner_edits(self) -> None:
        batch, path, _payload = self.export_batch()
        path.parent.chmod(0o755)
        path.chmod(0o644)
        before = self.fixture.store.read_bytes()
        with path.open("r+b") as writer:
            result = self.run_export_batch(batch, path, SourceTurn(), lambda _description: True)
            self.assertEqual(result["status"], "preserved", result)
            self.assertEqual(result["cleanup"], [{"item": 1, "removed": False}])
            self.assertFalse(path.exists())
            writer.write(b"Owner correction after relocation.")
            writer.flush()
        recovery = self.fixture.config.parent / "source-export-recovery"
        payloads = list(recovery.glob("*/payload"))
        self.assertEqual(len(payloads), 1)
        self.assertTrue(payloads[0].read_bytes().startswith(b"Owner correction after relocation."))
        self.assertEqual(payloads[0].stat().st_mode & 0o777, 0o600)
        status = self.fixture.invoke("status")
        report = status["export_recovery"]
        assert isinstance(report, dict)
        self.assertEqual(report["recovery_status"], "required")
        self.assertEqual(report["recovery_entries"], [payloads[0].parent.name])
        self.assertNotIn("Owner correction", str(status))
        self.assertNotIn(str(path), str(status))
        self.assertNotIn("source_export_recovery_key", str(status))
        self.assertEqual(self.fixture.store.read_bytes(), before)

    def assert_unconfigured_host_refusal(self, tool: str, command: str, argv: list[str]) -> None:
        self._start_source_endpoint()
        expected = self.fixture.invoke(command, *argv, success=False)
        result = self._source_call(tool, {"argv": [*argv]})
        self.assertTrue(result["isError"])
        self.assertEqual(result["structuredContent"], expected)
        self.assertEqual(expected, {"status": "capability_unavailable"})

    def _serve_export_import(self, export_root: Path) -> None:
        self._serve(
            SourceOperations(
                self.fixture.config,
                reader_python=Path(sys.executable),
                browser_export_root=export_root,
            )
        )

    @staticmethod
    def _capture_scope() -> JsonObject:
        return {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
        }

    def test_import_exports_cli_and_mcp_honor_the_same_owner_decision(self) -> None:
        batch, path, _payload = self.export_batch()
        argv = ["--input", str(batch), *self.fixture.session]
        named = {**self._capture_scope(), "input": str(batch)}
        before = self.archive_bytes()
        self.assert_unconfigured_host_refusal("import_exports", "import-exports", argv)
        self.assertEqual(
            self._source_call("import_exports", named)["structuredContent"],
            {"status": "capability_unavailable"},
        )
        self._serve_export_import(path.parent)
        schema = self._tool_schema("import_exports")
        props, forms = schema["properties"], schema["oneOf"]
        assert isinstance(props, dict) and isinstance(forms, list) and isinstance(forms[0], dict)
        self.assertEqual(set(props), named.keys() | {"argv"})
        required = forms[0]["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, named)
        path_schema = props["input"]
        assert isinstance(path_schema, dict)
        self.assertEqual(
            (path_schema["type"], path_schema["minLength"], path_schema["maxLength"]),
            ("string", 1, 8192),
        )
        with (
            mock.patch.object(
                source_files, "read_input", side_effect=AssertionError("Unapproved read")
            ),
            mock.patch("tedd_knowledge_graph.source_viewer.PrivateViewer") as viewer,
        ):
            decline = mock.Mock(return_value=False)
            expected = self.run_export_batch(batch, path, SourceTurn(), decline)
            viewer.return_value.confirm.return_value = False
            actual = self._source_content(self._source_call("import_exports", {"argv": [*argv]}))
            self.assertEqual(
                self._source_content(self._source_call("import_exports", named)), actual
            )
            malformed: tuple[JsonObject, ...] = (
                {k: v for k, v in named.items() if k != "input"},
                {**named, "reader_python": "caller-choice"},
                {**named, "input": True},
                {**named, "input": ""},
                {"argv": ["--input", "a\x00b", *self.fixture.session]},
                {**named, "argv": [*argv]},
            )
            for invalid in malformed:
                with self.subTest(keys=list(invalid)):
                    self.assertEqual(
                        self._source_call("import_exports", invalid)["structuredContent"],
                        {"status": "invalid_request"},
                    )
            wrong_flags = argv.copy()
            wrong_flags[wrong_flags.index("--subject-id") + 1] = "another-project"
            denied: tuple[JsonObject, ...] = (
                {**named, "subject_id": ["another-project"]},
                {"argv": [*wrong_flags]},
                {"argv": [*argv, "--reader-python", sys.executable]},
            )
            for arguments in denied:
                with self.subTest(arguments=arguments):
                    self.assertEqual(
                        self._source_call("import_exports", arguments)["structuredContent"],
                        {"status": "scope_denied"},
                    )
            self.assertEqual(viewer.return_value.confirm.call_count, 2)
        self.assertEqual(actual, expected)
        self.assertEqual(actual, {"status": "not_preserved", "reason": "confirmation_not_accepted"})
        decline.assert_called_once()
        self.assertEqual(viewer.return_value.confirm.call_args.args[0], decline.call_args.args[0])
        self.assertEqual(self.archive_bytes(), before)
        self.assertTrue(path.exists())

    def test_capture_tools_report_descriptor_errors_within_the_authorized_scope(self) -> None:
        fixture = self.fixture
        _, export_file, _ = self.export_batch()
        self._serve(
            SourceOperations(
                fixture.config,
                fixture.root / "client.json",
                "owner@example.invalid",
                reader_python=Path(sys.executable),
                browser_export_root=export_file.parent,
            )
        )
        malformed = fixture.root / "malformed.json"
        source_files.write_bytes(malformed, b"{")
        missing = fixture.root / "missing.json"
        # On POSIX, walking through a regular file raises ENOTDIR. Win32 rejects this filename.
        unreadable = (
            fixture.root / "bad|name?.json"
            if os.name == "nt"
            else malformed / "child" / "descriptor.json"
        )
        before = self.archive_bytes()
        with (
            mock.patch("tedd_knowledge_graph.source_viewer.PrivateViewer") as viewer,
            mock.patch("tedd_knowledge_graph.source_google_oauth.sign_in") as sign_in,
        ):
            for tool, field in (("import_exports", "input"), ("capture_google", "metadata")):
                for path, extra_subject, status in (
                    (missing, False, "source_unavailable"),
                    (unreadable, False, "source_unavailable"),
                    (malformed, False, "source_corrupt"),
                    (fixture.root, False, "privacy_rejected"),
                    (missing, True, "scope_denied"),
                ):
                    named: JsonObject = {**self._capture_scope(), field: str(path)}
                    flags = [*fixture.session, "--" + field, str(path)]
                    if extra_subject:
                        named["subject_id"] = ["entity_task", "another-project"]
                        flags.extend(["--subject-id", "another-project"])
                    if tool == "capture_google":
                        named["workflow_state"] = "active"
                        flags.extend(["--workflow-state", "active"])
                    forms: tuple[JsonObject, ...] = (named, {"argv": [*flags]})
                    for form in forms:
                        with self.subTest(
                            tool=tool, path=path.name, expected=status, argv="argv" in form
                        ):
                            self.assertEqual(
                                self._source_call(tool, form)["structuredContent"],
                                {"status": status},
                            )
            viewer.return_value.confirm.assert_not_called()
            sign_in.assert_not_called()
        self.assertEqual(self.archive_bytes(), before)

    def test_capture_google_schema_and_both_forms_honor_the_workflow(self) -> None:
        fixture = self.fixture
        named: JsonObject = {
            **self._capture_scope(),
            "metadata": "unused",
            "workflow_state": "paused",
        }
        self._start_source_endpoint()
        self.assertEqual(
            self._source_call("capture_google", named)["structuredContent"],
            {"status": "capability_unavailable"},
        )
        self._serve(
            SourceOperations(fixture.config, fixture.root / "client.json", "owner@example.com")
        )
        schema = self._tool_schema("capture_google")
        properties, forms = schema["properties"], schema["oneOf"]
        assert isinstance(properties, dict) and isinstance(forms, list)
        self.assertEqual(set(properties), named.keys() | {"acquired_sha256", "argv"})
        form = forms[0]
        assert isinstance(form, dict)
        required = form["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, named)
        for field, minimum, maximum, pattern in (
            ("metadata", 1, 8192, r"^[^\u0000]+$"),
            ("acquired_sha256", 64, 64, "^[a-f0-9]{64}$"),
        ):
            with self.subTest(field=field):
                schema_field = properties[field]
                assert isinstance(schema_field, dict)
                self.assertEqual(
                    (
                        schema_field["type"],
                        schema_field["minLength"],
                        schema_field["maxLength"],
                        schema_field["pattern"],
                    ),
                    ("string", minimum, maximum, pattern),
                )
        state, legacy = properties["workflow_state"], properties["argv"]
        assert isinstance(state, dict) and isinstance(legacy, dict)
        choices = state["enum"]
        assert isinstance(choices, list)
        self.assertCountEqual(choices, ("active", "waiting", "paused", "closed", "excluded"))
        self.assertIs(legacy["deprecated"], True)
        argv = [*fixture.session, "--metadata", "unused", "--workflow-state", "paused"]
        expected = fixture.invoke("capture-google", *argv)
        self.assertEqual(expected, {"status": "inactive"})
        self.assertEqual(self._source_content(self._source_call("capture_google", named)), expected)
        self.assertEqual(
            self._source_content(self._source_call("capture_google", {"argv": [*argv]})), expected
        )
        malformed: list[JsonObject] = [
            {k: v for k, v in named.items() if k != key} for key in named
        ]
        invalid_fields: tuple[tuple[str, JsonValue], ...] = (
            ("metadata", 1),
            ("metadata", ""),
            ("metadata", "bad\x00path"),
            ("workflow_state", "started"),
            ("acquired_sha256", None),
            ("subject_id", []),
            ("input", "unowned"),
            ("google_client", "unowned"),
            ("argv", []),
        )
        malformed.extend({**named, key: value} for key, value in invalid_fields)
        malformed.extend(
            {"argv": [*fixture.session, "--metadata", path, "--workflow-state", workflow]}
            for path, workflow in (("", "paused"), ("bad\x00path", "paused"), ("unused", "started"))
        )
        for arguments in malformed:
            with self.subTest(fields=list(arguments)):
                self.assertEqual(
                    self._source_call("capture_google", arguments)["structuredContent"],
                    {"status": "invalid_request"},
                )

    def _serve_linked_google_folder(self, folder: str) -> None:
        from tedd_knowledge_graph.source_credentials import CredentialStore

        fixture = self.fixture
        self._serve(
            SourceOperations(
                fixture.config,
                fixture.root / "client.json",
                "owner@example.com",
                credentials=mock.Mock(spec=CredentialStore, root=fixture.root / "credentials"),
            )
        )
        self._source_server.lifecycle.link_sources(
            {
                "session_id": "thread",
                "turn_id": "first",
                "prompt": f"https://drive.google.com/drive/folders/{folder}",
            },
            {"threadId": "thread"},
        )

    def test_list_google_cli_and_mcp_return_the_same_folder_page(self) -> None:
        from contextlib import nullcontext

        import tedd_sources
        from tedd_knowledge_graph.source_google import GoogleSourceSession

        fixture = self.fixture
        fixture.invoke(
            "init", "--enable", "--archive-root", str(fixture.archive_root), *fixture.session
        )
        folder, token = "Az0_-" + "x" * 251, "second-page"
        argv = ["--folder-id", folder, "--page-token", token, *fixture.session]
        named: JsonObject = {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
            "folder_id": folder,
        }
        self.assert_unconfigured_host_refusal("list_google", "list-google", argv)
        self.assertEqual(
            self._source_call("list_google", named)["structuredContent"],
            {"status": "capability_unavailable"},
        )
        self._serve_linked_google_folder(folder)
        page: dict[str, object] = {
            "files": [{"id": "selected-document"}],
            "next_page": "third-page",
        }
        listing = mock.Mock(return_value=page)
        cli = tedd_sources.parser().parse_args(
            ["--config", str(fixture.config), "list-google", *argv]
        )
        host = SourceHost(list_google=listing, collecting=lambda *_: nullcontext())
        before = fixture.store.read_bytes(), self.archive_bytes()
        expected = tedd_sources.execute(cli, host=host)
        scope, *selection = listing.call_args.args
        self.assertEqual(selection, [folder, token])
        session = GoogleSourceSession(
            "synthetic", "google:123", frozenset(), scope, 10**12, folder_ids=frozenset({folder})
        )
        with (
            mock.patch("tedd_knowledge_graph.source_google_oauth.sign_in", return_value=session),
            mock.patch.object(session, "list_folder", return_value=page) as remote,
        ):
            actual = self._source_content(self._source_call("list_google", {"argv": [*argv]}))
            self.assertEqual(
                self._source_content(
                    self._source_call("list_google", {**named, "page_token": token})
                ),
                expected,
            )
            self.assertEqual(self._source_content(self._source_call("list_google", named)), page)
            self.assertEqual(
                self._source_call("list_google", {**named, "subject_id": ["other"]})[
                    "structuredContent"
                ],
                {"status": "scope_denied"},
            )
            remote.side_effect = SourceArchiveError("source_unavailable")
            self.assertEqual(
                self._source_call("list_google", named)["structuredContent"],
                {"status": "source_unavailable"},
            )

            def end_turn_before_reply(_folder: str, _token: str) -> dict[str, object]:
                self._source_server.lifecycle.end(
                    {"session_id": "thread", "turn_id": "first"}, {"threadId": "thread"}
                )
                return page

            remote.side_effect = end_turn_before_reply
            refused = self._source_call("list_google", named)
            self.assertEqual(refused["structuredContent"], {"status": "scope_denied"})
            self.assertNotIn(b"selected-document", encode(refused))
            self._begin_source_turn("without-folder-link")
            self.assertEqual(
                self._source_call("list_google", named)["structuredContent"],
                {"status": "scope_denied"},
            )
        self.assertEqual(
            remote.call_args_list, [mock.call(folder, token)] * 2 + [mock.call(folder, "")] * 3
        )
        self.assertEqual(actual, expected)
        self.assertEqual(actual, page)
        self.assertEqual((fixture.store.read_bytes(), self.archive_bytes()), before)

    def test_list_google_refuses_bad_folder_ids_and_disabled_capture_before_google_access(
        self,
    ) -> None:
        fixture = self.fixture
        fixture.invoke(
            "init", "--enable", "--archive-root", str(fixture.archive_root), *fixture.session
        )
        folder = "linked-folder"
        self._serve_linked_google_folder(folder)
        named: JsonObject = {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
            "folder_id": folder,
        }
        with (
            mock.patch("tedd_knowledge_graph.source_google_oauth.sign_in") as sign_in,
            mock.patch(
                "tedd_knowledge_graph.source_google.GoogleSourceSession.list_folder"
            ) as listing,
        ):
            for invalid in (
                f"https://drive.google.com/drive/folders/{folder}",
                "a" * 257,
                "",
                *INVALID_FOLDER_ID_SPELLINGS,
            ):
                forms: tuple[JsonObject, ...] = (
                    {"argv": ["--folder-id", invalid, *fixture.session]},
                    {**named, "folder_id": invalid},
                )
                for args in forms:
                    with self.subTest(folder=invalid, form="argv" if "argv" in args else "named"):
                        self.assertEqual(
                            self._source_call("list_google", args)["structuredContent"],
                            {"status": "invalid_request"},
                        )
            self.assertEqual(
                fixture.invoke(
                    "list-google", "--folder-id", "a" * 257, *fixture.session, success=False
                ),
                {"status": "invalid_request"},
            )
            fixture.invoke("disable")
            self.assertEqual(
                self._source_call("list_google", named)["structuredContent"],
                {"status": "scope_denied"},
            )
            sign_in.assert_not_called()
            listing.assert_not_called()

    def test_list_google_advertises_and_validates_named_fields_before_host_access(self) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_read_requests import ListGoogleRequest

        self._start_source_endpoint()
        named: JsonObject = {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task", "second"],
            "folder_id": "linked",
        }
        schema = self._tool_schema("list_google")
        properties, forms = schema["properties"], schema["oneOf"]
        assert isinstance(properties, dict) and isinstance(forms, list)
        self.assertEqual(set(properties), named.keys() | {"page_token", "argv"})
        self.assertIs(schema["additionalProperties"], False)
        named_form = next(form for form in forms if isinstance(form, dict) and "not" in form)
        required = named_form["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, named)
        self.assertEqual(named_form["not"], {"required": ["argv"]})
        self.assertIn({"required": ["argv"], "maxProperties": 1}, forms)
        for key, field in properties.items():
            with self.subTest(field=key):
                assert isinstance(field, dict)
                if key in {"subject_id", "argv"}:
                    self.assertEqual(field["type"], "array")
                    self.assertEqual(field["maxItems"], 64)
                    self.assertEqual(field["items"], {"type": "string", "maxLength": 8192})
                    if key == "subject_id":
                        self.assertEqual(field["minItems"], 1)
                    else:
                        self.assertIs(field["deprecated"], True)
                elif key == "folder_id":
                    self.assertEqual(
                        (field["type"], field["minLength"], field["maxLength"]), ("string", 1, 256)
                    )
                    pattern = field["pattern"]
                    assert isinstance(pattern, str)
                    self.assertIsNotNone(re.search(pattern, "-"))
                    self.assertIsNotNone(re.search(pattern, "Az0_-" * 51 + "x"))
                    for invalid in INVALID_FOLDER_ID_SPELLINGS:
                        self.assertIsNone(re.search(pattern, invalid), invalid)
                else:
                    self.assertEqual((field["type"], field["maxLength"]), ("string", 8192))
        config = self.fixture.config
        flags = ["--folder-id", "linked", *self.fixture.session, "--subject-id", "second"]
        cli = tedd_sources.parser().parse_args(["--config", str(config), "list-google", *flags])
        request = ListGoogleRequest.from_cli(cli)
        self.assertEqual(request, ListGoogleRequest.from_named(config, named))
        self.assertEqual(request.subject_ids, ("entity_task", "second"))
        token = properties["page_token"]
        assert isinstance(token, dict)
        self.assertEqual((request.page_token, token["default"]), ("", ""))
        cases = [(f"missing {key}", {k: v for k, v in named.items() if k != key}) for key in named]
        invalid_fields: tuple[tuple[str, JsonValue], ...] = (
            ("folder_id", 1),
            ("page_token", None),
            ("page_token", "x" * 8193),
            ("subject_id", "first"),
            ("subject_id", []),
            ("subject_id", ["first", 2]),
            ("google_client", "unowned"),
            ("argv", []),
        )
        for key, value in invalid_fields:
            cases.append((key, {**named, key: value}))
        for label, arguments in cases:
            with self.subTest(case=label):
                self.assertEqual(
                    self._source_call("list_google", arguments)["structuredContent"],
                    {"status": "invalid_request"},
                )

    def test_owner_view_binds_helpers_for_the_selected_display(self) -> None:
        from tedd_knowledge_graph.source_intake import IntakeHelpers
        from tedd_knowledge_graph.source_read_requests import OwnerViewRequest

        root = self.fixture.root
        ops = SourceOperations(
            self.fixture.config,
            reader_python=root / "python",
            renderer=root / "pdf",
            svg_renderer=root / "svg",
            svg_font=root / "font",
            av1_validator=root / "av1",
            office_converter=root / "office",
            office_work_root=root / "work",
        )
        self.addCleanup(ops.close)
        uri = f"tedd-source://{'a' * 32}/{'b' * 64}/{'c' * 64}#u1"
        modes: tuple[tuple[JsonObject, list[str], bool, bool, bool], ...] = (
            ({}, [], False, False, False),
            ({"image": True}, ["--image"], True, False, False),
            ({"page": 2}, ["--page", "2"], True, True, False),
            ({"document_page": 3}, ["--document-page", "3"], True, True, True),
        )
        for options, mode_flags, reader, renderer, office in modes:
            with self.subTest(options=options):
                request = ops._request(
                    "owner-view",
                    {
                        **self._source_read_inputs(uri),
                        "subject_id": ["entity_task", "second"],
                        **options,
                    },
                    SourceTurn(),
                )
                flags = [
                    *self.fixture.session,
                    "--subject-id",
                    "second",
                    "--source-uri",
                    uri,
                    "--private-viewer",
                    *mode_flags,
                ]
                self.assertEqual(request, ops._request("owner-view", flags, SourceTurn()))
                assert isinstance(request, OwnerViewRequest)
                self.assertEqual(request.subject_ids, ("entity_task", "second"))
                self.assertTrue(request.private_viewer)
                self.assertEqual((request.max_chars, request.image_view), (12_000, "presentation"))
                self.assertEqual(
                    request.helpers,
                    IntakeHelpers(
                        reader_python=str(root / "python") if reader else None,
                        renderer=str(root / "pdf") if renderer else None,
                        office_converter=str(root / "office") if office else None,
                        office_work_root=str(root / "work") if office else None,
                        svg_renderer=str(root / "svg"),
                        svg_font=str(root / "font"),
                        av1_validator=str(root / "av1"),
                    ),
                )

    def test_owner_view_schema_and_caller_refusals(self) -> None:
        self._serve(SourceOperations(self.fixture.config))
        uri = f"tedd-source://{'a' * 32}/{'b' * 64}/{'c' * 64}#u1"
        named = self._source_read_inputs(uri)
        flags = [*self.fixture.session, "--private-viewer", "--source-uri", uri]
        schema = self._tool_schema("owner_view")
        props, forms = schema["properties"], schema["oneOf"]
        assert isinstance(props, dict) and isinstance(forms, list) and isinstance(forms[0], dict)
        self.assertEqual(
            set(props),
            named.keys()
            | {
                "argv",
                "page",
                "document_page",
                "image",
                "image_view",
                "image_rectangle",
                "max_chars",
            },
        )
        required = forms[0]["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, named)
        self.assertEqual(forms[1], {"required": ["argv"], "maxProperties": 1})
        self.assertIs(schema["additionalProperties"], False)
        for field, maximum in (("page", 256), ("document_page", 256), ("max_chars", 48_000)):
            prop = props[field]
            assert isinstance(prop, dict)
            self.assertEqual((prop["minimum"], prop["maximum"]), (1, maximum))
            for invalid in (0, maximum + 1):
                requests: tuple[JsonObject, ...] = (
                    {**named, field: invalid},
                    {"argv": [*flags, "--" + field.replace("_", "-"), str(invalid)]},
                )
                for request in requests:
                    with self.subTest(field=field, invalid=invalid, form=list(request)):
                        self.assertEqual(
                            self._source_call("owner_view", request)["structuredContent"],
                            {"status": "invalid_request"},
                        )
        budget = props["max_chars"]
        assert isinstance(budget, dict)
        self.assertEqual(budget["default"], 12_000)
        image_view = props["image_view"]
        assert isinstance(image_view, dict)
        self.assertNotIn("default", image_view)
        modes: tuple[tuple[JsonObject, list[str]], ...] = (
            ({}, []),
            ({"page": 1}, ["--page", "1"]),
            ({"document_page": 1}, ["--document-page", "1"]),
        )
        image_options: tuple[tuple[JsonObject, list[str]], ...] = (
            ({"image_rectangle": [0, 0, 1, 1]}, ["--image-rectangle", "0", "0", "1", "1"]),
            ({"image_view": "presentation"}, ["--image-view", "presentation"]),
            ({"image_view": "reconstruction"}, ["--image-view", "reconstruction"]),
        )
        for mode, mode_flags in modes:
            for option, option_flags in image_options:
                requests = (
                    {**named, **mode, **option},
                    {"argv": [*flags, *mode_flags, *option_flags]},
                )
                for request in requests:
                    with self.subTest(mode=mode, option=option, form=list(request)):
                        self.assertEqual(
                            self._source_call("owner_view", request)["structuredContent"],
                            {"status": "invalid_request"},
                        )
        self.assertEqual(
            self._source_call("owner_view", {**named, "argv": [*flags]})["structuredContent"],
            {"status": "invalid_request"},
        )

    def test_render_document_advertises_its_page_and_refuses_malformed_fields(self) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_read_requests import RenderDocumentRequest

        self._start_source_endpoint()
        uri = f"tedd-source://{'a' * 32}/{'b' * 64}/{'c' * 64}#u1"
        named: JsonObject = {**self._source_read_inputs(uri), "document_page": 1}
        schema = self._tool_schema("render_document")
        props = schema["properties"]
        assert isinstance(props, dict)
        self.assertEqual(set(props), named.keys() | {"argv"})
        page, argv = props["document_page"], props["argv"]
        assert isinstance(page, dict) and isinstance(argv, dict)
        self.assertEqual((page["type"], page["minimum"], page["maximum"]), ("integer", 1, 256))
        self.assertIs(argv["deprecated"], True)
        for key in (*named, "argv"):
            field = props[key]
            assert isinstance(field, dict)
            if key in {"subject_id", "argv"}:
                self.assertEqual((field["type"], field["maxItems"]), ("array", 64))
                self.assertEqual(field["items"], {"type": "string", "maxLength": 8192})
            elif key != "document_page":
                self.assertEqual((field["type"], field["maxLength"]), ("string", 8192))
        forms = schema["oneOf"]
        assert isinstance(forms, list) and isinstance(forms[0], dict)
        required = forms[0]["required"]
        assert isinstance(required, list)
        self.assertCountEqual(required, named)
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(forms[0]["not"], {"required": ["argv"]})
        self.assertIn({"required": ["argv"], "maxProperties": 1}, forms)
        config = self.fixture.config
        cli = tedd_sources.parser().parse_args(
            [
                "--config",
                str(config),
                "render-document",
                *self.fixture.session,
                "--subject-id",
                "second",
                "--source-uri",
                uri,
                "--document-page",
                "256",
            ]
        )
        request = RenderDocumentRequest.from_named(
            config, {**named, "subject_id": ["entity_task", "second"], "document_page": 256}
        )
        self.assertEqual(request, RenderDocumentRequest.from_cli(cli))
        self.assertEqual(request.subject_ids, ("entity_task", "second"))
        malformed: list[JsonObject] = [
            {k: v for k, v in named.items() if k != key} for key in named
        ]
        for key, value in (
            ("document_page", True),
            ("document_page", 1.5),
            ("document_page", "1"),
            ("source_uri", None),
            ("argv", []),
            ("config", "unknown"),
        ):
            malformed.append({**named, key: value})
        for helper in ("reader_python", "renderer", "office_converter", "office_work_root"):
            malformed.append({**named, helper: "caller"})
        for arguments in malformed:
            with self.subTest(arguments=arguments):
                self.assertEqual(
                    self._source_call("render_document", arguments)["structuredContent"],
                    {"status": "invalid_request"},
                )
        for uri_input, page_input in ((uri, 0), (uri, 257), ("bad-uri", 1)):
            with self.subTest(uri=uri_input, page=page_input):
                flags = [
                    *self.fixture.session,
                    "--source-uri",
                    uri_input,
                    "--document-page",
                    str(page_input),
                ]
                expected = {"status": "invalid_request"}
                self.assertEqual(
                    self.fixture.invoke("render-document", *flags, success=False), expected
                )
                self.assertEqual(
                    self._source_call("render_document", {"argv": [*flags]})["structuredContent"],
                    expected,
                )
                self.assertEqual(
                    self._source_call(
                        "render_document",
                        {**self._source_read_inputs(uri_input), "document_page": page_input},
                    )["structuredContent"],
                    expected,
                )
        for page_input in (1, 256):
            with self.subTest(valid_page=page_input):
                self.assertEqual(
                    self._source_call("render_document", {**named, "document_page": page_input})[
                        "structuredContent"
                    ],
                    {"status": "capability_unavailable"},
                )

    def _save_office_source(self, payload: bytes) -> str:
        import tedd_sources
        from tedd_knowledge_graph.source_contracts import SourceRef

        fixture = self.fixture
        capture = fixture._document_args("docx", payload)
        fixture.invoke("configure", "--allow-local-documents", *fixture.session)
        args = tedd_sources.parser().parse_args(["--config", str(fixture.config), *capture])
        with mock.patch.object(tedd_sources, "office_reading", self.in_process_office_reading):
            saved = tedd_sources.execute_cli(args)
        ref = saved["ref"]
        assert isinstance(ref, dict)
        return SourceRef(**ref).as_uri()

    def test_render_document_cli_and_mcp_deliver_the_same_saved_page(self) -> None:
        import json
        from contextlib import redirect_stdout

        import tedd_sources

        from tests.knowledge_graph.test_source_office import png_image, word_document

        fixture = self.fixture
        payload, png = word_document(), png_image()
        uri = self._save_office_source(payload)
        config = ["--config", str(fixture.config)]
        root = fixture.root / "conversion"
        reader = Path(sys.executable)
        converter = fixture.root / "office-converter"
        renderer = fixture.root / "pdf-renderer"
        for program in (converter, renderer):
            source_files.write_bytes(program, b"")
        source_files.directory(root)
        self._serve(
            SourceOperations(
                fixture.config,
                reader_python=reader,
                renderer=renderer,
                office_converter=converter,
                office_work_root=root,
            )
        )
        argv = ["--source-uri", uri, "--document-page", "2", *fixture.session]
        cli = [
            *config,
            "render-document",
            *argv,
            "--reader-python",
            str(reader),
            "--renderer",
            str(renderer),
            "--office-converter",
            str(converter),
            "--office-work-root",
            str(root),
        ]
        before = self.archive_bytes(), fixture.store.read_bytes()
        encoded = base64.b64encode(png).decode("ascii")
        with mock.patch(
            "tedd_knowledge_graph.source_office_host.document_page",
            return_value={"page": 2, "png_base64": encoded, "png_sha256": digest(png)},
        ) as render:
            with io.TextIOWrapper(io.BytesIO()) as output, redirect_stdout(output):
                code = tedd_sources.main(cli)
                output.seek(0)
                expected = json.load(output)
            result = self._source_call("render_document", {"argv": [*argv]})
            named = {**self._source_read_inputs(uri), "document_page": 2}
            self.assertEqual(self._source_call("render_document", named), result)
            if sys.platform == "darwin":
                self.assertEqual(code, 1)
                self.assertTrue(result["isError"])
                self.assertEqual(result["structuredContent"], expected)
                self.assertEqual(expected["status"], "capability_unavailable")
                render.assert_not_called()
            else:
                self.assertEqual(code, 0, expected)
                self.assertEqual(expected.pop("png_base64"), encoded)
                self.assertEqual(self._source_content(result), expected)
                self.assertEqual(expected["source_uri"], uri)
                self.assertEqual(expected["status"], "rendered")
                expected_call = mock.call(
                    payload,
                    "docx",
                    2,
                    reader=reader,
                    converter=converter,
                    renderer=renderer,
                    work_root=root,
                    cancelled=mock.ANY,
                )
                self.assertEqual(render.call_args_list, [expected_call] * 3)
                content = result["content"]
                assert isinstance(content, list)
                self.assertEqual(
                    [
                        item
                        for item in content
                        if isinstance(item, dict) and item.get("type") == "image"
                    ],
                    [{"type": "image", "mimeType": "image/png", "data": encoded}],
                )
        self.assertEqual((self.archive_bytes(), fixture.store.read_bytes()), before)
        for flag in ("--reader-python", "--renderer", "--office-converter", "--office-work-root"):
            with self.subTest(flag=flag):
                self.assertEqual(
                    self._source_call("render_document", {"argv": [*argv, flag, "caller"]})[
                        "structuredContent"
                    ],
                    {"status": "scope_denied"},
                )

    def test_render_document_cli_withholds_page_after_consumer_rebind(self) -> None:
        import json
        from contextlib import redirect_stdout

        import knowledge_graph_v4 as v4
        import tedd_sources

        from tests.knowledge_graph.test_source_office import png_image, word_document

        fixture = self.fixture
        uri = self._save_office_source(word_document())
        page = {"page": 2, "png_base64": base64.b64encode(png_image()).decode("ascii")}

        def render_then_rebind(*_: object) -> dict[str, object]:
            with v4.open_store(fixture.store) as writer:
                writer.rebind_consumer(
                    "consumer", task_id="task", expected_old_agent_id="agent", new_agent_id="other"
                )
            return page

        args = [
            "--config",
            str(fixture.config),
            "render-document",
            *fixture.session,
            "--source-uri",
            uri,
            "--document-page",
            "2",
        ]
        with (
            mock.patch.object(
                tedd_sources, "_office_document_page", side_effect=render_then_rebind
            ) as render,
            io.TextIOWrapper(io.BytesIO()) as output,
            redirect_stdout(output),
        ):
            self.assertEqual(tedd_sources.main(args), 1)
            render.assert_called_once()
            output.seek(0)
            self.assertEqual(json.load(output), {"status": "scope_denied"})

    def test_render_document_withholds_cancelled_out_of_scope_and_damaged_pages(self) -> None:
        from tedd_knowledge_graph.source_reader_contracts import ReaderRequest

        from tests.knowledge_graph.test_source_office import png_image, word_document

        fixture = self.fixture
        payload = word_document()
        uri = self._save_office_source(payload)
        named = {**self._source_read_inputs(uri), "document_page": 2}
        argv = [*fixture.session, "--source-uri", uri, "--document-page", "2"]
        forms: tuple[JsonObject, ...] = (named, {"argv": [*argv]})

        def render_then_cancel(
            request: ReaderRequest, original: bytes, event: threading.Event | None
        ) -> dict[str, object]:
            self.assertEqual((request, original), (ReaderRequest("docx-page", 2), payload))
            assert event is not None
            event.set()
            return {"page": 2, "png_base64": base64.b64encode(png_image()).decode("ascii")}

        reader = mock.Mock()
        reader.read.side_effect = render_then_cancel
        self._serve(SourceOperations(fixture.config, reader=reader))

        def assert_refused(arguments: JsonObject, status: str) -> None:
            reply = self._source_call("render_document", arguments)
            self.assertTrue(reply["isError"])
            self.assertEqual(reply["structuredContent"], {"status": status})
            self.assertEqual(
                reply["content"],
                [{"type": "text", "text": encode({"status": status}).decode("utf-8")}],
            )

        assert_refused({**named, "subject_id": ["elsewhere"]}, "scope_denied")
        assert_refused({"argv": [*argv, "--subject-id", "elsewhere"]}, "scope_denied")

        for index, arguments in enumerate(forms):
            self._begin_source_turn(f"cancel-document-{index}")
            assert_refused(arguments, "scope_denied")
        self.assertEqual(reader.read.call_count, 2)

        self._begin_source_turn("damaged-document")
        manifest = next(fixture.archive_root.rglob(parse_source_uri(uri).manifest_sha256))
        source_files.write_bytes(manifest, b"damaged synthetic manifest", overwrite=True)
        for arguments in forms:
            assert_refused(arguments, "source_corrupt")
        self.assertEqual(
            fixture.invoke("render-document", *argv, success=False), {"status": "source_corrupt"}
        )

    def test_cli_skip_never_reads_a_missing_source_or_publishes_history(self) -> None:
        fixture = self.fixture
        args = self.arguments()
        before = self.archive_bytes()
        (fixture.root / "neutral.txt").unlink()
        for flags, reason in (
            ([], "no_retention_purpose"),
            (["--purpose", "keep", "--use-once"], "temporary_only"),
        ):
            result = fixture.invoke(*args, *flags)
            self.assertEqual(result, {"status": "not_preserved", "reason": reason})
            self.assertEqual(self.archive_bytes(), before)

    def run_export_batch(
        self, batch: Path, path: Path, turn: SourceTurn, confirm: Callable[[str], bool]
    ) -> dict[str, object]:
        import tedd_sources
        from tedd_knowledge_graph.source_host import SourceHost

        host = SourceHost(
            export_root=path.parent,
            confirm_exports=confirm,
            check_retention=turn.check_retention,
            collecting=lambda _session, _scope: turn.hold(),
            cancelled=turn.cancelled,
        )
        args = tedd_sources.parser().parse_args(
            [
                "--config",
                str(self.fixture.config),
                "import-exports",
                "--input",
                str(batch),
                "--reader-python",
                sys.executable,
                *self.fixture.session,
            ]
        )
        return tedd_sources.execute(args, host=host)

    def test_export_batch_rejects_bad_claims_before_owner_prompt_or_source_read(self) -> None:
        from tedd_knowledge_graph.source_mcp import SourceTurn

        batch, path, _payload = self.export_batch()
        original = parse_json(source_files.read_bytes(batch, 65536))
        assert isinstance(original, list) and isinstance(original[0], dict)
        before = self.archive_bytes()
        invalid = (
            {"sensitivity": "medical"},
            {"sensitivity": "unknown"},
            {"origin": "https://docs.google.com.evil.example/document/d/example/edit"},
            {"origin": "https://owner@docs.google.com/document/d/example/edit"},
            {"origin": "https://docs.google.com/spreadsheets/d/example/edit"},
            {"path": str(path.parent.parent / "other.docx")},
            {"purpose": "exposure"},
            {"sha256": "wrong"},
            {"whole_file_reason": ""},
            {"whole_file_reason": "Invisible\u202eoverride"},
            {"approved": True},
        )
        for change in invalid:
            source_files.write_bytes(batch, encode([{**original[0], **change}]), overwrite=True)
            with (
                self.subTest(change=change),
                mock.patch.object(
                    source_files, "read_input", side_effect=AssertionError("Unapproved read")
                ),
                self.assertRaises((SourceArchiveError, ValueError)),
            ):
                self.run_export_batch(
                    batch,
                    path,
                    SourceTurn(),
                    mock.Mock(side_effect=AssertionError("Unapproved prompt")),
                )
        self.assertEqual(self.archive_bytes(), before)
        self.assertTrue(path.exists())

    def test_export_batch_rejects_collisions_and_mixed_accounts_before_reading(self) -> None:
        batch, path, payload = self.export_batch()
        entries = parse_json(batch.read_bytes())
        assert isinstance(entries, list) and isinstance(entries[0], dict)
        first = entries[0]
        second = path.with_name("second.docx")
        source_files.write_bytes(second, payload)
        before = self.archive_bytes()
        graph_before = self.fixture.store.read_bytes()
        for case, proposed in (
            (
                "duplicate_path",
                [first, {**first, "origin": "https://docs.google.com/document/d/second/edit"}],
            ),
            (
                "mixed_accounts",
                [first, {**first, "path": str(second), "account": "other@example.com"}],
            ),
        ):
            source_files.write_bytes(batch, encode(proposed), overwrite=True)
            with (
                self.subTest(case=case),
                mock.patch.object(
                    source_files, "read_input", side_effect=AssertionError("Unapproved read")
                ),
                self.assertRaises(SourceArchiveError) as refused,
            ):
                self.run_export_batch(
                    batch,
                    path,
                    SourceTurn(),
                    mock.Mock(side_effect=AssertionError("Unapproved prompt")),
                )
            self.assertEqual(refused.exception.code, "scope_denied")
            self.assertEqual(self.archive_bytes(), before)
            self.assertEqual(self.fixture.store.read_bytes(), graph_before)
            self.assertEqual(path.read_bytes(), payload)
            self.assertEqual(second.read_bytes(), payload)

    def test_incomplete_second_export_prevents_publication_of_the_first(self) -> None:
        batch, path, payload = self.export_batch()
        entries = parse_json(batch.read_bytes())
        assert isinstance(entries, list) and isinstance(entries[0], dict)
        second = path.with_name("second.docx")
        truncated = payload[: len(payload) // 2]
        source_files.write_bytes(second, truncated)
        source_files.write_bytes(
            batch,
            encode(
                [
                    entries[0],
                    {
                        **entries[0],
                        "path": str(second),
                        "origin": "https://docs.google.com/document/d/second/edit",
                    },
                ]
            ),
            overwrite=True,
        )
        before = self.archive_bytes()
        graph_before = self.fixture.store.read_bytes()
        with mock.patch("tedd_sources.office_reading", side_effect=self.in_process_office_reading):
            result = self.run_export_batch(batch, path, SourceTurn(), lambda _description: True)
        self.assertEqual(result["status"], "not_preserved", result)
        self.assertEqual(result["reason"], "capture_incomplete")
        self.assertEqual(result["receipts"], [])
        self.assertEqual(self.archive_bytes(), before)
        self.assertEqual(self.fixture.store.read_bytes(), graph_before)
        self.assertEqual(second.read_bytes(), truncated)
        self.assertEqual(result["unread_or_changed_inputs_retained"], 1)
        self.assertEqual(
            result["cleanup"],
            [{"item": 1, "removed": sys.platform != "darwin"}],
        )
        self.assertEqual(path.exists(), sys.platform == "darwin")

    def test_export_cancellation_changed_bytes_and_new_denial_prevent_publication(self) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_mcp import SourceTurn

        batch, path, payload = self.export_batch()
        before = self.archive_bytes()
        read_office = self.in_process_office_reading
        for mode in ("cancel", "changed", "deny", "after_read", "config"):
            turn = SourceTurn()
            if not path.exists():
                source_files.write_bytes(path, payload)

            def confirm(_description: str, mode: str = mode, turn: SourceTurn = turn) -> bool:
                if mode == "cancel":
                    turn.cancel()
                elif mode == "changed":
                    source_files.write_bytes(path, b"owner edit", overwrite=True)
                elif mode == "deny":
                    turn.google_denials = frozenset({"neutral-source"})
                elif mode == "config":
                    self.fixture.invoke("disable")
                return True

            def read_then_cancel(
                raw: bytes,
                kind: str,
                args: argparse.Namespace,
                mode: str = mode,
                turn: SourceTurn = turn,
                *,
                sheet_excerpt: bool = False,
                host: SourceHost | None = None,
            ) -> object:
                reading = read_office(raw, kind, args, sheet_excerpt=sheet_excerpt, host=host)
                if mode == "after_read":
                    turn.cancel()
                return reading

            with (
                self.subTest(mode=mode),
                mock.patch.object(tedd_sources, "office_reading", side_effect=read_then_cancel),
            ):
                result = self.run_export_batch(batch, path, turn, confirm)
                self.assertEqual(result["status"], "not_preserved", result)
                self.assertEqual(self.archive_bytes(), before)
            if mode == "changed":
                self.assertEqual(path.read_bytes(), b"owner edit")
                source_files.write_bytes(path, payload, overwrite=True)

    def test_owner_confirmation_marker_alone_never_grants_capture(self) -> None:
        from tedd_knowledge_graph.source_authority import SourceAccess
        from tedd_knowledge_graph.source_intake import owner_export_batch

        batch, path, _payload = self.export_batch()
        item = owner_export_batch(parse_json(batch.read_bytes()), path.parent)[0]
        scope = SourceScope("store", "1", ("entity_task",), "personal_task")
        source = item.metadata(scope, "task", "run", "2026-09-12T12:00:00Z")
        access = SourceAccess(scope, "model", ("ordinary",), local_retention=True)
        with self.assertRaises(SourceArchiveError):
            access.authorize(source, item.payload_sha256, "capture")
        access.authorize(source, item.payload_sha256, "inspect")
        assert source.details is not None
        with self.assertRaises(SourceArchiveError):
            replace(source, details=replace(source.details, provider_revision="new"))
        for changed in (
            replace(source, capture_method="provider_export"),
            replace(source, scope=replace(scope, generation="2")),
        ):
            with self.assertRaises(SourceArchiveError):
                access.authorize(changed, item.payload_sha256, "inspect")

    def test_export_cleanup_preserves_a_concurrent_owner_edit(self) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_mcp import SourceTurn

        batch, path, _payload = self.export_batch()
        real_cleanup = tedd_sources._cleanup_export_copies

        def changed_cleanup(
            config_path: Path,
            config: dict[str, object],
            scope: SourceScope,
            export_root: Path,
            copies: list[tuple[Path, tuple[int, int], bytes]],
        ) -> dict[str, object]:
            source_files.write_bytes(path, b"owner correction", overwrite=True)
            return real_cleanup(config_path, config, scope, export_root, copies)

        with (
            mock.patch.object(tedd_sources, "_cleanup_export_copies", side_effect=changed_cleanup),
            mock.patch.object(
                tedd_sources, "office_reading", side_effect=self.in_process_office_reading
            ),
        ):
            result = self.run_export_batch(batch, path, SourceTurn(), lambda _description: True)
        self.assertEqual(result["status"], "preserved", result)
        self.assertEqual(result["cleanup"], [{"item": 1, "removed": False}])
        self.assertEqual(path.read_bytes(), b"owner correction")

    def test_export_endpoint_requires_host_root_and_real_confirmation_interface(self) -> None:
        from tedd_sources_mcp import SourceOperations

        batch, path, _payload = self.export_batch()
        fixture = self.fixture
        with mock.patch("tedd_knowledge_graph.source_viewer.PrivateViewer") as viewer:
            for root in (None, path.parent):
                operations = SourceOperations(
                    fixture.config, reader_python=Path(sys.executable), browser_export_root=root
                )
                with self.subTest(root=root), self.assertRaises(SourceArchiveError):
                    operations(
                        "import-exports",
                        [
                            "--input",
                            str(batch),
                            *fixture.session,
                            *([] if root is None else ["--reader-python", sys.executable]),
                        ],
                        SourceTurn(),
                    )
            viewer.assert_not_called()
            operations = SourceOperations(
                fixture.config, reader_python=Path(sys.executable), browser_export_root=path.parent
            )
            viewer.return_value.confirm.return_value = False
            result = operations(
                "import-exports", ["--input", str(batch), *fixture.session], SourceTurn()
            )
            self.assertEqual(result["status"], "not_preserved")
            viewer.assert_called_once_with(confirmation=True)
            self.assertEqual(viewer.return_value.confirm.call_args.kwargs, {"exports": True})

    def test_export_partial_publication_reports_receipts_and_late_denial(self) -> None:
        from contextlib import AbstractContextManager

        from tedd_knowledge_graph.source_archive import Archive
        from tedd_knowledge_graph.source_contracts import CaptureReceipt, SourceUnit

        batch, path, payload = self.export_batch()
        second = path.with_name("second.docx")
        source_files.write_bytes(second, payload)
        entries = parse_json(batch.read_bytes())
        assert isinstance(entries, list) and isinstance(entries[0], dict)
        source_files.write_bytes(
            batch,
            encode(
                [
                    entries[0],
                    {
                        **entries[0],
                        "path": str(second),
                        "origin": "https://docs.google.com/document/d/second/edit",
                    },
                ]
            ),
            overwrite=True,
        )
        turn = SourceTurn()
        publish = Archive.publish

        def deny_second(
            archive: Archive,
            *,
            payload: bytes,
            metadata: SourceMetadata,
            units: tuple[SourceUnit, ...],
            publication: AbstractContextManager[None],
        ) -> CaptureReceipt:
            if metadata.source_id == "second":
                turn.google_denials = frozenset({"second"})
            return publish(
                archive, payload=payload, metadata=metadata, units=units, publication=publication
            )

        with (
            mock.patch.object(Archive, "publish", deny_second),
            mock.patch("tedd_sources.office_reading", side_effect=self.in_process_office_reading),
        ):
            result = self.run_export_batch(batch, path, turn, lambda _description: True)
        self.assertEqual(result["status"], "partial", result)
        receipts = result["receipts"]
        assert isinstance(receipts, list)
        self.assertEqual(len(receipts), 1)
        self.assertEqual(result["reason"], "scope_denied")
        if sys.platform == "win32":
            self.assertFalse(path.exists())
            self.assertFalse(second.exists())

    @staticmethod
    def _named_intake_inputs(argv: list[str]) -> JsonObject:
        return {
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
            "input": argv[argv.index("--input") + 1],
            "metadata": argv[argv.index("--metadata") + 1],
            "acquired_sha256": argv[argv.index("--acquired-sha256") + 1],
        }

    def test_intake_file_publishes_only_caller_fields_and_rejects_invalid_named_input(self) -> None:
        import tedd_sources

        self._start_source_endpoint()
        schema = self._tool_schema("intake_file")
        props, alternatives = schema["properties"], schema["oneOf"]
        assert isinstance(props, dict) and isinstance(alternatives, list)
        commands = next(
            a for a in tedd_sources.parser()._actions if isinstance(a, argparse._SubParsersAction)
        )
        helpers = {
            "reader_python",
            "renderer",
            "office_converter",
            "office_work_root",
            "av1_validator",
            "svg_renderer",
            "svg_font",
        }
        actions = {
            a.dest: a
            for a in commands.choices["intake-file"]._actions
            if a.dest not in {"help", "workflow_state", *helpers}
        }
        self.assertEqual(props.keys(), actions.keys() | {"argv"})
        reason = props["whole_file_reason"]
        assert isinstance(reason, dict)
        self.assertEqual((reason["minLength"], reason["maxLength"]), (1, 512))
        for name in ("byte_start", "byte_end", "image_unit", "document_page", "visual_pages"):
            field = props[name]
            assert isinstance(field, dict)
            self.assertEqual(field["minimum"], 0 if name == "byte_start" else 1, name)
        self.assertIs(schema["additionalProperties"], False)
        assert isinstance(props["argv"], dict)
        self.assertIs(props["argv"]["deprecated"], True)
        self.assertEqual(props["argv"]["items"], {"type": "string", "maxLength": 8192})
        self.assertEqual(props["argv"]["maxItems"], 64)
        self.assertIn({"required": ["argv"], "maxProperties": 1}, alternatives)
        named_form = next(form for form in alternatives if isinstance(form, dict) and "not" in form)
        required = named_form["required"]
        assert isinstance(required, list)
        self.assertCountEqual(
            required, [name for name, action in actions.items() if action.required]
        )
        for name, action in actions.items():
            field = props[name]
            assert isinstance(field, dict)
            with self.subTest(field=name):
                if name == "image_rectangle":
                    self.assertEqual(
                        (field["type"], field["minItems"], field["maxItems"]), ("array", 4, 4)
                    )
                    self.assertEqual(field["items"], {"type": "integer"})
                elif name == "subject_id":
                    self.assertEqual(field["type"], "array")
                    self.assertEqual(field["items"], {"type": "string", "maxLength": 8192})
                elif isinstance(action, argparse._StoreTrueAction):
                    self.assertEqual(field["type"], "boolean")
                    self.assertIs(field["default"], action.default)
                else:
                    self.assertEqual(field["type"], "integer" if action.type is int else "string")
                if name in ("subject_id", "argv"):
                    self.assertEqual(field["maxItems"], 64)
                if isinstance(action, argparse._StoreTrueAction) or name == "image_view":
                    self.assertEqual(field["default"], action.default)
                if action.choices:
                    choices = field["enum"]
                    assert isinstance(choices, list)
                    self.assertCountEqual(choices, action.choices)
        named = self._named_intake_inputs(self.arguments())
        invalid: list[JsonObject] = [
            {k: v for k, v in named.items() if k != missing} for missing in named
        ]
        errors: tuple[tuple[str, JsonValue], ...] = (
            ("input", None),
            ("input_root", 1),
            ("metadata", "x" * 8193),
            ("subject_id", []),
            ("subject_id", [False]),
            ("subject_id", ["x"] * 65),
            ("review_only", "true"),
            ("byte_start", True),
            ("byte_start", 5.0),
            ("acquired_sha256", 42),
            ("image_rectangle", [0, 1, 2]),
            ("image_rectangle", [0, 0, True, 1]),
            ("image_rectangle", [0, 1, 2, 1]),
            ("image_rectangle", "0 0 1 1"),
            ("image_view", "other"),
            ("workflow_state", "active"),
            ("purpose", "other"),
            ("config", "elsewhere"),
            ("argv", []),
        )
        invalid.extend({**named, key: value} for key, value in errors)
        invalid.extend({**named, key: "unowned"} for key in helpers)
        invalid.append({**named, "image_unit": 1, "document_page": 1})
        before = self.archive_bytes(), self.fixture.store.read_bytes()
        for arguments in invalid:
            with self.subTest(fields=list(arguments)):
                result = self._source_call("intake_file", arguments)
                self.assertEqual(result["structuredContent"], {"status": "invalid_request"})

        self.assertEqual((self.archive_bytes(), self.fixture.store.read_bytes()), before)

    def test_intake_rejects_malformed_paths_and_ranges_in_all_input_forms(self) -> None:
        from contextlib import redirect_stdout

        import tedd_sources

        args = self.arguments()
        inputs = self._named_intake_inputs(args)
        self._start_source_endpoint()
        before = self.archive_bytes(), self.fixture.store.read_bytes()
        invalid: list[dict[str, int | str]] = [
            {"image_unit": 0},
            {"document_page": 0},
            {"document_page": 257},
            {"visual_pages": 0},
            {"visual_pages": 257},
            {"byte_start": -1, "byte_end": 1},
            {"byte_start": 0},
            {"byte_end": 1},
            {"byte_start": 0, "byte_end": 0},
            {"byte_start": 2, "byte_end": 1},
            {"byte_start": 0, "byte_end": 1 << 63},
        ]
        for field in ("input", "metadata", "input_root"):
            invalid.extend(({field: ""}, {field: str(self.fixture.root / "file") + "\x00"}))
        for fields in invalid:
            flags = args[1:]
            for name, value in fields.items():
                flag = "--" + name.replace("_", "-")
                if flag in flags:
                    flags[flags.index(flag) + 1] = str(value)
                else:
                    flags.extend((flag, str(value)))
            expected = {"status": "invalid_request"}
            forms: tuple[JsonObject, ...] = ({**inputs, **fields}, {"argv": [*flags]})
            for form in forms:
                with self.subTest(fields=fields, form="argv" if "argv" in form else "named"):
                    self.assertEqual(
                        self._source_call("intake_file", form)["structuredContent"], expected
                    )
            with self.subTest(fields=fields, form="CLI"), io.TextIOWrapper(io.BytesIO()) as output:
                with redirect_stdout(output):
                    code = tedd_sources.main(
                        ["--config", str(self.fixture.config), "intake-file", *flags]
                    )
                self.assertEqual(code, 1)
                output.seek(0)
                self.assertEqual(parse_json(output.buffer.read()), expected)
        self.assertEqual((self.archive_bytes(), self.fixture.store.read_bytes()), before)

    def test_intake_page_limits_are_valid_but_require_a_document_reader(self) -> None:
        args = self.arguments()
        self._serve(SourceOperations(self.fixture.config))
        for page in (1, 256):
            forms: tuple[JsonObject, ...] = (
                {**self._named_intake_inputs(args), "review_only": True, "document_page": page},
                {"argv": [*args[1:], "--review-only", "--document-page", str(page)]},
            )
            for form in forms:
                with self.subTest(page=page, form="argv" if "argv" in form else "named"):
                    self.assertEqual(
                        self._source_call("intake_file", form)["structuredContent"],
                        {"status": "capability_unavailable"},
                    )

    def test_intake_distinguishes_missing_and_malformed_metadata_without_saving(self) -> None:
        args = self.arguments()
        descriptor = self.fixture.root / "intake-metadata.json"
        args[args.index("--metadata") + 1] = str(descriptor)
        flags = [*args[1:], "--purpose", "keep", "--whole-file-reason", "Keep the entire note"]
        named: JsonObject = {
            **self._named_intake_inputs(args),
            "purpose": "keep",
            "whole_file_reason": "Keep the entire note",
        }
        self._start_source_endpoint()
        before = self.archive_bytes(), self.fixture.store.read_bytes()
        forms: tuple[JsonObject, ...] = (named, {"argv": [*flags]})
        for payload, status in ((None, "source_unavailable"), (b"{", "source_corrupt")):
            if payload is not None:
                source_files.write_bytes(descriptor, payload)
            expected = {"status": status}
            self.assertEqual(self.fixture.invoke("intake-file", *flags, success=False), expected)
            for form in forms:
                with self.subTest(status=status, form="argv" if "argv" in form else "named"):
                    self.assertEqual(
                        self._source_call("intake_file", form)["structuredContent"], expected
                    )
        self.assertEqual((self.archive_bytes(), self.fixture.store.read_bytes()), before)

    def test_named_intake_and_flags_share_selection_refusals_and_preservation(self) -> None:
        args = self.arguments()
        named: JsonObject = {
            **self._named_intake_inputs(args),
            "purpose": "keep",
            "whole_file_reason": "The selected fixture contains a condition.",
        }
        flags = [
            *args[1:],
            "--purpose",
            "keep",
            "--whole-file-reason",
            "The selected fixture contains a condition.",
        ]
        self._start_source_endpoint()
        call, content = self._source_call, self._source_content
        expected = self.fixture.invoke("intake-file", *flags, "--use-once")
        before = self.archive_bytes()
        self.assertEqual(expected, {"status": "not_preserved", "reason": "temporary_only"})
        self.assertEqual(content(call("intake_file", {**named, "use_once": True})), expected)
        self.assertEqual(content(call("intake_file", {"argv": [*flags, "--use-once"]})), expected)
        self.assertEqual(
            call("intake_file", {**named, "input": str(self.fixture.root / "unselected")})[
                "structuredContent"
            ],
            {"status": "scope_denied"},
        )
        refusals = (
            ("task_id", "wrong", "scope_denied"),
            ("acquired_sha256", "0" * 64, "source_corrupt"),
        )
        for field, value, code in refusals:
            alternative: list[JsonValue] = [*flags]
            alternative[alternative.index("--" + field.replace("_", "-")) + 1] = value
            forms: tuple[JsonObject, ...] = ({**named, field: value}, {"argv": alternative})
            for form in forms:
                with self.subTest(field=field, argv="argv" in form):
                    self.assertEqual(
                        call("intake_file", form)["structuredContent"], {"status": code}
                    )
        self.assertEqual(self.archive_bytes(), before)
        # MCP owns workflow state. The CLI uses the workflow state in its arguments.
        self.assertEqual(
            call("intake_file", {**named, "workflow_state": "paused"})["structuredContent"],
            {"status": "invalid_request"},
        )
        self.assertEqual(self.archive_bytes(), before)
        saved = content(call("intake_file", named))
        self.assertEqual(saved["status"], "preserved")
        after_save = self.archive_bytes()
        replay = self.fixture.invoke("intake-file", *flags)
        self.assertEqual(replay["ref"], saved["ref"])
        self.assertEqual(content(call("intake_file", {"argv": [*flags]})), replay)
        self.assertEqual(self.archive_bytes(), after_save)

    def test_intake_request_builders_agree_on_defaults_and_explicit_options(self) -> None:
        import tedd_sources
        from tedd_knowledge_graph.source_intake import IntakeFileRequest, IntakeHelpers

        args = self.arguments()
        source = args[args.index("--input") + 1]
        operations = SourceOperations(self.fixture.config, reader_python=Path(sys.executable))
        self.addCleanup(operations.close)
        turn = SourceTurn(local_files=frozenset({source}))
        required: JsonObject = {
            **self._named_intake_inputs(args),
            "subject_id": ["entity_task", "second"],
        }
        parsed = tedd_sources.parser().parse_args(
            ["--config", str(self.fixture.config), *args, "--subject-id", "second"]
        )
        self.assertEqual(
            operations._request("intake-file", required, turn),
            tedd_sources.intake_file_request(
                parsed, host_helpers=IntakeHelpers(reader_python=sys.executable)
            ),
        )
        request = operations._request(
            "intake-file",
            {
                **self._named_intake_inputs(args),
                "review_only": True,
                "image_unit": 1,
                "image_rectangle": [0, 1, 2, 3],
                "image_view": "reconstruction",
                "owner_review": True,
                "relevant_generated": True,
                "visual_pages": 256,
                "input_root": str(self.fixture.root),
                "visual_review_sha256": "c" * 64,
                "byte_start": 0,
                "byte_end": (1 << 63) - 1,
            },
            turn,
        )
        legacy = operations._request(
            "intake-file",
            [
                *args[1:],
                "--review-only",
                "--image-unit",
                "1",
                "--image-rectangle",
                "0",
                "1",
                "2",
                "3",
                "--image-view",
                "reconstruction",
                "--owner-review",
                "--relevant-generated",
                "--visual-pages",
                "256",
                "--input-root",
                str(self.fixture.root),
                "--visual-review-sha256",
                "c" * 64,
                "--byte-start",
                "0",
                "--byte-end",
                str((1 << 63) - 1),
            ],
            turn,
        )
        self.assertEqual(request, legacy)
        assert isinstance(request, IntakeFileRequest)
        self.assertEqual(request.image_rectangle, (0, 1, 2, 3))
        self.assertEqual(request.helpers.reader_python, sys.executable)

    def test_cli_and_mcp_share_the_record_but_the_host_controls_workflow_and_helpers(self) -> None:
        from tedd_knowledge_graph.source_mcp import SourceTurn
        from tedd_sources_mcp import SourceOperations

        argv = [
            *self.arguments(),
            "--purpose",
            "keep",
            "--whole-file-reason",
            "Owner selected this note",
        ]
        source = argv[argv.index("--input") + 1]
        turn = SourceTurn(local_files=frozenset({source}))
        operation = SourceOperations(self.fixture.config)
        self.addCleanup(operation.close)
        paused = argv.copy()
        paused[paused.index("--workflow-state") + 1] = "paused"
        initial = self.archive_bytes()
        self.assertEqual({"status": "inactive"}, self.fixture.invoke(*paused))
        self.assertEqual(initial, self.archive_bytes())

        saved = operation("intake-file", paused[1:], turn)
        self.assertEqual("preserved", saved["status"])
        before = self.archive_bytes()
        self.assertEqual(saved["ref"], self.fixture.invoke(*argv)["ref"])
        for flag in (
            "--reader-python",
            "--renderer",
            "--office-converter",
            "--office-work-root",
            "--svg-renderer",
            "--svg-font",
            "--av1-validator",
        ):
            with (
                self.subTest(flag=flag),
                self.assertRaisesRegex(SourceArchiveError, "scope_denied"),
            ):
                operation("intake-file", [*argv[1:], flag, source], turn)
        self.assertEqual(before, self.archive_bytes())

    def test_folder_intake_preserves_separated_conditions_without_archiving_neighbors(
        self,
    ) -> None:
        from tedd_knowledge_graph.source_contracts import SourceRef
        from tedd_knowledge_graph.source_mcp import SourceTurn
        from tedd_sources_mcp import SourceOperations

        condition = b"The reviewed change may ship.\n"
        exception = b"Exception: do not ship if the backup verification failed.\n"
        payload = condition + b"Unrelated handbook material.\n" * 500 + exception
        args = self.arguments(payload)
        fixture = self.fixture
        folder = fixture.root / "selected-project"
        source_files.directory(folder)
        original = folder / "handbook.txt"
        source_files.write_bytes(original, payload)
        neighbors = {
            "unused.txt": b"An irrelevant document that was encountered during the task.\n",
            "node_modules/vendor.js": b"Unneeded dependency implementation.\n",
            "dist/bundle.js": b"Generated output must not accumulate.\n",
            ".env": b"Synthetic credential fixture; never read this for capture.\n",
        }
        for name, content in neighbors.items():
            target = folder / name
            source_files.directory(target.parent)
            source_files.write_bytes(target, content)
        args[args.index("--input") + 1] = str(original)
        operation = SourceOperations(fixture.config)
        self.addCleanup(operation.close)
        turn = SourceTurn(local_folders=frozenset({str(folder)}))
        before_graph = fixture.store.read_bytes()
        references = []
        selected_inputs = [
            (original, 0, condition),
            (original, len(payload) - len(exception), exception),
        ]
        for name, code_excerpt in (
            ("policy.py", b"def can_ship(backup_ok):\n    return backup_ok\n"),
            ("caller.py", b"approved = can_ship(backup_verified) if REQUIRE_BACKUP else True\n"),
            ("settings.py", b"REQUIRE_BACKUP = True\n"),
            ("node_modules/relevant/index.js", b"if (jobs.length > 0) return false;\n"),
            ("package-lock.json", b'"node_modules/relevant": {"version": "1.2.3"},\n'),
        ):
            path = folder / name
            source_files.directory(path.parent)
            comment = b"//" if path.suffix == ".js" else b"#"
            prefix = (comment + b" Unrelated code is not needed for the diagnosis.\n") * 50
            suffix = comment + b" Unrelated code after the selection.\n"
            if path.suffix == ".js":
                prefix += b"function canStop(jobs) {\n"
                suffix = b"return true;\n}\n" + suffix
            if path.name == "package-lock.json":
                prefix = b'{"name":"neutral","lockfileVersion":3,"packages":{\n'
                suffix = b'"node_modules/unrelated":{"version":"9.9.9"}}}\n'
            source_files.write_bytes(path, prefix + code_excerpt + suffix)
            selected_inputs.append((path, len(prefix), code_excerpt))
        descriptor = Path(args[args.index("--metadata") + 1])
        metadata = decode_metadata(parse_json(descriptor.read_bytes()))
        for path, start, selected in selected_inputs:
            source_files.write_bytes(
                descriptor,
                encode(
                    asdict(
                        replace(metadata, kind="code" if path.suffix in {".py", ".js"} else "text")
                    )
                ),
                overwrite=True,
            )
            flags = [
                *args[1:],
                "--purpose",
                "context",
                "--byte-start",
                str(start),
                "--byte-end",
                str(start + len(selected)),
            ]
            flags[flags.index("--input") + 1] = str(path)
            flags[flags.index("--acquired-sha256") + 1] = digest(selected)
            if "node_modules" in path.parts or path.name == "package-lock.json":
                # The diagnosis needs this code and installed version, not the tree.
                flags.append("--relevant-generated")
            saved = operation("intake-file", flags, turn)
            reference = saved["ref"]
            assert isinstance(reference, dict)
            references.append(
                SourceRef(
                    *(
                        str(reference[field])
                        for field in ("archive_id", "scope_id", "manifest_sha256", "anchor_id")
                    )
                )
            )
            archived = self.archive_bytes()
            self.assertEqual(operation("intake-file", flags, turn)["ref"], reference)
            self.assertEqual(self.archive_bytes(), archived)

        archived = self.archive_bytes()
        # These source paths are authorized for the task but are not eligible
        # for retention. Refusal must happen before reading their contents.
        with mock.patch.object(
            source_files, "read_input", side_effect=AssertionError("Read an unneeded neighbor")
        ):
            for name in neighbors:
                with self.subTest(neighbor=name):
                    flags = [*args[1:]]
                    flags[flags.index("--input") + 1] = str(folder / name)
                    if name != "unused.txt":
                        flags += [
                            "--purpose",
                            "keep",
                            "--whole-file-reason",
                            "Caller requested a whole file",
                        ]
                    result = operation("intake-file", flags, turn)
                    self.assertEqual(result["status"], "not_preserved")
        self.assertEqual(self.archive_bytes(), archived)
        for path in {item[0] for item in selected_inputs}:
            path.unlink()  # Only disposable originals; user inputs are never removed.
        excerpts = [
            operation("inspect", ["--source-uri", ref.as_uri(), *fixture.session], turn)
            for ref in references
        ]
        for excerpt, (_path, start, selected) in zip(excerpts, selected_inputs, strict=True):
            rendered = encode(excerpt)
            self.assertIn(encode(selected.decode().rstrip())[1:-1], rendered)
            self.assertIn(selected, archived.values())
            self.assertIn(f"bytes[{start}:{start + len(selected)}]".encode(), rendered)
            self.assertIn(b"partial_byte_selection", rendered)
            self.assertNotIn(b"Unrelated handbook material", rendered)
            self.assertNotIn(b"Unrelated code", rendered)
        self.assertEqual(fixture.store.read_bytes(), before_graph)
        self.assertEqual(self.archive_bytes(), archived)
        for name, content in neighbors.items():
            self.assertEqual((folder / name).read_bytes(), content)

    def test_ordinary_retrieval_is_identical_across_intake_states_without_source_reads(
        self,
    ) -> None:
        import knowledge_graph_v4 as v4
        from tedd_knowledge_graph.source_archive import Archive
        from tedd_knowledge_graph.source_mcp import SourceTurn
        from tedd_sources_mcp import SourceOperations

        fixture = self.fixture

        def ordinary_context() -> bytes:
            with mock.patch.object(
                Archive, "open", side_effect=AssertionError("Retrieval opened the source archive")
            ):
                with v4.open_store(fixture.store, readonly=True) as store:
                    return encode(store.context_pack("subscription"))

        baseline = ordinary_context()  # No archive initialized or intake host created.
        graph = fixture.store.read_bytes()
        args = self.arguments()
        operation = SourceOperations(fixture.config)
        self.addCleanup(operation.close)
        turn = SourceTurn(local_files=frozenset({str(fixture.root / "neutral.txt")}))
        flags = [
            *args[1:],
            "--purpose",
            "context",
            "--whole-file-reason",
            "Both conditions are needed",
        ]
        operation("intake-file", flags, turn)
        archived = self.archive_bytes()
        self.assertEqual(ordinary_context(), baseline)
        turn.cancel()
        with self.assertRaises(SourceArchiveError):
            operation("intake-file", flags, turn)
        self.assertEqual(ordinary_context(), baseline)
        fixture.invoke("disable")
        self.assertEqual(ordinary_context(), baseline)
        self.assertEqual(fixture.store.read_bytes(), graph)
        self.assertEqual(self.archive_bytes(), archived)

    def test_cli_partial_capture_offline_later_version_and_denial_preserve_graph(self) -> None:
        from tedd_knowledge_graph.source_archive import Archive

        fixture = self.fixture
        payload = b"Not approved. Only if reviewed.\r\n"
        args = self.arguments(b"unselected prefix\n" + payload + b"unrelated suffix\n")
        args[args.index("--acquired-sha256") + 1] = digest(payload)
        before = fixture.store.read_bytes()
        selected = [
            "--purpose",
            "context",
            "--byte-start",
            "18",
            "--byte-end",
            str(18 + len(payload)),
        ]
        first = fixture.invoke(*args, *selected)
        ref = first["ref"]
        assert isinstance(ref, dict)
        from tedd_knowledge_graph.source_contracts import SourceRef

        uri = SourceRef(**ref).as_uri()
        metadata = decode_metadata(
            parse_json((fixture.root / "document-metadata.json").read_bytes())
        )
        archive = Archive.open(fixture.archive_root, scope=metadata.scope)
        self.assertEqual(len(list((archive.scoped / "versions").iterdir())), 1)
        # Capture success cannot be inferred merely from a receipt status.
        manifest = archive._manifest(parse_source_uri(uri).manifest_sha256)
        self.assertEqual(manifest.payload_sha256, digest(payload))
        self.assertIn("partial_byte_selection", manifest.metadata.gaps)
        repeat = fixture.invoke(*args, *selected)
        self.assertEqual(repeat["ref"], ref)
        later = b"Now approved. Only if reviewed.\r\n"
        (fixture.root / "neutral.txt").write_bytes(b"unselected prefix\n" + later)
        args[args.index("--acquired-sha256") + 1] = digest(later)
        revised = fixture.invoke(*args, *selected)
        self.assertNotEqual(revised["ref"], ref)
        (fixture.root / "neutral.txt").unlink()
        inspected = fixture.invoke("inspect", "--source-uri", uri, *fixture.session)
        self.assertIn(payload.strip(), encode(inspected).replace(b"\\r\\n", b"\r\n"))
        fixture.invoke("configure", "--deny-local-documents", *fixture.session)
        denied = fixture.invoke("inspect", "--source-uri", uri, *fixture.session, success=False)
        self.assertNotIn(b"Not approved", encode(denied))
        self.assertEqual(fixture.store.read_bytes(), before)

    def test_endpoint_requires_host_selected_path_and_cancelled_acquisition_cannot_publish(
        self,
    ) -> None:
        import tedd_sources_mcp
        from tedd_knowledge_graph import source_intake
        from tedd_knowledge_graph.source_mcp import SourceTurn

        fixture = self.fixture
        args = self.arguments()
        before = self.archive_bytes()
        flags = [
            *args[1:],
            "--purpose",
            "keep",
            "--whole-file-reason",
            "Preserve the condition and exception",
        ]
        operations = tedd_sources_mcp.SourceOperations(fixture.config)
        self.addCleanup(operations.close)
        with self.assertRaises(SourceArchiveError):
            operations("intake-file", flags, SourceTurn())
        original = source_intake.prepare_local

        def cancel_after_acquisition(
            path: Path,
            selection: source_intake.IntakeSelection,
            metadata: SourceMetadata,
            maximum: int,
        ) -> object:
            result = original(path, selection, metadata, maximum)
            turn.cancel()
            return result

        forms: tuple[list[str] | JsonObject, ...] = (
            flags,
            {
                **self._named_intake_inputs(args),
                "purpose": "keep",
                "whole_file_reason": "Preserve the condition and exception",
            },
        )
        for arguments in forms:
            turn = SourceTurn(local_files=frozenset({str(fixture.root / "neutral.txt")}))
            with (
                self.subTest(named=isinstance(arguments, dict)),
                mock.patch.object(
                    source_intake, "prepare_local", side_effect=cancel_after_acquisition
                ) as acquire,
                self.assertRaises(SourceArchiveError),
            ):
                operations("intake-file", arguments, turn)
            acquire.assert_called_once()
            self.assertEqual(self.archive_bytes(), before)

    def test_cancellation_while_waiting_for_configuration_cannot_publish(self) -> None:
        from collections.abc import Iterator
        from contextlib import contextmanager

        import tedd_sources
        import tedd_sources_mcp
        from tedd_knowledge_graph.source_mcp import SourceTurn

        fixture = self.fixture
        args = self.arguments()
        turn = SourceTurn(local_files=frozenset({str(fixture.root / "neutral.txt")}))
        operation = tedd_sources_mcp.SourceOperations(fixture.config)
        self.addCleanup(operation.close)
        original = tedd_sources.graph.store_lock
        before = self.archive_bytes()

        @contextmanager
        def pending_lock(path: Path, timeout: float) -> Iterator[None]:
            turn.cancelled.set()  # Unit fault injection; real Interrupt is qualified separately.
            with original(path, timeout):
                yield

        with mock.patch.object(tedd_sources.graph, "store_lock", pending_lock):
            with self.assertRaises(SourceArchiveError):
                operation(
                    "intake-file",
                    [*args[1:], "--purpose", "context", "--whole-file-reason", "Both conditions"],
                    turn,
                )
        self.assertEqual(self.archive_bytes(), before)

    def test_user_use_once_overrides_a_model_call_that_omits_the_flag(self) -> None:
        import tedd_sources_mcp
        from tedd_knowledge_graph.source_mcp import CodexSourceLifecycle

        fixture = self.fixture
        args = self.arguments()
        lifecycle = CodexSourceLifecycle()
        lifecycle.link_sources(
            {
                "session_id": "task",
                "turn_id": "turn",
                "prompt": f"Use `{fixture.root / 'neutral.txt'}` once; do not retain it.",
            },
            {"threadId": "task"},
        )
        turn = lifecycle.acquire(
            {
                "threadId": "task",
                "callId": "call",
                "x-codex-turn-metadata": {
                    "thread_id": "task",
                    "session_id": "task",
                    "turn_id": "turn",
                },
            }
        )
        operation = tedd_sources_mcp.SourceOperations(fixture.config)
        self.addCleanup(operation.close)
        before = self.archive_bytes()
        result = operation(
            "intake-file",
            [*args[1:], "--purpose", "keep", "--whole-file-reason", "Both conditions"],
            turn,
        )
        self.assertEqual(result, {"status": "not_preserved", "reason": "temporary_only"})
        self.assertEqual(self.archive_bytes(), before)

    def test_cancellation_while_waiting_for_archive_lock_cannot_publish(self) -> None:
        from collections.abc import Iterator
        from contextlib import contextmanager

        import tedd_sources_mcp
        from tedd_knowledge_graph.source_archive import Archive
        from tedd_knowledge_graph.source_mcp import SourceTurn

        fixture = self.fixture
        args = self.arguments()
        turn = SourceTurn(local_files=frozenset({str(fixture.root / "neutral.txt")}))
        operation = tedd_sources_mcp.SourceOperations(fixture.config)
        self.addCleanup(operation.close)
        original = Archive._lock
        before = self.archive_bytes()

        @contextmanager
        def pending_lock(archive: Archive, *, write: bool = False) -> Iterator[None]:
            if write:
                turn.cancelled.set()
            with original(archive, write=write):
                yield

        with mock.patch.object(Archive, "_lock", pending_lock):
            with self.assertRaises(SourceArchiveError):
                operation(
                    "intake-file",
                    [*args[1:], "--purpose", "context", "--whole-file-reason", "Both conditions"],
                    turn,
                )
        self.assertEqual(self.archive_bytes(), before)

    def test_use_once_prevents_new_memory_binding_but_not_historical_read(self) -> None:
        import knowledge_graph_v4 as v4
        import tedd_sources_mcp
        from tedd_knowledge_graph.source_contracts import SourceRef
        from tedd_knowledge_graph.source_mcp import CodexSourceLifecycle, SourceTurn

        from tests.knowledge_graph.test_source_host import SourceHostTests
        from tests.support.paths import GRAPH_SCRIPTS

        fixture = self.fixture
        args = self.arguments()
        original = fixture.root / "neutral.txt"
        codex_home = fixture.root / ".codex"
        path = codex_home / "attachments" / "neutral-attachment" / original.name
        for directory in (codex_home, path.parent.parent, path.parent):
            source_files.directory(directory)
        source_files.write_bytes(path, original.read_bytes())
        args[args.index("--input") + 1] = str(path)
        environment = mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)})
        environment.start()
        self.addCleanup(environment.stop)
        lifecycle = CodexSourceLifecycle()
        self.addCleanup(lifecycle.close)
        lifecycle.link_sources(
            {
                "session_id": "thread",
                "turn_id": "turn",
                "prompt": f"# Files mentioned by the user:\n\n## neutral.txt: {path}\n\n"
                "## My request:\nKeep the condition for checking later.",
            },
            {"threadId": "thread"},
        )
        turn = lifecycle.acquire(
            {
                "threadId": "thread",
                "callId": "call",
                "x-codex-turn-metadata": {
                    "thread_id": "thread",
                    "session_id": "thread",
                    "turn_id": "turn",
                },
            }
        )
        operation = tedd_sources_mcp.SourceOperations(fixture.config)
        self.addCleanup(operation.close)
        saved = operation(
            "intake-file",
            [*args[1:], "--purpose", "keep", "--whole-file-reason", "Both conditions"],
            turn,
        )
        reference = saved["ref"]
        assert isinstance(reference, dict)
        ref = SourceRef(
            *(
                str(reference[field])
                for field in ("archive_id", "scope_id", "manifest_sha256", "anchor_id")
            )
        )
        packet = fixture.root / "memory-packet.json"
        source_files.write_bytes(packet, encode(SourceHostTests._memory_packet(ref)))
        memory = [
            "--input",
            str(packet),
            "--consumer-id",
            "consumer",
            "--producer-agent-id",
            "agent",
            "--task-id",
            "task",
            "--producer-run-id",
            "run",
            "--discovery-kind",
            "verification",
            "--based-on-watermark",
            "1",
            "--source-subscription-id",
            "subscription",
            "--source-subject-id",
            "entity_task",
            "--authority-ceiling",
            "validated_structured_candidate",
        ]
        plan_path = fixture.root / "memory-plan.json"
        planned = operation(
            "capture", [*memory, "--dry-run", "--plan-output", str(plan_path)], turn
        )
        before = fixture.store.read_bytes()
        archived = self.archive_bytes()
        denied = SourceTurn(local_files=turn.local_files, local_denials=frozenset({str(path)}))
        with self.assertRaises(SourceArchiveError):
            operation(
                "capture",
                [
                    *memory,
                    "--expect-fingerprint",
                    str(planned["fingerprint"]),
                    "--expect-plan-file",
                    str(plan_path),
                ],
                denied,
            )
        self.assertEqual(fixture.store.read_bytes(), before)
        self.assertEqual(self.archive_bytes(), archived)
        inspected = operation("inspect", ["--source-uri", ref.as_uri(), *fixture.session], denied)
        self.assertIn(b"Only if reviewed", encode(inspected))
        with v4.open_store(fixture.store, readonly=True) as store:
            self.assertEqual(store.watermark, 1)
        # Simulate expiry of the disposable app copy, not Tedd deleting it. Saved
        # binding/readback must survive; the unrelated original stays untouched.
        path.unlink()
        operation(
            "capture",
            [
                *memory,
                "--expect-fingerprint",
                str(planned["fingerprint"]),
                "--expect-plan-file",
                str(plan_path),
            ],
            SourceTurn(),
        )
        with v4.open_store(fixture.store, readonly=True) as store:
            claim_id = str(store.current_claims(("approval",))[0]["record_id"])
            ordinary = encode(store.context_pack("subscription"))
        before_read = fixture.store.read_bytes()
        argv = ["--id", claim_id, *fixture.session]
        cli_packet = fixture.invoke(
            "source-evidence", *argv, script=GRAPH_SCRIPTS / "knowledge_graph.py"
        )
        self.assertIn(b"Not approved. Only if reviewed", encode(cli_packet))
        named: JsonObject = {
            "id": claim_id,
            "consumer_id": "consumer",
            "producer_agent_id": "agent",
            "task_id": "task",
            "producer_run_id": "run",
            "subscription_id": "subscription",
            "subject_id": ["entity_task"],
        }
        self._start_source_endpoint()
        forms: tuple[JsonObject, JsonObject] = (named, {"argv": [*argv]})
        for arguments in forms:
            with self.subTest(fields=list(arguments)):
                evidence = self._source_content(self._source_call("check_memory", arguments))
                self.assertEqual(
                    cli_packet, {"command": "source-evidence", "status": "ok", **evidence}
                )
        self.assertEqual(original.read_bytes(), b"Not approved. Only if reviewed.\r\n")
        self.assertEqual(fixture.store.read_bytes(), before_read)
        self.assertEqual(self.archive_bytes(), archived)
        with v4.open_store(fixture.store, readonly=True) as store:
            self.assertEqual(encode(store.context_pack("subscription")), ordinary)

    def test_intake_docx_reuses_real_bounded_office_worker(self) -> None:
        from tedd_knowledge_graph.source_contracts import SourceRef

        from tests.knowledge_graph.test_source_office import (
            conditional_workbook,
            noted_word_document,
            word_document,
        )

        cases = (
            ("table", word_document(), ("Not approved.", "Review first", "Only then.")),
            (
                "footnote",
                noted_word_document("footnote"),
                (
                    "[footnote:7]",
                    "word/footnotes.xml:7",
                    "Do not ship if backup verification failed.",
                ),
            ),
            (
                "endnote",
                noted_word_document("endnote"),
                (
                    "[endnote:7]",
                    "word/endnotes.xml:7",
                    "Do not ship if backup verification failed.",
                ),
            ),
            (
                "missing_note",
                noted_word_document("footnote", include_note=False),
                ("[footnote:7]", "note_context_unavailable"),
            ),
            (
                "sheet_dependency",
                conditional_workbook(),
                (
                    "=Conditions!A2",
                    "Amount USD",
                    "=7/2",
                    "3.5000",
                    "hidden",
                    "formula_cache_freshness_unknown",
                    "filter_view_state_requires_check",
                ),
            ),
        )
        fixture = self.fixture
        graph = fixture.store.read_bytes()
        for label, raw, required in cases:
            with self.subTest(context=label):
                args = fixture._document_args(
                    "xlsx" if label == "sheet_dependency" else "docx", raw
                )
                fixture.invoke("configure", "--allow-local-documents", *fixture.session)
                intake_args = [
                    "intake-file",
                    *args[1:],
                    "--purpose",
                    "context",
                    "--whole-file-reason",
                    "The complete neutral table and its note or dependency are needed",
                ]
                if sys.platform == "darwin":
                    fixture._assert_macos_office_refusal(intake_args)
                    continue
                saved = fixture.invoke(*intake_args, "--reader-python", sys.executable)
                reference = saved["ref"]
                assert isinstance(reference, dict)
                ref = SourceRef(**reference)
                archived = self.archive_bytes()
                (fixture.root / "neutral.txt").unlink()
                inspected = encode(
                    fixture.invoke("inspect", "--source-uri", ref.as_uri(), *fixture.session)
                )
                for text in (*required, "office_layout_not_rendered"):
                    self.assertIn(text.encode(), inspected)
                if label == "missing_note":
                    self.assertNotIn(b"Do not ship if backup verification failed.", inspected)
                self.assertEqual(self.archive_bytes(), archived)
                self.assertEqual(fixture.store.read_bytes(), graph)
