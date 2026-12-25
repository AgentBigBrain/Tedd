"""Withdrawal and the actual files visible during ordinary publication."""

from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import knowledge_graph as graph
import knowledge_graph_v4 as v4
import knowledge_graph_v4_integration as integration
from tedd_knowledge_graph import projection_edits
from tedd_knowledge_graph.legacy_projection import LegacyProjectionService

from tests.knowledge_graph.test_recap_withdrawal import RECAP, RecapFixture


class ManagedWithdrawalTests(RecapFixture):
    def setUp(self) -> None:
        super().setUp()
        self.fold()
        self.pages = self.signed_pages()
        self.notes = self.root / "vault" / "Notes"
        self.config = self.private_json(
            "config.json",
            {
                "schema_version": graph.CONFIG_SCHEMA_VERSION,
                "store_path": str(self.store_path),
                "vault_path": str(self.notes.parent),
                "root_name": "Notes",
                "projection_manifest_key": "8" * 64,
                "projection_root_id": "conversation",
            },
        )
        self.revision = self.read("state")["watermark"]
        self.command = [
            "redact",
            "--id",
            self.target,
            "--producer-agent-id",
            "agent_alpha",
            "--task-id",
            "task_alpha",
            "--producer-run-id",
            "withdrawal",
            "--based-on-watermark",
            str(self.revision),
        ]
        self.combined = [*self.command, "--project", "--mode", "review_safe"]

    def run_command(self, *command: str) -> tuple[int, str]:
        stream = io.StringIO()
        argv = ["graph", "--config", str(self.config), *command]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(stream), redirect_stderr(stream):
            code = graph.main()
        return code, stream.getvalue()

    def files(self) -> dict[Path, bytes]:
        return {path: path.read_bytes() for path in self.notes.rglob("*") if path.is_file()}

    def test_combined_withdrawal_retires_dependent_text_before_publication(self) -> None:
        self.assertIn(RECAP.encode(), b"\n".join(self.pages.values()))
        with mock.patch.object(
            LegacyProjectionService, "_publish_projection", side_effect=OSError("private-title")
        ):
            code, message = self.run_command(*self.combined)
        self.assertEqual(1, code)
        self.assertEqual(self.revision + 1, self.read("state")["watermark"])
        self.assertNotIn(b"peppermint", b"\n".join(self.files().values()))
        self.assertNotIn("private-title", message)
        self.assertIn("committed", message)
        self.assertIn("project", message)
        self.assertEqual(0, self.run_command("project", "--mode", "review_safe")[0])
        self.assertNotIn(b"peppermint", b"\n".join(self.signed_pages().values()))
        self.assertEqual(self.revision + 1, self.read("state")["watermark"])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_affected_owner_edit_holds_the_graph_and_every_page(self) -> None:
        page = next(path for path, data in self.pages.items() if RECAP.encode() in data)
        page.write_bytes(self.pages[page] + b"\nPrivate annotation\n")
        before = self.files()
        code, message = self.run_command(*self.combined)
        self.assertEqual(1, code)
        self.assertEqual(self.revision, self.read("state")["watermark"])
        self.assertEqual(before, self.files())
        self.assertIn("not committed", message)
        self.assertNotIn(page.name, message)
        self.assertNotIn("Private annotation", message)
        page.write_bytes(self.pages[page])
        self.assertEqual(0, self.run_command(*self.combined)[0])
        self.assertNotIn(RECAP, json.dumps(self.context()))

    def test_graph_only_has_no_authority_over_the_old_pages(self) -> None:
        before = self.files()
        self.assertEqual(0, self.run_command(*self.command)[0])
        self.assertNotIn(RECAP, json.dumps(self.context()))
        self.assertEqual(before, self.files())

    def test_retired_title_is_absent_from_names_and_inventory_at_commit(self) -> None:
        title = "Serving question"
        self.assertTrue(any(title in page.name for page in self.pages))
        self.combined[2] = "loop_offer"
        with mock.patch.object(LegacyProjectionService, "_publish_projection", side_effect=OSError):
            self.assertEqual(1, self.run_command(*self.combined)[0])
        self.assertEqual(self.revision + 1, self.read("state")["watermark"])
        for name, data in self.files().items():
            self.assertNotIn(title, name.name)
            self.assertNotIn(title.encode(), data)
        self.assertEqual(0, self.run_command("project")[0])
        self.assertIn(RECAP, json.dumps(self.context()))

    def test_preselected_older_graph_cannot_republish_during_or_after_recovery(self) -> None:
        with v4.open_store(self.store_path, readonly=True) as store:
            old, _ = integration._projection_graph(store)
        with mock.patch.object(LegacyProjectionService, "_publish_projection", side_effect=OSError):
            self.assertEqual(1, self.run_command(*self.combined)[0])
        before = self.files()
        args = (old, self.notes.parent, "Notes", "review_safe", "8" * 64, "conversation")
        with self.assertRaisesRegex(ValueError, "fresh authorized projection"):
            graph.project_graph(*args)
        self.assertEqual(before, self.files())
        self.add_note("another", "Only the new revision is current.")
        self.assertEqual(0, self.run_command("project")[0])
        before = self.files()
        self.assertEqual(graph.project_graph(*args)["status"], "stale_projection_skipped")
        self.assertEqual(before, self.files())
        self.assertNotIn(b"peppermint", b"\n".join(before.values()))
        self.assertIn(b"Only the new revision", b"\n".join(before.values()))

    def test_rollback_after_retirement_allows_fresh_ordinary_refresh(self) -> None:
        retire = LegacyProjectionService._retire_pages

        def interrupt(*args: object) -> None:
            retire(*args)
            raise OSError("before SQL commit")

        with mock.patch.object(LegacyProjectionService, "_retire_pages", interrupt):
            code, message = self.run_command(*self.combined)
        self.assertEqual(1, code)
        self.assertIn("not committed", message)
        self.assertEqual(self.read("state")["watermark"], self.revision)
        pending = json.loads((self.notes / graph.PROJECTION_MANIFEST).read_bytes())
        self.assertEqual(pending["status"], "withdrawal_pending")
        self.assertNotIn("graph_watermark", pending)
        self.assertEqual(0, self.run_command("project")[0])
        self.assertEqual(self.pages, self.signed_pages())
        self.assertEqual(0, self.run_command(*self.combined)[0])

    def test_retry_refuses_a_modified_pending_inventory(self) -> None:
        with mock.patch.object(LegacyProjectionService, "_publish_projection", side_effect=OSError):
            self.assertEqual(1, self.run_command(*self.combined)[0])
        path = self.notes / graph.PROJECTION_MANIFEST
        pending = json.loads(path.read_bytes())
        pending["expected_hashes"].clear()
        path.write_text(json.dumps(pending), encoding="utf-8")
        before = self.files()
        self.assertEqual(1, self.run_command("project")[0])
        self.assertEqual(self.files(), before)

    def test_unrelated_edits_keep_original_baselines_and_partial_status(self) -> None:
        base = self.notes / "30 Bases" / "claims.base"
        annotation = self.pages[base] + b"    columnSize:\n      formula.readable_note: 323\n"
        base.write_bytes(annotation)
        self.assertEqual(1, self.run_command("project")[0])
        code, raw = self.run_command(*self.combined)
        self.assertEqual(1, code)
        result = json.loads(raw)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["projection_status"], "incomplete")
        self.assertIs(result["projection"]["publication_complete"], False)
        self.assertNotIn(base.name, raw)
        self.assertNotIn(b"peppermint", b"\n".join(self.files().values()))
        self.assertEqual(base.read_bytes(), annotation)
        self.assertEqual(1, self.run_command("project")[0])
        base.write_bytes(self.pages[base])
        self.assertEqual(0, self.run_command("project")[0])
        self.assertEqual(self.read("state")["watermark"], self.revision + 1)

    def test_retirement_checks_the_exact_bytes_at_removal(self) -> None:
        first: list[Path] = []
        mutate = projection_edits.mutate_page

        def edit(path: Path, identity: tuple[int, int], prior: bytes, data: bytes | None) -> bool:
            if not first:
                first.append(path)
                path.write_bytes(prior + b"\nOwner addition")
            return mutate(path, identity, prior, data)

        with mock.patch.object(projection_edits, "mutate_page", edit):
            self.assertEqual(1, self.run_command(*self.combined)[0])
        self.assertEqual(self.read("state")["watermark"], self.revision)
        self.assertTrue(first[0].read_bytes().endswith(b"Owner addition"))

    def test_missing_manifest_cannot_authorize_deleting_marked_notes(self) -> None:
        (self.notes / graph.PROJECTION_MANIFEST).unlink()
        before = self.files()
        self.assertEqual(1, self.run_command(*self.combined)[0])
        self.assertEqual(self.read("state")["watermark"], self.revision)
        self.assertEqual(before, self.files())

    def test_separate_direct_support_keeps_the_same_fact_on_disk(self) -> None:
        self.corroborate()
        self.revision = self.read("state")["watermark"]
        self.combined[self.combined.index("--based-on-watermark") + 1] = str(self.revision)
        self.signed_pages()
        self.assertEqual(0, self.run_command(*self.combined)[0])
        text = b"\n".join(self.files().values())
        self.assertNotIn(b"Mint tea, no milk.", text)
        self.assertIn(RECAP.encode(), text)
        self.assertIn(RECAP, json.dumps(self.context()))
        self.assertEqual(self.read("state")["watermark"], self.revision + 1)

    def test_refused_projection_lock_and_manifest_limit_hold_the_graph(self) -> None:
        before = self.files()
        with graph.projection_lock(self.notes.parent, "Notes", 5):
            code, error = self.run_command("--lock-timeout", "0", *self.combined)
        self.assertEqual(1, code)
        self.assertIn("not committed", error)
        self.assertEqual(before, self.files())
        self.assertEqual(self.revision, self.read("state")["watermark"])
        with mock.patch.object(graph, "MAX_MANIFEST_BYTES", 10):
            self.assertEqual(1, self.run_command(*self.combined)[0])
        self.assertEqual(before, self.files())
        self.assertEqual(self.revision, self.read("state")["watermark"])

    def test_new_owner_edit_after_an_interrupted_write_is_not_signed_on_retry(self) -> None:
        def stop(path: Path, content: str, mode: int = 0o600) -> None:
            if json.loads(content).get("status") != "withdrawal_pending":
                raise OSError("before final signing")
            write(path, content, mode=mode)

        write = graph.atomic_write
        with mock.patch.object(graph, "atomic_write", stop):
            self.assertEqual(1, self.run_command(*self.combined)[0])
        dashboard = self.notes / "00 Dashboard.md"
        generated = dashboard.read_bytes()
        self.assertNotEqual(self.pages[dashboard], generated)
        edited = generated + b"\nOwner note after interruption\n"
        dashboard.write_bytes(edited)
        self.assertEqual(1, self.run_command("project")[0])
        self.assertEqual(dashboard.read_bytes(), edited)
        manifest = json.loads((self.notes / graph.PROJECTION_MANIFEST).read_bytes())
        self.assertEqual(manifest["preserved_edit_files"], [dashboard.name])
        dashboard.write_bytes(generated)
        self.assertEqual(0, self.run_command("project")[0])
        self.assertEqual(self.revision + 1, self.read("state")["watermark"])

    def test_save_between_commit_and_publication_requires_a_fresh_selection(self) -> None:
        publish = integration._publish_withdrawal_locked

        def save_first(*args):
            self.add_note("updated", "The other save must appear.")
            return publish(*args)

        with mock.patch.object(integration, "_publish_withdrawal_locked", save_first):
            code, message = self.run_command(*self.combined)
        self.assertEqual(1, code)
        self.assertIn("committed", message)
        self.assertNotIn(b"peppermint", b"\n".join(self.files().values()))
        self.assertEqual(self.revision + 2, self.read("state")["watermark"])
        code, raw = self.run_command("project")
        self.assertEqual(0, code)
        self.assertEqual(json.loads(raw)["graph_watermark"], self.revision + 2)
        self.assertIn(b"The other save must appear.", b"\n".join(self.files().values()))

    def test_expired_publication_window_requires_fresh_projection(self) -> None:
        boundary = "2099-01-01T00:00:00.000001Z"
        scheduled = self.claim("later", "Use the blue entrance.", valid_from=boundary)
        self.save({**self.packet(), "claims": [scheduled]})
        self.combined[self.combined.index("--based-on-watermark") + 1] = str(self.revision + 1)
        publish = integration._publish_withdrawal_locked
        now = "2099-01-01T00:00:00Z"

        def cross(*args):
            nonlocal now
            now = boundary
            return publish(*args)

        with (
            mock.patch.object(graph, "utc_now", lambda: now),
            mock.patch.object(v4, "utc_now", lambda: now),
        ):
            self.signed_pages()
            with mock.patch.object(integration, "_publish_withdrawal_locked", cross):
                code, message = self.run_command(*self.combined)
            self.assertEqual(1, code)
            self.assertIn("committed", message)
            self.assertEqual(now, boundary)
            self.assertNotIn(b"peppermint", b"\n".join(self.files().values()))
            code, raw = self.run_command("project")
        self.assertEqual(0, code)
        self.assertEqual(json.loads(raw)["graph_watermark"], self.revision + 2)
        self.assertNotIn("refresh_at", json.loads(raw)["hot_set"])

    def test_owner_change_between_commit_and_publication_is_preserved(self) -> None:
        publish = integration._publish_withdrawal_locked
        base = self.notes / "30 Bases" / "entities.base"
        edited = self.pages[base].replace(b"\n", b"\r\n")

        def resize(*args):
            base.write_bytes(edited)
            return publish(*args)

        with mock.patch.object(integration, "_publish_withdrawal_locked", resize):
            code, error = self.run_command(*self.combined)
        self.assertEqual(1, code)
        self.assertIn("committed", error)
        self.assertNotIn(base.name, error)
        self.assertEqual(1, self.run_command("project")[0])
        self.assertEqual(edited, base.read_bytes())
        base.write_bytes(self.pages[base])
        self.assertEqual(0, self.run_command("project")[0])
        self.assertEqual(self.read("state")["watermark"], self.revision + 1)
