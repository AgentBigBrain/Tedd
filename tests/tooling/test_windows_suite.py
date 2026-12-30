"""Exercise Windows CI evidence with real unittest callbacks and synthetic modules."""

from __future__ import annotations

import importlib.util
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import verify_release
import windows_suite as suite

from tests.support.paths import REPOSITORY_ROOT

RUN = {"GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1"}


def sample(module: str, method: str = "test_ok") -> unittest.TestCase:
    class Example(unittest.TestCase):
        def test_ok(self) -> None:
            pass

        def test_skip(self) -> None:
            self.skipTest("synthetic skip")

        def test_fail(self) -> None:
            self.fail("synthetic failure")

        def test_error(self) -> None:
            raise RuntimeError("synthetic error")

    Example.__module__ = module
    return Example(method)


class WindowsSuiteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cases = [sample("alpha"), sample("alpha", "test_skip"), sample("beta")]
        self.env = dict(RUN, FIRST_STATUS="success", SECOND_STATUS="success")
        self.token = suite.inventory(self.cases, RUN)
        self.groups = suite.partition(self.cases)

    def receipts(self) -> dict[str, str]:
        env = self.env.copy()
        with redirect_stderr(io.StringIO()):
            for part, cases in self.groups.items():
                env[f"{part.upper()}_RECEIPT"] = suite.run_part(self.token, part, cases)
        return env

    def test_whole_modules_keep_discovery_order_and_report_the_observed_skip(self) -> None:
        self.assertEqual(self.groups, {"first": self.cases[:2], "second": self.cases[2:]})
        output = io.StringIO()
        with redirect_stdout(output):
            suite.audit(self.cases, self.receipts())
        for test, status in zip(self.cases, ("pass", "skip", "pass"), strict=True):
            self.assertEqual(output.getvalue().count(f" {status} {test.id()}\n"), 1)

    def test_new_modules_are_picked_up_without_a_manifest(self) -> None:
        cases = self.cases + [sample("another"), sample("new")]
        forward = suite.partition(cases)
        backward = suite.partition(list(reversed(cases)))
        for part in suite.PARTS:
            self.assertEqual(forward[part], backward[part][::-1])
        self.assertCountEqual(forward["first"] + forward["second"], cases)

    def test_one_expensive_case_outweighs_two_larger_modules(self) -> None:
        heavy = sample("heavy")
        others = [*self.cases, sample("beta", "test_skip")]
        with mock.patch.dict(suite.MODULE_SECONDS, heavy=50):
            groups = suite.partition([*others, heavy])
        self.assertEqual(groups, {"first": [heavy], "second": others})

    def test_duplicate_or_empty_inventory_is_refused(self) -> None:
        for cases in ([], self.cases * 2):
            with self.subTest(size=len(cases)), self.assertRaises(ValueError):
                suite.inventory(cases, RUN)

    def test_errors_failures_and_silently_omitted_cases_cannot_publish(self) -> None:
        omitted = sample("never")
        with mock.patch.object(omitted, "run", return_value=None), redirect_stderr(io.StringIO()):
            for case in (sample("bad", "test_fail"), sample("bad", "test_error"), omitted):
                with self.subTest(case=case.id()), self.assertRaises(RuntimeError):
                    suite.run_part(self.token, "first", [sample("alpha"), case])

    def test_duplicate_execution_cannot_replace_another_success(self) -> None:
        missing = sample("missing")
        other = sample("unexpected")
        with (
            mock.patch.object(missing, "run", side_effect=other.run),
            redirect_stderr(io.StringIO()),
            self.assertRaises(RuntimeError),
        ):
            suite.run_part(self.token, "first", [other, missing])

    def test_each_dependency_must_have_completed_successfully(self) -> None:
        env = self.receipts()
        for part in ("FIRST", "SECOND"):
            for status in ("skipped", "cancelled", "failure", ""):
                with (
                    self.subTest(part=part, status=status),
                    redirect_stdout(io.StringIO()),
                    self.assertRaises(ValueError),
                ):
                    suite.audit(self.cases, {**env, f"{part}_STATUS": status})

    def test_missing_damaged_extra_or_swapped_results_are_refused(self) -> None:
        env = self.receipts()
        first = env["FIRST_RECEIPT"]
        for bad in ("", first[:-1], first + "P", first[:-1] + "P", first[:-1] + "F", first + "\n"):
            with self.subTest(bad=bad[-4:]), self.assertRaises(ValueError):
                suite.audit(self.cases, dict(env, FIRST_RECEIPT=bad))
        with redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
            suite.audit(self.cases, dict(env, SECOND_RECEIPT=first))

    def test_stale_results_cannot_follow_a_different_inventory_commit_or_attempt(self) -> None:
        env = self.receipts()
        for variable in RUN:
            with self.subTest(variable=variable), self.assertRaises(ValueError):
                suite.audit(self.cases, {**env, variable: "2" * len(RUN[variable])})
        with self.assertRaises(ValueError):
            suite.audit([*self.cases[:2], sample("other")], env)

    def test_common_partition_error_cannot_hide_a_gap_or_overlap(self) -> None:
        for bad in ([self.cases[1]], [self.cases[0], self.cases[2]]):
            self.groups["second"] = bad
            with (
                mock.patch.object(suite, "partition", return_value=self.groups),
                redirect_stdout(io.StringIO()),
                self.assertRaisesRegex(ValueError, "across parts"),
            ):
                suite.audit(self.cases, self.receipts())

    def test_split_cannot_replace_a_coverage_run(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            verify_release.parser().parse_args(["--windows-part", "first", "--quality"])

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "PyYAML not installed")
    def test_required_windows_status_always_checks_both_jobs(self) -> None:
        import yaml

        workflow = REPOSITORY_ROOT / ".github/workflows/ci.yml"
        jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]
        audit = jobs["windows-310"]
        self.assertEqual(audit["name"], "windows-latest / Python 3.10")
        self.assertEqual(audit["if"], "always()")
        self.assertCountEqual(audit["needs"], ["windows-first", "windows-second"])
        step = audit["steps"][-1]
        self.assertNotIn("if", step)
        self.assertTrue(step["run"].endswith("--windows-part audit"))
        for part in ("first", "second"):
            job = jobs[f"windows-{part}"]
            self.assertEqual(job["runs-on"], "windows-latest")
            self.assertEqual(job["timeout-minutes"], 45)
            self.assertEqual(job["outputs"]["receipt"], "${{ steps.suite.outputs.receipt }}")
            self.assertEqual(job["steps"][-1]["id"], "suite")
            self.assertTrue(job["steps"][-1]["run"].endswith(f"--windows-part {part}"))
            for key, field in (("STATUS", "result"), ("RECEIPT", "outputs.receipt")):
                self.assertEqual(
                    step["env"][f"{part.upper()}_{key}"],
                    "${{ needs.windows-" + part + "." + field + " }}",
                )
        for job in (audit, jobs["windows-first"], jobs["windows-second"]):
            self.assertNotIn("continue-on-error", job)
            for item in job["steps"]:
                self.assertNotIn("continue-on-error", item)
