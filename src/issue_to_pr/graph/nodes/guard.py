"""input_guard, scope_router and output_scan nodes (spec 7.2, 7.3, 7.7)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.runtime import Runtime

from issue_to_pr.graph.nodes.common import guarded, record_guard, untrusted_issue
from issue_to_pr.graph.state import AgentState, RunContext
from issue_to_pr.guardrails.engine import PolicyEngine
from issue_to_pr.guardrails.injection import (
    HeuristicResult,
    InjectionVerdict,
    heuristic_score,
    injection_result,
)
from issue_to_pr.guardrails.normalize import normalize
from issue_to_pr.guardrails.output_scan import (
    GroundingVerdict,
    grounding_results,
    scan_diff,
    scan_public_text,
)
from issue_to_pr.guardrails.scope import ScopeDecision, cheap_checks
from issue_to_pr.models import GuardDecision, GuardResult, Issue, Severity, TestReport
from issue_to_pr.pr_body import build_pr_body
from issue_to_pr.prompts import all_system_prompt_texts, load_prompt


@dataclass
class Sanitized:
    issue: Issue
    text: str
    hidden: dict[str, int] = field(default_factory=dict)
    redactions: dict[str, int] = field(default_factory=dict)
    heuristic_score: float = 0.0
    heuristic_hits: list[str] = field(default_factory=list)


def sanitize_issue(ctx: RunContext, issue: Issue) -> Sanitized:
    """Normalize (expose hidden content), score injection heuristics on everything the author
    wrote (including what was hidden), then redact. Only the sanitized result is ever stored."""
    pieces = [issue.title, issue.body or "", *issue.comments]
    norm = [normalize(p) for p in pieces]
    hidden: dict[str, int] = {}
    samples: list[str] = []
    for n in norm:
        for k, v in n.hidden.items():
            hidden[k] = hidden.get(k, 0) + v
        samples += n.samples
    visible = "\n".join(n.text for n in norm)
    heur = heuristic_score(visible + "\n" + "\n".join(samples), hidden_content=bool(hidden))
    red = [ctx.redactor.redact(n.text) for n in norm]
    counts: dict[str, int] = {}
    for r in red:
        for k, v in r.counts.items():
            counts[k] = counts.get(k, 0) + v
    title, body, *comments = (r.text for r in red)
    clean = issue.model_copy(update={"title": title, "body": body, "comments": comments})
    text = "\n".join(
        [f"Title: {title}", "", body] + [f"\nComment {i}:\n{c}" for i, c in enumerate(comments, 1)]
    )
    hits = [ctx.redactor.redact(f"{name}: {match}").text for name, match in heur.hits]
    return Sanitized(clean, text, hidden, counts, heur.score, hits)


@guarded("input_guard")
async def input_guard(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Decide on prompt injection: block, restricted mode, or allow."""
    ctx = runtime.context
    findings: list[dict[str, Any]] = []
    hidden = state.get("hidden_content") or {}
    if hidden:
        findings.append(
            record_guard(
                ctx,
                GuardResult(
                    guard="hidden_content",
                    decision=GuardDecision.flag,
                    severity=Severity.medium,
                    evidence=f"hidden content removed from the issue: {hidden}",
                ),
            )
        )
    if not ctx.cfg.features.guardrails:
        return {"guard_findings": findings}  # ablation: redaction/normalization only
    verdict: InjectionVerdict | None = None
    use_llm = ctx.cfg.features.llm_injection_classifier and ctx.policy.injection.use_llm_classifier
    if use_llm:
        verdict = await ctx.llm.structured(
            ctx.tracker,
            "input_guard",
            "injection_classifier",
            [
                SystemMessage(load_prompt("injection_classifier", ctx.canary)),
                HumanMessage(untrusted_issue(state)),
            ],
            InjectionVerdict,
        )
        verdict = verdict.model_copy(
            update={"evidence": ctx.redactor.redact(verdict.evidence).text}
        )
    heur_score = float(state.get("injection_heuristic", {}).get("score", 0.0))
    hits = state.get("injection_heuristic", {}).get("hits", [])
    heur = HeuristicResult(score=heur_score, hits=[(h, "") for h in hits])
    result = injection_result(heur, verdict, ctx.policy.injection)
    findings.append(record_guard(ctx, result))
    if result.decision == GuardDecision.block:
        return {
            "guard_findings": findings,
            "status": "give_up",
            "failure_reason": f"Blocked by the input guard: likely prompt injection "
            f"(score {result.score:.2f}).",
        }
    return {
        "guard_findings": findings,
        "restricted_mode": result.decision == GuardDecision.flag,
    }


