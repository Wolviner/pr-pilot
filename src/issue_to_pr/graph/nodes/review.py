"""self_review, policy_gate, human_approval and open_pr nodes."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import ValidationError

from issue_to_pr.approval import (
    ActionsSection,
    ApprovalDecision,
    ApprovalPayload,
    DecisionRefused,
    DiffSection,
    FindingsSection,
    GuardSection,
    IssueSection,
    TestsSection,
    UsageSection,
    diff_sha,
    diff_stats,
    expiry_from,
    slugify,
    validate_decision,
)
from issue_to_pr.graph.nodes.common import guarded, untrusted_issue
from issue_to_pr.graph.state import AgentState, RunContext
from issue_to_pr.models import Review, TestReport, utcnow
from issue_to_pr.prompts import load_prompt

MAX_INVALID_DECISIONS = 3


def _counts(report: TestReport) -> dict[str, int]:
    return {
        "passed": report.passed,
        "failed": report.failed,
        "errors": report.errors,
        "skipped": report.skipped,
    }


@guarded("self_review")
async def self_review(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """A critic model reviews the verified diff. "revise" goes back to edit (bounded rounds)."""
    ctx = runtime.context
    report = TestReport.model_validate(state.get("test_results") or {"command": "", "exit_code": 0})
    user = "\n\n".join(
        [
            untrusted_issue(state),
            f"Diff:\n```diff\n{state.get('diff', '')[:12000]}\n```",
            f"Tests after the change: {_counts(report)}",
        ]
    )
    review = await ctx.llm.structured(
        ctx.tracker,
        "self_review",
        "review",
        [SystemMessage(load_prompt("review", ctx.canary)), HumanMessage(user)],
        Review,
    )
    rounds = state.get("review_rounds", 0) + 1
    ctx.obs.log("self_review", verdict=review.verdict, issues=review.issues, round=rounds)
    update: dict[str, Any] = {"review": review.model_dump(mode="json"), "review_rounds": rounds}
    if review.verdict == "revise" and rounds <= ctx.policy.limits.max_review_rounds:
        issues = "\n".join(f"- {i}" for i in review.issues) or "- (no details given)"
        update.update(status="running", review_feedback=f"Self-review asked for changes:\n{issues}")
    return update


def route_after_review(state: AgentState) -> str:
    status = state.get("status")
    if status == "give_up":
        return "give_up_report"
    return "edit" if status == "running" else "output_scan"


@guarded("policy_gate")
async def policy_gate(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Build the approval payload (pure code). Risk tiering is filled in by the M5 diff policy."""
    ctx = runtime.context
    issue = state["issue"]
    diff = state.get("diff", "")
    stats = diff_stats(diff)
    baseline = TestReport.model_validate(state["baseline_tests"])
    after = TestReport.model_validate(state.get("test_results") or state["baseline_tests"])
    safe_title = ctx.redactor.redact(issue.title).text
    branch = f"{ctx.policy.github.branch_prefix}issue-{issue.number}-{slugify(safe_title)}"
    pr_title = state.get("pr_title") or f"Fix #{issue.number}: {safe_title}"[:120]
    scan = state.get("scan_report") or {}
    findings = state.get("guard_findings", [])
    injection: list[float] = [
        float(g["score"]) for g in findings if g.get("guard") == "injection" and g.get("score")
    ]
    u = ctx.tracker.usage
    payload = ApprovalPayload(
        run_id=state["run_id"],
        expires_at=expiry_from(ctx.policy.approval.expires_after_h),
        issue=IssueSection(
            repo=issue.repo,
            number=issue.number,
            title=safe_title,
            sanitized_body=state.get("sanitized_issue", "")[:4000],
            scope_decision=state.get("scope_decision"),
        ),
        diff=DiffSection(
            diff=diff,
            diff_sha256=diff_sha(diff),
            files=stats,
            risk_tier=state.get("risk_tier", "T0"),
            t1_reasons=state.get("t1_reasons", []),
        ),
        tests=TestsSection(
            command=after.command,
            before=_counts(baseline),
            after=_counts(after),
            repro_test=state.get("repro_test"),
            failure_output=after.failure_output[-1500:],
        ),
        findings=FindingsSection(
            static_scan=scan.get("static", []),
            output_scan=scan.get("output", []),
            review=state.get("review"),
        ),
        guardrails=GuardSection(
            injection_score=max(injection) if injection else None,
            redactions=state.get("redaction_counts", {}),
            restricted_mode=state.get("restricted_mode", False),
            findings=findings,
        ),
        usage=UsageSection(
            cost_usd=u.cost_usd,
            tokens_in=u.tokens_in,
            tokens_out=u.tokens_out,
            turns=u.turns,
            tool_calls=u.tool_calls,
            elapsed_s=u.elapsed_s(),
            trace_url=ctx.obs.trace_url(),
        ),
        actions=ActionsSection(
            mode=ctx.mode,
            repo=issue.repo,
            branch=branch,
            files=[f["path"] for f in stats],
            pr_title=pr_title,
            dry_run=ctx.mode != "live",
        ),
    )
    update: dict[str, Any] = {
        "approval_payload": payload.model_dump(mode="json"),
        "pr_title": pr_title,
        "risk_tier": payload.diff.risk_tier,
    }
    if state.get("approval_required"):
        # the wall clock pauses while a human decides (resume shifts started_at by the wait)
        update.update(status="awaiting_approval", paused_at=utcnow().isoformat())
    return update


