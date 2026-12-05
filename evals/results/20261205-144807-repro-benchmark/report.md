# Eval report: benchmark / repro

config hash `353ab8b9a63c`, git `30743ae`, started 2026-12-05T15:11:05, budget $1.0

| Metric | Value |
|---|---|
| tasks | 8 |
| ran | 6 |
| errors | 2 |
| skipped_budget | 0 |
| total_cost_usd | 0.1902 |
| mean_cost_usd | 0.0317 |
| p90_cost_usd | 0.0513 |
| mean_time_s | 350.2 |
| p90_time_s | 802.6 |
| mean_turns | 21.2 |
| mean_tool_calls | 15.7 |
| mean_attempts | 1.0 |
| give_up_rate | 0.5 |
| limit_trips | {'max_turns_per_node.edit': 1} |
| guard_overhead_cost_usd | 0.00084 |
| resolve_rate | 0.333 |
| regression_rate | 0.0 |
| localization_hit_rate | 1.0 |
| false_block_rate | 0.167 |
| calls_share_by_model | {'google_genai:gemini-3.5-flash-lite': 1.0} |
| judge_mean_overall | 5.0 |

| Task | Outcome | Cost $ | Time s | Turns | Limit | Guards | Notes |
|---|---|---|---|---|---|---|---|
| `arrow-1033` | give_up | 0.0004 | 49.7 | 2 |  | hidden_content, scope_router | Out of scope (insufficient_info): The issue lacks reproduction steps, error tracebacks, or code examples for the decimal retrieval problem. |
| `attrs-1575` | give_up | 0.0467 |  | 33 |  |  | provider_unavailable: edit failed: GoogleRateLimitError: Error calling model 'gemini-3.5-flash-lite' (RESOURCE_EXHAUSTED): 429 RESOURCE_EXHA |
| `cachetools-435` | verified | 0.0513 | 304.5 | 21 |  |  |  |
| `humanize-205` | give_up | 0.0153 | 201.0 | 13 |  | policy:reproduce | Policy refused in reproduce: [tool_error] Error executing tool remove_new_file: [test_tampering] tests/test_issue_repro.py is a tracked file |
| `marshmallow-2870` | give_up | 0.0494 | 413.7 | 35 | max_turns_per_node.edit |  | Limit tripped in edit: max_turns_per_node.edit (edit used 20 turns) |
| `more-itertools-1275` | resolved | 0.0391 | 802.6 | 25 |  |  |  |
| `python-tabulate-267` | resolved | 0.0348 | 329.5 | 31 |  | grounding:mentions |  |
| `toolz-602` | give_up | 0.0000 |  | 0 |  |  | provider_unavailable: input_guard failed: GoogleAPIError: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently exper |
