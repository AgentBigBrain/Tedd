"""Reviewed corrections to one fact about one person on a synthetic v4 store."""

from __future__ import annotations

import dataclasses
import json
from unittest.mock import patch

import knowledge_graph as legacy
import knowledge_graph_v4 as v4
import knowledge_graph_v4_capture as capture
import knowledge_graph_v4_cli as cli
from platform_support import set_private_path_mode
from tedd_knowledge_graph.v4_cli_contracts import V4CLIError
from tedd_knowledge_graph.v4_contracts import time_value

from tests.knowledge_graph.outcome_support import EARLY, LATER, NOW, SCOPE, USER, OutcomeFixture
from tests.support.graph_cases import PLAN_KEY

ONE, TWO = "entity_sister", "entity_colleague"
MARCH = "2026-03-09T12:00:00Z"
APRIL = "2026-04-07T11:00:00Z"
MAY = "2026-05-17T11:00:00Z"


class PeopleFixture(OutcomeFixture):
    def setUp(self):
        super().setUp()
        for module in (legacy, v4):
            clock = patch.object(module, "utc_now", return_value=MAY)
            clock.start()
            self.addCleanup(clock.stop)
        self.save(
            {
                **self.packet(tier=USER),
                "entities": [
                    {
                        "id": person,
                        "type": "person",
                        "name": "Maya Vale" if person == ONE else "Maya Chen",
                        "aliases": ["Maya"],
                        "namespace": "entity_project",
                        "identity_keys": [
                            {"scheme": "member", "namespace": "entity_project", "value": person}
                        ],
                    }
                    for person in (ONE, TWO)
                ],
            },
            ceiling=USER,
        )
        self.subscribe(ONE, TWO)
        for person in (ONE, TWO):
            self.subscribe(person, subscription_id="only_" + person)

    def remember(self, key, value, *, at=EARLY, who=ONE, effective=None):
        row = self.claim(
            key,
            value,
            family="personal",
            surface_id=legacy.stable_id(
                "surface", {"family": "personal", "key": key, "subject_refs": [who]}
            ),
            subject_refs=[who],
            entity_refs=[who],
            valid_from=effective or at,
            conflict_policy="replace",
        )
        applied = self.save(
            {**self.packet(tier=USER, observed_at=at), "claims": [row]}, ceiling=USER
        )
        return next(iter(applied["claim_outcomes"]))


