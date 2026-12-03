"""End-to-end over real MCP stdio: the same flow the MCP Inspector drives.

create_workspace -> run_tests -> destroy_workspace, plus the resource, the prompt, and the
system-token check on system tools.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from tests.conftest import docker_available

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(not docker_available(), reason="Docker daemon or sandbox image missing"),
]

ROOT = Path(__file__).resolve().parents[2]


def _params(token: str) -> StdioServerParameters:
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "DOCKER_HOST")}
    env["SANDBOX_MCP_SYSTEM_TOKEN"] = token
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_servers.sandbox_mcp", "--transport", "stdio"],
        env=env,
        cwd=str(ROOT),
    )


def _text(result: object) -> str:
    content = getattr(result, "content", [])
    return "\n".join(getattr(c, "text", "") for c in content)


async def test_inspector_flow_over_stdio() -> None:
    token = secrets.token_urlsafe(16)
    async with stdio_client(_params(token)) as (read, write), ClientSession(read, write) as s:
        await s.initialize()
        tools = {t.name for t in (await s.list_tools()).tools}
        assert {"create_workspace", "run_tests", "read_file", "write_file"} <= tools
        templates = (await s.list_resource_templates()).resourceTemplates
        assert any("workspace://" in t.uriTemplate for t in templates)
        prompts = {p.name for p in (await s.list_prompts()).prompts}
        assert "review_diff" in prompts

        denied = await s.call_tool(
            "create_workspace",
            {
                "repo_url": "local:toy-calculator",
                "commit": "x",
                "setup_cmds": [],
                "system_token": "wrong",
            },
        )
        assert denied.isError and "system_only" in _text(denied)

        created = await s.call_tool(
            "create_workspace",
            {
                "repo_url": "local:toy-calculator",
                "commit": "fixture",
                "setup_cmds": ["pip install -e ."],
                "system_token": token,
            },
        )
        assert not created.isError, _text(created)
        ws = json.loads(_text(created))["workspace_id"]
        try:
            read = await s.call_tool("read_file", {"ws": ws, "path": "toy_calculator/ops.py"})
            assert "<untrusted_tool_output" in _text(read)
            gh = await s.call_tool(
                "write_file", {"ws": ws, "path": ".github/workflows/x.yml", "content": "x"}
            )
            assert gh.isError and "protected_path" in _text(gh)
            report = await s.call_tool("run_tests", {"ws": ws})
            data = json.loads(_text(report))
            assert data["passed"] == 10 and data["failed"] == 0
            res = await s.read_resource(f"workspace://{ws}/test-report")  # type: ignore[arg-type]
            assert '"passed": 10' in getattr(res.contents[0], "text", "")
        finally:
            gone = await s.call_tool("destroy_workspace", {"ws": ws, "system_token": token})
            assert json.loads(_text(gone))["destroyed"] is True
