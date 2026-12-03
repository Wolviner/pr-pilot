"""M10 transports: sandbox-mcp over HTTP needs a bearer token (fail closed), the client never
connects to a remote sandbox without both shared tokens, and the in-image GitHub MCP launch keeps
the token out of argv and the read-only flag on."""

from __future__ import annotations

from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from issue_to_pr.config import Settings
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.mcp_client import PolicyRefusal, github_connection, remote_sandbox
from mcp_servers.sandbox_mcp.__main__ import BearerAuth, http_app, required_secret

GOOD = "s" * 32


def _inner() -> Starlette:
    return Starlette(routes=[Route("/mcp", lambda r: PlainTextResponse("reached"))])


def test_bearer_auth_blocks_everything_without_the_token() -> None:
    c = TestClient(BearerAuth(_inner(), GOOD))
    assert c.get("/mcp").status_code == 401
    assert c.get("/mcp", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/mcp", headers={"Authorization": GOOD}).status_code == 401
    ok = c.get("/mcp", headers={"Authorization": f"Bearer {GOOD}"})
    assert ok.status_code == 200 and ok.text == "reached"


def test_http_transport_refuses_to_start_without_strong_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SANDBOX_MCP_TOKEN", raising=False)
    monkeypatch.setenv("SANDBOX_MCP_SYSTEM_TOKEN", GOOD)
    with pytest.raises(SystemExit, match="SANDBOX_MCP_TOKEN"):
        http_app("0.0.0.0", 8765)
    monkeypatch.setenv("SANDBOX_MCP_TOKEN", "short")
    with pytest.raises(SystemExit):
        required_secret("SANDBOX_MCP_TOKEN")
    monkeypatch.setenv("SANDBOX_MCP_TOKEN", GOOD)
    monkeypatch.setenv("SANDBOX_MCP_SYSTEM_TOKEN", "")
    with pytest.raises(SystemExit, match="SANDBOX_MCP_SYSTEM_TOKEN"):
        http_app("0.0.0.0", 8765)
    monkeypatch.setenv("SANDBOX_MCP_SYSTEM_TOKEN", GOOD)
    assert isinstance(http_app("0.0.0.0", 8765), BearerAuth)


def _settings(**kw: Any) -> Settings:
    return Settings(_env_file=None, **kw)  # type: ignore[call-arg]


def test_remote_sandbox_needs_both_tokens() -> None:
    assert remote_sandbox(_settings()) is None  # default: local stdio
    with pytest.raises(PolicyRefusal, match="sandbox_auth_missing"):
        remote_sandbox(_settings(sandbox_mcp_url="http://sandbox:8765/mcp"))
    with pytest.raises(PolicyRefusal):
        remote_sandbox(_settings(sandbox_mcp_url="http://sandbox:8765/mcp", sandbox_mcp_token=GOOD))
    remote = remote_sandbox(
        _settings(
            sandbox_mcp_url="http://sandbox:8765/mcp",
            sandbox_mcp_token=GOOD,
            sandbox_mcp_system_token="y" * 32,
        )
    )
    assert remote is not None
    conn, system = remote
    assert conn["transport"] == "streamable_http"
    assert conn["headers"]["Authorization"] == f"Bearer {GOOD}"
    assert system == "y" * 32


def test_in_image_github_mcp_launch() -> None:
    s = _settings(
        github_personal_access_token="ghp_" + "x" * 36,  # pragma: allowlist secret
        github_mcp_command="/usr/local/bin/github-mcp-server",
    )
    ro = github_connection(s, load_policy(), read_only=True)
    assert ro["command"] == "/usr/local/bin/github-mcp-server" and ro["args"] == ["stdio"]
    assert ro["env"]["GITHUB_READ_ONLY"] == "1"
    assert all("ghp_" not in a for a in ro["args"])  # token only in env
    rw = github_connection(s, load_policy(), read_only=False)
    assert "GITHUB_READ_ONLY" not in rw["env"]
