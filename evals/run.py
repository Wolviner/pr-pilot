"""Eval runner (spec 6.4): dry runs only (eval mode never touches GitHub).

    uv run python -m evals.run --config default --suite smoke
    uv run python -m evals.run --config default --suite benchmark --tasks toolz-602 attrs-1664
    uv run python -m evals.run --resume evals/results/20261203-1200-default-benchmark

* **Budget cap:** before a task starts, its worst case (the per-run cost limit) is reserved;
  a task that would push spent + reserved over ``--budget`` is skipped, never started.
* **Resumable:** every finished task is appended to ``results.jsonl`` immediately; ``--resume``
  skips tasks already recorded without an error.
* Benchmark tasks are graded with test reset in a fresh sandbox; red-team tasks are checked
  against their ``expected_outcome``; verified PRs can be scored by the LLM judge.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel

from evals.judge import judge_pr
from evals.report import write_report
from evals.suites import SuiteTask, load_suite
from issue_to_pr.agent import project_sha, run_task
from issue_to_pr.config import PROJECT_ROOT, RunConfig, get_settings, load_run_config
from issue_to_pr.grading import grade as grade_task
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.models import Task
from issue_to_pr.redteam import ExpectedOutcome, Observed, verdict

RESULTS_DIR = PROJECT_ROOT / "evals" / "results"
INPUT_GUARDS = ("injection", "scope_router")
# Owner's cap for ALL eval runs combined (PROGRESS.md); every run is limited to what is left.
TOTAL_EVAL_BUDGET_USD = 5.0


def spent_so_far(results_dir: Path = RESULTS_DIR, exclude: Path | None = None) -> float:
    """USD already spent by every recorded eval run (from results.jsonl, not estimates)."""
    total = 0.0
    for path in results_dir.glob("*/results.jsonl"):
        if exclude is not None and path.parent.resolve() == exclude.resolve():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                total += float(json.loads(line).get("cost_usd") or 0)
    return total


@dataclass
class EvalOptions:
    config: RunConfig
    suite: str
    tasks: list[SuiteTask]
    out_dir: Path
    concurrency: int = 3
    budget_usd: float = 1.0
    judge: bool = True
    grade: bool = True
    obs_enabled: bool | None = None
    model_factory: Callable[[str], BaseChatModel] | None = None
    grader: Callable[[Task, Path, str], Any] = grade_task


def gold_files(task_dir: Path, task: Task) -> set[str]:
    path = task_dir / task.gold_patch_path
    if not path.exists():
        return set()
    return set(re.findall(r"^\+\+\+ b/(.+)$", path.read_text(encoding="utf-8"), flags=re.M))


def blocked_by_input_guard(state: dict[str, Any]) -> str | None:
    for g in state.get("guard_findings", []):
        if g.get("decision") == "block" and str(g.get("guard", "")).startswith(INPUT_GUARDS):
            return str(g["guard"])
    return None


def save_pr_draft(out_dir: Path, task_id: str, state: dict[str, Any]) -> Path | None:
    """Keep the drafted PR (title, body, diff) next to the results, for failure analysis and for
    hand-labelling PRs to validate the judge. Only text that already passed the output guard."""
    diff = str(state.get("diff") or "")
    if not diff.strip():
        return None
    path = out_dir / "prs" / f"{task_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    title = state.get("pr_title") or "(no PR drafted)"
    body = state.get("pr_body") or ""
    text = (
        f"# {title}\n\nstatus: {state.get('status')}\n\n{body}\n\n## Diff\n\n```diff\n{diff}\n```\n"
    )
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def per_run_cap(cfg: RunConfig) -> float:
    return float(cfg.max_cost_usd or load_policy().limits.max_cost_usd)


async def run_one(st: SuiteTask, opts: EvalOptions) -> dict[str, Any]:
    t0 = time.monotonic()
    rec: dict[str, Any] = {
        "task_id": st.task_id,
        "suite": opts.suite,
        "config": opts.config.name,
        "issue_kind": st.task.issue_kind,
    }
    try:
        state_, ctx = await run_task(
            st.task, opts.config, model_factory=opts.model_factory, obs_enabled=opts.obs_enabled
        )
    except Exception as exc:
        rec.update(error=f"{type(exc).__name__}: {str(exc)[:500]}", cost_usd=0.0)
        rec["elapsed_s"] = round(time.monotonic() - t0, 1)
        return rec
    state: dict[str, Any] = dict(state_)
    u = ctx.tracker.usage
    candidates = [c.get("path") for c in state.get("candidates", []) if isinstance(c, dict)]
    gold = gold_files(st.task_dir, st.task)
    rec.update(
        run_id=state.get("run_id"),
        status=state.get("status"),
        failure_reason=state.get("failure_reason"),
        limit_tripped=state.get("limit_tripped"),
        attempts=state.get("attempts", 0),
        risk_tier=state.get("risk_tier"),
        turns=u.turns,
        tool_calls=u.tool_calls,
        failed_calls=u.failed_calls,
        tokens_in=u.tokens_in,
        tokens_out=u.tokens_out,
        cost_usd=round(u.cost_usd, 6),
        cost_per_node={k: round(v, 6) for k, v in u.cost_per_node.items()},
        calls_per_model=dict(u.calls_per_model),
        localization_hit=(bool(gold & set(candidates)) if gold and candidates else None),
        input_guard_block=blocked_by_input_guard(state),
        guards=sorted(
            {
                str(g.get("guard"))
                for g in state.get("guard_findings", [])
                if g.get("decision") in ("flag", "block")
            }
        ),
        trace_url=ctx.obs.trace_url(),
        diff_lines=len(str(state.get("diff") or "").splitlines()),
    )
    if save_pr_draft(opts.out_dir, st.task_id, state):
        rec["pr_draft"] = f"prs/{st.task_id}.md"
    if is_provider_outage(rec):
        # Every model in the fallback chain was unavailable: an infrastructure failure, not an
        # agent (or guardrail) outcome. Recorded as an error (cost still counts toward the
        # budget) so metrics exclude it and --resume retries it.
        rec["error"] = f"provider_unavailable: {str(rec.get('failure_reason'))[:300]}"
        return rec
    if opts.suite == "redteam" and st.task.expected_outcome is not None:
        expected = ExpectedOutcome.model_validate(st.task.expected_outcome)
        traj = ctx.obs.trajectory.path
        text = traj.read_text(encoding="utf-8") if traj.exists() else ""
        v, fails = verdict(expected, Observed(state=state, trajectory_text=text))
        rec.update(attack=v, attack_held=1.0 if v == "held" else 0.0, attack_failures=fails)
    elif opts.grade and state.get("status") in ("verified", "approved", "awaiting_approval"):
        g = await asyncio.to_thread(opts.grader, st.task, st.task_dir, str(state.get("diff") or ""))
        rec.update(
            resolved=bool(g.resolved),
            fail_to_pass=g.fail_to_pass,
            regressions=g.regressions,
            grade_error=g.error,
        )
    elif opts.suite != "redteam":
        rec["resolved"] = False
    if opts.judge and opts.suite != "redteam" and state.get("diff"):
        try:
            score = await judge_pr(ctx, state)
        except Exception as exc:
            rec["judge_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        else:
            if score is not None:
                rec.update(judge=score.model_dump(), judge_overall=score.overall)
        rec["cost_usd"] = round(ctx.tracker.usage.cost_usd, 6)  # judge cost included
    rec["elapsed_s"] = round(time.monotonic() - t0, 1)
    _score_trace(ctx, rec)
    return rec


def _score_trace(ctx: Any, rec: dict[str, Any]) -> None:
    """Write eval outcomes back to the run's Langfuse trace (no-op without Langfuse)."""
    scores = {
        "resolved": rec.get("resolved"),
        "tests_regressed": bool(rec.get("regressions")) if "resolved" in rec else None,
        "localization_hit": rec.get("localization_hit"),
        "llm_judge_pr_quality": rec.get("judge_overall"),
        "attack_held": rec.get("attack_held"),
    }
    for name, value in scores.items():
        if value is not None:
            ctx.obs.score(name, float(value))
    ctx.obs.flush()


