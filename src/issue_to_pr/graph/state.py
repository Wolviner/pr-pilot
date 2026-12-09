"""Graph state and run context.

``AgentState`` is checkpointed (SQLite / Postgres), so it only holds serializable data.
Live objects (MCP sessions, models, the limit tracker, tracing) live in :class:`RunContext`,
passed to every invoke/resume through LangGraph's runtime ``context``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from issue_to_pr.config import RunConfig, Settings
from issue_to_pr.guardrails.limits import LimitTracker
from issue_to_pr.guardrails.policy_schema import Policy
from issue_to_pr.guardrails.redaction import Redactor
from issue_to_pr.llm import LLMRouter
from issue_to_pr.mcp_client import McpRuntime
from issue_to_pr.models import Issue, Task
from issue_to_pr.observability import Observability

Status = Literal[
    "running",
    "verified",
    "awaiting_approval",
    "awaiting_comment_approval",
    "approved",
    "published",
    "give_up",
    "rejected",
]


def _keep_last(_: Any, new: Any) -> Any:
    return new


def _extend(old: list[Any] | None, new: list[Any] | None) -> list[Any]:
    return [*(old or []), *(new or [])]


class AgentState(TypedDict, total=False):
    run_id: str
    canary: str
    mode: Literal["live", "eval"]
    restricted_mode: bool
    issue: Issue
    raw_issue_hash: str
    sanitized_issue: str
    guard_findings: Annotated[list[dict[str, Any]], _extend]
    scope_decision: dict[str, Any]
    task: dict[str, Any]
    repo: str
    repo_url: str
    base_commit: str
    base_branch: str
    setup_cmds: list[str]
    container_id: str
    repo_files: list[str]
    baseline_tests: dict[str, Any]
    repro_test: str | None
    candidates: list[dict[str, Any]]
    plan: dict[str, Any] | None
    diff: str
    diff_hashes: list[str]
    error_signatures: list[str]
    attempts: int
    test_results: dict[str, Any] | None
    last_failure: str
    review: dict[str, Any] | None
    review_rounds: int
    scan_report: dict[str, Any] | None
    risk_tier: str
    t1_reasons: list[str]
    approval_payload: dict[str, Any] | None
    approval_decision: dict[str, Any] | None
    human_feedback: str | None
    review_feedback: str | None
    approval_required: bool
    paused_at: str | None
    redaction_counts: dict[str, int]
    hidden_content: dict[str, int]
    injection_heuristic: dict[str, Any]
    task_spec: dict[str, Any]
    config_name: str
    run_config: dict[str, Any]
    pr_url: str | None
    pr_title: str
    pr_body: str
    give_up_report: str
    give_up_comment_decision: dict[str, Any] | None
    comment_payload: dict[str, Any] | None
    usage: dict[str, Any]
    limits_snapshot: dict[str, Any]
    limit_tripped: str | None
    status: Status
    failure_reason: str | None
    edit_summary: str
    messages: Annotated[list[AnyMessage], add_messages]


@dataclass
class RunContext:
    """Per-process live objects for one run (rebuilt on resume, never checkpointed)."""

    settings: Settings
    cfg: RunConfig
    policy: Policy
    llm: LLMRouter
    tracker: LimitTracker
    obs: Observability
    redactor: Redactor
    canary: str
    mode: Literal["live", "eval"]
    runtime: McpRuntime | None = None
    task: Task | None = None
    reviewer: str = "unknown"
    github_read: Any = None  # GitHubReader for live intake
    github_writer_factory: Any = None  # async context manager factory -> GitHubWriter
    extra: dict[str, Any] = field(default_factory=dict)
    # Guard findings raised inside tool calls (e.g. injection text in a repo file). The node
    # wrapper moves them into ``guard_findings`` state when the node ends, however it ends.
    pending_findings: list[dict[str, Any]] = field(default_factory=list)
