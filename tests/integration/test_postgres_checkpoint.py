"""M10: Postgres checkpoints (docker-compose backend) behave like the SQLite ones.

Starts a throwaway Postgres container, then checks with a real interrupting graph: pause, list the
run, "restart" (new connection), resume. Also checks the Postgres saver uses the same type
allowlist. psycopg's async driver needs a selector event loop (not the Windows default), so this
test drives its own loop.
"""

from __future__ import annotations

import asyncio
import secrets
import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any, TypedDict

import docker
import pytest
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from issue_to_pr import checkpoint
from issue_to_pr.models import Issue

pytestmark = pytest.mark.docker

IMAGE = "postgres:17.7-alpine"


def _docker_ok() -> bool:
    try:
        docker.from_env().ping()
        return True
    except Exception:
        return False


@pytest.fixture(scope="module")
def pg_url() -> Iterator[str]:
    if not _docker_ok():
        pytest.skip("Docker daemon not available")
    client = docker.from_env()
    password = secrets.token_urlsafe(16)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    c = client.containers.run(
        IMAGE,
        detach=True,
        remove=True,
        environment={
            "POSTGRES_USER": "agent",
            "POSTGRES_DB": "agent",
            "POSTGRES_PASSWORD": password,
        },
        ports={"5432/tcp": ("127.0.0.1", port)},
        labels={"issue-to-pr.test": "postgres"},
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            code, _ = c.exec_run("pg_isready -U agent -d agent")
            if code == 0:
                break
            time.sleep(1)
        else:
            pytest.fail("postgres did not become ready")
        time.sleep(1)  # the init script restarts the server once
        yield f"postgresql://agent:{password}@127.0.0.1:{port}/agent"
    finally:
        c.stop(timeout=5)


class S(TypedDict, total=False):
    issue: Issue
    status: str
    decision: str


def _graph(saver: Any) -> Any:
    def work(state: S) -> S:
        return {"status": "awaiting_approval"}

    def gate(state: S) -> S:
        decision = interrupt({"kind": "pr", "issue": state["issue"].number})
        return {"status": "published", "decision": str(decision)}

    g = StateGraph(S)
    g.add_node("work", work)
    g.add_node("gate", gate)
    g.add_edge(START, "work")
    g.add_edge("work", "gate")
    g.add_edge("gate", END)
    return g.compile(checkpointer=saver)


def _run(coro: Any) -> Any:
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        return runner.run(coro)


def test_pause_list_restart_resume_on_postgres(
    pg_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoint, "_postgres_url", lambda db_path: pg_url)
    cfg = checkpoint.thread_config("run-pg-1")

    async def pause() -> list[str]:
        async with checkpoint.open_checkpointer() as saver:
            assert type(saver).__name__ == "AsyncPostgresSaver"
            assert isinstance(saver.serde, type(checkpoint.serializer()))
            await _graph(saver).ainvoke({"issue": Issue(repo="o/r", number=7, title="t")}, cfg)
            return await checkpoint.athread_ids(saver)

    assert "run-pg-1" in _run(pause())

    async def resume() -> dict[str, Any]:  # fresh connection = after a restart
        async with checkpoint.open_checkpointer() as saver:
            graph = _graph(saver)
            snap = await graph.aget_state(cfg)
            assert snap.next == ("gate",)
            assert snap.values["issue"] == Issue(repo="o/r", number=7, title="t")
            out: dict[str, Any] = await graph.ainvoke(Command(resume="approve"), cfg)
            return out

    out = _run(resume())
    assert out["status"] == "published" and out["decision"] == "approve"


def test_explicit_sqlite_path_ignores_the_postgres_url(
    pg_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from issue_to_pr.config import get_settings

    monkeypatch.setenv("CHECKPOINT_DB_URL", pg_url)
    get_settings.cache_clear()
    try:

        async def go() -> str:
            async with checkpoint.open_checkpointer(tmp_path / "x.sqlite") as saver:
                return type(saver).__name__

        assert _run(go()) == "AsyncSqliteSaver"
    finally:
        get_settings.cache_clear()


def test_non_postgres_url_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checkpoint, "_postgres_url", lambda db_path: "mysql://x")

    async def go() -> None:
        async with checkpoint.open_checkpointer():
            pass

    with pytest.raises(ValueError, match="postgresql://"):
        _run(go())
