"""Durable checkpoints: SQLite locally, Postgres in docker-compose (``CHECKPOINT_DB_URL``).

The serializer is locked to an explicit allowlist of types: anyone who can write to the
checkpoint database must not be able to make the agent import and run arbitrary code on load.
Both backends use the same serializer.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from issue_to_pr.config import PROJECT_ROOT
from issue_to_pr.models import Issue

DEFAULT_DB = PROJECT_ROOT / "runs" / "checkpoints.sqlite"

ALLOWED_TYPES: list[Any] = [Issue, AIMessage, HumanMessage, SystemMessage, ToolMessage]


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_TYPES)


def _postgres_url(db_path: Path | None) -> str | None:
    """The Postgres URL from settings, unless the caller pinned an explicit SQLite file."""
    if db_path is not None:
        return None
    from issue_to_pr.config import get_settings

    url = get_settings().checkpoint_db_url
    return url.get_secret_value() if url is not None else None


@asynccontextmanager
async def open_checkpointer(db_path: Path | None = None) -> AsyncIterator[BaseCheckpointSaver[Any]]:
    url = _postgres_url(db_path)
    if url is not None:
        if not url.startswith(("postgresql://", "postgres://")):
            raise ValueError("CHECKPOINT_DB_URL must be a postgresql:// URL")
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

        async with AsyncPostgresSaver.from_conn_string(url, serde=serializer()) as pg:
            await pg.setup()
            yield pg
        return
    path = db_path or DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
        saver.serde = serializer()
        await saver.setup()
        yield saver


def thread_config(run_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}}


async def athread_ids(saver: BaseCheckpointSaver[Any]) -> list[str]:
    """Every run id with at least one checkpoint (works for any saver backend)."""
    seen: set[str] = set()
    async for tup in saver.alist(None):
        tid = tup.config.get("configurable", {}).get("thread_id")
        if tid:
            seen.add(str(tid))
    return sorted(seen)
