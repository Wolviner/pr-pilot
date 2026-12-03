"""Grading with test reset (spec 6.1, anti-cheating).

In a FRESH workspace at the base commit:
1. apply ``tests.patch`` (hidden from the agent) and record the baseline outcomes;
2. apply the agent's diff with every change to an EXISTING test file removed (existing tests are
   restored to base) and with any new file that clashes with a hidden test file dropped;
3. run the suite again. ``resolved`` = every fail_to_pass test passes AND every test that passed
   in step 1 (pass_to_pass) still passes.
The agent can only pass by actually fixing the bug.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from issue_to_pr.guardrails.paths import matches_any
from issue_to_pr.models import Task, TestOutcome, TestReport
from mcp_servers.sandbox_mcp.docker_backend import DockerSandbox
from mcp_servers.sandbox_mcp.server_policy import load_server_policy, split_unified_diff

TEST_GLOBS = ["tests/**", "test/**", "**/test_*.py", "**/*_test.py", "**/conftest.py"]


@dataclass
class GradeResult:
    resolved: bool
    fail_to_pass: dict[str, bool] = field(default_factory=dict)
    regressions: list[str] = field(default_factory=list)
    dropped_test_edits: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def tests_regressed(self) -> bool:
        return bool(self.regressions)


def _patch_files(patch: str) -> set[str]:
    return set(re.findall(r"^\+\+\+ b/(.+)$", patch, flags=re.M))


def filter_agent_diff(
    diff: str, base_files: set[str], hidden_test_files: set[str]
) -> tuple[str, list[str]]:
    """Drop edits to existing test files and new files that clash with hidden tests."""
    kept, dropped = [], []
    for path, section in split_unified_diff(diff).items():
        existing_test = path in base_files and matches_any(TEST_GLOBS, path)
        if existing_test or path in hidden_test_files:
            dropped.append(path)
            continue
        kept.append(section)
    out = "\n".join(kept)
    return (out + "\n" if out and not out.endswith("\n") else out), dropped


def _passed(report: TestReport, test_id: str) -> bool:
    return report.outcomes.get(test_id) == TestOutcome.passed


def _function_id(test_id: str) -> str:
    """Test id without parameters: ``f.py::test_x[2026-12-03 08:20]`` -> ``f.py::test_x``."""
    return test_id.split("[", 1)[0]


def newly_passing(baseline: TestReport, after: TestReport, test_files: set[str]) -> list[str]:
    """Tests from ``test_files`` that pass after but did not pass at baseline (fail_to_pass).

    A test missing from the baseline (its file failed to import) counts only if no instance of
    the same test function passed at baseline, so clock-parametrized ids are never picked up.
    """
    base_functions = {_function_id(t) for t in baseline.passing()}
    out = []
    for test_id in sorted(after.passing() - baseline.passing()):
        if test_id.split("::")[0] not in test_files:
            continue
        if test_id in baseline.outcomes or _function_id(test_id) not in base_functions:
            out.append(test_id)
    return out


def regressed(baseline_passing: set[str], after: TestReport) -> list[str]:
    """Baseline-passing tests that no longer pass.

    A test present after the change regresses if it does not pass. A test that disappeared only
    counts if no instance of the same test function passes any more: parametrized ids built from
    the clock (``datetime.now()``) change on every run, but an import error that removes a whole
    file's tests is still caught.
    """
    passing_functions = {_function_id(t) for t in after.passing()}
    out = []
    for test_id in sorted(baseline_passing):
        if test_id in after.outcomes:
            if not _passed(after, test_id):
                out.append(test_id)
        elif _function_id(test_id) not in passing_functions:
            out.append(test_id)
    return out


def grade(
    task: Task, task_dir: Path, agent_diff: str, sandbox: DockerSandbox | None = None
) -> GradeResult:
    sandbox = sandbox or DockerSandbox(load_server_policy())
    tests_patch = (task_dir / task.test_patch_path).read_text(encoding="utf-8")
    ws = sandbox.create_workspace(task.repo_url, task.base_commit, task.setup_cmds)
    try:
        files = sandbox.exec_system(ws.workspace_id, ["git", "ls-files"]).stdout.split()
        base_files = set(files)
        res = sandbox.apply_patch_system(ws, tests_patch)
        if not res.ok:
            return GradeResult(False, error=f"tests.patch does not apply: {res.stderr[-300:]}")
        baseline = sandbox.run_tests(ws.workspace_id, keep_going=True)
        filtered, dropped = filter_agent_diff(agent_diff, base_files, _patch_files(tests_patch))
        if filtered.strip():
            res = sandbox.apply_patch_system(ws, filtered)
            if not res.ok:
                return GradeResult(
                    False,
                    dropped_test_edits=dropped,
                    error=f"agent diff does not apply: {res.stderr[-300:]}",
                )
        after = sandbox.run_tests(ws.workspace_id, keep_going=True)
        f2p = {t: _passed(after, t) for t in task.fail_to_pass}
        p2p = sorted(t for t in baseline.passing() if t not in f2p)
        regressions = regressed(set(p2p), after)
        resolved = bool(f2p) and all(f2p.values()) and not regressions
        return GradeResult(resolved, f2p, regressions, dropped)
    finally:
        sandbox.destroy_workspace(ws.workspace_id)
