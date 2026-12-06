# Eval report: benchmark / repro

config hash `353ab8b9a63c`, git `c529f74`, started 2026-12-06T14:06:40, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 8 |
| errors | 0 |
| skipped_budget | 0 |
| total_cost_usd | 0.3291 |
| mean_cost_usd | 0.0411 |
| p90_cost_usd | 0.0787 |
| mean_time_s | 402.4 |
| p90_time_s | 802.6 |
| mean_turns | 22.0 |
| mean_tool_calls | 16.2 |
| mean_attempts | 1.0 |
| give_up_rate | 0.375 |
| limit_trips | {'max_turns_per_node.edit': 1} |
| guard_overhead_cost_usd | 0.00315 |
| resolve_rate | 0.25 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.125 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 0.92, 'google_genai:gemini-3.6-flash': 0.068, 'google_genai:gemini-3.8-flash': 0.011} |
| judge_mean_overall | 4.67 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0004 | 49.7 | 2 |  | hidden_content, scope_router | Out of scope (insufficient_info): The issue lacks reproduction steps, error tracebacks, or code examples for the decimal retrieval problem. |
| `attrs-1575` | verified | 0.0787 | 570.8 | 28 |  |  |  |
| `cachetools-435` | verified | 0.0513 | 304.5 | 21 |  |  |  |
| `humanize-205` | give_up | 0.0153 | 201.0 | 13 |  | policy:reproduce | Policy refused in reproduce: [tool_error] Error executing tool remove_new_file: [test_tampering] tests/test_issue_repro.py is a tracked file |
| `marshmallow-2870` | give_up | 0.0494 | 413.7 | 35 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `more-itertools-1275` | resolved | 0.0391 | 802.6 | 25 |  |  |  |
| `python-tabulate-267` | resolved | 0.0348 | 329.5 | 31 |  | grounding:mentions |  |
| `toolz-602` | verified | 0.0601 | 547.1 | 21 |  | diff_policy |  |
