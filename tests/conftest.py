"""Shared test helpers."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

import pytest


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


@pytest.fixture(autouse=True)
def _reset_model_cooldowns() -> Iterator[None]:
    """The overload cooldown is process-wide state: keep tests independent of each other."""
    from issue_to_pr import llm

    llm._COOLING_DOWN.clear()
    yield
    llm._COOLING_DOWN.clear()
