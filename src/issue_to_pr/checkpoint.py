"""Durable checkpoints (SQLite locally; Postgres in docker-compose, M10).

The serializer is locked to an explicit allowlist of types: anyone who can write to the
checkpoint database must not be able to make the agent import and run arbitrary code on load.
"""

from __future__ import annotations

import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from issue_to_pr.config import PROJECT_ROOT
from issue_to_pr.models import Issue

DEFAULT_DB = PROJECT_ROOT / "runs" / "checkpoints.sqlite"

ALLOWED_TYPES: list[Any] = [Issue, AIMessage, HumanMessage, SystemMessage, ToolMessage]


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=ALLOWED_TYPES)


@asynccontextmanager
async def open_checkpointer(db_path: Path | None = None) -> AsyncIterator[AsyncSqliteSaver]:
    path = db_path or DEFAULT_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
        saver.serde = serializer()
        await saver.setup()
        yield saver


def thread_config(run_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": run_id}}


def thread_ids(db_path: Path | None = None) -> list[str]:
    path = db_path or DEFAULT_DB
    if not path.exists():
        return []
    with sqlite3.connect(path) as conn:
        try:
            rows = conn.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall()
        except sqlite3.OperationalError:
            return []
    return sorted(str(r[0]) for r in rows)
