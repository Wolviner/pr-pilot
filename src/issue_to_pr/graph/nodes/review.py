"""self_review, policy_gate, human_approval, open_pr and the live give-up comment nodes."""

from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import ValidationError

from issue_to_pr.approval import (
    ActionsSection,
    ApprovalDecision,
    ApprovalPayload,
    CommentPayload,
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
    validate_comment_decision,
    validate_decision,
)
from issue_to_pr.graph.nodes.common import guarded, untrusted_issue
from issue_to_pr.graph.state import AgentState, RunContext
from issue_to_pr.guardrails.output_scan import scan_public_text
from issue_to_pr.models import GuardDecision, Review, TestReport, utcnow
from issue_to_pr.prompts import all_system_prompt_texts, load_prompt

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
            base_branch=state.get("base_branch") or "main",
            pr_body=state.get("pr_body", ""),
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
    return await _publish(ctx, state, payload)


def _give_up(reason: str) -> dict[str, Any]:
    return {"status": "give_up", "failure_reason": reason}


async def _publish(ctx: RunContext, state: AgentState, payload: ApprovalPayload) -> dict[str, Any]:
    """Deterministic publishing (no LLM): branch, push the exact approved files, open the PR.

    Re-checked right before the calls: the base branch has not moved since the workspace was
    cloned, the exported files are exactly the approved list, and nothing is deleted. The
    writer itself re-checks the repo allowlist, the ``agent/`` prefix and protected paths.
    """
    assert ctx.runtime is not None
    a = payload.actions
    owner, repo = a.repo.split("/", 1)
    if ctx.github_read is None or ctx.github_writer_factory is None:
        return _give_up("live publishing needs the GitHub reader and writer")
    head = await ctx.github_read.branch_head(owner, repo, a.base_branch)
    if head is None:
        return _give_up(f"could not verify the head of {a.repo}@{a.base_branch}; not publishing")
    if head != state.get("base_commit"):
        return _give_up(
            f"{a.base_branch} moved since the workspace was created "
            f"({str(state.get('base_commit'))[:7]} -> {head[:7]}); start a new run"
        )
    exported = await ctx.runtime.call_system("export_changes", ws=state["container_id"])
    files = exported.get("files", [])
    if any(f["status"] == "D" for f in files):
        return _give_up("the change deletes files, which live publishing does not support")
    if sorted(f["path"] for f in files) != sorted(a.files):
        return _give_up("the workspace files differ from the approved file list")
    issue_number = payload.issue.number
    message = f"fix: {a.pr_title} (#{issue_number})"[:200]
    async with ctx.github_writer_factory() as writer:
        await writer.create_branch(owner, repo, a.branch, a.base_branch)
        await writer.push_files(
            owner,
            repo,
            a.branch,
            [{"path": f["path"], "content": f["content"]} for f in files],
            message,
        )
        pr = await writer.create_pull_request(
            owner, repo, a.branch, a.base_branch, a.pr_title, a.pr_body
        )
    url = _pr_url(pr)
    ctx.obs.log("pr_opened", repo=a.repo, branch=a.branch, url=url)
    return {"status": "published", "pr_url": url}


def _pr_url(pr: Any) -> str | None:
    if isinstance(pr, str):
        try:
            pr = json.loads(pr)
        except json.JSONDecodeError:
            m = re.search(r"https://github\.com/\S+/pull/\d+", pr)
            return m.group(0) if m else None
    if isinstance(pr, dict):
        return pr.get("html_url") or pr.get("url")
    return None


@guarded("draft_comment")
async def draft_comment(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Live mode: prepare the give-up comment for approval (scanned like any public text)."""
    ctx = runtime.context
    issue = state["issue"]
    body = state.get("give_up_report", "")
    hard = [
        r
        for r in scan_public_text(
            "give-up comment",
            body,
            scanner=ctx.redactor.scanner(),
            canary=ctx.canary,
            system_prompts=all_system_prompt_texts(),
            issued=ctx.redactor.mapping(),
            ngram_size=ctx.policy.output_scan.canary_ngram_size,
            overlap_threshold=ctx.policy.output_scan.canary_overlap_threshold,
        )
        if r.decision == GuardDecision.block
    ]
    if hard:
        for r in hard:
            ctx.obs.guard_event(r)
        return {"give_up_comment_decision": {"action": "skipped", "reason": hard[0].evidence}}
    payload = CommentPayload(
        run_id=state["run_id"],
        expires_at=expiry_from(ctx.policy.approval.expires_after_h),
        repo=issue.repo,
        number=issue.number,
        body=body,
        reason=str(state.get("failure_reason") or ""),
    )
    return {
        "comment_payload": payload.model_dump(mode="json"),
        "status": "awaiting_comment_approval",
        "paused_at": utcnow().isoformat(),
    }


def route_after_cleanup(state: AgentState) -> str:
    live_give_up = state.get("mode") == "live" and state.get("approval_required")
    human_rejected = (state.get("approval_decision") or {}).get("action") == "reject"
    if (
        live_give_up
        and not human_rejected
        and state.get("give_up_report")
        and not state.get("give_up_comment_decision")
    ):
        return "draft_comment"
    return "__end__"


def route_after_draft(state: AgentState) -> str:
    return "give_up_comment" if state.get("comment_payload") else "__end__"


@guarded("give_up_comment")
async def give_up_comment(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """``interrupt()`` for the give-up comment; post it only on approval (T2 action)."""
    ctx = runtime.context
    payload = CommentPayload.model_validate(state["comment_payload"])
    decision: ApprovalDecision | None = None
    for _ in range(MAX_INVALID_DECISIONS):
        raw = interrupt(payload.model_dump(mode="json"))
        try:
            decision = ApprovalDecision.model_validate(raw)
            validate_comment_decision(payload, decision)
            break
        except (ValidationError, DecisionRefused) as exc:
            decision = None
            payload = payload.model_copy(update={"error": str(exc).splitlines()[0][:300]})
    record = decision.model_dump(mode="json") if decision else {"action": "invalid"}
    ctx.obs.log("comment_decision", **record)
    update: dict[str, Any] = {
        "give_up_comment_decision": record,
        "status": "give_up",
        "paused_at": None,
    }
    if decision is None or decision.action != "approve":
        return update
    if ctx.github_writer_factory is None:
        update["failure_reason"] = f"{state.get('failure_reason')} (comment not posted: no writer)"
        return update
    owner, repo = payload.repo.split("/", 1)
    async with ctx.github_writer_factory() as writer:
        await writer.add_issue_comment(owner, repo, payload.number, payload.body)
    ctx.obs.log("comment_posted", repo=payload.repo, number=payload.number)
    return update
