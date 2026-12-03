"""Entry point: ``python -m mcp_servers.sandbox_mcp --transport stdio|streamable-http``."""

from __future__ import annotations

import argparse
from typing import Literal, cast

from issue_to_pr.logging_setup import configure_logging
from mcp_servers.sandbox_mcp.server import build_server


def main() -> None:
    parser = argparse.ArgumentParser(prog="sandbox-mcp")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    configure_logging("WARNING")  # logs go to stderr; stdout is the MCP stdio channel
    server = build_server(host=args.host, port=args.port)
    server.run(transport=cast(Literal["stdio", "streamable-http"], args.transport))


if __name__ == "__main__":
    main()
