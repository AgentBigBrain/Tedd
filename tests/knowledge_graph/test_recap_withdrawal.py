"""Withdrawal follows a saved claim's supporting notes without erasing other facts."""

from __future__ import annotations

import json
from unittest import mock

import knowledge_graph as graph
import knowledge_graph_v4 as v4
import knowledge_graph_v4_integration as integration
from tedd_knowledge_graph import v4_projection
from tedd_knowledge_graph.legacy_capture import LegacyCaptureService

from tests.knowledge_graph.outcome_support import (
    INFERENCE,
    LATER,
    NOW,
    SCOPE,
    USER,
    VALIDATED,
    OutcomeFixture,
    Packet,
)

RECAP = "Serve peppermint tea without dairy."
OFFER = "Should I skip the milk jug?"
LATER_REPORT = "2026-02-12T12:00:00Z"


class RecapFixture(OutcomeFixture):
    def setUp(self) -> None:
        super().setUp()
        self.subscribe()
        original = "Mint tea, no milk."
        self.note_id = self.add_note("drink", original)
        claim = self.claim("drink", original, family="personal", observation_refs=[self.note_id])
        saved = self.save(
            {**self.packet(tier=USER, observed_at=LATER), "claims": [claim]}, ceiling=USER
        )
        [self.target] = saved["claim_outcomes"]
        self.recap = self.claim("refreshments", RECAP, family="visit")
        self.offer = self.loop(
            "loop_offer", title="Serving question", status="candidate", summary=OFFER
        )

    def add_note(self, key: str, value: str) -> str:
        saved = self.save(
            {**self.packet(tier=USER), "observations": [self.note(key, value, family="personal")]},
            ceiling=USER,
        )
        [note] = self.note_ids(saved)
        return note

    def fold(self, *others: str) -> str:
        summary = dict(self.recap, observation_refs=[self.note_id, *others])
        saved = self.save(
            {**self.packet(observed_at=NOW), "claims": [summary], "open_loops": [self.offer]}
        )
        [recap] = saved["claim_outcomes"]
        return recap

    def withdraw(self, record_id: str) -> Packet:
        args = graph.build_parser().parse_args(
            [
                "redact",
                "--id",
                record_id,
                "--producer-agent-id",
                "agent_alpha",
                "--task-id",
                "task_alpha",
                "--producer-run-id",
                "withdrawal",
                "--based-on-watermark",
                str(self.read("state")["watermark"]),
            ]
        )
        return integration.redact_v4(self.store_path, args)

    def corroborate(self, tier: str = USER) -> Packet:
        return self.save(
            {**self.packet(tier=tier, observed_at=LATER_REPORT), "claims": [self.recap]},
            ceiling=tier,
        )


