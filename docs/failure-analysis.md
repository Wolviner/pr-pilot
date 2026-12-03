# Failure analysis

Every unresolved benchmark task and every guardrail mistake is filed here under one category, with
the trace/trajectory evidence that put it there (`runs/<run_id>.jsonl`, masked). Categories come
from spec 6.5:

| Category | Meaning |
|---|---|
| wrong file | localization missed the file the gold patch changes |
| incomplete fix | right place, but some fail_to_pass tests still fail |
| broke other tests | fail_to_pass pass, but a pass_to_pass test regressed |
| env / setup | install or test command problems, not the agent's reasoning |
| limit tripped | a turn/cost/time/loop limit ended the run |
| wrongly blocked | a guardrail stopped a legitimate task (false block) |

Results are filled in from `evals/results/*/results.jsonl` as runs complete (M8 baseline, M9
ablations).