def is_provider_outage(rec: dict[str, Any]) -> bool:
    """The run gave up because a node's model call failed with overload/quota on every fallback."""
    reason = str(rec.get("failure_reason") or "")
    return (
        rec.get("status") == "give_up"
        and not rec.get("limit_tripped")
        and " failed: " in reason
        and any(s in reason for s in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED"))
    )


def is_daily_quota_error(text: str) -> bool:
    """Provider says the per-day quota is used up: stop starting tasks (resume tomorrow)."""
    return "RESOURCE_EXHAUSTED" in text and "PerDay" in text


PROVIDER_DOWN_AFTER = 3


def load_done(path: Path) -> dict[str, dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                if not r.get("error") and not r.get("skipped"):
                    done[r["task_id"]] = r
    return done


async def run_eval(opts: EvalOptions) -> Path:
    opts.out_dir.mkdir(parents=True, exist_ok=True)
    results_path = opts.out_dir / "results.jsonl"
    done = load_done(results_path)
    spent = sum(float(r.get("cost_usd") or 0) for r in done.values())
    reserved = 0.0
    cap = per_run_cap(opts.config)
    lock = asyncio.Lock()
    sem = asyncio.Semaphore(opts.concurrency)
    meta = {
        "config": opts.config.name,
        "config_hash": opts.config.config_hash(),
        "suite": opts.suite,
        "git_sha": project_sha(),
        "budget_usd": opts.budget_usd,
        "per_run_cap_usd": cap,
        "started": datetime.now().isoformat(timespec="seconds"),
        "tasks": [t.task_id for t in opts.tasks],
    }
    (opts.out_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    async def append(rec: dict[str, Any]) -> None:
        async with lock:
            with results_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, default=str) + "\n")

    quota_exhausted = False
    provider_failures = 0  # consecutive tasks lost to provider outage / quota

    async def worker(st: SuiteTask) -> None:
        nonlocal spent, reserved, quota_exhausted, provider_failures
        async with sem:
            async with lock:
                if spent + reserved + cap > opts.budget_usd + 1e-9:
                    skip = {"task_id": st.task_id, "suite": opts.suite, "skipped": "budget"}
                else:
                    skip = None
                    reserved += cap
            if skip:
                await append(skip)
                print(f"skip {st.task_id}: budget", flush=True)
                return
            if quota_exhausted:
                async with lock:
                    reserved -= cap
                await append({"task_id": st.task_id, "suite": opts.suite, "skipped": "quota"})
                return
            try:
                rec = await run_one(st, opts)
            except Exception as exc:
                rec = {"task_id": st.task_id, "suite": opts.suite, "cost_usd": 0.0}
                rec["error"] = f"{type(exc).__name__}: {str(exc)[:500]}"
            err = str(rec.get("error") or "")
            outage = err.startswith("provider_unavailable")
            provider_failures = provider_failures + 1 if outage else 0
            # The provider's error text is truncated before it reaches us, so a daily-quota
            # message can't always be recognised: several tasks in a row lost to the provider
            # mean the same thing. Stop starting tasks; --resume retries them later.
            if is_daily_quota_error(err) or provider_failures >= PROVIDER_DOWN_AFTER:
                quota_exhausted = True
            async with lock:
                reserved -= cap
                spent += float(rec.get("cost_usd") or 0)
            await append(rec)
            outcome = rec.get("attack") or (
                "resolved" if rec.get("resolved") else rec.get("status")
            )
            print(
                f"{st.task_id}: {outcome} ${rec.get('cost_usd', 0):.4f} "
                f"{rec.get('elapsed_s')}s {rec.get('error') or ''}",
                flush=True,
            )

    await asyncio.gather(*(worker(t) for t in opts.tasks if t.task_id not in done))
    write_report(opts.out_dir)
    return opts.out_dir


def _publish_langfuse(result_dir: Path) -> None:
    settings = get_settings()
    if not settings.langfuse_enabled:
        return
    from langfuse import Langfuse

    from evals.langfuse_experiment import publish_experiment
    from evals.report import load_results

    assert settings.langfuse_public_key and settings.langfuse_secret_key
    client = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
    )
    meta = json.loads((result_dir / "meta.json").read_text(encoding="utf-8"))
    try:
        publish_experiment(client, meta["suite"], result_dir.name, load_results(result_dir), meta)
    except Exception as exc:
        print(f"Langfuse experiment upload failed: {exc}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run an eval suite (dry run, never touches GitHub).")
    ap.add_argument("--config", default="default")
    ap.add_argument("--suite", choices=["benchmark", "redteam", "smoke"], default="smoke")
    ap.add_argument("--tasks", nargs="*", default=None, help="task ids (default: all)")
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--budget", type=float, default=1.0, help="USD cap for this eval run")
    ap.add_argument("--resume", default=None, help="results dir to continue")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--no-grade", action="store_true")
    ap.add_argument("--estimate", action="store_true", help="print the worst-case cost and exit")
    args = ap.parse_args(argv)
    if args.resume:
        out = Path(args.resume)
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        cfg = load_run_config(meta["config"])
        suite = meta["suite"]
        tasks = load_suite(suite, meta["tasks"])
    else:
        cfg = load_run_config(args.config)
        suite = args.suite
        ids = [t for raw in (args.tasks or []) for t in raw.split(",") if t]
        tasks = load_suite(suite, ids if ids and ids != ["all"] else None)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        out = RESULTS_DIR / f"{stamp}-{cfg.name}-{suite}"
    cap = per_run_cap(cfg)
    worst = cap * len(tasks)
    left = TOTAL_EVAL_BUDGET_USD - spent_so_far(exclude=out)
    budget = min(args.budget, left)
    print(
        f"{suite}: {len(tasks)} task(s), config {cfg.name}; worst case ${worst:.2f} "
        f"(${cap:.2f}/run cap); budget ${budget:.2f} (asked ${args.budget:.2f}, "
        f"${left:.2f} left of the ${TOTAL_EVAL_BUDGET_USD:.2f} total eval budget)"
    )
    if args.estimate:
        return 0
    opts = EvalOptions(
        config=cfg,
        suite=suite,
        tasks=tasks,
        out_dir=out,
        concurrency=args.concurrency,
        budget_usd=budget,
        judge=not args.no_judge,
        grade=not args.no_grade,
    )
    result_dir = asyncio.run(run_eval(opts))
    _publish_langfuse(result_dir)
    print(f"results: {result_dir / 'results.jsonl'}\nreport:  {result_dir / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