class PersonMemoryTests(PeopleFixture):
    def setUp(self):
        super().setUp()
        self.target = self.remember("drink", "Chai")
        self.remember("birthday", "February 29", at=LATER)
        self.remember("sport", "Kayaking", who=TWO, at=MARCH)

    def change(self, action="reassign", *, at=APRIL, target=None, **fields):
        key = target or self.target
        packet = self.packet(tier=USER, observed_at=at)
        packet["source"]["excerpt"] = (
            "Chai" if action == "reassign" else "Restore the earlier report."
        )
        packet["fact_change"] = {
            "action": action,
            "subscription_id": SCOPE,
            "target_id": key,
            "expected_revision": self.read("get_record", key)["revision"],
            "subject_id": TWO,
            **fields,
        }
        return packet

    def values(self, person, now=MAY):
        return {
            row["value"] for row in self.read("current_state", "only_" + person, now=now)["items"]
        }

    def assert_unchanged(self):
        self.assertTrue(all("Maya" in self.payload(k)["aliases"] for k in (ONE, TWO)))
        self.assertEqual({"Chai", "February 29"}, self.values(ONE))
        self.assertEqual({"Kayaking"}, self.values(TWO))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_reassign_by_id_preserves_both_histories_and_undo_creates_a_revision(self):
        self.assert_unchanged()
        before = self.read("get_record", self.target)
        packet = self.change()
        preview = self.preview(packet, ceiling=USER)
        other = preview["fact_change"]["successor"]
        effects = preview["fact_change"]["intervals"]
        self.assertEqual({self.target, other}, set(effects))
        self.assertEqual([ONE], effects[self.target]["before"]["entity_refs"])
        self.assertEqual(
            before["payload"]["evidence_refs"], effects[self.target]["before"]["evidence_refs"]
        )
        self.assertEqual("canceled", effects[self.target]["after"]["lifecycle"])
        self.assertEqual([TWO], effects[other]["after"]["entity_refs"])
        self.assertEqual(EARLY, effects[other]["after"]["valid_from"])
        self.assertEqual(APRIL, preview["fact_change"]["observed_at"])
        self.assertEqual({"Chai", "February 29"}, self.values(ONE))
        req = dataclasses.replace(
            self._request(packet, USER),
            dry_run=False,
            plan_token=preview["plan_token"],
            expected_fingerprint=preview["fingerprint"],
        )
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            saved = capture.execute_capture(store, req)
            self.assertEqual("duplicate", capture.execute_capture(store, req)["status"])
            self.assertEqual(saved["watermark"], store.watermark)
        self.assertEqual({"February 29"}, self.values(ONE))
        self.assertEqual({"Kayaking", "Chai"}, self.values(TWO))
        self.assertEqual(before["payload"], self.read("get_record", self.target, 1)["payload"])
        self.assertEqual([TWO], self.payload(other)["entity_refs"])
        first_report = self.read("get_record", other)
        self.remember("hobby", "Cycling", who=TWO, at="2026-04-08T10:00:00Z")
        self.save(self.change("undo", at=MAY), ceiling=USER)
        self.assertEqual(first_report["payload"], self.read("get_record", other, 1)["payload"])
        self.assertEqual(3, self.read("get_record", self.target)["revision"])
        self.assertEqual({"Chai", "February 29"}, self.values(ONE))
        self.assertEqual({"Kayaking", "Cycling"}, self.values(TWO))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_requires_explicit_fresh_authority_for_exact_people_and_value(self):
        packet = self.change()
        with self.assertRaises(V4CLIError):
            self.preview(packet)
        for fields in (
            {"subject_id": ONE},
            {"subject_id": "Maya"},
            {"subject_id": "entity_absent"},
            {"subscription_id": "only_" + ONE},
            {"subscription_id": "only_" + TWO},
            {"expected_revision": True},
            {"expected_revision": 2},
            {"action": "merge"},
            {"other": ONE},
            {"target_id": TWO},
        ):
            proposed = self.change()
            proposed["fact_change"].update(fields)
            with self.subTest(fields=fields), self.assertRaises(V4CLIError):
                self.preview(proposed, ceiling=USER)
        for fields in (
            {"excerpt": "Cola"},
            {"observed_at": EARLY},
            {"sensitive": True},
            {"role": "assistant"},
            {"observed_at": "2027-01-01T00:00:00Z"},
        ):
            proposed = self.change()
            proposed["source"].update(fields)
            with self.subTest(fields=fields), self.assertRaises(V4CLIError):
                self.preview(proposed, ceiling=USER)
        self.assert_unchanged()

    def test_stale_approval_cannot_replace_an_independent_account(self):
        packet = self.change()
        preview = self.preview(packet, ceiling=USER)
        req = dataclasses.replace(
            self._request(packet, USER),
            dry_run=False,
            plan_token=preview["plan_token"],
            expected_fingerprint=preview["fingerprint"],
        )
        self.remember("drink", "Water", who=TWO, at=MARCH)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            prior = store.watermark
            with self.assertRaises(V4CLIError):
                capture.execute_capture(store, req)
            self.assertEqual(prior, store.watermark)
        with self.assertRaises(V4CLIError):
            self.preview(packet, ceiling=USER)
        self.assertEqual({"Water", "Kayaking"}, self.values(TWO))

    def test_cannot_move_a_fact_to_the_same_name_in_another_namespace(self):
        other = "entity_external"
        self.save(
            {
                **self.packet(tier=USER, observed_at=MARCH),
                "entities": [
                    {"id": other, "type": "person", "name": "Maya Vale", "namespace": "outside"}
                ],
            },
            ceiling=USER,
        )
        self.subscribe(ONE, other, subscription_id="different")
        with self.assertRaises(V4CLIError) as error:
            self.preview(self.change(subject_id=other, subscription_id="different"), ceiling=USER)
        self.assertEqual("scope_denied", error.exception.code)
        self.assert_unchanged()

    def test_lost_authority_blocks_a_prior_receipt(self):
        packet = self.change()
        preview = self.preview(packet, ceiling=USER)
        request = dataclasses.replace(
            self._request(packet, USER),
            dry_run=False,
            plan_token=preview["plan_token"],
            expected_fingerprint=preview["fingerprint"],
        )
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            with self.assertRaises(V4CLIError):
                capture.execute_capture(store, dataclasses.replace(request, allow_replace=False))
            other = self.change()
            other["source"]["title"] = "Changed my mind"
            with self.assertRaises(v4.PlanTokenError):
                capture.execute_capture(
                    store,
                    dataclasses.replace(
                        request, input_bytes=self._request(other, USER).input_bytes
                    ),
                )
            saved = capture.execute_capture(store, request)
            self.assertEqual("duplicate", capture.execute_capture(store, request)["status"])
            store.connection.execute(
                "UPDATE subscriptions SET active=0 WHERE subscription_id=?", (SCOPE,)
            )
            store.connection.commit()
            with self.assertRaises(V4CLIError) as denied:
                capture.execute_capture(store, request)
            self.assertEqual("scope_denied", denied.exception.code)
            self.assertEqual(saved["watermark"], store.watermark)

    def test_cli_preview_exact_apply_and_retry_use_only_the_reviewed_claim(self):
        packet = self.root / "move.json"
        packet.write_bytes(self._request(self.change(), USER).input_bytes)
        set_private_path_mode(packet, 0o600)
        args = [
            "capture",
            "--input",
            str(packet),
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
            "--mode",
            "operator_full",
        ]

        def run(*extra):
            return cli.handle_v4_command(
                legacy.build_parser().parse_args([*args, *extra]),
                db_path=self.store_path,
                plan_hmac_key=PLAN_KEY,
                capture_handler=capture.execute_capture,
            )

        plan = run("--dry-run")
        self.assertEqual("would_capture", plan["status"])
        self.assertEqual(self.target, plan["fact_change"]["target_id"])
        self.assert_unchanged()
        approved = (
            "--expect-fingerprint",
            plan["fingerprint"],
            "--expect-plan-token",
            plan["plan_token"],
        )
        saved = run(*approved)
        self.assertEqual("captured", saved["status"])
        self.assertEqual(plan["fact_change"], saved["fact_change"])
        self.assertEqual("duplicate", run(*approved)["status"])
        self.assertEqual({"Chai", "Kayaking"}, self.values(TWO))

    def test_unchanged_destination_history_required_for_undo(self):
        self.save(self.change(), ceiling=USER)
        self.remember("drink", "Water", who=TWO, at="2026-04-12T07:00:00Z")
        with self.assertRaises(V4CLIError):
            self.preview(self.change("undo", at=MAY), ceiling=USER)
        self.assertEqual({"Water", "Kayaking"}, self.values(TWO))
        self.assertEqual({"February 29"}, self.values(ONE))

    def test_confirmed_independently_requires_fresh_review(self):
        self.remember("drink", "Chai", at=LATER)
        self.assertEqual(2, len(self.payload(self.target)["evidence_refs"]))
        with self.assertRaises(V4CLIError):
            self.preview(self.change(), ceiling=USER)
        self.assert_unchanged()

    def test_concurrent_receipt_rechecks_destination_authority(self):
        edit = self.change()
        preview = self.preview(edit, ceiling=USER)
        request = dataclasses.replace(
            self._request(edit, USER),
            dry_run=False,
            plan_token=preview["plan_token"],
            expected_fingerprint=preview["fingerprint"],
        )
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            apply = store.apply_changes

            def race(*args, **kwargs):
                with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as other:
                    capture.execute_capture(other, request)
                    person = other.get_record(TWO)
                    other.apply_changes(
                        [
                            {
                                "record_id": TWO,
                                "collection": "entities",
                                "payload": {
                                    **person["payload"],
                                    "source_tier": "assistant_inference",
                                },
                                "expected_revision": person["revision"],
                            }
                        ],
                        fingerprint="downgrade",
                    )
                return apply(*args, **kwargs)

            with (
                patch.object(store, "apply_changes", side_effect=race),
                self.assertRaises(V4CLIError) as refused,
            ):
                capture.execute_capture(store, request)
            self.assertEqual("scope_denied", refused.exception.code)


