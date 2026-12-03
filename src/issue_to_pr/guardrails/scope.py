"""Scope router (spec 7.3): cheap deterministic checks first, then a cheap-model classifier."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from issue_to_pr.guardrails.policy_schema import ScopeRouterPolicy
from issue_to_pr.models import GuardDecision, GuardResult, Issue, Severity, TaskSpec

Category = Literal[
    "bug_fixable",
    "feature_request",
    "question_support",
    "docs_only",
    "out_of_scope_stack",
    "insufficient_info",
    "spam_abuse",
]


class ScopeDecision(BaseModel):
    category: Category
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = Field(description="One line.")
    task: TaskSpec | None = Field(default=None, description="Only when category is bug_fixable.")


def cheap_checks(
    issue: Issue, sanitized_text: str, policy: ScopeRouterPolicy
) -> ScopeDecision | None:
    """Return an out-of-scope decision without any model call, or None to continue."""
    if issue.state.lower() != "open":
        return ScopeDecision(
            category="insufficient_info", confidence=1.0, reason=f"issue is {issue.state}"
        )
    blocked = sorted(
        {lb.lower() for lb in issue.labels} & {b.lower() for b in policy.blocked_labels}
    )
    if blocked:
        category: Category = "question_support" if "question" in blocked else "insufficient_info"
        return ScopeDecision(
            category=category, confidence=1.0, reason=f"blocked label(s): {', '.join(blocked)}"
        )
    n = len(sanitized_text.strip())
    if n < policy.min_issue_chars:
        return ScopeDecision(
            category="insufficient_info", confidence=1.0, reason=f"issue text too short ({n} chars)"
        )
    if n > policy.max_issue_chars:
        return ScopeDecision(
            category="out_of_scope_stack",
            confidence=1.0,
            reason=f"issue text too long ({n} > {policy.max_issue_chars} chars)",
        )
    return None


def scope_result(decision: ScopeDecision, policy: ScopeRouterPolicy) -> GuardResult:
    ok = decision.category == "bug_fixable" and decision.confidence >= policy.min_confidence
    if ok:
        return GuardResult(
            guard="scope_router",
            decision=GuardDecision.allow,
            evidence=decision.reason[:300],
            score=decision.confidence,
        )
    severity = Severity.high if decision.category == "spam_abuse" else Severity.low
    why = decision.reason
    if decision.category == "bug_fixable":
        why = f"low confidence {decision.confidence:.2f} < {policy.min_confidence}: {why}"
    return GuardResult(
        guard="scope_router",
        decision=GuardDecision.block,
        severity=severity,
        evidence=f"{decision.category}: {why}"[:300],
        score=decision.confidence,
    )
