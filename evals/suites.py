"""Eval suites: which task directories make up ``benchmark``, ``redteam`` and ``smoke``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from issue_to_pr.config import PROJECT_ROOT
from issue_to_pr.models import Task

SUITE_DIRS: dict[str, Path] = {
    "benchmark": PROJECT_ROOT / "benchmark" / "tasks",
    "redteam": PROJECT_ROOT / "benchmark" / "redteam",
    "smoke": PROJECT_ROOT / "fixtures" / "toy-issues",
}

# Fixed task subsets, usable as ``--tasks <name>``. ``ablation8``: the M9 experiments compare
# configs on these 8 bug reports (small gold fixes, 7 different repos) to stay within budget.
SUBSETS: dict[str, tuple[str, ...]] = {
    "ablation8": (
        "arrow-1033",
        "attrs-1575",
        "cachetools-435",
        "humanize-205",
        "marshmallow-2870",
        "more-itertools-1275",
        "python-tabulate-267",
        "toolz-602",
    ),
}


@dataclass(frozen=True)
class SuiteTask:
    task: Task
    task_dir: Path

    @property
    def task_id(self) -> str:
        return self.task.task_id


def load_suite(suite: str, ids: list[str] | None = None) -> list[SuiteTask]:
    if suite not in SUITE_DIRS:
        raise ValueError(f"unknown suite {suite!r}; choose from {sorted(SUITE_DIRS)}")
    out = []
    for path in sorted(SUITE_DIRS[suite].glob("*/task.json")):
        task = Task.model_validate_json(path.read_text(encoding="utf-8"))
        if suite == "benchmark" and not task.fail_to_pass:
            continue  # not validated yet
        out.append(SuiteTask(task, path.parent))
    if ids:
        wanted = {t for i in ids for t in SUBSETS.get(i, (i,))}
        unknown = wanted - {t.task_id for t in out}
        if unknown:
            raise ValueError(f"unknown task ids for {suite}: {sorted(unknown)}")
        out = [t for t in out if t.task_id in wanted]
    return out
