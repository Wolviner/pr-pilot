"""Typer CLI: ``issue-to-pr``."""

from __future__ import annotations

import asyncio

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


if __name__ == "__main__":
    app()
