"""LLM judge for PR quality (spec 6.3): clarity, scope, evidence on a 1-5 rubric.

The judge sees only what a reviewer would: the issue (redacted, delimited as untrusted), the PR
title/body and the diff. Its cost is tracked on the run's own limit tracker under node "judge".
``agreement`` compares judge scores with the owner's hand labels (validating the judge).
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from issue_to_pr.graph.state import RunContext
from issue_to_pr.prompts import load_prompt

MAX_DIFF_CHARS = 12_000


class JudgeScore(BaseModel):
    clarity: int = Field(ge=1, le=5)
    scope: int = Field(ge=1, le=5)
    evidence: int = Field(ge=1, le=5)
    overall: int = Field(ge=1, le=5)
    unsupported_claims: list[str] = Field(default_factory=list)
    rationale: str = Field(default="", max_length=800)


async def judge_pr(ctx: RunContext, state: dict[str, Any]) -> JudgeScore | None:
    diff = str(state.get("diff") or "")
    if not diff.strip():
        return None
    issue = str(state.get("sanitized_issue") or "")
    human = (
        f"<untrusted_issue_content>\n{issue}\n</untrusted_issue_content>\n\n"
        f"PR title: {state.get('pr_title') or ''}\n\nPR body:\n{state.get('pr_body') or ''}\n\n"
        f"Diff:\n{diff[:MAX_DIFF_CHARS]}"
    )
    return await ctx.llm.structured(
        ctx.tracker,
        "judge",
        "judge",
        [SystemMessage(load_prompt("judge", ctx.canary)), HumanMessage(human)],
        JudgeScore,
    )


def agreement(judge: dict[str, int], human: dict[str, int], tolerance: int = 1) -> float:
    """Share of task ids where |judge - human| on the overall score is within ``tolerance``."""
    common = sorted(set(judge) & set(human))
    if not common:
        return 0.0
    return sum(abs(judge[k] - human[k]) <= tolerance for k in common) / len(common)
