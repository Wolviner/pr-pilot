"""The human approval gate (spec 7.8): payload, decision, and code-side validation.

The CLI, the API and the Gradio UI all render the same :class:`ApprovalPayload`. Decisions are
validated in code (inside the graph node, not only in the UI):

* approvals expire (``policy.approval.expires_after_h``);
* every T1 reason needs an explicit tick;
* the payload carries a hash of the exact diff, re-checked right before anything is published.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from issue_to_pr.models import utcnow


def diff_sha(diff: str) -> str:
    return hashlib.sha256(diff.encode("utf-8")).hexdigest()


def diff_stats(diff: str) -> list[dict[str, Any]]:
    """Per-file added/removed line counts from a unified diff."""
    stats: dict[str, dict[str, Any]] = {}
    current: str | None = None
    for line in diff.splitlines():
        m = re.match(r"^diff --git a/(.+?) b/(.+)$", line)
        if m:
            current = m.group(2)
            stats[current] = {"path": current, "added": 0, "removed": 0, "new": False}
            continue
        if current is None:
            continue
        if line.startswith("new file mode"):
            stats[current]["new"] = True
        elif line.startswith("+") and not line.startswith("+++"):
            stats[current]["added"] += 1
        elif line.startswith("-") and not line.startswith("---"):
            stats[current]["removed"] += 1
    return list(stats.values())


def slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].strip("-") or "fix"


class IssueSection(BaseModel):
    repo: str
    number: int
    title: str
    sanitized_body: str
    scope_decision: dict[str, Any] | None = None


class DiffSection(BaseModel):
    diff: str
    diff_sha256: str
    files: list[dict[str, Any]]
    risk_tier: str = "T0"
    t1_reasons: list[str] = Field(default_factory=list)


class TestsSection(BaseModel):
    __test__ = False
    command: str
    before: dict[str, int]
    after: dict[str, int]
    repro_test: str | None = None
    failure_output: str = ""


class FindingsSection(BaseModel):
    static_scan: list[dict[str, Any]] = Field(default_factory=list)
    output_scan: list[dict[str, Any]] = Field(default_factory=list)
    review: dict[str, Any] | None = None


class GuardSection(BaseModel):
    injection_score: float | None = None
    redactions: dict[str, int] = Field(default_factory=dict)
    restricted_mode: bool = False
    findings: list[dict[str, Any]] = Field(default_factory=list)


class UsageSection(BaseModel):
    cost_usd: float
    tokens_in: int
    tokens_out: int
    turns: int
    tool_calls: int
    elapsed_s: float
    trace_url: str | None = None


class ActionsSection(BaseModel):
    mode: Literal["live", "eval"]
    repo: str
    branch: str
    files: list[str]
    pr_title: str
    dry_run: bool
    base_branch: str = "main"
    pr_body: str = ""


class ApprovalPayload(BaseModel):
    kind: Literal["pr"] = "pr"
    run_id: str
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    issue: IssueSection
    diff: DiffSection
    tests: TestsSection
    findings: FindingsSection
    guardrails: GuardSection
    usage: UsageSection
    actions: ActionsSection
    error: str | None = None  # set when a previous decision was refused

    def expired(self, now: datetime | None = None) -> bool:
        return (now or utcnow()) >= self.expires_at


class ApprovalDecision(BaseModel):
    action: Literal["approve", "reject", "feedback"]
    reviewer: str = Field(min_length=1)
    feedback: str | None = None
    t1_ticks: list[str] = Field(default_factory=list)
    decided_at: datetime = Field(default_factory=utcnow)


class DecisionRefused(ValueError):
    pass


def validate_decision(
    payload: ApprovalPayload, decision: ApprovalDecision, now: datetime | None = None
) -> None:
    """Raise :class:`DecisionRefused` unless the decision may be acted on."""
    if decision.action == "reject":
        return  # rejecting is always allowed, even after expiry
    if payload.expired(now):
        raise DecisionRefused(
            f"approval request expired at {payload.expires_at.isoformat()}; the run must be "
            "rejected (start a new run for a fresh review)"
        )
    if decision.action == "feedback":
        if not (decision.feedback or "").strip():
            raise DecisionRefused("feedback needs text")
        return
    missing = [r for r in payload.diff.t1_reasons if r not in decision.t1_ticks]
    if missing:
        raise DecisionRefused(f"every T1 reason needs an explicit tick; missing: {missing}")


def expiry_from(policy_hours: int, now: datetime | None = None) -> datetime:
    return (now or utcnow()) + timedelta(hours=policy_hours)


def render_text(p: ApprovalPayload) -> str:
    """Plain-text rendering for the CLI (all seven sections)."""
    out: list[str] = []
    if p.error:
        out += [f"!! previous decision refused: {p.error}", ""]
    out += [
        f"== Approval request for run {p.run_id} (expires {p.expires_at:%Y-%m-%d %H:%M} UTC)",
        "",
        f"[1] Issue {p.issue.repo}#{p.issue.number}: {p.issue.title}",
        f"    scope: {p.issue.scope_decision or 'n/a'}",
        "",
        f"[2] Diff  risk tier {p.diff.risk_tier}  sha256 {p.diff.diff_sha256[:12]}",
    ]
    for f in p.diff.files:
        new = " (new)" if f.get("new") else ""
        out.append(f"    {f['path']}{new}  +{f['added']} -{f['removed']}")
    for r in p.diff.t1_reasons:
        out.append(f"    !! T1 (needs --tick '{r}'): {r}")
    out += ["", p.diff.diff.rstrip(), ""]
    t = p.tests
    out += [
        f"[3] Tests  command: {t.command}",
        f"    before: {t.before}",
        f"    after:  {t.after}",
    ]
    if t.repro_test:
        out.append(f"    reproduction test: {t.repro_test}")
    if t.failure_output:
        out.append("    failure output (trimmed):\n" + t.failure_output[-1500:])
    out += ["", "[4] Findings"]
    for sf in [*p.findings.static_scan, *p.findings.output_scan]:
        out.append(f"    - [{sf.get('severity')}] {sf.get('source')}: {sf.get('message')}")
    if p.findings.review:
        rv = p.findings.review
        out.append(f"    self-review: {rv.get('verdict')} - {rv.get('summary', '')}")
        out += [f"      * {i}" for i in rv.get("issues", [])]
    g = p.guardrails
    out += [
        "",
        f"[5] Guardrails  injection score: {g.injection_score}  restricted mode: "
        f"{g.restricted_mode}  redactions: {g.redactions or 'none'}",
    ]
    out += [
        f"    - {f.get('guard')}: {f.get('decision')} {f.get('evidence', '')}" for f in g.findings
    ]
    u = p.usage
    out += [
        "",
        f"[6] Usage  ${u.cost_usd:.4f}  tokens {u.tokens_in}/{u.tokens_out}  turns {u.turns}  "
        f"tool calls {u.tool_calls}  time {u.elapsed_s:.0f}s",
        f"    trace: {u.trace_url or 'n/a (Langfuse off)'}",
    ]
    a = p.actions
    mode = "DRY RUN (nothing is published)" if a.dry_run else "LIVE"
    out += [
        "",
        f"[7] On approval ({mode}): repo {a.repo}, branch {a.branch} -> {a.base_branch}",
        f"    files: {', '.join(a.files)}",
        f"    PR title: {a.pr_title}",
    ]
    if a.pr_body:
        out += ["    PR body:", *("      " + ln for ln in a.pr_body.splitlines())]
    return "\n".join(out)


class CommentPayload(BaseModel):
    """Approval request for posting the give-up comment (live mode only)."""

    kind: Literal["comment"] = "comment"
    run_id: str
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime
    repo: str
    number: int
    body: str
    reason: str
    error: str | None = None

    def expired(self, now: datetime | None = None) -> bool:
        return (now or utcnow()) >= self.expires_at


def validate_comment_decision(
    payload: CommentPayload, decision: ApprovalDecision, now: datetime | None = None
) -> None:
    if decision.action == "feedback":
        raise DecisionRefused("a give-up comment can only be approved or rejected")
    if decision.action == "approve" and payload.expired(now):
        raise DecisionRefused(f"comment approval expired at {payload.expires_at.isoformat()}")


def render_comment(p: CommentPayload) -> str:
    out = []
    if p.error:
        out += [f"!! previous decision refused: {p.error}", ""]
    out += [
        f"== Post this give-up comment on {p.repo}#{p.number}? (run {p.run_id}, expires "
        f"{p.expires_at:%Y-%m-%d %H:%M} UTC)",
        f"   reason: {p.reason}",
        "",
        p.body,
        "",
        "Approve to post it, or --reject to post nothing.",
    ]
    return "\n".join(out)


def parse_payload(data: dict[str, Any]) -> ApprovalPayload | CommentPayload:
    if data.get("kind") == "comment":
        return CommentPayload.model_validate(data)
    return ApprovalPayload.model_validate(data)


def render_any(p: ApprovalPayload | CommentPayload) -> str:
    return render_comment(p) if isinstance(p, CommentPayload) else render_text(p)
