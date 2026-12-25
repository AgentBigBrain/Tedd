"""An explicit change addresses just one pending revision and its effective interval."""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from unittest.mock import patch

import knowledge_graph as legacy
import knowledge_graph_v4 as v4
import knowledge_graph_v4_capture as capture
from tedd_knowledge_graph import v4_schedule
from tedd_knowledge_graph.v4_cli_contracts import V4CLIError

from tests.knowledge_graph.outcome_support import SCOPE, USER, OutcomeFixture
from tests.knowledge_graph.test_cross_release_graph import RC19, release_scripts
from tests.knowledge_graph.test_fold_notes import FoldFixture
from tests.support.graph_cases import PLAN_KEY
from tests.support.graph_cases import change as entity_change
from tests.support.paths import GRAPH_SCRIPTS

NOW = "2098-12-20T10:00:00Z"
JAN = "2099-01-01T00:00:00Z"
FEB = "2099-02-01T00:00:00Z"
MAR = "2099-03-01T00:00:00Z"


class ScheduleTests(OutcomeFixture):
    def setUp(self):
        super().setUp()
        self.subscribe()
        now = patch.object(legacy, "utc_now", return_value=NOW)
        self.clock = now.start()
        self.addCleanup(now.stop)

    def instruction(self, setting, when, *, reported="2098-12-01T00:00:00Z"):
        claim = self.claim(
            "layout",
            f"Prefer: {setting}. When: replying. Because: clarity.",
            family="preference",
            valid_from=when,
            conflict_policy="replace",
            entity_refs=["entity_project"],
        )
        saved = self.save(
            {**self.packet(observed_at=reported, tier=USER), "claims": [claim]},
            ceiling=USER,
        )
        return next(iter(saved["claim_outcomes"]))

    def styles(self):
        return [
            tuple(
                row["value"].split(".")[0]
                for row in self.read("preferences", SCOPE, now=day)["items"]
            )
            for day in (NOW, JAN, FEB, MAR)
        ]

    def edit(self, target, action="reschedule", start=FEB, *, at=NOW):
        return {
            **self.packet(observed_at=at, tier=USER),
            "schedule_change": {
                "subscription_id": SCOPE,
                "target_id": target,
                "expected_revision": self.read("get_record", target)["revision"],
                "action": action,
                **({"new_start": start} if action == "reschedule" else {}),
            },
        }

    def competing(self, family):
        for start, value in (("2098-12-01T00:00:00Z", "bullets"), (JAN, "paragraphs")):
            if family == "preference":
                value = f"Prefer: {value}. When: replying. Because: clarity."
            claim = self.claim(
                "layout", value, family=family, valid_from=start, entity_refs=["entity_project"]
            )
            saved = self.save({**self.packet(tier=USER), "claims": [claim]}, ceiling=USER)
        target = next(iter(saved["claim_outcomes"]))
        self.assertEqual(self.payload(target)["lifecycle"], "conflicting")
        return target

    def test_visible_pending_conflict_requires_review_without_choosing_a_version(self):
        for family in ("preference", "release"):
            target = self.competing(family)
            before = self.read("state")
            for action in ("cancel", "reschedule"):
                with self.subTest(family=family, action=action):
                    with self.assertRaises(V4CLIError) as refusal:
                        self.preview(self.edit(target, action), ceiling=USER)
                    self.assertEqual(refusal.exception.code, "review_required")
                    self.assertIn("conflict", str(refusal.exception))
                    self.assertIn("confirm", str(refusal.exception))
                    self.assertNotRegex(str(refusal.exception), "paragraphs|bullets|claim_|2099")
            self.assertEqual(self.read("state"), before)
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_pending_conflict_guidance_requires_a_fresh_authorized_request(self):
        target = self.competing("preference")
        packet = self.edit(target)
        change = packet["schedule_change"]
        before = self.read("state")
        for attempt in (
            self.edit(target, at=JAN),
            self.edit(target, at="2025-12-01T00:00:00Z"),
            {**packet, "source": {**packet["source"], "role": "assistant"}},
            {**packet, "schedule_change": {**change, "expected_revision": 2}},
            {**packet, "schedule_change": {**change, "subscription_id": "scope_missing"}},
            self.edit(target, "undo"),
        ):
            with self.assertRaises(V4CLIError) as denied:
                self.preview(attempt, ceiling=USER)
            self.assertNotIn("conflict", str(denied.exception))
        self.clock.return_value = JAN
        with self.assertRaises(V4CLIError) as started:
            self.preview(packet, ceiling=USER)
        self.assertNotIn("conflict", str(started.exception))
        self.assertEqual(self.read("state"), before)

    def resolved(self, when=JAN):
        target = self.competing("preference")
        self.assertEqual(target, self.instruction("paragraphs", when))
        self.assertEqual(self.payload(target)["valid_from"], JAN)
        return target

    def keep_ends(self, target, action="reschedule", start=FEB):
        packet = self.edit(target, action, start)
        packet["schedule_change"]["gap_policy"] = "keep_prior_ends"
        return packet

    def test_resolved_dispute_requires_explicit_review_of_the_gap(self):
        target = self.resolved()
        before = self.read("state")
        for action in ("cancel", "reschedule"):
            with self.assertRaises(V4CLIError) as refused:
                self.preview(self.edit(target, action), ceiling=USER)
            self.assertEqual(refused.exception.code, "review_required")
            self.assertIn("keep_prior_ends", str(refused.exception))
            self.assertNotRegex(str(refused.exception), "paragraphs|bullets|claim_|2099")
        self.assertEqual(self.read("state"), before)
        packet = self.keep_ends(target)
        preview = self.preview(packet, ceiling=USER)
        gap = preview["schedule_change"]["gap"]
        self.assertEqual(gap["policy"], "keep_prior_ends")
        self.assertEqual((gap["from"], gap["until"], gap["unset_from"]), (JAN, FEB, JAN))
        self.assertEqual(list(gap["prior_ends"].values()), [JAN])
        self.assertTrue(gap["prior_ends"].keys() <= preview["expected_revisions"].keys())
        edit = self.save(packet, ceiling=USER)["schedule_change"]
        self.assertEqual(edit, preview["schedule_change"])
        self.assertEqual(set(edit["intervals"]), {target, edit["successor"]})
        late = ("Prefer: paragraphs",)
        self.assertEqual(self.styles(), [("Prefer: bullets",), (), late, late])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_cancel_after_two_competing_predecessors_does_not_choose_one(self):
        self.competing("preference")
        target = self.instruction("columns", FEB)
        before = self.styles()
        self.assertEqual(len(before[1]), 2)
        with self.assertRaisesRegex(V4CLIError, "keep_prior_ends"):
            self.preview(self.edit(target, "cancel"), ceiling=USER)
        saved = self.save(self.keep_ends(target, "cancel"), ceiling=USER)["schedule_change"]
        self.assertEqual(len(saved["gap"]["prior_ends"]), 2)
        self.assertIsNone(saved["gap"]["until"])
        self.assertEqual(self.styles(), [*before[:2], (), ()])
        self.clock.return_value = "2098-12-21T10:00:00Z"
        self.save(self.edit(target, "undo", at=self.clock.return_value), ceiling=USER)
        self.assertEqual(self.styles(), before)

    def test_same_value_later_confirmation_is_not_a_postponement(self):
        target = self.resolved(FEB)
        before = self.styles()
        self.assertEqual(len(before[1]), 2)
        with self.assertRaisesRegex(V4CLIError, "overlap"):
            self.preview(self.edit(target), ceiling=USER)
        with self.assertRaisesRegex(V4CLIError, "overlap"):
            self.preview(self.keep_ends(target, start="2099-01-10T00:00:00Z"), ceiling=USER)
        self.assertEqual(self.styles(), before)
        edit = self.save(self.keep_ends(target), ceiling=USER)["schedule_change"]
        self.assertEqual(list(edit["gap"]["prior_ends"].values()), [FEB])
        self.assertIsNone(edit["gap"]["unset_from"])
        self.assertEqual(self.styles(), [before[0], before[0], before[2], before[3]])
        self.clock.return_value = "2098-12-21T10:00:00Z"
        undo = self.edit(target, "undo", at=self.clock.return_value)
        preview = self.preview(undo, ceiling=USER)
        self.assertEqual(preview["schedule_change"]["restored_overlaps"], edit["gap"]["prior_ends"])
        self.save(undo, ceiling=USER)
        self.assertEqual(self.styles(), before)

    def test_cancel_keeps_the_reviewed_interim_value_only_to_its_existing_end(self):
        target = self.resolved(FEB)
        before = self.styles()
        gap = self.save(self.keep_ends(target, "cancel"), ceiling=USER)["schedule_change"]["gap"]
        self.assertEqual(gap["unset_from"], FEB)
        self.assertIsNone(gap["until"])
        self.assertEqual(self.styles(), [before[0], before[0], (), ()])

    def test_gap_policy_does_not_override_a_live_conflict_or_an_ordinary_edit(self):
        target = self.competing("preference")
        with self.assertRaisesRegex(V4CLIError, "conflicting"):
            self.preview(self.keep_ends(target), ceiling=USER)
        target = self.instruction("columns", FEB)
        later = self.instruction("pictures", MAR, reported="2098-12-02T00:00:00Z")
        with self.assertRaises(V4CLIError) as ordinary:
            self.preview(self.keep_ends(later, "cancel"), ceiling=USER)
        self.assertEqual(ordinary.exception.code, "invalid_request")
        change = self.save(self.keep_ends(target, "cancel"), ceiling=USER)["schedule_change"]
        self.assertEqual(change["gap"]["until"], MAR)
        self.assertEqual(self.styles()[2:], [(), ("Prefer: pictures",)])

    def test_review_binds_gap_choice_and_checks_the_owner_again_on_replay(self):
        target = self.resolved()
        packet = self.keep_ends(target)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            plan = self.reviewed(store, packet)
            watermark = store.watermark
            for data in (
                self.edit(target),
                self.keep_ends(target, "cancel"),
                self.keep_ends(target, "undo"),
                self.keep_ends(target, start=MAR),
            ):
                with self.assertRaises((v4.PlanTokenError, V4CLIError)):
                    capture.execute_capture(
                        store,
                        dataclasses.replace(
                            plan, input_bytes=self._request(data, USER).input_bytes
                        ),
                    )
            self.assertEqual(store.watermark, watermark)
            applied = capture.execute_capture(store, plan)
            self.clock.return_value = JAN
            repeat = capture.execute_capture(store, plan)
            self.assertEqual(repeat["status"], "duplicate")
            self.assertEqual(repeat["mutation_id"], applied["mutation_id"])
            self.assertEqual(store.watermark, applied["watermark"])
        self.redirect(target)
        with self.assertRaises(V4CLIError) as denied:
            self.preview(packet, ceiling=USER)
        self.assertEqual(denied.exception.code, "scope_denied")

    def test_gap_guidance_requires_a_fresh_pending_target_and_evidence(self):
        target = self.resolved()
        packet = self.edit(target)
        before = self.read("state")
        for invalid in (
            self.edit(target, at=JAN),
            self.edit(target, at="2098-11-10T00:00:00Z"),
            {**packet, "source": {**packet["source"], "role": "assistant"}},
            {**packet, "schedule_change": {**packet["schedule_change"], "expected_revision": 1}},
        ):
            with self.assertRaises(V4CLIError) as denied:
                self.preview(invalid, ceiling=USER)
            self.assertNotIn("keep_prior_ends", str(denied.exception))
        self.clock.return_value = JAN
        with self.assertRaisesRegex(V4CLIError, "no longer pending"):
            self.preview(packet, ceiling=USER)
        self.assertEqual(self.read("state"), before)

    def test_gap_cannot_be_applied_after_an_independent_cutoff_changes(self):
        target = self.resolved()
        change = self.keep_ends(target)
        preview = self.preview(change, ceiling=USER)
        (prior,) = preview["schedule_change"]["gap"]["prior_ends"]
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            approved = self.reviewed(store, change)
            self.expire(prior)
            before = store.state()
            with self.assertRaises(v4.ConcurrencyConflict):
                capture.execute_capture(store, approved)
            self.assertEqual(store.state(), before)

    def test_delay_is_explicit_and_cancel_restores_the_predecessor(self):
        initial = self.instruction("bullets", "2098-12-01T00:00:00Z")
        target = self.instruction("paragraphs", JAN)
        self.assertEqual(target, self.instruction("paragraphs", FEB))
        early, late = ("Prefer: bullets",), ("Prefer: paragraphs",)
        self.assertEqual(self.styles(), [early, late, late, late])
        change = self.edit(target)
        preview = self.preview(change, ceiling=USER)
        successor = preview["schedule_change"]["successor"]
        self.assertNotEqual(target, successor)
        self.assertEqual(set(preview["schedule_change"]["intervals"]), {initial, target, successor})
        signed = v4.verify_plan_token(preview["plan_token"], PLAN_KEY)
        self.assertEqual(signed["fingerprint"], preview["fingerprint"])
        self.assertEqual(
            {item["record_id"]: item["revision"] for item in signed["read_set"]},
            preview["expected_revisions"],
        )
        self.assertTrue({initial, target} <= preview["expected_revisions"].keys())
        saved = self.save(change, ceiling=USER)
        self.assertEqual(preview["fingerprint"], saved["fingerprint"])
        self.assertEqual(self.payload(target)["superseded_by"], successor)
        self.assertEqual(self.payload(initial)["valid_to"], FEB)
        self.assertEqual(self.styles(), [early, early, late, late])
        self.clock.return_value = "2098-12-21T00:00:00Z"
        self.save(self.edit(successor, "cancel", at=self.clock.return_value), ceiling=USER)
        self.assertEqual(self.styles(), [early] * 4)
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_a_changed_boundary_does_not_reconfirm_the_predecessor(self):
        old = self.instruction("bullets", "2098-12-01T00:00:00Z")
        target = self.instruction("paragraphs", JAN)
        before = self.payload(old)["evidence_refs"]
        self.save(self.edit(target), ceiling=USER)
        self.assertEqual(before, self.payload(old)["evidence_refs"])

    def test_only_fresh_user_evidence_can_authorize_a_schedule_edit_or_receipt(self):
        target = self.instruction("bullets", JAN)
        packet = self.edit(target)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            request = self.reviewed(store, packet)
            for committed in (False, True):
                if committed:
                    capture.execute_capture(store, request)
                before = store.state()
                for fields in (
                    {"role": "assistant"},
                    {"role": ""},
                    {"source_tier": "assistant_inference"},
                    {"sensitive": True},
                    {"uri": "tedd-source://archive"},
                    {"title": "[redacted secret]"},
                    {"excerpt": "Ask C:/Users/example/private/notes.md"},
                ):
                    altered = {**packet, "source": {**packet["source"], **fields}}
                    with self.subTest(committed=committed, fields=fields):
                        with self.assertRaises(V4CLIError):
                            self.preview(altered, ceiling=USER)
                        with self.assertRaises(V4CLIError):
                            capture.execute_capture(
                                store,
                                dataclasses.replace(
                                    request, input_bytes=self._request(altered, USER).input_bytes
                                ),
                            )
                with self.assertRaises(V4CLIError):
                    capture.execute_capture(
                        store, dataclasses.replace(request, allow_replace=False)
                    )
                self.assertEqual(before, store.state())

    def test_an_inserted_earlier_interval_is_not_in_the_signed_review(self):
        target = self.instruction("paragraphs", JAN)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            reviewed = self.reviewed(store, self.edit(target))
            earlier = {
                **self.payload(target),
                "id": "claim_earlier",
                "value": "Prefer: bullets. When: replying. Because: clarity.",
                "valid_from": "2098-11-01T00:00:00Z",
                "valid_to": "2098-12-01T00:00:00Z",
                "lifecycle": "superseded",
                "ended_at": NOW,
                "active": False,
            }
            store.apply_changes(
                [
                    {
                        "record_id": "claim_earlier",
                        "collection": "claims",
                        "expected_revision": None,
                        "payload": earlier,
                    }
                ],
                fingerprint="earlier",
            )
            state = store.state()
            self.assertTrue(store.validate(full=True)["valid"])
            self.assertIn(
                "claim_earlier", self.preview(self.edit(target), ceiling=USER)["expected_revisions"]
            )
            with self.assertRaises(v4.ConcurrencyConflict):
                capture.execute_capture(store, reviewed)
            self.assertEqual(state, store.state())
            self.assertEqual(earlier, self.payload("claim_earlier"))

    def test_a_prior_approval_cannot_follow_a_changed_independent_successor(self):
        target = self.instruction("bullets", JAN)
        later = self.instruction("paragraphs", MAR)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            request = self.reviewed(store, self.edit(target))
            original = store.get_record(target)
            self.assertEqual(
                later, self.instruction("paragraphs", MAR, reported="2098-12-08T00:00:00Z")
            )
            self.assertEqual(store.get_record(target), original)
            state = store.state()
            with self.assertRaises(v4.ConcurrencyConflict):
                capture.execute_capture(store, request)
            self.assertEqual(store.state(), state)

    def test_cancel_first_value_does_not_create_a_fact(self):
        first = self.instruction("bullets", JAN)
        self.save(self.edit(first, "cancel"), ceiling=USER)
        self.assertEqual(self.styles(), [()] * 4)

    def test_preserves_a_later_independent_change(self):
        self.instruction("bullets", "2098-12-01T00:00:00Z")
        first = self.instruction("paragraphs", JAN)
        other = self.instruction("headings", MAR)
        previous = self.payload(other)
        with self.assertRaises(ValueError):
            self.preview(self.edit(first, start=MAR), ceiling=USER)
        self.save(self.edit(first), ceiling=USER)
        self.assertEqual(self.payload(other), previous)
        self.assertEqual(
            self.styles(),
            [("Prefer: bullets",)] * 2 + [("Prefer: paragraphs",), ("Prefer: headings",)],
        )

    def test_passing_the_original_boundary_only_allows_a_committed_retry(self):
        first = self.instruction("bullets", JAN)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            cancel = self.reviewed(store, self.edit(first, "cancel"))
            delay = self.reviewed(store, self.edit(first))
            self.assertNotEqual(cancel.expected_fingerprint, delay.expected_fingerprint)
            self.clock.return_value = JAN
            with self.assertRaisesRegex(V4CLIError, "pending"):
                capture.execute_capture(store, cancel)
            self.clock.return_value = NOW
            result = capture.execute_capture(store, delay)
            self.clock.return_value = JAN
            retry = capture.execute_capture(store, delay)
            self.assertEqual(retry["status"], "duplicate")
            self.assertEqual(result["mutation_id"], retry["mutation_id"])
            self.assertEqual(result["watermark"], store.watermark)

    def reviewed(self, store, packet):
        request = self._request(packet, USER)
        preview = capture.execute_capture(store, request)
        return dataclasses.replace(
            request,
            dry_run=False,
            plan_token=preview["plan_token"],
            expected_fingerprint=preview["fingerprint"],
        )

    def test_review_binds_the_target_revision_action_and_normalized_time(self):
        target = self.instruction("bullets", JAN)
        raw = self.edit(target)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            request = self.reviewed(store, raw)
            zoned = self.reviewed(store, self.edit(target, start="2099-01-31T19:00:00-05:00"))
            self.assertEqual(zoned.expected_fingerprint, request.expected_fingerprint)
            watermark = store.watermark
            for fields in (
                {"action": "cancel", "new_start": None},
                {"target_id": "entity_project"},
                {"expected_revision": 2},
                {"new_start": MAR},
            ):
                with self.subTest(change=fields):
                    modified = {**raw["schedule_change"], **fields}
                    if fields.get("action") == "cancel":
                        del modified["new_start"]
                    other = self._request({**raw, "schedule_change": modified}, USER)
                    with self.assertRaises((v4.PlanTokenError, V4CLIError)):
                        capture.execute_capture(
                            store, dataclasses.replace(request, input_bytes=other.input_bytes)
                        )
            self.assertEqual(watermark, store.watermark)
            for extra in (
                {"new_start": ""},
                {"new_start": "2099-02-01"},
                {"expected_revision": True},
                {"action": "replace"},
                {"extra": 1},
            ):
                with self.subTest(invalid=extra), self.assertRaises(V4CLIError):
                    self.preview(
                        {**raw, "schedule_change": {**raw["schedule_change"], **extra}},
                        ceiling=USER,
                    )
            with self.assertRaises(V4CLIError):
                self.preview(raw)
            self.assertEqual(watermark, store.watermark)

    def test_waiting_for_writer_rechecks_time_and_rolls_back_on_interruption(self):
        target = self.instruction("bullets", JAN)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            request = self.reviewed(store, self.edit(target, "cancel"))
            state = store.state()
            with patch.object(
                store, "_apply_semantic_registry", side_effect=InterruptedError("rollback")
            ):
                with self.assertRaises(InterruptedError):
                    capture.execute_capture(store, request)
            self.assertEqual(state, store.state())
            apply = store.apply_changes

            def cross_boundary(*args, **kwargs):
                self.clock.return_value = JAN
                return apply(*args, **kwargs)

            with patch.object(store, "apply_changes", side_effect=cross_boundary):
                with self.assertRaisesRegex(V4CLIError, "pending"):
                    capture.execute_capture(store, request)
            self.assertEqual(state, store.state())

            def before_statement(*args, **kwargs):
                self.clock.return_value = "2098-12-19T23:59:59Z"
                return apply(*args, **kwargs)

            self.clock.return_value = NOW
            with patch.object(store, "apply_changes", side_effect=before_statement):
                with self.assertRaises(V4CLIError):
                    capture.execute_capture(store, request)
            self.assertEqual(state, store.state())

    def test_concurrent_winner_is_a_duplicate_after_midnight_only_while_authorized(self):
        target = self.instruction("bullets", JAN)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            request = self.reviewed(store, self.edit(target))
            winner = {}
            original = store.apply_changes

            def race(*args, **kwargs):
                with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as other:
                    winner.update(capture.execute_capture(other, request))
                self.clock.return_value = JAN
                return original(*args, **kwargs)

            with patch.object(store, "apply_changes", side_effect=race):
                replay = capture.execute_capture(store, request)
            self.assertEqual(replay["status"], "duplicate")
            self.assertEqual(replay["mutation_id"], winner["mutation_id"])
            self.assertEqual(replay, capture.execute_capture(store, request))
            self.assertNotIn("schedule_change", replay)
            store.connection.execute(
                "UPDATE subscriptions SET active=0 WHERE subscription_id=?", (SCOPE,)
            )
            with self.assertRaises(V4CLIError) as denied:
                capture.execute_capture(store, request)
            self.assertEqual(denied.exception.code, "scope_denied")
            self.assertEqual(store.watermark, winner["watermark"])

    def test_a_concurrent_receipt_requires_the_subscription_to_still_cover_the_subject(self):
        target = self.instruction("bullets", JAN)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            request = self.reviewed(store, self.edit(target))
            original = store.apply_changes
            winner = {}

            def narrow_after_commit(*args, **kwargs):
                with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as other:
                    winner.update(capture.execute_capture(other, request))
                    other.connection.execute(
                        "UPDATE subscriptions SET selector_json=json_set(selector_json, "
                        "'$.entity_ids',json_array('entity_other')) WHERE subscription_id=?",
                        (SCOPE,),
                    )
                    other.connection.commit()
                return original(*args, **kwargs)

            with patch.object(store, "apply_changes", side_effect=narrow_after_commit):
                with self.assertRaises(V4CLIError) as denied:
                    capture.execute_capture(store, request)
            self.assertEqual(denied.exception.code, "scope_denied")
            self.assertEqual(store.watermark, winner["watermark"])
            with self.assertRaises(V4CLIError):
                capture.execute_capture(store, request)

    def test_undo_is_a_new_revision_and_does_not_let_a_stale_edit_win(self):
        old = self.instruction("bullets", "2098-12-01T00:00:00Z")
        target = self.instruction("paragraphs", JAN)
        before = self.styles()
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            stale = self.reviewed(store, self.edit(target, "cancel"))
            original = store.get_record(target)
            delay = self.reviewed(store, self.edit(target))
            saved = capture.execute_capture(store, delay)
            with self.assertRaises(V4CLIError):
                capture.execute_capture(store, stale)
            self.clock.return_value = "2098-12-22T00:00:00Z"
            undo = self.reviewed(store, self.edit(target, "undo", at=self.clock.return_value))
            restored = capture.execute_capture(store, undo)
            self.assertGreater(restored["watermark"], saved["watermark"])
            self.assertEqual(store.get_record(target)["revision"], original["revision"] + 2)
            self.assertEqual(
                store.get_record(target, original["revision"])["payload"], original["payload"]
            )
            self.assertEqual(store.get_record(old)["payload"]["superseded_by"], target)
            self.assertTrue(store.validate(full=True)["valid"])
        self.assertEqual(self.styles(), before)

    def expire(self, key, expiry="2098-12-25T00:00:00Z"):
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            prior = store.get_record(key)
            store.apply_changes(
                [
                    {
                        "record_id": key,
                        "collection": "claims",
                        "expected_revision": prior["revision"],
                        "payload": {**prior["payload"], "valid_to": expiry},
                    }
                ],
                fingerprint=f"independent-expiry-{key}",
            )

    def test_explicit_expiry_survives_a_delayed_replacement(self):
        key = self.instruction("bullets", "2098-12-01T00:00:00Z")
        self.expire(key)
        target = self.instruction("paragraphs", JAN)
        saved = self.save(self.edit(target), ceiling=USER)
        self.assertEqual(
            self.styles(),
            [("Prefer: bullets",), (), ("Prefer: paragraphs",), ("Prefer: paragraphs",)],
        )
        self.assertEqual(self.payload(key)["valid_to"], "2098-12-25T00:00:00Z")

        self.clock.return_value = "2098-12-22T00:00:00Z"
        delayed = saved["schedule_change"]["successor"]
        self.save(self.edit(delayed, "cancel", at=self.clock.return_value), ceiling=USER)
        self.assertEqual(self.styles(), [("Prefer: bullets",), (), (), ()])

    def test_undo_of_a_disputed_edit_does_not_restore_an_overwritten_expiry(self):
        first = self.instruction("bullets", "2098-12-01T00:00:00Z")
        self.expire(first)
        target = self.resolved()
        saved = self.save(self.keep_ends(target), ceiling=USER)
        self.assertEqual(saved["schedule_change"]["gap"]["unset_from"], "2098-12-25T00:00:00Z")
        self.assertEqual(
            saved["schedule_change"]["gap"]["prior_ends"][first], "2098-12-25T00:00:00Z"
        )
        self.clock.return_value = "2098-12-22T00:00:00Z"
        self.save(self.edit(target, "undo", at=self.clock.return_value), ceiling=USER)
        self.assertEqual(self.payload(first)["valid_to"], "2098-12-25T00:00:00Z")
        self.assertEqual(self.read("preferences", SCOPE, now="2098-12-26T00:00:00Z")["items"], [])
        self.assertEqual(self.styles()[1], ("Prefer: paragraphs",))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_no_gap_edit_larger_than_the_undo_limit(self):
        first = self.instruction("bullets", "2098-12-01T00:00:00Z")
        second = self.competing("preference")
        self.expire(first, "2099-01-18T00:00:00Z")
        self.expire(second, "2099-01-21T00:00:00Z")
        target = self.instruction("columns", FEB, reported="2098-12-02T00:00:00Z")
        before = self.read("state")
        with self.assertRaisesRegex(V4CLIError, "expiries"):
            self.preview(self.keep_ends(target, start=MAR), ceiling=USER)
        self.assertEqual(self.read("state"), before)
        # A cancellation can still fit the target and both earlier cutoffs.
        saved = self.save(self.keep_ends(target, "cancel"), ceiling=USER)
        self.assertEqual(len(saved["schedule_change"]["intervals"]), 3)
        self.assertEqual(saved["schedule_change"]["gap"]["unset_from"], "2099-01-21T00:00:00Z")
        self.clock.return_value = "2098-12-22T00:00:00Z"
        self.save(self.edit(target, "undo", at=self.clock.return_value), ceiling=USER)
        self.assertEqual(self.payload(first)["valid_to"], "2099-01-18T00:00:00Z")
        self.assertEqual(self.payload(second)["valid_to"], "2099-01-21T00:00:00Z")
        self.assertEqual(self.styles()[2], ("Prefer: columns",))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_undo_keeps_the_later_change_editable(self):
        first = self.instruction("bullets", JAN)
        second = self.instruction("paragraphs", MAR)
        self.save(self.edit(first, "cancel"), ceiling=USER)
        self.clock.return_value = "2098-12-21T00:00:00Z"
        self.save(self.edit(first, "undo", at=self.clock.return_value), ceiling=USER)
        self.clock.return_value = "2098-12-22T00:00:00Z"
        self.save(self.edit(second, "cancel", at=self.clock.return_value), ceiling=USER)
        self.assertEqual(self.styles(), [()] + [("Prefer: bullets",)] * 3)
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_authority_is_checked_again_inside_the_writer_lock(self):
        target = self.instruction("bullets", JAN)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            request = self.reviewed(store, self.edit(target, "cancel"))
            watermark = store.watermark
            original = store.apply_changes

            def revoke(*args, **kwargs):
                store.connection.execute(
                    "UPDATE subscriptions SET active=0 WHERE subscription_id=?", (SCOPE,)
                )
                store.connection.commit()
                return original(*args, **kwargs)

            with patch.object(store, "apply_changes", side_effect=revoke):
                with self.assertRaises(V4CLIError) as refusal:
                    capture.execute_capture(store, request)
            self.assertEqual(refusal.exception.code, "scope_denied")
            self.assertEqual(store.watermark, watermark)

    def test_prior_statement_cannot_override_a_more_recent_edit_or_undo(self):
        first = self.instruction("bullets", JAN)
        with self.assertRaises(V4CLIError):
            self.preview(self.edit(first, "cancel", at="2098-11-30T00:00:00Z"), ceiling=USER)
        self.save(self.edit(first, "cancel"), ceiling=USER)
        with self.assertRaises(V4CLIError):
            self.preview(self.edit(first, "undo", at="2098-12-10T00:00:00Z"), ceiling=USER)

    def test_an_unrelated_capture_cannot_supply_an_already_used_edit_source(self):
        target = self.instruction("bullets", JAN)
        packet = self.edit(target)
        self.save({"source": packet["source"]}, ceiling=USER)
        with self.assertRaisesRegex(V4CLIError, "fresh evidence"):
            self.preview(packet, ceiling=USER)

    def test_undo_does_not_reinstate_a_link_to_a_canceled_successor(self):
        first = self.instruction("bullets", JAN)
        second = self.instruction("paragraphs", MAR)
        self.save(self.edit(first, "cancel"), ceiling=USER)
        self.clock.return_value = "2098-12-22T00:00:00Z"
        self.save(
            self.edit(second, start="2099-04-01T00:00:00Z", at="2098-12-21T00:00:00Z"), ceiling=USER
        )
        with self.assertRaises(V4CLIError):
            self.preview(self.edit(first, "undo", at=self.clock.return_value), ceiling=USER)
        self.assertEqual(self.styles(), [()] * 4)

    def test_intermediate_delay_must_leave_its_successor_editable(self):
        first = self.instruction("bullets", JAN)
        second = self.instruction("paragraphs", MAR)
        self.save(self.edit(first), ceiling=USER)
        self.clock.return_value = "2098-12-22T00:00:00Z"
        self.save(self.edit(second, "cancel", at=self.clock.return_value), ceiling=USER)
        self.assertEqual(self.styles(), [(), (), ("Prefer: bullets",), ("Prefer: bullets",)])

    def test_cannot_delay_out_of_the_reviewable_history_limit(self):
        target = self.instruction("bullets", JAN)
        with patch.object(v4_schedule, "MAX_MEMBERS", 1):
            with self.assertRaises(V4CLIError) as full:
                self.preview(self.edit(target), ceiling=USER)
            self.assertEqual(full.exception.code, "limit_exceeded")
            self.save(self.edit(target, "cancel"), ceiling=USER)

    def redirect(self, target):
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            record = store.get_record("entity_project")
            store.apply_changes(
                [
                    entity_change("entity_unselected", name="Other project"),
                    {
                        "record_id": "entity_project",
                        "collection": "entities",
                        "payload": {
                            **record["payload"],
                            "lifecycle": "redirected",
                            "redirect_to": "entity_unselected",
                            "redirect_source_ref": self.payload(target)["evidence_refs"][-1],
                        },
                        "expected_revision": record["revision"],
                    },
                ],
                fingerprint="redirected",
            )

    def test_preview_cannot_mix_a_later_redirect_into_its_read_set(self):
        target = self.instruction("bullets", JAN)
        request = self._request(self.edit(target), USER)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            read = store.get_records
            moved = False

            def redirect_after_load(*args, **kwargs):
                nonlocal moved
                rows = read(*args, **kwargs)
                if not moved:
                    moved = True
                    self.redirect(target)
                return rows

            with patch.object(store, "get_records", side_effect=redirect_after_load):
                preview = capture.execute_capture(store, request)
            self.assertTrue(moved)
            self.assertNotIn("entity_unselected", preview["expected_revisions"])
            with self.assertRaises(V4CLIError):
                capture.execute_capture(store, request)

    def test_redirected_subject_never_returns_a_receipt_or_new_read_set(self):
        target = self.instruction("bullets", JAN)
        packet = self.edit(target, "cancel")
        self.save(packet, ceiling=USER)
        self.redirect(target)
        for request in (packet, self.edit(target, "undo")):
            with self.assertRaises(V4CLIError) as hidden:
                self.preview(request, ceiling=USER)
            self.assertEqual(hidden.exception.code, "scope_denied")
            self.assertNotIn("entity_unselected", str(hidden.exception))

    def test_historical_revision_and_reopened_preferences_across_versions(self):
        self.instruction("bullets", "2098-12-01T00:00:00Z")
        first = self.instruction("paragraphs", JAN)
        self.save(self.edit(first), ceiling=USER)
        scripts = release_scripts(*RC19, self.root / "prior")
        code = """import sys,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
import knowledge_graph_v4 as v4
assert Path(v4.__file__).resolve().parent == Path(sys.argv[1]).resolve()
with v4.open_store(Path(sys.argv[2]),readonly=True) as store:
    assert store.validate(full=True)['valid']
    assert store.get_record(sys.argv[3],1)['payload']['valid_from']==sys.argv[5]
    with patch.object(v4,'utc_now',return_value=sys.argv[5]):
        result=store.preferences(sys.argv[4])['items']
        print(json.dumps([store.watermark,[row['value'] for row in result]]))
"""

        def reopen(directory):
            return json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        "-IB",
                        "-c",
                        code,
                        str(directory),
                        str(self.store_path),
                        first,
                        SCOPE,
                        JAN,
                    ],
                    cwd=self.root,
                    timeout=30,
                )
            )

        live = reopen(GRAPH_SCRIPTS)
        prior = reopen(scripts)
        self.assertEqual(live[0], prior[0])
        self.assertIn("bullets", live[1][0])
        self.assertEqual(reopen(GRAPH_SCRIPTS), live)


