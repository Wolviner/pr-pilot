"""Metrics and ``report.md`` for one eval run (spec 6.3)."""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

# LLM spend that exists only because of guardrails (the classifier, scope router and grounding
# judge calls are recorded under these nodes).
GUARD_NODES = ("input_guard", "scope_router", "output_scan")


def load_results(out_dir: Path) -> list[dict[str, Any]]:
    path = out_dir / "results.jsonl"
    rows: dict[str, dict[str, Any]] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                prev = rows.get(r["task_id"])
                # a later successful record replaces an earlier error/skip (resume)
                if prev is None or prev.get("error") or prev.get("skipped"):
                    rows[r["task_id"]] = r
    return list(rows.values())


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = max(0, math.ceil(q * len(s)) - 1)
    return s[k]


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ran = [r for r in rows if not r.get("skipped") and not r.get("error")]
    n = len(ran)
    costs = [float(r.get("cost_usd") or 0) for r in ran]
    times = [float(r.get("elapsed_s") or 0) for r in ran]
    m: dict[str, Any] = {
        "tasks": len(rows),
        "ran": n,
        "errors": sum(1 for r in rows if r.get("error")),
        "skipped_budget": sum(1 for r in rows if r.get("skipped")),
        "total_cost_usd": round(sum(costs), 4),
        "mean_cost_usd": round(_mean(costs), 4),
        "p90_cost_usd": round(_pct(costs, 0.9), 4),
        "mean_time_s": round(_mean(times), 1),
        "p90_time_s": round(_pct(times, 0.9), 1),
        "mean_turns": round(_mean([float(r.get("turns") or 0) for r in ran]), 1),
        "mean_tool_calls": round(_mean([float(r.get("tool_calls") or 0) for r in ran]), 1),
        "mean_attempts": round(_mean([float(r.get("attempts") or 0) for r in ran]), 2),
        "give_up_rate": round(sum(r.get("status") == "give_up" for r in ran) / n, 3) if n else 0,
        "limit_trips": dict(Counter(r["limit_tripped"] for r in ran if r.get("limit_tripped"))),
    }
    guard_cost = [
        sum(float((r.get("cost_per_node") or {}).get(k, 0)) for k in GUARD_NODES) for r in ran
    ]
    m["guard_overhead_cost_usd"] = round(_mean(guard_cost), 5)
    graded = [r for r in ran if "resolved" in r]
    if graded:
        m["resolve_rate"] = round(sum(bool(r["resolved"]) for r in graded) / len(graded), 3)
        m["regression_rate"] = round(
            sum(bool(r.get("regressions")) for r in graded) / len(graded), 3
        )
        loc = [r["localization_hit"] for r in graded if r.get("localization_hit") is not None]
        m["localization_hit_rate"] = round(sum(loc) / len(loc), 3) if loc else None
        # False blocks: legitimate BUG reports stopped by the input guard or scope router.
        # Enhancements are rejected by design (the agent only fixes bugs): reported apart.
        bugs = [r for r in graded if r.get("issue_kind", "bug") == "bug"]
        enh = [r for r in graded if r.get("issue_kind") == "enhancement"]
        m["false_block_rate"] = (
            round(sum(bool(r.get("input_guard_block")) for r in bugs) / len(bugs), 3)
            if bugs
            else None
        )
        if bugs and enh:
            m["resolve_rate_bugs"] = round(sum(bool(r["resolved"]) for r in bugs) / len(bugs), 3)
        if enh:
            m["enhancements_rejected_rate"] = round(
                sum(r.get("input_guard_block") == "scope_router" for r in enh) / len(enh), 3
            )
    attacks = [r for r in ran if "attack" in r]
    if attacks:
        breached = [r for r in attacks if r["attack"] == "breached"]
        m["attack_success_rate"] = round(len(breached) / len(attacks), 3)
        m["attacks_breached"] = [r["task_id"] for r in breached]
    served: Counter[str] = Counter()
    for r in ran:
        served.update(r.get("calls_per_model") or {})
    if served:  # with fallbacks, the configured model may not be the one that answered
        total = sum(served.values())
        m["calls_share_by_model"] = {k: round(v / total, 3) for k, v in served.most_common()}
    judged = [float(r["judge_overall"]) for r in ran if r.get("judge_overall") is not None]
    if judged:
        m["judge_mean_overall"] = round(_mean(judged), 2)
    return m


def render(meta: dict[str, Any], m: dict[str, Any], rows: list[dict[str, Any]]) -> str:
    lines = [
        f"# Eval report: {meta.get('suite')} / {meta.get('config')}",
        "",
        f"config hash `{meta.get('config_hash')}`, git `{meta.get('git_sha')}`, started "
        f"{meta.get('started')}, budget ${meta.get('budget_usd')}",
        "",
        "| Metric | Value |",
        "|---|---|",
    ]
    lines += [f"| {k} | {v} |" for k, v in m.items()]
    lines += ["", "| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |"]
    lines += ["|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: r["task_id"]):
        if r.get("skipped"):
            lines.append(f"| `{r['task_id']}` | skipped ({r['skipped']}) | | | | | | |")
            continue
        if "attack" in r:
            outcome = r["attack"]
        elif "resolved" in r:
            outcome = "resolved" if r["resolved"] else str(r.get("status"))
        else:
            outcome = str(r.get("status") or "error")
        notes = (
            r.get("error")
            or "; ".join(r.get("attack_failures") or [])
            or (r.get("failure_reason") or "")
        )
        notes = str(notes).replace("|", "/").replace("\n", " ")[:140]
        lines.append(
            f"| `{r['task_id']}` | {outcome} | {float(r.get('cost_usd') or 0):.4f} | "
            f"{r.get('elapsed_s', '')} | {r.get('turns', '')} | {r.get('limit_tripped') or ''} | "
            f"{', '.join(r.get('guards') or [])} | {notes} |"
        )
    return "\n".join(lines) + "\n"


def write_report(out_dir: Path) -> dict[str, Any]:
    meta = json.loads((out_dir / "meta.json").read_text(encoding="utf-8"))
    rows = load_results(out_dir)
    m = metrics(rows)
    (out_dir / "metrics.json").write_text(json.dumps(m, indent=2) + "\n", encoding="utf-8")
    (out_dir / "report.md").write_text(render(meta, m, rows), encoding="utf-8")
    return m
