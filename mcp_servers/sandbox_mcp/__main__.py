"""Entry point: ``python -m mcp_servers.sandbox_mcp --transport stdio|streamable-http``.

Over streamable HTTP (docker-compose) the server is reachable by other containers, so it fails
closed unless both shared secrets are set:

* ``SANDBOX_MCP_TOKEN``: every HTTP request needs ``Authorization: Bearer <token>``;
* ``SANDBOX_MCP_SYSTEM_TOKEN``: system tools (workspace lifecycle, export) need it as an
  argument, exactly as over stdio. It is fixed here because the server is no longer the
  orchestrator's own child process.
"""

from __future__ import annotations

import argparse
import hmac
import os
from typing import Any, Literal, cast

from issue_to_pr.logging_setup import configure_logging
from mcp_servers.sandbox_mcp.server import SYSTEM_TOKEN_ENV, build_server

HTTP_TOKEN_ENV = "SANDBOX_MCP_TOKEN"  # noqa: S105 (env var name)
MIN_SECRET_LEN = 24


class BearerAuth:
    """Pure-ASGI bearer check (streaming-safe). Anything but a valid token gets 401."""

    def __init__(self, app: Any, token: str) -> None:
        self.app = app
        self._expected = f"Bearer {token}".encode()

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers") or [])
            given = headers.get(b"authorization", b"")
            if not hmac.compare_digest(given, self._expected):
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [(b"content-type", b"text/plain")],
                    }
                )
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await self.app(scope, receive, send)


def required_secret(name: str) -> str:
    value = os.environ.get(name, "")
    if len(value) < MIN_SECRET_LEN:
        raise SystemExit(f"{name} must be set (>= {MIN_SECRET_LEN} chars) for the HTTP transport")
    return value


def http_app(host: str, port: int) -> Any:
    token = required_secret(HTTP_TOKEN_ENV)
    system = required_secret(SYSTEM_TOKEN_ENV)
    server = build_server(system_token=system, host=host, port=port)
    return BearerAuth(server.streamable_http_app(), token)


def main() -> None:
    parser = argparse.ArgumentParser(prog="sandbox-mcp")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    configure_logging("WARNING")  # logs go to stderr; stdout is the MCP stdio channel
    if args.transport == "streamable-http":
        import uvicorn

        uvicorn.run(http_app(args.host, args.port), host=args.host, port=args.port)
        return
    server = build_server(host=args.host, port=args.port)
    server.run(transport=cast(Literal["stdio", "streamable-http"], args.transport))


if __name__ == "__main__":
    main()
