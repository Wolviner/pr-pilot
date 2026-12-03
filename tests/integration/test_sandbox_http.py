"""M10: sandbox-mcp over streamable HTTP, as docker-compose runs it.

A real server process with both shared tokens; a real MCP client connects through
``remote_sandbox`` settings. Without the bearer token nothing is reachable, and system tools
still need the system token.
"""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from langchain_mcp_adapters.client import MultiServerMCPClient

from issue_to_pr.config import Settings
from issue_to_pr.mcp_client import remote_sandbox

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def server() -> Iterator[tuple[str, str, str]]:
    token, system = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "SANDBOX_MCP_TOKEN": token, "SANDBOX_MCP_SYSTEM_TOKEN": system}
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mcp_servers.sandbox_mcp",
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                httpx.get(url, timeout=1)
                break
            except httpx.TransportError:
                time.sleep(0.3)
        else:
            pytest.fail("sandbox-mcp HTTP server did not start")
        yield url, token, system
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_unauthenticated_requests_get_401(server: tuple[str, str, str]) -> None:
    url, _, _ = server
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    hdrs = {"Accept": "application/json, text/event-stream"}
    assert httpx.post(url, json=body, headers=hdrs).status_code == 401
    bad = {**hdrs, "Authorization": "Bearer wrong"}
    assert httpx.post(url, json=body, headers=bad).status_code == 401


async def test_authenticated_client_lists_tools_and_system_tools_stay_locked(
    server: tuple[str, str, str],
) -> None:
    url, token, system = server
    s = Settings(  # type: ignore[call-arg]
        _env_file=None,
        sandbox_mcp_url=url,
        sandbox_mcp_token=token,
        sandbox_mcp_system_token=system,
    )
    remote = remote_sandbox(s)
    assert remote is not None
    conn, sys_token = remote
    client = MultiServerMCPClient({"sandbox": conn})  # type: ignore[dict-item]
    async with client.session("sandbox") as session:
        names = {t.name for t in (await session.list_tools()).tools}
        assert {"read_file", "run_tests", "create_workspace"} <= names
        refused: Any = await session.call_tool(
            "destroy_workspace", {"ws": "ws-nope", "system_token": "guess"}
        )
        assert refused.isError and "system_only" in str(refused.content)
        assert sys_token == system
