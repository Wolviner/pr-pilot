from datetime import date

import pytest
from typer.testing import CliRunner

from issue_to_pr.cli import app
from issue_to_pr.config import ROLES, Settings, load_prices, load_run_config
from issue_to_pr.guardrails.policy_schema import load_policy


@pytest.mark.parametrize("name", ["baseline", "default"])
def test_run_configs_load_and_have_prices(name: str) -> None:
    cfg = load_run_config(name)
    prices = load_prices()
    for role in ROLES:
        assert prices.lookup(cfg.models[role]).output >= 0


def test_policy_loads_with_hash() -> None:
    policy = load_policy()
    assert len(policy.policy_hash) == 12
    assert policy.diff_budget.hard_max_files > policy.diff_budget.soft_max_files
    assert policy.injection.block_threshold > policy.injection.flag_threshold


def test_price_table_is_date_aware_and_fails_closed() -> None:
    prices = load_prices()
    m = "google_genai:gemini-3.8-flash"
    assert prices.lookup(m, date(2026, 12, 3)).input == 0.75
    assert prices.lookup(m, date(2027, 1, 2)).input == 1.50
    assert prices.lookup("ollama:qwen3", date(2026, 12, 3)).input == 0.0
    with pytest.raises(KeyError):
        prices.lookup("openai:unknown-model")


def test_allowed_repos_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALLOWED_PR_REPOS", "Wolviner/Play , other/x")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.allowed_pr_repos == ["wolviner/play", "other/x"]


def test_cli_help_and_check_config() -> None:
    runner = CliRunner()
    assert runner.invoke(app, ["--help"]).exit_code == 0
    result = runner.invoke(app, ["check-config", "--config", "baseline"])
    assert result.exit_code == 0, result.output
    assert "policy_hash=" in result.output
