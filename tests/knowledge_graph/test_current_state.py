"""The current-state sheet: what is true now inside one task scope."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
import unittest
from unittest import mock

import knowledge_graph as graph
import knowledge_graph_v4 as v4
import knowledge_graph_v4_capture as capture
from tedd_knowledge_graph import v4_claim_dates, v4_contracts, v4_review
from tedd_knowledge_graph.v4_claim_dates import claim_period

from tests.knowledge_graph.outcome_support import (
    EARLY,
    INFERENCE,
    LATER,
    SCOPE,
    USER,
    VALIDATED,
    OutcomeFixture,
    Packet,
)
from tests.support.graph_cases import PLAN_KEY, change

MUCH_LATER = "2026-02-01T09:30:00Z"
LATEST = "2026-02-05T09:30:00Z"
PREFERENCE = "Prefer: short lists. When: writing updates. Because: they scan quickly."


class ClaimPeriodTests(unittest.TestCase):
    def test_whole_seconds_skip_fraction_normalization(self) -> None:
        start = "2026-01-01T00:00:00"
        with mock.patch.object(v4_contracts, "re", wraps=v4_contracts.re) as regex:
            whole = v4_contracts.parse_iso_datetime(start + "Z")
            regex.sub.assert_not_called()

        self.assertEqual(whole, dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
        for fraction, micros in ((",4", 400000), (".0000019", 1)):
            parsed = v4_contracts.parse_iso_datetime(start + fraction + "+00:00")
            self.assertEqual(parsed, whole.replace(microsecond=micros))

    def test_only_a_supported_interval_can_supply_a_value(self) -> None:
        at = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        start = "2025-12-31T19:00:00-05:00"
        end = "2026-01-01T00:00:00.000001Z"
        self.assertEqual(claim_period("current", True, VALIDATED, start, end, at), "effective")
        self.assertEqual(claim_period("current", True, VALIDATED, end, None, at), "upcoming")
        self.assertEqual(
            claim_period("current", True, VALIDATED, "2025-01-01T00:00:00Z", start, at),
            "historical",
        )
        self.assertEqual(
            claim_period("superseded", False, INFERENCE, start, end, at), "unavailable"
        )
        self.assertEqual(claim_period("superseded", False, VALIDATED, start, end, at), "effective")
        for lifecycle, active, first, last in (
            ("current", True, "2026-01-01T00:00:00", None),
            ("current", True, "2026-01-01", None),
            ("current", True, None, end),
            ("current", True, start, "invalid"),
            ("current", True, end, start),
            ("current", False, start, None),
            ("superseded", False, start, None),
            ("redacted", True, start, end),
            ("withdrawn", True, start, end),
            ("quarantined", True, start, end),
        ):
            with self.subTest(lifecycle=lifecycle, first=first, last=last):
                self.assertEqual(
                    claim_period(lifecycle, active, VALIDATED, first, last, at), "unavailable"
                )


class CurrentStateFixture(OutcomeFixture):
    """Two current project claims beside history, a preference, and hidden records."""

    def setUp(self) -> None:
        super().setUp()
        self.save(
            {
                **self.packet(),
                "entities": [{"id": "entity_other", "type": "project", "name": "Other project"}],
                "claims": [
                    self.claim("current_version", "Version one"),
                    self.claim("provider", "Provider A", family="hosting"),
                    self.claim("status_updates", PREFERENCE, family="preference"),
                    self.claim(
                        "elsewhere",
                        "Other project fact",
                        surface_id="surface_other_release",
                        subject_refs=["entity_other"],
                    ),
                    self.claim("secret_plan", "Hidden project fact", sensitive=True),
                ],
            }
        )
        successor = self.packet(observed_at=LATER)
        successor["claims"] = [
            self.claim(
                "current_version", "Version two", valid_from=LATER, conflict_policy="replace"
            )
        ]
        self.save(successor)
        guess = self.packet(observed_at=LATER, tier=INFERENCE)
        guess["claims"] = [self.claim("owner", "Probably Sam", family="ownership")]
        self.save(guess, ceiling=INFERENCE)
        self.subscribe()

    def sheet(self) -> dict[str, object]:
        return self.read("current_state", SCOPE)

    def values(self) -> list[str]:
        return [item["value"] for item in self.sheet()["items"]]

    def restate(self, observed_at: str, *, tier: str) -> None:
        packet = self.packet(observed_at=observed_at, tier=tier)
        packet["claims"] = [self.claim("provider", "Provider A", family="hosting")]
        self.save(packet, ceiling=tier)

    def provider(self) -> dict[str, object]:
        return next(item for item in self.sheet()["items"] if item["key"] == "provider")


class DecisionContextTests(OutcomeFixture):
    subject = "entity_studio"

    def setUp(self) -> None:
        super().setUp()
        subject = self.subject
        self.save(
            {
                **self.packet(tier=USER),
                "entities": [
                    {"id": subject, "namespace": "owner", "type": "project", "name": "Studio"}
                ],
                "claims": [self.claim("stage", "Design", subject_refs=[subject])],
                "decisions": [
                    self.decision(
                        "decision_studio",
                        title="Keep the skylight",
                        rationale="See /Users/example/private/lighting.md",
                        entity_refs=[subject],
                    )
                ],
            },
            ceiling=USER,
        )
        self.save(
            {
                **self.packet(observed_at=LATER),
                "receipts": [
                    {
                        "id": f"receipt_step_{i:02}",
                        "kind": "verification",
                        "title": f"Lighting check {i}",
                        "summary": "The lamp works. " * 20,
                        "entity_refs": [subject],
                        "verified": True,
                        "verified_at": LATER,
                    }
                    for i in range(16)
                ],
            }
        )
        self.subscribe(subject)

    def test_older_choice_replaces_a_check_without_reusing_the_labeled_prefix(self) -> None:
        reply = self.context(max_items=8, max_chars=12_000)
        [claim] = reply["current_state"]["items"]
        self.assertEqual([{"id": self.subject, "name": "Studio"}], claim["subject_labels"])
        self.assertEqual("Design", claim["value"])
        self.assertTrue(reply["truncated"])
        expected = [f"receipt_step_{i:02}" for i in range(7)] + ["decision_studio"]
        self.assertEqual(expected, [row["record_id"] for row in reply["records"]])
        self.assertNotIn("/Users/example", str(reply))
        self.assertIn("[redacted local path]", reply["records"][-1]["payload"]["rationale"])
        self.assertLessEqual(len(json.dumps(reply, ensure_ascii=False)), 12_000)

        planned = self.run_cli(
            "context",
            "--subscription-id",
            SCOPE,
            "--max-items",
            "8",
            "--plan",
            "--fingerprint",
            "lighting",
            "--mode",
            "operator_full",
        )
        self.assertEqual(expected, [row["record_id"] for row in planned["records"]])
        token = v4.verify_plan_token(planned["plan_token"], PLAN_KEY)
        self.assertEqual(
            {*expected, claim["id"], self.subject}, {row["record_id"] for row in token["read_set"]}
        )

    def test_exchange_also_filters_the_new_record_when_the_label_does_not_fit(self) -> None:
        # Measure just below the cost of showing the original records and the name.
        with mock.patch.object(v4.KnowledgeGraphV4, "context_decisions", return_value=([], [])):
            checks = self.context(max_items=8)
        budget = len(json.dumps(checks, ensure_ascii=False)) - 1
        result = self.context(max_items=8, max_chars=budget)
        self.assertEqual(8, result["item_count"])
        [claim] = result["current_state"]["items"]
        self.assertNotIn("subject_labels", claim)
        self.assertEqual("decision_studio", result["records"][-1]["record_id"])
        self.assertNotIn("/Users/example", str(result))
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), budget)


class DisplayNameAuthorityTests(OutcomeFixture):
    def test_stronger_old_statement_does_not_confirm_the_current_inferred_name(self) -> None:
        person = {"id": "entity_guest", "namespace": "owner", "type": "person", "name": "Maya"}
        self.save(
            {**self.packet(tier=INFERENCE, observed_at=MUCH_LATER), "entities": [person]},
            ceiling=INFERENCE,
        )
        self.save(
            {
                **self.packet(observed_at=LATER),
                "entities": [{**person, "name": "Kim"}],
                "claims": [self.claim("drink", "iced chai", subject_refs=["entity_guest"])],
            }
        )
        self.subscribe("entity_guest")
        self.assertEqual("Maya", self.payload("entity_guest")["name"])
        [item] = self.context()["current_state"]["items"]
        self.assertNotIn("subject_labels", item)
        self.assertEqual(
            "unconfirmed_subject",
            self.read("search_subscription", SCOPE, "Kim", match="subject", facet="drink")[
                "match_mode"
            ],
        )

    def test_distinct_long_ids_stay_paired_after_review_sanitizing(self) -> None:
        ids = ["entity_" + "a" * 101 + letter for letter in "bc"]
        self.save(
            {
                **self.packet(),
                "entities": [
                    {"id": key, "name": name, "type": "person", "namespace": "people"}
                    for key, name in zip(ids, ("Kim", "Maya"), strict=True)
                ],
                "claims": [self.claim("seat", "window", subject_refs=ids)],
            }
        )
        self.subscribe(*ids)
        [item] = self.context()["current_state"]["items"]
        self.assertEqual(
            {r["id"]: r["name"] for r in item["subject_labels"]},
            dict(zip(ids, ("Kim", "Maya"), strict=True)),
        )


class SubjectLabelTests(OutcomeFixture):
    def setUp(self) -> None:
        super().setUp()
        self.people = {"entity_maya": "Maya", "entity_kim": "Kim"}
        self.save(
            {
                **self.packet(),
                "entities": [
                    {"id": key, "name": name, "namespace": key, "type": "person"}
                    for key, name in self.people.items()
                ],
                "claims": [
                    self.claim(
                        "drink",
                        value,
                        family="personal",
                        surface_id="surface_" + key,
                        subject_refs=[key],
                    )
                    for key, value in zip(self.people, ("iced chai", "lemonade"), strict=True)
                ],
            }
        )
        self.subscribe(*self.people)

    def test_busy_sheet_keeps_exact_names_and_an_independent_read_set(self) -> None:
        self.save(
            {
                **self.packet(observed_at=LATER),
                "events": [
                    {
                        "id": f"event_chat_{i}",
                        "kind": "milestone",
                        "title": f"Talk {i}",
                        "summary": "An unrelated report. " * 32,
                        "occurred_at": LATER,
                        "entity_refs": list(self.people),
                    }
                    for i in range(18)
                ],
            }
        )
        result = self.run_cli(
            "context",
            "--subscription-id",
            SCOPE,
            "--max-chars",
            "12000",
            "--plan",
            "--fingerprint",
            "sheet-names",
            "--mode",
            "operator_full",
        )
        self.assertTrue(result["records"])
        self.assertFalse(set(self.people).intersection(r["record_id"] for r in result["records"]))
        self.assertEqual(
            {r["value"]: r.get("subject_labels") for r in result["current_state"]["items"]},
            {
                "iced chai": [{"id": "entity_maya", "name": "Maya"}],
                "lemonade": [{"id": "entity_kim", "name": "Kim"}],
            },
        )
        plan = v4.verify_plan_token(result["plan_token"], PLAN_KEY)
        ids = {r["record_id"] for r in plan["read_set"]}
        self.assertTrue(set(self.people).issubset(ids))
        self.save(
            {
                **self.packet(observed_at=MUCH_LATER),
                "entities": [
                    {
                        "id": "entity_maya",
                        "name": "May",
                        "namespace": "entity_maya",
                        "type": "person",
                    }
                ],
            }
        )
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            with self.assertRaises(v4.ConcurrencyConflict):
                store.apply_changes(
                    [change("stale")], fingerprint="sheet-names", plan_token=result["plan_token"]
                )
            with self.assertRaises(KeyError):
                store.get_record("stale")

    def test_labels_use_spare_space_without_displacing_other_sections(self) -> None:
        self.save(
            {
                **self.packet(tier=USER, observed_at=LATER),
                "open_loops": [
                    self.loop("loop_notify", checkpoint_at=EARLY, entity_refs=["entity_maya"])
                ],
                "claims": [
                    self.claim(
                        "reports", PREFERENCE, family="preference", subject_refs=["entity_maya"]
                    )
                ],
                "events": [
                    {
                        "id": f"event_note_{n}",
                        "title": f"Proof {n}",
                        "summary": "Test result. " * 15,
                        "entity_refs": list(self.people),
                        "kind": "visit",
                        "occurred_at": LATER,
                    }
                    for n in range(14)
                ],
            },
            ceiling=USER,
        )
        for budget in (3500, 4000, 4500, 5250, 10000, 12000):
            with self.subTest(budget=budget):
                with mock.patch.object(v4_review, "_label_claims", return_value=None):
                    original = self.context(max_chars=budget)
                actual = self.context(max_chars=budget)
                self.assertLessEqual(len(json.dumps(actual, ensure_ascii=False)), budget)
                for item in actual["current_state"]["items"]:
                    item.pop("subject_labels", None)
                self.assertEqual(original, actual)

    def test_labels_avoid_repeated_record_filtering_and_keep_full_disclosure(self) -> None:
        import knowledge_graph_v4_cli as cli
        from knowledge_graph_v4_integration import sanitize_review_safe_value

        self.save(
            {
                **self.packet(observed_at=LATER),
                "events": [
                    {
                        "id": f"event_{index}",
                        "kind": "visit",
                        "title": f"Note {index}",
                        "summary": "See /Users/example/private/report.md",
                        "occurred_at": LATER,
                        "entity_refs": list(self.people),
                    }
                    for index in range(10)
                ],
            }
        )
        with mock.patch.object(
            cli, "_apply_review_sanitizer", wraps=cli._apply_review_sanitizer
        ) as calls:
            result = self.context(max_items=5)
        self.assertNotIn("/Users/example", str(result))
        self.assertEqual(5, len(result["records"]))
        self.assertTrue(all(item["subject_labels"] for item in result["current_state"]["items"]))
        full = [args[0] for args, _ in calls.call_args_list if args[0]["records"]]
        self.assertLessEqual(len(full), 2)
        self.assertEqual(result, sanitize_review_safe_value(full[-1]))

        # A custom policy may change how names are shown depending on other records.
        def conditional(value: object) -> object:
            safe = sanitize_review_safe_value(value)
            if isinstance(safe, dict) and safe["records"]:
                for item in safe["current_state"]["items"]:
                    for label in item.get("subject_labels", []):
                        label["name"] = "withheld"
            return safe

        with mock.patch(
            "tests.knowledge_graph.outcome_support.sanitize_review_safe_value", conditional
        ):
            custom = self.context(max_items=5)
        self.assertEqual(
            ["withheld", "withheld"],
            [r["subject_labels"][0]["name"] for r in custom["current_state"]["items"]],
        )

    def test_truncated_facet_cannot_establish_a_unique_answer(self) -> None:
        self.save(
            {
                **self.packet(observed_at=LATER),
                "claims": [
                    self.claim(
                        "drink",
                        "lemon water",
                        family="personal",
                        surface_id="surface_entity_maya",
                        subject_refs=["entity_maya"],
                        valid_from=LATER,
                    )
                ],
            }
        )
        limited = self.read(
            "search_subscription", SCOPE, "Maya", match="subject", facet="drink", limit=1
        )
        self.assertTrue(limited["truncated"])
        self.assertEqual(1, len(limited["results"]))
        complete = self.read("search_subscription", SCOPE, "Maya", match="subject", facet="drink")
        self.assertFalse(complete["truncated"])
        self.assertCountEqual(
            ["iced chai", "lemon water"], [r["payload"]["value"] for r in complete["results"]]
        )

    def test_subject_facet_observes_the_same_transition_as_the_labeled_sheet(self) -> None:
        replacement = self.claim(
            "drink",
            "mint tea",
            family="personal",
            surface_id="surface_entity_maya",
            subject_refs=["entity_maya"],
            valid_from="2098-12-31T19:00:00-05:00",
            conflict_policy="replace",
        )
        self.save({**self.packet(observed_at=LATER), "claims": [replacement]})
        before = self.read("state")
        for now, value in (
            ("2098-12-31T23:59:59.999999Z", "iced chai"),
            ("2099-01-01T00:00:00Z", "mint tea"),
        ):
            with self.subTest(now=now):
                result = self.read(
                    "search_subscription", SCOPE, "Maya", match="subject", facet="drink", now=now
                )
                [fact] = result["results"]
                self.assertEqual("effective", fact["claim_period"])
                self.assertEqual(value, fact["payload"]["value"])
                [item] = [
                    row
                    for row in self.read("current_state", SCOPE, now=now)["items"]
                    if row["id"] == fact["record_id"]
                ]
                self.assertEqual([{"id": "entity_maya", "name": "Maya"}], item["subject_labels"])
                self.assertEqual(value, item["value"])
        self.assertEqual(before, self.read("state"))

    def test_joint_claim_only_names_the_subjects_the_reader_can_read(self) -> None:
        self.save(
            {
                **self.packet(observed_at=LATER),
                "entities": [
                    {
                        "id": "entity_kim",
                        "namespace": "entity_kim",
                        "type": "person",
                        "name": "Maya",
                    }
                ],
                "claims": [self.claim("meeting", "lunch", subject_refs=list(self.people))],
            }
        )
        self.subscribe("entity_maya", subscription_id="one")
        for scope, visible in [(SCOPE, list(self.people)), ("one", ["entity_maya"])]:
            items = self.read("current_state", scope)["items"]
            joint = next(i for i in items if i["key"] == "meeting")
            self.assertEqual(set(joint["subject_refs"]), set(self.people))
            self.assertEqual(
                {r["id"]: r["name"] for r in joint["subject_labels"]},
                {key: "Maya" for key in visible},
            )

    def test_large_or_untrusted_names_never_displace_a_complete_fact(self) -> None:
        label = '**"Mí"** [Link](file:///hidden)'
        self.save(
            {
                **self.packet(observed_at=LATER),
                "entities": [
                    {"id": key, "namespace": key, "type": "person", "name": name}
                    for key, name in zip(self.people, (label, "ま" * 400), strict=True)
                ],
            }
        )
        full = self.context(max_chars=12000)
        facts = full["current_state"]["items"]
        self.assertEqual(len(facts), 2)
        maya = next(i for i in facts if "entity_maya" in i["subject_refs"])
        self.assertIn('**"Mí"**', maya["subject_labels"][0]["name"])
        self.assertNotIn("file:///hidden", json.dumps(full))
        self.assertNotIn("ま" * 400, json.dumps(facts, ensure_ascii=False))
        for budget in (2000, 4800, 5200, 12000):
            response = self.context(max_chars=budget)
            sheet = response["current_state"]
            self.assertLessEqual(len(json.dumps(response, ensure_ascii=False)), budget)
            self.assertLessEqual(len(json.dumps(sheet, ensure_ascii=False)), min(budget // 4, 2400))
            if budget >= 4800:
                self.assertEqual(len(sheet["items"]), 2)


class CurrentStateTests(CurrentStateFixture):
    def test_topic_order_moves_at_the_effective_boundary_without_a_new_write(self) -> None:
        for now in ("2026-01-19T00:00:00Z", LATER):
            result = self.read("search_subscription", SCOPE, "Version", now=now, limit=1)
            self.assertEqual(result["results"][0]["claim_period"], "effective")
            self.assertTrue(result["truncated"])
            second = self.read("search_subscription", SCOPE, "Version", now=now, offset=1)
            both = self.read("search_subscription", SCOPE, "Version", now=now)
            self.assertEqual(result["results"] + second["results"], both["results"])
            self.assertEqual(result["watermark"], both["watermark"])
        past = self.read("search_subscription", SCOPE, "Version", now=LATER, order="history")
        self.assertEqual(past["results"][0]["claim_period"], "historical")

    def test_search_and_recent_records_distinguish_recorded_state_from_the_effective_interval(
        self,
    ) -> None:
        earlier = "2026-01-19T00:00:00Z"
        future = self.read("search_subscription", SCOPE, "Version two", now=earlier)["results"][0]
        self.assertEqual(future["claim_period"], "upcoming")
        identifier = future["record_id"]
        raw = self.read("get_record", identifier)
        self.assertEqual(future["payload"], raw["payload"])
        self.assertNotIn("claim_period", raw)
        for now, period in ((earlier, "upcoming"), (LATER, "effective")):
            record = self.read("search_subscription", SCOPE, identifier, now=now)["results"][0]
            self.assertEqual(record["claim_period"], period)
            recent = self.read("context_pack", SCOPE, now=now)["records"]
            self.assertEqual(
                next(row["claim_period"] for row in recent if row["record_id"] == identifier),
                period,
            )
        history = self.read("search", "Version one", now=LATER)["results"][0]
        self.assertEqual(history["claim_period"], "historical")

    def test_transition_without_mutation(self) -> None:
        start = "2098-12-31T19:00:00-05:00"
        self.save(
            {
                **self.packet(observed_at=LATEST),
                "claims": [
                    self.claim(
                        "current_version",
                        "Version three",
                        valid_from=start,
                        conflict_policy="replace",
                    ),
                    self.claim("first", "First value", valid_from=start),
                    self.claim(
                        "status_updates",
                        "Prefer: paragraphs. When: writing updates. Because: context helps.",
                        family="preference",
                        valid_from=start,
                        conflict_policy="replace",
                    ),
                ],
            }
        )
        before = self.read("state")
        for now, expected, preference in (
            ("2098-12-31T23:59:59.999999Z", ["Version two"], "short lists"),
            ("2099-01-01T00:00:00Z", ["First value", "Version three"], "paragraphs"),
            ("2099-01-02T00:00:00Z", ["First value", "Version three"], "paragraphs"),
        ):
            with self.subTest(now=now):
                sheet = self.read("current_state", SCOPE, now=now)
                self.assertEqual(
                    sorted(item["value"] for item in sheet["items"]),
                    sorted([*expected, "Provider A"]),
                )
                view = self.run_cli(
                    "context",
                    "--subscription-id",
                    SCOPE,
                    "--max-items",
                    "1",
                    "--max-chars",
                    "50000",
                    "--mode",
                    "review_safe",
                    now=now,
                )
                self.assertEqual(view["current_state"], sheet)
                self.assertEqual(view["preferences"], self.read("preferences", SCOPE, now=now))
                self.assertIn(preference, view["preferences"]["items"][0]["value"])
        self.assertEqual(before, self.read("state"))

    def test_nested_reads_share_one_time_and_the_next_read_gets_a_fresh_time(self) -> None:
        with v4.open_store(self.store_path, readonly=True, plan_hmac_key=PLAN_KEY) as store:
            with mock.patch.object(v4, "utc_now", side_effect=["2026-01-19T00:00:00Z", LATER]):
                with store.read_snapshot():
                    store.preferences(SCOPE)
                    current = store.current_state(SCOPE)["items"]
                following = store.current_state(SCOPE)["items"]
        self.assertIn("Version one", [item["value"] for item in current])
        self.assertIn("Version two", [item["value"] for item in following])

    def test_future_values_do_not_displace_visible_conflicts_or_reveal_a_hidden_predecessor(
        self,
    ) -> None:
        self.save(
            {
                **self.packet(observed_at=MUCH_LATER),
                "claims": [
                    self.claim("provider", "Provider B", family="hosting", valid_from=MUCH_LATER)
                ],
            }
        )
        future = "2099-01-01T00:00:00Z"
        self.save(
            {
                **self.packet(observed_at=LATEST),
                "claims": [
                    self.claim(
                        "provider",
                        "Provider C",
                        family="hosting",
                        valid_from=future,
                        conflict_policy="replace",
                    ),
                    self.claim(
                        "secret_plan", "Later fact", valid_from=future, conflict_policy="replace"
                    ),
                    *(self.claim(f"future_{i}", str(i), valid_from=future) for i in range(13)),
                ],
            }
        )
        sheet = self.sheet()
        self.assertFalse(sheet["truncated"])
        self.assertEqual(sorted(self.values()), ["Provider A", "Provider B", "Version two"])
        providers = [item for item in sheet["items"] if item["key"] == "provider"]
        self.assertTrue(all(item["effective_conflict"] for item in providers))
        self.assertTrue(all(item["lifecycle"] == "superseded" for item in providers))

    def test_predecessor_outside_the_page_matters_only_when_in_scope(self) -> None:
        self.save(
            {
                **self.packet(observed_at=MUCH_LATER),
                "claims": [
                    self.claim("provider", "Provider B", family="hosting", valid_from=MUCH_LATER)
                ],
            }
        )
        self.save(
            {
                **self.packet(observed_at=LATEST),
                "claims": [
                    self.claim(
                        "provider",
                        "Provider C",
                        family="hosting",
                        valid_from="2099-01-01T00:00:00Z",
                        conflict_policy="replace",
                    )
                ],
            }
        )
        newer = [self.claim(f"slot_{i}", f"Fact {i}") for i in range(11)]
        self.save({**self.packet(observed_at=LATEST), "claims": newer})

        sheet = self.sheet()
        self.assertTrue(sheet["truncated"])
        items = sheet["items"]
        self.assertEqual(len(items), 12)
        self.assertEqual([row["id"] for row in items[:-1]], sorted(row["id"] for row in items[:-1]))
        [visible] = [row for row in items if row["key"] == "provider"]
        self.assertEqual(visible, items[-1])
        self.assertEqual(visible["lifecycle"], "superseded")
        self.assertTrue(visible["effective_conflict"])

        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            store.subscribe(
                "consumer_alpha", {"record_ids": [visible["id"]]}, subscription_id="one_value"
            )
        [sole] = self.read("current_state", "one_value")["items"]
        self.assertEqual(sole, {**visible, "effective_conflict": False})

    def test_short_fraction_in_stored_evidence_counts_as_a_confirmation_time(self) -> None:
        self.assertIsNone(v4_claim_dates.instant("2026-12-08"))
        instant = v4_claim_dates.instant("2026-12-08T05:20:30.5-05:00")
        self.assertIsNotNone(instant)
        assert instant is not None
        self.assertEqual(instant.isoformat(), "2026-12-08T10:20:30.500000+00:00")

    def test_confirming_a_dated_address_does_not_assert_a_completed_move(self) -> None:
        for value, reported, effective in (
            ("Austin", MUCH_LATER, MUCH_LATER),
            ("Denver", LATEST, "2099-01-01T00:00:00Z"),
            ("Denver", "2099-01-02T00:00:00.5Z", "2099-01-01T00:00:00Z"),
        ):
            self.save(
                {
                    **self.packet(observed_at=reported),
                    "claims": [
                        self.claim(
                            "city",
                            value,
                            family="personal",
                            valid_from=effective,
                            conflict_policy="replace",
                        )
                    ],
                }
            )
        sheet = self.read("current_state", SCOPE, now="2099-01-03T00:00:00Z")
        city = next(item for item in sheet["items"] if item["key"] == "city")
        self.assertEqual((city["value"], city["basis"]), ("Denver", "dated_assertion"))
        self.assertEqual(city["time_basis"], "observed_at")
        self.assertEqual(city["last_confirmed_at"], "2099-01-02T00:00:00.500000+00:00")

    def test_the_sheet_holds_current_claims_and_leaves_out_everything_else(self) -> None:
        sheet = self.sheet()

        self.assertEqual(sorted(self.values()), ["Provider A", "Version two"])
        self.assertEqual(sheet["label"], "current claims, with dates")
        self.assertFalse(sheet["truncated"])
        self.assertFalse(sheet["omitted"])

    def test_a_claim_carries_its_slot_subject_start_date_and_authority(self) -> None:
        version = next(item for item in self.sheet()["items"] if item["key"] == "current_version")

        self.assertEqual(version["surface_ref"], "surface_project_release_current_version")
        self.assertEqual(version["subject_refs"], ["entity_project"])
        self.assertEqual(graph.parse_time(version["valid_from"]), graph.parse_time(LATER))
        self.assertEqual(version["source_tier"], "validated_structured_candidate")
        self.assertFalse(version["effective_conflict"])

    def test_restating_a_claim_with_validated_evidence_moves_its_confirmed_date(self) -> None:
        self.restate(MUCH_LATER, tier="validated_structured_candidate")

        confirmed = graph.parse_time(self.provider()["last_confirmed_at"])

        self.assertEqual(confirmed, graph.parse_time(MUCH_LATER))

    def test_an_inference_does_not_count_as_confirming_a_claim(self) -> None:
        self.restate(MUCH_LATER, tier="validated_structured_candidate")
        self.restate(LATEST, tier=INFERENCE)

        confirmed = graph.parse_time(self.provider()["last_confirmed_at"])

        self.assertEqual(confirmed, graph.parse_time(MUCH_LATER))

    def test_a_claim_about_the_project_comes_before_one_that_only_mentions_it(self) -> None:
        mention = self.packet(observed_at=LATEST)
        mention["claims"] = [
            self.claim(
                "dependency",
                "Other project depends on this project",
                surface_id="surface_other_dependency",
                subject_refs=["entity_other"],
                entity_refs=["entity_project"],
            )
        ]
        self.save(mention)

        self.assertEqual(self.values()[-1], "Other project depends on this project")

    def test_an_unresolved_conflict_is_flagged_instead_of_picking_a_winner(self) -> None:
        rival = self.packet(observed_at=MUCH_LATER)
        rival["claims"] = [
            self.claim("provider", "Provider B", family="hosting", valid_from=MUCH_LATER)
        ]
        self.save(rival)

        providers = [item for item in self.sheet()["items"] if item["key"] == "provider"]

        self.assertEqual(sorted(item["value"] for item in providers), ["Provider A", "Provider B"])
        self.assertTrue(all(item["effective_conflict"] for item in providers))

    def test_the_sheet_stops_at_twelve_claims_and_says_more_exist(self) -> None:
        many = self.packet(observed_at=LATER)
        many["claims"] = [self.claim(f"slot_{index:02}", f"Fact {index}") for index in range(12)]
        self.save(many)

        sheet = self.sheet()

        self.assertEqual(len(sheet["items"]), 12)
        self.assertTrue(sheet["truncated"])


class ShortFactSheetTests(OutcomeFixture):
    def setUp(self) -> None:
        super().setUp()
        self.subscribe()
        self.save(
            {
                **self.packet(),
                "claims": [
                    self.claim(f"slot_{i:02}", f"Cabinet {i}", entity_refs=["entity_project"])
                    for i in range(8)
                ],
            }
        )

    def test_five_complete_facts_survive_a_page_of_more_recent_events(self) -> None:
        self.save(
            {
                **self.packet(observed_at=LATER),
                "events": [
                    {
                        "id": f"event_bulk_{i:02}",
                        "kind": "milestone",
                        "occurred_at": LATER,
                        "title": f"Review {i}",
                        "summary": "Checked the seating chart before rehearsal.",
                        "entity_refs": ["entity_project"],
                    }
                    for i in range(16)
                ],
            }
        )
        full = self.read("current_state", SCOPE)
        self.assertEqual(len(full["items"]), 8)
        self.assertNotIn("item_defaults", full)
        result = self.context(max_items=12, max_chars=12_000)
        sheet = result["current_state"]
        self.assertEqual(len(result["records"]), 12)
        self.assertTrue(all(r["record_id"].startswith("event_bulk_") for r in result["records"]))
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), 12_000)
        self.assertLessEqual(len(json.dumps(sheet, ensure_ascii=False)), 2_400)
        self.assertTrue(sheet["truncated"])
        self.assertFalse(sheet["omitted"])
        self.assertEqual(len(sheet["items"]), 5)
        self.assertEqual(
            [{**sheet["item_defaults"], **row} for row in sheet["items"]], full["items"][:5]
        )

    def test_fifth_fact_still_allows_a_decision_to_replace_a_check(self) -> None:
        self.save(
            {
                **self.packet(tier=USER),
                "decisions": [
                    self.decision(
                        "decision_cabinet", title="Choose oak", rationale="Show the grain"
                    )
                ],
            },
            ceiling=USER,
        )
        self.save(
            {
                **self.packet(observed_at=LATER),
                "receipts": [
                    {
                        "id": f"receipt_oak_{i:02}",
                        "kind": "verification",
                        "title": f"Cabinet check {i}",
                        "summary": "The latch works.",
                        "entity_refs": ["entity_project"],
                        "verified": True,
                        "verified_at": LATER,
                    }
                    for i in range(16)
                ],
            }
        )

        result = self.context(max_items=12, max_chars=12_000)
        sheet = result["current_state"]
        self.assertEqual(len(sheet["items"]), 5)
        self.assertTrue(sheet["truncated"])
        expected = [f"receipt_oak_{i:02}" for i in range(11)] + ["decision_cabinet"]
        self.assertEqual(expected, [row["record_id"] for row in result["records"]])
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), 12_000)

    def test_fitting_one_more_fact_filters_the_full_recent_page_once(self) -> None:
        import knowledge_graph_v4_cli as cli
        from knowledge_graph_v4_integration import sanitize_review_safe_value

        with mock.patch.object(
            cli, "_apply_review_sanitizer", wraps=cli._apply_review_sanitizer
        ) as calls:
            result = self.context()
        self.assertEqual(len(result["current_state"]["items"]), 5)
        pages = [args[0] for args, _ in calls.call_args_list if args[0]["records"]]
        self.assertEqual(len(pages), 1)
        self.assertEqual(result, sanitize_review_safe_value(pages[0]))
        shared = [
            args[0]
            for args, _ in calls.call_args_list
            if "item_defaults" in args[0]["current_state"]
        ]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0], pages[0])

    def test_custom_filter_can_reject_a_larger_sheet_beside_records(self) -> None:
        from knowledge_graph_v4_integration import sanitize_review_safe_value

        def coupled(value):
            result = sanitize_review_safe_value(value)
            if result.get("records") and "item_defaults" in result["current_state"]:
                result["current_state"]["label"] = "Review with care. " * 100
            return result

        with mock.patch(
            "tests.knowledge_graph.outcome_support.sanitize_review_safe_value", coupled
        ):
            result = self.context()
        self.assertTrue(result["records"])
        self.assertEqual(
            result["current_state"]["items"], self.read("current_state", SCOPE)["items"][:4]
        )
        self.assertNotIn("item_defaults", result["current_state"])

    def test_an_exception_and_a_real_end_date_survive_sharing(self) -> None:
        self.save(
            {
                **self.packet(observed_at=LATER),
                "claims": [
                    self.claim(
                        "slot_00",
                        "New",
                        conflict_policy="replace",
                        valid_from="2099-01-01T00:00:00Z",
                    )
                ],
            }
        )
        # Simulate an older claim without a qualifying observation.
        first = self.read("current_state", SCOPE)["items"][0]
        original = v4_review._last_confirmed

        def missing(connection, record_id, revision):
            return None if record_id == first["id"] else original(connection, record_id, revision)

        with mock.patch.object(v4_review, "_last_confirmed", missing):
            full = self.read("current_state", SCOPE)
            sheet = self.context()["current_state"]
        self.assertEqual(len(sheet["items"]), 5)
        item = sheet["items"][0]
        self.assertEqual(item["lifecycle"], "superseded")
        self.assertEqual(item["valid_to"], "2099-01-01T00:00:00Z")
        self.assertEqual(item["time_basis"], "asserted_at")
        self.assertEqual(sheet["item_defaults"]["time_basis"], "observed_at")
        self.assertEqual(
            [{**sheet["item_defaults"], **row} for row in sheet["items"]], full["items"][:5]
        )

    def test_shared_metadata_does_not_replace_a_readable_name_or_other_work(self) -> None:
        self.save(
            {
                **self.packet(tier=USER, observed_at=LATER),
                "entities": [
                    {"id": "entity_kim", "name": "Kim", "type": "person", "namespace": "team"}
                ],
                "claims": [
                    self.claim("drink", "Tea", family="personal", subject_refs=["entity_kim"]),
                    self.claim("reports", PREFERENCE, family="preference"),
                ],
                "open_loops": [self.loop("loop_notify", checkpoint_at=EARLY)],
            },
            ceiling=USER,
        )
        self.subscribe("entity_project", "entity_kim", subscription_id="named")
        result = self.run_cli(
            "context",
            "--subscription-id",
            "named",
            "--max-items",
            "1",
            "--max-chars",
            "12000",
            "--mode",
            "review_safe",
        )
        sheet = result["current_state"]
        self.assertEqual(sheet["items"][0]["value"], "Tea")
        self.assertEqual(sheet["items"][0]["subject_labels"], [{"id": "entity_kim", "name": "Kim"}])
        self.assertEqual(result["overdue"]["items"][0]["id"], "loop_notify")
        self.assertEqual(result["preferences"]["items"][0]["value"], PREFERENCE)
        self.assertLessEqual(len(json.dumps(sheet, ensure_ascii=False)), 2_400)
        self.assertNotIn("Kim", str(self.context()["current_state"]))

    def test_exact_quarter_limit_and_an_unobserved_sheet(self) -> None:
        with mock.patch.object(v4_review, "_last_confirmed", return_value=None):
            full = self.read("current_state", SCOPE)
            sheet = self.context(max_items=1)["current_state"]
            self.assertEqual(sheet["item_defaults"]["time_basis"], "asserted_at")
            self.assertEqual(
                [{**sheet["item_defaults"], **row} for row in sheet["items"]], full["items"][:5]
            )
            budget = 4 * len(json.dumps(sheet, ensure_ascii=False))
            self.assertEqual(self.context(max_items=1, max_chars=budget)["current_state"], sheet)
            short = self.context(max_items=1, max_chars=budget - 1)["current_state"]
            self.assertEqual(short["items"], full["items"][:4])
            self.assertNotIn("item_defaults", short)
            self.assertTrue(short["truncated"])

    def test_review_covers_the_extra_fact_but_no_omitted_claim(self) -> None:
        result = self.run_cli(
            "context",
            "--subscription-id",
            SCOPE,
            "--max-items",
            "1",
            "--max-chars",
            "12000",
            "--plan",
            "--fingerprint",
            "short-facts",
            "--mode",
            "operator_full",
        )
        sheet = result["current_state"]
        self.assertEqual(len(sheet["items"]), 5)
        self.assertLessEqual(len(json.dumps(result, ensure_ascii=False)), 12_000)
        selected = {r["record_id"] for r in result["records"]}
        selected.update(row["id"] for row in sheet["items"])
        plan = v4.verify_plan_token(result["plan_token"], PLAN_KEY)
        self.assertEqual({r["record_id"] for r in plan["read_set"]}, selected)


class CurrentStateContextTests(CurrentStateFixture):
    def fill_scope_with_events(self, count: int) -> None:
        packet = self.packet(observed_at=MUCH_LATER)
        packet["events"] = [
            {
                "id": f"event_bulk_{index:02}",
                "kind": "milestone",
                "title": f"Bulk milestone {index}",
                "summary": "Synthetic detail. " * 40,
                "occurred_at": MUCH_LATER,
                "entity_refs": ["entity_project"],
            }
            for index in range(count)
        ]
        self.save(packet)

    def test_task_context_shows_the_sheet_after_preferences_and_before_records(self) -> None:
        context = self.context()

        sections = list(context)
        self.assertEqual(sections[:3], ["preferences", "current_state", "waiting"])
        self.assertLess(sections.index("current_state"), sections.index("records"))
        self.assertEqual(context["current_state"], self.sheet())

    def test_the_sheet_keeps_its_share_when_recent_records_would_fill_the_budget(self) -> None:
        self.fill_scope_with_events(30)

        context = self.context(max_chars=12_000)

        self.assertLessEqual(len(json.dumps(context, ensure_ascii=False)), 12_000)
        self.assertEqual(
            sorted(item["value"] for item in context["current_state"]["items"]),
            ["Provider A", "Version two"],
        )
        self.assertTrue(context["records"])
        self.assertTrue(context["truncated"])

    def test_the_sheet_never_takes_more_than_its_ceiling(self) -> None:
        wide = self.packet(observed_at=LATER)
        wide["claims"] = [self.claim(f"slot_{index:02}", "Long fact. " * 60) for index in range(10)]
        self.save(wide)

        section = self.context(max_chars=50_000)["current_state"]

        self.assertLessEqual(len(json.dumps(section, ensure_ascii=False)), 2_400)
        self.assertTrue(section["items"])
        self.assertTrue(section["truncated"])

    def test_a_small_budget_gives_the_sheet_at_most_a_quarter(self) -> None:
        section = self.context(max_chars=2_000)["current_state"]

        self.assertLessEqual(len(json.dumps(section, ensure_ascii=False)), 500)

    def test_a_withheld_sheet_is_reported_as_omitted_not_as_empty(self) -> None:
        section = self.context(max_chars=1_200)["current_state"]

        self.assertEqual(section["items"], [])
        self.assertTrue(section["omitted"])
        self.assertEqual(section["reason"], "budget_exhausted")

    def test_an_optional_plan_covers_the_claims_the_sheet_disclosed(self) -> None:
        request = self.request("event_unrelated", prompt=None)
        with v4.open_store(self.store_path, plan_hmac_key=PLAN_KEY) as store:
            with mock.patch.object(v4, "utc_now", return_value="2026-01-19T00:00:00Z"):
                preview = capture.execute_capture(store, request)
            versions = []
            for at in ("2026-01-19T00:00:00Z", LATER):
                result = self.run_cli(
                    "context",
                    "--subscription-id",
                    SCOPE,
                    "--max-items",
                    "1",
                    "--plan",
                    "--fingerprint",
                    "synthetic-sheet-read",
                    "--mode",
                    "operator_full",
                    now=at,
                )
                plan = v4.verify_plan_token(result["plan_token"], PLAN_KEY)
                covered = {item["record_id"] for item in plan["read_set"]}
                disclosed = {item["record_id"] for item in result["records"]}
                for key in ("current_state", "preferences", "overdue"):
                    disclosed.update(item["id"] for item in result[key]["items"])
                self.assertEqual(disclosed, covered)
                versions.extend(
                    item["value"]
                    for item in result["current_state"]["items"]
                    if item["key"] == "current_version"
                )
            self.assertEqual(versions, ["Version one", "Version two"])
            with mock.patch.object(v4, "utc_now", return_value=LATER):
                applied = capture.execute_capture(
                    store,
                    dataclasses.replace(
                        request,
                        dry_run=False,
                        expected_fingerprint=str(preview["fingerprint"]),
                        plan_token=str(preview["plan_token"]),
                    ),
                )
            self.assertIn("event_unrelated", applied["changed_ids"])

    def test_review_safe_context_redacts_a_path_inside_a_claim_value(self) -> None:
        packet: Packet = self.packet(observed_at=LATER)
        packet["claims"] = [self.claim("location", 'Stored at "/Users/example/private/plan"')]
        self.save(packet)

        section = self.context()["current_state"]

        self.assertNotIn("/Users/example/private/plan", json.dumps(section))
