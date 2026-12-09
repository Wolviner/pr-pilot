"""Provider overload / hang handling: fail over to configured fallbacks, never past the limits."""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage

from issue_to_pr.config import Settings, load_prices, load_run_config
from issue_to_pr.guardrails.limits import LimitExceeded, LimitTracker
from issue_to_pr.guardrails.policy_schema import load_policy
from issue_to_pr.llm import LLMRouter
from tests.fakes import ScriptedChatModel, text


class _Failing(ScriptedChatModel):
    error: str = "503 UNAVAILABLE"

    async def ainvoke(self, *a: Any, **k: Any) -> Any:  # type: ignore[override]
        raise RuntimeError(self.error)


class _Hanging(ScriptedChatModel):
    async def ainvoke(self, *a: Any, **k: Any) -> Any:  # type: ignore[override]
        await asyncio.sleep(30)


def _router(models: dict[str, BaseChatModel], **cfg_update: Any) -> tuple[LLMRouter, LimitTracker]:
    cfg = load_run_config("test-fake").model_copy(
        update={"fallbacks": {"fake:scripted": ["fake:backup"]}, **cfg_update}
    )
    limits = load_policy().limits
    tracker = LimitTracker(limits=limits, prices=load_prices(), price_date=date(2026, 12, 3))
    router = LLMRouter(
        cfg=cfg,
        settings=Settings(_env_file=None),  # type: ignore[call-arg]
        max_output_tokens=limits.max_output_tokens,
        factory=lambda mid: models[mid],
    )
    return router, tracker


async def test_overload_fails_over_to_fallback_and_charges_it() -> None:
    backup = ScriptedChatModel(script=[text("ok")])
    router, tracker = _router({"fake:scripted": _Failing(), "fake:backup": backup})
    out = await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("hi")])
    assert out.content == "ok"
    assert tracker.usage.turns == 1 and tracker.usage.failed_calls == 1
    # sticky failover: the overloaded primary is skipped for the rest of the run
    backup.script.append(text("again"))
    assert (
        await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("x")])
    ).content == "again"
    assert tracker.usage.failed_calls == 1


async def test_hang_times_out_then_falls_back() -> None:
    backup = ScriptedChatModel(script=[text("ok")])
    router, tracker = _router(
        {"fake:scripted": _Hanging(), "fake:backup": backup}, call_timeout_s=0.05
    )
    out = await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("hi")])
    assert out.content == "ok"
    assert tracker.usage.cost_usd > 0.0002  # timed-out attempt charged its worst case


async def test_non_overload_error_is_not_retried_on_fallback() -> None:
    backup = ScriptedChatModel(script=[text("ok")])
    router, tracker = _router(
        {"fake:scripted": _Failing(error="400 INVALID_ARGUMENT"), "fake:backup": backup}
    )
    with pytest.raises(RuntimeError, match="INVALID_ARGUMENT"):
        await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("hi")])
    assert backup.seen == []


async def test_last_fallback_failure_propagates() -> None:
    router, tracker = _router({"fake:scripted": _Failing(), "fake:backup": _Failing()})
    with pytest.raises(RuntimeError, match="503"):
        await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("hi")])


async def test_fallback_attempt_is_still_limit_checked() -> None:
    backup = ScriptedChatModel(script=[text("ok")])
    router, tracker = _router({"fake:scripted": _Failing(), "fake:backup": backup})
    tracker.usage.cost_usd = tracker.cost_cap  # budget already spent
    with pytest.raises(LimitExceeded, match="max_cost_usd"):
        await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("hi")])
    assert backup.seen == []


async def test_failed_call_cap_trips() -> None:
    router, tracker = _router({"fake:scripted": _Failing(), "fake:backup": _Failing()})
    tracker.limits = tracker.limits.model_copy(update={"max_failed_llm_calls": 0})
    with pytest.raises(LimitExceeded, match="max_failed_llm_calls"):
        await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("hi")])


async def test_overload_cooldown_is_shared_by_later_runs_then_expires() -> None:
    from issue_to_pr import llm

    failing = _Failing()
    backup = ScriptedChatModel(script=[text("first"), text("second")])
    router, tracker = _router({"fake:scripted": failing, "fake:backup": backup})
    await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("hi")])
    assert llm.is_cooling_down("fake:scripted")
    # a NEW run (fresh router + tracker) skips the overloaded primary without paying for it
    router2, tracker2 = _router({"fake:scripted": failing, "fake:backup": backup})
    out = await router2.invoke(tracker2, "plan_fix", "plan", [HumanMessage("hi")])
    assert out.content == "second" and tracker2.usage.failed_calls == 0
    # after the cooldown the primary is tried again
    import time

    assert not llm.is_cooling_down(
        "fake:scripted", now=time.monotonic() + llm.OVERLOAD_COOLDOWN_S + 1
    )


async def test_cooldown_never_removes_the_last_candidate() -> None:
    from issue_to_pr import llm

    llm.mark_overloaded("fake:backup")
    backup = ScriptedChatModel(script=[text("still served")])
    router, tracker = _router({"fake:scripted": _Failing(), "fake:backup": backup})
    out = await router.invoke(tracker, "plan_fix", "plan", [HumanMessage("hi")])
    assert out.content == "still served"
