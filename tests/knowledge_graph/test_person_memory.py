"""Reviewed corrections to one fact about one person on a synthetic v4 store."""

from __future__ import annotations

import dataclasses
from unittest.mock import patch

import knowledge_graph as legacy
import knowledge_graph_v4 as v4
import knowledge_graph_v4_capture as capture
import knowledge_graph_v4_cli as cli
from platform_support import set_private_path_mode
from tedd_knowledge_graph.v4_cli_contracts import V4CLIError

from tests.knowledge_graph.outcome_support import EARLY, LATER, SCOPE, USER, OutcomeFixture
from tests.support.graph_cases import PLAN_KEY

ONE, TWO = "entity_sister", "entity_colleague"
MARCH = "2026-03-09T12:00:00Z"
APRIL = "2026-04-07T11:00:00Z"
MAY = "2026-05-17T11:00:00Z"


class PersonMemoryTests(OutcomeFixture):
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
        self.target = self.remember("drink", "Chai")
        self.remember("birthday", "February 29", at=LATER)
        self.remember("sport", "Kayaking", who=TWO, at=MARCH)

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
