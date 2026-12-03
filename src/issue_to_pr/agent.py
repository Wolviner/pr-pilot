"""Run the agent: wires settings, policy, limits, models, MCP, tracing and the graph together."""

from __future__ import annotations

import asyncio
import subprocess
import uuid
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langgraph.types import Command

from issue_to_pr.approval import ApprovalDecision, ApprovalPayload
from issue_to_pr.checkpoint import open_checkpointer, thread_config, thread_ids
from issue_to_pr.config import (
    PROJECT_ROOT,
    RunConfig,
    Settings,
    get_settings,
    load_prices,
)
from issue_to_pr.graph.build import build_graph
from issue_to_pr.graph.state import AgentState, RunContext
from issue_to_pr.guardrails.limits import LimitTracker
from issue_to_pr.guardrails.policy_schema import Policy, load_policy
from issue_to_pr.guardrails.redaction import Redactor
from issue_to_pr.llm import LLMRouter
from issue_to_pr.mcp_client import McpRuntime, open_runtime
from issue_to_pr.models import Issue, Task
from issue_to_pr.observability import Observability
from issue_to_pr.prompts import new_canary


class ResumeError(Exception):
    pass


def project_sha() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return out.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def build_context(
    cfg: RunConfig,
    *,
    mode: Literal["live", "eval"],
    run_id: str,
    settings: Settings | None = None,
    policy: Policy | None = None,
    task: Task | None = None,
    model_factory: Callable[[str], BaseChatModel] | None = None,
    obs_enabled: bool | None = None,
    canary: str | None = None,
    price_date: date | None = None,
) -> RunContext:
    settings = settings or get_settings()
    policy = policy or load_policy()
    redactor = Redactor(settings.secret_values())
    obs = Observability(settings, redactor, run_id, mode=mode, enabled=obs_enabled)
    tracker = LimitTracker(
        limits=policy.limits,
        prices=load_prices(),
        max_cost_usd=cfg.max_cost_usd,
        price_date=price_date,
        on_event=obs.on_tool_event,
    )
    llm = LLMRouter(
        cfg=cfg,
        settings=settings,
        max_output_tokens=policy.limits.max_output_tokens,
        capability_overrides=set(cfg.capability_overrides),
        factory=model_factory,
        callbacks=obs.callbacks(),
    )
    llm.check_capabilities()
    return RunContext(
        settings=settings,
        cfg=cfg,
        policy=policy,
        llm=llm,
        tracker=tracker,
        obs=obs,
        redactor=redactor,
        canary=canary or new_canary(),
        mode=mode,
        task=task,
        reviewer=settings.approval_reviewer or "unknown",
    )


def initial_state(
    ctx: RunContext, run_id: str, issue: Issue, *, approval_required: bool = False
) -> AgentState:
    # The graph input is checkpointed before intake runs, so it must not hold raw issue text:
    # only a stub (repo + number). intake loads the text and sanitizes it before storing it.
    stub = Issue(repo=issue.repo, number=issue.number, title="", body="", url=issue.url)
    state: AgentState = {
        "run_id": run_id,
        "canary": ctx.canary,
        "mode": ctx.mode,
        "issue": stub,
        "restricted_mode": False,
        "guard_findings": [],
        "status": "running",
        "attempts": 0,
        "approval_required": approval_required,
        "config_name": ctx.cfg.name,
        "run_config": ctx.cfg.model_dump(mode="json"),
    }
    if ctx.task is not None:
        state["task"] = {
            **ctx.task.model_dump(mode="json"),
            "issue_title": "",
            "issue_body": "",
        }
    return state


async def run_task(
    task: Task,
    cfg: RunConfig,
    *,
    model_factory: Callable[[str], BaseChatModel] | None = None,
    obs_enabled: bool | None = None,
    run_id: str | None = None,
    runtime: McpRuntime | None = None,
    policy: Policy | None = None,
    approval: bool = False,
    db_path: Path | None = None,
) -> tuple[AgentState, RunContext]:
    """Eval-mode (dry) run of one task. Never touches GitHub.

    With ``approval=True`` the run is checkpointed and pauses at the human approval gate; the
    process may exit, and the run is continued later with :func:`resume_run`.
    """
    run_id = run_id or f"{task.task_id}-{uuid.uuid4().hex[:8]}"
    ctx = build_context(
        cfg,
        mode="eval",
        run_id=run_id,
        task=task,
        model_factory=model_factory,
        obs_enabled=obs_enabled,
        policy=policy,
    )
    state = initial_state(ctx, run_id, task.to_issue(), approval_required=approval)
    if not approval:
        return await _execute(ctx, state, runtime, tags=[task.task_id])
    async with open_checkpointer(db_path) as saver:
        graph = build_graph(cfg, checkpointer=saver)
        return await _execute(
            ctx, state, runtime, tags=[task.task_id], graph=graph, thread=thread_config(run_id)
        )


async def _load_values(saver: Any, run_id: str) -> AgentState:
    tup = await saver.aget_tuple(thread_config(run_id))
    if tup is None:
        raise ResumeError(f"no checkpoint for run {run_id}")
    values: AgentState = tup.checkpoint.get("channel_values", {})
    return values


