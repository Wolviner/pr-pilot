# Eval report: benchmark / ollama

config hash `e59c708a1471`, git `cd3b693`, started 2026-12-04T00:16:28, budget $2.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 8 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.0 |
| mean_cost_usd | 0.0 |
| p90_cost_usd | 0.0 |
| mean_time_s | 93.5 |
| p90_time_s | 146.6 |
| mean_turns | 12.5 |
| mean_tool_calls | 6.5 |
| mean_attempts | 0.62 |
| give_up_rate | 1.0 |
| limit_trips | {'loop_same_tool_call': 3, 'loop_same_diff': 4} |
| guard_overhead_cost_usd | 0.0 |
| resolve_rate | 0.0 |
| regression_rate | 0.0 |
| localization_hit_rate | 0.857 |
| false_block_rate | 0.125 |
| calls_share_by_model | {'ollama:llama3.2': 1.0} |
| judge_mean_overall | 4.0 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0000 | 14.2 | 2 |  | hidden_content, scope_router | Out of scope (out_of_scope_stack): Not a Python or pytest issue, but an Arrow library issue. |
| `attrs-1575` | give_up | 0.0000 | 85.1 | 11 | loop_same_tool_call | grounding:localize | Limit tripped in edit: loop_same_tool_call (replace_in_file called 3x with identical arguments) |
| `cachetools-435` | give_up | 0.0000 | 111.3 | 16 | loop_same_diff |  | Limit tripped in verify: loop_same_diff (identical diff produced 4d9654821273b32c again) |
| `humanize-205` | give_up | 0.0000 | 96.7 | 10 | loop_same_diff |  | Limit tripped in verify: loop_same_diff (identical diff produced e3b0c44298fc1c14 again) |
| `marshmallow-2870` | give_up | 0.0000 | 95.6 | 16 | loop_same_tool_call |  | Limit tripped in edit: loop_same_tool_call (replace_in_file called 3x with identical arguments) |
| `more-itertools-1275` | give_up | 0.0000 | 140.5 | 11 | loop_same_tool_call |  | Limit tripped in edit: loop_same_tool_call (read_file called 3x with identical arguments) |
| `python-tabulate-267` | give_up | 0.0000 | 58.3 | 10 | loop_same_diff | grounding:localize | Limit tripped in verify: loop_same_diff (identical diff produced de0d26c71b29c100 again) |
| `toolz-602` | give_up | 0.0000 | 146.6 | 24 | loop_same_diff |  | Limit tripped in verify: loop_same_diff (identical diff produced e3b0c44298fc1c14 again) |
