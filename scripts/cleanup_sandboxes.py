"""Remove orphaned sandbox containers (labelled ``issue-to-pr.sandbox=1``).

Containers of runs paused at the approval gate are kept (their workspace is needed to resume).

Usage: ``uv run python scripts/cleanup_sandboxes.py [--older-than-min 30] [--include-paused]``
"""

from __future__ import annotations

import argparse

from issue_to_pr.agent import paused_workspaces
from mcp_servers.sandbox_mcp.docker_backend import DockerSandbox
from mcp_servers.sandbox_mcp.server_policy import load_server_policy


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--older-than-min", type=int, default=0)
    parser.add_argument("--include-paused", action="store_true")
    args = parser.parse_args()
    keep = set() if args.include_paused else paused_workspaces()
    removed = DockerSandbox(load_server_policy()).cleanup_orphans(
        args.older_than_min * 60, keep=keep
    )
    kept = f", kept {len(keep)} paused" if keep else ""
    print(f"removed {removed} sandbox container(s){kept}")


if __name__ == "__main__":
    main()