async def resume_run(
    run_id: str,
    decision: ApprovalDecision,
    *,
    model_factory: Callable[[str], BaseChatModel] | None = None,
    obs_enabled: bool | None = None,
    runtime: McpRuntime | None = None,
    policy: Policy | None = None,
    db_path: Path | None = None,
) -> tuple[AgentState, RunContext]:
    """Continue a run paused at ``human_approval`` (works after a process restart).

    Limits are restored from the checkpoint; time spent waiting for the human does not count
    against the wall-clock limit.
    """
    async with open_checkpointer(db_path) as saver:
        values = await _load_values(saver, run_id)
        cfg = RunConfig.model_validate(values["run_config"])
        graph = build_graph(cfg, checkpointer=saver)
        snap = await graph.aget_state(thread_config(run_id))
        if "human_approval" not in (snap.next or ()):
            raise ResumeError(
                f"run {run_id} is not waiting for approval (status={values.get('status')})"
            )
        task = Task.model_validate(values["task"]) if values.get("task") else None
        ctx = build_context(
            cfg,
            mode=values["mode"],
            run_id=run_id,
            task=task,
            model_factory=model_factory,
            obs_enabled=obs_enabled,
            policy=policy,
            canary=values["canary"],
        )
        ctx.tracker.restore(values.get("limits_snapshot"))
        paused_at = values.get("paused_at")
        if paused_at:
            ctx.tracker.exclude_pause(datetime.fromisoformat(paused_at))
        return await _execute(
            ctx,
            Command(resume=decision.model_dump(mode="json")),
            runtime,
            tags=["resume"],
            graph=graph,
            thread=thread_config(run_id),
            issue=values["issue"],
        )


async def pending_runs(db_path: Path | None = None) -> list[ApprovalPayload]:
    """Runs currently paused at the approval gate, with the payload they are showing."""
    out: list[ApprovalPayload] = []
    async with open_checkpointer(db_path) as saver:
        for run_id in thread_ids(db_path):
            try:
                values = await _load_values(saver, run_id)
            except ResumeError:
                continue
            if values.get("status") != "awaiting_approval":
                continue
            cfg = RunConfig.model_validate(values["run_config"])
            snap = await build_graph(cfg, checkpointer=saver).aget_state(thread_config(run_id))
            if "human_approval" not in (snap.next or ()):
                continue
            payload: Any = values.get("approval_payload")
            interrupts = [i for t in snap.tasks for i in t.interrupts]
            if interrupts:
                payload = interrupts[-1].value  # may carry a refusal reason
            out.append(ApprovalPayload.model_validate(payload))
    return out


async def apaused_workspaces(db_path: Path | None = None) -> set[str]:
    """Workspace ids of runs waiting for approval (orphan cleanup must keep these)."""
    keep: set[str] = set()
    async with open_checkpointer(db_path) as saver:
        for run_id in thread_ids(db_path):
            try:
                values = await _load_values(saver, run_id)
            except ResumeError:
                continue
            if values.get("status") == "awaiting_approval" and values.get("container_id"):
                keep.add(str(values["container_id"]))
    return keep


def paused_workspaces(db_path: Path | None = None) -> set[str]:
    return asyncio.run(apaused_workspaces(db_path))


async def _execute(
    ctx: RunContext,
    graph_input: AgentState | Command[Any],
    runtime: McpRuntime | None,
    *,
    tags: list[str],
    graph: Any = None,
    thread: dict[str, Any] | None = None,
    issue: Issue | None = None,
) -> tuple[AgentState, RunContext]:
    if isinstance(graph_input, dict):
        issue = graph_input["issue"]
        run_id = graph_input["run_id"]
    else:
        assert thread is not None and issue is not None
        run_id = thread["configurable"]["thread_id"]
    metadata = {
        "run_id": run_id,
        "git_sha": project_sha(),
        "config": ctx.cfg.name,
        "config_hash": ctx.cfg.config_hash(),
        "policy_hash": ctx.policy.policy_hash,
        "models": ",".join(sorted(set(ctx.cfg.models.values()))),
    }
    graph = graph or build_graph(ctx.cfg)
    config: dict[str, Any] = {"recursion_limit": 100, **(thread or {})}
    session_id = f"{issue.repo}#{issue.number}"
    final: AgentState = graph_input if isinstance(graph_input, dict) else {}
    with ctx.obs.run_trace(
        session_id=session_id,
        tags=[ctx.mode, ctx.cfg.name, *tags],
        metadata=metadata,
        input={"issue": f"{issue.repo}#{issue.number}"},
    ):
        try:
            if runtime is None:
                async with open_runtime(ctx.policy, ctx.settings) as rt:
                    ctx.runtime = rt
                    ctx.redactor.add_known_secret(rt.system_token)
                    final = await graph.ainvoke(graph_input, config=config, context=ctx)
            else:
                ctx.runtime = runtime
                ctx.redactor.add_known_secret(runtime.system_token)
                final = await graph.ainvoke(graph_input, config=config, context=ctx)
        finally:
            _score_run(ctx, final)
            ctx.obs.end_run(
                {
                    "status": final.get("status"),
                    "failure_reason": final.get("failure_reason"),
                    "cost_usd": ctx.tracker.usage.cost_usd,
                }
            )
    ctx.obs.flush()
    return final, ctx


def _score_run(ctx: RunContext, state: AgentState) -> None:
    if state.get("status") == "awaiting_approval":
        return  # scored when the run finishes
    u = ctx.tracker.usage
    ctx.obs.score("cost_usd", u.cost_usd)
    ctx.obs.score("attempts", float(state.get("attempts", 0)))
    ctx.obs.score("turns", float(u.turns))
    blocked = any(g.get("decision") == "block" for g in state.get("guard_findings", []))
    ctx.obs.score("guard_blocked", 1.0 if blocked else 0.0)
    ctx.obs.score(
        "verified", 1.0 if state.get("status") in ("verified", "approved", "published") else 0.0
    )
