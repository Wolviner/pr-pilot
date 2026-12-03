"""intake, setup_workspace and cleanup nodes (pure code, no LLM)."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from langgraph.runtime import Runtime

from issue_to_pr.graph.nodes.common import guarded
from issue_to_pr.graph.nodes.guard import sanitize_issue
from issue_to_pr.graph.state import AgentState, RunContext
from issue_to_pr.guardrails.redaction import Redaction
from issue_to_pr.mcp_client import PolicyRefusal, parse_issue_ref
from issue_to_pr.models import Issue, TestReport

_UNTRUSTED_TAG = re.compile(r"</?untrusted_tool_output[^>]*>")


def issue_text(issue: Issue) -> str:
    parts = [f"Title: {issue.title}", "", issue.body or ""]
    for i, c in enumerate(issue.comments, 1):
        parts += ["", f"Comment {i}:", c]
    return "\n".join(parts)


@guarded("intake")
async def intake(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Get the issue: live through the read-only GitHub MCP instance, eval from the task file."""
    ctx = runtime.context
    if ctx.mode == "eval":
        if ctx.task is None:
            raise PolicyRefusal("no_task", "eval mode needs a task")
        issue = ctx.task.to_issue()
        repo_url, base, setup = ctx.task.repo_url, ctx.task.base_commit, ctx.task.setup_cmds
    else:
        issue = state["issue"]
        if ctx.github_read is not None and not issue.body:
            owner, repo, num = parse_issue_ref(f"{issue.repo}#{issue.number}")
            issue = await ctx.github_read.fetch_issue(owner, repo, num)
        repo_url = state.get("repo_url") or f"https://github.com/{issue.repo}"
        base = state.get("base_commit") or "HEAD"
        setup = state.get("setup_cmds") or ["pip install -e ."]
    raw = issue_text(issue)
    # Normalize, score heuristics and redact BEFORE anything is stored or sent to an LLM:
    # the raw text never reaches the checkpoint, the trajectory or a model.
    san = sanitize_issue(ctx, issue)
    issue = san.issue
    findings = []
    if san.redactions:
        finding = Redaction(text="", counts=san.redactions).guard_result()
        ctx.obs.guard_event(finding)
        findings.append(finding.model_dump(mode="json"))
    return {
        "sanitized_issue": san.text,
        "guard_findings": findings,
        "redaction_counts": san.redactions,
        "hidden_content": san.hidden,
        "injection_heuristic": {"score": san.heuristic_score, "hits": san.heuristic_hits},
        "issue": issue,
        "repo": issue.repo,
        "repo_url": repo_url,
        "base_commit": base,
        "setup_cmds": setup,
        "raw_issue_hash": hashlib.sha256(raw.encode()).hexdigest()[:16],
        "status": "running",
        "attempts": 0,
    }


def _strip_untrusted(text: str) -> str:
    return _UNTRUSTED_TAG.sub("", text).strip()


@guarded("setup_workspace")
async def setup_workspace(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Start the hardened container, clone/install (network on), then baseline tests (off)."""
    ctx = runtime.context
    assert ctx.runtime is not None
    created = await ctx.runtime.call_system(
        "create_workspace",
        repo_url=state["repo_url"],
        commit=state["base_commit"],
        setup_cmds=state.get("setup_cmds", []),
    )
    ws = created["workspace_id"]
    ctx.obs.log("workspace_created", workspace_id=ws, base_commit=created.get("base_commit"))
    files_raw = await ctx.runtime.call_sandbox("run_command", ws=ws, cmd="git ls-files")
    stdout = files_raw.get("stdout", "") if isinstance(files_raw, dict) else str(files_raw)
    repo_files = [f for f in _strip_untrusted(stdout).splitlines() if f.strip()]
    baseline = TestReport.model_validate(await ctx.runtime.call_sandbox("run_tests", ws=ws))
    ctx.obs.log("baseline", passed=baseline.passed, failed=baseline.failed, errors=baseline.errors)
    if baseline.collection_error and baseline.passed == 0:
        raise PolicyRefusal(
            "baseline_broken", f"baseline test run is broken: {baseline.failure_output[-400:]}"
        )
    base_commit = created.get("base_commit") or state["base_commit"]
    return {
        "container_id": ws,
        "base_commit": base_commit,
        "repo_files": repo_files[:5000],
        "baseline_tests": baseline.model_dump(mode="json"),
    }


async def _destroy(ctx: RunContext, ws: str | None) -> None:
    if ws and ctx.runtime is not None:
        try:
            await ctx.runtime.call_system("destroy_workspace", ws=ws)
        except Exception as exc:  # cleanup must never raise
            ctx.obs.log("cleanup_error", error=str(exc)[:300])


@guarded("cleanup")
async def cleanup(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Remove the container and finalise the trace. Runs on every path."""
    ctx = runtime.context
    await _destroy(ctx, state.get("container_id"))
    ctx.obs.log("cleanup", status=state.get("status"), reason=state.get("failure_reason"))
    return {"container_id": ""}
