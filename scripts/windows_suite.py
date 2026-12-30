"""Run or reconcile the two Windows 3.10 jobs inside verify_release's disposable home.

Both workers and the audit discover the same suite. Only status letters and a
digest cross jobs. The digest binds each observed outcome to its ordered ID,
the complete inventory, the worker, the checked-out revision and the run.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import unittest
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence

PARTS = ("first", "second")

# Rounded seconds for modules taking at least 1% of a 45-minute job in an
# ordinary Windows 3.10 run on 01c230e. These estimates affect scheduling only.
MODULE_SECONDS = {
    "tests.knowledge_graph.test_cross_release_graph": 50,
    "tests.knowledge_graph.test_current_state": 30,
    "tests.knowledge_graph.test_fact_edits": 45,
    "tests.knowledge_graph.test_knowledge_graph_source_evidence": 215,
    "tests.knowledge_graph.test_knowledge_graph_v4_integration": 74,
    "tests.knowledge_graph.test_memory_workflows": 67,
    "tests.knowledge_graph.test_memorybench_knowledge_graph": 64,
    "tests.knowledge_graph.test_schedule_edits": 43,
    "tests.knowledge_graph.test_source_archive": 187,
    "tests.knowledge_graph.test_source_capture": 31,
    "tests.knowledge_graph.test_source_cli": 155,
    "tests.knowledge_graph.test_source_host": 138,
    "tests.knowledge_graph.test_source_intake": 311,
    "tests.tooling.test_claude_source_lookup": 34,
    "tests.tooling.test_tedd_handoff_hook": 39,
}


def _cases(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _cases(item)
        else:
            yield item


def discover() -> list[unittest.TestCase]:
    """Use the ordinary release discovery settings and reject import failures."""
    loader = unittest.defaultTestLoader
    suite = loader.discover("tests", pattern="test_*.py", top_level_dir=".")
    if loader.errors:
        raise RuntimeError("\n".join(map(str, loader.errors)))
    cases = list(_cases(suite))
    if len(cases) != suite.countTestCases():
        raise ValueError("Incomplete Windows test discovery")
    return cases


def partition(cases: Sequence[unittest.TestCase]) -> dict[str, list[unittest.TestCase]]:
    """Balance whole modules, retaining the original discovery order within each part."""
    counts = Counter(type(case).__module__ for case in cases)
    # Use hundredths of a second for stable ties. Other modules averaged 0.23 s/test.
    costs = {
        name: MODULE_SECONDS[name] * 100 if name in MODULE_SECONDS else count * 23
        for name, count in counts.items()
    }
    loads = dict.fromkeys(PARTS, 0)
    owners = {}
    for module in sorted(counts, key=lambda name: (-costs[name], name)):
        part = min(PARTS, key=loads.__getitem__)
        owners[module] = part
        loads[part] += costs[module]
    groups: dict[str, list[unittest.TestCase]] = {part: [] for part in PARTS}
    for case in cases:
        groups[owners[type(case).__module__]].append(case)
    return groups


class Observed(unittest.TextTestResult):
    """Record terminal callbacks, including real skip outcomes, in execution order."""

    def startTestRun(self) -> None:
        super().startTestRun()
        self.rows: list[tuple[str, str]] = []

    def addSuccess(self, test: unittest.TestCase) -> None:
        super().addSuccess(test)
        self.rows.append((test.id(), "P"))

    def addSkip(self, test: unittest.TestCase, reason: str) -> None:
        super().addSkip(test, reason)
        self.rows.append((test.id(), "S" if reason.strip() else "?"))


class WindowsRunner(unittest.TextTestRunner):
    """Keep standard unittest reporting and collect outcomes from the same run."""

    def _makeResult(self) -> Observed:
        return Observed(self.stream, self.descriptions, self.verbosity)


def inventory(cases: Sequence[unittest.TestCase], env: Mapping[str, str]) -> str:
    """Bind both parts to this exact run and unique, nonempty test inventory."""
    run = [env[key] for key in ("GITHUB_SHA", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")]
    ids = [case.id() for case in cases]
    if not all(run) or not ids or len(ids) != len(set(ids)):
        raise ValueError("Missing run identity or invalid Windows test inventory")
    return hashlib.sha256(json.dumps([run, ids]).encode()).hexdigest()


def _receipt(token: str, part: str, rows: list[tuple[str, str]]) -> str:
    data = json.dumps([token, part, rows]).encode()
    return hashlib.sha256(data).hexdigest() + "." + "".join(code for _, code in rows)


def run_part(token: str, part: str, cases: list[unittest.TestCase]) -> str:
    """Publish outcomes only after a successful, exact run of the selected IDs."""
    expected = [case.id() for case in cases]
    if not expected or len(expected) != len(set(expected)):
        raise ValueError("Expected a nonempty set of unique test IDs")
    runner = WindowsRunner(verbosity=2)
    result = runner.run(unittest.TestSuite(cases))
    if (
        not isinstance(result, Observed)
        or not result.wasSuccessful()
        or result.testsRun != len(expected)
        or [name for name, _ in result.rows] != expected
        or any(code not in ("P", "S") for _, code in result.rows)
    ):
        raise RuntimeError(f"Failed or incomplete Windows test group: {part}")
    return _receipt(token, part, result.rows)


def audit(cases: list[unittest.TestCase], env: Mapping[str, str]) -> None:
    """Reconstruct the two ordered result lists and reject missing or altered evidence."""
    token = inventory(cases, env)
    groups = partition(cases)
    assigned = Counter(case.id() for part in PARTS for case in groups[part])
    if assigned != Counter(case.id() for case in cases):
        raise ValueError("Missing or duplicate Windows tests across parts")
    for part in PARTS:
        key = part.upper()
        receipt = env.get(f"{key}_RECEIPT", "")
        codes = receipt.partition(".")[2]
        names = [case.id() for case in groups[part]]
        if (
            env.get(f"{key}_STATUS") != "success"
            or not names
            or len(codes) != len(names)
            or set(codes) - {"P", "S"}
            or receipt != _receipt(token, part, list(zip(names, codes, strict=True)))
        ):
            raise ValueError(f"Missing or invalid Windows test evidence: {part}")
        for name, code in zip(names, codes, strict=True):
            print(part, "pass" if code == "P" else "skip", name)
        print(f"{part} verified {len(names)} tests including {codes.count('S')} skips")


def main(part: str) -> None:
    """Use only the runner's output file to pass one compact result between jobs."""
    output = os.environ.pop("GITHUB_OUTPUT")
    cases = discover()
    if part == "audit":
        audit(cases, os.environ)
        return
    token = inventory(cases, os.environ)
    receipt = run_part(token, part, partition(cases)[part])
    with open(output, "a", encoding="utf-8") as stream:
        print(f"receipt={receipt}", file=stream)


if __name__ == "__main__":
    main(sys.argv[1])
