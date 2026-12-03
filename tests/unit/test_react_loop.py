"""The ReAct loop tells a still-exploring model to finish before its step budget runs out."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import tool

from issue_to_pr.graph.nodes.common import react_loop


@tool
def read_file(path: str) -> str:
    """Read a file."""
    return f"contents of {path}"


class ExploringLLM:
    """Always asks for another read; records the messages it was shown on each turn."""

    def __init__(self) -> None:
        self.seen: list[list[BaseMessage]] = []

    async def invoke(self, tracker: Any, node: str, role: str, msgs: Any, **_: Any) -> AIMessage:
        self.seen.append(list(msgs))
        n = len(self.seen)
        return AIMessage(
            content="",
            tool_calls=[{"name": "read_file", "args": {"path": f"f{n}.py"}, "id": str(n)}],
        )


def _ctx(llm: ExploringLLM) -> Any:
    return SimpleNamespace(llm=llm, tracker=None, obs=None)


def _nudges(msgs: list[BaseMessage]) -> int:
    return sum(isinstance(m, HumanMessage) and m.content == "FINISH NOW" for m in msgs)


@pytest.mark.asyncio
async def test_wrap_up_sent_once_two_turns_before_budget() -> None:
    llm = ExploringLLM()
    await react_loop(
        _ctx(llm), "edit", "edit", "sys", "user", [read_file], max_steps=5, wrap_up="FINISH NOW"
    )
    assert len(llm.seen) == 5
    assert [_nudges(m) for m in llm.seen] == [0, 0, 0, 1, 1]


@pytest.mark.asyncio
async def test_no_wrap_up_by_default_or_for_tiny_budgets() -> None:
    llm = ExploringLLM()
    await react_loop(_ctx(llm), "edit", "edit", "sys", "user", [read_file], max_steps=4)
    assert all(_nudges(m) == 0 for m in llm.seen)
    llm2 = ExploringLLM()
    await react_loop(
        _ctx(llm2), "edit", "edit", "sys", "user", [read_file], max_steps=2, wrap_up="FINISH NOW"
    )
    assert all(_nudges(m) == 0 for m in llm2.seen)
