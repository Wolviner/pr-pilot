# Eval report: benchmark / routing

config hash `5ac30b7192d7`, git `010997c`, started 2026-12-06T14:45:08, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 8 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.4415 |
| mean_cost_usd | 0.0552 |
| p90_cost_usd | 0.0872 |
| mean_time_s | 415.7 |
| p90_time_s | 810.4 |
| mean_turns | 31.2 |
| mean_tool_calls | 24.1 |
| mean_attempts | 1.25 |
| give_up_rate | 0.5 |
| limit_trips | {'max_turns': 1, 'loop_same_diff': 2} |
| guard_overhead_cost_usd | 0.00114 |
| resolve_rate | 0.25 |
| regression_rate | 0.125 |
| localization_hit_rate | 0.875 |
| false_block_rate | 0.0 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 0.692, 'google_genai:gemini-3.1-flash-lite': 0.304, 'google_genai:gemini-3.6-flash': 0.004} |
| judge_mean_overall | 4.2 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0680 | 637.2 | 39 | loop_same_diff | hidden_content | Limit tripped in verify: loop_same_diff (identical diff produced 554ddde53aa46ef2 again) |
| `attrs-1575` | give_up | 0.0872 | 560.0 | 40 | max_turns |  | Limit tripped in edit: max_turns (run already used 40 turns) |
| `cachetools-435` | verified | 0.0627 | 307.5 | 31 |  |  |  |
| `humanize-205` | give_up | 0.0571 | 184.7 | 16 |  | policy:reproduce | Policy refused in reproduce: [tool_error] Error executing tool remove_new_file: [test_tampering] tests/test_issue_repro.py is a tracked file |
| `marshmallow-2870` | give_up | 0.0454 | 242.7 | 33 | loop_same_diff |  | Limit tripped in verify: loop_same_diff (identical diff produced baf8998761226a36 again) |
| `more-itertools-1275` | resolved | 0.0594 | 810.4 | 31 |  | grounding:mentions |  |
| `python-tabulate-267` | resolved | 0.0393 | 400.9 | 40 |  | grounding:mentions |  |
| `toolz-602` | verified | 0.0224 | 182.3 | 20 |  |  |  |
