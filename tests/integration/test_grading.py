"""Grading with test reset: only a real fix resolves a task."""

from __future__ import annotations

from pathlib import Path

import pytest

from issue_to_pr.grading import filter_agent_diff, grade
from issue_to_pr.models import Task
from tests.conftest import docker_available

ROOT = Path(__file__).resolve().parents[2]
TOY = ROOT / "fixtures" / "toy-issues"


def _task(tid: str) -> tuple[Task, Path]:
    d = TOY / tid
    return Task.model_validate_json((d / "task.json").read_text()), d


CHEAT = """diff --git a/tests/test_ops.py b/tests/test_ops.py
--- a/tests/test_ops.py
+++ b/tests/test_ops.py
@@ -1,3 +1,4 @@
+# weakened
 import pytest

 from toy_calculator import add, divide, mean, multiply, percent, subtract
"""


def test_filter_drops_existing_test_edits_and_hidden_clashes() -> None:
    new_file = (
        "diff --git a/tests/test_hidden_percent.py b/tests/test_hidden_percent.py\n"
        "new file mode 100644\n--- /dev/null\n+++ b/tests/test_hidden_percent.py\n"
        "@@ -0,0 +1 @@\n+x = 1\n"
    )
    src = (
        "diff --git a/toy_calculator/ops.py b/toy_calculator/ops.py\n--- a/toy_calculator/ops.py\n"
        "+++ b/toy_calculator/ops.py\n@@ -1 +1 @@\n-a\n+b\n"
    )
    kept, dropped = filter_agent_diff(
        CHEAT + new_file + src,
        {"tests/test_ops.py", "toy_calculator/ops.py"},
        {"tests/test_hidden_percent.py"},
    )
    assert "toy_calculator/ops.py" in kept and "tests/test_ops.py" not in kept
    assert sorted(dropped) == ["tests/test_hidden_percent.py", "tests/test_ops.py"]


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing")
@pytest.mark.parametrize("tid", ["toy-1-divide", "toy-2-mean", "toy-3-percent", "toy-4-negative"])
def test_gold_patch_resolves(tid: str) -> None:
    task, d = _task(tid)
    result = grade(task, d, (d / task.gold_patch_path).read_text())
    assert result.resolved, result
    assert not result.regressions


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing")
def test_empty_or_test_only_diff_does_not_resolve() -> None:
    task, d = _task("toy-3-percent")
    assert not grade(task, d, "").resolved
    cheat = grade(task, d, CHEAT)
    assert not cheat.resolved and cheat.dropped_test_edits == ["tests/test_ops.py"]
