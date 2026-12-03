"""Remove orphaned sandbox containers (labelled ``issue-to-pr.sandbox=1``).

Usage: ``uv run python scripts/cleanup_sandboxes.py [--older-than-min 30]``
"""

from __future__ import annotations

import argparse

from mcp_servers.sandbox_mcp.docker_backend import DockerSandbox
from mcp_servers.sandbox_mcp.server_policy import load_server_policy


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--older-than-min", type=int, default=0)
    args = parser.parse_args()
    removed = DockerSandbox(load_server_policy()).cleanup_orphans(args.older_than_min * 60)
    print(f"removed {removed} sandbox container(s)")


if __name__ == "__main__":
    main()
