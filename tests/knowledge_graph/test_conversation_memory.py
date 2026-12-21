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
        self.save(
            {
                **self.packet(tier=USER),
                "events": [event],
                "observations": [
                    self.note("goal", "Mika wants a shorter commute.", family="interview"),
                    self.note("thread", "May ask how Mika's interview went.", family="interview"),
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
        events = self.read("search_subscription", SCOPE, "interview")["results"]
        self.assertEqual({"events", "observations"}, {r["collection"] for r in events})
        self.assertFalse(context["preferences"]["items"])
        self.assertTrue(self.read("validate", full=True)["valid"])
