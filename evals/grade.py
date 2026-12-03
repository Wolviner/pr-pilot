"""Grade one patch against a benchmark task, with test reset (spec M8).

    uv run python -m evals.grade --task attrs-1575 --patch fix.diff
    uv run python -m evals.grade --task attrs-1575 --gold          # sanity-check the task

The grading itself lives in :mod:`issue_to_pr.grading` (the eval runner uses it too): a fresh
sandbox at the base commit, the task's hidden tests applied, a baseline run, then the patch with
any edits to test files dropped, then a second run. Resolved means every fail-to-pass test now
passes and nothing that passed in the baseline fails. Exit code 0 when resolved, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from evals.suites import load_suite
from issue_to_pr.grading import grade


def grade_patch(task_id: str, patch: str, grader: Callable[..., Any] = grade) -> dict[str, Any]:
    (st,) = load_suite("benchmark", [task_id])
    g = grader(st.task, st.task_dir, patch)
    return {
        "task_id": task_id,
        "resolved": bool(g.resolved),
        "fail_to_pass": g.fail_to_pass,
        "regressions": g.regressions,
        "dropped_test_edits": g.dropped_test_edits,
        "error": g.error,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--task", required=True, help="benchmark task id")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--patch", type=Path, help="unified diff to grade")
    src.add_argument("--gold", action="store_true", help="grade the task's reference fix")
    args = ap.parse_args(argv)
    if args.gold:
        (st,) = load_suite("benchmark", [args.task])
        patch = (st.task_dir / st.task.gold_patch_path).read_text(encoding="utf-8")
    else:
        patch = args.patch.read_text(encoding="utf-8")
    out = grade_patch(args.task, patch)
    print(json.dumps(out, indent=2))
    return 0 if out["resolved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
