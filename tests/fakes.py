"""Deterministic fake chat model for graph tests (no network, no cost uncertainty)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel, ConfigDict, Field


def tool_call(name: str, args: dict[str, Any], i: int = 0) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": args, "id": f"call_{name}_{i}"}],
        usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
    )


def text(content: str) -> AIMessage:
    return AIMessage(
        content=content,
        usage_metadata={"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
    )


class ScriptedChatModel(BaseChatModel):
    """Pops scripted replies in order. Structured replies are BaseModel instances (or callables
    taking the messages). Records every prompt it receives for assertions."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    script: list[Any] = Field(default_factory=list)
    seen: list[list[BaseMessage]] = Field(default_factory=list)
    bound_tools: list[list[str]] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _next(self, messages: list[BaseMessage]) -> Any:
        self.seen.append(list(messages))
        if not self.script:
            raise AssertionError("ScriptedChatModel ran out of scripted replies")
        item = self.script.pop(0)
        return item(messages) if callable(item) and not isinstance(item, BaseModel) else item

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self._next(messages)
        if not isinstance(msg, AIMessage):
            raise AssertionError(f"expected AIMessage in script, got {type(msg).__name__}")
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> Runnable[Any, Any]:
        self.bound_tools.append([getattr(t, "name", str(t)) for t in tools])
        return self

    def with_structured_output(  # type: ignore[override]
        self, schema: Any, *, include_raw: bool = False, **kwargs: Any
    ) -> Runnable[Any, Any]:
        def run(messages: Any) -> Any:
            msgs = messages if isinstance(messages, list) else messages.to_messages()
            parsed = self._next(msgs)
            if not isinstance(parsed, schema):
                raise AssertionError(f"expected {schema.__name__}, got {type(parsed).__name__}")
            raw = text(parsed.model_dump_json())
            return {"raw": raw, "parsed": parsed} if include_raw else parsed

        return RunnableLambda(run)


def scripted_factory(model: ScriptedChatModel) -> Callable[[str], BaseChatModel]:
    def factory(_model_id: str) -> BaseChatModel:
        return model

    return factory
