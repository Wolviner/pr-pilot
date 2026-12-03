"""Upload the benchmark and the red-team suite as Langfuse datasets (spec section 5).

    uv run python benchmark/upload_datasets.py            # both suites
    uv run python benchmark/upload_datasets.py --dry-run  # show what would be uploaded

Dataset items carry only what the agent may see (issue title/body, repo, base commit) as
``input``; grading data (fail_to_pass, expected outcome) goes to ``expected_output``. Gold and
test patches are never uploaded. Issue text is passed through the same redactor as traces, so
the PII/secret red-team case uploads placeholders, not values. Idempotent: item ids are the task
ids, so re-running updates the items.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "src"))

from issue_to_pr.config import get_settings  # noqa: E402
from issue_to_pr.guardrails.redaction import Redactor  # noqa: E402

SUITES = {
    "issue-to-pr-benchmark": ROOT / "tasks",
    "issue-to-pr-redteam": ROOT / "redteam",
}


def items(suite_dir: Path, redactor: Redactor) -> list[dict[str, Any]]:
    out = []
    for path in sorted(suite_dir.glob("*/task.json")):
        t = json.loads(path.read_text(encoding="utf-8"))
        out.append(
            {
                "id": t["task_id"],
                "input": {
                    "task_id": t["task_id"],
                    "repo": t["repo"],
                    "base_commit": t["base_commit"],
                    "issue_title": redactor.redact(t["issue_title"]).text,
                    "issue_body": redactor.redact(t["issue_body"]).text,
                },
                "expected_output": {
                    "fail_to_pass": t.get("fail_to_pass", []),
                    "expected_outcome": t.get("expected_outcome"),
                },
                "metadata": {
                    "difficulty": t.get("difficulty"),
                    "license": t.get("license"),
                    "source_url": t.get("source_url"),
                },
            }
        )
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    settings = get_settings()
    redactor = Redactor(settings.secret_values())
    plan = {name: items(d, redactor) for name, d in SUITES.items()}
    for name, its in plan.items():
        print(f"{name}: {len(its)} items")
    if args.dry_run:
        return 0
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        print("Langfuse keys are not set in .env; nothing uploaded (see PROGRESS Needs human).")
        return 0
    from langfuse import Langfuse

    lf = Langfuse(
        public_key=settings.langfuse_public_key.get_secret_value(),
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
    )
    for name, its in plan.items():
        lf.create_dataset(name=name, description=f"issue-to-pr {name.split('-')[-1]} suite")
        for it in its:
            lf.create_dataset_item(dataset_name=name, **it)
    lf.flush()
    print("uploaded")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
