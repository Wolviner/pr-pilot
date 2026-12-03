"""M4: a run pauses at the approval gate, the process "restarts", and the run resumes.

Every resume builds fresh objects (models, MCP runtime + sandbox-mcp process, limit tracker,
graph, checkpointer connection): only the SQLite checkpoint and the container carry over, as
after a real restart.
"""

from __future__ import annotations

from pathlib import Path

import docker
import pytest

from issue_to_pr.agent import ResumeError, apaused_workspaces, pending_runs, resume_run, run_task
from issue_to_pr.approval import ApprovalDecision
from issue_to_pr.config import load_run_config
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.models import Task
from mcp_servers.sandbox_mcp.docker_backend import DockerSandbox
from mcp_servers.sandbox_mcp.server_policy import load_server_policy
from tests.conftest import docker_available
from tests.fakes import ScriptedChatModel, scripted_factory, text, tool_call
from tests.integration.test_agent_graph import GROUNDED, percent_fix_script

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing"),
]

ROOT = Path(__file__).resolve().parents[2]


def task() -> Task:
    return Task.model_validate_json(
        (ROOT / "fixtures" / "toy-issues" / "toy-3-percent" / "task.json").read_text()
    )


def container_exists(ws: str) -> bool:
    client = docker.from_env()
    return bool(
        client.containers.list(all=True, filters={"label": f"issue-to-pr.sandbox.workspace={ws}"})
    )


async def start_paused(db: Path, **kw: object) -> str:
    model = ScriptedChatModel(script=percent_fix_script())
    state, _ = await run_task(
        task(),
        load_run_config("test-fake"),
        model_factory=scripted_factory(model),
        obs_enabled=False,
        approval=True,
        db_path=db,
        **kw,  # type: ignore[arg-type]
    )
    assert state["status"] == "awaiting_approval", state.get("failure_reason")
    assert "__interrupt__" in state
    assert container_exists(state["container_id"])  # workspace kept while waiting
    return str(state["run_id"])


async def resume(db: Path, run_id: str, decision: ApprovalDecision, script: list[object] = ()):  # type: ignore[assignment]
    model = ScriptedChatModel(script=list(script))
    state, ctx = await resume_run(
        run_id, decision, model_factory=scripted_factory(model), obs_enabled=False, db_path=db
    )
    return state, ctx, model


async def test_pause_restart_approve(tmp_path: Path) -> None:
    db = tmp_path / "cp.sqlite"
    run_id = await start_paused(db)
    pending = await pending_runs(db)
    assert [p.run_id for p in pending] == [run_id]
    p = pending[0]
    assert p.actions.dry_run and p.actions.branch.startswith("agent/issue-3-")
    assert p.diff.files[0]["path"] == "toy_calculator/ops.py"
    ws = next(iter(await apaused_workspaces(db)))

    state, ctx, model = await resume(db, run_id, ApprovalDecision(action="approve", reviewer="t"))
    assert state["status"] == "approved", state.get("failure_reason")
    assert state["approval_decision"]["reviewer"] == "t"
    assert model.seen == []  # approving needs no model calls
    assert ctx.tracker.usage.turns == 8  # limits restored from the checkpoint, not reset
    assert not container_exists(ws)  # cleanup ran after the resume
    assert await pending_runs(db) == []
    with pytest.raises(ResumeError):  # cannot approve twice
        await resume(db, run_id, ApprovalDecision(action="approve", reviewer="t"))


async def test_reject_gives_up_and_cleans_up(tmp_path: Path) -> None:
    db = tmp_path / "cp.sqlite"
    run_id = await start_paused(db)
    ws = next(iter(await apaused_workspaces(db)))
    state, _, _ = await resume(
        db, run_id, ApprovalDecision(action="reject", reviewer="t", feedback="wrong approach")
    )
    assert state["status"] == "give_up"
    assert "Rejected by t: wrong approach" in state["give_up_report"]
    assert not container_exists(ws)


async def test_feedback_goes_back_to_edit_then_pauses_again(tmp_path: Path) -> None:
    db = tmp_path / "cp.sqlite"
    run_id = await start_paused(db)
    script = [
        tool_call(
            "replace_in_file",
            {
                "path": "toy_calculator/ops.py",
                "old": "(e.g. percent(1, 4) == 25.0)",
                "new": "(0-100, e.g. percent(1, 4) == 25.0)",
            },
        ),
        text("Clarified the docstring."),
        GROUNDED,
    ]
    state, _, model = await resume(
        db,
        run_id,
        ApprovalDecision(action="feedback", reviewer="t", feedback="Please clarify the docstring"),
        script,
    )
    assert state["status"] == "awaiting_approval", state.get("failure_reason")
    assert "Please clarify the docstring" in str(model.seen[0][1].content)
    assert state["attempts"] == 2
    (p,) = await pending_runs(db)
    assert "0-100" in p.diff.diff
    await resume(db, run_id, ApprovalDecision(action="reject", reviewer="t"))


async def test_expired_approval_is_refused_in_code(tmp_path: Path) -> None:
    db = tmp_path / "cp.sqlite"
    policy = load_policy()
    expired = policy.model_copy(
        update={"approval": policy.approval.model_copy(update={"expires_after_h": 0})}
    )
    model = ScriptedChatModel(script=percent_fix_script())
    state, _ = await run_task(
        task(),
        load_run_config("test-fake"),
        model_factory=scripted_factory(model),
        obs_enabled=False,
        approval=True,
        db_path=db,
        policy=expired,
    )
    run_id = state["run_id"]
    state, _, _ = await resume(db, run_id, ApprovalDecision(action="approve", reviewer="t"))
    assert state["status"] == "awaiting_approval"  # re-interrupted, not approved
    (p,) = await pending_runs(db)
    assert p.error and "expired" in p.error
    state, _, _ = await resume(db, run_id, ApprovalDecision(action="reject", reviewer="t"))
    assert state["status"] == "give_up"


async def test_diff_changed_after_approval_is_not_published(tmp_path: Path) -> None:
    db = tmp_path / "cp.sqlite"
    run_id = await start_paused(db)
    ws = next(iter(await apaused_workspaces(db)))
    # someone/something changes the workspace while the human is looking at the payload
    sb = DockerSandbox(load_server_policy())
    sb.exec_system(ws, ["sh", "-c", "echo '# sneaky' >> toy_calculator/ops.py"])
    state, _, _ = await resume(db, run_id, ApprovalDecision(action="approve", reviewer="t"))
    assert state["status"] == "give_up"
    assert "diff changed after approval" in state["failure_reason"]
    assert not container_exists(ws)
