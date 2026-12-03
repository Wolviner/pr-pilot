"""Approval gate (spec 7.8): decisions are validated in code; payload renders all 7 sections."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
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
    render_text,
    slugify,
    validate_decision,
)
from issue_to_pr.config import load_prices
from issue_to_pr.guardrails.limits import LimitExceeded, LimitTracker
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.models import utcnow

DIFF = (
    "diff --git a/pkg/ops.py b/pkg/ops.py\n--- a/pkg/ops.py\n+++ b/pkg/ops.py\n"
    "@@ -1,2 +1,2 @@\n-    return a * 10\n+    return a * 100\n context\n"
    "diff --git a/tests/test_new.py b/tests/test_new.py\nnew file mode 100644\n"
    "--- /dev/null\n+++ b/tests/test_new.py\n@@ -0,0 +1,2 @@\n+def test_x():\n+    pass\n"
)


def payload(t1: list[str] | None = None, expires_in_h: float = 24) -> ApprovalPayload:
    now = utcnow()
    return ApprovalPayload(
        run_id="r1",
        expires_at=now + timedelta(hours=expires_in_h),
        issue=IssueSection(repo="o/r", number=3, title="Percent is wrong", sanitized_body="x"),
        diff=DiffSection(
            diff=DIFF,
            diff_sha256=diff_sha(DIFF),
            files=diff_stats(DIFF),
            risk_tier="T1" if t1 else "T0",
            t1_reasons=t1 or [],
        ),
        tests=TestsSection(
            command="pytest", before={"passed": 10, "failed": 0}, after={"passed": 11, "failed": 0}
        ),
        findings=FindingsSection(),
        guardrails=GuardSection(),
        usage=UsageSection(
            cost_usd=0.01, tokens_in=1, tokens_out=1, turns=1, tool_calls=1, elapsed_s=1
        ),
        actions=ActionsSection(
            mode="eval",
            repo="o/r",
            branch="agent/issue-3-percent-is-wrong",
            files=["pkg/ops.py"],
            pr_title="Fix #3: Percent is wrong",
            dry_run=True,
        ),
    )


def test_diff_stats_and_slug() -> None:
    stats = {s["path"]: s for s in diff_stats(DIFF)}
    assert stats["pkg/ops.py"] == {"path": "pkg/ops.py", "added": 1, "removed": 1, "new": False}
    assert stats["tests/test_new.py"]["new"] and stats["tests/test_new.py"]["added"] == 2
    assert slugify("Percent() is WRONG!! for 1/4") == "percent-is-wrong-for-1-4"
    assert slugify("!!!") == "fix"


def test_approve_ok_without_t1() -> None:
    validate_decision(payload(), ApprovalDecision(action="approve", reviewer="me"))


def test_t1_reasons_need_explicit_ticks() -> None:
    p = payload(t1=["dependency file changed", "new test file"])
    with pytest.raises(DecisionRefused, match="tick"):
        validate_decision(p, ApprovalDecision(action="approve", reviewer="me"))
    with pytest.raises(DecisionRefused, match="dependency"):
        validate_decision(
            p, ApprovalDecision(action="approve", reviewer="me", t1_ticks=["new test file"])
        )
    validate_decision(
        p,
        ApprovalDecision(
            action="approve", reviewer="me", t1_ticks=["dependency file changed", "new test file"]
        ),
    )


def test_expired_approval_refused_but_reject_allowed() -> None:
    p = payload(expires_in_h=-1)
    with pytest.raises(DecisionRefused, match="expired"):
        validate_decision(p, ApprovalDecision(action="approve", reviewer="me"))
    with pytest.raises(DecisionRefused, match="expired"):
        validate_decision(p, ApprovalDecision(action="feedback", reviewer="me", feedback="x"))
    validate_decision(p, ApprovalDecision(action="reject", reviewer="me"))


def test_feedback_needs_text_and_reviewer_required() -> None:
    with pytest.raises(DecisionRefused):
        validate_decision(payload(), ApprovalDecision(action="feedback", reviewer="me"))
    with pytest.raises(ValidationError):
        ApprovalDecision(action="approve", reviewer="")
    with pytest.raises(ValidationError):
        ApprovalDecision.model_validate({"action": "merge", "reviewer": "me"})


def test_render_shows_all_seven_sections_and_t1() -> None:
    text = render_text(payload(t1=["dependency file changed"]))
    for n in range(1, 8):
        assert f"[{n}]" in text
    assert "T1 (needs --tick 'dependency file changed')" in text
    assert "DRY RUN" in text and "agent/issue-3-percent-is-wrong" in text
    assert "+    return a * 100" in text


def test_pause_not_counted_against_wall_clock() -> None:
    limits = load_policy().limits.model_copy(update={"max_wall_clock_s": 60})
    tracker = LimitTracker(limits=limits, prices=load_prices(), price_date=date(2026, 12, 3))
    tracker.usage.started_at = utcnow() - timedelta(hours=3)  # ran 10 s, then waited ~3 h
    with pytest.raises(LimitExceeded):
        tracker.check_time()
    tracker.exclude_pause(utcnow() - timedelta(hours=3) + timedelta(seconds=10))
    tracker.check_time()  # only the ~10 s of work counts
