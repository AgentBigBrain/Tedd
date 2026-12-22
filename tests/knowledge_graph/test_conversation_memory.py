"""Natural topics can have evidence without creating obligations or procedures."""

from __future__ import annotations

from tests.knowledge_graph.outcome_support import (
    EARLY,
    INFERENCE,
    LATER,
    NOW,
    SCOPE,
    USER,
    OutcomeFixture,
)


class ConversationTests(OutcomeFixture):
    def test_return_to_a_topic_without_turning_a_possibility_into_work(self):
        self.subscribe()
        event = {
            "id": "event_interview",
            "title": "Interview visit",
            "summary": "Mika completed a first interview. The result is unknown.",
            "entity_refs": ["entity_project"],
            "kind": "experience",
            "occurred_at": EARLY,
        }
        notes = {
            "goal": "Mika wants a shorter commute.",
            "thread": "May ask how Mika's interview went.",
        }
        saved = self.save(
            {
                **self.packet(tier=USER),
                "events": [event],
                "observations": [
                    self.note(key, text, family="interview") for key, text in notes.items()
                ],
            },
            ceiling=USER,
        )
        maybe = self.packet(tier=INFERENCE, observed_at=LATER)
        maybe["open_loops"] = [self.loop(f"loop_maybe_{n}", checkpoint_at=EARLY) for n in range(6)]
        self.save(maybe, ceiling=INFERENCE)
        self.save(
            {
                **self.packet(tier=USER, observed_at=NOW),
                "open_loops": [
                    self.loop(
                        "loop_promised", title="Return the visitor badge", checkpoint_at=LATER
                    )
                ],
            },
            ceiling=USER,
        )

        context = self.context()
        work = context["waiting"]["commitments"]
        self.assertEqual((1, 1), (work["unfinished"], work["overdue"]))
        self.assertEqual(["loop_promised"], [r["id"] for r in context["overdue"]["items"]])
        candidates = self.read("review_queue", SCOPE)["commitments"]["items"]
        self.assertEqual(6, sum(row["status"] == "candidate" for row in candidates))

        search = self.read("search_subscription", SCOPE, "interview")
        self.assertEqual(SCOPE, search["subscription_id"])
        self.assertFalse(search["truncated"])
        rows = search["results"]
        observations = [r["payload"] for r in rows if r["collection"] == "observations"]
        self.assertCountEqual(notes.items(), [(n["key"], n["value"]) for n in observations])
        ids = [row["record_id"] for row in rows]
        self.assertCountEqual([event["id"], *self.note_ids(saved)], ids)
        self.assertEqual(3, len(set(ids)))

        for row in rows:
            item = row["payload"]
            with self.subTest(record=row["record_id"]):
                self.assertTrue(row["payload_available"])
                self.assertEqual(1, row["revision"])
                self.assertEqual(row["record_id"], item["id"])
                self.assertEqual(["entity_project"], item["entity_refs"])
                self.assertEqual(USER, item["source_tier"])
                if row["record_id"] == event["id"]:
                    self.assertEqual("events", row["collection"])
                    self.assertEqual("recorded", item["status"])
                    self.assertEqual(event, {key: item[key] for key in event})
                else:
                    self.assertEqual("observations", row["collection"])
                    self.assertEqual("active", item["lifecycle"])
                    self.assertEqual("interview", item["family"])
                    self.assertEqual(EARLY, item["observed_at"])
        self.assertFalse(context["preferences"]["items"])
        self.assertTrue(self.read("validate", full=True)["valid"])