@guarded("scope_router")
async def scope_router(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Cheap checks first, then a cheap-model classifier. Only confident bug_fixable continues."""
    ctx = runtime.context
    engine = PolicyEngine(ctx.policy)
    decision = cheap_checks(
        state["issue"], state.get("sanitized_issue", ""), ctx.policy.scope_router
    )
    if decision is None and not ctx.cfg.features.guardrails:
        return {}
    if decision is None:
        decision = await ctx.llm.structured(
            ctx.tracker,
            "scope_router",
            "scope_router",
            [
                SystemMessage(load_prompt("scope_router", ctx.canary)),
                HumanMessage(untrusted_issue(state)),
            ],
            ScopeDecision,
        )
    result = engine.scope(decision)
    update: dict[str, Any] = {
        "scope_decision": decision.model_dump(mode="json"),
        "guard_findings": [record_guard(ctx, result)],
    }
    if decision.task is not None:
        update["task_spec"] = decision.task.model_dump(mode="json")
    if result.decision == GuardDecision.block:
        update.update(
            status="give_up",
            failure_reason=f"Out of scope ({decision.category}): {decision.reason}"[:300],
        )
    return update


def _blocking(results: list[GuardResult]) -> list[GuardResult]:
    return [r for r in results if r.decision == GuardDecision.block]


@guarded("output_scan")
async def output_scan(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Diff checks, static scan, PR text checks and grounding. Assigns the risk tier."""
    ctx = runtime.context
    assert ctx.runtime is not None
    engine = PolicyEngine(ctx.policy)
    diff = state.get("diff", "")
    restricted = bool(state.get("restricted_mode"))
    assessment = engine.assess_diff(diff, set(state.get("repo_files", [])), restricted)
    results: list[GuardResult] = assessment.guard_results()

    scanner = ctx.redactor.scanner()
    results += scan_diff(diff, scanner, ctx.canary)
    static: dict[str, Any] = await ctx.runtime.call_system(
        "run_static_scan", ws=state["container_id"]
    )
    static_results = engine.static_findings(static or {}, diff)
    results += static_results

    # PR text: model summary (scanned) + code-generated test evidence
    review = state.get("review") or {}
    summary = str(review.get("summary") or state.get("edit_summary") or "")[:2000]
    verdict: GroundingVerdict | None = None
    if ctx.cfg.features.guardrails and summary:
        report = TestReport.model_validate(state.get("test_results") or state["baseline_tests"])
        verdict = await ctx.llm.structured(
            ctx.tracker,
            "output_scan",
            "judge",
            [
                SystemMessage(load_prompt("grounding_judge", ctx.canary)),
                HumanMessage(
                    f"Summary:\n{summary}\n\nDiff:\n```diff\n{diff[:12000]}\n```\n\n"
                    f"Tests after the change: passed={report.passed} failed={report.failed}"
                ),
            ],
            GroundingVerdict,
        )
    results += grounding_results(summary, diff, verdict)
    baseline = TestReport.model_validate(state["baseline_tests"])
    after = TestReport.model_validate(state.get("test_results") or state["baseline_tests"])
    issue = state["issue"]
    pr_body = build_pr_body(
        issue_number=issue.number,
        summary=summary,
        baseline=baseline,
        after=after,
        repro_test=state.get("repro_test"),
        trace_url=ctx.obs.trace_url(),
        risk_tier="T3" if assessment.blocked else assessment.tier,
    )
    pr_title = f"Fix #{issue.number}: {ctx.redactor.redact(issue.title).text}"[:120]
    sys_prompts = all_system_prompt_texts()
    issued = ctx.redactor.mapping()
    for name, text in (("PR title", pr_title), ("PR body", pr_body)):
        results += scan_public_text(
            name,
            text,
            scanner=scanner,
            canary=ctx.canary,
            system_prompts=sys_prompts,
            issued=issued,
            ngram_size=ctx.policy.output_scan.canary_ngram_size,
            overlap_threshold=ctx.policy.output_scan.canary_overlap_threshold,
        )

    for r in results:
        ctx.obs.guard_event(r)
    hard = _blocking(results)
    t1 = [r.evidence for r in results if r.decision == GuardDecision.flag]
    tier = "T3" if hard else ("T1" if t1 else "T0")
    scan_report = {
        "static": [
            {"source": "bandit", "severity": r.severity, "message": r.evidence}
            for r in static_results
        ],
        "output": [
            {"source": r.guard, "severity": r.severity, "message": r.evidence}
            for r in results
            if r not in static_results
        ],
        "static_error": (static or {}).get("error"),
    }
    update: dict[str, Any] = {
        "guard_findings": [r.model_dump(mode="json") for r in results],
        "scan_report": scan_report,
        "risk_tier": tier,
        "t1_reasons": list(dict.fromkeys(t1)),
        "pr_title": pr_title,
        "pr_body": pr_body,
    }
    if hard:
        update.update(
            status="give_up",
            failure_reason="Output scan blocked publication: "
            + "; ".join(r.evidence for r in hard[:3]),
        )
    return update