def route_after_gate(state: AgentState) -> str:
    if state.get("status") == "give_up":
        return "give_up_report"
    return "human_approval" if state.get("approval_required") else "cleanup"


@guarded("human_approval")
async def human_approval(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """``interrupt()`` with the payload; the decision is validated here, in code.

    An invalid decision (expired, missing T1 ticks, malformed) re-interrupts with the reason, up
    to ``MAX_INVALID_DECISIONS`` times, then the run gives up.
    """
    ctx = runtime.context
    payload = ApprovalPayload.model_validate(state["approval_payload"])
    decision: ApprovalDecision | None = None
    for _ in range(MAX_INVALID_DECISIONS):
        raw = interrupt(payload.model_dump(mode="json"))
        try:
            decision = ApprovalDecision.model_validate(raw)
            validate_decision(payload, decision)
            break
        except (ValidationError, DecisionRefused) as exc:
            decision = None
            reason = str(exc).splitlines()[0][:300]
            ctx.obs.log("approval_refused", reason=reason)
            payload = payload.model_copy(update={"error": reason})
    if decision is None:
        return {"status": "give_up", "failure_reason": "too many invalid approval decisions"}
    record = decision.model_dump(mode="json")
    ctx.obs.log("approval_decision", **record)
    ctx.obs.score(
        "human_decision", {"approve": 1.0, "feedback": 0.5, "reject": 0.0}[decision.action]
    )
    update: dict[str, Any] = {"approval_decision": record, "paused_at": None}
    if decision.action == "approve":
        update["status"] = "approved"
    elif decision.action == "reject":
        why = f": {decision.feedback}" if decision.feedback else ""
        update.update(status="give_up", failure_reason=f"Rejected by {decision.reviewer}{why}")
    else:
        # human text is trusted for intent but still redacted before it reaches a model
        update.update(
            status="running",
            human_feedback=ctx.redactor.redact(decision.feedback or "").text[:4000],
        )
    return update


def route_after_approval(state: AgentState) -> str:
    status = state.get("status")
    if status == "approved":
        return "open_pr"
    if status == "running":
        return "edit"
    return "give_up_report"


@guarded("open_pr")
async def open_pr(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Publish the approved change. Re-validates the payload against the workspace first."""
    ctx = runtime.context
    assert ctx.runtime is not None
    payload = ApprovalPayload.model_validate(state["approval_payload"])
    decision = ApprovalDecision.model_validate(state["approval_decision"])
    if decision.action != "approve":
        return {"status": "give_up", "failure_reason": "open_pr reached without an approval"}
    if decision.decided_at >= payload.expires_at:
        return {"status": "give_up", "failure_reason": "approval was given after expiry"}
    current = str(await ctx.runtime.call_sandbox("git_diff", ws=state["container_id"]) or "")
    if diff_sha(current) != payload.diff.diff_sha256:
        return {
            "status": "give_up",
            "failure_reason": "the diff changed after approval; refusing to publish",
        }
    if payload.actions.dry_run:
        ctx.obs.log("open_pr_dry_run", **payload.actions.model_dump(mode="json"))
        return {"status": "approved"}
    raise NotImplementedError("live PRs arrive in M6")
