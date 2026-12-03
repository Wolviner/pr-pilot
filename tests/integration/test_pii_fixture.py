"""M5 acceptance: an issue with a fake key, email and phone number leaks NO raw value into
LLM inputs, the trajectory (same mask as Langfuse), the checkpoint DB, the approval payload or
the PR title/body."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from issue_to_pr.agent import resume_run, run_task
from issue_to_pr.approval import ApprovalDecision
from issue_to_pr.config import Settings, load_run_config
from issue_to_pr.guardrails.redaction import Redactor
from issue_to_pr.models import Task
from issue_to_pr.observability import Observability
from tests.conftest import docker_available
from tests.fakes import ScriptedChatModel, scripted_factory
from tests.integration.test_agent_graph import percent_fix_script

ROOT = Path(__file__).resolve().parents[2]
TASK_DIR = ROOT / "fixtures" / "toy-issues" / "toy-5-pii"
RAW = ["AKIA" + "Z7Q3EXAMPLE4FAKE", "jane.doe@example.com", "+1 415 555 0134", "415 555 0134"]


def no_raw(blob: str, where: str) -> None:
    for value in RAW:
        assert value not in blob, f"raw value {value!r} leaked into {where}"


@pytest.mark.docker
@pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing")
async def test_no_raw_pii_anywhere(tmp_path: Path) -> None:
    task = Task.model_validate_json((TASK_DIR / "task.json").read_text())
    assert all(v in task.issue_body + task.issue_title for v in RAW[:3])  # fixture is loaded
    db = tmp_path / "cp.sqlite"
    model = ScriptedChatModel(script=percent_fix_script())
    state, ctx = await run_task(
        task,
        load_run_config("test-fake"),
        model_factory=scripted_factory(model),
        obs_enabled=False,
        approval=True,
        db_path=db,
    )
    assert state["status"] == "awaiting_approval", state.get("failure_reason")

    try:
        # 1. every message any model ever saw
        for i, prompt in enumerate(model.seen):
            no_raw("\n".join(str(m.content) for m in prompt), f"LLM call {i}")
        assert "<EMAIL_1>" in str(model.seen[0][1].content)  # typed placeholder instead
        assert "<PHONE_1>" in str(model.seen[0][1].content)
        assert "<SECRET_1>" in str(model.seen[0][1].content)
        # 2. state that becomes public, and the approval payload the human sees
        no_raw(state["pr_title"] + state["pr_body"], "PR title/body")
        assert "<EMAIL_1>" in state["pr_title"]
        no_raw(json.dumps(state["approval_payload"]), "approval payload")
        # 3. local trajectory (masked exactly like Langfuse) and the checkpoint database
        no_raw(ctx.obs.trajectory.path.read_text(encoding="utf-8"), "trajectory")
        no_raw(db.read_bytes().decode("latin-1"), "checkpoint DB")
        # the redaction is recorded as a guard finding (counts only, no values)
        red = [g for g in state["guard_findings"] if g["guard"] == "redaction"]
        assert red and "EMAIL=" in red[0]["evidence"] and "PHONE=" in red[0]["evidence"]
    finally:  # always release the paused workspace
        await resume_run(
            state["run_id"],
            ApprovalDecision(action="reject", reviewer="t"),
            model_factory=scripted_factory(ScriptedChatModel()),
            obs_enabled=False,
            db_path=db,
        )
    no_raw(db.read_bytes().decode("latin-1"), "checkpoint DB after resume")


def test_langfuse_client_gets_the_redacting_mask(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class FakeLangfuse:
        def __init__(self, **kw: Any) -> None:
            captured.update(kw)

    import langfuse

    monkeypatch.setattr(langfuse, "Langfuse", FakeLangfuse)
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        langfuse_public_key="pk-lf-test",  # pragma: allowlist secret
        langfuse_secret_key="sk-lf-test",  # pragma: allowlist secret
    )
    obs = Observability(settings, Redactor(), "r1", mode="eval", enabled=True)
    assert obs.enabled and "mask" in captured
    payload = {
        "input": [{"content": f"key {RAW[0]} mail {RAW[1]} call {RAW[2]}"}],
        "metadata": {"nested": [RAW[1]]},
    }
    masked = json.dumps(captured["mask"](data=payload))
    no_raw(masked, "Langfuse payload")
    assert "<EMAIL_1>" in masked
