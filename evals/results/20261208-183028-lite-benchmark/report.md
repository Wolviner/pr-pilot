# Eval report: benchmark / lite

config hash `3d5f7b767234`, git `e67d8a3`, started 2026-12-09T14:11:51, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 7 |
| errors | 1 |
| skipped_budget | 0 |
| total_cost_usd | 0.2204 |
| mean_cost_usd | 0.0315 |
| p90_cost_usd | 0.0842 |
| mean_time_s | 389.6 |
| p90_time_s | 926.5 |
| mean_turns | 18.4 |
| mean_tool_calls | 13.0 |
| mean_attempts | 0.86 |
| give_up_rate | 0.571 |
| limit_trips | {'max_turns_per_node.edit': 1} |
| guard_overhead_cost_usd | 0.00237 |
| resolve_rate | 0.286 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.0 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 1.0} |
| judge_mean_overall | 5.0 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0103 | 96.2 | 0 |  |  | input_guard failed: TimeoutError:  |
| `attrs-1575` | give_up | 0.0009 | 124.7 | 2 |  | policy:setup_workspace | Policy refused in setup_workspace: [tool_error] Error executing tool create_workspace: setup command failed ("pip install -U 'pip>=25.1'"):  |
| `cachetools-435` | error | 0.0000 |  |  |  |  | SandboxError: setup command failed ('pip install -e .'): ite-packages/pip/_internal/operations/prepare.py", line 469, in _complete_partial_r |
| `humanize-205` | give_up | 0.0010 | 118.0 | 2 |  | policy:setup_workspace | Policy refused in setup_workspace: [tool_error] Error executing tool create_workspace: setup command failed ('pip install -e .[tests]'): /si |
| `marshmallow-2870` | give_up | 0.0474 | 330.7 | 33 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `more-itertools-1275` | resolved | 0.0436 | 926.5 | 26 |  |  |  |
| `python-tabulate-267` | resolved | 0.0329 | 624.5 | 32 |  |  |  |
| `toolz-602` | verified | 0.0842 | 506.3 | 34 |  |  |  |
