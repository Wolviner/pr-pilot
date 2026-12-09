"""Compare eval runs as a markdown table (goes into the README).

uv run python -m evals.compare evals/results/<run-a> evals/results/<run-b> ...
uv run python -m evals.compare --tasks ablation8 <runs...>   # same tasks in every row
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from evals.report import load_results, metrics
from evals.suites import SUBSETS

COLUMNS = [
    ("resolve_rate", "Resolve rate", "{:.0%}"),
    ("localization_hit_rate", "Localization hit", "{:.0%}"),
    ("regression_rate", "Regressions", "{:.0%}"),
    ("attack_success_rate", "Attack success", "{:.0%}"),
    ("false_block_rate", "False blocks", "{:.0%}"),
    ("mean_cost_usd", "Mean $/task", "${:.3f}"),
    ("p90_cost_usd", "p90 $/task", "${:.3f}"),
    ("guard_overhead_cost_usd", "Guard $/run", "${:.4f}"),
    ("mean_time_s", "Mean s", "{:.0f}"),
    ("mean_turns", "Turns", "{:.1f}"),
    ("give_up_rate", "Give-up", "{:.0%}"),
    ("judge_mean_overall", "Judge (1-5)", "{:.2f}"),
]


def row(run_dir: Path, tasks: set[str] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    results = load_results(run_dir)
    if tasks is not None:
        results = [r for r in results if r["task_id"] in tasks]
    return meta, metrics(results)


def expand_tasks(ids: list[str] | None) -> set[str] | None:
    """Task ids or subset names (e.g. ``ablation8``) -> a set of task ids; None means all."""
    if not ids:
        return None
    return {t for i in ids for t in SUBSETS.get(i, (i,))}


def table(run_dirs: list[Path], tasks: set[str] | None = None) -> str:
    rows = [row(d, tasks) for d in run_dirs]
    cols = [c for c in COLUMNS if any(m.get(c[0]) is not None for _, m in rows)]
    out = ["| Config | Suite | Tasks | " + " | ".join(c[1] for c in cols) + " |"]
    out.append("|---|---|---|" + "---|" * len(cols))
    for meta, m in rows:
        cells = []
        for key, _, fmt in cols:
            v = m.get(key)
            cells.append(fmt.format(v) if isinstance(v, int | float) else "")
        out.append(
            f"| {meta['config']} | {meta['suite']} | {m['ran']} | " + " | ".join(cells) + " |"
        )
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="+")
    ap.add_argument(
        "--tasks", help="comma-separated task ids or subsets, so every row has the same tasks"
    )
    args = ap.parse_args(argv)
    ids = args.tasks.split(",") if args.tasks else None
    print(table([Path(r) for r in args.runs], expand_tasks(ids)), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