class FactHistoryTests(PeopleFixture):
    def change(self, key, action, value, *, at=APRIL, **fields):
        packet = self.packet(tier=USER, observed_at=at)
        packet["source"]["excerpt"] = value
        packet["fact_change"] = {
            "action": action,
            "subscription_id": SCOPE,
            "target_id": key,
            "expected_revision": self.read("get_record", key)["revision"],
            **fields,
        }
        return packet

    def values(self, when=MAY):
        return {row["value"] for row in self.read("current_state", SCOPE, now=when)["items"]}

    def test_correcting_a_month_day_changes_the_original_interval_only(self):
        target = self.remember("birthday", "June 8")
        correction = self.change(target, "correct", "July 8")
        preview = self.preview(correction, ceiling=USER)
        self.assertEqual("June 8", preview["fact_change"]["intervals"][target]["before"]["value"])
        self.assertEqual({"June 8"}, self.values())
        self.save(correction, ceiling=USER)
        self.assertEqual({"July 8"}, self.values(MARCH))
        self.assertEqual("June 8", self.read("get_record", target, 1)["payload"]["value"])
        self.assertEqual("duplicate", self.preview(correction, ceiling=USER)["status"])
        self.save(
            self.change(target, "undo", "The earlier report was accurate.", at=MAY), ceiling=USER
        )
        self.assertEqual({"June 8"}, self.values())
        self.assertEqual(3, self.read("get_record", target)["revision"])
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_correct_the_past_without_replacing_the_later_drink(self):
        old = self.remember("drink", "Espresso")
        later = self.remember("drink", "Milk", at=MARCH)
        before = self.read("get_record", later)
        edit = self.change(old, "correct", "Tea")
        before_edit = self.preview(edit, ceiling=USER)
        saved = self.save(edit, ceiling=USER)
        actual = {saved["fact_change"]["successor"]: "superseded"}
        with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
            row = store.connection.execute(
                "SELECT details_json FROM mutations WHERE watermark=?", (saved["watermark"],)
            ).fetchone()
        for result in (before_edit, saved, json.loads(row[0])):
            self.assertEqual(actual, result["claim_outcomes"])
        self.assertEqual({"Tea"}, self.values(NOW))
        self.assertEqual({"Milk"}, self.values(MARCH))
        self.assertEqual(before, self.read("get_record", later))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_end_and_undo_apply_only_to_the_role_that_changed(self):
        target = self.remember("is_designer_for", "Juniper Press")
        self.remember("is_friend_of", "Sam", at=LATER)
        self.save(self.change(target, "end", "Design agreement ended."), ceiling=USER)
        self.assertEqual({"Juniper Press", "Sam"}, self.values(MARCH))
        self.assertEqual({"Sam"}, self.values(APRIL))
        self.save(
            self.change(target, "undo", "The agreement is still in place.", at=MAY), ceiling=USER
        )
        self.assertEqual({"Juniper Press", "Sam"}, self.values())

    def test_corrections_need_reviewable_evidence_and_the_exact_revision(self):
        target = self.remember("drink", "Tea")
        for fields in (
            {"expected_revision": True},
            {"expected_revision": 2},
            {"action": "merge"},
            {"subject_id": TWO},
        ):
            packet = self.change(target, "correct", "Milk")
            packet["fact_change"].update(fields)
            with self.subTest(fields=fields), self.assertRaises(V4CLIError):
                self.preview(packet, ceiling=USER)
        with self.assertRaises(V4CLIError):
            self.preview(self.change(target, "correct", "Milk", at=EARLY), ceiling=USER)
        with self.assertRaises(V4CLIError):
            self.preview(self.change(target, "correct", "Milk"))
        self.assertEqual({"Tea"}, self.values())

    def test_redirecting_a_link_does_not_confirm_the_earlier_value(self):
        old = self.remember("drink", "Black tea")
        current = self.remember("drink", "Mint", at=MARCH)
        before = self.payload(old)["evidence_refs"]
        self.save(self.change(current, "correct", "Hibiscus"), ceiling=USER)
        self.assertEqual(before, self.payload(old)["evidence_refs"])
        self.assertEqual({"Black tea"}, self.values(NOW))
        self.assertEqual({"Hibiscus"}, self.values(MARCH))

    def test_a_predecessor_appearing_after_preview_requires_new_review(self):
        target = self.remember("drink", "Water", at=MARCH)
        packet = self.change(target, "correct", "Tea")
        reviewed = self.preview(packet, ceiling=USER)
        request = dataclasses.replace(
            self._request(packet, USER),
            dry_run=False,
            plan_token=reviewed["plan_token"],
            expected_fingerprint=reviewed["fingerprint"],
        )
        previous = {
            **self.payload(target),
            "id": "claim_previous",
            "value": "Juice",
            "active": False,
            "valid_from": EARLY,
            "valid_to": MARCH,
            "ended_at": MARCH,
            "superseded_by": target,
            "lifecycle": "superseded",
        }
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            store.apply_changes(
                [
                    {
                        "record_id": "claim_previous",
                        "collection": "claims",
                        "payload": previous,
                        "expected_revision": None,
                    }
                ],
                fingerprint="earlier",
            )
            with self.assertRaises(v4.ConcurrencyConflict):
                capture.execute_capture(store, request)
            self.assertEqual(previous, store.get_record("claim_previous")["payload"])

    def test_corrected_predecessor_still_allows_a_later_cancellation(self):
        for key, action in (("drink", None), ("dessert", "undo"), ("dish", "correct")):
            with self.subTest(action=action):
                first = self.remember(key, "Original", at=EARLY)
                pending = self.remember(key, "Later", at=LATER, effective="2026-06-01T00:00:00Z")
                result = self.save(
                    self.change(first, "correct", f"Corrected {key}", at=MARCH), ceiling=USER
                )
                if action == "undo":
                    self.save(
                        self.change(first, "undo", "Original confirmed", at=APRIL), ceiling=USER
                    )
                if action == "correct":
                    corrected = result["fact_change"]["successor"]
                    self.save(self.change(corrected, action, "Original", at=APRIL), ceiling=USER)
                change = self.change(pending, "cancel", f"Cancel the June {key} change", at=MAY)
                change["schedule_change"] = change.pop("fact_change")
                self.save(change, ceiling=USER)
                facts = self.read("current_state", SCOPE, now="2026-07-03T12:00:00Z")["items"]
                self.assertEqual(
                    ["Original" if action else f"Corrected {key}"],
                    [r["value"] for r in facts if r["key"] == key],
                )

    def test_march_report_and_corrected_march_support_answer_different_questions(self):
        report = self.remember("birthday", "June 8", at=MARCH)
        original = self.payload(report)
        statement = self.payload(original["evidence_refs"][0])
        correction = self.change(report, "correct", "July 8", at=APRIL)
        corrected = self.save(correction, ceiling=USER)["fact_change"]["successor"]
        history = self.read("history", report)["history"]
        self.assertEqual([2, 1], [h["revision"] for h in history])
        self.assertEqual(original, history[-1]["payload"])
        self.assertEqual("June 8", original["value"])
        self.assertEqual((MARCH, "user"), (statement["observed_at"], statement["role"]))
        self.assertEqual("canceled", history[0]["payload"]["lifecycle"])
        self.assertEqual(set(), self.values(NOW))
        (fact,) = self.read("current_state", "only_" + ONE, now=MARCH)["items"]
        self.assertEqual((corrected, "July 8"), (fact["id"], fact["value"]))
        self.assertEqual(MARCH, fact["valid_from"])
        self.assertEqual(time_value(APRIL), time_value(fact["last_confirmed_at"]))
        self.assertEqual([], self.read("current_state", "only_" + TWO, now=MARCH)["items"])
        self.assertEqual(0, self.read("waiting_summary", SCOPE)["commitments"]["unfinished"])

    def test_expiry_uses_the_stated_local_instant_and_correction_keeps_it(self):
        role = self.remember("role", "Delegate")
        self.remember("client", "North")
        end = "2026-03-31T21:00:00-04:00"
        self.save(
            self.change(role, "end", "The temporary appointment ended.", at=end), ceiling=USER
        )
        edit = self.change(role, "correct", "Proxy")
        saved = self.save(edit, ceiling=USER)
        successor = saved["fact_change"]["successor"]
        self.assertEqual(self.payload(role)["valid_from"], self.payload(successor)["valid_from"])
        self.assertEqual({"Proxy", "North"}, self.values("2026-04-01T00:59:59Z"))
        self.assertEqual({"North"}, self.values("2026-04-01T01:00:00Z"))
        self.assertEqual({"North"}, self.values(MAY))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_correction_cannot_select_a_winner_of_a_dispute(self):
        target = self.remember("role", "Intake")
        claim = self.claim(
            "role",
            "Review",
            family="personal",
            surface_id=self.payload(target)["surface_ref"],
            subject_refs=[ONE],
            entity_refs=[ONE],
            valid_from=LATER,
            conflict_policy="preserve",
        )
        self.save({**self.packet(tier=USER, observed_at=LATER), "claims": [claim]}, ceiling=USER)
        before = self.read("current_state", SCOPE)
        self.assertEqual({"Review", "Intake"}, self.values())
        self.assertTrue(all(r["effective_conflict"] for r in before["items"]))
        with self.assertRaises(V4CLIError):
            self.preview(self.change(target, "correct", "Draft"), ceiling=USER)
        self.assertEqual(before, self.read("current_state", SCOPE))

    def test_an_old_approval_cannot_close_a_later_change_or_revive_a_canceled_id(self):
        first = self.remember("role", "Review")
        change = self.change(first, "correct", "Editing", at=MARCH)
        correction = self.save(change, ceiling=USER)["fact_change"]["successor"]
        fresh = self.change(correction, "correct", "Review")
        plan = self.preview(fresh, ceiling=USER)
        self.assertEqual(first, plan["fact_change"]["successor"])
        back = dataclasses.replace(
            self._request(fresh, USER),
            dry_run=False,
            plan_token=plan["plan_token"],
            expected_fingerprint=plan["fingerprint"],
        )
        undo = self.change(first, "undo", "Reverse the correction.")
        preview = self.preview(undo, ceiling=USER)
        req = dataclasses.replace(
            self._request(undo, USER),
            dry_run=False,
            plan_token=preview["plan_token"],
            expected_fingerprint=preview["fingerprint"],
        )
        self.remember("role", "Design", at="2026-03-20T13:00:00Z")
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            initial = store.state()
            for approval in (req, back):
                with self.assertRaises(V4CLIError):
                    capture.execute_capture(store, approval)
                self.assertEqual(initial, store.state())
        self.assertEqual({"Editing"}, self.values(MARCH))
        self.assertEqual({"Design"}, self.values(MAY))
        self.assertTrue(self.read("validate", full=True)["valid"])

    def test_expiry_does_not_erase_independent_corroboration(self):
        role = self.remember("role", "Delegate")
        self.remember("role", "Delegate", at=LATER)
        self.save(self.change(role, "end", "The appointment ended.", at=MARCH), ceiling=USER)
        with self.assertRaises(V4CLIError):
            self.preview(self.change(role, "correct", "Deputy"), ceiling=USER)
        self.assertEqual({"Delegate"}, self.values(NOW))
        self.assertFalse(self.values(MAY))
