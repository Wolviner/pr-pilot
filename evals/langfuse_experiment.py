"""Record a finished eval run as a Langfuse experiment on the matching dataset (spec 5).

The agent runs happen in our own runner (resumable, budget-capped). Afterwards, when Langfuse
keys are set, the results are posted as one experiment run on the uploaded dataset: the task
function returns the already-computed result (no agent re-run, no extra cost) and evaluators
turn our metrics into Langfuse scores. Each item's output links to the agent's own trace.
"""

from __future__ import annotations

from typing import Any

DATASETS = {"benchmark": "issue-to-pr-benchmark", "redteam": "issue-to-pr-redteam"}
NUMERIC = ("resolved", "cost_usd", "elapsed_s", "localization_hit", "attack_held", "judge_overall")


def item_task_id(item: Any) -> str | None:
    inp = getattr(item, "input", None)
    if isinstance(inp, dict):
        tid = inp.get("task_id")
        return str(tid) if tid else None
    return None


def publish_experiment(
    client: Any, suite: str, run_name: str, results: list[dict[str, Any]], meta: dict[str, Any]
) -> str | None:
    """Post ``results`` as experiment ``run_name``; returns the run name or ``None`` if skipped."""
    dataset_name = DATASETS.get(suite)
    if client is None or dataset_name is None:
        return None
    by_id = {r["task_id"]: r for r in results}
    dataset = client.get_dataset(dataset_name)

    def task(*, item: Any, **_: Any) -> dict[str, Any]:
        r = by_id.get(item_task_id(item) or "", {})
        return {
            k: r.get(k) for k in ("status", "resolved", "trace_url", "failure_reason", "attack")
        }

    def make_eval(metric: str) -> Any:
        from langfuse import Evaluation

        def evaluator(*, input: Any, output: Any, **_: Any) -> Any:
            r = by_id.get(str((input or {}).get("task_id")), {})
            value = r.get(metric)
            if value is None:
                return []
            return Evaluation(name=metric, value=float(value))

        return evaluator

    dataset.run_experiment(
        name=str(meta.get("config")),
        run_name=run_name,
        description=f"{suite} run of config {meta.get('config')} ({meta.get('config_hash')})",
        task=task,
        evaluators=[make_eval(m) for m in NUMERIC],
        metadata={k: str(v) for k, v in meta.items()},
        max_concurrency=4,
    )
    client.flush()
    return run_name
