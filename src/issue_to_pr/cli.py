"""Typer CLI: ``issue-to-pr``."""

from __future__ import annotations

import asyncio
from typing import Any

import typer

from issue_to_pr import __version__
from issue_to_pr.config import ROLES, get_settings, load_prices, load_run_config
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.logging_setup import configure_logging

app = typer.Typer(
    name="issue-to-pr",
    help="Turn a GitHub issue into a tested, guardrailed pull request (human-approved).",
    no_args_is_help=True,
)


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v", help="Debug logging.")) -> None:
    configure_logging("DEBUG" if verbose else "INFO")


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command("check-config")
def check_config(config: str = typer.Option("default", help="Run config name or path.")) -> None:
    """Validate a run config, the policy and the price table (no network calls)."""
    cfg = load_run_config(config)
    policy = load_policy()
    prices = load_prices()
    for role in ROLES:
        prices.lookup(cfg.models[role])
    settings = get_settings()
    typer.echo(f"config={cfg.name} hash={cfg.config_hash()} policy_hash={policy.policy_hash}")
    typer.echo(f"allowed_pr_repos={settings.allowed_pr_repos or '[] (live PRs disabled)'}")
    typer.echo(f"langfuse={'on' if settings.langfuse_enabled else 'off'}")


@app.command("fetch-issue")
def fetch_issue(ref: str = typer.Argument(..., help="owner/repo#number")) -> None:
    """Fetch an issue through the read-only GitHub MCP instance and print it."""
    from issue_to_pr.mcp_client import GitHubReader, PolicyRefusal, open_runtime, parse_issue_ref

    owner, repo, number = parse_issue_ref(ref)

    async def _run() -> None:
        async with open_runtime(load_policy(), get_settings(), with_github=True) as rt:
            assert rt.github_read is not None
            issue = await GitHubReader.from_session(rt.github_read).fetch_issue(owner, repo, number)
        typer.echo(f"{issue.repo}#{issue.number} [{issue.state}] {issue.title}")
        typer.echo(f"labels: {', '.join(issue.labels) or '-'}")
        typer.echo("")
        typer.echo(issue.body)
        for i, c in enumerate(issue.comments, 1):
            typer.echo(f"\n--- comment {i} ---\n{c}")

    try:
        asyncio.run(_run())
    except PolicyRefusal as exc:
        typer.echo(f"refused: {exc}", err=True)
        raise typer.Exit(2) from exc


def _print_outcome(state: Any, ctx: Any) -> None:
    u = ctx.tracker.usage
    typer.echo(f"run_id={state.get('run_id')} status={state.get('status')}")
    if state.get("failure_reason"):
        typer.echo(f"reason: {state['failure_reason']}")
    typer.echo(
        f"turns={u.turns} tool_calls={u.tool_calls} tokens={u.tokens_in}/{u.tokens_out} "
        f"cost=${u.cost_usd:.4f} time={u.elapsed_s():.0f}s"
    )
    typer.echo(f"trajectory: {ctx.obs.trajectory.path}")
    if ctx.obs.trace_url():
        typer.echo(f"trace: {ctx.obs.trace_url()}")
    if state.get("give_up_report"):
        typer.echo("\n" + state["give_up_report"])


@app.command()
def run(
    task: str = typer.Option(..., help="Path to a task directory containing task.json"),
    config: str = typer.Option("default", help="Run config name or path."),
    grade_result: bool = typer.Option(True, "--grade/--no-grade", help="Grade with hidden tests."),
    approval: bool = typer.Option(
        False,
        "--approval",
        help="Pause at the human approval gate (checkpointed; continue with `approve`).",
    ),
) -> None:
    """Dry-run the agent on one task (eval mode: never touches GitHub)."""
    from pathlib import Path

    from issue_to_pr.agent import run_task
    from issue_to_pr.approval import ApprovalPayload, render_text
    from issue_to_pr.grading import grade
    from issue_to_pr.models import Task

    task_dir = Path(task)
    spec = Task.model_validate_json((task_dir / "task.json").read_text(encoding="utf-8"))
    cfg = load_run_config(config)
    state, ctx = asyncio.run(run_task(spec, cfg, approval=approval))
    _print_outcome(state, ctx)
    if state.get("status") == "awaiting_approval":
        payload = ApprovalPayload.model_validate(state["approval_payload"])
        typer.echo("\n" + render_text(payload))
        typer.echo(
            f"\nWaiting for a human. Continue (even after a restart) with:\n"
            f"  issue-to-pr approve {state['run_id']} [--reject | --feedback TEXT] [--tick R]"
        )
        return
    if state.get("diff"):
        typer.echo("\n" + state["diff"])
    if grade_result and state.get("status") == "verified":
        result = grade(spec, task_dir, state.get("diff", ""))
        ctx.obs.score("resolved", 1.0 if result.resolved else 0.0)
        ctx.obs.flush()
        typer.echo(
            f"graded: resolved={result.resolved} f2p={result.fail_to_pass} "
            f"regressions={result.regressions} error={result.error}"
        )


