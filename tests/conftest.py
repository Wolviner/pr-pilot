"""Shared test helpers."""

from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=1)
def docker_available() -> bool:
    """True when a Docker daemon is reachable and the sandbox image exists."""
    try:
        import docker

        client = docker.from_env()
        client.ping()
        client.images.get("issue-to-pr-sandbox:latest")
    except Exception:
        return False
    return True