class RecapWithdrawalTests(RecapFixture):
    def test_withdrawal_removes_the_saved_recap_but_keeps_unrelated_work_and_facts(self) -> None:
        packet = self.packet(observed_at=NOW)
        packet["claims"] = [
            dict(self.recap, observation_refs=[self.note_id]),
            self.claim("fruit", "Quince", family="visit"),
        ]
        packet["open_loops"] = [self.loop("loop_keys", title="Return the keys")]
        self.save(packet)
        before = self.context()
        current = {row["value"]: row["id"] for row in before["current_state"]["items"]}
        recap = current[RECAP]
        self.assertIn(b"peppermint", b"\n".join(self.signed_pages().values()))

        applied = self.withdraw(self.target)

        self.assertNotIn(RECAP, json.dumps(self.context()))
        self.assertIn(recap, applied["result"]["cascaded_ids"])
        self.assertEqual("redacted", self.payload(recap)["lifecycle"])
        self.assertEqual([], self.read("search_subscription", SCOPE, "peppermint")["results"])
        self.assertFalse(self.read("get_record", recap, 1)["payload_available"])
        self.assertEqual("open", self.payload("loop_keys")["status"])
        self.assertEqual("Quince", self.payload(current["Quince"])["value"])
        self.assertIn("Quince", json.dumps(self.context()))
        self.assertNotIn(b"peppermint", b"\n".join(self.signed_pages().values()))
        self.assertTrue(self.read("validate", full=True)["valid"])
        self.assertEqual("unchanged", self.withdraw(self.target)["status"])

    def test_an_independent_confirmation_of_the_exact_same_value_survives(self) -> None:
        recap = self.fold()
        confirmed = self.corroborate()
        self.assertEqual({recap: "corroborated"}, confirmed["claim_outcomes"])
        self.assertEqual(2, len(self.references(recap, "evidence")))
        prior = self.read("get_record", recap)

        self.withdraw(self.target)

        self.assertEqual(prior, self.read("get_record", recap))
        self.assertIn(RECAP, [row["value"] for row in self.context()["current_state"]["items"]])
        self.assertIn(b"peppermint", b"\n".join(self.signed_pages().values()))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def reschedule(self, target: str, month: int = 2) -> str:
        change = {
            "subscription_id": SCOPE,
            "target_id": target,
            "expected_revision": self.read("get_record", target)["revision"],
            "action": "reschedule",
            "new_start": f"2099-{month:02d}-01T00:00:00Z",
        }
        packet = self.packet(observed_at=f"2026-{month:02d}-15T12:00:00Z", tier=USER)
        saved = self.save({**packet, "schedule_change": change}, ceiling=USER)
        return saved["schedule_change"]["successor"]

    def test_changing_a_date_is_not_an_independent_confirmation(self) -> None:
        self.recap["valid_from"] = "2099-01-01T00:00:00Z"
        recap = self.fold()
        moved = self.reschedule(recap)
        self.assertEqual(RECAP, self.payload(moved)["value"])

        applied = self.withdraw(self.target)

        for identifier in (recap, moved):
            self.assertIn(identifier, applied["result"]["cascaded_ids"])
            self.assertFalse(self.read("get_record", identifier, 1)["payload_available"])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_a_rescheduled_recap_retains_its_independent_confirmation(self) -> None:
        self.recap["valid_from"] = "2099-01-01T00:00:00Z"
        recap = self.fold()
        self.corroborate()
        moved = self.reschedule(self.reschedule(recap), month=3)
        prior = self.read("get_record", moved)

        self.withdraw(self.target)

        self.assertEqual(prior, self.read("get_record", moved))
        self.assertEqual(RECAP, self.payload(moved)["value"])
        self.assertEqual("canceled", self.payload(recap)["lifecycle"])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_rescheduling_an_older_graph_preserves_a_direct_first_assertion(self) -> None:
        self.recap["valid_from"] = "2099-01-01T00:00:00Z"
        with mock.patch.object(LegacyCaptureService, "_input_basis", return_value={}):
            self.corroborate()
            moved = self.reschedule(self.fold())

        self.withdraw(self.target)

        self.assertEqual("current", self.payload(moved)["lifecycle"])
        self.assertEqual(RECAP, self.payload(moved)["value"])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_an_inference_alone_cannot_keep_a_withdrawn_recap_current(self) -> None:
        recap = self.fold()
        self.corroborate(INFERENCE)
        self.assertEqual(2, len(self.references(recap, "evidence")))

        self.withdraw(self.target)

        self.assertEqual("redacted", self.payload(recap)["lifecycle"])

    def test_withdrawing_the_last_cited_note_retires_the_recap(self) -> None:
        other = self.add_note("confirmed", RECAP)
        recap = self.fold(other)
        self.withdraw(self.target)
        self.assertEqual("current", self.payload(recap)["lifecycle"])
        self.assertIn(RECAP, json.dumps(self.context()))

        self.withdraw(other)

        self.assertEqual("redacted", self.payload(recap)["lifecycle"])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_unconfirmed_follow_up_is_withheld_with_its_history_intact(self) -> None:
        self.fold()
        self.assertIn(OFFER, json.dumps(self.context()))
        self.assertEqual([], self.references("loop_offer", "observation"))
        original = self.read("get_record", "loop_offer")

        result = self.withdraw(self.target)["result"]

        self.assertNotIn(OFFER, json.dumps(self.context()))
        self.assertNotIn("loop_offer", result["cascaded_ids"])
        self.assertEqual(["loop_offer"], result["withheld_candidate_ids"])
        self.assertEqual(original, self.read("get_record", "loop_offer", 1))
        self.assertEqual([], self.read("review_queue", SCOPE)["commitments"]["items"])
        self.assertNotIn("milk jug", json.dumps(self.payload("loop_offer")))
        self.assertNotIn(b"milk jug", b"\n".join(self.signed_pages().values()))
        with self.assertRaisesRegex(ValueError, "withheld"):
            graph.resolve_loop({"open_loops": [self.payload("loop_offer")]}, "loop_offer", "Done")
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_follow_up_with_its_own_other_source_is_preserved(self) -> None:
        self.fold()
        self.save(
            {**self.packet(tier=USER, observed_at=LATER_REPORT), "open_loops": [self.offer]},
            ceiling=USER,
        )
        self.assertEqual(2, len(self.references("loop_offer", "evidence")))
        prior = self.read("get_record", "loop_offer")

        self.withdraw(self.target)

        self.assertEqual(prior, self.read("get_record", "loop_offer"))
        self.assertIn(OFFER, json.dumps(self.context()))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_full_incoming_page_is_refused_before_any_change(self) -> None:
        self.fold()
        before = self.read("state")
        lookup = v4.KnowledgeGraphV4.records_referencing

        def full_page(store, targets, **kwargs):
            rows = lookup(store, targets, **kwargs)
            if self.note_id in targets:
                return rows[:1] * 2000
            return rows

        with mock.patch.object(
            v4.KnowledgeGraphV4, "records_referencing", autospec=True, side_effect=full_page
        ):
            with self.assertRaisesRegex(ValueError, "bound"):
                self.withdraw(self.target)
        self.assertEqual(before, self.read("state"))

    def test_repeating_the_same_note_does_not_give_a_recap_independent_support(self) -> None:
        recap = self.fold()
        report = self.packet(observed_at=LATER_REPORT)
        report["claims"] = [dict(self.recap, observation_refs=[self.note_id])]
        self.assertEqual({recap: "corroborated"}, self.save(report)["claim_outcomes"])
        self.assertEqual(2, len(self.references(recap, "evidence")))
        self.assertEqual([self.note_id], self.references(recap, "observation"))

        self.withdraw(self.target)

        self.assertNotIn(RECAP, json.dumps(self.context()))
        self.assertEqual("redacted", self.payload(recap)["lifecycle"])

    def test_independent_validated_confirmation_survives_loss_of_initial_packet(self) -> None:
        other_note = self.add_note("second", "Peppermint tea without dairy.")
        packet = self.packet(observed_at=NOW)
        packet["claims"] = [
            dict(self.recap, observation_refs=[other_note]),
            self.claim("selection", "Peppermint", observation_refs=[other_note]),
        ]
        self.save(packet)
        current = {row["value"]: row["id"] for row in self.context()["current_state"]["items"]}
        recap = current[RECAP]
        self.assertEqual({recap: "corroborated"}, self.corroborate(VALIDATED)["claim_outcomes"])

        self.withdraw(current["Peppermint"])

        self.assertEqual("current", self.payload(recap)["lifecycle"])
        self.assertIn(RECAP, json.dumps(self.context()))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_prior_direct_confirmation_survives_a_later_fold(self) -> None:
        direct = self.corroborate(VALIDATED)
        recap = self.fold()
        self.assertEqual({recap: "current"}, direct["claim_outcomes"])

        self.withdraw(self.target)

        self.assertEqual("current", self.payload(recap)["lifecycle"])

    def test_legacy_single_fold_loses_its_only_support(self) -> None:
        with mock.patch.object(LegacyCaptureService, "_input_basis", return_value={}):
            recap = self.fold()

        self.withdraw(self.target)

        self.assertEqual("redacted", self.payload(recap)["lifecycle"])
        self.assertFalse(self.read("get_record", recap, 1)["payload_available"])

    def test_legacy_first_assertion_predating_the_note_link_survives(self) -> None:
        with mock.patch.object(LegacyCaptureService, "_input_basis", return_value={}):
            self.corroborate()
            recap = self.fold()
        initial = self.read("get_record", recap, 1)["payload"]
        self.assertEqual([], initial["observation_refs"])
        self.assertEqual(USER, initial["source_tier"])
        self.assertEqual([self.note_id], self.references(recap, "observation"))
        before = self.read("get_record", recap)

        self.withdraw(self.target)

        self.assertEqual(before, self.read("get_record", recap))
        self.assertIn(RECAP, json.dumps(self.context()))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_legacy_merged_evidence_without_a_distinguishable_basis_keeps_history(self) -> None:
        with mock.patch.object(LegacyCaptureService, "_input_basis", return_value={}):
            recap = self.fold()
            self.corroborate(VALIDATED)
        prior = self.read("get_record", recap, 2)

        result = self.withdraw(self.target)["result"]

        self.assertEqual([recap], result["withheld_claim_ids"])
        self.assertNotIn(recap, result["cascaded_ids"])
        self.assertNotIn(RECAP, json.dumps(self.context()))
        self.assertEqual(prior, self.read("get_record", recap, 2))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_joint_notes_do_not_prove_a_whole_recap_has_independent_support(self) -> None:
        other = self.add_note("route", "Travel by rail")
        recap = self.fold(other)

        result = self.withdraw(self.target)["result"]

        self.assertNotIn(RECAP, json.dumps(self.context()))
        self.assertEqual([recap], result["withheld_claim_ids"])
        self.assertEqual(RECAP, self.read("get_record", recap, 1)["payload"]["value"])
        self.assertEqual("Travel by rail", self.payload(other)["value"])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_a_repeated_inference_does_not_confirm_the_pending_suggestion(self) -> None:
        self.fold()
        report = self.packet(tier=INFERENCE, observed_at=LATER_REPORT)
        self.save({**report, "open_loops": [self.offer]}, ceiling=INFERENCE)
        self.assertEqual(2, len(self.references("loop_offer", "evidence")))

        self.withdraw(self.target)

        self.assertNotIn(OFFER, json.dumps(self.context()))
        self.assertEqual(OFFER, self.read("get_record", "loop_offer", 1)["payload"]["summary"])

    def test_lower_tier_on_one_suggestion_survives_normalization_of_the_packet(self) -> None:
        self.fold()
        report = self.packet(tier=VALIDATED, observed_at=LATER_REPORT)
        report["open_loops"] = [dict(self.offer, source_tier=INFERENCE)]
        self.save(report)

        result = self.withdraw(self.target)["result"]

        self.assertEqual(["loop_offer"], result["withheld_candidate_ids"])
        self.assertNotIn(OFFER, json.dumps(self.context()))

    def test_a_new_confirmation_during_selection_stops_the_withdrawal(self) -> None:
        recap = self.fold()
        read_graph = v4_projection.records_graph

        def concurrent_save(*args, **kwargs):
            snapshot = read_graph(*args, **kwargs)
            self.corroborate()
            return snapshot

        with mock.patch.object(
            v4_projection, "records_graph", autospec=True, side_effect=concurrent_save
        ):
            with self.assertRaisesRegex((ValueError, v4.ConcurrencyConflict), "changed"):
                self.withdraw(self.target)
        self.assertEqual("current", self.payload(self.target)["lifecycle"])
        self.assertEqual("active", self.payload(self.note_id)["lifecycle"])
        self.assertEqual(2, len(self.references(recap, "evidence")))
        self.assertTrue(self.read("validate", full=True)["valid"])
