"""localize, plan_fix, reproduce, edit and verify nodes."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage
from langgraph.runtime import Runtime

from issue_to_pr.graph.nodes.common import (
    guarded,
    last_text,
    node_cap,
    react_loop,
    record_guard,
    untrusted_issue,
)
from issue_to_pr.graph.state import AgentState, RunContext
from issue_to_pr.guardrails.limits import error_signature
from issue_to_pr.guardrails.tool_output import filter_tool_output
from issue_to_pr.models import (
    GuardDecision,
    GuardResult,
    Localization,
    Plan,
    Severity,
    TestOutcome,
    TestReport,
)
from issue_to_pr.prompts import load_prompt

REPRO_PATH = "tests/test_issue_repro.py"


def _tools(ctx: RunContext, state: AgentState, node: str) -> list[Any]:
    assert ctx.runtime is not None

    def guard_output(tool: str, text: str) -> str:
        out, findings = filter_tool_output(tool, text, ctx.redactor, ctx.policy.injection)
        for g in findings:
            ctx.pending_findings.append(record_guard(ctx, g))
        return out

    return ctx.runtime.tools(state["container_id"], ctx.tracker, guard_output).for_node(node)


def _file_list(state: AgentState, limit: int = 300) -> str:
    files = state.get("repo_files", [])
    shown = "\n".join(files[:limit])
    more = f"\n... ({len(files) - limit} more)" if len(files) > limit else ""
    return shown + more


def _grounded(paths: list[str], repo_files: list[str]) -> tuple[list[str], list[str]]:
    known = set(repo_files)
    ok = [p for p in paths if p in known]
    bad = [p for p in paths if p not in known]
    return ok, bad


@guarded("localize")
async def localize(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """ReAct sub-loop with read-only tools, then a structured, grounded candidate list."""
    ctx = runtime.context
    tools = _tools(ctx, state, "localize")
    user = (
        f"{untrusted_issue(state)}\n\nRepository files (tracked):\n{_file_list(state)}\n\n"
        "Find where the bug is."
    )
    system = load_prompt("localize", ctx.canary)
    msgs = await react_loop(
        ctx,
        "localize",
        "localize",
        system,
        user,
        tools,
        max_steps=max(1, node_cap(ctx, "localize") - 1),
    )
    msgs.append(HumanMessage(load_prompt("localize_final")))
    loc = await ctx.llm.structured(ctx.tracker, "localize", "localize", msgs, Localization)
    ok, bad = _grounded([c.path for c in loc.candidates], state.get("repo_files", []))
    findings = []
    if bad:
        findings.append(
            record_guard(
                ctx,
                GuardResult(
                    guard="grounding:localize",
                    decision=GuardDecision.flag,
                    severity=Severity.low,
                    evidence=f"dropped paths not in repo: {bad[:5]}",
                ),
            )
        )
    candidates = [c.model_dump() for c in loc.candidates if c.path in ok]
    return {"candidates": candidates, "guard_findings": findings}


@guarded("plan_fix")
async def plan_fix(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Structured plan; every planned path must exist (or be a new test file)."""
    ctx = runtime.context
    cands = "\n".join(
        f"- {c['path']}: {', '.join(c.get('symbols', []))} ({c.get('reason', '')})"
        for c in state.get("candidates", [])
    )
    msgs = [
        HumanMessage(
            f"{untrusted_issue(state)}\n\nCandidate locations:\n{cands or '(none)'}\n\n"
            f"Repository files:\n{_file_list(state)}"
        )
    ]
    from langchain_core.messages import SystemMessage

    plan = await ctx.llm.structured(
        ctx.tracker,
        "plan_fix",
        "plan",
        [SystemMessage(load_prompt("plan", ctx.canary)), *msgs],
        Plan,
    )
    paths = [c.path for c in plan.changes]
    _, bad = _grounded(paths, state.get("repo_files", []))
    bad = [p for p in bad if not (p.startswith("tests/") and p.endswith(".py"))]
    findings = []
    if bad:
        findings.append(
            record_guard(
                ctx,
                GuardResult(
                    guard="grounding:plan",
                    decision=GuardDecision.flag,
                    severity=Severity.low,
                    evidence=f"plan referenced unknown paths (removed): {bad[:5]}",
                ),
            )
        )
        plan.changes = [c for c in plan.changes if c.path not in bad]
    return {"plan": plan.model_dump(), "guard_findings": findings}


