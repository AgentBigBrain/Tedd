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
from tedd_knowledge_graph import v4_claim_dates
from tedd_knowledge_graph.v4_claim_dates import claim_period

from tests.knowledge_graph.outcome_support import (
    INFERENCE,
    LATER,
    SCOPE,
    VALIDATED,
    OutcomeFixture,
    Packet,
)
from tests.support.graph_cases import PLAN_KEY

MUCH_LATER = "2026-02-01T09:30:00Z"
LATEST = "2026-02-05T09:30:00Z"
PREFERENCE = "Prefer: short lists. When: writing updates. Because: they scan quickly."


class ClaimPeriodTests(unittest.TestCase):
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


class CurrentStateTests(CurrentStateFixture):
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
