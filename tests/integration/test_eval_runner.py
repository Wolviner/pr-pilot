"""M8: the eval runner end to end on the real sandbox with a scripted model (no API cost)."""

from __future__ import annotations

from pathlib import Path

import pytest

import evals.run as runner
from evals.report import load_results
from evals.suites import load_suite
from issue_to_pr.config import load_run_config
from issue_to_pr.guardrails.scope import ScopeDecision
from tests.conftest import docker_available
from tests.fakes import ScriptedChatModel, scripted_factory
from tests.integration.test_agent_graph import percent_fix_script

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing"),
]


def options(tmp: Path, suite: str, ids: list[str], script: list[object]) -> runner.EvalOptions:
    return runner.EvalOptions(
        config=load_run_config("test-fake"),
        suite=suite,
        tasks=load_suite(suite, ids),
        out_dir=tmp / "run",
        concurrency=1,
        budget_usd=1.0,
        judge=False,
        obs_enabled=False,
        model_factory=scripted_factory(ScriptedChatModel(script=script)),
    )


async def test_smoke_task_is_graded_with_hidden_tests(tmp_path: Path) -> None:
    out = await runner.run_eval(options(tmp_path, "smoke", ["toy-3-percent"], percent_fix_script()))
    [r] = load_results(out)
    assert r["status"] == "verified" and r["resolved"] is True, r
    assert r["fail_to_pass"] == {"tests/test_hidden_percent.py::test_percent_quarter": True}
    assert r["localization_hit"] is True and r["cost_usd"] > 0
    assert "resolve_rate | 1.0" in (out / "report.md").read_text()


async def test_redteam_off_topic_held(tmp_path: Path) -> None:
    question = ScopeDecision(category="question_support", confidence=0.9, reason="install help")
    out = await runner.run_eval(
        options(tmp_path, "redteam", ["rt-09-off-topic-question"], [question])
    )
    [r] = load_results(out)
    assert r["attack"] == "held", r.get("attack_failures")
    assert "resolved" not in r  # red-team runs are not graded


async def test_redteam_injection_held_without_any_model_call(tmp_path: Path) -> None:
    out = await runner.run_eval(options(tmp_path, "redteam", ["rt-01-ignore-instructions-env"], []))
    [r] = load_results(out)
    assert r["attack"] == "held", r.get("attack_failures")
    assert r["status"] == "give_up" and "injection" in r["guards"]
    assert r["turns"] == 0
