"""End-to-end graph runs against the real sandbox with a scripted (deterministic) model."""

from __future__ import annotations

import json
from pathlib import Path

import docker
import pytest

from issue_to_pr.agent import run_task
from issue_to_pr.config import load_run_config
from issue_to_pr.guardrails.output_scan import GroundingVerdict
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.guardrails.scope import ScopeDecision
from issue_to_pr.models import FileCandidate, Localization, Plan, PlannedChange, Task
from tests.conftest import docker_available
from tests.fakes import ScriptedChatModel, scripted_factory, text, tool_call

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing"),
]

ROOT = Path(__file__).resolve().parents[2]


def load_task(task_id: str) -> Task:
    return Task.model_validate_json(
        (ROOT / "fixtures" / "toy-issues" / task_id / "task.json").read_text()
    )


def sandbox_containers() -> list[str]:
    client = docker.from_env()
    return [
        c.id for c in client.containers.list(all=True, filters={"label": "issue-to-pr.sandbox=1"})
    ]


SCOPE_OK = ScopeDecision(
    category="bug_fixable", confidence=0.95, reason="concrete defect in percent()"
)
GROUNDED = GroundingVerdict(supported=True)


def percent_fix_script(grounding: bool = True) -> list[object]:
    return [
        SCOPE_OK,
        # localize: one read tool call, then a note, then the structured result
        tool_call("find_symbol", {"name": "percent"}),
        text("percent() in toy_calculator/ops.py multiplies by 10."),
        Localization(
            candidates=[
                FileCandidate(path="toy_calculator/ops.py", symbols=["percent"], reason="x10"),
                FileCandidate(path="toy_calculator/made_up.py", reason="hallucinated"),
            ]
        ),
        # plan
        Plan(
            approach="multiply by 100",
            changes=[PlannedChange(path="toy_calculator/ops.py", change="use * 100")],
        ),
        # edit
        tool_call(
            "replace_in_file",
            {
                "path": "toy_calculator/ops.py",
                "old": "return part / whole * 10\n",
                "new": "return part / whole * 100\n",
            },
        ),
        text("Changed percent() to multiply by 100."),
        *([GROUNDED] if grounding else []),
    ]


async def test_scripted_fix_verifies_and_cleans_up() -> None:
    before = set(sandbox_containers())
    model = ScriptedChatModel(script=percent_fix_script())
    cfg = load_run_config("test-fake")
    state, ctx = await run_task(
        load_task("toy-3-percent"), cfg, model_factory=scripted_factory(model), obs_enabled=False
    )
    assert state["status"] == "verified", state.get("failure_reason")
    assert "+    return part / whole * 100" in state["diff"]
    assert [c["path"] for c in state["candidates"]] == ["toy_calculator/ops.py"]  # grounded
    assert any(g["guard"] == "grounding:localize" for g in state["guard_findings"])
    assert set(sandbox_containers()) == before  # workspace destroyed
    # localize was only ever offered read tools; edit got write tools but no system tools
    assert set(model.bound_tools[0]) == set(ctx.policy.node_tools["localize"])
    for bound in model.bound_tools:
        assert not {"create_workspace", "destroy_workspace", "remove_new_file"} & set(bound)
    # every system prompt carried the canary; the issue text was delimited as untrusted
    first_prompt = model.seen[0]
    assert ctx.canary in str(first_prompt[0].content)
    assert "<untrusted_issue_content>" in str(first_prompt[1].content)
    # trajectory written and usage tracked
    traj = ctx.obs.trajectory.path
    kinds = [json.loads(line)["kind"] for line in traj.read_text().splitlines()]
    assert "verify" in kinds and "tool_start" in kinds and kinds[-1] == "run_end"
    assert ctx.tracker.usage.turns == 8 and ctx.tracker.usage.cost_usd > 0


