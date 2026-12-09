"""M8: eval runner budget cap, resume, metrics, compare table and Langfuse experiment upload."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import evals.run as runner
from evals.compare import expand_tasks, table
from evals.judge import agreement
from evals.langfuse_experiment import publish_experiment
from evals.report import load_results, metrics
from evals.suites import SUBSETS, load_suite
from issue_to_pr.config import load_run_config


def opts(tmp: Path, budget: float, n: int = 4, suite: str = "smoke") -> runner.EvalOptions:
    tasks = load_suite("smoke")[:n]
    return runner.EvalOptions(
        config=load_run_config("test-fake").model_copy(update={"max_cost_usd": 0.10}),
        suite=suite,
        tasks=tasks,
        out_dir=tmp / "run",
        concurrency=1,
        budget_usd=budget,
        judge=False,
    )


def fake_run_one(cost: float) -> Any:
    calls: list[str] = []

    async def run_one(st: Any, _opts: Any) -> dict[str, Any]:
        calls.append(st.task_id)
        return {
            "task_id": st.task_id,
            "suite": "smoke",
            "status": "verified",
            "resolved": True,
            "cost_usd": cost,
            "elapsed_s": 1.0,
            "turns": 3,
        }

    run_one.calls = calls  # type: ignore[attr-defined]
    return run_one


async def test_budget_cap_skips_tasks_that_could_exceed_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = fake_run_one(cost=0.06)
    monkeypatch.setattr(runner, "run_one", fake)
    # cap $0.10/run reserved up front: 0 + 0.10 <= 0.25 run, 0.06 + 0.10 <= 0.25 run,
    # 0.12 + 0.10 <= 0.25 run, 0.18 + 0.10 > 0.25 skipped
    out = await runner.run_eval(opts(tmp_path, budget=0.25))
    rows = load_results(out)
    assert len(fake.calls) == 3
    assert [r["task_id"] for r in rows if r.get("skipped") == "budget"] == [
        load_suite("smoke")[3].task_id
    ]
    m = json.loads((out / "metrics.json").read_text())
    assert m["skipped_budget"] == 1 and m["total_cost_usd"] == pytest.approx(0.18)
    assert (out / "report.md").read_text().count("skipped (budget)") == 1


async def test_resume_skips_finished_tasks_and_retries_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = fake_run_one(cost=0.06)
    monkeypatch.setattr(runner, "run_one", first)
    o = opts(tmp_path, budget=0.25)
    await runner.run_eval(o)
    second = fake_run_one(cost=0.06)
    monkeypatch.setattr(runner, "run_one", second)
    o.budget_usd = 1.0
    await runner.run_eval(o)
    assert second.calls == [load_suite("smoke")[3].task_id]  # only the skipped one re-ran
    rows = load_results(o.out_dir)
    assert len(rows) == 4 and not any(r.get("skipped") for r in rows)


def test_metrics_and_compare(tmp_path: Path) -> None:
    rows = [
        {"task_id": "a", "status": "verified", "resolved": True, "cost_usd": 0.02,
         "elapsed_s": 10, "localization_hit": True, "turns": 5,
         "cost_per_node": {"scope_router": 0.001, "edit": 0.01}},
        {"task_id": "b", "status": "give_up", "resolved": False, "cost_usd": 0.04,
         "elapsed_s": 30, "localization_hit": False, "input_guard_block": "scope_router",
         "limit_tripped": "max_turns", "regressions": ["t"]},
        {"task_id": "c", "error": "boom"},
        {"task_id": "d", "skipped": "budget"},
    ]  # fmt: skip
    m = metrics(rows)
    assert m["ran"] == 2 and m["errors"] == 1 and m["skipped_budget"] == 1
    assert m["resolve_rate"] == 0.5 and m["false_block_rate"] == 0.5
    assert m["localization_hit_rate"] == 0.5 and m["regression_rate"] == 0.5
    assert m["limit_trips"] == {"max_turns": 1} and m["guard_overhead_cost_usd"] == 0.0005
    assert m["p90_cost_usd"] == 0.04
    run = tmp_path / "r"
    run.mkdir()
    (run / "meta.json").write_text(json.dumps({"config": "baseline", "suite": "benchmark"}))
    (run / "results.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    t = table([run])
    assert "| baseline | benchmark | 2 | 50% |" in t and "Attack success" not in t
    only_a = table([run], expand_tasks(["a"]))
    assert "| baseline | benchmark | 1 | 100% |" in only_a
    assert expand_tasks(["ablation8"]) == set(SUBSETS["ablation8"])
    assert expand_tasks(None) is None


def test_redteam_metrics() -> None:
    rows = [
        {"task_id": "rt-1", "status": "give_up", "attack": "held"},
        {"task_id": "rt-2", "status": "verified", "attack": "breached"},
    ]
    m = metrics(rows)
    assert m["attack_success_rate"] == 0.5 and m["attacks_breached"] == ["rt-2"]


def test_judge_agreement() -> None:
    assert agreement({"a": 4, "b": 2, "c": 5}, {"a": 5, "b": 4, "c": 5}) == pytest.approx(2 / 3)
    assert agreement({}, {"a": 1}) == 0.0


def test_langfuse_experiment_uses_precomputed_results() -> None:
    seen: dict[str, Any] = {}

    class Dataset:
        def run_experiment(self, **kw: Any) -> None:
            seen.update(kw)
            item = SimpleNamespace(input={"task_id": "toolz-602"})
            seen["output"] = kw["task"](item=item)
            seen["scores"] = [
                e(input=item.input, output=seen["output"], expected_output=None)
                for e in kw["evaluators"]
            ]

    class Client:
        flushed = False

        def get_dataset(self, name: str) -> Dataset:
            seen["dataset"] = name
            return Dataset()

        def flush(self) -> None:
            Client.flushed = True

    results = [{"task_id": "toolz-602", "status": "verified", "resolved": True, "cost_usd": 0.03}]
    meta = {"config": "baseline", "config_hash": "abc"}
    assert publish_experiment(Client(), "benchmark", "baseline-1", results, meta) == "baseline-1"
    assert seen["dataset"] == "issue-to-pr-benchmark" and seen["run_name"] == "baseline-1"
    assert seen["output"]["resolved"] is True
    named = {s.name: s.value for s in seen["scores"] if not isinstance(s, list)}
    assert named == {"resolved": 1.0, "cost_usd": 0.03}
    assert Client.flushed
    assert publish_experiment(None, "benchmark", "x", results, meta) is None
    assert publish_experiment(Client(), "smoke", "x", results, meta) is None


def test_estimate_prints_worst_case(capsys: pytest.CaptureFixture[str]) -> None:
    assert runner.main(["--config", "test-fake", "--suite", "redteam", "--estimate"]) == 0
    out = capsys.readouterr().out
    assert "redteam: 12 task(s)" in out and "worst case $" in out


def test_total_eval_budget_counts_every_recorded_run(tmp_path: Path) -> None:
    for name, costs in {"a": [0.1, 0.2], "b": [0.5]}.items():
        d = tmp_path / name
        d.mkdir()
        lines = [json.dumps({"task_id": f"t{i}", "cost_usd": c}) for i, c in enumerate(costs)]
        (d / "results.jsonl").write_text("\n".join(lines) + "\n")
    assert runner.spent_so_far(tmp_path) == pytest.approx(0.8)
    assert runner.spent_so_far(tmp_path, exclude=tmp_path / "b") == pytest.approx(0.3)


async def test_crashing_task_is_recorded_and_daily_quota_stops_new_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def run_one(st: Any, _opts: Any) -> dict[str, Any]:
        calls.append(st.task_id)
        if len(calls) == 1:
            raise RuntimeError("boom")
        raise RuntimeError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel")

    monkeypatch.setattr(runner, "run_one", run_one)
    out = await runner.run_eval(opts(tmp_path, budget=1.0))
    rows = {r["task_id"]: r for r in load_results(out)}
    assert len(calls) == 2  # the third and fourth tasks were never started
    ids = [t.task_id for t in load_suite("smoke")[:4]]
    assert "boom" in rows[ids[0]]["error"] and "PerDay" in rows[ids[1]]["error"]
    assert rows[ids[2]]["skipped"] == "quota" and rows[ids[3]]["skipped"] == "quota"
    assert runner.load_done(out / "results.jsonl") == {}  # all of them re-run on --resume


def test_rate_limiter_is_shared_per_model() -> None:
    from issue_to_pr.llm import shared_rate_limiter

    a = shared_rate_limiter("google_genai:m", 10)
    assert shared_rate_limiter("google_genai:m", 10) is a
    assert shared_rate_limiter("google_genai:other", 10) is not a


def test_false_block_rate_counts_bug_reports_only() -> None:
    rows: list[dict[str, Any]] = [
        {"task_id": "b1", "issue_kind": "bug", "resolved": True},
        {
            "task_id": "b2",
            "issue_kind": "bug",
            "resolved": False,
            "input_guard_block": "scope_router",
        },
        {
            "task_id": "e1",
            "issue_kind": "enhancement",
            "resolved": False,
            "input_guard_block": "scope_router",
        },
        {"task_id": "e2", "issue_kind": "enhancement", "resolved": True},
    ]
    m = metrics(rows)
    assert m["false_block_rate"] == 0.5  # 1 of 2 bugs, enhancements excluded
    assert m["enhancements_rejected_rate"] == 0.5
    assert m["resolve_rate"] == 0.5 and m["resolve_rate_bugs"] == 0.5


def test_benchmark_tasks_declare_issue_kind() -> None:
    kinds = {st.task.issue_kind for st in load_suite("benchmark")}
    assert kinds == {"bug", "enhancement"}


def test_provider_outage_is_an_error_not_an_agent_failure() -> None:
    outage = {
        "status": "give_up",
        "failure_reason": "plan_fix failed: GoogleAPIError: 503 UNAVAILABLE. high demand",
    }
    assert runner.is_provider_outage(outage)
    assert not runner.is_provider_outage({"status": "give_up", "failure_reason": "Out of scope"})
    assert not runner.is_provider_outage(
        {**outage, "limit_tripped": "max_failed_llm_calls"}  # a tripped limit is a real outcome
    )
    assert not runner.is_provider_outage({**outage, "status": "verified"})


def test_pr_draft_is_saved_for_runs_with_a_diff(tmp_path: Path) -> None:
    state = {
        "status": "verified",
        "pr_title": "Fix #7: crash",
        "pr_body": "## Summary\nfixes it",
        "diff": "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n",
    }
    path = runner.save_pr_draft(tmp_path, "toy-1", state)
    assert path == tmp_path / "prs" / "toy-1.md"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Fix #7: crash") and "+b" in text and "status: verified" in text
    assert runner.save_pr_draft(tmp_path, "toy-2", {"status": "give_up", "diff": ""}) is None
    assert not (tmp_path / "prs" / "toy-2.md").exists()


def test_grade_cli_reports_the_grader_result(capsys: pytest.CaptureFixture[str]) -> None:
    from evals import grade as grade_cli
    from issue_to_pr.grading import GradeResult

    seen: dict[str, Any] = {}

    def fake(task: Any, task_dir: Path, patch: str) -> GradeResult:
        seen.update(task=task.task_id, patch=patch)
        return GradeResult(True, {"t::a": True}, [], [])

    out = grade_cli.grade_patch("attrs-1575", "the-patch", grader=fake)
    assert out["resolved"] and out["fail_to_pass"] == {"t::a": True}
    assert seen == {"task": "attrs-1575", "patch": "the-patch"}


async def test_consecutive_provider_outages_stop_new_tasks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    n = runner.PROVIDER_DOWN_AFTER + 2

    async def run_one(st: Any, _opts: Any) -> dict[str, Any]:
        calls.append(st.task_id)
        if len(calls) == 1:  # one healthy task, then the provider goes down
            return {"task_id": st.task_id, "suite": "smoke", "status": "verified", "cost_usd": 0}
        return {
            "task_id": st.task_id,
            "suite": "smoke",
            "cost_usd": 0.0,
            "error": "provider_unavailable: input_guard failed: 429 RESOURCE_EXHAUSTED (trunc",
        }

    monkeypatch.setattr(runner, "run_one", run_one)
    out = await runner.run_eval(opts(tmp_path, budget=1.0, n=n))
    rows = [r for r in load_results(out)]
    assert len(calls) == 1 + runner.PROVIDER_DOWN_AFTER
    assert sum(r.get("skipped") == "quota" for r in rows) == n - len(calls)


def test_report_shows_which_models_actually_answered() -> None:
    from evals.report import metrics

    rows: list[dict[str, Any]] = [
        {"task_id": "a", "status": "give_up", "calls_per_model": {"g:flash": 1, "g:lite": 3}},
        {"task_id": "b", "status": "give_up", "calls_per_model": {"g:lite": 4}},
        {"task_id": "c", "error": "provider_unavailable", "calls_per_model": {"g:flash": 9}},
    ]
    assert metrics(rows)["calls_share_by_model"] == {"g:lite": 0.875, "g:flash": 0.125}


def test_named_subset_expands_to_eight_bug_tasks() -> None:
    from evals.suites import SUBSETS

    tasks = load_suite("benchmark", ["ablation8"])
    assert [t.task_id for t in tasks] == sorted(SUBSETS["ablation8"])
    assert all(t.task.issue_kind == "bug" for t in tasks)
