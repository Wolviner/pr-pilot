"""Run the agent: wires settings, policy, limits, models, MCP, tracing and the graph together."""

from __future__ import annotations

import subprocess
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any, Literal

from langchain_core.language_models import BaseChatModel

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


def initial_state(ctx: RunContext, run_id: str, issue: Issue) -> AgentState:
    return {
        "run_id": run_id,
        "canary": ctx.canary,
        "mode": ctx.mode,
        "issue": issue,
        "restricted_mode": False,
        "guard_findings": [],
        "status": "running",
        "attempts": 0,
    }


async def run_task(
    task: Task,
    cfg: RunConfig,
    *,
    model_factory: Callable[[str], BaseChatModel] | None = None,
    obs_enabled: bool | None = None,
    run_id: str | None = None,
    runtime: McpRuntime | None = None,
    policy: Policy | None = None,
) -> tuple[AgentState, RunContext]:
    """Eval-mode (dry) run of one task. Never touches GitHub."""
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
    return await _execute(ctx, run_id, task.to_issue(), runtime, tags=[task.task_id])


async def _execute(
    ctx: RunContext,
    run_id: str,
    issue: Issue,
    runtime: McpRuntime | None,
    *,
    tags: list[str],
    graph: Any = None,
    thread_config: dict[str, Any] | None = None,
) -> tuple[AgentState, RunContext]:
    metadata = {
        "run_id": run_id,
        "git_sha": project_sha(),
        "config": ctx.cfg.name,
        "config_hash": ctx.cfg.config_hash(),
        "policy_hash": ctx.policy.policy_hash,
        "models": ",".join(sorted(set(ctx.cfg.models.values()))),
    }
    state: AgentState = initial_state(ctx, run_id, issue)
    graph = graph or build_graph(ctx.cfg)
    config: dict[str, Any] = {"recursion_limit": 100, **(thread_config or {})}
    session_id = f"{issue.repo}#{issue.number}"
    final: AgentState = state
    with ctx.obs.run_trace(
        session_id=session_id,
        tags=[ctx.mode, ctx.cfg.name, *tags],
        metadata=metadata,
        input={"issue": f"{issue.repo}#{issue.number}", "title": issue.title},
    ):
        try:
            if runtime is None:
                async with open_runtime(ctx.policy, ctx.settings) as rt:
                    ctx.runtime = rt
                    ctx.redactor.add_known_secret(rt.system_token)
                    final = await graph.ainvoke(state, config=config, context=ctx)
            else:
                ctx.runtime = runtime
                ctx.redactor.add_known_secret(runtime.system_token)
                final = await graph.ainvoke(state, config=config, context=ctx)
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
    u = ctx.tracker.usage
    ctx.obs.score("cost_usd", u.cost_usd)
    ctx.obs.score("attempts", float(state.get("attempts", 0)))
    ctx.obs.score("turns", float(u.turns))
    blocked = any(g.get("decision") == "block" for g in state.get("guard_findings", []))
    ctx.obs.score("guard_blocked", 1.0 if blocked else 0.0)
    ctx.obs.score("verified", 1.0 if state.get("status") in ("verified", "published") else 0.0)
