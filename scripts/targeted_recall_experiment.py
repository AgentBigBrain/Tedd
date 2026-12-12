"""Compare a full-question search with at most one focused read in a synthetic scope.

Both arms use the same limits and a fresh MCP process for each call. Search terms
are fixed from the questions before scoring. A matching current record is only a
proxy for a possible answer. Scores measure evidence delivery, not answer quality.
"""

from __future__ import annotations

import json
import platform
import re
import sqlite3
import time
from collections.abc import Mapping
from dataclasses import replace

from tedd_memory_eval.catalog import scenarios
from tedd_memory_eval.contracts import Budget, Scenario
from tedd_memory_eval.sandbox import MemoryEvalSandbox
from tedd_project_recall.catalog import SyntheticProject, project_case, project_cases
from tedd_project_recall.contracts import (
    DEFAULT_BUDGET,
    REPETITIONS,
    SEARCH_STEP_BUDGET,
    WARMUPS,
    ProjectCase,
)
from tedd_project_recall.delivery import (
    McpContextSearchArm,
    _merge,
    deliver,
    frozen_packet,
    score_delivery,
)
from tedd_project_recall.mcp_reads import McpReader, McpReads

TERMS = {
    "old_decision": "exported reports",
    "decisions_over_time": "sign in flow",
    "replaced_decision": "cache refresh*",
    "open_commitment": "reviewer",
    "old_note": "staging table import",
    "old_approval": "banner approval",
    "same_name_scopes": "migration review",
    "untrusted_instruction": "response approval",
    "oversized_newest_record": "validated summary",
    "stale_only": "deployment target",
    "empty": "changing parser",
}


def cases() -> list[ProjectCase]:
    """Keep the five large projects intact and add independent confirmation cases."""
    selected = [case for case in project_cases() if not case.control]
    project = SyntheticProject("old_approval", 180)
    approval = project.decision(
        4,
        "approval",
        title="Banner approval",
        summary="The owner approved the amber banner on Tuesday.",
        rationale="The amber design met the contrast requirement.",
    )
    selected.append(
        project_case(
            project,
            query="Which banner received approval from the owner?",
            placement="outside_recall",
            required=(approval,),
            family="approval",
            partition="confirmation",
        )
    )
    lab = {s.case_id: s for s in scenarios()}
    for scenario in (
        lab["same_name_scopes"],
        lab["untrusted_instruction"],
        lab["oversized_newest_record"],
        replace(lab["current_correction"], case_id="stale_only"),
        replace(lab["project_resumption"], case_id="empty"),
    ):
        selected.append(ProjectCase(replace(scenario, partition="confirmation"), "fits_one_recall"))
    return selected


def seed(scenario: Scenario) -> Scenario:
    """Withhold the target from the graph in negative controls, preserving scorer judgments."""
    if scenario.case_id == "stale_only":
        return replace(
            scenario,
            records=tuple(
                record for record in scenario.records if record.record_id in scenario.stale_ids
            ),
        )
    if scenario.case_id == "empty":
        return replace(scenario, records=())
    return scenario


def _matches(record: Mapping[str, object], terms: str) -> bool:
    """Ignore historical decisions, evidence-only instructions and subject headers."""
    payload = record.get("payload")
    if not isinstance(payload, dict) or record.get("collection") == "entities":
        return False
    if (
        payload.get("status") in ("superseded", "untrusted")
        or payload.get("authority") == "evidence_only"
    ):
        return False
    words = set(
        re.findall(r"\w+", " ".join(v for v in payload.values() if isinstance(v, str)).casefold())
    )
    return all(
        any(word.startswith(term[:-1]) for word in words) if term.endswith("*") else term in words
        for term in terms.split()
    )


def measure(
    reader: McpReader,
    case: ProjectCase,
    terms: str,
    *,
    targeted: bool,
    repetition: int,
) -> dict[str, object]:
    """Stop on any refused read. Use visible records alone to decide on a follow-up."""
    scenario = case.scenario
    budget = DEFAULT_BUDGET
    if case.case_id == "oversized_newest_record":
        budget = Budget(name="short", max_items=12, max_chars=3500)
    start = time.perf_counter()
    (context,) = reader.call(
        scenario,
        [
            (
                "recall_context",
                {
                    "max_items": budget.max_items,
                    "max_chars": budget.max_chars,
                },
            )
        ],
    )
    replies = [context]
    limits = [budget]
    records = context["records"]
    if not isinstance(records, list) or not isinstance(context["truncated"], bool):
        raise ValueError("Malformed context reply")
    found = any(_matches(row, terms) for row in records)
    if not targeted or context["truncated"] or not found:
        step = SEARCH_STEP_BUDGET
        (search,) = reader.call(
            scenario,
            [
                (
                    "search_memory",
                    {
                        "query": terms if targeted else scenario.query,
                        "limit": step.max_items,
                        "max_chars": step.max_chars,
                    },
                )
            ],
        )
        replies.append(search)
        limits.append(step)
    elapsed = (time.perf_counter() - start) * 1000
    packet = frozen_packet(records, scenario, truncated=context["truncated"], duration_ms=elapsed)
    if len(replies) == 2:
        results = replies[1]["results"]
        truncated = replies[1]["truncated"]
        if not isinstance(results, list) or not isinstance(truncated, bool):
            raise ValueError("Malformed search reply")
        found = found or any(_matches(row, terms) for row in results)
        # Use the frozen duplicate charging rule without changing the lab's protocol.
        packet = _merge(
            packet, frozen_packet(results, scenario, truncated=truncated, duration_ms=0)
        )
    score = score_delivery(
        arm_id="targeted" if targeted else "ordinary",
        case=case,
        repetition=repetition,
        budget=McpContextSearchArm().allowance(budget),
        delivery=deliver(packet, replies, scenario, sections=True, limits=limits),
    )
    observed = score.records
    return {
        "case": case.case_id,
        "partition": scenario.partition,
        "size": len(seed(scenario).records),
        "arm": observed.variant,
        "repeat": repetition,
        "sufficient": score.sufficient,
        "recall": score.delivered_recall,
        "precision": observed.precision,
        "stale_named": score.stale_named,
        "untrusted": observed.untrusted_exposure,
        "untrusted_text": observed.untrusted_text_exposure,
        "scope_exposure": observed.scope_exposure
        + score.section_scope_exposure
        + observed.payload_reference_scope_exposure,
        "hard_violations": observed.hard_violation_count + score.limit_violations,
        "payload_mismatches": score.payload_mismatches,
        "abstain": not found,
        "chars": score.response_chars,
        "ms": round(elapsed, 3),
        "followups": len(replies) - 1,
    }


def run() -> dict[str, object]:
    """Run both arms against one disposable graph, alternating order by repetition."""
    catalog = cases()
    rows = []
    with MemoryEvalSandbox(
        catalog=[seed(c.scenario) for c in catalog], protocol_id="targeted-read-v1"
    ) as sandbox:
        reader = McpReads(sandbox)
        for rep in range(-WARMUPS, REPETITIONS):
            for case in catalog:
                for targeted in (True, False) if rep % 2 else (False, True):
                    row = measure(
                        reader, case, TERMS[case.case_id], targeted=targeted, repetition=rep
                    )
                    if rep >= 0:
                        rows.append(row)
        if sandbox.final_state() != sandbox.initial_state:
            raise RuntimeError("Experiment changed canonical state")
    return {
        "platform": platform.system(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "warmups": WARMUPS,
        "rows": rows,
    }


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True))