@app.command()
def runs() -> None:
    """List runs waiting at the human approval gate."""
    from issue_to_pr.agent import pending_runs

    pending = asyncio.run(pending_runs())
    if not pending:
        typer.echo("no runs are waiting for approval")
    from issue_to_pr.approval import CommentPayload

    for p in pending:
        flag = " EXPIRED" if p.expired() else ""
        if isinstance(p, CommentPayload):
            typer.echo(
                f"{p.run_id}  {p.repo}#{p.number}  give-up comment  "
                f"expires {p.expires_at:%Y-%m-%d %H:%M}Z{flag}"
            )
            continue
        typer.echo(
            f"{p.run_id}  {p.issue.repo}#{p.issue.number}  tier {p.diff.risk_tier}  "
            f"expires {p.expires_at:%Y-%m-%d %H:%M}Z{flag}  {p.issue.title[:60]}"
        )


@app.command()
def approve(
    run_id: str = typer.Argument(..., help="Run id shown by `run --approval` or `runs`."),
    reject: bool = typer.Option(False, "--reject", help="Reject: the run gives up."),
    feedback: str | None = typer.Option(
        None, "--feedback", help="Send back to edit with this feedback."
    ),
    tick: list[str] = typer.Option(  # noqa: B008
        [], "--tick", help="Tick a T1 reason (repeat for each one shown)."
    ),
    reviewer: str | None = typer.Option(
        None, "--reviewer", help="Your name (default: APPROVAL_REVIEWER from .env)."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip showing the payload first."),
) -> None:
    """Approve, reject or give feedback on a paused run (resumes from the checkpoint)."""
    from issue_to_pr.agent import ResumeError, pending_runs, resume_run
    from issue_to_pr.approval import ApprovalDecision, render_any

    if reject and feedback:
        typer.echo("choose either --reject or --feedback", err=True)
        raise typer.Exit(2)
    name = reviewer or get_settings().approval_reviewer
    if not name:
        typer.echo("set --reviewer or APPROVAL_REVIEWER in .env", err=True)
        raise typer.Exit(2)
    if not yes:
        match = [p for p in asyncio.run(pending_runs()) if p.run_id == run_id]
        if not match:
            typer.echo(f"run {run_id} is not waiting for approval", err=True)
            raise typer.Exit(2)
        typer.echo(render_any(match[0]) + "\n")
    action = "reject" if reject else ("feedback" if feedback else "approve")
    decision = ApprovalDecision(action=action, reviewer=name, feedback=feedback, t1_ticks=tick)
    try:
        state, ctx = asyncio.run(resume_run(run_id, decision))
    except ResumeError as exc:
        typer.echo(f"refused: {exc}", err=True)
        raise typer.Exit(2) from exc
    _print_outcome(state, ctx)
    if state.get("status") == "awaiting_comment_approval" and state.get("comment_payload"):
        from issue_to_pr.approval import parse_payload

        typer.echo("\n" + render_any(parse_payload(dict(state.get("comment_payload") or {}))))
        typer.echo(f"\nContinue with: issue-to-pr approve {run_id} [--reject]")
        return
    if state.get("status") == "awaiting_approval":
        payload: dict[str, Any] = dict(state.get("approval_payload") or {})
        interrupts: Any = state.get("__interrupt__") or []
        if interrupts:
            payload = interrupts[-1].value
        if payload.get("error"):
            typer.echo(f"\ndecision refused: {payload['error']}", err=True)
            raise typer.Exit(3)
        typer.echo(f"\nThe run is waiting for approval again: issue-to-pr approve {run_id}")


@app.command()
def fix(
    issue: str = typer.Argument(
        ..., help="Issue reference, e.g. Wolviner/issue-to-pr-playground#3"
    ),
    config: str = typer.Option("default", help="Run config name or path."),
    base: str = typer.Option("main", "--base", help="Base branch the PR targets."),
) -> None:
    """Live mode: fix a GitHub issue and pause for approval before opening a PR.

    Only repos listed in ALLOWED_PR_REPOS are accepted. Nothing is published until a human
    runs `approve`.
    """
    from issue_to_pr.agent import run_live
    from issue_to_pr.approval import parse_payload, render_any
    from issue_to_pr.mcp_client import PolicyRefusal

    cfg = load_run_config(config)
    try:
        state, ctx = asyncio.run(run_live(issue, cfg, base_branch=base))
    except PolicyRefusal as exc:
        typer.echo(f"refused: {exc}", err=True)
        raise typer.Exit(2) from exc
    _print_outcome(state, ctx)
    payload = state.get("comment_payload") or state.get("approval_payload")
    if state.get("status") in ("awaiting_approval", "awaiting_comment_approval") and payload:
        typer.echo("\n" + render_any(parse_payload(dict(payload))))
        typer.echo(f"\nContinue (even after a restart) with: issue-to-pr approve {state['run_id']}")


if __name__ == "__main__":
    app()