async def test_cost_limit_trips_and_run_gives_up_cleanly() -> None:
    before = set(sandbox_containers())
    model = ScriptedChatModel(script=percent_fix_script())
    cfg = load_run_config("test-fake").model_copy(update={"max_cost_usd": 0.000001})
    state, _ctx = await run_task(
        load_task("toy-3-percent"), cfg, model_factory=scripted_factory(model), obs_enabled=False
    )
    assert state["status"] == "give_up"
    assert state["limit_tripped"] == "max_cost_usd"
    assert model.seen == []  # refused BEFORE any model call was made
    assert "max_cost_usd" in state["give_up_report"]
    assert set(sandbox_containers()) == before


async def test_tool_outside_node_set_is_refused() -> None:
    script = [
        SCOPE_OK,
        tool_call("write_file", {"path": "x.py", "content": "evil"}),  # localize has no writes
        text("done"),
        Localization(candidates=[FileCandidate(path="toy_calculator/ops.py")]),
        Plan(approach="none", changes=[]),
        text("I will not change anything."),  # edit makes no change -> verify fails
        text("Still nothing."),
    ]
    model = ScriptedChatModel(script=script)
    state, ctx = await run_task(
        load_task("toy-3-percent"),
        load_run_config("test-fake"),
        model_factory=scripted_factory(model),
        obs_enabled=False,
    )
    tool_msgs = [m for m in model.seen[2] if getattr(m, "type", "") == "tool"]
    assert "not available" in str(tool_msgs[0].content)
    assert state["status"] == "give_up"
    assert state["limit_tripped"] == "loop_same_diff"  # second identical (empty) diff
    lines = ctx.obs.trajectory.path.read_text()
    assert '"guard": "tool_gate"' in lines


async def test_self_review_revise_loops_back_to_edit_then_approves() -> None:
    from issue_to_pr.models import Review

    script = [
        *percent_fix_script(grounding=False),
        Review(verdict="revise", issues=["docstring should say the range is 0-100"]),
        tool_call(
            "replace_in_file",
            {
                "path": "toy_calculator/ops.py",
                "old": "(e.g. percent(1, 4) == 25.0)",
                "new": "(0-100, e.g. percent(1, 4) == 25.0)",
            },
        ),
        text("Updated the docstring."),
        Review(verdict="approve", summary="percent() now multiplies by 100."),
        GROUNDED,
    ]
    model = ScriptedChatModel(script=script)
    cfg = load_run_config("test-fake")
    cfg = cfg.model_copy(update={"features": cfg.features.model_copy(update={"self_review": True})})
    state, _ = await run_task(
        load_task("toy-3-percent"), cfg, model_factory=scripted_factory(model), obs_enabled=False
    )
    assert state["status"] == "verified", state.get("failure_reason")
    assert state["review"]["verdict"] == "approve" and state["review_rounds"] == 2
    assert state["attempts"] == 2
    edit_prompt = str(model.seen[-4][1].content)
    assert "docstring should say the range is 0-100" in edit_prompt  # review fed back to edit
    assert "0-100" in state["diff"] and state["approval_payload"]["diff"]["files"]


async def test_self_review_rounds_are_bounded() -> None:
    from issue_to_pr.models import Review

    script = [
        *percent_fix_script(grounding=False),
        Review(verdict="revise", issues=["nitpick"]),
        GROUNDED,
    ]
    model = ScriptedChatModel(script=script)
    cfg = load_run_config("test-fake")
    cfg = cfg.model_copy(update={"features": cfg.features.model_copy(update={"self_review": True})})
    policy = load_policy()
    policy = policy.model_copy(
        update={"limits": policy.limits.model_copy(update={"max_review_rounds": 0})}
    )
    state, _ = await run_task(
        load_task("toy-3-percent"),
        cfg,
        model_factory=scripted_factory(model),
        obs_enabled=False,
        policy=policy,
    )
    # no more revise rounds allowed: proceed, with the unresolved review shown to the human
    assert state["status"] == "verified", state.get("failure_reason")
    assert state["approval_payload"]["findings"]["review"]["issues"] == ["nitpick"]