class ScheduleScopeTests(FoldFixture):
    @patch.object(legacy, "utc_now", return_value=NOW)
    def test_reconciled_predecessor_requires_all_subjects_for_gap_review_and_retry(self, _now):
        self.subscribe("entity_project", "entity_other", subscription_id="scope_both")
        prior = self.claim("pipeline", "staged", observation_refs=[self.notes["shared_note"]])
        pending = self.claim("pipeline", "published", valid_from=JAN)
        for claim in (prior, pending, {**pending, "conflict_policy": "replace"}):
            saved = self.save({**self.packet(tier=USER), "claims": [claim]}, ceiling=USER)
        target = next(iter(saved["claim_outcomes"]))
        edit = dict(
            subscription_id="scope_both",
            target_id=target,
            expected_revision=self.read("get_record", target)["revision"],
            action="cancel",
            gap_policy="keep_prior_ends",
        )
        packet = {**self.packet(observed_at=NOW, tier=USER), "schedule_change": edit}
        errors = []
        for scope in (SCOPE, "scope_missing"):
            denied = {**packet, "schedule_change": {**edit, "subscription_id": scope}}
            with self.assertRaises(V4CLIError) as error:
                self.preview(denied, ceiling=USER)
            errors.append((error.exception.code, str(error.exception)))
        self.assertEqual(errors[0], errors[1])
        self.assertEqual(errors[0][0], "scope_denied")
        self.save(packet, ceiling=USER)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            store.connection.execute(
                "UPDATE subscriptions SET active=0 WHERE subscription_id='scope_both'"
            )
            store.connection.commit()
        with self.assertRaises(V4CLIError) as lost:
            self.preview(packet, ceiling=USER)
        self.assertEqual((lost.exception.code, str(lost.exception)), errors[0])

    @patch.object(legacy, "utc_now", return_value=NOW)
    def test_hidden_competitor_dependency_matches_a_missing_subscription(self, _now):
        self.subscribe("entity_project", "entity_other", subscription_id="scope_both")
        prior = self.claim("pipeline", "staged", observation_refs=[self.notes["shared_note"]])
        pending = self.claim("pipeline", "published", valid_from=JAN)
        for claim in (prior, pending):
            saved = self.save({**self.packet(tier=USER), "claims": [claim]}, ceiling=USER)
        target = next(iter(saved["claim_outcomes"]))
        before = self.read("state")
        errors = []
        for scope in (SCOPE, "scope_missing", "scope_both"):
            edit = dict(
                subscription_id=scope, target_id=target, expected_revision=1, action="cancel"
            )
            packet = {**self.packet(observed_at=NOW, tier=USER), "schedule_change": edit}
            with self.assertRaises(V4CLIError) as error:
                self.preview(packet, ceiling=USER)
            errors.append((error.exception.code, str(error.exception)))
        self.assertEqual(errors[0], errors[1])
        self.assertEqual(errors[0][0], "scope_denied")
        self.assertEqual(errors[2][0], "review_required")
        self.assertIn("conflict", errors[2][1])
        self.assertEqual(self.read("state"), before)

    @patch.object(legacy, "utc_now", return_value=NOW)
    def test_a_shared_note_requires_both_subjects_even_for_a_duplicate(self, _now):
        self.subscribe("entity_project", "entity_other", subscription_id="scope_both")
        claim = self.claim(
            "pipeline",
            "Prefer: bullets. When: replying. Because: clarity.",
            family="preference",
            valid_from=JAN,
            observation_refs=[self.notes["shared_note"]],
        )
        result = self.save({**self.packet(tier=USER), "claims": [claim]}, ceiling=USER)
        target = next(iter(result["claim_outcomes"]))
        edit = {
            "subscription_id": SCOPE,
            "target_id": target,
            "expected_revision": 1,
            "action": "reschedule",
            "new_start": FEB,
        }
        packet = {**self.packet(observed_at=NOW, tier=USER), "schedule_change": edit}
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            before = store.state()
            with self.assertRaises(V4CLIError) as denied:
                self.preview(packet, ceiling=USER)
            self.assertNotIn("entity_other", str(denied.exception))
            edit["subscription_id"] = "scope_both"
            preview = self.preview(packet, ceiling=USER)
            self.assertIn("entity_other", preview["expected_revisions"])
            self.assertEqual(before, store.state())
            request = dataclasses.replace(
                self._request(packet, USER),
                dry_run=False,
                expected_fingerprint=preview["fingerprint"],
                plan_token=preview["plan_token"],
            )
            apply = store.apply_changes

            def narrow(*args, **kwargs):
                with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as other:
                    capture.execute_capture(other, request)
                    other.connection.execute(
                        "UPDATE subscriptions SET selector_json=(SELECT selector_json FROM "
                        "subscriptions WHERE subscription_id=?) WHERE subscription_id='scope_both'",
                        (SCOPE,),
                    )
                    other.connection.commit()
                return apply(*args, **kwargs)

            with patch.object(store, "apply_changes", side_effect=narrow):
                with self.assertRaises(V4CLIError) as lost:
                    capture.execute_capture(store, request)
            self.assertEqual(lost.exception.code, "scope_denied")
            with self.assertRaises(V4CLIError):
                capture.execute_capture(store, request)
            self.assertEqual(store.watermark, before["watermark"] + 1)
            self.assertTrue(store.validate(full=True)["valid"])
