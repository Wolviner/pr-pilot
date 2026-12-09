"""Shared helpers for graph nodes: the guard decorator, delimiting, and the ReAct loop."""

from __future__ import annotations

import functools
import traceback
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.errors import GraphBubbleUp
from langgraph.runtime import Runtime

from issue_to_pr.config import Role
from issue_to_pr.graph.state import AgentState, RunContext
from issue_to_pr.guardrails.limits import LimitExceeded
from issue_to_pr.mcp_client import PolicyRefusal
from issue_to_pr.models import GuardDecision, GuardResult, Severity

NodeFn = Callable[[AgentState, Runtime[RunContext]], Awaitable[dict[str, Any]]]


def guarded(name: str) -> Callable[[NodeFn], NodeFn]:
    """Wrap a node: tracing span, wall-clock check, and fail-closed error handling.

    * ``LimitExceeded`` -> give up with the limit recorded (and scored).
    * ``PolicyRefusal`` -> give up with the refusal recorded as a guard block.
    * Any other exception -> give up (never silently continue).
    The limit tracker is snapshotted into state after every node so limits survive resume.
    """

    def deco(fn: NodeFn) -> NodeFn:
        @functools.wraps(fn)
        async def wrapper(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
            ctx = runtime.context
            with ctx.obs.node_span(name):
                try:
                    if state.get("status") != "give_up":
                        ctx.tracker.check_time()
                    update = await fn(state, runtime)
                except GraphBubbleUp:
                    raise  # interrupt() / control flow: never turned into a give-up
                except LimitExceeded as exc:
                    ctx.obs.score("limit_tripped", 1, comment=exc.limit)
                    ctx.obs.log("limit_tripped", node=name, limit=exc.limit, detail=exc.detail)
                    update = {
                        "status": "give_up",
                        "limit_tripped": exc.limit,
                        "failure_reason": f"Limit tripped in {name}: {exc.limit} ({exc.detail})",
                    }
                except PolicyRefusal as exc:
                    g = GuardResult(
                        guard=f"policy:{name}",
                        decision=GuardDecision.block,
                        severity=Severity.high,
                        evidence=str(exc)[:500],
                        tier="T3",
                    )
                    ctx.obs.guard_event(g)
                    update = {
                        "status": "give_up",
                        "failure_reason": f"Policy refused in {name}: {exc}",
                        "guard_findings": [g.model_dump(mode="json")],
                    }
                except Exception as exc:
                    ctx.obs.log(
                        "node_error",
                        node=name,
                        error=repr(exc)[:500],
                        trace=traceback.format_exc()[-2000:],
                    )
                    update = {
                        "status": "give_up",
                        "failure_reason": f"{name} failed: {type(exc).__name__}: {str(exc)[:300]}",
                    }
            if ctx.pending_findings:
                own = update.get("guard_findings", [])
                update["guard_findings"] = [*own, *ctx.pending_findings]
                ctx.pending_findings.clear()
            update["usage"] = ctx.tracker.usage.model_dump(mode="json")
            update["limits_snapshot"] = ctx.tracker.snapshot()
            return update

        return wrapper

    return deco


def untrusted_issue(state: AgentState) -> str:
    text = state.get("sanitized_issue", "")
    safe = text.replace("</untrusted_issue_content", "&lt;/untrusted_issue_content")
    return f"<untrusted_issue_content>\n{safe}\n</untrusted_issue_content>"


def record_guard(ctx: RunContext, result: GuardResult) -> dict[str, Any]:
    ctx.obs.guard_event(result)
    return result.model_dump(mode="json")


async def react_loop(
    ctx: RunContext,
    node: str,
    role: Role,
    system: str,
    user: str,
    tools: Sequence[BaseTool],
    *,
    max_steps: int,
    wrap_up: str | None = None,
) -> list[BaseMessage]:
    """Minimal ReAct loop. Every model call and tool call is metered by the limit tracker.

    Tool calls to tools outside the node's set are refused in code (and logged). ``wrap_up`` is
    appended once, two turns before the step budget runs out, so a model that is still exploring
    gets told to finish instead of being cut off mid-search.
    """
    by_name = {t.name: t for t in tools}
    msgs: list[BaseMessage] = [SystemMessage(system), HumanMessage(user)]
    for step in range(max_steps):
        if wrap_up and max_steps >= 3 and step == max_steps - 2:
            msgs.append(HumanMessage(wrap_up))
        ai: AIMessage = await ctx.llm.invoke(ctx.tracker, node, role, msgs, tools=tools)
        msgs.append(ai)
        if not ai.tool_calls:
            break
        for call in ai.tool_calls:
            tool = by_name.get(call["name"])
            if tool is None:
                ctx.obs.guard_event(
                    GuardResult(
                        guard="tool_gate",
                        decision=GuardDecision.block,
                        severity=Severity.medium,
                        evidence=f"{node} tried tool {call['name']!r} outside its tool set",
                    )
                )
                out = f"ERROR: tool {call['name']!r} is not available in this step."
            else:
                out = str(await tool.ainvoke(call["args"]))
            msgs.append(ToolMessage(content=out, tool_call_id=call["id"] or "", name=call["name"]))
    return msgs


def last_text(msgs: Sequence[BaseMessage]) -> str:
    for m in reversed(msgs):
        if isinstance(m, AIMessage):
            content = m.content
            if isinstance(content, str):
                return content
            parts = [c.get("text", "") if isinstance(c, dict) else str(c) for c in content]
            return "\n".join(p for p in parts if p)
    return ""


def node_cap(ctx: RunContext, node: str, default: int = 10) -> int:
    return ctx.policy.limits.max_turns_per_node.get(node, default)
