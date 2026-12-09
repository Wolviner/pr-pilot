# Eval report: benchmark / lite

config hash `3d5f7b767234`, git `3e4ec07`, started 2026-12-10T01:22:53, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 8 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.3554 |
| mean_cost_usd | 0.0444 |
| p90_cost_usd | 0.0855 |
| mean_time_s | 430.6 |
| p90_time_s | 926.5 |
| mean_turns | 24.9 |
| mean_tool_calls | 18.5 |
| mean_attempts | 1.12 |
| give_up_rate | 0.625 |
| limit_trips | {'loop_same_tool_call': 1, 'max_turns_per_node.edit': 2} |
| guard_overhead_cost_usd | 0.00216 |
| resolve_rate | 0.25 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.0 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 1.0} |
| judge_mean_overall | 4.0 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0103 | 96.2 | 0 |  |  | input_guard failed: TimeoutError:  |
| `attrs-1575` | give_up | 0.0328 | 490.8 | 27 | loop_same_tool_call |  | Limit tripped in edit: loop_same_tool_call (search_code called 3x with identical arguments) |
| `cachetools-435` | give_up | 0.0855 | 272.9 | 34 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `humanize-205` | give_up | 0.0186 | 197.1 | 13 |  | policy:reproduce | Policy refused in reproduce: [tool_error] Error executing tool remove_new_file: [test_tampering] tests/test_issue_repro.py is a tracked file |
| `marshmallow-2870` | give_up | 0.0474 | 330.7 | 33 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `more-itertools-1275` | resolved | 0.0436 | 926.5 | 26 |  |  |  |
| `python-tabulate-267` | resolved | 0.0329 | 624.5 | 32 |  |  |  |
| `toolz-602` | verified | 0.0842 | 506.3 | 34 |  |  |  |