@guarded("reproduce")
async def reproduce(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Try to write a minimal failing test in a NEW file. Optional (feature flag / ablation)."""
    ctx = runtime.context
    assert ctx.runtime is not None
    tools = _tools(ctx, state, "reproduce")
    cands = ", ".join(c["path"] for c in state.get("candidates", [])) or "(unknown)"
    user = (
        f"{untrusted_issue(state)}\n\nLikely locations: {cands}\n\n"
        f"Write the failing test in `{REPRO_PATH}`."
    )
    await react_loop(
        ctx,
        "reproduce",
        "edit",
        load_prompt("reproduce", ctx.canary),
        user,
        tools,
        max_steps=max(1, node_cap(ctx, "reproduce") - 1),
    )
    report = TestReport.model_validate(
        await ctx.runtime.call_sandbox("run_tests", ws=state["container_id"], selector=REPRO_PATH)
    )
    fails_properly = (report.failed >= 1) and not report.collection_error
    if not fails_properly:
        ctx.obs.log("repro_discarded", passed=report.passed, errors=report.errors)
        # Remove a test that passes already or doesn't import: it proves nothing.
        await ctx.runtime.call_system("remove_new_file", ws=state["container_id"], path=REPRO_PATH)
        return {"repro_test": None}
    return {"repro_test": REPRO_PATH}


EDIT_WRAP_UP = (
    "You have two turns left in this step. Stop exploring: if you have not changed the code yet, "
    "apply the fix now with replace_in_file (or write_file), then reply with your summary."
)


@guarded("edit")
async def edit(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Apply the fix with policy-gated sandbox write tools."""
    ctx = runtime.context
    tools = _tools(ctx, state, "edit")
    parts = [untrusted_issue(state)]
    cands = state.get("candidates", [])
    if cands:
        parts.append(
            "Likely locations:\n"
            + "\n".join(
                f"- {c['path']} {c.get('symbols', [])}: {c.get('reason', '')}" for c in cands
            )
        )
    plan = state.get("plan")
    if plan:
        parts.append(
            "Plan:\n"
            + plan.get("approach", "")
            + "\n"
            + "\n".join(f"- {c['path']}: {c['change']}" for c in plan.get("changes", []))
        )
    if state.get("repro_test"):
        parts.append(f"A failing reproduction test exists at {state['repro_test']}; make it pass.")
    if state.get("diff"):
        parts.append(
            "Current diff (already applied in the workspace):\n"
            f"```diff\n{state['diff'][:6000]}\n```"
        )
    if state.get("last_failure"):
        parts.append(
            'The previous attempt failed verification:\n<untrusted_tool_output source="verify">\n'
            + state["last_failure"][-4000:]
            + "\n</untrusted_tool_output>"
        )
    if state.get("review_feedback"):
        parts.append(str(state["review_feedback"]))
    if state.get("human_feedback"):
        parts.append(f"Human reviewer feedback to address:\n{state['human_feedback']}")
    msgs = await react_loop(
        ctx,
        "edit",
        "edit",
        load_prompt("edit", ctx.canary),
        "\n\n".join(parts),
        tools,
        max_steps=max(
            1, min(10, node_cap(ctx, "edit") - ctx.tracker.usage.turns_per_node.get("edit", 0))
        ),
        wrap_up=EDIT_WRAP_UP,
    )
    return {
        "edit_summary": last_text(msgs)[:2000],
        "human_feedback": None,
        "review_feedback": None,
    }


@guarded("verify")
async def verify(state: AgentState, runtime: Runtime[RunContext]) -> dict[str, Any]:
    """Run repro + full suite and compare with the baseline. Feeds the loop breaker.

    Pass = the diff is non-empty, the repro test (if any) passes, and nothing that passed in the
    baseline now fails or disappears.
    """
    ctx = runtime.context
    assert ctx.runtime is not None
    ws = state["container_id"]
    attempts = state.get("attempts", 0) + 1
    diff = str(await ctx.runtime.call_sandbox("git_diff", ws=ws) or "")
    report = TestReport.model_validate(await ctx.runtime.call_sandbox("run_tests", ws=ws))
    baseline = TestReport.model_validate(state["baseline_tests"])
    regressions = sorted(
        t for t in baseline.passing() if report.outcomes.get(t) != TestOutcome.passed
    )
    repro = state.get("repro_test")
    repro_ok = True
    if repro:
        repro_ok = any(
            k.startswith(repro) and v == TestOutcome.passed for k, v in report.outcomes.items()
        )
    problems = []
    if not diff.strip():
        problems.append("no code changes were made")
    if regressions:
        problems.append(
            f"{len(regressions)} previously passing test(s) now fail: {regressions[:5]}"
        )
    if not repro_ok:
        problems.append(f"the reproduction test {repro} still fails")
    if report.collection_error or report.timed_out:
        problems.append("the test run errored or timed out")
    update: dict[str, Any] = {
        "attempts": attempts,
        "diff": diff,
        "test_results": report.model_dump(mode="json"),
    }
    ctx.obs.log(
        "verify", attempt=attempts, problems=problems, passed=report.passed, failed=report.failed
    )
    # loop breaker (raises LimitExceeded -> give up via @guarded)
    update["diff_hashes"] = [*state.get("diff_hashes", []), ctx.tracker.record_diff(diff)]
    if not problems:
        update.update(status="verified", last_failure="")
        return update
    failure = "; ".join(problems) + "\n" + report.failure_output[-3000:]
    sig = error_signature(failure, sorted(report.failing()))
    ctx.tracker.record_error_signature(sig)
    update["error_signatures"] = [*state.get("error_signatures", []), sig]
    update["last_failure"] = failure
    if attempts >= ctx.cfg.max_verify_attempts:
        update["status"] = "give_up"
        update["failure_reason"] = f"Tests still failing after {attempts} attempt(s): {problems[0]}"
    return update


def route_after_verify(state: AgentState) -> str:
    status = state.get("status")
    if status == "verified":
        return "verified"
    if status == "give_up":
        return "give_up"
    return "retry"
