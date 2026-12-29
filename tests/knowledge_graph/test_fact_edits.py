"""Fresh edits after undo, immutable history and safe CLI refusals."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from unittest.mock import patch

import knowledge_graph_v4 as v4
import knowledge_graph_v4_capture as capture
from tedd_knowledge_graph import v4_transactions
from tedd_knowledge_graph.v4_cli_contracts import V4CLIError

from tests.knowledge_graph.outcome_support import EARLY, SCOPE, USER
from tests.knowledge_graph.test_person_memory import MAY, ONE, TWO, PeopleFixture
from tests.support.graph_cases import PLAN_KEY
from tests.support.paths import GRAPH_SCRIPTS


class FactEditTests(PeopleFixture):
    def setUp(self):
        super().setUp()
        self.target = self.remember("drink", "Tea")
        self.day = 0

    def edit(self, action, value, *, target=None, destination=None, scope=SCOPE):
        key = target or self.target
        self.day += 1
        packet = self.packet(tier=USER, observed_at=f"2026-04-{self.day:02d}T13:00:00Z")
        packet["source"]["excerpt"] = value
        packet["fact_change"] = {
            "action": action,
            "subscription_id": scope,
            "target_id": key,
            "expected_revision": self.read("get_record", key)["revision"],
        }
        if destination:
            packet["fact_change"]["subject_id"] = destination
        return packet

    def values(self, who):
        rows = self.read("current_state", "only_" + who, now=MAY)["items"]
        return [row["value"] for row in rows]

    def cycle(self, action, value, destination=None):
        before = self.payload(self.target)
        result = self.save(self.edit(action, value, destination=destination), ceiling=USER)
        successor = result["fact_change"]["successor"]
        undo = self.edit("undo", "Restore the original", destination=destination)
        self.save(undo, ceiling=USER)
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual([], self.values(TWO))
        self.assertEqual(before["evidence_refs"], self.payload(self.target)["evidence_refs"][:-1])
        self.assertTrue(self.read("validate", full=True)["valid"])
        return successor

    def test_correct_after_undo(self):
        first = self.cycle("correct", "Coffee")
        self.cycle("correct", "Water")
        self.assertEqual(first, self.cycle("correct", "Coffee"))

    def test_move_after_undo_of_correction(self):
        self.cycle("correct", "Coffee")
        self.cycle("reassign", "Tea", TWO)

    def test_fresh_move_to_another_person_leaves_first_destination_alone(self):
        first = self.cycle("reassign", "Tea", TWO)
        earlier = self.read("history", first)
        third = "entity_neighbor"
        self.save(
            {
                **self.packet(tier=USER, observed_at="2026-04-02T14:00:00Z"),
                "entities": [
                    {
                        "id": third,
                        "name": "Maya Tan",
                        "type": "person",
                        "namespace": "entity_project",
                    }
                ],
            },
            ceiling=USER,
        )
        self.subscribe(ONE, third, subscription_id="neighbors")
        packet = self.edit("reassign", "Tea", destination=third, scope="neighbors")
        other = self.save(packet, ceiling=USER)["fact_change"]["successor"]
        self.assertEqual([third], self.payload(other)["entity_refs"])
        self.assertEqual(earlier, self.read("history", first))
        self.assertEqual([], self.values(ONE))
        self.assertEqual([], self.values(TWO))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_repeat_move_to_same_person_preserves_both_histories(self):
        first = self.cycle("reassign", "Tea", TWO)
        earlier = self.read("history", first)["history"]
        for _ in range(2):
            self.assertEqual(first, self.cycle("reassign", "Tea", TWO))
        self.assertEqual(7, self.read("get_record", self.target)["revision"])
        self.assertEqual(6, self.read("get_record", first)["revision"])
        self.assertEqual(earlier, self.read("history", first)["history"][-2:])
        self.assertEqual(EARLY, self.payload(first)["valid_from"])

    def test_refreshed_person_pages_follow_the_effective_fact_after_undo(self):
        def check_pages(first, second):
            pages = self.signed_pages()
            for key, expected in ((ONE, first), (TWO, second)):
                (page,) = [
                    data.decode()
                    for path, data in pages.items()
                    if path.parent.name == "10 Entities" and f'kg_id: "{key}"'.encode() in data
                ]
                current = page.partition("\n### Current\n")[2].split("\n#", 1)[0]
                for value in ("Tea", "Coffee"):
                    self.assertEqual(value in expected, value in current)
                self.assertEqual(expected, self.values(key))

        self.save(self.edit("correct", "Coffee"), ceiling=USER)
        check_pages(["Coffee"], [])
        self.save(self.edit("undo", "The first report was accurate"), ceiling=USER)
        check_pages(["Tea"], [])
        self.save(self.edit("reassign", "Tea", destination=TWO), ceiling=USER)
        check_pages([], ["Tea"])
        self.assertEqual("Tea", self.read("get_record", self.target, 1)["payload"]["value"])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_edit_after_undo_of_end(self):
        self.cycle("end", "Stopped drinking tea")
        self.cycle("correct", "Water")
        self.cycle("end", "No longer drinks tea")
        self.cycle("reassign", "Tea", TWO)

    def cli_error(self, packet):
        config = self.private_json("config.json", {"store_path": str(self.store_path)})
        request = self.private_json("edit.json", packet)
        before = self.read("state")
        result = subprocess.run(
            [
                sys.executable,
                str(GRAPH_SCRIPTS / "knowledge_graph.py"),
                "--config",
                str(config),
                "capture",
                "--input",
                str(request),
                "--consumer-id",
                "consumer_alpha",
                "--producer-agent-id",
                "agent_alpha",
                "--task-id",
                "task_alpha",
                "--producer-run-id",
                "run_cli",
                "--discovery-kind",
                "milestone",
                "--based-on-watermark",
                "1",
                "--authority-ceiling",
                USER,
                "--allow-replace",
                "--dry-run",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual((1, ""), (result.returncode, result.stdout), result.stderr)
        self.assertEqual(before, self.read("state"))
        return json.loads(result.stderr)

    def test_unsupported_visible_fact_is_distinct_from_an_unknown_or_hidden_one(self):
        self.subscribe("entity_project", subscription_id="project")
        claim = self.claim("port", "1234", family="configuration")
        saved = self.save({**self.packet(tier=USER), "claims": [claim]}, ceiling=USER)
        key = next(iter(saved["claim_outcomes"]))
        packet = self.edit("correct", "5678", target=key, scope="project")
        error = self.cli_error(packet)
        self.assertEqual("unsupported_record_type", error.get("error_code"), error)
        self.assertIn("personal", error["error"])
        packet["fact_change"]["subscription_id"] = SCOPE
        hidden = self.cli_error(packet)
        packet["fact_change"]["target_id"] = "claim_unknown"
        self.assertEqual(hidden, self.cli_error(packet))
        self.assertEqual("The edit is unavailable in this scope", hidden["error"])
        self.assertEqual("scope_denied", hidden["error_code"])

    def test_reassign_corrected_fact_without_reactivating_old_value(self):
        correction = self.edit("correct", "Coffee")
        current = self.save(correction, ceiling=USER)["fact_change"]["successor"]
        first = self.read("history", self.target)
        move = self.edit("reassign", "Coffee", target=current, destination=TWO)
        other = self.save(move, ceiling=USER)["fact_change"]["successor"]
        self.assertEqual([], self.values(ONE))
        self.assertEqual(["Coffee"], self.values(TWO))
        reverse = self.edit("reassign", "Coffee", target=other, destination=ONE)
        self.assert_refusal(reverse, "conflicting_history", "dates")
        undo = self.edit("undo", "Keep Coffee here", target=current, destination=TWO)
        self.save(undo, ceiling=USER)
        self.assertEqual(first, self.read("history", self.target))
        self.assertEqual(["Coffee"], self.values(ONE))
        self.assertEqual([], self.values(TWO))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def assert_refusal(self, packet, code, hint):
        before = self.read("state")
        with self.assertRaises(V4CLIError) as error:
            self.preview(packet, ceiling=USER)
        self.assertEqual(code, error.exception.code)
        self.assertIn(hint, str(error.exception))
        self.assertEqual(before, self.read("state"))
        message = self.cli_error(packet)
        self.assertEqual(
            {"status": "error", "error_code": code, "error": str(error.exception)}, message
        )

    def test_independent_support_survives_end_and_undo_on_either_side(self):
        self.cycle("correct", "Coffee")
        self.remember("drink", "Tea", at="2026-04-03T11:00:00Z")
        self.day = 3
        earlier = self.payload(self.target)["evidence_refs"]
        self.cycle("end", "Stopped")
        for packet in (
            self.edit("correct", "Water"),
            self.edit("reassign", "Tea", destination=TWO),
        ):
            self.assert_refusal(packet, "independent_support", "supporting statements")
        self.assertEqual(earlier, self.payload(self.target)["evidence_refs"][:-1])
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual([], self.values(TWO))

    def test_refuse_no_op_stale_approval_and_conflicting_history_without_changes(self):
        self.assert_refusal(self.edit("correct", "Tea"), "unchanged_value", "corrected value")
        stale = self.edit("correct", "Coffee")
        self.cycle("end", "Stopped")
        self.assert_refusal(stale, "stale_approval", "preview")
        self.remember("drink", "Milk", who=TWO)
        self.assert_refusal(
            self.edit("reassign", "Tea", destination=TWO), "conflicting_history", "dates"
        )
        self.assertEqual(["Milk"], self.values(TWO))

    def test_only_visible_dependencies_receive_an_actionable_refusal(self):
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            store.apply_changes(
                [
                    {
                        "record_id": "decision_example",
                        "collection": "decisions",
                        "payload": self.decision(
                            "decision_example", entity_refs=[TWO], source_tier=USER
                        ),
                        "refs": [{"kind": "related", "target_id": self.target}],
                        "expected_revision": None,
                    }
                ],
                fingerprint="dependent",
            )
        packet = self.edit("correct", "Water")
        self.assert_refusal(packet, "affected_dependencies", "dependent records")
        packet["fact_change"]["subscription_id"] = "only_" + ONE
        self.assert_refusal(packet, "scope_denied", "unavailable")
        self.assertEqual(["Tea"], self.values(ONE))

    def test_canceled_destination_modified_since_undo_is_still_occupied(self):
        key = self.cycle("reassign", "Tea", TWO)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            row = store.get_record(key)
            store.apply_changes(
                [
                    {
                        "record_id": key,
                        "collection": "claims",
                        "payload": {**row["payload"], "ended_at": "2026-04-03T10:00:00Z"},
                        "expected_revision": row["revision"],
                    }
                ],
                fingerprint="later-cancellation",
            )
        history = self.read("history", key)
        self.assert_refusal(
            self.edit("reassign", "Tea", destination=TWO), "conflicting_history", "dates"
        )
        self.assertEqual(history, self.read("history", key))
        self.assertEqual(["Tea"], self.values(ONE))

    def approved(self, packet, plan):
        return dataclasses.replace(
            self._request(packet, USER),
            dry_run=False,
            plan_token=plan["plan_token"],
            expected_fingerprint=plan["fingerprint"],
        )

    def test_intervening_commit_after_undo_cannot_lose_the_winners_fact(self):
        self.cycle("end", "No longer drinks it")
        move = self.edit("reassign", "Tea", destination=TWO)
        request = self.approved(move, self.preview(move, ceiling=USER))
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            apply = store.apply_changes
            before = store.watermark

            def write_first(*args, **kwargs):
                self.save(self.edit("correct", "Coffee"), ceiling=USER)
                return apply(*args, **kwargs)

            with (
                patch.object(store, "apply_changes", side_effect=write_first),
                self.assertRaises(v4.ConcurrencyConflict),
            ):
                capture.execute_capture(store, request)
            self.assertEqual(before + 1, store.watermark)
            self.assertTrue(store.validate(full=True)["valid"])
        self.assertEqual(["Coffee"], self.values(ONE))
        self.assertEqual([], self.values(TWO))

    def test_interrupted_reuse_rolls_back_then_retry_writes_only_once(self):
        other = self.cycle("reassign", "Tea", TWO)
        packet = self.edit("reassign", "Tea", destination=TWO)
        plan = self.preview(packet, ceiling=USER)
        self.assertEqual(other, plan["fact_change"]["successor"])
        self.assertEqual("canceled", plan["fact_change"]["intervals"][other]["before"]["lifecycle"])
        self.assertEqual(2, plan["expected_revisions"][other])
        request = self.approved(packet, plan)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            before = store.state()
            with (
                patch.object(v4_transactions, "_publish_mutation_journal", side_effect=OSError),
                self.assertRaises(OSError),
            ):
                capture.execute_capture(store, request)
            self.assertEqual(before, store.state())
            self.assertEqual(2, store.get_record(other)["revision"])
            self.assertTrue(store.validate(full=True)["valid"])
            saved = capture.execute_capture(store, request)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            retry = capture.execute_capture(store, request)
            self.assertEqual("duplicate", retry["status"])
            self.assertEqual(saved["watermark"], store.watermark)
            self.assertEqual(saved["mutation_id"], retry["mutation_id"])
            self.assertTrue(store.validate(full=True)["valid"])
        self.assertEqual([], self.values(ONE))
        self.assertEqual(["Tea"], self.values(TWO))
