"""StateGraph wiring. Feature flags (reproduce, self_review, guardrails) come from config."""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from issue_to_pr.config import RunConfig
from issue_to_pr.graph.nodes.fix import (
    edit,
    localize,
    plan_fix,
    reproduce,
    route_after_verify,
    verify,
)
from issue_to_pr.graph.nodes.guard import input_guard, output_scan, scope_router
from issue_to_pr.graph.nodes.report import give_up_report
from issue_to_pr.graph.nodes.review import (
    draft_comment,
    give_up_comment,
    human_approval,
    open_pr,
    policy_gate,
    route_after_approval,
    route_after_cleanup,
    route_after_draft,
    route_after_gate,
    route_after_review,
    self_review,
)
from issue_to_pr.graph.nodes.workspace import cleanup, intake, setup_workspace
from issue_to_pr.graph.state import AgentState, RunContext


def _ok_or_give_up(next_node: str) -> Any:
    def route(state: AgentState) -> str:
        return "give_up_report" if state.get("status") == "give_up" else next_node

    return route


def build_graph(cfg: RunConfig, checkpointer: Any = None) -> Any:
    """Build the agent graph.

    Every node routes to ``give_up_report`` when it sets ``status=give_up`` (limits, policy
    refusals, errors), and every path ends in ``cleanup``.
    """
    # Typed as Any: LangGraph's add_node overloads don't model decorated async nodes.
    g: Any = StateGraph(AgentState, context_schema=RunContext)
    g.add_node("intake", intake)
    g.add_node("input_guard", input_guard)
    g.add_node("scope_router", scope_router)
    g.add_node("setup_workspace", setup_workspace)
    g.add_node("localize", localize)
    g.add_node("plan_fix", plan_fix)
    g.add_node("edit", edit)
    g.add_node("verify", verify)
    g.add_node("output_scan", output_scan)
    g.add_node("policy_gate", policy_gate)
    g.add_node("human_approval", human_approval)
    g.add_node("open_pr", open_pr)
    g.add_node("give_up_report", give_up_report)
    g.add_node("cleanup", cleanup)
    g.add_node("draft_comment", draft_comment)
    g.add_node("give_up_comment", give_up_comment)
    if cfg.features.reproduce:
        g.add_node("reproduce", reproduce)
    if cfg.features.self_review:
        g.add_node("self_review", self_review)

    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", _ok_or_give_up("input_guard"))
    g.add_conditional_edges("input_guard", _ok_or_give_up("scope_router"))
    g.add_conditional_edges("scope_router", _ok_or_give_up("setup_workspace"))
    g.add_conditional_edges("setup_workspace", _ok_or_give_up("localize"))
    after_localize = "reproduce" if cfg.features.reproduce else "plan_fix"
    g.add_conditional_edges("localize", _ok_or_give_up(after_localize))
    if cfg.features.reproduce:
        g.add_conditional_edges("reproduce", _ok_or_give_up("plan_fix"))
    g.add_conditional_edges("plan_fix", _ok_or_give_up("edit"))
    g.add_conditional_edges("edit", _ok_or_give_up("verify"))
    g.add_conditional_edges(
        "verify",
        route_after_verify,
        {
            "verified": "self_review" if cfg.features.self_review else "output_scan",
            "retry": "edit",
            "give_up": "give_up_report",
        },
    )
    if cfg.features.self_review:
        g.add_conditional_edges("self_review", route_after_review)
    g.add_conditional_edges("output_scan", _ok_or_give_up("policy_gate"))
    g.add_conditional_edges("policy_gate", route_after_gate)
    g.add_conditional_edges("human_approval", route_after_approval)
    g.add_conditional_edges("open_pr", _ok_or_give_up("cleanup"))
    g.add_edge("give_up_report", "cleanup")
    g.add_conditional_edges(
        "cleanup", route_after_cleanup, {"draft_comment": "draft_comment", "__end__": END}
    )
    g.add_conditional_edges(
        "draft_comment",
        route_after_draft,
        {"give_up_comment": "give_up_comment", "__end__": END},
    )
    g.add_edge("give_up_comment", END)
    return g.compile(checkpointer=checkpointer)
