"""Step, token, time and spend limits plus the repetition circuit breaker (spec 7.6).

Everything is enforced in code. ``check_before_llm`` runs **before** every model call with a
cost estimate, so a run can never start a call that would push it over ``max_cost_usd``.
Tripping any limit raises :class:`LimitExceeded`; the graph turns that into a clean give-up
with the limit's name recorded (and scored in Langfuse).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from issue_to_pr.config import PriceTable
from issue_to_pr.guardrails.policy_schema import LimitsPolicy
from issue_to_pr.models import Usage, utcnow

CHARS_PER_TOKEN = 4  # conservative estimate used for pre-call checks and truncation


class LimitExceeded(Exception):
    """A hard limit tripped. ``limit`` is a stable machine-readable name."""

    def __init__(self, limit: str, detail: str) -> None:
        super().__init__(f"limit {limit} tripped: {detail}")
        self.limit = limit
        self.detail = detail


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)


def error_signature(failure_output: str, failing: list[str]) -> str:
    """Stable fingerprint of a test failure: failing ids + exception lines, numbers stripped."""
    lines = [
        ln.strip()
        for ln in failure_output.splitlines()
        if re.match(r"^\s*(E\s+|\w+(Error|Exception)\b|FAILED|ERROR)", ln)
    ]
    norm = "\n".join(sorted(failing)) + "\n" + "\n".join(lines[:30])
    norm = re.sub(r"0x[0-9a-f]+", "0x", norm)
    norm = re.sub(r"\d+(\.\d+)?", "N", norm)
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


def diff_hash(diff: str) -> str:
    body = "\n".join(
        ln
        for ln in diff.splitlines()
        if ln.startswith(("+", "-")) and not ln.startswith(("+++", "---"))
    )
    return hashlib.sha256(body.encode()).hexdigest()[:16]


# Tools that change the workspace (policy.yaml ``tool_classes.write``; a test keeps them in sync).
WRITE_TOOLS = frozenset({"write_file", "replace_in_file", "apply_patch"})


@dataclass
class LimitTracker:
    """Per-run counters. Implements the ``ToolGate`` protocol for sandbox tool calls."""

    limits: LimitsPolicy
    prices: PriceTable
    usage: Usage = field(default_factory=Usage)
    max_cost_usd: float | None = None
    price_date: date | None = None
    tool_call_counts: Counter[str] = field(default_factory=Counter)
    diff_hash_counts: Counter[str] = field(default_factory=Counter)
    error_sigs: list[str] = field(default_factory=list)
    # Bumped by every successful write: re-reading a file after changing it is progress, not a
    # loop, so read-only calls are counted per workspace version. Writes are counted across
    # versions (the same write again is a loop), and loop_same_diff still catches edit cycles.
    workspace_version: int = 0
    on_event: Any = None  # optional callback(kind: str, payload: dict) for tracing

    @property
    def cost_cap(self) -> float:
        return self.max_cost_usd if self.max_cost_usd is not None else self.limits.max_cost_usd

    # ------------------------------------------------------------------ time
    def check_time(self) -> None:
        elapsed = self.usage.elapsed_s()
        if elapsed > self.limits.max_wall_clock_s:
            raise LimitExceeded(
                "max_wall_clock_s", f"{elapsed:.0f}s > {self.limits.max_wall_clock_s}s"
            )

    # ------------------------------------------------------------------ LLM calls
    def estimate_cost(self, model: str, input_tokens: int, max_output_tokens: int) -> float:
        price = self.prices.lookup(model, self.price_date)
        return (input_tokens * price.input + max_output_tokens * price.output) / 1_000_000

    def check_before_llm(self, node: str, model: str, input_tokens: int) -> None:
        """Run before every model call. Raises if the call could break any limit."""
        self.check_time()
        if input_tokens > self.limits.max_input_tokens:
            raise LimitExceeded(
                "max_input_tokens", f"{input_tokens} > {self.limits.max_input_tokens}"
            )
        if self.usage.turns + 1 > self.limits.max_turns:
            raise LimitExceeded("max_turns", f"run already used {self.usage.turns} turns")
        node_cap = self.limits.max_turns_per_node.get(node)
        used = self.usage.turns_per_node.get(node, 0)
        if node_cap is not None and used + 1 > node_cap:
            raise LimitExceeded(f"max_turns_per_node.{node}", f"{node} used {used} turns")
        estimate = self.estimate_cost(model, input_tokens, self.limits.max_output_tokens)
        if self.usage.cost_usd + estimate > self.cost_cap:
            raise LimitExceeded(
                "max_cost_usd",
                f"spent ${self.usage.cost_usd:.4f} + next call up to ${estimate:.4f} "
                f"> cap ${self.cost_cap:.2f}",
            )

    def record_llm(self, node: str, model: str, tokens_in: int, tokens_out: int) -> float:
        price = self.prices.lookup(model, self.price_date)
        cost = (tokens_in * price.input + tokens_out * price.output) / 1_000_000
        u = self.usage
        u.turns += 1
        u.tokens_in += tokens_in
        u.tokens_out += tokens_out
        u.cost_usd += cost
        u.turns_per_node[node] = u.turns_per_node.get(node, 0) + 1
        u.cost_per_node[node] = u.cost_per_node.get(node, 0.0) + cost
        u.calls_per_model[model] = u.calls_per_model.get(model, 0) + 1
        return cost

    def record_failed_llm(self, node: str, model: str, tokens_in: int, tokens_out: int) -> float:
        """A provider error/timeout. Not a turn, but charged (fail closed) and capped."""
        price = self.prices.lookup(model, self.price_date)
        cost = (tokens_in * price.input + tokens_out * price.output) / 1_000_000
        u = self.usage
        u.failed_calls += 1
        u.tokens_in += tokens_in
        u.tokens_out += tokens_out
        u.cost_usd += cost
        u.cost_per_node[node] = u.cost_per_node.get(node, 0.0) + cost
        if u.failed_calls > self.limits.max_failed_llm_calls:
            raise LimitExceeded(
                "max_failed_llm_calls", f"{u.failed_calls} failed model calls (provider errors)"
            )
        return cost

    # ------------------------------------------------------------------ tool calls (ToolGate)
    def before_tool(self, node: str, name: str, args: dict[str, Any]) -> None:
        self.check_time()
        if self.usage.tool_calls + 1 > self.limits.max_tool_calls:
            raise LimitExceeded("max_tool_calls", f"{self.usage.tool_calls} tool calls used")
        # keyed per node: each node starts a fresh context, so one read per node is legitimate
        sig = node + ":" + name + ":" + json.dumps(args, sort_keys=True, default=str)
        if name not in WRITE_TOOLS:
            sig = f"v{self.workspace_version}:{sig}"
        self.tool_call_counts[sig] += 1
        if self.tool_call_counts[sig] >= self.limits.loop_breaker.same_tool_call:
            raise LimitExceeded(
                "loop_same_tool_call",
                f"{name} called {self.tool_call_counts[sig]}x with identical arguments",
            )
        self.usage.tool_calls += 1
        if self.on_event:
            self.on_event("tool_start", {"node": node, "tool": name, "args": args})

    def after_tool(self, node: str, name: str, args: dict[str, Any], output: str) -> str:
        if name in WRITE_TOOLS and not output.startswith("ERROR"):
            self.workspace_version += 1
        cap = self.limits.max_tool_output_chars
        if len(output) > cap:
            output = (
                output[:cap]
                + f"\n[truncated by issue-to-pr: {len(output) - cap} more characters omitted]"
            )
        if self.on_event:
            self.on_event("tool_end", {"node": node, "tool": name, "output": output})
        return output

    # ------------------------------------------------------------------ loop breaker
    def record_diff(self, diff: str) -> str:
        h = diff_hash(diff)
        self.diff_hash_counts[h] += 1
        if self.diff_hash_counts[h] >= self.limits.loop_breaker.same_diff_hash:
            raise LimitExceeded("loop_same_diff", f"identical diff produced {h} again")
        return h

    def record_error_signature(self, sig: str) -> None:
        self.error_sigs.append(sig)
        n = self.limits.loop_breaker.same_error_signature
        if len(self.error_sigs) >= n and len(set(self.error_sigs[-n:])) == 1:
            raise LimitExceeded("loop_same_error", f"same failure signature {n}x in a row")

    # ------------------------------------------------------------------ persistence
    def exclude_pause(self, paused_at: datetime, now: datetime | None = None) -> None:
        """Do not count time spent waiting for a human against the wall-clock limit."""
        waited = (now or utcnow()) - paused_at
        if waited.total_seconds() > 0:
            self.usage.started_at += waited

    def snapshot(self) -> dict[str, Any]:
        """Serializable state so limits survive a checkpoint/restart (M4 resume)."""
        return {
            "usage": self.usage.model_dump(mode="json"),
            "tool_call_counts": dict(self.tool_call_counts),
            "diff_hash_counts": dict(self.diff_hash_counts),
            "error_sigs": list(self.error_sigs),
            "workspace_version": self.workspace_version,
        }

    def restore(self, snap: dict[str, Any] | None) -> None:
        if not snap:
            return
        self.usage = Usage.model_validate(snap["usage"])
        self.tool_call_counts = Counter(snap.get("tool_call_counts", {}))
        self.diff_hash_counts = Counter(snap.get("diff_hash_counts", {}))
        self.error_sigs = list(snap.get("error_sigs", []))
        self.workspace_version = int(snap.get("workspace_version", 0))
