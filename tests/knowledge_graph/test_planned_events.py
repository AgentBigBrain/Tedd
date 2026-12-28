"""A plan records what someone said. Only new evidence establishes the outcome."""

from __future__ import annotations

import json
import subprocess
import sys
from unittest.mock import patch

import knowledge_graph as graph
import knowledge_graph_v4 as v4
import knowledge_graph_v4_integration as integration
from platform_support import set_private_path_mode

from tests.knowledge_graph.outcome_support import INFERENCE, SCOPE, USER, OutcomeFixture, Packet
from tests.knowledge_graph.test_cross_release_graph import RC19, release_scripts, signed_files

SAID = "2098-12-05T08:00:00+00:00"
START = "2099-01-01T00:00:00+00:00"
LATER = "2099-01-02T12:00:00+00:00"
MOVED = "2099-01-03T14:30:00+00:00"
REPORTED = "2099-01-04T16:00:00+00:00"


class ScheduledEventTests(OutcomeFixture):
    def setUp(self) -> None:
        super().setUp()
        self.save(
            {
                **self.packet(),
                "entities": [
                    {
                        "type": "person",
                        "namespace": "entity_project",
                        "id": "entity_maya",
                        "name": "Maya",
                    }
                ],
            }
        )
        self.subscribe("entity_maya")
        self.move: Packet = {
            "id": "event_move",
            "kind": "intention",
            "status": "planned",
            "entity_refs": ["entity_maya"],
            "occurred_at": SAID,
            "title": "Maya plans to move to Denver",
            "summary": "January 1, 2099",
        }
        self.trip = {
            **self.move,
            "id": "event_trip",
            "title": "Maya plans to visit Boise",
            "summary": "sometime in February",
        }

    def report(self, at: str, *events: Packet, claims: tuple[Packet, ...] = ()) -> Packet:
        return {
            **self.packet(observed_at=at, tier=USER),
            "events": list(events),
            "claims": [{**claim, "subject_refs": ["entity_maya"]} for claim in claims],
        }

    def facts(self, at: str) -> dict[str, str]:
        sheet = self.read("current_state", SCOPE, now=at)
        return {item["key"]: item["value"] for item in sheet["items"]}

    def owner_note(self, at: str) -> str:
        vault = self.root / "vault"
        vault.mkdir(exist_ok=True, mode=0o700)
        set_private_path_mode(vault, 0o700)
        key = "8" * 64
        with (
            patch.object(v4, "utc_now", return_value=at),
            patch.object(graph, "utc_now", return_value=at),
        ):
            integration.project_v4(
                self.store_path,
                vault=vault,
                root_name="Notes",
                mode="review_safe",
                manifest_key=key,
                root_id="scheduled-events",
                timeout_seconds=5,
            )
        root = vault / "Notes"
        manifest = json.loads((root / ".codex-projection-manifest.json").read_bytes())
        pages = dict(signed_files(graph, root, manifest, key))
        note = next(
            content.decode()
            for path, content in pages.items()
            if path.startswith("10 Entities/") and b'kg_id: "entity_maya"' in content
        )
        self.assertIn("## Awaiting confirmation", note)
        return note

    def pending(self, at: str) -> str:
        note = self.owner_note(at)
        return note.split("## Awaiting confirmation", 1)[1].split("## ", 1)[0]

    def test_scheduled_move_needs_confirmation(self) -> None:
        initial = self.report(
            SAID,
            self.move,
            self.trip,
            claims=(
                self.claim("city", "Austin", family="personal", valid_from=SAID),
                self.claim("lease", "Denver lease", valid_from=START),
            ),
        )
        self.assertEqual(self.save(initial, ceiling=USER)["status"], "captured")
        self.assertEqual(self.preview(initial, ceiling=USER)["status"], "duplicate")
        self.assertEqual(self.facts(SAID), {"city": "Austin"})
        self.assertIn("January 1, 2099", self.pending(SAID))
        expected = {"city": "Austin", "lease": "Denver lease"}
        self.assertEqual(self.facts(START), expected)
        self.assertIn("Maya plans to move to Denver", self.pending(START))
        self.save(self.report(LATER, self.move), ceiling=USER)
        self.assertEqual(self.facts(LATER), expected)
        plan = self.payload("event_move")
        self.assertEqual(
            (plan["status"], plan["occurred_at"], plan["summary"]),
            ("planned", SAID.replace("+00:00", "Z"), "January 1, 2099"),
        )
        self.assertEqual(len(plan["evidence_refs"]), 2)
        self.assertEqual(plan["last_observed_at"], LATER.replace("+00:00", "Z"))
        notes = self.pending(LATER)
        self.assertIn("Maya plans to move to Denver", notes)
        self.assertIn("January 1, 2099", notes)
        self.assertIn("sometime in February", notes)
        self.check_previous_reader()
        trip = self.payload("event_trip")
        confirmation = "Maya confirmed her December 5 plan to move to Denver."
        done = self.report(
            REPORTED,
            {**self.move, "status": "confirmed"},
            {
                "id": "event_actual_move",
                "kind": "move",
                "title": "Maya moved to Denver",
                "summary": confirmation,
                "entity_refs": ["entity_maya"],
                "occurred_at": MOVED,
                "status": "completed",
            },
            claims=(
                self.claim(
                    "city", "Denver", family="personal", valid_from=MOVED, conflict_policy="replace"
                ),
            ),
        )
        self.save(done, ceiling=USER)
        self.assertEqual(self.facts(LATER), expected)
        self.assertEqual(self.facts(MOVED)["city"], "Denver")
        confirmed = self.payload("event_move")
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(confirmed["summary"], "January 1, 2099")
        actual = self.payload("event_actual_move")
        self.assertEqual(actual["summary"], confirmation)
        self.assertEqual(actual["occurred_at"], MOVED.replace("+00:00", "Z"))
        self.assertEqual(actual["last_observed_at"], REPORTED.replace("+00:00", "Z"))
        self.assertEqual(
            confirmed["evidence_refs"], plan["evidence_refs"] + actual["evidence_refs"]
        )
        self.assertEqual(self.payload("event_trip"), trip)
        remaining = self.pending(REPORTED)
        self.assertNotIn("Denver", remaining)
        self.assertIn("Boise", remaining)
        self.assertTrue(self.read("validate", full=True)["valid"])

    def check_previous_reader(self) -> None:
        scripts = release_scripts(*RC19, self.root / "prior")
        reader = """import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import knowledge_graph_v4 as v4
assert Path(v4.__file__).resolve().parent == Path(sys.argv[1]).resolve()
with v4.open_store(Path(sys.argv[2]), readonly=True) as store:
    assert store.validate(full=True)['valid']
    print(json.dumps(store.context_pack(sys.argv[3])['records']))
"""
        records = json.loads(
            subprocess.check_output(
                [sys.executable, "-IB", "-c", reader, str(scripts), str(self.store_path), SCOPE],
                cwd=self.root,
                timeout=30,
            )
        )
        events = {r["record_id"]: r["payload"] for r in records if r["collection"] == "events"}
        self.assertEqual(set(events), {"event_move", "event_trip"})
        self.assertEqual(events["event_move"]["kind"], "intention")
        self.assertEqual(events["event_move"]["status"], "planned")
        self.assertEqual(events["event_move"]["summary"], "January 1, 2099")
        self.assertFalse(any(r["collection"] == "open_loops" for r in records))

    def test_weaker_observation_cannot_confirm_the_move_or_change_its_date(self) -> None:
        self.save(self.report(SAID, self.move), ceiling=USER)
        guess = {**self.move, "status": "confirmed", "summary": "March 2099"}
        self.save(
            {**self.packet(observed_at=LATER, tier=INFERENCE), "events": [guess]},
            ceiling=INFERENCE,
        )
        plan = self.payload("event_move")
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(len(plan["evidence_refs"]), 2)
        note = self.pending(LATER)
        self.assertIn("January 1, 2099", note)
        self.assertIn("last observation 2099-01-02", note)
        self.assertNotIn("March 2099", note)

    def test_reviewed_edits_change_only_the_selected_unconfirmed_move(self) -> None:
        self.move["summary"] = "January 1, 2099 if the lease is approved"
        self.save(self.report(SAID, self.move, self.trip), ceiling=USER)
        edit: Packet = {
            "subscription_id": SCOPE,
            "target_id": "event_move",
            "expected_revision": 1,
            "action": "reschedule",
            "new_start": "2099-02-01T00:00:00Z",
        }
        with patch.object(graph, "utc_now", return_value="2098-12-20T00:00:00Z"):
            source = self.packet(observed_at="2098-12-12T00:00:00Z", tier=USER)
            with self.assertRaises(ValueError):
                self.preview({**source, "schedule_change": edit}, ceiling=USER)
            source["source"]["excerpt"] = "2099-02-01T00:00:00Z if the lease is approved"
            self.save(
                {**source, "schedule_change": edit},
                ceiling=USER,
            )
        self.assertIn("if the lease is approved", self.pending(LATER))
        self.assertEqual(self.payload("event_move")["summary"], source["source"]["excerpt"])
        self.assertEqual(self.facts(LATER), {})
        edit.update(action="cancel", expected_revision=2)
        del edit["new_start"]
        with patch.object(graph, "utc_now", return_value=LATER):
            self.save(
                {**self.packet(observed_at=LATER, tier=USER), "schedule_change": edit}, ceiling=USER
            )
        after = self.pending(MOVED)
        self.assertNotIn("Denver", after)
        self.assertIn("Boise", after)
        self.assertEqual(self.facts(MOVED), {})
        edit.update(action="undo", expected_revision=3)
        with patch.object(graph, "utc_now", return_value=REPORTED):
            self.save(
                {**self.packet(observed_at=REPORTED, tier=USER), "schedule_change": edit},
                ceiling=USER,
            )
        restored = self.payload("event_move")
        self.assertEqual(restored["status"], "planned")
        self.assertEqual(restored["summary"], source["source"]["excerpt"])
        self.assertEqual(restored["occurred_at"], SAID.replace("+00:00", "Z"))
        self.assertEqual(self.facts(REPORTED), {})

    def test_only_a_pending_plan_asks_for_confirmation(self) -> None:
        guess = {**self.trip, "id": "event_guess", "title": "Possible trip to Oslo"}
        self.save(
            {**self.packet(observed_at=SAID, tier=INFERENCE), "events": [guess]}, ceiling=INFERENCE
        )
        private = {**self.trip, "id": "event_private", "title": "Private trip", "sensitive": True}
        self.save(self.report(SAID, self.move, self.trip, private), ceiling=USER)
        self.save(
            self.report(
                LATER, {**self.move, "status": "canceled"}, {**self.trip, "summary": "March 2099"}
            ),
            ceiling=USER,
        )
        note = self.owner_note(LATER)
        timeline = note.split("## Timeline", 1)[1].split("\n## ", 1)[0]
        canceled = next(row for row in timeline.splitlines() if "Denver" in row)
        self.assertIn("current status canceled", canceled)
        self.assertIn("last observation January 2, 2099", canceled)
        notes = note.split("## Awaiting confirmation", 1)[1].split("\n## ", 1)[0]
        self.assertIn("March 2099", notes)
        self.assertIn("2098-12-05", notes)
        self.assertIn("2099-01-02", notes)
        self.assertNotIn("February", notes)
        self.assertNotIn("Oslo", notes)
        self.assertNotIn("Denver", notes)
        self.assertNotIn("Private trip", notes)
        self.assertEqual(self.payload("event_move")["status"], "canceled")
        self.assertEqual(self.facts(LATER), {})
