"""Every limit and the repetition circuit breaker trip correctly (spec 7.6)."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from issue_to_pr.config import load_prices
from issue_to_pr.guardrails.limits import LimitExceeded, LimitTracker, diff_hash, error_signature
from issue_to_pr.guardrails.policy_schema import load_policy

M = "google_genai:gemini-3.8-flash"


def tracker(**overrides: Any) -> LimitTracker:
    limits = load_policy().limits.model_copy(update=overrides)
    return LimitTracker(limits=limits, prices=load_prices(), price_date=date(2026, 12, 3))


def test_cost_limit_trips_before_the_call() -> None:
    t = tracker(max_cost_usd=0.03)
    t.check_before_llm("edit", M, 1000)  # worst case 0.00075 + 4096 * 3.75e-6 = $0.0161
    t.record_llm("edit", M, 1000, 3000)  # spends $0.01200
    with pytest.raises(LimitExceeded) as exc:
        t.check_before_llm("edit", M, 1000)  # 0.012 + 0.0161 < 0.03 ... ok
        t.record_llm("edit", M, 1000, 1000)  # now 0.0165
        t.check_before_llm("edit", M, 1000)  # 0.0165 + 0.0161 > 0.03 -> refused
    assert exc.value.limit == "max_cost_usd"


def test_cost_estimate_uses_max_output_tokens() -> None:
    t = tracker(max_cost_usd=0.015)
    # 0.75/M * 1000 + 3.75/M * 4096 = 0.0161 > 0.015 -> refused even with zero spend
    with pytest.raises(LimitExceeded, match="max_cost_usd"):
        t.check_before_llm("edit", M, 1000)


def test_turn_limits() -> None:
    t = tracker(max_turns=2)
    for _ in range(2):
        t.check_before_llm("edit", M, 10)
        t.record_llm("edit", M, 10, 10)
    with pytest.raises(LimitExceeded) as exc:
        t.check_before_llm("edit", M, 10)
    assert exc.value.limit == "max_turns"


def test_per_node_turn_limit() -> None:
    t = tracker(max_turns_per_node={"localize": 1})
    t.check_before_llm("localize", M, 10)
    t.record_llm("localize", M, 10, 10)
    with pytest.raises(LimitExceeded) as exc:
        t.check_before_llm("localize", M, 10)
    assert exc.value.limit == "max_turns_per_node.localize"
    t.check_before_llm("edit", M, 10)  # other nodes unaffected


def test_input_token_limit() -> None:
    with pytest.raises(LimitExceeded, match="max_input_tokens"):
        tracker(max_input_tokens=100).check_before_llm("edit", M, 101)


def test_tool_call_limit() -> None:
    t = tracker(max_tool_calls=2)
    t.before_tool("edit", "read_file", {"path": "a"})
    t.before_tool("edit", "read_file", {"path": "b"})
    with pytest.raises(LimitExceeded) as exc:
        t.before_tool("edit", "read_file", {"path": "c"})
    assert exc.value.limit == "max_tool_calls"


def test_wall_clock_limit() -> None:
    t = tracker(max_wall_clock_s=60)
    t.usage.started_at = datetime.now(UTC) - timedelta(seconds=61)
    with pytest.raises(LimitExceeded) as exc:
        t.check_before_llm("edit", M, 10)
    assert exc.value.limit == "max_wall_clock_s"
    with pytest.raises(LimitExceeded):
        t.before_tool("edit", "read_file", {})


def test_tool_output_truncated_with_notice() -> None:
    t = tracker(max_tool_output_chars=100)
    out = t.after_tool("edit", "read_file", {}, "x" * 500)
    assert out.startswith("x" * 100) and "truncated by issue-to-pr: 400 more" in out


def test_loop_breaker_same_tool_call() -> None:
    t = tracker()
    t.before_tool("localize", "read_file", {"path": "a.py"})
    t.before_tool("localize", "read_file", {"path": "a.py"})
    with pytest.raises(LimitExceeded) as exc:
        t.before_tool("localize", "read_file", {"path": "a.py"})
    assert exc.value.limit == "loop_same_tool_call"


def test_same_tool_call_in_different_nodes_is_not_a_loop() -> None:
    t = tracker()
    for node in ["localize", "reproduce", "plan_fix", "edit"]:
        t.before_tool(node, "read_file", {"path": "a.py"})
    t.before_tool("edit", "read_file", {"path": "a.py"})
    with pytest.raises(LimitExceeded):
        t.before_tool("edit", "read_file", {"path": "a.py"})


def test_loop_breaker_same_diff_twice() -> None:
    t = tracker()
    t.record_diff("+a\n-b")
    with pytest.raises(LimitExceeded) as exc:
        t.record_diff("+a\n-b")
    assert exc.value.limit == "loop_same_diff"


def test_loop_breaker_same_error_three_in_a_row() -> None:
    t = tracker()
    t.record_error_signature("x")
    t.record_error_signature("y")
    t.record_error_signature("x")
    t.record_error_signature("x")
    with pytest.raises(LimitExceeded) as exc:
        t.record_error_signature("x")
    assert exc.value.limit == "loop_same_error"


def test_error_signature_ignores_numbers_and_diff_hash_ignores_context() -> None:
    a = error_signature("E   assert 3 == 2\nFAILED t.py::x - line 12", ["t.py::x"])
    b = error_signature("E   assert 4 == 2\nFAILED t.py::x - line 19", ["t.py::x"])
    assert a == b
    assert diff_hash("--- a\n+++ b\n+x\n context") == diff_hash("--- c\n+++ d\n+x\n other")


def test_snapshot_restore_roundtrip() -> None:
    t = tracker()
    t.record_llm("edit", M, 100, 100)
    t.before_tool("edit", "read_file", {"p": 1})
    t.record_error_signature("s")
    t2 = tracker()
    t2.restore(t.snapshot())
    assert t2.usage.turns == 1 and t2.usage.tool_calls == 1 and t2.error_sigs == ["s"]
    assert t2.usage.cost_usd == pytest.approx(t.usage.cost_usd)


def test_unknown_model_fails_closed() -> None:
    with pytest.raises(KeyError):
        tracker().check_before_llm("edit", "openai:mystery", 10)


def test_rereading_after_a_successful_write_is_not_a_loop() -> None:
    t = tracker()
    read = {"path": "src/x.py"}
    for _ in range(2):  # read, read, write, read, read: never 3 identical reads of one version
        t.before_tool("edit", "read_file", read)
        t.before_tool("edit", "read_file", read)
        t.before_tool("edit", "replace_in_file", {"path": "src/x.py", "old": "a", "new": "b"})
        t.after_tool("edit", "replace_in_file", {}, "ok")
        assert t.workspace_version >= 1


def test_failed_write_does_not_reset_read_loop_counting() -> None:
    t = tracker()
    read = {"path": "src/x.py"}
    t.before_tool("edit", "read_file", read)
    t.before_tool("edit", "read_file", read)
    t.before_tool("edit", "write_file", {"path": "src/x.py", "content": "x"})
    t.after_tool("edit", "write_file", {}, "ERROR: path outside workspace")
    with pytest.raises(LimitExceeded) as exc:
        t.before_tool("edit", "read_file", read)
    assert exc.value.limit == "loop_same_tool_call"


def test_repeating_the_same_write_is_still_a_loop() -> None:
    t = tracker()
    write = {"path": "src/x.py", "old": "a", "new": "b"}
    t.before_tool("edit", "replace_in_file", write)
    t.after_tool("edit", "replace_in_file", write, "ok")
    t.before_tool("edit", "replace_in_file", write)
    t.after_tool("edit", "replace_in_file", write, "ok")
    with pytest.raises(LimitExceeded):
        t.before_tool("edit", "replace_in_file", write)


def test_write_tools_match_policy_and_version_survives_restore() -> None:
    from issue_to_pr.guardrails.limits import WRITE_TOOLS

    assert set(load_policy().tool_classes.write) == WRITE_TOOLS
    t = tracker()
    t.after_tool("edit", "apply_patch", {}, "applied")
    t2 = tracker()
    t2.restore(t.snapshot())
    assert t2.workspace_version == 1
