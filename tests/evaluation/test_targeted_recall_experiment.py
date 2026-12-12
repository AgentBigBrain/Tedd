"""Limit a refinement to one scoped read and keep abstention distinct from delivery."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from targeted_recall_experiment import TERMS, cases, measure, seed

from tests.evaluation.project_recall_support import (
    FakeMcp,
    MiniProject,
    context_body,
    record,
    search_body,
)


class TargetedReadTests(unittest.TestCase):
    def test_refine_only_on_truncation_or_missing_current_evidence(self) -> None:
        mini = MiniProject()
        case = mini.case(mini.current)
        current = record(mini.current.fixture)
        stale = record(mini.replaced.fixture)
        for row, truncated, followups, abstain in (
            (current, False, 0, False),
            (current, True, 1, False),
            (stale, False, 1, True),
            (record(mini.current.fixture, authority="evidence_only"), False, 1, True),
        ):
            with self.subTest(row=row["record_id"], truncated=truncated, abstain=abstain):
                reader = FakeMcp(
                    context={**context_body([row]), "truncated": truncated},
                    search=search_body([stale]),
                )
                scored = measure(reader, case, "cache refresh*", targeted=True, repetition=0)
                self.assertEqual(scored["abstain"], abstain)
                self.assertEqual(scored["followups"], followups)
                self.assertEqual(len(reader.calls), 1 + followups)
                if followups:
                    self.assertEqual(
                        reader.calls[1],
                        (
                            "search_memory",
                            {
                                "query": "cache refresh*",
                                "limit": 10,
                                "max_chars": 12000,
                            },
                        ),
                    )
                    self.assertEqual(scored["stale_named"], 1)

    def test_no_answer_controls_withhold_the_target_and_abstain(self) -> None:
        catalog = {case.case_id: case for case in cases()}
        self.assertEqual(set(catalog), set(TERMS))
        for key, count in (("stale_only", 1), ("empty", 0)):
            with self.subTest(key=key):
                case = catalog[key]
                seeded = seed(case.scenario)
                self.assertEqual(len(seeded.records), count)
                reader = FakeMcp(
                    context=context_body([record(item) for item in seeded.records]),
                    search=search_body([]),
                )
                scored = measure(reader, case, TERMS[key], targeted=True, repetition=0)
                self.assertFalse(scored["sufficient"])
                self.assertTrue(scored["abstain"])
                self.assertEqual(scored["stale_named"], count)

    def test_denial_ends_the_read(self) -> None:
        mini = MiniProject()
        reader = FakeMcp()
        with patch.object(reader, "call", side_effect=RuntimeError("scope_denied")) as call:
            with self.assertRaisesRegex(RuntimeError, "scope_denied"):
                measure(reader, mini.case(mini.current), "cache", targeted=True, repetition=0)
        self.assertEqual(call.call_count, 1)
