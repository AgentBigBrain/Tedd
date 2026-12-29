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

    def change(self, key, action, value, destination=None):
        packet = self.edit(action, value, target=key, destination=destination)
        plan = self.preview(packet, ceiling=USER)
        for interval in plan["fact_change"]["intervals"].values():
            for ref in interval["after"]["evidence_refs"]:
                self.assertTrue(ref in plan["expected_revisions"] or ref in plan["changed_ids"])
        request = self.approved(packet, plan)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            saved = capture.execute_capture(store, request)
            self.assertEqual(plan["fact_change"], saved["fact_change"])
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            again = capture.execute_capture(store, request)
            self.assertEqual("duplicate", again["status"])
            self.assertEqual(saved["mutation_id"], again["mutation_id"])
            self.assertEqual(saved["watermark"], store.watermark)
            self.assertTrue(store.validate(full=True)["valid"])
        return saved["fact_change"]["successor"]

    def test_correct_back_to_prior_value_creates_a_new_report(self):
        old = self.payload(self.target)
        coffee = self.change(self.target, "correct", "Coffee")
        self.assertEqual(self.target, self.change(coffee, "correct", "Tea"))
        current = self.payload(self.target)
        self.assertEqual(old["valid_from"], current["valid_from"])
        self.assertEqual(old, self.read("get_record", self.target, 1)["payload"])
        self.assertEqual(
            "canceled", self.read("get_record", self.target, 2)["payload"]["lifecycle"]
        )
        self.assertTrue(set(old["evidence_refs"]).isdisjoint(current["evidence_refs"]))
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual("canceled", self.payload(coffee)["lifecycle"])

    def test_correct_third_value_back_to_second_without_losing_the_first(self):
        coffee = self.change(self.target, "correct", "Coffee")
        earlier = self.read("history", self.target)
        water = self.change(coffee, "correct", "Water")
        self.assertEqual(coffee, self.change(water, "correct", "Coffee"))
        self.assertEqual(["Coffee"], self.values(ONE))
        self.assertEqual(earlier, self.read("history", self.target))

    def restored_second_value(self):
        coffee = self.change(self.target, "correct", "Coffee")
        water = self.change(coffee, "correct", "Water")
        self.change(coffee, "undo", "Restore the coffee report")
        return coffee, water

    def test_correct_after_inner_undo_uses_a_fresh_source(self):
        coffee, water = self.restored_second_value()
        self.assertEqual(self.target, self.change(coffee, "correct", "Tea"))
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual("canceled", self.payload(water)["lifecycle"])
        self.assertEqual(1, len(self.payload(self.target)["evidence_refs"]))

    def test_second_undo_restores_original_evidence_and_leaves_canceled_history(self):
        original = self.payload(self.target)["evidence_refs"]
        coffee, water = self.restored_second_value()
        history = self.read("history", water)
        self.change(self.target, "undo", "Restore the tea report")
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual(original, self.payload(self.target)["evidence_refs"][:-1])
        self.assertEqual(history, self.read("history", water))
        self.assertEqual("canceled", self.payload(coffee)["lifecycle"])

    def restored_move(self, target):
        moved = self.change(target, "reassign", "Tea", TWO)
        corrected = self.change(moved, "correct", "Water")
        self.change(moved, "undo", "Restore tea for the colleague")
        self.assertEqual(["Tea"], self.values(TWO))
        return moved, corrected

    def test_undo_move_after_undo_of_destination_correction(self):
        moved, corrected = self.restored_move(self.target)
        self.change(self.target, "undo", "Restore the original person", TWO)
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual([], self.values(TWO))
        self.assertEqual("canceled", self.payload(moved)["lifecycle"])
        self.assertEqual("canceled", self.payload(corrected)["lifecycle"])

    def test_fresh_return_move_after_undo_of_destination_correction(self):
        moved, corrected = self.restored_move(self.target)
        self.assertEqual(self.target, self.change(moved, "reassign", "Tea", ONE))
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual([], self.values(TWO))
        self.assertEqual("canceled", self.payload(corrected)["lifecycle"])

    def test_return_move_uses_the_existing_explicit_surface(self):
        row = self.claim(
            "weekday",
            "Tea",
            surface_id="surface_existing",
            family="personal",
            subject_refs=[ONE],
            entity_refs=[ONE],
            valid_from=EARLY,
        )
        saved = self.save({**self.packet(tier=USER), "claims": [row]}, ceiling=USER)
        (first,) = saved["claim_outcomes"]
        moved = self.change(first, "reassign", "Tea", TWO)
        self.assertEqual(first, self.change(moved, "reassign", "Tea", ONE))
        self.assertEqual("surface_existing", self.payload(first)["surface_ref"])
        self.assertEqual([], self.values(TWO))

    def test_move_back_preserves_verified_prior_correction_on_original_surface(self):
        coffee = self.change(self.target, "correct", "Coffee")
        self.change(coffee, "correct", "Tea")
        first = self.read("history", coffee)
        moved, corrected = self.restored_move(self.target)
        second = self.read("history", corrected)
        self.assertEqual(self.target, self.change(moved, "reassign", "Tea", ONE))
        self.assertEqual(first, self.read("history", coffee))
        self.assertEqual(second, self.read("history", corrected))
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual([], self.values(TWO))

    def test_reused_slot_can_be_undone_twice_and_edited_again(self):
        original = self.payload(self.target)["evidence_refs"]
        coffee = self.change(self.target, "correct", "Coffee")
        self.change(coffee, "correct", "Tea")
        self.change(coffee, "undo", "Retract the return to tea")
        self.assertEqual(["Coffee"], self.values(ONE))
        self.change(self.target, "undo", "Retract the first correction too")
        self.assertEqual(original, self.payload(self.target)["evidence_refs"][:-1])
        self.assertEqual(["Tea"], self.values(ONE))
        self.assertEqual(coffee, self.change(self.target, "correct", "Coffee"))
        self.assertEqual(["Coffee"], self.values(ONE))

    def test_unrelated_cancellation_on_original_surface_blocks_a_return(self):
        coffee = self.change(self.target, "correct", "Coffee")
        moved = self.change(coffee, "reassign", "Coffee", TWO)
        self.revise_cancellation(self.target)
        before = self.read("history", self.target)
        self.assert_refusal(
            self.edit("reassign", "Coffee", target=moved, destination=ONE),
            "conflicting_history",
            "dates",
        )
        self.assertEqual(before, self.read("history", self.target))
        self.assertEqual([], self.values(ONE))
        self.assertEqual(["Coffee"], self.values(TWO))

    def test_witness_blocks_return_and_second_undo(self):
        coffee, _ = self.restored_second_value()
        self.remember("drink", "Coffee", at="2026-04-06T12:00:00Z")
        self.day = 6
        supported = self.read("history", coffee)
        self.assert_refusal(
            self.edit("correct", "Tea", target=coffee), "independent_support", "supporting"
        )
        self.assert_refusal(self.edit("undo", "Restore Tea"), "conflicting_history", "dates")
        self.assertEqual(supported, self.read("history", coffee))
        self.assertEqual(["Coffee"], self.values(ONE))

    def test_later_report_survives_a_fresh_return_to_an_earlier_interval(self):
        coffee, _ = self.restored_second_value()
        date = "2026-04-06T12:00:00Z"
        later = self.remember("drink", "Juice", at=date)
        history = self.read("history", later)
        self.day = 6
        self.assert_refusal(self.edit("undo", "Restore Tea"), "conflicting_history", "dates")
        self.assertEqual(self.target, self.change(coffee, "correct", "Tea"))
        self.assertEqual(history, self.read("history", later))
        self.assertEqual(date, self.payload(self.target)["valid_to"])
        self.assertEqual(later, self.payload(self.target)["superseded_by"])
        self.assertEqual(["Juice"], self.values(ONE))
        (old,) = self.read("current_state", "only_" + ONE, now=EARLY)["items"]
        self.assertEqual("Tea", old["value"])

    def test_shared_statement_preserves_partial_end_and_undo(self):
        other = self.remember("sport", "Kayaking", at="2026-01-06T12:00:00Z")
        for action, statement, second_value, first_value, final in (
            ("end", "She stopped both", "She stopped kayaking", ["Kayaking"], []),
            ("undo", "Restore both facts", "Restore kayaking", ["Tea"], ["Tea", "Kayaking"]),
        ):
            first = self.edit(action, statement)
            second = self.edit(action, statement, target=other)
            second["source"] = dict(first["source"])
            request = self.approved(first, self.preview(first, ceiling=USER))
            untouched = self.read("history", other)
            with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
                result = capture.execute_capture(store, request)
            self.assertEqual("captured", result["status"])
            self.assertEqual(first_value, self.values(ONE))
            self.assert_refusal(second, "fresh_evidence_required", "this target")
            hidden = {
                **second,
                "fact_change": {**second["fact_change"], "subscription_id": "only_" + TWO},
            }
            denial = self.cli_error(hidden)
            hidden["fact_change"]["target_id"] = "claim_unknown"
            self.assertEqual("scope_denied", denial["error_code"])
            self.assertEqual(denial, self.cli_error(hidden))
            self.assertEqual(untouched, self.read("history", other))
            with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
                state = store.state()
                replay = capture.execute_capture(store, request)
                self.assertEqual("duplicate", replay["status"])
                self.assertEqual(result["mutation_id"], replay["mutation_id"])
                self.assertEqual(state, store.state())
            prior = self.read("history", self.target)
            self.change(other, action, second_value)
            self.assertEqual(prior, self.read("history", self.target))
            self.assertCountEqual(final, self.values(ONE))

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
        moved = self.change(self.target, "reassign", "Tea", TWO)
        check_pages([], ["Tea"])
        self.change(moved, "correct", "Coffee")
        check_pages([], ["Coffee"])
        self.change(moved, "undo", "Keep Tea here")
        check_pages([], ["Tea"])
        self.change(moved, "reassign", "Tea", ONE)
        check_pages(["Tea"], [])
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
        plan = self.preview(reverse, ceiling=USER)
        self.assertEqual(current, plan["fact_change"]["successor"])
        self.assertEqual({current, other}, set(plan["fact_change"]["intervals"]))
        undo = self.edit("undo", "Keep Coffee here", target=current, destination=TWO)
        self.save(undo, ceiling=USER)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            state = store.state()
            with self.assertRaises(V4CLIError):
                capture.execute_capture(store, self.approved(reverse, plan))
            self.assertEqual(state, store.state())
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

    def revise_cancellation(self, key):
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

    def test_canceled_destination_modified_since_undo_is_still_occupied(self):
        key = self.cycle("reassign", "Tea", TWO)
        self.revise_cancellation(key)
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

    def check_competing_edit(self, packet, key, value):
        request = self.approved(packet, self.preview(packet, ceiling=USER))
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            apply = store.apply_changes
            before = store.watermark

            def write_first(*args, **kwargs):
                self.save(self.edit("correct", value, target=key), ceiling=USER)
                return apply(*args, **kwargs)

            with (
                patch.object(store, "apply_changes", side_effect=write_first),
                self.assertRaises(v4.ConcurrencyConflict),
            ):
                capture.execute_capture(store, request)
            self.assertEqual(before + 1, store.watermark)
            self.assertTrue(store.validate(full=True)["valid"])
        self.assertEqual([value], self.values(ONE))
        self.assertEqual([], self.values(TWO))

    def test_intervening_commit_after_undo_cannot_lose_the_winners_fact(self):
        self.cycle("end", "No longer drinks it")
        move = self.edit("reassign", "Tea", destination=TWO)
        self.check_competing_edit(move, self.target, "Coffee")

    def test_competing_statement_blocks_an_approved_outer_undo(self):
        coffee, _ = self.restored_second_value()
        self.check_competing_edit(self.edit("undo", "Restore the original"), coffee, "Milk")

    def check_interruption(self, packet, plan, keys):
        earlier = [self.read("history", key) for key in keys]
        request = self.approved(packet, plan)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            before = store.state()
            with (
                patch.object(v4_transactions, "_publish_mutation_journal", side_effect=OSError),
                self.assertRaises(OSError),
            ):
                capture.execute_capture(store, request)
            self.assertEqual(before, store.state())
            self.assertTrue(store.validate(full=True)["valid"])
        self.assertEqual(earlier, [self.read("history", key) for key in keys])
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            saved = capture.execute_capture(store, request)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            replay = capture.execute_capture(store, request)
            self.assertEqual("duplicate", replay["status"])
            self.assertEqual(saved["mutation_id"], replay["mutation_id"])
            self.assertEqual(saved["watermark"], store.watermark)
            self.assertEqual(before["watermark"] + 1, store.watermark)
            self.assertTrue(store.validate(full=True)["valid"])

    def test_interrupted_outer_undo_restores_each_revision_before_retry(self):
        coffee, water = self.restored_second_value()
        packet = self.edit("undo", "Restore the original")
        plan = self.preview(packet, ceiling=USER)
        self.assertEqual({self.target, coffee}, set(plan["fact_change"]["intervals"]))
        self.check_interruption(packet, plan, [self.target, coffee, water])
        self.assertEqual(["Tea"], self.values(ONE))

    def test_interrupted_reuse_rolls_back_then_retry_writes_only_once(self):
        other = self.cycle("reassign", "Tea", TWO)
        packet = self.edit("reassign", "Tea", destination=TWO)
        plan = self.preview(packet, ceiling=USER)
        self.assertEqual(other, plan["fact_change"]["successor"])
        self.assertEqual("canceled", plan["fact_change"]["intervals"][other]["before"]["lifecycle"])
        self.assertEqual(2, plan["expected_revisions"][other])
        self.assertEqual(2, self.read("get_record", other)["revision"])
        self.check_interruption(packet, plan, [self.target, other])
        self.assertEqual([], self.values(ONE))
        self.assertEqual(["Tea"], self.values(TWO))
