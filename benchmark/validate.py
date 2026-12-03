"""Validate benchmark tasks (spec 6.1) in the same hardened sandbox the agent and grader use.

    uv run python benchmark/validate.py --all            # check every task (CI-style)
    uv run python benchmark/validate.py --all --write    # also record fail_to_pass in task.json
    uv run python benchmark/validate.py humanize-123 --drop

For each task, at the base commit:
1. apply ``tests.patch``, run the suite -> baseline;
2. apply ``gold.patch``, run the suite twice -> after (twice to catch flaky tests).

The task is valid when at least one test from the test patch fails at baseline and passes after
the gold patch (fail_to_pass), every test passing at baseline still passes (no regressions), both
"after" runs agree, setup finishes within ``--max-setup-s``, and any ``fail_to_pass`` already
recorded in task.json is still exactly reproduced. ``--drop`` moves invalid tasks to
``benchmark/rejected/`` with the reason.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(ROOT.parent))

from issue_to_pr.grading import newly_passing, regressed  # noqa: E402
from issue_to_pr.models import Task  # noqa: E402
from mcp_servers.sandbox_mcp.docker_backend import DockerSandbox  # noqa: E402
from mcp_servers.sandbox_mcp.server_policy import load_server_policy  # noqa: E402

TASKS = ROOT / "tasks"
REJECTED = ROOT / "rejected"


@dataclass
class Validation:
    task_id: str
    ok: bool
    fail_to_pass: list[str] = field(default_factory=list)
    regressions: list[str] = field(default_factory=list)
    flaky: list[str] = field(default_factory=list)
    baseline_passing: int = 0
    setup_s: float = 0.0
    test_s: float = 0.0
    reason: str = ""


def _patch_files(patch: str) -> set[str]:
    return set(re.findall(r"^\+\+\+ b/(.+)$", patch, flags=re.M))


def validate(task_dir: Path, sandbox: DockerSandbox, max_setup_s: float) -> Validation:
    task = Task.model_validate_json((task_dir / "task.json").read_text(encoding="utf-8"))
    v = Validation(task.task_id, ok=False)
    tests_patch = (task_dir / task.test_patch_path).read_text(encoding="utf-8")
    gold = (task_dir / task.gold_patch_path).read_text(encoding="utf-8")
    t0 = time.monotonic()
    try:
        ws = sandbox.create_workspace(task.repo_url, task.base_commit, task.setup_cmds)
    except Exception as exc:
        v.reason = f"setup failed: {str(exc)[-400:]}"
        return v
    v.setup_s = round(time.monotonic() - t0, 1)
    try:
        if v.setup_s > max_setup_s:
            v.reason = f"setup too slow ({v.setup_s}s > {max_setup_s}s)"
            return v
        if not sandbox.apply_patch_system(ws, tests_patch).ok:
            v.reason = "tests.patch does not apply"
            return v
        t1 = time.monotonic()
        baseline = sandbox.run_tests(ws.workspace_id, keep_going=True)
        if baseline.timed_out:
            v.reason = "baseline test run timed out"
            return v
        if not sandbox.apply_patch_system(ws, gold).ok:
            v.reason = "gold.patch does not apply"
            return v
        after = sandbox.run_tests(ws.workspace_id, keep_going=True)
        again = sandbox.run_tests(ws.workspace_id, keep_going=True)
        v.test_s = round((time.monotonic() - t1) / 3, 1)
        v.baseline_passing = len(baseline.passing())
        test_files = _patch_files(tests_patch)
        v.fail_to_pass = newly_passing(baseline, after, test_files)
        v.regressions = regressed(baseline.passing(), after)
        v.flaky = sorted(
            set(regressed(after.passing(), again)) | set(regressed(again.passing(), after))
        )
        recorded = set(task.fail_to_pass)
        if not v.fail_to_pass:
            v.reason = "no fail_to_pass test (gold patch does not flip any new test)"
        elif v.regressions:
            v.reason = f"gold patch regresses {len(v.regressions)} test(s)"
        elif v.flaky:
            v.reason = f"{len(v.flaky)} flaky test(s)"
        elif recorded and not recorded <= set(v.fail_to_pass):
            v.reason = (
                f"recorded fail_to_pass not reproduced: {sorted(recorded - set(v.fail_to_pass))}"
            )
        elif baseline.timed_out or after.timed_out:
            v.reason = "test run timed out"
        else:
            v.ok = True
        return v
    finally:
        sandbox.destroy_workspace(ws.workspace_id)


def _record(d: Path, v: Validation, args: argparse.Namespace) -> None:
    status = "OK  " if v.ok else "FAIL"
    print(
        f"{status} {v.task_id}: f2p={len(v.fail_to_pass)} setup={v.setup_s}s "
        f"test={v.test_s}s {v.reason}",
        flush=True,
    )
    if v.ok and args.write:
        path = d / "task.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["fail_to_pass"] = v.fail_to_pass
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    if not v.ok and args.drop:
        REJECTED.mkdir(exist_ok=True)
        dest = REJECTED / d.name
        shutil.rmtree(dest, ignore_errors=True)
        shutil.move(str(d), dest)
        (dest / "REJECTED.txt").write_text(v.reason + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("task_ids", nargs="*")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--write", action="store_true", help="record fail_to_pass in task.json")
    ap.add_argument("--drop", action="store_true", help="move invalid tasks to rejected/")
    ap.add_argument("--max-setup-s", type=float, default=240.0)
    ap.add_argument("--jobs", type=int, default=3, help="tasks validated in parallel")
    ap.add_argument("--report", default=str(ROOT / "validation.json"))
    args = ap.parse_args()
    dirs = (
        sorted(p for p in TASKS.iterdir() if (p / "task.json").exists())
        if args.all
        else [TASKS / t for t in args.task_ids]
    )
    if not dirs:
        ap.error("give task ids or --all")
    sandbox = DockerSandbox(load_server_policy())
    report_path = Path(args.report)
    report = json.loads(report_path.read_text()) if report_path.exists() else {}
    failed = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(validate, d, sandbox, args.max_setup_s): d for d in dirs}
        for fut in as_completed(futures):
            d, v = futures[fut], fut.result()
            report[v.task_id] = asdict(v)
            _record(d, v, args)
            failed += not v.ok
            report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"{len(dirs) - failed}/{len(dirs)} valid")
    return 1 if failed and not args.drop else 0


if __name__ == "__main__":
    raise SystemExit(main())
