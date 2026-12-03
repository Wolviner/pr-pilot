"""Regression detection survives clock-based parametrized test ids but still catches lost tests."""

from __future__ import annotations

from issue_to_pr.grading import regressed
from issue_to_pr.models import TestOutcome, TestReport


def rep(pairs: dict[str, str]) -> TestReport:
    r = TestReport(command="pytest", exit_code=0)
    r.outcomes = {k: TestOutcome(v) for k, v in pairs.items()}
    return r


def test_present_and_failing_is_a_regression() -> None:
    after = rep({"t.py::a": "failed", "t.py::b": "passed"})
    assert regressed({"t.py::a", "t.py::b"}, after) == ["t.py::a"]


def test_clock_parametrized_ids_are_not_regressions() -> None:
    base = {"t.py::test_dt[08:20:54 2026-12-03]"}
    after = rep({"t.py::test_dt[08:21:00 2026-12-03]": "passed"})
    assert regressed(base, after) == []


def test_vanished_tests_count_when_nothing_of_that_function_passes() -> None:
    base = {"t.py::test_dt[x]", "u.py::test_gone"}
    after = rep({"t.py::test_dt[y]": "failed"})
    assert regressed(base, after) == ["t.py::test_dt[x]", "u.py::test_gone"]


def test_subtest_outcomes_are_parsed() -> None:
    from mcp_servers.sandbox_mcp.docker_backend import parse_outcome

    assert parse_outcome("subtests passed") == TestOutcome.passed
    assert parse_outcome("subtests failed") == TestOutcome.failed
    assert parse_outcome("passed") == TestOutcome.passed
    assert parse_outcome("xfailed") == TestOutcome.xfailed
    assert parse_outcome("weird") == TestOutcome.error


def test_newly_passing_ignores_clock_ids_but_keeps_import_error_tests() -> None:
    from issue_to_pr.grading import newly_passing

    base = rep({"t.py::test_dt[08:20]": "passed", "t.py::test_new": "failed"})
    after = rep(
        {"t.py::test_dt[08:21]": "passed", "t.py::test_new": "passed", "n.py::test_imp": "passed"}
    )
    assert newly_passing(base, after, {"t.py", "n.py"}) == ["n.py::test_imp", "t.py::test_new"]
    assert newly_passing(base, after, {"t.py"}) == ["t.py::test_new"]
