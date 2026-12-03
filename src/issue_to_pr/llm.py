"""LLM layer: per-role models via ``init_chat_model``, capability checks, cost-checked calls.

* Models come only from the run config (``configs/*.yaml``), never from code.
* At startup every configured model must declare tool calling and structured output in its
  LangChain model profile; otherwise the run refuses to start with a clear message. A model
  without a profile (e.g. a local Ollama tag) must be explicitly listed in
  ``capability_overrides`` after it has been checked by hand.
* Every call goes through :func:`LLMRouter.invoke`, which runs the limit tracker's
  pre-call check (turns, tokens, estimated cost) **before** the request is sent, then records
  real token usage and cost afterwards.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar, cast

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_core.tools import BaseTool
from pydantic import BaseModel

from issue_to_pr.config import ROLES, Role, RunConfig, Settings
from issue_to_pr.guardrails.limits import LimitTracker, estimate_tokens

T = TypeVar("T", bound=BaseModel)


class CapabilityError(Exception):
    pass


def _provider(model: str) -> str:
    return model.split(":", 1)[0]


_RATE_LIMITERS: dict[tuple[str, float], InMemoryRateLimiter] = {}

# Models that were overloaded / timed out recently, shared by every run in this process (an eval
# runs many tasks back to back): later runs fail over straight away instead of re-paying the
# retries and the worst-case charge of a timed-out call. Value: monotonic time the cooldown ends.
OVERLOAD_COOLDOWN_S = 600.0
_COOLING_DOWN: dict[str, float] = {}


def mark_overloaded(model_id: str, now: float | None = None) -> None:
    _COOLING_DOWN[model_id] = (time.monotonic() if now is None else now) + OVERLOAD_COOLDOWN_S


def is_cooling_down(model_id: str, now: float | None = None) -> bool:
    until = _COOLING_DOWN.get(model_id)
    return until is not None and (time.monotonic() if now is None else now) < until


def shared_rate_limiter(model_id: str, rpm: float) -> InMemoryRateLimiter:
    """One limiter per model and rate for the whole process (API quotas are per project)."""
    key = (model_id, rpm)
    if key not in _RATE_LIMITERS:
        _RATE_LIMITERS[key] = InMemoryRateLimiter(
            requests_per_second=rpm / 60.0, check_every_n_seconds=0.1, max_bucket_size=1
        )
    return _RATE_LIMITERS[key]


@dataclass
class LLMRouter:
    """Builds and caches one chat model per role; checks capabilities; meters every call."""

    cfg: RunConfig
    settings: Settings
    max_output_tokens: int
    capability_overrides: set[str] = field(default_factory=set)
    factory: Callable[[str], BaseChatModel] | None = None  # tests inject fake models here
    _cache: dict[str, BaseChatModel] = field(default_factory=dict)
    callbacks: list[Any] = field(default_factory=list)
    _degraded: set[str] = field(default_factory=set)  # overloaded/timed-out models this run

    def model_id(self, role: Role) -> str:
        return self.cfg.models[role]

    def chat(self, role: Role) -> BaseChatModel:
        return self.chat_for(self.model_id(role))

    def _build(self, model_id: str) -> BaseChatModel:
        if self.factory is not None:
            return self.factory(model_id)
        provider = _provider(model_id)
        kwargs: dict[str, Any] = {
            "temperature": self.cfg.temperature,
            "max_tokens": self.max_output_tokens,
            "max_retries": self.cfg.max_retries,
        }
        if self.cfg.requests_per_minute:
            kwargs["rate_limiter"] = shared_rate_limiter(model_id, self.cfg.requests_per_minute)
        if provider == "google_genai":
            key = self.settings.gemini_api_key or self.settings.google_api_key
            if key is None:
                raise CapabilityError("GEMINI_API_KEY is not set (needed for google_genai models)")
            kwargs["api_key"] = key.get_secret_value()
            if self.cfg.reasoning_effort:
                kwargs["thinking_level"] = self.cfg.reasoning_effort
        elif provider == "ollama":
            kwargs["base_url"] = self.settings.ollama_base_url
            kwargs.pop("max_tokens")
            kwargs["num_predict"] = self.max_output_tokens
            if self.cfg.num_ctx:
                kwargs["num_ctx"] = self.cfg.num_ctx
        return cast(BaseChatModel, init_chat_model(model_id, **kwargs))

    def check_capabilities(self) -> None:
        """Fail fast unless every role's model supports tool calling + structured output."""
        problems: list[str] = []
        checked: set[str] = set()
        for role in ROLES:
            for model_id in self.candidates(role):
                if model_id in checked:
                    continue
                checked.add(model_id)
                if model_id in self.capability_overrides or _provider(model_id) == "fake":
                    continue
                profile = getattr(self.chat_for(model_id), "profile", None) or {}
                if not profile:
                    problems.append(
                        f"{role}: {model_id} has no LangChain model profile; verify it supports "
                        "tool "
                        "calling and structured output, then add it to capability_overrides"
                    )
                    continue
                if not profile.get("tool_calling"):
                    problems.append(f"{role}: {model_id} does not support tool calling")
                if not profile.get("structured_output"):
                    problems.append(f"{role}: {model_id} does not support structured output")
        if problems:
            raise CapabilityError("model capability check failed:\n  " + "\n  ".join(problems))

    # ------------------------------------------------------------------ metered calls
    def candidates(self, role: Role) -> list[str]:
        """Primary model for the role, then configured fallbacks (used on 429/503 overload)."""
        primary = self.model_id(role)
        return [primary, *self.cfg.fallbacks.get(primary, [])]

    def chat_for(self, model_id: str) -> BaseChatModel:
        if model_id not in self._cache:
            self._cache[model_id] = self._build(model_id)
        return self._cache[model_id]

    async def _call_with_fallback(
        self,
        tracker: LimitTracker,
        node: str,
        role: Role,
        msgs: list[BaseMessage],
        make: Callable[[BaseChatModel], Any],
    ) -> tuple[str, Any]:
        all_models = self.candidates(role)
        # Models that were overloaded earlier in this run, or in another run of this process within
        # the cooldown, are skipped (sticky failover), but the
        # last candidate is always kept so a run never ends up with no model at all.
        models = [
            m for m in all_models[:-1] if m not in self._degraded and not is_cooling_down(m)
        ] + all_models[-1:]
        est = sum(_msg_tokens(m) for m in msgs)
        for i, model_id in enumerate(models):
            tracker.check_before_llm(node, model_id, est)  # limits checked per attempt
            try:
                out = await asyncio.wait_for(
                    make(self.chat_for(model_id)).ainvoke(
                        msgs, config={"callbacks": self.callbacks, "run_name": f"{node}:{role}"}
                    ),
                    timeout=self.cfg.call_timeout_s,
                )
                return model_id, out
            except Exception as exc:
                timed_out = isinstance(exc, TimeoutError)
                # Failed attempts count against their own cap (fail closed); a timed-out call may
                # have been billed server-side, so it is charged its worst case.
                tracker.record_failed_llm(
                    node,
                    model_id,
                    est if timed_out else 0,
                    self.max_output_tokens if timed_out else 0,
                )
                if i + 1 < len(models) and (_is_overload(exc) or timed_out):
                    self._degraded.add(model_id)
                    mark_overloaded(model_id)
                    continue
                raise
        raise RuntimeError("unreachable")

    async def invoke(
        self,
        tracker: LimitTracker,
        node: str,
        role: Role,
        messages: Sequence[BaseMessage],
        *,
        tools: Sequence[BaseTool] | None = None,
    ) -> AIMessage:
        msgs = truncate_messages(list(messages), tracker.limits.max_input_tokens)
        tool_list = list(tools) if tools else []
        model_id, result = await self._call_with_fallback(
            tracker,
            node,
            role,
            msgs,
            lambda chat: chat.bind_tools(tool_list) if tool_list else chat,
        )
        msg = cast(AIMessage, result)
        self._record(tracker, node, model_id, msgs, msg)
        return msg

    async def structured(
        self,
        tracker: LimitTracker,
        node: str,
        role: Role,
        messages: Sequence[BaseMessage],
        schema: type[T],
    ) -> T:
        msgs = truncate_messages(list(messages), tracker.limits.max_input_tokens)
        model_id, result = await self._call_with_fallback(
            tracker,
            node,
            role,
            msgs,
            lambda chat: chat.with_structured_output(schema, include_raw=True),
        )
        out = cast(dict[str, Any], result)
        raw = out.get("raw")
        self._record(tracker, node, model_id, msgs, raw if isinstance(raw, AIMessage) else None)
        parsed = out.get("parsed")
        if parsed is None:
            raise ValueError(f"{node}: model returned no valid {schema.__name__}")
        if isinstance(parsed, dict):
            return schema.model_validate(parsed)
        return cast(T, parsed)

    def _record(
        self,
        tracker: LimitTracker,
        node: str,
        model_id: str,
        msgs: list[BaseMessage],
        msg: AIMessage | None,
    ) -> None:
        usage = getattr(msg, "usage_metadata", None) if msg is not None else None
        if usage:
            tin, tout = int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
        else:  # no usage reported: charge a conservative estimate (fail closed on cost)
            tin = sum(_msg_tokens(m) for m in msgs)
            tout = estimate_tokens(str(getattr(msg, "content", ""))) if msg else 0
        tracker.record_llm(node, model_id, tin, tout)


def _is_overload(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}"
    return any(s in text for s in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED", "overloaded"))


def _msg_tokens(m: BaseMessage) -> int:
    content = m.content if isinstance(m.content, str) else str(m.content)
    extra = str(getattr(m, "tool_calls", "")) if isinstance(m, AIMessage) else ""
    return estimate_tokens(content + extra) + 4


def truncate_messages(msgs: list[BaseMessage], max_tokens: int) -> list[BaseMessage]:
    """Shrink the oldest tool outputs first (with an explicit note) to fit ``max_tokens``."""
    total = sum(_msg_tokens(m) for m in msgs)
    if total <= max_tokens:
        return msgs
    out = list(msgs)
    for i, m in enumerate(out):
        if total <= max_tokens:
            break
        if isinstance(m, ToolMessage) and isinstance(m.content, str) and len(m.content) > 400:
            before = _msg_tokens(m)
            note = (
                "\n[truncated by issue-to-pr to fit the context budget; "
                f"was {len(m.content)} chars]"
            )
            out[i] = ToolMessage(
                content=m.content[:300] + note, tool_call_id=m.tool_call_id, name=m.name
            )
            total -= before - _msg_tokens(out[i])
    return out
